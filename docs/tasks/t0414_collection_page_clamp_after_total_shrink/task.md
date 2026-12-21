# Task spec

## 背景

- 现象：集合页停留在末页删除或移动全部条目后总数收缩、`totalPages` 变小但当前 `page` 未校正，请求越界页返回空 items 并显示假空态。
- 影响：`GlobalFilesPage`（t0411 新增）、`EnvironmentListPage` 与 `ProxyListPage` 共用同形分页状态模式，末页收缩后分页栏与真实页状态脱节。
- 根因：`page` 仅在筛选或页容量变化时重置，未随 `totalPages` 收缩钳制；需在三处页面统一在 `totalPages < page` 时回到有效页并补测试。
- 测试缺口：现有分页测试未覆盖末页全选删除/移动后总数收缩场景，需组件测试断言请求有效页且不渲染假空态。
- 线索：无。
