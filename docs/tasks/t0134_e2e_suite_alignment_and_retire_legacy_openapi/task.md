# Task spec

## 背景

当前仓库剩余 3 条 `todo` 待办均源于单核双镜像架构切换（`t120` 独立管理员会话卷、`t121` 统一单多窗工作台、`t126` 默认明文 HTTP 部署、`t131` 退役旧后端模块）后的 E2E 测试与遗留产物漂移：

1. **`p207`（`SessionPane` 静音状态跨帧回传与 `test_p192` 断言竞态）**：`t121` 将单/多窗统一为 `SessionPage` + `SessionPane` 后，`SessionPane` 经被动 `useEffect` 向父级 `SessionPage` 同步 `audioMuted` 快照，导致点击顶栏静音按钮后首帧绘制仍保留旧 `aria-pressed` 属性，且 `test_p192_real_browser_ui_e2e.py` 使用非自动重试的 `get_attribute("aria-pressed")` 立即读取而触发 1 帧竞态失败。
2. **`p208`（`test_clean_slate_container_e2e.py` 三条容器用例契约漂移）**：在开启 `CBROWSER_RUN_E2E=1` 运行容器 E2E 套件时，3 条 `cbrowser-core` 容器用例未同步挂载 `t120` 新增的 `/data/auth` 可写目录（在 `--read-only` 容器内登录写入 `admin_sessions.json` 返回 `500`）、未对齐 `t126` 默认明文 HTTP `8080` 协议（仍向默认 HTTP 容器发起 `https://` 握手超时），且会话重建用例调用了未定义的 `_find_free_tcp_port` 与未导入的 `uuid.uuid4`。
3. **`p209`（遗留内部 OpenAPI 契约与旧导出脚本未清退）**：`schemas/openapi/cbrowser_internal.json` 与 `scripts/export_openapi.py`（引用已移除的 `cbrowser.api.app`）属于单核迁移前已退役的多容器内部契约遗留物，现行运行路径与门禁均不再消费。

遵循「架构至上、简洁实现、拒绝妥协、零兼容性负担」铁律，将 `p207`、`p208`、`p209` 聚合收敛为一个完整可验证任务一次性闭环。

## 契约区

### 范围

- **消除工作台静音按钮快照跨帧延迟并加固真实浏览器断言**（`src/frontend/src/features/browser-session/session_pane.tsx`、`tests/e2e/test_p192_real_browser_ui_e2e.py`）：
    - 将 `SessionPane` 向父级同步 `PaneLiveSnapshot` 的副作用收敛为布局提交期同步（`useLayoutEffect`），消除点击静音按钮后顶栏 `aria-pressed` 首帧滞后绘制；同时将 `test_p192_real_browser_ui_e2e.py` 的静音按钮状态断言升级为 Playwright 原生 `expect(locator).to_have_attribute(...)` 契约断言。
- **对齐单核容器 E2E 测试夹具的 `/data/auth` 挂载、默认 HTTP 协议与辅助函数**（`tests/e2e/test_clean_slate_container_e2e.py`）：
    - 为只读根文件系统的 `cbrowser-core` 容器测试夹具补齐可写 `/data/auth` 目录创建与挂载，将未传入 `--tls-dir` 的默认容器访问源统一对齐为明文 `http://`（同时补充显式 `--tls-dir` 回环自签名 HTTPS 容器启动与健康/鉴权验证，确保默认 HTTP 与可选 TLS 双路径均有真实容器覆盖），修正 `_free_tcp_port()` 调用、容器随机后缀生成及挂载目录权限。
- **彻底移除已退役内部 OpenAPI 产物并建立防回流单测**（`schemas/openapi/cbrowser_internal.json`、`scripts/export_openapi.py`、`tests/unit/test_frontend_build_wiring.py`）：
    - 删除已退役无消费方的 `schemas/openapi/cbrowser_internal.json` 与 `scripts/export_openapi.py`，保留唯一公开契约 `schemas/openapi/cbrowser_v1.json` 及 `npm run check:api` 防漂移链路，并在构建接线单测中断言上述退役产物不再存在。

