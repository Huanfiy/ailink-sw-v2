"""RT-Thread tools import this module to identify the compiler selected by run.sh."""

from pathlib import Path
from SCons.Script import ARGUMENTS

ARCH, CPU = 'risc-v', 'common'
PLATFORM = CROSS_TOOL = 'gcc'
cc = Path(ARGUMENTS['cc'])
EXEC_PATH, CC, PREFIX = str(cc.parent), cc.name, cc.name.removesuffix('gcc')
