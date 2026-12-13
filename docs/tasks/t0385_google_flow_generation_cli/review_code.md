# Task review t0385（reviewer_focus: 代码）

- task：`t0385_google_flow_generation_cli`
- spec：`docs/tasks/t0385_google_flow_generation_cli/task.md`
- diff_anchor：`e0f3ca80979e99dd3b547b90af91d8bb1652a793`
- target：`git diff e0f3ca80979e99dd3b547b90af91d8bb1652a793`（含未跟踪交付文件 `src/backend/cbrowser/agent_executor/sites/flow.py`、`tests/unit/test_t0385_google_flow_generation_cli.py` 按路径直读核验）
- round：2
- reviewed_at：2026-12-14T01:09:52+08:00

reviewed_scope: 1cd13d2bde4b675e

## Round 1 finding 复核（以当前 diff/代码为准，不采信处置表自称）

- t0385_code_f0001（important）：已消除。`_models` 改走 `_open_project_for_models`（`src/backend/cbrowser/agent_executor/sites/flow.py:270-294`）：显式/默认项目优先，否则回退项目列表第一项，仅无任何项目时报错；生成动作的「无默认即拒、不自动建项」未被改动（`_resolve_project` 331-348）。新增 `test_models_handler_enumerates_both_families` 以无项目无默认状态直调通过。
- t0385_code_f0002（important）：已消除。`projects-delete` 改 `level="draft"`（`flow.py:1980`），handler 先计数再以 `ctx.confirm` 把关、拒绝 details 携带 `asset_count`（`flow.py:567-577`）；CLI 级测试断言未确认拒绝的 `asset_count` 已回到真实执行路径（`tests/unit/test_t0385_google_flow_generation_cli.py:344-373`），确认成功路径另有 handler 测试（979-994）。
- t0385_code_f0003（important）：已消除。视频无音轨抛 `verification_failed` 且 `charge_status=charged` 并锚定资产（`flow.py:1556-1568`，extend/refs 同口径 1766-1774、1812-1820）；upscale 短边 \<1080 抛错并带实测值（1705-1716）、不可探测回报 `resolution_verified=false` 且 `charge_status=unknown`（1717-1727）。三分支与无音轨分支均有新测试（1003-1053、1317-1365、745-761），本轴复跑通过。
- t0385_code_f0004（important）：已消除。characters 创建锚定姓名框（跳过 composer 占位）并以列表复检后才报成功、失败回 `unsupported_capability`（`flow.py:1871-1916`）；删除改为角色行容器内点击 More 并复检消失（1928-1955）；`_set_prompt` 先 selectAll+delete 再原样插入，extend 预填不再拼接（1152-1172）；`_video_refs` 去除上传后模式切换（1802-1805）。新测试覆盖 characters 创建/删除验证、extend 成功与 unsupported、refs 成功（1054-1201、1394-1421）。
- t0385_code_f0005（important）：已消除。查看器拉取（1338-1345）、页内 fetch（1436-1442）、直抓回退（1447-1454）三路统一魔数校验，失败删除坏文件并按阶段置 `charge_status`；`download` 动作透传 `not_charged`（1600）。`test_download_rejects_non_media_bytes`（1366-1385）覆盖拒绝路径。
- t0385_code_f0006（minor）：已消除。video/extend/refs 未探测时长与分辨率回 `null` 并加 `duration_verified`/`resolution_verified`（`flow.py:1569-1580`、`1775-1783`、`1822-1833`）；`test_video_probe_unavailable_receipt_nulls`（1265-1316）覆盖。
- t0385_code_f0007（minor）：已消除。`_param` 必填错误 details 补 `charge_status: not_charged`（`flow.py:128-132`）。
- t0385_code_f0008（minor）：已消除。模型输出补 `supports_video_extend/supports_video_refs/supports_upscale` 与 `limits_source: platform_observed` 披露（`flow.py:249-266`）。残留（非阻断，见未进表提示）：能力标记按 image/video 类型一刀切、limits 仍为当期平台观测常量。
- t0385_code_f0009（minor）：已消除。不可达分支已删（`_select_model` 以 `return await _retry_stale(_attempt)` 收尾，`flow.py:788-806`）；`classify_flow_error` 已接入 `_wait_new_tile` 统一分类（1230-1234）；选择器 docstring 已更正为 `querySelectorAll`（`src/backend/cbrowser/agent_executor/session.py:868-877`）。
- t0385_code_f0010（minor）：已消除。`set_input_files_by_selector` 改 `DOM.querySelectorAll` 且要求恰一命中、非一即抛错（`session.py:878-902`），fail-closed 不再静默错投。
- t0385_code_f0011（minor）：已消除。`_download_file` 主机白名单（`flow.google.com`/`flow-content.google`/`*.googlevideo.com`）、流式写盘、256MiB 上限并删除超限文件（`flow.py:74-106`）；`test_download_file_host_allowlist`（1387-1393）覆盖。

## Findings（本轮新发现）

### t0385_code_f0012 - `_character_listed` 子串匹配可致 create 假成功 / delete 假失败

