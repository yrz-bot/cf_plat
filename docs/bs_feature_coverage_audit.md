# BS 架构功能覆盖审计

审计日期：2026-05-26

对照来源：本地 Git 分支 `development`，提交 `7d26e3e`。

当前实现：`codex/pyside2-desktop-rebuild`。

## 范围说明

本次逐文件读取了旧 BS 版本的一手业务文件：

- `app.py`
- `config/app_config.json`
- `config/cameraConfig.json`
- `config/commandConfig.json`
- `config/serialConfig.json`
- `core/*.py`
- `core/sdi/*.py`
- `templates/*.html`
- `README.md`
- `start.bat`
- `requirements.txt`
- `static/images/system_intro.png`
- `static/images/test_image.jpg`
- `data/test_records.db`

以下文件只作为旧运行环境或第三方依赖处理，不纳入业务功能覆盖判断：

- `.venv/**`
- `static/jsscripts/vue.js`
- `static/jsscripts/axios.js`
- `static/jsscripts/socket.io.js`
- `static/jsscripts/elementui/**`
- `__pycache__/**`
- 历史测试图片样本 `data/images/**`
- IDE/代理配置 `.claude/**`、`.vscode/**`

## 总体结论

当前 PySide2 重构版已经覆盖了旧 BS 版本的主流程：

- 登录和主窗口导航
- 串口设备配置、连接、断开、批量连接、批量断开
- 设备命令发送、动态参数、HEX/ASCII 指令、返回值校验
- 光轴一致性测试的步骤流程、相机选择、虚拟图像上传、阈值/中值滤波、质心计算、十字线/质心绘制、框选放大、基准/测试数据记录、备注保存
- 激光模拟测距的延时计算、启动序列、关闭序列、临时测试序列
- 串口日志和光轴记录保存、查询、删除、Excel 导出、PDF 导出
- MVS/SDI/虚拟相机适配层和 SDI DLL 资源

但仍有若干重要缺口，尤其集中在真实相机硬件控制的深度能力：

1. MVS 相机高级参数设置/读取已补齐到适配层和光轴页设置入口。
2. SDI 亮度、对比度、饱和度、色调已补齐到适配层和光轴页设置入口。
3. 旧首页的系统介绍图片和使用说明已恢复到桌面首页。
4. 测试记录页已补日期筛选、分页和更完整的中文图文 PDF 报告。
5. 旧版 Socket.IO 30ms 推流被改为桌面轮询采集，实时性和硬件效果需要实机验证。

## 逐文件对照

