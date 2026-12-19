# SPDX-License-Identifier: MIT
"""What the unit's own web page makes of the GPS receiver's sentences and of the EFR32's BGAPI
replies (kernel/w1700k_sdr/webgps.h, built for the host as tests/web_check.c)."""
import functools
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_web_dsp import CC, build


def nmea(body):
    return f'${body}*{functools.reduce(lambda a, c: a ^ ord(c), body, 0):02X}'


CYCLE = [
    'GNGGA,123519.000,5106.5400,N,01702.2800,E,1,09,0.9,120.5,M,40.0,M,,',
    'GNGSA,A,3,04,05,09,12,,,,,,,,,1.8,0.9,1.5,1',
    'GNGSA,A,3,65,71,,,,,,,,,,,1.8,0.9,1.5,2',
    'GPGSV,2,1,05,04,45,120,38,05,30,200,33,09,70,300,45,12,10,050,',
    'GPGSV,2,2,05,25,05,010,20',
    'GLGSV,1,1,02,65,50,090,30,71,20,180,25',
    'GNRMC,123519.000,A,5106.5400,N,01702.2800,E,10.0,84.4,191226,,,A',
]


@unittest.skipUnless(shutil.which(CC), 'no C compiler')
class WebGps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.tool = build(cls.tmp.name)

    def run_tool(self, *args):
        return subprocess.run([str(self.tool), *map(str, args)], capture_output=True, text=True, check=True,
                              timeout=20).stdout

    def gps(self, lines):
        path = Path(self.tmp.name) / 'nmea'
        path.write_text(''.join(line + '\r\n' for line in lines))
        return self.run_tool('gps', path).splitlines()

    def test_a_fix(self):
        got = self.gps([nmea(body) for body in CYCLE])
        self.assertEqual(got[0], 'sentences 7 bad 0')
        self.assertEqual(got[1], 'fix 3d quality 1 valid 1 used 9')
        self.assertEqual(got[2], 'position 51.109000 17.038000 120.5')
        self.assertEqual(got[3], 'time 123519.000 date 191226 speed 18.52 course 84.4')
        self.assertEqual(got[4], 'dop 1.80 0.90 1.50')
        sats = got[5:]
        self.assertEqual(sats, ['sat P4 el 45 az 120 snr 38 used 1', 'sat P5 el 30 az 200 snr 33 used 1',
                                'sat P9 el 70 az 300 snr 45 used 1', 'sat P12 el 10 az 50 snr -1 used 1',
                                'sat P25 el 5 az 10 snr 20 used 0', 'sat L65 el 50 az 90 snr 30 used 1',
                                'sat L71 el 20 az 180 snr 25 used 1'])

    def test_southern_and_western(self):
        got = self.gps([nmea('GPGGA,000001,3351.0000,S,07030.0000,W,1,04,2.0,10.0,M,,M,,')])
        self.assertEqual(got[2], 'position -33.850000 -70.500000 10.0')

    def test_no_fix_yet(self):
        got = self.gps([nmea('GNGGA,000001.000,,,,,0,00,99.9,,M,,M,,'), nmea('GNGSA,A,1,,,,,,,,,,,,,99.9,99.9,99.9,1'),
                        nmea('GNRMC,000001.000,V,,,,,,,060180,,,N')])
        self.assertEqual(got[1], 'fix none quality 0 valid 0 used 0')
        self.assertFalse(any(line.startswith('position') for line in got), 'no position is made up')

    def test_what_is_not_a_sentence_is_counted_and_left(self):
        good = nmea(CYCLE[0])
        got = self.gps([good, good[:-2] + '00', 'garbage', '$GNGGA,1,2*', good.replace('5106', '5107')])
        self.assertEqual(got[0], 'sentences 1 bad 4', 'a wrong checksum, noise, a cut line, an altered one')
        self.assertEqual(got[2], 'position 51.109000 17.038000 120.5')

    def test_a_systems_list_is_replaced_by_its_next(self):
        got = self.gps([nmea(body) for body in CYCLE] + [nmea('GPGSV,1,1,01,31,60,100,40')])
        sats = [line.split()[1] for line in got if line.startswith('sat')]
        self.assertEqual(sats, ['L65', 'L71', 'P31'], "GPS's satellites anew, GLONASS's kept")

    def test_bgapi(self):
        hello = bytes([0x20, 0x02, 0x01, 0x00, 0x00, 0x00])
        self.assertEqual(self.run_tool('bgapi', hello.hex()), '6 0x20 1 0\n')
        version = bytes([0x20, 18, 0x01, 0x1b, 0, 0, 7, 0, 1, 0, 2, 0, 0x2c, 0x01, 0x44, 0x33, 0x22, 0x11,
                         0xdd, 0xcc, 0xbb, 0xaa])
        self.assertEqual(self.run_tool('bgapi', version.hex()),
                         '22 0x20 1 27\nversion 7.1.2 build 300 bootloader 0x11223344 hash 0xaabbccdd\n')
        self.assertEqual(self.run_tool('bgapi', version[:10].hex()), 'more\n')
        self.assertEqual(self.run_tool('bgapi', b'\r\nOK'.hex()), 'bad\n', 'not BGAPI: another firmware talks there')
        boot = bytes([0xa0, 0x02, 0x01, 0x00, 0x01, 0x02])
        self.assertEqual(self.run_tool('bgapi', boot.hex()), '6 0xa0 1 0\n', 'an event')


if __name__ == '__main__':
    unittest.main()
