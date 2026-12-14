---
slug: "xdamage_region_capture"
created_at: "2026-12-14T19:10:09+08:00"
status: "completed"
sid: "s0034"
---

# Spike report: XDamage 区域采集可用性与读屏时序验证

## 问题

t0390 观看时静止零读屏、局部变化只读受影响区域，拟用 Xvfb 已声明的 DAMAGE 扩展。需核实：扩展可用性与版本、根窗口 damage 是否覆盖子窗口（含 Openbox 重托管的浏览器窗口）绘制且坐标系如何、XDamageSubtract 清除时序、读屏期间再次变脏是否保留、子矩形 XGetImage 读回正确性。

## 成功判据

- 扩展查询成功且版本可读；根 damage 对象收到子窗口绘制事件且矩形可定位到根坐标；
- Subtract 后静止期零事件；先 Subtract 再「读屏」期间的新绘制在之后仍收到事件；
- 子矩形读回像素与绘制颜色一致。

## 尝试

- `code/damage_probe.py`（第一轮，动画窗干扰+结构体字段错误）与 `code/damage_probe2.py`（修正版）在真实 zygote 容器 Xvfb :99（1920×1080）内执行；容器 `libxdamage` 运行时已随镜像安装，探针用 ctypes 加载 `libXdamage.so.1`，事件结构与常量以容器内 `Xdamage.h`/`damagewire.h` 为准（RawRectangles=0）。完整日志见 `.scratch/e2e_t0390/spike_probe2.log`。

## 证据

- 查询：`has=true, event_base=91, version=[1,1]`（第一轮 `spike_probe.log` 的 `query_extension` 行）。
- 静止：Subtract 后 0.5 秒收集事件为空（动画窗置 static 后复测）。
- 子窗口绘制：client 内填充 (10,10,50,40) 同时收到 child damage 事件 `[10,10,50,40]`（client 坐标）与 root damage 事件 `[11,11,50,40]`（根坐标，`drawable=root`，geometry `[0,0,1920,1080]`）；窗口根位置实测 (1,1)。即根 damage 对象覆盖子窗口绘制且 area 为根坐标矩形。
- 读中再脏：先 Subtract 再模拟读屏期间绘制 (30,30,20,20)，之后仍收到根坐标事件 `[31,31,20,20]`。
- 读回：`XGetImage(root, x, y, 200, 200)` 的 `bytes_per_line=800`，末次蓝色填充处 BGRA `[255,0,0,0]` 与绘制一致（alpha 填充字节为 0，沿用现有转换强制 255）。
- 卸载/重映射：unmap/remap 产生窗口边框与整窗 damage 事件（第一轮 `spike_probe.log` 的 `unmap_remap` 行），弹窗遮挡恢复由同一根 damage 事件覆盖（damage 模式无周期 CRC 扫描，覆盖来自事件本身）。

## 结论

单根窗口 RawRectangles damage 对象足以驱动区域采集：事件矩形为根坐标、覆盖托管子窗口、Subtract-先行时序不丢读中变化、子矩形读屏正确。扩展缺失时必须回退整屏差量路径。结论成立于当前 zygote 镜像（Xvfb + libxdamage1 1.1.6）。

## 是否采纳

- 决定：是
- 理由：五项判据全过；实现复杂度低于逐窗口 damage 跟踪。
- 后续 task：t0390
- 无需后续理由：不适用

## 关联 findings

- d0061
