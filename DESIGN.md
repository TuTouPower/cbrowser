---
name: cbrowser Design System
colors:
  primary: "#2F66E0"
  brand-gradient-start: "#00F0FF"
  brand-gradient-mid: "#0088FF"
  brand-gradient-end: "#0052FF"
  light-background: "#E7EAF1"
  dark-background: "#0C0E13"
  light-surface: "#FFFFFF"
  dark-surface: "#1F232C"
  light-surface-raised: "#FFFFFF"
  dark-surface-raised: "#2B313C"
  light-surface-subtle: "#F1F4F9"
  dark-surface-subtle: "#262B34"
  light-surface-hover: "#E9EDF4"
  dark-surface-hover: "#363C48"
  light-sidebar: "#F1F4F9"
  dark-sidebar: "#090B10"
  light-stage: "#DDE3EC"
  dark-stage: "#07080A"
  light-on-surface: "#232A38"
  dark-on-surface: "#E9ECF3"
  light-on-surface-muted: "#5C6478"
  dark-on-surface-muted: "#A3ABBA"
  light-on-surface-subtle: "#61687B"
  dark-on-surface-subtle: "#929AA7"
  light-outline: "#E6EAF1"
  dark-outline: "#2A2F3A"
  light-outline-strong: "#D3D9E4"
  dark-outline-strong: "#3A4150"
  light-accent: "#2F66E0"
  dark-accent: "#5B8DFF"
  light-accent-soft: "#EEF3FF"
  dark-accent-soft: "#29344E"
  light-on-accent: "#FFFFFF"
  dark-on-accent: "#0B1220"
  light-danger: "#CA2323"
  dark-danger: "#F0564D"
  light-danger-soft: "#FEE2E2"
  dark-danger-soft: "#3A1A18"
  light-warning: "#8D5F15"
  dark-warning: "#F7B53C"
  light-warning-soft: "#FDF1DC"
  dark-warning-soft: "#33270F"
  light-success: "#0E6B32"
  dark-success: "#34D399"
  light-success-soft: "#E6F7ED"
  dark-success-soft: "#112E22"
  light-overlay: "#0B12208C"
  dark-overlay: "#05070AC7"
  light-focus: "#2F66E0"
  dark-focus: "#5B8DFF"
  light-brand-ink: "#000000"
  dark-brand-ink: "#FFFFFF"
  light-group-slate: "#64748B"
  dark-group-slate: "#94A3B8"
  light-group-blue: "#2F66E0"
  dark-group-blue: "#5B8DFF"
  light-group-teal: "#0C8F8E"
  dark-group-teal: "#2CC9BD"
  light-group-green: "#149443"
  dark-group-green: "#34D27B"
  light-group-amber: "#AC7603"
  dark-group-amber: "#F5C84B"
  light-group-orange: "#DE530B"
  dark-group-orange: "#FF9D4D"
  light-group-red: "#DC2626"
  dark-group-red: "#FF6B6B"
  light-group-violet: "#6F5CF6"
  dark-group-violet: "#9A80FF"
typography:
  headline-lg:
    fontFamily: Inter Variable
    fontSize: 21px
    fontWeight: 600
    lineHeight: "1.3"
    letterSpacing: -0.01em
  headline-md:
    fontFamily: Inter Variable
    fontSize: 17px
    fontWeight: 600
    lineHeight: "1.35"
    letterSpacing: -0.01em
  title-sm:
    fontFamily: Inter Variable
    fontSize: 15px
    fontWeight: 600
    lineHeight: "1.4"
  body-md:
    fontFamily: Inter Variable
    fontSize: 13.5px
    fontWeight: 450
    lineHeight: "1.5"
  body-sm:
    fontFamily: Inter Variable
    fontSize: 12.5px
    fontWeight: 450
    lineHeight: "1.5"
  label-md:
    fontFamily: Inter Variable
    fontSize: 12.5px
    fontWeight: 550
    lineHeight: "1.35"
  label-sm:
    fontFamily: Inter Variable
    fontSize: 11.5px
    fontWeight: 550
    lineHeight: "1.35"
  mono-md:
    fontFamily: JetBrains Mono Variable
    fontSize: 12.5px
    fontWeight: 450
    lineHeight: "1.55"
  mono-caps:
    fontFamily: JetBrains Mono Variable
    fontSize: 10.5px
    fontWeight: 650
    lineHeight: "1.2"
    letterSpacing: 0.06em
rounded:
  sm: 6px
  md: 10px
  lg: 14px
  xl: 18px
  full: 9999px
spacing:
  none: 0px
  2xs: 2px
  xs: 4px
  sm: 8px
  md: 12px
  lg: 16px
  xl: 24px
  2xl: 32px
