// SPDX-License-Identifier: MIT
// The transmitter on the unit's page (kernel/w1700k_sdr/web.c, webtx.h): keying, the microphone,
// an I/Q file, the CW key and keyer. Uses app.js's send/run/log/status/band/view/xOf.
'use strict';

const TX_AUDIO_RATE = 16000, TX_RATE = 48000;
const txs = {
  mode: localStorage.getItem('txmode') || 'usb',
  state: null,          // the unit's last tx record
  keyed: false,
  busy: false,          // a key or unkey request on its way
  mic: null,            // { ctx, stream, src, node }
  iq: null,             // { data: Int16Array, pos, timer, t0, sent }
  side: null,           // { ctx, osc, gain }
  keyDown: false,
};

function txVoice() { return ['usb', 'lsb', 'am', 'fm'].includes(txs.mode); }

function txShowMode() {
  document.querySelectorAll('[data-txmode]').forEach((b) => b.classList.toggle('sel', b.dataset.txmode === txs.mode));
  const show = (sel, on) => document.querySelectorAll(sel).forEach((e) => e.classList.toggle('hidden', !on));
  show('.tx-voice', txVoice());
  show('.tx-fm', txs.mode === 'fm');
  show('.tx-tone', txs.mode === 'tone');
  show('.tx-iq', txs.mode === 'iq');
  show('.tx-netiq', txs.mode === 'iq' && $('netiq').checked);
  show('.tx-cw', txs.mode === 'cw');
  show('.tx-hell', txs.mode === 'hell');
  show('.tx-hellwide', txs.mode === 'hell' && $('hellwide').checked);
}

function txLo() { return band ? band.lo_hz : (txs.state ? txs.state.lo_hz : 0); }

function txSettings() {
  return Object.assign({
    mode: txs.mode,
    offset: +$('txoffset').value || 0,
    power: +$('txpower').value,
    mic_gain: +$('txmic').value,
    fm_dev: +$('txdev').value || 2500,
    tone: +$('txtone').value || 1000,
    dither: $('txdither').checked,
    iq_gain: +$('txiqg').value,
    iq_phase: +$('txiqp').value,
  }, txs.mode === 'hell' ? txHell() : {});
}

// HELL's text and layout: taken while unkeyed, laid out at keying
function txHell() {
  const rate = +$('hellrate').value, width = Math.min(+$('hellwidth').value || 40000, 0.9 * rate);
  return {
    hell_text: $('helltext').value, hell_rate: rate, hell_width: width,
    hell_row_ms: +$('hellrow').value || 150, hell_chars: +$('hellchars').value || 8,
    hell_repeat: $('hellrepeat').checked, hell_flip: $('hellflip').checked,
  };
}
function txHellInfo() {
  const h = txHell(), cols = 6 * h.hell_chars - 1, words = h.hell_text.trim() ? h.hell_text.split('|').length : 0;
  const lines = Math.max(words, Math.ceil(h.hell_text.replace(/\|/g, '').length / h.hell_chars));
  $('hellinfo').textContent = `${(h.hell_width / cols).toFixed(0)} Hz a column · about ${(lines * 9 * h.hell_row_ms / 1000).toFixed(0)} s`;
}

function txLabels() {
  $('txpowerv').textContent = $('txpower').value + ' dB';
  $('txiqgv').textContent = (+$('txiqg').value).toFixed(2) + ' dB';
  $('txiqpv').textContent = (+$('txiqp').value).toFixed(1) + '°';
  $('txmicv').textContent = ($('txmic').value > 0 ? '+' : '') + $('txmic').value + ' dB';
  const lo = txLo();
  if (lo && document.activeElement !== $('txfreq')) $('txfreq').value = ((lo + (+$('txoffset').value || 0)) / 1e6).toFixed(6);
}

