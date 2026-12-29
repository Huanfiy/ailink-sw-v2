# ailink V2

**用一根 USB-C 线，同时收两路串口日志、用脚本控制 GPIO、用 GDB 调试目标板。**

ailink 是面向嵌入式工程师的开源自动化调试工具。本仓提供 V2 固件和 Linux 主机工具。控制命令走独立的 `aicli` 口，不会混入目标板的串口数据。

![开发机通过 USB-C 连接 ailink V2：脚本经 if04 控制 8 路 GPIO，if00 和 if02 各提供一路 10 Mbaud 串口，GDB 经 if06 调试 SWD 目标](docs/images/ailink.svg)

[硬件与引脚](https://github.com/Huanfiy/ailink-hw-v2#引脚与接线速查) · [构建与首刷](CONTRIBUTING.md) · [固件架构](docs/architecture.md) · [实板数据](docs/validation.md) · [CI](https://github.com/Huanfiy/ailink-sw-v2/actions/workflows/ci.yml)

## 先读一次板上状态

已有固件的 V2 只需接上 USB-C，不必连接目标板。在 Linux 上准备 Python 3.10+（含 `venv`）和串口读写权限，在仓库根目录执行：

```bash
./run.sh cli info        # 板型、序列号、固件构建 ID
./run.sh cli stat        # USB 速率、运行时间、两路串口计数
./run.sh cli gpio get    # 读取 G0–G7，不改变方向
```

首次运行自动准备 `.venv`。多块板同时在线时加 `--uid <序列号>`。`cli` 成功时只向标准输出写一行 `OK …`；失败时向标准错误写原因，退出码非零。

例如，`OK dir=0x01 level=0x05` 表示只有 G0 配成输出，G0 和 G2 读到高电平。**关闭程序不会释放输出**。确认 G0 未接其他输出后，才可驱动它：

```bash
./run.sh cli gpio out G0 1    # 输出高电平
./run.sh cli gpio in G0       # 恢复输入
```

也可直接用串口终端发 `help`。Linux 下按 `/dev/serial/by-id/` 中的 UID 和末尾 **`-if04`** 选控制口；产品名中的 `CLI-if04` 会出现在三个串口名里，不能据此选口。

## 连接目标板

目标信号为 **3.3 V**。共地；自供电目标不接 J2.2、J2.6 两个电源脚。

- **双路 UART**：`if00` 对应 TX1/RX1，`if02` 对应 TX2/RX2。TX 接对端 RX。USB HS 下两路已同时跑通 10 Mbaud 全双工；`usb=FS` 时不保证满速。
- **SWD**：接 J2.8 SWCLK、J2.10 SWDIO 和 GND，勿并接另一只探针。GDB 可通过 OpenOCD 使用 `if06` 的 CMSIS-DAP v2 接口。`./run.sh test dap` 仅读目标 DPIDR，不停核。见 [USB 权限与接线](CONTRIBUTING.md#swd)。

## 构建与升级

```bash
./run.sh test                            # 离线回归，只需主机 C 编译器和 Python
./run.sh build                           # 生成 build/release/ 下的 Boot 和 App
./run.sh update build/release/app.bin    # 只更新 App；已有 app.bin 可直接从这步开始
```

[首次构建](CONTRIBUTING.md#build)会下载交叉工具链。USB 升级要求板上已有 Boot、主机已安装 `lrzsz`。空板或 Boot 损坏请走 [J6 首刷](CONTRIBUTING.md#j6)。

升级前关闭控制口终端。看到 `verified App` 才表示同一块板已运行指定版本。**断刷后重跑同一条 `update`**；单槽不保留旧版。

## 开源与发布

[Apache-2.0](LICENSE) · [Arm 参考代码](applications/dap/reference/README.md)保留原许可 · [硬件](https://github.com/Huanfiy/ailink-hw-v2)采用 CERN-OHL-P-2.0。分发固件时需附带适用的第三方许可和版权声明，包括 [HPM SDK 的 BSD-3-Clause](https://github.com/hpmicro/rtt-pkg-hpm-sdk/blob/v1.10.0/LICENSE)。

当前公开源码，**不发布样板固件包**。App `1209:A152`、Boot `1209:A153` 尚未获 [pid.codes](https://pid.codes/howto/) 分配，仅供本地样板使用。
