---
slug: "turn_generation_media"
status: "completed"
sid: "s0008"
created_at: "2026-10-27T19:30:05+08:00"
created_at_source: "git-backfill"
---

> 范围更新：本报告保留对应实验快照及历史限制。用户随后明确豁免公网与原生Linux x86_64执行；当前有效门禁见t0001/scope_adjustment.md及架构计划“执行调整”。未运行项不计为测试通过。

# TURN ICE 新代接管与真实媒体连续性

## 问题

证明同一Chrome/服务端PeerConnection换新TURN凭证后实际双端relay，旧代退役后的新媒体继续；不得将make-before-break旧媒体误判成新代成功。

## 成功判据

- 真实CloakBrowser动画/音频经Selkies到GoogleChrome，1920×1080、解码/能量增长。
- 两轮新凭证：服务端ICE真实commit、新ufrag匹配Chrome实际selected relay pair、旧连接关闭并拒绝send；此后重新取基线观察视频/音频/pair字节增量。
- 无效第二轮凭证实际被coturn拒绝，新代不commit；旧媒体可继续，但不能使重启测试成功。
- 同一PC/DTLS与接收track引用连续，凭证不经argv或调试日志泄漏。

## 尝试

- 旧探针正常exit0；独立注入无效第二轮时新代0 relay candidate仍exit0，确认假绿，报告independent_review_failed.md，结果拒绝。
- 修订适配器增加真实commit/旧代close+sendreject诊断、Chrome selected pair新ufrag栅栏、commit后独立媒体增量。零relay candidate在发Offer前HTTP400拒绝。coturn从argv秘密改为0600配置只读挂载。
- 独立第二轮真实正常exit0/17.2秒，对抗exit1/15.6秒，见independent_review_generation.md；exit1核对真实401/HTTP400和未commit，不把通用异常当负例通过。
- 主控发现该快照客户端console还打印pendingIceConfig临时凭证，移除；补pc===initialPC、receiver track===initialTracks，并修正最终摘要取growth样本而非baseline。R3历史正常exit0/16.0秒、对抗exit1/15.6秒，报告保留；当前code为独立RTC分离拓扑的最终九源，见independent_review_split.md。

## 证据

- 当前九源与独立快照逐字节一致：客户端经宿主turn:127.0.0.1:13478，服务端经内网turn:172.29.0.10:3478，每轮各自不同有效REST凭证；coturn实际ALLOCATE日志有两端独立用户，非仅比较配置字符串。

- 独立正常两轮exit0/17.5秒，旧代关闭拒绝send、新ufrag selected relay对接管后分别+16/+17帧、音频能量约+1.30、pair字节约+1.02MB/+0.98MB，PC/receiver track引用===且服务端PC/DTLS保持。

- 独立单侧失效两纯净会话exit1/33.3秒：server有效/client无效无法commit，旧媒体+49帧不报成功；server无效/client预置有效在Offer前HTTP400拒绝，旧媒体+40帧不报成功。第二负例客户端挂起配置未实际分配新relay，不夸称其已完成有效分配。

- 当前同名探针整项替代原双端同URL/同凭证fixture，保留其历史报告；理由为补齐计划10.5并以单侧失效覆盖独立角色。原媒体/ufrag/commit/引用门禁未弱化，未把旧失败预期改为当前输出。旧源完整保留主仓scratch/turn_refresh_probe，不作为当前复现入口。

- 独立generation修订：新代2/3各关闭旧连接且send_rejected=true；新ufrag5if92qY8/wNQRi9H0匹配selected relay-relay pair，fresh baseline后分别+17/+15帧、音频能量+1.30、pair字节+1.2MB/+1.25MB。

- 无效凭证coturn401、API400，generation3未commit，5秒旧媒体+39帧被明确分类为旧连接连续性，不报新代成功。

- 这是OrbStack本地Docker172.29.0.0/16实验，HTTP18091/控制18092/UDP30016，coturn UDP40000–40020。TTL120秒临时凭证，不是正式24h/12h/6h调度。

复现先复制code至独立scratch，不能在docs直接运行或并发相同前缀。需要s001两个基础镜像、Docker、Chrome和uv：

```bash
bash probe_work/start_coturn.sh
bash stage2_containers.sh
uv run --no-project --with playwright --with websockets python stage2_media_restart_probe.py
uv run --no-project --with playwright --with websockets python stage2_adversarial_probe.py
bash probe_work/cleanup.sh
```

负例预期非零；必须检查其adversarial_result真实拒绝/未commit，不把任意失败当成功。无论步骤是否失败，均在finally清理本实验资源。

## 结论

- 已独立证明新代commit/旧代退役后的真实relay媒体及无效凭证反假绿；官方原生SDK仍有d0003缺口，依赖固定私有代适配器，不称公共API原生支持。
- 最终PC/track引用加强和移除日志版本独立通过，两轮引用均===且每代+16帧、音频能量增长约1.3；无效代未commit、旧代+40帧仍不报成功。AC-004仍未勾选，因公网部分缺失。
- 当前已证明本地宿主映射/内网不同URL及不同凭证；未证明真实公网/私网可达；公网候选、受限NAT、UDP阻断、TCP/TLS中继、24h/12h/6h调度及原生Linux均未完成。不能据局部SCOPED PASS冻结架构。

## 是否采纳

- 决定：是，仅采纳本地双端relay和同PC凭证换新可行性。
- 理由：最终分离拓扑九源逐字节匹配独立重跑快照，正常和单侧真实拒绝负例均通过；完整AC-004仍缺公网，不冻结架构。
- 后续 task：t0001
- 无需后续理由：不适用

## 关联 findings

- d0003：SDK原生重启不能应用新凭证。
- d0010：标准SDP三代DataChannel连续性。
- d0012：新代commit栅栏与旧代退役后的真实TURN媒体证据。
