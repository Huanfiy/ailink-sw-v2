"""Read the actual V2 App descriptors on Linux, without changing the USB configuration."""

import argparse
import struct
from uuid import UUID

import usb.util

from tools.host.device import raw_usb


def windows_descriptors():
    # Construct from the Windows structures, independently of the C byte array.
    name = 'DeviceInterfaceGUIDs\0'.encode('utf-16le')
    guid = '{CDB3B5AD-293B-4663-AA36-1AAE46463776}\0\0'.encode('utf-16le')
    prop = struct.pack('<HHHH', 10 + len(name) + len(guid), 4, 7, len(name)) + name
    prop += struct.pack('<H', len(guid)) + guid
    compat = struct.pack('<HH8s8s', 20, 3, b'WINUSB', b'')
    function = struct.pack('<HHBBH', 8, 2, 6, 0, 8 + len(compat + prop)) + compat + prop
    config = struct.pack('<HHBBH', 8, 1, 0, 0, 8 + len(function)) + function
    ms = struct.pack('<HHIH', 10, 0, 0x06030000, 10 + len(config)) + config
    platform = UUID('D8DD60DF-4589-4CC7-9CD2-659D9E648A9F').bytes_le
    cap = struct.pack('<BBBB16sIHBB', 28, 16, 5, 0, platform, 0x06030000, len(ms), 0x20, 0)
    return struct.pack('<BBHB', 5, 15, 5 + len(cap), 1) + cap, ms


def check(uid):
    with raw_usb(uid) as dev:
        bos, ms = windows_descriptors()
        for label, request, expected in [('BOS header', (0x80, 6, 0x0f00, 0), bos[:5]),
                                         ('BOS', (0x80, 6, 0x0f00, 0), bos),
                                         ('MS OS 2.0', (0xc0, 0x20, 0, 7), ms)]:
            data = bytes(dev.ctrl_transfer(*request, len(expected), timeout=1500))
            if data != expected:
                pos = next((i for i, pair in enumerate(zip(data, expected)) if pair[0] != pair[1]), len(data))
                raise RuntimeError(f'{label} mismatch at byte {pos}, received {len(data)}/{len(expected)}')
        cfg = dev.get_active_configuration()
        types = [intf.bInterfaceClass for intf in cfg]
        if (dev.bcdUSB != 0x0210 or types != [2, 10, 2, 10, 2, 10, 255] or
                [ep.bEndpointAddress for ep in cfg[(6, 0)]] != [3, 0x83]):
            raise RuntimeError('unexpected composite interface layout')
        # Three CDC pairs and one DAP pair share the negotiated bulk packet size.
        mps = {usb.util.SPEED_HIGH: 512, usb.util.SPEED_FULL: 64}.get(dev.speed)
        bulk = [ep.wMaxPacketSize for intf in cfg for ep in intf
                if usb.util.endpoint_type(ep.bmAttributes) == usb.util.ENDPOINT_TYPE_BULK]
        if bulk != [mps] * 8:
            raise RuntimeError(f'unexpected bulk packet sizes at USB speed {dev.speed}: {bulk}')
        if (dev.product != 'ailink V2 CMSIS-DAP CLI-if04' or
                usb.util.get_string(dev, cfg[(4, 0)].iInterface) != 'aicli'):
            raise RuntimeError('unexpected iProduct or CLI interface name on if04')
        print(f'{dev.serial_number}: {dev.product}, if04=aicli; '
              f'BOS {len(bos)} B, MS OS 2.0 {len(ms)} B byte-exact; '
              f'3 CDC + WinUSB MI_06, bulk MPS {mps} B')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--uid', help='V2 USB serial')
    try:
        check(parser.parse_args().uid)
    except (OSError, RuntimeError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
