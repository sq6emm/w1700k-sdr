/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * What the unit's web page (w1700k-web, web.c) reads off the wire, as plain
 * functions over bytes: an HTTP request's head, the flat JSON objects its
 * requests are, WebSocket frames, and the token comparison. No sockets and no
 * TLS here, so the build host's tests hold every one of them to its cases
 * (tests/test_web_http.py).
 */
#ifndef W1700K_SDR_WEBHTTP_H
#define W1700K_SDR_WEBHTTP_H

#include <ctype.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

/* ---- an HTTP request's head ---- */

#define WH_HEAD_MAX 8192U
#define WH_BODY_MAX 4096U

struct wh_request {
	char method[8];
	char path[128];		/* without the query */
	char query[256];
	char host[128], origin[160], cookie[512], authorization[160], upgrade[32], ws_key[64];
	size_t content_length;
	int keep_alive;
};

/* Where the head ends in what has come so far (the offset past its blank line), or 0. */
static inline size_t wh_head_end(const char *buf, size_t len)
{
	size_t i;

	for (i = 3; i < len; i++)
		if (buf[i] == '\n' && buf[i - 1] == '\r' && buf[i - 2] == '\n' && buf[i - 3] == '\r')
			return i + 1;
	return 0;
}

static inline void wh_copy(char *to, size_t size, const char *from, size_t len)
{
	if (len >= size)
		len = size - 1;
	memcpy(to, from, len);
	to[len] = 0;
}

/* The head in buf[0..len) (as wh_head_end found it): 0, or -1 for one this does not take. */
static inline int wh_parse(const char *buf, size_t len, struct wh_request *q)
{
	const char *line = buf, *end = buf + len, *sp1, *sp2, *eol, *mark;

	memset(q, 0, sizeof(*q));
	q->keep_alive = 1;
	eol = memchr(line, '\r', (size_t)(end - line));
	if (!eol)
		return -1;
	sp1 = memchr(line, ' ', (size_t)(eol - line));
	sp2 = sp1 ? memchr(sp1 + 1, ' ', (size_t)(eol - sp1 - 1)) : NULL;
	if (!sp1 || !sp2 || sp1 == line || (size_t)(sp1 - line) >= sizeof(q->method) ||
	    strncmp(sp2 + 1, "HTTP/1.", 7) || sp1[1] != '/')
		return -1;
	wh_copy(q->method, sizeof(q->method), line, (size_t)(sp1 - line));
	mark = memchr(sp1 + 1, '?', (size_t)(sp2 - sp1 - 1));
	if ((size_t)((mark ? mark : sp2) - sp1 - 1) >= sizeof(q->path))
		return -1;
	wh_copy(q->path, sizeof(q->path), sp1 + 1, (size_t)((mark ? mark : sp2) - sp1 - 1));
	if (mark)
		wh_copy(q->query, sizeof(q->query), mark + 1, (size_t)(sp2 - mark - 1));
	for (line = eol + 2; line < end; line = eol + 2) {
		const char *colon, *value;
		size_t name, vlen;
		char *field = NULL;
		size_t size = 0;

		eol = memchr(line, '\r', (size_t)(end - line));
		if (!eol || eol == line)
			break;
		colon = memchr(line, ':', (size_t)(eol - line));
		if (!colon)
			return -1;
		name = (size_t)(colon - line);
		value = colon + 1;
		while (value < eol && (*value == ' ' || *value == '\t'))
			value++;
		vlen = (size_t)(eol - value);
#define WH_FIELD(text, member) \
		if (name == sizeof(text) - 1 && !strncasecmp(line, text, name)) { \
			field = q->member; size = sizeof(q->member); }
		WH_FIELD("host", host)
		WH_FIELD("origin", origin)
		WH_FIELD("cookie", cookie)
		WH_FIELD("authorization", authorization)
		WH_FIELD("upgrade", upgrade)
		WH_FIELD("sec-websocket-key", ws_key)
#undef WH_FIELD
		if (field) {
			if (vlen >= size)
				return -1;
			wh_copy(field, size, value, vlen);
		} else if (name == 14 && !strncasecmp(line, "content-length", 14)) {
			char number[16];

			if (!vlen || vlen >= sizeof(number))
				return -1;
			wh_copy(number, sizeof(number), value, vlen);
			if (strspn(number, "0123456789") != vlen)
				return -1;
			q->content_length = (size_t)strtoul(number, NULL, 10);
		} else if (name == 10 && !strncasecmp(line, "connection", 10)) {
			if (vlen == 5 && !strncasecmp(value, "close", 5))
				q->keep_alive = 0;
		} else if (name == 17 && !strncasecmp(line, "transfer-encoding", 17)) {
			return -1;	/* no chunked bodies */
		}
	}
	return 0;
}

