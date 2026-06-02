# Legacy UI Mapping

This document records the legacy HTML/Vue pages that were read before the PySide2 UI correction work. The old pages are treated as workflow specifications, not as reusable runtime assets.

## index.html

- Top bar: 50px white header with product title and current user.
- Menu bar: 40px horizontal menu.
- Menu order: 首页, 串口设置, 光轴一致性测试, 动态目标模拟, 激光模拟测距, 激光能量测试, 测试记录.
- Home content: two columns, system image on the left, usage text on the right.
- Desktop mapping: `MainWindow` keeps the top bar and horizontal menu order; pages are native PySide2 widgets instead of iframes.

## login.html

- Background image: `system_intro.png`.
- Login card: username input, login button, version divider.
- JS behavior: stores `usrname` in session storage and redirects.
- Desktop mapping: operator is provided at app startup/login boundary; no Flask session or browser redirect is retained.

## serialSetting.html

- Layout: top control panel, tag overview, one device panel per configured device.
- Actions: connect all, disconnect all, save config, edit device, test command dropdown, connect/disconnect per device.
- Legacy config fields: COM port, baudrate, data bits, stop bits, parity, timeout.
- Desktop mapping: preserve panel layout and actions, but edit host/port/connect timeout/response timeout/idle timeout for TCP serial server only. Local COM fields are intentionally removed.
- Command dropdown: mapped to `CommandService` registry and logged through SQLite.

## opticalAxis.html

- Layout: compact top step bar, L-shaped area with one large camera canvas, right-side human interaction panel, bottom image info panel.
- Steps: 测试说明, 粗调对准, 基准光轴, 测试光轴, 测试结果.
- Step behavior: next from 基准光轴 opens parameter dialog and records base data; next from 测试光轴 opens parameter dialog and records test data; final next starts a new round.
- Camera tools: camera selector, image upload for virtual camera, display settings, camera settings, on/off switch, threshold slider, median filter slider, frame canvas.
- Image tools: crosshair, centroid dot, original/binary display, rectangular zoom selection, reset full image.
- Side stage 1: indicator laser toggle, power slider, horizontal position, rotation position.
- Side stage 2: visible light toggle, power slider, blackbody toggle, temperature slider, target horizontal position/zero, target rotation zero, target selection buttons, horizontal/rotation fine adjustments.
- Side stage 3: base/test pixel size, focal length, pixel offsets, angle offsets, remark save.
- Desktop mapping: `OpticalAxisView` preserves the single-canvas workflow and sends device commands through `CommandService`; camera frames are acquired via hardware adapters or virtual image upload, without Socket.IO.

## testRecord.html

- Tabs: 串口操作日志, 光轴测试记录.
- Serial toolbar: device filter, port/endpoint filter, refresh, HEX/character switch, Excel export, clear logs.
- Serial table: id, time, device, port/endpoint, command, params, request, response, status, delete.
- Optical toolbar: refresh, Excel export.
- Optical table: id, test time, base camera, base offset, test camera, test offset, remark, detail/PDF/delete.
- Detail dialog: base and test sections with image size, centroid, focal length, pixel size, offset, and image preview.
- Desktop mapping: `RecordsView` keeps the tab structure and tools, using SQLite repositories directly.

## laserDistance.html

- Input: simulated distance in meters.
- Calculation: round round-trip time to 4ns increments, split into `set_delay_time` plus repeated `delay_time_add_4ns`.
- Start sequence: center 1064nm laser, open delay module, send delay commands, mark simulation active.
- Stop sequence: close delay module.
- Temporary test: open delay module, set delay to 1us, send `delay_time_add_4ns` 200 times with 10ms delay.
- Desktop mapping: logic moved to `LaserDistanceService`; `LaserDistanceView` only handles UI and progress display.

## laserEnergy.html

- Content: one info card explaining that a separate laser energy meter is used.
- Desktop mapping: preserved as an informational native PySide2 view.

## dynamicTarget.html

- Empty file in the legacy branch.
- Desktop mapping: entry is preserved with a placeholder stating that no legacy workflow exists.

## temp.html

- Earlier optical-axis prototype.
- It lacks the final page's virtual image upload, SDI/virtual camera support, zoom selection, richer camera settings, record persistence, and remark saving.
- Desktop mapping: used only as historical reference. `opticalAxis.html` is the authoritative workflow.
