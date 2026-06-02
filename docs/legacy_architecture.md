# Legacy Architecture Notes

旧版本是 Flask + Vue 2 + Socket.IO 的 BS 架构，运行时依赖浏览器页面、HTTP API、Socket.IO 推流和本地 COM 串口逻辑。

本次重构不保留旧运行方式：

- 不再提供 Flask 入口、REST API、Socket.IO 事件或模板页面。
- 不再保留 `templates/`、旧 `static/` 前端资源、旧虚拟环境和 `requirements.txt`。
- 不再支持本地 COM/pyserial fallback。
- 不再兼容旧 `serialConfig.json`、`commandConfig.json`、`cameraConfig.json`。

可迁移价值只保留为新实现中的业务规则，例如旧命令格式、延时模块动态编码、返回值校验和光轴质心提取思路。旧代码不作为运行依赖。

