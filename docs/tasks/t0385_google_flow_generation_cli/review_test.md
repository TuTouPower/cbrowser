# Task review t0385（reviewer_focus: 测试）

- task：`t0385_google_flow_generation_cli`
- spec：`docs/tasks/t0385_google_flow_generation_cli/task.md`
- diff_anchor：`e0f3ca80979e99dd3b547b90af91d8bb1652a793`
- target：`git diff e0f3ca80979e99dd3b547b90af91d8bb1652a793`
- round：2
- reviewed_at：2026-12-14T01:10:24+08:00

reviewed_scope: 1cd13d2bde4b675e

## Findings

无（0 条）。Round 1 五条 finding 经逐条复核均已消除，见结论段复核表；本轮未发现新的恒真断言、mock 被测逻辑、删断言或覆盖回退。

## 结论

- 前轮 finding 复核：
    - `t0385_test_f0001`（important，AC-0002 项目 CRUD 零覆盖）：已消除。新增 `test_projects_list_and_items`（test:936）、`test_projects_create_lands_on_project_page`（test:952，断言落点 URL 解析的 project_id 与命名输入）、`test_projects_rename_via_card_edit`（test:963）、`test_projects_delete_confirm_success_path`（test:979，断言 deleted/asset_count 与列表后置状态）；handler 均经 FakeSession 真实 locate/input/click 并核对后置状态，非捷径桩。
    - `t0385_test_f0002`（important，AC-0003 upscale/时长/音轨）：已消除。`test_video_frames_happy_path`（test:718）改为断言探针实测值（duration=8.042667、duration_verified/resolution_verified/audio_verified 为真）并保留 ftyp 魔数断言；新增无音轨失败例（test:745，verification_failed + charged + asset_id）、探针不可用回执全 null 例（test:1265）；upscale 覆盖成功/未找到/短边\<1080 失败/探针不可用四分支（test:1003,1317,1342）。`_probe_video` monkeypatch 位于 ffprobe 子进程边界，`parse_ffprobe_streams` 本身仍有直测（test:386），handler 对探针结果的分支（抛错/null 化）为真实生产逻辑，非恒真。
    - `t0385_test_f0003`（important，AC-0004 次要能力/找回链）：已消除。新增 assets-list（test:995）、characters list/create/delete 成功与 unsupported 分支（test:1054,1394,1409）、video-extend unsupported 与成功（test:1095,1122）、video-refs 成功（test:1167）、find→download 串联找回且断言无生成点击与 not_charged（test:1202）。
    - `t0385_test_f0004`（minor，AC-0001 status 真值/models 字段）：已消除。FakeSession 实现登录态谓词（test:185-186），`test_status_and_balance`（test:904）断言 logged_in True/False 双分支；`test_models_handler_enumerates_both_families`（test:1243）驱动真实 handler 双模式枚举并断言两家族全集与 aspects 字段。
    - `t0385_test_f0005`（minor，video 原样提示词）：已消除。video happy path 断言 `session.inputs == ["slow push in"]`（test:739）。
- 改测方向复核：既有断言的变更均有归因且方向合法——video 时长由「请求值回退 4.0」改为探针实测值、upscale 新增短边验证失败、下载新增魔数拒绝与主机allowlist，均对应 Round 1 code finding 的生产语义变更（progress 处置表 t0385_code_f0003/f0005/f0006/f0011），且以新增分支测试覆盖新语义而非仅改旧期望；未发现把旧测试期望迁就当前实现的改测。危险模式复扫：无 .skip/.only/xfail、无恒真断言、无注释断言；`_download_file`/`_probe_video` 的 monkeypatch 为网络/子进程系统边界替换，handler 的魔数校验与探针分支仍真实执行；test:404 的 `# type: ignore[arg-type]` 为故意以 None 输入验证解析器鲁棒性（Round 1 已调查放行，维持）。
- 本轮新发现：0 条
- 未进表的提示：characters-create 带图片上传分支、video-extend/refs 的提示词逐字断言未单列，均属覆盖扩展级，不阻断；`session.py` 选择器恰一命中（code f0010）属会话层，由 code 轴核对。
- 总体判断：24→44 例，Round 1 五条 finding 全部真修且新测试均为经有状态 FakeSession 驱动真实 handler 的行为断言；reviewer 独立重跑 `tests/unit/test_t0385_google_flow_generation_cli.py` 结果 44 passed（21.04s）。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。registry/策略/schema/显式 profile 断言（test:321,337,344），models handler 双家族枚举含 aspects 与下线标记（test:1243）、status 登录真值双分支与 balance 数值/不可用双分支（test:904）真实且重跑通过。
- AC-0002：TICK-VALID，re_verified。list/create/rename/items/delete（未确认计数 + 确认成功后置验证）与默认项目读写、无默认不自动建（test:546,936-992,885）全覆盖。
- AC-0003：TICK-VALID，re_verified。image 原样提示词与 1~12 参考图（test:567,596）、video 参数门禁/费用提交前拒单/探针实测回执/无音轨失败（test:492,624,652,718,745,1265）、upscale 四分支（test:1003,1317,1342）均有真实断言。
- AC-0004：TICK-VALID，re_verified。四类错误码经 classify 与 wait 双路径断言（test:377,762），download/find/list/delete 与 find→download 找回链（test:995,1202）、次要能力成功与 unsupported 双分支（test:1054,1095,1122,1167,1394,1409）齐备。
- AC-0005：TICK-VALID，trust_prior。[deploy] AC 无法离线独立复验，依赖实施侧七步脱敏记录（progress 实施笔记：余额/模型、项目 CRUD、双图、视频 ffprobe H.264+AAC 8.04s、1080p 短边、下载失败找回字节一致）与 d0059 佐证；与 AC-0003 字面漂移（平台固定 8s、无余额数字）已在 d0059/spec 披露，口径一致。

coverage = 4/5

verdict: PASS