// ---- the microphone: 16-bit mono at 16 kHz, in frames of <= 2000 samples ----
async function micStart() {
  if (txs.mic) return true;
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    log('Transmitter: this browser gives the page no microphone (it needs https and a recent browser)', true);
    return false;
  }
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false, channelCount: 1 },
    });
  } catch (e) {
    log('Transmitter: the microphone: ' + e.message, true);
    return false;
  }
  const ctx = new (window.AudioContext || window.webkitAudioContext)();
  const src = ctx.createMediaStreamSource(stream);
  const node = ctx.createScriptProcessor(1024, 1, 1);
  // anti-alias: two biquad low-passes at 6.5 kHz, then linear interpolation down to 16 kHz
  const lp1 = ctx.createBiquadFilter(), lp2 = ctx.createBiquadFilter();
  lp1.type = lp2.type = 'lowpass';
  lp1.frequency.value = lp2.frequency.value = 6500;
  lp1.Q.value = 0.54; lp2.Q.value = 1.31;
  const step = ctx.sampleRate / TX_AUDIO_RATE;
  let pos = 0, last = 0, peak = 0;
  node.onaudioprocess = (e) => {
    const x = e.inputBuffer.getChannelData(0);
    e.outputBuffer.getChannelData(0).fill(0);
    const out = [];
    // pos: where the next output sample falls, in input samples from this block's start (may be < 0)
    while (pos < x.length) {
      const i = Math.floor(pos), f = pos - i;
      const a = i < 0 ? last : x[i], b = i + 1 < x.length ? x[i + 1] : x[x.length - 1];
      const v = a + (b - a) * f;
      out.push(v);
      if (Math.abs(v) > peak) peak = Math.abs(v);
      pos += step;
    }
    pos -= x.length;
    last = x[x.length - 1];
    txs.micPeak = Math.max(txs.micPeak || 0, peak); peak = 0;
    if (!txs.keyed || !ws || ws.readyState !== 1) return;
    for (let k = 0; k < out.length; k += 2000) {
      const n = Math.min(2000, out.length - k), buf = new ArrayBuffer(2 + 2 * n), head = new Uint8Array(buf, 0, 2);
      const s = new Int16Array(buf, 2, n);
      head[0] = 1;
      for (let j = 0; j < n; j++) s[j] = Math.max(-32768, Math.min(32767, Math.round(out[k + j] * 32767)));
      ws.send(buf);
    }
  };
  src.connect(lp1); lp1.connect(lp2); lp2.connect(node); node.connect(ctx.destination);
  txs.mic = { ctx, stream, src, node };
  return true;
}

function micStop() {
  if (!txs.mic) return;
  try { txs.mic.node.disconnect(); txs.mic.src.disconnect(); } catch (e) { /* gone */ }
  txs.mic.stream.getTracks().forEach((t) => t.stop());
  txs.mic.ctx.close();
  txs.mic = null;
}

// ---- an I/Q file: WAV, 2 channels, 16 bits, 48 kHz; sent 150 ms ahead of real time ----
async function iqLoad(file) {
  const b = await file.arrayBuffer(), d = new DataView(b);
  if (d.getUint32(0, false) !== 0x52494646 || d.getUint32(8, false) !== 0x57415645) throw new Error('not a WAV file');
  let at = 12, fmt = null, data = null;
  while (at + 8 <= b.byteLength) {
    const id = d.getUint32(at, false), len = d.getUint32(at + 4, true);
    if (id === 0x666d7420) fmt = { ch: d.getUint16(at + 10, true), rate: d.getUint32(at + 12, true), bits: d.getUint16(at + 22, true) };
    if (id === 0x64617461) data = { at: at + 8, len: Math.min(len, b.byteLength - at - 8) };
    at += 8 + len + (len & 1);
  }
  if (!fmt || !data) throw new Error('no fmt or data chunk');
  if (fmt.ch !== 2 || fmt.bits !== 16 || fmt.rate !== TX_RATE) throw new Error(`it is ${fmt.ch} ch, ${fmt.bits} bit, ${fmt.rate} Hz; wanted 2, 16, 48000`);
  if (data.len < 4 * 480) throw new Error('it holds less than 10 ms of I/Q');
  return new Int16Array(b.slice(data.at, data.at + (data.len & ~3)));
}

