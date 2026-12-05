# 字体集运维指南：准备、离线校验与单核封存导入

平台专有字体集（`windows` / `macos`）属于发布后不可变的内容寻址只读资产，不进入 Git 仓库，运行时由 `SealedAssetVault`（容器内 `/data/vault`，命名卷 `<prefix>-vault`）只读挂载给绑定该字体集的浏览器沙箱。字段与隔离契约见 [指纹平台与平台字体集规约](../specs/fingerprint_platform.md)。

## 1. 前置条件与合法字体来源

- **来源合规边界**：Windows 字体须取自微软官方 Windows 11 评估版/正版镜像 `Windows/Fonts` 目录；macOS 字体须取自本机系统字体目录（`Supplemental` 与苹方资产）；严禁使用来源不明的第三方字体打包站点。
- **执行环境**：宿主机具备 Python 3.15+，若通过控制面接口在线导入，目标字体源目录须对 `cbrowser-core` 容器可读（如临时只读挂载进容器 `/mnt/import-fonts:ro`）。

## 2. 方式一：经单核控制面接口导入并封存（现行推荐）

在 `cbrowser-core` 运行状态下，已登录管理员可调用 `POST /api/v1/font-sets/import`（需携带有效 `cbrowser_session` Cookie、`X-CSRF-Token` 与允许的 `Origin` 头），请求体格式如下：

```json
{
  "platform": "windows",
  "source_dir": "/mnt/import-fonts/windows"
}
```

- **执行结果与幂等性**：`SealedAssetVault.import_and_seal_directory` 校验 `platform`（仅允许 `windows` 或 `macos`）与目录内全部字体文件，计算确定性内容哈希生成 `asset_id` 并原子封存至 `/data/vault`；相同字体集合重复导入保持同一内容身份。
- **验证步骤**：调用 `GET /api/v1/font-sets` 或打开前端「设置 -> 平台字体包」，确认返回列表中出现对应平台条目、`state` 为 `"verified"` 且 `default_font_set_id.<platform>` 已指向该资产 ID。

## 3. 方式二：离线生成内容寻址字体集目录（供测试夹具或封存迁入）

在离线宿主机或准备 `CBROWSER_E2E_FONTS_DIR` 持久测试字体目录时，可使用 `scripts/import_font_set.py` 生成带 `manifest.json`（记录平台、来源版本与逐文件 SHA-256）的内容寻址目录：

```bash
PYTHONPATH=src/backend CBROWSER_FONTS_DIR="<TARGET_FONTS_ROOT>" \
  python3 scripts/import_font_set.py \
  --platform windows \
  --source "<SOURCE_WINDOWS_FONTS_DIR>" \
  --source-version "win11-eval"
```

- **校验命令**：运行 `PYTHONPATH=src/backend python3 scripts/check_font_sets.py "<TARGET_FONTS_ROOT>"` 可静态复核各集合的 `manifest.json` 与文件 SHA-256 一致性。
- **失败与恢复**：若源目录为空、含非法路径组件或目标集被篡改，导入/校验命令非零退出；使用原始完好字体源重新执行导入即可原子替换修复损坏集合，不影响任何环境的用户浏览数据。
