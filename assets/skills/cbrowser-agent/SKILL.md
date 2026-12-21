---
name: cbrowser-agent
description: 操控 cbrowser 隐私浏览器管理系统与沙箱内的 CloakBrowser 反指纹浏览器。支持查询/创建/配置/启停隐私环境（Profile）、管理与探测代理出口、签发 cbat_ 令牌、宿主机与隔离沙箱文件互传（/exchange）、将本机 Google Chrome 数据导入指定容器环境，以及通过受控 CDP 隧道执行页面导航、DOM/无障碍树快照（snapshot/ref）、点击输入、按键、JS 提取、弹窗应答、截图与人机协同，并内置常用网站（抖音、vcc.agency、flower.yt、闲鱼、淘宝、京东、推特 X、知乎、哔哩哔哩、YouTube、Linux.do、V2EX、Reddit、Google Flow、Google Gemini、Claude）操作实战手册（sites/）与 16 个固化站点适配器命令（`cbrowser-agent site`）。涉及 cbrowser、多身份隐私浏览器自动化或上述站点操作时使用。
---

# cbrowser 与隐私浏览器操控指南（`cbrowser-agent`）

通过宿主统一 CLI `cbrowser-agent` 同时操控两层能力：

1. **操控 `cbrowser` 管理系统（控制面）**：管理多身份隔离环境（Profile）、代理池与出口探测、沙箱启停、实时桌面截图、`cbat_` 自动化令牌，以及宿主机与只读容器沙箱之间的 `/exchange` 文件上传下载。
2. **操控沙箱内的隐私浏览器（数据面）**：经 `cbat_` 鉴权与反指纹过滤保护的 `WS /api/v1/automation/profiles/{profileId}/cdp` 隧道驱动 CloakBrowser 执行页面动作——**严禁直接拼裸 CDP 端口、严禁用 Playwright 直连浏览器、严禁覆盖浏览器指纹域**。

## 0. 运行前自检

首次调用或升级后，先执行内置自检确认 CLI 版本与子命令可用：

```bash
cbrowser-agent skill
```

- 若全局 `cbrowser-agent` 尚未安装或版本滞后（缺少 `profiles` / `run` / `skill` 子命令），在 `cbrowser` 仓库根目录执行 `uv tool install --reinstall --editable .` 更新，或直接以 `PYTHONPATH=<cbrowser_repo>/src/backend python3 -m cbrowser.agent_executor.cli` 调用。

______________________________________________________________________

## 1. 服务连接与凭据边界

- **控制面地址**：环境变量 `CBROWSER_BASE_URL`，默认 `http://127.0.0.1:56661`。
- **控制面管理员鉴权**（供 `status`、`profiles`、`proxies`、`tokens`、`artifacts` 使用）：
    - CLI 自动将登录后获取的 `cbrowser_session` 与 `csrf_token` 以 `0600` 原子写入 `~/.cache/cbrowser/admin_session.json`，并在写请求中自动附带同源 `Origin` 与 `X-CSRF-Token`。
    - 会话未缓存或过期时，按顺序读取管理员口令：`--password-file <path>` -> `$CBROWSER_ADMIN_PASSWORD_FILE` -> `$CBROWSER_PASSWORD` -> 当前目录 `./config/deploy/secrets/admin_password`。
- **浏览器自动化令牌（`cbat_`）**（供 `run` 驱动隐私浏览器使用）：
    - 首次在本机签发并落盘（`0600` 原子写，明文不打印到终端或日志）：
        ```bash
        cbrowser-agent tokens issue --name agent --save-to ~/.config/cbrowser/agent_token
        ```
    - `cbrowser-agent run` 按顺序读取令牌：`--token-file <path>` -> `$CBROWSER_AGENT_TOKEN` -> `$CBROWSER_TOKEN_FILE`（默认 `~/.config/cbrowser/agent_token`）。**禁止通过命令行明文参数传递令牌，禁止把令牌或 Cookie 写入动作程序或日志。**

______________________________________________________________________

## 2. 怎么操控 `cbrowser`（控制面管理）

所有 `<profile>` 参数统一支持三种定位方式：**`profile_id`（`prf_...`）**、**展示序号（`#1` 或 `1`）**、或**唯一环境名称（如 `"US-Account-01"`）**。所有控制面子命令均在 `stdout` 输出结构化 JSON（`{"ok": true, "data": ...}`）。

