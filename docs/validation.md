# ailink V2 实板验证

[复测命令与接线要求](../CONTRIBUTING.md) · [固件架构与协议](architecture.md)

| 项目 | 样板实测 |
| --- | --- |
| [首刷与启动](#boot) | 连续 3 轮进出 ROM ISP，分区写入后逐字节回读校验 |
| [故障恢复](#3-无-jtag-的崩溃取证) | 10 次硬复位均匹配构建 ID，5 类故障均在约 2.1 秒后恢复 |
| [USB 升级](#update) | 拒绝错包，取消传输后断电再上电可经 USB 重传 |
| [SWD](#swd) | STM32H7 烧写与 GDB 单步通过；双包提升 DP 读吞吐量，烧录速度未提升 |
| [GPIO](#gpio) | 8 路输出使能和本脚电平回读均匹配 |
| [双串口](#uart) | USB HS 下双路同时 10 Mbaud，片内环回 600 秒、外部交叉 60 秒，满载零丢弃 |
| [并发升级](#并发时复位与升级) | UART、GPIO 和 SWD 活跃时，三轮均在 0.52–0.72 秒内进入 Boot |
| [Windows 11](#windows) | 三路 COM、WinUSB 探针和 Boot 单 COM 升级均通过 |

## 1. 一次接线，三条独立路径

```text
PC ── USB ── V1 ── 串口 A + PB0/PB1 + GND ──→ V2 J6   开发与取证
PC ── USB ───────────────────────────────────→ V2 J1   供电与产品验收
                                              V2 J2 ── SWD ── STM32H7（自供电）
```

日常升级只接 V2 USB-C。首刷、恢复和故障取证用下表的 V1 台架。两块板分别经 USB 供电，等 V2 上电后再由 V1 驱动信号。**J6.1 方盘是 3V3 参考，留空。**

| V1（3.3 V 逻辑） | V2 背面 J6 | 用途 |
| --- | --- | --- |
| 串口 A TX / PC6，`if00` | 4 · PA01 / UART0_RX | 主机 → ROM ISP |
| 串口 A RX / PC7，`if00` | 3 · PA00 / UART0_TX | ROM 应答、Boot/App 日志、转储 → 主机 |
| GPIO bit0 / PB0 | 6 · BOOT0 | 复位期间进 ISP 拉高、正常启动拉低，采样后释放 |
| GPIO bit1 / PB1 | 5 · RESETN | 输出低复位，切输入释放，由板载上拉恢复 |
| GND | 2 · GND | 公共地 |

**SWD 目标**：自供电 H7 接 SWCLK（J2.8）、SWDIO（J2.10）、地和可选的目标复位 nRESET（J2.4）。J2.2、J2.6 两根电源脚留空，断开 H7 板载调试器对 SWD 的驱动。见硬件仓[完整引脚表](https://github.com/Huanfiy/ailink-hw-v2/blob/main/docs/design/hpm5301-pinout.md)。

<a id="boot"></a>

## 2. 首刷与启动

[ROM 预检](../tools/host/rom.py)连续 3 轮进出 ISP 成功。每轮从 `0x80000400` 两次读取 16 B，内容一致。退出后 PB0、PB1 均为输入，BOOT0=0、RESETN=1。

[烧录工具](../tools/host/dev.py)按分区写入后整段回读，与本地镜像逐字节比对。随后从 UART0 捕获 `BOOT → jump → READY`，核对 Boot 和 App 两个构建 ID。

<details>
<summary>ROM 返回值、NOR 参数与 J6 复位时序</summary>

- [先楫 Linux CLI v0.7.0](https://github.com/hpmicro/hpm_manufacturing_tool/releases/tag/v0.7.0) 以 115200 连接串口 A。`query-rte` 返回 ROM `V1.2.0`、SoC Rev `V1.0.0` 和 ISP 可见的 ILM 128 KiB、DLM 96 KiB。
- 未配置 XPI 时直接查询返回 `1001009`。向 ILM `0x200` 临时写入 [NOR 参数](../board/layout.py)再执行 `config-memory`，读到 NOR `0x80000000`–`0x800fffff`，容量 1 MiB，页 256 B、扇区 4 KiB、块 64 KiB。
- 此 ROM 对 `verify-checksum` 返回 `1002000`（不支持），因此写后用 `read-memory` 校验。写入范围按 4 KiB 向外对齐，保留 Boot 的 NOR 参数之前 1 KiB，内容相同则跳过。
- V1 拉低 RESETN 至少 300 µs，设定 BOOT0 电平，释放 RESETN，等采样完成再释放 BOOT0。正常启动前先以 115200 8N1、raw 打开串口 A 并清掉 ISP 残留，再释放 RESETN，捕获首字节。

</details>

## 3. 无 JTAG 的崩溃取证

Debug 固件的[故障回归](../tests/hil/fault.py)连续 10 次硬复位均匹配两个构建 ID。随后注入 5 类故障，均收到 EWDG0 复位标志 `0x00010000`，约 2.1 秒后重新 `READY`。

非法指令、RT 断言、坏 SP 和栈底标记破坏均有转储，其中 `SP=1` 时只收到寄存器。关中断卡死时，依据最后一条日志和复位标志定位。手动复现前先[启动 UART0 监听](../CONTRIBUTING.md#j6)。

<details>
<summary>故障注入、转储解码与试启动失败记录</summary>

- Debug 通过 J6 UART0 接收 `!fault <字符>\n`。`i/a/s/o/h` 依次触发非法指令、RT 断言、坏 SP、栈底标记破坏、关中断卡死。
- [异常入口](../board/fault_entry.S)保存整数寄存器，切换到 2 KiB 应急栈。[ALD1 转储](../board/fault.c)包含构建 ID、异常 CSR、原始寄存器、上下文、最多 512 B 栈和 CRC32。
- [主机解码](../tools/host/dump.py)核对帧、归档 ELF 和构建 ID，用 RISC-V `addr2line` 解析 PC 和帧指针链。非法指令用例的故障 PC 和调用者均可定位到源码。Release 的调用链可能不完整。
- 早期台架用空 App 和确认就绪前卡死的专用镜像分别测得 `reject=header`、`reject=trial`。两次均通过 J6 只重刷 App 恢复。

</details>

## 4. USB 与外部接口

Linux 下 App 枚举 7 个接口，Boot 枚举单 CDC，两者 UID 相同。默认均为 HS（480 Mbit/s，bulk 512 B）。临时强制 FS 的固件也通过了 App 命令和 Boot 上传验证（12 Mbit/s，bulk 64 B）。

<a id="update"></a>

### USB 升级与断刷恢复

Debug 与 Release App 往返升级、直接用 `sb --ymodem -b -k` 发送均通过。升级后重新连接同一 UID，用 `info` 核对构建 ID。

传完 3 KiB 后取消升级，断电再上电，**只接 V2 USB-C 即可重传并恢复 App**。断电点在取消传输后的等待期，未覆盖 NOR 擦写或提交头页的瞬间。

<details>
<summary>错包、传输中断和试启动失败的实测结果</summary>

[自动错包测试](../tests/hil/upgrade.py)覆盖镜像头、数据块和载荷校验。复测会擦写 App，按[专用样板要求](../CONTRIBUTING.md#按改动选择实板测试)操作。复位、断电和试启动失败由台架另测。

| 测试条件 | 实板结果 |
| --- | --- |
| 错板型、坏头 CRC、超出槽长 | 拒绝，硬复位仍启动原版本 |
| 块 CRC16 错、重复上一块、提前 EOT、整包载荷 CRC32 错 | 请求重传、补 ACK 或取消，未提交坏包；可在同一 Boot 中重传 |
| 305,720 B 有效 App，块号跨越 255 → 0，末块不足 1 KiB | 标准 `sb` 传输后成功启动；J6 独立回读 App 逐字节一致，Boot 镜像未变 |
| 上传中关闭主机端口 | 重跑升级成功 |
| 双 EOT 后、空结束块前拉低 RESETN，保持供电 | 收到 `BOOT recovery=header`，随后仅经 USB 恢复 |
| 传完 3 KiB 后取消，旧头已擦；隔离 V1 和自供电 H7 信号，断电再上电 | 同 UID 的 Boot CDC 重新枚举，`update` 从头安装，App 三路 CDC 恢复，`info` 匹配、`stat` 为 HS |
| 合法 App 在试启动确认前关中断卡死 | EWDG0 复位后 `BOOT recovery=trial`，Boot CDC 接受重传，正常 App 恢复 |

</details>

<a id="swd"></a>

### SWD 探针

[`./run.sh test dap`](../tests/hil/dap.py) 以单次读取的 DPIDR 为基准，按顺序校验满包和短包的块读结果。测试只读 DP，目标保持运行。`--seconds N` 可持续压测。

#### H7 实际烧录、GDB 与 DAP 包队列

在 STM32H7 专用台架上，OpenOCD 完成 128 KiB 全片烧写与校验，GDB 硬件断点和单步均通过。**双包提高了 DP 读吞吐量，未提高 OpenOCD 烧录速度。**

| 在途包 | DP 读吞吐量 | Flash 写速 | 擦除 | 写入 | `flash verify_bank` |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 456.0 KiB/s | 106.7 KB/s | 0.776 s | 1.228 s | 0.429 s，匹配 |
| 2 | 491.7 KiB/s | 105.9 KB/s | 0.788 s | 1.238 s | 0.458 s，匹配 |

两项均用 USB HS。DP 读速按 DPIDR 载荷计；Flash 写速只计 `flash write_bank`（1 KB = 1000 B）。下列 SWD 频率均为请求值，未实测 SWCLK 波形和最高稳定频率。

<details>
<summary>H7 身份、DP / AP 读取与并发压测</summary>

- Debug、Release、临时强制 FS 均通过。`DPIDR=0x6ba02477`、`DBGMCU_IDCODE=0x20036450`（`DEV_ID=0x450`、`REV_ID=0x2003`）。OpenOCD 0.12 的 `usb_bulk` 后端指定 V2 序列号和接口 6，仅读 AP2 时用 `mem_ap` 得到相同芯片 ID。只读验收避开 `target/stm32h7x.cfg`，其 `examine-end` 会写调试及看门狗冻结寄存器。
- HS 下交替读取 121–127 个 DPIDR 字，三轮各 512 包取中位数，按请求顺序核对每个应答，零错包。上表的 DP 读速取自新固件的单包和双包测试；旧版单包为 466.1 KiB/s。
- 请求 100、500 kHz 和 1、2、4、8 MHz，每档 1,016 次 DP ID 读取及一次芯片 ID 读取均匹配，同轮 240 次 `aicli` 查询通过。另一次 150 秒长测请求 8 MHz，11,730,101 次 DP 读取和 721 次 AP2 ID 匹配。
- 另测满包 OUT、截断和越界命令拒绝、`TransferAbort` 后重读、USB 总线复位后重连。引入 DAP 前后，Debug、Release 的 Boot ELF 各自逐字节一致，J6 回读匹配并跳过 Boot。

</details>

<details>
<summary>Flash 备份与还原、GDB 单步及内存读写</summary>

- 容量寄存器 `0x1ff1e880` 与 OpenOCD 均报告 128 KiB，单 Bank、单扇区。测试范围 `[0x08000000,0x08020000)`，RDP `0xaa`，无写保护。写入前用 `dump_image` 和 `flash read_bank` 分别备份并逐字节比对；每轮还原原始镜像，复位后全量读回比对。
- OpenOCD 0.12.0 使用 `cmsis_dap_backend usb_bulk`、接口 6，按 UID 指定 V2，请求 SWD 16 MHz。测试镜像为可执行计数循环加确定性填充，共 131,072 B。
- Arm GNU GDB 14.2.90：`monitor reset halt` 使用 `SYSRESETREQ`。执行 `maintenance flush register-cache` 后读到 PC=`0x08000400`、SP=`0x20010000`。硬件断点 `0x08000404` 命中后执行 `stepi`，R0 从 0 到 1、PC 到 `0x08000406`，再软复位回入口。
- 另测暂停 Cortex-M7，写入、回读并恢复 R0 和 256 B DTCM，随后恢复运行、关闭内核调试。

</details>

<a id="gpio"></a>

### GPIO：`./run.sh test gpio`

[GPIO 测试](../tests/hil/gpio.py)在空载、初始全输入时逐脚输出高→低→高。8 路输出使能和本脚电平均匹配；外部通路可用 [`--paired` 跳线](../CONTRIBUTING.md#按改动选择实板测试)验证。

`aicli` 正确处理分包和多行命令，拒绝错误脚号、非法参数和超长输入。

另用测量固件将 8 路置为输出，重开终端后状态保留。J6 硬复位后，在 App 初始化引脚前读到 `OE=00`；执行 `fw update` 时，复位前也读到 `OE=00`。

<a id="uart"></a>

### 双路串口：`./run.sh test uart`

USB HS 下，两路同时以 10 Mbaud、8N1 全双工收发。满载阶段逐字节比对，零错误、零丢弃、零溢出。关闭串口和停读在满载测试后单独验证。

| 测试 | 条件 | 实板结果 |
| --- | --- | --- |
| 片内环回 | 环回 App，600 秒 | 每路收发各 600 MB，约 1.00 MB/s |
| 外部交叉 | 普通 Release，60 秒 | 两向各 60 MB，约 1.002 MB/s |
| 端口关闭 | 每路发送 4 KiB | 重新打开无旧数据回放 |
| 主机停读 | 每路注入 192 KiB | 排空旧缓冲后两路均恢复，无需重开 |

[复测时选择交叉接线或片内环回](../CONTRIBUTING.md#uart-片内环回)。当前 [`--dap`](../tests/hil/uart.py) 并发读取 DPIDR；下文的 AP2 芯片 ID 校验来自早期 H7 专项联测。

<details>
<summary>线路参数、满载计数与 H7 并发记录</summary>

- 两路使用不同种子，分别校验 115200 7E2、921600 8O1、2 M 8N2、10 M 8N1，覆盖 1 / 7 / 63 / 64 / 65 / 511 / 512 / 513 / 1024 / 2048 B、整包 ZLP 和 DTR 拉低后通信。CDC0 切到 8 M 时 CDC1 保持 10 M，单路活动灯引脚位图正确。
- **片内环回**：60 秒基线后另跑 600 秒。每路 USB OUT、TX DMA、RX DMA、USB IN 增量均为 600,000,000 B。TX 峰值均为 16 槽，触发 NAK；RX 峰值分别 1,537 / 1,555 B（容量各 16 KiB）。`tx_hwm`、`rx_hwm` 为上电以来的峰值。
- **同期 H7 联测**：完成 11,718 次 `stat`、39,605,077 次 DP 读取和 2,436 次 AP2 芯片 ID 校验。活动灯引脚均检测到有效电平，RGB DMA 未报错。
- **外部交叉**：`loop=0`，`./run.sh test uart --cross` 两向各 60,000,000 B 逐字节匹配，STATUS 灯目检正常。普通 Debug / Release 无跳线时，两路各发 512 B `0x55`，TX DMA 完成、对应灯脚有效，无自身回显。
- **FS 兼容性**：临时强制 FS 的环回固件下，两路 115200 / 921600 的短包、整包和 ZLP 均通过。复测时用 `stat` 确认 `usb=FS`，在 64 B 包长边界测 63、64、65 B。

</details>

<details>
<summary>首次打开、关闭和停读时的数据去向</summary>

- 临时环回镜像在两个数据口首次打开前各用 TX DMA 注入 1,024 B；两路均 `rx=drop=1024`、`in=0`，打开后只收到新数据。另试请求 11 Mbaud，两路都保留原实配 10 Mbaud 并增加 `cfg_err`，再切回 115200 通过。
- 环回时以 115200 预排 4 KiB，关闭端口后由 UART 继续发出；外部交叉时先关闭接收口再从另一路发。两种模式下各路均丢弃 4,096 B，重开无回放。
- 10 分钟环回长测后单独注入停读，观察到暂停、超时撤回和丢弃。两路各丢弃 184,796 / 184,677 B，均恢复。丢弃量随主机缓冲和调度变化。

</details>

### 并发时复位与升级

双路 UART 传输、G0–G7 全高、SWD 活跃时发 `fw update`，三轮约 0.52–0.72 秒进入 Boot，USB 重传后均核对新 App ID。另在保留半行 GPIO 命令和两个未读 DAP 应答时复位 USB 总线，旧半行未执行、输出释放，DAP 可重新连接。

<details>
<summary>并发计数与引脚释放记录</summary>

- 双路 10 Mbaud 环回、双包 DAP 连读和 `stat` 并发 60 秒：每路 60,000,000 B 逐字节匹配，无丢弃、溢出或错误；3,986,276 次 DP 读取、245 次 AP2 ID 匹配。
- 普通和环回模式均用临时测量 App 经 J6 输出寄存器。交接前 HDMA 0–3 全开，交接后通道使能、15 个目标脚的 OE、UART 复用和上下拉均为 0。这里测的是寄存器状态，未测高阻漏电或切换瞬态。

</details>

<a id="windows"></a>

### Windows 11 免装第三方驱动

Windows 11 26100.1742 离线实测（VirtualBox xHCI 透传，早于 App 产品名调整）：三路 COM 自动绑定 `usbser.inf`，探针自动绑定 `winusb.inf`。数据口环回、控制命令、SWD 读取和 Boot 单 COM 升级均通过。

虚拟机中 Boot / App 切换会改变 PID，按同一 UID 重新附加设备。

<details>
<summary>Windows 接口实测与 Linux 描述符检查</summary>

| 接口 | Windows 实测 |
| --- | --- |
| App `MI_00`、`MI_02`、`MI_04` | 按父设备 UID 和接口号定位。环回 App 以 115200、1 Mbaud 分别校验 1–4096 B 多种包长，每口每档 6791 B；控制口 `info/stat/gpio get` 正常 |
| App `MI_06` | 接口 GUID `{CDB3B5AD-293B-4663-AA36-1AAE46463776}`。调用 `CreateFile`、`WinUsb_Initialize`，经 EP03/83 读取 DAP 信息及 H7 `0x6ba02477`、`0x20036450`。复合父节点和四个子节点问题码均为 0 |
| Boot `MI_00` | `OK reboot=boot` 后，单 COM 绑定 `usbser.inf`。收到 `C` 后发送 47 个 YMODEM-1K 数据包（47,156 B）及空结束块，重连核对 Release ID、`loop=0` 和 WinUSB 读 H7 |

Linux 上的 [`test usb`](../tests/hil/descriptors.py) 核对 App 产品名、`if04=aicli` 及 8 个 bulk 端点的最大包长。实读 BOS 33 B、MS OS 2.0 178 B，与独立构造的结构逐字节比对，含平台 UUID、长度、功能子集 6、`WINUSB` 及双 NUL 结尾的 `DeviceInterfaceGUIDs`。

</details>