components:
  app-light:
    backgroundColor: "{colors.light-background}"
    textColor: "{colors.light-on-surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "48px"
  app-dark:
    backgroundColor: "{colors.dark-background}"
    textColor: "{colors.dark-on-surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "48px"
  sidebar-light:
    backgroundColor: "{colors.light-sidebar}"
    textColor: "{colors.light-on-surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  sidebar-dark:
    backgroundColor: "{colors.dark-sidebar}"
    textColor: "{colors.dark-on-surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  nav-item-light:
    backgroundColor: "{colors.light-sidebar}"
    textColor: "{colors.light-on-surface-muted}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "36px"
  nav-item-dark:
    backgroundColor: "{colors.dark-sidebar}"
    textColor: "{colors.dark-on-surface-muted}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "36px"
  nav-item-active-light:
    backgroundColor: "{colors.light-accent-soft}"
    textColor: "{colors.light-on-surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  nav-item-active-dark:
    backgroundColor: "{colors.dark-accent-soft}"
    textColor: "{colors.dark-on-surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  card-light:
    backgroundColor: "{colors.light-surface}"
    textColor: "{colors.light-on-surface}"
    rounded: "{rounded.lg}"
    padding: "{spacing.md}"
  card-dark:
    backgroundColor: "{colors.dark-surface}"
    textColor: "{colors.dark-on-surface}"
    rounded: "{rounded.lg}"
    padding: "{spacing.md}"
  environment-card-light:
    backgroundColor: "{colors.light-surface}"
    textColor: "{colors.light-on-surface}"
    rounded: "{rounded.lg}"
    padding: "{spacing.md}"
  environment-card-dark:
    backgroundColor: "{colors.dark-surface}"
    textColor: "{colors.dark-on-surface}"
    rounded: "{rounded.lg}"
    padding: "{spacing.md}"
  modal-light:
    backgroundColor: "{colors.light-surface-raised}"
    textColor: "{colors.light-on-surface}"
    rounded: "{rounded.xl}"
    padding: "{spacing.md}"
  modal-dark:
    backgroundColor: "{colors.dark-surface-raised}"
    textColor: "{colors.dark-on-surface}"
    rounded: "{rounded.xl}"
    padding: "{spacing.md}"
  popover-light:
    backgroundColor: "{colors.light-surface-raised}"
    textColor: "{colors.light-on-surface}"
    rounded: "{rounded.lg}"
    padding: "{spacing.md}"
    width: "288px"
  popover-dark:
    backgroundColor: "{colors.dark-surface-raised}"
    textColor: "{colors.dark-on-surface}"
    rounded: "{rounded.lg}"
    padding: "{spacing.md}"
    width: "288px"
  toast-light:
    backgroundColor: "{colors.light-surface-raised}"
    textColor: "{colors.light-on-surface}"
    rounded: "{rounded.lg}"
    padding: "{spacing.md}"
  toast-dark:
    backgroundColor: "{colors.dark-surface-raised}"
    textColor: "{colors.dark-on-surface}"
    rounded: "{rounded.lg}"
    padding: "{spacing.md}"
  tooltip-light:
    backgroundColor: "{colors.light-surface-raised}"
    textColor: "{colors.light-on-surface}"
    rounded: "{rounded.sm}"
    padding: "{spacing.md}"
  tooltip-dark:
    backgroundColor: "{colors.dark-surface-raised}"
    textColor: "{colors.dark-on-surface}"
    rounded: "{rounded.sm}"
    padding: "{spacing.md}"
  table-header-light:
    backgroundColor: "{colors.light-surface-subtle}"
    textColor: "{colors.light-on-surface-muted}"
    rounded: "{rounded.lg}"
    padding: "{spacing.md}"
  table-header-dark:
    backgroundColor: "{colors.dark-surface-subtle}"
    textColor: "{colors.dark-on-surface-muted}"
    rounded: "{rounded.lg}"
    padding: "{spacing.md}"
  table-row-light:
    backgroundColor: "{colors.light-surface}"
    textColor: "{colors.light-on-surface}"
    rounded: "{rounded.lg}"
    padding: "{spacing.md}"
    height: "56px"
  table-row-dark:
    backgroundColor: "{colors.dark-surface}"
    textColor: "{colors.dark-on-surface}"
    rounded: "{rounded.lg}"
    padding: "{spacing.md}"
    height: "56px"
  table-row-selected-light:
    backgroundColor: "{colors.light-accent-soft}"
    textColor: "{colors.light-on-surface}"
    rounded: "{rounded.lg}"
    padding: "{spacing.md}"
  table-row-selected-dark:
    backgroundColor: "{colors.dark-accent-soft}"
    textColor: "{colors.dark-on-surface}"
    rounded: "{rounded.lg}"
    padding: "{spacing.md}"
  table-row-hover-light:
    backgroundColor: "{colors.light-surface-hover}"
    textColor: "{colors.light-on-surface}"
    rounded: "{rounded.lg}"
    padding: "{spacing.md}"
  table-row-hover-dark:
    backgroundColor: "{colors.dark-surface-hover}"
    textColor: "{colors.dark-on-surface}"
    rounded: "{rounded.lg}"
    padding: "{spacing.md}"
  input-light:
    backgroundColor: "{colors.light-surface}"
    textColor: "{colors.light-on-surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "36px"
  input-dark:
    backgroundColor: "{colors.dark-surface}"
    textColor: "{colors.dark-on-surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "36px"
  select-light:
    backgroundColor: "{colors.light-surface}"
    textColor: "{colors.light-on-surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "36px"
  select-dark:
    backgroundColor: "{colors.dark-surface}"
    textColor: "{colors.dark-on-surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "36px"
  search-field-light:
    backgroundColor: "{colors.light-surface}"
    textColor: "{colors.light-on-surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "36px"
    width: "224px"
  search-field-dark:
    backgroundColor: "{colors.dark-surface}"
    textColor: "{colors.dark-on-surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "36px"
    width: "224px"
  checkbox-light:
    backgroundColor: "{colors.light-surface}"
    textColor: "{colors.light-on-surface}"
    rounded: "{rounded.sm}"
    padding: "{spacing.md}"
    size: "16px"
  checkbox-dark:
    backgroundColor: "{colors.dark-surface}"
    textColor: "{colors.dark-on-surface}"
    rounded: "{rounded.sm}"
    padding: "{spacing.md}"
    size: "16px"
  switch-light:
    backgroundColor: "{colors.light-surface}"
    textColor: "{colors.light-on-surface}"
    rounded: "{rounded.full}"
    padding: "{spacing.md}"
    width: "36px"
    height: "20px"
    size: "16px"
  switch-dark:
    backgroundColor: "{colors.dark-surface}"
    textColor: "{colors.dark-on-surface}"
    rounded: "{rounded.full}"
    padding: "{spacing.md}"
    width: "36px"
    height: "20px"
    size: "16px"
  icon-button-light:
    backgroundColor: "{colors.light-surface}"
    textColor: "{colors.light-on-surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "36px"
    width: "36px"
  icon-button-dark:
    backgroundColor: "{colors.dark-surface}"
    textColor: "{colors.dark-on-surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "36px"
    width: "36px"
  button-ghost-light:
    backgroundColor: "{colors.light-surface}"
    textColor: "{colors.light-on-surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "36px"
  button-ghost-dark:
    backgroundColor: "{colors.dark-surface}"
    textColor: "{colors.dark-on-surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "36px"
  button-secondary-light:
    backgroundColor: "{colors.light-surface-subtle}"
    textColor: "{colors.light-on-surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "36px"
  button-secondary-dark:
    backgroundColor: "{colors.dark-surface-subtle}"
    textColor: "{colors.dark-on-surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "36px"
  menu-item-light:
    backgroundColor: "{colors.light-surface}"
    textColor: "{colors.light-on-surface}"
    rounded: "{rounded.sm}"
    padding: "{spacing.md}"
    height: "32px"
  menu-item-dark:
    backgroundColor: "{colors.dark-surface}"
    textColor: "{colors.dark-on-surface}"
    rounded: "{rounded.sm}"
    padding: "{spacing.md}"
    height: "32px"
  empty-state-light:
    backgroundColor: "{colors.light-background}"
    textColor: "{colors.light-on-surface-muted}"
    rounded: "{rounded.lg}"
    padding: "{spacing.md}"
  empty-state-dark:
    backgroundColor: "{colors.dark-background}"
    textColor: "{colors.dark-on-surface-muted}"
    rounded: "{rounded.lg}"
    padding: "{spacing.md}"
  button-primary-light:
    backgroundColor: "{colors.light-accent}"
    textColor: "{colors.light-on-accent}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "36px"
  button-primary-dark:
    backgroundColor: "{colors.dark-accent}"
    textColor: "{colors.dark-on-accent}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "36px"
  button-connect-light:
    backgroundColor: "{colors.light-accent}"
    textColor: "{colors.light-on-accent}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "36px"
  button-connect-dark:
    backgroundColor: "{colors.dark-accent}"
    textColor: "{colors.dark-on-accent}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "36px"
  button-danger-light:
    backgroundColor: "{colors.light-danger}"
    textColor: "{colors.light-on-accent}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "36px"
  button-danger-dark:
    backgroundColor: "{colors.dark-danger}"
    textColor: "{colors.dark-on-accent}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "36px"
  button-stop-light:
    backgroundColor: "{colors.light-danger}"
    textColor: "{colors.light-on-accent}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "36px"
  button-stop-dark:
    backgroundColor: "{colors.dark-danger}"
    textColor: "{colors.dark-on-accent}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "36px"
  button-primary-hover-light:
    backgroundColor: "{colors.light-accent}"
    textColor: "{colors.light-on-accent}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "36px"
  button-primary-hover-dark:
    backgroundColor: "{colors.dark-accent}"
    textColor: "{colors.dark-on-accent}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "36px"
  button-primary-disabled-light:
    backgroundColor: "{colors.light-surface-subtle}"
    textColor: "{colors.light-on-surface-muted}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "36px"
  button-primary-disabled-dark:
    backgroundColor: "{colors.dark-surface-subtle}"
    textColor: "{colors.dark-on-surface-muted}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
    height: "36px"
  button-primary-small-light:
    backgroundColor: "{colors.light-accent}"
    textColor: "{colors.light-on-accent}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  button-primary-small-dark:
    backgroundColor: "{colors.dark-accent}"
    textColor: "{colors.dark-on-accent}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  status-badge-running-light:
    backgroundColor: "{colors.light-success-soft}"
    textColor: "{colors.light-success}"
    rounded: "{rounded.sm}"
    padding: "{spacing.md}"
  status-badge-running-dark:
    backgroundColor: "{colors.dark-success-soft}"
    textColor: "{colors.dark-success}"
    rounded: "{rounded.sm}"
    padding: "{spacing.md}"
  status-badge-transition-light:
    backgroundColor: "{colors.light-warning-soft}"
    textColor: "{colors.light-warning}"
    rounded: "{rounded.sm}"
    padding: "{spacing.md}"
  status-badge-transition-dark:
    backgroundColor: "{colors.dark-warning-soft}"
    textColor: "{colors.dark-warning}"
    rounded: "{rounded.sm}"
    padding: "{spacing.md}"
  status-badge-error-light:
    backgroundColor: "{colors.light-danger-soft}"
    textColor: "{colors.light-danger}"
    rounded: "{rounded.sm}"
    padding: "{spacing.md}"
  status-badge-error-dark:
    backgroundColor: "{colors.dark-danger-soft}"
    textColor: "{colors.dark-danger}"
    rounded: "{rounded.sm}"
    padding: "{spacing.md}"
  status-badge-stopped-light:
    backgroundColor: "{colors.light-surface-subtle}"
    textColor: "{colors.light-on-surface-muted}"
    rounded: "{rounded.sm}"
    padding: "{spacing.md}"
  status-badge-stopped-dark:
    backgroundColor: "{colors.dark-surface-subtle}"
    textColor: "{colors.dark-on-surface-muted}"
    rounded: "{rounded.sm}"
    padding: "{spacing.md}"
  group-chip-light:
    backgroundColor: "{colors.light-surface-subtle}"
    textColor: "{colors.light-on-surface}"
    rounded: "{rounded.sm}"
    padding: "{spacing.md}"
    size: "8px"
  group-chip-dark:
    backgroundColor: "{colors.dark-surface-subtle}"
    textColor: "{colors.dark-on-surface}"
    rounded: "{rounded.sm}"
    padding: "{spacing.md}"
    size: "8px"
  protocol-chip-light:
    backgroundColor: "{colors.light-surface-subtle}"
    textColor: "{colors.light-on-surface-muted}"
    rounded: "{rounded.sm}"
    padding: "{spacing.md}"
  protocol-chip-dark:
    backgroundColor: "{colors.dark-surface-subtle}"
    textColor: "{colors.dark-on-surface-muted}"
    rounded: "{rounded.sm}"
    padding: "{spacing.md}"
  region-code-light:
    backgroundColor: "{colors.light-surface-subtle}"
    textColor: "{colors.light-on-surface-muted}"
    rounded: "{rounded.sm}"
    padding: "{spacing.md}"
  region-code-dark:
    backgroundColor: "{colors.dark-surface-subtle}"
    textColor: "{colors.dark-on-surface-muted}"
    rounded: "{rounded.sm}"
    padding: "{spacing.md}"
  banner-warning-light:
    backgroundColor: "{colors.light-warning-soft}"
    textColor: "{colors.light-on-surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  banner-warning-dark:
    backgroundColor: "{colors.dark-warning-soft}"
    textColor: "{colors.dark-on-surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  banner-danger-light:
    backgroundColor: "{colors.light-danger-soft}"
    textColor: "{colors.light-on-surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  banner-danger-dark:
    backgroundColor: "{colors.dark-danger-soft}"
    textColor: "{colors.dark-on-surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  session-header-light:
    backgroundColor: "{colors.light-surface}"
    textColor: "{colors.light-on-surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  session-header-dark:
    backgroundColor: "{colors.dark-surface}"
    textColor: "{colors.dark-on-surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  session-stage-light:
    backgroundColor: "{colors.light-stage}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  session-stage-dark:
    backgroundColor: "{colors.dark-stage}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  session-details-panel-light:
    backgroundColor: "{colors.light-surface}"
    textColor: "{colors.light-on-surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  session-details-panel-dark:
    backgroundColor: "{colors.dark-surface}"
    textColor: "{colors.dark-on-surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  brand-mark-light:
    backgroundColor: "{colors.primary}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  brand-mark-dark:
    backgroundColor: "{colors.primary}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  divider-light:
    backgroundColor: "{colors.light-outline}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  divider-dark:
    backgroundColor: "{colors.dark-outline}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  scrollbar-thumb-light:
    backgroundColor: "{colors.light-outline-strong}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  scrollbar-thumb-dark:
    backgroundColor: "{colors.dark-outline-strong}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  modal-backdrop-light:
    backgroundColor: "{colors.light-overlay}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  modal-backdrop-dark:
    backgroundColor: "{colors.dark-overlay}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  focus-ring-light:
    backgroundColor: "{colors.light-focus}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  focus-ring-dark:
    backgroundColor: "{colors.dark-focus}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  danger-dot-light:
    backgroundColor: "{colors.light-danger}"
    rounded: "{rounded.full}"
    padding: "{spacing.md}"
  danger-dot-dark:
    backgroundColor: "{colors.dark-danger}"
    rounded: "{rounded.full}"
    padding: "{spacing.md}"
  warning-dot-light:
    backgroundColor: "{colors.light-warning}"
    rounded: "{rounded.full}"
    padding: "{spacing.md}"
  warning-dot-dark:
    backgroundColor: "{colors.dark-warning}"
    rounded: "{rounded.full}"
    padding: "{spacing.md}"
  helper-text-light:
    textColor: "{colors.light-on-surface-subtle}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  helper-text-dark:
    textColor: "{colors.dark-on-surface-subtle}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  group-swatch-slate-light:
    backgroundColor: "{colors.light-group-slate}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  group-swatch-slate-dark:
    backgroundColor: "{colors.dark-group-slate}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  group-swatch-blue-light:
    backgroundColor: "{colors.light-group-blue}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  group-swatch-blue-dark:
    backgroundColor: "{colors.dark-group-blue}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  group-swatch-teal-light:
    backgroundColor: "{colors.light-group-teal}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  group-swatch-teal-dark:
    backgroundColor: "{colors.dark-group-teal}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  group-swatch-green-light:
    backgroundColor: "{colors.light-group-green}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  group-swatch-green-dark:
    backgroundColor: "{colors.dark-group-green}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  group-swatch-amber-light:
    backgroundColor: "{colors.light-group-amber}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  group-swatch-amber-dark:
    backgroundColor: "{colors.dark-group-amber}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  group-swatch-orange-light:
    backgroundColor: "{colors.light-group-orange}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  group-swatch-orange-dark:
    backgroundColor: "{colors.dark-group-orange}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  group-swatch-red-light:
    backgroundColor: "{colors.light-group-red}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  group-swatch-red-dark:
    backgroundColor: "{colors.dark-group-red}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  group-swatch-violet-light:
    backgroundColor: "{colors.light-group-violet}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  group-swatch-violet-dark:
    backgroundColor: "{colors.dark-group-violet}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  icon-xs:
    size: "12px"
  icon-sm:
    size: "14px"
  icon-md:
    size: "16px"
  icon-lg:
    size: "20px"
  icon-xl:
    size: "24px"
  icon-2xl:
    size: "32px"
  icon-3xl:
    size: "48px"
  brand-swatch-gradient-start:
    backgroundColor: "{colors.brand-gradient-start}"
  brand-swatch-gradient-mid:
    backgroundColor: "{colors.brand-gradient-mid}"
  brand-swatch-gradient-end:
    backgroundColor: "{colors.brand-gradient-end}"
  favicon-light:
    backgroundColor: "{colors.light-brand-ink}"
  favicon-dark:
    backgroundColor: "{colors.dark-brand-ink}"

