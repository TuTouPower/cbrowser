---
pid: "p179"
slug: "session_details_click_to_copy"
status: "closed"
resolution: "resolved"
reason: "会话详情侧边栏所有值改为点击即复制，移除独立复制按钮（含缺字体 Banner），用原位短暂已复制覆盖层反馈并保持布局高度；TDD 红灯 3/13→绿灯 13/13，npm test 782/782、design:lint/design:check/build 与全量 scripts/run_gates.sh 通过；真实 Docker E2E 因 10 项镜像/缓存前置缺失未执行，沿用用户已批准的替代验收（组件测试+非 E2E 全量门禁）"
fix_ref: "main"
---
# p179 会话详情侧边栏改为点击值即复制并移除复制按钮

- 来源：用户提出（2026-11-30，t116 部署后截图反馈）
- 内容：会话详情侧边栏每个值旁都有独立「复制」按钮；侧边栏窄、长值换行时按钮也换行，形成大量散落的「复制」，占空间且打断阅读。改为直接点击值本身即复制，移除所有独立复制按钮（含缺字体 Banner 内那个）；点击后用原位的短暂「已复制」覆盖层反馈，不改变布局高度；值用 button 语义保证键盘可用。
- 处理：main；resolution=resolved；reason=会话详情侧边栏所有值改为点击即复制，移除独立复制按钮（含缺字体 Banner），用原位短暂已复制覆盖层反馈并保持布局高度；TDD 红灯 3/13→绿灯 13/13，npm test 782/782、design:lint/design:check/build 与全量 scripts/run_gates.sh 通过；真实 Docker E2E 因 10 项镜像/缓存前置缺失未执行，沿用用户已批准的替代验收（组件测试+非 E2E 全量门禁）

## 用户原始诉求

不要搞这么多乱七八糟的复制按钮，应该是用户点击一下自动复制，不需要额外一个复制按钮。好好思考用户交互。
