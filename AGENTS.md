# ailink V2 · agent map

HPM5301IEG1 (RV32) 自动化调试工具。独立裸机 Boot + RT-Thread App + Linux 主机工具。所有操作从 `./run.sh` 进入，参数查各级 `-h`。

| 任务 | 先看 | 联动检查 |
| --- | --- | --- |
| 主机命令、依赖、CI | [参数与分派](run.sh)、[构建依赖](tools/build/prepare.py) | `help` 和 `cli` 保持免 Python；[CLI 测试](tests/offline/test_cli.py)、[CI](.github/workflows/ci.yml) |
| 固件开发、构建 | [编码约定](code-rules.md)、[SConstruct](SConstruct) | [Boot](bootloader/SConscript)、[App](applications/SConscript)、[Clang 工具](CONTRIBUTING.md#clang) |
| App 内核配置 | [menuconfig](CONTRIBUTING.md#menuconfig)、[Kconfig](Kconfig)、[默认值](board/defconfig) | [头文件生成](tools/build/config.py)、[工具链适配](rtconfig.py)、[双域检查](tests/build.py) |
| 分区、镜像、升级 | [布局](board/layout.py)、[封装](tools/build/images.py)、[双端校验](common/image.c) | [Boot](bootloader/)、[Flash](board/flash.c)、[USB 更新](tools/host/update.py) |
| 枚举与端口选择 | [描述符](common/descriptors.c)、[端点](applications/usb_app.c) | [串口 CLI](run.sh)、[升级与实板测试](tools/host/device.py)、[描述符测试](tests/hil/descriptors.py) |
| 单台产测凭证 | [协议](docs/architecture.md#unit)、[读取](applications/unit_cert.c) | [跨端向量](tests/unit-v1.json)；仅工位经 J6 签发，App 不写 Factory |
| 控制、GPIO、统计 | [aicli](applications/aicli.c)、[控制口](common/control.c) | [引脚](board/user_io.c)、[诊断](applications/diag/) |
| UART / SWD | [串口泵](applications/usb_bridge/)、[探针](applications/dap/) | [DMA](board/bridge_uart.c)、[SWD 移植](board/dap/) |
| J6、首刷、崩溃 | [开发指南](CONTRIBUTING.md#j6)、[ROM](tools/host/rom.py)、[烧录](tools/host/flash.py) | [异常帧](board/fault.c)、[解码](tools/host/dump.py)、[故障验证](tests/hil/fault.py) |
| 实板验证 | [接线、实测数据与测量边界](docs/validation.md) | [测试前提](CONTRIBUTING.md#按改动选择实板测试)、[实板用例](tests/hil/) |

## 修改约束

- 改跨模块契约先读[架构](docs/architecture.md)。`common/` 不依赖 RTOS；寄存器、引脚与 DMA 留在 `board/`。ISR 只交接数据或事件。`applications/dap/reference/`、`packages/` 和外部 RT-Thread 只读。
- `./run.sh test` 是无硬件基线（[测试](tests/offline/)）。固件改动再跑 `./run.sh build`；涉及 Debug、环回或构建链时覆盖相关模式。
- 实板测试按接线与风险逐项选择。未经明确授权不驱动引脚、不复位、不擦写；`flash` 的 UID 属于 V1，`cli` / `update` 属于 V2。不得自动追加 `--with-boot`，不得把 `test upgrade` 当作升级或让 USB 失败回退到 J6。
- `build/runs/` 与 `build/symbols/` 是配套取证数据，不整目录清理 `build/`。
- 交付汇报、维护者提醒和待确认事项只在对话中给出。文档遵循 [docs-rules.md](docs-rules.md)：新增前过 §3，改代码后按 §5 核查失实文档。
