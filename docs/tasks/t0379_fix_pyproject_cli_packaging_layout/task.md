# Task spec

## 背景

- 现象：在仓库根执行 `uv tool install --reinstall --editable .` 安装全局 `cbrowser-agent` 后，运行 `cbrowser-agent status` 报 `ModuleNotFoundError: No module named 'cbrowser'`（工具环境 `sys.path` 指向 `<repo>/src` 而非 `<repo>/src/backend`）。
- 影响：全局安装的 `cbrowser-agent` CLI 完全无法导入 `cbrowser` 包，且即使导入成功，在独立 `uv tool` 虚拟环境中也因未声明 `[project].dependencies` 而缺少 `httpx[socks]`、`websockets` 与 `cryptography` 运行时依赖（影响控制面 API、受控 CDP 隧道及宿主 Chrome 解密）。
- 根因：`pyproject.toml` 缺失 `[build-system]`、`[tool.setuptools]` 的 `src/backend` 包目录映射及 `[project].dependencies`；打包入口仅有一处 `pyproject.toml`（已扫 `scripts/generate_requirements.sh` 与各单测，容器镜像导出继续只读 `--only-group core/zygote/gate`）。
- 测试缺口：`tests/unit/test_agent_executor_cli.py` 第 810 行的 `test_cli_help_smoke_and_entrypoint_declaration` 通过注入 `PYTHONPATH=src/backend` 绕过了安装期打包布局校验，漏检 `pyproject.toml` 缺 `src/backend` 包映射与 CLI 运行时依赖；需补充 `pyproject.toml` 打包配置契约单测，并用真实 `uv tool install --reinstall --editable .` + `cbrowser-agent status` / `--help` / `skill` 实测验收。
- 线索：无（`uv tool install --reinstall --editable . && cbrowser-agent status` 直接稳定复现）