function iqStart() {
  if (!txs.iqData) { log('Transmitter: choose an I/Q file first', true); return false; }
  const it = { pos: 0, t0: performance.now(), sent: 0 };
  it.timer = setInterval(() => {
    if (!txs.keyed || !ws || ws.readyState !== 1) return;
    const due = (performance.now() - it.t0) / 1000 * TX_RATE + 0.15 * TX_RATE;
    while (it.sent < due) {
      const pairs = Math.min(1023, (txs.iqData.length - it.pos) / 2);
      if (pairs <= 0) {
        if (!$('txloop').checked) { txOff('the I/Q file ended'); return; }
        it.pos = 0;
        continue;
      }
      const buf = new ArrayBuffer(2 + 4 * pairs);
      new Uint8Array(buf, 0, 2)[0] = 2;
      new Int16Array(buf, 2, 2 * pairs).set(txs.iqData.subarray(it.pos, it.pos + 2 * pairs));
      ws.send(buf);
      it.pos += 2 * pairs;
      it.sent += pairs;
    }
  }, 20);
  txs.iq = it;
  return true;
}

function iqStop() {
  if (txs.iq) clearInterval(txs.iq.timer);
  txs.iq = null;
}

// ---- the CW key and its sidetone ----
function sidetone(on) {
  if (!$('txside').checked) on = false;
  if (on && !txs.side) {
    const ctx = new (window.AudioContext || window.webkitAudioContext)(), osc = ctx.createOscillator(), gain = ctx.createGain();
    osc.frequency.value = 700; gain.gain.value = 0;
    osc.connect(gain); gain.connect(ctx.destination); osc.start();
    txs.side = { ctx, osc, gain };
  }
  if (txs.side) txs.side.gain.gain.setTargetAtTime(on ? 0.15 : 0, txs.side.ctx.currentTime, 0.003);
}

function cwKey(down) {
  if (txs.keyDown === down) return;
  txs.keyDown = down;
  $('cwkey').classList.toggle('sel', down);
  sidetone(down && txs.keyed);
  if (ws && ws.readyState === 1) ws.send(JSON.stringify({ op: 'cw', key: down }));
}

// ---- keying ----
async function txOn() {
  if (txs.busy || txs.keyed) return;
  if (txs.state && !txs.state.allowed) { log('Transmitter: off on this unit (see the note in its panel)', true); return; }
  if (txVoice() && !(await micStart())) return;
  if (txs.mode === 'iq' && $('netiq').checked) return txStream();
  if (txs.mode === 'iq' && !txs.iqData) { log('Transmitter: choose an I/Q file first', true); return; }
  if (txs.mode === 'hell' && $('hellwide').checked) return txHop();
  txs.busy = true;
  txs.keyed = true;           // the microphone streams from now: the server takes it once keyed
  txShowButton('Keying…');
  if (txs.mode === 'iq') iqStart();
  const r = await run('tx', Object.assign({ on: true }, txSettings()));
  txs.busy = false;
  if (!r) { txs.keyed = false; micStop(); iqStop(); txShowButton(); return; }
  log('Transmitter: on the air at ' + $('txfreq').value + ' MHz');
  txShowButton();
}

