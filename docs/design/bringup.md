# 开发台架与自动化验收

已上板验证 M0–M3 和 M4 片内环回。GPIO 跨脚、两路 UART 外部交叉及仪器验收见末节。主机入口见 [README](../../README.md)，镜像和 USB 契约见[系统架构](architecture.md)。

## 1. 一次接线，三条独立路径

```text
PC ── USB ── V1 ── 串口 A + PB0/PB1 + GND ──→ V2 J6   开发与取证
PC ── USB ───────────────────────────────────→ V2 J1   供电与产品验收
                                              V2 J2 ── SWD ── STM32H7（自供电）
```

空板不要求出现 USB 设备。开发用 V1 → V2 J6，按下表接线。M2 的日常升级只需 V2 USB-C；到 M3 验证 SWD 时再接自供电 H7。

| V1（3.3 V 逻辑） | V2 背面 J6 | 用途 |
| --- | --- | --- |
| 串口 A TX / PC6，`if00` | 4 · PA01 / UART0_RX | 主机 → ROM ISP |
| 串口 A RX / PC7，`if00` | 3 · PA00 / UART0_TX | ROM 应答、Boot/App 日志、转储 → 主机 |
| GPIO bit0 / PB0 | 6 · BOOT0 | 复位期间进 ISP 拉高、正常启动拉低，采样后释放 |
| GPIO bit1 / PB1 | 5 · RESETN | 输出低复位，切输入释放，由板载上拉恢复 |
| GND | 2 · GND | 公共地 |

**上电边界**：V1、V2 分别经 USB 供电。J6.1 方盘是 3V3 参考，不接；不在 V2 未供电时由 V1 驱动信号。J2.4 是**外部目标**复位，不是 J6.5。H7 仅接 SWCLK（J2.8）、SWDIO（J2.10）、地和可选 nRESET（J2.4），J2.2 / J2.6 两根电源脚均不接。先确认 H7 板载调试器未同时驱动 SWD。详见[硬件接口](../../../ailink-hw-v2/docs/design/hpm5301-pinout.md)。

## 2. 自动开发闭环

### M0 实测：`./run.sh test rom`

