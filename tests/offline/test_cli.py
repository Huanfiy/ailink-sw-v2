"""Exercise run.sh against a private sysfs tree and a pseudo-terminal, never real boards."""

import fcntl
import os
from pathlib import Path
import select
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools.build import prepare

UID = 'A' * 32
INFO = f'OK board=ailink-v2 uid={UID} build=0123456789abcdef'


class Commands(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copy('run.sh', self.root)
        # No Python or build tools on PATH.
        for tool in ('bash', 'flock', 'stty', 'timeout', 'printf', 'dirname', 'rm'):
            (self.root / tool).symlink_to(shutil.which(tool))
        self.env = {'PATH': str(self.root)}

    def start(self, *args):
        # Intercept developer tasks before setup and record their positional arguments.
        script = '''
            source ./run.sh
            sys_tty=$PWD/tty
            dev_dir=$PWD/dev
            run_py() { printf '%s\\n' "$@"; }
            main "$@"
        '''
        return subprocess.Popen(['bash', '-c', script, 'bash', *args], cwd=self.root, env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def invoke(self, *args, status=0):
        with self.start(*args) as proc:
            out, err = proc.communicate(timeout=4)
            self.assertEqual(proc.returncode, status, (args, out, err))
            if status:
                self.assertEqual(out, '')
                self.assertTrue(err)
                return err
            self.assertEqual(err, '')
            return out

    def test_dispatch(self):
        self.assertEqual(self.invoke('test').splitlines()[0], 'unittest')
        self.assertEqual(self.invoke('test', 'usb').splitlines()[0], 'tests.hil.descriptors')
        self.assertEqual(self.invoke('build').splitlines()[2], 'release')
        self.assertEqual(self.invoke('build', 'debug').splitlines()[2], 'debug')
        self.assertEqual(self.invoke('build', '-v', 'loop').splitlines()[2:], ['loop', '-v'])
        self.assertEqual(self.invoke('update', 'a b.bin').splitlines()[-1], str(self.root / 'a b.bin'))
        self.assertEqual(self.invoke('test', 'upgrade', 'app.bin', '--uid', UID).splitlines()[2:],
                         [UID, str(self.root / 'app.bin')])
        self.assertEqual(self.invoke('test', 'uart', '--cross', '--seconds=7', '--dap').splitlines()[2:],
                         ['', '--cross', '7', '--dap'])

    def test_menuconfig(self):
        self.assertEqual(self.invoke('menuconfig').splitlines(), ['tools.build.config', 'kconfiglib'])
        self.assertIn('build/.config', self.invoke('menuconfig', '-h'))
        for command in (['build'], ['flash'], ['test', 'fault']):
            self.assertIn('kconfiglib', self.invoke(*command).splitlines()[1].split())
        for args in (['menu'], ['menuconfig', 'debug'], ['menuconfig', '--uid', UID], ['menuconfig', '-v']):
            self.invoke(*args, status=2)
        self.assertFalse((self.root / '.venv').exists())

    def test_clean_preserves_evidence_and_dependencies(self):
        self.invoke('clean', status=1)  # Standalone run.sh must not clean an unrelated directory.
        (self.root / 'requirements.txt').touch()
        (self.root / 'tools/build').mkdir(parents=True)
        (self.root / 'tools/build/prepare.py').touch()
        remove = ['build/release', 'build/debug', 'build/loop']
        keep = ['build/runs', 'build/symbols', 'build/other', 'packages', '.venv']
        for name in remove + keep:
            (self.root / name).mkdir(parents=True)
            (self.root / name / 'marker').touch()
        config = self.root / 'build/.config'
        config.write_text('CONFIG_RT_USING_MEMPOOL=y\n')
        files = ['build/compile_commands.json', '.sconsign.dblite']
        for name in files:
            (self.root / name).touch()
        self.invoke('clean', 'debug', status=2)
        self.assertTrue((self.root / 'build/debug/marker').exists())
        self.invoke('clean')
        self.invoke('clean')
        self.assertEqual(config.read_text(), 'CONFIG_RT_USING_MEMPOOL=y\n')
        for name in remove + files:
            self.assertFalse((self.root / name).exists())
        for name in keep:
            self.assertTrue((self.root / name / 'marker').exists())

    def test_flash_requires_explicit_boot_permission(self):
        default = self.invoke('flash').splitlines()
        self.assertEqual(default[0], 'tools.host.flash')
        self.assertEqual(default[2:], ['', 'release', ''])
        self.assertEqual(self.invoke('flash', 'debug').splitlines()[2:], ['', 'debug', ''])
        self.assertEqual(self.invoke('flash', '--with-boot').splitlines()[2:], ['', 'release', '--with-boot'])
        self.assertEqual(self.invoke('flash', 'debug', '--uid', 'V1', '--with-boot').splitlines()[2:],
                         ['V1', 'debug', '--with-boot'])

    def test_reject_before_dispatch(self):
        for args in (['f', 'd'], ['flash', 'd'], ['build', 'lo'], ['test', 'us'], ['dev'], ['flash', '--boot'],
                     ['flash', '--uid', ''], ['flash', 'loop', '--with-boot'], ['flash', 'debug', 'release'],
                     ['update', '--with-boot', 'app.bin'], ['test', 'upgrade', 'app.bin'],
                     ['test', 'upgrade', 'app.bin', '--uid', ' '], ['test', 'uart', '--seconds', '0'],
                     ['cli', 'info\nfw update'], ['cli', 'fw', 'update'], ['cli', 'x' * 96],
                     ['cli', '非ASCII'], ['log', 'a.uart', '--uid', 'V1']):
            with self.subTest(args=args):
                self.invoke(*args, status=2)

    def board(self, name, uid, interface='aicli'):
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        usb = self.root / 'usb' / name
        (usb / 'intf').mkdir(parents=True)
        for attr, value in [('manufacturer', 'ailink'), ('idVendor', '1209'), ('idProduct', 'a152'),
                            ('serial', uid), ('intf/interface', interface)]:
            (usb / attr).write_text(value + '\n')
        tty = self.root / 'tty' / name
        tty.mkdir(parents=True)
        (tty / 'device').symlink_to(usb / 'intf')
        (self.root / 'dev').mkdir(exist_ok=True)
        (self.root / 'dev' / name).symlink_to(os.ttyname(slave))
        return master, slave

    def exchange(self, master, args, transactions, status=0):
        with self.start('cli', *args) as proc:
            for command, reply in transactions:
                self.assertTrue(select.select([master], [], [], 3)[0], 'missing command')
                self.assertEqual(os.read(master, 512), (command + '\n').encode())
                os.write(master, reply.encode())
            out, err = proc.communicate(timeout=4)
            self.assertEqual(proc.returncode, status, (out, err))
            self.assertFalse(select.select([master], [], [], 0)[0], 'unexpected extra command')
            self.assertFalse((self.root / '.venv').exists())
            if status:
                self.assertEqual(out, '')
                self.assertTrue(err)
                return err
            self.assertEqual(err, '')
            return out

    def test_select_and_lock_control_port(self):
        master, slave = self.board('ttyACM2', UID)
        data, _ = self.board('ttyACM0', UID, 'UART1')
        self.assertEqual(self.exchange(master, ['info'], [('info', INFO + '\r\n')]), INFO + '\n')
        self.board('ttyACM5', 'B' * 32)
        self.assertIn('--uid', self.invoke('cli', 'info', status=1))
        out = self.exchange(master, ['gpio', 'get', '--uid', UID],
                            [('info', INFO + '\r\n'), ('gpio get', 'OK dir=0x00 level=0x04\r\n')])
        self.assertEqual(out, 'OK dir=0x00 level=0x04\n')
        self.assertFalse(select.select([data], [], [], 0)[0])
        fcntl.flock(slave, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertIn('busy', self.invoke('cli', '--uid', UID, 'stat', status=1))

    def test_cli_checks_identity_before_driving_gpio(self):
        master, _ = self.board('ttyACM2', UID)
        args = ['gpio', 'out', 'G0', '1']
        bad = INFO.replace(UID, 'B' * 32)
        self.assertIn('identity', self.exchange(master, args, [('info', bad + '\n')], status=1))
        self.assertEqual(self.exchange(master, args, [('info', INFO + '\n'), ('gpio out G0 1', 'OK\r\n')]), 'OK\n')

    def test_cli_rejects_error_or_partial_reply(self):
        master, _ = self.board('ttyACM2', UID)
        for reply in ('ERR args\r\n', 'OK part'):
            self.exchange(master, ['stat'], [('info', INFO + '\n'), ('stat', reply)], status=1)

    def test_toolchain_selection(self):
        system = self.root / 'riscv64-unknown-elf-gcc'
        bundled = self.root / 'toolchain' / 'bin' / system.name

        def install(path, version=prepare.GCC_VERSION):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f'#!/bin/sh\necho {version}\n')
            path.chmod(0o755)

        with (patch.dict(os.environ, self.env, clear=True),
              patch.object(prepare, 'GCC', self.root / 'toolchain'),
              patch.object(prepare, 'archive', side_effect=lambda *_: install(bundled)) as download):
            with self.assertRaises(FileNotFoundError):
                prepare.cross_tool('addr2line')
            install(system)
            self.assertEqual(prepare.compiler(), str(system))
            download.assert_not_called()

            install(system, '13.2.0')
            self.assertEqual(prepare.compiler(), str(bundled))
            os.environ['CROSS_COMPILE'] = 'riscv64-unknown-elf-'
            with self.assertRaisesRegex(ValueError, '13.2.0'):
                prepare.compiler()
            download.assert_called_once()
