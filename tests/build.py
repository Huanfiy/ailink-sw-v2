"""CI firmware checks. Run in a clean checkout after the default Loop build."""

import json
from pathlib import Path
import shlex
import subprocess

from tools.build.config import CONFIG, tree
from tools.build.prepare import rt_thread


def check(pool):
    out = Path('build/loop')
    header = (out / 'app/rtconfig.h').read_text()
    assert '#define RT_TICK_PER_SECOND 1000\n' in header
    assert '#define RT_USING_EVENT ' in header
    for name in ('RT_USING_HEAP', 'RT_USING_FINSH', 'RT_USING_DEVICE'):
        assert f'#define {name} ' not in header, name
    assert ('#define RT_USING_MEMPOOL ' in header) == pool

    db = json.loads(Path('build/compile_commands.json').read_text())
    assert any(row['file'].endswith('/src/mempool.c') for row in db) == pool
    app, boot = [shlex.split(row['command']) for row in db if row['file'] == 'common/descriptors.c']
    for flag in ('-D__RTTHREAD__', '-DAILINK_UART_LOOP', f'-I{out}/app'):
        assert flag in app and flag not in boot, flag
    assert '-D__RT_KERNEL_SOURCE__' not in app
    return (out / 'boot.elf').read_bytes(), (out / 'app.elf').read_bytes()


if __name__ == '__main__':
    config = tree(rt_thread())
    config.load_config()
    boot, app = check(False)
    config.syms['RT_USING_MEMPOOL'].set_value('y')
    # Never replace a developer's saved configuration.
    CONFIG.touch(exist_ok=False)
    try:
        config.write_config(save_old=False)
        subprocess.run(['./run.sh', 'build', 'loop'], check=True)
        new_boot, new_app = check(True)
        assert new_boot == boot and new_app != app
    finally:
        CONFIG.unlink()
    subprocess.run(['./run.sh', 'build', 'loop'], check=True)
    assert check(False) == (boot, app)
