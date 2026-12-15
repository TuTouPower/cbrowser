# Task spec

## 背景

- 来源：t0402 Round 2 双评审 minor findings（`t0402_test_f0006`–`f0008`、`t0402_code_f0013`），按处置规则转旁支草稿，不在 t0402 改已过审代码。
- 内容：① Node stub DOM 补场景—禁用/隐藏 stop 钮、`opacity:0` 报错横幅被 `_visible` 过滤、`source-footnote` 剥离；② `_JS_ACCOUNT_PROBE`/`_JS_UPLOAD_PREVIEW`/`_JS_HYDRATION_STATE`/`_JS_PLUS_MENU_ITEMS` 四探针补 Node 真实执行场景（或记录接受实机覆盖的决策）；③ `reply` 错误态断言收紧为具体 `error_code == "generation_failed"`；④ 在仓内落可复算的复杂度工具与阈值（如 ruff C901 配置进 pyproject 并纳入检查），消除 reviewer 近似口径与仓库自述不一致；⑤ 视工具结果拆分 CC≥15 函数（download/reply/create-image 等）。当前背景：t0402 已以 settled 水合、DOM hints 与四模块拆分覆盖主路径，四探针选择器层回归目前仅实机可检出。
