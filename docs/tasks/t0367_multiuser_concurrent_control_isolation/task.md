# Task spec

## 背景

- 来源：2026-12-10 只读代码调研（next_core 单核路径为主），结论为部分隔离，未改任何代码。
- 内容：跨环境已隔离（独立容器/独立 Chromium 进程/独立用户数据卷子路径、只读根文件系统、每容器网络命名空间 nft 输出默认拒绝、同 lineage 克隆禁止并发运行，见 `docker_backend.py`、`linux_sandbox_driver.py:138-177`、`sandbox_zygote.py:406-415`）；同环境多用户/多调用方并发操控未隔离（设计明示无租约、多连接均为可交互控制端，见 `docs/blueprint/architecture.md:71-73`）。已验证缺口：单一共享管理员口令、无用户身份与审计（`session_store.py:69-74`、`control_server.py:773-783`）；`cbat_` 自动化令牌为全局池、无 profile 作用域与过期，任一令牌可操控全部环境（`cdp_automation.py:367-392`、`state_store.py:160-167`）；CDP 会话与表面流观众均无排他与上限，两方指令交错、焦点可被抢占、同一画面对等可见（`cdp_automation.py:409-416`、`asgi_app.py:697-718,774-775,817-826`、`surface_stream.py:221-224`）；管理面 stop/restart/PATCH/delete/reset 不检查活跃操控者，可强行中断他人（`control_server.py:1555-1569,1577-1582,1612-1622,1680-1688`）；直连 REST 绕过 IntentEngine 单飞队列（`intent_engine.py:136-147`）；同环境 Cookie 与登录态为同一份浏览器存储，互改即时生效；`domain/models.py:816-836` 的 owner/generation 模型为零引用遗留，运行时硬编码伪造 owner（`control_server.py:371-382,1689-1691`）。复活方向：用户身份与按环境授权、环境级租约/所有权（claim 排他、TTL、抢占语义）、令牌按 profile 作用域、活跃会话门禁（stop/restart/delete 须无占用或强制接管确认）、viewer 只读角色与焦点归属、统一意图队列。复活条件：确认真实多用户/多调用方并发场景与优先级后再晋升 todo 并按上述方向拆分 AC；当前单管理员、单操作者假定下暂搁。