### 2.1 服务状态与隐私环境管理（`status` / `profiles`）

> **多身份隔离原则**：每个 Profile 拥有独立的用户目录、CloakBrowser 硬件/系统指纹、内核级 `nftables` 代理出站围栏与确定性时区。不同平台账号或不同地区身份必须使用各自独立的 Profile，操作前先用 `profiles list` 或 `profiles get` 核对目标环境的代理与状态，禁止跨身份混用。

```bash
# 查看服务健康、运行中环境数与宿主机资源快照
cbrowser-agent status

# 列出环境（可按状态 running_exact / stopped / sleeping 或名称筛选）
cbrowser-agent profiles list
cbrowser-agent profiles list --status running_exact --search "US"

# 查看单个环境的完整配置、生效时区、运行实例与自动化端点
cbrowser-agent profiles get "#1"

# 创建新的隔离隐私环境（--os 可选 windows/macos；--timezone auto 自动跟随代理出口国家）
cbrowser-agent profiles create \
    --name "US-Shop-01" \
    --proxy prx_xxx \
    --os windows \
    --locale en-US \
    --timezone auto

# 修改环境配置（解绑代理传 --proxy none）
cbrowser-agent profiles update "US-Shop-01" --proxy prx_yyy --disable-idle-sleep true

# 启动 / 平滑停止 / 重启环境沙箱
cbrowser-agent profiles start "US-Shop-01"
cbrowser-agent profiles restart "US-Shop-01"
cbrowser-agent profiles stop "US-Shop-01"

# 删除环境及其隔离存储（破坏性操作，仅在用户明确授权时执行）
cbrowser-agent profiles delete "US-Shop-01"
```

### 2.2 代理池管理与出口探测（`proxies`）

绑定代理的环境在容器内核层执行 `nftables` 双栈 `DROP` 出站封锁（仅放行代理端点，杜绝真实 IP 泄漏），宿主机回环代理（`127.0.0.1` / `localhost`）由控制面自动映射至容器可达网关。

```bash
# 列出代理及最近一次测速延迟、出口国家/城市
cbrowser-agent proxies list --sort latency

# 新增代理（支持 http / https / socks5）
cbrowser-agent proxies add --name "US-ISP-01" --url "socks5://user:pass@198.51.100.10:1080"

# 触发出口连通性、GeoIP 国家时区与延迟探测
cbrowser-agent proxies probe --all
cbrowser-agent proxies probe prx_xxx --wait 15

# 删除未被环境引用的代理
cbrowser-agent proxies delete prx_xxx
```

### 2.3 宿主机与隔离沙箱文件互传（`artifacts`）

隐私浏览器运行在**只读根文件系统的 Docker 沙箱容器**内，无法直接访问宿主机磁盘路径：

- **向网页上传文件**：先执行 `artifacts push` 将宿主机文件推入该环境的上传交换区，读取返回的 `sandbox_path`（固定形如 `/exchange/uploads/<filename>`），再将该路径传给浏览器动作步骤 `set_input_files`。
- **获取浏览器下载文件**：沙箱内浏览器默认下载目录固定为 `/exchange/downloads/`，新完成的下载作为待投递临时项由 `artifacts list` 一并列出（仅 `state=pending`，`pending_download=true`）；`artifacts pull` 会原子领取、读取并确认删除该临时项。若同时打开已登录管理页面，宿主自动投递可能先领取/消费该项，此时 CLI 拉取返回冲突/不存在错误，不应重试覆盖。

```bash
# 1. 推送宿主机文件进沙箱上传区 -> 返回 sandbox_path: "/exchange/uploads/doc.pdf"
cbrowser-agent artifacts push "US-Shop-01" ./doc.pdf

# 2. 对账并列出该环境全部上传/下载交换文件
cbrowser-agent artifacts list "US-Shop-01"

# 3. 按文件名或 artifact_id 将沙箱下载产物拉回宿主机
cbrowser-agent artifacts pull "US-Shop-01" invoice.pdf --out /tmp/invoice.pdf
```

### 2.4 本地 Chrome 只读发现与受控迁移导入（`cbrowser-agent chrome-import`）

