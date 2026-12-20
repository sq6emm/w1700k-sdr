# SPDX-License-Identifier: MIT
"""The transmit sample player (firmware/stream/txp.h), built for the host as tests/txp_check.c and
run against a model of the probe page and of a chain's TX LO-leakage words.

What is held: the player plays the ring's samples at its period, stepping linearly from one to the
next and landing on each; it writes nothing but TX LO-leakage words, and only with the guard's
transmit refusals lifted; it plays the null when the ring runs dry and when it is stopped, and goes
on from where the host's read index says.
"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CC = os.environ.get('CC', 'cc')
AI, AQ = 0x83017660, 0x83017680


def s8(v):
    v &= 0xFF
    return v - 256 if v > 127 else v


@unittest.skipUnless(shutil.which(CC), 'no C compiler')
class Player(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.exe = Path(cls.tmp.name) / 'txp_check'
        subprocess.run([CC, '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-I', str(ROOT / 'include'),
                        '-I', str(ROOT / 'firmware/stream'), str(ROOT / 'tests/txp_check.c'), '-o', str(cls.exe)],
                       check=True)

    def run_player(self, *args):
        r = subprocess.run([str(self.exe), *args], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        writes, states, end = [], [], None
        for line in r.stdout.splitlines():
            w = line.split()
            if w[0] == 'w':
                writes.append((int(w[1]), int(w[2], 16), int(w[3], 16)))
            elif w[0] == 'state':
                states.append(int(w[1]))
            elif w[0] == 'end':
                end = dict(zip(('state', 'rd', 'underruns', 'late', 'ctl'), (int(x, 0) for x in w[1:])))
        return writes, states, end

    @staticmethod
    def pairs(writes):
        """(time, I, Q) for each I write followed by its Q write; the replicated bytes checked."""
        out = []
        for (t, a, v), (t2, a2, v2) in zip(writes[0::2], writes[1::2]):
            assert a == AI and a2 == AQ and v == (v & 0xFF) * 0x01010101 and v2 == (v2 & 0xFF) * 0x01010101
            out.append((t, s8(v), s8(v2)))
        return out

    def test_it_steps_from_sample_to_sample_and_lands_on_each(self):
        writes, states, end = self.run_player('samples=8', 'steps=2000', 'sub=2', 'period=4000')
        p = self.pairs(writes)
        # four steps a sample, 1000 cycles apart; from 0 to sample 0 (0, 0), then to (1, -1), ...
        landed = [(i, q) for _, i, q in p[3:32:4]]
        self.assertEqual(landed, [(k, -k) for k in range(8)])
        self.assertEqual([i for _, i, _ in p[4:8]], [0, 1, 1, 1])  # 0.25, 0.5 (rounded up), 0.75, 1
        # a step is due each 1000 cycles from the start (the first is played on the call after it)
        gaps = {b[0] - a[0] for a, b in zip(p[1:32], p[2:32])}
        self.assertEqual(gaps, {1000})
        self.assertEqual(states[0], 1)
        self.assertEqual(end['rd'], 8)

    def test_a_dry_ring_plays_the_null_and_counts_once(self):
        writes, states, end = self.run_player('samples=4', 'zero=0x05fd', 'steps=3000')
        p = self.pairs(writes)
        self.assertEqual(p[-1][1:], (-3, 5))           # zero: I = 0xfd (-3), Q = 0x05
        self.assertEqual(end['underruns'], 1)
        self.assertEqual(end['state'], 2)
        self.assertIn(2, states)

    def test_it_takes_up_again_when_the_host_writes_more(self):
        writes, states, end = self.run_player('samples=4', 'steps=4000', 'feed@2500=6')
        self.assertEqual(end['rd'], 10)
        self.assertEqual(states[-1], 2)                # dry again at the end
        self.assertEqual(states.count(1), 2)           # running, starved, running, starved
        self.assertEqual(end['underruns'], 2)

    def test_it_goes_on_from_the_hosts_read_index(self):
        writes, _, end = self.run_player('rd=100', 'samples=2', 'steps=1200')
        landed = [(i, q) for _, i, q in self.pairs(writes)[3:8:4]]
        self.assertEqual(landed, [(100, -100), (101, -101)])
        self.assertEqual(end['rd'], 102)

    def test_stopping_writes_the_null_and_ends(self):
        writes, states, end = self.run_player('samples=500', 'zero=0x0102', 'steps=3000', 'stop@1500')
        p = self.pairs(writes)
        self.assertEqual(p[-1][1:], (2, 1))
        self.assertEqual(end['state'], 0)
        self.assertLess(end['rd'], 500)

    def test_every_word_of_a_run_is_written(self):
        writes, _, _ = self.run_player('words=8', 'samples=2', 'steps=700')
        first = writes[:16]
        self.assertEqual([a for _, a, _ in first[0::2]], [AI + 4 * k for k in range(8)])
        self.assertEqual([a for _, a, _ in first[1::2]], [AQ + 4 * k for k in range(8)])

    def test_it_refuses_without_the_transmit_unlock(self):
        writes, states, end = self.run_player('unlock=NONE', 'steps=1000')
        self.assertEqual(writes, [])
        self.assertEqual(end['state'], 3)
        self.assertEqual(end['ctl'], 0)

    def test_the_full_unlock_will_do_too(self):
        writes, _, end = self.run_player('unlock=UNLK', 'samples=2', 'steps=1000')
        self.assertTrue(writes)
        self.assertNotEqual(end['state'], 3)

    def test_it_refuses_words_that_are_not_tx_lo_leakage_words(self):
        for args in (['ai=0x83017650'], ['aq=0x820176a0'], ['ai=0x83317660'], ['words=9'],
                     ['ai=0x83017698', 'words=3'], ['sub=5'], ['period=100']):
            writes, _, end = self.run_player('steps=1000', *args)
            self.assertEqual(writes, [], args)
            self.assertEqual(end['state'], 3, args)

    def test_a_loop_plays_its_first_samples_round_and_round_without_the_host(self):
        # WR is never advanced: the ring's first 5 samples, over and over, and never starved
        writes, states, end = self.run_player('loop=5', 'samples=0', 'sub=0', 'period=1000', 'steps=1000')
        p = self.pairs(writes)
        self.assertEqual([(i, q) for _, i, q in p[:12]], [(k % 5, -(k % 5)) for k in range(12)])
        self.assertEqual(end['state'], 1)
        self.assertEqual(end['underruns'], 0)
        self.assertGreater(end['rd'], 12)

    def test_a_loop_longer_than_the_ring_is_refused(self):
        writes, _, end = self.run_player('loop=0x2000', 'steps=1000')
        self.assertEqual(writes, [])
        self.assertEqual(end['state'], 3)

    def test_a_held_up_player_counts_it_and_goes_on(self):
        writes, _, end = self.run_player('samples=100', 'steps=3000', 'late@1000=100000')
        self.assertEqual(end['late'], 1)
        self.assertEqual(end['state'], 1)


if __name__ == '__main__':
    unittest.main()