---

## Overview

cbrowser 的 UI 设计权威。`DESIGN.md` 是唯一颜色、字体、间距、圆角与组件来源；`npm run design:tokens` 从本文件生成 `src/frontend/src/styles/design_tokens.css`（Tailwind 4 `@theme`）。面向单用户极简高效体验，采用冷灰基调、Inter 字体、高字重标题与柔和阴影，让布局自身表达信息层级，去除冗余次级标签、面包屑导航与内部 ID 展示；业务代码只用语义 token，不写颜色字面量。

## Colors

颜色全部以 hex 定义。`primary` 是与模式无关的品牌色（`#2F66E0`），只由 `brand-mark` 引用。其余颜色角色以 `light-` / `dark-` 成对出现，两套角色名集合必须完全相同；组件以 `<component>-light` / `<component>-dark` 成对定义并只引用同模式 token。

### Modes

亮暗双模式约定（plan 4.2）：`primary` 与 `brand-*`（logo 渐变 `brand-gradient-start/mid/end`、favicon 与菜单栏图标墨色 `brand-ink` 的亮暗值）为品牌色，`primary` 模式无关、`brand-ink` 按模式成对；`light-<role>` 与 `dark-<role>` 成对且角色名集合相同；涉及颜色的组件成对定义 `<component>-light` / `<component>-dark`，状态变体写作 `<component>-<state>-light` / `<component>-<state>-dark`；字体、间距、圆角与模式无关，只定义一次。生成器在生成前校验角色集合相等、无未解析引用、且颜色 token 只能是 `primary`、`brand-*` 或带模式前缀。上游规范支持多模式时只改 token 写法与生成器，业务代码不变。logo 与 favicon 由生成器按品牌 token 生成到 `public/`，`public/`、`index.html` 与 `theme_boot.js` 中的颜色字面量必须是 token 值（生成器扫描，非 token 值即失败；`public/selkies/` 为构建投放的官方 Selkies 网页资产，不在扫描内）。