- [预检程序](../../tools/host/rom.py)按 V1 产品串、VID/PID、UID 和 USB 父设备绑定 EP0 与 `if00`，用[掩码命令](../../../ailink/tools/host/ailink-gpio.py)只操作 PB0/PB1。端口占用、两脚非输入、PWM 未停或空闲电平不对均中止；不会自行接管残留输出。复位时主动给 BOOT0 确定电平，不依赖刚从高电平释放时的下拉时序。
- [官方 Linux CLI v0.7.0](https://github.com/hpmicro/hpm_manufacturing_tool/releases/tag/v0.7.0) 指定 `-p /dev/ttyACM…`，默认 115200。连续 3 轮进出 ISP 成功：ROM `V1.2.0`，SoC Rev `V1.0.0`。`query-rte` 返回的是版本与 ISP 可见内存范围（ILM 128 KiB、DLM 96 KiB），**不是唯一料号**，也不能据此推断 App 全部可用 RAM。
- 直接查询未配置的 XPI 返回 `1001009`。先向 ILM `0x200` 临时写入 [NOR 参数](../../board/layout.py)再 `config-memory`，实测 NOR `0x80000000`–`0x800fffff`，1 MiB，页 256 B、扇区 4 KiB、块 64 KiB；每轮从 `0x80000400` 两次读取 16 B 一致。退出复核 BOOT0=0、RESETN=1、两脚输入。未擦写 Flash，未访问 OTP。
- **M1 写入前提**：核对目标板型、擦除范围、[镜像载入地址](../../tools/build/images.py)和分区，禁止整片擦除或写 OTP。此 ROM 对 `verify-checksum` 返回 `1002000`（不支持）；改用 `read-memory` 全量读回和本地镜像逐字节比较。M0 的短读不能替代写后校验。

### M1 实测：每轮 `./run.sh dev`

```text
构建并归档 → 锁 V1 → 进 UART0 ISP → 指定区间写入与回读
     → 接管 UART0 监听 → 正常启动 → 匹配构建 ID → 测试或解码故障
```

| 阶段 | 控制动作与判据 |
| --- | --- |
| 进 ISP | V1 用 `dir` / `set` 拉低 RESETN，置 BOOT0 高，稳定后释放 RESETN；复位低脉宽至少 300 µs。等启动采样完成再释放 BOOT0。**不用** V1 的正脉冲 `pulse`，也不主动推高 RESETN |
| 写入 | 烧录器独占串口，禁止日志进程抢读。[主机工具](../../tools/host/dev.py)按 4 KiB 向外对齐写入范围，保留 Boot 的 NOR 参数之前 1 KiB，内容相同则跳过；不同则分区写并整段回读。`dev` 发现 Boot 不匹配即停止，只有 `dev --boot` 允许更新 Boot |
| 捕获首字节 | 烧录器退出后，再次拉低并保持 RESETN，置 BOOT0 低；以 **115200 8N1、raw** 打开 V1 A 路并启动读取，清掉 ISP 残留后再释放 RESETN，完成采样后释放 BOOT0。先听后复位，避免 V1 的未开口丢弃策略吞掉早期日志 |
| 判定 | 等 Boot 启动原因、App 构建 ID 和就绪标记。USB 功能阶段再核对枚举身份与 `info`。遇异常先保存现场，未匹配版本、超时或收到坏帧都不算通过 |
| 收尾 | 失败或中断也释放 BOOT0 和 RESETN 为输入，关闭本轮占用。下轮先重读 GPIO 状态；V1 掉线则要求人工核实，不自动改选另一台 |

V1 的 `if02` 留作可选低速对端。开发阶段从 J6 反复更新；**用户升级验收必须走 V2 自己的 USB**，不能自动回退到 J6。

## 3. 无 JTAG 的崩溃取证

- [异常入口](../../board/fault_entry.S) 在原栈之外保留整数寄存器并切到 2 KiB 应急栈；IRQ 和机器模式 ECALL 交原处理器。首个临时寄存器使用低 ILM 的一字，链接后校验在 x0 相对寻址范围内。
- [ALD1 转储](../../board/fault.c)经 UART0 限时轮询输出：构建 ID、异常 CSR、原始寄存器、上下文和最多 512 B 栈，末尾 CRC32。异常 SP 不解引用；纯卡死只依据最后阶段和复位标志判断。没有主机监听就没有持久化副本。
- [主机解码](../../tools/host/dump.py)核对帧、归档 ELF 和构建 ID，再用 RISC-V `addr2line` 解析 PC 和帧指针链。`build/runs/<轮次>/` 保留原始 `.uart`，验收时另存解码 `.txt`。Release 不保证完整调用链。

**实测（Debug）**：`./run.sh test m1` 连续 10 次硬复位均匹配双 ID，随后从 J6 注入非法指令、RT 断言、坏 SP、栈底标记破坏和关中断卡死。前四项有转储，`SP=1` 仅收寄存器；卡死没有伪造转储。五项均收到 EWDG0 复位标志 `0x00010000`，约 2.1 秒重新 READY。故障注入仅编入 Debug。另用空 App 和单独构建的确认前卡死镜像，分别得到 `reject=header`、`reject=trial`，已验证 J6 只重刷 App 即可恢复。

## 4. 里程碑与通过条件

按依赖推进；未具备接线、对端或仪器条件的项目记作未验证。

| 阶段 | 实施与可观察结果 |
| --- | --- |
| M0 · 已通过 | Debug / Release 均能从干净目录复建 Boot/App ELF 与 MAP，BIN 与清单逐字节一致；第 2 节台架预检已通过。首次烧写属于 M1 |
| M1 · 已通过 | 最小可诊断系统、异常与卡死恢复、J6 救砖，见第 2、3 节。M2 固件回归 10/10 次复位和 5 类 Debug 故障通过 |
| M2 · 已上板 | Linux HS / FS、三 CDC + DAP 描述符、aicli、自动和手动 YMODEM、断刷后单线恢复通过。断电覆盖范围见下表 |
| M3 · 已上板 | GPIO 本脚回读与释放；外接 H7 的只读探测、停核、SRAM 和寄存器恢复 |
| M4 · 已内测 | 双路 HS 10 Mbaud 内环回与停读恢复。外部交叉不能用内环成绩代替 |

### M2 实测：USB 升级与断刷恢复

Linux 上 App 识别出 7 个接口，Boot 单 CDC 与 App 同 UID。默认两模式均为 HS（480 Mbit/s，bulk 512 B），分别用强制 FS 临时构建验证 App 命令和 Boot 上传（12 Mbit/s，bulk 64 B）。`aicli` 分包、多行、非法字符与超长输入符合协议。Debug / Release App 往返升级和直接用 `sb --ymodem -b -k` 发送均通过，最终以同 UID 的 `info` 为准，不以 `sb` 退出码判定。

[自动错包测试](../../tools/host/m2.py)：`./run.sh test m2 build/debug/app.bin [--uid <V2序列号>]`。**仅用于专用样板，会擦写 App**；从 App 模式开始，结束时安装指定镜像。若中断，直接用 `./run.sh update <app.bin>` 恢复，不接管 J6。

| 注入点 | 实板结果 |
| --- | --- |
| 错板型、坏头 CRC、超出槽长 | 拒绝，硬复位仍启动原版本 |
| 块 CRC16 错、重复上一块、提前 EOT、整包载荷 CRC32 错 | 请求重传、补 ACK 或取消，未提交坏包；可在同一 Boot 中重传 |
| 305,720 B 有效 App，跨越 255 → 0，末块不足 1 KiB | 标准 `sb` 传输后成功启动；J6 独立回读 App 逐字节一致，Boot 镜像未变 |
| 上传中关闭主机端口；双 EOT 后、空结束块前拉低 RESETN | 前者重跑升级成功；后者收到 `BOOT recovery=header`，随后仅经 USB 恢复 |
| 传完 3 KiB 后取消，旧头已擦；隔离 V1 和自供电 H7 信号，真实断电后只接 V2 USB-C | 同 UID 的 Boot CDC 重新枚举，`update` 从头安装，App 三路 CDC 恢复，`info` 匹配、`stat` 为 HS |
| 合法 App 在试启动确认前关中断卡死 | EWDG0 复位后 `BOOT recovery=trial`，Boot CDC 接受重传，正常 App 恢复 |

**未覆盖**：真实断电发生在取消传输后的等待期，未用治具在 NOR 擦写忙或最终头页提交前后精确切断 VBUS。硬复位不等于断电。强制 FS 不代表已测物理 FS 集线器；Windows 绑定、桥接和 SWD 均不在本轮实测内。

### M3 实测：`./run.sh test dap [--uid <V2序列号>]`

- [验收工具](../../tools/host/dap.py)按 App 控制口的 USB 父设备和 UID 锁定同一块 V2，认领接口 6，不改复合设备配置。`DAP_Info` 验身份和包长；SWJ 线路复位不拉目标 nRESET。先读 `DPIDR`，再用 `TransferBlock` 读满一个 IN 包，最后通过调试 AP2 的 `0xe00e1000` 读芯片 ID。只配置 DP 电源请求、SELECT 与 AP TAR，不写 DRW；结束恢复原电源请求并断开 DAP。
- Debug、Release、临时强制 FS 均通过。实板 `DPIDR=0x6ba02477`、`DBGMCU_IDCODE=0x20036450`（`DEV_ID=0x450`、`REV_ID=0x2003`，不足以唯一确定料号）。OpenOCD 0.12 的 `usb_bulk` 后端指定 V2 序列号和接口 6，仅建 `mem_ap` 访问 AP2，读数相同。**不加载 `target/stm32h7x.cfg` 做只读验收**：其 `examine-end` 会写调试及看门狗冻结寄存器。
- HS 下请求 100、500 kHz 和 1、2、4、8 MHz，每档 1,016 次 DP ID 读取及一次芯片 ID 读取均匹配，同轮 240 次 `aicli` 查询通过。另测满包 OUT、截断和越界命令拒绝、`TransferAbort` 后重读、USB 总线复位后重连。Debug 和 Release 的 Boot ELF 均与 M2 对应归档逐字节一致，J6 回读匹配并跳过 Boot。
- **专用 H7 深测**：加 `--halt-test --uid <V2序列号>` 才进入[临时写入测试](../../tools/host/h7.py)。实测 Cortex-M7 暂停、R0 变更/回读/恢复、`0x20001000` 起 256 B DTCM 的 16 轮写入/回读及原内容恢复，随后恢复运行，关闭内核调试。未写 Flash、选项字节或测试 nRESET。不能把意外掉电时的恢复当作保证。
- **独立长测**：`--seconds 150`，请求 8 MHz，11,730,101 次 DP 读取和 721 次 AP2 ID 匹配。未量实际 SWCLK 波形和最高稳定频率。

### M3 实测：`./run.sh test gpio`

[GPIO 脚本](../../tools/host/gpio.py)要求无外接负载且初始方向全输入。8 路逐脚高→低→高，本脚 DI 和 OE 匹配；错误脚号、数值、尾随参数、非法字符和超长输入被拒绝。另经临时测量固件把八路置为输出，关闭重开终端状态保留；拉低 J6 RESETN 后，在 App 初始化引脚前读到 `OE=00`，`fw update` 在复位前也读到 `OE=00`。这是输出使能与本脚采样的证据，不证明过孔、串阻和排针通路或漏电指标。

### M4 实测：`./run.sh test uart`

[主机脚本](../../tools/host/m4.py)按 V2 UID 绑定两路数据口与控制口。内环镜像与普通固件分目录，命令切换见 [README](../../README.md)。两路用不同种子逐字节比对，并核对每路 USB OUT、TX DMA、RX DMA、USB IN 四个计数的增量。正常阶段先验零错、零丢弃，再单独注入闭口和停读；`tx_hwm`、`rx_hwm` 是上电以来的峰值，独立测峰值应先复位。

- 两路均测 115200 7E2、921600 8O1、2 M 8N2、10 M 8N1，覆盖 1 / 7 / 63 / 64 / 65 / 511 / 512 / 513 / 1024 / 2048 B、整包 ZLP 和 DTR 拉低仍可通信。另测 CDC0 切到 8 M 时 CDC1 保持 10 M，单路活动灯引脚位图正确。
- **HS 双路内环回**：60 秒基线后，另跑 `--seconds 600 --dap`。每路四项计数均为 600,000,000 B，主机计时均约 1.00 MB/s，零内容错误、丢弃、溢出和 UART / DMA / USB 错误。TX 峰值均为 16 槽，触发 NAK；RX 峰值分别 1,537 / 1,555 B（容量各 16 KiB）。同期完成 11,718 次 `stat`、39,605,077 次 DP 读取和 2,436 次 AP2 芯片 ID 校验。活动灯引脚均检测到有效电平，RGB DMA 未报错。
- **首次开口**：临时内环镜像在两个数据口从未打开时，各用 TX DMA 注入 1,024 B；两路均 `rx=drop=1024`、`in=0`，首次打开无旧字节，新数据正常。另试请求 11 Mbaud，两路都保留原实配 10 Mbaud 并增加 `cfg_err`，再切回 115200 通过。
- 闭口用例在 115200 下预排 4 KiB，关口后由 UART 继续发出，待传输和撤回窗口结束再重开。外部交叉模式则先关闭接收口再从另一路发。停读用例注入 192 KiB，须看到暂停、超时撤回和丢弃计数增加，排空主机旧缓冲后不重开即可重新校验新数据。10 分钟长测后的单独注入实测：两路闭口各丢弃 4,096 B，重开无回放；停读各丢弃 184,796 / 184,677 B，均恢复。丢弃量随主机缓冲和调度变化，不是通过阈值。

- **回归**：临时强制 FS 内环下两路 115200 / 921600 的短包、整包与 ZLP 均通过，不用 FS 验 10 Mbaud。普通 Debug / Release 均为 `loop=0`，无跳线时两路各发 512 B `0x55`，TX DMA 完成、对应灯脚有效，无自身回显。Debug 的 10 次复位与 5 项故障恢复回归通过。

### 现场待验（普通 App，先确认 `stat` 为 `loop=0`）

- GPIO：无其他负载，先全输入。G0↔G4、G1↔G5、G2↔G6、G3↔G7（J4.1–4 分别接 J3.1–4）。执行 `./run.sh test gpio --paired`；每对只允许一端输出，测高低后释放再换向。复位/升级高阻可用外部弱上拉或弱下拉与示波器补验。
- 串口：先用 V1 B 路低速逐口核对丝印与 CDC 编号，断开 B 路再交叉连接 J2.7 TX1 → J2.3 RX2、J2.1 TX2 → J2.9 RX1。两路分别发送不同序列并并行接收，校验序号、内容和方向。V1 为 USB FS，不作为 10 Mbaud 性能对端。
- HS 基线：`./run.sh test uart --cross`（60 秒），再 `./run.sh test uart --cross --seconds 600 --dap`。两路 10 Mbaud 8N1 每向净吞吐 ≥ 0.95 MB/s，正常读取时零错、零丢弃、零溢出。交叉互收不能证明绝对波特率，另用示波器或逻辑分析仪量 TX1/TX2 连发 `0x55` 的位宽（目标 100 ns）。
- 指示灯：单路交叉发送时核对 TX1+RX2 / TX2+RX1，检查 D8 的颜色与 PA03 单线时序。SWD 另量 SWCLK；接入 J2.4 后再单独验 nRESET 拉低与释放。