- 严重度：minor
- 锚点：AC-0004（次要能力 characters 后置验证的精确性）
- 位置：`src/backend/cbrowser/agent_executor/sites/flow.py:1854-1856`
- 问题：`_character_listed` 用 `name in c.name` 子串判断存在：已存在同前缀角色（如先有 `Catwoman`）时 `_characters_create("Cat")` 即使未创建成功也误判已创建返回成功；删除 `Cat` 后若 `Catwoman` 仍在，`_characters_delete` 误判未删干净抛 `verification_failed`。`_characters_delete` 自身的目标匹配已是「先精确后子串」（1923-1925），验证口径与之不一致。
- 建议：`_character_listed` 改与目标匹配同口径（优先精确名；或返回命中的确切名字段并在 create/delete 处按精确名比较）。

## 结论

- 前轮 finding 复核：Round 1 代码 finding f0001–f0011 全部已消除（逐条证据见上文复核节），其中 f0008 保留一非阻断残留见未进表提示；未采信处置表，全部以当前代码与本机复跑测试为准。
- 本轮新发现：1 条（t0385_code_f0012，minor）。
- 回归扫描：本机复跑 `tests/unit/test_t0385_google_flow_generation_cli.py` 44 例全过（与处置表「44 例」一致）；框架文件（`builtins.py` 注册、`runtime.py` 桥接、`session.py` 新方法）相对 anchor 无范围外改动；生产代码仍无 `Us thd` 硬编码。未见修复引入新行为缺陷：`projects-delete` 改 draft 级仅放宽框架预门禁、handler 自行把关 confirm，未使其他写动作失去确认门禁；selector 恰一命中为 fail-closed，仅在多隐藏输入页面会由静默错投改为显式报错。
- 未进表的提示：
    - 文件规模：`src/backend/cbrowser/agent_executor/sites/flow.py` 1997 行（≥800 行阈值，Round 2 净增修复逻辑；过大未直接造成新缺陷，建议后续按 composer/校验/下载拆分）；`tests/unit/test_t0385_google_flow_generation_cli.py` 1421 行（≥1200 行 important 阈值，本轮净增测试；纯测试侧规模，仅提示）。`session.py` 945 行、`sites/runtime.py` 1109 行为存量大文件、本 task 仅小幅净增。
    - 残留观察（不阻断）：`supports_*` 标记与 limits 按类型/平台观测常量表达（f0008 残留）；`_set_prompt` 清空作用于页面首个 contenteditable 而非点击的 ref 对应元素（`flow.py:1162-1168`），多可编辑元素页面有错位清空的理论风险；`classify_flow_error` 以 `risk`/`policy` 子串扫全文（`flow.py:31-37` 经 1230 调用），页脚文案含同词时可能假阳；`_download_file` 只在首跳校验主机、白名单主机重定向后的目标不再验（`flow.py:89-95`）；video 探测不可用时仍成功返回但以 `audio_verified=None` 与 verified 标记显式披露（属 f0003 约定内的显式未验证）。`session.py` 恰一命中逻辑无 session 级单测（fake session 旁路），代码直读正确，覆盖归属测试轴。
    - spec 字面漂移（沿 Round 1 结论，处置为改 spec、不单独计 FAIL）：`balance` 页面无数字时诚实返回不可用与 AC-0001「数值型」字面不符；平台固定约 8s 与 AC-0005「约 4 秒」字面不符。两者均为平台事实（d0059 已核），按 finalization 修订 AC 口径处理，不要求实现造数。
- 总体判断：Round 1 全部 blocking finding 已真修且无回归性新缺陷，全部 AC 打勾成立（AC-0005 为 trust_prior）；仅剩 1 条 minor，判 PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。models 无项目/默认时回退首项目（`flow.py:270-294` 并有双家族枚举新测试）、输出含画幅/参考上限/时长/下线/能力标记（249-266）、status/balance 行为不变，框架强制 `--profile` 由 CLI 测试覆盖（344-352）。
- AC-0002：TICK-VALID，re_verified。删除计数经 CLI 路径可达（draft 级 + handler 把关，`flow.py:567-577,1980`，CLI 测试断言 `asset_count`）；无默认项目拒建项不变；projects-items 返回瓷砖 id/类型/文本/状态（`flow.py:562-564`，模型与创建时间 tile DOM 不提供，与 Round 1 同口径披露）。
- AC-0003：TICK-VALID，re_verified。提示词原样（含 extend 清空预填，`flow.py:1152-1172`）、模型必填回显全名、max-cost 提交前拒单、三态 charge（含新验证失败分支的 charged/unknown）均成立，本机复跑 44 例全过。
- AC-0004：TICK-VALID，re_verified。四类错误经 `classify_flow_error` 接入生成等待（`flow.py:1230-1242`）、download/find/delete 找回链有串联测试（1202-1242）、次要能力均改为验证后成功或明确 `unsupported_capability`（见 f0004 复核）。
- AC-0005：TICK-VALID，trust_prior。依赖修复前实机七步脱敏记录（progress 部署叙述与 d0059 补充）；本轮修复未重复实机（每步一次约束），改动路径由新增 20 例单测覆盖，reviewer 无法独立复验真实云端环境。

coverage = 4 / 5

verdict: PASS

reviewed_scope: 1cd13d2bde4b675e
