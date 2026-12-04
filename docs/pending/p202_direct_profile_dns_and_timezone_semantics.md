---
pid: "p202"
slug: "direct_profile_dns_and_timezone_semantics"
status: "closed"
resolution: "transferred"
reason: "已核实范围并转交该 task"
fix_ref: "t129"
---
# p202 直连环境 DNS 被 nft flush 清空导致无法上网，时区自动语义不一致

- 现象：直连（`proxy_id=null`）环境运行中无法打开网站；带代理环境正常。列表里 173 显示 `Asia/Shanghai`，188 / 176 时区为空，新建/编辑表单又把空值文案写成“自动（随出口 IP）”，造成同类直连环境表现不一致。
- 影响：所有直连 Profile 的浏览器域名解析失败，实际不可上网；直连空时区实际继承沙箱 `Etc/UTC`，与 `zh-CN` 语言及预期中国时区不一致，形成指纹穿帮；代理环境的“自动时区”只是保存时的标签启发式，代理出口变化后不会跟随。已确认同类位点：`render_nftables_atomic_ruleset` 的 `flush ruleset`（全仓唯一）、`allow_loopback_dns` 的 direct/proxy 两分支、`build_cloakbrowser_launch_argv` 的 `--timezone` 注入、`ProfileNetworkSection` 的 locale→timezone 静默写入与直连清空、`timezoneForProxy` 的静态映射。
- 根因：产品缺陷。`src/backend/cbrowser/next_core/linux_sandbox_driver.py:140` 在沙箱 netns 执行 `flush ruleset`，清空 Docker 嵌入式 DNS 的 `table ip nat`（127.0.0.11:53 DNAT/SNAT），直连模式因此无法解析域名；代理模式由上游代理解析目标域名、且 `host.docker.internal` 走 `/etc/hosts`，所以未暴露。时区方面，`build_cloakbrowser_launch_argv` 只在 `prof.timezone` 非空时传 `--timezone`，null 没有任何运行时 auto 解析，实际落到沙箱 UTC；新建表单在语言切到 zh-CN 且无代理/手动时区时用 `timezoneForLocale` 静默写 `Asia/Shanghai`，而选择直连又会清回 null，操作顺序不同即产生 173 与 188/176 的持久态差异；188/176 的 `created_at=2026-01-01` 属迁移/种子数据。
- 测试缺口：`tests/e2e/test_clean_slate_container_e2e.py::test_nftables_atomic_drop_blocks_direct_egress_in_container` 只验证代理 DROP 阻断直连 TCP，未验证直连模式 DNS/HTTPS；`tests/unit/test_next_core_subsystems.py:233` 只字符串断言代理规则，未断言保留 Docker `table ip nat`；`LiveUdsSandbox` 的直连 profile 只验证 CBSF 帧/输入/预览，不验证导航；前端 `EnvironmentListPage.test.tsx` 的 t073 用例只断言 null 隐藏提示，未断言生效时区。应补：真实容器直连 profile 解析域名并打开 HTTPS 页面、nft 应用后 `table ip nat` 与 `DOCKER_OUTPUT` 仍存在、spawn 时 effective timezone 注入 `--timezone/TZ`、以及列表/表单显示生效时区与来源。
- 线索：`.scratch/repro_direct_dns_flush/repro.sh`（flush 与 scoped 两种模式对照）、`run.log`（flush 后 DNS/HTTPS 失败、scoped 后 200、Docker DNS 规则计数 2 vs 0）、`findings.md`（完整探测、数据与设计分析）。
- 处理：t129；resolution=transferred；reason=已核实范围并转交该 task
