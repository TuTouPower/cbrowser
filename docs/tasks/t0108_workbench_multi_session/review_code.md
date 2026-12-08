# Task review t108（reviewer_focus: 代码）

- task：`t108_workbench_multi_session`
- spec：`docs/tasks/t108_workbench_multi_session/task.md`
- diff_anchor：`6e4b0ffa62a97e17a3a206c4602d219e99dcabe1`
- target：`git diff 6e4b0ffa62a97e17a3a206c4602d219e99dcabe1`
- round：1
- reviewed_at：2026-11-28T08:44:24+08:00

reviewed_scope: a6cdcfcfc317587a

## Findings

无。

## 结论

- 独立重跑 `workbench_layout`、`workbench_controls`、`viewer_context`、`adapter_restart`、`SessionPage`、`SessionEntryPage` 的 Vitest，共 6 文件 56 项通过。检查了两张工作台截图和六窗专项黑盒日志。
- 核对安全与契约。握手保存了原认证与按环境授权路径。局部存储分区限于 viewer 身份值，布局存储只含工作台属性。剪贴板写入等待数据就绪后复核焦点代次，放弃过期传输后不再走 Selkies 复制回退。宿主消息按来源窗和同源条件分派。
- 核对正确性与健壮性。会话组件以环境 ID 为键，布局改变仅更新区域。布局读取验证成员覆盖及最小宽高。移出、故障、停止或删除均走各自窗格逻辑。故障、几何和编辑处理也分别核对了现有单窗路径、查询和展示复用。
- 核对性能及文档。分屏按最多六格运行，每格的运行状态与媒体诊断按环境维护。停止窗对 Profile 详情作存在性复查，收到 404 后结束轮询。前端蓝图、设计规范和 viewer ADR 与实现对应。
- 本轮新发现：0 条。复核了全仓黑盒亮色断言超时的测试修正。用正式设置 API 预置系统主题，避免认证后加载服务端默认深色，明暗主题 DOM 断言均保留。
- 未进表的提示：`session_pane.tsx` 427 行。增量文件 `useBrowserSession.ts` 687 行、`useProfilesQuery.ts` 1715 行、`i18n.tsx` 1311 行、`test_frontend_app_e2e.py` 1464 行、`test_frontend_session_e2e.py` 704 行。会话单格内聚路由状态、菜单和媒体适配，依然存在较多状态分支。生成物与 vendor 未计入规模评估。
- 总体判断：当前交付范围内未发现阻断代码评审的行为缺陷。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。复跑可搜索选择器、种类上限、停窗仍可取消、取消和已有单窗入口用例，核对应用路径。
- AC-0002：TICK-VALID，re_verified。复跑一至六窗默认几何与邻窗计算，核对 `SessionPage.tsx` 以环境键保留既有窗格，移除最后一项返回入口。
- AC-0003：TICK-VALID，re_verified。核对点击选中与真实焦点守卫，复跑四类输入的正负对照，检查六窗证据中的实际滚轮及 composition 事件。
- AC-0004：TICK-VALID，re_verified。核对 `useBrowserSession.ts` 的 iframe 来源与 Origin 校验、单窗故障判断和停止后的独立存在性检查。
- AC-0005：TICK-VALID，re_verified。复跑存储回读、畸形布局回退和保持窗口位置用例，核对显式 Profile 路由优先与 `sessionStorage` 隔离。
- AC-0006：TICK-VALID，trust_prior。核对六窗专项黑盒结果 `.scratch/t108/target_focus.log` 与逐帧采样、颜色归属、远端文本和 peer 引用断言。
- AC-0007：TICK-VALID，trust_prior。六窗专项黑盒覆盖真实剪贴板双向与策略对照，另复跑 viewer 焦点变更和过期原生写入单测。
- AC-0008：TICK-VALID，re_verified。复跑一至六窗两向穷举及面积几何用例，核对预设卡构造与实屏共用 `geometry()`。
- AC-0009：TICK-VALID，re_verified。复跑两类各 32 张卡、当前布局选中状态及焦点恢复用例，核对 Dialog 与原生按钮键盘语义。
- AC-0010：TICK-VALID，re_verified。复跑移入所有边与交换的成员、面积和位置不变量，核对草稿使用同一布局几何。
- AC-0011：TICK-VALID，re_verified。复跑分隔线步进、极值、取消和提交，核对编辑器的键盘与点选动作复用相同模型。
- AC-0012：TICK-VALID，re_verified。检查桌面与窄屏截图、等比媒体容器、放大后仍保留其他窗格和主题状态的共享类。
- AC-0013：TICK-VALID，trust_prior。六窗专项黑盒覆盖多类预设、换位、放大、完整媒体画幅边缘点击及有故障窗时的重连和其余 peer 连续性。

coverage = 10 / 13

verdict: PASS
