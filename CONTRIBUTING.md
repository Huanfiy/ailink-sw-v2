# 开发与贡献

在 Linux x86-64 上使用 `./run.sh`。`-h` 可放在各级命令后，不装依赖、不接触设备。命令可用唯一前缀，如 `./run.sh t o`；`./run.sh test u` 有歧义，只列候选。选项须完整拼写。

<a id="build"></a>

## 从源码构建

```bash
# Debian / Ubuntu
sudo apt install python3-venv build-essential git curl unzip
./run.sh test           # 本机 C + Python；不需要交叉工具链、SDK 或硬件
./run.sh build          # Release，-Os
./run.sh build debug    # -Og，保留帧指针，启用 J6 故障注入
```

- Python 3.10+。首次执行按 [requirements.txt](requirements.txt) 建立项目虚拟环境。`test` 等价于 `test offline`，覆盖主机入口、镜像、YMODEM、aicli 和 DAP 边界。
- 首次构建将 [GCC 10.2.0](https://github.com/RT-Thread/toolchains-ci/releases/tag/v1.4)（压缩包约 460 MB）、RT-Thread v5.2.2 所需目录和 HPM SDK 拉到 `packages/`，校验依据在 [prepare.py](tools/build/prepare.py)。不需要硬件仓、V1 源码或系统 SCons。
- 复用本机依赖时，设 `RTT_ROOT` 为对应 RT-Thread 源码根目录，`CROSS_COMPILE` 为编译器前缀（如 `riscv64-unknown-elf-`，要求 GCC 10.2.0、`rv32imafc/ilp32f`、newlib-nano、nosys）。这两个变量可独立设置。切换工具链可能改变构建 ID；解码时使用对应的 `addr2line`。
- `build/<模式>/` 包含 `boot.bin`、带镜像头的 `app.bin`、ELF、MAP 和 `images.json`。清单含载入地址、入口、长度、构建 ID、SHA-256。`build -v` 显示编译命令。默认 `SOURCE_DATE_EPOCH=0`，版本看 `cli info`，不看 RT-Thread 横幅日期。

## 按改动选择实板测试

`./run.sh test -h` 列出全部用例。实板测试不会替你选第一块板；多板用 `--uid` 指定 **V2**。以下操作需要串口读写权限，硬件前提不同，不要批量执行。

<a id="swd"></a>

| 命令 | 接线与影响 |
| --- | --- |
| `test usb` | 仅需 V2。检查接口、协商包长、BOS 和 WinUSB 描述符 |
| `test dap` | [自供电单目标 SWD 接线](README.md#连接目标板)。只读 DPIDR；`--seconds N` 请求 8 MHz 持续读取，不访问 AP |
| `test gpio` | **先断开负载**。逐脚驱动再释放；加 `--paired` 前将 G0–G3 分别接 G4–G7 |
| `test uart --cross` | 普通 App、USB HS。J2.7 TX1 → J2.3 RX2、J2.1 TX2 → J2.9 RX1；默认满载 60 秒 |
| `test upgrade <app.bin> --uid <V2序列号>` | **仅限专用样板，会故意断刷和擦写 App**。从 App 启动，结束时安装指定镜像；恢复用 `update` |

`test usb`、`test dap` 和 `test uart --dap` 还需 libusb 和原始 USB 节点读写权限。`dialout` 不覆盖 DAP；可使用发行版的 [OpenOCD udev 规则](https://github.com/openocd-org/openocd/blob/master/contrib/60-openocd.rules)，重载规则并重新插拔设备。手动升级的端口切换和 YMODEM 时序见[升级协议](docs/architecture.md#一条命令完成升级)。

没有交叉跳线时可测 UART **片内环回**。`loop=3` 不走外部 TX/RX，不能替代接线验收。测试完成或中断后均应刷回普通 App（`loop=0`）：

```bash
./run.sh build loop && ./run.sh update build/loop/app.bin
./run.sh test uart       # 另接 SWD 目标后可加 --seconds 600 --dap
./run.sh build && ./run.sh update build/release/app.bin
```

<a id="j6"></a>

## J6 首刷与故障取证

先按[五线接法](docs/validation.md#1-一次接线三条独立路径)连接 V1 与 V2，分别供电。需 `libusb`、`fuser`、V1 USB 和串口权限。这里的 `--uid` 选 **V1**。首次进 ISP 时自动下载先楫工具。先退出 `log`，不要并行占用台架。

```bash
./run.sh test rom    # 复位，临时配置 ILM 并回读 NOR，不擦写 Flash
./run.sh dev --boot  # 空板、恢复或确认更换 Boot 时才用；允许写入两个分区
./run.sh dev         # 日常：构建 Debug，只写 App，回读校验并等 READY
./run.sh log         # 只监听 UART0，Ctrl+C 结束
./run.sh test fault  # 要求板上匹配当前 Debug：10 次复位、5 类故障，不烧写
```

`dev` 发现 Boot 不匹配会停止，先检查工具链、源码和已装版本，不能把 `--boot` 当作自动重试。故障现场不写 Flash，须事先监听。保留 `build/runs/` 原始记录和 `build/symbols/<ID>/` 符号；`./run.sh log <文件.uart>` 可离线解码。

## 提交改动

一笔改动解决一个问题。PR 写明动机、复现方式、运行过的命令和未验证范围。[CI](.github/workflows/ci.yml) 只做离线回归和三种固件构建，不能替代[实板测量](docs/validation.md)。提交 [Issue](https://github.com/Huanfiy/ailink-sw-v2/issues/new/choose) 前请隐去 UID 和目标数据；不要上传原始转储或固件。安全问题请[私密报告](.github/SECURITY.md)。
