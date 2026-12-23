---
name: nanokvm-monitor-sampling-test
description: 验证 NanoKVM Monitor 的来源隔离、重连、差分、压缩记录、上报页、导出与回放。
---

# 复核多设备采样和回放

仅限 NanoKVM-Go-Apps。先从 Git 根核对 `docs/AGENTS.md` 与 `_sdk/appbase.py`，
读 `docs/monitor-go/AGENTS.md` 和 `docs/monitor-go/monitor-go.md`。路径相对工程根。

## 采样与存档

1. 先运行 `monitor-go/tests/test_monitor.py` 的合成用例。区分本机和十设备，
   服务身份检查 OpenSSH。核实固定主机指纹、权限、依赖来源。单端超时和撤销不拖慢其他端。
2. 注入旧帧、无权限、空进程、超时、真实零、计数器重置及 PID 复用。按实际来源和时序
   分别标记。漏采、来源切换与重连重建差分基线，保留断点。iOS 逐帧替换，不能填假零。
3. 比较同一输入的按时封帧与容量封帧，跨段模拟中断，复核索引、压缩帧摘要和尾部恢复。
   纯监控不写历史，持续存储重开另记。预约错过不补。验证导出取消、替换文件与并发读取。
4. 按 `monitor-go/tests/test_storage_benchmark.py` 对照 JSONL、CSV、SQLite 的字段、
   单位、时间窗、文件长度、分配块、CPU、RSS 及同步耗时。对照库不得加入设备运行依赖。

## 结果

从解包目录测试管理页和 `/report`，核对配对、上报、重连、撤销及主动停止。
分来源列样本量、断点、恢复、实际格式及未验终端。模拟端和浏览器上报不能证明真实原生端通过。
