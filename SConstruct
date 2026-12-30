# SPDX-License-Identifier: Apache-2.0
import os
from pathlib import Path
from time import monotonic

from SCons.Node import up_to_date
from tools.build.images import emit, seal
from tools.build.prepare import GCC_VERSION, RTT, SDK
from tools.build.report import header, report

mode = ARGUMENTS['mode']
out = Path('build') / mode
rtt = Path(os.environ.get('RTT_ROOT') or RTT).expanduser().resolve()
soc = SDK / 'soc/HPM5300/HPM5301'
usb = rtt / 'components/drivers/usb/cherryusb'
started = monotonic()
header(mode, GCC_VERSION)

# Clang tools resolve the GCC installation relative to the driver, not the editor's cwd.
cc = os.path.abspath(ARGUMENTS['cc'])
arch = ['-march=rv32imafc', '-mabi=ilp32f', '-mcmodel=medlow']
# SCons passes in-tree sources as relative paths, external ones as absolute paths.
maps = [f'{Path.cwd()}=.', f'{Dir(str(rtt)).path}=rt-thread']
opt = (['-Og', '-fno-omit-frame-pointer', '-fno-optimize-sibling-calls', '-DAILINK_DEBUG']
       if mode == 'debug' else ['-Os', '-DNDEBUG'])
base = Environment(
    ENV={'PATH': os.environ['PATH'], 'SOURCE_DATE_EPOCH': os.environ.get('SOURCE_DATE_EPOCH', '0')},
    CC=cc, AS=cc, LINK=cc,
    # GCC 10 does not pass -ffile-prefix-map to GAS for preprocessed .S files.
    ASFLAGS=arch + ['-Wa,--debug-prefix-map,' + item for item in maps] + ['-g'],
    CCFLAGS=arch + ['-ffile-prefix-map=' + item for item in maps] + opt + [
        '-g', '-std=gnu11', '-ffunction-sections', '-fdata-sections', '-fno-common',
        '-Werror=implicit-function-declaration'],
    LINKFLAGS=arch + ['--specs=nano.specs', '--specs=nosys.specs', '-nostartfiles', '-Wl,--gc-sections'])
base.Tool('compilation_db')

# Share source paths, never objects. Both images have their own defines and startup.
Export('rtt', 'soc', 'usb', 'mode')
core, drivers = SConscript('board/SConscript', exports='base')
image, control, cherry = SConscript('common/SConscript')


def shared(env):
    project = env.Clone()
    project.Append(CCFLAGS=['-Wall', '-Wextra'])
    return project, [(project, [image, *core, *control]), (env, cherry + drivers)]


def link(name, recipe):
    env = base.Clone()
    groups, script, symbols = SConscript(recipe, exports='env shared')
    objects = []
    for compiler, files in groups:
        for src in map(Path, files):
            rel = Path('rtt') / src.relative_to(rtt) if src.is_relative_to(rtt) else src
            objects += compiler.Object(str(out / name / rel.with_suffix('.o')), str(src))
    mapfile = str(out / f'{name}.map')
    defs = [f'-Wl,--defsym={key}={value}' for key, value in symbols.items()]
    env.Append(LINKFLAGS=defs + ['-T', str(script), '-Wl,-Map=' + mapfile])
    linked = env.Command([str(out / f'{name}.elf'), mapfile], objects,
                         [Action('$LINKCOM'), Action(seal, None)])
    env.Depends(linked, [str(script), 'tools/build/images.py'])
    return linked[0]


# clangd uses the first command for a shared file. Keep both in the database.
app = link('app', 'applications/SConscript')
boot = link('boot', 'bootloader/SConscript')
artifacts = base.Command([str(out / f) for f in ('boot.bin', 'app.bin', 'images.json')],
                         [boot, app], Action(emit, None))
base.Depends(artifacts, ['board/layout.py', 'tools/build/images.py'])


def summary(target, source, env):
    status = 'Up to date' if all(node.get_state() == up_to_date for node in source) else 'Built'
    report(out, status, monotonic() - started)


summary_target = base.Alias('summary', [boot, app, *artifacts], Action(summary, None))
AlwaysBuild(summary_target)
base.Depends(summary_target, base.CompilationDatabase('build/compile_commands.json'))
Default(summary_target)
