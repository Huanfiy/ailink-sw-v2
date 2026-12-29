"""Destructive USB-only upgrade checks. Ends by installing the supplied V2 App."""

import argparse
from binascii import crc_hqx
from pathlib import Path
import shutil
import struct
import subprocess
import zlib

import serial

from board import layout
from tools.host import device, update

ACK, NAK, CANCEL, EOT = b'\x06', b'\x15', b'\x18\x18', b'\x04'


def block(number, payload, size=1024):
    if len(payload) > size:
        raise ValueError('oversize test packet')
    data = payload.ljust(size, b'\x00')
    return bytes((1 if size == 128 else 2, number & 255, ~number & 255)) + data + crc_hqx(data, 0).to_bytes(2, 'big')


def expect(port, packet, response):
    if packet:
        port.write(packet)
    reply = port.read(len(response))
    if reply != response:
        raise RuntimeError(f'YMODEM expected {response!r}, received {reply!r}')


def start(port, size):
    expect(port, None, b'C')
    expect(port, block(0, b'app.bin\0' + str(size).encode(), 128), ACK + b'C')


def bad_header(port, data):
    for offset in (4, 252):
        damaged = bytearray(data[:1024])
        damaged[offset] ^= 1
        if offset == 4:  # Foreign board with an otherwise valid header CRC.
            struct.pack_into('<I', damaged, 252, zlib.crc32(damaged[:252]))
        start(port, len(data))
        expect(port, block(1, damaged), CANCEL)
    expect(port, None, b'C')
    expect(port, block(0, b'app.bin\0' + str(layout.APP_SIZE + 1).encode(), 128), CANCEL)
    print('Rejected foreign board, corrupt header and oversize file', flush=True)


def incomplete(port, data):
    start(port, len(data))
    first = block(1, data[:1024])
    expect(port, first[:-1] + bytes([first[-1] ^ 1]), NAK)
    expect(port, first, ACK)
    expect(port, first, ACK)  # Simulate lost ACK, do not advance the file offset twice.
    expect(port, EOT, CANCEL)
    print('CRC16 retry, duplicate and truncated upload checked', flush=True)


def corrupt_payload(port, data):
    invalid = bytearray(data)
    invalid[-1] ^= 1
    start(port, len(data))
    for i in range(0, len(data), 1024):
        expect(port, block(i // 1024 + 1, invalid[i:i + 1024]), ACK)
    expect(port, EOT, NAK)
    expect(port, EOT, ACK + b'C')
    expect(port, block(0, b'', 128), CANCEL)
    print('Rejected complete file with wrong payload CRC32', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('--uid', required=True, help='dedicated V2 test board serial; its App will be erased')
    args = parser.parse_args()
    if not args.uid:
        parser.error('--uid must not be empty')
    data = args.image.read_bytes()
    update.validate(data)
    if len(data) <= 1024 or not shutil.which('sb'):
        raise RuntimeError('need lrzsz and a multi-block V2 image')
    boot = update.enter_boot(device.select(args.uid, device.APP))
    with serial.Serial(boot.device, 115200, timeout=3, write_timeout=3, exclusive=True) as port:
        bad_header(port, data)
        incomplete(port, data)
        corrupt_payload(port, data)
    update.update(data, boot.serial_number)


if __name__ == '__main__':
    try:
        main()
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        raise SystemExit(str(exc)) from exc
