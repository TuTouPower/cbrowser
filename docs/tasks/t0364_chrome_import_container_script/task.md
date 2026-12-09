# Task spec

## 背景

- 来源：用户要求「将 Google Chrome 数据导出到容器里面，做出来、抽出来做成一个脚本，然后让 cbrowser skill 能够调用」。
- 内容：仓内已有宿主只读导出器（`src/backend/cbrowser/chrome_exporter.py`，t0352/t0353：快照、Keychain v10 解密、ImportBundle、回环 56662 投递、指定已有环境/新建环境），但它是库模块 + `cbrowser-agent chrome-import` 子命令的低层入口，skill 调用需手工拼令牌文件、目标 `prf_` id 与多项确认参数。抽出独立编排脚本 `scripts/import_chrome_to_container.py`：复用 exporter 全部安全链路（不重写解密/快照），补齐①按环境名称或 id 解析指定容器环境并预检 stopped；②组合校验前置（cookies 需 `--confirm-keychain`、passwords 需双确认、新建需 `--direct-egress-confirmed` 或代理 id），不触碰钥匙串先行失败；③默认仓库口令文件与回环控制面（56661）登录解析，会话直连关闭环境代理继承；④提交后可选等待导入作业终态并输出每类型计数。同步 `assets/skills/cbrowser-agent/SKILL.md` §2.4 与 `docs/specs/agent_executor.md`，使 skill 可直接按章节命令调用。脚本只新增编排层，不改 exporter/引擎契约、不改生产控制面行为；真机导出仍受既有确认门（Keychain 弹窗、Chrome 锁库）约束。
