# Task spec

## 背景

- 来源：用户提出（2026-12-31，针对 BHND 环境经局域网明文 HTTP 访问时远端复制无法写入 Mac 剪贴板的排查结论）
- 内容：当会话处于 `seamless` 剪贴板同步模式、远端复制文本已回传但写入宿主机剪贴板失败（非安全上下文、剪贴板权限拒绝或写入/兜底复制均失败）时，在 C Browser 应用内显示 3 秒自动消失的 Toast 提示并说明原因与改用 `127.0.0.1`/HTTPS 的指引；普通 `isolated` 模式或失焦窗格不提示。
- 背景补充：现状 `NativeSurfaceCanvas` 的 `writeHostClipboardText` 在不满足 `canSyncToHost()`（如 `window.isSecureContext=false`）时静默跳过，用户无感知；用户已确认采用 3 秒应用内 Toast，而非阻塞弹窗。现有通用 `Toast` 默认 4 秒，需支持 3 秒时长或等价的会话级提示；该行为覆盖 t0126 中“非安全上下文静默无提示”的旧约定（仅限剪贴板同步失败场景），立项时需同步修订对应 spec、蓝图与测试断言。