语义：`background` 页面底色（亮 `#E7EAF1` / 暗 `#0C0E13`）、`surface` 卡片/表格/面板（亮 `#FFFFFF` / 暗 `#1F232C`）、`surface-raised` 浮层（亮 `#FFFFFF` / 暗 `#2B313C`）、`surface-subtle` 表头/次级区块（亮 `#F1F4F9` / 暗 `#262B34`）、`surface-hover` 悬停（亮 `#E9EDF4` / 暗 `#363C48`）、`sidebar` 侧栏（亮 `#F1F4F9` / 暗 `#090B10`）、`stage` 会话画面区（亮 `#DDE3EC` / 暗 `#07080A`）、`outline` 边框（亮 `#E6EAF1` / 暗 `#2A2F3A`）、`outline-strong` 强调边框（亮 `#D3D9E4` / 暗 `#3A4150`）、`accent` 唯一强调色（亮 `#2F66E0` / 暗 `#5B8DFF`）、`accent-soft` 强调浅底（亮 `#EEF3FF` / 暗 `#29344E`）、`danger` 危险（亮 `#CA2323` / 暗 `#F0564D`）、`warning` 警示（亮 `#8D5F15` / 暗 `#F7B53C`）、`overlay` 遮罩、`focus` 焦点环、`group-<hue>` 8 个分组色相。状态必须有文字或图标，不能只靠颜色；两种模式下所有文字与背景组合达 WCAG AA（正文 4.5:1）。