当需要把本机 Google Chrome 的登录态与常用数据搬进**某个已停止的容器环境**或新建环境时，统一使用 `cbrowser-agent chrome-import`（亦保留 `scripts/import_chrome_to_container.py` 作为兼容转发别名；独立离线入口为 `python3 -m cbrowser.chrome_exporter`）：强制仅投递至回环 `127.0.0.1:56662` 导入端口；未显式 `--confirm-keychain` 不读取钥匙串；密码项需额外 `--include-passwords --confirm-passwords`；内置组合校验前置、按 `prf_`/`#N`/唯一名称解析目标并预检 `stopped`、默认凭据文件登录与作业终态等待。**不得**再手工拼令牌或自写解密逻辑。

```bash
# 1) 只读发现本机 Chrome 配置（不触碰钥匙串）
cbrowser-agent chrome-import discover --json

# 2) 导入指定已停止环境（支持 prf_ id、#展示编号 或唯一环境名称；cookies 需 --confirm-keychain）
cbrowser-agent chrome-import export \
  --profile "Default" --env "US-Shop-01" --confirm-keychain

# 3) 新建环境并导入（必须二选一：--direct-egress-confirmed 或 --proxy-id）
cbrowser-agent chrome-import export \
  --profile "Default" --target new --name "Chrome-Default" \
  --direct-egress-confirmed --confirm-keychain

# 4) 只快照/校验不投递（不读钥匙串时加 --no-cookies）
cbrowser-agent chrome-import export \
  --profile "Default" --env "US-Shop-01" --no-cookies --dry-run
```

调用契约：

- 默认数据类型：cookies、localStorage、IndexedDB、书签、少量偏好；历史与保存密码默认关闭，分别需 `--include-history`、`--include-passwords --confirm-passwords`（密码另需 `--confirm-keychain`）。不支持：passkey、扩展及扩展存储、打开的标签页/标签组、同步数据、企业策略、缓存、Service Worker/CacheStorage。
- 传 `--env` / `--profile-id` 时自动按 `--target existing` 处理，环境必须处于 `stopped` 态（按名称或 `#N` 解析时前置拦截 `target_not_stopped`）；重名报 `ambiguous_target` 改用 `prf_` id。用 `--import-token-file` + `prf_` id 时跳过控制面预检，服务端引擎仍强制校验。
- 口令只经文件（`--password-file`，缺省 `$CBROWSER_ADMIN_PASSWORD_FILE` 或 `./config/deploy/secrets/admin_password`）或 `--import-token-file` 传入，禁止命令行明文传口令/令牌；所有回环 API 调用强制直连（忽略环境代理）。
- Chrome 运行中持锁时按 `db_locked`/`snapshot_inconsistent` 失败并提示关闭 Chrome，不得重试绕过；`key_denied` 表示钥匙串未确认/被拒。未显式确认前 CLI 在触碰快照/钥匙串前即以 `invalid_args` 失败。
- CLI 输出 JSON：含 exporter 每类型计数与提交响应；默认等待作业终态（`complete`/`partial`/`failed`，`--wait-timeout` 可调，`--no-wait` 跳过）。退出码 0=提交成功（含 partial 报告）、1=提交/作业失败、2=校验或导出错误。导入不保证第三方账号免验证，验证码/2FA 仍按第 3 节停手交人。

______________________________________________________________________

## 3. 怎么操控隐私浏览器（页面自动化执行）

对目标环境内的 CloakBrowser 执行网页交互时，统一使用 `cbrowser-agent run --profile <profile>` 从 `stdin`（或 `--program-file`）传入顶层含 `"version": 1` 的 JSON 动作程序：

- **自动唤醒与会话绑定**：CLI 自动通过 `POST /api/v1/automation/profiles/{selector}/session` 唤醒未启动或已休眠的环境，获取实时 `runtime_instance_id` 与受控 CDP WebSocket 地址，并在活跃期间挂起空闲自动休眠。
- **跨调用状态保持**：每次 CLI 调用是独立短进程，但快照元素引用（`f<frame>e<seq>`）、页面所有权账本与当前激活标签页（`active_target_id`）自动保存在 `~/.cache/cbrowser/agent-executor/<profile>_<runtime>.json`（`0600` 原子写），支持「第一次调用开页拍快照 -> 查看输出选定 `ref` -> 第二次调用点击输入」。

### 3.1 标准多步闭环示例

