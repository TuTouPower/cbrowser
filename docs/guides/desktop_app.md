# macOS 桌面应用指南：构建、符号链接安装、冷启动与卸载清理

桌面版把单核控制枢纽（`next_core`）、静态前端与一个原生 `AppKit+WKWebView` 窗口壳打包为可双击启动的 `.app`，不依赖 Docker，也不需要 Docker socket。产品边界与运行形态见 [独立桌面应用规范](../specs/standalone_desktop_app.md)。

## 1. 前置条件

- macOS 13 或更高版本，Apple Silicon 或 Intel。
- 构建机具备 Python 3.15、Node 26 LTS、`uv` 与 `/usr/bin/swiftc`（Xcode Command Line Tools）。
- 首次启动按现有 `engine_artifacts` 流程下载并校验 CloakBrowser 内核到用户数据目录；构建产物不内置内核。

## 2. 构建

```bash
npm --prefix src/frontend run build
python3 scripts/build_desktop_app.py --output dist_native
```

- 默认产出 `dist_native/cbrowser.app`，同时写入版本标识 `Contents/Resources/desktop_build.json`（版本号、构建号、Git commit、构建时间、架构、Python 版本）。
- 构建脚本从 `config/docker/api_runtime/requirements.txt`（`uv.lock` 导出的 API 依赖组）安装运行时依赖，并把解释器前缀复制到 `Contents/Resources/python`，因此应用包自带可重定位的 Python 运行时。
- 静态前端、`cbrowser` 包、Swift 窗口壳分别落在 `Contents/Resources/static`、`Contents/Resources/backend` 与 `Contents/MacOS/CbrowserDesktop`。
- 构建结束执行 adhoc `codesign`。本期不做开发者签名与 Apple 公证，首次启动可能需要在「系统设置 -> 隐私与安全性」中允许打开。
- 常用参数：`--skip-frontend-build` 复用已有 `src/frontend/dist`；`--skip-python` 仅装配目录（调试用）；`--version` 覆盖版本号；`--no-codesign` 跳过签名。

## 3. 安装为应用目录符号链接

```bash
python3 scripts/desktop_app.py install --app dist_native/cbrowser.app
```

- 默认写入 `/Applications/cbrowser.app`；当前用户无 `/Applications` 写权限时回退 `~/Applications`。
- 应用目录中只是指向构建目录的符号链接，不复制应用包。可用 `--applications-dir` 指定其他目录。
- 同名项已存在时默认拒绝；确认要替换时加 `--replace`。`--replace` 只替换本工具创建的链接（目标含 `desktop_build.json` 构建戳）；指向其他目标的符号链接需额外 `--force`。若同名项是真实应用包，命令始终拒绝删除，需人工处理。
- 查看状态与目标：

```bash
python3 scripts/desktop_app.py status
```

- 自检安装路径时以应用目录链接的 `realpath` 为准（`Bundle.main.bundlePath` 会解析为真实构建目录），因此升级后必须核对指向。

## 4. 升级

重新构建到同一输出目录后，重新执行安装并显式替换：

```bash
python3 scripts/build_desktop_app.py --output dist_native
python3 scripts/desktop_app.py install --app dist_native/cbrowser.app --replace
```

符号链接被原子替换后，下次通过应用目录入口启动即为新版本。`status` 会显示链接指向的构建目录与 `desktop_build.json` 中的版本号。

## 5. 冷启动行为

- 数据根：`~/Library/Application Support/cbrowser`，目录权限 `0700`；凭据与会话文件 `0600`。
- 管理员凭据优先级：`--admin-password-file` / `CBROWSER_ADMIN_PASSWORD_FILE` 指定的文件，其次上次生成的 `auth/admin_password`，最后自动生成随机口令并写入 `auth/admin_password`（`0600`）。缺失口令文件不会导致启动崩溃。
- 管理接口只绑定 `127.0.0.1`。默认端口 `DEFAULT_HTTPS_PORT`（`56661`）被正在运行的 Docker 版占用时，自动改用空闲回环端口，并把同一端口写入 `allowed_origins`；运行描述写入 `runtime.json`（`0600`，不含凭据）。
- 桌面壳启动时通过 `CBROWSER_DESKTOP_READY <port>` 握手读取端口，再加载同源前端。
- 桌面模式关闭远程观景：`GET /api/v1/system/capabilities` 上报 `remote_display_supported=false`、`window_activation_supported=true`、`runnable_platforms=["macos"]`、`ip_protection_level="browser_args_only"`。

## 6. 数据与日志位置

|路径|用途|权限|
|---|---|---|
|`~/Library/Application Support/cbrowser/state`|权威状态检查点与 WAL|`0700`|
|`~/Library/Application Support/cbrowser/storage`|环境用户目录与快照|`0700`|
|`~/Library/Application Support/cbrowser/vault`|封存字体集与扩展资产|`0700`|
|`~/Library/Application Support/cbrowser/auth`|管理员凭据与会话|`0700`（文件 `0600`）|
|`~/Library/Application Support/cbrowser/engine-cache`|下载的 CloakBrowser 内核|`0700`|
|`~/Library/Logs/cbrowser/desktop.log`|桌面运行日志（脱敏）|`0600`|

## 7. 卸载与数据清理

移除入口链接不会删除任何应用数据：

```bash
python3 scripts/desktop_app.py uninstall
```

删除桌面数据是破坏性操作，必须显式确认；命令会先打印数据根、日志目录与将被删除的内容，确认后执行：

```bash
python3 scripts/desktop_app.py purge-data --yes
```

删除范围包括环境记录、Cookie、恢复点、受管扩展与下载的内核缓存。默认数据根对应 `~/Library/Logs/cbrowser` 日志；自定义 `--data-root` 只清理该根下的 `<root>/logs`，可用 `--log-root` 显式指定。执行前请确认已备份需要保留的环境。

## 8. 限制与已知边界

- 本期不做代码签名、公证、自动更新与商店分发。
- 本机 IP 泄露防护只到浏览器启动参数层，未启用系统级网络扩展。
- macOS 宿主只运行 `macos` 平台环境；迁移来的 `windows` 环境保留数据但显示不可运行原因，启动返回 `422 unsupported_platform`。
- 真实 `/Applications` 写入、Gatekeeper 首次放行与 LaunchServices 路径解析需在目标机器人工验证；临时目录内的符号链接冲突、替换与卸载语义由自动化测试覆盖。
