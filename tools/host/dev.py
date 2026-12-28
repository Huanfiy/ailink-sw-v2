"""Program and verify V2 through the V1 fixture, then capture UART0."""

import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import signal
import subprocess
import time

import serial

from board import layout
from tools.build.images import app_image, archive_symbols
from tools.host import dump, rom

BUILD = Path('build/debug')


def images():
    manifest = json.loads((BUILD / 'images.json').read_text())
    result = {}
    for name, origin, limit in [('boot', layout.NOR_OPTION_ADDR, layout.APP_BASE),
                                ('app', layout.APP_BASE, layout.APP_BASE + layout.APP_SIZE)]:
        data = (BUILD / f'{name}.bin').read_bytes()
        meta = manifest[f'{name}.bin']
        if (int(meta['load'], 16) != origin or not 0 < len(data) <= limit - origin or
                hashlib.sha256(data).hexdigest() != meta['sha256']):
            raise ValueError(f'invalid {name} image or manifest')
        ident = meta['build_id']
        if name == 'app' and data != app_image(data[layout.PAGE_SIZE:], ident):
            raise ValueError('invalid App header or CRC')
        archive_symbols(BUILD / f'{name}.elf', ident)
        result[name] = ident, data
    return result


def program(run, tmp, name, data, *, write):
    # Only the fixed V2 partition is addressable. Preserve the prefix of the
    # first sector before the HPM NOR options. Never issue a chip erase.
    if name == 'boot':
        base, limit, address = layout.FLASH_BASE, layout.APP_BASE, layout.NOR_OPTION_ADDR
    elif name == 'app':
        base, limit, address = layout.APP_BASE, layout.APP_BASE + layout.APP_SIZE, layout.APP_BASE
    else:
        raise ValueError(name)
    sector = layout.SECTOR_SIZE
    length = (address - base + len(data) + sector - 1) // sector * sector
    if not data or base + length > limit:
        raise ValueError(f'{name}: invalid erase range')

    def read(label):
        dest = tmp / f'{name}-{label}.bin'
        run(f'read-memory 0x10000 {base:#x} {length} {dest}')
        value = dest.read_bytes()
        if len(value) != length:
            raise RuntimeError(f'{name}: short NOR read')
        return value

    old = read('before')
    expected = (old[:address - base] + data).ljust(length, b'\xff')
    if old == expected:
        print(f'{name}: matched {length} B, skipped')
        return
    if not write:
        raise RuntimeError('installed Boot differs; review and use dev --boot explicitly')
    src = tmp / f'{name}.bin'
    src.write_bytes(expected)
    print(f'{name}: programming [{base:#010x}, {base + length:#010x})', flush=True)
    if old != b'\xff' * length:
        run(f'erase-region 0x10000 {base:#x} {length}')
    run(f'write-memory 0x10000 {base:#x} {src}')
    if read('after') != expected:
        raise RuntimeError(f'{name}: NOR readback mismatch')
    print(f'{name}: verified {length} B', flush=True)


def monitor_port(tty):
    port = serial.Serial(baudrate=115200, timeout=0.05, exclusive=True)
    port.port = str(tty)
    return closing(port)


def receive(port, marker, timeout=4):
    end = time.monotonic() + timeout
    data = bytearray()
    while marker not in data and time.monotonic() < end:
        data.extend(port.read(port.in_waiting or 1))
    return bytes(data)


def capture(port, fw, path, *, watchdog=False):
    boot = f'BOOT {fw["boot"][0]} reset='.encode()
    app = f'READY {fw["app"][0]}\r\n'.encode()
    raw = receive(port, app, timeout=5)
    path.write_bytes(raw)
    decoded = None
    if dump.MAGIC in raw:
        decoded, report = dump.decode(raw)
        path.with_suffix('.txt').write_text(report)
        print(report, end='')
    if not watchdog:
        if decoded or raw.count(boot) != 1 or b'BOOT jump\r\n' not in raw:
            raise RuntimeError(f'unexpected startup: {raw[:180]!r}; see {path}')
    else:
        flags = raw.partition(boot)[2].split(b'\r\n', 1)[0]
        if len(flags) != 8 or not int(flags, 16) & (1 << 16):
            raise RuntimeError(f'no EWDG0 reset; see {path}')
    if boot not in raw or app not in raw or raw.index(boot) > raw.index(app):
        raise RuntimeError(f'missing expected Boot/READY identity; see {path}')
    return raw, decoded


def run_dir():
    path = Path('build/runs') / str(time.time_ns())
    path.mkdir(parents=True)
    print(f'UART0: {path}', flush=True)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--uid', help='V1 USB serial number')
    parser.add_argument('--boot', action='store_true', help='also allow writing Boot')
    args = parser.parse_args()
    fw = images()
    with rom.board(args.uid) as (dev, tty), monitor_port(tty) as port:
        with rom.isp(dev, tty, port) as (run, tmp):
            program(run, tmp, 'boot', fw['boot'][1], write=args.boot)
            program(run, tmp, 'app', fw['app'][1], write=True)
        raw, _ = capture(port, fw, run_dir() / 'boot.uart')
        print(raw.decode(errors='replace'), end='')


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        main()
    except (ValueError, OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        raise SystemExit(str(exc)) from exc