```bash
# 第一步：打开受管新标签页（或用 targets + adopt 接管已有页），等待加载并获取无障碍/DOM 快照
cbrowser-agent run --profile "US-Shop-01" <<'EOF'
{
  "version": 1,
  "steps": [
    {"action": "new_page", "url": "https://example.com"},
    {"action": "wait_for", "expression": "document.readyState === 'complete'", "timeoutMs": 15000},
    {"action": "snapshot"}
  ]
}
EOF

# 第二步：基于上一步快照返回的 ref（如 f0e1、f0e2）执行输入、按键、点击、数据提取或页面截图
# 同一会话内已 new_page / adopt 后可省略 targetId（默认作用于当前激活受管页）
cbrowser-agent run --profile "US-Shop-01" <<'EOF'
{
  "version": 1,
  "steps": [
    {"action": "input", "ref": "f0e1", "text": "privacy browser"},
    {"action": "press_key", "key": "Enter"},
    {"action": "wait_for", "expression": "document.readyState === 'complete'", "timeoutMs": 15000},
    {"action": "extract", "expression": "({title: document.title, url: location.href})"},
    {"action": "screenshot", "path": "/tmp/result_page.png"}
  ]
}
EOF

# 第三步：任务正常完成后显式清理本次 Agent 新建的标签页（保留用户原有页与最后一页）
cbrowser-agent run --profile "US-Shop-01" <<'EOF'
{"version": 1, "steps": [{"action": "cleanup"}]}
EOF
```

### 3.2 动作步骤全表（`"version": 1`）

除 `targets`、`new_page`、`adopt`、`wait_for_target_count`、`cleanup` 外，所有页面级步骤均支持显式传 `"targetId": "<id>"`、传 `"targetId": "@active"`，或在同一会话执行过 `new_page` / `adopt` 后直接省略 `targetId`：

|动作 `action`|必填/可选字段|行为与返回结果|
|---|---|---|
|`targets`|无|列出当前全部标签页（`target_id`, `url`, `title`, `origin`, `manageable`, `cleanable`, `active`）|
|`new_page`|可选 `url`|新建受管标签页（`origin="agent"`, `cleanable=true`）并设为当前激活页，返回 `{"target_id": ...}`|
|`adopt`|`targetId`|接管已存在的用户标签页并设为激活页（授予操作权，**不授予关闭权** `cleanable=false`）|
|`navigate`|`url`，可选 `targetId`|导航目标标签页至指定 URL|
|`snapshot`|可选 `targetId`|穿透采集 Frame 树 + DOM + 无障碍树，生成按 Frame 隔离的元素引用（如 `f0e0`、`f1e3`）|
|`click`|`ref`，可选 `targetId`|逐项核验 `ref` 存活后滚动入视口并派发真实 CDP 鼠标点击；若点击触发 JS 模态弹窗则立即返回 `{"dialog": ...}`（不死锁）|
|`input`|`ref`, `text`，可选 `targetId`|核验 `ref` 存活后聚焦节点并经 `Input.insertText` 注入文本（支持中英文与任意 Unicode）|
|`press_key`|`key`，可选 `ref`, `targetId`|可选先聚焦 `ref`，随后派发真实 `keyDown`/`keyUp`（支持 `Enter`、`Tab`、`Escape`、`Backspace`、`Delete`、`Space`、`ArrowUp/Down/Left/Right`、`Home/End`、`PageUp/Down` 及单字符）|
|`wait_for`|`expression`，可选 `timeoutMs`（默认 `10000`）, `targetId`|轮询执行 JS 表达式直至返回真值，超时报 `step_timeout`|
|`extract`|`expression`，可选 `targetId`|在页面求值 JS（支持 Promise，`returnByValue: true`），返回 `{"value": ...}`|
|`screenshot`|`path`，可选 `fullPage`（默认 `false`）, `targetId`|截取当前标签页 PNG 并保存至宿主机 `path`，返回 `{"path": ..., "bytes": ...}`|
|`set_input_files`|`ref`, `files`（数组），可选 `targetId`|向 `<input type="file">` 注入沙箱内文件路径（须先用 `cbrowser-agent artifacts push` 上传，传 `/exchange/uploads/...`）|
|`dialog_wait`|可选 `timeoutMs`, `targetId`|等待页面出现 JS `alert` / `confirm` / `prompt` / `beforeunload` 弹窗|
|`dialog_answer`|可选 `answer`（`"accept"` / `"dismiss"`）, `promptText`, `targetId`|显式应答当前打开的 JS 弹窗；CLI 绝不自动确认弹窗|
|`permission`|`kind`，可选 `targetId`|针对摄像头/麦克风/通知等浏览器原生权限提示，固定返回需真人介入的结构化回执|
|`wait_for_target_count`|`count`，可选 `timeoutMs`|等待浏览器存活页面标签数达到至少 `count`（用于等待新窗口弹出）|
|`cleanup`|无|关闭本次会话创建且可清理的标签页；若全部页面均为可清理页，自动保留最新一页并返回 `last_tab_protected`|

