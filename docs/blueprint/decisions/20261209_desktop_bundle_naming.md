# ADR：桌面应用包名统一为 `CBrowser.app`（2026-12-09）

> **状态**：`Accepted`（落地于 `scripts/build_desktop_app.py`、`scripts/desktop_app.py`、`src/desktop/Info.plist.template`、`src/desktop/shell/main.swift`）
> **关联任务**：`t0351`、`t0359`

## 背景

桌面应用早期默认产物与安装链接为 `cbrowser.app`，与产品显示名 `CBrowser` 及 `CFBundleDisplayName` 不一致；窗口壳菜单、加载页和错误弹窗也硬编码小写 `cbrowser`。t0351 真机验收期间用户要求以 `CBrowser.app` 作为正式成品名，`/Applications/CBrowser.app` 仅作为指向 `dist_native/CBrowser.app` 的符号链接。

## 决策

1. 构建默认包名、安装链接默认名与 `CFBundleDisplayName` / `CFBundleName` 统一为 `CBrowser`；窗口壳界面文案从 `CFBundleDisplayName` 回退 `CFBundleName`，不再硬编码小写。
2. 用户数据根仍为 `~/Library/Application Support/cbrowser`，不因包名变化搬迁或复制数据。
3. 安装工具不自动删除旧的真实应用包或外来符号链接：同名项默认拒绝；指向旧构建工具产物的链接可用 `--replace`，外来链接需显式 `--force`。
4. 大小写敏感卷上已存在的 `/Applications/cbrowser.app` 与 `CBrowser.app` 是两个不同路径；升级时需要人工确认旧链接来源，先用 `desktop_app.py status` 核对，再 `--replace`/`--force` 替换，避免误删其他软件。

## 影响

- `tests/unit/test_t0349_desktop_build.py` 与 `tests/unit/test_t0349_desktop_install.py` 固定默认名、Info.plist 显示名与安装链接名。
- 在大小写敏感卷上，未改名前的旧 `cbrowser.app` 链接不会被默认命令命中，需按上述迁移步骤处理；macOS 默认大小写不敏感的 APFS 下二者是同一目录项，`status`/`uninstall` 会按同一路径命中。桌面用户数据不受影响。
