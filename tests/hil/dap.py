"""Exercise CMSIS-DAP v2 against a single SWD target. Only read DPIDR; never access an AP."""

import argparse
import struct
import time

import usb.util

from tools.host.device import raw_usb


class Probe:
    def __init__(self, device):
        self.dev = device
        intf = device.get_active_configuration()[(6, 0)]
        endpoints = {e.bEndpointAddress: e.wMaxPacketSize for e in intf}
        self.mps = endpoints.get(0x03)
        if (intf.bInterfaceClass != 0xff or self.mps not in (64, 512) or
                endpoints.get(0x83) != self.mps or 'CMSIS-DAP' not in usb.util.get_string(device, intf.iInterface)):
            raise RuntimeError('unexpected V2 DAP interface')
        usb.util.claim_interface(device, 6)

    def command(self, code, payload=b'', expected=None):
        self.dev.write(0x03, bytes([code]) + payload, 1500)
        reply = bytes(self.dev.read(0x83, self.mps, 1500))
        if reply[:1] != bytes([code]) or (expected is not None and reply[1:] != expected):
            raise RuntimeError(f'DAP {code:#04x}: unexpected reply {reply[:16].hex()}')
        return reply[1:]

    def info(self, key):
        data = self.command(0, bytes([key]))
        if not data or data[0] != len(data) - 1:
            raise RuntimeError(f'invalid DAP_Info {key:#04x}')
        return data[1:]

    def blocks(self, dpidr, depth, seconds, stop):
        # Full packet followed by a shorter one: detect stray ZLPs and reordered replies.
        batch = []
        for i in range(depth):
            count = (self.mps - 4) // 4 - i
            request = struct.pack('<BBHB', 6, 0, count, 2)  # DAP_TransferBlock, DP read at 0
            reply = struct.pack('<BHB', 6, count, 1) + dpidr * count
            batch.append((request, reply))
        start = time.monotonic()
        reads = 0
        while True:
            for request, _ in batch:
                self.dev.write(0x03, request, 1500)
            for _, expected in batch:
                if bytes(self.dev.read(0x83, self.mps, 1500)) != expected:
                    raise RuntimeError(f'unexpected DPIDR block after {reads} reads')
                reads += (len(expected) - 4) // 4
            elapsed = time.monotonic() - start
            if elapsed >= seconds or (stop and stop.is_set()):
                print(f'{reads} DPIDR block reads in {elapsed:.3f}s, queue depth {depth}')
                return

    def check(self, uid, seconds, stop):
        depth = self.info(0xfe)
        if (self.info(3) != uid.encode() + b'\0' or self.info(0xff) != struct.pack('<H', self.mps)
                or depth not in (b'\x01', b'\x02') or not int.from_bytes(self.info(0xf0), 'little') & 1):
            raise RuntimeError('DAP_Info identity, packet size/count or SWD capability mismatch')
        print(f'{uid}: CMSIS-DAP {self.info(4)[:-1].decode()}, {self.mps} B, App {self.info(9)[:-1].decode()}')
        try:
            self.command(2, b'\x01', b'\x01')  # Connect: SWD
            self.command(0x11, struct.pack('<I', 1000000), b'\0')
            self.command(4, struct.pack('<BHH', 2, 64, 0), b'\0')
            self.command(0x13, b'\0', b'\0')
            # SWJ line reset + switch to SWD + idle. Never assert target nRESET.
            seq = b'\xff' * 8 + b'\x9e\xe7' + b'\xff' * 8 + b'\0'
            self.command(0x12, bytes([8 * len(seq)]) + seq, b'\0')
            reply = self.command(5, b'\x00\x01\x02')  # DAP_Transfer, one DP read at 0
            if len(reply) != 6 or reply[:2] != b'\x01\x01':
                raise RuntimeError(f'DPIDR read failed: {reply.hex()}')
            dpidr = reply[2:]
            if dpidr in (b'\0' * 4, b'\xff' * 4):
                raise RuntimeError('invalid DPIDR; check target power and SWD wiring')
            print(f'DPIDR={int.from_bytes(dpidr, "little"):#010x}')
            if seconds:
                self.command(0x11, struct.pack('<I', 8000000), b'\0')
            self.blocks(dpidr, depth[0], seconds, stop)
        finally:
            self.command(3, expected=b'\0')  # Disconnect and release all three pins.


def check(uid, seconds=0, stop=None):
    with raw_usb(uid) as dev:
        Probe(dev).check(dev.serial_number, seconds, stop)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--uid', help='V2 USB serial number')
    parser.add_argument('--seconds', type=int, default=0, help='stress DPIDR reads with 8 MHz SWCLK requested')
    args = parser.parse_args()
    if args.seconds < 0:
        parser.error('--seconds must be nonnegative')
    try:
        check(args.uid, args.seconds)
    except (OSError, RuntimeError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
