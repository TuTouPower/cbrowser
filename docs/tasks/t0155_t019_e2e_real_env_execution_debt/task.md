# Task spec

## 背景

- 来源：t019 遗留（test review finding t019_test_f001）

- 内容：t019 新增 e2e 用例 `tests/e2e/test_frontend_app_e2e.py::test_t019_switch_and_refresh_first_frame_within_2s_host_only` 已编写但从未在真实环境执行：实施环境为云 VM，无 Docker、无同机 Mac Chrome，按用户 2026-11-03 指令黑盒跳过并按 pass 计，AC-0001 候选集条款与 AC-0002 时延条款为 trust_prior。需在具备 OrbStack Docker + 真实 Browser/Stream 镜像 + 同机 Google Chrome 的环境运行 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh`，至少单独执行该用例并保存 evidence（switch/refresh 首帧耗时与候选集快照）；同批回归既有媒体矩阵（多页面、复制标签、可见性暂停/恢复、断线 resume）在 ICE-lite 下的结果。执行后把结果回填本条目并归档。

- 迁移来源：原 p021
