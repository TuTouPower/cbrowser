# 测试

cbrowser 质量门禁与测试契约规范。章节名 `verification_policy` / `verification_notes` / `doctor_cmd` / `test_cmd` / `blackbox_verify` 是 preflight 与 skill 的机械锚点，不得改名；命令写在对应章节的代码块内，严格按 Bash 的 `-e -o pipefail` 执行。

## verification_policy

project_configured

## verification_notes

当前项目采用多层验证体系与专项技术探针机制：

1. **模板与工作流工具链契约**：通过运行 `.repo_template/tests`（带 `-m contract` 标记）验证 task 状态机、文档解析及仓库整洁度，通过数量以实际输出为准；
2. **业务后端单元测试基线**：通过 `uv` 运行 `src/backend/tests`，涵盖现有 API 接口、鉴权、下载捕获、数据库及生命周期，通过数量以实际输出为准；
3. **前端测试基线与 Node 26 LTS 门禁**：
    - 宿主构建 Node 固定为 26 LTS（仓库 `.mise.toml` 固定 26.13.0，`src/frontend/package.json` 的 `engines.node=">=26.0.0 <27"`）；前端门禁 `npm test` 的 `pretest` 与 `npm run build` 的 `build` 链首先执行 `node scripts/check_node.mjs`，版本不满足即失败并输出所需范围（t033 AC-004）。
    - jsdom 30.1.3 + Vitest 5.1.0 下不再需要 `NODE_OPTIONS=--no-experimental-webstorage`：jsdom 30 + Vitest 5 的 SPIKE 在 Node 24.21 实测 1 项 smoke 通过，完整门禁在 Node 26.13 下 216 项 Vitest 全绿（t033 SPIKE 结论，替代 d001 早期的 `--no-experimental-webstorage` 变通）。`scripts/run_gates.sh` 两处 `NODE_OPTIONS` 已移除；
    - `npm test` 内含 `test:types` 前置门禁：`tsconfig.test.json` 以与生产相同的严格选项（含 `noUncheckedIndexedAccess`）检查全部测试文件（node 内置模块类型来自 devDependency `@types/node`）；测试夹具、桩与事件字面量必须满足生成类型的完整线形状，不完整或名实不符的测试在该门禁下直接失败；
    - 严格禁止在业务代码或测试中就地弱化断言，禁止引入隐式不可见的环境改动；
4. **容器黑盒与健康检查**：通过 curl 检查运行中的容器健康探针 `http://127.0.0.1:56661/api/health`，并支持通过 ego-browser 执行端到端网页交互自动化验证；
5. **专项运行时技术验证探针规范**：
    - 规则与前置：严禁就地修改或运行 `docs/spikes/` 中已完成或已替代 spike 的代码；必须将历史脚本复制到自身专属的 `.scratch/<probe_name>/` 目录下执行；
    - 命名冲突防御：运行容器必须使用专属防冲突前缀（如 `probe-t001-*`），探针执行结束后必须执行清理，彻底销毁临时容器、网络与独立卷；
    - 独立执行：无需也不能编写庞大的全量探针大一统运行脚本（No giant all-probes runner needed），各技术专题保持完全独立的测试入口；
6. **环境基准与豁免声明**：
    - 运行硬件基准：MacBook Pro M1 Max（10核 CPU，64 GiB 统一内存，macOS 26.5.2，arm64），OrbStack Docker 引擎（10 CPU，~15.66 GiB 内存配额，CPU 纯软件编码无 GPU 预算）；
    - 公网候选可达性与原生 Linux x86_64 环境验证正式记为 `NOT_RUN / USER_WAIVED`（用户明确指示豁免）；
    - 后续第 19 章 10 并发流容量、8 小时稳定性及 1000 次 IME/剪贴板压力测试属于后续任务验收范围，本文不做虚假的 P95 性能承诺。

- t022 故障矩阵（本机已验，真实环境义务见 p024）：CDP rearm ACK 分类、事件投递三态与死信游标、生命周期冲突真实 HTTP 三态、双族网络策略失败 DROP 兜底、注册双预算（429/窗口恢复/在途释放/网关重启）、SSE 快照私有化与基点交接并发、缓存代次封存与篡改重验、Selkies ABI 适配层契约、配额严格拒绝与 stop 幂等、search-defaults 路由与围栏映射。真实 Docker/Chrome 拓扑、keymap 真实调用顺序与多 Agent 集群恢复为黑盒条款，按用户豁免口径跳过并立 p024 追踪，不以本机替代验证冒充真实运行证据。

- t026 reconciliation 故障矩阵（本机已验，真实环境义务归 t032 AC-009）：Gateway 替换重附着（unit 收敛双测 + adapter 双测）、网络事件唤醒扫描（runner 代码路径，真实事件流归 t032）、API 离线只恢复附着（unit）、协议拒绝结构化与不可修复分类（真实 Gateway 集成）、地址冲突与池耗尽（adapter 双测按 d029 行为建模 + e2e 真实 Docker 用例）、规格迁移 Stream-only 替换（unit）、策略漂移 Stream 替换/Browser fail-closed（unit + network_policy 渲染-校验全等单测）、并发与幂等（收敛预算与 fail-close 单次语义 unit）、恢复失败预算耗尽（unit）。真实 Docker 用例在 `tests/e2e/test_supervisor_reconciliation_e2e.py`（daemon 与 `CBROWSER_RUNTIME_TEST_IMAGE` 门控，本机无 Docker 时跳过、不得记为已验）；全栈场景（真实 Gateway 镜像拒绝、容器内 netns 漂移、API 进程离线）在 t032 以 REQUIRED_E2E_ENV 镜像集与 supervisor_recovery_probe fixtures 实跑。

- t066 环境数据与恢复点验证矩阵（云端已验，真实部署往返为 [deploy] 顺延项）：Profile 状态守卫单测（seed 单一空间与幂等推导、残留 runtime 实例绑定拒绝 duplicate/reset、普通配置保存不触碰状态目录清单）与既有 copy/reset 套件；恢复点工具单测以真实迁移 DB + 伪造实环境覆盖成套往返（配置版本/seed/Cookie 字节回到恢复点）、损坏 payload 与损坏 DB 拒绝且活数据不变、schema stamp 跨代拒绝、空间不足拒绝、恢复点外新增目录按集移除并保留旧集、空站点恢复、中断切换（journal 停在 pending + live 已移开）回滚后重跑完成。OSCrypt 结论来自真实引擎一次性 spike（Chromium 146，见 task t066 未知契约清单回填，`portable_cookies` 选项已于 t103 退役）。隔离真实部署中的备份→变更→恢复往返与指南命令实跑属 [deploy]，不在云端冒充。

- t027 发布验收矩阵（云端已验，真实环境义务归 t032 AC-009）：生产脚本 `scripts/deploy.sh` 由 fake Docker CLI 在仓库副本中实跑（`tests/unit/test_t027_release_controller.py`），覆盖每镜像只构建一次、六镜像 ID 与指纹/manifest 固定、缺管理员密码先失败列缺项、内部密钥 0600 生成且秘密不出现在输出/manifest/env、up 失败与 readiness 未收敛时上一 release 保持 current、相同配置重复发布幂等且无 restart、prefix 异项目冲突启动前拒绝（全量 ps -a 按名/标签归属）、回退成功与回退拒绝（迁移版本过低/无 readiness 能力时零 up 调用）、回退采用目标 release 身份而非调用方 shell 环境、失败发布已应用迁移版本抬高回退下限、探针 reconcile 以验收截止为超时且 report 模式只读不触发 reconcile；readiness 探针 `scripts/supervisor_readiness_probe.py` 对真实 Supervisor 控制面（stub core）走真实 HTTP 集成（`tests/integration/test_t027_readiness_probe.py`）；Gateway 健康路由走真实 Gateway harness 集成；构建上下文门禁对任一运行时镜像缺失 ignore 规则失败、且断言 data/secrets/.scratch 永不被任一白名单接纳。真实冷构建、重复发布、回退与双实例并存演练在 t032 按 `DOCKER_DEPLOYMENT.md` 的演练步骤实跑，云端 fake 结果不得记为真实部署 PASS。

- t095 进度/并发/实时矩阵（本机已验）：`tests/unit/test_t095_probe_job_progress.py` 覆盖全失败进度推进到 N、进度只取作业读模型、观测历史只追加（t105 起无 TTL）、并发上限内并行且总耗时低于串行基线、超限排队、慢成员不阻塞、多作业结果隔离；前端 `ProxyListPage.test.tsx` 覆盖失败计入进度的文案与进度事件驱动的列表失效，`useProfilesQuery.test.tsx` 覆盖 SSE 事件→列表重取。受配额并发上限与单成员超时用注入桩计时验证，真实 88 代理规模与公网出口可达性属 [deploy] AC-006，本机不冒充。

- t105 观测时效退役矩阵（本机已验）：`tests/unit/test_t052_egress_observation.py` 以冻结时间断言观测无有效期、三类状态统一按端点身份失效；`test_t052_observation_repository.py` 断言跨任意时间与新建 Repository 实例后快照仍为当前观测，端点/凭据失配隐藏所有状态；`test_t076_collection_queries.py` 断言 collection 与 countries 使用同一「最新行」口径；`test_t105_observation_expiry_retirement.py` 用真实 Alembic 升级验证 0018 删除列且历史行不变。前端生成类型与 OpenAPI 中 `expires_at` 消失由契约比对门禁守护。

- t104 扩展与 Passkey 矩阵（门禁已验 + 隔离六镜像真实容器 `[deploy]` AC-004/AC-005 已验）：`tests/unit/test_t104_extensions_manifest.py`（CRX3 选钥/无 key 拒绝/损坏与穿越拒绝/ID 连续性）、`tests/unit/test_t104_extension_paths_migration.py`（0017 全库平铺+包装快照盘点、缺失/多义/无 key 阻塞零写入、幂等升级与连续性）、`tests/unit/test_t104_supervisor_and_runner.py`（`:ro` 子路径挂载、Stream 零挂载、tamper fail-closed、优雅 stop(timeout=8)、四态参数、restore_point 扩展集往返）、`tests/integration/test_t104_extensions_api.py`（受管扩展 CRUD、409 引用/绑定版本删除保护、遗留 `extension_paths` 422 拒绝）、前端 `ProfileForm.test.tsx` / `SettingsPage.test.tsx`；真实重建六镜像（含 `146.0.7680.177.3`）容器端到端在 `.scratch/t104_deploy_verify/`（`verify_ac004.py`、`verify_ac005.py`、`verify_migration_and_restore.py`）覆盖默认关态、双受管并发、Free 模式 GTK3 Load unpacked + 优雅停机重启持久化 + 切受管拒载 + 切关停用、双 Profile/Stream 隔离、0016→0017 ID/存储连续性与 restore_point CLI 往返，以及官方 Bitwarden CRX3（`2026.11.0`）通过认证代理同步 `ghcr.io/dani-garcia/vaultwarden:alpine`、Policy Agent 零旁路阻断及 WebAuthn `navigator.credentials.create/get` Passkey 闭环与 UI/Caddy 冒烟。

## doctor_cmd

环境前置检查：契约测试可成功收集；另需 `md_kx` 在 PATH。t113 AC-003 起，预览帧严格 JPEG 校验改为进程内实现（`_verify_jpeg_bitstream` 霍夫曼/MCU 熵比特流完整性检验 + Pillow 格式/尺寸/像素解码校验，拒绝补回 EOI 的截断帧并接受合法纯色帧），不再依赖 `jpeginfo` 子进程或门禁二进制提供；d040 的信任边界已随之更新为「进程内熵流扫描与完整解码」。不做系统安装、不联网、不在 doctor 阶段人工提供工具。

```bash
export TMPDIR="$(mktemp -d)"
mkdir -p "$TMPDIR"
pytest .repo_template/tests -q --collect-only -m contract
command -v md_kx
```

## test_cmd

本仓不使用 GitHub Actions CI。日常全量门禁的唯一入口是 `scripts/run_gates.sh`；`test_cmd` 中的模板契约命令行仅为模板门禁标记，实际执行以脚本为准；它依次运行模板契约、后端单元、后端集成、前端测试与生产构建。

```bash
pytest .repo_template/tests -q -m contract
# 全量门禁：scripts/run_gates.sh
```

## blackbox_verify

真实 Docker/Chrome 黑盒通过同一入口的 E2E 必需模式执行；缺少镜像、缓存或 Chrome 时在会话开始即失败并列出缺项。必需模式下，镜像类环境变量还须通过不可变身份校验（`tests/fixtures/e2e_env.py` 的 `image_identity_problems`）：值必须是 `sha256:<64 位十六进制>` 的镜像 ID、本地存在且可解析，tag、短摘要或本地不存在一律在收集期失败封闭并逐项列出，不得降级为跳过。

```bash
CBROWSER_RUN_E2E=1 scripts/run_gates.sh
```

门禁证据模式：设置 `CBROWSER_GATE_EVIDENCE_DIR=<dir>` 运行 `scripts/run_gates.sh` 时，各 suite 逐个执行到底（单 suite 失败不中止后续 suite），每 suite 的脱敏日志（`scripts/redact_evidence.py` 处理 token/password/secret/api_key/authorization 与 Bearer/会话 Cookie）、JUnit XML（pytest suite）与退出码保留在证据目录，并生成 `manifest.json`：含逐 suite 的名称、完整命令、退出码、log 与 junit 路径、运行镜像的不可变身份（`image_identity` 字段，取自同一身份校验）与总判定 `all_passed`；任一 suite 非零时总退出码非零。未设置该变量时保持默认 fail-fast 行为。

同一 Docker daemon 运行正式部署时，通过 `CBROWSER_E2E_UDP_BASE` 设置测试 UDP 起点，避开已发布端口。并行 worker 从该起点每 1,000 个端口划分一组。

## gate_timeout_seconds

1800

## Stream Runtime 组件验证

