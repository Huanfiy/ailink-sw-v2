"""Public command line for ailink V2. Parse before installing, building or opening a device."""

import argparse
import os
from pathlib import Path
import signal
import subprocess
import sys


def path(value):
    # run.sh works from the checkout, but user-supplied paths belong to the caller.
    return Path(os.environ.get('AILINK_CALLER', '.')) / value


def uid(value):
    if not value.strip():
        raise argparse.ArgumentTypeError('expected a non-empty serial number')
    return value


def unique_prefix(value, choices, parser):
    matches = [name for name in choices if name.startswith(value)]
    if len(matches) > 1:
        parser.error(f'ambiguous prefix {value!r}: {", ".join(matches)}')
    return matches[0] if matches else value


def expand(argv, index, parser, commands):
    value = argv[index]
    argv[index] = '--help' if value == 'help' else unique_prefix(value, commands.choices, parser)


def parse(argv):
    def command(group, name, summary, device=None, *, require_uid=False):
        cmd = group.add_parser(name, help=summary, description=summary, allow_abbrev=False)
        if device:
            cmd.add_argument('--uid', type=uid, required=require_uid,
                             metavar=f'{device}_SERIAL', help=f'select one {device} by USB serial number')
        return cmd

    root = argparse.ArgumentParser(prog='./run.sh', description='ailink V2 · firmware and Linux host tools',
                                   epilog='Commands accept unique prefixes. Use ./run.sh test -h for the bench tests.')
    actions = root.add_subparsers(dest='action', required=True, metavar='COMMAND', title='commands')
    cli = command(actions, 'cli', 'Send one aicli command to V2 and print its reply.', 'V2')
    cli.add_argument('words', nargs='+', metavar='COMMAND', help='e.g. info, stat 0, gpio get, or help')
    build = command(actions, 'build', 'Build Boot and App without accessing hardware.')
    modes = ('release', 'debug', 'loop')
    build.add_argument('mode', nargs='?', default='release', choices=modes,
                       type=lambda value: unique_prefix(value, modes, build),
                       help='release (default), debug, or internal UART loopback only; unique prefixes accepted')
    build.add_argument('-v', '--verbose', action='store_true', help='show compiler commands')
    update = command(actions, 'update', 'Install and verify App over V2 USB. Never writes Boot.', 'V2')
    update.add_argument('image', type=path, metavar='app.bin')
    dev = command(actions, 'dev', 'Build Debug, flash App via V1 → J6, verify startup.', 'V1')
    dev.add_argument('--boot', action='store_true', help='also allow writing Boot (first install or recovery)')
    log = command(actions, 'log', 'Listen on J6 via V1 or decode a saved UART0 capture.')
    source = log.add_mutually_exclusive_group()
    source.add_argument('capture', nargs='?', type=path, metavar='FILE.uart')
    source.add_argument('--uid', type=uid, metavar='V1_SERIAL', help='select a V1 for live capture')
    test = command(actions, 'test', 'Run offline tests (default) or one explicit hardware test.')
    tests = test.add_subparsers(dest='action', metavar='TEST', title='tests', required=True)
    command(tests, 'offline', 'Native C and Python checks. No board, SDK or cross compiler.')
    command(tests, 'usb', 'Read App interfaces, USB packet sizes and WinUSB descriptors.', 'V2')
    dap = command(tests, 'dap', 'Read DPIDR from a connected SWD target without halting it.', 'V2')
    dap.add_argument('--seconds', type=int, default=0, help='stress at requested 8 MHz (default: one batch)')
    gpio = command(tests, 'gpio', 'Drive G0–G7 one at a time. Disconnect loads first.', 'V2')
    gpio.add_argument('--paired', action='store_true', help='verify G0↔G4 through G3↔G7 jumper pairs')
    uart = command(tests, 'uart', 'Exercise both UARTs at USB HS. Requires loop firmware or --cross.', 'V2')
    uart.add_argument('--cross', action='store_true', help='normal firmware with TX1→RX2 and TX2→RX1')
    uart.add_argument('--seconds', type=int, default=60, help='seconds at nominal line rate (default: 60)')
    uart.add_argument('--dap', action='store_true', help='also read DPIDR on a connected SWD target')
    command(tests, 'rom', 'Reset V2 via V1 → J6 and probe ROM and NOR without erasing.', 'V1')
    command(tests, 'fault', 'Reset and inject faults via J6. Requires matching Debug firmware.', 'V1')
    upgrade = command(tests, 'upgrade', 'DESTRUCTIVE: interrupt and rewrite App on a dedicated V2.',
                      'V2', require_uid=True)
    upgrade.add_argument('image', type=path, metavar='app.bin')

    argv = list(argv) or ['--help']
    expand(argv, 0, root, actions)
    if argv[0] == 'test':
        if len(argv) == 1:
            argv.append('offline')
        expand(argv, 1, test, tests)
    args = root.parse_args(argv)
    if args.action == 'cli':
        args.line = ' '.join(args.words)
        if not (1 <= len(args.line) <= 95 and args.line.isascii() and args.line.isprintable()):
            cli.error('expected one line of 1–95 printable ASCII characters')
        if args.line == 'fw update':
            cli.error('use ./run.sh update app.bin to validate the image before rebooting')
    if args.action == 'uart' and args.seconds < 1:
        uart.error('--seconds must be positive')
    if args.action == 'dap' and args.seconds < 0:
        dap.error('--seconds must be nonnegative')
    return args


