# ailink V2

[![CI](https://github.com/Huanfiy/ailink-sw-v2/actions/workflows/ci.yml/badge.svg)](https://github.com/Huanfiy/ailink-sw-v2/actions/workflows/ci.yml)
[![Host: Linux | Windows 11](https://img.shields.io/badge/Host-Linux%20%7C%20Windows%2011-4c9c65)](docs/validation.md#4-usb-与外部接口)
[![MCU: HPM5301](https://img.shields.io/badge/MCU-HPM5301-e58b36)](https://www.hpmicro.com/Public/Uploads/uploadfile/files/20250205/HPM5300DSV011.pdf)
[![RTOS: RT-Thread](https://img.shields.io/badge/RTOS-RT--Thread-d43832)](https://github.com/RT-Thread/rt-thread)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-007ec6)](LICENSE)

![开发机通过 USB-C 连接 ailink V2：脚本经 if04 控制 8 路 GPIO，if00 和 if02 各提供一路 10 Mbaud 串口，GDB 经 if06 调试 SWD 目标](docs/images/ailink.svg)

**用一根 USB-C 线，同时收两路串口日志、用脚本控制 GPIO、用 GDB 调试目标板。**

ailink 是面向嵌入式工程师的开源自动化调试工具。两路串口专门收发目标板数据，控制命令走独立的 `aicli` 口。

[硬件与引脚](https://github.com/Huanfiy/ailink-hw-v2#引脚与接线速查) · [构建与首刷](CONTRIBUTING.md#build) · [固件架构](docs/architecture.md) · [实板数据](docs/validation.md)

## 即插即用

接上 USB-C，Linux 和 [Windows 11](docs/validation.md#windows) 使用系统驱动即可识别三个串口和一个 CMSIS-DAP v2 探针。

用串口终端打开 `aicli` 控制口：

- **Linux**：在 `/dev/serial/by-id/` 中选文件名**末尾为 `-if04`** 的串口。三个串口名都含有 `CLI-if04`。
- **Windows**：在设备管理器中选硬件 ID 含 `MI_04` 的 COM 口。

输入 `info` 并按回车，即可读到板型、序列号和固件构建 ID：

```text
OK board=ailink-v2 uid=… build=…
```

输入 `help` 列出命令，`stat` 查看 USB 速率和串口计数，`gpio get` 读取 G0–G7 的方向与电平。

## 连接目标板

目标信号为 **3.3 V**。ailink 与目标板共地。目标板自供电时，`5V` 和 `3V3` 两个电源脚留空。

### 双路 UART

`if00`（Windows `MI_00`）对应 TX1/RX1，`if02`（`MI_02`）对应 TX2/RX2。TX 接对端 RX。采集启动日志时，**先按目标波特率打开串口，再复位目标板**。

`stat` 显示 `usb=HS` 时，[两路已同时跑通 10 Mbaud 全双工](docs/validation.md#uart)。

### SWD 调试

先断开其他探针。按 ailink 背面丝印接线：`CLK` 接目标板的 `SWCLK`，`DIO` 接 `SWDIO`，`GND` 接 `GND`。

在调试器中选择 **CMSIS-DAP v2** 和 **SWD**。使用 GDB 时通过 OpenOCD 连接探针。

### GPIO 控制

确认 G0 未接其他输出，再从控制口逐行发送。**关闭终端后引脚仍保持输出**，用 `gpio in G0` 释放：

```text
gpio out G0 1
gpio get
gpio in G0
```

例如，`gpio get` 返回 `OK dir=0x01 level=0x05`，表示只有 G0 配成输出，G0 和 G2 读到高电平。

## 自动化与固件

- **Linux 自动化**：单独下载 [run.sh](run.sh)，用 `bash run.sh cli info` 读取板上信息。见[脚本调用](CONTRIBUTING.md#cli)。
- **固件升级**：通过 USB [更新 App](CONTRIBUTING.md#update)。空板或 Boot 损坏请走 [J6 首刷](CONTRIBUTING.md#j6)。

## 许可

本仓原创代码和文档采用 [Apache-2.0](LICENSE)。[Arm CMSIS-DAP 参考实现](applications/dap/reference/README.md)和 [HPM SDK](https://github.com/hpmicro/rtt-pkg-hpm-sdk/blob/v1.10.0/LICENSE)遵循各自许可。[硬件设计](https://github.com/Huanfiy/ailink-hw-v2)采用 CERN-OHL-P-2.0。
