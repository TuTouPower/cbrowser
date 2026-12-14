# Task review t0393（reviewer_focus: 代码）

- task：`t0393_remove_capture_preview`
- spec：`docs/tasks/t0393_remove_capture_preview/task.md`
- diff_anchor：`5fe64b2c675c68b68500e73c90ee84a2a0dd5bde`
- target：`git diff 5fe64b2c675c68b68500e73c90ee84a2a0dd5bde`
- round：2
- reviewed_at：2026-12-14T22:24:55+08:00

reviewed_scope: d08162334337d74a

## Round 2 (2026-12-14T22:24:55+08:00)

reviewed_scope: d08162334337d74a

## Findings

无。本轮新发现 0 条。

## 结论

- 前轮 finding 复核：`t0393_code_f0001` 已消除——`schemas/openapi/cbrowser_v1.json:8949` 的 `LoginResponse` 后直接为 `ProfileBatchJobRequest`（:8963），`PreviewInterestRequest`/`PreviewInterestResponse` 组件与 `/preview`、`/preview/interest` 路径均已删除，生成文件 `src/frontend/src/shared/api/generated/cbrowser_v1.d.ts` 同步无 preview 组件；对 `schemas` 与生成文件做大小写不敏感 preview 扫描零命中。`t0393_code_f0002` 已消除——现行文档已同步：`docs/specs/profile_management.md:12,34,50` 不再含预览时间戳、`capture_preview` 默认开启及即时策略表述，`docs/blueprint/architecture.md:62,74,75` 删除实时 PNG 预览职责、停采期显式预览与遮蔽期预览恢复条款，`docs/blueprint/security.md:23` 删除预览二进制端点列举，`src/backend/cbrowser/agent_executor/skill_guide.py:10` 删除 X11 desktop previews 表述；附带清理的 `docs/blueprint/browser_runtime.md`、`docs/blueprint/domain.md`、`docs/blueprint/frontend.md`、`docs/blueprint/testing.md`、`docs/specs/access_control.md`、`docs/specs/agent_executor.md`、`docs/specs/webrtc_remote_display.md`、`assets/skills/cbrowser-agent/SKILL.md` 对预览符号扫描均零命中。`t0393_code_f0003` 已消除——`src/backend/cbrowser/next_core/guest_daemon.py` 已删未用 `import base64`（全文件 base64 零命中），模块 docstring :6 与 `encode_rgba_to_png` docstring :65 改为 capture-once PNG 输出语义，读锁注释 :363-364 改为 one-shot capture reads 串行语义；`encode_rgba_to_png` 保留且仍由 capture-once 路径调用（:2243-2244）。
- 本轮新发现：0 条。
- 未进表的提示：文件过大不进 finding——`guest_daemon.py` 2291 行、`state_store.py` 975 行、`useProfilesQuery.ts` 1522 行、`sse.ts` 662 行超阈值，但本 task 对其均为净删行，不满足「超阈值且本 task 仍净增」条件；删除面仅减分支，无新增复杂度命中。符号全域扫描余项均不属预览专属死代码：测试中退役否定断言与旧格式夹具保留字符串（`tests/integration/test_t0393_preview_retirement.py:49-80`、`tests/integration/test_t131_static_cache_identity_and_restart.py:277,300,349-360`），属本 task 退役锁定与 AC-0005 存量复现；`docs/specs/profile_preview.md` 正文（status retired，:3）与带日期 blueprint decisions、`docs/specs/standalone_desktop_app.md`（已 retired）属历史记录，按 AC-0004 允许范围排除；`text_preview`/`body_preview`/`spec-preview`/`wb-drop-preview`/Twitter 附件预览为无关通用标识。`tests/integration/test_t120_asgi_persistent_sessions.py:2` docstring 中 Preview 一词为测试层残留，归 test 轴，本轴不单列。
- 总体判断：三项前轮修复全部经 diff 与全域扫描核实消除，AC-0004 符号零残留成立，PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`EnvironmentTable.tsx:63-71` 的 `EnvironmentAction` 已无采集预览动作且行操作无预览按钮，`EnvironmentCard.tsx:26` 起组件 props 与渲染已无预览图区域，`ProfileForm.tsx:198-231` 高级布尔字段表已无 `capture_preview` 开关，前端生产源码对 `capture_preview`/`capturePreview`/`envCapturePreview`/`formCapturePreview` 扫描零命中，创建/编辑请求类型已无该字段。
- AC-0002：TICK-VALID，re_verified。`profile_routes.py` 与 `asgi_media_routes.py` 的 GET/POST preview 分支均已删，`serializers.py:122,141,212` 三个序列化入口不再输出 `capture_preview`/`preview_captured_at`，`cli.py` 已无 `profiles preview` 子解析器与 dispatch 分支，`control_client.py` 已无 `save_preview`，现行 `src` 内 `/preview` 路径扫描零命中。
- AC-0003：TICK-VALID，re_verified。共用链路完整保留：`encode_rgba_to_png`（`guest_daemon.py:64-65`，capture-once 调用 :2243-2244）、读屏器 `capture_rgba`（:462）、`capture_once_cbsf`（:1661）与 `_last_rgba`（:1346,1665）均保留且仍有正常调用方，删除仅限 preview 专属分支与符号。
- AC-0004：TICK-VALID，re_verified。`docs/specs/profile_preview.md:3` 已 retired；对 `schemas`、生成文件、`src`、`assets/skills`、`scripts` 生产符号（`capture_preview`、`preview_captured_at`、`PreviewInterest*`、`ProfilePreview*`、`save_preview`/`load_preview_png`/`delete_preview_png`、`capturePreview`、SSE 预览事件符号）扫描零命中，对现行 `docs/specs`（排除 retired 正文）、`docs/blueprint`（排除带日期 decisions）、`docs/guides` 扫描零命中，测试中仅剩退役否定断言与旧格式夹具字符串。
- AC-0005：TICK-VALID，re_verified。`state_store.py:222-223` 字段白名单由现行 dataclass 派生，`:230-243` 经 `_pick_fields` 过滤 profile 与 runtime 两层，旧 checkpoint/WAL 中 `capture_preview`/`preview_captured_at` 均被丢弃，载入路径 checkpoint（:347）与 WAL（:416）共用该反序列化。

coverage = 5 / 5

verdict: PASS
