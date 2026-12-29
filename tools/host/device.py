"""Find ailink V2 ports without probing data UARTs. Re-select by UID after each reboot."""

from contextlib import contextmanager
import os
from pathlib import Path
import re
import time

import serial
from serial.tools.list_ports import comports

VID, APP, BOOT = 0x1209, 0xA152, 0xA153


def _ports(uid):
    for port in comports():
        if (port.vid == VID and port.pid in (APP, BOOT) and port.manufacturer == 'ailink'
                and re.fullmatch(r'[0-9A-F]{32}', port.serial_number or '')
                and (uid is None or port.serial_number == uid)):
            yield port


def select(uid=None, mode=None, timeout=0):
    """Select exactly one App control port or Boot receiver, never a UART bridge."""
    deadline = time.monotonic() + timeout
    while True:
        # App iProduct is a discovery hint, not a stable key across upgrades.
        # The App confirms its identity via info(). Boot has no CLI.
        found = [p for p in _ports(uid) if (mode is None or p.pid == mode) and
                 ((p.pid == APP and p.interface == 'aicli') or
                  (p.pid, p.product, p.interface) == (BOOT, 'ailink V2 Boot', 'YMODEM'))]
        if len(found) > 1:
            raise RuntimeError('select one V2 with --uid: ' + ', '.join(p.serial_number for p in found))
        # sysfs exposes the new tty before udev applies the dialout permissions.
        if found and os.access(found[0].device, os.R_OK | os.W_OK):
            return found[0]
        if time.monotonic() >= deadline:
            if found:
                raise PermissionError(f'no read/write access to {found[0].device}; check dialout')
            raise RuntimeError(f'V2 {uid or ""} not found in expected mode')
        time.sleep(0.1)


def request(port, text):
    port.write(text.encode('ascii') + b'\n')
    reply = port.readline()
    if not reply.endswith(b'\n'):
        raise RuntimeError('incomplete aicli reply or timeout')
    line = reply.rstrip(b'\r\n').decode('ascii')
    if line != 'OK' and not line.startswith('OK '):
        raise RuntimeError(line)
    return line


def info_prefix(uid):
    return f'OK board=ailink-v2 uid={uid} build='


def info(port, uid):
    line = request(port, 'info')
    prefix = info_prefix(uid)
    if not line.startswith(prefix):
        raise RuntimeError(f'unexpected aicli identity: {line!r}')
    return line[len(prefix):]


@contextmanager
def console(control):
    with serial.Serial(control.device, 115200, timeout=2, write_timeout=2, exclusive=True) as port:
        yield port, info(port, control.serial_number)


def command(uid, text):
    control = select(uid, APP)
    with console(control) as (port, build):
        if text == 'info':
            return info_prefix(control.serial_number) + build
        return request(port, text)


def _parent(port):
    return (Path('/sys/class/tty') / Path(port.device).name / 'device').resolve(strict=True).parent


def uart_ports(control):
    """Return UART1, UART2 paths on the same physical App device as aicli."""
    parent = _parent(control)
    paths = {p.interface: p.device for p in _ports(control.serial_number)
             if p.pid == APP and p.interface in ('UART1', 'UART2') and _parent(p) == parent}
    if len(paths) != 2:
        raise RuntimeError(f'missing UART1 or UART2 on V2 {control.serial_number}')
    return paths['UART1'], paths['UART2']


@contextmanager
def raw_usb(uid):
    """Bind PyUSB to the App control port's parent without reconfiguring the device."""
    import usb.core
    import usb.util

    control = select(uid, APP)
    parent = _parent(control)
    bus, address = (int((parent / key).read_text()) for key in ('busnum', 'devnum'))
    node = f'/dev/bus/usb/{bus:03d}/{address:03d}'
    if not os.access(node, os.R_OK | os.W_OK):
        raise PermissionError(f'need raw USB read/write access: {node} (V2 {control.serial_number})')
    dev = usb.core.find(idVendor=VID, idProduct=APP, bus=bus, address=address)
    if dev is None:
        raise RuntimeError('V2 disappeared')
    try:
        if dev.serial_number != control.serial_number:
            raise RuntimeError('V2 serial number mismatch')
        yield dev
    finally:
        usb.util.dispose_resources(dev)