### 3.3 错误码与恢复规则

- **`ref_stale`**：页面发生了导航、DOM 替换或跨实例失效。**必须重新执行 `snapshot` 获取新 `ref`**，严禁原样重试旧 `ref` 或猜测相邻编号。
- **`tunnel_rejected`**：发送了违反反指纹或沙箱安全的受限 CDP 命令，检查动作逻辑，不要绕过隧道。
- **`control_revoked`**：`cbat_` 令牌无效/已吊销，或 `Host`/`Origin` 被防重绑定围栏拦截；通过 `cbrowser-agent tokens list` / `issue` 核对凭据。
- **失败自动清理与正常续用**：动作程序执行报错或超时取消时，CLI 自动执行 fail-safe 清理关闭本次新建的半成品受管页；动作程序成功退出时默认保留受管页供下一步调用继续操作，整个任务收尾时再显式执行 `cleanup`。

### 3.4 固化站点命令（`site` 子命令，优先使用）

已固化站点一律优先用确定性站点命令，不要再手工拼 `run` 动作程序摸索同源接口：

```bash
cbrowser-agent site list                              # 列出全部已注册站点（含别名与网络策略）
cbrowser-agent site info <site>                       # 查看单个站点能力元数据
cbrowser-agent site schema [site]                     # 查看动作参数 schema（不带站点名列全部）
cbrowser-agent site <site> <action> --profile <selector> [--confirm] [动作参数...]
```

- **强制显式 `--profile`**：所有站点动作都必须显式传 `--profile <selector>`（支持 `prf_...`、`#<展示序号>` 或唯一环境名）；缺失返回 `profile_required`，框架永不从本地配置猜测环境。
- **默认 JSON 信封**：成功输出 `{"ok": true, "data": ...}`，失败输出 `{"ok": false, "error": {"code", "message", "details"?}}` 并以非零码退出；先用 `site schema <site>` 查参数再调用，未知参数不要猜。
- **确认与网络策略门禁**：不可逆写/公开发布动作未传 `--confirm`（发布类另需 `--publish`）返回 `confirmation_required`；执行前按站点 `network_policy` 预检环境代理绑定，不匹配返回 `network_policy_mismatch`（仅显式 `--allow-network-policy-mismatch` 放行）。
- **单 Profile 串行与多标签并发**：默认站点同环境并发调用由串行锁拒绝（`profile_lock_conflict`），勿并发重试；声明 `concurrent_sessions` 的站点（如 `gemini`、`claude`）以共享级 Profile 锁 + 短临界区 UI 锁支持同 Profile 多标签并发会话（`--new-tab` / `--target`），但与非并发站点之间仍保持互斥。
- **外部适配器覆写**：临时新版站点适配器可经 `--adapter-dir <path>` 或 `CBROWSER_SITE_ADAPTER_DIR` 从系统临时目录加载并覆写同名内置版（见 §5.4 兜底闭环），加载失败返回 `adapter_load_failed` 且不改仓库文件。
- **已固化 16 站索引**（子文档路径与网络要求以 §5.3 表为准）：`douyin`、`bilibili`、`zhihu`、`xianyu`、`taobao`、`jd`（国内直连）；`twitter`、`youtube`、`linux_do`、`v2ex`、`reddit`、`vcc`（别名 `vcc_agency`）、`flower`（别名 `flower_yt`）、`flow`（别名 `google_flow`，Google Flow 图像/视频生成）、`gemini`（别名 `google_gemini`，Google Gemini 网页对话与图文生成）、`claude`（别名 `claude_ai`、`anthropic_claude`，Claude 网页对话、思考强度切换、图文/文件上传与 Files 下载）（海外代理）。
- 固化命令未覆盖的站点或命令异常时，才按 §5.4 临时目录兜底流程处理；页面级手工操作经验见 `sites/<site>.md` 子文档。

