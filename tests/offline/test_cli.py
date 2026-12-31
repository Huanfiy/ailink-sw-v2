"""Exercise run.sh against a private sysfs tree and a pseudo-terminal, never real boards."""

import fcntl
import os
from pathlib import Path
import select
import shutil
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools.host import device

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

    def invoke(self, *args, status=0, master=None, exchange=()):
        # Exercise the real Bash CLI, but stop Python tasks before setup or hardware access.
        script = '''
            source ./run.sh
            sys_tty=$PWD/tty
            dev_dir=$PWD/dev
            run_py() { printf '%s\\n' "$1" "${@:3}"; }
            main "$@"
        '''
        with subprocess.Popen(['bash', '-c', script, 'bash', *args], cwd=self.root, env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as proc:
            for command, reply in exchange:
                self.assertTrue(select.select([master], [], [], 3)[0], 'missing command')
                self.assertEqual(os.read(master, 512), (command + '\n').encode())
                os.write(master, reply.encode())
            out, err = proc.communicate(timeout=4)
        self.assertEqual(proc.returncode, status, (args, out, err))
        if master is not None:
            self.assertFalse(select.select([master], [], [], 0)[0], 'unexpected extra command')
        if status:
            self.assertEqual(out, '')
            self.assertTrue(err)
            return err
        self.assertEqual(err, '')
        return out

    def test_safe_dispatch(self):
        self.assertEqual(self.invoke('test').splitlines()[0], 'unittest')
        self.env['AILINK_SIGNING_KEY'] = '/private/release.pem'
        self.assertEqual(self.invoke('release', 'v2.0.0').splitlines(), ['tools.build.release', 'v2.0.0'])
        self.assertEqual(self.invoke('flash').splitlines(), ['tools.host.flash', '', 'release', ''])
        self.assertEqual(self.invoke('flash', 'debug', '--uid', 'V1', '--with-boot').splitlines(),
                         ['tools.host.flash', 'V1', 'debug', '--with-boot'])
        self.assertEqual(self.invoke('test', 'upgrade', 'a b.bin', '--uid', UID).splitlines(),
                         ['tests.hil.upgrade', UID, str(self.root / 'a b.bin')])

    def test_clean_preserves_evidence_and_dependencies(self):
        self.invoke('clean', status=1)  # Guard clean against running outside the repository root.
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

    def test_reject_before_dispatch(self):
        self.invoke('release', 'v2.0.0', status=2)  # signing key not configured
        self.env['AILINK_SIGNING_KEY'] = '/private/release.pem'
        for args in (['release', 'v2/../x'], ['release', 'v2.0.0', '--uid', UID],
                     ['flash', '--boot'], ['flash', '--uid', ''], ['flash', 'loop', '--with-boot'],
                     ['flash', 'debug', 'release'], ['menuconfig', 'debug'],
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

    def test_select_and_lock_control_port(self):
        others = [self.board(f'ttyACM{i}', UID, label)[0]
                  for i, label in enumerate(('UART1', 'aicli2', 'x aicli'))]
        self.invoke('cli', 'info', status=1)
        master, slave = self.board('ttyACM3', UID, 'aicli (send help)')
        out = self.invoke('cli', 'info', master=master, exchange=[('info', INFO + '\r\n')])
        self.assertEqual(out, INFO + '\n')
        self.board('ttyACM5', 'B' * 32)
        self.assertIn('--uid', self.invoke('cli', 'info', status=1))
        out = self.invoke('cli', 'gpio', 'get', '--uid', UID, master=master,
                          exchange=[('info', INFO + '\r\n'), ('gpio get', 'OK dir=0x00 level=0x04\r\n')])
        self.assertEqual(out, 'OK dir=0x00 level=0x04\n')
        self.assertFalse(select.select(others, [], [], 0)[0])
        fcntl.flock(slave, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertIn('busy', self.invoke('cli', '--uid', UID, 'stat', status=1))

    def test_cli_checks_identity_before_driving_gpio(self):
        master, _ = self.board('ttyACM2', UID)
        bad = INFO.replace(UID, 'B' * 32)
        self.invoke('cli', 'gpio', 'out', 'G0', '1', master=master, exchange=[('info', bad + '\n')], status=1)
        self.invoke('cli', 'gpio', 'out', 'G0', '1', master=master,
                    exchange=[('info', INFO + '\n'), ('gpio out G0 1', 'OK\r\n')])

    def test_cli_rejects_error_or_partial_reply(self):
        master, _ = self.board('ttyACM2', UID)
        for reply in ('ERR args\r\n', 'OK part'):
            self.invoke('cli', 'stat', master=master, exchange=[('info', INFO + '\n'), ('stat', reply)], status=1)

    def test_device_select_matches_first_word_only(self):
        def port(interface):
            return SimpleNamespace(device=os.devnull, vid=device.VID, pid=device.APP, serial_number=UID,
                                   manufacturer='ailink', product='ailink V2 CMSIS-DAP CLI-if04', interface=interface)

        others = [port(label) for label in ('UART1', 'aicli2', 'x aicli', None)]
        with patch.object(device, 'comports', return_value=others), self.assertRaises(RuntimeError):
            device.select(UID, device.APP)
        for label in ('aicli', 'aicli (send help)'):
            control = port(label)
            with patch.object(device, 'comports', return_value=[*others, control]):
                self.assertIs(device.select(UID, device.APP), control)
