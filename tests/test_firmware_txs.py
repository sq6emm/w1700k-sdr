# SPDX-License-Identifier: MIT
"""The transmit stream (firmware/stream/txs.h), built for the host as tests/txs_check.c and run
against a model of MCU_DMA0's RX ring 1, the probe page and a DSP core's counters.

What is held: it starts only with the guard's transmit refusals lifted and into the memory of a
DSP core that runs; its slots are where the web server asks (some in the DTCM, the rest in the
ITCM); the ring moves to them with its pointer reset; a slot goes back to the DMA only once the
player has played it, so the DMA never lands a packet on one still to be played and stops when they
are all full; short packets are counted; clearing CTL stops it.
"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CC = os.environ.get('CC', 'cc')
START = 'step=256'          # txs_step looks at CTL every 256 calls while off


@unittest.skipUnless(shutil.which(CC), 'no C compiler')
class Stream(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.exe = Path(cls.tmp.name) / 'txs_check'
        subprocess.run([CC, '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-I', str(ROOT / 'include'),
                        '-I', str(ROOT / 'firmware/stream'), str(ROOT / 'tests/txs_check.c'), '-o', str(cls.exe)],
                       check=True)

    def run_stream(self, *args, code=0):
        r = subprocess.run([str(self.exe), *args], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r.stdout.splitlines()

    @staticmethod
    def end(lines):
        state, filled, played, cidx, didx, short = map(int, lines[-1].split()[1:])
        return dict(state=state, filled=filled, played=played, cidx=cidx, didx=didx, short=short)

    def test_starts_with_its_slots_in_both_memories(self):
        lines = self.run_stream(START)
        self.assertIn('state 1', lines)
        self.assertIn('ring 0x90ff00 16 0', lines)
        bufs = [int(l.split()[2], 16) for l in lines if l.startswith('buf ')]
        self.assertEqual(bufs, [0x86205000 + 4096 * k for k in range(10)] + [0x86008000 + 4096 * k for k in range(6)])
        e = self.end(lines)
        self.assertEqual((e['cidx'], e['didx']), (15, 0))      # all but one slot the DMA's

    def test_refuses_without_the_unlock(self):
        lines = self.run_stream('unlock=NONE', START)
        self.assertIn('state 3', lines)
        self.assertFalse([l for l in lines if l.startswith('ring')])
        self.assertIn('state 1', self.run_stream('unlock=UNLK', START))

    def test_refuses_a_core_held_in_reset_or_off(self):
        self.assertIn('state 3', self.run_stream('reset=1', START))
        self.assertIn('state 3', self.run_stream('enable=6', START))
        self.assertIn('state 1', self.run_stream('enable=7', 'reset=6', START))

    def test_refuses_slots_outside_the_cores_memories(self):
        for bad in (['dst=0x86210000'], ['dst=0x8620f000', 'slots=2', 'slots2=0'],  # past the DTCM's end
                    ['dst2=0x8600f000'], ['dst=0x90b000'], ['dst=0x86c05000'],      # ITCM end, WM SRAM, no core 3
                    ['slots=12', 'slots2=6'], ['slots=1', 'slots2=0'], ['bytes=100']):
            with self.subTest(bad=bad):
                lines = self.run_stream(*bad, START)
                self.assertIn('state 3', lines)
                self.assertFalse([l for l in lines if l.startswith('ring')])

    def test_lands_in_order_and_hands_back_only_played_slots(self):
        lines = self.run_stream(START, 'land=15', 'step=1', 'land=1')
        self.assertEqual([l for l in lines if l.startswith('land')][:3],
                         ['land 0 0x86205000', 'land 1 0x86206000', 'land 2 0x86207000'])
        self.assertIn('land 10 0x86008000', lines)
        self.assertEqual(lines[-2], 'blocked')                      # 15 full, none played: the DMA waits
        e = self.end(lines)
        self.assertEqual((e['filled'], e['played']), (15, 0))

    def test_runs_on_as_the_player_plays(self):
        args = [START]
        for _ in range(40):                                         # 40 rounds of 5: 200 packets, 12 laps
            args += ['land=5', 'step=1', 'play=5', 'step=1']
        lines = self.run_stream(*args)
        self.assertNotIn('blocked', lines)
        e = self.end(lines)
        self.assertEqual((e['filled'], e['played'], e['short']), (200, 200, 0))

    def test_never_lands_on_a_slot_still_to_play(self):
        args = [START, 'land=15', 'step=1']
        for _ in range(30):                                         # the player one slot at a time, the DMA eager
            args += ['play=1', 'step=1', 'land=3', 'step=1']
        lines = self.run_stream(*args)                              # exit 9 on an overrun
        e = self.end(lines)
        self.assertEqual(e['filled'] - e['played'], 15)
        self.assertEqual(e['filled'], 45)

    def test_counts_short_packets(self):
        e = self.end(self.run_stream(START, 'land=2', 'short', 'land=1', 'step=1'))
        self.assertEqual((e['filled'], e['short']), (3, 1))

    def test_clearing_ctl_stops_it(self):
        lines = self.run_stream(START, 'land=3', 'step=1', 'stop', 'step=64')
        self.assertEqual(lines[-2], 'state 0')
        e = self.end(lines)
        self.assertEqual(e['cidx'], e['didx'])                      # nothing left to the DMA


if __name__ == '__main__':
    unittest.main()
