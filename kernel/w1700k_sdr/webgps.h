/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * What the unit's web page (w1700k-web, web.c) makes of the unit's two serial
 * parts, as plain functions over bytes (tests/test_web_gps.py):
 *
 *  - the GPS receiver's NMEA 0183: the fix, the position, the time and the
 *    satellites of the sentences an AG3352 sends (GGA, RMC, GSA, GSV; every
 *    talker). Kept in memory for the page that is open and logged in, and
 *    nowhere else: nothing here writes a position anywhere.
 *  - the low-power radio's BGAPI: the two commands that make a Bluetooth
 *    co-processor image say what it is and do nothing else (system_hello,
 *    system_get_version), as host/w1700k/efr32.py speaks them. Nothing here
 *    can make the radio transmit.
 */
#ifndef W1700K_SDR_WEBGPS_H
#define W1700K_SDR_WEBGPS_H

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define WG_SATS_MAX 72U
#define WG_FIELDS_MAX 24U
#define WG_LINE_MAX 128U

struct wg_sat {
	char system;		/* P GPS, L GLONASS, A Galileo, B BeiDou, Q QZSS: the talker's second letter */
	uint8_t prn, elevation, used;
	uint16_t azimuth;
	int8_t snr;		/* dB-Hz, -1 not tracked */
};

struct wg_state {
	unsigned sentences, bad;
	int fix;		/* 0 not known, 1 none, 2 2D, 3 3D (GSA) */
	int quality;		/* GGA: 0 none, 1 GPS, 2 differential, ... */
	int valid;		/* RMC: the position holds */
	int have_position;
	double lat, lon, altitude_m, speed_kmh, course_deg, hdop, pdop, vdop;
	int used;		/* satellites in the solution (GGA) */
	char time[12];		/* hhmmss.sss UTC */
	char date[8];		/* ddmmyy */
	struct wg_sat sats[WG_SATS_MAX];
	unsigned sat_count;
	uint8_t in_use[WG_SATS_MAX];	/* the numbers the GSAs of this cycle name */
	char in_use_system[WG_SATS_MAX];
	unsigned in_use_count;
};

/* The fields of one sentence whose checksum holds, split in place: how many, 0 for anything else. */
static inline unsigned wg_fields(char *line, char **fields)
{
	size_t len = strlen(line);
	unsigned char sum = 0;
	unsigned n = 0;
	char *p, *star;

	while (len && (line[len - 1] == '\r' || line[len - 1] == '\n' || line[len - 1] == ' '))
		line[--len] = 0;
	if (len < 9 || line[0] != '$' || line[len - 3] != '*')
		return 0;
	star = line + len - 3;
	for (p = line + 1; p < star; p++)
		sum ^= (unsigned char)*p;
	if (strspn(star + 1, "0123456789abcdefABCDEF") != 2 || (unsigned char)strtoul(star + 1, NULL, 16) != sum)
		return 0;
	*star = 0;
	for (p = line + 1; n < WG_FIELDS_MAX; p++) {
		fields[n++] = p;
		p = strchr(p, ',');
		if (!p)
			break;
		*p = 0;
	}
	return n;
}

/* ddmm.mmmm with its hemisphere, in degrees; 0 with *ok cleared where the field is empty. */
static inline double wg_degrees(const char *text, const char *hemisphere, int *ok)
{
	double v, deg;

	if (!text[0] || !hemisphere[0]) {
		*ok = 0;
		return 0;
	}
	v = strtod(text, NULL);
	deg = (double)(long)(v / 100);
	v = deg + (v - deg * 100) / 60;
	return hemisphere[0] == 'S' || hemisphere[0] == 'W' ? -v : v;
}

static inline void wg_mark_used(struct wg_state *s)
{
	unsigned i, k;

	for (i = 0; i < s->sat_count; i++) {
		s->sats[i].used = 0;
		for (k = 0; k < s->in_use_count; k++)
			if (s->in_use[k] == s->sats[i].prn &&
			    (!s->in_use_system[k] || s->in_use_system[k] == s->sats[i].system))
				s->sats[i].used = 1;
	}
}

