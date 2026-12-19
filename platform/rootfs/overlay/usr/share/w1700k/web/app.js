// SPDX-License-Identifier: MIT
// The receiver's own page: everything it shows was computed on the unit (kernel/w1700k_sdr/web.c)
// and arrives over one WebSocket; this file draws it and sends what the controls say.
'use strict';

const $ = (id) => document.getElementById(id);
const BAND_NAMES = ['2.4 GHz', '5 GHz', '6 GHz'];

// ---- words ----
const WORDS = {
  pl: {
    offline: 'brak połączenia', online: 'połączono', logout: 'Wyloguj', idle: 'Brak strumienia. Naciśnij Start.',
    floor: 'Dół', ceiling: 'Góra', fft: 'FFT', fps: 'Klatek/s', peak: 'Szczyt', unzoom: 'Całe pasmo',
    scopehint: 'Kółko: powiększenie · przeciąganie: przesuw · klik: słuchaj tutaj · dwuklik: ustaw tu środek odbiornika',
    receiver: 'Odbiornik', load: 'Załaduj radio', start: 'Start', stop: 'Stop', centre: 'Środek (MHz)',
    rate: 'Próbkowanie', filter: 'Filtr analogowy', follows: 'jak próbkowanie', gain: 'Wzmocnienie', agc: 'ARW',
    demod: 'Demodulator', off: 'Wył.', frequency: 'Częstotliwość (MHz)', bandwidth: 'Pasmo (Hz)', volume: 'Głośność',
    keepon: 'Włącz (na stałe)', keepoff: 'Wyłącz (na stałe)', restart: 'Uruchom ponownie',
    lowpower: 'Radio Bluetooth / Zigbee (EFR32)', identify: 'Identyfikuj', occupancy: 'Zajętość',
    measure: 'Zmierz 1 s', occhint: 'na rdzeniu DSP radia, obok strumienia', unit: 'Urządzenie',
    loginhelp: 'Ta strona steruje odbiornikiem, więc wymaga tokenu urządzenia. Odczytaj go przez ssh:', login: 'Zaloguj',
    notloaded: 'radio nie załadowane', loaded: 'radio załadowane', streaming: 'strumień',
    needrestart: 'Zmiana zapisana. Port szeregowy pojawi się (lub zniknie) dopiero po ponownym uruchomieniu urządzenia.',
    nowstate: 'teraz', atstart: 'po starcie', port: 'port', on: 'wł.', offw: 'wył.',
    gpsoffnote: 'Odbiornik GPS jest wyłączony. „Włącz (na stałe)”, potem ponowne uruchomienie.',
    efroffnote: 'Radio jest wyłączone (trzymane w resecie). „Włącz (na stałe)”, potem ponowne uruchomienie.',
    noport: 'Odbiornik ma zasilanie, ale jego portu nie ma w tym uruchomieniu: uruchom urządzenie ponownie.',
    fix: 'Pozycja', latitude: 'Szerokość', longitude: 'Długość', altitude: 'Wysokość', speed: 'Prędkość',
    time: 'Czas (UTC)', satsused: 'Satelity w użyciu', sentences: 'Zdania NMEA', nofix: 'brak',
    gaps: 'przerwy', realtime: 'czas rzeczywisty', lag: 'opóźnienie', core: 'rdzeń', level: 'poziom',
    restarting: 'Urządzenie uruchamia się ponownie…', confirmrestart: 'Uruchomić urządzenie ponownie?',
    badtoken: 'To nie jest token tego urządzenia.', locked: 'synteza zamknięta', unlocked: 'SYNTEZA NIE ZAMKNIĘTA',
    clickaudio: 'Kliknij widmo, aby wybrać częstotliwość', stream: 'strumień', frames: 'klatek/s',
    dropped: 'pominięte wycinki', listening: 'nasłuch', range: 'zakres',
  },
  en: {
    online: 'connected', notloaded: 'radio not loaded', loaded: 'radio loaded', streaming: 'streaming',
    needrestart: 'Kept. The serial port appears (or goes) only after the unit restarts.',
    nowstate: 'now', atstart: 'at start-up', port: 'port', on: 'on', offw: 'off',
    gpsoffnote: 'The GPS receiver is off. "On (keep)", then restart the unit.',
    efroffnote: 'The radio is off (held in reset). "On (keep)", then restart the unit.',
    noport: 'The receiver has power, but its port is not there in this boot: restart the unit.',
    fix: 'Fix', latitude: 'Latitude', longitude: 'Longitude', altitude: 'Altitude', speed: 'Speed',
    time: 'Time (UTC)', satsused: 'Satellites used', sentences: 'NMEA sentences', nofix: 'none',
    gaps: 'gaps', realtime: 'real time', lag: 'lag', core: 'core', level: 'level',
    restarting: 'The unit is restarting…', confirmrestart: 'Restart the unit?',
    badtoken: "That is not this unit's token.", locked: 'synthesizer locked', unlocked: 'SYNTHESIZER NOT LOCKED',
    clickaudio: 'Click the spectrum to choose a frequency', stream: 'stream', frames: 'frames/s',
    dropped: 'slices skipped', listening: 'listening', range: 'range',
  },
};
let lang = localStorage.getItem('lang') || ((navigator.language || '').startsWith('pl') ? 'pl' : 'en');
const english = {};
function tr(key) { return (WORDS[lang] && WORDS[lang][key]) || WORDS.en[key] || english[key] || key; }
function applyLanguage() {
  document.querySelectorAll('[data-t]').forEach((el) => {
    const key = el.dataset.t;
    if (!(key in english)) english[key] = el.textContent;
    el.textContent = tr(key);
  });
  document.documentElement.lang = lang;
  $('lang').value = lang;
  showLink();
}
function showLink() {
  const on = !!ws && ws.readyState === 1;
  $('link').className = on ? 'pill on' : 'pill off';
  $('link').textContent = tr(on ? 'online' : 'offline');
}

