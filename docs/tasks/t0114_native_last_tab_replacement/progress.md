---
tid: "t0114"
slug: "native_last_tab_replacement"
title: "关闭最后一个远程标签页时同窗打开空白页"
kind: "entry"
created_at: "2026-11-28T23:25:37+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0114_native_last_tab_replacement"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "123f31fe28dfd44bfbf7031368e3d3a6877aebd0"
spec_source_sha: "123f31fe28dfd44bfbf7031368e3d3a6877aebd0"
depends_on: ""
conflicts_with: ""
spec: "runtime_lifecycle"
note: "来源 p176；两处停止入口共用现有语义，纳入持久化回归验收"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-11-28：attempt 1 在隔离 worktree 执行。固定版 CloakBrowser 的 `chrome://flags` 列出末页开关。前置复验以本机 Python 3.15.2 执行通过。

- 隔离真实 Browser Runner 探针验证：点击或 `Ctrl+W` 正常关闭末页后，原页消失，浏览器仍运行，窗口 ID 不变，同窗新标签页可用。默认新标签页无正文。追加 `--custom-ntp=about:blank` 时，替换页 URL 为 `about:blank`。

- 可复现的契约缺口：点击和快捷键各跑一次 `beforeunload` 对话框取消，用 CDP 核对原页存活且各留下一个新标签页；双窗各一页用 `Ctrl+W` 关闭其中一页，原窗保留并补页。当前开关的生效时机和作用范围不满足 AC-002。

- 前端生产构建与新鲜度校验通过，环境管理、工作台的既有前端测试共 71 项通过。

- 停止语义基线：隔离 Docker 栈使用当前 API、迁移及 Supervisor 源码，复用现场 Browser、Stream、Gateway、Caddy 镜像，从环境管理与工作台分别点击方形停止按钮。两次均观察到环境停止及运行容器回收，随后启动同一环境可读回停止前已落盘的持久 Cookie 与站点存储。夹具关闭 Docker 客户端代理注入，修正隔离 Caddy 的 HTTPS 健康检查被本机代理干扰的问题。AC-003 等最终实现构建复验。

- 实验脚本与日志在 `.scratch/last_tab_engine_probe/`。恢复入口为主仓 `task.py recovery t114`，待具备符合验收的引擎能力或批准明确的产品行为后续跑。

- 2026-11-28：用户接受取消关闭与逐窗口补页，恢复 attempt 2。严格 preflight PASS。Browser Runner 只追加原生 `--close-window-with-last-tab=never`，固定引擎原生空白页足以满足验收，保持新标签页其余设置。

- AC-001：`tests/e2e/test_browser_runtime_e2e.py::test_native_last_tab_close_keeps_browser_window` 用真实 Docker 通过。隔离工作台经 WebRTC 输入通道发送点击、Ctrl+W 和重复 Ctrl+W，核实原目标关闭、新页处于同一窗口、Chrome 容器和 Runtime 实例身份一致、Viewer WebSocket 与 PeerConnection 不变且继续解码。新页经原生地址栏导航成功。证据 `.scratch/t114_go/viewer_final.log`。

- AC-002：用含最终 Runner 源码的 Browser 镜像重复原生点击与快捷键。多标签关闭不补页，二窗口各一页时只在目标窗补页。点击与快捷键取消关闭时原页与空白页均保留。证据 `.scratch/t114_go/native/evidence/`。

- AC-003：同一隔离栈内，从两个方形停止按钮分别执行停止和重启。浏览器与推流容器回收，已落盘的持久 Cookie 与站点存储均可读取。证据 `.scratch/t114_go/stop_final.log`。

- 2026-11-29：按用户确认的验证范围，用仓库正式 Dockerfile 重新构建 Browser 镜像 `sha256:5cb948ab79997bf677c823b4c8255ed712a3415061ec5f9a296579c7cd9958fb`。定向回归、真实 Viewer 关页、原生对话框、双窗口和两个停止入口的数据保留均复验通过。日志备份至主仓 `.scratch/t114_go/evidence/`。

- 项目常规门禁最终通过：模板 389、后端单元 2532、集成 228、前端 775 项通过，协议、设计校验、前端生产构建及镜像依赖校验通过。先前代理测速计时失败单独复跑 7 项通过，后续整套单元测试也通过。

- 全量 E2E 并行阶段发现旧用例仍期待启动 API 返回 HTTP 200，实际收到 t112 定义的 202。切回旧 Browser 镜像时，代表性的预览用例在浏览器启动前复现同样失败。隔离 Docker 配置恢复 Buildx 后，构建上下文 5 项另行通过。按用户要求聚焦新镜像的 t114 验收，结束其余 E2E，用实际结果记录全量套件。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-11-29T00:00:07+08:00)

代码审查和测试审查均通过。Round 1 零 finding。

### Round 2 (2026-11-29T00:00:07+08:00)

代码复审通过。Round 2 零 finding。按测试审查建议，在新增回归的 finally 清理其专用运行目录，实镜像定向复跑通过。测试报告复核最终差异。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：三条行为验收均已验证。
- 测试：模板契约、后端单元和集成、前端测试及构建、镜像依赖校验通过。正式新 Browser 镜像定向回归通过。
- 黑盒：正式新 Browser 镜像的 t114 定向验收通过。全量 E2E 有既有 API 断言失败，余项终止。
- review：代码和测试独立审查均 PASS，最终差异下 3/3 AC 核实，无未解决 finding。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 启用固定版引擎的原生末页补页。关闭取消和多窗口采用用户确认的原生行为。

### 长期文档闭环

- 已登记 `docs/specs/runtime_lifecycle.md` 的 `t114`，已更新 `docs/blueprint/architecture.md`。

在 active spec 的 front matter `tasks` 清单中登记当前 tid（`task.py specs list --json`）；无长期 spec 变更时写 `- specs_index: not_applicable: 具体原因`。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
