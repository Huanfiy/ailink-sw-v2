"""Decode a raw UART0 capture with its exact archived RV32 ELF."""

import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import time
import zlib

from tools.build.images import verify_elf
from tools.build.prepare import cross_tool

HEADER = struct.Struct('<4sHH16s5I32I16sI')
MAGIC = b'ALD1'
SYMBOLS = Path('build/symbols')


def parse(raw):
    pos = raw.find(MAGIC)
    if pos < 0 or len(raw) - pos < HEADER.size:
        raise ValueError('missing or truncated register frame')
    _, version, length, ident, cause, detail, pc, value, status, *rest = HEADER.unpack_from(raw, pos)
    regs, name, count = rest[:32], rest[32], rest[33]
    if version != 1 or length != HEADER.size + count or count > 512 or len(raw) < pos + length + 4:
        raise ValueError('invalid or truncated ALD1 frame')
    body = raw[pos:pos + length]
    if zlib.crc32(body) != struct.unpack_from('<I', raw, pos + length)[0]:
        raise ValueError('ALD1 CRC mismatch')
    if not re.fullmatch(b'[0-9a-f]{16}', ident):
        raise ValueError('invalid build ID')
    return dict(id=ident.decode(), context=name.split(b'\0')[0].decode(errors='replace'),
                mcause=cause, mdcause=detail, mepc=pc, mtval=value, mstatus=status,
                regs=regs, stack=body[HEADER.size:])


def call_sites(dump):
    # RV32 frame records: caller FP at fp-8, saved RA at fp-4. Return addresses
    # point past the call; RA-1 works for both compressed and full instructions.
    regs, stack = dump['regs'], dump['stack']
    sp, fp = regs[2], regs[8]
    sites = [dump['mepc']]
    while sp + 8 <= fp <= sp + len(stack) and fp % 4 == 0:
        previous, ra = struct.unpack_from('<II', stack, fp - sp - 8)
        # The outermost RT-Thread frame carries a synthetic exit address.
        if not ra or previous <= fp or previous > sp + len(stack) or previous % 4:
            break
        sites.append(ra - 1)
        fp = previous
    return sites


def addr2line():
    """Allow decoding archived symbols without downloading the build toolchain."""
    tool = cross_tool('addr2line')
    if path := shutil.which(tool):
        return path
    if os.environ.get('CROSS_COMPILE'):
        raise FileNotFoundError(f'{tool} not found; check CROSS_COMPILE')
    name = Path(tool).name
    if path := shutil.which(name):
        return path
    raise FileNotFoundError(f'{name} not found; set CROSS_COMPILE or run ./run.sh build')


def decode(raw):
    dump = parse(raw)
    candidates = list((SYMBOLS / dump['id']).glob('*.elf'))
    if len(candidates) != 1:
        raise ValueError(f'no unique ELF for {dump["id"]}')
    elf = candidates[0]
    verify_elf(elf, dump['id'])
    sites = call_sites(dump)
    trace = subprocess.check_output([addr2line(), '-f', '-p', '-a', '-e', elf, *map(hex, sites)], text=True)
    dump['trace'] = trace.splitlines()
    x = dump['regs']
    report = (f'{elf.stem} {dump["id"]} context={dump["context"]} stack={len(dump["stack"])} B\n'
              f'mcause={dump["mcause"]:#x} mdcause={dump["mdcause"]:#x} mtval={dump["mtval"]:#x} '
              f'mstatus={dump["mstatus"]:#x}\n'
              f'PC={dump["mepc"]:#010x} RA={x[1]:#010x} SP={x[2]:#010x}\n' + trace)
    return dump, report


def run_dir():
    path = Path('build/runs') / str(time.time_ns())
    path.mkdir(parents=True)
    print(f'UART0: {path}', flush=True)
    return path


def monitor(uid):
    import serial
    from tools.host import rom

    with (rom.locked_port(uid) as (_, tty),
          serial.Serial(str(tty), 115200, timeout=0.12, exclusive=True) as port,
          (run_dir() / 'live.uart').open('wb') as log):
        while True:
            data = port.read(4096)
            if not data:
                continue
            # An entire fault frame takes < 65 ms. Finish a frame split at the
            # read timeout before resuming text output. Keep raw bytes regardless.
            if MAGIC in data or any(data.endswith(MAGIC[:n]) for n in range(1, len(MAGIC))):
                data += port.read(1024)
            log.write(data)
            log.flush()
            text, magic, _ = data.partition(MAGIC)
            sys.stdout.buffer.write(text)
            sys.stdout.flush()
            if magic:
                try:
                    _, report = decode(data)
                    print(report, end='', flush=True)
                except (ValueError, OSError, subprocess.SubprocessError) as exc:
                    print(f'{log.name}: {exc}', file=sys.stderr)


if __name__ == '__main__':
    from tools import task

    with task() as (uid, capture):
        if capture:
            _, report = decode(Path(capture).read_bytes())
            print(report, end='')
        else:
            monitor(uid or None)
