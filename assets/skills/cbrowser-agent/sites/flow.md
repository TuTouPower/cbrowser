# Google Flow（`flow.google.com`）

图像/视频生成与项目资产管理（文生图、图生图、首帧图生视频、1080p 放大、资产找回）。数据面为不透明 `batchexecute` RPC，适配器走 Angular UI 驱动（见 `docs/findings/d0059_flow_ui_contract.md`）。通过 [cbrowser-agent](../SKILL.md) 操作沙箱内已登录 Google Flow 的环境。

> **优先路径**：先用固化站点命令 `cbrowser-agent site flow <action> --profile <selector>`（别名 `google_flow`；`cbrowser-agent site schema flow` 查参数）。所有动作强制显式 `--profile`；写动作需 `--confirm`。下文手工 `run` 操作仅作兜底与排障参考。

## 1. 环境与执行前提

- 使用已绑定海外代理且已登录 Google Flow 的环境，由调用方通过 `--profile <selector>` 显式指定；DOM 直连不可达本域。
- 生成类动作严格单 Profile 串行、单次提交：已提交但结果未知的生成返回 `submitted_outcome_unknown`，**绝不自动重试**（防重复扣费），改用 `assets-find` / `download` 找回。
- 提示词原样透传：适配器绝不改写、润色、翻译用户提示词；模型必须显式指定，回执回显菜单实际生效全名（如 `Veo 3.1 - Lite`）与三态 `charge_status`（`charged` / `not_charged` / `unknown`）。

## 2. 模型与账号

```bash
cbrowser-agent site flow models --profile <selector> [--project <id>]
cbrowser-agent site flow status --profile <selector>
cbrowser-agent site flow account --profile <selector>
cbrowser-agent site flow balance --profile <selector>
```

- `models` 双模式枚举全部可用模型（图片家族：Nano Banana 系列，含即将下线标记；视频家族：Omni / Veo 系列），每项含画幅、参考图上限、时长范围（平台无时长控件，现行视频固定约 8 秒）与平台实测来源标记。无显式/默认项目时回退到账号下第一个项目打开 composer；账号无任何项目才报错。
- `status` / `account` 只报登录可用性与账号标识。`balance`：页面（含设置与头像路径）无积分余额数字时诚实返回 `{balance: null, available: false}`，不编造数值。

## 3. 项目管理

```bash
cbrowser-agent site flow projects-list --profile <selector>
cbrowser-agent site flow projects-create --profile <selector> --confirm --name <名称>
cbrowser-agent site flow projects-rename --profile <selector> --confirm --project <id> --new-name <名称>
cbrowser-agent site flow projects-items --profile <selector> --project <id>
cbrowser-agent site flow projects-set-default --profile <selector> --confirm --project <id>
cbrowser-agent site flow projects-get-default --profile <selector>
cbrowser-agent site flow projects-delete --profile <selector> --confirm --project <id>
```

- 未传 `--project` 时读显式设置的默认项目；无默认项目直接报错，**绝不自动新建空项目**。
- `projects-delete` 先统计项目内资产数再确认：未传 `--confirm` 时拒绝并在错误 `details.asset_count` 报告计数；确认后走卡片删除对话框（确认按钮与卡片按钮同名，须点击至对话框关闭）。
- 首页项目卡按钮为 `Edit project title`（内联 `input.title-input` + `Save project title`）与 `Delete project`；首页水合滞后于 DOM 就绪，早期点击可无响应，须重试至表单/对话框实际出现。

## 4. 图像生成

```bash
cbrowser-agent site flow image --profile <selector> --confirm --prompt <提示词> --model "Nano Banana 3" --aspect 9:16 [--resolution 8K|4K|2K|highest] --project <id> [--ref-image <本地路径> ...] --out <本地路径>
```

- 文生图与带 1~12 张本地参考图的图生图共用 `image`；参考图经 `/exchange` 推入沙箱，点击 `Upload media` 前开启原生 CDP 文件选择拦截（`Page.setInterceptFileChooserDialog` → `Page.fileChooserOpened` → `DOM.setFileInputFiles(backendNodeId=...)`，不弹系统文件框且不篡改页面 JS/DOM），等待后台上传完成后自动在选择器选中并校验已挂载入 `FLOW-PROMPT-BOX` 才提交。
- 设置面板自动状态感知并锁定单出图 `x1`（Flow 默认 `x2` 会翻倍消耗积分）；画幅下拉菜单精确匹配 `menuitemradio`（如 `16:9 Widescreen` / `9:16 Stories`）。
- 输出走查看器全分辨率下载（非缩略图）：默认下载原图（`2K Original size (2K)`），传 `--resolution` / `--format`（如 `8K`、`4K`、`highest`）时按查看器菜单对应分辨率选项下载或放大后拉取落盘。

## 5. 视频生成与费用预检

```bash
cbrowser-agent site flow video --profile <selector> --confirm --prompt <提示词> --model "Veo 3.1" --aspect 9:16 --duration 4 --resolution 720p --max-cost 100 [--upscale-1080p] --start-frame <本地图> [--end-frame <本地图>] --project <id> --out <本地路径>
```

