# ailink-sw-v2

`ailink v2.0`（HPM5301IEG1）的独立固件工程。延续 [ailink V1](../ailink/README.md) 的双路串口桥、SWD 探针和两级启动；新增第三路虚拟串口 `aicli`，把 GPIO、状态查询和升级入口收进终端。

**M3 探针已上板：CMSIS-DAP v2 经 SWD 读通 STM32H7，OpenOCD 交叉验证通过。** Linux 下 USB HS / FS、`aicli`、单线升级和断刷恢复可用。8 路 GPIO 待做；CDC0、CDC1 仍只枚举，双路高速串口桥在 M4。

[系统架构](docs/design/architecture.md) · [开发与验收](docs/design/bringup.md) · [硬件交接表](../ailink-hw-v2/docs/design/hpm5301-pinout.md) · [供电边界](../ailink-hw-v2/product.md)

## 首版边界

| 使用场景 | 入口 | 首版交付 |
| --- | --- | --- |
| 两路高速串口 | CDC0 / CDC1 | 两路独立、透明、同时 10 Mbaud 全双工，满速目标限 USB HS |
| 人和脚本控制 | CDC2 / `aicli` | 行命令、稳定 `OK` / `ERR`，8 路数字 GPIO、版本、诊断与升级入口 |
| 调试外部目标 | CMSIS-DAP v2 | USB bulk → SWD，含目标开漏 nRESET；不做 JTAG / SWO |
| 日常升级 | `fw update` → Boot CDC | 一根 USB 线，自动重连、YMODEM-1K 传包、回读版本；断刷可重传 |
| 开发、空板、Boot 损坏 | V1 → J6 | UART0 ROM ISP、硬复位、早期日志和可离线解析的崩溃转储，不依赖 V2 USB |

先验收 Linux。PWM、ADC、SPI、I²C、硬件流控后置；不兼容 V1 的 EP0 GPIO/PWM 私有命令，不移植外置 Flash 文件系统。V2 给别人做 SWD 与开发 V2 本身是两条独立链路。

## 一根 USB-C 线升级

适用于已装 M2 Boot 的 V2。Linux 需 Python 3.10+（含 venv）、`lrzsz` 的 `sb` 和串口读写权限。关闭占用控制口的终端；拿到带镜像头的 `app.bin` 即可升级，不需要 V1、交叉工具链或 SDK。

```bash
./run.sh update build/release/app.bin    # 可替换为收到的 app.bin 路径
```

多台板加 `--uid <V2序列号>`。工具先校验镜像，再从 `aicli` 切换到 Boot 单 CDC，经 YMODEM-1K 发送，重连同一 UID 并核对 `info` 的构建 ID。看到 `verified App` 才算成功。**断刷后重跑同一条命令**，已在 Boot 则直接重传。单槽不保留旧版，不会改写 Boot 或自动转用 J6。

手动操作：按 `/dev/serial/by-id/` 选 V2 的 `if04`，发送 `help`、`info`、`stat` 或 `fw update`（LF / CRLF）。收到 `OK reboot=boot` 后切到同 UID 的 **Boot `if00`**，用终端的二进制 YMODEM 发送单个 `app.bin`，完成后回到 App `if04` 查 `info`。不要把 App 的 `if00` 当成升级口。

## SWD 只读验收

自供电 STM32H7 接 J2.8 SWCLK、J2.10 SWDIO 和 GND；J2.2 / J2.6 电源脚不接，勿并接另一只探针。Linux 需 `libusb`、V2 串口和原始 USB 节点读写权限，`dialout` 权限本身不覆盖 DAP。

```bash
./run.sh test dap       # 多台 V2 加 --uid <V2序列号>，不需要 V1
```

[验收工具](tools/host/dap.py)只用 V2 的 `if06` 交换 DAP 命令，验证 UID、包长和 SWD 后读取 `DPIDR` 与 H7 `DBGMCU_IDCODE`，不暂停、复位、解锁或写入目标内存。**只读是验收工具的行为，不是探针的硬件限制**；通用调试器的目标初始化脚本可能写寄存器，见[实测边界](docs/design/bringup.md)。

## 构建

Linux x86-64，需 Python 3.10+（含 venv）、curl、unzip、GNU RV32 交叉工具链和仓外 RT-Thread `v5.2.2`（`ddf52e2c`）。默认 `RTT_ROOT=~/SDK/rt-thread`，`CROSS_COMPILE=riscv64-unknown-elf-`。已验证 GCC `10.2.0` 的 `rv32imafc/ilp32f` multilib、newlib-nano 和 nosys；前缀中的 64 不代表输出为 RV64。

```bash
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
./run.sh test m1       # 复位 10 次并注入 5 类故障，需板上已运行匹配的 Debug 镜像
./run.sh log build/runs/<轮次>/illegal.uart   # 离线重放首个转储
```

多台 V1 加 `--uid <V1序列号>`。`dev` 和台架测试会复位 V2，互斥使用串口，退出释放 PB0/PB1；先结束 `log` 再运行。`dev` 不允许默默重刷 Boot。故障转储不写 Flash，需主机在故障发生时监听，原始记录保存在 `build/runs/`。

## 工程框架（含后续模块）

```text
run.sh + SConstruct              统一入口，Boot 与 App 分别编译、链接、生成镜像
bootloader/                      裸机启动裁决、单 CDC、YMODEM 接收、Flash 安装
applications/                    RT-Thread App
  aicli.c                        CDC2 行协议、状态查询与升级入口
  usb_bridge/                    CDC 线路控制、两路数据泵（规划）
  usb_app.c                      App 专用端点注册与 USB 事件分发
  dap/                           DAP 传输、命令校验和 Arm 参考实现
  diag/                          运行计数与状态查询（规划）
common/                          镜像校验、USB 描述符与控制口；不依赖 RTOS
board/                           本板引脚、时钟、启动/陷阱入口、链接布局、HPM 外设适配
packages/                        按版本获取的只读依赖
tools/build/                     镜像封装、符号与内存报告
tools/host/                      用户升级、开发台架控制、转储解码、硬件验收
docs/design/                     当前设计与台架验收依据
```

- **App**：RT-Thread `v5.2.2` + 内置 CherryUSB + HPM SDK。以 `$RTT_ROOT/bsp/hpmicro/hpm5301evklite` 为起点，新建本板 BSP。固定 [rtt-pkg-hpm-sdk v1.10.0](https://github.com/hpmicro/rtt-pkg-hpm-sdk/tree/v1.10.0)。当前裁剪配置在 `board/rtconfig.h`，静态线程，无堆；沿用参考 BSP 的启动与陷阱入口，不执行其 EVK 板级初始化。
- **Boot**：独立裸机目标，复用相同版本的 HPM SDK、CherryUSB 设备栈与最小板级代码，不链接 RT-Thread 或 App。`board/layout.py` 定义分区和 NOR 参数，`tools/build/images.py` 用实际 ELF 装载段检查启动头与分区边界。
- **依赖方向**：业务 → 板级接口 / 协议栈 → SDK。寄存器和 DMA 细节只进 `board/`；内核和第三方只读。沿用 V1 静态资源、短 ISR、错误上报原则；保留 CMSIS-DAP 参考实现及许可，替换平台动作。V1 和硬件仓只作参考，不参与构建。