def ensure_venv():
    python = Path('.venv/bin/python')
    stamp = Path('.venv/.deps')
    requirements = Path('requirements.txt').read_bytes()
    if Path(sys.prefix).resolve() != Path('.venv').resolve():
        subprocess.run([sys.executable, '-m', 'venv', '.venv'], stdout=sys.stderr, check=True)
        os.execv(python, [str(python), '-m', 'tools.cli', *sys.argv[1:]])
    if not stamp.is_file() or stamp.read_bytes() != requirements:
        print('Installing requirements.txt into .venv …', file=sys.stderr, flush=True)
        subprocess.run([python, '-m', 'pip', '--disable-pip-version-check', 'install', '-q',
                        '--no-cache-dir', '-r', 'requirements.txt'], stdout=sys.stderr, check=True)
        stamp.write_bytes(requirements)


def run(args):
    from tools.build import prepare

    if args.action in ('dev', 'rom', 'fault'):
        signal.signal(signal.SIGTERM, signal.default_int_handler)
    if args.action in ('dev', 'fault'):
        prepare.build('debug')
    if args.action in ('dev', 'rom'):
        prepare.programmer()

    match args.action:
        case 'cli':
            from tools.host import device
            print(device.command(args.uid, args.line))
        case 'build':
            prepare.build(args.mode, args.verbose)
        case 'offline':
            os.execv(sys.executable, [sys.executable, '-m', 'unittest', 'discover', '-s', 'tests/offline'])
        case 'update':
            from tools.host.update import update
            update(args.image.read_bytes(), args.uid)
        case 'dev':
            from tools.host.dev import flash
            flash(args.uid, args.boot)
        case 'log':
            from tools.host import dump
            if args.capture:
                _, report = dump.decode(args.capture.read_bytes())
                print(report, end='')
            else:
                dump.monitor(args.uid)
        case 'rom':
            from tools.host import rom
            with rom.board(args.uid) as (dev, tty), rom.isp(dev, tty):
                pass
        case 'usb':
            from tests.hil import descriptors
            descriptors.check(args.uid)
        case 'dap':
            from tests.hil import dap
            dap.check(args.uid, args.seconds)
        case 'gpio':
            from tests.hil import gpio
            gpio.check(args.uid, args.paired)
        case 'uart':
            from tests.hil import uart
            uart.check(args.uid, args.cross, args.seconds, args.dap)
        case 'fault':
            from tests.hil import fault
            fault.check(args.uid)
        case 'upgrade':
            from tests.hil import upgrade
            upgrade.check(args.uid, args.image)


if __name__ == '__main__':
    try:
        options = parse(sys.argv[1:])
        ensure_venv()
        run(options)
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit(f'ailink: {exc}')