## Typography

UI 字体 Inter Variable，技术数据字体 JetBrains Mono Variable，均经 `@fontsource` 随前端产物自托管。中文回退栈 `"PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif`。最小字号 10.5px（`mono-caps`）。端口、版本号、种子、host 一律用 mono 字体；不向用户展示内部环境编号（`#0001`）、环境 ID 或字体集 SHA256 哈希。生成器从 `body-md` 与 `mono-md` 派生字体栈，并将 `fontSize`、`fontWeight`、`lineHeight` 与 `letterSpacing` 统一落到 Tailwind 4 `--text-*` 变量体系。

## Layout

间距基准 4px（`xs` 到 `2xl`），根视口统一采用 `h-dvh`（避免移动与桌面动态栏位裁切）。左侧栏顶部放主导航（环境管理 / 代理管理 / 工作台），左下角固定放置「设置」入口（主题切换与语言切换收敛于设置页内）；侧栏默认 232px，可拖宽 200–360px（双击分隔条恢复默认宽度），折叠为 72px 图标栏（折叠态隐藏折叠按钮，点击左上角应用图标即可展开），状态存 `cbrowser.sidebar.width` 与 `cbrowser.sidebar.collapsed`。常规管理页面最大宽度 1600px；工作台会话页最大化浏览器画面区（仅保留 `xs` 4px 边距），右侧详情面板默认收起。控件高度常规 36px、小号 30px，表格行高 56px。所有列表/表格视图均提供图标化的列表/卡片视图切换按钮。桌面优先（≥1024px），窄屏侧栏改抽屉。微交互采用强减速曲线 `cubic-bezier(0.23, 1, 0.32, 1)`（140–200ms，退场提速约 20%）与 `active:scale-[0.97]` 按压反馈；空间状态切换（分段滑块、标签页、折叠面板、列表重排）采用可打断物理弹簧与共享 `layoutId` 滑移高亮，动态数字启用 `tabular-nums` 等宽滚轮过渡，全局包裹 `MotionConfig` 遵守 `prefers-reduced-motion`。

