"""Validate actual XIP load addresses before producing M0 binaries."""

import hashlib
import json
from pathlib import Path
import struct

from elftools.elf.constants import SH_FLAGS
from elftools.elf.elffile import ELFFile

from board import layout


def load_image(path, first, limit, entry):
    with path.open('rb') as stream:
        elf = ELFFile(stream)
        if (elf['e_machine'], elf.elfclass, elf['e_entry']) != ('EM_RISCV', 32, entry):
            raise ValueError(f'{path}: unexpected architecture or entry')
        loads = list(elf.iter_segments('PT_LOAD'))
        # PT_LOAD can include ELF headers. Use only non-empty loadable sections,
        # placing ILM/DLM initializers at their flash LMA, never at their VMA.
        sections = []
        for section in elf.iter_sections():
            if not section['sh_flags'] & SH_FLAGS.SHF_ALLOC or not section.data_size:
                continue
            if section['sh_type'] == 'SHT_NOBITS':
                continue
            segment, = [s for s in loads if s.section_in_segment(section)]
            start = segment['p_paddr'] + section['sh_addr'] - segment['p_vaddr']
            sections.append((start, section.data()))
        sections.sort()
        if not sections or sections[0][0] != first:
            raise ValueError(f'{path}: expected first load address {first:#x}')
        image = bytearray()
        for address, data in sections:
            gap = address - (first + len(image))
            if gap < 0 or address + len(data) > limit:
                raise ValueError(f'{path}: overlapping or out-of-range load at {address:#x}')
            image.extend(b'\xff' * gap)
            image.extend(data)
        return image


def emit(target, source, env):
    boot_entry = layout.FLASH_BASE + 0x3000
    app_entry = layout.APP_BASE + layout.PAGE_SIZE
    regions = [(layout.NOR_OPTION_ADDR, layout.APP_BASE, boot_entry),
               (app_entry, layout.APP_BASE + layout.APP_SIZE, app_entry)]
    manifest = {}
    for src, dest, (first, limit, entry) in zip(source, target, regions):
        elf, binary = Path(str(src)), Path(str(dest))
        data = load_image(elf, first, limit, entry)
        size = len(data)
        if first == layout.NOR_OPTION_ADDR:
            header = layout.FLASH_BASE + 0x1000 - first
            if struct.unpack_from('<4I', data) != layout.NOR_OPTION or data[header] != 0xBF:
                raise ValueError('bad XPI configuration or HPM boot header')
            offset, length, load, start = struct.unpack_from('<II8xI4xI', data, header + 16)
            if (offset, length, load, start) != (0x2000, first + size - entry, entry, entry):
                raise ValueError('HPM firmware descriptor does not match ELF')
        binary.write_bytes(data)
        manifest[binary.name] = dict(load=hex(first), entry=hex(entry), size=size,
                                     sha256=hashlib.sha256(data).hexdigest())
        print(f'{binary}: {size} B, load {first:#010x}, entry {entry:#010x}')
    Path(str(target[-1])).write_text(json.dumps(manifest, indent=2) + '\n')
