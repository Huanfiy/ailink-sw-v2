# 系统架构

**产品功能与开发通道分离。** 日常只插 V2 的 USB-C；开发时 V1 独立控制 J6。即使 App、USB 或调度器没有启动，也要能重刷和定位故障。

```text
                         V2 · HPM5301
PC ─ USB-C ── App ──┬─ CDC0 ↔ 串口泵 1 ↔ UART3 ↔ TX1 / RX1
                    ├─ CDC1 ↔ 串口泵 2 ↔ UART2 ↔ TX2 / RX2
                    ├─ CDC2 ↔ aicli ──── GPIO / 诊断 / fw update
                    └─ DAP  ↔ SWD ───── 外部目标
             Boot ──── 单 CDC ↔ YMODEM-1K → App 区

PC ─ V1 ──── J6 ───┬─ UART0 ↔ ROM ISP 或 Boot / App 日志与转储
                   └─ BOOT0 + RESETN → 启动选择与硬复位
```

App 与 Boot 分时占用同一个 USB 控制器。**CDC2 是升级命令入口；镜像在重枚举后的 Boot CDC 上传输。** 两者不共享 tty 句柄，不需要 DFU 驱动或第四个常驻串口。

## 1. 启动与日常升级

M1 已实现镜像校验、试启动与故障停留；下文 USB 命令、重枚举和 YMODEM 传输是 M2 设计。

### 布局与职责

| XPI0 地址（左闭右开） | 容量 | 所有权 |
| --- | ---: | --- |
| `0x80000000` – `0x80020000` | 128 KiB | 常驻 Boot，含 ROM 所需 NOR 配置、启动头与启动代码。只可经 J6 显式更新 |
| `0x80020000` – `0x80100000` | 896 KiB | 单槽 App，含镜像头、对齐和有效载荷。USB 只能写这个范围 |

以 RT-Thread `v5.2.2` 的 `hpm5301evklite/board/linker_scripts/gcc/flash_rtt.ld` 为 Boot 参考：NOR 配置、启动头、启动代码分别位于 XPI0 `+0x400`、`+0x1000`、`+0x3000`。App 单独链接，入口在镜像头之后；**不把原 BSP 整片镜像平移当作 App**。ELF 的载入地址决定各 BIN 的写入起点，不能假定第一个字节就在分区首地址。

```text
复位 ── BOOT0=1、BOOT1=0 ─→ ROM UART0 ISP（开发 / 工厂）
  └─── BOOT0=0、BOOT1=0 ─→ 常驻 Boot
                             ├─ 请求升级 / 镜像无效 / 启动未确认后看门狗复位
                             │     └→ Boot CDC 等待传包 → 校验提交 → 复位
                             └─ 镜像有效 → 标记试启动 → 跳 App → 本地就绪确认
```