| 旧文件 | 旧版功能 | 当前对应位置 | 覆盖状态 |
|---|---|---|---|
| `README.md` | Web 版项目说明 | `README.md` | 已替换为桌面版说明 |
| `requirements.txt` | Flask/Vue/Socket.IO 依赖入口 | `pyproject.toml` | 已按重构要求移除 |
| `start.bat` | 启动 Flask 服务 | `main.py` | 已替换为桌面启动 |
| `app.py` | Flask 路由、REST API、Socket.IO 相机事件、导出接口 | `plat_optics/app/*`、`ui/views/*`、`services/*`、`storage/*`、`hardware/*` | 主功能已拆分迁移，Web/API/Socket 模型按要求移除 |
| `config/app_config.json` | Flask server 设置、相机队列配置、串口调试模式和超时 | `config/app.json`、`config/devices.json`、`config/camera.json` | 部分覆盖；server 配置按要求移除，串口超时已迁移到设备配置，`debug_mode` 未保留 |
| `config/serialConfig.json` | COM 口、波特率、数据位、停止位、校验位、timeout | `config/devices.json` | 按要求改为 TCP 串口服务器；本地 COM 参数不再兼容 |
| `config/commandConfig.json` | 光源、三轴电机、延时模块命令模板 | `plat_optics/services/command_service.py` | 已覆盖；动态延时编码和返回值校验已迁移 |
| `config/cameraConfig.json` | 2 路 MVS、1 路 SDI、1 路虚拟相机配置 | `config/camera.json`、`OpticalAxisView` | 基础字段已覆盖；真实硬件参数应用不完整 |
| `core/serialService.py` | pyserial 本地 COM 连接、发送、等待响应、批量连接 | `plat_optics/hardware/serial_server.py` | 通信能力已迁移到 TCP；本地 COM 按要求删除 |
| `core/commandService.py` | 模板命令、动态命令、返回值解码、串口日志 | `plat_optics/services/command_service.py`、`storage/repositories.py` | 已覆盖；旧调试模式未迁移 |
| `core/databaseService.py` | SQLite 初始化、串口日志、光轴记录、图片保存、查询、删除 | `plat_optics/storage/database.py`、`storage/repositories.py` | 核心已覆盖；已补分页/日期筛选和保守迁移脚本 |
| `core/cameraService.py` | MVS 枚举/按 IP 连接/采集/质心/阈值/中值滤波/高级参数 | `hardware/camera_mvs.py`、`services/optical_axis_service.py`、`OpticalAxisView` | 部分覆盖；采集和基础连接有，MVS 高级参数缺失 |
| `core/sdiService.py` | SDI 初始化、设备列表、连接、帧回调、质心、亮度/对比度/饱和度/色调、图像模式 | `hardware/camera_sdi.py`、`hardware/sdi_vendor/*`、`OpticalAxisView` | 已覆盖主要能力；实时帧率仍待硬件验证 |
| `core/sdi/hwsys_api.py` | SDI DLL ctypes 封装 | `plat_optics/hardware/sdi_vendor/hwsys_api.py` | 已迁移 |
| `core/sdi/video_capture.py` | SDI 采集封装、通道、预览、帧回调、参数、快照 | `plat_optics/hardware/sdi_vendor/video_capture.py` | 已迁移；上层 adapter 暴露能力不完整 |
| `core/sdi/*.dll` | SDI 运行 DLL | `plat_optics/hardware/sdi_vendor/*.dll` | 已迁移 |
| `templates/index.html` | 顶部标题、横向菜单、首页图片、使用说明、iframe 页面切换 | `MainWindow`、`DashboardView` | 导航、首页图片和使用说明已覆盖 |
| `templates/login.html` | 用户名输入、sessionStorage 登录、版本号展示 | `LoginDialog` | 登录输入和版本号已覆盖 |
| `templates/serialSetting.html` | 串口配置、状态概览、命令下拉、参数弹窗、编辑配置、连接/断开 | `SerialServerView`、`DeviceControlView`、`SettingsView` | 主功能已覆盖；COM 参数按要求改为 TCP |
| `templates/opticalAxis.html` | 光轴测试完整页面和大量前端流程逻辑 | `OpticalAxisView`、`OpticalAxisService`、`CommandService`、`RecordService` | 主流程已覆盖；相机高级参数/实机推流需补强 |
| `templates/laserDistance.html` | 距离到延时计算、启动/停止模拟、临时测试 | `LaserDistanceView`、`LaserDistanceService` | 已覆盖 |
| `templates/laserEnergy.html` | 激光能量计说明页面 | `LaserEnergyView` | 已覆盖，同为提示型页面 |
| `templates/dynamicTarget.html` | 空文件 | `DynamicTargetView` | 当前为占位说明；与旧文件等价但无实际功能 |
| `templates/testRecord.html` | 串口日志/光轴记录、筛选、删除、导出、详情、PDF | `RecordsView`、`storage/repositories.py` | 已补日期筛选、分页和富 PDF 报告 |
| `templates/temp.html` | 光轴页面早期/临时版本 | `OpticalAxisView` | 已由 `opticalAxis.html` 对应实现覆盖，不单独保留 |
| `static/images/system_intro.png` | 首页展示图、登录背景图 | `plat_optics/ui/resources/system_intro.png`、`DashboardView` | 首页展示图已恢复 |
| `static/images/test_image.jpg` | 测试图片资源 | 当前未使用 | 未覆盖；可作为虚拟相机样例图补充 |
| `data/test_records.db` | 旧测试数据 | `data/records.db`、`scripts/migrate_legacy_records.py` | 已提供保守迁移脚本 |

## 旧 `app.py` API/事件对照

