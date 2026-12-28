"""Exercise the V1 → J6 fixture. No flash programming, erase or OTP access."""

import argparse
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import time

import usb.core

from board import layout

BOOT0, RESETN = 1, 2
PINS = BOOT0 | RESETN


def fixture(uid):
    bridges = [d for d in usb.core.find(find_all=True, idVendor=0x1209, idProduct=0xA146)
               if d.product == 'ailink USB bridge' and (not uid or d.serial_number == uid)]
    if len(bridges) != 1 or not bridges[0].serial_number:
        raise RuntimeError('select exactly one V1 with --uid')
    dev = bridges[0]
    port = Path('/dev/serial/by-id', f'usb-ailink_ailink_USB_bridge_{dev.serial_number}-if00')
    tty = port.resolve(strict=True)
    interface = (Path('/sys/class/tty') / tty.name / 'device').resolve(strict=True)
    parent = interface.parent
    if ((interface / 'bInterfaceNumber').read_text().strip() != '00' or
            int((parent / 'busnum').read_text()) != dev.bus or
            int((parent / 'devnum').read_text()) != dev.address):
        raise RuntimeError('V1 GPIO and serial port do not belong to the same USB device')
    return dev, tty


def check(dev, levels, outputs):
    time.sleep(0.02)  # RESETN has a 10 kΩ / 100 nF pull-up.
    state = dev.ctrl_transfer(0xC0, 0x62, 0, 0, 3, timeout=1000)
    pins = tuple(b & PINS for b in state)
    if pins != (levels, outputs, 0):
        raise RuntimeError(f'PB0/PB1 levels, outputs, PWM = {pins}; expected {(levels, outputs, 0)}')


def direction(dev, mask, outputs):
    dev.ctrl_transfer(0x40, 0x60, mask | (outputs << 8), 0, timeout=1000)


def drive(dev, pin, level):
    direction(dev, pin, pin)
    dev.ctrl_transfer(0x40, 0x61, pin | (level << 8), 0, timeout=1000)


def reset(dev, isp, monitor=None):
    drive(dev, RESETN, 0)
    # Actively select both boot modes while RESETN is asserted. Do not rely on
    # the pull-down to discharge the fixture before the boot sampling edge.
    strap = BOOT0 if isp else 0
    drive(dev, BOOT0, strap)
    check(dev, strap, PINS)
    if monitor is not None:
        if not monitor.is_open:
            monitor.open()
            time.sleep(0.05)
        monitor.reset_input_buffer()
    direction(dev, RESETN, 0)  # Release RESETN; never drive it high.
    check(dev, RESETN | strap, BOOT0)
    time.sleep(0.18)
    direction(dev, BOOT0, 0)


def probe(cli, tty, tmp):
    def run(*commands):
        args = [cli, '-p', tty, '-t', '2500']
        for cmd in commands:
            args.extend(['-r', cmd])
        env = dict(os.environ, HOME=tmp, TMPDIR=tmp, XDG_CACHE_HOME=tmp)
        # A full App read or write at 115200 takes over 80 seconds.
        result = subprocess.run(args, cwd=tmp, env=env, timeout=180, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if result.returncode or '[Critical]' in result.stdout:
            raise RuntimeError(result.stdout.strip()[-1800:])
        return result.stdout

    identity = run('query-rte 0', 'query-rte 4 0', 'query-rte 4 1')
    rom = re.search(r'ROM Version:\s*"([^"]+)"', identity)
    soc = re.search(r'SoC Revision:\s*"([^"]+)"', identity)
    ram = re.findall(r'Memory (?:start|end) address:\s*"(0x\w+)"', identity)
    if not rom or not soc or ram != ['0x00000000', '0x0001ffff', '0x00080000', '0x00097fff']:
        raise RuntimeError('unexpected ROM or ISP RAM map:\n' + identity)
    print(f'ROM {rom[1]}, SoC revision {soc[1]} (not a part ID)', flush=True)

    # Only the 16-byte option is written, to volatile ILM (memory ID 0).
    option = ','.join(hex(x) for x in layout.NOR_OPTION)
    # ROM V1.2.0 rejects verify-checksum; compare two actual reads instead.
    sample, repeat = tmp / 'first.bin', tmp / 'second.bin'
    read = f'read-memory 0x10000 {layout.NOR_OPTION_ADDR:#x} 16'
    report = run(f'write-memory 0 0x200 [[{option}]]', 'config-memory 0x10000 0x200',
                 'query-rte 4 0x10000', f'{read} {sample}', f'{read} {repeat}')
    fields = ' '.join(report.lower().split())
    expected = [f'memory start address: "{layout.FLASH_BASE:#x}"',
                f'memory end address: "{layout.FLASH_BASE + layout.FLASH_SIZE - 1:#x}"',
                f'page size: {layout.PAGE_SIZE} bytes',
                f'sector size: {layout.SECTOR_SIZE // 1024} kbytes',
                f'block size: {layout.BLOCK_SIZE // 1024} kbytes']
    if not all(field in fields for field in expected) or sample.stat().st_size != 16:
        raise RuntimeError('unexpected NOR geometry or short read:\n' + report)
    if sample.read_bytes() != repeat.read_bytes():
        raise RuntimeError('inconsistent XPI0 NOR reads')
    print('XPI0 NOR: 1 MiB, page 256 B, sector 4 KiB, block 64 KiB; two 16-byte reads match')
    return run


@contextmanager
def locked_port(uid):
    dev, tty = fixture(uid)
    print(f'V1 {dev.serial_number} if00 ({tty}) → J6', flush=True)
    with Path(f'/dev/bus/usb/{dev.bus:03d}/{dev.address:03d}').open('rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if subprocess.run(['fuser', '-s', tty]).returncode != 1:
            raise RuntimeError(f'{tty} is busy')
        yield dev, tty


@contextmanager
def board(uid):
    with locked_port(uid) as (dev, tty):
        check(dev, RESETN, 0)  # Do not take over active GPIO or PWM.
        try:
            yield dev, tty
        finally:
            direction(dev, PINS, 0)
            check(dev, RESETN, 0)
            print('V1 PB0/PB1 released; BOOT0=0 RESETN=1')


@contextmanager
def isp(dev, tty, monitor=None):
    cli = Path(os.environ['HPM_CMD']).resolve(strict=True)
    try:
        reset(dev, isp=True)
        with tempfile.TemporaryDirectory() as tmp:
            yield probe(cli, tty, Path(tmp)), Path(tmp)
    finally:
        reset(dev, isp=False, monitor=monitor)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--uid', help='V1 USB serial number (required with multiple probes)')
    args = parser.parse_args()
    with board(args.uid) as (dev, tty), isp(dev, tty):
        pass


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        main()
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        raise SystemExit(str(exc)) from exc
