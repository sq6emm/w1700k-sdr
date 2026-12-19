# SPDX-License-Identifier: MIT
"""The 1 GbE ports' LEDs (kernel/w1700k_sdr/port_leds.c, w1700k-port-leds).

Built here with the board's name and the network's sysfs directory read from files of the
test's own, and run with --dry-run, which prints each tick's LED states instead of driving
GPIO lines: what each port's LEDs show for a link or none, a slow link, and moving packets,
and that a board other than the W1700K has its lines left alone.
"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'kernel/w1700k_sdr/port_leds.c'
CC = os.environ.get('CC', 'cc')


@unittest.skipUnless(shutil.which(CC) and Path('/usr/include/linux/gpio.h').exists(), 'no C compiler or kernel headers')
class PortLeds(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.net = self.dir / 'net'
        self.board = self.dir / 'board'
        self.board.write_bytes(b'w1700k\0')
        self.program = self.dir / 'w1700k-port-leds'
        result = subprocess.run([CC, '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                                 f'-DBOARD_NAME="{self.board}"', f'-DNET_DIR="{self.net}"',
                                 str(SOURCE), '-o', str(self.program)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, 'port_leds.c does not compile:\n' + result.stderr)

    def port(self, name, carrier, speed, packets=0):
        directory = self.net / name
        (directory / 'statistics').mkdir(parents=True, exist_ok=True)
        (directory / 'carrier').write_text(f'{carrier}\n')
        speed_file = directory / 'speed'
        if speed is None:
            speed_file.unlink(missing_ok=True)       # the kernel refuses `speed` on a port that is down
        else:
            speed_file.write_text(f'{speed}\n')
        (directory / 'statistics/rx_packets').write_text(f'{packets}\n')
        (directory / 'statistics/tx_packets').write_text('0\n')

    def run_ticks(self, ticks=1, *extra):
        return subprocess.run([str(self.program), '--dry-run', '--interval', '10', '--ticks', str(ticks), *extra],
                              capture_output=True, text=True, timeout=10)

    def states(self, ticks=1):
        result = self.run_ticks(ticks)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.splitlines()

    def test_a_link_lights_both(self):
        self.port('lan3', 1, 1000)
        self.port('lan4', 0, None)
        self.assertEqual(self.states(), ['lan3 green=1 yellow=1 lan4 green=0 yellow=0'])

    def test_a_link_at_any_speed_lights_both(self):
        self.port('lan3', 0, None)
        self.port('lan4', 1, 100)
        self.assertEqual(self.states(), ['lan3 green=0 yellow=0 lan4 green=1 yellow=1'])

    def test_no_ports_at_all_leaves_everything_out(self):
        self.assertEqual(self.states(), ['lan3 green=0 yellow=0 lan4 green=0 yellow=0'])

    def test_moving_packets_blink_green(self):
        """The count is read once per tick; the source is changed between runs here, so the blink
        is seen as a port whose packets moved since the run's first tick."""
        self.port('lan3', 1, 1000, packets=5)
        self.port('lan4', 0, None)
        process = subprocess.Popen([str(self.program), '--dry-run', '--interval', '200', '--ticks', '4'],
                                   stdout=subprocess.PIPE, text=True)
        lines = [process.stdout.readline()]
        for count in (6, 7, 8):
            (self.net / 'lan3/statistics/rx_packets').write_text(f'{count}\n')
            lines.append(process.stdout.readline())
        process.wait(timeout=10)
        process.stdout.close()
        greens = [line.split()[1] for line in lines]
        self.assertEqual(greens[0], 'green=1')       # nothing to compare with yet
        self.assertIn('green=0', greens[1:])          # out on alternate ticks while packets move
        self.assertIn('green=1', greens[1:])

    def test_another_board_has_its_lines_left_alone(self):
        for name in (b'xr1710g\0', b'unknown\0'):
            with self.subTest(board=name):
                self.board.write_bytes(name)
                result = subprocess.run([str(self.program), '--chip', str(self.dir / 'no-such-chip')],
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 0)
                self.assertIn('is not a W1700K', result.stderr)
                self.assertNotIn('no-such-chip', result.stderr)

    def test_a_missing_chip_is_said(self):
        result = subprocess.run([str(self.program), '--chip', str(self.dir / 'no-such-chip')],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 1)
        self.assertIn('no-such-chip', result.stderr)

    def test_bad_arguments(self):
        for words in (['--interval', '0'], ['--ticks', 'x'], ['--what']):
            with self.subTest(words=words):
                self.assertEqual(self.run_ticks(1, *words).returncode, 2)


class Wiring(unittest.TestCase):
    def test_it_is_built_installed_and_started(self):
        self.assertIn('port_leds:w1700k-port-leds', (ROOT / 'platform/linux/Makefile').read_text())
        self.assertIn("'w1700k-port-leds'", (ROOT / 'platform/rootfs/build.py').read_text())
        self.assertIn('/usr/sbin/w1700k-port-leds', (ROOT / 'platform/rootfs/overlay/etc/init.d/rcS').read_text())


if __name__ == '__main__':
    unittest.main()
