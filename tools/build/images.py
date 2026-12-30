"""Seal ELF identities, check XIP layout and package the two images."""

import hashlib
import json
from pathlib import Path
import shutil
import struct
import zlib

from elftools.elf.constants import SH_FLAGS
from elftools.elf.elffile import ELFFile

from board import layout
from tools.build.report import stage


def id_offset(elf):
    symbol, = elf.get_section_by_name('.symtab').get_symbol_by_name('build_id')
    section = elf.get_section(symbol['st_shndx'])
    return section['sh_offset'] + symbol['st_value'] - section['sh_addr']


def verify_elf(path, expected):
    with path.open('rb') as stream:
        offset = id_offset(ELFFile(stream))
        stream.seek(0)
        data = bytearray(stream.read())
    ident = data[offset:offset + 16]
    data[offset:offset + 16] = bytes(16)
    if ident != expected.encode('ascii') or hashlib.sha256(data).hexdigest()[:16] != expected:
        raise ValueError(f'{path}: ELF mismatch for {expected}')


def archive_symbols(elf, ident):
    verify_elf(elf, ident)
    directory = Path('build/symbols') / ident
    directory.mkdir(parents=True, exist_ok=True)
    for file in (elf, elf.with_suffix('.map')):
        if not (directory / file.name).exists():
            shutil.copyfile(file, directory / file.name)


def seal(target, source, env):
    # Hash the unsealed ELF so that a source-line change also selects fresh symbols.
    path = Path(str(target[0]))
    stage('LINK', path.name)
    with path.open('r+b') as stream:
        elf = ELFFile(stream)
        scratch, = elf.get_section_by_name('.symtab').get_symbol_by_name('fault_t0')
        if scratch['st_value'] >= 2048:
            raise ValueError('trap scratch outside x0-relative ILM range')
        offset = id_offset(elf)
        stream.seek(0)
        build_id = hashlib.sha256(stream.read()).hexdigest()[:16]
        stream.seek(offset)
        if stream.read(17) != bytes(17):
            raise ValueError(f'{path}: missing build ID placeholder')
        stream.seek(offset)
        stream.write(build_id.encode('ascii'))


def app_image(payload, build_id):
    page = bytearray(b'\xff' * layout.PAGE_SIZE)
    struct.pack_into('<IIHHII16sI', page, 0, layout.APP_MAGIC, layout.BOARD_ID, 1,
                     len(page), len(payload), layout.APP_BASE + len(page),
                     build_id.encode('ascii'), zlib.crc32(payload))
    struct.pack_into('<I', page, len(page) - 4, zlib.crc32(page[:-4]))
    return page + payload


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
        stream.seek(id_offset(elf))
        return image, stream.read(16).decode('ascii')


def emit(target, source, env):
    stage('PACK', 'boot.bin + app.bin')
    boot_entry = layout.FLASH_BASE + 0x3000
    app_entry = layout.APP_BASE + layout.PAGE_SIZE
    regions = [(layout.NOR_OPTION_ADDR, layout.FLASH_BASE + layout.BOOT_SIZE, boot_entry),
               (app_entry, layout.APP_BASE + layout.APP_SIZE, app_entry)]
    manifest = {}
    for src, dest, (first, limit, entry) in zip(source, target, regions):
        elf, binary = Path(str(src)), Path(str(dest))
        data, build_id = load_image(elf, first, limit, entry)
        if first == layout.NOR_OPTION_ADDR:
            header = layout.FLASH_BASE + 0x1000 - first
            if struct.unpack_from('<4I', data) != layout.NOR_OPTION or data[header] != 0xBF:
                raise ValueError('bad XPI configuration or HPM boot header')
            offset, length, load, start = struct.unpack_from('<II8xI4xI', data, header + 16)
            if (offset, length, load, start) != (0x2000, first + len(data) - entry, entry, entry):
                raise ValueError('HPM firmware descriptor does not match ELF')
        else:
            data = app_image(data, build_id)
            first = layout.APP_BASE
        archive_symbols(elf, build_id)
        binary.write_bytes(data)
        manifest[binary.name] = dict(load=hex(first), entry=hex(entry), size=len(data),
                                     build_id=build_id, sha256=hashlib.sha256(data).hexdigest())
    Path(str(target[-1])).write_text(json.dumps(manifest, indent=2) + '\n')
