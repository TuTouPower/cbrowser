# Task review t108（reviewer_focus: 测试）

- task：`t108_workbench_multi_session`
- spec：`docs/tasks/t108_workbench_multi_session/task.md`
- diff_anchor：`6e4b0ffa62a97e17a3a206c4602d219e99dcabe1`
- target：`git diff 6e4b0ffa62a97e17a3a206c4602d219e99dcabe1`
- round：1
- reviewed_at：2026-11-28T03:57:39+08:00

reviewed_scope: f7557aa1e55e6952

## Findings

无。

## 结论

- 改测方向复核：复制标签用例现在从原标签复制实际存储，并限制初始化脚本只在顶层执行。原有身份分离与持续解码断言保留。输入守卫测试增加四类事件的前后台正负对照。
- 本轮新发现：0 条。
- 未进表的提示：独立运行八个前端测试文件，104 项通过。首次全量黑盒中失败的重启重试已单跑通过，当前全量复验尚在执行。测试中设置剪贴板文本只为建立测试数据，远端归属通过真实 X11 读取断言。新增测试未跳过用例、放宽已有断言或 mock 被测逻辑。
- 总体判断：真实六窗用例验证实际画面与输入，组件和几何测试覆盖选择器、预设、编辑、焦点和存储边界。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`workbench_controls.test.tsx` 复验搜索、取消、六窗上限、零项禁用与失效候选可移除。生产路由黑盒断言原有单窗链接可打开且追加时预选当前环境。
- AC-0002：TICK-VALID，re_verified。`workbench_layout.test.ts` 核对一至六格几何与覆盖范围，控件用例核对移出当前窗后选中存续邻窗。黑盒追加、移出时断言保留原文档和 Peer，且被移出环境仍运行。
- AC-0003：TICK-VALID，re_verified。`adapter_restart.test.ts` 复验实际焦点决定键盘、滚轮、鼠标移动及输入法事件能否继续传递。六窗黑盒从远端回读不同按键和中文，读取官方输入通道的中文提交帧。既有会话静音用例复用按连接控制的生产 hook。
- AC-0004：TICK-VALID，re_verified。复验 `SessionStagePanel.test.tsx` 的状态和恢复动作组合，核对 `test_workbench_layout.py` 逐格验证断线、停机和 404，再以其余窗格的解码和 Peer 检查隔离。宿主会话处理消息时按当前 iframe 来源校验。
- AC-0005：TICK-VALID，re_verified。`workbench_controls.test.tsx` 复验同标签页保存、坏布局回退、恢复入口和显式单窗目标。黑盒保存窗格顺序、活动窗与定制比例，刷新后逐项比对。
- AC-0006：TICK-VALID，trust_prior。`.scratch/t108/target_focus.log` 的真实 Google Chrome 六窗通过。用例核对六个不同 viewer 身份、观测区间内的逐格解码增长、对应测试色、两份远端输入与保留 Peer。
- AC-0007：TICK-VALID，trust_prior。`.scratch/t108/target_focus.log` 中正反两向使用真实 X11 和宿主读回，覆盖未聚焦写入及关闭同步的反例。独立复跑的 `viewer_context.test.ts` 同时复验后台传输与跨焦点异步读取取消。
- AC-0008：TICK-VALID，re_verified。独立复跑所有有序分组的面积、重叠和读取顺序断言，面板在六窗时逐类各列出 32 个预设。右左、上下不对称样例及默认几何可直接比对。
- AC-0009：TICK-VALID，re_verified。`workbench_controls.test.tsx` 独立验证当前预设的选中态、浏览分类和取消不会应用，复核预设使用原生按钮并复跑焦点恢复及会话键盘守卫用例。
- AC-0010：TICK-VALID，re_verified。独立检查全四向插入及交换下的几何守恒，并用生产布局函数从六窗构造左一、右上二、右下三，再交换右上两窗以确认其他窗格不动。
- AC-0011：TICK-VALID，re_verified。独立重现左窗六成宽与右列局部分隔，复跑极限比例、分隔键盘值从 50 到 55、草稿取消及触发按钮的焦点恢复。
- AC-0012：TICK-VALID，trust_prior。真实 1440×900 与 390×844 截图和专项运行覆盖全部窗口及窄屏填满，最终黑盒按宿主亮暗类分别等待后截图。亮色截图的最新全量运行尚未完成。
- AC-0013：TICK-VALID，trust_prior。`.scratch/t108/target_focus.log` 六窗真实媒体用例覆盖布局、放大还原、边缘点击、草稿中断线后的其余五路解码和原位置重连输入。

