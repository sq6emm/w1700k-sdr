# SPDX-License-Identifier: MIT
"""The signal processing of the unit's own web page (kernel/w1700k_sdr/webdsp.h, built for the
host as tests/web_check.c).

Bands are synthesised here as the radio's sample words, with known signals in them, and what
the unit would make of them is held to what was put in: the spectrum's levels and positions,
and each demodulator's audio from every sample of a band, at a frequency that lies off the
down-converter's grid.
"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CC = os.environ.get('CC', 'cc')


def build(directory):
    tool = Path(directory) / 'web_check'
    result = subprocess.run([CC, '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-D_GNU_SOURCE',
                             '-I', str(ROOT / 'kernel/w1700k_sdr'), str(ROOT / 'tests/web_check.c'), '-lm',
                             '-o', str(tool)], capture_output=True, text=True)
    assert result.returncode == 0, 'web_check.c does not compile:\n' + result.stderr
    return tool


@unittest.skipUnless(shutil.which(CC), 'no C compiler')
class WebDsp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.tool = build(cls.tmp.name)

    def run_tool(self, *args):
        result = subprocess.run([str(self.tool), *map(str, args)], capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def demod(self, mode, rate, offset, seconds, *parts):
        """{'audio': n, 'level': dBFS, 'rms': a, 'rest': Hz, 'probe': {Hz: amplitude}}"""
        out = {'probe': {}}
        for line in self.run_tool('demod', mode, rate, offset, seconds, *parts).splitlines():
            words = line.split()
            if words[0] == 'probe':
                out['probe'][int(words[1])] = float(words[2])
            elif words[0] == 'grid':
                out['grid'], out['rest'] = float(words[1]), float(words[3])
            else:
                out[words[0]] = float(words[1])
        return out

    def test_a_tone_is_where_it_is_and_as_strong_as_it_is(self):
        for size in (1024, 2048, 4096, 8192):
            words = self.run_tool('spectrum', size, 300, 0.5, 4).split()
            self.assertEqual(int(words[1]), size // 2 + 300, 'the LO is the middle bin, higher frequencies to its right')
            self.assertAlmostEqual(float(words[2]), -6.0, delta=0.5, msg='half of full scale is -6 dBFS')
            self.assertLess(float(words[5]), -95, 'the floor between signals stays far below')
        words = self.run_tool('spectrum', 4096, -1000, 0.01, 4).split()
        self.assertEqual(int(words[1]), 2048 - 1000)
        self.assertAlmostEqual(float(words[2]), -40.0, delta=0.5)

    def test_a_tone_between_two_bins_loses_little(self):
        words = self.run_tool('spectrum', 4096, 100.5, 0.5, 4).split()
        self.assertIn(int(words[1]), (2148, 2149))
        self.assertAlmostEqual(float(words[2]), -6.0 - 1.4, delta=0.5, msg="the Hann window's scalloping")

    def test_the_vector_code_and_its_plain_twin_agree(self):
        self.assertEqual(self.run_tool('twin'), 'mismatches 0\n')

    def test_am_gives_the_tone_on_the_carrier(self):
        got = self.demod('am', 40, 5003217, 0.25, 'am:5003217:0.3:1000:0.5', 'probe:1000', 'probe:2000')
        self.assertNotEqual(got['rest'], 0, 'the frequency is one the first step cannot realise by itself')
        self.assertAlmostEqual(got['audio'], 0.25 * 31250, delta=40, msg='31,250 audio samples a second')
        self.assertAlmostEqual(got['probe'][1000], 0.25, delta=0.03, msg='half the modulation depth')
        self.assertLess(got['probe'][2000], 0.005, 'no distortion to speak of')
        self.assertAlmostEqual(got['level'], -10.0, delta=1.0, msg="the channel's power: a carrier of 0.3, modulated")

    def test_narrow_fm_gives_the_tone_on_the_frequency(self):
        got = self.demod('nfm', 40, -7001234, 0.25, 'fm:-7001234:0.3:1000:3000', 'probe:1000', 'probe:3000')
        self.assertAlmostEqual(got['probe'][1000], 0.405, delta=0.04, msg='3 kHz of deviation')
        self.assertLess(got['probe'][3000], 0.01)
        half = self.demod('nfm', 40, -7001234, 0.25, 'fm:-7001234:0.3:1000:1500', 'probe:1000')
        self.assertAlmostEqual(half['probe'][1000] / got['probe'][1000], 0.5, delta=0.03, msg='linear in the deviation')

    def test_wide_fm_gives_the_tone_on_the_frequency(self):
        got = self.demod('wfm', 40, 12345678, 0.25, 'fm:12345678:0.3:1000:50000', 'probe:1000', 'probe:3000')
        self.assertAlmostEqual(got['probe'][1000], 0.48, delta=0.05, msg='50 kHz of 75 kHz deviation')
        self.assertLess(got['probe'][3000], 0.01)

    def test_each_sideband_hears_its_own_side_only(self):
        parts = ('tone:3001000:0.1', 'tone:2998500:0.1', 'probe:1000', 'probe:1500')
        usb = self.demod('usb', 40, 3000000, 0.25, *parts)
        lsb = self.demod('lsb', 40, 3000000, 0.25, *parts)
        self.assertGreater(usb['probe'][1000], 0.2, 'the tone 1 kHz above the carrier')
        self.assertLess(usb['probe'][1500], usb['probe'][1000] / 300, 'the one 1.5 kHz below is 50 dB down')
        self.assertGreater(lsb['probe'][1500], 0.2)
        self.assertLess(lsb['probe'][1000], lsb['probe'][1500] / 300)

    def test_cw_hears_a_carrier_on_the_frequency_as_its_pitch_and_keeps_its_neighbours_out(self):
        got = self.demod('cw', 40, 3000000, 0.3, 'tone:3000000:0.1', 'probe:700', 'probe:1300')
        self.assertGreater(got['probe'][700], 0.2, 'the carrier as a 700 Hz tone')
        near = self.demod('cw', 40, 3000000, 0.3, 'tone:3000000:0.1', 'tone:3000600:0.1', 'probe:700',
                          'probe:1300')
        self.assertLess(near['probe'][1300], near['probe'][700] / 100, 'a carrier 600 Hz up is 40 dB down')
        below = self.demod('cw', 40, 3000000, 0.3, 'tone:3000000:0.1', 'tone:2998600:0.1', 'probe:700', 'probe:2100')
        self.assertLess(below['probe'][2100], below['probe'][700] / 300, 'its image, 1.4 kHz down, 50 dB down')

    def test_every_sample_rate_leaves_at_the_same_rate(self):
        for rate in (80, 160, 320):
            with self.subTest(rate=rate):
                got = self.demod('nfm', rate, -11000321, 0.1, 'fm:-11000321:0.3:1000:3000', 'probe:1000')
                self.assertAlmostEqual(got['audio'], 0.1 * 31250, delta=40)
                self.assertAlmostEqual(got['probe'][1000], 0.405, delta=0.04)

    def test_what_lies_elsewhere_in_the_band_stays_out_of_the_channel(self):
        on = self.demod('am', 40, 5000000, 0.2, 'tone:5000000:0.5')['level']
        self.assertAlmostEqual(on, -6.0, delta=0.5, msg="the channel's level is the signal's, in dBFS")
        for name, hz, least in (('the next channel but a few', 5040000, 55),
                                ('one output rate away, which the last decimation folds', 5625000, 45),
                                ("an eighth of the sample rate away, which the mixer's sums fold", 10003000, 50),
                                ('the far side of the band', -14000000, 60)):
            with self.subTest(name):
                off = self.demod('am', 40, 5000000, 0.2, f'tone:{hz}:0.5')['level']
                self.assertLess(off, on - least)
        # A wide FM channel is a quarter of the output rate wide: the folds reach further into it.
        on = self.demod('wfm', 40, 12000000, 0.1, 'tone:12000000:0.5')['level']
        for hz, least in ((17100000, 30), (12625000, 45), (13250000, 60)):
            with self.subTest(wfm=hz):
                self.assertLess(self.demod('wfm', 40, 12000000, 0.1, f'tone:{hz}:0.5')['level'], on - least)


if __name__ == '__main__':
    unittest.main()
