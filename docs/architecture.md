# ailink V2 固件架构

**USB-C 用于调试目标板，J6 用于调试 ailink 自身。** App 和 Boot 分时使用同一个 USB 控制器。即使 V2 没有枚举，V1 台架仍能通过背面 J6 控制启动、重刷固件和捕获异常。

![ailink V2 背面与固件通路：USB-C 在 App 的三路 CDC 加 DAP 和 Boot 的单 CDC 之间切换；框出的 J6 通过 UART0、BOOT0 和 RESETN 独立工作](images/firmware.svg)

[SConstruct](../SConstruct) 为 HPM5301 分别编译、链接两个 RV32 镜像。[Boot](../bootloader/SConscript) 使用 SDK 裸机启动代码，[App](../applications/SConscript) 使用 RT-Thread v5.2.2 的静态线程，不启用堆。共享的[板级驱动](../board/SConscript)、CherryUSB 和[协议代码](../common/SConscript) 按各自镜像的宏独立编译。

只有 App 调用 `PrepareModuleBuilding()` 读取[配置](../CONTRIBUTING.md#menuconfig)，由 RT-Thread 的 `src/` 和 `components/` 选择源码。启动代码、CPU 移植、链接脚本和镜像封装由本工程管理。

## 1. 启动与日常升级

### 布局与职责

**正常启动时主机看到 App，升级时看到 Boot 的单 CDC。** 本板复位时 BOOT1 为低。拉高 BOOT0 可绕过 Flash 中的两个镜像，进入芯片的 [UART0 ROM ISP](https://www.hpmicro.com/Public/Uploads/uploadfile/files/20250205/HPM5300DSV011.pdf#page=40)。

![BOOT0 高时进入 ROM ISP，低时由 Boot 判定试启动或等待升级。1 MiB Flash 划分为 Boot 56 KiB、Factory 8 KiB、App 704 KiB 与 FS 256 KiB](images/boot.svg)

[Boot](../bootloader/main.c) 依次检查三项，任一命中便留在升级模式：

| 条件 | 判断依据 |
| --- | --- |
| 主动升级 | [PDGO GPR0](../board/usb.c) 中有一次性请求，读取后清零 |
| 试启动失败 | 上次启动尚未确认（[GPR1](../board/watchdog.c)），且复位来源为 EWDG0 |
| 镜像无效 | [镜像检查](../common/image.c)发现板型、格式、长度、入口或 CRC32 不符 |

通过检查后，Boot 标记试启动、开启看门狗、关闭中断并跳转。App 自建栈和向量表。[主线程](../applications/main.c)完成 USB 初始化并启动 aicli 线程，等待 10 ms 后确认就绪，此后约每 100 ms 喂狗。确认不依赖主机枚举或打开串口。

<details>
<summary>Flash 分区、镜像头与构建 ID</summary>

[分区](../board/layout.py)按左闭右开区间划分（1 MiB 片内 XPI0 NOR）。BIN 的写入起点由 ELF 载入地址决定，不一定是分区首地址。

| 分区 | 地址区间 | 大小 | 职责与隔离边界 |
| --- | --- | --- | --- |
| `Boot` | `0x80000000`–`0x8000E000` | 56 KiB | `boot.bin` 写入起点 `0x80000400`；SDK 的 `flash_xip.ld` 将 NOR 配置、ROM 启动头和启动代码分别放在 `+0x400`、`+0x1000`、`+0x3000`。仅经 J6 `--with-boot` 按 4 KiB 扇区擦写，严禁对首 64 KiB 整块擦除；启动时不校验 `Factory` |
| `Factory` | `0x8000E000`–`0x80010000` | 8 KiB | 首个 4 KiB 扇区存[单台产测凭证](#unit)，第二个 4 KiB 扇区留给校准。App 只读，USB 升级与 FS 均不触碰；不是硬件写保护 |
| `App` | `0x80010000`–`0x800C0000` | 704 KiB | 64 KiB 块对齐（11 块）。`app.bin` 写入起点 `0x80010000`，首个 256 B 页为 [ALV2 镜像头](../common/image.h)，[App 入口](../board/app.ld) 为 `0x80010100`；Boot USB YMODEM 严格限定在此区间擦写 |
| `FS` | `0x800C0000`–`0x80100000` | 256 KiB | 末尾 64 KiB 块对齐（4 块），预留给板载文件系统；USB 升级不触碰 |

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

只有收到双 EOT 和空批次结束块、Flash 载荷 CRC32 校验通过后才写头页。头页回读一致后发送最终 ACK，再复位。详见[断刷实测](validation.md#recovery)。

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

- **Linux**：App 产品名 `ailink V2 CMSIS-DAP CLI-if04` 匹配 OpenOCD 通用 udev 规则，控制口 `iInterface` 为 `aicli (send help)`。[仓内脚本](../run.sh) 和[开发工具](../tools/host/device.py)按 VID/PID、厂商、UID 和 `iInterface` 首词 `aicli` 识别 V2 App。实板测试再按 USB 父设备绑定两个数据口和 DAP。Boot 产品名为 `ailink V2 Boot`。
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

[aicli](../applications/aicli.c) 是 V2 对 `aicli v1`（协议标识 `ailink/1`）控制口契约的参考实现，在 CDC2 上独立运行：

- **USB 与发现**：控制口必须为 **USB CDC-ACM**，`iInterface` 首词固定为 `aicli`，其后可用空格附加操作提示（V2 为 `aicli (send help)`）。`iSerialNumber` 与 `info` 的 `uid` 逐字节一致。UART 与 SWD 分别使用标准 CDC-ACM 与 CMSIS-DAP v2 接口。
- **USB ID 边界**：`aicli v1` 不绑定特定 VID/PID。V2 的 App / Boot ID（`1209:a152` / `a153`）仅对应与官方固件完全二进制兼容的原版 V2 硬件；改动硬件或固件的第三方衍生板必须使用自有 VID/PID、`board` 与 `iManufacturer`（防误刷 V2 固件变砖及 Windows 驱动缓存冲突）。
- **行协议与模式边界**：纯可打印 ASCII，以 CR、LF 或 CRLF 结束，忽略空行，默认严格一问一答，返回 `OK` / `OK …` 或 `ERR <code> [hint]`，无回显、无提示符、无异步日志。客户端如需丢弃残留半行，须先发控制字符（如 `0x18` CAN）毒化当前行再发 `\n`（固定返回 `ERR line` 且不执行残留内容），切勿直接发裸 `\n` 以免提交未回车命令。设备至少支持 **95 字符**单行请求与 **512 字节**单行响应（含 `\r\n`）。任何流式或交互能力（如 `fw update` 切入 Boot YMODEM，或未来波形流 / REPL）须由显式命令切换或独立通道承载，不污染默认行协议。

| 命令 | 归属 | 契约与 V2 行为 |
| --- | --- | --- |
| `help` / `help <cmd>` | `aicli v1` | `help` 单行列出顶层命令与模块名，末尾附 `usage=help <cmd>`；`help <cmd>` 单行返回 `OK usage=…`。V2 返回 `OK commands=help,info,caps,about,stat,gpio,fw,cert,rgb usage=help <cmd>` |
| 未知或非法行 | `aicli v1` | 非法字符或超长行返回 `ERR line`；未知命令或未知 `help <cmd>` 返回 `ERR unknown try=help` |
| `info` | `aicli v1` | 必含 `board`、`uid`、`build`（非空、无空格、不含 `=` 的可打印 ASCII 标记）；调用方按键解析并忽略未知扩展键（可选 `vendor=…`、`hw_rev=…`；第三方验证名录按 `board`、`hw_rev`、`build` 精确匹配）。V2 返回 `OK board=ailink-v2 uid=<32位HEX> build=<16位hex>` |
| `caps` | `aicli v1` | 必含 `proto=ailink/1 uart=N gpio=N swd=0\|1`（`uart` 非负整数、`gpio` 为 `0..8`、`swd` 为 `0` 或 `1`）；调用方按键解析并忽略未知扩展键，缺必填项、重复键、非法值或不支持的主版本视为不兼容。V2 返回 `OK proto=ailink/1 uart=2 gpio=8 swd=1 cert=1 rgb=1`；`cert` 表示可读取凭证，不表示已签发；`rgb` 表示可接管 D8 状态灯 |
| `gpio get` / `in` / `out` | `aicli v1` | `gpio=0` 时不提供；`1..8` 对应 `G0..G(N-1)`。`get` 返回 `OK dir=0x.. level=0x..`（bit 0–7 对应 G0–G7）；`out Gx 0\|1` 先预置电平再使能输出；`in Gx` 释放引脚；越界或非法参数返回 `ERR` 且不改变引脚状态 |
| `about` | V2 扩展 | 返回 `OK project=ailink author=huan url=https://ailink.huanfly.com`（设计归属入口，不属第三方兼容门槛） |
| `cert info` / `cert read` | V2 扩展 | [单台凭证](#unit)状态或完整签名记录。无写入命令 |
| `stat` / `stat 0` / `stat 1` | V2 扩展 | 系统摘要 / 两路串口各自的线路参数、字节数和错误计数 |
| `rgb RRGGBB` / `rgb auto` | V2 扩展 | 六位十六进制 RGB（不带 `#`，不分大小写）接管 D8，`000000` 为手动熄灯；`auto` 交还 USB 状态指示。成功返回 `OK`，非法参数返回 `ERR args` 且不改变模式或颜色 |
| `rgb get` | V2 扩展 | 返回模式和目标颜色，如 `OK mode=manual rgb=FF8000` 或 `OK mode=auto rgb=001000`，不等同于物理回读 |
| `fw update` | V2 扩展 | 应答 `OK reboot=boot` 完成后切到 Boot 的单 CDC 接收口 |

`caps` 仅表示设备自声明的接口能力，不代表性能保证、官方认证或出品方身份；`stat`、`fw update`、镜像格式与 Boot 协议不纳入通用 v1 契约。

[GPIO](../board/user_io.c) 的 G0–G3 对应 PB13–10，G4–G7 对应 PA28–31。`LOOP_BACK` 用于回读本脚的实际电平。行缓冲、引脚写入和应答绑定同一 USB 会话。查询命令不改变引脚或启动状态；关闭终端保留输出，USB 复位、断连或升级则释放。

<a id="unit"></a>

### 单台产测凭证 `ailink.unit/1`

[工位](https://github.com/Huanfiy/ailink-station)在同一轮全检通过后，经 J6 只向空白的 `0x8000E000` 扇区写入。记录从扇区首字节开始，不超过 496 字节，其后全部为 `0xFF`。没有凭证不影响启动、升级或工具能力。

- `cert info` → `OK state=empty` 或 `OK state=present format=ailink.unit/1`。`present` 仅表示有可读的封装，不表示验签通过。
- `cert read` → `OK cert=<记录>` 或 `ERR empty`。[读取实现](../applications/unit_cert.c)拒绝超长、控制字符、异常填充等损坏封装（`ERR corrupt`），不读校准扇区。

记录由下列 23 个 ASCII 字段按固定顺序以 `|` 分隔。Ed25519 对前 22 个字段和它们之间的分隔符原样签名，不含最后的 `|`、签名、应答前缀、换行或 Flash 填充。参见[跨端测试向量](../tests/unit-v1.json)（测试公钥不在官方信任表中）。

```text
ailink.unit/1|kid|id|uid|board|hw_rev|manufacturer_id|batch_id|batch_size|manufactured_at|station_id|tested_at|issued_at|standard|boot|app|passed|mv|rates|reads|report_sha256|model_ref|signature
```

- `kid` 是签发公钥 SPKI DER 的 SHA-256 前 16 位小写十六进制；`id` 是 24 位小写十六进制随机编号；`uid` 为 32 位大写十六进制。`board=ailink-v2`，硬件、制造者、批次和工位标识为 1–16 字符的 ASCII 字母、数字、点、下划线或连字符，以字母或数字开头。`batch_size` 是批次总数，不是单机序号。
- 生产日期用 `YYYY-MM-DD`，检测与签发时间用 Unix 秒。`boot`、`app` 是**受测时**的 16 位构建 ID；正常升级后的当前 App 不要求与之相同。`model_ref` 保留，当前固定为 `-`，不得据此授予型号认证。
- `ALV2-QC-1.0` 的 `passed=3f` 按低位到高位表示供电、USB HS、双 UART、SWD、复位、GPIO 全通过。`mv` 依次为板内 3V3、输出 3V3、输出 5V、NRST 高/低/释放的整数毫伏，`rates` 为双向 B/s，两者均以逗号分隔。`reads` 是 DPIDR 读取次数。`report_sha256` 是原始 `report.json` 文件字节的 SHA-256 小写十六进制；`signature` 为无填充 Base64URL。

[工作台](https://ailink.huanfly.com/tool.html#device)以独立的单台认证公钥验签，核对当前板型、UID 和吊销清单。签名证明该 UID 对应的出厂检测记录，不证明硬件不可复制、当前镜像来源或售后归属。

### CMSIS-DAP v2 的两个在途包

**USB 传输可以和 SWD 执行重叠，SWD 请求仍按顺序执行。** [探针线程](../applications/dap/probe.c)为 IN 和 OUT 各使用两个缓冲，回传 A 的应答时就能开始执行 B。

![两个请求的相对时序：执行 A 时收取 B，回传 A 时执行 B，最后回传 B](images/dap.svg)

- **包边界**：先[检查请求与最大应答长度](../applications/dap/command.c)，再调用 [Arm 参考核心](../applications/dap/reference/README.md)。OUT 槽满时 NAK；DAP 满包不补 CDC 式 ZLP。只支持 SWD，不宣告原子命令队列、JTAG 或 SWO。
- **WebUSB `aicli` 复用通道**：`ID_DAP_Vendor0`（`0x80`）在同一 WinUSB 批量接口上承载 `aicli` 分帧命令（`[0x80, flags, payload...]`，`START=0x01`、`END=0x02`、`NEXT=0x04`，bit 4–6 携带 3 位滚动序号并在应答回显以排空残留旧包；应答 `[0x80, rsp_flags, chunk...]`，`MORE=0x01`、`ERR=0x80`），复用同一份 `aicli_execute()` 实现。HS（512 B）下全部命令单包往返，FS（64 B）自动分片；供浏览器 WebUSB 按单设备直连，避开 WebSerial 无法区分多 CDC 接口的限制。
- **复位与中止**：`TransferAbort` 在 ISR 直接置位。`Connect` 在短临界区内核对会话并使能引脚，防止旧请求在 USB 复位后重新驱动目标。
- **引脚**：[SWD 移植](../board/dap/DAP_config.h)用 GPIO SET、CLEAR 和 OE 控制 SWCLK / SWDIO。nRESET 为开漏，只拉低或释放。断开探针、USB 复位或反初始化时释放三脚。`mcycle` 延时期间允许中断，实际时钟受 GPIO 开销和抢占影响。

### 运行计数与崩溃取证

[统计](../applications/diag/diag.c)按 `out → tx` 和 `rx → in` 记录字节流。计数自启动累计，32 位自然回绕。`tx_hwm` 以槽为单位，`rx_hwm` 以字节为单位；`nak` 记录槽满次数，不是总线握手包数。

[指示灯](../board/lights.c)每 10 ms 采样活动，低有效脉冲延展约 40 ms。`led` 低四位依次是 TX1、RX1、TX2、RX2，不受 `rgb` 控制。

D8 自动模式下等待枚举为蓝、HS 为绿、FS 为青，点亮通道取 `16`。手动模式使用完整的 8 位通道值，CDC 与 WebUSB 共享同一个 USB 会话，关闭终端不释放；`rgb auto`、USB 复位、断连、重新配置或 `fw update` 恢复自动模式。主线程每 10 ms 取最新目标色，颜色变化时按 GRB 顺序由 GPTMR0 触发 HDMA4 写 GPIO TOGGLE。`rgb_frames` 和 `rgb_err` 记录 DMA 完成与输出末态。

**Boot 和 App 的日志、异常转储都走 J6 UART0。** [异常入口](../board/fault_entry.S)先保存寄存器，再切换独立栈，限时轮询发送[转储](../board/fault.c)，不依赖调度器、USB、堆或日志锁。主机按[构建 ID 匹配符号并解码](validation.md#fault)。

## 4. 本板与参考 EVK 的差异

- **串口**：参考 BSP 的 UART2 TX DMA 选项误依赖 UART6，本板直接配置 DMA。早期输出固定到 UART0，避免日志进入桥接的 UART3。
- **引脚**：复位和 Boot 期间 15 路目标信号高阻。PY00/01、PA08/09 用作活动灯，不继承 EVK 的 USB ID/OC 复用。PA03 先采样 BOOT1，再驱动 RGB。
- **USB**：两个镜像都在[初始化](../board/usb.c)时将 PA24/25 设为模拟模式，调用 `usb_phy_using_internal_vbus(HPM_USB0)`。
