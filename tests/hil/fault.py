"""Reset V2 and inject five faults over J6. Requires matching Debug firmware; never writes Flash."""

import argparse
import signal
import subprocess
import time

from tools.host import dev, dump, rom

EWDG0_RESET = 1 << 16


def exercise(port, fw, path, kind, command):
    begin = time.monotonic()
    port.write(b'!fault ' + command + b'\n')
    startup = dev.capture(port, fw, path)
    if not startup.reset_flags & EWDG0_RESET:
        raise RuntimeError(f'{kind}: no EWDG0 reset; see {path}')
    fault = startup.fault
    if kind == 'hang':
        valid = fault is None and b'HANG\r\n' in startup.raw
    elif not fault or fault['id'] != fw['app'][0]:
        valid = False
    elif kind == 'illegal':
        # The faulting PC and its caller must both resolve, regardless of source layout.
        trace = fault['trace'][:2]
        valid = (fault['mcause'] == 2 and fault['context'] == 'main' and len(trace) == 2 and
                 all(' at ' in s and '??' not in s for s in trace))
    elif kind == 'assert':
        valid = b'ASSERT ' in startup.raw and fault['mcause'] == 3
    elif kind == 'overflow':
        valid = b'STACK OVERFLOW' in startup.raw and fault['mcause'] == 3
    else:
        valid = fault['mcause'] == 2 and fault['regs'][2] == 1 and not fault['stack']
    if not valid:
        raise RuntimeError(f'{kind}: unexpected capture; see {path}')
    print(f'{kind}: EWDG0 → READY in {time.monotonic() - begin:.2f}s', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--uid', help='V1 USB serial number')
    args = parser.parse_args()
    fw, out = dev.images(), dump.run_dir()
    with rom.board(args.uid) as (v1, tty), dev.monitor_port(tty) as port:
        for i in range(10):
            rom.reset(v1, False, port)
            dev.normal_boot(port, fw, out / f'boot-{i:02d}.uart')
        print('10/10 hardware resets: Boot + App IDs match', flush=True)
        try:
            for kind, cmd in [('illegal', b'i'), ('assert', b'a'), ('badsp', b's'),
                              ('overflow', b'o'), ('hang', b'h')]:
                exercise(port, fw, out / f'{kind}.uart', kind, cmd)
        finally:
            rom.reset(v1, False, port)
            dev.normal_boot(port, fw, out / 'restored.uart')
        if port.read(1) or dev.receive(port, b'BOOT ', timeout=2.5):
            raise RuntimeError('unexpected output after recovery')
        print('Normal startup restored; stable past watchdog timeout')


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        main()
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        raise SystemExit(str(exc)) from exc