| 旧路由/事件 | 当前实现 | 状态 |
|---|---|---|
| `/`、`/login`、各页面路由 | `MainWindow` + `QStackedWidget` + `LoginDialog` | 已迁移为桌面窗口 |
| `/api/serial-config` GET/POST | `SettingsView`、`ConfigService` | 已覆盖，格式改为 TCP JSON |
| `/api/serial/connect`、`disconnect`、`connect-all`、`disconnect-all`、`status` | `SerialServerView`、`SerialServerManager` | 已覆盖，通信方式改为 TCP |
| `/api/serial/send-command` | `DeviceControlView.execute_raw` | 已覆盖 |
| `/api/command/send`、`get-all-commands`、`config` | `CommandService`、`DeviceControlView`、`SerialServerView` | 已覆盖，不再暴露 REST |
| `/api/camera-config` GET/POST | `CameraSettingsDialog`、`SettingsView`、`ConfigService` | 部分覆盖 |
| `/api/virtual-camera/upload/reprocess/frame` | `OpticalAxisView.upload_image`、`OpticalAxisService.analyze_centroid` | 已覆盖 |
| `/api/sdi-camera/devices/params` | `SdiCameraAdapter`、`OpticalAxisView` | 已补参数控制入口 |
| `/api/camera/all-params` | 无完整对应 | 缺失，尤其 MVS/SDI 实时参数读取 |
| `/api/logs/serial` 查询/删除/清空 | `RecordsView`、`SerialLogRepository` | 已覆盖，含分页/时间筛选 |
| `/api/tests/optical-axis` 查询/新增/更新/删除 | `OpticalAxisView`、`OpticalAxisRepository`、`RecordsView` | 已覆盖，时间筛选不完整 |
| `/api/export/serial-logs/excel` | `RecordsView.export_serial_excel` | 已覆盖 |
| `/api/export/optical-tests/excel` | `RecordsView.export_optical_excel` | 已覆盖 |
| `/api/export/optical-test/<id>/pdf` | `RecordsView.export_single_optical_pdf` | 部分覆盖；当前报告较简化 |
| `camera_connect`、`camera_disconnect` | `OpticalAxisView.connect_camera/disconnect_camera` | 已覆盖基础连接 |
| `camera_set_param`、`camera_get_param` | `CameraSettingsDialog`、MVS/SDI adapter | 已补主要参数设置/读取；实时帧率待硬件验证 |
| `camera_frame` 推流 | `OpticalAxisView` 定时采集/刷新 | 部分覆盖；实时性需硬件验证 |

## 主要缺口清单

### P0/P1：真实硬件功能缺口

1. **MVS 相机高级参数已补齐**
   - 旧版支持：`exposureTime`、`frameRate`、`gain`、`width`、`height`、`offsetX`、`offsetY`、`gamma`、`blackLevel`、`reverseX`、`reverseY`、`triggerMode`、`triggerSource`、`exposureAuto`、`gainAuto`、`softwareTrigger`、`saveFeatureFile`、`loadFeatureFile`。
   - 当前：`MvsCameraAdapter` 主要支持枚举、按 IP 打开、读帧、关闭。
   - 已补 `MvsCameraAdapter` 的 get/set 参数方法，并在光轴相机设置中实时调用。

2. **SDI 参数控制已补齐**
   - 旧版支持：设备列表、通道连接、亮度、对比度、饱和度、色调、阈值、中值滤波、原图/二值图模式、参数刷新。
   - 当前：vendor capture 已复制，但 `SdiCameraAdapter` 只暴露初始化、设备列表、打开通道、预览、取帧、关闭。
   - 已在 adapter 中暴露视频参数控制，并在 UI 中恢复 SDI 参数页。

3. **相机实时推流模式差异**
   - 旧版 Socket.IO 每约 30ms 推送帧。
   - 当前桌面版通过定时器轮询采集，当前 UI 默认间隔较保守。
   - 建议：硬件环境下验证帧率，如不足则改为后台采集线程 + Qt signal 推帧。

### P2：记录和报告体验缺口

4. **测试记录筛选已补齐**
   - 旧版有分页、日期范围、串口/设备过滤。
   - 当前有设备/端点过滤、HEX/字符切换、日期范围和分页。

5. **PDF 报告已补图文版**
   - 旧版单条光轴 PDF 是图文报告，包含更多字段、中文字体、图片。
   - 当前 PDF 是简化文本列表。
   - 已恢复单条光轴报告的图片、字段、中文字体和基础版式。

6. **旧数据迁移脚本已补**
   - 旧版 `data/test_records.db` 没有迁移到新 `data/records.db`。
   - 已添加 `scripts/migrate_legacy_records.py` 做可审查的一次性迁移。

### P3：界面内容缺口

7. **首页已复现旧图文说明**
   - 旧版首页左侧 `system_intro.png`，右侧完整使用说明。
   - 当前首页已恢复 `system_intro.png` 和使用流程说明。

8. **登录页版本号已复现**
   - 旧版显示 `v1.4 (2026-01)`。
   - 当前登录页显示 `v1.4 (2026-01)`。

9. **动态目标页面**
   - 旧版 `dynamicTarget.html` 是空文件。
   - 当前为占位说明，严格来说没有丢失旧功能，但如果后续有硬件流程，需要另行实现。

## 建议补齐顺序

1. 已补 MVS 高级参数 adapter + UI。
2. 已补 SDI 参数 adapter + UI。
3. 改相机采集为后台线程推帧并做硬件帧率验证。
4. 已恢复测试记录日期筛选、分页、富 PDF 报告。
5. 已恢复首页图文说明和登录版本号。
6. 已补旧 SQLite 到新 SQLite 的一次性迁移脚本。
