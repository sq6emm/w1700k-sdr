# SPDX-License-Identifier: MIT
"""The management port's DHCP: w1700k-dhcp-event, udhcpc's event script on the unit.

It runs here under sh with `ip` and `killall` stood in for by scripts that keep the port's
addresses and default route in files, so each test can see what the unit's port would carry
after a sequence of udhcpc events: a lease, a renewal, a new address, a lease lost, none offered.
"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
EVENT = ROOT / 'platform/rootfs/overlay/usr/sbin/w1700k-dhcp-event'
NETWORK = ROOT / 'platform/rootfs/overlay/usr/sbin/w1700k-network'
CONF = ROOT / 'platform/rootfs/overlay/etc/w1700k/network.conf'
KEYSLOT = ROOT / 'platform/rootfs/overlay/usr/sbin/w1700k-keyslot'
FRAGMENT = ROOT / 'platform/rootfs/busybox.fragment'

# Only what the event script asks of `ip`, kept in two files: one address per line, and the
# default gateway.
FAKE_IP = r'''#!/bin/sh
echo "ip $*" >> "$FAKE/log"
case "$1 $2" in
"address replace")
	grep -qx "$3" "$FAKE/addresses" 2>/dev/null || echo "$3" >> "$FAKE/addresses" ;;
"address del")
	grep -qx "$3" "$FAKE/addresses" 2>/dev/null || exit 2
	grep -vx "$3" "$FAKE/addresses" > "$FAKE/addresses.new"; mv "$FAKE/addresses.new" "$FAKE/addresses" ;;
"route del")
	[ -s "$FAKE/gateway" ] || exit 2
	: > "$FAKE/gateway" ;;
"route add")
	[ -s "$FAKE/gateway" ] && exit 2
	echo "$5" > "$FAKE/gateway" ;;
*) exit 1 ;;
esac
'''
FAKE_KILLALL = '#!/bin/sh\necho "killall $*" >> "$FAKE/log"\n'


class Event(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        bin_dir = self.dir / 'bin'
        bin_dir.mkdir()
        for name, text in (('ip', FAKE_IP), ('killall', FAKE_KILLALL)):
            (bin_dir / name).write_text(text)
            (bin_dir / name).chmod(0o755)
        (self.dir / 'addresses').write_text('')
        (self.dir / 'gateway').write_text('')
        self.env = dict(os.environ, PATH=f'{bin_dir}:{os.environ["PATH"]}', FAKE=str(self.dir),
                        W1700K_NETWORK_CONF=str(CONF), W1700K_NETWORK_STATE=str(self.dir / 'run'),
                        W1700K_RESOLV=str(self.dir / 'resolv.conf'))

    def event(self, name, **lease):
        result = subprocess.run(['sh', str(EVENT), name], capture_output=True, text=True,
                                env=dict(self.env, **lease))
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def lease(self, name='bound', ip='10.1.2.34', mask='24', router='10.1.2.1', dns='10.1.2.1 9.9.9.9',
              domain='lan'):
        return self.event(name, ip=ip, mask=mask, router=router, dns=dns, domain=domain)

    def addresses(self):
        return (self.dir / 'addresses').read_text().split()

    def gateway(self):
        return (self.dir / 'gateway').read_text().strip()

    def in_use(self):
        return (self.dir / 'run/mgmt-address').read_text().strip()

    def resolv(self):
        path = self.dir / 'resolv.conf'
        return path.read_text().splitlines() if path.exists() else []

    def key_restarts(self):
        log = self.dir / 'log'
        return [line for line in log.read_text().splitlines() if line.startswith('killall')] if log.exists() else []

    def test_a_lease_puts_its_address_route_and_name_servers_on_the_port(self):
        self.event('deconfig')
        self.lease()
        self.assertEqual(self.addresses(), ['10.1.2.34/24'])
        self.assertEqual(self.gateway(), '10.1.2.1')
        self.assertEqual(self.resolv(), ['search lan', 'nameserver 10.1.2.1', 'nameserver 9.9.9.9'])
        self.assertEqual(self.in_use(), '10.1.2.34')
        self.assertEqual(self.key_restarts(), ['killall w1700k-key'])

    def test_no_lease_puts_the_fixed_address_there_and_a_later_lease_takes_it_away(self):
        self.event('deconfig')
        self.event('leasefail')
        self.assertEqual(self.addresses(), ['192.168.1.1/24'])
        self.assertEqual(self.in_use(), '192.168.1.1')
        self.event('leasefail')                       # udhcpc goes on asking: nothing changes
        self.assertEqual(self.addresses(), ['192.168.1.1/24'])
        self.lease()
        self.assertEqual(self.addresses(), ['10.1.2.34/24'])
        self.assertEqual(self.in_use(), '10.1.2.34')

    def test_a_renewal_of_the_same_address_leaves_the_key_listener_alone(self):
        self.lease()
        self.lease('renew')
        self.assertEqual(self.addresses(), ['10.1.2.34/24'])
        self.assertEqual(self.gateway(), '10.1.2.1')
        self.assertEqual(len(self.key_restarts()), 1)

    def test_a_new_address_replaces_the_old_one(self):
        self.lease()
        self.lease('renew', ip='10.1.2.99', mask='16', router='10.1.0.1')
        self.assertEqual(self.addresses(), ['10.1.2.99/16'])
        self.assertEqual(self.gateway(), '10.1.0.1')
        self.assertEqual(self.in_use(), '10.1.2.99')
        self.assertEqual(len(self.key_restarts()), 2)

    def test_a_lease_lost_and_not_renewed_falls_back_to_the_fixed_address(self):
        self.lease()
        self.event('deconfig')
        self.assertEqual(self.addresses(), [])
        self.assertEqual(self.gateway(), '')
        self.assertEqual(self.resolv(), [])
        self.event('leasefail')
        self.assertEqual(self.addresses(), ['192.168.1.1/24'])
        self.assertEqual(self.in_use(), '192.168.1.1')

    def test_a_lease_without_router_or_name_servers(self):
        self.event('bound', ip='172.16.0.5', mask='12')
        self.assertEqual(self.addresses(), ['172.16.0.5/12'])
        self.assertEqual(self.gateway(), '')
        self.assertEqual(self.resolv(), [])


class FactoryMac(unittest.TestCase):
    """w1700k-network gives the ports the unit's own MAC addresses, from its factory identity."""

    IDENTITY = (b'serial_number=W1700K0000000000\nwan_mac=84:70:03:00:00:10\nlan_mac=84:70:03:00:00:11\n'
                + b'\xff' * 1900)

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        bin_dir = self.dir / 'bin'
        bin_dir.mkdir()
        (bin_dir / 'ip').write_text('#!/bin/sh\necho "ip $*" >> "$FAKE/log"\n')
        (bin_dir / 'ip').chmod(0o755)
        for port in ('lan3', 'lan4', 'eth1'):
            (self.dir / 'net' / port).mkdir(parents=True)
        self.conf = self.dir / 'network.conf'
        self.identity = self.dir / 'calibration'
        self.identity.write_bytes(self.IDENTITY)
        self.env = dict(os.environ, PATH=f'{bin_dir}:{os.environ["PATH"]}', FAKE=str(self.dir),
                        W1700K_NETWORK_CONF=str(self.conf), W1700K_NET_DIR=str(self.dir / 'net'),
                        W1700K_CALIBRATION=str(self.identity))

    def network(self, extra=''):
        self.conf.write_text(CONF.read_text().replace('MGMT_DHCP=yes', 'MGMT_DHCP=no') + extra)
        result = subprocess.run(['sh', str(NETWORK)], capture_output=True, text=True, env=self.env)
        log = self.dir / 'log'
        return result, log.read_text().splitlines() if log.exists() else []

    def test_each_port_takes_its_factory_address_before_it_comes_up(self):
        result, calls = self.network()
        self.assertEqual(result.returncode, 0, result.stderr)
        for port, mac in (('lan3', '84:70:03:00:00:11'), ('lan4', '84:70:03:00:00:11'), ('eth1', '84:70:03:00:00:10')):
            with self.subTest(port=port):
                self.assertIn(f'ip link set {port} address {mac}', calls)
        self.assertLess(calls.index('ip link set lan3 address 84:70:03:00:00:11'), calls.index('ip link set lan3 up'))
        self.assertLess(calls.index('ip link set eth1 address 84:70:03:00:00:10'), calls.index('ip link set eth1 up'))

    def test_an_address_of_ones_own_or_none(self):
        _, calls = self.network('MGMT_MAC=02:00:00:00:00:01\nEXPORT_MAC=none\n')
        self.assertIn('ip link set lan3 address 02:00:00:00:00:01', calls)
        self.assertFalse([call for call in calls if call.startswith('ip link set eth1 address')])

    def test_no_factory_address_is_said_and_is_not_a_failure(self):
        self.identity.write_bytes(b'serial_number=W1700K0000000000\nlan_mac=ff:ff:ff:ff:ff:ff\n' + b'\xff' * 100)
        result, calls = self.network()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('no lan_mac in the factory identity', result.stderr)
        self.assertIn('no wan_mac in the factory identity', result.stderr)
        self.assertFalse([call for call in calls if ' address ' in call and 'link set' in call])


class Wiring(unittest.TestCase):
    """What puts the event script to work on the unit."""

    def test_busybox_has_udhcpc(self):
        self.assertIn('CONFIG_UDHCPC=y', FRAGMENT.read_text().splitlines())

    def test_the_management_port_asks_for_a_lease_by_default(self):
        lines = CONF.read_text().splitlines()
        self.assertIn('MGMT_DHCP=yes', lines)
        self.assertIn('MGMT_ADDRESS=192.168.1.1/24', lines)

    def test_udhcpc_runs_with_the_event_script(self):
        text = NETWORK.read_text()
        self.assertIn('udhcpc -i "$MGMT_IF" -s /usr/sbin/w1700k-dhcp-event', text)
        self.assertTrue(os.access(EVENT, os.X_OK))

    def test_the_key_listener_follows_the_address_in_use(self):
        self.assertIn('/run/w1700k/mgmt-address', KEYSLOT.read_text())


if __name__ == '__main__':
    unittest.main()
