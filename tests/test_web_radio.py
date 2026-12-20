# SPDX-License-Identifier: MIT
"""The unit's own controller (kernel/w1700k_sdr/webradio.h), which does on the unit what
host/w1700k does from a host, against a model of our WM (tests/web_radio_check.c); the state
record it leaves, as the status LED reads it; and the firmware load it starts
(platform/rootfs/overlay/usr/sbin/w1700k-firmware-load), against stand-ins for the unit's tools.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SDR = ROOT / 'kernel/w1700k_sdr'
LOADER = ROOT / 'platform/rootfs/overlay/usr/sbin/w1700k-firmware-load'
CC = os.environ.get('CC', 'cc')


@unittest.skipUnless(shutil.which(CC), 'no C compiler')
class WebRadio(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.tool = os.path.join(cls.tmp.name, 'web_radio_check')
        cls.led = os.path.join(cls.tmp.name, 'led_check')
        for source, out in (('web_radio_check.c', cls.tool), ('led_check.c', cls.led)):
            subprocess.run([CC, '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-D_GNU_SOURCE', '-I', str(SDR),
                            str(ROOT / 'tests' / source), '-lm', '-o', out], check=True)

    def steps(self, *steps):
        """[(step line, [what the model was asked meanwhile])] for each step that reports."""
        out = subprocess.run([self.tool, *steps], capture_output=True, text=True, check=True, timeout=30).stdout
        got, seen = [], []
        for line in out.splitlines():
            if line.startswith('> '):
                got.append((line[2:], seen))
                seen = []
            elif 'raw ops' not in line and 'progress' not in line:
                seen.append(line.strip())
        return got

    def test_a_crystal_correction_tells_the_synthesizer_the_corrected_lo_and_the_page_the_true_one(self):
        got = self.steps('load:0', 'ppm:-3', 'tune:2400000000', 'state', 'ppm:0', 'tune:2400000000')
        line, seen = got[2]
        self.assertEqual(line, 'tune:2400000000 rc=0 refused=0 err=')
        hw = int(seen[0].split()[-1])
        self.assertAlmostEqual(hw, 2400000000 / (1 - 3e-6), delta=2)      # 7.2 kHz higher: the crystal is slow
        state = json.loads(got[3][0].partition(' ')[2])
        self.assertAlmostEqual(state['bands'][0]['lo_hz'], 2400000000, delta=2)
        self.assertEqual(got[5][1], ['wm: rf tune band 0 2400000000'])

    def test_a_load_brings_every_band_up_and_the_active_one_last(self):
        (line, seen), (eeprom, _), (state, _) = self.steps('load:2', 'eeprom', 'state')
        self.assertEqual(line, 'load:2 rc=0 refused=0 err=')
        self.assertEqual(seen[:11], [
            'unit: firmware loaded', 'wm: radio bringup 0 0',
            'wm: rf filter band 0 40', 'wm: radio setup band 0 lo 2442000000 rate 0', 'wm: radio capture 0 0',
            'wm: rf filter band 1 40', 'wm: radio setup band 1 lo 5250000000 rate 0', 'wm: radio capture 1 0',
            'wm: rf filter band 2 40', 'wm: radio setup band 2 lo 6105000000 rate 0', 'wm: radio capture 2 0'],
            'the filter before SETUP calibrates through it; the band to be captured last')
        self.assertEqual(seen[-2:], ['wm: radio select 2 0', 'wm: rf locks'])
        self.assertEqual(eeprom, 'eeprom wrong=0', "the unit's calibration, whole, in our WM's buffer")
        state = json.loads(state.partition(' ')[2])
        self.assertTrue(state['loaded'])
        self.assertEqual(state['band'], 2)
        self.assertEqual([b['ready'] for b in state['bands']], [True] * 3)
        self.assertEqual([b['sample_rate'] for b in state['bands']], [40_000_000] * 3,
                         'the rate every sample of which the unit can use by itself')

    def test_the_lock_span_is_found_and_then_kept_to(self):
        got = self.steps('lock:1:4700000000:7400000000', 'load', 'state', 'tune:7450000000', 'tune:7300000000', 'state')
        state = json.loads(got[1][0].partition(' ')[2])
        lo, hi = state['bands'][1]['lo_range_hz']
        self.assertTrue(4_700_000_000 <= lo <= 4_701_200_000, lo)
        self.assertTrue(7_398_800_000 <= hi <= 7_400_000_000, hi)
        self.assertEqual(state['bands'][0]['lo_range_hz'], [2_070_000_000, 2_750_000_000], 'a band that locks everywhere')
        self.assertEqual(state['bands'][1]['lo_hz'], 5_250_000_000, 'and the band is back where it was')
        line, seen = got[2]
        self.assertEqual(line, 'tune:7450000000 rc=-1 refused=1 err=band 1 locks 4701.0-7398.9 MHz on this unit')
        self.assertEqual(seen, [], 'refused before the radio heard of it')
        self.assertEqual(got[3], ('tune:7300000000 rc=0 refused=0 err=', ['wm: rf tune band 1 7300000000']))
        after = json.loads(got[4][0].partition(' ')[2])
        self.assertEqual(after['bands'][1]['lo_hz'], 7_300_000_000)
        self.assertIsNone(after['error'], 'a refusal is not a fault of the receiver')

    def test_what_is_refused_touches_nothing(self):
        got = self.steps('tune:5000000000', 'load', 'tune:9000000000', 'configure:3:0:0', 'configure:1:100000000:0',
                         'gain:5:1', 'filter:30')
        self.assertEqual(got[0], ('tune:5000000000 rc=-1 refused=1 err=the radio is not loaded', []))
        for line, seen in got[2:]:
            self.assertIn('rc=-1 refused=1', line)
            self.assertEqual(seen, [], line)
        self.assertIn('band 1 tunes 4.64-8.00 GHz', got[2][0])
        self.assertIn('40, 80, 160 or 320 Msps', got[4][0])

    def test_a_stream_and_changes_in_the_middle_of_it(self):
        got = dict(self.steps('load', 'start', 'configure:2:0:0', 'tune:6200000000', 'gain:2:3', 'gain:agc',
                              'configure:2:160000000:0', 'stop'))
        self.assertEqual(got['start rc=0 refused=0 err='], ['wm: radio stream', 'unit: pump started', 'wm: rf locks'])
        self.assertEqual(got['configure:2:0:0 rc=0 refused=0 err='], ['wm: rf band band 2 0', 'wm: rf locks'],
                         "another band at the same rate: the capture's source, in the running stream")
        self.assertEqual(got['tune:6200000000 rc=0 refused=0 err='], ['wm: rf tune band 2 6200000000'])
        self.assertEqual(got['gain:2:3 rc=0 refused=0 err='], ['wm: rf gain band 2 lna 2 lpf 3'])
        self.assertEqual(got['gain:agc rc=0 refused=0 err='], ['wm: rf gain band 2 agc'])
        self.assertEqual(got['configure:2:160000000:0 rc=0 refused=0 err='], [
            'unit: pump stopped', 'wm: radio rate 2 2', 'wm: radio capture 2 2', 'wm: rf filter band 2 160',
            'wm: radio select 2 0', 'wm: radio stream', 'unit: pump started', 'wm: rf locks'],
            'another rate: between two streams, the filter following it')
        self.assertEqual(got['stop rc=0 refused=0 err='], ['unit: pump stopped'])

    def test_the_filter_by_hand_and_following_again(self):
        got = self.steps('load', 'filter:20', 'configure:1:80000000:0', 'state', 'filter:0', 'state')
        self.assertEqual(got[1][1], ['wm: rf filter band 1 20'])
        self.assertNotIn('wm: rf filter band 1 80', got[2][1], 'set by hand, it stays')
        state = json.loads(got[3][0].partition(' ')[2])
        self.assertEqual((state['filter_follows_rate'], state['bands'][1]['filter_mhz']), (False, 20))
        self.assertEqual(got[4][1], ['wm: rf filter band 1 80'])
        state = json.loads(got[5][0].partition(' ')[2])
        self.assertEqual((state['filter_follows_rate'], state['bands'][1]['filter_mhz']), (True, 80))

    def test_a_stream_our_wm_refuses_and_one_that_ends_by_itself(self):
        got = self.steps('load', 'refuse-stream', 'start', 'state', 'start', 'end-stream', 'poll', 'state')
        self.assertIn('start rc=-1 refused=0 err=our WM refused the stream', got[1][0])
        self.assertNotIn('unit: pump started', got[1][1])
        self.assertFalse(json.loads(got[2][0].partition(' ')[2])['streaming'])
        self.assertEqual(got[3][0], 'start rc=0 refused=0 err=')
        self.assertEqual(got[4][0], 'poll 1')
        state = json.loads(got[5][0].partition(' ')[2])
        self.assertFalse(state['streaming'])
        self.assertIn('the stream ended', state['error'])

    def test_a_synthesizer_that_does_not_lock_is_said(self):
        got = self.steps('load', 'lock:1:4640000000:6000000000', 'tune:6500000000', 'state')
        self.assertIn('rc=-1 refused=0', got[1][0])
        state = json.loads(got[2][0].partition(' ')[2])
        self.assertIn('band 1 synthesizer unlocked at 6500.000 MHz', state['error'])
        self.assertIs(state['bands'][1]['locked'], False)

    def test_no_calibration_no_load(self):
        (line, seen), = self.steps('bad-eeprom', 'load')
        self.assertIn('rc=-1', line)
        self.assertIn('no MT7996 EEPROM image', line)
        self.assertEqual(seen, [], 'nothing was loaded onto a unit whose calibration cannot be read')

    def look(self, record, link, flowing):
        path = os.path.join(self.tmp.name, 'state.json')
        with open(path, 'w') as f:
            f.write(record)
        out = subprocess.run([self.led, 'look', path, str(link), str(flowing), '0'], capture_output=True, text=True,
                             check=True).stdout
        return [part.strip() for part in out.split(' | ')]

    def test_the_state_record_is_the_host_controllers_and_the_led_reads_it(self):
        got = self.steps('load', 'record', 'configure:1:160000000:0', 'start', 'record')
        loaded, streaming = (got[i][0].partition(' ')[2] for i in (1, 4))
        record = json.loads(streaming)
        for key in ('boot_id', 'loaded', 'band', 'lo_lock', 'bands', 'bands_ready', 'packing', 'link_mbps', 'channels',
                    'filter_follows_rate', 'rf', 'synth_locked', 'relocks', 'session', 'busy'):
            self.assertIn(key, record, 'a key host/w1700k/controller.py reads')
        self.assertEqual((record['packing'], record['local'], record['bands']['1']['sample_rate']), ('raw', True, 160_000_000))
        self.assertEqual(self.look(loaded, 1, 0)[1], 'loaded 1 streaming 0 reduced 0 rate 40 unlocked 0')
        self.assertEqual(self.look(streaming, 1, 1)[1], 'loaded 1 streaming 1 reduced 0 rate 160 unlocked 0')
        # The page's stream leaves by no port: with no link there, and no bytes, it is still a stream.
        self.assertEqual(self.look(streaming, 0, 0)[0], 'steady 300 1.00 0.90 0.00 0.00 turn 0')
        by_port = streaming.replace('"local": true', '"local": false')
        self.assertEqual(self.look(by_port, 0, 0)[0], 'breathe 50 1.00 0.90 3.00 0.85 turn 0', "a host's stream waits for its link")
        self.assertEqual(self.look(by_port, 1, 0)[0], 'blink 300 1.00 0.90 2.00 0.50 turn 0', 'and stalls without bytes')


class FirmwareLoad(unittest.TestCase):
    """w1700k-firmware-load with stand-ins for the unit's tools, which write down what they are asked."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.bin, self.fw = self.dir / 'bin', self.dir / 'fw'
        self.bin.mkdir()
        self.fw.mkdir()
        self.log = self.dir / 'log'
        self.rom = bytes(range(256)) * 256
        (self.dir / 'rom').write_bytes(self.rom)
        self.script('mt7996-download', 'echo "download $*" >> "$LOG"\n[ ! -e "$FAIL_DOWNLOAD" ] || case "$*" in *wm*) exit 1;; esac')
        # mt7996-probe DEVICE ADDRESS LENGTH [--acquire] [--raw FILE]
        self.script('mt7996-probe', 'echo "probe $2 $3 $4" >> "$LOG"\n'
                    'if [ "${4:-}" = --raw ]; then dd if="$ROM" of="$5" bs=1 skip=$(($2 - 0x00800000)) count="$3" 2>/dev/null; fi')
        self.script('pidof', 'exit 1')
        self.script('rmmod', 'echo "rmmod $*" >> "$LOG"')
        self.script('insmod', 'echo "insmod $*" >> "$LOG"')
        self.images = {'patch': b'patch' * 10, 'wm': b'wm' * 500, 'dsp': b'dsp' * 300, 'wa': b'wa' * 20}
        self.manifest(self.rom)

    def script(self, name, body):
        path = self.bin / name
        path.write_text('#!/bin/sh\n' + body + '\n')
        path.chmod(0o755)

    def manifest(self, rom):
        lines = [f'rom {0x00800000} {len(self.rom)} {"0" * 64} {hashlib.sha256(rom).hexdigest()}']
        for role, data in self.images.items():
            name = f'w1700k_{role}.bin'
            (self.fw / name).write_bytes(data)
            flag = {'dsp': ' --dsp', 'wa': ' --wa'}.get(role, '')
            lines.append(f'image {role} {name} {hashlib.sha256(data).hexdigest()}{flag}')
        (self.fw / 'manifest').write_text('\n'.join(lines) + '\n')

    def load(self, **env):
        self.log.write_text('')
        env = {'PATH': f'{self.bin}:{os.environ["PATH"]}', 'LOG': str(self.log), 'ROM': str(self.dir / 'rom'),
               'FAIL_DOWNLOAD': str(self.dir / 'fail-download'), 'W1700K_FIRMWARE_DIR': str(self.fw),
               'W1700K_FIRMWARE_BIN': str(self.bin), 'W1700K_FIRMWARE_DEVICE': '/dev/null',
               'W1700K_FIRMWARE_MODULE': '/lib/modules/w1700k_sdr.ko', 'W1700K_FIRMWARE_WORK': str(self.dir / 'work'), **env}
        result = subprocess.run(['sh', str(LOADER)], capture_output=True, text=True, env=env, timeout=60)
        return result, self.log.read_text().splitlines()

    def test_the_whole_load_in_order(self):
        result, log = self.load()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(log[:6], ['download /dev/null --reset', 'rmmod w1700k_sdr', 'insmod /lib/modules/w1700k_sdr.ko',
                                   'probe 0x00901000 4 --acquire', 'download /dev/null --reset',
                                   'probe 0x00901000 4 --acquire'], 'a fresh driver, ownership, RESET_MT, ownership again')
        reads = [line for line in log if line.endswith('--raw')]
        self.assertEqual(len(reads), 16, 'the ROM whole, in parts one ioctl carries')
        self.assertEqual((reads[0], reads[-1]), ('probe 0x00800000 4096 --raw', 'probe 0x0080f000 4096 --raw'))
        self.assertEqual(log[-4:], [f'download /dev/null {self.fw}/w1700k_patch.bin --i-understand',
                                    f'download /dev/null {self.fw}/w1700k_wm.bin --i-understand',
                                    f'download /dev/null {self.fw}/w1700k_dsp.bin --i-understand --dsp',
                                    f'download /dev/null {self.fw}/w1700k_wa.bin --i-understand --wa'])
        self.assertFalse((self.dir / 'work').exists(), 'the ROM that was read is not kept')

    def test_nothing_goes_onto_another_rom(self):
        self.manifest(b'another ROM')
        result, log = self.load()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("is not the one our firmware is written for", result.stderr.splitlines()[-1])
        self.assertFalse([line for line in log if '--i-understand' in line], 'nothing was downloaded')

    def test_a_container_that_is_not_the_manifests_stops_it_before_anything(self):
        (self.fw / 'w1700k_dsp.bin').write_bytes(b'something else')
        result, log = self.load()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('w1700k_dsp.bin is not the dsp the manifest names', result.stderr)
        self.assertEqual(log, [], 'the radio was not touched')

    def test_a_download_that_fails_is_said(self):
        (self.dir / 'fail-download').write_text('')
        result, log = self.load()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stderr.splitlines()[-1], 'w1700k-firmware-load: the wm download failed')
        self.assertFalse([line for line in log if 'dsp' in line], 'what follows it is not sent')

    def test_no_firmware_set(self):
        (self.fw / 'manifest').unlink()
        result, log = self.load()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('no firmware set', result.stderr)


if __name__ == '__main__':
    unittest.main()
