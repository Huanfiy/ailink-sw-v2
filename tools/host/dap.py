"""Read STM32H7 IDs through V2 SWD. Only --halt-test pauses and modifies a target."""

import argparse
import os
from pathlib import Path
import struct
import time

import usb.core
import usb.util

from tools.host import update

DPIDR = 0x6BA02477
# DAP_Transfer encodes A[3:2] and APnDP. read() adds RnW.
CTRL_STAT, SELECT = 0x04, 0x08
CSW, TAR, DRW = 0x01, 0x05, 0x0d
AP2 = 2 << 24
POWER = 0x50000000  # CDBGPWRUPREQ | CSYSPWRUPREQ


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

    def read(self, reg):
        data = self.command(5, bytes([0, 1, reg | 2]))
        if len(data) != 6 or data[:2] != b'\x01\x01':
            raise RuntimeError(f'SWD read {reg:#04x}: {data.hex()}')
        return int.from_bytes(data[2:], 'little')

    def configure(self, reg, value):
        # Debug transport only. In particular, no target bus write via AP.DRW.
        if reg not in (CTRL_STAT, SELECT, TAR):
            raise ValueError('not a debug configuration register')
        self.command(5, struct.pack('<BBBI', 0, 1, reg, value), b'\x01\x01')

    def chip_id(self):
        # The H7 debug APB-AP exposes DBGMCU_IDCODE without a Cortex-M attach.
        previous = self.read(CTRL_STAT) & POWER
        try:
            self.configure(CTRL_STAT, POWER)
            for _ in range(50):
                if self.read(CTRL_STAT) & 0xa0000000 == 0xa0000000:
                    break
                time.sleep(0.002)
            else:
                raise RuntimeError('debug power-up not acknowledged')
            self.configure(SELECT, AP2 | 0xf0)
            ap_id = self.read(0x0d)  # AP IDR, bank F
            self.configure(SELECT, AP2)
            if ap_id & 0xf != 2 or self.read(CSW) & 7 != 2:
                raise RuntimeError(f'expected 32-bit APB-AP, got AP2 {ap_id:#010x}')
            self.configure(TAR, 0xe00e1000)
            return self.read(DRW)
        finally:
            try:
                self.configure(SELECT, 0)
            finally:
                self.configure(CTRL_STAT, previous)

    def check(self, uid, seconds=0, halt_test=False, stop=None):
        if (self.info(3) != uid.encode() + b'\0' or self.info(0xff) != struct.pack('<H', self.mps)
                or not int.from_bytes(self.info(0xf0), 'little') & 1):
            raise RuntimeError('DAP_Info identity, packet size or SWD capability mismatch')
        print(f'{uid}: CMSIS-DAP {self.info(4)[:-1].decode()}, {self.mps} B, App {self.info(9)[:-1].decode()}')
        try:
            self.command(2, b'\x01', b'\x01')  # Connect: SWD
            self.command(0x11, struct.pack('<I', 1000000), b'\0')
            self.command(4, struct.pack('<BHH', 2, 64, 0), b'\0')
            self.command(0x13, b'\0', b'\0')
            # SWJ line reset + switch to SWD + idle. Never assert target nRESET.
            seq = b'\xff' * 8 + b'\x9e\xe7' + b'\xff' * 8 + b'\0'
            self.command(0x12, bytes([8 * len(seq)]) + seq, b'\0')
            identity = self.read(0)
            if identity != DPIDR:
                raise RuntimeError(f'unexpected SWD DPIDR {identity:#010x}; not accessing AP2')
            # Fill one IN packet exactly, then issue another request to catch a stray ZLP.
            count = (self.mps - 4) // 4
            block = struct.pack('<BHB', 0, count, 2)
            expect = struct.pack('<HB', count, 1) + struct.pack('<I', identity) * count
            self.command(6, block, expect)
            chip = self.chip_id()
            print(f'DPIDR={identity:#010x} × {count + 1}, DBGMCU_IDCODE={chip:#010x} '
                  f'(DEV_ID={chip & 0xfff:#05x}, REV_ID={chip >> 16:#06x})')
            if chip & 0xfff not in (0x450, 0x480, 0x483):
                raise RuntimeError('unrecognized STM32H7 device ID')
            if halt_test:
                from tools.host.h7 import exercise
                exercise(self, chip)
            if seconds:
                self.command(0x11, struct.pack('<I', 8000000), b'\0')
                start = time.monotonic()
                blocks = checks = 0
                while time.monotonic() - start < seconds and not (stop and stop.is_set()):
                    self.command(6, block, expect)
                    blocks += 1
                    if blocks % 128 == 0:
                        if self.chip_id() != chip:
                            raise RuntimeError('H7 chip ID changed')
                        checks += 1
                print(f'{time.monotonic()-start:.2f}s, requested 8 MHz: '
                      f'{blocks * count} DP reads, {checks} AP2 IDs verified')
        finally:
            self.command(3, expected=b'\0')  # Disconnect, release all three pins


def check(uid, seconds=0, halt_test=False, stop=None):
    port = update.select(uid, update.APP)
    parent = (Path('/sys/class/tty') / Path(port.device).name / 'device').resolve().parent
    bus, address = (int((parent / key).read_text()) for key in ('busnum', 'devnum'))
    node = f'/dev/bus/usb/{bus:03d}/{address:03d}'
    if not os.access(node, os.R_OK | os.W_OK):
        raise PermissionError(f'DAP needs raw USB read/write access: {node} (V2 {port.serial_number})')
    dev = usb.core.find(idVendor=update.VID, idProduct=update.APP, bus=bus, address=address)
    if dev is None:
        raise RuntimeError('V2 disappeared')
    try:
        if dev.serial_number != port.serial_number:
            raise RuntimeError('V2 serial number mismatch')
        Probe(dev).check(port.serial_number, seconds, halt_test, stop)
    finally:
        usb.util.dispose_resources(dev)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--uid', help='V2 USB serial number')
    parser.add_argument('--seconds', type=int, default=0, help='stress ID reads with 8 MHz SWCLK requested')
    parser.add_argument('--halt-test', action='store_true', help='dedicated H7 ONLY: halt, change R0 and DTCM, restore and resume')
    args = parser.parse_args()
    if args.halt_test and not args.uid:
        parser.error('--halt-test requires explicit --uid')
    try:
        check(args.uid, args.seconds, args.halt_test)
    except (OSError, RuntimeError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