// HELL across the whole band: the other 5/6 GHz chip hops (kernel/w1700k_sdr/web.c tx_hop); the
// request returns when the text is sent or the transmission is stopped
async function txHop() {
  if (!band || band.band === 0) { log('Transmitter: the whole-band HELL needs the receiver on 5 or 6 GHz', true); return; }
  const h = txHell(), rate = band.sample_rate;
  const width = Math.min(+$('hellwidemhz').value * 1e6 || 30e6, rate * 0.9);
  txs.keyed = true; txShowButton();
  if (!$('fallpeak').checked) { $('fallpeak').checked = true; localStorage.setItem('fallpeak', true); }  // the hops show in the peaks
  // ~35 FFTs a frame at 10 frames/s: every hop of a row lands in each frame; 2 s rows: square letters
  if (+$('fps').value > 10) { $('fps').value = '10'; run('spectrum', { fps: 10 }, true); }
  log(`Transmitter: HELL across ${(width / 1e6).toFixed(1)} MHz from band ${band.band === 1 ? 2 : 1}`);
  const r = await run('txhop', {
    band: band.band === 1 ? 2 : 1, center_hz: band.lo_hz, width_hz: width, text: h.hell_text, chars: h.hell_chars,
    row_ms: +$('hellrow').value >= 500 ? +$('hellrow').value : 2000, fill: 8, power: +$('txpower').value,
    repeat: h.hell_repeat,
  });
  txs.keyed = false; txShowButton();
  if (r) log('Transmitter: the whole-band HELL ended');
}

// I/Q from the network (kernel/w1700k_sdr/web.c tx_stream): key a carrier, wait for the chain's
// check, then the request runs until the stream ends (the data stops, or Stop unkeys)
async function txStream() {
  if (!band || band.band !== 0) { log('Transmitter: the network I/Q is 2.4 GHz only (DSP core 0)', true); return; }
  txs.busy = true; txs.keyed = true;
  txShowButton('Keying…');
  const r = await run('tx', { on: true, mode: 'tone', tone: 1000, offset: 0, power: +$('txpower').value });
  if (!r) { txs.busy = false; txs.keyed = false; txShowButton(); return; }
  for (let i = 0; i < 80 && !(txs.state && txs.state.keyed && txs.state.verified); i++) {
    if (!txs.keyed) { txs.busy = false; return; }
    await new Promise((ok) => setTimeout(ok, 250));
  }
  txs.busy = false;
  if (!txs.state || !txs.state.verified) { log('Transmitter: the chain\'s check did not finish', true); txOff('no check'); return; }
  txShowButton();
  const rate = +$('netrate').value, port = +$('netport').value || 5555;
  log(`Transmitter: waiting for I/Q on UDP port ${port}, ${rate / 1e6} MS/s ${$('netfmt').value}`);
  const s = await run('txstream', { rate, port, format: $('netfmt').value, skew_ns: +$('netskew').value });
  txs.keyed = false; txShowButton();
  if (s) log('Transmitter: the network I/Q ended');
}

async function txOff(why) {
  const was = txs.keyed;
  txs.keyed = false;
  cwKey(false);
  micStop();
  iqStop();
  txShowButton();
  if (was) await run('tx', { on: false, why: why || 'the page unkeyed' }, true);
}

function txShowButton(text) {
  const b = $('txon');
  b.textContent = text || (txs.keyed ? 'Stop transmitting' : 'Transmit');
  b.classList.toggle('live', txs.keyed);
}

// a setting changed: the server takes it at once (txset), or with the PA (tx) for the power
function txChanged(e) {
  txLabels();
  if (e && e.target && e.target.id === 'txpower') { if (txs.keyed) run('tx', { power: +$('txpower').value }); return; }
  run('txset', txSettings(), true);
}

