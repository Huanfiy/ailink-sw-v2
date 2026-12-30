"""Resolve the App configuration before SCons selects RT-Thread sources."""

import os
from pathlib import Path
import sys

from kconfiglib import Kconfig, KconfigError

CONFIG = Path('build/.config')


def tree(rtt):
    os.environ.update(RTT_DIR=str(rtt), KCONFIG_CONFIG=str(CONFIG), CONFIG_='CONFIG_', srctree='.')
    try:
        return Kconfig()
    except KconfigError as exc:
        raise ValueError(str(exc)) from exc


def generate(rtt, mode):
    config = tree(rtt)
    config.load_config()
    # No heap or secondary CPU; the USB workers need priorities up to 14.
    for name in ('RT_USING_HEAP', 'RT_USING_SMP', 'RT_USING_AMP', 'RT_USING_MSH',
                 'RT_THREAD_PRIORITY_8', 'RT_USING_DFS'):
        if config.syms[name].tri_value:
            raise ValueError(f'{name} is not supported by ailink; change it with ./run.sh menuconfig')
    config.config_prefix = ''  # RT-Thread consumes RT_* rather than CONFIG_RT_*.
    out = CONFIG.parent / mode / 'app'
    out.mkdir(parents=True, exist_ok=True)
    config.write_autoconf(str(out / 'rtconfig.h'), header='#pragma once\n\n')


if __name__ == '__main__':
    from tools import task
    from tools.build.prepare import rt_thread

    with task():
        if not sys.stdin.isatty() or not sys.stdout.isatty() or os.environ.get('TERM', 'dumb') == 'dumb':
            raise ValueError('menuconfig requires an interactive terminal')
        from menuconfig import menuconfig

        CONFIG.parent.mkdir(exist_ok=True)
        menuconfig(tree(rt_thread()))