coverage = 9 / 13

建议合并前人工抽查 trust_prior 项。

verdict: PASS

## Round 2 (2026-11-28T08:46:22+08:00)

reviewed_scope: a6cdcfcfc317587a

- 前轮 finding 复核：零 finding。
- 改测方向复核：`test_workbench_layout.py:220` 使用认证 API 为测试用户设置系统主题和中文。生产 `SettingsSync` 在登录后从服务端读取偏好，旧夹具只写本地偏好会被服务端的默认暗色覆盖。亮暗 DOM 断言和截图保留。
- 本轮新发现：0 条。
- 总体判断：独立复跑主题、首帧主题和工作台控件 11 项通过。最新六窗专项一项通过，用时 184.27 秒。上一轮全量黑盒有 106 项通过、2 项跳过，唯一失败为此次已复验的主题夹具。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。再次运行控件用例，复验选择上限、筛选保留、取消、零项禁用和不可用候选的撤销。单窗入口和预选见最新黑盒。
- AC-0002：TICK-VALID，re_verified。六种默认几何和移出当前窗后的邻窗选择由布局、控件用例断言。黑盒记录追加和移出前后的 Peer，并确认移出后环境继续运行。
- AC-0003：TICK-VALID，re_verified。焦点守卫用例覆盖键盘、滚轮、移动和输入法，生产六窗黑盒从远端回读按键与真实 IME 提交，原会话测试验证每条连接的静音独立。
- AC-0004：TICK-VALID，re_verified。阶段用例复验状态与恢复动作组合，黑盒断言断线、停机、删除状态均在目标窗显示，其他窗继续解码且保持原 Peer。
- AC-0005：TICK-VALID，re_verified。控件用例复验入口恢复和无效布局回退，黑盒刷新前后比对各窗编号、活动标记与位置。复制标签测试复核独立存储和身份。
- AC-0006：TICK-VALID，trust_prior。`.scratch/t108/target_theme.log` 六窗专项通过，测试断言六个 viewer 身份、逐格解码增长和测试色归属，两格输入回读以及其他 Peer 保持。
- AC-0007：TICK-VALID，trust_prior。`.scratch/t108/target_theme.log` 专项使用真实 X11 与宿主剪贴板对照聚焦、后台和禁用同步，并覆盖双向传输。
- AC-0008：TICK-VALID，re_verified。复验所有有序行列组的完整性、面积与顺序，控件用例检查当前窗数的全部 32 个行预设和 32 个列预设。
- AC-0009：TICK-VALID，re_verified。控件用例检查现有排列选中，分类浏览、键盘编辑和取消保持实际布局，关窗后触发器重新聚焦。
- AC-0010：TICK-VALID，re_verified。以生产函数复验四向插入、交换和面积守恒，构造左一、右上二、右下三并验证只交换目标两窗。
- AC-0011：TICK-VALID，re_verified。独立核对外层六成宽和内层独立分隔，控件复验方向键改变比例、取消保留实际布局与焦点恢复。
- AC-0012：TICK-VALID，re_verified。核对新专项中生产页面的 `five_windows.png` 和 `narrow_six_windows.png`，分别显示真实亮色五窗与暗色六窗，全部画面可见，活动窗有高亮边线和勾标。主题与首帧用例独立复跑通过。
- AC-0013：TICK-VALID，trust_prior。`.scratch/t108/target_theme.log` 通过布局切换、放大还原、边缘点击、草稿内故障、五窗续播和原窗重连输入。

coverage = 10 / 13

verdict: PASS
