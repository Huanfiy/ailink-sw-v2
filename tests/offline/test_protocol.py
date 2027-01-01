"""Build a temporary native protocol harness; no target, SDK or cross compiler."""

import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from board import layout
from tools.build.images import app_image
from tools.host import flash, update


class Protocol(unittest.TestCase):
    def setUp(self):
        self.ident = '0123456789abcdef'
        self.image = app_image(bytes(range(256)) * 1024 + b'last partial page', self.ident)

    def test_layout(self):
        self.assertEqual((layout.FLASH_BASE, layout.FLASH_SIZE), (0x80000000, 1024 * 1024))
        self.assertEqual((layout.BOOT_SIZE, layout.FACTORY_BASE, layout.FACTORY_SIZE),
                         (56 * 1024, 0x8000E000, 8 * 1024))
        self.assertEqual((layout.APP_BASE, layout.APP_SIZE, layout.FS_BASE, layout.FS_SIZE),
                         (0x80010000, 704 * 1024, 0x800C0000, 256 * 1024))
        # Boot flashing must stop at Boot's end and never spill into Factory.
        boot_max = layout.FLASH_BASE + layout.BOOT_SIZE - layout.NOR_OPTION_ADDR
        with self.assertRaises(ValueError):
            flash.program(None, None, 'boot', bytes(boot_max + 1), write=True)
        with self.assertRaises(ValueError):
            flash.program(None, None, 'app', bytes(layout.APP_SIZE + 1), write=True)

    def test_image(self):
        self.assertEqual(update.validate(self.image), self.ident)
        for offset in (0, 4, 16, 20, 252, -1):
            invalid = bytearray(self.image)
            invalid[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                update.validate(invalid)
        for invalid in (self.image[:-1], self.image[256:], bytes(layout.APP_SIZE + 1)):
            with self.assertRaises(ValueError):
                update.validate(invalid)

    def test_firmware(self):
        definitions = dict(APP_BASE=layout.APP_BASE, APP_SIZE=layout.APP_SIZE, APP_MAGIC=layout.APP_MAGIC,
                           BOARD_ID=layout.BOARD_ID, APP_HEADER_SIZE=layout.PAGE_SIZE)
        suite = Path(__file__).parent
        with TemporaryDirectory() as tmp:
            exe = Path(tmp, 'protocol')
            subprocess.run(['cc', '-std=gnu11', '-O2', '-Wall', '-Wextra', '-Werror',
                            '-ffunction-sections', '-Wl,--gc-sections', f'-I{suite}', '-Iapplications',
                            '-Iapplications/dap/reference', '-Iboard/dap', '-Icommon', '-Iboard',
                            *(f'-D{k}={v}' for k, v in definitions.items()),
                            suite / 'protocol.c', 'common/image.c', 'applications/unit_cert.c', '-o', exe], check=True)
            sample = json.loads((suite.parent / 'unit-v1.json').read_text())
            subprocess.run([exe, sample['record']], input=self.image, check=True)
