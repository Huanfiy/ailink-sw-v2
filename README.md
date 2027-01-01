# ailink V2

[![CI](https://github.com/Huanfiy/ailink-sw-v2/actions/workflows/ci.yml/badge.svg)](https://github.com/Huanfiy/ailink-sw-v2/actions/workflows/ci.yml)
[![Host: Linux | Windows 11](https://img.shields.io/badge/Host-Linux%20%7C%20Windows%2011-4c9c65)](docs/validation.md#usb)
[![MCU: HPM5301](https://img.shields.io/badge/MCU-HPM5301-e58b36)](https://www.hpmicro.com/Public/Uploads/uploadfile/files/20250205/HPM5300DSV011.pdf)
[![RTOS: RT-Thread](https://img.shields.io/badge/RTOS-RT--Thread-d43832)](https://github.com/RT-Thread/rt-thread)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-007ec6)](LICENSE)

![开发机通过 USB-C 连接 ailink V2：脚本经 if04 控制 8 路 GPIO，if00 和 if02 各提供一路 10 Mbaud 串口，GDB 经 if06 调试 SWD 目标](docs/images/ailink.svg)

**用一根 USB-C 线，同时收两路串口日志、用脚本控制 GPIO、用 GDB 调试目标板。**

ailink 是面向嵌入式工程师的开源自动化调试工具。两路串口专门收发目标板数据，控制命令走独立的 `aicli` 口。

[官网入口](https://ailink.huanfly.com) · [硬件与引脚](https://github.com/Huanfiy/ailink-hw-v2#引脚与接线速查) · [构建与首刷](CONTRIBUTING.md#build) · [固件架构](docs/architecture.md) · [实板数据](docs/validation.md) · [品牌与渠道](#brand)

## 即插即用

接上 USB-C，Linux 和 [Windows 11](docs/validation.md#windows) 使用系统驱动即可识别三个串口和一个 CMSIS-DAP v2 探针，无需安装驱动或本地脚本。

用任意串口终端直接打开控制口（USB 接口描述 `iInterface` 首词为 `aicli`，V2 为 `aicli (send help)`）：

- **Linux**：在 `/dev/serial/by-id/` 中选文件名**末尾为 `-if04`** 的串口。三个串口名都含有 `CLI-if04`。
- **Windows**：在设备管理器中选硬件 ID 含 `MI_04` 的 COM 口。

输入 `help` 并按回车列出顶层命令，输入 `help <cmd>` 查看具体用法；输入 `info` 读取板型、序列号和构建 ID：

```text
OK board=ailink-v2 uid=… build=…
```

`caps` 返回设备声明的能力，`about` 返回上游项目归属，`stat` 查看 USB 速率和串口计数，`gpio get` 读取 G0–G7 的方向与电平。

当 `caps` 包含 `rgb=1` 时，用 `rgb RRGGBB` 接管 D8 状态灯：`rgb 200800` 为暖橙，`rgb FFFFFF` 为全亮白光，`rgb 000000` 熄灯。`rgb get` 查询模式和目标颜色。关闭终端后仍保持，发送 `rgb auto` 或重新插拔 USB 恢复状态指示。

当 `caps` 包含 `cert=1` 时，可用 `cert info` 查看凭证区状态，用 `cert read` 读取[单台产测凭证](docs/architecture.md#unit)。在[设备与固件](https://ailink.huanfly.com/tool.html#device)中可本地验签。升级 App 不签发、不擦除凭证，未签发的设备也可正常工作。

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

- **原生串口与自动化**：对外不提供本地封装脚本。终端、脚本和 AI 直接按 USB `iInterface` 首词 `aicli` 打开控制口，发送 `help` 自发现命令与语法；契约见 [`aicli v1`](docs/architecture.md#aicli-与-gpio)。本仓内开发、测试与升级使用 `./run.sh`（见[开发与贡献](CONTRIBUTING.md#cli)）。
- **固件升级**：[网页工作台](https://ailink.huanfly.com/tool.html)可安装已签名的发行版 App，也可[下载发行包](https://github.com/Huanfiy/ailink-sw-v2/releases/latest)并[离线验签](CONTRIBUTING.md#验证发行包)。自行构建的 App 通过[仓内工具](CONTRIBUTING.md#update)安装。USB 只更新 App，首刷、恢复或更换 Boot 走 [J6](CONTRIBUTING.md#j6)。

<a id="brand"></a>

## 品牌、来源与渠道

品牌说明、验证名录与销售渠道见官网[来源与认证](https://ailink.huanfly.com/brand.html)。原始开源设计与验证资料均以仓库公开内容为准：

- **软件源码**：[Huanfiy/ailink-sw-v2](https://github.com/Huanfiy/ailink-sw-v2)（Apache-2.0，署名见 [NOTICE](NOTICE)）
- **硬件源码**：[Huanfiy/ailink-hw-v2](https://github.com/Huanfiy/ailink-hw-v2)（CERN-OHL-P-2.0）
- **协议与实测证据**：[固件架构与 `aicli v1` 契约](docs/architecture.md#aicli-与-gpio) · [实板数据](docs/validation.md)

| 判断维度 | 建议表达 | 真源、边界与当前状态 |
| --- | --- | --- |
| 原始设计归属 | `ailink by huan` | 指向公开软硬件源码、[NOTICE](NOTICE) 与 V2 `about` 返回值；仅说明设计来源，不代表实物生产方或售后方 |
| 通用工具兼容 | `<产品名> — Compatible with ailink` | 第三方自声明兼容 [`aicli v1`](docs/architecture.md#aicli-与-gpio)；改动硬件或固件的衍生板须使用自有 USB VID/PID、`board` 与 `iManufacturer` |
| 单台出厂检测 | `Unit Verified` | 由[产测台](https://github.com/Huanfiy/ailink-station)签发，核对签名、UID 和[检测标准](https://ailink.huanfly.com/brand.html#qc)。仅适用于记录中的单台设备，不代替型号验证或渠道核验 |
| 官方兼容性验证 | `ailink Verified` | 以[验证名录](https://ailink.huanfly.com/brand.html#verified)的型号、硬件修订、固件构建与实测报告为准，设备自声明不构成验证 |
| 官方出品与售后 | `ailink Official` | 以[官方渠道](https://ailink.huanfly.com/brand.html#channels)为准。第三方成品由对应卖方或生产方承担质量与售后责任，不得仅凭开源固件、复刻硬件或 USB 描述符宣称为官方出品 |

## 许可

本仓原创代码和文档采用 [Apache-2.0](LICENSE)，署名声明见 [NOTICE](NOTICE)。[Arm CMSIS-DAP 参考实现](applications/dap/reference/README.md)和 [HPM SDK](https://github.com/hpmicro/rtt-pkg-hpm-sdk/blob/v1.10.0/LICENSE)遵循各自许可。[硬件设计](https://github.com/Huanfiy/ailink-hw-v2)采用 CERN-OHL-P-2.0。开源许可条款与上方品牌规则独立，Apache-2.0 §6 不授予除合理说明作品来源与保留 `NOTICE` 外的商标使用权。
