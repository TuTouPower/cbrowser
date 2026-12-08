# Task spec

## 背景

单核架构（`next_core`）已全面切换至原生 Canvas + 二进制 `CBSF/CBAU` 远程画面与音频流传输，前端不再加载 Selkies iframe，服务端亦不再运行 `selkies` Python 进程。然而仓库中仍残留历史 Selkies 前端静态资产（`src/frontend/public/selkies/` 含 1,994 个 `jsdb` 手柄映射 JSON，约 10 MB）、`vite.selkies.config.ts` 二次 IIFE 构建、Selkies wheel 缓存与受控补丁构建脚本、`pyproject.toml` / `uv.lock` 中无消费方的 `selkies` 依赖及历史 vendor/adapter 测试，拖慢构建并膨胀 `cbrowser-core` 镜像体积。

## 契约区

### 范围

- 清理前端遗留 Selkies 资产与构建钩子：
    - 删除 `src/frontend/public/selkies/`（含全部 1,994 个 `jsdb` JSON 与上游静态资源）及 `src/frontend/vite.selkies.config.ts`。
    - 移除 `src/frontend/package.json` 中的 `vendor:selkies`、`verify:selkies`、`prebuild` Selkies vendor 步骤与 `build` 中的 `vite.selkies.config.ts` 二次构建；`postbuild` 保留构建指纹写入并对主应用 `dist/` 执行纯原生完整性与设计系统 CSS 门禁校验。
    - 清理仅服务于历史 Selkies iframe 的未使用适配入口与模块（`selkies_adapter_entry.ts`、`selkies_profile_id.ts`、`adapter.ts`、`viewer_context.ts` 及其专属旧单测），保留原生 Canvas 会话与诊断所需类型与逻辑。
- 清理仓库级 Selkies 构建脚本、配置、Python 依赖与过时测试：
    - 删除不再使用的 `scripts/vendor_selkies_web.py`、`scripts/build_selkies_controlled.py`、`scripts/ensure_selkies_wheel_cache.py` 及 `config/selkies/`。
    - 更新 `scripts/verify_frontend_dist.py`：移除对 `dist/selkies/`、`selkies_adapter.js` 与 `selkies_web_sha256.txt` 的校验，改为校验主前端 `dist/index.html`、静态脚本资源、设计系统 CSS 语义类（`.bg-accent`、`--color-accent`、`--color-surface`、禁止默认调色板泄漏）、`build-stamp.json` 新鲜度及断言 `dist/selkies` 不再存在。
    - 更新 `scripts/run_gates.sh` 与 `tests/fixtures/e2e_prerequisites.py`：移除 `ensure_selkies_wheel_cache` 与 `CBROWSER_SELKIES_WHEEL_CACHE` 门禁前置检查。
    - 从 `pyproject.toml` 与 `uv.lock` 中移除无消费方的 `selkies` 依赖组条目，并清理专门针对已退役 Selkies vendor / wheel / controlled-build / iframe adapter 的历史单测、夹具与 E2E 测试。
- 同步更新长期文档：更新 `AGENTS.md`、`docs/specs/gate_verification.md`、`docs/specs/webrtc_remote_display.md` 与 `docs/blueprint/frontend.md` 中过时的 Selkies 2.2.1 WebRTC / vendor 描述，使其与原生 `CBSF/CBAU` 单核架构一致。

### 非范围

- 不改动 `CBSF/CBAU` 表面与音频流协议、`NativeSurfaceCanvas` 渲染解码逻辑或后端会话状态机。
- 不修改历史已归档的 `docs/tasks/t001..t124`、`docs/pending/` 历史闭环记录或 `docs/spikes/` 历史归档目录。
- 不在本 task 中切换单核 HTTP/HTTPS 默认监听协议（由 `t126` 独立负责）。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：`src/frontend/public/selkies/`、`src/frontend/vite.selkies.config.ts`、`config/selkies/`、`scripts/vendor_selkies_web.py`、`scripts/build_selkies_controlled.py`、`scripts/ensure_selkies_wheel_cache.py` 以及未使用的前端 Selkies iframe 适配源码均已彻底移除；执行 `npm run build --prefix src/frontend` 无需任何 Selkies wheel 或网络下载即可离线完成，且构建产物 `src/frontend/dist/` 中不存在 `selkies/` 目录或 `jsdb` 静态文件。
- [x] AC-0002：`scripts/verify_frontend_dist.py` 在无 `dist/selkies/` 的情况下可独立校验 `src/frontend/dist/index.html`、主包脚本、设计系统 CSS token/禁用默认调色板规则与 `build-stamp.json` 新鲜度，且当 `dist/index.html` 缺失、设计 token 缺失、默认调色板类泄漏、构建指纹过期或残留 `dist/selkies` 目录时均失败封闭报错。
- [x] AC-0003：`pyproject.toml`、`uv.lock`、`scripts/run_gates.sh` 与 `tests/fixtures/e2e_prerequisites.py` 中不再包含无消费方的 `selkies` 依赖或 `CBROWSER_SELKIES_WHEEL_CACHE` 门禁检查；全仓前端测试（`npm test --prefix src/frontend`）、设计门禁（`design:lint` / `design:check`）与后端单元测试全部通过。
- [x] AC-0004：`AGENTS.md`、`docs/specs/gate_verification.md`、`docs/specs/webrtc_remote_display.md` 与 `docs/blueprint/frontend.md` 已同步清理过时的 Selkies 2.2.1 前端 vendor / 受控 wheel 构建描述并准确反映原生 `CBSF/CBAU` 架构与新构建产物校验契约。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试。可通过构建产物结构与校验脚本单测（`tests/unit/test_frontend_build_wiring.py`、`tests/unit/test_e2e_prerequisites.py`）、前端全套单测与 `npm run build` 离线构建自动验证。

## 上下文区

- 关联 spec：docs/specs/gate_verification.md
- 来源：p201（2026-12-05 用户核查 `src/frontend/public/selkies/jsdb` 1,994 个 JSON / 约 10 MB 历史遗留静态资源后要求彻底清理）

### 有意不测

- 历史归档目录（`docs/spikes/s0001_selkies_runtime` 等）原样保留作为历史实验记录，不做运行验证。

### 测试策略

- 重构 `tests/unit/test_frontend_build_wiring.py` 以先红后绿验证新 `package.json` 构建脚本、`verify_frontend_dist.py` 对 `dist/index.html` / CSS 设计 token / 构建指纹新鲜度的正反例门禁，以及对残留 `dist/selkies/` 与遗留脚本/目录缺席的仓库契约断言。
- 更新 `tests/unit/test_e2e_prerequisites.py`、`tests/unit/test_repo_hygiene.py` 等门禁前置单测，移除已退役 Selkies wheel 缓存项并保留其余镜像与运行时前置强断言。
- 运行前端 `design:lint`、`design:check`、`test:types`、Vitest 单测、`npm run build` 以及 Python 单元测试套件。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：`diagnostics_source.ts` 与会话诊断组件曾复用 `SelkiesStats` 等类型命名承载 `NativeSurfaceCanvas` 上报的帧计数与音频字节统计；清理 `adapter.ts` 时须保留诊断数据类型与 `useBrowserSession` 原生遥测注入契约，避免破坏会话诊断面板。
- 回退：通过 Git 还原 `t125` 合并提交即可完整恢复全部文件与构建脚本，不涉及持久化数据变更。

### 依赖与约束

- 无前置未完成 task 依赖。

### Finalization 时更新的 blueprint

- `docs/blueprint/frontend.md`：更新前端构建输入与产物校验说明，移除 Selkies vendor 与 `selkies_adapter.js` 章节。
