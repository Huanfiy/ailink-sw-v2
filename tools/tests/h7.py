"""Opt-in destructive bench test for the dedicated STM32H7 (DEV_ID 0x450)."""

import struct
import time
from contextlib import contextmanager

from tools.tests.dap import CTRL_STAT, SELECT, POWER, CSW, TAR, DRW

DHCSR, DCRSR, DCRDR = 0xe000edf0, 0xe000edf4, 0xe000edf8
KEY, HALT, READY = 0xa05f0000, 1 << 17, 1 << 16
RAM = 0x20001000  # DTCM; no cache maintenance or flash algorithm


def exercise(probe, chip):
    if chip & 0xfff != 0x450:
        raise RuntimeError('halt test requires the 0x450 bench target')

    def ap_write(reg, data):
        probe.command(5, struct.pack('<BBBI', 0, 1, reg, data), b'\x01\x01')

    def read(addr):
        probe.configure(TAR, addr)
        return probe.read(DRW)

    def write(addr, value):
        probe.configure(TAR, addr)
        ap_write(DRW, value)

    def wait(mask, expected):
        for _ in range(50):
            if read(DHCSR) & mask == expected:
                return
        raise RuntimeError(f'H7 DHCSR timeout, mask={mask:#x}')

    def r0(value=None):
        if value is not None:
            write(DCRDR, value)
            write(DCRSR, 1 << 16)
            wait(READY, READY)
        write(DCRSR, 0)
        wait(READY, READY)
        return read(DCRDR)

    words = min(64, (probe.mps - 5) // 4)
    ack = struct.pack('<HB', words, 1)

    def block(data=None):
        probe.configure(TAR, RAM)
        if data is not None:
            probe.command(6, struct.pack('<BHB', 0, words, DRW) + data, ack)
            probe.configure(TAR, RAM)
        raw = probe.command(6, struct.pack('<BHB', 0, words, DRW | 2))
        if raw[:3] != ack or len(raw) != 3 + 4 * words:
            raise RuntimeError('incomplete AP0 block read')
        return raw[3:]

    @contextmanager
    def halted():
        if read(0xe000ed00) >> 4 & 0xfff != 0xc27 or read(DHCSR) & (HALT | 15):
            raise RuntimeError('expected running Cortex-M7 without another debugger')
        try:
            write(DHCSR, KEY | 3)
            wait(HALT, HALT)
            yield
        finally:
            write(DHCSR, KEY | 1)
            wait(HALT, 0)
            write(DHCSR, KEY)
            wait(HALT | 1, 0)
            print('H7 running, debug disabled')

    previous = probe.read(CTRL_STAT) & POWER
    probe.configure(CTRL_STAT, POWER)
    try:
        time.sleep(0.005)
        probe.configure(SELECT, 0)
        csw = probe.read(CSW)
        if csw & 0x37 != 2:
            raise RuntimeError('expected AP0 32-bit, no address increment')
        with halted():
            saved = read(DCRDR)
            original = r0()
            try:
                if r0(original ^ 0xa55ac33c) != original ^ 0xa55ac33c:
                    raise RuntimeError('R0 readback mismatch')
            finally:
                restored = r0(original)
                write(DCRDR, saved)
                if restored != original:
                    raise RuntimeError('R0 restore failed')
            print('H7 halted, R0 write/read/restore verified')
            try:
                ap_write(CSW, csw | 0x10)
                if probe.read(CSW) & 0x30 != 0x10:
                    raise RuntimeError('AP0 increment not enabled')
                snapshot = block()
                try:
                    for seed in range(16):
                        data = bytes((i * 113 + seed * 43) & 255 for i in range(words * 4))
                        if block(data) != data:
                            raise RuntimeError(f'DTCM mismatch, pattern {seed}')
                finally:
                    if block(snapshot) != snapshot:
                        raise RuntimeError('DTCM restore failed')
            finally:
                ap_write(CSW, csw)
            if read(DHCSR) & (HALT | (1 << 25)) != HALT:
                raise RuntimeError('H7 reset or resumed during the test')
            print(f'DTCM {RAM:#x}: 16 × {words * 4} B write/read + restore verified')
    finally:
        probe.configure(CTRL_STAT, previous)
