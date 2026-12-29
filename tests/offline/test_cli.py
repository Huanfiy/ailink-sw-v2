"""Exercise the public CLI without opening serial ports or touching a board."""

from contextlib import redirect_stderr
from io import StringIO
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import call, patch

from tools import cli
from tools.build import prepare
from tools.host import device, dump


class Commands(unittest.TestCase):
    def test_defaults_and_prefixes(self):
        self.assertEqual(cli.parse(['t']).action, 'offline')
        self.assertEqual(cli.parse(['t', 'us']).action, 'usb')
        self.assertEqual(cli.parse(['b']).mode, 'release')
        self.assertEqual(cli.parse(['b', 'd']).mode, 'debug')
        self.assertEqual(cli.parse(['b', '-v', 'lo']).mode, 'loop')
        self.assertEqual(cli.parse(['build', 'r', '-v']).mode, 'release')
        self.assertFalse(cli.parse(['d']).boot)
        with patch.dict(os.environ, AILINK_CALLER='/tmp/other'):
            self.assertEqual(cli.parse(['u', 'a b.bin']).image, Path('/tmp/other/a b.bin'))

    def test_log_tool_search(self):
        with (TemporaryDirectory() as tmp, patch.dict(os.environ, {'PATH': tmp}, clear=True),
              patch.object(prepare, 'GCC', Path(tmp) / 'toolchain')):
            name = 'riscv64-unknown-elf-addr2line'
            system = Path(tmp) / name
            bundled = prepare.GCC / 'bin' / name
            with self.assertRaisesRegex(FileNotFoundError, 'CROSS_COMPILE'):
                dump.addr2line()
            system.symlink_to(sys.executable)
            self.assertEqual(dump.addr2line(), str(system))
            os.environ['CROSS_COMPILE'] = ''
            bundled.parent.mkdir(parents=True)
            bundled.symlink_to(sys.executable)
            self.assertEqual(dump.addr2line(), str(bundled))
            os.environ['CROSS_COMPILE'] = 'riscv64-unknown-elf-'
            self.assertEqual(dump.addr2line(), str(system))
            os.environ['CROSS_COMPILE'] = 'missing-'
            with self.assertRaisesRegex(FileNotFoundError, 'missing-addr2line'):
                dump.addr2line()

    def test_reject_before_dispatch(self):
        for args in (['b', 'bad'], ['dev', '--bo'], ['dev', '--uid', ''], ['test', 'upgrade', 'app.bin'],
                     ['test', 'upgrade', 'app.bin', '--uid', ' '], ['test', 'uart', '--seconds', '0'],
                     ['cli', 'info\nfw update'], ['cli', 'fw', 'update'], ['log', 'a.uart', '--uid', 'V1'],
                     ['test', 'u']):
            with self.subTest(args=args), redirect_stderr(StringIO()) as err:
                with self.assertRaises(SystemExit) as result:
                    cli.parse(args)
                self.assertEqual(result.exception.code, 2)
                if args == ['test', 'u']:
                    for candidate in ('usb', 'uart', 'upgrade'):
                        self.assertIn(candidate, err.getvalue())

    @patch('tools.host.device.serial.Serial')
    @patch('tools.host.device.select')
    def test_cli_checks_identity_before_driving_gpio(self, select, serial):
        select.return_value.serial_number = 'A' * 32
        port = serial.return_value.__enter__.return_value
        valid = b'OK board=ailink-v2 uid=' + b'A' * 32 + b' build=0123456789abcdef\r\n'
        port.readline.side_effect = [valid.replace(b'A', b'B'), valid, b'OK\r\n']
        with self.assertRaisesRegex(RuntimeError, 'identity'):
            device.command('A' * 32, 'gpio out G0 1')
        port.write.assert_called_once_with(b'info\n')
        self.assertEqual(device.command('A' * 32, 'gpio out G0 1'), 'OK')
        select.assert_called_with('A' * 32, device.APP)
        self.assertEqual(port.write.call_args_list[-2:], [call(b'info\n'), call(b'gpio out G0 1\n')])

    def test_cli_rejects_error_or_partial_reply(self):
        with patch('tools.host.device.serial.Serial') as port:
            for reply in (b'ERR args\r\n', b'OK part', b''):
                port.readline.return_value = reply
                with self.subTest(reply=reply), self.assertRaises(RuntimeError):
                    device.request(port, 'gpio get')