______________________________________________________________________

## 4. 隐私反指纹与人机协同红线

1. **严禁破坏 CloakBrowser 反指纹一致性**：
    - 禁止使用 Playwright / Puppeteer 直连沙箱端口，禁止向页面注入全局自动化探测变量。
    - 服务端 `CdpTunnelFilter` 强制拦截 `Browser.close`、`Browser.setDownloadBehavior`、`Page.setDownloadBehavior`、`Emulation.set*` 全族、`Network.emulateNetworkConditions` 与 `Network.setUserAgentOverride`；任何企图在协议层篡改 UA、视口、时区、地理位置或下载路径的操作都会被拒绝——如需调整环境身份参数，必须通过 `cbrowser-agent profiles update` 修改环境配置并 `restart`。
2. **验证码、二次验证与原生权限的人机无缝协同**：
    - 严禁尝试自动破解、点击绕过任何 CAPTCHA / Turnstile / 人机验证挑战。
    - `cbrowser` 工作台支持多端无租约同时接入同一沙箱画面。遇到验证码、登录 2FA 或原生权限弹窗时，**立即停止后续自动动作**，告知用户在宿主机 Chrome 打开 `http://127.0.0.1:56661/session/<profile_id>` 直接完成人工操作，待用户确认后再继续执行 `snapshot` 与后续步骤。
3. **业务数据保管责任**：
    - CLI 自动对 `cbat_` 令牌执行输出脱敏，但通过 `extract` 或 `screenshot` 主动读取的网页正文、账号信息与截图属于调用方业务数据，调用方须自行脱敏并妥善清理 `/tmp` 下的临时产物。

______________________________________________________________________

## 5. 常用网站操作实战经验与自动登录联动

操作以下站点前，先按需读取同目录下对应 `sites/<site>.md` 子文档，遵循其中的同源接口、DOM 选择器与防风控边界。**优先使用 §3.4 固化站点命令**完成任务；子文档中的手工操作只作固化命令未覆盖时的兜底与排障参考。

### 5.1 通用实战避坑清单（高频必防）

1. **`new_page` 后 `wait_for` 避开 `about:blank` 假阳性**：新建标签页瞬间 URL 为 `about:blank` 且 `document.readyState === 'complete'` 立即为真，必须同时校验域名：
    ```json
    {"action": "wait_for", "expression": "location.hostname.includes('example.com') && document.readyState === 'complete'", "timeoutMs": 15000}
    ```
2. **Cloudflare 5 秒盾 / 自动跳转等待**：严禁在 `extract` 内 `setTimeout` 硬等（页面自动跳转会销毁执行上下文报 `Inspected target navigated or closed` 并触发失败自动清理）；一律用 `wait_for` 轮询脱离 CF 标题：
    ```json
    {"action": "wait_for", "expression": "location.hostname.includes('linux.do') && document.readyState === 'complete' && !/just a moment|attention required/i.test(document.title)", "timeoutMs": 20000}
    ```
3. **`extract` 必须 `try/catch` 包裹返回结构化对象**：避免网络抖动或 DOM 异常抛错触发 `cbrowser-agent run` 的 fail-safe 自动清理关掉正在操作的受管标签页。
4. **弹窗 / 新窗口触发必须走真实 CDP `click`**：客服窗口、OAuth 弹窗等由 `window.open()` 唤起的动作，在 `extract` 中调用 `el.click()` 会因缺少真实用户手势被拦截；须先 `snapshot` 取 `ref` 再执行 CDP `click`，配合 `targets` / `wait_for_target_count` 捕获新标签页。
5. **同源签名免逆向与大整数 ID 防截断**：抖音（`a_bogus`/`msToken`）、闲鱼（`window.lib.mtop.request`）、推特（从页面 bundle 动态抠 `queryId`）、知乎/Linux.do/VCC 均优先在已登录同源页内执行 `extract` 请求，禁止外部硬造签名；知乎/抖音 16+ 位长整数 ID 须在 `JSON.parse` 前用正则转字符串防精度丢失。
6. **国内外代理严格隔离**：国内站点（抖音、B站、知乎、闲鱼、淘宝、京东）必须使用国内直连环境；海外站点（`vcc.agency`、`flower.yt`、X、YouTube、Linux.do、V2EX、Reddit、Google Flow、Google Gemini、Claude）使用绑定海外代理的环境（临时切代理后务必执行 `profiles restart`，任务完成后按需还原配置，切勿在挂海外代理时刷新国内站标签页）。
7. **风控零容忍熔断**：一旦出现滑块、图形验证码、Turnstile 人工勾选、账号安全拦截（如抖音「为保护账号安全」、淘宝 `punish`/`baxia`、京东 `risk_handler`）、429 限流或二次登录墙，**立即停止该站点所有自动动作与重试**，切人机协同由用户在 `http://127.0.0.1:56661/session/<profile_id>` 处理。

