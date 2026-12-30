# ailink V2 实板验证

[复测命令与接线要求](../CONTRIBUTING.md) · [固件架构与协议](architecture.md)

| 项目 | 样板实测 |
| --- | --- |
| [首刷与启动](#boot) | 连续 3 轮进出 ROM ISP，分区写入后逐字节回读一致 |
| [故障恢复](#3-无-jtag-的崩溃取证) | 10 次硬复位均匹配构建 ID，5 类故障均在约 2.1 秒后恢复 |
| [USB 升级](#update) | 拒绝错包，取消传输后断电再上电可经 USB 重传 |
| [SWD](#swd) | STM32H7 烧写与 GDB 单步通过；请求 8 MHz 时，连续读取 DPIDR 约 10.3 万次/秒 |
| [GPIO](#gpio) | 8 路本脚回读通过；4 对相邻引脚短接时双向跟随，断开后不再跟随 |
| [双串口](#uart) | 双路同时 10 Mbaud，片内环回和外部交叉各 600 秒，满载零丢弃；TX 位宽约 99.78 ns |
| [并发升级](#并发时复位与升级) | UART、GPIO 和 SWD 活跃时，3 次均在 0.52–0.72 秒内进入 Boot |
| [Windows 11](#windows) | 三路 COM 和 WinUSB 自动绑定，串口交叉、SWD 读取和 Boot 单 COM 升级通过 |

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

**SWD 目标**：自供电 H7 接 SWCLK（J2.8）、SWDIO（J2.10）和公共地。J2.2、J2.6 两根电源脚留空，断开 H7 板载调试器对 SWD 的驱动。J2.4 是目标复位输出，不是 V2 自身的 J6.5。见硬件仓[完整引脚表](https://github.com/Huanfiy/ailink-hw-v2/blob/main/docs/design/hpm5301-pinout.md)。

<a id="boot"></a>

## 2. 首刷与启动

[ROM 预检](../tools/host/rom.py)连续 3 轮进出 ISP 成功。每轮从 `0x80000400` 两次读取 16 B，内容一致。退出后 PB0、PB1 均为输入，BOOT0=0、RESETN=1。

[分区烧录](../tools/host/flash.py)后整段回读，内容与本地镜像逐字节一致。UART0 输出 `BOOT → jump → READY`，Boot 和 App 构建 ID 均与镜像匹配。

<details>
<summary>ROM 版本、NOR 参数与回读方式</summary>

- [先楫 Linux CLI v0.7.0](https://github.com/hpmicro/hpm_manufacturing_tool/releases/tag/v0.7.0) 以 115200 8N1 连接串口 A。`query-rte` 返回 ROM `V1.2.0`、SoC Rev `V1.0.0` 和 ISP 可见的 ILM 128 KiB、DLM 96 KiB。
- 未配置 XPI 时查询返回 `1001009`。使用 [NOR 参数](../board/layout.py)执行 `config-memory` 后，读到 NOR `0x80000000`–`0x800fffff`，容量 1 MiB，页 256 B、扇区 4 KiB、块 64 KiB。
- 此 ROM 对 `verify-checksum` 返回 `1002000`（不支持），写后校验使用 `read-memory`。

</details>

## 3. 无 JTAG 的崩溃取证

Debug 固件连续 10 次硬复位，Boot 和 App 构建 ID 均匹配。[故障注入](../tests/hil/fault.py)的 5 个用例均触发 EWDG0 复位（`0x00010000`），从注入到重新输出 `READY` 耗时 2.14–2.16 秒。

| 故障 | UART0 观测结果 |
| --- | --- |
| 非法指令 | [解码转储](../tools/host/dump.py)后，故障 PC 和调用者均可定位到源码 |
| RT 断言、栈底标记破坏 | 分别输出断言或栈溢出信息，均有异常转储 |
| 非法栈指针（`SP=1`） | 有寄存器转储，无栈快照 |
| 关中断卡死 | 最后一条日志为 `HANG`，无异常转储 |

源码定位使用与转储构建 ID 匹配的 Debug ELF。Release 优化可能使调用链不完整。见[转储机制](architecture.md#运行计数与崩溃取证)和 [J6 监听与解码](../CONTRIBUTING.md#j6)。

## 4. USB 与外部接口

外部交叉长测、Windows 11、UART 和 nRESET 波形测试使用 Debug Boot 与 Release App（`loop=0`）。波形采自 SIGLENT SDS814X HD，10× 探头、1 MΩ 输入、DC 耦合、全带宽。

### USB 枚举与速率

Linux 下 App 枚举 7 个接口，Boot 枚举单 CDC，两者 UID 相同。[描述符检查](../tests/hil/descriptors.py)实读的 BOS（33 B）和 MS OS 2.0（178 B）与预期逐字节一致，WinUSB 功能子集只指向接口 6。

| 连接条件 | 实测结果 |
| --- | --- |
| HS（480 Mbit/s） | App 的 8 个 bulk 端点最大包长均为 512 B；Boot 上传通过 |
| 固件强制 FS（12 Mbit/s） | bulk 最大包长 64 B；App 命令、Boot 上传和 DAP 读取通过。双路串口在 115200 和 921600 下均通过短包、整包和 ZLP 测试 |

<a id="update"></a>

### USB 升级与断刷恢复

Debug 与 Release App 双向升级均通过。升级后设备 UID 不变，`info` 返回的构建 ID 与发送的镜像匹配。

**取消传输后断电，重新上电仅靠 V2 USB-C 即可恢复 App。** 断电发生在接收端等待重传期间，不能据此推断 NOR 擦写或提交头页时断电的结果。

<details>
<summary>错包、中断和试启动失败的实测结果</summary>

[自动错包测试](../tests/hil/upgrade.py)覆盖镜像头、数据块和载荷校验，会擦写 App。硬复位、断电和试启动失败为独立台架测试。

| 测试条件 | 实板结果 |
| --- | --- |
| 错板型、坏头 CRC、超出槽长 | 拒绝，硬复位仍启动原版本 |
| 块 CRC16 错、重复上一块、提前 EOT、整包载荷 CRC32 错 | 请求重传、补 ACK 或取消，未提交坏包；可在同一 Boot 中重传 |
| 305,720 B 有效 App，块号跨越 255 → 0，末块不足 1 KiB | 标准 `sb` 传输后成功启动；J6 独立回读 App 逐字节一致，Boot 镜像未变 |
| 上传中关闭主机端口 | 重跑升级成功 |
| 双 EOT 后、空结束块前拉低 RESETN，保持供电 | 收到 `BOOT recovery=header`，随后仅经 USB 恢复 |
| 传完 3 KiB 后取消，旧头已擦；隔离 V1 和自供电 H7 信号，断电再上电 | 同 UID 的 Boot CDC 重新枚举，`update` 从头安装，App 三路 CDC 恢复 |
| 合法 App 在试启动确认前关中断卡死 | EWDG0 复位后 `BOOT recovery=trial`，Boot CDC 接受重传，正常 App 恢复 |

</details>

<a id="swd"></a>

### SWD 探针

连接自供电 STM32H7，[只读 DP 测试](../tests/hil/dap.py)收到的满包和短包顺序正确，块读结果均与单次读取的 DPIDR `0x6BA02477` 一致。测试期间目标保持运行。

#### SWCLK 与目标读速

**空载时钟和目标读速分开测量。** 使用 Release Boot、Release App 和 USB HS。断开目标，在 J2.8 以 1 GSa/s 采样，按脉冲串内的平均周期换算 SWCLK，不计命令间空闲。

| 空载操作 | 请求频率 | 实测 SWCLK |
| --- | --- | --- |
| `SWJ_Sequence` 交替输出 0、1 | 1 / 4 / 8 / 16 MHz | 约 0.94 / 3.30 / 6.34 / 9.64 MHz |
| `SWD_Sequence` 输入采样 | 8 / 16 MHz | 约 5.21 / 7.55 MHz |

接入 H7 后，双包交替读取 127 和 126 个 DPIDR 字。每档连续测量 10 秒，按主机校验通过的字数计算读速，对比[每半周期扣除的固定开销](../board/dap/DAP_config.h)。

| 请求频率 | 补偿 1 个 CPU 周期 | 补偿 8 个 CPU 周期 | 读速提升 |
| --- | ---: | ---: | ---: |
| 8 MHz | 81.24 千字/秒 | 103.09 千字/秒 | 26.9% |
| 16 MHz | 120.77 千字/秒 | 136.87 千字/秒 | 13.3% |

补偿 8 个周期时，请求 1、2、4、6、8、10、12、14、16 MHz 共校验 3,902,019 个 DPIDR 字。另在请求 8 MHz 时持续读取 150 秒，15,536,983 个字全部匹配。请求频率不代表目标端实测时钟或最高稳定频率。

#### 复位输出

**J2.4 nRESET**：以 V1 PA6 的内部弱上拉为负载，通过 `DAP_SWJ_Pins` 拉低再释放，两端均回读 `1 → 0 → 1`。实测电压为 3.285 → 0.019 → 3.275 V，释放上升时间约 2.9 µs。该测试验证开漏输出，不涉及 H7 硬件复位。

#### STM32H7 烧录、GDB 与 DAP 队列深度对比

以下队列深度对比使用半周期补偿为 1 周期的固件。OpenOCD 完成 128 KiB 全片烧写与校验，GDB 硬件断点和单步均通过。**双包提高了 DP 读吞吐量，未提高 OpenOCD 烧录速度。**

| 在途包 | DP 读吞吐量 | Flash 写速 | 擦除 | 写入 | `flash verify_bank` |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 456.0 KiB/s | 106.7 KB/s | 0.776 s | 1.228 s | 0.429 s，匹配 |
| 2 | 491.7 KiB/s | 105.9 KB/s | 0.788 s | 1.238 s | 0.458 s，匹配 |

两项均用 USB HS。DP 读速按 DPIDR 载荷计；Flash 写速只计 `flash write_bank`（1 KB = 1000 B）。

<details>
<summary>H7 专项测试：DP / AP 读取与并发压测</summary>

- Debug、Release 和强制 FS 配置下均读到 `DBGMCU_IDCODE=0x20036450`（`DEV_ID=0x450`、`REV_ID=0x2003`）。OpenOCD 0.12 仅用 `mem_ap` 访问 AP2，芯片 ID 一致。未加载会在 `examine-end` 写寄存器的 `target/stm32h7x.cfg`。
- DP 读速对比使用同一双缓冲固件，交替读取 121–127 个 DPIDR 字。每档 3 组、每组 512 包，取吞吐量中位数，应答顺序和内容均正确。
- 请求 100、500 kHz 和 1、2、4、8 MHz，每档 1,016 次 DP ID 读取及一次芯片 ID 读取均匹配，并发的 240 次 `aicli` 查询通过。请求 8 MHz 持续 150 秒，11,730,101 次 DP 读取和 721 次 AP2 ID 校验均匹配。
- 满包 OUT、截断和越界命令拒绝、`TransferAbort` 后重读、USB 总线复位后重连均通过。

</details>

<details>
<summary>Flash 备份与还原、GDB 单步及内存读写</summary>

- 容量寄存器 `0x1ff1e880` 与 OpenOCD 均报告 128 KiB，单 Bank、单扇区。测试范围为 `[0x08000000,0x08020000)`，RDP `0xaa`，无写保护。`dump_image` 和 `flash read_bank` 的备份一致；还原、复位后独立全量读回，与原图逐字节一致。
- OpenOCD 0.12.0 使用 `cmsis_dap_backend usb_bulk`、接口 6，请求 SWD 16 MHz。测试镜像为可执行计数循环加确定性填充，共 131,072 B。
- Arm GNU GDB 14.2.90：硬件断点命中后单步执行计数循环，R0 从 0 变为 1，PC 前进 2 字节。`SYSRESETREQ` 软复位后刷新寄存器缓存，确认 PC 回到镜像入口。
- 暂停 Cortex-M7 后，R0 和 256 B DTCM 的写入、回读与恢复均通过。目标恢复运行，内核调试关闭。

</details>

<a id="gpio"></a>

### GPIO 回读与外部通路

[本脚回读](../tests/hil/gpio.py)和外部通路分开验证。**本脚电平正确，不能证明相邻引脚彼此独立。**

| 测试条件 | 实板结果 |
| --- | --- |
| 空载、初始全输入，逐脚输出高 → 低 → 高 | 8 路输出使能和本脚电平均匹配 |
| 逐对短接 G0↔G1、G2↔G3、G4↔G5、G6↔G7，仅驱动一端，释放后换向 | 4 对均双向跟随，断开后不再跟随 |
| 控制口分包或连续发送多行命令 | `aicli` 逐行应答，拒绝错误脚号、非法参数和超长输入 |
| 8 路输出，关闭并重开控制口 | 输出保持 |
| J6 硬复位或执行 `fw update` | 测量固件在硬复位后 App 初始化引脚前、升级复位前均读到 `OE=00` |

相邻引脚测试与自动测试的 [`--paired` 接线](../CONTRIBUTING.md#按改动选择实板测试)不同。`OE=00` 表示输出使能已清零，不是高阻漏电测量。

<a id="uart"></a>

### 双路串口

USB HS 下，两路同时以 10 Mbaud、8N1 全双工收发。**片内环回和外部交叉均逐字节匹配，满载阶段零丢弃、零溢出，无 UART、DMA 或 USB 错误。** 关闭串口和停读测试单独统计。

| 测试 | 条件 | 实板结果 |
| --- | --- | --- |
| 片内环回 | 环回 App，600 秒 | 每路收发各 600 MB，约 1.00 MB/s |
| 外部交叉 | TX1 → RX2、TX2 → RX1，并发 SWD 和 `stat`，600 秒 | 两向各 600 MB，均为 0.99988 MB/s |
| 端口关闭 | 每路发送 4 KiB | 重新打开无旧数据回放 |
| 主机停读 | 每路注入 192 KiB | 排空旧缓冲后两路均恢复，无需重开 |

**TX 波形**：两路 TX 仅接探头，按 10 Mbaud、8N1 连发 `0x55`。以 1 GSa/s 同步采集 1 ms，每路统计 5,010 个完整周期。平均周期 199.55 ns，对应位宽约 99.78 ns、速率约 10.022 Mbaud（+0.22%）。边沿时间包含探头和示波器的响应。

| 测点 | 10%→90% 上升时间中位数 | 90%→10% 下降时间中位数 | 采样窗口内最小 / 最大电压 |
| --- | ---: | ---: | ---: |
| J2.7 TX1 | 4.3 ns | 4.3 ns | −0.06 / 3.50 V |
| J2.1 TX2 | 6.6 ns | 6.7 ns | 0.02 / 3.49 V |

<details>
<summary>线路参数、满载计数与并发负载</summary>

- 两路使用不同种子，分别校验 115200 7E2、921600 8O1、2 M 8N2、10 M 8N1，覆盖 1 / 7 / 63 / 64 / 65 / 511 / 512 / 513 / 1024 / 2048 B、整包 ZLP 和 DTR 拉低后通信。CDC0 切到 8 M 时 CDC1 保持 10 M。
- **外部交叉**：[串口与 DAP 并发测试](../tests/hil/uart.py)中，两路 `out/tx/rx/in` 各增加 600,000,000 B，RX 峰值分别为 1,584 / 1,595 B。并发完成 39,176,544 次 DPIDR 读取和 11,700 次 `stat` 查询。四路活动灯引脚位图为 `0x0f`，STATUS 灯目检正常。
- **片内环回**：两路 TX 峰值均为 16 槽，触发 NAK；RX 峰值分别为 1,537 / 1,555 B。并发 H7 专项测试完成 11,718 次 `stat` 查询、39,605,077 次 DP 读取和 2,436 次 AP2 芯片 ID 校验。AP2 校验不属于 `--dap` 的只读 DPIDR 测试。

</details>

<details>
<summary>首次打开、关闭和停读时的数据去向</summary>

- 环回测试固件在两个数据口首次打开前各注入 1,024 B；两路均为 `rx=drop=1024`、`in=0`，首次打开无旧字节。请求 11 Mbaud 时，两路均保持原实配 10 Mbaud，`cfg_err` 增加，切回 115200 后通信正常。
- 环回时以 115200 预排 4 KiB，关闭端口后由 UART 继续发出；外部交叉时先关闭接收口再从另一路发。两种模式下各路均丢弃 4,096 B，重开无回放。
- 停读时观察到暂停、超时撤回和丢弃。丢弃量随主机缓冲和调度变化；恢复读取后，两路均可在同一会话中继续传输并通过逐字节校验。

</details>

### 并发时复位与升级

双路 UART 传输、G0–G7 全高、SWD 活跃时发送 `fw update`，3 次均在 0.52–0.72 秒内进入 Boot，升级后 App 构建 ID 均与镜像匹配。

USB 总线复位前，控制口有未收完的 GPIO 命令，DAP 有两个未读应答。复位后旧命令未执行，GPIO 输出释放，DAP 可重新连接。

<details>
<summary>并发计数与引脚释放</summary>

- 双路 10 Mbaud 环回、双包 DAP 连读和 `stat` 并发 60 秒：每路 60,000,000 B 逐字节匹配，无丢弃、溢出或错误；3,986,276 次 DP 读取、245 次 AP2 ID 匹配。
- 普通和环回模式下，测量固件通过 J6 输出寄存器值。升级交接前 HDMA 0–3 均启用；交接后通道使能、15 个目标脚的 OE、UART 复用和目标脚上下拉均为 0。寄存器读数不反映引脚切换瞬态。

</details>

<a id="windows"></a>

### Windows 11 免装第三方驱动

Windows 11 26100.1742 离线测试（VirtualBox xHCI 透传）：三路 COM 自动绑定 `usbser.inf`，探针自动绑定 `winusb.inf`。复合父节点和四个子节点的问题码均为 0。App 与 Boot 的 PID 不同，透传按同一设备 UID 匹配。

| 接口 | 实测结果 |
| --- | --- |
| App `MI_00`、`MI_02` | 外部交叉，以 115200、1 Mbaud 校验 1–4096 B 多种包长，每向每档 8,904 B，逐字节一致 |
| App `MI_04` | `info`、`stat`、`gpio get` 应答正常，`fw update` 触发 Boot 枚举 |
| App `MI_06` | 通过 WinUSB 读取 DAP 信息，升级前后各校验 H7 DPIDR `0x6BA02477` 128 次 |
| Boot `MI_00` | 单 COM 自动绑定 `usbser.inf`，通过 YMODEM-1K 接收 47,176 B 镜像，重连后 Release 构建 ID 匹配 |
