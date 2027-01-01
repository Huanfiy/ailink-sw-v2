# ailink V2 实板验证

Linux · USB HS（480 Mbit/s）· 先楫 GCC 13.2.0 · Release Boot + Release App。升级测试另用 Debug App，专项测试条件单列。

[首刷](#boot) · [USB 升级](#update) · [双串口并发](#uart) · [SWD](#swd) · [GPIO](#gpio) · [专项实测](#special) · [复测命令](../CONTRIBUTING.md#按改动选择实板测试)

<a id="boot"></a>

## J6 首刷与启动

V2 由 USB-C 供电。用 3.3 V USB-TTL 连接背面 J6：GND 接 2，RX 接 3，TX 接 4，**不接转接器电源**。上电时将 BOOT0（6）接板上 3V3（1，方盘），进入 UART0 ROM ISP 后松开。使用[先楫工具 v0.7.0](https://github.com/hpmicro/hpm_manufacturing_tool/releases/tag/v0.7.0)，串口 115200 8N1。

ROM `V1.2.0` 识别到 1 MiB NOR，页 256 B、扇区 4 KiB。写入前确认下表两段全为 `FF`，写入后共回读 80 KiB，镜像与填充逐字节一致。

| 镜像 | 写入起点 | 镜像大小 | 回读范围（左闭右开） | 构建 ID |
| --- | --- | ---: | --- | --- |
| Boot | `0x80000400` | 29,688 B | `0x80000000`–`0x80008000` | `f27af340b2446cbb` |
| App | `0x80010000` | 47,900 B | `0x80010000`–`0x8001C000` | `31ba8238dddb0f5b` |

ROM 复位后，UART0 依次输出 `BOOT` → `BOOT jump` → `READY`，两个构建 ID 均匹配。上表列的是实际回读范围。[分区边界](architecture.md#布局与职责)另由[离线测试](../tests/offline/test_protocol.py)核对，包括拒绝超出 Boot 和 App 分区的镜像。

<a id="usb"></a>

## USB 枚举与升级

App 枚举 3 路 CDC 和 1 个 CMSIS-DAP v2，共 7 个接口。8 个 bulk 端点最大包长均为 512 B。[描述符检查](../tests/hil/descriptors.py)确认 BOS（33 B）和 MS OS 2.0（178 B）逐字节匹配，描述符仅为 `MI_06` 指定 WinUSB。

控制口 `if04` 的接口名为 `aicli (send help)`。`info` 返回板型 `ailink-v2` 和匹配的构建 ID，`caps` 声明两路 UART、八路 GPIO 和 SWD，`about` 返回项目、作者和官网入口。

### 单台凭证与升级隔离

Release App `968d0ea3c5722183`、Boot `f27af340b2446cbb`。实板 `caps` 声明 `cert=1`，空白区返回 `state=empty`。经 J6 写入后，`if04` 与 `MI_06` 的 `cert read` 均读出相同的 409 字节签名记录，`cert write` 被拒绝。经 USB 重装同版 App 后，再经 J6 回读整个 Factory 8 KiB：记录逐字节一致，尾部和第二扇区仍为原始擦除态。此项不验证非空校准数据的校准效果。

<a id="update"></a>

### App 双向升级

通过 [USB YMODEM-1K](../tools/host/update.py) 将同一块板的 App 从 Release 切换到 Debug（60,612 B，`e14e828777a4d22a`），再刷回 Release。两次都观察到 App `1209:a152` → Boot 单 CDC `1209:a153` → App `1209:a152`，UID 不变，`info` 返回的构建 ID 与目标镜像一致。恢复 Release 后复测 USB 描述符与 SWD 读 ID 均通过。

### 网页升级实测

Linux、Chrome 159、USB HS，在本地工作台通过 WebUSB 连接同一块 V2。先用仓内工具写入 Debug App `be96848aed809528`，再由网页验证 [v1.0.0](https://github.com/Huanfiy/ailink-sw-v2/releases/tag/v1.0.0) 的 Ed25519 清单签名及 App 摘要，手动选择 Boot 串口，通过 WebSerial 传输 48,896 B。工作台重连后 UID 一致，App 构建 ID 为 `b27193f00d31c0d4`；独立控制口复核 `info`、`caps`、`gpio get` 及 USB 描述符通过。此项不涉及 Boot 写入或线上部署验证。

<a id="uart"></a>

## 双串口与 SWD 并发

TX1 → RX2、TX2 → RX1，关闭片内环回。两路同时以 **10 Mbaud、8N1 全双工运行 60 秒**，并发读取 STM32F446 的 DPIDR 和查询 `stat`。见[测试脚本](../tests/hil/uart.py)。

| 通路 | 满载结果 |
| --- | --- |
| UART1 → UART2、UART2 → UART1 | 每向 60 MB 逐字节一致，`out/tx/rx/in` 计数相符，零丢弃、零溢出，无 UART、DMA 或 USB 错误 |
| SWD（请求 8 MHz） | 5,025,339 次 DPIDR 读取全部匹配 |
| 控制口 | 1,171 次状态查询，四路活动灯引脚位图 `0x0f` |

- 双向收发覆盖 115200 7E2、921600 8O1、2 Mbaud 8N2、10 Mbaud 8N1，包长 1–2048 B，含 64 B、512 B 边界和 DTR 拉低场景。
- **关闭端口与停读单独计数**：接收口关闭时每路丢弃 4 KiB，重开不回放。主机停读时每路注入 192 KiB，观察到暂停、撤回与丢弃；恢复读取后无需重开，校验通过。

<a id="swd"></a>

## SWD 访问 STM32F446

目标由 V2 单路供电，连接 SWCLK、SWDIO 和公共地。`DPIDR=0x2BA01477`，`DBGMCU_IDCODE=0x10006421`，Flash 容量寄存器读数为 512 KiB。[单独读 DPIDR](../tests/hil/dap.py)时请求 8 MHz，6 秒内校验 627,440 个字，约 10.46 万字/秒。

OpenOCD 0.12.0 通过 CMSIS-DAP v2 和 `mem_ap` 访问 AP0。每档对 `0x20004000` 起的 64 KiB SRAM 写入并读回 3 组随机数据，速率按总字节数除以各方向传输用时计算。**请求频率不是实测 SWCLK，SRAM 吞吐不是 Flash 烧写速度。**

| 请求频率 | SRAM 写入 | SRAM 读取 |
| ---: | ---: | ---: |
| 4 MHz | 196.8 KiB/s | 185.4 KiB/s |
| 8 MHz | 319.8 KiB/s | 292.7 KiB/s |
| 16 MHz | 421.7 KiB/s | 361.6 KiB/s |

9 轮均逐字节匹配，原始 SRAM 已恢复并回读确认。F446 启动向量为空，内核处于 Lockup。测试未复位目标，也未写入目标 Flash；结果仅代表内存访问，不代表 GDB 单步。

<a id="gpio"></a>

## GPIO 外部回读

[空载测试](../tests/hil/gpio.py)逐脚输出高 → 低 → 高，8 路本脚回读、非法参数拒绝和输出释放均通过。

逐对短接同排相邻孔 `G0↔G1`、`G2↔G3`、`G4↔G5`、`G6↔G7`。每次只驱动一端，另一端采样 `10100110`，释放后换向。4 对双向均匹配，断开后不再跟随。结束时 `dir=0x00`，8 路均为输入。此接法不同于自动测试的 [`--paired`](../CONTRIBUTING.md#按改动选择实板测试)。

<a id="special"></a>

## 专项实测

以下结果仅适用于各项列出的测试条件。TX 和 nRESET 波形使用 SIGLENT SDS814X HD、10× 探头、1 MΩ 输入、DC 耦合、全带宽。

| 项目 | 条件与结果 |
| --- | --- |
| 串口长测 | USB HS，双路 10 Mbaud、8N1。片内环回和外部交叉各 600 秒，每向 600 MB，满载逐字节一致、零丢弃。外部交叉使用 Debug Boot + Release App，并发 SWD 和 `stat`。 |
| TX 波形 | Debug Boot + Release App，空载连发 `0x55`，示波器 1 GSa/s，每路 5,010 个周期。平均位宽 99.78 ns，约 10.022 Mbaud（+0.22%）。 |
| SWCLK 波形 | Release，USB HS，断开目标，在 J2.8 以 1 GSa/s 采样。`SWJ_Sequence` 交替输出，请求 1 / 4 / 8 / 16 MHz，脉冲串内实测约 0.94 / 3.30 / 6.34 / 9.64 MHz。 |
| nRESET | J2.4 接 V1 PA6 弱上拉，开漏拉低再释放，实测 3.285 → 0.019 → 3.275 V，释放上升约 2.9 µs。 |
| STM32H7 调试 | 自供电，USB HS，半周期补偿 1 个 CPU 周期。OpenOCD 0.12.0 请求 16 MHz，128 KiB Flash 备份、烧写、校验及还原通过；Arm GNU GDB 硬件断点命中，单步后 R0 从 0 变为 1，PC 前进 2 字节。 |
| USB 全速 | 固件强制 FS（12 Mbit/s），bulk 最大包长 64 B。控制口、App 上传、DAP 读取及双路 115200 / 921600 串口收发通过。 |
| 并发切换 | 双 UART、GPIO 输出和 SWD 活跃时执行 `fw update`，3 次均在 0.52–0.72 秒内进入 Boot，升级后构建 ID 匹配。 |

<a id="recovery"></a>

### 断刷恢复

[错包测试](../tests/hil/upgrade.py)中，板型、头 CRC 或长度不符的镜像被拒绝；块 CRC 错误请求重传，重复块只补 ACK，载荷 CRC 错误不提交。传输 305,720 B 镜像时块号跨越 `255 → 0`，J6 回读 App 逐字节一致。

传完 3 KiB 后取消，在等待重传时断电；重新上电后同一 UID 枚举 Boot 单 CDC，仅用 USB-C 重传即可恢复 App。**未覆盖 NOR 擦写或提交头页瞬间断电。**

<a id="fault"></a>

### 无 JTAG 的崩溃取证

[调试台架](../CONTRIBUTING.md#j6)使用匹配的 Debug Boot 和 App。10 次硬复位均核对到预期构建 ID；[5 类故障注入](../tests/hil/fault.py)均触发看门狗复位，2.14–2.16 秒后重新输出 `READY`。非法指令可用[配套 ELF](../tools/host/dump.py)定位到源码；非法栈指针只保留寄存器，关中断卡死无转储。

<a id="windows"></a>

### Windows 11

Windows 11 26100.1742，VirtualBox xHCI 透传，Debug Boot + Release App。系统自动绑定 3 路 COM 和 `MI_06` WinUSB。两路串口在 115200 和 1 Mbaud 下交叉校验通过；Boot 单 COM 完成 YMODEM-1K 升级，升级前后各读取 STM32H7 DPIDR 128 次，结果一致。