### 5.2 自动登录联动（`oms`：`bitwarden-vault` + `kkmail-skill`）

遇到登录态易过期站点（如 `flower.yt`、`vcc.agency` 等）需自动重登时：

1. **取凭据（零明文落盘、零终端回显）**：经 `oms` 调度 `bitwarden-vault`，先校验 `bw status` 为 `unlocked`（若 `locked` 则提示用户在终端自行解锁，严禁 Agent 索取主密码），再用 `jq` 将 `bw get username` / `bw get password` / `bw get totp` 直接通过 stdin 管道注入 `cbrowser-agent run` 的 `input` 步骤，执行完立即 `unset` 临时变量。
2. **邮箱验证码**：触发邮件验证或两步验证时，经 `oms` 调度 `kkmail-skill` 同步收件箱并检索最新验证码邮件，提取验证码填入页面。
3. **人机验证交接**：若登录页包含人工 Turnstile（如 `vcc.agency`）或图形验证码（如 V2EX），停手交用户在工作台完成验证后再接续。

### 5.3 常用站点经验索引（按需读取）

|站点|文档路径|网络要求|核心覆盖能力|
|---|---|---|---|
|**抖音**|`sites/douyin.md`|国内直连|自媒体全链路：搜索视频/用户、作品详情与深层指标、点赞、评论与私信回复、草稿箱与上传发布作品|
|**VCC 虚拟卡**|`sites/vcc_agency.md`|海外代理|过期检测与自动重登（Bitwarden/kkmail/Turnstile）、账户余额 API、名下信用卡列表与单卡余额、订单/消费历史|
|**FlowerCloud**|`sites/flower_yt.md`|海外代理|CF 等待、WHMCS 过期检测与 Bitwarden 自动登录、有效套餐有效期与实时流量额度查询|
|**闲鱼**|`sites/xianyu.md`|国内直连|MTOP SDK 搜索/详情、商品「聊一聊」定位、`/im` 客服/卖家消息读写与后置确认|
|**淘宝 / 天猫**|`sites/taobao.md`|国内直连|先首页再页内跳转反风控原则、搜索/详情/评价、网页版客服窗口读写与 `baxia`/`punish` 熔断|
|**京东**|`sites/jd.md`|国内直连|搜索/详情/价格与图文 API、CDP 点击拉起 `jdcs.jd.com` 咚咚客服与二次登录门禁处理|
|**推特 / X**|`sites/twitter.md`|海外代理|搜人、搜推文、动态抠 `queryId` 提取视频最高码率 MP4 与原图 `?name=orig` 并下载、发推/回复 UI 流程|
|**知乎**|`sites/zhihu.md`|国内直连|搜索/热榜/问题回答/评论 v5、64 位大整数 ID 防截断、专栏写文章/写回答/评论发布|
|**哔哩哔哩**|`sites/bilibili.md`|国内直连|与 `yt-dlp` 分工边界（下载交 `yt-dlp`）、WBI 签名避坑、搜索/热榜/动态/历史/评论/字幕/AI 总结（不含发评论点赞）|
|**YouTube**|`sites/youtube.md`|海外代理|与 `yt-dlp` 分工边界（下载交 `yt-dlp`）、登录态推荐/订阅/历史/条件搜索/带 `pot=` 字幕截获（不含发评论点赞）|
|**Linux.do**|`sites/linux_do.md`|海外代理|CF `wait_for` 姿势、Discourse JSON API 搜索/热帖/Markdown 原文、发帖与回帖（`POST /posts.json` + CSRF）|
|**V2EX**|`sites/v2ex.md`|海外代理|CF 挑战熔断、公开 JSON API、外部检索配合、`once` Token 机制下的发帖/回帖/签到|
|**Reddit**|`sites/reddit.md`|海外代理|站内搜索、帖子详情与评论树、发帖草稿、顶层评论和楼中楼回复草稿|
|**Google Flow**|`sites/flow.md`|海外代理|模型枚举与账号状态、项目 CRUD 与默认项目、文生图/图生图、首帧图生视频（含费用上限预检）、1080p 放大、资产下载找回与三态扣费回执|
|**Google Gemini**|`sites/gemini.md`|海外代理|登录与模式/思考程度枚举、多标签并发（`tabs`/`close-tab`/`--target`/`--new-tab`）、新建/切换/删除对话、流式四态诊断、文本问答与多图上传识别、AI 生图与官方按钮原图下载|
|**Claude**|`sites/claude.md`|海外代理|登录与套餐/模型/Effort 思考强度枚举与锁定判定、多标签并发（`tabs`/`close-tab`/`--target`/`--new-tab`）、新建/无痕/切换/重命名/置顶/删除对话、流式四态与停止生成、发消息/发图片/传文件及会话 `Files`/Artifact 下载|

