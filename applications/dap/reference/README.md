# Arm CMSIS-DAP (Apache-2.0)

`DAP.c`, `DAP.h` and `SW_DP.c` are verbatim copies of the [Arm reference implementation](https://github.com/ARM-software/CMSIS-DAP) carried by ailink V1 (`b3f879d`, `applications/usb_bridge/dap/`). Keep these files read-only. See [LICENSE](LICENSE).

The HPM5301 port, including the RISC-V delay override, lives in `board/dap/`. No CMSIS-Core or V1 checkout is needed to build.
