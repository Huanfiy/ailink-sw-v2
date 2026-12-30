"""Show partition and RAM usage from the packaged images and linker outputs."""

import json
import os
import re
import sys

from elftools.elf.elffile import ELFFile

from board import layout


COLOR = sys.stdout.isatty() and not os.getenv('NO_COLOR') and os.getenv('TERM') != 'dumb'


def style(text, code):
    return f'\033[{code}m{text}\033[0m' if COLOR else text


def header(mode, gcc):
    color = {'release': '1;32', 'debug': '1;33', 'loop': '1;35'}[mode]
    print(f"{style('ailink V2', 1)} · HPM5301 · {style(mode.title(), color)} · GCC {gcc}", flush=True)


def stage(label, detail):
    print(f"  {style(label, '1;34')}  {detail}", flush=True)


def usage(name, used, total):
    ratio = used / total
    color = 31 if ratio >= .90 else 33 if ratio >= .75 else 32
    if COLOR:
        # Eighths of a cell keep even a small ILM allocation visible.
        full, part = divmod(round(16 * 8 * ratio), 8)
        fill = '█' * full + ' ▏▎▍▌▋▊▉'[part].strip()
        bar = style(fill, color) + style('░' * (16 - len(fill)), 2)
    else:
        bar = ('#' * round(16 * ratio)).ljust(16, '-')
    percent = style(f'{ratio:5.1%}', color)
    print(f'  {name:<5}  [{bar}]  {percent}   {used / 1024:6.2f} / {total / 1024:g} KiB')


def report(out, status, elapsed):
    manifest = json.loads((out / 'images.json').read_text())
    for name, base, size in [('boot', layout.FLASH_BASE, layout.BOOT_SIZE),
                             ('app', layout.APP_BASE, layout.APP_SIZE)]:
        binary = out / f'{name}.bin'
        info = manifest[binary.name]
        label = style(name.title().ljust(4), 1)
        path = style(str(binary).ljust(22), 36)
        print(f"\n{label}  {path}  {info['size']:7,} B   {style(info['build_id'], 2)}")
        # Boot starts after a reserved prefix; App already includes its header.
        usage('Flash', int(info['load'], 16) - base + info['size'], size)

        # Use the linker's region bounds and the last occupied address, including
        # alignment gaps, zero-initialized buffers and the reserved stack.
        regions = (out / f'{name}.map').read_text()
        with (out / f'{name}.elf').open('rb') as stream:
            loads = list(ELFFile(stream).iter_segments('PT_LOAD'))
        for region in ('ILM', 'DLM'):
            row = re.search(rf'^{region}\s+(0x\w+)\s+(0x\w+)', regions, re.MULTILINE)
            origin, capacity = (int(x, 16) for x in row.groups())
            end = max(s['p_vaddr'] + s['p_memsz'] for s in loads
                      if origin <= s['p_vaddr'] < origin + capacity)
            usage(region, end - origin, capacity)
    print(f"\n{style('OK', '1;32')}  {status}  {style(f'({elapsed:.1f}s)', 2)}")
