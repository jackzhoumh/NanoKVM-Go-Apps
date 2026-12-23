---
name: nanokvm-dashboard-gateway-test
description: 核查 NanoKVM AI Dashboard 的授权、协议转换、计量、路由恢复与 Go+ 专项准入，使用合成上游。
---

# 验证网关协议和计量

仅限 NanoKVM-Go-Apps。先从 Git 根核对 `docs/AGENTS.md` 与 `_sdk/appbase.py`，
读 `docs/ai-dashboard/AGENTS.md` 和 `docs/ai-dashboard/ai-dashboard.md`。路径相对工程根。

## 网关核对

1. 读 `docs/ai-dashboard/gateway-evaluation.md` 和选型评估。原版 RelayKit v0.3.9
   与自研 Go 宿主分别验原始事件、累计和下游计量。保留反例，禁改上游、测试补值或降标。
   准入失败给出原版与自研对比，交用户重选。
2. 以 `_tools/ai_gateway/driver.py` 的隔离对照为入口。四协议 12 个有向转换分普通、
   流式、工具调用及结果、内嵌图片。核对 Gemini 调 Messages 的起始输入与末增量输出。
   缺证据不声明等价。禁止静默丢字段、使用真实凭据或擅自外发。
3. 用 `ai-dashboard/tests/test_recovery.py` 与 `ai-dashboard/tests/test_subscription_flow.py`
   验证手动失败不回退、已输出或结果未知不重放、仅新请求切换。检查同范围直接和间接关联、
   整组恢复、过期与失败读数、费用预占、触屏写入断连和撤权。无明确批准不得跨模型或费用。
4. 分开报告库级、整网关、功能预检和 Go+ 实测。获准时按 `_tools/ai_dashboard_product.py`
   验原厂 H.264 持续推进、独立客户端、上游真实并发及首段时序。独立执行协议、各档负载和连续 3600 秒长测。
   分项核对 ZIP 和运行清单，禁止拼接。打包不依赖报告，临装不能证明发布就绪。未授权不运行真实设备或计费请求。

## 输出

按协议、计量来源、计费组、授权与验收窗口逐项给出结论和阻塞原因。订阅、价格及恢复另验。
禁止把官方入口、合成授权或局部成功写成四家真实支持。
