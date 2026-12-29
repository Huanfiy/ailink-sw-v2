# ailink V2 固件架构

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

[SConstruct](../SConstruct) 独立链接两个 RV32 镜像。Boot 裸机运行，App 使用 RT-Thread 的内核、静态线程与板级启动入口，不启用堆。两者共用 HPM SDK、CherryUSB 设备栈和不依赖 RTOS 的 [common](../common/)。布局以 [board/layout.py](../board/layout.py) 为准，恢复边界见[实板验证](validation.md)。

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

- [一次性升级请求](../board/usb.c)使用 PDGO GPR0，Boot 读取后清零；[试启动](../board/watchdog.c)使用 GPR1。仅当 EWDG0 复位且上次启动未确认时判为试启动失败。**断刷恢复只依赖 Flash 内容，不依赖保留寄存器。**
- 正常启动不枚举 Boot CDC。Boot 校验板型、格式、长度、入口和 CRC32，启动 EWDG0，关闭中断后跳转。App 自建栈、向量和运行环境，[主线程](../applications/main.c)在 USB 初始化和 aicli 线程启动后跨过系统节拍确认，再每 100 ms 喂狗，不等待主机枚举或打开串口。
- 这是**单槽可重刷**，不是 A/B 回滚。运行后才出现的逻辑故障不保证自动回退；Boot 本身损坏走 J6。QFN48 的 [ROM ISP 仅列 UART0](https://www.hpmicro.com/Public/Uploads/uploadfile/files/20250205/HPM5300DSV011.pdf#page=75)，USB 升级由自己的 Boot 完成。

### 一条命令完成升级

1. [升级工具](../tools/host/update.py)先校验本地 `app.bin`，再由[设备发现](../tools/host/device.py)按身份和 UID 选择唯一 V2。已在 Boot 模式则直接进入第 3 步；多板不取第一块，重枚举不改选别的设备。
2. App 的 CDC2 接收 `fw update`，返回 `OK reboot=boot`，等应答发送完成后置标志并复位。升级期间两路桥、GPIO 输出和 SWD 均停止，目标信号回到高阻；J2 供电开关由硬件控制，不随命令关断。
3. 主机关闭旧 tty，按**同一 UID + Boot PID** 等待单 CDC（`if00`）出现。Boot 周期发送 `C` 请求 CRC 模式，端口上只跑单文件 YMODEM-1K，不混入日志、提示符或行尾转换。手动升级时在新串口用终端的 YMODEM 发送功能选择同一文件。
4. Boot 收完、回读校验并提交镜像，完成协议收尾后复位。主机重找同一 UID 的 App CDC2，查询 `info`，核对板型和构建 ID 才报成功。传输结束不等于新版已运行。

**写入约束**

- `app.bin` 首个 256 B 页为 [ALV2 镜像头](../common/image.h)，载荷从 `0x80020100` 开始。[打包工具](../tools/build/images.py)用未封装 ELF 的 SHA-256 前 16 个十六进制字符标识构建，回填 ELF 与镜像；[Boot](../common/image.c)检查板型、版本、长度、入口、头和载荷 CRC32。先核对 YMODEM 文件长度和镜像头，再允许擦除；文件名不决定地址。CRC 用于检错，不是来源认证。
- [裸机接收器](../bootloader/ymodem.c)缓存新头，先擦首扇区使旧头失效，随后按需擦除、写载荷、逐页回读。**双 EOT、空批次结束块和 Flash 载荷 CRC32 全通过后才写头页**，回读通过再发最终 ACK。重启只运行完整有效镜像，否则停在 Boot CDC 等待从头发送。
- 支持 1 KiB 和 128 B 块，按声明长度裁掉填充。文件偏移独立于 8 位块号，丢 ACK 后重复上一块只补应答。块 CRC16 错请求重传，取消、超时或写失败不提交镜像。
- [Flash 实现](../board/flash.c)只接受 App 槽内的页偏移。核实 NOR 容量、页和扇区大小后，用 ILM `.fast` 中的函数屏蔽中断并调用 BootROM，参数和源页放在 DLM，避免同片 XIP 在擦写中取指。

## 2. USB 与双路数据面

[描述符](../common/descriptors.c)：App 为 IAD 复合设备 `1209:a152`，Boot 为单 CDC `1209:a153`（`if00`，bulk `01 / 81`，通知 `82`）。两者从芯片 UUID 影子寄存器读取同一序列号（128 bit，32 个大写十六进制字符）。**仅供本地样板**，发布前须取得 VID/PID 授权。按身份和接口选端口，不依赖 tty 序号。

| App 接口 | 功能 | Bulk OUT / IN | 通知 IN | 板端 |
| --- | --- | --- | --- | --- |
| 0 / 1 | CDC0 | `01 / 81` | `84` | UART3，PB15 / PB14 → TX1 / RX1 |
| 2 / 3 | CDC1 | `02 / 82` | `85` | UART2，PB08 / PB09 → TX2 / RX2 |
| 4 / 5 | CDC2 | `06 / 86` | `87` | aicli，纯虚拟，不占 UART0 |
| 6 | CMSIS-DAP v2 | `03 / 83` | — | PA27 / PA26 / PA10 → SWCLK / SWDIO / nRESET |

端点地址为十六进制。含 EP0 共 8 IN / 5 OUT，低于 [HPM5301 的 16 IN / 16 OUT](https://hpm-sdk.readthedocs.io/zh-cn/latest/api_doc/HPM5300_2HPM5301_2hpm__soc__feature_8h.html)。Boot 和 App 按协商速率选择描述符，控制口、串口桥与 DAP 按实际 bulk 最大包长（HS 512 B / FS 64 B）工作，不单设 FS 数据通路。

App 的 `iProduct` 为 `ailink V2 CMSIS-DAP CLI-if04`，用于匹配 OpenOCD 通用 udev 规则并提示控制口。主机按 VID/PID、厂商、UID 和 `aicli` 接口识别 App，不依赖显示名。业务串口和原始 USB 设备均绑定到控制口所在的 USB 父设备。Boot 保持 `ailink V2 Boot`。DAP 接口名含 `CMSIS-DAP`，MS OS 2.0 子集仅指向接口 6。Windows 11 已实测 `usbser` / `WinUSB` 自动绑定，见[验收记录](validation.md)。

[App 端点入口](../applications/usb_app.c)仅在 App 链接时包装 `usbd_initialize`：在描述符注册后、开 USB 中断前挂额外端点，再把总线事件依次交给[控制口](../common/control.c)、DAP 和串口桥。不让裸机 Boot 依赖应用服务。

**两路桥共用[数据泵](../applications/usb_bridge/bridge.c)，每路独立状态、缓冲和工作线程。** UART2/3 由板级高速驱动独占，不再挂通用串口驱动抢中断或 DMA；UART0 留给诊断。ISR 只交接缓冲、记事件、唤醒线程，不解析命令、不打印。

| 方向 | 传输与拥塞处理 |
| --- | --- |
| PC → UART | 每路 16 个 OUT 槽，连续整包合并提交 TX DMA，完成才归还。槽满暂停挂 OUT，让 USB NAK 反压 |
| UART → PC | 16 KiB RX 循环 DMA（10 Mbaud 8N1 约 16.4 ms），按圈数和剩余量取进度。UART 空闲中断送短包，另有 2 tick 上限；独立 IN 缓冲，整包后补 ZLP |

- [板级驱动](../board/bridge_uart.c)：HDMA 0/1 对应 UART3 RX/TX，2/3 对应 UART2 RX/TX，DLM 缓冲转换到系统地址。按线路变更时的 OUT 序号分批，等 TX DMA 结束且 `TEMT` 置位再切换。比较 120 / 80 MHz 参考源与偶数过采样分频；10 Mbaud 为 120 MHz / 12。`actual` 由寄存器反算，不是示波器测量值。
- 沿用 V1 的「未打开不回放」行为：主机取走 IN 探测 ZLP 后才送数据，DTR 下降只提示重新探测。空闲 20 ms 后再次探测。IN 超过 100 ms 无完成按关闭处理，刷新该 IN 端点并保留数据翻转位，清积压、等新探测；很快重开仍可能处于同一判断窗口。
- IN 受阻且 RX 积压达 4 KiB 时暂停本路 OUT，降到 2 KiB 以下恢复。**这不能让外部 UART 停发**：无 RTS/CTS 时长时间停读仍会丢数据。溢出、撤回和关闭期丢弃均有计数，不挤占另一通道。
- 仅 `build loop` 为 App 定义 `AILINK_UART_LOOP`，置 `MCR.LOOP` 并不接管外部 UART 引脚。正常 Debug / Release 无运行时环回开关。

## 3. 控制、探针与诊断

- **[aicli](../applications/aicli.c)**：CDC2 独立线程，接受最多 95 个可打印 ASCII 字符，以 CR、LF 或 CRLF 结束，忽略空行。每条只回一行，无提示符、回显或异步日志。`help` 列命令，`info` 返回板型、UID 和构建 ID，`stat` 返回 USB 速率与运行时间，`fw update` 切换到 Boot。成功回 `OK …`，非法行回 `ERR line`，未知命令回 `ERR unknown`。
- **[GPIO](../board/user_io.c)**：`gpio get` 返回 OE 方向和 DI 电平位图，G0–G3 对应 PB13–10，G4–G7 对应 PA28–31。`LOOP_BACK` 只强制开启输入路径，不在不同引脚间连线。`gpio out G0 1` 先预置再使能；`gpio in G0` 释放。非法参数不改引脚，关闭终端保留输出；USB 总线复位、断连和升级释放。行缓冲、引脚写入及应答绑定同一 USB 会话。
- **[统计](../applications/diag/diag.c)**：`stat 0` / `stat 1` 给出线路参数、连接线状态，`out → tx` 和 `rx → in` 字节数，`tx_hwm`（槽）和 `rx_hwm`（字节），槽满、停挂、ZLP、撤回、丢弃及各类错误。计数自启动累计，32 位自然回绕；`nak` 是槽满次数，不是总线握手包计数。
- **[指示灯](../board/lights.c)**：每 10 ms 采样收发量，低有效活动灯延展约 40 ms；`led` 低四位为 TX1、RX1、TX2、RX2 的引脚回读。RGB 仅状态改变时由 GPTMR0 节拍驱动 HDMA4 写 GPIO TOGGLE，等待枚举蓝、HS 绿、FS 青。`rgb_frames` / `rgb_err` 反映 DMA 完成及输出末态，不代表目检通过。
- **[CMSIS-DAP v2](../applications/dap/probe.c)**：独立线程，HS / FS 分别报告 512 / 64 B，声明 2 个在途包。IN / OUT 各双缓冲，按序应答，上一包 IN 在途时可执行下一个 SWD 请求。满包不补 CDC 式 ZLP，OUT 槽满时 NAK，`TransferAbort` 在 ISR 直接置位。`Connect` 与方向使能的短临界区避免 USB 复位后重新驱动引脚。先[检查请求与最大应答长度](../applications/dap/command.c)，再调用未经修改的 [Arm 参考核心](../applications/dap/reference/README.md)。仅 SWD，不宣告原子命令队列、JTAG 或 SWO。
- **[HPM5301 SWD](../board/dap/DAP_config.h)**：PA27 / PA26 用 GPIO SET、CLEAR 和 OE 切换，开启 IOC 输入回读供 `SWJ_Pins` 采样；PA10 开漏预置低，仅允许拉低或释放。未连接、DAP 断开、USB 复位和反初始化时释放三脚。用 `mcycle` 计延时，位操作期间允许中断，实际时钟受 GPIO 开销和抢占影响。
- **诊断**：Boot、App 和异常输出都走 J6 UART0。异常先保存寄存器，再走独立栈和限时轮询发送，不依赖调度器、USB、堆或日志锁。[转储和验收](validation.md)定义主机如何归档和判定结果。

## 4. 本板与参考 EVK 的差异

- 参考 BSP 的 UART2 TX DMA 选项误依赖 UART6，本板不通过该选项配置。早期输出指向 UART0，不能让 `BOARD_APP_UART_BASE` 把日志送入桥接的 UART3。
- 复位和 Boot 期间 15 路目标信号高阻。PA24/25 设模拟模式，两个镜像初始化 USB 前都需 `usb_phy_using_internal_vbus(HPM_USB0)`。PY00/01、PA08/09 是低有效活动灯，不继承 EVK 的 USB ID/OC 复用。PA03 是 BOOT1，完成启动采样后才驱动 RGB；指示灯不得阻塞数据泵。