// ---- state ----
let ws = null, nextId = 1;
const waiting = new Map();
let status = null;          // the unit's last status
let band = null;            // the current band's record
let view = { lo: 0, hi: 0 };  // what the plot shows, Hz (absolute)
let frame = null;           // the last spectrum frame
let demod = { on: false, mode: 'off', hz: 0, bandwidth: 0 };
let editing = new Set();    // controls the user is in: a status must not overwrite them
let needRestart = { gps: false, efr32: false };

function log(text, bad) {
  const line = document.createElement('div');
  if (bad) line.className = 'e';
  line.textContent = new Date().toTimeString().slice(0, 8) + ' ' + text;
  $('log').prepend(line);
  while ($('log').childElementCount > 60) $('log').lastChild.remove();
}

// ---- the connection ----
function send(op, args) {
  return new Promise((resolve, reject) => {
    if (!ws || ws.readyState !== 1) return reject(new Error(tr('offline')));
    const id = nextId++;
    waiting.set(id, { resolve, reject });
    ws.send(JSON.stringify(Object.assign({ op, id }, args || {})));
  });
}
async function run(op, args, quiet) {
  try {
    const reply = await send(op, args);
    if (reply.status) onStatus(reply.status);
    return reply;
  } catch (e) {
    if (!quiet) log(op + ': ' + e.message, true);
    return null;
  }
}
function connect() {
  ws = new WebSocket('wss://' + location.host + '/ws');
  ws.binaryType = 'arraybuffer';
  ws.onopen = () => {
    showLink();
    watch();
    run('status');
    run('parts').then((r) => r && onParts(r.parts));
  };
  ws.onclose = () => {
    waiting.forEach((w) => w.reject(new Error(tr('offline'))));
    waiting.clear();
    ws = null;
    showLink();
    // closed before it opened and the status says 401: the cookie is not there
    fetch('/api/status', { credentials: 'same-origin' }).then((r) => {
      if (r.status === 401) showLogin(); else setTimeout(connect, 1500);
    }).catch(() => setTimeout(connect, 2500));
  };
  ws.onmessage = (m) => {
    if (typeof m.data !== 'string') return onBinary(m.data);
    let msg;
    try { msg = JSON.parse(m.data); } catch (e) { return; }
    if (msg.id && waiting.has(msg.id)) {
      const w = waiting.get(msg.id);
      waiting.delete(msg.id);
      if (msg.ok) w.resolve(msg); else w.reject(new Error(msg.error || 'failed'));
      return;
    }
    if (msg.event === 'state') { if (status) { status.radio = msg.state; onStatus(status); } else run('status'); }
    else if (msg.event === 'progress') onProgress(msg);
    else if (msg.event === 'stats') onStats(msg);
    else if (msg.event === 'gps') onGps(msg);
    else if (msg.event === 'restarting') { log(tr('restarting')); $('idle').textContent = tr('restarting'); $('idle').classList.remove('hidden'); }
  };
}
function watch() {
  if (!ws || ws.readyState !== 1) return;
  const gps = document.querySelector('#gpsstate').closest('details').open;
  ws.send(JSON.stringify({ op: 'watch', spectrum: !document.hidden, audio: demod.on && audioOn(), gps }));
}
function showLogin() {
  if (!$('login').open) $('login').showModal();
  $('token').focus();
}
$('dologin').addEventListener('click', async (e) => {
  e.preventDefault();
  const r = await fetch('/api/login', {
    method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ token: $('token').value.trim() }),
  }).catch(() => null);
  if (r && r.ok) { $('login').close(); $('token').value = ''; $('loginerr').textContent = ''; connect(); }
  else $('loginerr').textContent = tr('badtoken');
});
$('logout').addEventListener('click', async () => {
  await fetch('/api/logout', { method: 'POST', credentials: 'same-origin' }).catch(() => null);
  if (ws) ws.close(); else showLogin();
});