/* ---- who is answered ---- */

#define WH_TOKEN_CHARS 32U

/* Equal, in a time that does not say where they differ. */
static inline int wh_same(const char *a, const char *b, size_t len)
{
	unsigned char diff = 0;
	size_t i;

	for (i = 0; i < len; i++)
		diff |= (unsigned char)(a[i] ^ b[i]);
	return !diff;
}

/* Whether the request carries the token: in the page's cookie, or as a bearer. */
static inline int wh_authorized(const struct wh_request *q, const char *token)
{
	size_t n = strlen(token);
	const char *at = q->cookie;

	if (!n)
		return 0;
	if (!strncasecmp(q->authorization, "Bearer ", 7) && strlen(q->authorization + 7) == n &&
	    wh_same(q->authorization + 7, token, n))
		return 1;
	while (at && *at) {
		while (*at == ' ' || *at == ';')
			at++;
		if (!strncmp(at, "w1700k=", 7)) {
			const char *v = at + 7, *e = strchr(v, ';');
			size_t len = e ? (size_t)(e - v) : strlen(v);

			if (len == n && wh_same(v, token, n))
				return 1;
		}
		at = strchr(at, ';');
	}
	return 0;
}

/* A WebSocket may be opened by the page itself only: the Origin is this host over https. */
static inline int wh_same_origin(const struct wh_request *q)
{
	if (!q->origin[0])
		return 1;	/* not a browser (a browser sends its page's origin with every POST and WebSocket) */
	return !strncmp(q->origin, "https://", 8) && q->host[0] && !strcmp(q->origin + 8, q->host);
}

/* ---- flat JSON objects: {"key": "text" | number | true | false | null, ...} ---- */

/* The value of `key` at the top level of the object, as text in out (a string unescaped, anything
 * else as written): 's' a string, 'n' a number, 't', 'f', 'z' (null), 0 not there, -1 not an
 * object this reads. Nested values are passed over. */
static inline int wh_json(const char *json, const char *key, char *out, size_t size)
{
	const char *p = json;
	size_t klen = strlen(key);
	int depth = 0;

	if (size)
		out[0] = 0;
	while (*p && isspace((unsigned char)*p))
		p++;
	if (*p != '{')
		return -1;
	while (*p) {
		if (*p == '"') {
			const char *start = ++p;
			int is_key;

			while (*p && *p != '"')
				p += *p == '\\' && p[1] ? 2 : 1;
			if (!*p)
				return -1;
			is_key = depth == 1 && (size_t)(p - start) == klen && !strncmp(start, key, klen);
			p++;
			if (!is_key)
				continue;
			while (*p && isspace((unsigned char)*p))
				p++;
			if (*p != ':')
				continue;	/* it was a value */
			p++;
			while (*p && isspace((unsigned char)*p))
				p++;
			if (*p == '"') {
				size_t n = 0;

				for (p++; *p && *p != '"'; p++) {
					char c = *p;

					if (c == '\\' && p[1]) {
						c = *++p;
						c = c == 'n' ? '\n' : c == 't' ? '\t' : c == 'r' ? '\r' : c;
						if (c == 'u')
							return -1;
					}
					if (n + 1 >= size)
						return -1;
					out[n++] = c;
				}
				if (!*p)
					return -1;
				out[n] = 0;
				return 's';
			}
			if (*p == '{' || *p == '[')
				return -1;
			{
				size_t n = 0;

				while (*p && *p != ',' && *p != '}' && !isspace((unsigned char)*p)) {
					if (n + 1 >= size)
						return -1;
					out[n++] = *p++;
				}
				out[n] = 0;
				if (!strcmp(out, "true"))
					return 't';
				if (!strcmp(out, "false"))
					return 'f';
				if (!strcmp(out, "null"))
					return 'z';
				return n && strspn(out, "+-0123456789.eE") == n ? 'n' : -1;
			}
		}
		if (*p == '{' || *p == '[')
			depth++;
		else if (*p == '}' || *p == ']')
			depth--;
		p++;
	}
	return 0;
}

