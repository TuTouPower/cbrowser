# Task spec

## 背景

- 现象：环境文件页上传文件后，隐私浏览器网页上传文件对话框侧边栏不显示 `Uploads` 书签，用户无法直接找到 `/exchange/uploads` 中的文件。
- 影响：所有使用 `/exchange/uploads` 上传交换的沙箱环境；文件实际存在于 `/exchange/uploads/<name>`，但 GTK3 文件选择器无法通过侧边栏书签访问。
- 根因：`GuestSandboxDaemon._launch_browser_if_configured` 为浏览器设置 `XDG_CONFIG_HOME=/tmp/.config`，GTK3 文件选择器读取 `/tmp/.config/gtk-3.0/bookmarks`；但 `write_gtk3_upload_bookmark(home_dir)` 固定写入 `<HOME>/.config/gtk-3.0/bookmarks`（`/tmp/cbrowser-home/.config/...`），路径不一致导致书签未生效。现有单测只验证返回文件内容，未覆盖 `XDG_CONFIG_HOME` 与显式配置目录。
- 测试缺口：需补充 `XDG_CONFIG_HOME` 环境变量与显式 `config_home` 写入路径测试，并用真实 `guest_daemon prepare-profile` 进程在临时 HOME/XDG_CONFIG_HOME 下验证书签落点。
- 线索：线上 `cbrowser-sandbox-0008-706758` 中 `/tmp/cbrowser-home/.config/gtk-3.0/bookmarks` 存在但 `/tmp/.config/gtk-3.0/bookmarks` 不存在；`/exchange/uploads/ai human.zip` 实际存在。