分屏工作台使用一条共享工具栏。窗格之间用紧凑间距和细边界分开，当前窗使用 `accent` 轮廓与勾形标记，空余画面使用 `stage`。预设卡片只含布局线框和方位短名称，选中卡片使用 `accent-soft` 底色及勾形标记。布局编辑器以相同比例呈现带环境名的矩形，拖动落点用轮廓、区域填充和动作标签表示。

## Elevation & Depth

采用光学多层发丝阴影替代沉重的单像素纯灰方框：浅色模式下以微弱 `1px` 光学边线叠加柔和环境扩散阴影塑造轻盈层次；深色模式下叠加微弱顶部内高光（`inset 0 1px 0`）与深色投影确立边缘清晰度。由生成器解析本节表格并输出 `--shadow-*` 变量（亮色默认，`.dark` 覆盖），业务代码使用 `shadow-card`、`shadow-pill`、`shadow-lg`、`shadow-xl` 工具类。嵌套圆角遵循同心曲率（`outerRadius = innerRadius + padding`：`xl 18` 模态框 -> `lg 14` 卡片/浮层 -> `md 10` 控件/行 -> `sm 6` 菜单项/徽章）。

|token|light|dark|
|---|---|---|
|card|0 0 0 1px rgba(20, 30, 60, 0.06), 0 2px 8px rgba(20, 30, 60, 0.04), 0 8px 24px rgba(20, 30, 60, 0.03)|inset 0 1px 0 rgba(255, 255, 255, 0.06), 0 0 0 1px rgba(255, 255, 255, 0.07), 0 4px 16px rgba(0, 0, 0, 0.36)|
|pill|0 0 0 1px rgba(20, 30, 60, 0.05), 0 1px 3px rgba(20, 30, 60, 0.08)|inset 0 1px 0 rgba(255, 255, 255, 0.1), 0 1px 3px rgba(0, 0, 0, 0.45)|
|lg|0 0 0 1px rgba(20, 30, 60, 0.07), 0 6px 16px rgba(20, 30, 60, 0.08), 0 14px 36px rgba(20, 30, 60, 0.12)|inset 0 1px 0 rgba(255, 255, 255, 0.08), 0 0 0 1px rgba(255, 255, 255, 0.09), 0 12px 38px rgba(0, 0, 0, 0.56)|
|xl|0 0 0 1px rgba(20, 30, 60, 0.08), 0 8px 24px rgba(20, 30, 60, 0.08), 0 24px 64px -12px rgba(23, 33, 68, 0.26)|inset 0 1px 0 rgba(255, 255, 255, 0.1), 0 0 0 1px rgba(255, 255, 255, 0.1), 0 24px 64px -12px rgba(0, 0, 0, 0.68)|

## Shapes

圆角 `sm 6`（状态标签、分组标签、复选框）、`md 10`（按钮、输入框、下拉框）、`lg 14`（表格、卡片、浮层）、`xl 18`（弹窗）、`full 9999`（圆形）。每个 component 的圆角归属见下表，生成器逐项断言表中归属与 components 定义一致，不一致时 `design:check` 失败。