// ---- the receiver's controls ----
function mhz(hz, digits) { return (hz / 1e6).toFixed(digits === undefined ? 3 : digits); }
function setValue(el, value) { if (!editing.has(el.id) && document.activeElement !== el) el.value = value; }

function onStatus(s) {
  status = s;
  const r = s.radio || {};
  const was = band;
  band = r.loaded && r.bands ? r.bands[r.band] : null;
  document.querySelectorAll('[data-band]').forEach((b) => b.classList.toggle('sel', r.loaded && +b.dataset.band === r.band));
  $('start').disabled = !r.loaded || r.streaming || !!r.busy;
  $('stop').disabled = !r.streaming || !!r.busy;
  $('load').disabled = !!r.busy;
  $('idle').classList.toggle('hidden', !!r.streaming);
  if (!r.streaming) $('idle').textContent = r.busy || (r.loaded ? tr('idle') : tr('notloaded') + ' — ' + tr('load'));
  let text = r.loaded ? `<b>${BAND_NAMES[r.band]}</b>` : tr('notloaded');
  if (band) {
    text += ` · <b>${mhz(band.lo_hz)}</b> MHz · <b>${band.sample_rate / 1e6}</b> Msps`;
    setValue($('lo'), mhz(band.lo_hz));
    setValue($('rate'), String(band.sample_rate));
    setValue($('filter'), r.filter_follows_rate ? '0' : String(band.filter_mhz));
    if (!editing.has('agc')) $('agc').checked = !!band.agc;
    setValue($('lna'), band.lna);
    setValue($('lpf'), band.lpf);
    $('lna').disabled = $('lpf').disabled = !!band.agc;
    $('lnav').textContent = band.lna;
    $('lpfv').textContent = band.lpf;
    $('lorange').textContent = `${tr('range')} ${mhz(band.lo_range_hz[0], 0)}–${mhz(band.lo_range_hz[1], 0)} MHz`;
    $('locks').textContent = band.locked === false ? tr('unlocked') : (band.locked ? tr('locked') : '');
    $('locks').style.color = band.locked === false ? 'var(--bad)' : '';
    const changed = !was || was.lo_hz !== band.lo_hz || was.sample_rate !== band.sample_rate || was.band !== band.band;
    if (changed || !view.hi) resetView();
  }
  if (r.error) text += ` · <span class="err">${escapeHtml(r.error)}</span>`;
  $('summary').innerHTML = text;
  if (s.demod) {
    demod = { on: s.demod.on, mode: s.demod.on ? s.demod.mode : 'off', hz: s.demod.hz, bandwidth: s.demod.bandwidth };
    document.querySelectorAll('[data-mode]').forEach((b) => b.classList.toggle('sel', b.dataset.mode === demod.mode));
    if (demod.hz) setValue($('dfreq'), mhz(demod.hz, 6));
    setValue($('dbw'), demod.bandwidth);
  }
  if (s.spectrum) { setValue($('fft'), String(s.spectrum.fft)); setValue($('fps'), String(s.spectrum.fps)); }
  drawSpectrum();
}
function escapeHtml(t) { return String(t).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }
function onProgress(p) {
  const box = $('progress');
  box.classList.toggle('hidden', p.fraction >= 1);
  box.firstElementChild.style.width = Math.round(p.fraction * 100) + '%';
  box.lastElementChild.textContent = p.text;
  if (p.fraction >= 1) log(p.text);
}
async function busy(button, op, args) {
  button.disabled = true;
  const r = await run(op, args);
  button.disabled = false;
  if (status) onStatus(status);
  return r;
}
$('load').addEventListener('click', () => busy($('load'), 'load', {}));
$('start').addEventListener('click', async () => {
  if (status && status.radio && !status.radio.loaded) await busy($('load'), 'load', {});
  busy($('start'), 'start');
});
$('stop').addEventListener('click', () => busy($('stop'), 'stop'));
document.querySelectorAll('[data-band]').forEach((b) => b.addEventListener('click', async () => {
  const n = +b.dataset.band;
  if (!status || !status.radio.loaded) { await busy(b, 'load', { band: n }); return; }
  const rec = status.radio.bands[n];
  await busy(b, 'configure', { band: n, sample_rate: rec.sample_rate, lo_hz: rec.lo_hz });
}));
function tune(hz) { return run('tune', { hz: Math.round(hz) }); }
$('lo').addEventListener('change', () => tune(parseFloat($('lo').value) * 1e6));
document.querySelectorAll('[data-step]').forEach((b) => b.addEventListener('click', () => band && tune(band.lo_hz + b.dataset.step * 1e6)));
$('rate').addEventListener('change', () => band && run('configure', { band: band.band, sample_rate: +$('rate').value, lo_hz: band.lo_hz }));
$('filter').addEventListener('change', () => run('filter', { mhz: +$('filter').value }));
function gain() { run('gain', { agc: $('agc').checked, lna: +$('lna').value, lpf: +$('lpf').value }); }
['agc', 'lna', 'lpf'].forEach((id) => {
  $(id).addEventListener('change', gain);
  $(id).addEventListener('input', () => { $('lnav').textContent = $('lna').value; $('lpfv').textContent = $('lpf').value; });
});
$('fft').addEventListener('change', () => run('spectrum', { fft: +$('fft').value }));
$('fps').addEventListener('change', () => run('spectrum', { fps: +$('fps').value }));

