# SPDX-License-Identifier: Apache-2.0
import os
from pathlib import Path
import sys
from time import monotonic

from SCons.Node import up_to_date
from board import layout
from tools.build.images import emit, seal
from tools.build.prepare import GCC_VERSION, RTT, SDK
from tools.build.report import header, report

mode = ARGUMENTS.get('mode', 'release')
out = Path('build') / mode
rtt = Path(os.environ.get('RTT_ROOT') or RTT).expanduser().resolve()
startup = rtt / 'bsp/hpmicro/hpm5301evklite/startup/HPM5301'
cpu = rtt / 'libcpu/risc-v/common'
sdk = SDK
soc = sdk / 'soc/HPM5300/HPM5301'
usb = rtt / 'components/drivers/usb/cherryusb'
dap = Path('applications/dap')
arm_dap = dap / 'reference'
if not (startup / 'startup.c').is_file():
    sys.exit('Set RTT_ROOT to RT-Thread v5.2.2')

started = monotonic()
header(mode, GCC_VERSION)
cc = ARGUMENTS['cc']
arch = ['-march=rv32imafc', '-mabi=ilp32f', '-mcmodel=medlow']
maps = [f'{Path.cwd()}=.', f'{rtt}=rt-thread']
paths = ['-ffile-prefix-map=' + item for item in maps]
# GCC 10 does not pass -ffile-prefix-map to GAS for preprocessed .S files.
asm_paths = ['-Wa,--debug-prefix-map,' + item for item in maps]
opt = (['-Og', '-fno-omit-frame-pointer', '-fno-optimize-sibling-calls', '-DAILINK_DEBUG']
       if mode == 'debug' else ['-Os', '-DNDEBUG'])
base = Environment(
    ENV={'PATH': os.environ['PATH'], 'SOURCE_DATE_EPOCH': os.environ.get('SOURCE_DATE_EPOCH', '0')},
    CC=cc, AS=cc, LINK=cc, ASFLAGS=arch + asm_paths + ['-g'],
    CCFLAGS=arch + paths + opt + ['-g', '-std=gnu11', '-ffunction-sections', '-fdata-sections',
                          '-fno-common', '-Werror=implicit-function-declaration'],
    LINKFLAGS=arch + ['--specs=nano.specs', '--specs=nosys.specs', '-nostartfiles', '-Wl,--gc-sections'],
    CPPDEFINES=['HPM5301', 'FLASH_XIP=1', 'USE_NONVECTOR_MODE=1',
                'DISABLE_IRQ_PREEMPTIVE=1', 'HPM_SDK_L1C_NO_REENTRANT=1',
                ('BOARD_ID', layout.BOARD_ID), ('APP_MAGIC', layout.APP_MAGIC),
                ('APP_HEADER_SIZE', layout.PAGE_SIZE), ('APP_BASE', layout.APP_BASE),
                ('APP_SIZE', layout.APP_SIZE)],
    CPPPATH=['board', 'common', str(soc), str(soc / 'boot'), str(soc.parent / 'ip'),
             str(sdk / 'components/usb/device'), str(usb / 'core'), str(usb / 'common'),
             str(usb / 'class/cdc'), str(usb / 'port/hpmicro'),
             str(sdk / 'arch'), str(sdk / 'arch/riscv/l1c'), str(sdk / 'drivers/inc')])

common = [Path('common/image.c'), Path('board/console.c'), Path('board/watchdog.c'),
          Path('board/fault_entry.S'), Path('board/fault.c'), Path('board/usb.c'),
          Path('common/control.c'), Path('common/descriptors.c'),
          usb / 'core/usbd_core.c', usb / 'class/cdc/usbd_cdc_acm.c',
          usb / 'port/hpmicro/usb_dc_hpm.c', usb / 'port/hpmicro/usb_glue_hpm.c',
          sdk / 'components/usb/device/hpm_usb_device.c', sdk / 'drivers/src/hpm_usb_drv.c',
          sdk / 'drivers/src/hpm_ewdg_drv.c', soc / 'hpm_clock_drv.c', soc / 'hpm_sysctl_drv.c',
          sdk / 'drivers/src/hpm_pllctlv2_drv.c', sdk / 'drivers/src/hpm_uart_drv.c',
          sdk / 'arch/riscv/l1c/hpm_l1c_drv.c']


