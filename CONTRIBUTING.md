# 开发与贡献

<a id="cli"></a>

## 仓内脚本入口

[run.sh](run.sh) 是本仓面向 V2 的开发、测试、升级与串口调用入口（不对外分发为独立脚本；日常使用和自动化直接打开原生 `aicli` 控制口即可）。在仓库根目录具备串口读写权限时，`cli` 自动选择本仓 V2 的控制口，发送一条 [aicli 命令](docs/architecture.md#aicli-与-gpio)：

```bash
./run.sh cli info
./run.sh cli stat 0
./run.sh cli gpio get
```

多块 V2 在线时加 `--uid <序列号>`。成功时标准输出只有一行 `OK` 或 `OK …`；失败时原因写入标准错误，退出码非零。各级命令后加 `-h` 查看帮助。

<a id="build"></a>

## 从源码构建

固件开发使用 Linux x86-64 和 Python 3.10+。从仓库根目录执行：

```bash
# Debian / Ubuntu
sudo apt install python3-venv build-essential git curl unzip openssl
./run.sh test     # 离线回归，使用本机 C 编译器、Python 和 OpenSSL 3
./run.sh build    # 生成 build/release/ 下的 boot.bin 和 app.bin
```

`./run.sh build` 默认增量构建。无需重编时显示 `Up to date`，仍列出两个镜像的路径、构建 ID 和内存占用。`./run.sh clean` 清理 Release、Debug、Loop 产物、编译数据库和 SCons 缓存，保留 `build/runs/`、`build/symbols/`、`packages/` 和 `.venv/`。

开发命令按需将 [Python 依赖](requirements.txt) 装到 `.venv`。首次构建自动将所需的 GCC、RT-Thread v5.2.2 和 HPM SDK 下载到 `packages/`，后续直接复用。

<details>
<summary>构建模式、容量报告与项目工具链</summary>

- `./run.sh build` 默认构建 Release（`-Os`）。`./run.sh build debug` 使用 `-Og`，保留帧指针并启用 J6 故障注入。加 `-v` 查看编译命令。
- Flash 按[分区](board/layout.py)起点到镜像末尾计算，Boot 包含 BIN 前的 1 KiB 保留区。ILM、DLM 分别统计链接时占用（含对齐和预留栈），不是运行时峰值。
- `build/<模式>/` 中还有 ELF、MAP 和 `images.json`。清单列出载入地址、入口、长度、构建 ID 和 SHA-256。用 `./run.sh cli info` 查看板上 App 的构建 ID。
- 固件使用 [先楫 GCC 13.2.0（2023.10.18）](https://github.com/hpmicro/riscv-gnu-toolchain/releases/tag/2023.10.18) 的 Linux x86-64 包（约 130 MiB），目标 `rv32imafc_zicsr_zifencei/ilp32f`，链接 Newlib-nano 和 nosys，不启用 B 扩展。
- 编译和故障解码只用 `packages/` 中同一套工具链。[依赖脚本](tools/build/prepare.py)下载时校验整包 SHA-256，构建时核对 GCC 驱动和目标 `libc_nano.a`。缓存校验失败时移走对应工具链目录再重试。
- 复用本机 RT-Thread 时，将 `RTT_ROOT` 指向完整的 v5.2.2 源码根目录。若本地 `packages/rt-thread-v5.2.2` 缓存缺少构建工具或组件，移走该目录后重试。

</details>

<a id="menuconfig"></a>

### 配置 App 内核

默认构建无需配置。要试用其他 RT-Thread 内核选项，在交互终端运行 `./run.sh menuconfig`。例如，按 `/` 搜索 `RT_USING_MEMPOOL`，回车定位，按 `Y` 启用静态内存池，`Q` 退出并确认保存，再执行 `./run.sh build`。

- [Kconfig](Kconfig) 默认加载 [board/defconfig](board/defconfig)。保存的 `build/.config` 供 Release、Debug 和 Loop 共用，`clean` 会保留它。删除该文件即可恢复默认值。
- 构建时自动生成 `build/<模式>/app/rtconfig.h`，不用手改。修改项目默认值时，先移开本地配置，再验证三种模式。
- 菜单来自 RT-Thread，不代表板上已实现所有驱动。串口桥要求 1000 Hz 节拍；堆、DFS、MSH 等未接入的配置会在构建前被拒绝。Boot 不读取 App 配置。

<a id="clang"></a>

### 固件开发与 Clang 工具

新增模块先看[编码约定](code-rules.md)。每次构建时，[SCons](SConstruct) 都会为所选模式生成 `build/compile_commands.json`。共享源码保留两条编译命令：[clangd](.clangd) 默认按 App 解析，`clang-tidy` 检查两种上下文。Boot 专属源码始终按裸机解析。

Clang 工具可选（LLVM 20 验证）。在仓库根目录执行 `./run.sh build` 后即可使用，例如：

```bash
clangd --check=applications/main.c
clang-tidy -p build common/image.c
```

按 [.clang-format](.clang-format) 只格式化改动区域；[静态检查](.clang-tidy) 面向自有固件，不批量修改第三方代码。

## 验证发行包

从可信的源码副本取 [release-public.pem](release-public.pem)。在发行包目录中，先用 OpenSSL 3 对 `manifest.json` 的原始字节验签，再按清单逐项核对镜像的 SHA-256：

```bash
openssl pkeyutl -verify -pubin -inkey /path/to/release-public.pem \
  -rawin -in manifest.json -sigfile manifest.sig && sha256sum app.bin boot.bin
```

签名验证的是下载的发行包，不是设备自报的构建 ID 或硬件来源。

## 签发发行包

使用 OpenSSL 3 和仓库外的 Ed25519 私钥。由发布者在可信机器上生成并离线备份，**不要提交或上传私钥**。以下命令只在本地构建、签名，不推送或发布：

```bash
export AILINK_SIGNING_KEY="$HOME/.config/ailink/release.pem"
./run.sh release v1.0.0
```

`build/dist/ailink-v1.0.0/` 包含 `boot.bin`、`app.bin`、`LICENSE`、`NOTICE` 和 [签名清单](tools/build/release.py)。`manifest.sig` 是对 `manifest.json` 原始字节的 Ed25519 分离签名；清单绑定版本、板型、各分区起点和长度（字节）、两镜像的构建 ID 与 SHA-256。发布时保持文件原样。

<a id="update"></a>

## 通过 USB 更新 App

**USB 只写 [App 分区](docs/architecture.md#布局与职责)，不改 Boot、Factory 或 FS。** 空板、Boot 损坏或更换 Boot 走 [J6](#j6)。[网页工作台](https://ailink.huanfly.com/tool.html)只下载并安装签名验证通过的 App；仓内工具允许自行构建的镜像。板上已有可用的 Boot 时，接上 USB-C，关闭控制口终端，在仓库根目录执行：

```bash
sudo apt install python3-venv lrzsz    # Debian / Ubuntu
./run.sh update build/release/app.bin
```

看到 `verified App` 表示重连后 UID 和设备报告的构建 ID 匹配，不代表已验证发行签名或实物来源。多块板在线时，给 `update` 和下方测试加 `--uid <V2序列号>`。

[App 为单槽，不能回滚](docs/architecture.md#一条命令完成升级)。断刷后重跑同一条 `update`。

## 按改动选择实板测试

下表命令接在 `./run.sh` 后，直接测试板上正在运行的固件。用 `./run.sh test -h` 查看全部用例。

| 命令 | 接线与影响 |
| --- | --- |
| `test usb` | 仅接 V2，检查接口、协商包长、BOS 和 WinUSB 描述符 |
| `test dap` | 按 [SWD 接法](README.md#连接目标板)连接一块自供电目标板，只读 DPIDR。加 `--seconds N` 请求 8 MHz，持续读取 N 秒 |
| `test gpio` | **先断开负载**，确认 G0–G7 均为输入。逐脚驱动再释放；加 `--paired` 时将 G0–G3（J4.1–4）分别接 G4–G7（J3.1–4） |
| `test uart --cross` | 普通 App、USB HS。J2.7 TX1 → J2.3 RX2、J2.1 TX2 → J2.9 RX1；默认满载 60 秒 |
| `test upgrade <app.bin> --uid <V2序列号>` | **仅限专用样板，会故意断刷和擦写 App**。从 App 启动，结束时安装指定镜像；中断后用 `update` 恢复 |

<a id="swd"></a>

`test usb`、`test dap` 和 `test uart --dap` 除串口权限外，还需 libusb 和原始 USB 节点读写权限。可使用发行版的 [OpenOCD udev 规则](https://github.com/openocd-org/openocd/blob/master/contrib/60-openocd.rules)，重载规则并重新插拔设备。

### UART 片内环回

没有交叉跳线时，可在 USB HS 下用环回 App（`loop=3`）验证固件收发通路。外部 TX/RX 接线用上表的 `--cross` 验证。

```bash
./run.sh build loop && ./run.sh update build/loop/app.bin
./run.sh test uart    # 另接 SWD 目标后可加 --seconds 600 --dap
```

测试结束或中断后，刷回普通 App（`loop=0`）：

```bash
./run.sh build && ./run.sh update build/release/app.bin
```

<a id="j6"></a>

## J6 首刷与故障取证

下列命令使用 **V1 台架**，`--uid` 选 V1。两板分别经 USB 供电，V2 上电后再驱动信号。需 `libusb`、`fuser`、V1 USB 和串口权限。首次进 ISP 时自动下载先楫工具。普通 USB-TTL 的手动接法见 [J6 首刷实测](docs/validation.md#boot)。

| V1（3.3 V 逻辑） | V2 背面 J6 |
| --- | --- |
| 串口 A TX / PC6、RX / PC7（`if00`） | 4 · UART0_RX、3 · UART0_TX |
| PB0、PB1 | 6 · BOOT0、5 · RESETN（只拉低或释放） |
| GND | 2 · GND；1 脚方盘为 3V3 参考，留空 |

| 场景 | 命令 | 操作与结果 |
| --- | --- | --- |
| 检查台架与 Flash | `./run.sh test rom` | 复位进入 ROM ISP，检查 NOR 并回读数据，不擦写 Flash |
| 空板首刷、恢复或更换 Boot | `./run.sh flash --with-boot` | 构建并烧录 Release **Boot 和 App**。Debug 组合用 `./run.sh flash debug --with-boot` |
| 仅经 J6 更新 App | `./run.sh flash` 或 `./run.sh flash debug` | 默认 Release。板上 Boot 与所选构建不匹配时，写入前停止；匹配时只更新 App，回读校验并等 `READY` |
| 捕获日志和异常 | `./run.sh log` | 在复现前启动，监听 UART0；按 Ctrl+C 释放台架后再执行其他 J6 命令 |
| 故障恢复测试 | `./run.sh test fault` | 需匹配当前 Debug 的 Boot 和 App。执行 10 次硬复位并注入 5 类故障，不烧写 |

录制文件保存在 `build/runs/`。用 `./run.sh log <文件.uart>` 离线解码，符号取自 `build/symbols/<ID>/`。见[崩溃取证实测](docs/validation.md#fault)。

## 提交改动

每个 PR 聚焦一个问题，说明复现步骤和验证结果。[CI](.github/workflows/ci.yml) 运行离线测试、构建三种固件并[验证内核开关与 Boot 隔离](tests/build.py)。实板测试请注明接线、镜像和 USB 速率。

提交 [Issue](https://github.com/Huanfiy/ailink-sw-v2/issues/new/choose) 前请隐去 UID 和目标数据，不要上传原始转储或固件。安全问题请[私密报告](.github/SECURITY.md)。