运行 t004/t015 组件验收前，按照 docs/guides/stream_runtime_validation.md 提供 Browser/Stream 不可变镜像 ID 和只读引擎缓存。完整媒体测试通过官方 Mac Google Chrome，覆盖双 Peer、复制标签、刷新、关闭首 tab、可见性暂停/恢复、Viewer 断线 resume、共享策略、真实组合输入与 Browser 生存性；媒体为同机直连，无 coturn/TURN。

```bash
# 统一入口：scripts/run_gates.sh；E2E 使用 CBROWSER_RUN_E2E=1 scripts/run_gates.sh
```

会话建立时延与候选类型（t019）：真实 Chrome 黑盒须断言新建会话的 ICE 候选集仅含 `host` 类型、远端候选地址恒为 `127.0.0.1`（不出现 `srflx`/`relay`/`prflx`），且侧边栏切换已运行 Profile 与同 Profile 刷新重建会话到首帧均不超过 5 秒；用例在 `tests/e2e/test_frontend_app_e2e.py`（`test_t019_switch_and_refresh_first_frame_within_5s_host_only`），经 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 执行。Stream entrypoint 的 ICE-lite 启动参数由 unit 门禁 `tests/unit/test_stream_ice_config.py` 守护，防止回退 Selkies 默认外部 STUN/TURN。

先创建允许写域内 TMPDIR，不能依赖不存在的目录让 pytest 回退系统 /tmp。

## 门禁依赖与证据完整性（t024）

- 门禁依赖由 `uv.lock` 单一来源导出：`scripts/generate_requirements.sh` 以 PEP 735 依赖组（api / gateway / supervisor / browser / stream / gate）分别 `uv export --only-group`，生成各镜像 `requirements.txt` 与 `scripts/gate-requirements.txt`；`tests/unit/test_t034_dependency_lock.py` 在 unit suite 中逐组比对生成物与锁文件，手改或锁过期即失败（t034 AC-002）。`scripts/run_gates.sh` 以 `GATE_PYTHON_MINOR=3.15`（与全部运行时镜像一致）建单一 venv 从导出锁安装后依次执行契约/unit/integration/前端/构建；本地无 3.15 时 uv 明确失败，unit suite 同时断言解释器主次版本（t034 AC-003）。
- 前端构建戳为 v2 格式：必需输入（index.html、package.json、package-lock.json）缺失拒绝生成；配置五件套的 present/absent、src/ 与 public/ 全量文件哈希、声明的环境值（allowlist）共同决定新鲜度；所有实际消费 dist 的探针（浏览器 harness、frontend probe、E2E collection 钩子）在复制/托管前校验，dist 存在即校验、与测试文件命名无关。
- 测试等待统一走 `tests/fixtures/wait.py` 的 deadline + 最后观测助手；时间敏感逻辑用注入 clock，不 patch 标准库 time 模块对象。共享 Docker 替身在 `tests/fixtures/docker_doubles.py`，与真实 DockerAdapter 的命名/集合契约由 `tests/unit/test_docker_doubles_contract.py` 对照。
- E2E 证据目录每次运行私有（mkdtemp），证据脱敏覆盖 token/secret/password/cookie/resume_key/session；性能预算保持原硬阈值（首帧 8000ms、输入 3000ms、SQLite busy_timeout 原上界），证据记录完整样本而非仅判定。

## 专项技术验证探针

代码为不可变归档快照，先完整复制到专属scratch再运行；下表列出入口和依赖，具体正负例与清理契约见各spike报告。固定前缀/端口同一时刻只能运行一份，不能只改容器名忽略脚本内部引用。spike 统一位于 `docs/spikes/`，生命周期由报告 front matter 表达。

|专题|归档代码目录|入口与宿主依赖|资源范围|
|---|---|---|---|
|跨容器UDS/下载|s003_selkies_control/code/container_uds|python3 run_cross_container.py --case override_control，再无参数运行；宿主标准库|cbrowser-spike-cdp-uds|
|进程恢复|s003_selkies_control/code/recovery_probe|test_orchestration.py；依赖以report/recovery_review为准|独立API/Supervisor/Browser夹具|
|多页面媒体/输入|s004_media_connections/code|start_containers.sh → uv run --no-project --with playwright python media_e2e_probe.py → stop_containers.sh|HTTP18081/UDP30006|
|捕获/真实visibility|s005_capture_policy/code|只复制当前六文件（包括html和sh），Core用playwright+websockets，Native用websockets；不运行revision_03旧用例|HTTP18084/UDP30008|
|Gateway恢复|s006_gateway_media_recovery/code|完整复制probe及media_fixture，uv run --no-project --with aiohttp --with playwright python probe/run_verification.py|HTTP18082/18083、UDP30007|
|IPC/认证/真实音频|s007_profile_isolation/code|完整复制含fixture，python3 run_isolation_probe.py|cbrowser-spike-isolation；finally清理|
|IME/clipboard哨兵|s009_native_ime_input/code|start_containers.sh → uv run --no-project --with playwright python ime_native_probe.py及verify_extra_harness.py → stop_containers.sh|HTTP18095/UDP30018|

这些探针需要s001构建的cbrowser-spike-runtime-browser:test和cbrowser-spike-runtime-stream:test镜像（身份见s001/image_manifest.json）；清理放finally/trap，不能因负例预期非零而漏清理。合成音频仅可用于测量器校准，不能充当真实浏览器媒体证明。公网和原生x86环境没有执行，不计实测PASS。

模板测试临时目录不能放在已登记Git worktree内：现有fake_repo测试会受真实worktree发现逻辑影响，出现两个.env隔离误报。上面的TMPDIR采用允许写域内、独立于Git仓库的目录，保持原测试与断言不改。归档保留原始源码/报告字节（含历史行尾空格），活跃变更执行git diff --check -- . ':(exclude)docs/archive/\*\*'；完整检查结果及归档例外在task笔记披露，不通过改历史快照掩盖问题。

## Schema / codegen 验证

项目涉及 OpenAPI 导出及前端类型。

- 触发路径：`src/backend/cbrowser/api/`、`src/backend/cbrowser/domain/models.py`、`scripts/export_openapi.py`。
- 生成命令：在 `scripts/run_gates.sh` 设置的 TMPDIR / UV_CACHE_DIR 下，运行 `PYTHONPATH=src/backend uv run --no-project --python ">=3.12" --with fastapi --with pydantic --with "sqlalchemy[asyncio]" --with aiosqlite --with alembic --with argon2-cffi --with httpx python scripts/export_openapi.py`，输出 `schemas/openapi/cbrowser_v1.json`。（`--with httpx` 必需：应用导入链依赖 httpx，缺它导出报 `ModuleNotFoundError: No module named 'httpx'`；t076 补。）
- 验证命令：`scripts/run_gates.sh` 的 unit 层运行 `test_exported_openapi_schema_matches_live_app` 深度比较导出与实际应用；integration 层使用导出 JSON schema 校验真实 HTTP 响应。
- 合并后动作：运行上述验证，确认导出文件随接口实现一同合入。OpenAPI 变更后必须 `npm run generate:api --prefix src/frontend` 重生成 `src/frontend/src/shared/api/generated/cbrowser_v1.d.ts`，禁止手写补充类型。
- migration 窗口：t002 仅对全新隔离数据库执行 Alembic upgrade head；现有用户库迁移由 t010 验收，不在导出命令中执行迁移。
- 协议 schema 文档（t021）：`schemas/runtime/*.json` 与 `schemas/stream/*.json` 统一为「`$defs` 规范定义 + `messages` 按名索引（`$id` + `$ref`）+ 文档 `version`」约定，不再有顶层 `anyOf`；三个导出脚本（`export_supervisor_protocol.py`、`export_runtime_agent_protocol.py`、`export_stream_protocol.py`）同形生成，测试按消息入口逐条校验报文，不得退回整文档 union 校验。

## 契约行为验证要求（t021）

- 控制 API 与文件交换的验收必须走真实入口：内部面用真实 HTTP（服务令牌矩阵、未配置 503），协议用导出文档的消息入口逐条校验，文件用例覆盖故障注入（删除中途失败后意图保留、跨重启续跑）与幂等重放（同 operation_id 并发/删后重放）。
- 密码等慢操作须有事件循环不阻塞探针（慢哈希期间 ticker 推进断言），不接受仅测返回值的覆盖。
- 政策变更类断言（如内容类型由拒绝改为放行）必须整体替换旧测试并在测试内注明裁决来源，禁止就地把旧预期改成实现输出。

## 集合 0/1/100/1000 矩阵与计数证据（t076）

- 集合查询按 0/1/100/1000 规模矩阵验证：空集与单项、100 代理（SELECT 数与 20 代理规模相等）/120 环境分页无重复遗漏、1000 代理下 `list_proxies` SELECT 数恒定（≤8）/1000 环境分页、搜索与候选无截断。证据：`tests/unit/test_t076_collection_queries.py`（SQLAlchemy 语句计数）与 `tests/integration/test_t076_collection_api.py`（真实 HTTP）。
- 计数只统计被测调用本身，夹具造数阶段排除在计数之外；同一 QueryClient 的请求去重不可被重复统计。前端以 Vitest 断言列表页只发一次批量摘要、不发逐环境 runtime 请求（`EnvironmentListPage.test.tsx`、`ProxyListPage.test.tsx`、`SessionEntryPage.test.tsx` 的集合分页用例）。
- 证据边界：云端无 Docker/Chrome/GPU，真实运行实例的完整 API/SSE/Browser 链路验证（t076 AC-008）不在云端门禁内，登记 pending 待 Mac 补验，不得用 mock、skip 或历史结果代替。

## 删除生命周期故障注入与真实删除验收（t078）

- 阶段故障注入是删除验证的基本方法：单元层以假运行服务/文件系统注入停止超时、写者残留、实例被替换、Artifact/目录/预览清理失败，断言失败阶段准确、数据在停止失败时零删除、清理失败时数据库行保留（`tests/unit/test_t078_deletion_lifecycle.py`）；API 层以真实 HTTP + SQLite 验证受理/查询/重试/恢复与旧单删端点的新语义（`tests/integration/test_t078_deletion_api.py`）。前端以可推进阶段的删除 fake 验证确认前零请求、冻结目标集、部分失败保留与重试（`EnvironmentListPage.test.tsx`）。
- 证据边界：云端无 Docker/Chrome，隔离真实运行环境的停止并删除、停止失败保留与中断恢复对照（t078 AC-007）不在云端门禁内，登记 pending p128 待 Mac 补验，不得用 mock、skip 或历史结果代替。

## 门禁类别清单

|类别|必须覆盖|常见盲区|
|---|---|---|
|**单元测试**|pytest 后端业务测试与前端 Vitest（Node 26 LTS，无需 `NODE_OPTIONS` 变通）；数量以实际输出为准|mock 掉真实逻辑、在业务代码中弱化测试断言|
|**契约测试**|pytest 模板轻量契约测试（`-m contract`）；数量以实际输出为准|路径、实体状态或 spec front matter 不符合契约|
|**文档格式**|`python3 .repo_template/scripts/md_format.py --check`|Markdown 表格未 compact 或标题语法错误|
|**容器黑盒**|容器健康检查探针与本地技术验证专项探针|只看进程存活、未验证实际双向媒体与数据完整性|

## Gateway 阶段验证

t006 认证信令 Gateway 的真实拓扑 E2E：Caddy（`tls internal`）HTTPS 入口、API、Supervisor 容器经 API 运行意愿创建 Browser/Stream、正式 Gateway 镜像，官方 Mac Google Chrome **无头**访问（禁止弹窗或抢前台）；媒体同机直连，无 coturn。镜像全部为当前源构建的不可变 sha256 ID：

```bash
# 统一入口：scripts/run_gates.sh；E2E 使用 CBROWSER_RUN_E2E=1 scripts/run_gates.sh
```

页面可见性在无头 Chrome 中不会因切标签变化，AC-007 用例在页面内覆盖 `document.visibilityState` 并派发 `visibilitychange` 触发官方客户端 STOP_VIDEO/START_VIDEO；浏览器真实标签切换的事件发出见 d013/s005，不在本用例重证。

### t064 Viewer 边缘授权、Cookie 剥离与 CDP 负向验证

- 单元层：`tests/unit/test_shared_viewer_grants.py` 守 grant 的签发/验签、到期、跨 Profile 与坏输入恒拒绝；`tests/unit/test_t064_edge_caddyfile.py` 守渲染 Caddyfile 的内部路径 404、伪造头删除、`forward_auth`、Cookie 删除与 Agent register 普通代理例外；compose 秘密挂载由 `tests/unit/test_a25_compose_secret_mounts.py` 守两跳秘密的最小分发。
- 集成层：`tests/integration/test_edge_viewer_authorize.py` 走真实 API HTTP 覆盖边缘证明、会话、Origin、Profile、登出撤销、未配置 503 与旧端点 404；`tests/integration/test_gateway_signaling.py` 走真实 Gateway 覆盖无 grant、只有 Cookie、伪造/跨 Profile grant、可信头不一致、坏 Origin 与就绪后建隧道；`tests/integration/test_automation_api.py` 守普通 Profile 响应不泄漏 `cdp_ws_path`/token 与专用 Automation 状态端点的唯一披露面。
- 真实拓扑层：`tests/e2e/test_gateway_ac001_auth_e2e.py` 经真实 Caddy 校验 Cookie 的 `Path=/`、无会话 401、伪造边缘头 401、外部解析端点 404、坏 Origin 与跨 Profile 403；完整登录、首帧、重连、退出撤销与认证自动化仍须在真实 Caddy/Chrome/Gateway 拓扑中判定，不能由单元、集成或 Caddyfile 渲染结果替代。
- CDP 真实引擎层：`tests/e2e/test_browser_runtime_e2e.py::test_t064_cdp_loopback_host_origin_boundaries` 在 Browser 容器内以合法回环 Host/Origin 为正例，断言域名 Host 的 `/json/version`（含带端口形态）返回 403、跨 Origin CDP WebSocket 握手返回 403；同文件的 AC-003 继续证明 peer 容器不能直达 CDP。合法 UDS 与认证自动化通道由既有 runtime/automation E2E 守，不因负向例放宽。
- 同源与主世界回归：t064 不改变 Selkies 同源 iframe、统计函数跨 frame 访问、audio postMessage、snapshot 的 DOM/AX 读取或 `wait_for`/`extract` 的页面主世界表达式语义，也不放宽目标页面 CSP；这些行为继续由 agent executor 链、frontend media/session E2E 与全量门禁回归，任何失败不得归因于边缘授权而放行。

