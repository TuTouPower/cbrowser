# Task spec

## 背景

- 来源：t007 评审遗留（t007_code_f004 修复后 Round 2 残留）

- 内容：会话、页头与 Profile 主表单已走 `t()`；`SettingsPage.tsx`、`ProfileNewPage.tsx` 部分标签/placeholder、`ProfileDetailPage.tsx` 个别 placeholder 及 `useBrowserSession.ts` 阶段错误详情仍为硬编码中/英文。设置页与文件页由 t008 改造，宜在 t008/t011 一并收口并补英文 locale 渲染测试。

- 迁移来源：原 p007