/* A number: 1 with *value where the key holds one, 0 where it is absent or null, -1 otherwise. */
static inline int wh_json_number(const char *json, const char *key, double *value)
{
	char text[40], *end;
	int kind = wh_json(json, key, text, sizeof(text));

	if (kind == 0 || kind == 'z')
		return 0;
	if (kind != 'n')
		return -1;
	*value = strtod(text, &end);
	return *end ? -1 : 1;
}

/* A boolean: 1 with *value, 0 absent or null, -1 otherwise. */
static inline int wh_json_bool(const char *json, const char *key, int *value)
{
	char text[8];
	int kind = wh_json(json, key, text, sizeof(text));

	if (kind == 0 || kind == 'z')
		return 0;
	if (kind != 't' && kind != 'f')
		return -1;
	*value = kind == 't';
	return 1;
}

/* ---- WebSocket frames (RFC 6455) ---- */

#define WH_WS_GUID "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
enum { WH_WS_TEXT = 1, WH_WS_BINARY = 2, WH_WS_CLOSE = 8, WH_WS_PING = 9, WH_WS_PONG = 10 };
#define WH_WS_HEAD_MAX 10U
#define WH_WS_IN_MAX 4096U	/* the largest frame taken from a browser */

/* The head of an unmasked frame (what a server sends) of `len` payload bytes; its length. */
static inline size_t wh_ws_head(uint8_t *head, int opcode, size_t len)
{
	head[0] = (uint8_t)(0x80 | opcode);
	if (len < 126) {
		head[1] = (uint8_t)len;
		return 2;
	}
	if (len < 65536) {
		head[1] = 126;
		head[2] = (uint8_t)(len >> 8);
		head[3] = (uint8_t)len;
		return 4;
	}
	head[1] = 127;
	memset(head + 2, 0, 4);
	head[6] = (uint8_t)(len >> 24);
	head[7] = (uint8_t)(len >> 16);
	head[8] = (uint8_t)(len >> 8);
	head[9] = (uint8_t)len;
	return 10;
}

/* One whole frame from a browser at the start of buf[0..len): its total length with *opcode and
 * its payload unmasked in place at *payload, *plen; 0 when more bytes are needed; -1 for a frame
 * this does not take (unmasked, fragmented, or larger than WH_WS_IN_MAX). */
static inline long wh_ws_frame(uint8_t *buf, size_t len, int *opcode, uint8_t **payload, size_t *plen)
{
	size_t n, at = 2, i;
	uint8_t *mask;

	if (len < 2)
		return 0;
	if (!(buf[0] & 0x80) || (buf[0] & 0x70) || !(buf[1] & 0x80))
		return -1;
	n = buf[1] & 0x7f;
	if (n == 126) {
		if (len < 4)
			return 0;
		n = (size_t)buf[2] << 8 | buf[3];
		at = 4;
	} else if (n == 127) {
		return -1;
	}
	if (n > WH_WS_IN_MAX)
		return -1;
	if (len < at + 4 + n)
		return 0;
	mask = buf + at;
	*payload = buf + at + 4;
	for (i = 0; i < n; i++)
		(*payload)[i] ^= mask[i & 3];
	*opcode = buf[0] & 0x0f;
	*plen = n;
	return (long)(at + 4 + n);
}

#endif