// ---- the plot ----
const spec = $('spectrum'), fall = $('waterfall');
const sctx = spec.getContext('2d'), fctx = fall.getContext('2d');
let palette = null, row = null;
function makePalette() {
  // dark blue through cyan, yellow and red to white
  const stops = [[0, 0, 0, 0], [0.2, 10, 20, 90], [0.4, 0, 150, 200], [0.6, 60, 200, 80], [0.75, 240, 220, 40], [0.9, 240, 60, 30], [1, 255, 255, 255]];
  palette = new Uint32Array(256);
  for (let i = 0; i < 256; i++) {
    const x = i / 255;
    let k = 1;
    while (k < stops.length - 1 && x > stops[k][0]) k++;
    const a = stops[k - 1], b = stops[k], f = (x - a[0]) / (b[0] - a[0]);
    const c = [1, 2, 3].map((j) => Math.round(a[j] + (b[j] - a[j]) * f));
    palette[i] = 0xff000000 | (c[2] << 16) | (c[1] << 8) | c[0];
  }
}
function resize() {
  const ratio = window.devicePixelRatio || 1;
  for (const c of [spec, fall]) {
    const w = Math.max(64, Math.round(c.clientWidth * ratio)), h = Math.max(32, Math.round(c.clientHeight * ratio));
    if (c.width !== w || c.height !== h) {
      let keep = null;
      if (c === fall && c.width && c.height) { keep = document.createElement('canvas'); keep.width = c.width; keep.height = c.height; keep.getContext('2d').drawImage(c, 0, 0); }
      c.width = w; c.height = h;
      if (keep) fctx.drawImage(keep, 0, 0, w, h);
    }
  }
  row = null;
  drawSpectrum();
}
function resetView() {
  if (!band) return;
  view = { lo: band.lo_hz - band.sample_rate / 2, hi: band.lo_hz + band.sample_rate / 2 };
}
function dbRange() {
  let lo = +$('dbmin').value, hi = +$('dbmax').value;
  if (hi < lo + 10) hi = lo + 10;
  $('dbminv').textContent = lo + ' dB'; $('dbmaxv').textContent = hi + ' dB';
  return [lo, hi];
}
// The frame's value (the larger of the bins a pixel covers) for each of `width` columns of the view.
function columns(bytes, f, width) {
  const out = new Uint8Array(width);
  const first = f.center - f.rate / 2, per = f.rate / f.bins;
  for (let x = 0; x < width; x++) {
    const a = (view.lo + (view.hi - view.lo) * x / width - first) / per;
    const b = (view.lo + (view.hi - view.lo) * (x + 1) / width - first) / per;
    let i = Math.floor(a), j = Math.max(i + 1, Math.ceil(b)), v = 0;
    if (j <= 0 || i >= f.bins) { out[x] = 0; continue; }
    if (i < 0) i = 0;
    if (j > f.bins) j = f.bins;
    for (; i < j; i++) if (bytes[i] > v) v = bytes[i];
    out[x] = v;
  }
  return out;
}
function onBinary(buf) {
  const type = new Uint8Array(buf, 0, 1)[0];
  if (type === 2) return onAudio(buf);
  if (type !== 1 || buf.byteLength < 32) return;
  const d = new DataView(buf);
  const bins = d.getUint16(20, true), last = frame;
  frame = {
    seq: d.getUint32(4, true), center: d.getFloat64(8, true), rate: d.getUint32(16, true), bins,
    blocks: d.getUint16(22, true), floor: d.getFloat32(28, true),
    mean: new Uint8Array(buf, 32, bins), peak: new Uint8Array(buf, 32 + bins, bins),
  };
  if (last && (last.center !== frame.center || last.rate !== frame.rate)) {
    // another band, rate or centre: what was drawn is of other frequencies
    fctx.fillStyle = '#000';
    fctx.fillRect(0, 0, fall.width, fall.height);
  }
  drawWaterfall();
  drawSpectrum();
}
function drawWaterfall() {
  const w = fall.width, h = fall.height;
  if (!frame || !w || !h) return;
  const [lo, hi] = dbRange();
  fctx.drawImage(fall, 0, 0, w, h - 1, 0, 1, w, h - 1);
  if (!row || row.width !== w) row = fctx.createImageData(w, 1);
  const px = new Uint32Array(row.data.buffer), col = columns(frame.mean, frame, w);
  const scale = 255 / (hi - lo);
  for (let x = 0; x < w; x++) {
    if (!col[x]) { px[x] = 0xff000000; continue; }
    let v = (frame.floor + col[x] * 0.5 - lo) * scale;
    px[x] = palette[v < 0 ? 0 : v > 255 ? 255 : v | 0];
  }
  fctx.putImageData(row, 0, 0);
}
function xOf(hz, w) { return (hz - view.lo) / (view.hi - view.lo) * w; }
function drawSpectrum() {
  const w = spec.width, h = spec.height, ratio = window.devicePixelRatio || 1;
  if (!w || !h) return;
  const [lo, hi] = dbRange();
  sctx.fillStyle = '#0a0d12';
  sctx.fillRect(0, 0, w, h);
  sctx.font = `${11 * ratio}px ui-monospace, monospace`;
  sctx.lineWidth = 1;
  // the grid: dB lines, frequency lines
  sctx.strokeStyle = '#1c232d'; sctx.fillStyle = '#6b7685';
  for (let db = Math.ceil(lo / 10) * 10; db <= hi; db += 10) {
    const y = h - (db - lo) / (hi - lo) * h;
    sctx.beginPath(); sctx.moveTo(0, y); sctx.lineTo(w, y); sctx.stroke();
    sctx.fillText(db + ' dBFS', 4, y - 3);
  }
  if (view.hi > view.lo) {
    const span = view.hi - view.lo, raw = span / 8, mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw);
    const digits = Math.max(0, Math.min(6, 6 - Math.floor(Math.log10(step))));
    for (let f = Math.ceil(view.lo / step) * step; f < view.hi; f += step) {
      const x = xOf(f, w);
      sctx.beginPath(); sctx.moveTo(x, 0); sctx.lineTo(x, h); sctx.stroke();
      sctx.fillText((f / 1e6).toFixed(digits), x + 3, h - 4);
    }
  }
  if (frame) {
    const trace = (bytes, colour, fill) => {
      const col = columns(bytes, frame, w);
      sctx.beginPath();
      let open = false;
      for (let x = 0; x < w; x++) {
        if (!col[x]) { open = false; continue; }
        const y = h - (frame.floor + col[x] * 0.5 - lo) / (hi - lo) * h;
        if (open) sctx.lineTo(x, y); else sctx.moveTo(x, y);
        open = true;
      }
      sctx.strokeStyle = colour; sctx.stroke();
      if (fill) { sctx.lineTo(w, h); sctx.lineTo(0, h); sctx.fillStyle = fill; sctx.fill(); }
    };
    if ($('peak').checked) trace(frame.peak, '#7a5d2a');
    trace(frame.mean, '#3fb6d3', 'rgba(63,182,211,0.12)');
  }
  if (band) {   // the receiver's centre
    const x = xOf(band.lo_hz, w);
    sctx.strokeStyle = '#39424e'; sctx.setLineDash([4, 4]);
    sctx.beginPath(); sctx.moveTo(x, 0); sctx.lineTo(x, h); sctx.stroke(); sctx.setLineDash([]);
  }
  if (demod.hz && (demod.on || $('dfreq').value)) {   // the listening channel
    const half = (demod.bandwidth || 10000) / 2;
    let a = demod.hz - half, b = demod.hz + half;
    if (demod.mode === 'usb') { a = demod.hz; b = demod.hz + 2 * half; }
    if (demod.mode === 'lsb') { a = demod.hz - 2 * half; b = demod.hz; }
    const xa = xOf(a, w), xb = Math.max(xOf(b, w), xa + 1);
    sctx.fillStyle = demod.on ? 'rgba(217,161,58,0.28)' : 'rgba(140,150,165,0.2)';
    sctx.fillRect(xa, 0, xb - xa, h);
    sctx.strokeStyle = demod.on ? '#d9a13a' : '#8b96a5';
    const x = xOf(demod.hz, w);
    sctx.beginPath(); sctx.moveTo(x, 0); sctx.lineTo(x, h); sctx.stroke();
  }
}
// the mouse on the plot
let drag = null;
function hzAt(e) {
  const box = $('plot').getBoundingClientRect();
  return view.lo + (view.hi - view.lo) * (e.clientX - box.left) / box.width;
}
function clampView() {
  if (!band) return;
  const lo = band.lo_hz - band.sample_rate / 2, hi = band.lo_hz + band.sample_rate / 2;
  let span = Math.min(view.hi - view.lo, hi - lo);
  if (span < 2000) span = 2000;
  if (view.lo < lo) view.lo = lo;
  if (view.lo + span > hi) view.lo = hi - span;
  view.hi = view.lo + span;
}
$('plot').addEventListener('wheel', (e) => {
  e.preventDefault();
  if (!band) return;
  const at = hzAt(e), k = e.deltaY > 0 ? 1.3 : 1 / 1.3;
  view.lo = at - (at - view.lo) * k; view.hi = at + (view.hi - at) * k;
  clampView(); drawSpectrum();
}, { passive: false });
$('plot').addEventListener('pointerdown', (e) => { drag = { x: e.clientX, lo: view.lo, hi: view.hi, moved: false }; $('plot').setPointerCapture(e.pointerId); });
$('plot').addEventListener('pointermove', (e) => {
  if (band) {
    const hz = hzAt(e);
    let text = (hz / 1e6).toFixed(6) + ' MHz';
    if (frame) {
      const i = Math.floor((hz - (frame.center - frame.rate / 2)) / (frame.rate / frame.bins));
      if (i >= 0 && i < frame.bins) text += '\n' + (frame.floor + frame.mean[i] * 0.5).toFixed(1) + ' dBFS';
    }
    $('readout').textContent = text;
  }
  if (!drag) return;
  const box = $('plot').getBoundingClientRect(), dx = e.clientX - drag.x;
  if (Math.abs(dx) > 4) drag.moved = true;
  if (drag.moved) {
    const shift = -dx / box.width * (drag.hi - drag.lo);
    view.lo = drag.lo + shift; view.hi = drag.hi + shift;
    clampView(); drawSpectrum();
  }
});
let clickTimer = null;
$('plot').addEventListener('pointerup', (e) => {
  const d = drag;
  drag = null;
  if (!d || d.moved || !band) return;
  const hz = hzAt(e);
  clearTimeout(clickTimer);
  clickTimer = setTimeout(() => listenAt(hz), 250);   // unless a second click makes it a double click
});
$('plot').addEventListener('dblclick', (e) => { clearTimeout(clickTimer); if (band) tune(hzAt(e)); });
$('unzoom').addEventListener('click', () => { resetView(); drawSpectrum(); });
['dbmin', 'dbmax', 'peak'].forEach((id) => $(id).addEventListener('input', () => { localStorage.setItem(id, id === 'peak' ? $(id).checked : $(id).value); drawSpectrum(); }));

