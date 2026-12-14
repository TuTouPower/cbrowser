---
tid: "t0108"
slug: "workbench_multi_session"
title: "工作台 1–6 窗分屏与自定义布局"
kind: "entry"
created_at: "2026-11-27T12:32:01+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0108_workbench_multi_session"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "6e4b0ffa62a97e17a3a206c4602d219e99dcabe1"
spec_source_sha: "6e4b0ffa62a97e17a3a206c4602d219e99dcabe1"
depends_on: ""
conflicts_with: ""
spec: "profile_management,ui_design_system,webrtc_remote_display"
note: "合并 t109、t110；一项功能覆盖多会话、布局预设和自定义分区，统一验收。来源 p039，上限采用本次需求的六窗。"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

立项核实：p039 记录的八窗方案已暂搁。本次按新需求采用六窗上限。ADR 003 的单页单 Profile 条款在本 task 实施时更新。

原 t109、t110 并入本 task。预设和自定义编辑作用于同一组会话，共用一次实现、完整评审及六窗黑盒验收。

- 复用单窗会话生命周期，以 Profile 作为稳定的窗格和 viewer 键。行列预设、自定义树、缩略图和实屏共用归一化几何。两个同源 iframe 即使共享顶层 sessionStorage，官方身份键也始终按 Profile 分区。
- 红绿回归覆盖键盘调整分隔线、候选停止、成员替换、非法布局恢复、焦点切换后的过期剪贴板写入以及后台滚轮拦截。剪贴板复制采用官方路径，失效写入不触发 Selkies 的旧式剪贴板回退。
- 本机 Docker＋Chrome 六窗专项 `tests/e2e/test_workbench_layout.py` 通过。六张动态实屏来自独立 viewer，通过真实键鼠和中文 IME 输入。切换预设与自定义、放大还原、单窗断线和重连、保存窗格位置与当前窗后刷新，均按各自的 peer 与 DOM 轨迹验证。验证失焦剪贴板、禁用 Profile 策略和停止后外部删除。同期 Supervisor 重启重试专项通过。
- 早期整仓黑盒两例失败，一例为单字中文输入测试等待远端文本超时，另一例为 Supervisor 重启重试等待实例超时。前者用双字原生提交加协议断言复测通过，后者用原测试和隔离媒体端口复测通过。最新版专项 184.27 秒通过，真实 Chrome 分别核对 1440×900 亮色桌面五窗和 390×844 暗色窄屏六窗。主题通过既有设置 API 预置系统模式，登录后仍断言实际页面主题。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-11-28T08:44:24+08:00)

Round 1 零 finding。

### Round 2 (2026-11-28T08:46:22+08:00)

Round 2 零 finding。独立测试复核了主题夹具修正及两张截图。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：完整门禁中模板契约、后端单元与集成、前端 770 项测试、类型检查、设计规范、生产构建及镜像包验证均通过。
- 黑盒：`CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 通过，真实 Docker 和 Chrome E2E 107 项通过、2 项跳过。六窗专项另行复验通过。
- review：完整代码和测试评审均 PASS，13 项 AC 均有效，无 finding，审查范围指纹 `a6cdcfcfc317587a`。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 支持同标签页选择一至六个环境，应用按行列排列或自定义分隔。各格独立输入、静音和重连，切换布局继续使用原 viewer。

### 长期文档闭环

在 active spec 的 front matter `tasks` 清单中登记当前 tid（`task.py specs list --json`）；无长期 spec 变更时写 `- specs_index: not_applicable: 具体原因`。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
