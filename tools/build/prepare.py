"""Fetch pinned build inputs on first use. Publish only complete, verified directories."""

import hashlib
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

PACKAGES = Path('packages')
SDK = PACKAGES / 'rtt-pkg-hpm-sdk-1.10.0'
GCC_VERSION = '13.2.0'
GCC = PACKAGES / 'rv32imac_zicsr_zifencei_multilib_b_ext-linux'
ARCH = ['-march=rv32imafc_zicsr_zifencei', '-mabi=ilp32f', '-mcmodel=medlow']
GCC_SHA256 = '8159b4998c03490985a2cdb1dfb7ffe4fa6318651fab05f5a1b28f7c1eebc540'
NANO_SHA256 = '69303e523a91d197e6b29df8d41e385e00ee3c6c29a4cea837f7f98b9863ebbc'
RTT = PACKAGES / 'rt-thread-v5.2.2'
HPM = PACKAGES / 'HPMicro_Manufacturing_Tool_v0.7.0'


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


def cross_tool(name):
    archive(GCC, f'https://github.com/hpmicro/riscv-gnu-toolchain/releases/download/2023.10.18/{GCC.name}.tar.gz',
            '550e867c86d14e0a1fddfde4d9316f7485a396474311c5d8ab61ebff5492ce17')
    return (GCC / 'bin' / f'riscv32-unknown-elf-{name}').resolve()


def compiler():
    cc = cross_tool('gcc')
    if hashlib.sha256(cc.read_bytes()).hexdigest() != GCC_SHA256:
        raise ValueError(f'{cc}: expected HPMicro GCC {GCC_VERSION} (2023.10.18)')
    nano = subprocess.check_output([cc, *ARCH, '-print-file-name=libc_nano.a'], text=True).strip()
    if hashlib.sha256(Path(nano).read_bytes()).hexdigest() != NANO_SHA256:
        raise ValueError(f'{nano}: expected HPMicro Newlib-nano (2023.10.18)')
    return cc


def build(mode, verbose=False):
    from tools.build.config import generate

    rtt = rt_thread()
    generate(rtt, mode)
    cc = compiler()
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