// ---- the demodulator and its audio ----
let actx = null, gainNode = null, playAt = 0, lastGaps = 0, heardGaps = 0, underruns = 0;
function audioOn() { return !!actx && actx.state === 'running'; }
function startAudio() {
  if (!actx) {
    actx = new (window.AudioContext || window.webkitAudioContext)();
    gainNode = actx.createGain();
    gainNode.connect(actx.destination);
    setVolume();
  }
  if (actx.state !== 'running') actx.resume().then(watch);
}
function setVolume() { if (gainNode) gainNode.gain.value = Math.pow($('volume').value / 100, 2) * 2; }
$('volume').addEventListener('input', setVolume);
function onAudio(buf) {
  const d = new DataView(buf);
  const n = d.getUint16(2, true), gaps = d.getUint32(8, true), level = d.getFloat32(12, true);
  $('level').style.width = Math.max(0, Math.min(100, (level + 80) * 1.25)) + '%';
  if (gaps !== lastGaps) { heardGaps += gaps > lastGaps ? gaps - lastGaps : 0; lastGaps = gaps; }
  if (!audioOn() || !n) return;
  const rate = (status && status.demod && status.demod.audio_hz) || 31250;
  const pcm = new Int16Array(buf, 16, n), out = actx.createBuffer(1, n, rate), ch = out.getChannelData(0);
  for (let i = 0; i < n; i++) ch[i] = pcm[i] / 32768;
  const src = actx.createBufferSource();
  src.buffer = out; src.connect(gainNode);
  const now = actx.currentTime;
  if (playAt < now + 0.02) { if (playAt) underruns++; playAt = now + 0.15; }   // (re)build a little reserve
  else if (playAt > now + 0.8) playAt = now + 0.15;                             // never run far behind the air
  src.start(playAt);
  playAt += n / rate;
}
function defaultBandwidth(mode) { return { am: 10000, nfm: 12500, wfm: 200000, usb: 2800, lsb: 2800 }[mode] || 0; }
async function setDemod(change) {
  const next = Object.assign({ mode: demod.mode, hz: demod.hz, bandwidth: demod.bandwidth }, change);
  if (!next.hz && band) next.hz = band.lo_hz + band.sample_rate / 8;
  const on = next.mode !== 'off';
  if (on) startAudio();
  const args = { on, hz: next.hz };
  if (on) { args.mode = next.mode; args.bandwidth = next.bandwidth || 0; }
  demod.on = on; demod.mode = next.mode;
  await run('demod', args);
  playAt = 0;
  watch();
}
function listenAt(hz) {
  setValue($('dfreq'), mhz(hz, 6));
  $('dfreq').value = mhz(hz, 6);
  setDemod({ hz: Math.round(hz) });
}
document.querySelectorAll('[data-mode]').forEach((b) => b.addEventListener('click', () => {
  const mode = b.dataset.mode;
  setDemod({ mode, bandwidth: defaultBandwidth(mode) });
}));
$('dfreq').addEventListener('change', () => setDemod({ hz: Math.round(parseFloat($('dfreq').value) * 1e6) }));
$('dbw').addEventListener('change', () => setDemod({ bandwidth: +$('dbw').value }));
document.querySelectorAll('[data-dstep]').forEach((b) => b.addEventListener('click', () => demod.hz && listenAt(demod.hz + +b.dataset.dstep)));

