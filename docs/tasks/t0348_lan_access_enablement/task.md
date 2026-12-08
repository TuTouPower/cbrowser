# Task spec

## 背景

- 来源：t0187 parked 复活；用户 2026-12-08 要求打开局域网访问并关闭 t0187。
- 内容：单核 `compose.core.yaml` 原先把宿主端口固定映射到 `127.0.0.1`，局域网设备不可达。改为 `${CBROWSER_BIND_ADDR:-0.0.0.0}:${CBROWSER_HTTPS_PORT:-56661}:8080`，默认开放局域网，设 `CBROWSER_BIND_ADDR=127.0.0.1` 可收回本机。允许来源仍由 `CBROWSER_ALLOWED_ORIGIN` 控制，默认保持回环双源；开放局域网的部署须把实际访问源（如 `http://192.168.31.76:56661`）加入白名单，登录/写操作与表面流 WebSocket 都按它校验。同步更新部署手册、`release_deployment` 与 `access_control` 规约。
- 安全边界：默认明文 HTTP 会把管理员口令与 session 暴露在局域网，只适合可信内网；需要加密时按部署手册配置反代 HTTPS 或内置 TLS。非安全上下文下一键复制按既有规则静默隐藏。