### 非范围

- 不修改公开 API 契约 `schemas/openapi/cbrowser_v1.json` 或业务状态存储格式。
- 不改动已归档或标记 `status: retired` 的历史文档记录。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：在工作台会话页点击顶栏音频静音切换按钮时，`aria-pressed` 状态在同一渲染提交周期内同步切换为 `"true"` / `"false"` 无跨帧旧值残留，`tests/e2e/test_p192_real_browser_ui_e2e.py` 真实 Chromium 端到端全链路稳定通过。
- [x] AC-0002：在开启 `CBROWSER_RUN_E2E=1` 与真实 `cbrowser-core` / `cbrowser-zygote` 镜像下，`tests/e2e/test_clean_slate_container_e2e.py` 全部容器端到端用例（含只读容器默认 HTTP 服务与 `/data/auth` 登录写盘、显式 `--tls-dir` HTTPS 服务、容器内回环代理改写探测、跨容器重建管理员会话保持与登出吊销、Zygote 字体隔离/X11 `CBSF` 抓帧、`nftables` 双栈阻断及 `DockerSandboxBackend` 实时流）全部通过且零残留容器或测试网桥。
- [x] AC-0003：已退役的内部 OpenAPI 契约与旧版导出脚本已从仓库移除并由自动化单测守护不回流，公开 OpenAPI 生成类型一致性检查（`check:api`）、全量单元/集成/前端测试、设计系统门禁与全部 `tests/e2e/` 套件均零失败通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试。工作台静音状态同步、退役文件清退守卫、真实双镜像 Docker 容器拓扑及真实无头 Chromium 端到端套件均可通过 Vitest 与 pytest 自动执行验证。

## 上下文区

- 关联 spec：docs/specs/gate_verification.md
- 受影响 spec：`docs/specs/gate_verification.md`、`docs/specs/release_deployment.md`；finalization 时同步登记 `t134`。
- 来源：p207、p208、p209（2026-12-06 核实三条 `todo` 待办均仍有效，聚合立项统一收口）

### 有意不测

- 历史归档文档（`docs/archive/` 与 `status: retired` 历史规约）中的旧文件名文字引用：按仓库约定历史记录只读保留，不回写历史上下文。

### 测试策略

- **单元与组件测试（TDD 先红后绿）**：
    - 在 `tests/unit/test_frontend_build_wiring.py` 新增退役产物防回流断言（验证 `schemas/openapi/cbrowser_internal.json` 与 `scripts/export_openapi.py` 不存在，而 `schemas/openapi/cbrowser_v1.json` 存在）；
    - 验证 `SessionPage` / `SessionPane` 组件测试在 `useLayoutEffect` 同步快照下零告警通过。
- **真实容器与真实浏览器全集黑盒验收（`tests/e2e/`）**：
    - 以本机真实构建的 `cbrowser-core:2.0.0` 与 `cbrowser-zygote:2.0.0` `sha256` 镜像摘要开启 `CBROWSER_RUN_E2E=1` 与 `CBROWSER_E2E_REQUIRED=1`，完整运行 `tests/e2e/` 下全部 5 个测试文件（共 12+ 条容器与真实 Chromium 用例），确认 `0 skipped, 0 failed` 且执行前后宿主无残留测试容器或网桥。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：`SessionPane` 改用 `useLayoutEffect` 若未配合父级引用相等短路可能引发额外同步重绘；容器 E2E 若异常中断可能遗留临时容器。
- 回退：`SessionPage.handleSnapshotChange` 已内置逐字段相等短路保护，且所有容器 E2E 均置于 `try ... finally` 强制 `docker rm -f` / `docker network rm`；若出现回归可按单实现 commit 原子回退。

### 依赖与约束

- 严格遵守 `AGENTS.md` 目录与测试铁律，不触碰正在运行的本机生产容器（`cbrowser-core` 与活跃沙箱）。

### Finalization 时更新的 blueprint

- `docs/specs/gate_verification.md`：在 front matter `tasks` 清单登记 `t134`。
- `docs/specs/release_deployment.md`：在 front matter `tasks` 清单登记 `t134`。