// ---- what the unit says ----
window.txStats = (t) => {
  txs.state = t;
  $('txrules').textContent = t.allowed ? 'Allowed: ' + t.ranges.replace(/\[(\d+),(\d+)\]/g, (m, a, b) => `${(a / 1e6).toFixed(3)}–${(b / 1e6).toFixed(3)} MHz`).replace(/MHz,/g, 'MHz, ')
    : 'Off on this unit: /etc/w1700k/transmit lists where it may transmit ("LOW_HZ HIGH_HZ" a line).';
  $('txon').disabled = !t.allowed;
  if (txs.keyed && !t.keyed && !txs.busy) {   // the unit unkeyed by itself
    txs.keyed = false; micStop(); iqStop(); txShowButton();
  }
  const parts = [];
  if (t.keyed) {
    parts.push(t.checking ? 'checking the chain…' : `ON AIR ${(t.secs).toFixed(0)} s / ${t.limit_s.toFixed(0)} s`);
    if (t.stream && t.stream.on) parts.push(`network I/Q ${(t.stream.rate / 1e6).toFixed(2)} MS/s` + (t.stream.from ? ` from ${t.stream.from}, ${(t.stream.rx / 1e6).toFixed(0)} MB, starved ${t.stream.under}, lost ${t.stream.drops}` : `, waiting on UDP port ${t.stream.port}`));
    else if (t.hell && t.hell.hopping) parts.push(`HELL across ${(t.hell.lo / 1e6).toFixed(1)}–${(t.hell.hi / 1e6).toFixed(1)} MHz from band ${t.band}, ${t.hell.hops_s} hops/s`);
    else parts.push(`${t.mode.toUpperCase()} ${((t.lo_hz + t.offset_hz) / 1e6).toFixed(6)} MHz`);
    parts.push(`${t.power_db.toFixed(0)} dB (PA ${t.pa.toString(16)})`);
    if (t.verified) parts.push(`carrier null ${(t.null_db - t.carrier_db).toFixed(0)} dBc`);
    if (txVoice() || t.mode === 'iq') parts.push(`buffer ${t.fifo_ms.toFixed(0)} ms`);
    if (txVoice() && Math.abs(t.rate_ppm || 0) >= 100) parts.push(`audio clock ${t.rate_ppm > 0 ? '+' : ''}${(t.rate_ppm / 1e4).toFixed(2)} %`);
    if (t.short) parts.push(`input gaps ${t.short}`);
    if (t.underruns) parts.push(`player starved ${t.underruns}`);
    if ((t.mode === 'hell' || t.hell.hopping) && t.hell) parts.push(`HELL row ${t.hell.sent}/${t.hell.rows}, ${t.hell.left_s.toFixed(0)} s left`);
  } else if (t.why) parts.push('last: ' + t.why);
  $('txstate').textContent = parts.join(' · ');
  const peak = Math.max(t.peak || 0, txVoice() ? (txs.micPeak || 0) * Math.pow(10, $('txmic').value / 20) : 0);
  $('txlevel').style.width = Math.min(100, peak * 100) + '%';
  $('txlevel').style.background = peak >= 0.99 ? 'var(--bad)' : '';
  txs.micPeak = 0;
  txLabels();
};

window.txEvent = (m) => {
  if (m.keyed === false && m.why) log('Transmitter: off: ' + m.why, !/page unkeyed/.test(m.why));
  if (m.keyed === false && txs.keyed && !txs.busy) { txs.keyed = false; micStop(); iqStop(); txShowButton(); }
};

// the TX frequency on the spectrum: a red line, a band for the voice modes
window.txDraw = (ctx, w, h) => {
  const lo = txLo();
  if (!lo || !view.hi) return;
  const f = lo + (+$('txoffset').value || 0), x = xOf(f, w);
  const hw = txs.mode === 'hell' ? txHell().hell_width / 2 : 0;
  const width = { usb: [0, 2800], lsb: [-2800, 0], am: [-3000, 3000], fm: [-5500, 5500], twotone: [700, 1900], hell: [-hw, hw] }[txs.mode];
  ctx.fillStyle = txs.keyed ? 'rgba(217,83,79,0.25)' : 'rgba(217,83,79,0.10)';
  if (width) { const a = xOf(f + width[0], w), b = xOf(f + width[1], w); ctx.fillRect(Math.min(a, b), 0, Math.max(2, Math.abs(b - a)), h); }
  ctx.strokeStyle = txs.keyed ? '#ff5a52' : 'rgba(217,83,79,0.6)';
  ctx.setLineDash([2, 3]);
  ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke(); ctx.setLineDash([]);
};

