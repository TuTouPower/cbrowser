---
slug: engine_upgrade_fingerprint_gate
status: active
tasks: [baseline, t0086, t0346, t0370]
---
# 需求规范：引擎制品固定与本地指纹升级门禁 (engine_upgrade_fingerprint_gate)

本规约定义 `cloakbrowser==0.6.4` 引擎制品完整性固定清单（`src/backend/cbrowser/engine_artifacts.py`，依赖根 `uv.lock` 锁定的 `cryptography` 执行 Ed25519 验签）。原独立 `cbrowser/fingerprint_verification/` 离线探针工具已随 `t0370` 清退零可达旧资产时移除；引擎制品校验与沙箱确定性硬件指纹边界保留有效。实测基准数据见 `docs/tasks/t0068_profile_fingerprint_verification/measurement_report.md`。

## 1. 引擎制品固定与完整性校验

- **批准制品唯一权威**：`src/backend/cbrowser/engine_artifacts.py` 按 `(platform_tag, engine_build)` 维护已批准引擎制品表。当前 `linux-arm64` 固定为 `146.0.7680.177.3`，登记 `chrome` 主程序与 14 个运行时依赖文件的逐文件 SHA-256、ELF 架构、`--version` 期望输出及压缩包 SHA-256；`linux-x64` 仅登记压缩包哈希并显式标注 `TRUST_SOURCE_X64_ARCHIVE_ONLY`，不冒充本机已解压实测。
- **信任边界分层声明**：下载压缩包层由 `cloakbrowser==0.6.4` 内置 Ed25519 公钥校验 `SHA256SUMS.sig`；解压目录无上游数字签名，由本仓 `verify_extracted_engine_cache` 逐文件复验 SHA-256、ELF 机器码与版本号。
- **防绕过失败封闭**：强制 `CLOAKBROWSER_AUTO_UPDATE=false`，检测到文件缺失/哈希不符、未批准 `engine_build`、`latest_version*` 自动更新标记，或传入 `CLOAKBROWSER_DOWNLOAD_URL` / `CLOAKBROWSER_SKIP_CHECKSUM` / `CLOAKBROWSER_LICENSE_KEY` 绕过变量时立即失败封闭。

## 2. 本地指纹采集与升级默认阻断规则

- **确定性渲染与音频信号基线**：沙箱关闭引擎对 Canvas、WebGL 与 Audio 的随机噪声注入，仅保留 `fingerprint_seed` 与 `fingerprint_platform` 驱动的稳定硬件特征，确保同一配置版本跨次采样可做确定性回归比对。
- **四上下文与 TLS 握手采集（`cbrowser-fp-probe/v1`）**：探针在受控本地 HTTPS 测试服务（通过 `MSG_PEEK` 捕获真实 `ClientHello` 计算 JA3 / JA4）上采集主文档、`iframe`、`Worker` 与 `ServiceWorker` 四类上下文共 18 项 JS API 与 HTTP 请求头；每项显式标注 `ok` / `unsupported_context` / `missing` / `error`，严禁将缺测或报错静默归为无漂移。
- **升级默认阻断（`compare_reports`）**：
    - 出现任何未批准字段漂移、缺测、上下文支持度翻转、未获批非确定方差或 `inconclusive` 结论时，默认判定 `upgrade_decision=blocked`。
    - BoringSSL 每次握手默认随机打乱 TLS 扩展顺序使原始 `ja3` 变化，仅在显式启用 `tls_extension_shuffle_via_ja4` 归一化规则且 `ja4`、`ja3_sorted` 集合与确定性 JS/HTTP 指标全部一致时才判定 `approved`。
    - 探针输出报告禁止把临时目录路径或运行时间戳混入指纹样本字段。

## 3. 验收判据摘要

- [x] AC-001：同一环境与配置版本可生成定位到 `layer / context / field` 的差异报告，严格区分缺测与不支持上下文。
- [x] AC-002：未批准漂移、缺测或不可判定结论默认阻断升级，非确定性 TLS 指标按分布与归一化规则核验。
- [x] AC-003：引擎解压缓存经逐文件 SHA-256 与 ELF 身份校验，任何篡改或自动更新绕过均失败封闭。
- [x] AC-004：TLS / UA / Client Hints 一致性结论绑定实采证据与版本号，缺少本地采集条件时明确标为 `inconclusive`。