def link(name, env, script, symbols, sources):
    # Never let SCons put intermediate objects into the shared RTT checkout.
    objects = []
    kernel_env = env.Clone()
    kernel_env.Append(CPPDEFINES=['__RT_KERNEL_SOURCE__'])
    project_env = env.Clone()
    project_env.Append(CCFLAGS=['-Wall', '-Wextra'])
    for src in common + sources:
        if src.is_relative_to(rtt):
            rel = Path('rtt') / src.relative_to(rtt)
            compiler = kernel_env if src.parent == rtt / 'src' else env
        else:
            rel = src
            compiler = env if src.is_relative_to(sdk) or src.parent == arm_dap else project_env
        objects += compiler.Object(str(out / name / rel.with_suffix('.o')), str(src))
    mapfile = str(out / f'{name}.map')
    defs = [f'-Wl,--defsym={key}={value}' for key, value in symbols.items()]
    env.Append(LINKFLAGS=defs + ['-T', str(script), '-Wl,-Map=' + mapfile])
    linked = env.Command([str(out / f'{name}.elf'), mapfile], objects,
                         [Action('$LINKCOM'), Action(seal, None)])
    env.Depends(linked, [str(script), 'tools/build/images.py'])
    return linked[0]


boot = base.Clone()
boot.Append(LINKFLAGS=['-Wl,--wrap=irq_handler_trap'])
option = '{' + ','.join(hex(x) for x in layout.NOR_OPTION) + '}'
boot.Append(CPPDEFINES=[('NOR_OPTION', option), ('BOOT_SIZE', layout.BOOT_SIZE),
                        ('SECTOR_SIZE', layout.SECTOR_SIZE), ('FLASH_BASE', layout.FLASH_BASE)])
boot_elf = link('boot', boot, soc / 'toolchains/gcc/flash_xip.ld',
                {'_flash_size': layout.BOOT_SIZE, '_stack_size': 8192, '_heap_size': 0},
                [Path('bootloader/main.c'), Path('bootloader/ymodem.c'), Path('board/flash.c'),
                 soc / 'boot/hpm_bootheader.c', soc / 'system.c',
                 soc / 'toolchains/gcc/start.S', soc / 'toolchains/reset.c', soc / 'toolchains/trap.c'])

app = base.Clone()
if mode == 'loop':
    app.Append(CPPDEFINES=['AILINK_UART_LOOP'])
app.Append(CPPPATH=[str(rtt / 'include'), str(cpu), str(dap), str(arm_dap), 'board/dap',
                    'applications/usb_bridge', 'applications/diag'],
           CPPDEFINES=['__RTTHREAD__'],
           LINKFLAGS=['-Wl,--wrap=SW_handler', '-Wl,--wrap=usbd_initialize'])
kernel = 'clock components cpu_up defunct idle ipc irq kservice object scheduler_comm scheduler_up thread timer'
klibc = 'kerrno kstdio kstring rt_vsnprintf_tiny'
app_elf = link('app', app, Path('board/app.ld'),
               {'_app_entry': layout.APP_BASE + layout.PAGE_SIZE,
                '_app_limit': layout.APP_BASE + layout.APP_SIZE},
               [Path('applications/main.c'), Path('applications/aicli.c'), Path('board/rt_board.c'),
                Path('board/user_io.c'), Path('applications/usb_app.c'), dap / 'probe.c', dap / 'command.c',
                arm_dap / 'DAP.c', arm_dap / 'SW_DP.c', Path('board/bridge_uart.c'),
                Path('applications/usb_bridge/bridge.c'), Path('applications/diag/diag.c'),
                Path('board/lights.c'), sdk / 'drivers/src/hpm_gptmr_drv.c', sdk / 'drivers/src/hpm_dmav2_drv.c',
                startup / 'startup.c', startup / 'trap.c', startup / 'toolchains/gcc/start.S',
                startup / 'toolchains/gcc/port_gcc.S', cpu / 'context_gcc.S', cpu / 'interrupt_gcc.S',
                cpu / 'cpuport.c', cpu / 'trap_common.c'] +
               [rtt / 'src' / (s + '.c') for s in kernel.split()] +
               [rtt / 'src/klibc' / (s + '.c') for s in klibc.split()])

artifacts = base.Command([str(out / f) for f in ('boot.bin', 'app.bin', 'images.json')],
                         [boot_elf, app_elf], Action(emit, None))
base.Depends(artifacts, ['board/layout.py', 'tools/build/images.py'])


def summary(target, source, env):
    status = 'Up to date' if all(node.get_state() == up_to_date for node in source) else 'Built'
    report(out, status, monotonic() - started)


# Only the report runs unconditionally; linking and packaging stay incremental.
summary_target = base.Alias('summary', [boot_elf, app_elf, *artifacts], Action(summary, None))
AlwaysBuild(summary_target)
Default(summary_target)
