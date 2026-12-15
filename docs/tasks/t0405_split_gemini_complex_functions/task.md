# Task spec

## 背景

- 来源：t0404 执行范围外拆分（用户确认另立草稿）；上游 t0402 Round 2 `t0402_code_f0013`（minor）与 t0404 落仓的 ruff C901 基线。
- 内容：按职责继续拆分 Gemini 四模块中近似 McCabe 口径 CC≥15 的函数（`download_generated_image`、`_reply`、`_create_image`、`_ensure_gemini_ready`、`delete_conversation_flow`、`_select_chat`、`_scroll_for_more_chats`、`_send`、`_send_image`），并随拆分从 `pyproject.toml` 的 per-file-ignores 中逐个移除已达标文件（当前 39 个存量豁免文件为全仓基线，不限于 Gemini）。当前背景：ruff C901（max=10）口径下 Gemini 四模块已全过，近似口径差异来自短路 `or`/三元计数；拆分须保持行为不变，由 `tests/unit/test_t0402_gemini_site_cli.py` + `test_t0402_gemini_probes_js.py` 现有断言与 US-fae 实机链路锁定，严禁为降复杂度弱化错误路径语义（如 ack 未确认、删除 settled 复检、落地校验）。
