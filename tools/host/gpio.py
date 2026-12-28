"""Drive one unloaded GPIO at a time, optionally with G0-G4 … G3-G7 jumpers."""

import argparse
import re

import serial

from tools.host import update


def command(port, text, expected=b'OK'):
    port.write(text.encode() + b'\r\n')
    reply = port.readline().strip()
    if expected is not None and reply != expected:
        raise RuntimeError(f'{text!r}: {reply!r}, expected {expected!r}')
    return reply


def state(port, direction, mask=0, high=False):
    raw = command(port, 'gpio get', None)
    match = re.fullmatch(rb'OK dir=(0x[\da-f]{2}) level=(0x[\da-f]{2})', raw)
    if not match or int(match[1], 16) != direction or int(match[2], 16) & mask != (mask if high else 0):
        raise RuntimeError(f'got {raw!r}; expected dir={direction:#04x}, mask={mask:#04x} high={high}')


def check(uid, paired):
    target = update.select(uid, update.APP)
    with serial.Serial(target.device, 115200, timeout=1, write_timeout=1, exclusive=True) as port:
        print(target.serial_number, update.info(port, target.serial_number))
        state(port, 0)
        for i in range(8):
            mask = 1 << i
            sample = mask | (1 << (i ^ 4)) if paired else mask
            try:
                for value in (1, 0, 1):
                    command(port, f'gpio out G{i} {value}')
                    state(port, mask, sample, value)
                if i == 0:
                    for text in ('out G8 1', 'out G1 -1', 'out G1 10', 'out G1', 'in G0 ',
                                 'out G0 0 junk', 'in G00', 'out g1 0', 'get G0'):
                        command(port, 'gpio ' + text, b'ERR args')
                    command(port, 'gpio out G0 0\0', b'ERR line')
                    command(port, 'gpio in G0' + ' ' * 100, b'ERR line')
                    state(port, mask, sample, True)
            finally:
                command(port, f'gpio in G{i}')
            state(port, 0)
        print('8/8 high-low-high, invalid arguments and OE release verified:',
              'paired external readback' if paired else 'local pad readback only')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--uid', help='V2 USB serial number')
    parser.add_argument('--paired', action='store_true', help='also verify the four physical jumper pairs')
    args = parser.parse_args()
    try:
        check(args.uid, args.paired)
    except (OSError, RuntimeError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
