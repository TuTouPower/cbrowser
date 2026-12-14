---
tid: "t0368"
slug: "env_delete_banner_pagination_dock"
title: "环境删除终态横幅常驻与环境/代理分页底栏脱节"
kind: "bug"
created_at: "2026-12-10T18:14:15+08:00"
status: "done"
delivery_mode: "direct"
resolution: ""
branch: ""
worktree: ""
review_level: ""
review_limit: "5"
verify_limit: "5"
diff_anchor: ""
spec_source_sha: ""
depends_on: ""
conflicts_with: ""
spec: "chrome_data_import,profile_management"
note: "用户 2026-12-10 截图反馈：环境删除成功后底部仍常驻「正在删除 1 个环境 删除结果 … 刷新状态 关闭」横幅；分页栏被推至视口底部与表格脱节，代理管理同类问题。根因核实：useDeletionSessions 终态会话从不移除且经 sessionStorage 持久化恢复（与 t0111 AC-0010 已终结批次不恢复冲突），横幅终态仍渲染正在删除文案与刷新按钮；两页 bottom-dock 的 mt-auto 在 flex-1 列布局中把分页推至视口底。; 追加（用户同轮反馈并裁决仅 APP 显示）：容器部署工具栏「从 Chrome 导入」按钮无条件显示。核实：命令在宿主机执行 cbrowser-agent exporter 并经回环 56662 投递，容器同机部署技术上可达（t0353 已验证），但跨机器访问容器 UI 时 127.0.0.1 指向访问者本机必然失败；用户裁决仅桌面 APP 显示，容器 UI 隐藏，后端/CLI 能力保留。"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 根因核实：`useDeletionSessions` 终态全 done 会话从不移除且经 sessionStorage 持久化，终态横幅仍渲染「正在删除」文案与刷新按钮；两页 bottom-dock `mt-auto` 在 `flex-1` 列布局把分页推至视口底；Chrome 导入入口未按运行模式门控。
- 事实核正与裁决：Chrome 导入在容器同机部署下技术上成立（宿主机 exporter 解密后经回环 56662 投递，t0353 真机验证），跨机器访问时命令指向访问者本机必然失败；用户裁决界面入口仅桌面 APP 显示。
- TDD：先改测试建立红（8 失败对新语义），再修复转绿；旧「终态常驻」语义用例整体替换为新语义并注理由，未就地改预期。
- 修复：全 done 自动移除会话（含持久化）；含 failed 终态隐藏进行中文案/刷新、保留重试/关闭；`rejected` 补关闭出口；两页 dock 去 `mt-auto`（保留 sticky 底边）；工具栏导入与详情页重新导入仅 `capabilities.isDesktop` 显示。
- 2026-12-10T18:21:19+08:00 | finished: draft -> done (delivery_mode=direct; base=e46423340c2e)

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round N (YYYY-MM-DDThh:mm:ss+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0000_code_f0000|critical/important/minor|已修/遗留/撤回|一句话|文件:行 / tNNNN|

无 finding 时写“Round N 零 finding”。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`npm --prefix src/frontend test`（types + Vitest 全量 866 passed）；`npm --prefix src/frontend run design:lint` 0 error/0 warning、`design:check` 通过；`npm --prefix src/frontend run build` 成功且 dist 新鲜度校验通过；`pytest .repo_template/tests -q -m contract` 416 passed, 1 skipped；`md_format.py --changed --check` 格式一致；`git diff --check` 干净
- 黑盒：未执行（`CBROWSER_RUN_E2E=1` 全栈 e2e 门禁需真实镜像与无头 Chrome，本直修以组件测试覆盖显隐/终态/底栏语义，生产构建通过）
- review：无（delivery_mode=direct，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- 删除状态条：批次全部 done 后自动消失且会话退出 sessionStorage，不再跨刷新恢复；含 failed 的终态不再显示「正在删除」与刷新按钮，保留独立重试/关闭；`rejected` 终态补关闭出口。
- 分页底栏：环境与代理两页去除 `mt-auto`，分页紧跟表格/卡片流式排布，长列表仍靠 sticky 底边可见。
- Chrome 导入：工具栏入口与详情页重新导入入口仅桌面 APP（`runtime_mode=desktop`）显示，容器部署隐藏；后端导入端口、宿主机 exporter 与令牌签发能力不变。

### 长期文档闭环

- `docs/specs/profile_management.md`：front matter `tasks` 登记 t0368；§1.3 底栏排布、§3 删除终态生命周期同步新语义。
- `docs/specs/chrome_data_import.md`：front matter `tasks` 登记 t0368；§13 界面入口仅桌面 APP 显示、容器能力保留表述同步。
