---
name: nanokvm-clash-network-test
description: 核验 NanoKVM Clash 的多源订阅、选线、网关、流量路径、故障保护与退出恢复。普通网页样式调整跳过。
---

# 验证 Clash 网络与恢复

仅限 NanoKVM-Go-Apps。先从 Git 根核对 `docs/AGENTS.md` 与 `_sdk/appbase.py`，
读 `docs/clash-go/AGENTS.md` 和 `docs/clash-go/clash-go.md`。路径相对工程根。

## 复核范围和路径

1. 按设计 F01～F16、N01～N10 区分安装授权、管理、共享、代理与外发。用合成来源覆盖
   HTTPS、文件、粘贴、同名组与兜底。校验 YAML 限额、拒绝重复键和源代码，按来源改写引用。
   核查用量最新整份成功读数、失败保值、轮询与下载互不改修订。只查版本不自动安装程序。
2. 代理模式与独立共享分别记录。依次核对期望值、修订、内核回读、网卡、监听、组成员和
   实际客户出口。手动选择保存失败须切回再读，主动测速不得切换生产组。管理可达或单次延迟
   不能证明客户端出口。分别记录本机、USB、局域网与 IPv4、IPv6、DNS 结果。
3. 真实接管或换网须有对应授权、独立管理链及可恢复基线。只撤销登记的自有项。
   测未确认换网回切、内核失败阻断、强杀与清理中断。同次开机手动重开限最近实际授权范围，
   重启另验自启和原址。归属、管理链或回程不明即停，不碰原厂设置。

## 证据

从 `clash-go/tests/test_policy.py`、`clash-go/tests/test_usage.py` 和
`clash-go/tests/test_sessions.py` 起步。对照 T01～T24 列本机、隔离回环与实机缺口。
短测、接管和长测分别记录，不输出真实订阅地址、网络身份与凭据。
