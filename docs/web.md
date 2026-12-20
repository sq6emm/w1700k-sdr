# The unit's own web page

A W1700K with this root serves a page of its own, over HTTPS on port 443: the receiver's
controls, a spectrum and waterfall of the whole captured band on every band, a demodulator
(AM, narrow and wide FM, USB, LSB, CW) whose audio plays in the browser, the GPS receiver and the
Bluetooth/Zigbee radio. Nothing but the unit and a browser is needed: no host program, no
10 GbE link. The radio is loaded, tuned and streamed by the unit itself, and every number on
the page is worked out on the unit's four A53 cores.

It is a second way to use the receiver, beside the host's (`w1700k`, `w1700k-stream`,
`w1700k-spectrum`), and a smaller one: the host sees every sample at every rate, the unit by
itself sees every sample only where it says so below.

It receives. Nothing in it transmits, and the firmware it loads is the same receive-only set
the host loads.

## Opening it

```sh
ssh root@UNIT w1700k-web --token
# token=...                  what the page asks for
# certificate_sha256=...     what the browser's warning should show
# lasting=yes
```

Open `https://UNIT/`. The certificate is the unit's own (self-signed), so the browser warns
once; its SHA-256 fingerprint is the one printed above. Anyone on the network is answered: the
unit lives on its owner's LAN, and its page can transmit (docs/transmit.md), so keep it there.
What is refused is a browser's request from another site's page (an `Origin` other than the
unit's own, 403), so a page elsewhere cannot drive the radio through the owner's browser.

Started with `--login` (`/etc/inittab`), the server asks for the token as well: the page asks
for it, keeps it in a cookie (`Secure`, `HttpOnly`, `SameSite=Strict`), and `Log out` forgets
it; without it only the page's static files are served, every `/api/` request and the
WebSocket refused (401).

The token, the TLS key and the certificate are not stored anywhere. Each is derived
(HMAC-SHA-256, a label each) from the unit's ssh host key, which provisioning puts into every
root image built for that unit: so they are the same after every restart and every root
update, they differ between units, and who can read the host key (root, over ssh) can read
the token. Durable storage is deliberately not used: Linux opens it only to change it, and an
update is confirmed only on a unit that has not written its NAND since power-on
(`verify-storage`). A unit started from a root without a host key (`lasting=no`) makes a
passing identity for that boot.

## What the page does

| | |
| --- | --- |
| Receiver | Load radio (our firmware set, from the root, onto the unit's own ROM and calibration: about 2 s), Start/Stop, band 2.4/5/6 GHz, centre frequency, sample rate 40/80/160/320 Msps, AGC or LNA/LPF by hand, analog filter |
| Spectrum and waterfall | the whole captured band, mean and peak, 1024 to 8192 points, 5 to 30 frames a second; wheel zooms, drag pans, double click centres the receiver there; **Zoom** makes the spectrum the demodulator's channel (625 kHz around its frequency, from its own I/Q, for a finer resolution; `{"op":"spectrum","zoom":true}`); **Peak waterfall** draws the waterfall from the peak instead of the mean (for short signals, such as wide HELL) |
| Demodulator | click the spectrum to listen there: AM, NFM, WFM, USB, LSB, CW (a carrier on the frequency heard at 700 Hz; 200-2000 Hz wide, 500 usual), its bandwidth, audio at 31,250 Hz in the browser |
| GPS | on/off (kept), then position, time, fix, satellites as a sky plot and signal bars |
| Bluetooth/Zigbee radio | on/off (kept), Identify (what firmware the EFR32 runs) |
| Occupancy | one second of the radio's own occupancy measurement around the centre |
| Unit | each core's load, the stream's rate, what the spectrum and the demodulator cost |

The page is in English.

## What the unit can and cannot do by itself

The stream is the same DMA ring a host's stream uses (1 GiB in the SoC's memory), with the
10 GbE export off; the page's programs read the ring in place. One core runs the stream's
pump, as for a host. Measured on a W1700K (hardware 2.1), `w1700k-web --bench` and the page's
own counters:

| | 40 Msps | 80 Msps | 160 Msps | 320 Msps |
| --- | --- | --- | --- | --- |
| Demodulator: share of the band's samples used | all | all | all | 58 to 70 % |
| Gaps in the audio | none | none | none | about 2 a second, each counted |
| Cores it takes, NFM to WFM (its own + helpers) | 0.38 to 0.46 | 0.60 to 0.68 | 0.65 to 0.73 + 0.48 | 0.77 + 1.2 |
| Spectrum, 4096 points at 15 frames/s | 20 to 23 transforms a frame, a quarter of a core, at every rate | | | |

- **The spectrum is a look, not every sample.** Each frame is the mean (and the peak) of as
  many windowed transforms as a third of one core's time allows in the frame's time, each of
  one moment of the ring, spread over the frame. A 4096-point transform takes 0.83 ms (1 ms
  with the ring's samples fetched), so a frame at 15 a second is about 20 of them: 80,000
  samples of the 2.7 to 21 million that went by. At 30 frames a second, 1024 points get 52
  transforms a frame and 8192 points get 4.
  A short burst between two looks is not seen. The host's `w1700k-spectrum` transforms every
  sample; the unit cannot.
- **The demodulator does use every sample** at 40, 80 and 160 Msps: its first step (a mixer
  and a sum at the sample rate, in NEON integers, then a low-pass to 625 kHz) runs at 120 to
  150 Msps on one core, and is shared with a second above 80 Msps. The page shows the share
  of samples used ("real time"), the gaps, and how far behind the radio the audio runs.
- **At 320 Msps the unit is too slow for every sample**: three cores beside the pump's give
  58 to 70 % of them (the ring is 1.28 GB/s of memory to read there). The demodulator then skips ahead whenever it has fallen 0.15 s behind,
  counts the gap, and the page says so (the line turns amber, "real time" below 100 %). What
  is heard is real audio with a short break about twice a second, not a continuous signal.
  For a channel that matters, capture it at 160 Msps or less.
- **The stream runs until it is stopped**, whether or not a page is open: one core stays
  busy with its pump, as under a host. Stop it from the page (or `{"op": "stop"}`).
- **One channel at a time**, for every page that is open: the demodulator is the unit's, not
  the browser's.
- **Selectivity.** What lies elsewhere in the band is at least 45 dB down in a narrow channel
  (55 dB and more for most of the band); a wide FM channel at 40 Msps has 34 dB against
  signals exactly an eighth of the sample rate away. `tests/test_web_dsp.py` holds these.
- **The radio's state is the page's.** `w1700k-web` keeps the receiver's state itself and
  writes the same record the host controller writes (`/tmp/w1700k-state.json`, which the
  front LED reads). It does not adopt a radio a host loaded, and it does not notice what a
  host's `w1700k` changes meanwhile: use one or the other at a time. After `w1700k-web`
  restarts, the page says "not loaded" until Load is pressed again.

## GPS and the Bluetooth/Zigbee radio

Both are off at every start-up unless kept on, and their serial ports exist only in a boot
whose loader was told so ([ble-zigbee-and-gps.md](ble-zigbee-and-gps.md)). So "On (keep)"
writes the switch and switches the part on, but the port, and with it any data, comes with
the next start: the page says so and offers "Restart the unit". "Off (keep)" likewise takes
the port away at the next start.

While a page that is logged in has its GPS panel open, `w1700k-web` reads the receiver
(through `w1700k-gps link`) and parses GGA, RMC, GSA and GSV. What it reads is held in memory
for those pages only: it is not written anywhere, not logged, and the reading stops when the
last such page closes or folds the panel.

Identify asks the EFR32 for its BGAPI version (`system_hello`, `system_get_version`), two
commands that make the part answer on its serial port and nothing else: the page sends
nothing that makes it transmit, scan or advertise.

## The interface under the page

For scripts (`curl -k`; with `--login`, the token as a bearer: `-H "Authorization: Bearer $TOKEN"`):

```
GET  /api/login                      {"required": true|false}: whether the token is asked for
POST /api/login {"token": "..."}     sets the cookie; 401 for another token
POST /api/logout
GET  /api/status
POST /api/cmd   {"op": ...}          one command; the reply is {"ok": true, ..., "status": {...}}
                                     or {"ok": false, "error": "..."}
GET  /ws                             WebSocket: the same commands as text (an "id" comes back in
                                     the reply), events as text, frames as binary
```

| `op` | |
| --- | --- |
| `status` | the receiver, the spectrum's and the demodulator's settings |
| `load` `{band}` | our firmware and the radio up from cold, `band` to be captured |
| `configure` `{band, sample_rate, lo_hz}` | another band, rate or LO (each optional) |
| `start`, `stop` | the stream |
| `tune` `{hz}` | the active band's LO |
| `ppm` `{ppm}` | the radio's crystal error (-50..50, +: fast): every LO is set for it; kept in `/etc/w1700k/ppm` |
| `gain` `{agc}` or `{lna, lpf}` | AGC, or LNA index 0..4 and LPF index 0..9 |
| `filter` `{mhz}` | 20, 40, 80, 160 or 320; 0: follow the sample rate again |
| `spectrum` `{fft, fps}` | 1024..8192 points, 1..30 frames a second |
| `demod` `{on, mode, hz, bandwidth}` | `am`, `nfm`, `wfm`, `usb`, `lsb`, `cw` at `hz` (absolute) |
| `watch` `{spectrum, audio, gps}` | which frames and events this WebSocket wants |
| `occupancy` `{seconds, per_second, threshold_db}` | the radio's occupancy report |
| `parts` | the GPS receiver's and the EFR32's switches |
| `gps`, `efr32` `{action: "on"|"off", keep}` | switch one |
| `gps_data` | what the receiver last said |
| `efr32_identify` | the EFR32's firmware |
| `restart` | stop the stream and restart the unit |
| `tx`, `txset`, `cw`, `txhop`, `txloop`, `txstream` | the transmitter: [transmit.md](transmit.md) |

Binary frames are little-endian. A spectrum frame: 32 bytes (`u8` 1, `u8` flags, `u16`,
`u32` sequence, `f64` centre Hz, `u32` sample rate, `u16` bins, `u16` transforms, `u32`,
`f32` dB of byte 0), then `bins` bytes of the mean and `bins` of the peak, lowest frequency
first, half a dB a step. An audio frame: 16 bytes (`u8` 2, `u8` mode, `u16` samples, `u32`
sequence, `u32` gaps so far, `f32` channel level in dBFS), then 16-bit samples at 31,250 Hz.
Text events: `state`, `progress`, `stats` (once a second), `gps`, `restarting`, `tx`.
`GET /api/iq/N` returns raw samples ([transmit.md](transmit.md)).

## How it is put together

| | |
| --- | --- |
| `kernel/w1700k_sdr/web.c` | `w1700k-web`: the TLS server (mbedtls, TLS 1.2, one thread a connection), the WebSocket, the threads that read the ring |
| `webradio.h` | the controller: what `host/w1700k` does from a host, on the unit |
| `webdsp.h` | the transforms, the down-converter, the demodulators |
| `webhttp.h`, `webgps.h` | requests, JSON and WebSocket frames; NMEA and BGAPI |
| `/usr/sbin/w1700k-firmware-load` | a fresh driver and our firmware set onto the radio, the ROM checked first |
| `/usr/share/w1700k/firmware/` | the set (`make -C firmware`) and its manifest |
| `webtx.h` | the transmitter's keying recipe and modulators ([transmit.md](transmit.md)) |
| `/usr/share/w1700k/web/` | the page: `index.html`, `app.js`, `app.css`, `tx.js` |

`w1700k-web` is started by init and restarted if it ends. `w1700k-web --selftest` holds the
NEON code to its plain twin on the unit; `--bench` measures each step on samples in memory.
