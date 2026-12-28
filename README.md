# ailink-sw-v2

`ailink v2.0`（HPM5301IEG1）的独立固件工程。延续 [ailink V1](../ailink/README.md) 的双路串口桥、SWD 探针和两级启动；新增第三路虚拟串口 `aicli`，把 GPIO、状态查询和升级入口收进终端。

**M0：Boot / App 已独立构建，V1 → J6 的 ROM 握手与 NOR 回读已实测。尚未烧写或验证固件运行。** [系统架构](docs/design/architecture.md) 定义固件和主机契约；[开发与验收](docs/design/bringup.md) 从已接好的 V1 → V2 → STM32H7 台架开始。引脚以[硬件交接表](../ailink-hw-v2/docs/design/hpm5301-pinout.md)为准，供电以[产品基线](../ailink-hw-v2/product.md)为准。

## 首版边界

| 使用场景 | 入口 | 首版交付 |
| --- | --- | --- |
| 两路高速串口 | CDC0 / CDC1 | 两路独立、透明、同时 10 Mbaud 全双工，满速目标限 USB HS |
| 人和脚本控制 | CDC2 / `aicli` | 行命令、稳定 `OK` / `ERR`，8 路数字 GPIO、版本、诊断与升级入口 |
| 调试外部目标 | CMSIS-DAP v2 | USB bulk → SWD，含目标开漏 nRESET；不做 JTAG / SWO |
| 日常升级 | `fw update` → Boot CDC | 一根 USB 线，自动重连、YMODEM-1K 传包、回读版本；断刷可重传 |
| 开发、空板、Boot 损坏 | V1 → J6 | UART0 ROM ISP、硬复位、早期日志和可离线解析的崩溃转储，不依赖 V2 USB |

先验收 Linux。PWM、ADC、SPI、I²C、硬件流控后置；不兼容 V1 的 EP0 GPIO/PWM 私有命令，不移植外置 Flash 文件系统。V2 给别人做 SWD 与开发 V2 本身是两条独立链路。

## 构建

Linux x86-64，需 Python 3.10+（含 venv）、curl、unzip、GNU RV32 交叉工具链和仓外 RT-Thread `v5.2.2`（`ddf52e2c`）。默认 `RTT_ROOT=~/SDK/rt-thread`，`CROSS_COMPILE=riscv64-unknown-elf-`。已验证 GCC `10.2.0` 的 `rv32imafc/ilp32f` multilib、newlib-nano 和 nosys；前缀中的 64 不代表输出为 RV64。

```bash
./run.sh build          # 默认 release；首次自动准备 .venv 和校验过的 HPM SDK
./run.sh build debug    # -Og，保留帧指针
```

`build/{debug,release}/` 下分别生成 `boot.elf/.map`、`app.elf/.map`、`boot.bin` 和 `app.payload.bin`。`images.json` 给出实际载入地址、入口、长度和 SHA-256。**M0 只用于检查链接与镜像布局**：Boot 未实现 App 跳转，App 首个 256 B 页留给后续镜像头，`app.payload.bin` 不是升级包。

## 台架预检

按[五线接法](docs/design/bringup.md)确认 V2 独立供电、V1 两根 GPIO 空闲。主机需 `libusb`、`fuser`、`tar`，以及 V1 的 USB 和串口读写权限。首次调用自动下载并校验先楫 Linux 工具。

```bash
./run.sh test rom       # 多台 V1 加 --uid <V1序列号>
```

**会复位 V2**，向临时 ILM 写入 16 字节 NOR 配置，查询容量并回读，不编程或擦除 Flash、不访问 OTP、不驱动 H7。退出时选择正常启动并释放 PB0/PB1。

## 工程框架（含后续模块）

```text
run.sh + SConstruct              统一入口，Boot 与 App 分别编译、链接、生成镜像
bootloader/                      裸机启动裁决、单 CDC、YMODEM 接收、Flash 安装
applications/                    RT-Thread App
  usb_bridge/                    复合设备、CDC 线路控制、两路数据泵
  aicli/                         CDC2 行协议、命令分发、GPIO 与状态命令
  dap/                           DAP 传输与命令执行
  diag/                          运行计数、断言与异常现场采集
common/                          镜像格式、板型、启动请求与校验；不依赖 RTOS
board/                           本板引脚、时钟、启动/陷阱入口、链接布局、HPM 外设适配
packages/                        按版本获取的只读依赖
tools/build/                     镜像封装、符号与内存报告
tools/host/                      用户升级、开发台架控制、转储解码、硬件验收
docs/design/                     当前设计与台架验收依据
```

- **App**：RT-Thread `v5.2.2` + 内置 CherryUSB + HPM SDK。以 `$RTT_ROOT/bsp/hpmicro/hpm5301evklite` 为起点，新建本板 BSP。固定 [rtt-pkg-hpm-sdk v1.10.0](https://github.com/hpmicro/rtt-pkg-hpm-sdk/tree/v1.10.0)。当前裁剪配置在 `board/rtconfig.h`，静态线程，无堆；沿用参考 BSP 的启动与陷阱入口，不执行其 EVK 板级初始化。
- **Boot**：独立裸机目标，复用相同版本的 HPM SDK、CherryUSB 设备栈与最小板级代码，不链接 RT-Thread 或 App。`board/layout.py` 定义分区和 NOR 参数，`tools/build/images.py` 用实际 ELF 装载段检查启动头与分区边界。
- **依赖方向**：业务 → 板级接口 / 协议栈 → SDK。寄存器和 DMA 细节只进 `board/`；内核和第三方只读。沿用 V1 静态资源、短 ISR、错误上报原则；保留 CMSIS-DAP 参考实现及许可，替换平台动作。V1 和硬件仓只作参考，不参与构建。

## 后续入口（尚不可执行）

主机动作支持唯一前缀，歧义时列候选、不执行。板上命令使用完整名称，保持脚本行为稳定。

| 命令 | 行为 |
| --- | --- |
| `./run.sh dev [--boot]` | 构建调试版，经 V1 烧 App、校验、复位、抓日志并解码异常；空板首刷或改 Boot 才显式加 `--boot` 同刷两段 |
| `./run.sh update <app.bin>` | 日常单线升级；只需发布镜像和主机工具，不需要 V1、编译器或 SDK |

发布给用户的是**带板型和校验头的 `app.bin`**，不是裸代码段或整片镜像。调试与发布均保留同构建的未剥离 ELF，按构建 ID 归档；本机端口、器件序列号、日志和构建产物不入库。
