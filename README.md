# ailink-sw-v2

`ailink v2.0`（HPM5301IEG1）的独立固件工程。延续 ailink V1 的双路串口桥、SWD 探针和两级启动；新增第三路虚拟串口 `aicli`，把 GPIO、状态查询和升级入口收进终端。

**已上板：双路 10 Mbaud 串口桥、8 路 GPIO、CMSIS-DAP v2、`aicli` 和单线升级。** Linux 已测双路 UART 片内环回及外部交叉、GPIO 本脚回读、H7 Flash 烧录与 GDB；Windows 11 已验证系统自带的三路 COM、WinUSB 探针和 Boot 单 COM 升级。GPIO 跨脚、实际位宽和活动灯方向待验。

[系统架构](docs/design/architecture.md) · [接线、供电与验收](docs/design/bringup.md) · [KiCad 硬件设计](https://github.com/Huanfiy/ailink-hw-v2) · [Apache-2.0](LICENSE)

App `1209:A152`、Boot `1209:A153` 目前仅用于本地样板，尚未获 [pid.codes](https://pid.codes/howto/) 分配。正式发布固件前须取得授权。

## 首版边界

| 使用场景 | 入口 | 首版交付 |
| --- | --- | --- |
| 两路高速串口 | CDC0 / CDC1 | USB HS 下两路独立、透明、同时 10 Mbaud 全双工 |
| 人和脚本控制 | CDC2 / `aicli` | 行命令、稳定 `OK` / `ERR`，8 路数字 GPIO、版本、诊断与升级入口 |
| 调试外部目标 | CMSIS-DAP v2 | USB bulk → SWD，含目标开漏 nRESET；不做 JTAG / SWO |
| 日常升级 | `fw update` → Boot CDC | 一根 USB 线，自动重连、YMODEM-1K 传包、回读版本；断刷可重传 |
| 开发、空板、Boot 损坏 | V1 → J6 | UART0 ROM ISP、硬复位、早期日志和可离线解析的崩溃转储，不依赖 V2 USB |

**USB 速率看 `stat`**：HS（480 Mbit/s）用于满载验收。FS（12 Mbit/s）保留枚举、USB 升级与恢复、`aicli`、GPIO、普通串口和基础 SWD 通信，不保证高速吞吐。两种速率共用同一份固件。

自动验收工具运行于 Linux。PWM、ADC、SPI、I²C、硬件流控后置；不兼容 V1 的 EP0 GPIO/PWM 私有命令，不移植外置 Flash 文件系统。

## 一根 USB-C 线升级

V2 须已安装支持 USB 升级的 Boot。Linux 需 Python 3.10+（含 venv）、`lrzsz` 的 `sb` 和串口读写权限。关闭占用控制口的终端；拿到带镜像头的 `app.bin` 即可升级，不需要 V1、交叉工具链或 SDK。

```bash
./run.sh update build/release/app.bin    # 可替换为收到的 app.bin 路径
```

多台板加 `--uid <V2序列号>`。工具先校验镜像，再从 `aicli` 切换到 Boot 单 CDC，经 YMODEM-1K 发送，重连同一 UID 并核对 `info` 的构建 ID。看到 `verified App` 才算成功。**断刷后重跑同一条命令**，已在 Boot 则直接重传。单槽不保留旧版，不会改写 Boot 或自动转用 J6。

手动操作：按 `/dev/serial/by-id/` 选同一 UID 下**以 `-if04` 结尾**的控制口，发送 `help`、`info`、`stat` 或 `fw update`（LF / CRLF）。收到 `OK reboot=boot` 后切到同 UID 的 **Boot `if00`**，用终端的二进制 YMODEM 发送单个 `app.bin`，完成后回到 App `if04` 查 `info`。不要把 App 的 `if00` 当成升级口。

**断刷测试不是日常升级。** `./run.sh test upgrade <app.bin> --uid <V2序列号>` 会故意中断传输并擦写 App，仅限专用样板，见[升级验收](docs/design/bringup.md)。

## 端口与自测

App 的 USB 产品名是 `ailink V2 CMSIS-DAP CLI-if04`。`CLI-if04` 提示控制口位置，**三个串口的 by-id 名称中都会出现它**。按序列号和接口号选择，确认 `if04` 的接口名为 `aicli` 后再发送 `help`，不要向 `if00`（TX1/RX1）或 `if02`（TX2/RX2）试发命令。

```text
gpio get          # dir=0x.. level=0x..，bit 0–7 对应 G0–G7；dir=1 是输出
gpio out G0 1     # 确定未接其他输出后才驱动
gpio in G0        # 释放，关闭终端不会自动释放
stat              # USB、运行时间、环回位图、灯及两路摘要
stat 0            # CDC0 详细计数；另一路用 stat 1
```

```bash
./run.sh test gpio            # 逐脚驱动，须先断开负载；四对跳线接好后加 --paired
./run.sh test uart --cross    # 普通固件 + TX1→RX2、TX2→RX1；默认 60 秒
```

无跳线时可单独构建、刷入 `loop` 测试镜像，完成后必须刷回普通 App：

```bash
./run.sh build loop && ./run.sh update build/loop/app.bin
./run.sh test uart --seconds 600 --dap    # --dap 仅在另接自供电 SWD 目标时使用
./run.sh build && ./run.sh update build/release/app.bin
```

`loop` 使用两路 UART 的 `MCR.LOOP`，不复用外部 TX/RX。`stat` 中 `loop=3` 为双路内环，`loop=0` 为普通固件。脚本在发送前校验 HS 和模式，**不会自动刷写或切换模式**。接线、判据和实测见[开发与验收](docs/design/bringup.md)。

## SWD 验收

自供电的单目标 SWD 板接 J2.8 SWCLK、J2.10 SWDIO 和 GND；J2.2 / J2.6 电源脚不接，勿并接另一只探针。

Linux 需 `libusb`、V2 串口和原始 USB 节点读写权限，`dialout` 本身不覆盖 DAP。优先使用发行版的 [OpenOCD udev 规则](https://github.com/openocd-org/openocd/blob/master/contrib/60-openocd.rules)：`*CMSIS-DAP*` 按产品名匹配，通过 `uaccess` 或 `plugdev` 授权，不限单板序列号。若系统缺少该规则，安装后重载规则并重新插拔设备。仅用串口或升级无需原始 USB 权限。

```bash
./run.sh test usb       # 产品名、if04、当前速率的包长、BOS 和 MS OS 2.0，无需 SWD 目标
./run.sh test dap       # 多台 V2 加 --uid <V2序列号>，不需要 V1
```

[探针验收](tests/hil/dap.py)检查 CMSIS-DAP 能力和包队列，以首次读取的 DPIDR 为基准校验后续块读，不访问 AP、停核或改写目标内存。`--seconds N` 请求 8 MHz 持续读取。需要 `TARGETSEL` 选核的多点 SWD 和芯片专用调试请用 OpenOCD 等工具。H7 烧录与 GDB 实测见[验收记录](docs/design/bringup.md)。

## 构建

Linux x86-64，需 Python 3.10+（含 venv）、curl、unzip、GNU RV32 交叉工具链和仓外 RT-Thread `v5.2.2`（`ddf52e2c`）。默认 `RTT_ROOT=~/SDK/rt-thread`，`CROSS_COMPILE=riscv64-unknown-elf-`。已验证 GCC `10.2.0` 的 `rv32imafc/ilp32f` multilib、newlib-nano 和 nosys；前缀中的 64 不代表输出为 RV64。

```bash
./run.sh test offline   # 主机 cc + Python，协议回归，无需硬件、交叉工具链或 HPM SDK
./run.sh build          # 默认 release；首次自动准备 .venv 和校验过的 HPM SDK
./run.sh build debug    # -Og，保留帧指针
```

`build/{debug,release}/` 生成各自的 ELF、MAP、`boot.bin` 和带 256 B 镜像头的 `app.bin`。`images.json` 记录实际载入地址、入口、长度、构建 ID 和 SHA-256。符号归档在 `build/symbols/<ID>/`。复现构建默认 `SOURCE_DATE_EPOCH=0`，RT-Thread 横幅日期不是版本依据。

## J6 开发与调试

按[五线接法](docs/design/bringup.md)确认 V2 独立供电、V1 两根 GPIO 空闲。主机需 `libusb`、`fuser`、`tar`，以及 V1 的 USB 和串口读写权限。首次调用自动下载并校验先楫 Linux 工具。

```bash
./run.sh test rom      # 复位进 ISP，临时配置 ILM 并回读 NOR，不擦写 Flash
./run.sh dev --boot    # 空板首刷 / Boot 变更：允许更新两个分区
./run.sh dev           # 日常构建 Debug、只更新 App、回读校验并等 READY
./run.sh log           # 只监听 UART0，自动保存并解码；Ctrl+C 退出
./run.sh test fault    # 复位 10 次并注入 5 类故障，需板上已运行匹配的 Debug 镜像
./run.sh log build/runs/<轮次>/illegal.uart   # 离线重放首个转储
```

多台 V1 加 `--uid <V1序列号>`。`dev` 和台架测试会复位 V2，互斥使用串口，退出释放 PB0/PB1；先结束 `log` 再运行。`dev` 不允许默默重刷 Boot。故障转储不写 Flash，需主机在故障发生时监听，原始记录保存在 `build/runs/`。

## 工程框架

```text
run.sh + SConstruct              统一入口，Boot 与 App 分别编译、链接、生成镜像
bootloader/                      裸机启动裁决、单 CDC、YMODEM 接收、Flash 安装
applications/                    RT-Thread App
  aicli.c                        CDC2 行协议、状态查询与升级入口
  usb_bridge/                    CDC 线路控制、双路 DMA 数据泵与主机读门控
  usb_app.c                      App 专用端点注册与 USB 事件分发
  dap/                           DAP 传输、命令校验和 Arm 参考实现
  diag/                          分路运行计数、状态查询与活动灯采样
common/                          镜像校验、USB 描述符与控制口；不依赖 RTOS
board/                           本板引脚、时钟、启动/陷阱入口、链接布局、HPM 外设适配
packages/                        按版本获取的只读依赖
tools/build/                     镜像封装、符号与内存报告
tools/host/                      设备发现、USB 升级、J6 烧录与 ROM 预检、转储解码
tests/offline/                   主机 C + Python 离线回归，无需接板
tests/hil/                       实板验收，按测试项接 V2、V1 台架或 SWD 目标
docs/design/                     当前设计与台架验收依据
```

- **App**：RT-Thread `v5.2.2` + 内置 CherryUSB + HPM SDK。以 `$RTT_ROOT/bsp/hpmicro/hpm5301evklite` 为起点，新建本板 BSP。固定 [rtt-pkg-hpm-sdk v1.10.0](https://github.com/hpmicro/rtt-pkg-hpm-sdk/tree/v1.10.0)。当前裁剪配置在 `board/rtconfig.h`，静态线程，无堆；沿用参考 BSP 的启动与陷阱入口，不执行其 EVK 板级初始化。
- **Boot**：独立裸机目标，复用相同版本的 HPM SDK、CherryUSB 设备栈与最小板级代码，不链接 RT-Thread 或 App。`board/layout.py` 定义分区和 NOR 参数，`tools/build/images.py` 用实际 ELF 装载段检查启动头与分区边界。
- **依赖方向**：业务 → 板级接口 / 协议栈 → SDK。寄存器和 DMA 细节只进 `board/`；内核和第三方只读。沿用 V1 静态资源、短 ISR、错误上报原则；保留 CMSIS-DAP 参考实现及许可，替换平台动作。V1 和硬件仓只作参考，不参与构建。

## 开源许可

本仓原创固件、工具和文档采用 [Apache License 2.0](LICENSE)。[Arm CMSIS-DAP 参考实现](applications/dap/reference/README.md)保留原始版权和许可。外部依赖遵循各自许可，分发固件时需一并提供适用的版权与许可声明，包括 [HPM SDK 的 BSD-3-Clause](https://github.com/hpmicro/rtt-pkg-hpm-sdk/blob/v1.10.0/LICENSE)。[硬件工程](https://github.com/Huanfiy/ailink-hw-v2)独立采用 CERN-OHL-P-2.0。