/* One line from the receiver into the state. 1 when it was a sentence whose checksum holds. */
static inline int wg_line(struct wg_state *s, const char *text)
{
	/* NMEA 4.1's system number in a GSA, as the talker letter the GSVs carry */
	static const char systems[] = { 0, 'P', 'L', 'A', 'B', 'Q' };
	char line[WG_LINE_MAX], *f[WG_FIELDS_MAX];
	const char *kind;
	unsigned n, i;

	if (strlen(text) >= sizeof(line)) {
		s->bad++;
		return 0;
	}
	strcpy(line, text);
	n = wg_fields(line, f);
	if (!n || strlen(f[0]) < 5) {
		if (text[0] && text[0] != '\r' && text[0] != '\n')
			s->bad++;
		return 0;
	}
	s->sentences++;
	kind = f[0] + 2;
	if (!strcmp(kind, "GGA") && n >= 10) {
		int ok = 1;
		double lat = wg_degrees(f[2], f[3], &ok), lon = wg_degrees(f[4], f[5], &ok);

		snprintf(s->time, sizeof(s->time), "%s", f[1]);
		s->quality = atoi(f[6]);
		s->used = atoi(f[7]);
		s->hdop = strtod(f[8], NULL);
		s->have_position = ok && s->quality > 0;
		if (s->have_position) {
			s->lat = lat;
			s->lon = lon;
			s->altitude_m = strtod(f[9], NULL);
		}
		/* a new cycle: the GSAs that follow name its satellites */
		s->in_use_count = 0;
	} else if (!strcmp(kind, "RMC") && n >= 10) {
		s->valid = f[2][0] == 'A';
		snprintf(s->time, sizeof(s->time), "%s", f[1]);
		snprintf(s->date, sizeof(s->date), "%s", f[9]);
		s->speed_kmh = strtod(f[7], NULL) * 1.852;
		s->course_deg = strtod(f[8], NULL);
	} else if (!strcmp(kind, "GSA") && n >= 18) {
		char system = n >= 19 && atoi(f[18]) > 0 && atoi(f[18]) < (int)sizeof(systems) ? systems[atoi(f[18])]
			    : f[0][1] != 'N' ? f[0][1] : 0;

		s->fix = atoi(f[2]);
		for (i = 3; i < 15; i++)
			if (f[i][0] && s->in_use_count < WG_SATS_MAX) {
				s->in_use[s->in_use_count] = (uint8_t)atoi(f[i]);
				s->in_use_system[s->in_use_count++] = system;
			}
		s->pdop = strtod(f[15], NULL);
		s->hdop = strtod(f[16], NULL);
		s->vdop = strtod(f[17], NULL);
		wg_mark_used(s);
	} else if (!strcmp(kind, "GSV") && n >= 4) {
		char system = f[0][1];
		unsigned k = 0;

		if (atoi(f[2]) == 1) {		/* the first of this system's messages: its list anew */
			for (i = 0; i < s->sat_count; i++)
				if (s->sats[i].system != system)
					s->sats[k++] = s->sats[i];
			s->sat_count = k;
		}
		for (i = 4; i + 2 < n; i += 4) {
			struct wg_sat *sat;

			if (!f[i][0] || s->sat_count >= WG_SATS_MAX)
				continue;
			sat = &s->sats[s->sat_count++];
			sat->system = system;
			sat->prn = (uint8_t)atoi(f[i]);
			sat->elevation = (uint8_t)atoi(f[i + 1]);
			sat->azimuth = (uint16_t)atoi(f[i + 2]);
			sat->snr = i + 3 < n && f[i + 3][0] ? (int8_t)atoi(f[i + 3]) : -1;
			sat->used = 0;
		}
		wg_mark_used(s);
	}
	return 1;
}

static inline const char *wg_fix_name(const struct wg_state *s)
{
	if (s->fix == 3)
		return "3d";
	if (s->fix == 2)
		return "2d";
	return s->sentences ? "none" : "unknown";
}

/* ---- BGAPI (Silicon Labs): a header of four bytes, then the payload ---- */

#define WG_BG_COMMAND 0x20
#define WG_BG_EVENT 0xa0
#define WG_BG_SYSTEM 0x01
#define WG_BG_HELLO 0x00
#define WG_BG_GET_VERSION 0x1b

/* A command without payload into four bytes. */
static inline void wg_bg_command(uint8_t *out, uint8_t cls, uint8_t cmd)
{
	out[0] = WG_BG_COMMAND;
	out[1] = 0;
	out[2] = cls;
	out[3] = cmd;
}

/* One whole message at the start of buf[0..len): its length, with its kind (WG_BG_COMMAND for a
 * response, WG_BG_EVENT), class, command and payload; 0 when more bytes are needed; -1 where
 * what is there is not BGAPI. */
static inline int wg_bg_message(const uint8_t *buf, size_t len, int *kind, int *cls, int *cmd,
				const uint8_t **payload, size_t *plen)
{
	size_t n;

	if (!len)
		return 0;
	if ((buf[0] & 0xf8) != WG_BG_COMMAND && (buf[0] & 0xf8) != WG_BG_EVENT)
		return -1;
	if (len < 4)
		return 0;
	n = (size_t)(buf[0] & 7) << 8 | buf[1];
	if (len < 4 + n)
		return 0;
	*kind = buf[0] & 0xf8;
	*cls = buf[2];
	*cmd = buf[3];
	*payload = buf + 4;
	*plen = n;
	return (int)(4 + n);
}

struct wg_bg_version {
	unsigned major, minor, patch, build;
	uint32_t bootloader, hash;
};

static inline unsigned wg_le16(const uint8_t *p)
{
	return (unsigned)p[0] | (unsigned)p[1] << 8;
}

static inline uint32_t wg_le32(const uint8_t *p)
{
	return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

/* system_get_version's response (18 bytes: the result, then the version): 0, or -1. */
static inline int wg_bg_version(const uint8_t *body, size_t len, struct wg_bg_version *v)
{
	if (len != 18 || wg_le16(body))
		return -1;
	v->major = wg_le16(body + 2);
	v->minor = wg_le16(body + 4);
	v->patch = wg_le16(body + 6);
	v->build = wg_le16(body + 8);
	v->bootloader = wg_le32(body + 10);
	v->hash = wg_le32(body + 14);
	return 0;
}

#endif
