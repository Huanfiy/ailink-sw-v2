# ailink-sw-v2

`ailink v2.0`（HPM5301IEG1）的独立固件工程。延续 [ailink V1](../ailink/README.md) 的双路串口桥、SWD 探针和两级启动；新增第三路虚拟串口 `aicli`，把 GPIO、状态查询和升级入口收进终端。

**M1 已上板：Boot 校验并启动 RT-Thread，J6 自动烧录、看门狗与 UART0 崩溃取证可用。V2 产品 USB 尚未实现。** [系统架构](docs/design/architecture.md) 定义固件和主机契约；[开发与验收](docs/design/bringup.md) 从已接好的 V1 → V2 → STM32H7 台架开始。引脚以[硬件交接表](../ailink-hw-v2/docs/design/hpm5301-pinout.md)为准，供电以[产品基线](../ailink-hw-v2/product.md)为准。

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
  usb_bridge/                    复合设备、CDC 线路控制、两路数据泵
  aicli/                         CDC2 行协议、命令分发、GPIO 与状态命令
  dap/                           DAP 传输与命令执行
  diag/                          运行计数与状态查询（规划）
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

## 下一阶段

M2 实现 `./run.sh update <app.bin>` 单线 USB 升级。只分发带板型和校验头的 `app.bin`，不分发 Boot 或整片镜像。当前镜像无效或试启动失败时 Boot 打印拒绝原因并停留，恢复仍走 J6。
