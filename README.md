# PLAT Optics

PLAT Optics 是面向光电测试现场的 Python 3.8 桌面软件。当前版本已从旧 Flask/Vue BS 架构重建为 PySide2 原生 C/S 桌面应用，主功能不再依赖浏览器、HTTP API 或 Socket.IO；大部分设备走 TCP 透明串口服务器，导轨电机走本机 COM 串口。

## 架构

应用入口是 `python main.py`。主要分层如下：

- `plat_optics/app/`：启动、依赖组装、日志、全局异常处理。
- `plat_optics/ui/`：PySide2 原生界面，布局忠于旧 HTML 的顶部标题栏、水平菜单、白色面板、表格、状态标签和日志区。
- `plat_optics/domain/`：dataclass 模型、枚举、异常。
- `plat_optics/services/`：JSON 配置、命令编码/校验、光轴一致性分析。
- `plat_optics/hardware/`：ZLAN5143 TCP 透明传输串口服务器客户端、本机 COM 串口客户端、相机 SDK 防御式适配。
- `plat_optics/storage/`：SQLite 初始化、记录仓储、Excel/PDF 导出。
- `config/`：`app.json`、`devices.json`、`camera.json`、`motion_positions.json`、`rail_motor.json`。

## 运行环境

- Python：`>=3.8,<3.9`
- GUI：`PySide2==5.15.2.1`
- 目标环境：Windows 7 现场电脑

PySide6/Qt6 对 Windows 7 存在更高兼容风险，因此本轮改为 PySide2/Qt5。若现场安装 PySide2 失败，优先确认 Python 是否为 64 位 3.8、pip 是否可访问匹配 wheel、系统 VC++ 运行库是否齐全。

## 安装

```powershell
python -m venv .venv
.venv\Scripts\activate
python -m pip install -U pip
python -m pip install -e ".[dev]"
```

本仓库只使用 `pyproject.toml` 管理依赖，不提供也不生成 `requirements.txt`。

## 启动

```powershell
python main.py
```

启动后输入用户名进入主界面。用户名作为测试记录中的操作员字段保存。

## 配置

`config/app.json`：

- `app_name`：软件名称。
- `data_dir`：数据目录。
- `database_path`：SQLite 数据库路径，默认 `data/records.db`。
- `image_dir`：图像保存目录。
- `log_level`：日志等级。
- `serial_log_limit`：串口日志最大保留条数，默认 1000。

`config/devices.json`：

- 每个设备通过 `transport` 区分通信方式，默认 `tcp`。
- TCP 设备使用 `host` 和 `port`，端口必须是 1 到 65535 的整数。
- 本机串口设备使用 `port_name`、`baudrate`、`bytesize`、`parity`、`stopbits` 和 `slave_id`；导轨电机默认 `COM3 / 38400 / 8N2 / slave_id=1`。
- `connect_timeout_ms`、`response_timeout_ms`、`idle_timeout_ms` 必须为正整数。
- 现场 IP、COM 口和串口参数只写在 JSON 配置中，不写死在 Python 代码里。

`config/rail_motor.json`：

- `continuous`：导轨连续运行默认速度、加速、减速和左右方向符号。
- `jog`：微调默认步距、步距预设、微调速度、加速和减速。
- `home`：回零模式、回零高速/低速、回零加速和减速。

`config/camera.json`：

- 虚拟图像模式默认启用。
- MVS/SDI 只做防御式适配，SDK 不存在时应用仍可启动。
- MVS 相机配置支持曝光、帧率、增益、宽高、Offset、Gamma、黑电平、水平/垂直翻转、触发模式、自动曝光/自动增益，并可在光轴页面保存/加载 MVS feature 文件。
- SDI 配置支持亮度、对比度、饱和度、色调，并在连接通道后应用到 vendor DLL。

## 串口通信

已阅读用户提供的本地 `ZLAN5143.pdf`。本应用按 ZLAN5143 的 TCP Server 纯透明传输模式实现：软件作为 TCP Client 连接每个设备的 `host + port`，发送的 bytes 由串口服务器转发给串口设备，响应 bytes 从同一 TCP socket 返回。

本轮不实现 RealCOM、UDP 搜索、Modbus 网关、注册包、心跳包或在软件内配置 ZLAN 参数。ZLAN5143 的串口参数和工作模式需要先用厂商工具配置为 TCP Server + NONE/透明传输。

导轨电机不经过 ZLAN5143，使用 RS485 串口线经转接头转为 RS232 接入电脑 COM 口。导轨命令按驱动器 Modbus RTU 协议生成，默认站号 1，正常写单寄存器响应必须与请求帧一致。

调试方式：

```powershell
python scripts/mock_serial_server.py --host 127.0.0.1 --port 4001 --mode echo
python scripts/smoke_test_serial_server.py --device light_source --hex "5a ad 01 00 ae"
```

本地无真实 ZLAN5143 时，可启动多端口虚拟串口服务器验证连接、断开、收发和命令返回值：

```powershell
python scripts/virtual_serial_server.py --bind-host 127.0.0.1
```

脚本会读取 `config/devices.json` 中的 TCP 设备端口并跳过本机串口设备。在界面或 `devices.json` 中将 TCP 设备 host 临时设为 `127.0.0.1` 后，即可用“连接所有”和“发送指令”验证通讯链路。已内置光源 echo、黑体温度格式、延时模块 ACK、三轴电机无返回等模拟行为；未知指令默认 echo，可通过 `--unknown-mode fixed|none` 改成固定返回或无返回。

软件内也集成了同一套虚拟串口服务器能力，入口在“串口设置”页的“虚拟串口服务器”面板。可直接启动/停止、查看收到的请求和实际回复，并为指定设备 + 请求 HEX 配置固定回复；响应 HEX 留空表示该请求不返回。