- [试启动](../../board/watchdog.c)使用 PDGO GPR1，GPR0 留给 M2 [一次性升级请求](https://raw.githubusercontent.com/hpmicro/hpm_sdk/main/samples/cherryusb/device/dfu/common/hpm_dfu_trigger.c)。Boot 跳转前启动 EWDG0；M1 由 App 主线程延时跨过系统节拍后确认，再每 100 ms 喂狗。仅当 EWDG0 复位且上次启动未确认时拒绝重试。**断刷恢复只依赖 Flash 内容，不依赖保留寄存器。**
- 正常启动不枚举 Boot CDC。Boot 校验板型、格式、长度、入口范围及整包完整性，交接时停用自身中断与 DMA，App 从自己的启动入口建立栈、向量和运行环境。M2 起将确认点推迟到本地 USB 服务就绪，不等 PC 打开串口。看门狗覆盖试启动，避免有效镜像早期死循环导致无法再升级。
- 这是**单槽可重刷**，不是 A/B 回滚。运行后才出现的逻辑故障不保证自动回退；Boot 本身损坏走 J6。QFN48 的 [ROM ISP 仅列 UART0](https://www.hpmicro.com/Public/Uploads/uploadfile/files/20250205/HPM5300DSV011.pdf#page=75)，USB 升级由自己的 Boot 完成。

### 一条命令完成升级

1. 主机先校验本地 `app.bin`。按设备身份和 UID 选择唯一 V2；已在 Boot 模式则直接进入第 3 步。多板不取第一块，重枚举不改选别的设备。
2. App 的 CDC2 接收 `fw update`，返回 `OK reboot=boot`，等应答发送完成后置标志并复位。升级期间两路桥、GPIO 输出和 SWD 均停止，目标信号回到高阻；J2 供电开关由硬件控制，不随命令关断。
3. 主机关闭旧 tty，按**同一 UID + Boot PID** 等待单 CDC（`if00`）出现。Boot 周期发送 `C` 请求 CRC 模式，端口上只跑单文件 YMODEM-1K，不混入日志、提示符或行尾转换。手动升级时在新串口用终端的 YMODEM 发送功能选择同一文件。
4. Boot 收完、回读校验并提交镜像，完成协议收尾后复位。主机重找同一 UID 的 App CDC2，查询 `info`，核对板型和构建 ID 才报成功。传输结束不等于新版已运行。

**写入约束**

- `app.bin` 首个 256 B 页为 [ALV2 镜像头](../../common/image.h)，载荷从 `0x80020100` 开始。[打包工具](../../tools/build/images.py)用未封装 ELF 的 SHA-256 前 16 个十六进制字符标识构建，回填 ELF 与镜像；[Boot](../../common/image.c)检查板型、版本、长度、入口、头和载荷 CRC32。先核对 YMODEM 文件长度和镜像头，再允许擦除；文件名不决定地址。CRC 用于检错，不是来源认证。
- 先使旧头失效，缓存新头，按扇区擦、按页写载荷。**最后**在回读校验通过后提交新头。写入范围连同擦除对齐都不得越出 App 槽。断电重启只运行完整有效镜像，否则留在 Boot CDC，重跑原命令从头发送。
- 接收端兼容 1 KiB 数据块和 128 B 短块，按声明长度裁掉尾部填充。传输偏移独立于 8 位块号；块号回绕、重复块和 ACK 丢失不重复擦写。取消、超时或写失败不得提交坏镜像。裸机接收器不依赖 RT-Thread 的设备和信号量。
- 同一颗 XPI NOR 擦写期间，执行路径、所需常量和缓冲必须在 RAM / ROM；用 [XPI ROM API](https://raw.githubusercontent.com/hpmicro/hpm_sdk/main/soc/HPM5300/HPM5301/hpm_romapi.h) 和[片内执行约束](https://www.hpmicro.com/service-support/technical-articles/214)。控制中断取指与 USB 响应时延，按块完成写入再应答，实测最慢擦除和重传。

## 2. USB 与双路数据面

App 是一个 IAD 复合设备，Boot 为独立单 CDC 身份。两模式使用同一芯片 UID、不同 PID，并与 V1 区分；正式发布使用获授权的 VID/PID。串口按接口号识别，不按系统分配的 COM / tty 顺序。

| App 接口 | 功能 | Bulk OUT / IN | 通知 IN | 板端 |
| --- | --- | --- | --- | --- |
| 0 / 1 | CDC0 | `01 / 81` | `84` | UART3，PB15 / PB14 → TX1 / RX1 |
| 2 / 3 | CDC1 | `02 / 82` | `85` | UART2，PB08 / PB09 → TX2 / RX2 |
| 4 / 5 | CDC2 | `06 / 86` | `87` | aicli，纯虚拟，不占 UART0 |
| 6 | CMSIS-DAP v2 | `03 / 83` | — | PA27 / PA26 / PA10 → SWCLK / SWDIO / nRESET |

端点地址为十六进制。含 EP0 共 8 IN / 5 OUT，低于 [HPM5301 的 16 IN / 16 OUT](https://hpm-sdk.readthedocs.io/zh-cn/latest/api_doc/HPM5300_2HPM5301_2hpm__soc__feature_8h.html)。HS / FS 描述符按实际速率选择，bulk 最大包分别 512 / 64 B。DAP 保留 `CMSIS-DAP` 接口名，WinUSB 的 MS OS 2.0 子集改指接口 6；Windows 免驱需另测。

**两路共用一份泵实现，每路独立状态、缓冲和工作线程。** UART2/3 由板级高速驱动独占，不再挂通用串口驱动抢中断或 DMA；UART0 留给诊断。ISR 只交接缓冲、记事件、唤醒线程，不解析命令、不打印。

| 方向 | 传输与拥塞处理 |
| --- | --- |
| PC → UART | 预挂 USB OUT 静态槽，成批提交 TX DMA，完成后归还。槽满暂停挂 OUT，让 USB NAK 反压；不覆盖在途数据 |
| UART → PC | RX 循环 DMA，按进度和短包超时取数，转入独立 USB IN 槽。未被主机取走的槽不可复用；无流控时环溢出可计数、可恢复，不阻塞另一通道 |

- 保留 [V1 未打开不回放的语义](../../../ailink/docs/design/cdc-port-gating.md)，不把 DTR 当唯一开关。用 IN 完成观察主机读取，验证 HPM 端点撤回、整包 ZLP、复位清队列后再定超时，不照搬 DWC2 寄存器操作。
- CDC 线路参数分路更新，在线程中等 TX 真正发完再切换。`stat` 报请求值、实配值、收发量、丢弃、溢出与错误。验收按 [UART 采样和分频](https://raw.githubusercontent.com/hpmicro/hpm_sdk/master/drivers/src/hpm_uart_drv.c)及实测位宽，不以主机设置成功代替。
- 10 Mbaud、8N1 每路每向 1 MB/s，8 KiB RX 环只覆盖约 8.2 ms。以此为初始预算，按最坏服务间隔和高水位调整。DMA 描述符与缓冲分区、对齐、总线可达性和缓存属性用链接图及实测确认，不把 288 KiB 当连续通用 RAM。[参考收发路径](https://hpm-sdk.readthedocs.io/zh-cn/latest/samples/cherryusb/device/cdc_acm/cdc_acm_uart_com/README_zh.html)。

## 3. 控制、探针与诊断

- **aicli**：CDC2 独立命令线程，接受 LF / CRLF，一问一答，以 `OK [key=value ...]` 或 `ERR <code>` 结束；无异步日志、提示符或强制回显。`help`、`info`、`stat`、`gpio get`、`gpio in G0`、`gpio out G0 1`、`fw update` 为首版命令基线。`gpio get` 返回方向和电平位图，bit 0–7 对应 G0–G7；输出先预置电平再使能，非法参数不改变引脚。关闭终端不清输出，复位和升级回高阻。
- **DAP**：独立命令线程，复用 V1 的 CMSIS-DAP 命令核心，板级重写 RISC-V 位操作、方向切换和时序。连接前和断开后释放信号，nRESET 只拉低或释放。不得长时间屏蔽 USB / UART 中断。
- **诊断**：Boot、App 和异常输出都走 J6 UART0。异常先保存寄存器，再走独立栈和限时轮询发送，不依赖调度器、USB、堆或日志锁。[转储和验收](bringup.md)定义主机如何归档和判定结果。

## 4. 从 EVK 适配本板时必须改的地方

- `board/pinmux.c`、`board.c`：补齐 UART2 的 PB08/09 和时钟。参考 BSP 的 UART2 TX DMA 选项误依赖 UART6，不为绕开它启用无关设备。`rtt_board.c` 的早期输出也要指向 UART0，不能让 `BOARD_APP_UART_BASE` 把日志送入桥接的 UART3。
- 复位和 Boot 期间 15 路目标信号高阻。PA24/25 设模拟模式，两个镜像初始化 USB 前都需 `usb_phy_using_internal_vbus(HPM_USB0)`。PY00/01、PA08/09 是低有效活动灯，不继承 EVK 的 USB ID/OC 复用。PA03 是 BOOT1，完成启动采样后才驱动 RGB；指示灯不得阻塞数据泵。