## Supervisor 阶段验证

Profile 编号与沙箱分组（t050）：迁移回填/新分配/不复用由 unit 覆盖；容器名与标签（`<prefix>-<NNNN>-browser|stream`、`profile-number`、`<prefix>-profiles`）由 adapter 单测与真实拓扑 inspect 验证；部署 prefix 冲突对自有伪项目的放行与异项目拒绝由 fake Docker CLI 驱动 `scripts/deploy.sh` 覆盖；前端 Profile 列表展示编号由组件测试验证。真实部署后需重建一次沙箱以应用新命名。

带载升级自愈：`tests/e2e/test_supervisor_upgrade_recovery_e2e.py` 在 Profile 运行中强制重建 Gateway 与 Supervisor（`GatewayTopologyHarness.rebuild_gateway_and_supervisor`），断言 300s 部署 readiness 预算内恢复 ready、无 `session_instance_mismatch` / `gateway_not_attached_at_fixed_endpoint` / `agent_not_registered` 诊断，并由新的 headless viewer 重新解出视频帧（t049 AC-007）。

按照 [Supervisor 验证](../guides/supervisor_validation.md) 提供当前源构建的不可变镜像及缓存。统一运行 `scripts/run_gates.sh` 或 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh`，不直接调用裸 pytest。

生命周期与恢复组件分别运行，避免以单个容器图用例替代全部异常路径：

```bash
# 统一入口：scripts/run_gates.sh；E2E 使用 CBROWSER_RUN_E2E=1 scripts/run_gates.sh
```

运行前必须设置允许写域内 TMPDIR、UV_CACHE_DIR、pytest basetemp/cache_dir，并仅为本地测试进程清除代理环境；这不会关闭 OrbStack 透明代理。测试前提存在但无效须失败，不能把镜像拉取/进程启动失败作为网络拒绝证据。跨 Profile 网络负例必须使用不做对端地址过滤的服务，同网正例成功；普通桥未隔离事实见 d020；Runtime 内核策略须通过无过滤监听器正负对照，不能以应用按来源拒绝连接冒充网络隔离。

网络与启动清理专项还须运行 `test_supervisor_namespace_policy_e2e.py`、`test_supervisor_ipv6_policy_e2e.py`、`test_supervisor_policy_failure_e2e.py` 和 `test_supervisor_orphan_helpers_e2e.py`。仅在持有 CoordinatorLock 的启动阶段回收遗留 helper，周期扫描不得调用该清理。

资源策略与配额链验证分三层：资源算法与状态机由 unit 层 `test_supervisor_resource_policy.py`、`test_supervisor_resource_aggregation.py`、`test_resource_fault_isolation.py` 及 integration 层对应文件覆盖；真实 Docker CPU 采样与 monitor/policy 决策由 `test_supervisor_resource_policy_e2e.py`、`test_supervisor_resource_capacity_e2e.py`、`test_supervisor_resource_monitor_e2e.py` 覆盖，其中 monitor 用例的投递腿是本地回调，只证明决策与采样、不证明 Gateway 投递；真实配额投递链由 `tests/e2e/test_supervisor_quota_chain_e2e.py` 在真实 Gateway 拓扑中经生产控制客户端（`GatewayControlClient.set_quota`，与 Supervisor `ResourceMonitor` 相同的投递路径）下发配额，以 Viewer 页实际解码帧数与帧几何判定生效、客户端越权不生效与配额清除后恢复；CPU policy 腿复用 `tests/fixtures/supervisor_resource_probe/stream_monitor.py`，其配额投递同样走生产控制客户端（该探针原先的自建 mock Gateway socket 投递已由 t028 替换，未复活）。保存实际 CPU counter、quota、采样窗口、配额下发与 Chrome 帧数；资源算法、真实采样、实际画面各自证据不互相替代。

Supervisor 控制契约导出使用：

```bash
# 统一入口：scripts/run_gates.sh；E2E 使用 CBROWSER_RUN_E2E=1 scripts/run_gates.sh
```

导出 `schemas/runtime/supervisor_protocol.json` 必须随 DTO 更新；停止请求必须包含目标实例与操作 ID，不允许旧 schema 继续宣称二者可省略。API 内部白名单路由继续通过原 OpenAPI 导出及真实 HTTP schema 验证。

## 前端阶段验证

t007 前端门禁：`npm run build` 的 `prebuild` 自动拉取并校验官方 Selkies 资源（清单 `config/selkies/selkies_web_sha256.txt`），构建同时产出 `dist/selkies/selkies_adapter.js`，`postbuild` 校验 dist 的 adapter、资源哈希与加载顺序。构建会改写已入库的 `src/frontend/tsconfig.tsbuildinfo`，提交前还原。

```bash
# 统一入口：scripts/run_gates.sh；E2E 使用 CBROWSER_RUN_E2E=1 scripts/run_gates.sh
```

E2E 镜像变量同“Gateway 阶段验证”，且 API/Supervisor/Stream 必须用当前源重建（旧 API 镜像缺 `/api/v1/events` 与 Runtime Coordinator，旧 Supervisor 镜像不写 Selkies token 文件）。`test_frontend_app_*` 用构建产物经 Caddy 托管，API 启用 Runtime Coordinator（`CBROWSER_REQUIRE_SUPERVISOR=1`），Profile 启停只经界面/`/api/v1`。测试代码不得自带编排互斥锁或引用 `.scratch` 编排目录；多路并行跑 Docker E2E 时由外层调度互斥。

t025 前端残余回归（Vitest，云端已验）：出站同源矩阵覆盖 ApiClient/SSE/下载链接三入口的绝对、协议相对、反斜杠与混合变体（`client.sameorigin.test.ts`、`sse.sameorigin.test.ts`）；真实 HTTP 夹具改为注入 fetch 按 origin 转发到测试服务器（客户端已无 baseUrl/url 配置项）；注销失败处置走生产 AppProviders + 实现 `setOnUnauthorized` 的真实 SSE 客户端断言回调路径（`providers.unauthorized.test.tsx`），AppProviders 默认 QueryClient retry 接线由 `providers.defaults.test.tsx` 守卫；跨 Profile 动作隔离由三页面的 `*.isolation.test.tsx` 覆盖，apply 阶段续跑由 `useProfilesQuery.applyresume.test.tsx` 以服务端幂等重放模型覆盖。真实 Docker/Chrome 拓扑下的会话回归（真实 401 注销、跨 Profile 切换与应用并重启）不在云端执行，统一由 t032 在目标环境判定。

### t036 设计门禁与产物扫描

设计门禁三条命令接入 `scripts/run_gates.sh` 前端阶段，顺序在 `frontend_test` 之前：`npm run design:lint`（`DESIGN.md` 官方 lint，error / warning 任一非零即失败）、`npm run design:check`（入库 `design_tokens.css` 与重新生成结果比对，不一致即失败）、`npm run design:tokens`（幂等写回）。`design_tokens.test.mjs` 覆盖三条生成前校验（`light-*` / `dark-*` 角色集合不等、未解析引用、既非 `primary` 又无模式前缀的颜色 token）与确定性生成；`design:check` 失败路径以追加 stale marker 验证（退出 1）。

AC-003 扫描：20 个业务文件（外壳、`shared/ui`、登录页、设置页、手写 `globals.css`、占位页）中 Tailwind 默认调色板类、旧 `surface-*` / `primary-foreground` 类与颜色字面量命中 0；构建产物 CSS 中 `bg-red-500` / `text-gray-100` / `bg-emerald-500` / `bg-blue-500` / `text-slate-900` / `bg-surface-0` 均不产生样式，语义变量（`--color-background` / `--color-surface` / `--color-accent` / `--font-ui` / `--font-mono` / `--text-body-md` / `--radius-md` / `--spacing-md`）、`.bg-primary` 与 `.dark` 覆盖均存在。AC-009 扫描：`dist/index.html` 与 `dist/assets/*.css` 中 `https?://` 仅命中 Tailwind MIT license 注释，无外部字体 / 图标 CDN 引用；自托管 `*.woff2` 13 个；`index.html` 内联脚本数 0。

### t039 全局颜色门禁

全局颜色门禁由 `npm run design:lint` 的 `--lint` 分支承载（`src/frontend/scripts/design_tokens.mjs`）：`runLintSources(sources)` 合并执行尺寸断言（`assertNoSizeTokenHijack`）与颜色断言（`assertNoColorViolations`），一次扫描同时覆盖 Tailwind 默认调色板类（含 `/透明度` 变体）、`white` / `black` 类、旧 `surface-0..4` / `primary-foreground` 类与 hex / rgb / hsl / oklch 颜色字面量，**发现即失败、无豁免**，日志 `size+color scan: N files clean`。源集沿用 t036 口径：`collectSources("src")` 递归收集 `.ts` / `.tsx`，排除 `generated` / `styles` 目录与 `*.test.*` / `*.spec.*` / `test_setup.ts`。门禁零改 `scripts/run_gates.sh`——`design_lint` suite 已调用 `design:lint`，接入即生效。

`design_tokens.test.mjs` 覆盖 3 例纯函数断言（`assertNoColorViolations` 颜色正则的命中与放行）与 2 例集成测试（`mkdtempSync` 临时目录 + `collectSources` 走真实门禁路径，违规文件使 `runLintSources` 抛错、干净目录通过）。`doctor_cmd` / `test_cmd` / `blackbox_verify` / `gate_timeout_seconds` 章节名与命令形式不变。

### t061 会话阶段呈现与断线恢复验证

组件与页面测试（Vitest）覆盖会话阶段呈现矩阵：等待态（checking_runtime、connecting_signaling、media_waiting、reconnecting）只有轻量指示、无诊断表与操作按钮；故障态保留诊断与适用重连动作；runtime_not_ready 只有启动与查看状态；stopping 只有停止提示与查看状态；connected 无等待层（`SessionStagePanel.test.tsx`）。详情面板开关唯一性与布局：全页只有一个详情开关（页头按钮）、面板内无标题与第二开关、关闭不渲染不占位、开关状态经 `cbrowser.session.details_open` 刷新保持（`SessionPage.test.tsx`、`SessionDetailsPanel.test.tsx`）。本地化：transport 四态在页头与详情均显示当前语言文案、未知/缺失值回落本地化未知（`SessionHeader.test.tsx`、`SessionDetailsPanel.test.tsx`）；环境切换器触发器无状态徽标、下拉条目保留各环境状态（`EnvironmentSwitcher.test.tsx`）。

断线恢复以真实 hook + 可控 timer 复现（`useBrowserSession.wsRecovery.test.tsx`）：已连接后异常 WS 关闭、stats 始终健康且 ConnectionSnapshot 不变时，5 秒恢复检查后阶段收敛回 connected 且不重建 iframe；媒体不健康走既有重建路径；旧 generation 的迟到健康结果不覆盖当前状态；后端已停止时异常关闭被忽略。真实 Chrome 下的媒体健康断线恢复与无人连接保留属 [deploy] 黑盒范围（`CBROWSER_RUN_E2E=1`），云端无 Docker 时不执行、按跳过登记，不以组件测试替代其结论。

### t077 表单与长集合交互的真实浏览器验证

- 几何/滚轮/键盘/低视口矩阵不在 jsdom 里断言（jsdom 没有布局，类名断言不等于几何通过）：t077 用隔离探针应用（`.scratch/t077_browser_probe/`，导入真实组件 + 生产 CSS，mock ApiClient + 固定 200 代理/100 分组/100 环境夹具）+ Electron 44 headless（`~/workspace/omni_panel/node_modules/.bin/electron`，Hatch Chromium 157 的 Local Network Access 检查拦截一切 loopback 导航、无法用 feature flag 关掉）+ CDP 驱动（`drive.mjs`），4 个 pass 共 61 项检查：A 1280x900 light、B 1000x400 light、C 1280x900 dark（输入对比度 ≥4.5）、D 1280x900 zh；覆盖表单三列/种子不裁切/reseed 标签行对齐/无横向越出/12 帮助 + focus 开 Tooltip、窄屏 1 列、toolbar 三组可搜索选择的滚轮+末项+搜索+回显、长值截断 + title 全名、分组管理内部滚动 + 末项/提交可达、switcher/used-by/move/tz 在 400px 视口下的贴合 + 内部滚动 + 末项可达 + 搜索、tz 面板 Portal 到 body 外 + 选 Asia/Shanghai。探针与驱动不入库，证据为驱动输出文件。
- CDP 滚轮的统一规则（均经隔离调试实测）：`Input.synthesizeScrollGesture` 在按钮/可拖拽行起点上永不返回（30 秒超时），只在 Select 项/链接起点上可用；原始 `dispatchMouseEvent` mouseWheel 在内容中心点上被吞，只在容器右侧槽位（右缘内 6px、中部高度）生效，且须先有一次中心滚轮建立悬停目标；统一用“中心预热 + 槽位滚轮”，`Cdp.send` 加 30 秒超时（渲染器挂起时失败而非永久卡死）；滚动体取 `scrollHeight` 最大者（勿取文档顺序最后一个）。无头 Electron 里 CDP 鼠标点击不聚焦、键盘事件到不了 tz 输入、insertText 写不进受控输入值——tz 检查改走原生 setter + input 事件写值、鼠标点选，focus-to-open 与键盘选择由 `TimezoneCombobox.test.tsx` 覆盖。
- 集合规模矩阵（t076 的 0/1/100/1000）向前端几何延伸：200 代理/100 分组/100 环境/1000 候选的浮层与列表均按真实 `getBoundingClientRect`、`scrollHeight`/`clientHeight` 与真实滚轮结果验收，覆盖中英、长名称、窗口宽高与深浅主题；组件测试只验证搜索/选择 ID、键盘、焦点、hover/focus 帮助及同值提交语义。

## 历史实跑覆盖矩阵（t028）

下表把 p016 原行为与 p021–p024、p026、p027 的逐项义务映射到现行入口：只引用既有或 t028 新建入口，不为凑行数新造。云端结果为 t028 执行环境（无 Docker）实测；「skip」指 collect-only 通过、因无 Docker 未实跑，不得记为已验。

|来源|原行为|现行入口|触达组件|证据层级|云端结果|t032 待执行项|
|---|---|---|---|---|---|---|
|p016|网络保护真实行为|`test_supervisor_browser_network_e2e.py`（出口/媒体独立桥）、`test_supervisor_network_ownership_e2e.py`（归属/幂等/精确清理）、`test_supervisor_namespace_policy_e2e.py`、`test_supervisor_ipv6_policy_e2e.py`、`test_supervisor_policy_failure_e2e.py`（内核策略）；附网/回滚另见 `test_supervisor_reconciliation_e2e.py`|Supervisor reconcile/attach、Stream 策略安装|真实拓扑|skip|AC-008、AC-009|
|p016|Supervisor 真实配额实际生效|`test_supervisor_quota_chain_e2e.py`；CPU 腿 `supervisor_resource_probe/stream_monitor.py`|`ResourceMonitor` → `GatewayControlClient.set_quota` → Gateway `SUPERVISOR_QUOTA` → Agent/Selkies|真实拓扑 + Viewer 解码帧|skip（collect-only）|AC-008|
|p016|Agent 替换关闭旧 Viewer|`test_gateway_signaling.py::test_agent_replacement_closes_old_viewers`|Gateway 会话替换（close 1001、新 conn_id、下行回复、旧 Agent 退出后续传）|集成（真实 Gateway）|已实跑通过（t028 恢复 251fa0f 精确断言）|随 AC-014 复验|
|p021（t019）|无外部 STUN/TURN、ICE-lite 与首帧时延|`test_stream_ice_config.py`（unit）；`test_frontend_app_e2e.py` t019 用例|Stream entrypoint ICE-lite 参数、前端会话建立|unit + 真实 Chrome|unit 已跑通过；e2e skip|AC-003|
|p022（t020）|字体包三档贯通（t041 已删除 `font_bundle`，本行为废止）|`test_font_bundles.py`（unit）；`test_profile_font_bundle_api.py`（integration）；`test_browser_font_bundles_e2e.py`|API font_bundle 字段、Supervisor 注入、Browser 渲染|unit/integration + 真实拓扑|unit/integration 已跑通过；e2e skip|已废止（t041 替代，见下节）|
|p023（t021）|控制 API/文件交换/OpenAPI 契约|`tests/contract/` 与 schemas 导出校验|API 路由、协议 schema、文件交换契约|契约|已跑通过|AC-005|
|p023（t021）|Origin 变体授权|unit origin 授权测试 + integration 真实 HTTP|API 授权中间件|unit/integration|已跑通过|AC-005|
|p023（t021）|工件下载全链|`test_artifact_download_chain_e2e.py`（t028 新建）|浏览器下载捕获 → ArtifactService 入库 → API 下载字节/sha256 比对|真实拓扑|skip（collect-only）|AC-002、AC-005|
|p023（t021）|删除意图跨重启续跑|`test_artifact_delete_resume_e2e.py`（t028 新建）|`ArtifactService.delete` 意图持久化、启动 `resume_pending_deletions`|真实 API 子进程（两段启停）|已实跑通过|随 AC-014 复验|
|p023（t021）|打包 import 契约|`test_exit_reason_allowlist.py`（import `cbrowser.runtime_event_log` / `emit_runtime_event_log`）|打包后模块路径|unit|已跑通过|—|
|p024（t022）|X11 helper 权限收敛|`test_x11_helper_permissions_e2e.py`（t028 新建）；另见 `test_supervisor_orphan_helpers_e2e.py`|`DockerAdapter.setup_x11_permissions`|真实 Docker|skip（collect-only）|AC-006|
|p024（t022）|缓存代次|`test_supervisor_cache_generations.py`|Supervisor 缓存代次封存/重验|unit|已跑通过|随 AC-014 复验|
|p024（t022）|双族网络策略 DROP|`test_supervisor_namespace_policy_e2e.py`、`test_supervisor_ipv6_policy_e2e.py`、`test_supervisor_policy_failure_e2e.py`|netns 策略安装与失败封闭|真实拓扑|skip|AC-006|
|p024（t022）|keymap 调用顺序|`test_t063_patched_keyboard_behavior.py`、`test_stream_binding_guards.py`|Stream keymap 行为（t063 起为受控构建包内实现，原 ABI 适配层已删除）|unit|已跑通过|AC-006（真实调用顺序）|
|p024（t022）|多 Agent 注册预算|`test_gateway_registration_budget_e2e.py`（t028 新建）；集成层见 `test_gateway_signaling.py`|Gateway `RegistrationThrottle`（在途 4、失败 20/60s、重启恢复）|真实拓扑 + 集成|e2e skip（collect-only）；集成已跑|AC-006|
|p024（t022）|search-defaults 真链|`test_search_defaults_retry_live_e2e.py`（t028 新建）；`test_api_search_defaults_routes.py`、`test_runtime_coordinator_integration.py`（integration）|API retry 路由（CSRF/幂等键）→ RuntimeCoordinator → Supervisor → 状态围栏|真实进程链 + 集成|e2e skip（collect-only）；集成已跑|AC-006|
|p026（t023）|前端会话/请求语义与构建链|src/frontend Vitest（含 t025 残余回归）；`frontend_probe` harness（镜像身份只经 REQUIRED_E2E_ENV 注入，t028 删除 `.scratch` 旁路读取）|前端 ApiClient/SSE、host_builder 构建|前端 + 契约|已跑通过|AC-007|
|p027（t024）|Supervisor/Stream 镜像真实构建|`config/docker/` 各 Dockerfile；run_gates 证据模式 manifest 的 `image_identity`|镜像构建与身份固定|构建证据|manifest 机制 unit 已验；真实构建未跑|AC-002|

## t032 运行映射（t028）

t032 执行者按本表运行，不需要回读 t028 的执行过程。所有 E2E 先按 `config/docker/` 的 Dockerfile 构建镜像并以 `docker image inspect` 的 `.Id` 固定身份；预算为 M1 Max 基准的预留量，以目标机实测为准。结果 artifact 字段以证据模式 `manifest.json` 为准：`suites[].name/command/exit_code/log/junit`、`image_identity`、`all_passed`；AC-015 最终验收报告逐项引用实际镜像 ID、退出码、逐 suite 计数（以 junit 为准）与 JUnit 路径，不得以云端结果替代。

|t032 待执行项|指令|所需镜像与环境变量|资源/时间预算|结果 artifact 字段|
|---|---|---|---|---|
|AC-002 镜像构建与身份固定|逐个 `docker build -f config/docker/<name>/Dockerfile` 后 `docker image inspect` 取 `.Id` 写入 env 文件；再以 `CBROWSER_E2E_REQUIRED=1` 收集校验|全部 REQUIRED_E2E_ENV 镜像变量 + 引擎/GeoIP 缓存|首次全量构建为主要耗时，预留半天（含缓存预热）|`image_identity`；报告记录实际镜像 ID|
|AC-003 ICE/首帧|`CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 或单跑 `test_frontend_app_e2e.py` 的 t019 用例|RUNTIME/STREAM/API/CADDY 镜像 + 官方 Chrome|单用例数分钟|`suites[].exit_code/log/junit`；报告含候选类型与首帧样本|
|AC-004 字体三档（t041 删除 `font_bundle`，本项废止）|单跑 `test_browser_font_bundles_e2e.py`|RUNTIME 镜像|数分钟|同上；附三档渲染证据路径|
|AC-005 契约真实拓扑|必需模式全量 E2E（见 AC-014 指令）|全镜像集|完整 E2E 按小时级预留、分批执行|manifest 全部字段|
|AC-006 运行时恢复|单跑 `test_x11_helper_permissions_e2e.py`、`test_gateway_registration_budget_e2e.py`、`test_search_defaults_retry_live_e2e.py` 与 namespace/ipv6/policy_failure 三件|SUPERVISOR/GATEWAY/API/RUNTIME/STREAM 镜像|每件数分钟|`suites[]` 逐项退出码与 log|
|AC-007 前端部署|部署产物上单跑 frontend app/session E2E|部署 release + 全镜像集|数十分钟|同上|
|AC-008 p016 配额/网络|单跑 `test_supervisor_quota_chain_e2e.py`、`test_supervisor_browser_network_e2e.py`、`test_supervisor_network_ownership_e2e.py`|全镜像集 + 引擎缓存|配额链含 CPU 采样窗口，约 10 分钟级|stream_monitor proof JSON（windows/deliveries）+ manifest|
|AC-009 附网/回滚与发布演练|单跑 `test_supervisor_reconciliation_e2e.py`；发布演练按 `DOCKER_DEPLOYMENT.md` 步骤|全镜像集|数十分钟 + 演练人工步骤|同上|
|AC-014 required + 证据模式全跑|`CBROWSER_E2E_REQUIRED=1 CBROWSER_RUN_E2E=1 CBROWSER_GATE_EVIDENCE_DIR=<dir> scripts/run_gates.sh`|全镜像集与缓存|全量门禁 + 完整 E2E，预留半天|manifest.json（逐 suite 计数以 junit 为准、`all_passed`、`image_identity`）|

## 自动化兼容性探针矩阵（t029）

探针在 `tests/fixtures/automation_probe/`，结论 spec 为 `docs/specs/automation_compatibility.md`。证据分级：云端已验（目标引擎 linux-x64 + Xvfb）≠ 真实镜像已验；真实 arm64 镜像、容器化 X11/Stream、Mac Chrome Viewer 只在 t032 判定，云端结果不得记为其 PASS。

|探针|入口|层级|云端状态|
|---|---|---|---|
|探针机制与判定规则（阈值、脱敏、命令分类）|`tests/unit/test_automation_probe_harness.py`|unit|已跑|
|全链矩阵 + 下载归属/恢复 + 授权拒绝|`test_automation_probe_chain.py::test_probe_chain_target_engine_matrix_and_disconnect`、`::test_probe_chain_ordinary_chromium_matrix`|integration|已跑|
|Dialog 基线（普通 Chromium 全链 / 目标引擎直连）|`::test_probe_chain_dialog_contract`、`::test_probe_target_engine_dialog_contract`|integration|已跑|
|外部 Browser.close 停 Profile|`::test_probe_chain_external_browser_close_stops_profile`|integration|已废止：t030 隧道策略变更为拒绝，测试整体替换为 `test_probe_chain_external_browser_close_rejected`（见下节）|
|L0–L6 增量与 CDP/XTEST 输入比较|`tests/fixtures/automation_probe/run_levels.py`（env：CBROWSER_T029_ENGINE_CACHE、CBROWSER_T029_REPORT_DIR、T029_XTE、T029_SAMPLES）|采样驱动|已跑（每级 5 样本）|
|t032 真实镜像复核|`tests/e2e/test_automation_compatibility_probe_e2e.py`（`CBROWSER_T029_PROBE_E2E=1` 门控）|e2e|默认 skip，t032 执行|

预登记判定：L0–L6 每级 ≥5 个独立进程样本；字段值落在 L0 全部样本之外且该级 ≥4/5 复现才记新增变化。输入比较的采用规则：只有 CDP 出现可复现新增变化或坐标误差 >1 CSS px 才判定 XTEST 有采用收益。采样样本目录在样本结束后自清理（小 tmpfs 上 profile 目录堆积会撑爆磁盘）。外站检测器（BrowserLeaks/CreepJS/Pixelscan）不可达记 NOT_RUN，不以总分或 isTrusted 证明不可检测。

## Agent 执行器验证（t030）

执行器测试在 `tests/unit/test_agent_executor_*.py`（账本、ref、Dialog、
CLI、隧道过滤、跨调用状态）与
`tests/integration/test_agent_executor_chain.py`（真实 Chromium +
目标引擎链路）。证据分级与 t029 相同：云端已验 ≠ 真实镜像已验；
真实 arm64 镜像、容器化 X11/Stream、Mac Chrome Viewer 只在 t032 判定。

|用例|入口|云端状态|
|---|---|---|
|CLI 端到端（用户页快照、agent 页 popup 归属、输入提取、清理）|`test_executor_cli_chromium_end_to_end`|已跑|
|Dialog pending 与遗留（应答、消解结果）|`test_executor_dialog_pending_and_legacy`|已跑|
|ref 导航失效与节点替换失效|`test_executor_ref_stale_after_navigation_and_replace`|已跑|
|隧道拒绝与会话下载捕获|`test_tunnel_rejections_and_session_download_capture`|已跑|
|隧道脚本登记与断开清理|`test_tunnel_script_registration_cleaned_on_disconnect`|已跑|
|目标引擎核心流|`test_executor_target_engine_core_flow`|已跑|
|t029 策略变更替换：外部 close 被拒、no_defaults=False 连接被拒|`test_probe_chain_external_browser_close_rejected` 及矩阵测试的 False 分支（t030 裁决来源）|已跑（引擎缓存检测：`CBROWSER_T029_ENGINE_CACHE` 优先，其次包默认 `~/.cloakbrowser`，再其次 `~/.cache/cloakbrowser`；三处皆无则 skip 并在 skip 信息中明示该变量）|
|prompt 对话框 accept + promptText 真实浏览器验证|`test_executor_dialog_prompt_accepts_text`|已跑|
|文件选择独立步骤（跨调用会话先请求 document）|`test_executor_set_input_files`（integration）+ `test_cli_set_input_files_step`（unit fake）|已跑|
|超时/取消可区分（step_timeout、dialog_timeout、dialog_not_open、cancelled、失败后清理）|`test_cli_timeout_codes_are_distinguishable`、`test_cli_program_timeout_and_cancel_are_distinguishable`|已跑|
|安装入口与 --help 冒烟|`test_cli_help_smoke_and_entrypoint_declaration`|已跑|

云端实测修正的 t029 结论（t032 不必复测旧语义）：AX 树只在 frame 根节点
带 frameId（快照 frame 归属改以 DOM 映射为准）；`addScriptToEvaluateOnNewDocument`
须先 `Page.enable` 否则注册成功但脚本不运行；无认领会话时 Chrome 在打开
时即自动 dismiss dialog（遗留消解为 false）；lingering 处理会话滞留的
dialog 属 Chrome 层限制（新会话无法启用 Page 也无法应答），见执行器规约。

## 真人优先控制权验证（t031）

控制权测试在 `tests/unit/test_control_service.py`（状态机、代次、
reclaim、身份匹配矩阵）、`test_stream_takeover_classifier.py`（分类表与
前台判定）、`test_tunnel_registry.py`（注册表与代次围栏）、
`test_tunnel_filter_autoattach.py`（自动挂接 backstop）、
`test_dialog_attendant.py`（状态机与服务连接应答）、
`test_agent_executor_control.py`（CLI 控制面）、`test_control_migration.py`
（0009 隔离库升级与备份恢复），集成在 `test_control_api.py`（端点全流程
与隧道关闭）、`test_control_supervisor_close.py`（Supervisor 关闭端点与围栏）、
`test_control_http_clients.py`（CLI/Gateway 客户端对 stub 服务）、
`test_stream_takeover_report.py`（Stream 上报 envelope 与 pending 语义）与
`test_control_attendant_chain.py`（真实 Chromium 链）。

|用例|入口|云端状态|
|---|---|---|
|attendant 滞留 dialog 跨会话 peek 与应答、release 后默认消解|`test_attendant_holds_dialog_and_release_restores_default`|已跑|
|控制认领/交接/恢复全流程与隧道关闭|`test_control_claim_handoff_restore_flow`、`test_control_handoff_closes_registered_api_tunnels`|已跑|
|Supervisor 关闭端点与代次围栏|`test_close_tunnels_closes_and_fences`|已跑|
|CLI 控制往返与 stale 代次围栏|`test_cli_claim_handoff_round_trip_and_stale_fence`|已跑|

链实测修正的 t031 结论（t032 不必复测）：dialog 打开后才 attach 的新会话
无法观测或应答它（Page.enable 在 modal dialog 后挂起、handleJavaScriptDialog
报无 dialog），滞留 dialog 只能由 attendant 会话经控制面应答；接管 release
后 dialog 回归 Chrome 默认处置。目标 WebRTC/X11 来源的接管、原生权限交接
用例与真实拓扑下的接管/恢复只在 t032 判定。

## t032 Linux arm64 探针入口

目标引擎默认为 `146.0.7680.177.3`，可用 `CBROWSER_T029_TARGET_ENGINE_VERSION` 显式选择；缓存查找、BrowserRunner 启动和报告使用同一版本。云端 `.5` 仅作跨版本参考。

在宿主用不可变 Browser 镜像 ID 核对本地 tag 后，构建独立探针镜像；不重建生产镜像：

```bash
docker tag "$CBROWSER_RUNTIME_TEST_IMAGE" cbrowser-probe-base:local
docker build -f config/docker/automation_probe/Dockerfile \
  --build-arg BROWSER_IMAGE=cbrowser-probe-base:local -t cbrowser-probe:local .
export CBROWSER_PROBE_TEST_IMAGE="$(docker image inspect --format '{{.Id}}' cbrowser-probe:local)"
export CBROWSER_T029_ENGINE_CACHE="${HOME}/kar/code/.cbrowser/engine-cache"
export CBROWSER_E2E_FONTS_DIR="$PWD/data/fonts"
export CBROWSER_T029_REPORT_DIR="$PWD/.scratch/t032/probe-evidence"
bash scripts/run_automation_probe.sh
```

入口要求 Linux arm64 镜像、可执行目标引擎、已验证的 Windows 字体集和空证据目录。脚本选择有效的默认字体集，只读挂载其目录，并将同一 `font_set_id` 写入真实 BrowserRunner 探针快照。字体集缺失或校验失败会进入预检报告，必跑模式退出。仓库及引擎只读挂载，独立容器不挂 Docker socket 或生产数据；提供 Xvfb/XTEST；链路 Dialog 与执行器测试的显式浏览器路径同样指向选中目标引擎。容器中的生产 Python 组件通过 loopback 建立 API → Supervisor → Agent → CDP 链路；这不替代独立 Stream/Viewer 容器 E2E。子测试 JUnit 不得含 skip，报告和镜像身份留在证据目录。AC-012 外站不可达或样本不足记 `INCONCLUSIVE`；AC-013 人工项按用户决定记 `OUT_OF_SCOPE_BY_USER`。

## t041 指纹平台与平台字体集验收映射

下表把 t041 的 AC-001~009 映射到测试与证据入口；契约全文见 `docs/tasks/t041_fingerprint_platform_fonts/task.md`，需求级 spec 见 `docs/specs/fingerprint_platform.md`。证据引用：正式 spike `docs/spikes/s014_fingerprint_platform_fonts/report.md`、findings `d032` / `d033`。

|AC|行为|测试 / 证据|
|---|---|---|
|AC-001|导入工具生成带 manifest（来源、来源系统版本、逐文件 sha256）的不可变字体集；相同内容重复导入同一 `set_id`，内容变化得新 `set_id`，已有集不被修改|导入工具 / 内容寻址 unit|
|AC-002|`GET /api/v1/font-sets` 需登录会话，列出平台、来源、版本、静态完整性与 `used_by_count`；文件被篡改或缺失时完整性显示不一致|integration API 用例 + manifest 完整性检查|
|AC-003|`fingerprint_platform` / `font_set_id` 可经创建与 PATCH 设置；引用不存在或平台不一致的集被拒绝；新建 Profile 默认用平台最新集；修改任一生成新配置版本；启动参数取自绑定快照|unit（校验、默认选择、fontconfig 生成）+ integration（API / 配置版本快照）|
|AC-004|两平台 `navigator.platform`、UA、UA-CH `platform` / `platformVersion` 与所选平台一致|真实引擎 E2E（离线探测页，`http://127.0.0.1` / HTTPS 安全上下文）；CH `architecture` 不做半套覆盖（`d032` + `p045`），文本不改|
|AC-005|windows 检出 Windows 检测字体清单、检不出 Mac 专有字体，macos 反之；两平台都检不出 Liberation 等 Linux 字体；可见字体只来自基础字体与绑定集|真实引擎 E2E 离线字体探测页；spike `fc-list` 隔离实测（`d033`）|
|AC-006|绑定集缺失或与 manifest 不一致时启动失败封闭 `font_set_unavailable`；null 时正常启动并报告平台字体未配置|unit + 真实引擎 E2E 失败封闭|
|AC-007|runtime 响应与 SSE 含实际 `font_set_id` 与 `missing_fonts`，与 Agent 用该 Profile fontconfig 的检查结果一致|integration（runtime 响应 / SSE 字段）+ Agent fontconfig 复核|
|AC-008|镜像层与 git 仓库无平台字体；部署 / 发布脚本不复制字体目录；task worktree 经 `.worktreeinclude` 共享同一字体目录|`docker save` 镜像层扫描 + 仓库扫描 + 脚本静态检查|
|AC-009|`font_bundle` 字段、镜像字体包、代码与文档引用一并删除，扫描为空|全仓 grep 为空 + 增量迁移 `0002_fingerprint_platform.py` 删除列|

## t075 运行身份与真实就绪验收映射

下表把 t075 的 AC-001~009 映射到测试与证据入口；契约全文见 `docs/tasks/t075_profile_identity_assets_and_readiness/task.md`，需求级 spec 见 `docs/specs/fingerprint_platform.md`。云端无 Docker/真实引擎：AC-009 与 GPU 动态实测顺延本地补验 p137，不得记为已验。

|AC|行为|测试 / 证据|
|---|---|---|
|AC-001|字体绑定后端托管：创建绑定平台默认集、已配置字体根而无集时创建失败、请求拒绝手选字段|unit `test_t075_profile_identity.py` + OpenAPI 导出比对|
|AC-002|克隆保留已验证绑定、切平台重绑、无集切平台失败且原配置不变；GPU 字段与透传 flag 删除|unit `test_t075_profile_identity.py`；全仓 grep `gpu_family` 为空；同 seed 重启前后 WebGL 实值一致性为动态实测，待 p137 本地补验|
|AC-003|配色只剩 light/dark、默认 light、请求拒绝第三态|unit `test_t075_profile_identity.py` + 前端 `ProfileForm` 用例|
|t099|绑定配色派生原生外壳主题（浅 1/深 2、系统主题固定 0、既有 Preferences 保留、损坏重建）＋表单双语说明与保存回显|unit `test_t099_native_color_scheme.py` + 前端 `ProfileForm` t099 用例；真实外壳/网页行为为 [deploy]，本地补验 p162/p163|
|AC-004|迁移 0013 改写行与快照、不可等价映射改写前阻塞、幂等、备份恢复演练|unit `test_t075_migration.py`（真实 SQLite + alembic）|
|AC-005|字体源目录不存在时 Supervisor 挂载构造失败|unit `test_t075_supervisor_fonts.py`|
|AC-006|挂载空/manifest 损坏/内容不符（逐文件 sha256 复核）/无必需字形时验证失败且健康不就绪；Runner 接缝真实验证后才启动|unit `test_t075_font_verification.py` + `test_t075_runner_fonts.py` + `test_t041_font_runtime.py` 就绪门禁|
|AC-007|CJK 关时中文字体不可见、开时中文面可枚举（真实 fc-list）且中文字形经 FreeType 真实光栅化证明|unit `test_t075_fontconfig.py` / `test_t075_font_verification.py` / `test_t075_glyph_render.py`（宿主真实字体）；Chrome 引擎内渲染待 p137|
|AC-008|可选探测缺口与必需失败在结论中区分；普通配置变更不触碰会话存储|unit `test_t075_font_verification.py`；`test_t075_profile_identity.py::test_ordinary_config_change_keeps_user_data_and_binding` 断言用户数据目录字节不变；配置版本分类（`include_cjk_fonts` 为 runtime 字段）|
|AC-009|[deploy] 真实编排双平台隔离与中英文可读、错误挂载对照不就绪|云端不可验，顺延本地补验 p137|

## t051 运行时与部署可靠性验收映射

下表把 t051 的 AC-001~021 映射到测试与证据入口；契约全文见 `docs/tasks/t051_runtime_deploy_reliability/task.md`，需求级 spec 见 `docs/specs/runtime_lifecycle.md` / `release_deployment.md` / `fingerprint_platform.md` / `access_control.md`。本机无 Docker、无真实部署环境：AC-013 真实部署、AC-014 双实例真实 Docker、AC-015 真实 Docker 挂起三项按链口径跳过按 pass 计，替代验证见表内，真实环境验证须在用户机按 t032 演练补验，不得记为已验。

|AC|行为|测试 / 证据|
|---|---|---|
|AC-001|数据库文件（含 `-wal` / `-shm`）不位于任何宿主 bind mount 上|compose 结构测试（`test_t027_release_controller.py` 的 compose 断言）|
|AC-002|schema 代际检查在新存储位置上仍按原语义放行/拒绝，且不以写模式打开数据库|fake Docker 驱动 `deploy.sh`（旧代拒绝、合法代际放行）；`db_inspect.py` 单元测试|
|AC-003|部署前备份产生宿主可取得的数据库副本；用该副本恢复后 API 正常启动且数据一致|fake Docker 备份+恢复往返测试；`db_backup.py` / `db_restore.py` 单元测试|
|AC-004|volume 无库而宿主旧路径存在 `cbrowser.db` 时部署提示位置与处置方式，旧文件不被删除/覆盖|fake Docker 旧库提示测试|
|AC-005|瞬时数据库错误（BUSY/LOCKED/IOERR 含扩展码）返回 503、稳定错误码、`retryable=true`；确定性错误响应不变|`test_t051_db_errors.py`（分级矩阵、API 503 形状）|
|AC-006|登录建会话遇有限次瞬时故障后恢复则成功；持续超限返回可重试错误，不返回 500|真实 SQLite 库上的登录重试恢复 + 持久失败测试；`test_api_subprocess.py` 真实 busy 超时用例|
|AC-007|数据库错误日志含 SQLite 错误码名、方法与路径，不含 SQL 参数值、密码、会话 token|`test_t051_db_errors.py`（日志断言）；`str(exc.orig)` 永不记入日志|
|AC-008|登录页收到可重试数据库错误时显示当前界面语言的本地化文案，不显示后端英文原文|`LoginPage.test.tsx`（503 两类错误码 + 401 透传对照）|
|AC-009|默认部署时 API 与 Supervisor 看到主仓 `data/fonts` 中的字体集；`CBROWSER_FONTS_DIR` 可覆盖|fake Docker 字体 preflight 测试；compose 结构测试|
|AC-010|字体目录缺失或无有效集时部署输出可执行提示；字体路径一致性由测试断言|fake Docker 字体警告/有效集测试；`check_font_sets.py` 单元测试|
|AC-011|Browser、Stream 及辅助容器启动失败时异常与日志含 Docker 原始错误信息，凭据类内容已脱敏|`test_t051_shared_redaction.py`、`test_t051_docker_error_detail.py`（脱敏形态矩阵）|
|AC-012|两不同编号 Profile 的 Browser/Stream 的 `com.docker.compose.service` 分别为 `<NNNN>-browser` / `<NNNN>-stream`，project 仍为 `<prefix>-profiles`|`test_t050_sandbox_grouping.py`、`test_refactor_behavior_equivalence.py`|
|AC-013|真实部署后登录、Profile 出图、named volume、设置页字体集、OrbStack 分组|**跳过（本机无 Docker）**；替代：AC-001 结构断言 + fake Docker 全流程测试；真实部署须在用户机验证|
|AC-014|同一 daemon 两实例媒体子网池互不重叠，池重叠部署失败并提示；两实例并发启动 Profile 不因子网冲突失败|fake Docker 池重叠拒绝/放行测试；并发三 Profile 分配不同子网测试；**真实双实例 Docker 部分跳过**，须在用户机验证|
|AC-015|Docker 网络 API 挂起超超时时该次启动明确失败，其它 Profile 网络创建不被阻塞|阻塞式 fake client 超时测试（0.2s 超时、并发 fast 成功、预留释放）；**真实 Docker 挂起部分跳过**，须在用户机验证|
|AC-016|prefix 含大写、空格、斜杠或 `-` 时 deploy.sh 与 Supervisor 启动均在任何 Docker 操作前失败并提示|fake Docker prefix 校验测试；`test_t051_supervisor_identity.py`（校验矩阵、runner main 拒绝）|
|AC-017|deploy.sh 写发布指针任意步骤中断后 current/previous 仍一致，rollback 可执行|fake Docker JSON 指针 + 损坏指针替换测试|
|AC-018|数据库文件存在但不可读时 deploy 与 rollback 都在启动/替换任何容器前拒绝|fake Docker 不可读库 fail-closed 测试（`db_inspect.py` 单元测试）|
|AC-019|默认数据根、现行文档、源码与脚本不含产品代际标识；新增时 hygiene 测试失败|`test_t051_generation_hygiene.py`（15 模式全仓扫描）|
|AC-020|证据脱敏与 Docker 错误脱敏对 URL 内嵌凭据、任意 cookie 值、含空格敏感值与家目录路径均输出脱敏占位|`test_t051_shared_redaction.py`（参数化矩阵）|
|AC-021|容器 project 标签伪造为本实例分组但 instance-id 不符时 deploy.sh 拒绝、Supervisor 不认领；缺 instance-id 标签不被认领|fake Docker 伪造 project 拒绝测试；`test_t051_supervisor_identity.py`（三处扫描过滤、helper 清理、core lookup 过滤器）|

## t044 门禁并行化与验证工具

本节的机械锚点仍是上文 `doctor_cmd` / `test_cmd` / `blackbox_verify` 章节命令；日常全量门禁唯一入口 `scripts/run_gates.sh`，E2E 必需模式入口 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh`，命令形式不变。需求级契约见 `docs/specs/gate_verification.md`。

### suite 并行与串行标注

- unit / integration / E2E 由 `run_gate_suite` 分两阶段执行：并行 `-n "$WORKERS" -m "not serial"`（`WORKERS` 由 `CBROWSER_GATE_WORKERS` 覆盖，默认 4）与串行 `-n 0 -m "serial"`；两阶段 JUnit 由 `scripts/merge_junit.py` 合并为单一 `junit/<suite>.xml`，用例集合与改造前一致。
- 时序敏感、固定宿主端口、嵌套 pytest 或 sqlite 竞争的用例以模块级 `pytestmark = pytest.mark.serial` 标注，在单进程阶段执行，期间不与任何其它用例并发。`pyproject.toml` 注册 `serial` marker。
- 每个 xdist worker 由 `PYTEST_XDIST_WORKER` 经 `tests/fixtures/e2e_env.py::worker_resource_offsets` 派生独立 UDP / HTTP 端口区间与 media 子网；basetemp 按阶段与 worker 隔离；容器 / 网络名沿用随机前缀。suite 结束不残留本轮资源。

### 并发分组与证据

- evidence 模式下后端组（contract / unit / integration）与前端组（design_lint / design_check / frontend_test / frontend_build）并发执行，E2E 在两组 `wait` 完成后开始；逐 suite 写 `suites.d/*.tsv` 片段，按固定 `SUITE_ORDER` 合并为 `suites.tsv`，manifest / junit / 脱敏日志格式不变，任一 suite 非零则总退出码非零。默认模式保持串行 fail-fast。
- `design:tokens` 是生成命令（会重写受跟踪的 `design_tokens.css`），已从门禁移除；门禁只做只读 `design:lint` / `design:check`。`design_tokens.css` 过期时 `design:check` 使门禁失败，且完整门禁前后受跟踪文件内容不变。
- 环境准备复用持久共享 uv 缓存（`CBROWSER_GATE_UV_CACHE`）与 gate venv（`CBROWSER_GATE_VENV`），以 `gate-requirements.txt` 哈希戳判定复用；缓存就绪时 `logs/environment.log` 仅记录 `reuse cached venv`，无依赖下载。

### 必跑模式前置封闭

- `require_e2e_env` / `require_e2e_available` 统一收口前置检查；必跑模式 `CBROWSER_E2E_REQUIRED=1` 缺失即 `pytest.fail` 并列出缺失项，非必跑 skip。镜像变量还须通过 `image_identity_problems` 的 `sha256:<64hex>` 不可变身份与本地存在校验。
- 指纹平台 E2E 从 `CBROWSER_E2E_FONTS_DIR` 持久字体目录读取经 `scripts/import_font_set.py` 导入的内容寻址字体集（windows 来自微软官方 Windows 11 企业评估版 ISO 的 `sources/install.wim` → `Windows/Fonts`，macos 来自本机系统目录），不依赖 worktree 私有 `.scratch`；字体不入库、不进镜像。conftest 在必跑模式 collection 期额外校验字体集、引擎 / GeoIP 缓存与 Docker daemon。
- 该变量是 E2E 专用：产品 `CBROWSER_FONTS_DIR` 若在门禁环境存在，API 会给新建 Profile 绑定默认字体集，而 E2E 的 Supervisor 容器看不到宿主目录会 `font_set_unavailable` 失败封闭；`scripts/run_gates.sh` 对该产品变量全程 `unset`，只向 E2E 进程提供 `CBROWSER_E2E_FONTS_DIR`。
- E2E suite 先跑单进程 `--collect-only -n 0` preflight，前置缺失时一次干净 `pytest.exit(2)` 列出缺项，不让每个 xdist worker 各自失败。模块级开关启用的探针用例为显式可选用例外。

### 验证工具与弃用策略

- `requirements_check` suite 运行 `scripts/generate_requirements.sh --check`，锁与导出 requirements 漂移即失败；E2E 必跑模式 `image_packages` suite 对 browser / stream / gateway / supervisor / api 五个运行镜像运行 `scripts/verify_image_packages.py`，镜像内已安装包集合与依赖锁不一致即失败。
- `pyproject.toml` 的 `filterwarnings` 以 `error::DeprecationWarning` 兜底，仅精确登记忽略三条第三方来源（httpx per-request cookies、aiohttp bare functions、jsonschema RefResolver）；产品源码弃用用法从根因修正，不靠忽略掩盖：`status.HTTP_422_UNPROCESSABLE_CONTENT`、SQLAlchemy `lazy="raise"`、`aiohttp.ClientWSTimeout(ws_receive=...)`、Alembic `path_separator=os`、`asyncio_default_fixture_loop_scope`。
- 门禁新增 `scripts/merge_junit.py`；`tests/unit/test_t028_run_gates_evidence.py` 的 stub 契约随 suite 列表同步（去 `design_tokens`、加 `requirements_check`）。

## t045 门禁稳定性与 E2E 遗留缺陷收口

需求级契约见 `docs/specs/gate_verification.md` 第 9 节；`doctor_cmd` / `test_cmd` / `blackbox_verify` 机械锚点命令形式不变。

- `run_gate_suite` 两阶段对 pytest exit 5 对称：并行阶段用例全标 `serial` 时不再假失败，两阶段皆空判失败并列出缺项，junit 仍合并串行结果（`scripts/run_gates.sh`）。
- 门禁启动与 `EXIT` / `INT` / `TERM` 中断经同一套 trap 调用 `scripts/gate_container_cleanup.py`：仅按 `com.cbrowser.gate-run` 标签与本地运行租约清理已结束运行资源；容器和网络使用同一归属规则，无标签、未知租约或活跃租约一律不删，不再按名称放行；删除使用 Docker 不可变资源 ID，避免 sparse 列表缺少名称造成漏清理（`tests/unit/test_t045_gate_container_cleanup.py`）。
- 前端 E2E 同文件共享一套容器栈：`test_frontend_session_e2e.py` 改 module-scope `SharedContainerStack`，用例间以 `reset_profile_state`（stop + delete profile）只重置状态；`test_frontend_app_e2e` / `test_frontend_media_e2e` / `test_frontend_display_apply_e2e` / `test_frontend_app_auth_e2e` 核实本就是 module-scope 共享栈、天然满足，不重复改造。隔离语义由 `tests/unit/test_t045_e2e_shared_stack.py` 覆盖。
- Selkies wheel：`CBROWSER_SELKIES_WHEEL_CACHE` 指向已锁定 SHA256 的本地缓存；`vendor_selkies_web(..., allow_download=False)` 与 E2E 用例不发起公网请求；必跑模式 collection 期校验缓存存在与哈希，缺失时失败封闭列出缺项（`tests/e2e/conftest.py`、`test_frontend_adapter_build.py`、`tests/unit/test_t045_selkies_wheel_cache.py`）。
- Selkies 受控构建（t063，ADR 034）：`tests/unit/test_t063_selkies_controlled_build.py` 断言身份清单与 vendor pin、uv.lock、Web 客户端清单三方一致，构建两次字节一致且哈希与清单相等，产物差异面恰为声明的补丁目标＋METADATA 版本行＋包内构建戳，篡改补丁、补丁上下文漂移与上游哈希不符均失败封闭；`tests/unit/test_t063_patched_keyboard_behavior.py` 直接对构建产物执行键盘三行为（named 过滤、text_room 回退、prebind 容量与 reload/settle）、`__main__` 工厂钩子三态与策略工厂接缝断言，并守护启动路径无运行时全局替换与 `getsource` 扫描。Stream 镜像在 builder 阶段以同一脚本重建并校验安装戳；镜像内真实 X 行为由 `tests/e2e/test_stream_x11_keymap_e2e.py` 断言受控版本号与绑定保持。
- 负载下时序判定改就绪条件驱动：`tests/fixtures/wait.py` 的 `poll_until` / `wait_until_sync`（deadline + 最后观测），不靠固定 sleep 或上调超时。ac007 媒体帧以「stage 文案 + RTP 增长 + worker 已丢弃编码帧」复合就绪谓词判定；supervisor dual_profile 的 API / Supervisor health 以就绪条件收敛后再 POST。

## t046 E2E 基础设施重构与协议探针模型归一

- **全仓唯一 Docker E2E Harness 铁律**：`tests/e2e/test_runtime_coordinator_e2e.py` 彻底重构接入标准的 `FrontendAppTopologyHarness`；彻底移除测试用例内私有 API 子进程、私有 Docker 启动与自建 `finally` 遍历删除逻辑。所有测试容器、网络、卷的分配、运行、观察与清理严格收敛于 `GatewayTopologyHarness` / `FrontendAppTopologyHarness` 与 `cleanup_prefixed_resources`，受 `CBROWSER_E2E_DELETION_LOG` 统一结构化审计。
- **协议探针异步事件流模型**：`tests/e2e/test_stream_selkies_tokens_e2e.py` 中被驱逐旧连接的客户端使用后台并发任务异步监听 Close Frame，确保实时响应服务端 RFC 6455 关闭握手，消除底层 Transport 提早掐断导致的 `1006 ABNORMAL_CLOSURE` 假失败；严格维持 `close_code == 4001` 与 `Superseded by a new connection.` 精确断言。

## t060 门禁运行归属、用例下限与隐私扫描

- `scripts/gate_run.py` 在 venv 父目录持排他 preparation 锁完成检查、重建和安装；运行锁在重建期排他、suite 执行期共享。热门禁可同时读取同一 venv，requirements 变化后的重建必须等全部运行读者退出。macOS 与 Linux 均通过 `fcntl.flock`，不依赖外部 `flock` CLI。
- 同一 checkout 的门禁持独占锁直至全部产物消费者退出，防止 Vite 清空另一轮正在验证的 dist；不同 worktree 仍可共享 venv 并发运行。接线单测在独立仓库副本执行，避免嵌套门禁竞争父进程工作区。
- Docker SDK 禁用 `use_config_proxy`，CLI adapter 显式清空注入代理并设置内部网络直连，避免本机 Docker 配置向测试容器注入代理。显式 Profile 代理配置仍由产品 API 管理，不改宿主 Docker 配置。
- 每轮生成 UUID run_id，在共同 Git 目录 `gate_runs/` 持文件租约。Docker CLI adapter、测试 SDK fixture 和 Supervisor 创建路径传播 `com.cbrowser.gate-run` 标签。启动清理只删本机登记且租约已结束的资源；缺少标签或租约、租约仍活跃、归属查询异常均不授权删除。中断后继承描述符的子进程继续受租约保护。退出清理失败保留非零退出码并写入 manifest。
- `protocol_drift_check` 是 evidence 首个 suite，按 Supervisor 协议、Stream 协议、OpenAPI 前端类型顺序执行。它失败时仍产生全部 suite 的脱敏日志和完整 manifest；默认模式保持 fail-fast。
- 下表是当前测试收集基线。pytest 按合并 JUnit 的实际 testcase 数校验（不能拿 XML 声明总数冒充）；Vitest 按 JSON 报告 `numTotalTests` 校验。任一报告缺失、损坏或低于下限即失败。测试集合变化必须重新收集并同步代码与本表，不降低阈值掩盖漏跑。

|suite|最小用例数|计数来源|
|---|---|---|
|contract|389|pytest JUnit|
|unit|1654|并行与 serial 合并 JUnit|
|integration|196|并行与 serial 合并 JUnit|
|frontend_test|499|Vitest JSON|
|e2e|105|并行与 serial 合并 JUnit|
|real_engine|2|必需 node ID 与 probe JUnit 双向核对|

- 命令型 suite 不存在 pytest 收集数：`protocol_drift_check`、`requirements_check`、`design_lint`、`design_check`、`frontend_build` 最小为一次完整成功执行，任一内部命令失败即 suite 失败；`image_packages` 必须完整校验六个运行镜像（含 `network_policy`），缺少任何变量返回 skipped（77），完整门禁视为失败。缺少 suite 结果仍由 `finish_evidence` 拒绝，不以旧 TSV 补齐。

- E2E 模块用 `pytest.mark.e2e_images(*names)` 声明镜像依赖；必跑模式只检查所收集用例的声明并集，未声明用例退回全部前置。需要 Browser 的用例同时要求引擎和 GeoIP 缓存。非消费者不要求额外镜像；实际 fixture 仍通过 `require_e2e_env` / `require_e2e_available` 失败封闭。

- Browser / Stream 存在性分别观测。停止须两者都不存在；单个残留与 Docker API 错误均不得归一为已停止。

- 真实引擎 shell 预检与 evidence CLI 共用 `preflight_problems`，CLI 及 verdict 均检查不可变 image ID 和本轮预期 os/arch；伪造或缺失镜像元数据不能得到 all_passed。

- `verify_image_packages.py` 在目标镜像读取完整 PEP 508 环境（含 platform_machine），不从 Mac 宿主补缺省键；不可解析 marker 与不完整目标环境直接失败。

- 隐私扫描覆盖当前全部 tracked 树（含 archive）与未跟踪且未忽略的新文件；用户名后紧跟结尾或引号仍检出。不保留隐私豁免清单或整文件指纹放行，口径见 `security.md`。

- t060 review 收口：bootstrap 在环境准备前撤销旧 manifest；venv 创建或 pip 安装失败生成绑定当前 run_id 的失败 manifest 与非敏感环境日志，不能遗留上一轮 PASS。隐私匹配只识别绝对 home 根，不把公开 URL 中的 routes/home 路径段当作机器目录；file URI 中的真实家路径仍检出。

## t068 本地指纹基线与引擎升级回归门禁

- 引擎制品完整性是测试前置：`cbrowser.engine_artifacts` 的批准清单在
    unit（`test_t068_engine_artifact_pinning.py`）与真实 Docker E2E
    （`tests/e2e/test_t068_fingerprint_gate_e2e.py::test_ac003_*`）两处复验；
    `cache_init` helper 与 `BrowserRunner` 的拒绝路径（损坏文件、ELF 不符、
    marker、绕过环境变量、未批准 build）均有负向用例，不以只读缓存冒充已验。
- 指纹探针 `cbrowser.fingerprint_verification` 走真实 `BrowserRunner` +
    Xvfb + 同机受控 HTTPS（TLS `MSG_PEEK` 抓 `ClientHello`），采集
    main/iframe/Worker/ServiceWorker 四上下文 18 项 API、请求头与 JA3/JA4。
    unit 用合成 ClientHello 验证 GREASE 过滤、扩展洗牌下 `ja4`/`ja3_sorted`
    稳定而 raw `ja3` 变化，并用真实 HTTPS server 回归 `get_request` 解析。
- 门禁默认阻断：`compare_reports` 对未批准漂移、缺测、上下文支持翻转、
    未获批非确定方差、`inconclusive` 一律 `blocked`；同制品重复须显式
    `tls_extension_shuffle_via_ja4` 规则才 `approved`。E2E 覆盖
    strict / approved / HTTP-only（TLS 不可判定）/ seed 漂移四场景。
- 报告干净性：探针证据不得把临时路径/时间戳等运行元数据混进信号样本；
    已由 `fontconfig_file` → `fontconfig_present` 的根因修正回归守护。
- 本机只有一套已获准 `linux-arm64` 制品，故不跑真实跨版本升级放行；
    完整测量数据与未能验证项见
    `docs/tasks/t068_profile_fingerprint_verification/measurement_report.md`。

## 严格契约与归属拒绝验证（t069）

- 错误形状契约以生产函数负矩阵验证：`cbrowser/shared/error_response.py`
    的解析器对旧 `detail` 形状、裸文本、缺字段、类型错误逐项判协议
    错误，三处消费方（coordinator 透传、Gateway 可见性、agent 控制
    调用）各有合规保留与非规范拒绝的对称用例；observed-state 上报以
    请求计数断言 422 只发一次且不去字段重发。
- 归属与输入拒绝以 fake Docker 的「先拒绝后零变更」验证：缺失/空/
    不匹配 instance-id 的候选在 scan、prune、孤儿清理、网络认领四条
    路径均零删除零认领；Supervisor 启动缺部署身份在任何 Docker 动作
    前失败；存量非法 `launch_args` 在 repository 加载边界指名拒绝（t103 起由写入 422 退役与 `0016` 盘点零写入阻断门禁承接）。
    真实 Docker 拓扑验收（合法资源恢复清理、无标签资源保持未动）
    属 [deploy] 层，不以 mock 证据替代，顺延登记见 p095。

## SDK 代理集成、隐私防护与有代理 DROP 封闭验证（p102 / s022）

- 正式 spike `s022`（`docs/spikes/s022_proxy_sdk_privacy_egress/report.md`）在 macOS OrbStack Linux aarch64 隔离网络命名空间内以真实 `cloakbrowser==0.6.4` + `chromium-146.0.7680.177.3/chrome` 验证：`launch_persistent_context_async(proxy=...)` 统一支持带认证 `http://`、`https://`（TLS-to-proxy）、`socks5://`、`http://[fd00::]:port`（IPv6）及 `geoip=True` 同路路由，并沉淀为 `d046` / `d047` 与 ADR 038。
- 回归覆盖：
    - **unit**（`tests/unit/test_egress_plan_and_runner_sdk.py`、`test_t035_proxy_runtime.py`、`test_network_policy.py`、`test_t052_supervisor_probe.py`）：统一规划 `ProfileEgressPlan` 在运行/Supervisor/探针三端一致性、`--disable-quic` 与 `--force-webrtc-ip-handling-policy=disable_non_proxied_udp` 参数注入、`proxy=` URL 规范化编码、失败封闭凭据校验、`proxy_enforced=True` 双栈 `OUTPUT -j DROP` 规则渲染与 `SupervisorCore` 策略漂移 `fail_close_container` 触发。
    - **真实 Docker E2E**：`tests/e2e/test_browser_runtime_e2e.py::test_p102_authenticated_proxy_sdk_hardening_e2e`（真 HTTP Basic + 特殊字符密码及真 RFC 1929 SOCKS5 代理 + `BrowserRunner` CLI 旗标验证）、`tests/e2e/test_supervisor_namespace_policy_e2e.py::test_kernel_proxy_enforced_blocks_public_egress_and_non_proxy_udp`（真内核双栈 `proxy_enforced=True` 阻断 `1.1.1.1:80`、IPv6 越权与 STUN/DNS UDP 旁路；t094 起策略由 Browser 侧 `derive_supervisor_egress_plan` 派生，无探测 helper 容器或专用 bridge）。
- 平台豁免声明：本轮真实引擎与内核实证仅覆盖 `linux-arm64`（`chromium-146.0.7680.177.3`）；`linux-x64`（`chromium-146.0.7680.177.5`）沿用既定环境豁免正式记为 `NOT_RUN / USER_WAIVED`。

## 出口测速与防泄露的两条独立验证链（t094）

t094 移除探测容器沙箱后，测速正确性与防泄露证据由两条互不替代的链分别承担；探针不再自称隔离自检或防泄露保证。

- **探针链（测速与出口信息展示）**：单元层以 `tests/unit/test_t052_egress_probe_helper.py` 等覆盖 http/https/socks5 三协议的显式 `proxy=` + `trust_env=False`、固定白名单回显与私有/保留/回环目标拒绝、失败无直连回退、并发结果不串扰、冻结延迟口径（只计一次成功 HTTP 往返）与本地 GeoIP 缺库 / 缺城市状态，并断言不再调用 Supervisor 探测路由与 helper 建毁路径。真实 Docker 探针链（[deploy]，AC-008）以受控代理 / 回显 / GeoIP 夹具断言预期出口，并核对零 helper / 专用 bridge / 策略资源事件（容器、网络与 Docker 事件）和冻结后延迟；内核策略用例（如 namespace policy E2E）改由 Browser 侧 `derive_supervisor_egress_plan` 派生策略，仍触达生产路径。探针链只证明测速与出口信息准确，不证明防泄露。
- **Browser 链（防泄露）**：配置代理的 Browser Profile 继续受 ADR 038 双栈 `OUTPUT DROP` 约束，由 `tests/e2e/test_browser_runtime_e2e.py`、`test_supervisor_namespace_policy_e2e.py`、`test_supervisor_ipv6_policy_e2e.py` 与 `test_supervisor_policy_failure_e2e.py` 验证 IPv4/IPv6、Docker DNS 与外部 DNS、私有 / 保留地址阻断、策略安装失败封闭与公网出口对照；`tests/e2e/test_proxy_library_e2e.py` 以 UI 建代理 → Profile 引用 → 启动 → 浏览器出站，通过监听代理日志的 `PROXY_GET` 行证明 Chrome 出口经代理，并断言直连公网 / STUN / 外部 DNS 旁路流量为零。

两条链的入口、夹具与证据各自独立：探针链通过不替代 Browser 链，Browser 链通过也不证明探针测速口径；缺少真实 Docker / Chrome 前置时按必跑模式失败封闭并列出缺项，不以 mock、skip 或历史结果冒充已验（[deploy] 项顺延本地补验）。`doctor_cmd` / `test_cmd` / `blackbox_verify` / `verification_policy` / `verification_notes` 机械锚点章节名与命令形式不变。

## Linux 原生卷挂载隔离与迁移故障矩阵（t080）

- 挂载构造以单元矩阵验证（`tests/unit/test_t080_storage_layout.py`）：MountPlanner 对 data/runtime/fonts 三类根的解析、卷根与受管根外来源的构造期拒绝、Browser 精确 subpath 集合、Stream 零 Profile/Artifact/字体、cache-init 可写集合；SDK 序列化证据见 spike s025 / finding d050。真实 Engine 上的隔离正负对照（subpath 缺失行为、只读生效、跨 Profile 不可见、UDS 穿卷、Supervisor 重启后存活实例通信）属 [deploy] 层，不以单元证据替代，顺延登记见 p127。
- 迁移故障矩阵以纯逻辑单元验证（`tests/unit/test_t080_storage_migration.py`）：dry-run 清单分类（含 runtime/gates 重映射与 Singleton 跳过）、符号链接失败封闭、实际写者拒绝、检测不可用时须显式确认停栈、恢复点摘要被篡改时切换前失败、复制故障注入后按 journal 续跑、目标同路径异内容拒绝覆盖、同内容文件 adopt 不删除、回退只删本轮 placed 文件。
- 恢复点验收沿 t066 契约：迁移的 backup_verified 阶段复用恢复点 manifest 的逐文件摘要全量复核，先证实可恢复才允许切换。

## 字体资产目录零读取与审计故障矩阵（t081）

`tests/unit/test_t081_font_catalog.py` 以生产 helper 计数（`check_font_set` 与 `_sha256_file` 包装）锁定读路径契约：100 次 runtime 解析 + 100 次列表查询的字体正文打开/哈希恒为零，结果仍正确呈现绑定、覆盖与验证状态；集合使用明显大于小型假字体的合成集（20 文件 × 64 KB 级），不用字符串扫描冒充 I/O 证明。故障矩阵覆盖：发布后未接管不可绑定、接管恢复中断发布（staging 残留永不接管）与重复接管幂等、显式审计发现删改/额外文件/manifest 异常并撤销可用、受控修复以新修订恢复、迟到审计回执被 `state_seq` 围栏丢弃、审计并发上限（2）与同集去重、审计阻塞期间普通读取仍推进、Supervisor 每实例验证一次、运行状态按实例绑定配置版本报告、宿主导入源变更不泄漏进目录。旧语义测试 `test_a5_font_scan_offload.py`（每请求审计）与 `test_t053_coordinator_font_runtime.py`（实时读取/禁止缓存）已整体删除，理由见 ADR 030；离线与有界两条属性在审计引擎上重新证明。真实容器链路（现场规模集导入、共用绑定实例 10 分钟持续读取零字体正文、审计负例/修复正例留证）属 [deploy] 验证，云端不可执行，登记 pending 本地补验。

## 常驻 Policy Agent 协议、生命周期与隔离收敛（t082）

- 协议与状态机以单元验证（`tests/unit/test_t082_policy_agent.py`）：身份全等校验与伪造拒绝、install/inspect 幂等、旧修订重放与同修订异 spec 的围栏拒绝、刷新 replace、fail-close 确认语义、resolve 输入校验（URL/凭据/注入拒绝）、畸形与超大请求拒绝、真实 UDS 客户端往返与不可达类型化错误；协议 schema 由 `scripts/export_policy_agent_protocol.py --check` 纳入门禁漂移检查。
- 适配器生命周期以 fake Docker + 进程内 Agent 验证（`tests/unit/test_t082_adapter_policy_agents.py`）：启动恰建一个加固形状正确的 Agent、反复 verify 零建容器零 exec、冻结派生只解析一次、上游变化刷新（replace + 修订 +1）、刷新失败保留旧冻结 spec、第二适配器接管采纳、孤儿仅在目标消失时删除、Profile 拆除同步删 Agent、fail-close 未确认报错。
- 核心收敛以脚本化适配器验证（`tests/unit/test_t082_supervisor_policy_convergence.py`）：漂移 + 失败封闭成功不暂停、未确认则暂停精确目标、本机制暂停在复验（含重装）通过后恢复、复验不过保持暂停、Agent 不可用先定点修复后超 30 秒预算隔离、他实例暂停记录永不恢复、Agent 事件只定点修复对应 Profile。t097 起 Stream 无策略收敛面：Stream 策略状态不触发替换/隔离/失败由 `test_t097_browser_only_policy_agent.py` 与收敛套件的对应新用例钉住（Agent 命名与分组、Stream 目标拒绝建 Agent、启动收敛删除 Stream Agent 并替换旧形状 Browser Agent、非 internal 媒体网络不合规）；真机隔离矩阵与升级/回退属部署验收（p159–p161），云端单测不冒充。
- 真实内核正负例改由 Policy Agent 驱动（`tests/e2e/test_supervisor_namespace_policy_e2e.py`、`test_supervisor_ipv6_policy_e2e.py`：经生产 `PolicyAgentClient` 在真实 netns 内 install/inspect、修订围栏拒绝、Agent 移除后规则持续生效），失败封闭与清理沿 `test_supervisor_policy_failure_e2e.py`（无效 policy 镜像使 Agent 永不健康）。真实容器链路属 [deploy] 层：两项 spike（仅 NET_ADMIN 完整能力、pause 冻结语义）与 AC-010 稳态验收不以单元证据替代，顺延登记见 p132 / p133。

## 最小状态协议、缓存围栏与稳态计数（t083）

- 状态缓存以注入 clock + 脚本化 fetcher 单元验证（`tests/unit/test_t083_state_cache.py`）：多批快照按游标拼装且请求数按批次增长、跨批次 epoch 变化整轮作废、稳态 maintain 在 30 秒兜底间隔内零 fetch、并发 maintain 单飞、失败有界退避且永不权威、通知按 state_revision 围栏（迟到/重放丢弃、新者应用、移除删条目）、异 epoch 通知使完整性失效、权威窗口（40 秒）随成功接触续期、本地写失效强制下一次读取先重同步。
- API 侧以真实迁移库 + TestClient 验证（`tests/unit/test_t083_state_protocol_api.py`）：state_revision 在 desired/bind/observed 三条写路径上逐次自增；快照端点服务鉴权（无 token 401）、键集分批（limit=2 三个 Profile 两批读完）、DTO 键集恰为最小集；旧内部 `GET /profiles` 与 `GET /profiles/{id}/runtime` 返回 404；publish 汇聚点推送 StateChangeNotice（最小状态恰一份、删除走 removed 名单）；runtime GET 的 coordinator 刷新方法被装配为抛错 spy 时仍正常返回（读纯度）。
- 稳态探针计数口径以纯聚合函数验证（`tests/unit/test_t083_steady_state_probe.py`）：exec_create 计一次、exec_start/exec_die 只入阶段计数、测量标记 exec 排除出栈计数、policy helper/Agent 的 create+destroy 计 churn、异前缀栈事件忽略；同一文件锁定 Compose 无 healthcheck/service_healthy、deploy.sh 以 service_readiness_probe 做真实 readiness 等待且不再出现 `--wait`。
- 真实栈验收属 [deploy]：4 Profile/10 分钟零 churn/零稳态 exec/零字体正文读取（p134）与故障矩阵（API/Supervisor/Gateway 重启、通知丢失、策略漂移、单 Profile 慢响应 + CPU/rchar/宿主日志样本，p135）在 Mac 隔离栈本地补验，云端单元/集成证据不替代。

## 真实 Docker E2E 命名卷与受管字体夹具契约（t088）

- 全部 Docker E2E 拓扑夹具（`GatewayTopologyHarness`、`RealSupervisorContainer`、`RealApiProcess`、`conftest.py::real_api_server`）与独立容器驱动测试统一通过 `tests/fixtures/e2e_volumes.py` 构造 `<prefix>-{db,data,runtime,fonts}` 命名卷与最小平台字体集（优先复用 `CBROWSER_E2E_FONTS_DIR`，缺失时从不可变 Browser 镜像提取基础字体），保持 `MountPlanner` 与 `FontSetUnavailableError` fail-closed 逻辑不被绕过。
- macOS VirtioFS 无法从宿主机 `connect()` 容器创建的 Unix domain socket，涉及策略与 spool/x11 验证的 E2E 改为通过 named volume subpath + Linux 辅助容器入口（`ContainerPolicyAgentClient`、`SpoolDirectoryWatcher`、`run_volume_json`）执行，且结束及门禁清理阶段按 `com.cbrowser.prefix` / `com.cbrowser.gate-run` 精确清理容器、网络与命名卷。
- `tests/unit/test_a36_socket_path_sync.py` 与 `tests/unit/test_baseline_fixture_regressions.py` 已将失效的 bind-mount 前提用例整体替换为对 `e2e_volumes` 命名卷布局、前缀隔离回收及清理器卷归属规则的单元测试。

## 无效高级选项清理、`launch_args` 退役与前向迁移/发布门禁（t103）

- **契约与 UI 门禁**：`tests/unit/test_t103_retire_options_and_runner.py` 与 `tests/integration/test_t103_profile_cleanup_api.py` 验证六个无效字段与通用 `launch_args` 从 ORM/领域模型/DTO/API/Runner/OpenAPI/前端生成类型彻底移除，POST/PATCH/PUT 提交任一已删除键均返回 422 且零写入，并验证显式 `mute_audio`（默认 `False`）在 Runner 上下文的 `--mute-audio` / `--restore-last-session` 透传；前端 `ProfileForm.test.tsx` 验证表单默认值、`mute_audio` 切换及 `restore_session` 中英文边界说明。
- **盘点、零写入阻断与 DDL/DML 原子性**：`tests/unit/test_t103_launch_args_migration.py` 构造含平铺与 `{config, proxy_credential_revision}` 包装快照、全部冗余项、`--disable-translate`、`AutomationControlled`、`--mute-audio`、语言夹具矩阵与阻断项的合成库，验证未决项与坏快照 fail-before-write 零写入、DDL/DML 中途故障注入后 schema/行/快照/`alembic_version` 整体回滚、`upgrade head` 幂等与独立重算零漂移；`test_t103_profile_cleanup_api.py` 验证绑定 `N` ≠ 当前 `N+1` 的在跑接管、Supervisor 按目标版本写 `snapshot.json`、历史版本读取与两态克隆。
- **真实引擎与隔离发布演练（`[deploy]`）**：以重建 Docker 镜像在隔离环境中直接实测固定 `146.0.7680.177.3` Web 主语言与有序回退（`Accept-Language` / `navigator.languages` 与内置英文边界）、同一 440Hz 确定音源在 PulseAudio `cbrowser_sink.monitor` 上的静音全零 vs 有声正负对照、`restore_session` 开/关 × 原生 `Preferences.session.restore_on_startup`（1/5）四格对照，以及通过真实 `scripts/deploy.sh` 执行旧 release → 新 release 升级、在跑实例接管（旧镜像保持运行，重启切新镜像与新 `snapshot.json`）、停写恢复前导备份再跨 revision 回退匹配旧 release 并通过 readiness 验收。

## 空闲实例资源生命周期与按需收敛验收矩阵（t113）

- **单元与集成回归**：`test_runtime_agent.py`（活 socket 稳态 `/health` 零 fork 与 60s `_deep_check_loop`）、`test_supervisor_preview_policy.py` & `test_preview_display.py` & `test_runtime_agent_preview.py`（`_verify_jpeg_bitstream` + Pillow 完整性双向对照、纯灰/灰底栏与小截断拒绝、按 Profile 预览兴趣与 `capture_preview=False` 优先、水位恢复与带上限退避 ACK）、`test_t113_consumer_interest.py` & `test_t113_idle_sleep_behavior.py` & `test_supervisor_resource_policy.py` & `test_supervisor_resource_aggregation.py`（消费者兴趣聚合、`sample_resources` 计时/未知信号保护/宽限重设/手动优先、`cdp_proxy` 节流与窗口边界恢复、`--renderer-process-limit`）、`test_t113_merged_runtime.py` & `test_t113_native_cdp.py`（无 Node 原生启动、进程组隔离、5s 退出、Agent 崩溃重启及浏览器退出后 UDS 存续、独立 `network_policy` 镜像与三角色硬限）、`test_t096_geoip_explicit_injection.py` & `test_t081_font_catalog.py` & `test_t113_steady_state_measurement.py`（GeoIP mmap 单例、1 MiB 分块流式采纳、分配器 `MALLOC_ARENA_MAX=2` 与 `measure()` 三次采样中位数阈值判定）；集成层 `test_t113_lifecycle_integration.py`（真实 FastAPI 重启水位恢复去重、`desired_state_source` 代次围栏与手动优先、预览兴趣与自动化 CDP 隧道联动）。
- **全量门禁与黑盒 E2E**：经 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 执行完整 11 项门禁与 `test_t113_lifecycle_e2e.py` 等 111 项 E2E（含按需 Stream 首连拉起/并发去重/重连复用、`idle_sleep` 与自动化唤醒、`network_policy` 极简镜像/三角色硬限/`/dev/shm` 实占/单进程运行与异常终态重放）。
- **隔离生产 Compose 实测（`[deploy]`）**：经 `scripts/deploy.sh deploy --images local` 部署完全隔离的 `t113bench` 六容器+沙箱实栈 + `scripts/measure_steady_state.py` 3×20s 中位数测量与官方 headless Mac Google Chrome 3 次唤醒首帧采样，完整实测值记录于 `docs/tasks/t113_idle_instance_resource_lifecycle_root_refactor/progress.md`。

## 确定性并发与 E2E 证据（t118）

- t095 并发断言使用受控阻塞/释放事件，不依赖墙钟；真实栈整套 E2E 以 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 记录前置、测试名和 manifest；已知宿主基线排除项必须登记 pending 并保留主仓对照证据。

## 空闲自动休眠全局控制与单环境豁免验证（t119）

- **后端单元与集成回归**：`tests/unit/test_t119_idle_sleep_behavior_and_contracts.py` 覆盖 `INSTANT_FIELDS`（含 `disable_idle_sleep`）、`CBROWSER_IDLE_SLEEP*` 从 `runtime_tuning.py`/部署模板退役、`0023_idle_sleep_controls.py` 前向迁移保序与默认值、`SupervisorStateCache` 跨 epoch / revision 策略围栏、`SupervisorCore` 全局开关与单环境豁免、重新启用时重置 `_idle_since` 及推流回收 / 后台降频正交；`tests/integration/test_t119_idle_sleep_settings_api.py` 验证 `GET/PATCH /api/v1/settings` 鉴权/CSRF、422 `ErrorResponse` 边界、重启持久化、`disable_idle_sleep` 不生成新配置版本或 `config_pending` 且递增 `state_revision` 并实时推送 `StateChangeNotice`。
- **前端组件与契约门禁**：`src/frontend/src/features/settings/IdleSleepSettings.test.tsx` 覆盖共享设置区渲染、非法分钟数拦截、开关禁用联动与写接口缓存同步；`ProfileForm.test.tsx` / `ProfileForm.t058.test.tsx` / `profile_field_diff.test.ts` 验证高级区「不要自动休眠」开关默认值、差异提交与即时字段分类生成；全量运行 `design:lint`、`design:check`、`npm test`、`npm run build` 与协议/OpenAPI `--check`。
- **真实容器 E2E 回归（`CBROWSER_RUN_E2E=1`）**：`tests/e2e/test_t113_lifecycle_e2e.py` 与 `tests/e2e/test_t117_media_topology_recovery_e2e.py` 移除已退役的 `CBROWSER_IDLE_SLEEP*` 环境变量覆盖，改经 `PATCH /api/v1/settings`（最小合法值 `idle_sleep_minutes=1`）并设置适配 60 秒生产阈值的轮询超时，同时通过 `test_t119_idle_sleep_settings_and_profile_exemption_e2e` 在真实 Caddy/API/Supervisor/Browser/Stream 拓扑与 headless Chrome 中实测设置持久化、动态开启 `disable_idle_sleep=true` 免休眠且仍独立回收空闲推流容器。

## 单核持久化管理员会话验证矩阵（t120）

- **单元层**（`tests/unit/test_t120_persistent_admin_sessions.py`）：注入可控时钟覆盖默认 30 天（`2592000` 秒）与参数/环境变量覆盖、非法 TTL 启动期失败封闭、`0o600` 原子写权限自愈、磁盘零明文会话标识、`ttl - 1s` 有效与 `>= ttl` 到期自动落盘清理、登出永久移除及多会话互不干扰、空目录/旧目录无损启动。
- **ASGI 两段停启集成层**（`tests/integration/test_t120_asgi_persistent_sessions.py`）：基于真实 `create_asgi_app` 跨实例停机与重启，验证 HTTPS/HTTP `Set-Cookie` 属性（`Max-Age`、`HttpOnly`、`Secure`、`SameSite=Strict`、`Path=/`）、跨重启直通 HTTP 读/写（含 CSRF 与 Origin 拦截）、SSE `/api/v1/events`、Extensions/Artifacts/Preview 与 `/stream/` WebSocket、登出跨重启持续 401、SSE 零凭据泄漏、业务恢复点创建与回滚正交隔离，并以 AST 扫描守护源码零裸 `_sessions` 访问。
- **真实容器重建 E2E 层**（`tests/e2e/test_clean_slate_container_e2e.py::CleanSlateContainerE2ETest::test_single_core_container_rebuild_preserves_admin_session_and_logout_revokes`，`CBROWSER_RUN_E2E=1`）：验证真实 `cbrowser-core` 容器销毁重建挂载同一数据卷后原 Cookie 持续免密读写，以及登出并再次重建后原 Cookie 持续返回 401。