function onStats(s) {
  const cpu = $('cpu');
  while (cpu.childElementCount < s.cpu.length) { const d = document.createElement('div'); d.innerHTML = '<i></i><b></b>'; cpu.append(d); }
  // The kernel's per-core figures sample at the tick and miss threads the tick itself wakes: the
  // unit's own threads say exactly what they took, each on the core it is pinned to.
  const helper = s.demod.running ? s.demod.helper_cpu : 0, two = band && band.sample_rate > 160e6;
  const own = [two ? helper / 2 : 0, s.spectrum.cpu + (two ? helper / 2 : helper), s.demod.running ? s.demod.cpu : 0, 0];
  s.cpu.forEach((v, i) => {
    const load = Math.min(100, Math.max(v, Math.round((own[i] || 0) * 100)));
    cpu.children[i].firstChild.style.height = load + '%';
    cpu.children[i].lastChild.textContent = `${tr('core')} ${i}: ${load}%`;
  });
  $('sysstats').textContent = `${tr('stream')} ${s.stream_msps.toFixed(1)} Msps · ${s.spectrum.fps.toFixed(1)} ${tr('frames')} · FFT ${s.spectrum.fft_ms.toFixed(2)} ms × ${s.spectrum.per_frame} (${tr('core')} ${(s.spectrum.cpu * 100).toFixed(0)}%)`;
  const d = s.demod;
  $('dstats').textContent = d.running
    ? `${tr('realtime')} ${(d.realtime * 100).toFixed(1)}% · ${tr('gaps')} ${d.gaps} · ${tr('dropped')} ${d.skipped} · ${tr('lag')} ${d.lag_ms.toFixed(0)} ms · ${tr('core')} ${(d.cpu * 100).toFixed(0)}%${d.helper_cpu > 0.005 ? ' + ' + (d.helper_cpu * 100).toFixed(0) + '%' : ''} · ${tr('level')} ${d.level_db.toFixed(0)} dBFS` + (audioOn() ? '' : ' · 🔇')
    : (demod.on ? '' : tr('clickaudio'));
  $('dstats').style.color = d.running && d.realtime < 0.999 ? 'var(--warn)' : '';
}

