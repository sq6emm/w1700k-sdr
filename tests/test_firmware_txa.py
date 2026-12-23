# SPDX-License-Identifier: MIT
"""The frame stream (firmware/stream/txa.h) on the host: the PLE pages it writes, in txa_check.c's model of the registers."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
CC = shutil.which('gcc') or shutil.which('cc')


@unittest.skipUnless(CC, 'no host C compiler')
class FrameStream(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.exe = f'{cls.tmp.name}/txa'
        subprocess.run([CC, '-Wall', '-Wextra', '-Werror', '-O1', f'-I{ROOT}/include', f'-I{ROOT}/firmware', '-o', cls.exe,
                        str(ROOT / 'tests/txa_check.c')], check=True)

    def pages(self, frames, slots, per, len_, last, queue):
        words = [frames, slots, per, len_ | last << 16, 0, queue, 200, 0, 0, 0, 0x90000000, 0x90400000, 0x90800000, 0x90c00000]
        out = subprocess.run([self.exe, *map(str, words)], check=True, capture_output=True, text=True).stdout.splitlines()
        return [[int(x, 16) for x in line.split()] for line in out[:-1]], out[-1]

    def test_a_plain_frame_has_one_buffer_and_every_other_ppdu_its_own_tid(self):
        pages, end = self.pages(4, 6, 2, 3960, 1000, 0x03080003)
        self.assertEqual(end, 'state 2 queued 4')
        self.assertEqual([p[2 + 10] for p in pages], [0x90000000 + 4096 * k for k in range(4)])
        self.assertEqual([p[2 + 11] for p in pages], [0x8000 | 3960, 0x8000 | 1000] * 2)
        self.assertEqual([p[2 + 1] >> 21 & 7 for p in pages], [0, 0, 3, 3])
        self.assertEqual([p[2 + 3] >> 16 & 0xfff for p in pages], [0, 1, 0, 1])

    def test_an_amsdu_frame_has_four_buffers_in_four_slots(self):
        pages, end = self.pages(4, 16, 2, 16222, 10974, 0x83080003)
        self.assertEqual(end, 'state 2 queued 4')
        for k, p in enumerate(pages):
            total = 10974 if k & 1 else 16222
            w = p[2:]
            self.assertEqual([w[10], w[12], w[13], w[15]], [0x90000000 + 4096 * (4 * k + i) for i in range(4)])
            lens = [w[11] & 0xffff, w[11] >> 16, w[14] & 0xffff, w[14] >> 16]
            self.assertTrue(all(n & 0x8000 for n in lens))
            self.assertEqual(sum(n & 0xfff for n in lens), total)
            self.assertFalse(any((n & 0xfff) % 4 for n in lens[:3]))
            self.assertTrue(w[6] & 2)
            self.assertEqual(p[1], 0x80000000 | total + 30)

    def test_more_than_4096_slots_come_from_the_table(self):
        pages, end = self.pages(1030, 8192, 2, 16222, 16222, 0x83080003)
        self.assertEqual(end, 'state 2 queued 1030')
        self.assertEqual(pages[0][2 + 10], 0xc0000000)
        self.assertEqual(pages[1025][2 + 10], 0xc0000000 + (4 << 22) + 4096 * 4)

    def test_bad_sizes_are_refused(self):
        self.assertEqual(self.pages(4, 6, 2, 16222, 16222, 0x83080003)[1], 'state 3 queued 0')
        self.assertEqual(self.pages(4, 6, 2, 16222, 16222, 0x03080003)[1], 'state 3 queued 0')
        self.assertEqual(self.pages(4, 65536 + 8, 2, 16222, 16222, 0x83080003)[1], 'state 3 queued 0')


if __name__ == '__main__':
    unittest.main()
