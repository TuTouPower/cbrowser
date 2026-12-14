---
tid: "t0296"
slug: "t099_ac001_native_shell_local_verify"
title: "t099 AC-001 本地补验：真实有头浏览器原生外壳随 Profile 配色切换"
kind: "entry"
created_at: "2026-11-21T14:43:51+08:00"
created_at_source: "git-backfill"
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
spec: ""
note: "2026-11-21 本地 Mac 真机补验完成：当前源码 BrowserRunner.start() 在固定引擎真实 X11 部署上随 Profile 配色切换原生外壳，双向切换、双 Profile 独立、菜单绘制、白底对照均成立，结论回填本条与 d053。（原 fix_ref: s027）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：闭环（resolved，2026-11-21）。真机验证在目标 Mac M1 Max / OrbStack arm64 上执行：以固定引擎 `146.0.7680.177.3`、真实 `BrowserRunner`、真实 Xvfb/Openbox 与真实 X11 绘制，挂载**当前 main 源码**（`src/backend`）覆盖镜像内旧代码，并把 spike s027 的手工 Preferences 写入置空——确保生效路径是生产 `runner.py:622` 的 `_apply_native_color_scheme`。
- 迁移来源：原 p162

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：2026-11-21 本地 Mac 真机补验完成：当前源码 BrowserRunner.start() 在固定引擎真实 X11 部署上随 Profile 配色切换原生外壳，双向切换、双 Profile 独立、菜单绘制、白底对照均成立，结论回填本条与 d053。（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p162` 已闭环（resolved）：2026-11-21 本地 Mac 真机补验完成：当前源码 BrowserRunner.start() 在固定引擎真实 X11 部署上随 Profile 配色切换原生外壳，双向切换、双 Profile 独立、菜单绘制、白底对照均成立，结论回填本条与 d053。（原 fix_ref: s027）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p162 迁移
