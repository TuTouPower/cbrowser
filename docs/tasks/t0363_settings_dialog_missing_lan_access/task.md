# Task spec

## 背景

- 现象：桌面端设置里找不到新增的「允许局域网访问」开关（`262e68e3` 宣称新增）。预期桌面端打开设置即可开关 `allow_lan_access`（默认开启，重启生效）；实际桌面端检查当前构建 bundle 与运行后端均含该功能（capabilities `runtime_mode=desktop`、bundle JS 含 `lanAccessToggleLabel`），但用户界面无入口。
- 影响：桌面端用户无法关闭/确认局域网访问，只能改后端状态文件或保持默认开启；同类位点已扫：`LanAccessSettingsSection` 全仓仅 `SettingsPage.tsx` 一处引用，无其他渲染点。
- 根因：产品缺陷（双设置表面漂移）。`262e68e3` 仅在 `SettingsPage.tsx:154-161` 以 `capabilities.isDesktop` 门控新增 LAN 区块；但实际设置入口自 t074 起为侧栏弹窗 `SettingsDialog`（`AppLayout.tsx:332`），`/settings` 路由重定向首页（`router.tsx:100-110`），`SettingsPage` 不可达。`SettingsDialog` 的桌面分支仅渲染 IP 防护等级与桌面网络说明，未同步 LAN 开关。已验证：运行中后端 capabilities 返回 `runtime_mode=desktop`，当前 bundle 含 LAN 字符串，排除后端/构建未包含因素。
- 测试缺口：`LanAccessSettingsSection.test.tsx` 只测组件本身；`t0349_desktop_settings.test.tsx` 渲染 `SettingsDialog` 但只断言 IP 防护徽标，未断言 LAN 开关出现。补测：在 `t0349_desktop_settings.test.tsx` 的 stub 补 `settings.get/update` 后断言弹窗内 `settings-lan-access` 开关存在且切换调用 `allow_lan_access`；前端门禁全量回归。
- 线索：无（静态代码路径确认 + 运行中后端 capabilities/bundle 字符串核查）
