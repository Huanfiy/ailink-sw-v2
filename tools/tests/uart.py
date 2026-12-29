"""Exercise V2 CDC bridges on Linux (internal loop image, or --cross with two TX/RX jumpers)."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import random
import threading
import time

import serial
from serial.tools.list_ports import comports

from tools.host import update

RATE = 10_000_000
ERRORS = ('overflow', 'overrun', 'parity', 'framing', 'break', 'dma_err', 'usb_err', 'cfg_err')


def stat(cli, index=None):
    cli.write(b'stat\n' if index is None else f'stat {index}\n'.encode())
    line = cli.readline().decode().split()
    if not line or line[0] != 'OK':
        raise RuntimeError(f'aicli stat failed: {line!r}')
    return {k: int(v) if v.isdecimal() else v for k, v in (item.split('=', 1) for item in line[1:])}


def wait_for(cli, index, **fields):
    end = time.monotonic() + 2
    while True:
        s = stat(cli, index)
        if all(s[key] == val for key, val in fields.items()):
            return s
        if time.monotonic() >= end:
            raise RuntimeError(f'CDC{index}: waiting for {fields}, got {s}')
        time.sleep(.01)


def exact(tx, rx, data):
    tx.write(data)
    received = rx.read(len(data))
    if received != data:
        pos = next((i for i, (a, b) in enumerate(zip(data, received)) if a != b), len(received))
        raise RuntimeError(f'{tx.port} → {rx.port}: mismatch at {pos}, got {len(received)}/{len(data)} bytes')


def configure(cli, streams, baud, frame='8N1'):
    for i, port in enumerate(streams):
        port.apply_settings(dict(baudrate=baud, bytesize=int(frame[0]), parity=frame[1], stopbits=int(frame[2])))
        wait_for(cli, i, baud=baud, frame=frame, reading=1)


def packets(cli, streams, cross):
    gen = random.Random(5331)
    for baud, frame in [(115200, '7E2'), (921600, '8O1'), (2000000, '8N2'), (RATE, '8N1')]:
        configure(cli, streams, baud, frame)
        for i, src in enumerate(streams):
            dst = streams[i ^ cross]
            for size in (1, 7, 63, 64, 65, 511, 512, 513, 1024, 2048):
                data = gen.randbytes(size)
                if frame[0] == '7':
                    data = bytes(b & 127 for b in data)
                exact(src, dst, data)
        print(f'{baud} {frame}: 1…2048 B both paths OK, actual={stat(cli, 0)["actual"]}', flush=True)
    if not cross:
        # Exercise the alternate clock source while the peer remains at 10 M.
        streams[0].baudrate = 8_000_000
        wait_for(cli, 0, actual=8_000_000)
        wait_for(cli, 1, actual=RATE)
        exact(streams[0], streams[0], gen.randbytes(1024))
        configure(cli, streams, RATE)
    for i, port in enumerate(streams):
        port.dtr = False
        time.sleep(.03)
        wait_for(cli, i, dtr=0, reading=1)
        wait_for(cli, None, led=0)
        exact(streams[i ^ cross], port, gen.randbytes(257))
        wait_for(cli, None, led=(1 << (2 * (i ^ cross))) | (2 << (2 * i)))
        port.dtr = True
    print('DTR-low transfer and per-direction activity pad masks OK', flush=True)


def delta(after, before, key):
    return (after[key] - before[key]) & 0xffffffff


def load(cli, streams, cross, seconds, dap_uid):
    # Each reader regenerates its peer's deterministic, non-repeating stream.
    # Only a bounded chunk per direction is materialized, even for long runs.
    total = seconds * 1_000_000
    before = [wait_for(cli, i, actual=RATE, reading=1) for i in range(2)]
    start = threading.Event()
    stop = threading.Event()

    def transfer(index, sending):
        gen = random.Random(0x530100 + (index if sending else index ^ cross))
        port = streams[index]
        start.wait()
        for offset in range(0, total, 32768):
            if stop.is_set():
                return
            chunk = gen.randbytes(min(32768, total - offset))
            if sending:
                port.write(chunk)
            else:
                raw = port.read(len(chunk))
                if raw != chunk:
                    pos = next((k for k, (a, b) in enumerate(zip(raw, chunk)) if a != b), len(raw))
                    raise RuntimeError(f'CDC{index} mismatch at byte {offset + pos}; got {len(raw)}/{len(chunk)}')
        return time.monotonic()

    def monitor_dap():
        from tools.tests import dap
        dap.check(dap_uid, seconds, stop=stop)

    polls = 0
    activity = 0
    with ThreadPoolExecutor(5) as pool:
        jobs = [pool.submit(transfer, i, send) for send in (False, True) for i in (0, 1)]
        swd = pool.submit(monitor_dap) if dap_uid else None
        begin = time.monotonic()
        report_at = begin + 30
        start.set()
        try:
            while not all(f.done() for f in jobs):
                for f in jobs + ([swd] if swd else []):
                    if f.done():
                        f.result()
                if polls % 3 == 0:
                    summary = stat(cli)
                    activity |= summary['led']
                    if summary['rgb_err']:
                        raise RuntimeError('RGB DMA error')
                else:
                    stat(cli, polls % 2)
                polls += 1
                now = time.monotonic()
                if now >= report_at:
                    progress = [stat(cli, i) for i in (0, 1)]
                    sizes = [delta(s, before[i], 'in') for i, s in enumerate(progress)]
                    print(f'{now - begin:.0f}s: IN {sizes[0]} / {sizes[1]} B, '
                          f'RX peaks {progress[0]["rx_hwm"]} / {progress[1]["rx_hwm"]} B', flush=True)
                    report_at += 30
                time.sleep(.05)
            ends = [f.result() for f in jobs[:2]]
            if swd:
                swd.result()
        finally:
            stop.set()
            after = [stat(cli, i) for i in (0, 1)]
            for i, s in enumerate(after):
                print(f'CDC{i}: ' + ' '.join(f'{k}={delta(s, before[i], k)}' for k in
                      ('out', 'tx', 'rx', 'in', 'nak', 'pause', 'zlp', 'drop') + ERRORS) +
                      f' tx_hwm={s["tx_hwm"]} slots rx_hwm={s["rx_hwm"]} B', flush=True)
    rates = [total / (end - begin) / 1e6 for end in ends]
    print(f'{total} bytes per path: {rates[0]:.5f} / {rates[1]:.5f} MB/s; {polls} stat queries; '
          f'activity pads={activity:#x}', flush=True)
    if activity != 15:
        raise RuntimeError('not all four activity pads observed')
    for i, s in enumerate(after):
        if (rates[i] < .95 or any(delta(s, before[i], k) for k in ERRORS + ('drop',)) or
                any(delta(s, before[i], k) != total for k in ('out', 'tx', 'rx', 'in')) or
                not delta(s, before[i], 'zlp') or streams[i].in_waiting):
            raise RuntimeError(f'CDC{i}: sustained transfer failed')


def gating(cli, streams, cross):
    for i, dst in enumerate(streams):
        src = streams[i ^ cross]
        configure(cli, streams, 115200)
        before_close = stat(cli, i)
        # With MCR.LOOP, queue TX in the device before closing the same tty.
        # At 115200 the queued 4 KiB continue to arrive for ~350 ms after close.
        if not cross:
            src.write(b'C' * 4096)
            src.flush()
        dst.close()
        if cross:
            src.write(b'C' * 4096)
            src.flush()
        time.sleep(.65)
        closed = wait_for(cli, i, reading=0)
        if delta(closed, before_close, 'drop') < 2048 or delta(closed, before_close, 'rx') != 4096:
            raise RuntimeError(f'CDC{i}: insufficient closed-port stimulus: {closed}')
        dst.open()
        wait_for(cli, i, reading=1)
        time.sleep(.04)
        # pyserial flushes on open. Check device completions too, not only the tty.
        if dst.in_waiting or delta(stat(cli, i), closed, 'in'):
            raise RuntimeError(f'CDC{i}: stale data after reopen')
        exact(src, dst, b'new session')
        configure(cli, streams, RATE)
        before = stat(cli, i)
        src.write(b'S' * 196608)
        src.flush()
        time.sleep(.4)
        stalled = stat(cli, i)
        if not all(delta(stalled, before, k) for k in ('pause', 'retract', 'drop')):
            raise RuntimeError(f'CDC{i}: expected pause, retract and counted loss: {stalled}')
        dst.timeout = .15
        stale = dst.read(196608)
        dst.timeout = 2
        if not stale or stale != b'S' * len(stale):
            raise RuntimeError(f'CDC{i}: corrupt data during host stall')
        wait_for(cli, i, reading=1)
        exact(src, dst, random.Random(i).randbytes(2048))
        print(f'CDC{i}: closed discard={delta(closed, before_close, "drop")}, no replay; '
              f'stop-read drop={delta(stalled, before, "drop")}, recovered', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--uid', help='V2 USB serial')
    parser.add_argument('--cross', action='store_true', help='normal image with TX1→RX2 and TX2→RX1')
    parser.add_argument('--seconds', type=int, default=60, help='seconds at nominal line rate')
    parser.add_argument('--dap', action='store_true', help='also stress DPIDR reads on a connected SWD target')
    args = parser.parse_args()
    if args.seconds < 1:
        parser.error('--seconds must be positive')
    ctrl = update.select(args.uid, update.APP)
    uid = ctrl.serial_number
    paths = {p.interface: p.device for p in comports() if p.serial_number == uid and
             p.vid == update.VID and p.pid == update.APP}
    with ExitStack() as stack:
        def open_port(path):
            return stack.enter_context(serial.Serial(path, 115200, timeout=2, write_timeout=3, exclusive=True))
        cli = open_port(ctrl.device)
        build = update.info(cli, uid)
        summary = stat(cli)
        if summary['usb'] != 'HS' or summary['loop'] != (0 if args.cross else 3):
            raise RuntimeError(f'need HS and matching loop/cross firmware before driving UARTs: {summary}')
        print(f'{uid}: App {build}, {"external cross" if args.cross else "internal loop"}', flush=True)
        streams = [open_port(paths[name]) for name in ('UART1', 'UART2')]
        packets(cli, streams, args.cross)
        load(cli, streams, args.cross, args.seconds, uid if args.dap else None)
        gating(cli, streams, args.cross)


if __name__ == '__main__':
    try:
        main()
    except (OSError, RuntimeError, ValueError, KeyError) as exc:
        raise SystemExit(str(exc)) from exc
