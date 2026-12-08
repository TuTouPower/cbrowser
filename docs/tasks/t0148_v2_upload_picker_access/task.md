# Task spec

## 背景

- 来源：t008 review（storage_and_artifacts AC-0003 改写）

- 内容：baseline spec 原 AC-0003 要求上传文件在容器内 GTK 文件选择对话框中可选择；t008 交付了 `/exchange/uploads` 挂载、容器路径与 UI 管理，但没有验证或实现文件选择器书签/对话框集成。需确认该行为是否仍属 v2 范围：若需要，补文件选择器桥接与真实 Chrome 选择文件验收；若放弃，更新 spec 并记录用户决定。

- 迁移来源：原 p014