// ---- GPS and the EFR32 ----
function onParts(parts) {
  if (!parts) return;
  const line = (p, key) => p.note ? p.note
    : `${tr('nowstate')}: ${p[key] === 'on' ? tr('on') : tr('offw')} · ${tr('atstart')}: ${p.start === 'on' ? tr('on') : tr('offw')} · ${tr('port')}: ${p.port === 'on' ? tr('on') : tr('offw')}`;
  for (const [name, key, state, note] of [['gps', 'gps', 'gpsstate', 'gpsnote'], ['efr32', 'efr32', 'efrstate', 'efrnote']]) {
    const p = parts[name] || {};
    $(state).textContent = line(p, key);
    // what start-up will do differs from what this boot has: only a restart brings the port (or takes it)
    const pending = !p.note && p.start !== undefined && p.start !== p.port;
    needRestart[name] = pending;
    let text = '';
    if (pending) text = tr('needrestart');
    else if (!p.note && p.port !== 'on') text = tr(name === 'gps' ? 'gpsoffnote' : 'efroffnote');
    $(note).textContent = text;
    $(note).classList.toggle('hidden', !text);
    $(note).parentElement.querySelector('.restart').classList.toggle('hidden', !pending);
  }
}
async function part(button, name, action) {
  const r = await busy(button, name, { action, keep: true });
  if (r) onParts(r.parts);
}
$('gpson').addEventListener('click', () => part($('gpson'), 'gps', 'on'));
$('gpsoff').addEventListener('click', () => part($('gpsoff'), 'gps', 'off'));
$('efron').addEventListener('click', () => part($('efron'), 'efr32', 'on'));
$('efroff').addEventListener('click', () => part($('efroff'), 'efr32', 'off'));
document.querySelectorAll('.restart').forEach((b) => b.addEventListener('click', () => { if (confirm(tr('confirmrestart'))) run('restart'); }));
$('efrid').addEventListener('click', async () => {
  $('efrdata').innerHTML = '';
  const r = await busy($('efrid'), 'efr32_identify');
  if (r && r.efr32) kv($('efrdata'), Object.entries(r.efr32));
});
function kv(table, rows) {
  table.innerHTML = '';
  for (const [k, v] of rows) {
    const trw = table.insertRow();
    trw.insertCell().textContent = k;
    trw.insertCell().textContent = v;
  }
}
function onGps(g) {
  const p = g.position;
  const rows = [[tr('fix'), g.fix === 'none' ? tr('nofix') : g.fix]];
  if (p) rows.push([tr('latitude'), p.lat.toFixed(6) + '°'], [tr('longitude'), p.lon.toFixed(6) + '°'], [tr('altitude'), p.altitude_m.toFixed(1) + ' m'], [tr('speed'), p.speed_kmh.toFixed(1) + ' km/h']);
  rows.push([tr('time'), (g.date ? g.date + ' ' : '') + g.time], [tr('satsused'), `${g.used} / ${g.satellites.length}`], ['HDOP / PDOP / VDOP', `${g.hdop.toFixed(1)} / ${g.pdop.toFixed(1)} / ${g.vdop.toFixed(1)}`], [tr('sentences'), `${g.sentences} (${g.bad} ✗)`]);
  if (g.note) rows.push(['', g.note]);
  kv($('gpsdata'), rows);
  const c = $('sky'), x = c.getContext('2d'), R = 135, cx = 150, cy = 150;
  x.clearRect(0, 0, 300, 300);
  x.strokeStyle = '#39424e'; x.fillStyle = '#8b96a5'; x.font = '11px sans-serif';
  for (const el of [0, 30, 60]) { x.beginPath(); x.arc(cx, cy, R * (90 - el) / 90, 0, 2 * Math.PI); x.stroke(); }
  x.beginPath(); x.moveTo(cx - R, cy); x.lineTo(cx + R, cy); x.moveTo(cx, cy - R); x.lineTo(cx, cy + R); x.stroke();
  x.fillText('N', cx - 4, cy - R + 12);
  const colours = { P: '#3fb6d3', L: '#d9534f', A: '#d9a13a', B: '#b07cd8', Q: '#6fdc9c', N: '#8b96a5' };
  $('sats').innerHTML = '';
  for (const s of g.satellites) {
    const r = R * (90 - s.elevation) / 90, a = s.azimuth * Math.PI / 180;
    const px = cx + r * Math.sin(a), py = cy - r * Math.cos(a);
    x.fillStyle = colours[s.system] || '#8b96a5';
    x.globalAlpha = s.used ? 1 : 0.45;
    x.beginPath(); x.arc(px, py, 4 + Math.max(0, s.snr) / 10, 0, 2 * Math.PI); x.fill();
    x.globalAlpha = 1; x.fillStyle = '#d7dde5';
    x.fillText(s.system + s.prn, px + 7, py + 4);
    const bar = document.createElement('div');
    bar.style.height = Math.max(2, Math.min(100, s.snr * 2)) + '%';
    bar.title = `${s.system}${s.prn}: ${s.snr} dB-Hz`;
    if (s.used) bar.className = 'used';
    $('sats').append(bar);
  }
}

