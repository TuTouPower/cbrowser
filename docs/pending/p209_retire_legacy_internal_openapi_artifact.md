---
pid: "p209"
slug: "retire_legacy_internal_openapi_artifact"
status: "closed"
resolution: "transferred"
reason: "已核实范围并转交该 task"
fix_ref: "t134"
---
# p209 清理单核架构下已退役的 schemas/openapi/cbrowser_internal.json 与 scripts/export_openapi.py

- 来源：`t131` 代码评审范围外观察（非阻断系统性清理）
- 内容：仓库中仍存留单核架构迁移前的历史内部契约文件 `schemas/openapi/cbrowser_internal.json`（含旧版多容器内部接口与已退役字段）及 `scripts/export_openapi.py`（仍引用已移除的 `cbrowser.api.app`），当前单核门禁与运行路径均不消费这两个遗留文件；因不属于 `t131` 范围，单独登记待办统一评估退役删除并同步清理残留引用。
- 处理：t134；resolution=transferred；reason=已核实范围并转交该 task
