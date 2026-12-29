"""Reset V2 and inject five faults over J6. Requires matching Debug firmware; never writes Flash."""

import argparse
import signal
import subprocess
import time

from tools.host import dev, rom


def exercise(port, fw, path, kind, command):
    begin = time.monotonic()
    port.write(b'!fault ' + command + b'\n')
    raw, dump = dev.capture(port, fw, path, watchdog=True)
    if kind == 'hang':
        valid = dump is None and b'HANG\r\n' in raw
    elif not dump or dump['id'] != fw['app'][0]:
        valid = False
    elif kind == 'illegal':
        trace = [s for s in path.with_suffix('.txt').read_text().splitlines() if s.startswith('0x')]
        # The faulting PC and its caller must both resolve, regardless of source layout.
        valid = (dump['mcause'] == 2 and dump['context'] == 'main' and len(trace) >= 2 and
                 all(' at ' in s and '??' not in s for s in trace[:2]))
    elif kind == 'assert':
        valid = b'ASSERT ' in raw and dump['mcause'] == 3
    elif kind == 'overflow':
        valid = b'STACK OVERFLOW' in raw and dump['mcause'] == 3
    else:
        valid = dump['mcause'] == 2 and dump['regs'][2] == 1 and not dump['stack']
    if not valid:
        raise RuntimeError(f'{kind}: unexpected capture; see {path}')
    print(f'{kind}: EWDG0 → READY in {time.monotonic() - begin:.2f}s', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--uid', help='V1 USB serial number')
    args = parser.parse_args()
    fw, out = dev.images(), dev.run_dir()
    with rom.board(args.uid) as (v1, tty), dev.monitor_port(tty) as port:
        for i in range(10):
            rom.reset(v1, False, port)
            dev.capture(port, fw, out / f'boot-{i:02d}.uart')
        print('10/10 hardware resets: Boot + App IDs match', flush=True)
        try:
            for kind, cmd in [('illegal', b'i'), ('assert', b'a'), ('badsp', b's'),
                              ('overflow', b'o'), ('hang', b'h')]:
                exercise(port, fw, out / f'{kind}.uart', kind, cmd)
        finally:
            rom.reset(v1, False, port)
            dev.capture(port, fw, out / 'restored.uart')
        if port.read(1) or dev.receive(port, b'BOOT ', timeout=2.5):
            raise RuntimeError('unexpected output after recovery')
        print('Normal startup restored; stable past watchdog timeout')


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        main()
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        raise SystemExit(str(exc)) from exc