|component|rounded|
|---|---|
|app|md|
|sidebar|md|
|nav-item|md|
|nav-item-active|md|
|card|lg|
|environment-card|lg|
|modal|xl|
|popover|lg|
|toast|lg|
|tooltip|sm|
|table-header|lg|
|table-row|lg|
|table-row-selected|lg|
|table-row-hover|lg|
|input|md|
|select|md|
|search-field|md|
|checkbox|sm|
|switch|full|
|icon-button|md|
|button-ghost|md|
|button-secondary|md|
|menu-item|sm|
|empty-state|lg|
|button-primary|md|
|button-connect|md|
|button-danger|md|
|button-stop|md|
|button-primary-hover|md|
|button-primary-disabled|md|
|button-primary-small|md|
|status-badge-running|sm|
|status-badge-transition|sm|
|status-badge-error|sm|
|status-badge-stopped|sm|
|group-chip|sm|
|protocol-chip|sm|
|region-code|sm|
|banner-warning|md|
|banner-danger|md|
|session-header|md|
|session-stage|md|
|session-details-panel|md|
|brand-mark|md|
|divider|md|
|scrollbar-thumb|md|
|modal-backdrop|md|
|focus-ring|md|
|danger-dot|full|
|warning-dot|full|
|helper-text|md|
|group-swatch-slate|md|
|group-swatch-blue|md|
|group-swatch-teal|md|
|group-swatch-green|md|
|group-swatch-amber|md|
|group-swatch-orange|md|
|group-swatch-red|md|
|group-swatch-violet|md|

## Components

组件按 4.2 成对定义：按钮族（`button-primary`、`button-secondary`、`button-ghost`、`button-danger`、`button-connect`、`button-stop` 及 hover/disabled/小号变体）、`icon-button`、`input`、`select`、`search-field`、`checkbox`、`switch`、`nav-item`、`nav-item-active`、`sidebar`、`table-header`、`table-row`、`table-row-selected`、`card`、`environment-card`、四态 `status-badge`、`group-chip`、`protocol-chip`、`region-code`、`modal`、`popover`、`menu-item`、`toast`、`tooltip`、`empty-state`、`banner-warning`、`banner-danger`、`session-header`、`session-stage`、`session-details-panel`、`brand-mark`，以及分组色板 `group-swatch-*` 与纯色标记 `divider` / `scrollbar-thumb` / `modal-backdrop` / `focus-ring` / `danger-dot` / `warning-dot`。Dialog、DropdownMenu、Popover、Tooltip 基于 Radix 原语，Toast 全局单实例。数字输入框隐藏浏览器原生加减微调按钮以适配深浅色模式。

组件尺寸规格（控件高度、浮层宽度、图标尺寸等）写在 components 条目的 `height` / `width` / `size` 字段（官方子 token），与模式无关、成对条目取值相同；生成器导出 `--component-<name>-<prop>` 组件级变量（圆角同时导出 `-radius`），业务代码引用变量，不写数值尺寸。图标尺寸阶梯为仅尺寸条目 `icon-xs`（12）/ `icon-sm`（14）/ `icon-md`（16）/ `icon-lg`（20）/ `icon-xl`（24）/ `icon-2xl`（32）/ `icon-3xl`（48）。`brand-swatch-gradient-*` 与 `favicon-light/dark` 为品牌 token 的登记条目，使品牌色被组件引用。

## Contrast

对比度门禁（WCAG AA）：正文文字对阈值 4.5:1，承载信息的图形对阈值 3.0:1。components 中成对的 textColor / backgroundColor 由官方 linter 与生成器共同校验；仅 textColor 的 component 对同模式 background / surface / surface-raised / surface-subtle 四种底色校验。下表声明 components 之外、代码中直接以 token 类使用的角色对（`text-warning` 等文字色与状态点、分组色点、焦点环等图形色），生成器逐对计算，任一低于阈值即失败。divider、scrollbar-thumb、modal-backdrop、session-stage 为装饰或结构元素，不承载信息，不入对比度对。

