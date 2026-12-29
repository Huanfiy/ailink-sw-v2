"""Upgrade a V2 over its own USB cable; no programmer or build tools required."""

import argparse
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import time
import zlib

import serial
from serial.tools.list_ports import comports

from board import layout

VID, APP, BOOT = 0x1209, 0xA152, 0xA153


def validate(data):
    if not layout.PAGE_SIZE < len(data) <= layout.APP_SIZE:
        raise ValueError('image does not fit the V2 App slot')
    magic, board, version, size, length, entry, ident, crc = struct.unpack_from('<IIHHII16sI', data)
    if (magic, board, version, size, entry) != (layout.APP_MAGIC, layout.BOARD_ID, 1,
                                              layout.PAGE_SIZE, layout.APP_BASE + layout.PAGE_SIZE):
        raise ValueError('not an ailink V2 App image')
    if length + size != len(data) or not re.fullmatch(b'[0-9a-f]{16}', ident):
        raise ValueError('invalid image size or build ID')
    if (zlib.crc32(data[:size - 4]) != struct.unpack_from('<I', data, size - 4)[0] or
            zlib.crc32(data[size:]) != crc):
        raise ValueError('image CRC mismatch')
    return ident.decode('ascii')


def select(uid=None, mode=None, timeout=0):
    deadline = time.monotonic() + timeout
    while True:
        # App iProduct is a discovery hint, not a stable key across upgrades.
        # Confirm the board and UID via info() before rebooting. Boot has no CLI.
        found = [p for p in comports() if p.vid == VID and p.manufacturer == 'ailink' and
                 ((p.pid == APP and p.interface == 'aicli') or
                  (p.pid, p.product, p.interface) == (BOOT, 'ailink V2 Boot', 'YMODEM')) and
                 re.fullmatch(r'[0-9A-F]{32}', p.serial_number or '') and
                 (uid is None or p.serial_number == uid) and
                 (not mode or p.pid == mode)]
        if len(found) > 1:
            raise RuntimeError('select one V2 with --uid: ' + ', '.join(p.serial_number for p in found))
        # sysfs exposes the new tty before udev applies the dialout permissions.
        if found and os.access(found[0].device, os.R_OK | os.W_OK):
            return found[0]
        if time.monotonic() >= deadline:
            if found:
                raise PermissionError(f'no read/write access to {found[0].device}; check dialout')
            raise RuntimeError(f'V2 {uid or ""} not found in expected mode')
        time.sleep(0.1)


def info(port, uid):
    port.write(b'info\n')
    line = port.readline().strip().decode('ascii')
    if not line.startswith('OK board=ailink-v2 uid=' + uid + ' build='):
        raise RuntimeError(f'unexpected aicli identity: {line!r}')
    return line.split('build=')[1]


def enter_boot(device):
    uid = device.serial_number
    if device.pid == APP:
        with serial.Serial(device.device, 115200, timeout=2, exclusive=True) as port:
            print(f'{uid}: App {info(port, uid)} → Boot', flush=True)
            port.write(b'fw update\n')
            if port.readline().strip() != b'OK reboot=boot':
                raise RuntimeError('aicli did not acknowledge fw update')
    return select(uid, BOOT, 8)


def update(data, uid=None):
    expected = validate(data)
    sender = shutil.which('sb')
    if not sender:
        raise RuntimeError('install lrzsz (sb) before updating')
    boot = enter_boot(select(uid))
    uid = boot.serial_number
    print(f'{uid}: YMODEM-1K {len(data)} bytes → {expected}', flush=True)
    # Transfer exactly the bytes that passed validation, not a mutable build path.
    with (tempfile.TemporaryDirectory() as tmp,
          serial.Serial(boot.device, 115200, timeout=0.2, exclusive=True) as port):
        image = Path(tmp, 'app.bin')
        image.write_bytes(data)
        # pyserial uses O_NONBLOCK; lrzsz treats EAGAIN as an immediate timeout.
        os.set_blocking(port.fileno(), True)
        subprocess.run([sender, '--ymodem', '-b', '-k', '-q', image], stdin=port.fileno(),
                       stdout=port.fileno(), timeout=180, check=True)
    app = select(uid, APP, 10)
    with serial.Serial(app.device, 115200, timeout=2, exclusive=True) as port:
        actual = info(port, uid)
        if actual != expected:
            raise RuntimeError(f'expected {expected}, got {actual}')
    print(f'{uid}: verified App {actual}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('--uid', help='V2 USB serial number')
    args = parser.parse_args()
    try:
        update(args.image.read_bytes(), args.uid)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        raise SystemExit(str(exc)) from exc