## 命令系统

命令集中定义在 `CommandService` 的 `COMMAND_REGISTRY` 中。简单 ASCII/HEX 命令直接声明模板，动态命令用 Python encoder 实现，返回值用 validator 校验。

已迁移的 v1 命令包括：

- 光源：指示激光功率、可见光功率、黑体温度。
- 三轴电机：归零、位置、移动、旋转、1064nm 对中。
- 延时模块：打开、关闭、延时增加 4ns、设置延时时间。
- 导轨电机：新增独立“导轨控制”页，支持连续运行、相对位置微调、回零、急停和清报警。

动态延时命令仍按旧算法编码：`delay_time_us` 取 1 到 200，换算为 20ns 步进并计算校验字节。三轴电机本轮作为普通 TCP 串口服务器设备接入，不专项解决“每次只能执行一个指令”的协议队列问题。

## 功能

- 串口设备查看、连接、断开、测试连接。
- 导轨控制：连续左/右移动、停止、相对位置微调、回零、急停、清报警。
- 设备命令动态参数表单、后台发送、请求/响应 HEX 展示。
- 原始 ASCII/HEX 调试发送，仍走 `CommandService` 与 SQLite 日志。
- 串口通信日志保存到 SQLite，自动限制最多 1000 条。
- 虚拟图像光轴一致性测试：打开基准图像和测试图像、阈值分割、可选中值滤波、鼠标 ROI、质心计算、`test - base` 像素差和角度差计算。
- 测试记录查询、日期筛选、分页、删除接口、Excel/PDF 导出，单条光轴 PDF 为中文图文报告。
- MVS 工业相机适配器支持 SDK 懒加载、设备枚举、按索引/IP 打开、取帧、关闭、高级参数设置/读取、软触发和 feature 文件保存/加载。
- SDI 采集适配器已迁入旧版 vendor DLL 与 ctypes/video_capture 接口，支持 DLL 检测、初始化、打开通道、启动预览、读取最新帧和视频参数设置。
- 光轴页面提供本地图像、MVS 采集、SDI 采集三种图像来源，采集/打开后的图像统一进入质心和角度计算流程。

## 数据存储

- SQLite：`data/records.db`
- 图像目录：`data/images/`
- 串口日志表：`serial_logs`
- 光轴记录表：`optical_axis_tests`

旧数据库可以通过一次性脚本做保守迁移：

```powershell
python scripts/migrate_legacy_records.py --legacy-db data/test_records.db --target-db data/records.db
```

脚本只迁移能够明确映射到新表的列，未知旧字段不会写入新库。

## 测试

```powershell
python -m pytest tests/ -v
```

## 打包

桌面发布包使用 PyInstaller one-folder 模式。打包前请使用 64 位 Python 3.8，并确保当前虚拟环境可安装 `.[dev,packaging]` 依赖。

```powershell
.\scripts\build_windows.ps1
```

如果 pip 报 `ProxyError`，可绕过本机代理自动探测重试：

```powershell
.\scripts\build_windows.ps1 -NoProxy
```

如果 VPN/代理监听在本机 7897 端口，也可以显式指定：

```powershell
.\scripts\build_windows.ps1 -Proxy http://127.0.0.1:7897
```

生成结果位于 `dist/PLAT_Optics/PLAT_Optics.exe`。首次运行 exe 时，程序会把随包默认配置复制到 exe 同级 `config/` 目录；后续现场 IP、端口、相机参数等只修改这个外部 `config/*.json`，不会改写包内默认配置。`data/` 默认也位于 exe 同级，用于保存数据库、日志和图片。

若安装目录不可写，可以在启动前设置运行根目录：

```powershell
$env:PLAT_OPTICS_HOME = "D:\PLAT_Optics_Runtime"
.\dist\PLAT_Optics\PLAT_Optics.exe
```

当前现场设备地址不要直接写死在代码里；打包前请确认 `config/devices.json` 中的 host/port 已从本机调试值切换为现场 ZLAN5143 地址。

测试覆盖：

- TCP 连接、发送、接收、超时、连接失败异常封装。
- ASCII、HEX、动态命令编码。
- echo、exact hex、无返回、失败结果封装。
- JSON 配置加载和非法 host/port/timeout/缺字段。
- 空图像、简单亮点质心、无有效区域、像素偏移和角度偏移。

## 旧版本迁移说明

这是破坏性重构，不是兼容升级：

- 旧 Flask/Vue BS 架构已移除。
- 旧 Socket.IO 推流已移除。
- 旧 REST API 已移除。
- 旧本地 COM/pyserial 模式已移除。
- 旧配置文件格式不再兼容。
- `requirements.txt` 已移除。
- Git 历史仍保留，未改写远程历史。

## 常见问题

- PySide2 安装失败：确认 Python 为 3.8，使用 `python -m pip install -e ".[dev]"`，不要使用 Python 3.9+。
- Windows 7 兼容问题：优先使用 PySide2/Qt5；确认 VC++ 运行库和显卡驱动。
- 软件启动失败：检查 `config/*.json` 是否为合法 JSON，查看 `data/plat_optics.log`。
- `devices.json` 配置错误：host 不可为空，port 和 timeout 必须为正整数。
- 串口服务器连接失败：确认 ZLAN5143 IP、端口、TCP Server 模式、防火墙和网线。
- 有连接但无返回：确认串口服务器已配置为透明传输，串口波特率等参数已在 ZLAN 工具中配置正确。
- 返回值校验失败：检查设备协议响应是否与命令 registry 中 validator 一致。
- 相机 SDK 不存在：MVS/SDI 会显示不可用，虚拟图像模式仍可使用。
- 导出失败：确认目标文件未被 Excel/PDF 阅读器占用，目录可写。
