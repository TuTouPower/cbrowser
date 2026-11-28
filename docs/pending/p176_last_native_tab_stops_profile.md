---
pid: "p176"
slug: "last_native_tab_stops_profile"
status: "closed"
resolution: "transferred"
reason: "已核实根因及用户确认的同窗补空白标签页、两处停止入口保留数据范围并转交 t114"
fix_ref: "t114"
---
# p176 关闭最后一个远程浏览器标签页会停止环境并导致 Viewer 断连

## 现象与影响

用户报告在远程浏览器内关闭最后一个标签页后，浏览器退出，Viewer 报错。

用户确认的行为：

- 关闭最后一个远程浏览器标签页时，关闭原页，在同一个浏览器窗口自动打开一个新的空白标签页。环境及已连接的工作台会话继续运行。
- 环境管理和工作台的方形「停止环境」按钮执行同一个停止操作。停止目标环境并释放其运行资源，保留已持久化的浏览器数据。重新启动同一个环境时沿用这些数据。源码确认两个入口均调用 `useStopProfileMutation`，将该语义作为回归验收。

部署日志显示，环境 `0087` 于 `2026-11-28T23:04:58+08:00` 记录 `exit_code=0`、`exit_reason=normal`。Supervisor 核实退出后停止环境并关闭 Viewer，Gateway 随即对已有 Viewer 的信令重连返回 HTTP 503。日志可验证退出及断连顺序，用户当时看到的具体文案未采集。

## 根因与同类位点

浏览器进程随最后一个原生窗口退出。关闭最后一个窗口的唯一标签页会关闭该窗口。Stream Agent 把 Viewer 的键鼠输入交给 Selkies/X11（`stream_agent/policy.py::_on_peer_data_message`），原生标签关闭没有保活约束。Browser Runner 从 Chrome 包装脚本记录的等待状态读取退出码，落盘正常退出事件（`runtime_agent/runner.py::_wait_for_chrome_exit`）。Supervisor 通过 Agent UDS 核实后上报 `normal_exit`，API 将 `desired_state` 和 `observed_state` 收敛为 `stopped`，随后 Supervisor 清理运行容器并断开该环境的 Viewer。Gateway 会拒绝已停止环境或 Stream Agent 已离线时的重连。缺陷位于原生标签关闭和环境生命周期的衔接处，后续各组件按现有正常退出契约处理。

- 已确认同类入口为原生标签关闭按钮及 `Ctrl+W`。两种入口在同一窗口还有另一标签时均保留原 Chrome PID 和可交互页面。两个窗口各有一页时，`Ctrl+W` 关闭其中一页和所在窗口，另一个窗口及原进程仍可用。
- Agent 执行器账本及外部 CDP 隧道已有末页保护。隧道依赖实际观察到的目标，并按当前契约在目标集合未知时放行。原生键鼠输入走独立路径。本次确认范围为浏览器内原生标签关闭。
- 外层 Chrome Viewer 标签页的关闭由既有 E2E 覆盖，它只释放自身连接。显式退出及窗口关闭语义由正常退出契约约束，修复验收应保留该契约。

## 测试缺口

- `tests/unit/test_agent_executor_ledger.py`、`tests/unit/test_tunnel_filter.py` 与 `tests/unit/test_tunnel_filter_autoattach.py` 覆盖账本和外部 CDP。`tests/unit/test_runtime_event_policy.py` 覆盖收到正常退出后清除运行意图。四个文件共 36 项通过，均未驱动原生标签 UI。
- `tests/e2e/test_browser_runtime_e2e.py::test_ac005_process_lifecycle_agent_restart_and_exit_events` 通过 Agent 控制 RPC 触发显式退出。前端 `test_ac002_ac003_ac010_identity_copy_close_and_tokens` 关闭的是外层 Viewer 标签。两者均未覆盖原生标签关闭后继续使用同一环境。
- Browser Runtime E2E 应覆盖点击关闭按钮和 `Ctrl+W`，验证原页关闭、同窗出现一个可交互的空白标签页、Chrome PID 与实例保持。多个标签和多个窗口用例对照验证关闭目标准确。
- 工作台黑盒应从已连接的 Viewer 发真实关闭输入，验证 `desired_state`、`observed_state` 保持运行，同一 Viewer 连接继续收到画面并可操作新空白页。
- 对环境管理与工作台的方形停止入口分别跑停止及重新启动，验证目标环境确实停止、运行资源释放、同一环境可读到停止前已持久化的浏览器数据。

## 复现

在 OrbStack 隔离容器内用真实 Browser Runner、Xvfb、Openbox 与 CloakBrowser `146.0.7680.177.3`。使用临时 Profile 和只读引擎缓存，验证当前 `main@4d7605c` 源码与现场 Browser 镜像 `fc2ecd9f24ce`。探针用 X11 发送键鼠输入，读取实际进程退出码及 Runner 持久化状态。部署现场的 API、Supervisor 和 Gateway 日志另行互证。

```bash
bash .scratch/last_tab_close_probe/run.sh current_main key
bash .scratch/last_tab_close_probe/run.sh current_main click 466 20 228 20
bash .scratch/last_tab_close_probe/run.sh deployed_image key
bash .scratch/last_tab_close_probe/run.sh deployed_image click 466 20 228 20
```

四次均命中末页关闭，记录单条 `exit` 事件、退出码 0、原因 `normal`、Runner 状态 `stopped`。复现日志、原生标签栏截图及脱敏现场时间线见 `.scratch/last_tab_close_probe/evidence/`。

- 处理：t114；resolution=transferred；reason=已核实根因及用户确认的同窗补空白标签页、两处停止入口保留数据范围并转交 t114
