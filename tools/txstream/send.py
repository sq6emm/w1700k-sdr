#!/usr/bin/env python3
"""Send I/Q to the unit's transmit stream ({"op": "txstream"}, docs/transmit.md), paced.

    send.py UNIT FILE --rate 8e6 [--port 5555] [--format cs8|cs16] [--loop] [--seconds S]

FILE holds the samples as the stream takes them (cs8: signed bytes I, Q, ...; cs16: little-endian
16-bit), at --rate, the rate the stream was started with; '-' reads standard input. The sender keeps
to the rate by its own clock, after a first --target seconds at once (the unit's buffer, so the radio
does not start on an empty one), and trims it (at most 0.5 %) to keep that buffer (what the unit
reports back every 50 ms) near the target: the radio's clock is not this computer's. It ends when
the file does (without --loop), after --seconds, or when the unit stops listening (its stream
ended: the transmitter unkeyed). No dependencies beyond Python 3.8.
"""
import argparse, select, socket, struct, sys, time

REPORT = struct.Struct('<4sIQQIIII')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('unit')
    ap.add_argument('file')
    ap.add_argument('--rate', type=float, required=True, help='samples a second, as the stream was started')
    ap.add_argument('--port', type=int, default=5555)
    ap.add_argument('--format', choices=('cs8', 'cs16'), default='cs8')
    ap.add_argument('--loop', action='store_true', help='play the file over and over')
    ap.add_argument('--seconds', type=float, default=0, help='stop after this long (0: the file, once or looped)')
    ap.add_argument('--datagram', type=int, default=8192, help='bytes a datagram (a whole number of samples)')
    ap.add_argument('--target', type=float, default=0.15, help="seconds of samples to keep in the unit's buffer")
    a = ap.parse_args()
    width = 2 if a.format == 'cs8' else 4
    size = a.datagram // width * width
    data = sys.stdin.buffer.read() if a.file == '-' else open(a.file, 'rb').read()
    data = data[:len(data) // width * width]
    if not data:
        sys.exit('no samples')
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4 << 20)
    s.connect((a.unit, a.port))
    bps = a.rate * width
    target = a.target * a.rate * 2          # the unit buffers cs8 bytes, whatever is sent
    trim, sent, off, rep = 1.0, 0, 0, None
    t0 = last = time.monotonic()
    while True:
        now = time.monotonic()
        if a.seconds and now - t0 > a.seconds:
            break
        allowed = a.target * bps + (now - t0) * bps * trim
        while sent < allowed:
            chunk = data[off:off + size]
            if len(chunk) < size and a.loop:
                chunk += data[:size - len(chunk)]
            if not chunk:
                break
            try:
                s.send(chunk)
            except ConnectionRefusedError:
                print('the unit is not listening (no stream, or it ended)')
                return 1
            sent += len(chunk)
            off += len(chunk)
            if off >= len(data):
                if not a.loop:
                    off = None
                    break
                off -= len(data)
        if off is None:
            break
        while select.select([s], [], [], 0)[0]:
            try:
                got = s.recv(256)
            except ConnectionRefusedError:
                print('the unit is not listening (no stream, or it ended)')
                return 1
            if len(got) >= REPORT.size and got[:4] == b'W1TX':
                rep = REPORT.unpack_from(got)
                queued = rep[4]
                trim = 1 + max(-0.005, min(0.005, (target - queued) / target * 0.005))
        if now - last > 1:
            last = now
            if rep:
                print(f'{now - t0:6.1f} s  sent {sent / 1e6:8.1f} MB  unit: in {rep[2] / 1e6:8.1f} MB, to the radio '
                      f'{rep[3] / 1e6:8.1f} MB, buffered {rep[4] / 1e3:6.0f} kB, under {rep[5]}, drops {rep[6]}, '
                      f'trim {(trim - 1) * 1e6:+.0f} ppm', flush=True)
        time.sleep(0.001)
    print(f'sent {sent / 1e6:.1f} MB in {time.monotonic() - t0:.1f} s')
    return 0


if __name__ == '__main__':
    sys.exit(main())