- 首帧（与可选尾帧）走设置面板 **Frames** 模式 Start/End 槽位上传（原生 CDP 文件选择拦截 + 强制验证 `FLOW-PROMPT-BOX` 挂载成功，未挂上立即以 `not_charged` 拒绝提交，严防静默退化为文生视频）；Frames 不可用时回退 Ingredients 上传。首尾帧同传时适配器强制校验时长上限 ≤ 10 秒。
- 传 `--upscale-1080p`（或在 `--params-file` 中设 `"upscale_1080p": true`）时，视频生成完成当场在当前会话内通过查看器下载 `1080p Upscaled`（0 额外积分，规避重进项目后临时 `ANqvLO...` 令牌轮换导致独立 `upscale` 找不到瓦片的问题；若菜单动画期误触 720p 会自动关闭并重试一次）。
- **费用上限预检**：提交前读取页面可见预估文案 `Generating will use N credits`；`--max-cost` 场景下预估不可见或超限即在提交前拒绝（`charge_status=not_charged`），绝不先扣费。
- 平台无时长选择控件（现行模型固定约 8 秒）：`--duration` 仅做范围校验（3~15 秒），回执回报 ffprobe 实测时长/分辨率（不可探测时为 `null` 并标 `*_verified=false`），并强制校验原生音轨（无可读音轨时以 `verification_failed` + `charged` 报错并锚定资产）。
- `video-extend`（续写）与 `video-refs`（纯参考图生视频，1~5 张）为次要能力：入口在场且后置验证通过才报成功，菜单缺失时明确返回 `unsupported_capability`。

## 6. 放大、下载与找回

```bash
cbrowser-agent site flow upscale --profile <selector> --confirm --asset-id <id> [--resolution 1080p|4K|8K|highest] --project <id> --out <本地路径>
cbrowser-agent site flow assets-list --profile <selector> --project <id>
cbrowser-agent site flow assets-find --profile <selector> --project <id> --asset-id <id>
cbrowser-agent site flow download --profile <selector> --project <id> --asset-id <id> [--format 2K|4K|8K|1080p|highest] --out <本地路径>
cbrowser-agent site flow assets-delete --profile <selector> --confirm --asset-id <id> --project <id>
```

- `upscale` 走查看器下载菜单：视频默认 `1080p Upscaled`（也可指定 `--resolution 4K`），图片默认 `highest`（按 `8K` > `4K` > `2K` 选最高可用清晰度，也可显式指定 `--resolution 4K` / `8K`）；按目标清晰度核验实测分辨率（`1080p` 短边 ≥ 1080、`4K` 长边 ≥ 3200、`8K` 长边 ≥ 6400），不足时以 `verification_failed` 报错并携带实测值，不可探测时回报 `unknown` + 未验证标记。
- `download` 只下载不生成、不二次扣费；签名过期的资产先 `assets-find` 按规范化 ID 找回再下载。视频优先取播放器签名 CDN 直链并校验魔数（指定 `--format` 时改走查看器菜单选免费清晰度，`highest` 自动跳过含 `credits` 的付费项，显式指定付费清晰度如 `4K Upscaled · 50 credits` 时以 `confirmation_required` + `not_charged` 拒绝并提示改用 `upscale --confirm`），图片走查看器浏览器下载经 `/exchange/downloads` 拉取；三路落盘前统一校验魔数（HTML 错误页不得冒充媒体）。
- 查看器下载菜单（`270p Animated GIF` / `720p Original size` / `1080p Upscaled` / `4K Upscaled · 50 credits`）在打开动画期点击可落空，须点击至菜单实际关闭；对话框动画期点击可落背板误触取消，须等动画沉降。
- 资产 ID：瓦片无 DOM id，身份取媒体 URL token 并剥离图片渲染后缀（如 `=s512-rw`）；大项目虚拟滚动下 DOM 瓦片总数恒定，因此新瓦片检测按提交前基线 ID 差集匹配并自动跳过本地上传参考图瓦片（`isUpload` / 无 `Reuse prompt`）；连续两次轮询 token 稳定后才认定。`download` / `upscale` 自动短暂轮询等待懒水合瓦片加载。

## 7. 错误分类

- `risk_rejected`：平台风控/验证码信号（含 `unusual activity` / `unusual traffic` / `captcha`），立即停手不重试。
- `safety_rejected`：内容安全策略拒绝。
- `transient_error`：临时性错误（含费用预检拒绝、下载字节非媒体）。
- `submitted_outcome_unknown`：已提交但结果未知，改用 `assets-find` / `download` 找回，严禁自动重试生成。
- 次要能力（`video-extend`、`video-refs`、`characters-*`）平台不支持时明确返回 `unsupported_capability`，不伪装成功。

## 8. 手工兜底（`run` 程序）

- composer 为 FLOW-PROMPT-BOX + ProseMirror 提示词框；模型/画幅/分辨率在 Settings 面板单选组内，模式切换须状态感知（面板打开时点触发器会关面板）。
- 隐藏 `input[type=file]` 不入 AX 快照：点击槽位/Upload 后用会话按 CSS 选择器设文件（恰一命中）；`DOM.performSearch` 被隧道拒绝，须走 `DOM.querySelectorAll`。
- 人机验证/二次登录墙立即停手，按主技能交人处理。
