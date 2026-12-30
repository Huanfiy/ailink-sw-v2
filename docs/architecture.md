# ailink V2 固件架构

**USB-C 用于调试目标板，J6 用于调试 ailink 自身。** App 和 Boot 分时使用同一个 USB 控制器。即使 V2 没有枚举，V1 台架仍能通过背面 J6 控制启动、重刷固件和捕获异常。

![ailink V2 背面与固件通路：USB-C 在 App 的三路 CDC 加 DAP 和 Boot 的单 CDC 之间切换；框出的 J6 通过 UART0、BOOT0 和 RESETN 独立工作](images/firmware.svg)

[SConstruct](../SConstruct) 为 HPM5301 分别编译、链接两个 RV32 镜像。[Boot](../bootloader/SConscript) 使用 SDK 裸机启动代码，[App](../applications/SConscript) 使用 RT-Thread v5.2.2 的静态线程，不启用堆。共享的[板级驱动](../board/SConscript)、CherryUSB 和[协议代码](../common/SConscript) 按各自镜像的宏独立编译。

只有 App 调用 `PrepareModuleBuilding()` 读取[配置](../CONTRIBUTING.md#menuconfig)，由 RT-Thread 的 `src/` 和 `components/` 选择源码。启动代码、CPU 移植、链接脚本和镜像封装由本工程管理。

## 1. 启动与日常升级

### 布局与职责

**正常启动时主机看到 App，升级时看到 Boot 的单 CDC。** 本板复位时 BOOT1 为低。拉高 BOOT0 可绕过 Flash 中的两个镜像，进入芯片的 [UART0 ROM ISP](https://www.hpmicro.com/Public/Uploads/uploadfile/files/20250205/HPM5300DSV011.pdf#page=75)。

![BOOT0 高时进入 ROM ISP，低时由 Boot 判定试启动或等待升级。1 MiB Flash 中 Boot 占 128 KiB，单槽 App 占 896 KiB](images/boot.svg)

[Boot](../bootloader/main.c) 依次检查三项，任一命中便留在升级模式：

| 条件 | 判断依据 |
| --- | --- |
| 主动升级 | [PDGO GPR0](../board/usb.c) 中有一次性请求，读取后清零 |
| 试启动失败 | 上次启动尚未确认（[GPR1](../board/watchdog.c)），且复位来源为 EWDG0 |
| 镜像无效 | [镜像检查](../common/image.c)发现板型、格式、长度、入口或 CRC32 不符 |

通过检查后，Boot 标记试启动、开启看门狗、关闭中断并跳转。App 自建栈和向量表。[主线程](../applications/main.c)完成 USB 初始化并启动 aicli 线程，等待 10 ms 后确认就绪，此后约每 100 ms 喂狗。确认不依赖主机枚举或打开串口。

<details>
<summary>Flash 地址、镜像头与构建 ID</summary>

[分区](../board/layout.py)按左闭右开区间划分。BIN 的写入起点由 ELF 载入地址决定，不一定是分区首地址。

| 镜像 | 写入起点 | 内容与入口 |
| --- | --- | --- |
| `boot.bin` | `0x80000400` | SDK 的 `flash_xip.ld` 将 NOR 配置、ROM 启动头和启动代码分别放在 XPI0 基址的 `+0x400`、`+0x1000`、`+0x3000` |
| `app.bin` | `0x80020000` | 首个 256 B 页为 [ALV2 镜像头](../common/image.h)，[App 入口](../board/app.ld)为 `0x80020100`，分区上界为 `0x80100000` |

[打包工具](../tools/build/images.py)取未封装 ELF 的 SHA-256 前 16 个十六进制字符作为构建 ID，回填 ELF 和镜像。头部与载荷分别用 CRC32 检错，不提供来源认证。

</details>

### 一条命令完成升级

**升级命令发往 App `if04`，镜像发往 Boot `if00`。** `./run.sh update app.bin` 先[校验本地镜像](../tools/host/update.py)，再按 [UID 选定唯一设备](../tools/host/device.py)。设备已处于 Boot 时直接传包。

![同一 UID 从 App if04 切到 Boot if00，传包后回到 App if04 核对构建 ID。Boot 先使旧头失效，再写入并回读载荷，最后提交头页](images/update.svg)

- **切换**：App 收到 `fw update`，等 `OK reboot=boot` 发完后停止串口 DMA、释放目标信号并复位。J2 的硬件供电开关不随命令关断。
- **传包**：主机关闭旧串口，按同一 UID 和 Boot PID 重新打开串口。Boot 周期发送 `C` 请求 CRC 模式；手动升级也在这个端口用 YMODEM 发送单个 `app.bin`。
- **回验**：主机重新连接同一 UID 的 App，查询 `info`。板型与构建 ID 匹配才输出 `verified App`。

**断刷后可以重传，不能回滚。** 新镜像头在 RAM 中暂存。旧头擦除后，只要新镜像尚未有效提交，复位时 Boot 就会根据 Flash 内容进入接收模式。重跑 `update` 从头发送，不依赖保留寄存器。Boot 本身损坏时走 [J6 恢复](../CONTRIBUTING.md#j6)。

<details>
<summary>YMODEM 重传与 Flash 提交条件</summary>

[接收器](../bootloader/ymodem.c)核对声明长度和镜像头后才允许擦除。文件名不决定地址。支持 1 KiB 和 128 B 数据块，按声明长度裁掉填充；文件偏移独立于 8 位块号。块 CRC16 错误请求重传，丢 ACK 后重复上一块只补应答。

[Flash 驱动](../board/flash.c)检查 NOR 容量、页和扇区大小，仅接受 App 槽内的页偏移。擦写时屏蔽中断，从 ILM 的 `.fast` 段调用 BootROM，参数和源页放在 DLM，避免从正在擦写的 NOR 取指。

只有收到双 EOT 和空批次结束块、Flash 载荷 CRC32 校验通过后才写头页。头页回读一致后发送最终 ACK，再复位。详见[断刷实测](validation.md#update)。

</details>

## 2. USB 与双路数据面

### 接口与端点

样板的 [USB 描述符](../common/descriptors.c)区分 App（`1209:a152`，IAD 复合设备）和 Boot（`1209:a153`，单 CDC）。两种模式使用同一芯片 UUID 作为序列号，表示为 32 个大写十六进制字符。

| App 接口 | 功能 | Bulk OUT / IN | 通知 IN | 板端 |
| --- | --- | --- | --- | --- |
| 0 / 1 | CDC0 | `01 / 81` | `84` | UART3，PB15 / PB14 → TX1 / RX1 |
| 2 / 3 | CDC1 | `02 / 82` | `85` | UART2，PB08 / PB09 → TX2 / RX2 |
| 4 / 5 | CDC2 | `06 / 86` | `87` | aicli，纯虚拟，不占 UART0 |
| 6 | CMSIS-DAP v2 | `03 / 83` | — | PA27 / PA26 / PA10 → SWCLK / SWDIO / nRESET |

端点地址为十六进制。Boot 的 `if00` 使用 bulk `01 / 81`、通知 `82`。两种模式都按协商速率选取最大包长：HS 512 B，FS 64 B。

<details>
<summary>设备识别、驱动绑定与端点注册</summary>

- **Linux**：App 产品名 `ailink V2 CMSIS-DAP CLI-if04` 匹配 OpenOCD 通用 udev 规则。[独立 CLI](../run.sh) 和[开发工具](../tools/host/device.py)按 VID/PID、厂商、UID 和 `aicli` 接口识别 App。实板测试再按 USB 父设备绑定两个数据口和 DAP。Boot 产品名为 `ailink V2 Boot`。
- **Windows**：MS OS 2.0 描述符仅为接口 6 指定 WinUSB，三路 CDC 使用 `usbser`。见 [Windows 11 实测](validation.md#windows)。
- **固件**：含 EP0 共用 8 IN / 5 OUT，低于 [HPM5301 的 16 IN / 16 OUT](https://hpm-sdk.readthedocs.io/zh-cn/latest/api_doc/HPM5300_2HPM5301_2hpm__soc__feature_8h.html)。仅 [App](../applications/usb_app.c) 包装 `usbd_initialize`，在注册描述符后、打开 USB 中断前挂接额外端点，再把总线事件分发给[控制口](../common/control.c)、DAP 和串口桥。

</details>

### 每路串口如何收发

两路桥共用[数据泵实现](../applications/usb_bridge/bridge.c)，各有独立的线程、缓冲和计数器。下图只画一路。**OUT 和 IN 以主机为参照，TX 和 RX 以 ailink 为参照。**

![主机发出的数据经 16 个 OUT 槽交给 TX DMA；RX DMA 持续写入 16 KiB 环形缓冲，再按包复制到独立的 USB IN 缓冲。IN 受阻时，积压达到 4 KiB 暂停本路 OUT，低于 2 KiB 恢复](images/uart.svg)

- **发送**：连续整包合并提交，TX DMA 完成后才归还槽位。槽满时不再挂接 OUT，USB 用 NAK 让主机稍后重试。
- **接收**：UART 空闲中断触发短包发送，持续接收时最多等待 2 tick 凑包。整包后补零长包（ZLP）。复制期间若 DMA 套圈或 USB 会话切换，丢弃这次复制结果。
- **反压**：暂停 OUT 只限制主机写入。本板没有 RTS/CTS 流控，外部 UART 仍可继续发送。10 Mbaud、8N1 时接收环可容纳约 16.4 ms 的数据，主机长时间停读会丢数据。

<details>
<summary>端口开关、DMA 分配与波特率切换</summary>

- 主机取走 IN 探测 ZLP 后才开始转发，不回放开口前的积压。空闲 20 ms 后再次探测。DTR 下降触发重新探测，不直接判定关闭；IN 超过 100 ms 未完成时按关闭处理，撤回在途数据、保留端点数据翻转位并清除积压。
- [板级驱动](../board/bridge_uart.c)独占 UART3（HDMA 0/1：RX/TX）和 UART2（HDMA 2/3：RX/TX）。DLM 缓冲转换为系统地址。接收进度由 DMA 圈数和剩余量计算。ISR 交接缓冲、记录事件并唤醒线程，不解析命令或打印。
- 改线路参数时按 OUT 序号分批，等 TX DMA 完成且 `TEMT` 置位再切换。驱动比较 120 / 80 MHz 参考源和偶数过采样分频，10 Mbaud 采用 120 MHz / 12。`actual` 由寄存器反算。
- 片内环回由构建模式决定。`build loop` 定义 `AILINK_UART_LOOP` 并置 `MCR.LOOP`，在 UART 内部连接 TX/RX；普通 Debug 和 Release 使用外部引脚。

</details>

## 3. 控制、探针与诊断

### aicli 与 GPIO

[aicli](../applications/aicli.c) 在 CDC2 上独立运行。每行最多 95 个可打印 ASCII 字符，以 CR、LF 或 CRLF 结束，忽略空行。每条命令只回一行，不混入回显、提示符或日志。成功回 `OK` 或 `OK …`，非法行回 `ERR line`，未知命令回 `ERR unknown`。

| 命令 | 行为 |
| --- | --- |
| `help` / `info` | 列出命令 / 返回板型、UID 和构建 ID |
| `gpio get` | `dir` 读输出使能，`level` 读引脚实际电平，bit 0–7 对应 G0–G7 |
| `gpio out G0 1` / `gpio in G0` | 先预置电平再使能输出 / 释放引脚；非法参数不改引脚 |
| `stat` / `stat 0` / `stat 1` | 系统摘要 / 两路串口各自的线路参数、字节数和错误计数 |
| `fw update` | 应答完成后切到 Boot 的单 CDC 接收口 |

[GPIO](../board/user_io.c) 的 G0–G3 对应 PB13–10，G4–G7 对应 PA28–31。`LOOP_BACK` 用于回读本脚的实际电平。行缓冲、引脚写入和应答绑定同一 USB 会话。关闭终端保留输出，USB 复位、断连或升级则释放。

### CMSIS-DAP v2 的两个在途包

**USB 传输可以和 SWD 执行重叠，SWD 请求仍按顺序执行。** [探针线程](../applications/dap/probe.c)为 IN 和 OUT 各使用两个缓冲，回传 A 的应答时就能开始执行 B。

![两个请求的相对时序：执行 A 时收取 B，回传 A 时执行 B，最后回传 B](images/dap.svg)

- **包边界**：先[检查请求与最大应答长度](../applications/dap/command.c)，再调用 [Arm 参考核心](../applications/dap/reference/README.md)。OUT 槽满时 NAK；DAP 满包不补 CDC 式 ZLP。只支持 SWD，不宣告原子命令队列、JTAG 或 SWO。
- **复位与中止**：`TransferAbort` 在 ISR 直接置位。`Connect` 在短临界区内核对会话并使能引脚，防止旧请求在 USB 复位后重新驱动目标。
- **引脚**：[SWD 移植](../board/dap/DAP_config.h)用 GPIO SET、CLEAR 和 OE 控制 SWCLK / SWDIO。nRESET 为开漏，只拉低或释放。断开探针、USB 复位或反初始化时释放三脚。`mcycle` 延时期间允许中断，实际时钟受 GPIO 开销和抢占影响。

### 运行计数与崩溃取证

[统计](../applications/diag/diag.c)按 `out → tx` 和 `rx → in` 记录字节流。计数自启动累计，32 位自然回绕。`tx_hwm` 以槽为单位，`rx_hwm` 以字节为单位；`nak` 记录槽满次数，不是总线握手包数。

[指示灯](../board/lights.c)每 10 ms 采样活动，低有效脉冲延展约 40 ms。`led` 低四位依次是 TX1、RX1、TX2、RX2。RGB 仅在状态改变时由 GPTMR0 触发 HDMA4 写 GPIO TOGGLE：等待枚举蓝、HS 绿、FS 青。`rgb_frames` 和 `rgb_err` 记录 DMA 完成与输出末态。

**Boot 和 App 的日志、异常转储都走 J6 UART0。** [异常入口](../board/fault_entry.S)先保存寄存器，再切换独立栈，限时轮询发送[转储](../board/fault.c)，不依赖调度器、USB、堆或日志锁。主机按[构建 ID 匹配符号并解码](validation.md#3-无-jtag-的崩溃取证)。

## 4. 本板与参考 EVK 的差异

- **串口**：参考 BSP 的 UART2 TX DMA 选项误依赖 UART6，本板直接配置 DMA。早期输出固定到 UART0，避免日志进入桥接的 UART3。
- **引脚**：复位和 Boot 期间 15 路目标信号高阻。PY00/01、PA08/09 用作活动灯，不继承 EVK 的 USB ID/OC 复用。PA03 先采样 BOOT1，再驱动 RGB。
- **USB**：两个镜像都在[初始化](../board/usb.c)时将 PA24/25 设为模拟模式，调用 `usb_phy_using_internal_vbus(HPM_USB0)`。
