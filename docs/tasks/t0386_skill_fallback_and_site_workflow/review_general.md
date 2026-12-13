# Task review t0386（reviewer_focus: 通用）

- task：`t0386_skill_fallback_and_site_workflow`
- spec：`docs/tasks/t0386_skill_fallback_and_site_workflow/task.md`
- diff_anchor：`dc3ec6cabc06db6583e26b6e9e553abca8121d08`
- target：`git diff dc3ec6cabc06db6583e26b6e9e553abca8121d08`
- round：3
- reviewed_at：2026-12-14T01:38:37+08:00

## Round 3 (2026-12-14T01:38:37+08:00)

reviewed_scope: 4b4c1dc301106c6d

## Findings

本轮零 finding。

## 结论

- 前轮 finding 复核：
    - `t0386_gen_f0003`：已消除。`tests/unit/test_t0386_skill_site_contract.py:54,110` 已改反引号 token 断言（`` `{adapter.name}` ``）；reviewer 实测模拟：`skill_guide.py` 中反引号 `` `flow` `` 仅清单 1 处，从 §4 清单删除后计数 1→0 且断言失败，而正文 `manual flow` 仍在但不再满足断言，Round 2 的逃逸路径关闭。`SKILL.md:241` 清单中 14 站同为反引号形态，断言（`:54`）同口径成立。
    - `t0386_gen_f0001`、`t0386_gen_f0002`：维持 Round 2 结论（schema 全集断言、`173` 全量禁令、models `project` 参数声明均在当前树在位）；本轮仅断言形式收紧与打勾恢复，无交付面回退。
- 本轮新发现：0 条
- 未进表的提示：全量门禁证据 `.scratch/gates2.log` 为实施方未入库证据，本轮已核对一致性（时间 01:37 晚于测试终版 01:34；contract 416 passed、unit 647 passed、integration 22 passed、前端 106 files/842 tests passed，日志以 gate cleanup 与 dist 校验收尾，与 exit 0 自述一致）；新增交付文件收尾提交时须确保入库。
- 总体判断：f0001–f0003 全部核实消除，AC-0001..0004 打勾与证据一致，当前树无回退，PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。当前树 14 站注册表与 `SKILL.md:241`、内置手册 §4 清单（`skill_guide.py:146`）的反引号站点 token、`sites/` 14 子文档（含 `flow.md`）一致；契约测试反引号断言（`:54,110`）在当前树重跑通过。task.md 已恢复打勾，与证据一致。
- AC-0002：TICK-VALID，re_verified。双手册临时目录兜底闭环与五步沉淀工作流章节完整在位（`SKILL.md` §5.4/§5.5、`skill_guide.py` §5/§6），契约测试必备短语断言重跑通过。task.md 已恢复打勾，与证据一致。
- AC-0003：TICK-VALID，re_verified。`SKILL.md` + 全部 `sites/*.md` 的 `173` 全量禁令断言（`test_t0386_skill_site_contract.py:153`）在当前树重跑通过，与 Round 2 grep 零命中一致。task.md 已恢复打勾，与证据一致。
- AC-0004：TICK-VALID，trust_prior。契约测试 reviewer 在当前树重跑 7 例全过（注册表/CLI/schema 全集/反引号 token/无硬编码断言）；全量门禁未由 reviewer 重跑，依赖实施方新鲜门禁日志 `.scratch/gates2.log`（contract/unit/integration/前端全套通过，与两处修复后终版时间序一致）。task.md 已恢复打勾，全量门禁部分信赖该日志。

coverage = 3 / 4 (75%)

verdict: PASS
