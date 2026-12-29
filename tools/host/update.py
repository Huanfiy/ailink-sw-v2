"""Upgrade a V2 over its own USB cable; no programmer or build tools required."""

import argparse
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import zlib

import serial

from board import layout
from tools.host import device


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


def enter_boot(target):
    uid = target.serial_number
    if target.pid == device.APP:
        with device.console(target) as (port, build):
            print(f'{uid}: App {build} → Boot', flush=True)
            port.write(b'fw update\n')
            if port.readline().strip() != b'OK reboot=boot':
                raise RuntimeError('aicli did not acknowledge fw update')
    return device.select(uid, device.BOOT, timeout=8)


def update(data, uid=None):
    expected = validate(data)
    sender = shutil.which('sb')
    if not sender:
        raise RuntimeError('install lrzsz (sb) before updating')
    boot = enter_boot(device.select(uid))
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
    app = device.select(uid, device.APP, timeout=10)
    with device.console(app) as (_, actual):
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
