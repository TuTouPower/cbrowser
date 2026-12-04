---
pid: "p201"
slug: "remove_legacy_selkies_vendor_and_assets"
status: "closed"
resolution: "transferred"
reason: "已转入正式任务 t125（remove_legacy_selkies_vendor_and_assets）统一清理遗留 Selkies 前端资源、1994 个 jsdb JSON、vendor/wheel 脚本、未使用依赖与过时测试文档"
fix_ref: "t125"
---
# p201 彻底清理单核架构不再使用的 Selkies 前端资源、jsdb 与构建校验链

- 来源：用户提出（2026-12-05 核查 `src/frontend/public/selkies/jsdb` 发现 1,994 个手柄映射 JSON / 约 10 MB 静态产物为切流前的 Selkies 历史遗留，要求彻底清理）
- 内容：单核架构已全面切至原生 Canvas + `CBSF/CBAU` 传输，前端不再加载 Selkies iframe，彻底移除遗留 Selkies 资产与构建依赖：
    1. 移除 `src/frontend/package.json` 中的 `vendor:selkies`、`verify:selkies`、`vite.selkies.config.ts` 及对应的 `prebuild` / `postbuild` Selkies 钩子；清理未使用的 Selkies 前端适配入口与静态目录（`src/frontend/public/selkies/` 含 1,994 个 `jsdb` 手柄映射 JSON，`src/frontend/dist/selkies/`），缩减构建耗时与 `cbrowser-core` 镜像体积约 10 MB。
    2. 移除或更新不再适用的 Selkies vendor/校验脚本（如 `scripts/vendor_selkies_web.py`、`scripts/verify_frontend_dist.py` 中的 Selkies 校验段、`scripts/run_gates.sh` 中的 selkies wheel 准备步骤）、`pyproject.toml` / `uv.lock` / requirements 中已无消费方的 `selkies` 依赖，以及对应的历史 Selkies vendor/adapter E2E 与单元测试（如 `tests/e2e/test_frontend_adapter_build.py`、`tests/e2e/test_frontend_session_vendor.py` 等）。
    3. 核查并清理 `AGENTS.md` / `docs/blueprint/` 中已过时的 Selkies 依赖与构建校验说明，确保 `scripts/run_gates.sh` 全量门禁与双镜像构建通过。
- 处理：t125；resolution=transferred；reason=已转入正式任务 t125（remove_legacy_selkies_vendor_and_assets）统一清理遗留 Selkies 前端资源、1994 个 jsdb JSON、vendor/wheel 脚本、未使用依赖与过时测试文档
