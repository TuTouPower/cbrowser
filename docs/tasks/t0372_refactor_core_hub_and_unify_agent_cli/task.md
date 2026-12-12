# Task spec

## 背景

在移除桌面端与旧多服务资产后，现行单核控制面与宿主自动化工具仍存在四类结构性债务：

1. 容器沙箱内运行的 `guest_daemon.py` 仅为了两个二进制帧打包函数，反向导入了 2,066 行的 `control_server.py`，导致每个浏览器沙箱启动时加载整个控制面模块链。
2. `asgi_app.py`（1,356 行）与 `control_server.py`（2,066 行）将 HTTP 路由、上传解析、鉴权、业务编排与流转发全部堆叠在双巨石文件中，且仓内存在 5 处重复手写的 CDP WebSocket JSON-RPC 客户端。
3. 宿主端「把本机 Chrome 登录态导入指定容器环境」被迫在 `cbrowser-agent` 之外另起 580 行 `scripts/import_chrome_to_container.py` 重复实现登录、按名查找与作业轮询；且 `cbrowser-agent profiles create --os` 仍暴露无效的 `linux` 选项。
4. `README.md` 存在大小写敏感断链（`README_cn.md`），以及多份 blueprint/spec 文档（默认口令、编号复用、导入入口等）与现行代码存在明显漂移。

需在不破坏任何现行公开 API、WAL 存储格式与安全围栏的前提下完成单核内聚重构、CLI 统一收口与权威文档对齐。

## 契约区

### 范围

- 将二进制 `CBSF`/`CBAU` 帧编解码（`encode_surface_packet`、`encode_audio_packet` 及对应解包/数据结构）从 `control_server.py` 归位至 `surface_stream.py`，彻底切断 `guest_daemon.py` 对 `control_server.py` 的反向依赖。
- 按领域边界拆分 `asgi_app.py` 与 `control_server.py`（路由分发与上传解析、认证与会话、环境/分组/代理服务、资产/扩展/恢复点服务、表面流与自动化隧道），并抽取共享轻量 CDP WebSocket JSON-RPC 传输辅助供 `agent_executor/transport.py`、`chrome_import_cdp.py`、`guest_daemon.py` 与 `cdp_automation.py` 复用，保持全部既有 `/api/v1/*`、SSE、`WS` 路径、错误码及 `schemas/openapi/cbrowser_v1.json` 行为 100% 一致。
- 将 `scripts/import_chrome_to_container.py` 的「按环境名称/序号解析目标、stopped 状态预检、默认口令文件鉴权与等待导入作业终态」能力合入 `cbrowser-agent chrome-import export`（复用 `ControlPlaneClient` 消除重复 HTTP 客户端），将 `scripts/import_chrome_to_container.py` 精简为薄转发入口并同步更新 `assets/skills/cbrowser-agent/SKILL.md`；移除 `cbrowser-agent profiles create --os` 中不受支持的 `linux` 选项并同步修正 `SKILL.md`。
- 校准全仓文档与现行单核容器实现一致：修复 `README.md` 指向 `README_CN.md` 的大小写链接，更新 `AGENTS.md`、`README*.md`、`docs/blueprint/{architecture,conventions,frontend,testing}.md` 及 `docs/specs/{access_control,profile_management,agent_executor,chrome_data_import}.md` 中与当前行为（如 `t0366` 最小未用编号复用、`t0368` 容器 UI 隐藏 Chrome 导入按钮、单核容器唯一定位）冲突的条目。

### 非范围

- 不改变磁盘状态文件格式（`state_checkpoint.json` / `state_wal.jsonl` / `admin_sessions.json`）、不改动 `CdpTunnelFilter` 拦截规则与表级 `nftables` 防火墙策略。
- 不修改线上运行中的 Docker 容器与命名卷（归 `t0373` 执行重建与切换）。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：沙箱容器内守护进程启动与导入时不再加载控制面总控或持久化状态模块，二进制画面帧与音频帧编解码行为及既有表面流集成测试保持完全一致。
- [x] AC-0002：控制面路由与领域拆分后，全部既有 HTTP 接口、增量事件流、二进制表面流 WebSocket、受控 CDP 自动化围栏与错误响应契约均保持与既有行为一致，安全边界（会话鉴权、CSRF/Origin、56662 回环导入围栏、防指纹 CDP 过滤）无任何降级。
- [x] AC-0003：通过统一 CLI `cbrowser-agent chrome-import export` 支持直接按环境名或编号定位目标环境、执行停止态预检并等待导入作业终态（`complete`/`partial`/`failed`），保持既有安全确认与凭据仅经文件传入约束；历史一键容器导入脚本薄转发入口保持调用兼容。
- [x] AC-0004：统一 CLI 创建环境命令仅接受真实支持的 `windows` 与 `macos` 指纹平台，传入不受支持平台时在参数校验阶段即拒绝并返回明确错误。
- [x] AC-0005：项目说明、规范与蓝图文档与当前单核容器实现一致，大小写敏感环境下全部内部文档链接有效，且全量质量门禁与 Markdown 格式校验全部通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试。

## 上下文区

- 关联 spec：docs/specs/agent_executor.md
- 附带涉及 spec：`docs/specs/chrome_data_import.md`、`docs/specs/profile_management.md`、`docs/specs/access_control.md`
- 来源：docs/reviews/review_20261212_211536/review_architecture_simplification.md（问题 D4、D5、3.5）

### 有意不测

- 线上 13 个第三方真实网站实操回归：本任务不改变 `cbrowser-agent run` 动作协议与 `sites/*.md` 业务策略，由既有动作执行器与隧道过滤单元测试覆盖协议等价性。

### 测试策略

- 新增单元测试验证导入 `cbrowser.next_core.guest_daemon` 后 `sys.modules` 中不含 `cbrowser.next_core.control_server` 与 `cbrowser.next_core.state_store`。
- 为 `cbrowser-agent chrome-import export --env <selector> --wait` 与 `--os` 平台校验补充单元测试，复用并保持现有 `test_t0364_import_chrome_script.py` 薄入口回归通过。
- 运行全量 `scripts/run_gates.sh` 与 `python3 .repo_template/scripts/md_format.py --check --all` 验证所有后端、集成、前端与文档契约全绿。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：拆分 `asgi_app.py` 与 `control_server.py` 时若遗漏某条路由的 CSRF/Origin 或 56662 端口守卫，可能引入鉴权缺口；统一 CDP 传输辅助时需保持超时、关闭码透传与大帧上限行为一致。
- 回退：通过既有全套认证/围栏/导入/自动化单元与集成测试回归把关，单分支独立提交可完整回退。

### 依赖与约束

- 依赖 `t0369`（移除桌面端后端分支）与 `t0370`（移除 `migration_pipeline.py` 与旧模块依赖）完成后在干净单核代码基座上实施；与 `t0371` 在 `docs/blueprint/frontend.md` 存在重叠修改面，标记并发冲突。

### Finalization 时更新的 blueprint

- `docs/blueprint/architecture.md`：更新拆分后的单核核心模块职责表与沙箱单向依赖关系。
- `docs/blueprint/conventions.md`：对齐现行单核容器架构、CLI 入口与文档约定。
- `docs/blueprint/frontend.md`：移除与 `t0368` 冲突的环境列表 Chrome 导入按钮描述。
- `docs/blueprint/automation.md`：同步统一 `cbrowser-agent chrome-import` 入口与平台参数说明。