|foreground|background|kind|
|---|---|---|
|{colors.light-warning}|{colors.light-background}|text|
|{colors.light-warning}|{colors.light-surface}|text|
|{colors.dark-warning}|{colors.dark-background}|text|
|{colors.dark-warning}|{colors.dark-surface}|text|
|{colors.light-danger}|{colors.light-background}|text|
|{colors.light-danger}|{colors.light-surface}|text|
|{colors.dark-danger}|{colors.dark-background}|text|
|{colors.dark-danger}|{colors.dark-surface}|text|
|{colors.light-accent}|{colors.light-surface}|text|
|{colors.light-accent}|{colors.light-surface-subtle}|text|
|{colors.dark-accent}|{colors.dark-surface}|text|
|{colors.dark-accent}|{colors.dark-surface-subtle}|text|
|{colors.light-success}|{colors.light-background}|text|
|{colors.light-success}|{colors.light-surface}|text|
|{colors.light-success}|{colors.light-surface-raised}|text|
|{colors.light-success}|{colors.light-surface-subtle}|text|
|{colors.dark-success}|{colors.dark-background}|text|
|{colors.dark-success}|{colors.dark-surface}|text|
|{colors.dark-success}|{colors.dark-surface-raised}|text|
|{colors.dark-success}|{colors.dark-surface-subtle}|text|
|{colors.light-warning}|{colors.light-background}|graphic|
|{colors.light-warning}|{colors.light-surface}|graphic|
|{colors.dark-warning}|{colors.dark-background}|graphic|
|{colors.dark-warning}|{colors.dark-surface}|graphic|
|{colors.light-danger}|{colors.light-background}|graphic|
|{colors.light-danger}|{colors.light-surface}|graphic|
|{colors.light-danger}|{colors.light-stage}|graphic|
|{colors.dark-danger}|{colors.dark-background}|graphic|
|{colors.dark-danger}|{colors.dark-surface}|graphic|
|{colors.dark-danger}|{colors.dark-stage}|graphic|
|{colors.light-accent}|{colors.light-background}|graphic|
|{colors.light-accent}|{colors.light-surface}|graphic|
|{colors.light-accent}|{colors.light-stage}|graphic|
|{colors.dark-accent}|{colors.dark-background}|graphic|
|{colors.dark-accent}|{colors.dark-surface}|graphic|
|{colors.dark-accent}|{colors.dark-stage}|graphic|
|{colors.light-success}|{colors.light-background}|graphic|
|{colors.light-success}|{colors.light-surface}|graphic|
|{colors.light-success}|{colors.light-surface-raised}|graphic|
|{colors.light-success}|{colors.light-stage}|graphic|
|{colors.dark-success}|{colors.dark-background}|graphic|
|{colors.dark-success}|{colors.dark-surface}|graphic|
|{colors.dark-success}|{colors.dark-surface-raised}|graphic|
|{colors.dark-success}|{colors.dark-stage}|graphic|
|{colors.light-focus}|{colors.light-background}|graphic|
|{colors.light-focus}|{colors.light-surface}|graphic|
|{colors.dark-focus}|{colors.dark-background}|graphic|
|{colors.dark-focus}|{colors.dark-surface}|graphic|
|{colors.light-group-slate}|{colors.light-background}|graphic|
|{colors.light-group-slate}|{colors.light-surface}|graphic|
|{colors.dark-group-slate}|{colors.dark-background}|graphic|
|{colors.dark-group-slate}|{colors.dark-surface}|graphic|
|{colors.light-group-blue}|{colors.light-background}|graphic|
|{colors.light-group-blue}|{colors.light-surface}|graphic|
|{colors.dark-group-blue}|{colors.dark-background}|graphic|
|{colors.dark-group-blue}|{colors.dark-surface}|graphic|
|{colors.light-group-teal}|{colors.light-background}|graphic|
|{colors.light-group-teal}|{colors.light-surface}|graphic|
|{colors.dark-group-teal}|{colors.dark-background}|graphic|
|{colors.dark-group-teal}|{colors.dark-surface}|graphic|
|{colors.light-group-green}|{colors.light-background}|graphic|
|{colors.light-group-green}|{colors.light-surface}|graphic|
|{colors.dark-group-green}|{colors.dark-background}|graphic|
|{colors.dark-group-green}|{colors.dark-surface}|graphic|
|{colors.light-group-amber}|{colors.light-background}|graphic|
|{colors.light-group-amber}|{colors.light-surface}|graphic|
|{colors.dark-group-amber}|{colors.dark-background}|graphic|
|{colors.dark-group-amber}|{colors.dark-surface}|graphic|
|{colors.light-group-orange}|{colors.light-background}|graphic|
|{colors.light-group-orange}|{colors.light-surface}|graphic|
|{colors.dark-group-orange}|{colors.dark-background}|graphic|
|{colors.dark-group-orange}|{colors.dark-surface}|graphic|
|{colors.light-group-red}|{colors.light-background}|graphic|
|{colors.light-group-red}|{colors.light-surface}|graphic|
|{colors.dark-group-red}|{colors.dark-background}|graphic|
|{colors.dark-group-red}|{colors.dark-surface}|graphic|
|{colors.light-group-violet}|{colors.light-background}|graphic|
|{colors.light-group-violet}|{colors.light-surface}|graphic|
|{colors.dark-group-violet}|{colors.dark-background}|graphic|
|{colors.dark-group-violet}|{colors.dark-surface}|graphic|

## Do's and Don'ts

不绘制任何模拟浏览器框；会话画面区只承载远端浏览器原生流画布并最大化可视区域（画面容器禁用持续 `blur` 或高开销滤镜）。每个视图最多一个 `button-primary`。禁用 `transition-all` 与用户交互入口上的 `ease-in` / `ease-in-out` 迟缓曲线，禁用阻断快速连点的等待式转场或粘贴拦截（`onPaste`）。状态必须有文字或图标，不能只靠颜色；文案严格跟随当前界面语言（中文模式下不泄露 `running`、`ready`、`windows` 等英文机器值）。不向用户展示内部 ID（`#0001`、Profile ID、字体集 SHA256 哈希）；备注与种子范围通过感叹号图标悬浮 Tooltip 呈现。两种模式下所有文字与背景组合达 WCAG AA（正文 4.5:1）。不引用外部字体或图标 CDN。不使用 `DESIGN.md` 之外的颜色值；业务代码只用语义 token。会话页快捷键不得占用 Esc，以及会转发给远端浏览器的常用组合键。

## Container sizes

Named spacing tokens (`--spacing-xs` … `--spacing-2xl`) share Tailwind 4's
`--spacing-*` namespace, so a named size utility such as `max-w-lg` resolves
to `var(--spacing-lg)` (16px) instead of a container width. Components must
never use named or arbitrary size utilities; use these semantic container
tokens instead. The generator emits them into the independent
`--container-*` namespace, which cannot be hijacked by spacing tokens.

|token|value|
|---|---|
|dialog|32rem|
|dialog-sm|24rem|
|dialog-md|32rem|
|dialog-lg|44rem|
|dialog-xl|56rem|
|dialog-width|calc(100% - 2rem)|
|dialog-height|90vh|
|panel|28rem|
|hint|20rem|
|page|100rem|
|menu|10rem|
|select|8rem|
|control-sm|1.875rem|
|badge|3rem|
|table-select|2.5rem|
|dropdown-list|16rem|
|seed|5rem|
|available-height|var(--radix-popper-available-height)|
|swatch|1.5rem|
|details|18.75rem|