### 5.4 临时目录先执行再汇报（故障兜底闭环）

发现任何固化脚本/CLI 有问题，或发现本 Skill 指引存在错误/遗漏时，**严禁直接原地改仓库生产脚本或半途放弃任务**。必须先在系统临时目录完成当前任务，执行结束后再统一向用户汇报：

1. **建临时目录**：用 `mktemp -d` 创建系统临时工作区（如 `/tmp/tmp.XXXXXX`，macOS 可用系统临时目录），临时脚本/临时 Skill/探针程序一律只写该目录，不写仓库工作区。
2. **写新版并先跑通**：在临时目录编写修正版脚本或临时 Skill 完成当前任务；站点适配器类问题优先写临时适配器模块并经 `--adapter-dir <临时目录>` 覆写验证（见 §3.4），不要改仓库内适配器源码。macOS 无 CDP 骨架时，先在临时目录最小验证（凭据/选择器/接口形状），再实机执行。
3. **完成当前任务**：用临时产物把用户当前任务完整跑完并拿到可核验结果（页面状态、回执、落盘文件等），中途失败先修临时版重试，勿回头改仓库版。
4. **事后汇报**：任务结束后统一向用户报告：原脚本/Skill 的具体问题（文件、现象、根因证据）、已验证的修复方案（临时产物路径与关键改动）、以及是否建议合入仓库正式修复。未经用户确认不要把临时产物直接写入仓库生产路径。

### 5.5 站点经验沉淀工作流

将有价值的网站实战经验沉淀为固化站点适配器时，按以下分步工作流执行（缺任一步不得宣布固化完成）：

1. **探路验证**：在已登录页面用 `run` 程序做只读与轻量写探针，摸清真实路由、接口/DOM 结构、模型与参数上限、计费/下载机制；结论沉淀到 `docs/findings/`（一条目一文件）与 `docs/spikes/` 探针报告，未核实契约显式标记，不猜测。
2. **复用价值与去硬编码审查**：判断经验是否值得固化（重复使用、确定性强、手工易错），剔除一切个人环境名、固定 Profile/代理、账号与本机路径——固化命令只认调用方显式传入的 `--profile`/参数。
3. **契约设计**：设计 CLI 动作面与门禁——显式 `--profile`、默认 JSON 信封、`--confirm`/`--publish` 确认、网络策略预检、串行锁、错误码与三态扣费/状态回执、风控熔断与「已提交不确定绝不自动重试」；提示词等用户输入原样透传，禁止改写。
4. **实现与验证**：编写适配器模块与单元测试（参数门禁、四类错误、状态机、原样透传、去硬编码），在指定测试环境完成实机端到端验收（每步生成类动作只执行一次并留脱敏证据），运行全量门禁。
5. **同步与清理**：同步更新 `docs/specs/<slug>.md` 站点条目、`SKILL.md` 索引与 `sites/<site>.md` 子文档（注明固化命令优先、手工流程仅兜底），清理临时目录脚本与探针产物，确认仓库无个人环境残留后单提交收尾。