// ---- occupancy ----
$('occ').addEventListener('click', async () => {
  const r = await busy($('occ'), 'occupancy', { seconds: 1 });
  if (!r || !r.occupancy) return;
  const o = r.occupancy, c = $('occplot'), x = c.getContext('2d'), w = c.width, h = c.height;
  const bins = o.bins.filter((b) => b.in_band);
  x.fillStyle = '#0a0d12'; x.fillRect(0, 0, w, h);
  bins.forEach((b, i) => {
    const bw = w / bins.length;
    x.fillStyle = '#2d5f73'; x.fillRect(i * bw, h - b.busy * h, bw - 1, b.busy * h);
    x.fillStyle = '#d9534f'; x.fillRect(i * bw, h - b.strong * h, bw - 1, b.strong * h);
  });
  $('occnote').textContent = `${o.snapshots} × · ${(o.bin_hz / 1e6).toFixed(2)} MHz/bin · peak ${o.peak_dbfs === null ? '–' : o.peak_dbfs + ' dBFS'}`;
});

// ---- start ----
['lo', 'dfreq', 'dbw'].forEach((id) => {
  $(id).addEventListener('focus', () => editing.add(id));
  $(id).addEventListener('blur', () => editing.delete(id));
});
document.querySelectorAll('details').forEach((d) => d.addEventListener('toggle', watch));
document.addEventListener('visibilitychange', watch);
$('lang').addEventListener('change', () => { lang = $('lang').value; localStorage.setItem('lang', lang); applyLanguage(); if (status) onStatus(status); run('parts').then((r) => r && onParts(r.parts)); });
window.addEventListener('resize', resize);
for (const id of ['dbmin', 'dbmax']) if (localStorage.getItem(id)) $(id).value = localStorage.getItem(id);
if (localStorage.getItem('peak')) $('peak').checked = localStorage.getItem('peak') === 'true';
makePalette();
applyLanguage();
resize();
connect();
