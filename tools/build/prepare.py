"""Fetch pinned build inputs on first use. Publish only complete, verified directories."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

PACKAGES = Path('packages')
SDK = PACKAGES / 'rtt-pkg-hpm-sdk-1.10.0'
GCC_VERSION = '10.2.0'
GCC = PACKAGES / f'riscv64-unknown-elf-toolchain-{GCC_VERSION}-2020.12.8-x86_64-linux-ubuntu14'
RTT = PACKAGES / 'rt-thread-v5.2.2'
HPM = PACKAGES / 'HPMicro_Manufacturing_Tool_v0.7.0'


def cross_tool(name):
    prefix = os.environ.get('CROSS_COMPILE')
    tool = (prefix or 'riscv64-unknown-elf-') + name
    path = None if prefix else f"{GCC}/bin:{os.environ['PATH']}"
    if found := shutil.which(tool, path=path):
        return found
    raise FileNotFoundError(f'{tool} not found; check CROSS_COMPILE')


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
    external = os.environ.get('RTT_ROOT')
    if not external and not RTT.is_dir():
        fetch_rt_thread()
    root = Path(external or RTT).expanduser().resolve()
    required = ('tools/building.py', 'components/SConscript', 'libcpu/Kconfig', 'src/Kconfig')
    if not all((root / path).is_file() for path in required):
        hint = 'set RTT_ROOT to a complete v5.2.2 checkout' if external else f'move {RTT} aside and retry'
        raise ValueError(f'incomplete RT-Thread tree: {root}; {hint}')
    return root


def fetch_rt_thread():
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
        subprocess.run(['git', 'sparse-checkout', 'set', 'include', 'src', 'tools', 'components',
                        'libcpu/risc-v/common', 'bsp/hpmicro/hpm5301evklite'], cwd=src, check=True)
        src.rename(RTT)


def compiler():
    try:
        cc = cross_tool('gcc')
        version = subprocess.check_output([cc, '-dumpfullversion'], text=True).strip()
        if version != GCC_VERSION:
            raise ValueError(f'{cc}: expected GCC {GCC_VERSION}, got {version}')
        return cc
    except (OSError, ValueError, subprocess.CalledProcessError):
        # Only a PATH candidate may be replaced by a download.
        if os.environ.get('CROSS_COMPILE') or GCC.is_dir():
            raise
    archive(GCC, f'https://github.com/RT-Thread/toolchains-ci/releases/download/v1.4/{GCC.name}.tar.gz',
            'bd857242b7c64b1a98c56b35bc801864ac4205d03f383c7010a90c5d0bb9549a')
    return cross_tool('gcc')


def build(mode, verbose=False):
    from tools.build.config import generate

    rtt = rt_thread()
    generate(rtt, mode)
    # SConscript changes directory; both RT-Thread and clangd locate Newlib via this driver.
    cc = os.path.abspath(compiler())
    archive(SDK, 'https://codeload.github.com/hpmicro/rtt-pkg-hpm-sdk/zip/refs/tags/v1.10.0',
            '7552d7b7354c804468e7597c5e2796371bbbd1e692933f85afa8fef183e1fed6')
    jobs = len(os.sched_getaffinity(0))
    flags = [] if verbose else ['--silent']
    subprocess.run([sys.executable, '-m', 'SCons', '-Q', f'-j{jobs}', f'mode={mode}',
                    f'cc={cc}', f'rtt={rtt}', *flags], check=True)


def programmer():
    archive(HPM, f'https://github.com/hpmicro/hpm_manufacturing_tool/releases/download/v0.7.0/{HPM.name}.tar.gz',
            '6d87224d594336537a1dc4265b97e112de0078bef7a9157a0f1d368bd98846da')
    os.environ['HPM_CMD'] = str(HPM / 'hpm_manufacturing_cmd')


if __name__ == '__main__':
    from tools import task

    with task() as (mode, verbose):
        build(mode, verbose == '-v')