// ---- the controls ----
document.querySelectorAll('[data-txmode]').forEach((b) => b.addEventListener('click', () => {
  if (txs.keyed && b.dataset.txmode !== txs.mode && (txVoice() !== ['usb', 'lsb', 'am', 'fm'].includes(b.dataset.txmode)
      || ['iq', 'hell'].includes(txs.mode) || ['iq', 'hell'].includes(b.dataset.txmode))) {
    log('Transmitter: stop transmitting to change to that mode', true);
    return;
  }
  txs.mode = b.dataset.txmode;
  localStorage.setItem('txmode', txs.mode);
  txShowMode();
  run('txset', { mode: txs.mode }, true);
}));
$('txon').addEventListener('click', () => (txs.keyed ? txOff() : txOn()));
// the balance live while a slider moves (txset is not queued behind the radio)
['txiqg', 'txiqp'].forEach((id) => $(id).addEventListener('input', () => {
  if (txs.keyed) run('txset', { iq_gain: +$('txiqg').value, iq_phase: +$('txiqp').value }, true);
}));
$('txiqreset').addEventListener('click', () => {
  $('txiqg').value = 0; $('txiqp').value = 0; txLabels(); txChanged();
});
['txoffset', 'txmic', 'txdev', 'txtone', 'txdither', 'txpower', 'txiqg', 'txiqp'].forEach((id) => {
  $(id).addEventListener('change', txChanged);
  if ($(id).type === 'range') $(id).addEventListener('input', txLabels);
});
$('txfreq').addEventListener('change', () => {
  const f = Math.round(+$('txfreq').value * 1e6), lo = txLo();
  if (!f) return;
  if (lo && Math.abs(f - lo) <= 20000) {
    $('txoffset').value = f - lo;
    txChanged();
  } else {
    // out of the offset's reach: the receiver (and so the transmitter's LO, one synthesizer) moves
    // near it, the signal kept off its centre (the DC spike) by the keep-off offset
    const keep = Math.max(-15000, Math.min(15000, Math.round(+$('txkeepoff').value || 0)));
    $('txoffset').value = keep;
    if (txs.keyed) log('Transmitter: retuning the radio unkeys it', true);
    tune(f - keep).then(() => { txChanged(); });
  }
});
$('txfile').addEventListener('change', async () => {
  const f = $('txfile').files[0];
  if (!f) return;
  try { txs.iqData = await iqLoad(f); log(`Transmitter: ${f.name}, ${(txs.iqData.length / 2 / TX_RATE).toFixed(1)} s of I/Q`); }
  catch (e) { txs.iqData = null; log('Transmitter: ' + f.name + ': ' + e.message, true); }
});
$('cwkey').addEventListener('pointerdown', (e) => { e.preventDefault(); cwKey(true); });
['pointerup', 'pointerleave', 'pointercancel'].forEach((ev) => $('cwkey').addEventListener(ev, () => cwKey(false)));
document.addEventListener('keydown', (e) => {
  if (e.key === '`' && txs.mode === 'cw' && !e.repeat && !['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName)) { e.preventDefault(); cwKey(true); }
});
document.addEventListener('keyup', (e) => { if (e.key === '`') cwKey(false); });
window.addEventListener('blur', () => cwKey(false));
$('cwsend').addEventListener('click', () => run('txset', { cw_text: $('cwtext').value, wpm: +$('cwwpm').value || 18, repeat: $('cwrepeat').checked }));
$('cwclear').addEventListener('click', () => run('txset', { cw_text: '' }));
window.addEventListener('beforeunload', () => { if (txs.keyed) txOff('the page closed'); });

txShowMode();
txShowButton();
txLabels();

['helltext', 'hellrate', 'hellwidth', 'hellrow', 'hellchars'].forEach((id) => $(id).addEventListener('input', txHellInfo));
$('hellwide').addEventListener('change', txShowMode);
$('netiq').addEventListener('change', txShowMode);
txHellInfo();
