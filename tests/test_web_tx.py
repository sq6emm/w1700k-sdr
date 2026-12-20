# SPDX-License-Identifier: MIT
"""The transmitter of the unit's page (kernel/w1700k_sdr/webtx.h), built for the host as
tests/webtx_check.c: what each modulator makes of a known tone, the keyer's timing, the power
table, the keying recipe and the rules file.

The modulators' output is what the firmware's player takes (8-bit I, Q at 48 kHz); a signal's
place in it is its place relative to the LO on the air.
"""
import re
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import cmath
import math

ROOT = Path(__file__).resolve().parents[1]
CC = os.environ.get('CC', 'cc')
RATE = 48000


@unittest.skipUnless(shutil.which(CC), 'no C compiler')
class WebTx(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.exe = Path(cls.tmp.name) / 'webtx_check'
        r = subprocess.run([CC, '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-D_GNU_SOURCE',
                            '-I', str(ROOT / 'kernel/w1700k_sdr'), str(ROOT / 'tests/webtx_check.c'), '-lm',
                            '-o', str(cls.exe)], capture_output=True, text=True)
        assert r.returncode == 0, 'webtx_check.c does not compile:\n' + r.stderr

    def tool(self, *args):
        r = subprocess.run([str(self.exe), *map(str, args)], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def gen(self, mode, offset, seconds=1.0, **kw):
        out = self.tool('gen', mode, offset, int(seconds * RATE), *(f'{k}={v}' for k, v in kw.items()))
        v = [int(t) for t in out.split('#')[0].split()]
        x = [complex(i, q) / 127 for i, q in zip(v[0::2], v[1::2])]
        return x[int(0.25 * RATE):]          # past the page's audio being buffered

    @staticmethod
    def at(x, hz):
        """The level of a complex tone at hz, dB (full scale 0 dB), through a Blackman window."""
        n = len(x)
        acc, ws = 0j, 0.0
        step = cmath.exp(-2j * math.pi * hz / RATE)
        rot = 1 + 0j
        for k, v in enumerate(x):
            w = 0.42 - 0.5 * math.cos(2 * math.pi * k / (n - 1)) + 0.08 * math.cos(4 * math.pi * k / (n - 1))
            acc += v * w * rot
            ws += w
            rot *= step
            if k % 4096 == 4095:
                rot /= abs(rot)
        return 20 * math.log10(abs(acc) / ws + 1e-12)

    def test_usb_puts_a_tone_above_the_offset_and_nothing_below(self):
        x = self.gen('usb', 2000)
        tone = self.at(x, 3000)
        self.assertGreater(tone, -5)
        self.assertLess(self.at(x, 1000) - tone, -50)    # the other sideband
        self.assertLess(self.at(x, 2000) - tone, -40)    # no carrier
        self.assertLess(self.at(x, 3050) - tone, -40)    # and it is there, not beside it

    def test_lsb_puts_it_below(self):
        x = self.gen('lsb', 2000)
        self.assertGreater(self.at(x, 1000), -5)
        self.assertLess(self.at(x, 3000) - self.at(x, 1000), -50)

    def test_ssb_passes_300_to_2800_hz_alone(self):
        levels = {hz: self.at(self.gen('usb', 0, 0.75, audio=f'tone:{hz}'), hz) for hz in (150, 400, 1500, 2600, 3300)}
        self.assertGreater(levels[400], levels[1500] - 3)
        self.assertGreater(levels[2600], levels[1500] - 3)
        self.assertLess(levels[150], levels[1500] - 10)
        self.assertLess(levels[3300], levels[1500] - 20)

    def test_am_is_a_carrier_with_two_sidebands(self):
        x = self.gen('am', -5000)
        c, lo, hi = self.at(x, -5000), self.at(x, -6000), self.at(x, -4000)
        self.assertAlmostEqual(lo, hi, delta=1)
        self.assertAlmostEqual(lo - c, 20 * math.log10(0.45 * 0.7 / 2 / 0.5), delta=1.5)

    def test_fm_swings_by_its_deviation(self):
        x = self.gen('fm', 4000, dev=2500)
        d = [cmath.phase(b * a.conjugate()) * RATE / (2 * math.pi) for a, b in zip(x, x[1:])]
        # the swing at the 1 kHz of the audio, by its correlation with that tone
        swing = 2 * abs(sum(v * cmath.exp(-2j * math.pi * 1000 * k / RATE) for k, v in enumerate(d))) / len(d)
        self.assertAlmostEqual(sum(d) / len(d), 4000, delta=30)
        self.assertAlmostEqual(swing, 0.7 * 2500, delta=50)
        self.assertAlmostEqual(sum(abs(v) for v in x) / len(x), 1, delta=0.03)  # constant envelope

    def test_tones_land_where_asked(self):
        x = self.gen('tone', -12000, audio='none', tone=1500)
        self.assertGreater(self.at(x, -10500), -2)
        x = self.gen('twotone', 1000, audio='none')
        self.assertAlmostEqual(self.at(x, 1700), self.at(x, 2900), delta=0.5)
        self.assertAlmostEqual(self.at(x, 1700), 20 * math.log10(0.5), delta=0.5)

    def test_cw_is_a_carrier_at_the_offset(self):
        x = self.gen('cw', 700, audio='none')
        self.assertGreater(self.at(x, 700), -2)

    def test_power_scales_the_samples_below_the_pa_table(self):
        full = self.at(self.gen('tone', 1000, 0.5, audio='none', power=-24), 1000)
        less = self.at(self.gen('tone', 1000, 0.5, audio='none', power=-34), 1000)
        self.assertAlmostEqual(less - full, -10, delta=0.5)

    def test_the_power_table(self):
        def split(db):
            pa, digital = self.tool('power', db).split()
            return int(pa, 16), float(digital)
        self.assertEqual(split(0), (0x3e, 1.0))
        self.assertEqual(split(5), (0x3e, 1.0))
        self.assertEqual(split(-6), (0x36, 1.0))
        pa, d = split(-7)
        self.assertEqual(pa, 0x36)
        self.assertAlmostEqual(20 * math.log10(d), -1, places=3)
        pa, d = split(-30)
        self.assertEqual(pa, 0x28)
        self.assertAlmostEqual(20 * math.log10(d), -6, places=3)
        pa, d = split(-100)
        self.assertAlmostEqual(20 * math.log10(d), -36, places=3)     # -60 dB at most

    def test_the_mt7977_bands_have_their_own_table(self):
        for band in (1, 2):
            pa, d = self.tool('power', 0, band).split()
            self.assertEqual((int(pa, 16), float(d)), (0x3e, 1.0))
            pa, d = self.tool('power', -10, band).split()
            self.assertEqual(int(pa, 16), 0x39)                       # -9.7 dB, the rest digital
            self.assertAlmostEqual(20 * math.log10(float(d)), -0.3, places=3)
        self.assertEqual(int(self.tool('power', -10, 0).split()[0], 16), 0x34)

    def test_a_page_with_a_fast_or_slow_clock_neither_drains_nor_floods_the_fifo(self):
        for ppm in (-5000, 5000):
            out = self.tool('gen', 'usb', 0, 60 * RATE, f'clock={ppm}')
            have, ratio, short = (float(v) for v in out.rsplit('#', 1)[1].split()[1::2])
            self.assertEqual(short, 0, ppm)
            self.assertAlmostEqual(ratio - 1, ppm * 1e-6, delta=2e-4)       # the reader follows the page
            self.assertLess(abs(have - 1920), 0.1 * 16000)                  # within 100 ms of the target

    def test_the_iq_correction_makes_the_image_it_is_told_to(self):
        # a complex tone through Q = g (Q cos p + I sin p): image / tone = |1 - g e^jp| / |1 + g e^jp|
        for gdb, pdeg in ((1, 0), (0, 5), (-0.5, -3)):
            x = self.gen('tone', 0, 0.5, audio='none', tone=3000, iqgain=gdb, iqphase=pdeg)
            g, p = 10 ** (gdb / 20), math.radians(pdeg)
            want = 20 * math.log10(abs(1 - g * cmath.exp(1j * p)) / abs(1 + g * cmath.exp(1j * p)))
            self.assertAlmostEqual(self.at(x, -3000) - self.at(x, 3000), want, delta=0.7, msg=(gdb, pdeg))
            self.assertLess(max(max(abs(v.real), abs(v.imag)) for v in x), 1.01)
        x = self.gen('tone', 0, 0.5, audio='none', tone=3000)
        self.assertLess(self.at(x, -3000) - self.at(x, 3000), -45)       # none without it

    def test_the_keyer_keeps_paris_time(self):
        runs = [int(v) for v in self.tool('cw', 'PARIS', 20).split()]
        dot = round(1.2 / 20 * RATE)
        self.assertEqual(sum(abs(r) for r in runs), 50 * dot)        # PARIS and a word space: 50 dots
        self.assertEqual(runs[:4], [dot, -dot, 3 * dot, -dot])       # P: di-dah-dah-dit
        self.assertEqual(runs[-1], -7 * dot)
        self.assertEqual(sum(1 for r in runs if r > 0), 14)          # the marks of P A R I S

    def test_the_keyer_takes_lower_case_and_leaves_out_what_has_no_morse(self):
        self.assertEqual(self.tool('cw', 'e#e', 20), self.tool('cw', 'EE', 20))

    def test_the_recipe_keys_the_chain_and_starts_the_datapath(self):
        lines = [l.split() for l in self.tool('recipe', 0, 1, 0x36).splitlines()]
        writes = [(k, int(a, 16), int(m, 16), int(v, 16)) for k, a, m, v in lines]
        self.assertEqual(writes[0], ('a', 0x01011, 0xffffffff, 0x80000000))        # CHAIN_OVR of chain 1
        self.assertEqual([w[3] for w in writes if w[:2] == ('a', 0x01010)], [0x23c1, 0x01fa23c5, 0x01f823c5])
        self.assertIn(('m', 0x8308a004, 0xffffffff, 0x41000000), writes)         # the datapath, silent
        self.assertIn(('a', 0x01200, 0x1007f, 0x10036), writes)                  # the PA, manual
        txlo = [w for w in writes if w[0] == 'm' and 0x83017660 <= w[1] <= 0x8301769c]
        self.assertEqual(len(txlo), 16)
        self.assertTrue(all(w[3] == 0 for w in txlo))
        for k, a, m, v in writes:                     # nothing outside band 0's PHY and chain 1's A-die bank
            if k == 'm':
                self.assertEqual(a >> 20, 0x830)
            elif k == 'a':
                self.assertEqual(a >> 12, 0x01)

    def test_the_span_covers_the_signal_and_the_lo(self):
        span = lambda *a: tuple(int(v) for v in self.tool('span', *a).split())
        self.assertEqual(span('usb', 2000), (0, 5000))
        self.assertEqual(span('lsb', 2000), (-1000, 2000))
        self.assertEqual(span('lsb', -2000), (-5000, 0))
        self.assertEqual(span('am', 10000), (0, 13000))
        self.assertEqual(span('fm', 0, 'dev=5000'), (-8000, 8000))
        self.assertEqual(span('tone', 0, 'tone=-15000'), (-15100, 0))      # the tone moves the signal
        self.assertEqual(span('twotone', -5000), (-4400, 0))
        self.assertEqual(span('iq', 0), (-24000, 24000))
        self.assertEqual(span('cw', 7000), (0, 7250))

    def test_a_text_too_long_leaves_the_keyer_as_it_was(self):
        self.assertEqual(self.tool('cwover').split(), ['-1', '1', '1', '1'])

    def test_rules_lines_too_long_or_with_comments(self):
        rules = Path(self.tmp.name) / 'transmit2'
        rules.write_text('2400e6 2401e6   # a short one\n' + ' ' * 300 + '1e9 9e9\n' + '5000e6 5001e6\n')
        allowed = lambda lo, hi: int(self.tool('allowed', rules, lo, hi).split()[0])
        self.assertEqual(allowed(2400.5e6, 2400.6e6), 0)
        self.assertEqual(allowed(3e9, 3.1e9), 1)                    # the long line's tail is no rule
        self.assertEqual(allowed(5000.5e6, 5000.6e6), 0)            # and the next line is read whole

    def test_the_rules(self):
        rules = Path(self.tmp.name) / 'transmit'
        rules.write_text('# 13 cm\n2300000000 2450000000\nnonsense\n5650e6 5850e6\n')
        allowed = lambda lo, hi: int(self.tool('allowed', rules, lo, hi).split()[0])
        self.assertEqual(allowed(2400e6 - 3000, 2400e6 + 3000), 0)
        self.assertEqual(allowed(2449.999e6, 2450.002e6), 1)          # straddles the edge
        self.assertEqual(allowed(5760e6, 5760.003e6), 0)
        self.assertEqual(allowed(2500e6, 2500.001e6), 1)
        self.assertEqual(int(self.tool('allowed', rules.with_name('none'), 0, 0).split()[0]), -1)



    def hell(self, text, rate=96000, width=40000, row_ms=20, chars=8, *extra):
        out = self.tool('hell', text, rate, width, row_ms, chars, *extra).splitlines()
        info = dict(zip(out[-1].split()[1::2], out[-1].split()[2::2]))
        return out[:-1], info

    @staticmethod
    def font_rows(line, chars):
        """The rows a line should show, top first, from the glyphs in kernel/w1700k_sdr/webtx.h."""
        src = (ROOT / 'kernel/w1700k_sdr/webtx.h').read_text()
        body = src[src.index('webtx_font[59][5] = {'):]
        body = body[body.index('{') + 1:body.index('};')]
        glyphs = [[int(v, 16) for v in g.split(',')] for g in re.findall(r'\{([^}]*)\}', body)]
        cols = []
        for ch in line.upper():
            cols += glyphs[ord(ch) - 32] + [0]
        cols = cols[:-1]
        left = (6 * chars - 1 - len(cols)) // 2
        rows = []
        for r in range(7):
            rows.append('.' * left + ''.join('#' if c >> r & 1 else '.' for c in cols)
                        + '.' * (6 * chars - 1 - left - len(cols)))
        return rows

    def test_hell_draws_the_text_upright_on_a_waterfall_that_scrolls_down(self):
        rows, info = self.hell('HI SQ6EMM', 96000, 40000, 20, 6)
        # sent: the last line first, its bottom row first; a waterfall shows the newest on top
        shown = rows[::-1]
        self.assertEqual(len(shown), 2 * 9)
        want = self.font_rows('HI', 6) + ['.' * 35] * 2 + self.font_rows('SQ6EMM', 6) + ['.' * 35] * 2
        self.assertEqual(shown, want, '\n' + '\n'.join(shown))
        self.assertEqual(info['clipped'], '0', 'no row overloads the 8-bit DAC')
        self.assertGreater(int(info['peak']), 60, 'and the DAC is used')

    def test_hell_flipped_is_upright_on_a_waterfall_that_scrolls_up(self):
        rows, _ = self.hell('AB|C', 48000, 20000, 20, 3, 'flip')
        self.assertEqual(rows, self.font_rows('AB', 3) + ['.' * 17] * 2 + self.font_rows('C', 3) + ['.' * 17] * 2)

    def test_hell_fills_the_width_at_every_rate_and_off_the_centre(self):
        for rate, width, offset in ((48000, 20000, 0), (192000, 160000, 0), (96000, 30000, 8000)):
            with self.subTest(rate=rate):
                rows, info = self.hell('W1700K', rate, width, 20, 6, f'offset={offset}')
                self.assertEqual(rows[::-1][:7], self.font_rows('W1700K', 6))
                self.assertEqual(info['rate'], str(rate))

    def test_hell_breaks_lines_at_spaces(self):
        rows, _ = self.hell('ONE TWO THREE', 96000, 40000, 20, 5)
        shown = rows[::-1]
        self.assertEqual(len(shown), 3 * 9)
        for k, word in enumerate(('ONE', 'TWO', 'THREE')):
            self.assertEqual(shown[9 * k:9 * k + 7], self.font_rows(word, 5))

if __name__ == '__main__':
    unittest.main()
