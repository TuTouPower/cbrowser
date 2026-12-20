# Task review t0408（reviewer_focus: 通用）

- task：`t0408_fix_artifact_download_filename_encoding`
- spec：`docs/tasks/t0408_fix_artifact_download_filename_encoding/task.md`
- diff_anchor：`8db1e819e4141c3227ac8198932ef4e8de7bd6bd`
- target：`git diff 8db1e819e4141c3227ac8198932ef4e8de7bd6bd`
- round：1
- reviewed_at：2026-12-21T07:28:33+08:00

reviewed_scope: 1a96dd745dd8be96

## Findings

### t0408_gen_f0001 - 头注入防护分支未被单元测试直接触达（测试名夸大覆盖面）

- 严重度：minor
- 锚点：AC-0002（测试可信度观察，非行为缺陷）
- 位置：`tests/unit/test_t0408_artifact_download_filename.py:144`、`src/backend/cbrowser/next_core/asgi_media_routes.py:37`
- 问题：`test_artifact_download_sanitizes_control_and_quote_characters_in_header` 通过上传接口传入 `'evil"\r\nX-Injected: 1.md'`，但 `sanitize_filename` 在上传阶段已将引号、CR/LF、冒号替换为 `_` 并写入元数据，下载路径的 `meta.filename` 不含任何控制字符；因此该用例实际断言的是「已清洗文件名原样进入两条文件名参数」，`_attachment_content_disposition` 内针对 `"`、`\`、控制字符与全空白回退的分支在现有下载链路中不可达，未经直接验证。头安全性结论本身成立（存储元数据只含安全字符，且响应头为纯 ASCII），仅存在测试命名与覆盖面的轻微错位。
- 建议：可在单测中直接调用 `_attachment_content_disposition('evil"\r\nX.md')` 断言回退值与编码值合法，或将该用例改名为描述实际验证路径（上传清洗后元数据响应头安全）的名称。

## 结论

- 前轮 finding 复核（Round N≥2 才写）：无（本轮为 Round 1）
- 本轮新发现：1 条（minor）
- 未进表的提示：`_attachment_content_disposition` 的 ASCII 回退对 CJK 扩展名（如 `报告.文档`）同样替换为下划线，这是 ASCII 回退的固有语义，不构成缺陷；文档与代码改动一致，`docs/blueprint/artifacts.md` 与 `docs/specs/storage_and_artifacts.md` 已同步。
- 总体判断：修复覆盖两个下载入口，`filename` + `filename*=UTF-8''` 构造符合 RFC 5987/6266 约定，响应头纯 ASCII 且无注入风险；回归测试走真实 ASGI 路由并断言了解码结果与回退约束，真实 Chrome 黑盒证据（`.scratch/e2e_t0408/real_chrome_result.json`、`real_chrome_run.log`、`p192_real_browser.log`）与修改后的 E2E 用例一致，无 critical/important。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/unit/test_t0408_artifact_download_filename.py:83` 对 `""` 与 `/download` 两个后缀走真实 ASGI 路由，断言 `attachment`、UTF-8 charset 与 `unquote` 逐字符等于入库名；`src/backend/cbrowser/next_core/asgi_media_routes.py:66-91` 两个入口共用同一响应头构造。
- AC-0002：TICK-VALID，re_verified。同文件断言响应头每个字节 `< 0x80`、不含 `?`/CR/LF，回退值仅可打印 ASCII 且不含引号反斜线、保留扩展名，纯 ASCII 文件名回退与解码均等于原名；`asgi_media_routes.py:39-46` 的清洗逻辑与之相符。
- AC-0003：TICK-VALID，trust_prior。依赖实施侧真实 Chrome 159.0.8154.112 证据（`.scratch/e2e_t0408/real_chrome_result.json` 与 `real_chrome_run.log`：首次与刷新后重复下载的 `suggested_filename`/落盘文件名均为 `WorkBuddy入门与Harness_15阶段.md`）及 `tests/e2e/test_p192_real_browser_ui_e2e.py:346-362` 的点击下载断言，reviewer 不复跑真实浏览器 E2E。

建议合并前人工抽查 trust_prior 项

coverage = 2/3

verdict: PASS
