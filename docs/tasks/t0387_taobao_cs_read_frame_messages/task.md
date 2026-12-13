# Task spec

## 背景

- 现象：淘宝 cs-read 子 iframe 回退以硬编码控件名表过滤，未见过的 static/generic chrome 文本（如「在线客服咨询」「消息设置与通知」）仍穿透为消息；另有三处测试覆盖窄口（jd status 的 user/passport conjunct 与 cart 无-sku 分支、taobao status 的 tracknick/正文 conjunct、wangwang path-segment 锚分支无测、taobao 搜索 spm 三层祖先 JS 无 Python harness 执行证据，仅 node stub DOM 探针跑过）。
- 影响：仅 cs-read 只读回退路径的输出噪声（t0382 code f0020，minor，不阻断 PASS）；测试窄口为 t0382 test f0028/f0029/f0030（minor，行为经探针确认正确，缺交付回归锁）。
- 根因：快照节点无消息容器归属信号，静态 chrome 与真消息同为 static/generic role，只能靠名称表区分；spm 祖先回溯逻辑写在页面 JS 内，Python FakeSession 不执行 JS。
- 测试缺口：补容器作用域读取（按消息容器选择器在子帧内提取）替代名称表；固化 node stub DOM 单测执行 spm JS 六场景；补 jd/taobao status conjunct 与 wangwang path-segment 的参数化断言。
- 线索：t0382 review_test/review_code Round 5-7 的变异探针记录（`.scratch/` 副本已清理）。
