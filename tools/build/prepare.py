"""Fetch pinned build inputs on first use. Publish only complete, verified directories."""

import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

PACKAGES = Path('packages')
SDK = PACKAGES / 'rtt-pkg-hpm-sdk-1.10.0'
GCC = PACKAGES / 'riscv64-unknown-elf-toolchain-10.2.0-2020.12.8-x86_64-linux-ubuntu14'
RTT = PACKAGES / 'rt-thread-v5.2.2'
HPM = PACKAGES / 'HPMicro_Manufacturing_Tool_v0.7.0'


def cross_tool(name):
    prefix = os.environ.get('CROSS_COMPILE') or str(GCC / 'bin/riscv64-unknown-elf-')
    return prefix + name


def archive(dest, url, digest):
    if dest.is_dir():
        return
    print(f'Fetching {dest.name} …', file=sys.stderr, flush=True)
    PACKAGES.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=PACKAGES) as tmp:
        src = Path(tmp) / 'download'
        subprocess.run(['curl', '-fsSL', '--retry', '2', '--connect-timeout', '15', '--max-time', '900',
                        '-o', src, url], check=True)
        actual = subprocess.check_output(['sha256sum', src], text=True).split()[0]
        if actual != digest:
            raise RuntimeError(f'{dest.name}: SHA-256 mismatch ({actual}); download discarded')
        if url.endswith('.tar.gz'):
            subprocess.run(['tar', '--no-same-owner', '-xzf', src, '-C', tmp], check=True)
        else:
            subprocess.run(['unzip', '-q', src, '-d', tmp], check=True)
        (Path(tmp) / dest.name).rename(dest)


def rt_thread():
    if os.environ.get('RTT_ROOT') or RTT.is_dir():
        return
    print(f'Fetching {RTT.name} …', file=sys.stderr, flush=True)
    PACKAGES.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=PACKAGES) as tmp:
        src = Path(tmp) / 'rt-thread'
        subprocess.run(['git', '-c', 'advice.detachedHead=false', 'clone', '--quiet', '--sparse', '--depth=1',
                        '--filter=blob:none', '--branch=v5.2.2', 'https://github.com/RT-Thread/rt-thread.git', src],
                       check=True)
        rev = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=src, text=True).strip()
        if rev != 'ddf52e2cdd977f14fc04035c88672ac204aec713':
            raise RuntimeError(f'unexpected RT-Thread v5.2.2 commit: {rev}')
        subprocess.run(['git', 'sparse-checkout', 'set', 'include', 'src', 'libcpu/risc-v/common',
                        'bsp/hpmicro/hpm5301evklite', 'components/drivers/usb/cherryusb'], cwd=src, check=True)
        src.rename(RTT)


def build(mode, verbose=False):
    if not os.environ.get('CROSS_COMPILE'):
        archive(GCC, f'https://github.com/RT-Thread/toolchains-ci/releases/download/v1.4/{GCC.name}.tar.gz',
                'bd857242b7c64b1a98c56b35bc801864ac4205d03f383c7010a90c5d0bb9549a')
    rt_thread()
    archive(SDK, 'https://codeload.github.com/hpmicro/rtt-pkg-hpm-sdk/zip/refs/tags/v1.10.0',
            '7552d7b7354c804468e7597c5e2796371bbbd1e692933f85afa8fef183e1fed6')
    jobs = len(os.sched_getaffinity(0))
    flags = [] if verbose else ['--silent']
    subprocess.run([sys.executable, '-m', 'SCons', '-Q', f'-j{jobs}', f'mode={mode}', *flags], check=True)
    print(f'build/{mode}/: boot.bin  app.bin  images.json')


def programmer():
    archive(HPM, f'https://github.com/hpmicro/hpm_manufacturing_tool/releases/download/v0.7.0/{HPM.name}.tar.gz',
            '6d87224d594336537a1dc4265b97e112de0078bef7a9157a0f1d368bd98846da')
    os.environ['HPM_CMD'] = str(HPM / 'hpm_manufacturing_cmd')


if __name__ == '__main__':
    from tools import task

    with task() as (mode, verbose):
        build(mode, verbose == '-v')
