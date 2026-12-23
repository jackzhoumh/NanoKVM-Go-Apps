# AI Dashboard 第三方库与网关评估

> 本文记录选型时点的历史结果。后续已确认原版 RelayKit 与自研 Go 宿主，
> [产品实现、隔离验证及当前 Go+ 准入条件](ai-dashboard.md#产品选型与准入顺序)另列。
> 本文的原版失败样本、候选顺序、评分和许可结论保持原样。

**后续复核**　[CLIProxyAPI 原版网关评估](gateway-evaluation.md)补充了 07 的 ARMv7 原样构建、
官方 AMD64 对照和 QEMU 隔离结果。文本转换 11/12 个方向通过，未达全部通过的要求。
11 的 ARM32 类型限制适用于[完整 New API](gateway-evaluation.md#原版构建与来源)及依赖主模块的转发层。
其[独立 RelayKit](gateway-evaluation.md#new-api-relaykit-独立组件评估)已通过两个版本的独立构建与上游测试，
但客户端流式用量仍有缺口。优先验证原版 RelayKit 配合宿主计量校核，尚未批准集成。
下文固定保留原静态打分、候选顺序及 09、19 的历史设备结果。

**评审结论**　目前没有足够证据证明单个候选能在 NanoKVM Go 和 Go+ 独立完成四类账号授权、
订阅额度读取、三类协议转发、自动切换和内网完整管理。**本轮没有选定网关或批准自研。**
在[单台设备的隔离测试](#实机验证)中，09、19 的 ARMv7 程序均能启动、列模型和转发合成请求。
四家个人账号能否独立授权、读取真实额度及安全切换，仍需按平台分别验证。

本报告沿用 [Pet](../pet-go/pet-library-evaluation.md) 的逐项档案和双机型分析、
[Dice](../dice-go/dice-library-evaluation.md) 的专项矩阵与源码核对。原有 11 个项目保留，
新增 19 项，共 30 项。另评四家官方 Python SDK 和基础组件，不重复计数。
后续增补 [31 Cline](#31-cline) 作为下游 IDE 客户端对照，总计 31 项，不改变 14 个网关的排序与评分。
共核对 **58 份样本**，其中 56 份有可比的上游校验值，另 2 份只取得本地文件摘要。
**按功能优先**，建议先评审 New API 的渠道和账本，Ferro Labs 作为路由备选。
两者尚无 ARM32 发布物验证。若只看现成 V7 文件，先用 Inference Gateway 对照基础转发。
**实机取舍**　在[固定 HDMI 输入、4 路合成流](#并发与资源取舍)下，09 每秒完成 22.847 次，
19 每秒完成 5.996 次，后者的峰值 PSS 较低。优先用 09 验证并发，19 保留为单路资源对照。
主通道未持续编码，尚不能据此承诺原厂视频推流时的性能。当前无候选通过部署准入。

**如何看分数**　每个网关核对 36 个检查点，14 个网关共 504 项，472 项有静态判断。
其余 [32 项缺失证据](#证据不足的具体范围)集中在身份授权、分组和管理安全。
已判读项包含明确不满足的情况。New API 与 Sub2API 的功能分均为 58.75 / 70，
综合分的差异来自部署、安全和维护条件。本轮实测独立列出，静态分数和权重保持原口径。

| 评审时先看什么 | 直接结论与入口 |
| --- | --- |
| New API 可否拆分复用 | [主仓转发层与独立库](#relay-与-relaykit-的复用边界) · [转换路径](gateway-evaluation.md#四种协议的转换路径) · [计量反例](gateway-evaluation.md#流式计量为何未通过) |
| 实机能运行什么 | [环境与实测](#实机验证) · [空闲基线](#固定-hdmi-的空闲基线) · [并发比较](#并发与资源取舍) · [基础组件实测](#基础组件实测) · [原始数据](performance-device.json) |
| 哪些候选最符合需求 | [候选结论](#候选评估与推荐) · [14 个网关排名](#网关综合排名) · [17 项专项工具](#专项工具排序) · [六条路线](#六条候选路线) |
| 什么仍阻止部署 | [权限与数据](#权限和数据边界复核) · [平台与机型](#平台入口与机型的交叉判断) · [静态结论与验收缺口](#静态结论与验收缺口) |
| 哪些 ARM32 包已验证启动 | [Inference Gateway](#09-inference-gateway) 与 [OpenCode Router](#19-opencode-router) 已通过本机型回环初测。前者仍需核对模型名单和透传，后者仅作受限上游对照 |
| 哪些功能最容易误判 | [四平台授权](#四平台授权与计量证据) · [CC Switch 与 Orca](#cc-switch-与-orca-应当借鉴哪些行为) · [网关能力](#网关能力与限制) |
| 下游 IDE 客户端怎样对接 | [31 Cline](#31-cline) 的档案、缺价默认值、身份头与用量口径 · [同一请求的四种口径](#同一请求的四种口径) · [表 09 Token 与费用](#表-09-token-与费用) |
| 哪些库值得单独看 | [Eino](#24-cloudwego-eino) 的流错误分类、[Pydantic AI](#22-pydantic-ai) 的回退条件、[GenAI Prices](#30-genai-prices) 的估价输入可分别审查 |
| 一份包实际有多大 | [下载和展开](#表-03-发行物体量) · [逐包摘要](#发行包核验记录) · [官方客户端和基础库](#官方客户端库与基础组件) |
| 是否可以直接选型 | [场景比较](#按使用场景比较) · [逐项评审清单](#逐项评审清单) · [详细设计](ai-dashboard.md) · [专属规范](AGENTS.md) |

## 评估方法与边界

面向拥有自己账号和内网终端的设备管理员。设备可以向获准的服务商发起网络请求，
浏览器可供用户操作和确认授权。运行期间不需要另一台机器执行登录代理、读取本地文件、
上报数据、运行数据库或提供网关。网页关闭后开启后台的设备应继续独立工作。

| 判据 | 通过需要的证据 | 不能据此判定通过 |
| --- | --- | --- |
| 服务授权 | 厂商说明允许对应主体执行该操作，目标账号和回调环境可用 | 第三方项目提供登录按钮或发现凭据文件 |
| 设备独立 | 仅设备接入上游，关闭操作终端后仍完成续期、刷新与转发 | 桌面端持有令牌，局域网有辅助进程 |
| 架构和依赖 | 固件用户空间、解释器 ABI、ELF、运行身份及代表请求均通过 | CPU 支持 64 位或仓库出现 Linux 字样 |
| 功能等价 | 同一请求逐项核对流式终态、用量、工具、权限和失败副作用 | 能列模型、网页能打开、仅返回成功状态 |
| 可维护性 | 核实许可、依赖来源、发布物校验、升级兼容、回退与故障记录 | 仅凭关注数或宣传吞吐量 |
| 资源 | 在有 KVM 负载时测完整进程树、安装增量、长期写入与异常恢复 | 把下载量当作内存、把开发机时延当作实机结果 |

### 检索范围和证据等级

按“多账号与额度”“OpenAI、Messages、Gemini 多协议网关”“ARMv7 独立程序”
“模型回退”“离线计量和费用”检索 GitHub、官方文档、PyPI、npm 和 Go 模块索引。
保留有可核查源码、发行物、对照机制或明确反例的候选。范围包括 6 款账号工具、14 款网关、
5 个可嵌入库、5 款计量工具，另补 1 款作为下游客户端对照的 IDE 扩展。桌面产品只按可观察的行为评估。
Quotio 与 CLIProxyAPI、Pydantic AI 与 GenAI Prices 有复用关系，计算部署成本时要去重。

1. **服务商说明**决定可获授权的用途。第三方的功能声明不能代替这一层证据。
2. **源码**固定到被审版本下的提交。每项详评给出两处关键位置与依赖或运行条件。
   抽查函数、分支或清单只能证明该版本有相应处理，未覆盖所有请求组合。
3. **发行物**取对应架构的实际归档或单文件。静态读取清单、摘要、ELF 和文件长度，
   静态核验期间不执行安装脚本、可执行文件或导入候选包。链接到仓库的默认分支只用作维护信息。
4. **运行证据**另取自设备上的隔离测试，只执行核验过的 09、19 和已有组件。未安装、编译或接入真实 AI 账号。
   上游发布日与提交日为公开版本资料。实测仅保留相对时间、非唯一硬件参数和脱敏指标。

## 专项对比导航

| 评审目标 | 专项表 |
| --- | --- |
| 维护和成本 | [表 01 项目与维护](#表-01-项目与维护) · [表 02 架构和依赖](#表-02-架构和依赖) · [表 03 发行物体量](#表-03-发行物体量) · [表 04 CPU 与内存](#表-04-cpu-与内存) |
| 账号和计量 | [表 05 平台覆盖](#表-05-平台覆盖) · [表 06 登录与授权](#表-06-登录与授权) · [表 07 多账号与隔离](#表-07-多账号与隔离) · [表 08 额度和重置](#表-08-额度和重置) |
| 调用与切换 | [表 09 Token 与费用](#表-09-token-与费用) · [表 10 协议入口](#表-10-协议入口) · [表 11 高级请求能力](#表-11-高级请求能力) · [表 12 手动与自动切换](#表-12-手动与自动切换) |
| 管理和部署 | [表 13 网页与管理接口](#表-13-网页与管理接口) · [表 14 隐私和外发](#表-14-隐私和外发) · [表 15 双机型适配](#表-15-双机型适配) · [表 16 优缺点与复用](#表-16-优缺点与复用) |

**判读约定**　原生表示被审对象本身提供该能力，条件表示依赖特定平台、版本、选项或宿主，
适配表示必须增加整合工作，无表示核对的固定版本入口或策略集合明确不提供该项，— 表示对象不承担此职责。
“未列”只表示指定注册表、预设或公开接口没有列出相应专用能力，不排除其他插件和以后版本。
“转接”表示必须通过兼容地址或透传处理，不代表已验证原生语义。
“原生”只说明上游能力，不能据此认定符合设备或授权要求。文字说明优先于简记。
专题表仅列适用对象，编号与总表一致。功能越多不会自动提高推荐等级。

### 静态复核范围

本次逐格核对 23 个项目的 87 个原存疑单元格。表内点击项目名，在详评的“复核表”段落可查固定提交和具体代码。
下表按**原单元格**计数，同一问题出现在网页和部署两张表时分别计数。联动修订的其他列不重复统计。
另外核对了判读说明、依赖范围及 HTTPX 包大小。项目状态、授权要求和实机验收边界不变。

| 原问题 | 单元格数 | 对选型影响最大的证据 |
| --- | ---: | --- |
| 表 04、15 的本地管理界面 | 2 | [Portkey](#15-portkey-gateway) 的开源 HTTP 服务与托管控制台分列 |
| 表 05 的平台覆盖 | 26 | [Quosparr](#03-quosparr) 的 Gemini 标签指向 Antigravity。[Tracker](#06-tracker) 的 Gemini 读取器校验开发者项目 |
| 表 08、09 的额度及计费 | 9 | [Quotio](#04-quotio) 和 [9Router](#13-9router) 的缺失字段可能表现为满额或零费用 |
| 表 10、11 的协议及输入 | 19 | [Helicone](#16-helicone-ai-gateway) 的后端映射不能作为同名入站路由的证据 |
| 表 12 的切换、分摊和冷却 | 26 | [Ferro Labs](#17-ferro-labs-ai-gateway) 有跨请求冷却。[Genkit](#25-genkit) 的故障跳过只在本次生成中有效 |
| 表 13 的管理范围 | 5 | [Claude Code Router](#18-claude-code-router) 有独立管理入口，默认回环访问。仍需单独验证内网权限 |
| 合计 | 87 | 已核对各固定版本的可见行为或限制，尚未逐格验证真实账号与运行结果 |

**仍需实测的边界**　厂商是否允许特定用途、目标账号是否返回字段、实际授权能否续期、流中断后的扣费及设备
内存和并发表现均不能从静态资料推出。未取得官方额度时继续显示未取得，禁止因上游返回默认值而解锁自动切换。

## 候选项目与发布证据

需要快速判断能否上设备时，先看[发行物体量](#表-03-发行物体量)和[实际构建目标](#构建目标和实际链接关系)。
选择复用范围时再核对下列版本与许可。例如 07 同一版本发布两个 Linux ARM64 变体，
而 08 的核心库和 HTTP 服务有各自独立的版本号。

### 版本、维护与体量

截至本轮公开资料快照，31 个仓库均已核到 Star、仓库容量、默认分支提交和推送信息，
均未标为归档。推送日见逐项目详评。项目名称链接到详评，提交、版本和许可各自链接到上游证据。

### 表 01 项目与维护

通过 [仓库元数据](https://docs.github.com/en/rest/repos/repos#get-a-repository)、默认分支提交记录、
发布标签和注册表交叉核对。Star 取公开快照，仓库大小取 GitHub 的 size 原值（KB），不计作安装量。
提交列为默认分支头，发行列为本次评估使用的版本，两者可不同。
日期按 UTC 的公开记录列示。30 项发版日与 GitHub 标签发布记录交叉核对，
13 采用 npm 发布记录并对照 GitHub 标签页面。未用源码压缩量补仓库大小。
维护活动根据发布、推送和默认分支提交分别判断，未核查全部问题响应时间。

| 编号与项目 | Star | 仓库 KB | 默认分支提交 | 评估版本及发版日 | 版本许可 |
| --- | ---: | ---: | --- | --- | --- |
| [01 CC Switch](#01-cc-switch) | [162,724](https://api.github.com/repos/farion1231/cc-switch) | 138,353 | [e3685f65](https://github.com/farion1231/cc-switch/commit/e3685f65545bfe3d66c34fa2313e3a28d34bf0b1) · 2026 年 12 月 20 日 | [v4.0.59](https://github.com/farion1231/cc-switch/releases/tag/v4.0.59) · 2026 年 12 月 19 日 | [MIT](https://github.com/farion1231/cc-switch/blob/f9b7253b182adb89e7e8196918e0faa25df4bc74/LICENSE) |
| [02 Orca](#02-orca) | [198,186](https://api.github.com/repos/stablyai/orca) | 5,554,379 | [36d96ab8](https://github.com/stablyai/orca/commit/36d96ab8af5687a0f3e742f9aad8ff469950bcbe) · 2026 年 12 月 20 日 | [v1.4.316](https://github.com/stablyai/orca/releases/tag/v1.4.316) · 2026 年 12 月 20 日 | [MIT](https://github.com/stablyai/orca/blob/2c4d6387ff75d332e5c5189f6b1e575cd877dfef/LICENSE) |
| [03 Quosparr](#03-quosparr) | [351](https://api.github.com/repos/Licoy/Quosparr) | 54,957 | [5b995a9e](https://github.com/Licoy/Quosparr/commit/5b995a9e6529a455387284210f47bf64fbf6a634) · 2026 年 12 月 16 日 | [v1.13.7](https://github.com/Licoy/Quosparr/releases/tag/v1.13.7) · 2026 年 12 月 16 日 | [AGPL-3.0](https://github.com/Licoy/Quosparr/blob/5b995a9e6529a455387284210f47bf64fbf6a634/LICENSE) |
| [04 Quotio](#04-quotio) | [4,937](https://api.github.com/repos/nguyenphutrong/quotio) | 96,636 | [2afa673a](https://github.com/nguyenphutrong/quotio/commit/2afa673a46b60487940023da735224792f44e163) · 2026 年 12 月 10 日 | [v0.33.1](https://github.com/nguyenphutrong/quotio/releases/tag/v0.33.1) · 2026 年 10 月 03 日 | [MIT](https://github.com/nguyenphutrong/quotio/blob/72d0060024333009ed525ad88555940a5aa550c8/LICENSE) |
| [05 Headroom](#05-headroom) | [113](https://api.github.com/repos/pauldomanski/headroom) | 4,981 | [b047a7f0](https://github.com/pauldomanski/headroom/commit/b047a7f0aa9708f1f2772e049da93ec1deaf19c0) · 2026 年 12 月 07 日 | [v0.4.0](https://github.com/pauldomanski/headroom/releases/tag/v0.4.0) · 2026 年 07 月 14 日 | [MIT](https://github.com/pauldomanski/headroom/blob/719d6f287b0eae72788e67c5d09a086560ba43c5/LICENSE) |
| [06 Tracker](#06-tracker) | [3](https://api.github.com/repos/SakethKanchi/tracker) | 250 | [d53d6905](https://github.com/SakethKanchi/tracker/commit/d53d6905dfbe25dfc52a40e80643b3622a6e8056) · 2026 年 08 月 29 日 | [v0.3.0](https://github.com/SakethKanchi/tracker/releases/tag/v0.3.0) · 2026 年 08 月 29 日 | [MIT](https://github.com/SakethKanchi/tracker/blob/54b8b1495f49590985d2eba70334d8b7cc9d5df3/LICENSE) |
| [07 CLIProxyAPI](#07-cliproxyapi) | [61,024](https://api.github.com/repos/router-for-me/CLIProxyAPI) | 74,850 | [bdfbde68](https://github.com/router-for-me/CLIProxyAPI/commit/bdfbde680ea9ab11d8d8565cf4dc451234caea05) · 2026 年 12 月 19 日 | [v8.1.32](https://github.com/router-for-me/CLIProxyAPI/releases/tag/v8.1.32) · 2026 年 12 月 19 日 | [MIT](https://github.com/router-for-me/CLIProxyAPI/blob/bdfbde680ea9ab11d8d8565cf4dc451234caea05/LICENSE) |
| [08 Bifrost](#08-bifrost) | [10,557](https://api.github.com/repos/maximhq/bifrost) | 1,468,007 | [54bbd667](https://github.com/maximhq/bifrost/commit/54bbd667b12df914c01af50206f4cb1221649609) · 2026 年 12 月 19 日 | [transports/v2.9.2](https://github.com/maximhq/bifrost/releases/tag/transports/v2.9.2) · 2026 年 12 月 18 日 | [Apache-2.0](https://github.com/maximhq/bifrost/blob/8dd4e5ce78e8571546a0020561ae66b141cc4ceb/LICENSE) |
| [09 Inference Gateway](#09-inference-gateway) | [212](https://api.github.com/repos/inference-gateway/inference-gateway) | 6,867 | [41b2a8fb](https://github.com/inference-gateway/inference-gateway/commit/41b2a8fb9ccb9c46dafc210f306422ec22079d20) · 2026 年 12 月 15 日 | [v0.71.3](https://github.com/inference-gateway/inference-gateway/releases/tag/v0.71.3) · 2026 年 12 月 07 日 | [Apache-2.0](https://github.com/inference-gateway/inference-gateway/blob/bd4f28a3bd8fe647bea20f10e047ce61f53ec019/LICENSE) |
| [10 LiteLLM](#10-litellm) | [65,375](https://api.github.com/repos/BerriAI/litellm) | 3,793,307 | [1ff4875f](https://github.com/BerriAI/litellm/commit/1ff4875f6f198a5d1014570619a3291d5f02702c) · 2026 年 12 月 20 日 | [v1.114.2](https://github.com/BerriAI/litellm/releases/tag/v1.114.2) · 2026 年 12 月 19 日 | [MIT，企业另计](https://github.com/BerriAI/litellm/blob/262abf4f94f480c68fa062ce63c3765d0ed68903/LICENSE) |
| [11 New API](#11-new-api) | [53,833](https://api.github.com/repos/QuantumNous/new-api) | 103,495 | [bd900c86](https://github.com/QuantumNous/new-api/commit/bd900c868ca578dbb1316288233fa86cacea929d) · 2026 年 12 月 19 日 | [v1.0.0-rc.53](https://github.com/QuantumNous/new-api/releases/tag/v1.0.0-rc.53) · 2026 年 12 月 17 日 | [AGPL-3.0](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/LICENSE) |
| [12 Sub2API](#12-sub2api) | [47,808](https://api.github.com/repos/Wei-Shaw/sub2api) | 137,522 | [fd2cd2e0](https://github.com/Wei-Shaw/sub2api/commit/fd2cd2e02eb9d99059b4f32a175a044f060eb21f) · 2026 年 12 月 19 日 | [v0.2.30](https://github.com/Wei-Shaw/sub2api/releases/tag/v0.2.30) · 2026 年 12 月 17 日 | [LGPL-3.0+](https://github.com/Wei-Shaw/sub2api/blob/bbdd6de93857a7c3c1a678488f9a963ba4406896/LICENSE) |
| [13 9Router](#13-9router) | [33,578](https://api.github.com/repos/decolua/9router) | 21,142 | [44e0aa4f](https://github.com/decolua/9router/commit/44e0aa4ffabc1ea8665b12a5de2a5bfb127a9cfd) · 2026 年 12 月 15 日 | [v0.6.3](https://github.com/decolua/9router/releases/tag/v0.6.3) · 2026 年 12 月 15 日 | [MIT](https://github.com/decolua/9router/blob/44e0aa4ffabc1ea8665b12a5de2a5bfb127a9cfd/LICENSE) |
| [14 One API](#14-one-api) | [37,595](https://api.github.com/repos/songquanpeng/one-api) | 15,963 | [8df4a267](https://github.com/songquanpeng/one-api/commit/8df4a2670b98266bd287c698243fff327d9748cf) · 2025 年 02 月 21 日 | [v0.6.10](https://github.com/songquanpeng/one-api/releases/tag/v0.6.10) · 2025 年 02 月 02 日 | [MIT](https://github.com/songquanpeng/one-api/blob/3915ce9814b8261a1ab13ed93adec58b463cd75c/LICENSE) |
| [15 Portkey Gateway](#15-portkey-gateway) | [13,534](https://api.github.com/repos/Portkey-AI/gateway) | 67,203 | [669825cb](https://github.com/Portkey-AI/gateway/commit/669825cbe89ee51569918b8f78a9db486fd69dd4) · 2026 年 05 月 25 日 | [v1.15.2](https://github.com/Portkey-AI/gateway/releases/tag/v1.15.2) · 2026 年 01 月 12 日 | [MIT](https://github.com/Portkey-AI/gateway/blob/ca7712947ec8c0887803990b746740d36011c697/LICENSE) |
| [16 Helicone AI Gateway](#16-helicone-ai-gateway) | [652](https://api.github.com/repos/Helicone/ai-gateway) | 6,034 | [9649b27b](https://github.com/Helicone/ai-gateway/commit/9649b27bdc9fb0907d359e899894102a15f3a085) · 2025 年 11 月 21 日 | [v0.2.0-beta.30](https://github.com/Helicone/ai-gateway/releases/tag/v0.2.0-beta.30) · 2025 年 07 月 21 日 | [Apache-2.0¹](https://github.com/Helicone/ai-gateway/blob/081f310be779f27122e6038e81e2359c44db4ecb/LICENSE) |
| [17 Ferro Labs AI Gateway](#17-ferro-labs-ai-gateway) | [327](https://api.github.com/repos/ferro-labs/ai-gateway) | 14,685 | [3d0a76c8](https://github.com/ferro-labs/ai-gateway/commit/3d0a76c89b99f2a348b9515da1b5ed4e6903c190) · 2026 年 12 月 08 日 | [v1.6.3](https://github.com/ferro-labs/ai-gateway/releases/tag/v1.6.3) · 2026 年 12 月 08 日 | [Apache-2.0](https://github.com/ferro-labs/ai-gateway/blob/3d0a76c89b99f2a348b9515da1b5ed4e6903c190/LICENSE) |
| [18 Claude Code Router](#18-claude-code-router) | [38,648](https://api.github.com/repos/musistudio/claude-code-router) | 49,318 | [6b6ca0cb](https://github.com/musistudio/claude-code-router/commit/6b6ca0cbc47398fb95d55cf01cc5734d45da1130) · 2026 年 11 月 21 日 | [v3.1.6](https://github.com/musistudio/claude-code-router/releases/tag/v3.1.6) · 2026 年 11 月 21 日 | [MIT](https://github.com/musistudio/claude-code-router/blob/beff3fc92b4e262ade755fab21fd14427a80f54f/LICENSE) |
| [19 OpenCode Router](#19-opencode-router) | [3](https://api.github.com/repos/G-Aman/opencode-router) | 1,901 | [9a8ee143](https://github.com/G-Aman/opencode-router/commit/9a8ee1430c823ab4793a5fc0596e82d04abe088c) · 2026 年 11 月 13 日 | [v2.3.1](https://github.com/G-Aman/opencode-router/releases/tag/v2.3.1) · 2026 年 11 月 13 日 | [MIT](https://github.com/G-Aman/opencode-router/blob/9a8ee1430c823ab4793a5fc0596e82d04abe088c/LICENSE) |
| [20 Nano LLM Proxy](#20-nano-llm-proxy) | [1](https://api.github.com/repos/kmmuntasir/nano-llm-proxy) | 2,278 | [90af0bef](https://github.com/kmmuntasir/nano-llm-proxy/commit/90af0bef10c87232efeef0aa936f1a762f4dfbfb) · 2026 年 11 月 26 日 | [v0.3.1](https://github.com/kmmuntasir/nano-llm-proxy/releases/tag/v0.3.1) · 2026 年 10 月 15 日 | [GPL-3.0](https://github.com/kmmuntasir/nano-llm-proxy/blob/043135b33a9f3b9fa9e3acab5083faaf92fb9b83/LICENSE) |
| [21 Any-LLM](#21-any-llm) | [2,287](https://api.github.com/repos/mozilla-ai/any-llm) | 18,378 | [c2bc1db7](https://github.com/mozilla-ai/any-llm/commit/c2bc1db7b6683bde7833a10290212ac104b06034) · 2026 年 12 月 19 日 | [1.59.2](https://github.com/mozilla-ai/any-llm/releases/tag/1.59.2) · 2026 年 12 月 19 日 | [Apache-2.0](https://github.com/mozilla-ai/any-llm/blob/c2bc1db7b6683bde7833a10290212ac104b06034/LICENSE) |
| [22 Pydantic AI](#22-pydantic-ai) | [21,812](https://api.github.com/repos/pydantic/pydantic-ai) | 581,521 | [1c76092a](https://github.com/pydantic/pydantic-ai/commit/1c76092a69fd3bbc709424a2dc88155030e058d8) · 2026 年 12 月 20 日 | [v2.83.0](https://github.com/pydantic/pydantic-ai/releases/tag/v2.83.0) · 2026 年 12 月 19 日 | [MIT](https://github.com/pydantic/pydantic-ai/blob/673c8b24bda051be5b0c27bf9dbbdcfb6d20b6c7/LICENSE) |
| [23 Vercel AI SDK](#23-vercel-ai-sdk) | [28,657](https://api.github.com/repos/vercel/ai) | 519,237 | [94bffe07](https://github.com/vercel/ai/commit/94bffe07b2a3de442ad262d1e245940f1172fe86) · 2026 年 12 月 18 日 | [ai@7.1.15](https://www.npmjs.com/package/ai/v/7.1.15) · 2026 年 12 月 18 日 | [Apache-2.0](https://github.com/vercel/ai/blob/2c0eaadde765c073535dfe668dbcea3e1dc56c0c/LICENSE) |
| [24 CloudWeGo Eino](#24-cloudwego-eino) | [13,908](https://api.github.com/repos/cloudwego/eino) | 15,889 | [2a53e467](https://github.com/cloudwego/eino/commit/2a53e467b071335fc9010f829f7a9aae76743668) · 2026 年 12 月 14 日 | [v0.9.24](https://github.com/cloudwego/eino/releases/tag/v0.9.24) · 2026 年 12 月 14 日 | [Apache-2.0](https://github.com/cloudwego/eino/blob/2a53e467b071335fc9010f829f7a9aae76743668/LICENSE-APACHE) |
| [25 Genkit](#25-genkit) | [6,736](https://api.github.com/repos/genkit-ai/genkit) | 283,155 | [9fd7952e](https://github.com/genkit-ai/genkit/commit/9fd7952efdb6c19486d8672591f4923c892e4697) · 2026 年 12 月 20 日 | [go/v1.15.0](https://github.com/genkit-ai/genkit/releases/tag/go/v1.15.0) · 2026 年 12 月 14 日 | [Apache-2.0](https://github.com/genkit-ai/genkit/blob/0520e1970fbd76d5ea701f57dff504c8041ca985/LICENSE) |
| [26 CodexBar](#26-codexbar) | [23,850](https://api.github.com/repos/steipete/CodexBar) | 399,290 | [1a9a8cba](https://github.com/steipete/CodexBar/commit/1a9a8cba8b445d351b10a263bbe7317e8b0cd486) · 2026 年 12 月 14 日 | [v0.87.0](https://github.com/steipete/CodexBar/releases/tag/v0.87.0) · 2026 年 12 月 13 日 | [MIT](https://github.com/steipete/CodexBar/blob/edd7b8be10ddb4deb3138c8dd4c443d1b0d88626/LICENSE) |
| [27 ccusage](#27-ccusage) | [19,986](https://api.github.com/repos/ccusage/ccusage) | 27,371 | [5c050742](https://github.com/ccusage/ccusage/commit/5c050742ef6c6dd6bc3f93252809fcb4adf40a3e) · 2026 年 12 月 20 日 | [v20.1.3](https://github.com/ccusage/ccusage/releases/tag/v20.1.3) · 2026 年 12 月 09 日 | [MIT](https://github.com/ccusage/ccusage/blob/862b4ba960e23f65a7c425dfc10b0ee49b547f00/LICENSE) |
| [28 Tokscale](#28-tokscale) | [6,053](https://api.github.com/repos/junhoyeo/tokscale) | 122,170 | [fa4556ad](https://github.com/junhoyeo/tokscale/commit/fa4556adde26cad9631d6f888556d4ff27306977) · 2026 年 12 月 16 日 | [v4.26.1](https://github.com/junhoyeo/tokscale/releases/tag/v4.26.1) · 2026 年 12 月 16 日 | [MIT](https://github.com/junhoyeo/tokscale/blob/fa4556adde26cad9631d6f888556d4ff27306977/LICENSE) |
| [29 Claude Code Usage Monitor](#29-claude-code-usage-monitor) | [8,835](https://api.github.com/repos/Maciek-roboblog/Claude-Code-Usage-Monitor) | 1,077 | [c9d1abbf](https://github.com/Maciek-roboblog/Claude-Code-Usage-Monitor/commit/c9d1abbf5ae75f2c91d779e120d37fb35a17eaa3) · 2026 年 12 月 16 日 | [v4.0.2](https://github.com/Maciek-roboblog/Claude-Code-Usage-Monitor/releases/tag/v4.0.2) · 2026 年 12 月 16 日 | [MIT](https://github.com/Maciek-roboblog/Claude-Code-Usage-Monitor/blob/c9d1abbf5ae75f2c91d779e120d37fb35a17eaa3/LICENSE) |
| [30 GenAI Prices](#30-genai-prices) | [441](https://api.github.com/repos/pydantic/genai-prices) | 18,075 | [1472aa49](https://github.com/pydantic/genai-prices/commit/1472aa4949545916952fa097e10ffa84f951fc4a) · 2026 年 12 月 18 日 | [v0.4.0](https://github.com/pydantic/genai-prices/releases/tag/v0.4.0) · 2026 年 12 月 16 日 | [MIT](https://github.com/pydantic/genai-prices/blob/555477bbe2a59fae337d742407d5971dcbca8df7/LICENSE) |
| [31 Cline](#31-cline) | [72,320](https://api.github.com/repos/cline/cline) | 640,732 | [9989d143](https://github.com/cline/cline/commit/9989d14323e87ca176c90916100e9437751b9129) · 2026 年 12 月 16 日 | [v4.1.30](https://github.com/cline/cline/releases/tag/v4.1.30) · 2026 年 12 月 16 日 | [Apache-2.0](https://github.com/cline/cline/blob/9989d14323e87ca176c90916100e9437751b9129/LICENSE) |

#### 版本分歧与历史基线

- 原 11 项中，01、02、07、08、09、10、11、12、26、27 保留原审查版本，13 增列新版本。
  [9Router 的旧版](https://github.com/decolua/9router/releases/tag/v0.5.35)仍是 GitHub Latest 跳转目标，
  [npm 的 0.6.3](https://www.npmjs.com/package/9router/v/0.6.3)与发行流较新。
  两者的 Node 下限分别为 18.0.0 和 20.18.1，不能用 0.5.35 的可选原生绑定说明新制品。
  0.6.3 的 [npm gitHead](https://registry.npmjs.org/9router/0.6.3)
  与 [Git 标签提交](https://github.com/decolua/9router/tree/v0.6.3)也不同。
  标签页面可读，按该标签查询 GitHub Release 接口返回 404，包内行为仍需独立验证。
- 04 使用稳定版 0.33.1，[1.0.0-beta.11](https://github.com/nguyenphutrong/quotio/releases/tag/v1.0.0-beta.11)
  另属预览。14 以 0.6.10 为稳定基线，不并入 0.6.11 预览。11 的 Latest 含 rc，16 只核到 beta，
  两项均未把预发布版认定为稳定版。
- 08 以开源 HTTP 发布标签核实服务清单，下载的是 [core 1.21.0](https://pkg.go.dev/github.com/maximhq/bifrost/core@v1.21.0)。
  企业镜像、插件和 HTTP 版本独立。23 以 npm 的 ai 包为基准，25 仅核 Go 子模块。
  多包仓库的其他插件发版不代表本组件已升级。
- ¹ Helicone 抽查的[发行标签许可](https://github.com/Helicone/ai-gateway/blob/081f310be779f27122e6038e81e2359c44db4ecb/LICENSE)为 Apache-2.0，
  [默认分支快照](https://github.com/Helicone/ai-gateway/blob/9649b27bdc9fb0907d359e899894102a15f3a085/LICENSE)为 GPL-3.0。两份许可不能混用。
  LiteLLM 企业目录单列，[New API 的界面条款](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/README.md#license)
  和各制品依赖许可需在再分发前另审。
- 对发布频繁的网关，应优先复查旧版管理接口与新配置的兼容变化。14 和 16 的分支及发行信息较早，
  06、19、20 可参考特定机制，维护规模有限，不据此作长期可靠性承诺。

### 表 02 架构和依赖

Go 依赖数是所选 go.mod 中 require 条目及 indirect 标注，含可能用于构建或测试的项。
Python 按发行索引排除额外功能项后计条件声明条数，同一包的多个条件可分别计数。
npm 按正式包的直接与可选声明计，未标 Node 下限不代表任意版本可用。
运行库、额外 CLI、数据库和工具链不应混在同一层累计。

| 编号与项目 | 形态及语言 | 运行或构建条件 | 主要依赖 | 外部组件与状态 |
| --- | --- | --- | --- | --- |
| [01 CC Switch](#01-cc-switch) | 桌面管理与本地代理 · Rust、TS | Tauri 2 / Rust | Tauri、Tokio、rusqlite | SQLite、应用设置和本地代理 |
| [02 Orca](#02-orca) | 账号管理与会话调度 · TS、Electron | Node 24 / Electron | Node、node-pty、React | 会话目录、终端和服务运行时 |
| [03 Quosparr](#03-quosparr) | 多账号额度托盘 · Go | Go 1.27.3 · 6 直依 / 5 间接 | purego、go-keyring、x/image | 会话索引、用量缓存和托盘 |
| [04 Quotio](#04-quotio) | 订阅管理前端 · Swift、Rust | Swift 6.0 | QuotioCore、macOS 应用及 CLI | 账号快照、CLIProxyAPI 外部进程 |
| [05 Headroom](#05-headroom) | 双平台账号调度 · Python | Python ≥3.9 | 标准库、Claude 或 Codex CLI | 本地状态、账号环境及命令行 |
| [06 Tracker](#06-tracker) | 多来源额度命令行 · Python | Python >=3.11 · 2 条 | HTTPX、Rich | SQLite、刷新状态及本机凭据 |
| [07 CLIProxyAPI](#07-cliproxyapi) | 多协议代理及 SDK · Go | Go 1.26.10 · 41 直依 / 70 间接 | Gin、选择器、可选插件 | 配置、授权目录、内存用量队列 |
| [08 Bifrost](#08-bifrost) | 多供应商核心与 HTTP 服务 · Go | Go 1.27.4 · 35 直依 / 44 间接 | fasthttp、gRPC、HTTP 层 SQLite | 核心库与服务、可选治理插件 |
| [09 Inference Gateway](#09-inference-gateway) | 轻量模型网关 · Go | Go 1.27.4 · 25 直依 / 48 间接 | Prometheus、OpenTelemetry、HTTP 客户端 | 配置、模型池与可选遥测 |
| [10 LiteLLM](#10-litellm) | 路由库与网关服务 · Python、Rust | Python <3.16,>=3.10 · 27 条 | OpenAI、HTTPX、tiktoken、原生扩展 | Router、Proxy、可选数据库及缓存 |
| [11 New API](#11-new-api) | 渠道管理平台 · Go、网页 | Go 1.26.12 · 75 直依 / 79 间接 | Gin、SQLite 驱动、可选 Redis | 数据库、渠道管理及统计 |
| [12 Sub2API](#12-sub2api) | 账号池调度与控制台 · Go、网页 | Go 1.27.5 · 62 直依 / 149 间接 | PostgreSQL、Redis、后台服务 | 账号状态、持久账本、缓存和队列 |
| [13 9Router](#13-9router) | 多账号组合网关 · JS、Node | Node >=20.18.1 · 6 直依 / 0 可选 | React、数据库适配层、CLI | 配置库、账号及网页管理 |
| [14 One API](#14-one-api) | 密钥与渠道分发 · Go、网页 | Go 1.20 · 28 直依 / 73 间接 | SQLite、可选其他数据库 | 渠道、令牌、用户额度 |
| [15 Portkey Gateway](#15-portkey-gateway) | 可组合 HTTP 网关 · TypeScript | Node 未标 · 15 直依 / 0 可选 | Hono、ws、zod、ioredis | 运行时、可选缓存与观测 |
| [16 Helicone AI Gateway](#16-helicone-ai-gateway) | Rust 模型网关 · Rust | Rust / Cargo | Cargo、TLS、HTTP 路由 | 映射、负载均衡和可选缓存 |
| [17 Ferro Labs AI Gateway](#17-ferro-labs-ai-gateway) | 原生多策略网关 · Go | Go 1.26.11 · 27 直依 / 89 间接 | modernc SQLite、策略组件 | 可选 SQLite、嵌入控制台 |
| [18 Claude Code Router](#18-claude-code-router) | 多协议客户端路由 · TS、Node | Node >=22 · 5 直依 / 0 可选 | better-sqlite3、undici、网关依赖 | 本地配置、数据库及网页 |
| [19 OpenCode Router](#19-opencode-router) | OpenCode 定向转发 · Go | Go 1.24 · 1 直依 / 4 间接 | uTLS 及传递库 | 内嵌界面、会话状态 |
| [20 Nano LLM Proxy](#20-nano-llm-proxy) | 轻量密钥池网关 · Go | Go 1.26.0 · 5 直依 / 23 间接 | modernc SQLite、x/crypto、MCP SDK | 单机 SQLite、用量及内嵌界面 |
| [21 Any-LLM](#21-any-llm) | 多供应商调用库 · Python | Python >=3.11 · 7 条 | OpenAI、Anthropic、Pydantic、HTTPX | 按供应商加载客户端 |
| [22 Pydantic AI](#22-pydantic-ai) | 模型回退与类型检查 · Python | Python >=3.11 · 10 条 | Pydantic、pydantic-graph、GenAI Prices | 可选模型提供方依赖 |
| [23 Vercel AI SDK](#23-vercel-ai-sdk) | 模型注册与流式调用 · TypeScript | Node >=22 · 3 直依 / 0 可选 | AI SDK Provider、Provider Utils、Gateway | Node 或其他支持的 JS 宿主 |
| [24 CloudWeGo Eino](#24-cloudwego-eino) | Go 对话模型与故障处理 · Go | Go 1.18 · 11 直依 / 27 间接 | Eino ADK、模型接口及流式类型 | 库随宿主编译，模型扩展另计 |
| [25 Genkit](#25-genkit) | Go 模型与工具框架 · Go | Go 1.25.0 · 41 直依 / 96 间接 | Genkit Go、模型插件、可观测组件 | 注册表、模型及工具运行环境 |
| [26 CodexBar](#26-codexbar) | 订阅额度客户端 · Swift | Swift 6.2 | CodexBarCore、平台读取器、CLI | 账号缓存、客户端和网络查询 |
| [27 ccusage](#27-ccusage) | 本地记录与费用分析 · Rust、JS 入口 | Node 未标 · 0 直依 / 6 可选 | npm 启动器、平台二进制 | 多个客户端的本地使用记录 |
| [28 Tokscale](#28-tokscale) | 跨客户端计量工具 · Rust、JS 入口 | Node 未标 · 1 直依 / 0 可选 | npm 转接层、原生 CLI | 客户端扫描、价格缓存、分组统计 |
| [29 Claude Code Usage Monitor](#29-claude-code-usage-monitor) | Claude 消耗和趋势监控 · Python | Python >=3.9 · 10 条 | NumPy、Pydantic、Rich | 本地记录、时间窗和终端 |
| [30 GenAI Prices](#30-genai-prices) | 模型价格与估算组件 · Python、Go 等 | Python >=3.11 · 3 条 | 本次核对 Python 库及价格数据 | 按模型、提供方和用量字段计算 |
| [31 Cline](#31-cline) | IDE 智能体扩展 · TypeScript | VS Code ^1.101.0 / 扩展宿主 | VS Code API、React webview、Cline SDK 的 core 与 llms 包 | anthropic 与 openai SDK、PostHog、simple-git、better-sqlite3 |

**传递依赖示例**　Bifrost HTTP 引入 SQLite 驱动后还涉及 go-sqlite3 与 CGO。
Pydantic AI Slim 引入 GenAI Prices 和 Pydantic，后者依赖与版本配套的 pydantic-core。
Tokscale 主包引用 CLI，再按平台解析实际二进制。详见[平台子包核验](#发行包核验记录)。
[系统包依赖测算](#系统包依赖测算)给出 12 个 Debian 候选的直接与传递依赖范围，
[Python 环境筛选](#同一解释器下的依赖筛选)按条件声明核对。Go 模块、可选插件和 npm 平台包各按
所列构建目标审查，不能把互斥版本、可选功能及未选网关合成一份安装清单。
[公共补装规则](../_shared.md#依赖和审批)仍要求实际设备上的全量事务预演。

### 表 03 发行物体量

每个项目取一份可复核代表样本。下载为实际文件字节，展开为普通文件逻辑长度总和。
未压缩 ELF 只计本体，DEB 只计载荷，排除目录和符号链接。最大 ELF 一栏依次给出文件长度、
架构、解释器或共享库类型和直接 NEEDED 项数。ARM32 指 EM_ARM，A64 指 AArch64。
07 取无插件版，09 和 19 取 V7，27 和 28 先列入口，31 取 VSIX 包。其他制品见 [逐包核查](#发行包核验记录)。

| 编号与项目 | 样本 | 下载 B | 展开 B | 最大 ELF 或包性质 | 校验 |
| --- | --- | ---: | ---: | --- | --- |
| [01 CC Switch](#01-cc-switch) | DEB | 22,660,104 | 52,230,331 | 52,167,128 B · A64 · 动态 · 18 项 | SHA-256 |
| [02 Orca](#02-orca) | tar.gz | 70,014,358 | 186,798,121 | 123,446,736 B · A64 · 动态 · 7 项 | SHA-256 |
| [03 Quosparr](#03-quosparr) | tar.gz | 11,754,853 | 27,674,864 | 25,886,983 B · A64 · 动态 · 3 项 | SHA-256 |
| [04 Quotio](#04-quotio) | ZIP | 12,518,629 | 25,544,021 | macOS 应用 | SHA-256 |
| [05 Headroom](#05-headroom) | 源码 | 1,870,214 | 2,730,241 | 源码快照 | 自算 |
| [06 Tracker](#06-tracker) | wheel | 67,612 | 220,902 | 通用 wheel | SHA-256 |
| [07 CLIProxyAPI](#07-cliproxyapi) | tar.gz | 27,155,199 | 80,645,943 | 80,478,370 B · A64 · 无解释器 · 0 项 | SHA-256 |
| [08 Bifrost](#08-bifrost) | Go 模块 | 15,134,925 | 37,261,697 | Go 源码 | h1 |
| [09 Inference Gateway](#09-inference-gateway) | tar.gz | 11,847,816 | 37,600,772 | 37,224,608 B · ARM32 · 无解释器 · 0 项 | SHA-256 |
| [10 LiteLLM](#10-litellm) | wheel | 46,971,730 | 145,820,034 | 62,345,512 B · A64 · 共享库 · 5 项 | SHA-256 |
| [11 New API](#11-new-api) | 原始 ELF | 139,133,193 | 139,133,193 | 139,133,193 B · A64 · 动态 · 1 项 | SHA-256 |
| [12 Sub2API](#12-sub2api) | tar.gz | 37,187,047 | 120,278,104 | 119,799,968 B · A64 · 无解释器 · 0 项 | SHA-256 |
| [13 9Router](#13-9router) | npm | 13,058,984 | 56,564,000 | npm 包 | SHA-512 |
| [14 One API](#14-one-api) | 原始 ELF | 66,692,416 | 66,692,416 | 66,692,416 B · A64 · 无解释器 · 0 项 | 自算 |
| [15 Portkey Gateway](#15-portkey-gateway) | npm | 132,569 | 582,143 | npm 包 | SHA-512 |
| [16 Helicone AI Gateway](#16-helicone-ai-gateway) | tar.xz | 6,429,408 | 23,005,995 | 22,973,112 B · x64 · 动态 · 6 项 | SHA-256 |
| [17 Ferro Labs AI Gateway](#17-ferro-labs-ai-gateway) | tar.gz | 13,130,320 | 43,588,880 | 42,795,170 B · A64 · 无解释器 · 0 项 | SHA-256 |
| [18 Claude Code Router](#18-claude-code-router) | npm | 6,891,252 | 45,155,107 | npm 包 | SHA-512 |
| [19 OpenCode Router](#19-opencode-router) | ZIP | 3,444,010 | 8,540,581 | 8,388,792 B · ARM32 · 无解释器 · 0 项 | SHA-256 |
| [20 Nano LLM Proxy](#20-nano-llm-proxy) | tar.gz | 6,714,708 | 16,851,831 | 16,777,378 B · A64 · 无解释器 · 0 项 | SHA-256 |
| [21 Any-LLM](#21-any-llm) | wheel | 460,970 | 1,563,889 | 通用 wheel | SHA-256 |
| [22 Pydantic AI](#22-pydantic-ai) | wheel | 4,212,770 | 14,963,996 | 通用 wheel | SHA-256 |
| [23 Vercel AI SDK](#23-vercel-ai-sdk) | npm | 1,967,359 | 8,912,255 | npm 包 | SHA-512 |
| [24 CloudWeGo Eino](#24-cloudwego-eino) | Go 模块 | 5,509,325 | 10,247,801 | Go 源码 | h1 |
| [25 Genkit](#25-genkit) | Go 模块 | 3,187,135 | 8,608,999 | Go 源码 | h1 |
| [26 CodexBar](#26-codexbar) | tar.gz | 56,434,370 | 183,176,737 | 181,715,208 B · A64 · 动态 · 7 项 | SHA-256 |
| [27 ccusage](#27-ccusage) | npm | 36,969 | 773,401 | npm 包 | SHA-512 |
| [28 Tokscale](#28-tokscale) | npm | 614 | 969 | npm 包 | SHA-512 |
| [29 Claude Code Usage Monitor](#29-claude-code-usage-monitor) | wheel | 137,601 | 469,384 | 通用 wheel | SHA-256 |
| [30 GenAI Prices](#30-genai-prices) | wheel | 192,545 | 1,928,074 | 通用 wheel | SHA-256 |
| [31 Cline](#31-cline) | VSIX | 14,389,948 | 65,795,519 | VSIX 包 | SHA-256 |

#### 哪些数字可以直接比较

- 09 与 19 的 ARM32 主程序分别为 37,224,608 B 和 8,388,792 B。两者均未见程序解释器和直接动态依赖，
  ELF 标志均为 EABI5，未标出硬浮点 ABI。两者已验证本机启动，其他固件和真实上游证书链仍需核实。
- 07 同架构普通版主程序有 4 项直接动态依赖，无插件版为 0 项。
  压缩量只减少 147,179 B。选型时插件依赖和运行环境比这点压缩差异更重要。
- 27 主包加 ARM64 子包的展开量合计 7,177,697 B。
  28 的主包、CLI 与 Linux ARM64 GNU 子包合计 28,839,597 B。
  数字不含 Node、其他依赖或用户记录，不能与 Go 单文件的设备增量直接比较。
- 01 的主程序直接依赖 GTK、WebKitGTK 等。02 的最大 ELF 是随包运行时。
  10 的最大 ELF 是 Python 扩展。后两者都不能脱离其余文件独立部署。
- 31 的 VSIX 含 134 个文件，展开 65,795,519 B。最大的两份是 26,056,487 B 的扩展 bundle 和
  10,658,311 B 的 webview bundle，均为 JavaScript 而非 ELF。随包还带 @cline/core、@cline/llms 运行时和
  3,275,344 B 的第三方声明。它依赖 VS Code 扩展宿主，不能与 Go 单文件或 npm 入口直接比较，也不能上设备。

#### 构建目标和实际链接关系

在主 ELF 中静态读取 Go 构建信息并与程序头和动态表交叉核对。
下表的工具链取自制品，表 02 中的 Go 版本取自模块清单。两种数据回答不同问题。
此表使用静态读取结果。运行测试另见[实机验证](#实机验证)。

| 发行物 | 构建工具链 | 目标参数 | CGO | 直接动态依赖项 | 对适配判断的影响 |
| --- | --- | --- | --- | ---: | --- |
| [03 Quosparr](#03-quosparr) A64 | Go 1.27.3 | arm64 v8.0 | 关 | 3 | 仍需动态加载环境，还要考虑桌面依赖 |
| [07 CLIProxyAPI](#07-cliproxyapi) A64 普通版 | Go 1.26.10 | arm64 v8.0 | 开 | 4 | 与无插件版分别评估 |
| [07 CLIProxyAPI](#07-cliproxyapi) A64 无插件版 | Go 1.26.10 | arm64 v8.0 | 关 | 0 | 未获得 V7 发布物 |
| [09 Inference Gateway](#09-inference-gateway) V7、A64 | Go 1.27.4 | arm 7、arm64 v8.0 | 关 | 0 | V7 在被测内核启动，证书及上游能力另验 |
| [11 New API](#11-new-api) A64 | Go 1.26.12 | arm64 v8.0 | 开 | 1 | 不能从其他构建配方推断该文件的链接方式 |
| [12 Sub2API](#12-sub2api) A64 | Go 1.27.5 | arm64 v8.0 | 关 | 0 | 仍有 PostgreSQL 与 Redis 的独立运行成本 |
| [14 One API](#14-one-api) A64 | Go 1.23.4 | arm64 v8.0 | 开 | 0 | 工具链与 go.mod 声明不同，未获上游文件摘要 |
| [17 Ferro Labs](#17-ferro-labs-ai-gateway) A64 | Go 1.26.11 | arm64 v8.0 | 关 | 0 | 必须保留与正式发布相同的控制台功能再测 |
| [19 OpenCode Router](#19-opencode-router) V7、A64 | Go 1.24.13 | arm 7、arm64 v8.0 | 关 | 0 | V7 和 A64 不能通用一个文件 |
| [20 Nano LLM Proxy](#20-nano-llm-proxy) A64 | Go 1.26.0 | arm64 v8.0 | 关 | 0 | 同机 SQLite 的增长与锁等待另测 |

两个 V7 样本均记录 `GOOS=linux`、`GOARCH=arm`、`GOARM=7`。
03 与 14 展示了两个相反的例子，单看 CGO 开关无法推断是否需要动态库。
被测固件能够启动两者。视频和触控共存能力须按实际负载独立验证。

### 表 04 CPU 与内存

31 项中，09 和 19 已有[隔离运行记录](#实机验证)。其余 29 项没有本项目设备运行样本。
全部候选均未正式安装，净增量未知。本表保留每项的测量边界及后续负载。

| 编号与项目 | 资源影响因素 | 计入的操作端 | 后续负载 |
| --- | --- | --- | --- |
| [01 CC Switch](#01-cc-switch) | 桌面宿主与原生网页库 | 桌面设置 | 比较托盘退出与代理常驻 |
| [02 Orca](#02-orca) | 桌面、终端及厂商 CLI | 服务与桌面 | 分别计入服务和每个 CLI |
| [03 Quosparr](#03-quosparr) | 桌面密钥环及本机客户端 | 桌面托盘 | 核对常驻刷新与大日志扫描 |
| [04 Quotio](#04-quotio) | 图形环境与另装代理 | macOS 界面 | 应用及代理分进程测 |
| [05 Headroom](#05-headroom) | 依赖已登录的官方 CLI | 本地面板 | 额外 CLI 进程不可忽略 |
| [06 Tracker](#06-tracker) | 依赖各平台可读状态 | 终端输出 | 测全量刷新与历史去重 |
| [07 CLIProxyAPI](#07-cliproxyapi) | 动态与无插件发行物不同 | 候选面板 | 两种发行物并列 |
| [08 Bifrost](#08-bifrost) | 服务构建含 CGO | HTTP 服务界面 | 核心库与完整服务分测 |
| [09 Inference Gateway](#09-inference-gateway) | V7 空闲 / 4 路 PSS 峰值 23.57 / 28.60 MiB | 未核完整控制台 | V7 与 A64 同负载对照 |
| [10 LiteLLM](#10-litellm) | A64 wheel 含大型原生扩展 | Proxy 控制台 | 计入 worker 与附加服务 |
| [11 New API](#11-new-api) | A64 单程序仍有动态依赖 | 内置 | 测单机数据库及后台任务 |
| [12 Sub2API](#12-sub2api) | 完整运行须附带数据服务 | 内置 | 数据库和缓存同机计入 |
| [13 9Router](#13-9router) | 版本和打包内容漂移 | 内置 | Node、数据库与更新分测 |
| [14 One API](#14-one-api) | 同名分支和版本较多 | 内置 | 观察旧版数据库与并发 |
| [15 Portkey Gateway](#15-portkey-gateway) | 入口包之外有依赖树 | 开源 HTTP 进程，无内嵌配置台 | 核对 Node 与可选存储 |
| [16 Helicone AI Gateway](#16-helicone-ai-gateway) | 抽查 Linux 制品为 x64 | 本地配置，控制面另计 | x64 数据不外推 ARM |
| [17 Ferro Labs AI Gateway](#17-ferro-labs-ai-gateway) | A64 发布，V7 未见 | 按构建选择 | 有无控制台分测 |
| [18 Claude Code Router](#18-claude-code-router) | Node 22 与原生绑定 | 自带管理页 | 原生绑定与控制面另计 |
| [19 OpenCode Router](#19-opencode-router) | V7 空闲 / 4 路 PSS 峰值 8.47 / 12.70 MiB | 内嵌 | V7 小文件不代表低 RSS |
| [20 Nano LLM Proxy](#20-nano-llm-proxy) | A64 已取，V7 未见 | 内嵌 | 测单库增长和内嵌 UI |
| [21 Any-LLM](#21-any-llm) | 可选供应商另带 SDK | 需宿主 | 按四家同时加载测 |
| [22 Pydantic AI](#22-pydantic-ai) | slim 包与完整包不同 | 需宿主 | slim 及供应商扩展分测 |
| [23 Vercel AI SDK](#23-vercel-ai-sdk) | 运行时及模型包另算 | 需宿主 | Node 与插件分开 |
| [24 CloudWeGo Eino](#24-cloudwego-eino) | 没有独立可执行产物 | 需宿主 | 计入宿主适配与插件 |
| [25 Genkit](#25-genkit) | 按 Go 子模块核查 | 开发界面另计 | 只测 Go 及指定扩展 |
| [26 CodexBar](#26-codexbar) | Linux A64 CLI 仍依赖系统库 | CLI 或桌面 | 计入 CLI 及每个外部探测 |
| [27 ccusage](#27-ccusage) | 入口小，另有平台子包 | 需宿主 | 入口及实际原生程序分列 |
| [28 Tokscale](#28-tokscale) | CLI 需匹配系统和 libc | 终端为主 | 测扫描量和价格缓存 |
| [29 Claude Code Usage Monitor](#29-claude-code-usage-monitor) | 数值计算的原生依赖另算 | 终端为主 | 数值依赖与刷新分开 |
| [30 GenAI Prices](#30-genai-prices) | 价格表更新与版本控制 | 需宿主 | 测离线价目表和匹配成本 |
| [31 Cline](#31-cline) | 桌面扩展宿主与 webview bundle | 桌面 IDE | 不计入设备负载，只作下游客户端对照 |

上游的资源数字仅作边界说明。[Ferro Labs 的说明](https://github.com/ferro-labs/ai-gateway/blob/3d0a76c89b99f2a348b9515da1b5ed4e6903c190/README.md#L36)
给出基础内存 32 MB，[OpenCode Router 的说明](https://github.com/G-Aman/opencode-router/blob/9a8ee1430c823ab4793a5fc0596e82d04abe088c/README.md#L24)
称内存低于 13 MB，两者都没有本项目的整机 KVM 负载、测量口径和样本。
[LiteLLM 生产建议](https://docs.litellm.ai/docs/proxy/prod)以每 worker 4 GiB 作为压测起点，
不作为最低配置。后续统一执行[同负载测试矩阵](ai-dashboard.md#同负载测试矩阵)。

## 四平台授权与计量证据

**先区分三个问题。** 谁已登录，谁能查某一范围的额度，谁有权把请求发到指定上游。
同一个名字可能对应个人订阅、组织、开发者项目和多个工作区。订阅、开发者费用及设备观测分别看待。

### 个人订阅接入复核

下文历史评审按当时的设备独立条件记录。当前仅个人订阅允许使用配对电脑的原版官方客户端及 Orca。
[电脑会话版](ai-dashboard.md#电脑端个人会话)单独验收。开发者 API 仍需设备独立运行。
原评审时设备只提供官方入口。适配器须分别证明合法授权、设备独立回调、可查询范围、可调用范围和撤销路径。
不能用本机估价推算订阅余量。复核只查官方说明和本机实现，未登录个人账号、导入凭据或触发计费。

| 官方资料 | 可确认能力 | 仍缺证据与处理 |
| --- | --- | --- |
| [ChatGPT 开源应用授权](https://developers.openai.com/siwc/token-sharing-open-source)及[自托管虚拟机说明](https://developers.openai.com/siwc/token-sharing-open-source/self-hosted-vms) | 符合条件的开源应用可申请计划内 Responses 调用 | 自托管流程涉及从客户端传递注册凭据。本项目禁止接收其他机器的凭据，设备自行回调、额度和多账号切换未核准 |
| [Claude 合规说明](https://code.claude.com/docs/en/legal-and-compliance) | 个人计划 OAuth 受官方产品范围限制，第三方可按开发者接口申请 | 不提供第三方代转个人计划，开发者授权和用量查询分别核实 |
| [Antigravity 官方答疑](https://antigravity.google/docs/faq/) | 说明官方客户端登录和使用途径 | 未取得第三方通用网关使用个人计划的依据，Gemini 开发者项目单列 |
| [Grok Build 授权说明](https://docs.grok.com/build/agents-window/security/oauth-applications) | 授权应用面向特定合作伙伴，权限范围有限 | 尚无本项目获批、额度查询及推理转发的完整证据，xAI 团队接口单列 |

### 平台能力对照

| 平台 | 账号与订阅可见范围 | 开发者查询与调用 | 设备端结论 |
| --- | --- | --- | --- |
| ChatGPT、Codex | [官方开放授权](https://developers.openai.com/siwc/token-sharing-open-source)区分身份和计划调用范围。[Codex App Server](https://learn.chatgpt.com/docs/app-server)提供 `account/rateLimits/read` 与变更通知 | [Responses 计划调用](https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference)有专属约束。[组织费用](https://developers.openai.com/api/reference/resources/admin/subresources/organization/subresources/usage/methods/costs)使用独立管理授权 | 有条件候选。要分别验证设备授权、可读窗口、可用模型与调用范围 |
| Claude、Claude Code | [官方条款](https://code.claude.com/docs/en/legal-and-compliance)限制第三方应用提供 Claude.ai 登录及代转用户订阅。[状态栏](https://code.claude.com/docs/en/statusline)可在符合条件的官方会话中给出五小时、七日等窗口 | [Messages](https://platform.claude.com/docs/en/api/messages/create)与[组织用量、费用](https://platform.claude.com/docs/en/manage-claude/usage-cost-analytics-api)权限分离 | 个人订阅代转不纳入。官方客户端超出整机预算。优先核实获授权的开发者数据 |
| Antigravity、Gemini | [官方 FAQ](https://antigravity.google/docs/faq/)限制在官方运行环境外直接使用 Antigravity 权益及凭据。[官方 CLI 状态栏](https://antigravity.google/docs/cli/statusline/)按配额桶报告余量和重置 | [Gemini API](https://ai.google.dev/gemini-api/docs/api-key)使用单独的项目授权。[限流](https://ai.google.dev/gemini-api/docs/rate-limits)按项目计算 | 不将 Google 登录或 Gemini 项目配额当作 Antigravity 授权。设备上的官方运行环境待验 |
| Grok、Grok Build | [订阅用量](https://docs.grok.com/build/agents-window/help/models-and-usage/usage-limits)可在官方界面查看。[终端状态行](https://docs.grok.com/build/features/status-line)展示上下文和当前进程费用 | [Grok 及 API 分开计费](https://docs.grok.com/developers/faq/accounts)。[管理接口](https://docs.grok.com/developers/management-api-guide.md)可按团队汇总费用或 Token | 未确认通用第三方订阅登录或全账号余量读取契约。允许的团队用量和调用分列 |

### 影响设备独立运行的限制

1. **ChatGPT 授权回调。** [注册说明](https://developers.openai.com/siwc/token-sharing-open-source/sign-in)
   要求回环监听。电脑浏览器的回环地址指向该电脑。
   [远程主机说明](https://developers.openai.com/siwc/token-sharing-open-source/self-hosted-vms)
   中的凭据迁移不符合本项目要求。[Codex 设备码](https://learn.chatgpt.com/docs/auth)
   属于另一种官方客户端流程，不推定任意网关可使用。
   [官方 Linux 发行物](https://github.com/openai/codex/releases/tag/rust-v0.179.0)
   中未见 armhf 原生包。须有可在设备完成的授权闭环，才可标记为可直接登录。
2. **ChatGPT 计划调用。** 授权适用的公开接口为 `/v1/responses`，要求流式及不保存。
   [预览限制](https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations)
   对历史引用和工具另有限制。成功登录不能推导出 Chat Completions 访问权、组织账单权限、
   所有模型可用或可转供其他用户。计划用量共享时不能把多个本地登记的额度相加。
3. **Claude。** [安装要求](https://code.claude.com/docs/en/setup)列出至少 4 GB RAM 和 x64 或 ARM64，
   超过两款设备整机内存。官方状态栏要有符合条件的会话和响应才可能返回窗口。
   组织的 `/v1/organizations/analytics/usage` 与 `/v1/organizations/analytics/cost`
   需相应管理权限，个人 Console 账号未必可获取。不得为了查询余额默认索取组织全权密钥。
4. **Antigravity。** [安装脚本](https://antigravity.google/cli/install.sh)静态检查只见
   Linux amd64 和 arm64 分支。即使固件支持，也要验证官方授权、资源和
   [用量命令](https://antigravity.google/docs/cli/commands/usage/)可用性。
   Orca 的[账号说明](https://orca.dev/docs/agents/antigravity-accounts)指出本机 CLI 共用活动登录，
   切换后已有会话可能仍属于旧账号。不能把当前账号的读数复制给其他账号。
5. **Grok。** 团队费用及用量查询使用独立管理密钥和 `/v1/billing/teams/{team_id}/usage`。
   [推理调用](https://docs.grok.com/developers/rest-api-reference/inference/responses.md)
   使用调用权限。订阅剩余比例、编辑器上下文占用和团队费用分别展示。仅有官方入口时，
   允许用户打开官方页面，设备的订阅状态仍显示“未取得”。

### 表 05 平台覆盖

按该项目实际涉及的产品标注。客户表示管理该客户端，采集表示用量读取，日志表示分析记录，
计价表示按已知价格计算，均不推定可以转发。上游表示项目提供该模型家族的适配或明确接口，
转接表示仅有特定路径或兼容目标，条件表示须另配插件或供应商包。ChatGPT 与 OpenAI、
Grok 与 xAI 在一列内按角色区分，Google 的两条路径独立列出。

“Agent 参数”指 Google 提供的托管代理类型，不能推导出消费端账号登录。
“模型识别”只说明代码会处理相应模型名。“兼容候选”只表示有可配置传输路径，
需另证厂商允许、请求与返回等价。参见 [Gemini 的 OpenAI 兼容说明](https://ai.google.dev/gemini-api/docs/openai)
和 [Grok 开发者入口](https://docs.grok.com/developers/quickstart)。

| 编号与项目 | ChatGPT 或 OpenAI | Claude | Antigravity | Gemini API 或 CLI | Grok 或 xAI | 使用场景 |
| --- | --- | --- | --- | --- | --- | --- |
| [01 CC Switch](#01-cc-switch) | 客户 | 客户 | 客户 | 客户 | 客户 | 内置代理 |
| [02 Orca](#02-orca) | 客户 | 客户 | 客户 | 客户 | 客户 | 会话管理 |
| [03 Quosparr](#03-quosparr) | 采集 | 采集 | 采集 | 无独立 CLI | 采集 | Gemini 标签实际读取 Antigravity |
| [04 Quotio](#04-quotio) | 客户 | 客户 | 客户 | 客户 | 采集 | Grok 周窗和额外消费上限 |
| [05 Headroom](#05-headroom) | 客户 | 客户 | — | — | — | 命令行轮换 |
| [06 Tracker](#06-tracker) | 采集 | 采集 | 未列 | 项目检测 | 采集 | Gemini Key 与模型列表 |
| [07 CLIProxyAPI](#07-cliproxyapi) | 上游 | 上游 | 客户 | 上游 | 上游 | 模型与路由 |
| [08 Bifrost](#08-bifrost) | 上游 | 上游 | 未列 | 上游 | 上游 | 网关和核心 |
| [09 Inference Gateway](#09-inference-gateway) | 上游 | 上游 | 未列 | 上游 | 未列 | Groq 与 Grok 分开 |
| [10 LiteLLM](#10-litellm) | 上游 | 上游 | Agent 参数 | 上游 | 上游 | Google Interactions 非订阅登录 |
| [11 New API](#11-new-api) | 上游 | 上游 | 未列 | 上游 | 上游 | 渠道和令牌 |
| [12 Sub2API](#12-sub2api) | 上游 | 上游 | 客户 | 上游 | 上游 | 调度与费用 |
| [13 9Router](#13-9router) | 上游 | 上游 | 客户 | 上游 | 上游 | 组合策略 |
| [14 One API](#14-one-api) | 上游 | 上游 | 未列 | 上游 | 上游 | 渠道与用户 |
| [15 Portkey Gateway](#15-portkey-gateway) | 上游 | 上游 | 未列 | 上游 | 上游 | 策略与重试 |
| [16 Helicone AI Gateway](#16-helicone-ai-gateway) | 上游 | 上游 | 未列 | 上游 | 兼容候选 | 命名兼容目标，未见专用 xAI 枚举 |
| [17 Ferro Labs AI Gateway](#17-ferro-labs-ai-gateway) | 上游 | 上游 | 未列 | 上游 | 上游 | 策略和监控 |
| [18 Claude Code Router](#18-claude-code-router) | 上游 | 上游 | 未列 | 上游 | 客户 | Grok 本地账号与网关预设分列 |
| [19 OpenCode Router](#19-opencode-router) | 转接 | 转接 | 未列 | 模型识别 | 模型识别 | 仅按 OpenCode 可用目录转接 |
| [20 Nano LLM Proxy](#20-nano-llm-proxy) | 转接 | 上游 | 未列 | 兼容候选 | 上游 | xAI 有独立预设，Gemini 需兼容路径 |
| [21 Any-LLM](#21-any-llm) | 上游 | 上游 | 未列 | 上游 | 上游 | 模型调用 |
| [22 Pydantic AI](#22-pydantic-ai) | 上游 | 上游 | 未列 | 上游 | 条件 | 按提供方安装对应 SDK |
| [23 Vercel AI SDK](#23-vercel-ai-sdk) | 上游 | 上游 | Agent 参数 | 上游 | 上游 | Google 插件预览类型 |
| [24 CloudWeGo Eino](#24-cloudwego-eino) | 条件 | 条件 | 未列 | 条件 | 兼容候选 | 需外部模型扩展与上游确认 |
| [25 Genkit](#25-genkit) | 条件 | 条件 | 未列 | 条件 | 条件 | 仅 Go 插件，其他语言另计 |
| [26 CodexBar](#26-codexbar) | 采集 | 采集 | 采集 | 采集 | 采集 | 额度来源 |
| [27 ccusage](#27-ccusage) | 日志 | 日志 | 日志 | 日志 | 日志 | 档案计价 |
| [28 Tokscale](#28-tokscale) | 日志 | 日志 | 日志 | 日志 | 日志 | 跨端统计 |
| [29 Claude Code Usage Monitor](#29-claude-code-usage-monitor) | — | 日志 | — | — | — | 趋势分析 |
| [30 GenAI Prices](#30-genai-prices) | 计价 | 计价 | — | 计价 | 计价 | 离线估价 |
| [31 Cline](#31-cline) | 客户 | 客户 | 未列 | 客户 | 客户 | 自身为客户端，OpenAI Compatible 档案可指向网关 |

### 表 06 登录与授权

下表列出可调查的身份入口。厂商已登录、项目 Key 验证通过、具备查账权限和可以代理调用须分别判定。
任何只支持桌面授权文件或其他主机上报的路径都不满足设备独立条件。
27 至 30 不承担登录。31 把密钥和令牌存在扩展宿主，只作用户已登录桌面的对照。

| 编号与项目 | 入口及前置条件 | 需要分别核实的权限 | 运行位置 |
| --- | --- | --- | --- |
| [01 CC Switch](#01-cc-switch) | CLI 登录卡、项目 Key | 客户端登录卡不代表独立授权 | 桌面环境 |
| [02 Orca](#02-orca) | 厂商 CLI、终端环境 | 按宿主、账号和工作区核实 | 依赖客户端 |
| [03 Quosparr](#03-quosparr) | 本地授权、部分浏览器登录 | 核对密钥环、CLI 和正式查询权限 | 依赖客户端 |
| [04 Quotio](#04-quotio) | 账号登记、代理协同 | 代理与官方账号不可共用权限 | 桌面环境 |
| [05 Headroom](#05-headroom) | 已有官方 CLI | 依赖已有 CLI | 依赖客户端 |
| [06 Tracker](#06-tracker) | 客户端来源、项目 Key | 区分 API Key 与既有会话 | 部分依赖客户端 |
| [07 CLIProxyAPI](#07-cliproxyapi) | API Key、项目内授权选项 | SIWC 绑定依赖已存在的 Codex 凭据 | 无头服务 |
| [08 Bifrost](#08-bifrost) | 供应商凭据 | 密钥与治理插件分开 | 库或无头服务 |
| [09 Inference Gateway](#09-inference-gateway) | 配置的厂商 Key | OIDC 须区分下游和上游 | 无头服务 |
| [10 LiteLLM](#10-litellm) | SDK 或代理凭据 | 虚拟密钥只授权代理 | 库或无头服务 |
| [11 New API](#11-new-api) | 渠道和调用令牌 | 渠道授权不等于用户订阅 | 无头服务 |
| [12 Sub2API](#12-sub2api) | 账号池及调用凭据 | 共享账号池用途须独立获准 | 附带数据服务 |
| [13 9Router](#13-9router) | 多来源和 Key | 逐个平台查官方登录契约 | Node 宿主 |
| [14 One API](#14-one-api) | 渠道凭据与令牌 | 下游令牌不提供个人订阅 | 无头服务 |
| [15 Portkey Gateway](#15-portkey-gateway) | 上游 Key、目标配置 | 核对开源和托管鉴权差异 | JS 宿主 |
| [16 Helicone AI Gateway](#16-helicone-ai-gateway) | 配置的厂商凭据 | 核对客户端与路由凭据 | 无头服务 |
| [17 Ferro Labs AI Gateway](#17-ferro-labs-ai-gateway) | 多目标和本机密钥 | 目标凭据与客户端 Key 分离 | 无头服务 |
| [18 Claude Code Router](#18-claude-code-router) | 供应商配置和密钥池 | 核对提供方适配和本地存储 | Node 宿主 |
| [19 OpenCode Router](#19-opencode-router) | 特定上游会话 | 限指定上游身份 | 无头服务 |
| [20 Nano LLM Proxy](#20-nano-llm-proxy) | 按提供方登记 Key | 管理、用户与上游三类凭据 | 无头服务 |
| [21 Any-LLM](#21-any-llm) | 按提供方创建客户端 | 上游 SDK 各自授权 | 依赖宿主 |
| [22 Pydantic AI](#22-pydantic-ai) | 按模型集成授权 | 按模型依赖各自授权 | 依赖宿主 |
| [23 Vercel AI SDK](#23-vercel-ai-sdk) | 独立提供方包 | 各 provider 包与宿主分别授权 | 依赖 JS 宿主 |
| [24 CloudWeGo Eino](#24-cloudwego-eino) | 模型扩展提供 | 授权由模型扩展提供 | 依赖 Go 宿主 |
| [25 Genkit](#25-genkit) | Go 模型插件 | 按模型插件及工具权限分离 | 依赖 Go 宿主 |
| [26 CodexBar](#26-codexbar) | 逐平台来源 | 按实际来源单独核实 | 特定来源需 CLI |
| [31 Cline](#31-cline) | 档案内 API Key、ChatGPT OAuth（openai-codex） | 桌面 OAuth 回调与续期由扩展完成，不代表设备可独立授权 | 桌面环境（VS Code 扩展宿主） |

#### 四种容易混淆的授权

| 授权方式 | 登录或授权能证明的事实 | 仍需核实 |
| --- | --- | --- |
| 浏览器官方登录 | 用户在服务商侧确认权限 | 回调是否能由设备完成，签发对象、授权范围、刷新和撤销是否适用 |
| 官方客户端的设备码 | 相应官方客户端支持该流程 | 是否允许在本机型运行，是否允许目标第三方独立使用 |
| 开发者 Key | 在特定项目和模型范围内调用 | 模型权限不含账单管理，轮换后旧密钥须停止使用 |
| 管理凭据 | 在获授权的组织或团队内查看报告 | 读取范围可能大于需要，需单列误用风险和撤销方式 |

[OpenAI 账号与会话说明](https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions)
区分注册、工作区、令牌续期和退出。只有官方允许的会话能复核续期。
硬编码回调、拷贝桌面凭据或非公开端点均不能作为平台兼容性验收依据。

### 表 07 多账号与隔离

对比账号、项目、令牌、模型实例和统计来源的实际分组单位。可查询多账号不代表请求在不同身份间有效隔离。

| 编号与项目 | 管理或选择对象 | 实际隔离边界 | 重点反例 |
| --- | --- | --- | --- |
| [01 CC Switch](#01-cc-switch) | 分客户端选择 | 官方卡不入故障队列 | 会话归属及全局设置混用 |
| [02 Orca](#02-orca) | 按宿主保存 | 账号隔离方式随 CLI 改变 | 多个 CLI 的目录交叉 |
| [03 Quosparr](#03-quosparr) | 平台切换 | 同账号多来源要去重 | 本机估价覆盖官方字段 |
| [04 Quotio](#04-quotio) | 管理多个账号 | 依托 07 的调度 | 前端代理重复持有凭据 |
| [05 Headroom](#05-headroom) | 多身份轮换 | 故障分类和冷却 | 把鉴权错误当作限额 |
| [06 Tracker](#06-tracker) | 分账号查询 | 查询建议不等于切流 | 失效样本覆盖最近成功 |
| [07 CLIProxyAPI](#07-cliproxyapi) | 按模型和凭据筛选 | 需证组外不可达 | 自动切换扩大数据去向 |
| [08 Bifrost](#08-bifrost) | 多密钥和目标 | 需分显式与推断 | 推断候选意外跨组 |
| [09 Inference Gateway](#09-inference-gateway) | 部署池 | 轮询只限部分入口 | 原生代理绕开模型范围 |
| [10 LiteLLM](#10-litellm) | 多部署与分组 | 虚拟密钥及代理管理需独立授权 | 多层重试重复计费 |
| [11 New API](#11-new-api) | 多渠道和分组 | 自动跨组有条件 | 自动跨组扩大权限 |
| [12 Sub2API](#12-sub2api) | 账号和调度组 | 重试与临时禁用 | 重试后账号归属错误 |
| [13 9Router](#13-9router) | 模型组合与账号 | 自动回退可能换价格 | 隐式更换资费 |
| [14 One API](#14-one-api) | 指定或分配渠道 | 指定渠道单独处理 | 未列举错误仍可能重试 |
| [15 Portkey Gateway](#15-portkey-gateway) | 组合目标 | 不能以组名代替授权 | 开源与托管边界混用 |
| [16 Helicone AI Gateway](#16-helicone-ai-gateway) | 映射和均衡 | 核对默认重试 | 缓存跨账号复用 |
| [17 Ferro Labs AI Gateway](#17-ferro-labs-ai-gateway) | 策略和目标 | 重试与回退分开 | 观测输出意外含原文 |
| [18 Claude Code Router](#18-claude-code-router) | 池与回退模型 | 核对规则改写 | 第三方插件改写输入 |
| [19 OpenCode Router](#19-opencode-router) | 备用模型 | 限于备用模型 | 模型回退被当成授权切号 |
| [20 Nano LLM Proxy](#20-nano-llm-proxy) | 每提供方独立池 | 日轮换和优先不同 | 本机日限额与上游不一致 |
| [21 Any-LLM](#21-any-llm) | 独立实例 | 无设备账号管理 | 工厂支持不代表全部模型支持 |
| [22 Pydantic AI](#22-pydantic-ai) | 顺序回退 | 按异常条件 | 部分输出后转发导致重复 |
| [23 Vercel AI SDK](#23-vercel-ai-sdk) | 注册表 | 命名空间不等于隔离 | 路由与浏览器权限混淆 |
| [24 CloudWeGo Eino](#24-cloudwego-eino) | 宿主配置 | 回退由模型包装控制 | 主动取消引发后备请求 |
| [25 Genkit](#25-genkit) | 宿主登记模型 | 模型选择与工具分开 | 意外在本机执行工具 |
| [26 CodexBar](#26-codexbar) | 多来源展示 | 状态选择非请求队列 | 读取了其他登录上下文 |
| [27 ccusage](#27-ccusage) | 按来源区分 | 不调度账号 | 持有含原文的客户端档案 |
| [28 Tokscale](#28-tokscale) | 按来源归集 | 不调度账号 | 价格缓存不新鲜、记录外发 |
| [29 Claude Code Usage Monitor](#29-claude-code-usage-monitor) | 会话窗口 | 不调度账号 | 把预测当成强制限额 |
| [30 GenAI Prices](#30-genai-prices) | 按提供方匹配 | 不调度账号 | 旧价格或错误别名 |
| [31 Cline](#31-cline) | 分供应商档案选择 | 单档案单凭据，不调度账号池 | 多工作区共用全局密钥，自动批准扩大凭据使用面 |

### 表 08 额度和重置

只把厂商返回且可归属的重置时刻作为官方重置。日上限、冷却计时、设备预算及预测分列。
下表覆盖账号工具、网关和计量项目。21 至 25 及 31 的基本职责是模型调用，不作为独立额度来源。

| 编号与项目 | 额度或限速证据 | 重置和余额可解释范围 | 读数前提 |
| --- | --- | --- | --- |
| [01 CC Switch](#01-cc-switch) | 订阅卡与余额模板 | 订阅模板或项目余额 | CLI 登录卡、项目 Key |
| [02 Orca](#02-orca) | 窗口、信用点、重置 | 按厂商和 CLI 版本 | 厂商 CLI、终端环境 |
| [03 Quosparr](#03-quosparr) | 模型桶、重置与周估算 | 部分平台按模型桶 | 本地授权、部分浏览器登录 |
| [04 Quotio](#04-quotio) | Grok 周余量与额外消费上限 | 需要有效周结束点，留意缺失百分比 | 账号登记、代理协同 |
| [05 Headroom](#05-headroom) | 双平台上限与可用性 | Claude 与 Codex 环境 | 已有官方 CLI |
| [06 Tracker](#06-tracker) | 按提供方查询 | Gemini 只确认项目可用性，不能推出订阅窗口 | 客户端来源、项目 Key |
| [07 CLIProxyAPI](#07-cliproxyapi) | 冷却、插件额度 | 插件和渠道逐项核实 | API Key、项目内授权选项 |
| [08 Bifrost](#08-bifrost) | 治理预算，非订阅 | 按治理规则重置 | 供应商凭据 |
| [09 Inference Gateway](#09-inference-gateway) | 无订阅读数证据 | 仅请求侧观测 | 配置的厂商 Key |
| [10 LiteLLM](#10-litellm) | 预算和限流 | 预算周期与服务范围 | SDK 或代理凭据 |
| [11 New API](#11-new-api) | 渠道余额与配额 | 用户或渠道范围 | 渠道和调用令牌 |
| [12 Sub2API](#12-sub2api) | 五小时、共享模型组及 Grok 被动快照 | 按返回窗口或响应头，另列本地统计 | 账号池及调用凭据 |
| [13 9Router](#13-9router) | 部分来源有配额 | 需核验非公开来源 | 多来源和 Key |
| [14 One API](#14-one-api) | 用户配额、渠道状态 | 内部额度或渠道侧查询 | 渠道凭据与令牌 |
| [15 Portkey Gateway](#15-portkey-gateway) | 可注入预算校验、Redis 令牌桶 | 本机限流窗口，不提供官方订阅剩余量 | 上游 Key、目标配置 |
| [16 Helicone AI Gateway](#16-helicone-ai-gateway) | 路由限速 | 仅见速率策略 | 配置的厂商凭据 |
| [17 Ferro Labs AI Gateway](#17-ferro-labs-ai-gateway) | 成本策略、限流 | 策略层价格和预算 | 多目标和本机密钥 |
| [18 Claude Code Router](#18-claude-code-router) | Codex 主次窗口、Claude 与 Grok 映射 | 按厂商返回时间，区别本机统计重置 | 需本机已有的获准账号数据 |
| [19 OpenCode Router](#19-opencode-router) | 本地限流 | 仅本地或上游限流 | 特定上游会话 |
| [20 Nano LLM Proxy](#20-nano-llm-proxy) | 每把密钥本机日上限 | 本地午夜按日恢复 | 按提供方登记 Key |
| [26 CodexBar](#26-codexbar) | 多个时间窗、余额 | 按来源和客户端复核 | 逐平台来源 |
| [27 ccusage](#27-ccusage) | 只见记录 | 不提供实时窗口 | 读取本地记录 |
| [28 Tokscale](#28-tokscale) | 仅本地数据 | 不提供实时窗口 | 读取本地记录 |
| [29 Claude Code Usage Monitor](#29-claude-code-usage-monitor) | 速度与预测 | 基于记录的推算 | 读取 Claude 记录 |
| [30 GenAI Prices](#30-genai-prices) | 无账户读数 | 价格表没有授权范围 | 输入用量和价格数据 |

### 表 09 Token 与费用

观察和计费必须有来源。同一条逻辑请求的多次尝试、缓存读写、推理量和不同价格时段不能一概相加。
“支持估价”不保证所有模型有价。

| 编号与项目 | 数据来源或留存 | 费用可见范围 | 需要复核的处理 |
| --- | --- | --- | --- |
| [01 CC Switch](#01-cc-switch) | 代理、会话 | 支持估价 | 看切换与统计的归属 |
| [02 Orca](#02-orca) | 会话、客户端 | 按来源估价 | 核对限额证据及在途归属 |
| [03 Quosparr](#03-quosparr) | 会话记录 | 等价估价 | 对照窗口分组和过期显示 |
| [04 Quotio](#04-quotio) | Grok 周窗、ClawRouter 账本 | 限特定接口，按微单位读取实际费用 | 对照管理面与网关的分工 |
| [05 Headroom](#05-headroom) | 读取既有状态 | 非账单 | 比较拒绝切号的情况 |
| [06 Tracker](#06-tracker) | SQLite、Grok 使用记录 | 十亿 ticks 兑 1 USD，零值和缺失均可能为空 | 复核失败后是否保留旧值 |
| [07 CLIProxyAPI](#07-cliproxyapi) | 内存队列 | 需价格来源 | 优先核对 ARM32 与硬隔离 |
| [08 Bifrost](#08-bifrost) | 插件、遥测 | 依组件 | 分开评估核心及 HTTP 服务 |
| [09 Inference Gateway](#09-inference-gateway) | 请求指标 | 局部估价 | 先核对协议边界与资源 |
| [10 LiteLLM](#10-litellm) | 服务与数据库 | 支持估价 | 比较路由语义及计价维度 |
| [11 New API](#11-new-api) | 账本、调用记录 | 计费规则 | 评估管理粒度和组内隔离 |
| [12 Sub2API](#12-sub2api) | 持久账本 | 费用统计 | 比较失败分类和时间预算 |
| [13 9Router](#13-9router) | 本地数据库 | 提供方与模型单价估价，缺价或异常可能记零 | 先复核跨费用策略 |
| [14 One API](#14-one-api) | 渠道和日志 | 额度折算 | 作为旧版渠道语义基线 |
| [15 Portkey Gateway](#15-portkey-gateway) | HTTP 观测 | 可注入价格参数，未证本机账本 | 复核原生入口和可取消性 |
| [16 Helicone AI Gateway](#16-helicone-ai-gateway) | 请求限速及可观测记录 | 当前路由和限速实现未列独立账单金额 | 单独复核许可与交叉构建 |
| [17 Ferro Labs AI Gateway](#17-ferro-labs-ai-gateway) | 指标、追踪 | 支持估价 | 对照同组优先级与用户锁定 |
| [18 Claude Code Router](#18-claude-code-router) | 请求记录 | 显式金额优先，否则尝试估价 | 复核协议转换及传递依赖 |
| [19 OpenCode Router](#19-opencode-router) | 请求指标 | 部分响应为近似 Token，不能据此对账 | 仅验证 ARM32 和协议边界 |
| [20 Nano LLM Proxy](#20-nano-llm-proxy) | SQLite 报表 | 概览无账单金额，缓存读取包含在输入内 | 验证每日切换与授权相容性 |
| [21 Any-LLM](#21-any-llm) | 返回用量 | 返回用量不等于已完成计费 | 比较目标格式与可用供应商 |
| [22 Pydantic AI](#22-pydantic-ai) | 模型返回与追踪 | 价格库依赖 | 区分请求错误与输出校验 |
| [23 Vercel AI SDK](#23-vercel-ai-sdk) | 模型返回 | 按提供方核对 | 验证客户端取消与调用边界 |
| [24 CloudWeGo Eino](#24-cloudwego-eino) | 宿主回调 | 模型回调不提供统一价目 | 复核主动取消与部分输出 |
| [25 Genkit](#25-genkit) | 模型响应与追踪 | 按插件核实 | 只比较已启用的模型路径 |
| [26 CodexBar](#26-codexbar) | 逐来源读取 | 按平台估价 | 核实每个服务商的数据来源 |
| [27 ccusage](#27-ccusage) | 多来源历史 | 记录或估算 | 借鉴计价缺失和去重语义 |
| [28 Tokscale](#28-tokscale) | 会话及价格缓存 | 多来源查价 | 核对别名与来源混淆 |
| [29 Claude Code Usage Monitor](#29-claude-code-usage-monitor) | 本机会话 | 仅预测参考 | 检查零样本与窗口边界 |
| [30 GenAI Prices](#30-genai-prices) | 不代采 | 条件及分层计价 | 优先验证不含原文的估价 |
| [31 Cline](#31-cline) | 响应 usage 按任务累加，单价取自随包 ModelInfo | 任务内 Token 与美元估价 | 未知模型缺价按 0 计，客户端 $0 不是免费证据 |

#### 同一请求的四种口径

假设一次逻辑请求被明确拒绝一次，随后由允许的备用项目完成。第二次尝试报告输入 1,000 Token，
其中 400 为已包含的缓存读取，输出 200。若假设每百万普通输入、缓存读取和输出分别为 2、0.5、8 USD，
则第二次的估价为 `(600 × 2 + 400 × 0.5 + 200 × 8) / 1,000,000 = 0.003 USD`。

| 口径 | 这组样例可以确认的结果 | 不能确认的部分 |
| --- | --- | --- |
| 客户端 | 1 次请求、1 次完成 | 不能据此认定只有一次上游尝试 |
| 网关 | 2 次尝试，分别归属不同项目 | 未返回用量的第一项不得填零 |
| 价格库 | 第二项估价 0.003 USD | 没有计费依据时整次费用仍不完整 |
| 厂商 | 只有到账单周期和权限匹配时才能对账 | 不据此计算订阅窗口余量 |

数字为合成算例，未采用真实模型单价或用户数据。核对 07、11、27、28、30 时，
分别关注队列丢失、渠道归属、记录与重算选择、模型别名和条件价格。

### CC Switch 与 Orca 应当借鉴哪些行为

| 来源 | 参考行为 | 在 AI Dashboard 的验收问题 |
| --- | --- | --- |
| [CC Switch 切换](https://github.com/farion1231/cc-switch/blob/main/docs/user-manual/zh/2-providers/2.2-switch.md) | 区分查看的模式和实际生效的目标 | 打开备用账号详情会不会改变下一次请求？能否不改客户端配置完成切换？ |
| [CC Switch 故障转移](https://github.com/farion1231/cc-switch/blob/main/docs/user-manual/zh/4-proxy/4.3-failover.md) | 优先队列、健康状态、冷却、恢复，官方账号不进故障队列 | 组内全部失败后会不会越组？手动锁定能否阻止底层再次切换？ |
| [CC Switch 额度查询](https://github.com/farion1231/cc-switch/blob/main/docs/user-manual/zh/2-providers/2.5-usage-query.md)与[统计](https://github.com/farion1231/cc-switch/blob/main/docs/user-manual/zh/4-proxy/4.4-usage.md) | 区分订阅、余额和按模型估算的费用 | 排除读其他应用登录文件、桌面日志导入和任意查询脚本后，设备能独立获得哪些字段？ |
| [Orca 账号切换](https://orca.dev/docs/agents/codex-hot-swap) | 展示活动账号，区分新请求与已运行会话的归属 | 更换默认账号后，正在生成的回复和统计能否继续归于原账号？ |
| [Orca 额度跟踪](https://orca.dev/docs/agents/usage-tracking) | 逐窗口显示、临界项优先、单项刷新、80% 提醒及重置倒计时 | 不同单位能否分开展示？只有预警能否保持现有路由？ |
| [Orca Antigravity](https://orca.dev/docs/agents/antigravity-accounts) | 同机仅有一个当前登录 | 能否把旧读数、当前账号、不可查询的非活动账号区分开？ |

不纳入 IDE、终端编排、改写桌面工具配置、自动接管外部会话、代用户购买余额或消耗重置权益。
[CC Switch 构建清单](https://github.com/farion1231/cc-switch/blob/v4.0.59/src-tauri/Cargo.toml)
包含 Tauri 和 SQLite。[Orca 清单](https://github.com/stablyai/orca/blob/v1.4.316/package.json)
包含 Electron 和原生终端依赖。两者提供使用体验参考，未确认可独立复用的 NanoKVM 面板组件。

## 网关能力与限制

此处区分**入口协议**和**可访问的上游**。支持调用某家模型不意味着接受该厂商全部原生请求。
每种组合都需逐项核实流式终态、取消、工具参数及计量。未列出的能力均属未确认。

| 候选 | 已有入口及路由依据 | 用量及管理 | 关键缺口、取舍与复评条件 |
| --- | --- | --- | --- |
| [CLIProxyAPI](https://github.com/router-for-me/CLIProxyAPI/tree/v8.1.32) | OpenAI、Claude、Gemini 格式及 xAI 上游，优先级、依序选择和轮询 | [v8 管理接口](https://help.router-for.me/management/apiv8)提供配置、冷却和用量队列 | 必须验证 ARMv7、关闭未授权账号通道、流中断和跨组边界。管理面含超出业务所需的高权限动作 |
| [Bifrost](https://github.com/maximhq/bifrost) | OpenAI 兼容、多供应商、回退及负载均衡 | 虚拟密钥、预算、日志按版本和组件核实 | [Go 核心库](https://pkg.go.dev/github.com/maximhq/bifrost/core)与完整服务分开评价。不能将管理界面、鉴权、所有原生入口算入核心库 |
| [Inference Gateway](https://github.com/inference-gateway/inference-gateway/tree/v0.71.3) | Chat Completions 多上游。Messages 限 Anthropic，Responses 限 OpenAI | 支持指标、OIDC 和 TLS | 有 V7 资产。模型池轮询只覆盖部分请求。原生透传与模型准入存在冲突，内置注册表未列 xAI，模型池仅轮询 |
| [LiteLLM Router](https://docs.litellm.ai/docs/routing) | 多部署、重试、冷却、回退 | [代理虚拟密钥](https://docs.litellm.ai/docs/proxy/virtual_keys)涉及数据库 | [生产建议](https://docs.litellm.ai/docs/proxy/prod)从每 worker 4 GiB 起测，并非最低内存。完整代理只作对照，库另核 ABI 和依赖 |
| [New API](https://github.com/QuantumNous/new-api) | OpenAI、Claude、Gemini 兼容入口、渠道路由 | 访问控制、消耗统计、成本核算 | 有[SQLite 依赖](https://github.com/QuantumNous/new-api/blob/v1.0.0-rc.53/go.mod)，单机仍须测数据库增长、管理权限和发行许可。缺目标机证据 |
| [Sub2API](https://github.com/Wei-Shaw/sub2api/tree/v0.2.30) | 多账号、网关调度 | 管理台和计量 | [上游部署要求](https://github.com/Wei-Shaw/sub2api/blob/v0.2.30/README.md)含 PostgreSQL 15+、Redis 7+，须合并计算所有进程。不能通过外置二者满足预算 |
| [9Router](https://github.com/decolua/9router/tree/v0.5.35) | 多账号、统一调用及回退 | Web 面板 | 需核对运行时、依赖安装行为、原生 SQLite 可用性和各订阅授权。无法禁止隐式外联或额外下载时排除 |
| [HAProxy](https://docs.haproxy.org/3.0/configuration.html) | HTTP 流量转发与后端可用性 | 连接与请求级统计 | [Debian armhf 包](https://packages.debian.org/trixie/armhf/haproxy)可评估原生传输开销。单独使用不能完成模型协议转换、订阅授权或 Token 计量 |

### 表 10 协议入口

比较**入站接口**。Chat 和 Responses 为 OpenAI，Messages 为 Anthropic，Gemini 指原生 generateContent。
仅列网关、明确带代理的前端、可嵌入库和下游客户端对照。仅作为客户端调用上游的库和客户端统一标“适配”。
各行的“原生”只确认相应入口，完整转换和流式行为须看下一表。

| 编号与项目 | Chat | Responses | Messages | Gemini | 适用条件 |
| --- | --- | --- | --- | --- | --- |
| [01 CC Switch](#01-cc-switch) | 原生 | 原生 | 原生 | 条件 | 桌面路由启用后才受理 |
| [04 Quotio](#04-quotio) | 条件 | 条件 | 条件 | 条件 | 依托 07，前端不独立转发 |
| [07 CLIProxyAPI](#07-cliproxyapi) | 原生 | 原生 | 原生 | 原生 | v1 和 v1beta 路由独立登记 |
| [08 Bifrost](#08-bifrost) | 原生 | 条件 | 条件 | 条件 | HTTP 层与核心库分开判断 |
| [09 Inference Gateway](#09-inference-gateway) | 原生 | 条件 | 条件 | 适配 | 分别限制到指定上游，透传有条件 |
| [10 LiteLLM](#10-litellm) | 原生 | 原生 | 条件 | 条件 | 按 Proxy 版本及提供方核实 |
| [11 New API](#11-new-api) | 原生 | 条件 | 原生 | 原生 | 含插件入口，Messages 计数路由已注释 |
| [12 Sub2API](#12-sub2api) | 原生 | 原生 | 原生 | 条件 | 账号类型、模型池和通道影响结果 |
| [13 9Router](#13-9router) | 原生 | 原生 | 原生 | 条件 | 按网关路由和供应商组合判断 |
| [14 One API](#14-one-api) | 原生 | 无 | 无 | 无 | 固定版本的中转表未注册这三个推理入口 |
| [15 Portkey Gateway](#15-portkey-gateway) | 原生 | 原生 | 原生 | 转接 | 仅见通用代理，未注册原生 Gemini 路径 |
| [16 Helicone AI Gateway](#16-helicone-ai-gateway) | 原生 | 无 | 无 | 无 | 入站枚举只有 Chat，Messages 为上游映射 |
| [17 Ferro Labs AI Gateway](#17-ferro-labs-ai-gateway) | 原生 | 条件 | 转接 | 无 | 通用 v1 透传有条件，未注册 v1beta 原生路由 |
| [18 Claude Code Router](#18-claude-code-router) | 原生 | 条件 | 条件 | 条件 | 改写、后备模型和实际网关依赖均需匹配 |
| [19 OpenCode Router](#19-opencode-router) | 原生 | 原生 | 原生 | 无 | 客户端协议限三个入口，Gemini 名称仅作模型识别 |
| [20 Nano LLM Proxy](#20-nano-llm-proxy) | 原生 | 条件 | 原生 | 无 | 路由仅三类，Responses 限部分 zen 模型 |
| [21 Any-LLM](#21-any-llm) | 适配 | 适配 | 适配 | 适配 | 客户端能力，不提供通用入站服务 |
| [22 Pydantic AI](#22-pydantic-ai) | 适配 | 适配 | 适配 | 适配 | 需要匹配的提供方及宿主 |
| [23 Vercel AI SDK](#23-vercel-ai-sdk) | 适配 | 适配 | 适配 | 适配 | 注册语言模型与 HTTP 服务分开 |
| [24 CloudWeGo Eino](#24-cloudwego-eino) | 适配 | 适配 | 适配 | 适配 | 通过相应扩展调用上游 |
| [25 Genkit](#25-genkit) | 适配 | 适配 | 适配 | 适配 | 按 Go 子模块及插件能力复核 |
| [31 Cline](#31-cline) | 适配 | 适配 | 适配 | 适配 | 四类协议均由客户端原生发起；按客户端口径记为适配，不提供入站服务 |

### 表 11 高级请求能力

工具栏记录能否传递或表达工具请求，不授权在设备执行。多模态指至少一种文本外输入。
上下文以跨请求历史、服务端引用和账号边界为核对重点。

| 编号与项目 | 流式 | 工具 | 多模态 | 上下文 | 重点限制 |
| --- | --- | --- | --- | --- | --- |
| [01 CC Switch](#01-cc-switch) | 条件 | 条件 | 条件 | 条件 | 不同 CLI 的工具、模型别名和会话延续分别核实 |
| [04 Quotio](#04-quotio) | 条件 | 条件 | 条件 | 条件 | 全部继承实际安装的代理版本 |
| [07 CLIProxyAPI](#07-cliproxyapi) | 原生 | 条件 | 条件 | 条件 | 需验证工具事件顺序和首段后中断 |
| [08 Bifrost](#08-bifrost) | 原生 | 条件 | 条件 | 条件 | 推断链和显式目标的错误分类有别 |
| [09 Inference Gateway](#09-inference-gateway) | 原生 | 原生 | 原生 | 条件 | 已核图像生成、编辑入口，具体模型输入另验 |
| [10 LiteLLM](#10-litellm) | 原生 | 条件 | 条件 | 条件 | SDK 及代理均可能参与重试 |
| [11 New API](#11-new-api) | 原生 | 条件 | 条件 | 条件 | 检查通道特有参数与插件限制 |
| [12 Sub2API](#12-sub2api) | 原生 | 条件 | 条件 | 条件 | HTTP 和 WebSocket 分开审查 |
| [13 9Router](#13-9router) | 原生 | 条件 | 条件 | 条件 | 空流识别与已产生副作用分开验证 |
| [14 One API](#14-one-api) | 原生 | 条件 | 条件 | 条件 | 图像 URL 和多条消息受所选目标能力限制 |
| [15 Portkey Gateway](#15-portkey-gateway) | 原生 | 条件 | 条件 | 条件 | 重试次数与状态码列表需核对 |
| [16 Helicone AI Gateway](#16-helicone-ai-gateway) | 原生 | 条件 | 条件 | 条件 | Bedrock 映射支持工具、部分图像及消息序列 |
| [17 Ferro Labs AI Gateway](#17-ferro-labs-ai-gateway) | 原生 | 条件 | 条件 | 条件 | 透传和跨模型路由有不同能力 |
| [18 Claude Code Router](#18-claude-code-router) | 原生 | 条件 | 条件 | 条件 | 工具严格参数、改写前后上下文重点核对 |
| [19 OpenCode Router](#19-opencode-router) | 原生 | 条件 | 条件 | 条件 | 可转图像与多轮输入，服务端历史续接未获证实 |
| [20 Nano LLM Proxy](#20-nano-llm-proxy) | 原生 | 条件 | 条件 | 条件 | 原生和转换时分别检查使用量 |
| [21 Any-LLM](#21-any-llm) | 原生 | 条件 | 条件 | 条件 | 供应商的分块转换可能缺少原始字段 |
| [22 Pydantic AI](#22-pydantic-ai) | 原生 | 条件 | 条件 | 条件 | 校验失败与流输出后的错误不同 |
| [23 Vercel AI SDK](#23-vercel-ai-sdk) | 原生 | 原生 | 条件 | 条件 | 调用和流由提供方中间件处理 |
| [24 CloudWeGo Eino](#24-cloudwego-eino) | 原生 | 条件 | 条件 | 条件 | 主动取消与包含部分消息的异常可区分 |
| [25 Genkit](#25-genkit) | 原生 | 原生 | 条件 | 条件 | 需要禁止不在授权内的工具执行 |
| [31 Cline](#31-cline) | 原生 | 条件 | 条件 | 条件 | 作为客户端核对发起能力；工具、图片与缓存支持随供应商档案变化 |

### 表 12 手动与自动切换

“手动”考察能否明确指定当前对象，“自动”包含条件式切换或回退。
“分摊”指多个健康目标间分发。最后一栏注明冷却作用于查询、身份或实际请求。
纯统计与价格项目不比较转发行为。

分摊一列区分正常流量轮询、余量选优和故障时换账号。冷却以**是否影响下一次独立请求**为判据。
请求内退避、仅本次生成跳过、只暂停额度读取、后台健康筛选均不等于跨请求冷却。
企业版另列，不记入开源版现成功能。宿主提供回调时只确认回调存在。

| 编号与项目 | 手动 | 自动 | 分摊 | 冷却 | 边界与复核 |
| --- | --- | --- | --- | --- | --- |
| [01 CC Switch](#01-cc-switch) | 原生 | 原生 | 条件 | 原生 | 官方卡排除，客户端模式决定队列 |
| [02 Orca](#02-orca) | 原生 | 条件 | 非轮询 | 条件 | 已确认触限才选下一身份，不按正常流量分配 |
| [03 Quosparr](#03-quosparr) | 条件 | 未列 | — | 仅查询 | 手动切换需确认，限流退避只管额度读取 |
| [04 Quotio](#04-quotio) | 条件 | 条件 | 条件 | 条件 | 不能与 07 重复计入独立方案 |
| [05 Headroom](#05-headroom) | 条件 | 条件 | 按余量选优 | 原生 | 按命令选择有可用证据的账号，不保证均摊 |
| [06 Tracker](#06-tracker) | — | — | — | 原生 | 对查询退避，不等于流量切换 |
| [07 CLIProxyAPI](#07-cliproxyapi) | 条件 | 原生 | 原生 | 原生 | 依序、轮询和权重模式分别验证 |
| [08 Bifrost](#08-bifrost) | 条件 | 原生 | 原生 | 企业版 | 跨请求动态冷却见企业熔断器，核心回退另计 |
| [09 Inference Gateway](#09-inference-gateway) | 条件 | 无 | 原生 | 无 | 限定内置模型池，按请求轮询，无失败转移或停用计时 |
| [10 LiteLLM](#10-litellm) | 条件 | 原生 | 原生 | 原生 | 同组部署和跨组回退分别审核 |
| [11 New API](#11-new-api) | 原生 | 原生 | 条件 | 条件 | 自动分组存在跨组路径 |
| [12 Sub2API](#12-sub2api) | 条件 | 原生 | 条件 | 原生 | 先区分同账号重试与切换 |
| [13 9Router](#13-9router) | 条件 | 原生 | 条件 | 条件 | 禁用未经确认的价格层回退 |
| [14 One API](#14-one-api) | 原生 | 原生 | 条件 | 条件 | 指定渠道后停止重试 |
| [15 Portkey Gateway](#15-portkey-gateway) | 条件 | 原生 | 原生 | 请求内退避 | 按响应头等待，未见候选跨请求停用 |
| [16 Helicone AI Gateway](#16-helicone-ai-gateway) | 条件 | 条件 | 原生 | 请求内退避 | 指数或固定延迟，限流补充周期另计 |
| [17 Ferro Labs AI Gateway](#17-ferro-labs-ai-gateway) | 原生 | 原生 | 原生 | 原生 | 按目标保存恢复时刻，选择时跳过冷却中目标 |
| [18 Claude Code Router](#18-claude-code-router) | 条件 | 原生 | 条件 | 条件 | 凭据池和有序回退可能同时触发 |
| [19 OpenCode Router](#19-opencode-router) | 条件 | 条件 | 非轮询 | 健康筛选 | 默认按序选择，后台探测更新候选，不保证当前请求改发 |
| [20 Nano LLM Proxy](#20-nano-llm-proxy) | 条件 | 原生 | 原生 | 原生 | 提供方内按优先、日轮换或最近使用选 Key |
| [21 Any-LLM](#21-any-llm) | 适配 | 适配 | 适配 | 适配 | 供应商重试与多目标调度分开 |
| [22 Pydantic AI](#22-pydantic-ai) | 适配 | 原生 | 非轮询 | 适配 | 请求内按候选顺序尝试，无独立持久冷却证据 |
| [23 Vercel AI SDK](#23-vercel-ai-sdk) | 适配 | 适配 | 适配 | 请求内退避 | Gateway 后备顺序由网关执行，不能算本地调度 |
| [24 CloudWeGo Eino](#24-cloudwego-eino) | 适配 | 条件 | 适配 | 适配 | GetFailoverModel 由调用方返回候选 |
| [25 Genkit](#25-genkit) | 适配 | 条件 | 非轮询 | 仅本次生成 | 需启用 Go Fallback 中间件，新生成重新考虑候选 |
| [31 Cline](#31-cline) | 原生 | 无 | — | 未列 | 档案切换由用户在界面完成；未见跨档案自动切换与冷却接口 |

### 容易误判的行为

- **优先级不等于隔离。** [CLIProxyAPI 示例](https://github.com/router-for-me/CLIProxyAPI/blob/v8.1.32/config.example.yaml)
  默认轮询，允许额外重试轮次，前缀、会话亲和及冷却会影响选择。要测试未带前缀、
  同名模型、多组和过期会话各自选到的真实目标。客户端、代理和上游 SDK 的多层重试可能叠加。
- **用量队列不保证历史完整。** v8 的 `observability/usage/queue` 读取后移除内存记录。
  如果消费者刚读取就停止，必须验证能否补齐或明确标注缺口。
  API Key 统计的分组键可能含真实凭据，原始管理响应不能给浏览器、日志或下游。
  v0 与 v8 不混用。插件、远程配置原文、任意上游调用和原始日志查看均需隔离。
- **项目具备 OAuth 入口不能证明可独立注册。**
  [对应的 SIWC 管理逻辑](https://github.com/router-for-me/CLIProxyAPI/blob/v8.1.32/internal/api/handlers/management/oauth_siwc.go)
  绑定已有 Codex 凭据。不能当作新装设备从零完成授权的证据。
- **编译路径影响交付。** [Bifrost HTTP 构建](https://github.com/maximhq/bifrost/blob/transports/v2.9.2/transports/Dockerfile)
  使用 CGO 和 SQLite。[核心清单](https://github.com/maximhq/bifrost/blob/transports/v2.9.2/core/go.mod)
  引入 fasthttp、gRPC 等。核心库和可运行的完整服务需要分别测量。
- **原生透传要受模型权限控制。** Inference Gateway 在启用模型允许或禁用列表时
  会拒绝通用透传。不能靠放开所有模型换取 Gemini 通道。
- **本地记录的覆盖范围。** [ccusage](https://ccusage.com/guide/)从已有记录计算用量与估价，
  [CodexBar](https://github.com/steipete/CodexBar)的来源随平台和登录环境变化。
  依赖外部桌面会话的路径仅供参考。不要移植浏览器 Cookie、另一个应用的授权文件或对话记录。

### 表 13 网页与管理接口

完整管理的标准覆盖账号、凭据、模型、组、策略、监控、运行偏好和审计，
并要求内网程序可独立工作。没有把能访问管理页等同于已验证分权、二次确认或撤销。
表中“内置”只表示有对应界面。

| 编号与项目 | 交互入口 | 管理接口现状 | 设备端仍需核对 |
| --- | --- | --- | --- |
| [01 CC Switch](#01-cc-switch) | 桌面管理 | 缺独立管理契约 | 核对错误日志与自定义脚本 |
| [02 Orca](#02-orca) | 桌面与服务 | 依赖宿主服务 | 核对账号切换后的旧进程 |
| [03 Quosparr](#03-quosparr) | 桌面托盘 | 未证分权管理 | 将非公开来源和正式账单分开 |
| [04 Quotio](#04-quotio) | macOS 与 CLI | 代理另管 | 服务授权应与面板授权分开 |
| [05 Headroom](#05-headroom) | 本地面板 | 未证完整管理 | 核对登录错误与网络中断 |
| [06 Tracker](#06-tracker) | 终端 | 未见通用管理 | 核实 SQLite 清理和去重 |
| [07 CLIProxyAPI](#07-cliproxyapi) | 管理接口及配套 UI | v8 高权限 | 管理令牌与原始队列分开 |
| [08 Bifrost](#08-bifrost) | HTTP 层界面 | 依版本及插件 | 核实默认观测和密钥边界 |
| [09 Inference Gateway](#09-inference-gateway) | 配置及指标 | 模型、推理和指标，未列账号与策略全套写入口 | 验证禁透传及遥测出口 |
| [10 LiteLLM](#10-litellm) | Proxy 管理台 | 代理另配 | 检查代理日志和各类回调 |
| [11 New API](#11-new-api) | 内置控制台 | 有管理操作 | 检查渠道密钥与管理员视图 |
| [12 Sub2API](#12-sub2api) | 内置控制台 | 有管理操作 | 检查缓存及数据库同机隔离 |
| [13 9Router](#13-9router) | 自带网页 | 控制台会话和调用 Key 分开，未证独立统计只读角色 | 核对授权范围及出站清单 |
| [14 One API](#14-one-api) | 内置控制台 | 有管理操作 | 核对特定渠道及撤销范围 |
| [15 Portkey Gateway](#15-portkey-gateway) | 开源 HTTP 网关 | 根路径返回文本，未列完整本机管理面 | 核实调试头与回调目的地 |
| [16 Helicone AI Gateway](#16-helicone-ai-gateway) | 本地路由配置 | 外部控制面连接可配置，不计为本机完整管理 | 逐用户检查缓存命中与日志 |
| [17 Ferro Labs AI Gateway](#17-ferro-labs-ai-gateway) | 内嵌控制台 | 按构建复核 | 审查内嵌控制台与数据导出 |
| [18 Claude Code Router](#18-claude-code-router) | 网页配置 | 默认回环管理服务、来源校验和专用 RPC 凭据 | 内网权限拆分与敏感操作复核 |
| [19 OpenCode Router](#19-opencode-router) | 嵌入页面 | 部分管理 | 核对客户端权限和访问条款 |
| [20 Nano LLM Proxy](#20-nano-llm-proxy) | 管理网页 | 可管理用户和密钥 | 核实模型可见性和工具禁用 |
| [21 Any-LLM](#21-any-llm) | 库 | 无独立管理面 | 逐供应商验证响应和异常 |
| [22 Pydantic AI](#22-pydantic-ai) | 库 | 无独立管理面 | 核对流事件和工具副作用 |
| [23 Vercel AI SDK](#23-vercel-ai-sdk) | 库 | 无独立管理面 | 禁止网页持有上游凭据 |
| [24 CloudWeGo Eino](#24-cloudwego-eino) | 库 | 无独立管理面 | 核实取消信号和流的终态 |
| [25 Genkit](#25-genkit) | 库与开发工具 | 需宿主 | 禁用不需要的工具及遥测 |
| [26 CodexBar](#26-codexbar) | 桌面与 CLI | 无通用管理 | 按来源逐一核对授权 |
| [27 ccusage](#27-ccusage) | 命令行 | 无网关 | 核实归档导入和缺价行为 |
| [28 Tokscale](#28-tokscale) | 终端 | 无网关 | 复核缓存年龄和网络选项 |
| [29 Claude Code Usage Monitor](#29-claude-code-usage-monitor) | 终端 | 无网关 | 标明估算与样本缺口 |
| [30 GenAI Prices](#30-genai-prices) | 库 | 无网关 | 核对价目版本及更新来源 |
| [31 Cline](#31-cline) | webview 设置页 | 无网页管理面，档案与密钥存于扩展宿主 | 档案、自动批准与审计均不在设备侧，不能作为内网管理入口 |

### 表 14 隐私和外发

以下是审核位置与需要证明的控制条件，尚未认定存在漏洞。
隔离测试未使用真实业务凭据。候选所在网络只有回环可用，不能据此排除正式网络中的外联。令牌保存和真实日志仍待验。

| 编号与项目 | 应审对象 | 重点风险 | 需要的验证证据 |
| --- | --- | --- | --- |
| [01 CC Switch](#01-cc-switch) | 配置与查询脚本 | 会话归属及全局设置混用 | 核对错误日志与自定义脚本 |
| [02 Orca](#02-orca) | 登录目录、终端权限 | 多个 CLI 的目录交叉 | 核对账号切换后的旧进程 |
| [03 Quosparr](#03-quosparr) | 本机凭据和非公开来源 | 本机估价覆盖官方字段 | 将非公开来源和正式账单分开 |
| [04 Quotio](#04-quotio) | 下载的代理与管理密钥 | 前端代理重复持有凭据 | 服务授权应与面板授权分开 |
| [05 Headroom](#05-headroom) | 账号环境和本地授权 | 把鉴权错误当作限额 | 核对登录错误与网络中断 |
| [06 Tracker](#06-tracker) | 凭据、机器人和日志 | 失效样本覆盖最近成功 | 核实 SQLite 清理和去重 |
| [07 CLIProxyAPI](#07-cliproxyapi) | 队列、插件和原始配置 | 自动切换扩大数据去向 | 管理令牌与原始队列分开 |
| [08 Bifrost](#08-bifrost) | 日志插件与遥测 | 推断候选意外跨组 | 核实默认观测和密钥边界 |
| [09 Inference Gateway](#09-inference-gateway) | 任意透传与名单冲突 | 原生代理绕开模型范围 | 验证禁透传及遥测出口 |
| [10 LiteLLM](#10-litellm) | 日志、回调与数据库 | 多层重试重复计费 | 检查代理日志和各类回调 |
| [11 New API](#11-new-api) | 渠道权限与日志 | 自动跨组扩大权限 | 检查渠道密钥与管理员视图 |
| [12 Sub2API](#12-sub2api) | 账号和后台管理权限 | 重试后账号归属错误 | 检查缓存及数据库同机隔离 |
| [13 9Router](#13-9router) | 隐式下载和付费切换 | 隐式更换资费 | 核对授权范围及出站清单 |
| [14 One API](#14-one-api) | 停渠道及日志权限 | 未列举错误仍可能重试 | 核对特定渠道及撤销范围 |
| [15 Portkey Gateway](#15-portkey-gateway) | 调试头和外部服务 | 开源与托管边界混用 | 核实调试头与回调目的地 |
| [16 Helicone AI Gateway](#16-helicone-ai-gateway) | 缓存与上游连接 | 缓存跨账号复用 | 逐用户检查缓存命中与日志 |
| [17 Ferro Labs AI Gateway](#17-ferro-labs-ai-gateway) | 观测导出和缓存隔离 | 观测输出意外含原文 | 审查内嵌控制台与数据导出 |
| [18 Claude Code Router](#18-claude-code-router) | 本地数据和插件 | 第三方插件改写输入 | 核对实际网关插件清单 |
| [19 OpenCode Router](#19-opencode-router) | 特有客户端行为与目标 | 模型回退被当成授权切号 | 核对客户端权限和访问条款 |
| [20 Nano LLM Proxy](#20-nano-llm-proxy) | 模型名单、明文可用的上游密钥与附带工具 | 本机日限额与上游不一致 | 核实模型可见性和工具禁用 |
| [21 Any-LLM](#21-any-llm) | 附加 SDK 与调试日志 | 工厂支持不代表全部模型支持 | 逐供应商验证响应和异常 |
| [22 Pydantic AI](#22-pydantic-ai) | 工具执行和追踪 | 部分输出后转发导致重复 | 核对流事件和工具副作用 |
| [23 Vercel AI SDK](#23-vercel-ai-sdk) | 浏览器密钥和托管服务 | 路由与浏览器权限混淆 | 禁止网页持有上游凭据 |
| [24 CloudWeGo Eino](#24-cloudwego-eino) | 回调和部分流重放 | 主动取消引发后备请求 | 核实取消信号和流的终态 |
| [25 Genkit](#25-genkit) | 工具运行和追踪外发 | 意外在本机执行工具 | 禁用不需要的工具及遥测 |
| [26 CodexBar](#26-codexbar) | 缓存、CLI 和浏览器来源 | 读取了其他登录上下文 | 按来源逐一核对授权 |
| [27 ccusage](#27-ccusage) | 会话文件与归档 | 持有含原文的客户端档案 | 核实归档导入和缺价行为 |
| [28 Tokscale](#28-tokscale) | 价格更新与数据外发 | 价格缓存不新鲜、记录外发 | 复核缓存年龄和网络选项 |
| [29 Claude Code Usage Monitor](#29-claude-code-usage-monitor) | 用户记录和本机路径 | 把预测当成强制限额 | 标明估算与样本缺口 |
| [30 GenAI Prices](#30-genai-prices) | 价格来源和版本变动 | 旧价格或错误别名 | 核对价目版本及更新来源 |
| [31 Cline](#31-cline) | PostHog 遥测、错误上报、node-machine-id、模型目录与账号服务 | 把客户端 $0 当免费；忽略随包遥测与可选 S3/R2 适配器 | 设备网关与网页不引入同类外发；客户端侧外发不在设备验收范围 |

## 实机验证

**实测范围**　[脱敏记录](performance-device.json)只来自一台设备。设备树为 NanoKVM-Go，
启动参数为 352 MiB，Linux 可见 341.25 MiB，超过基础版的 256 MB。按 Go+ 资源档归类，
未另读序列号。内核 Linux 4.19.125、armv7l、双核，系统为 Debian 13.6 armhf，
Python 3.13.5、32 位。当前内核和用户空间将候选缩小到 09、19 的 ARMv7 制品。
不能将抽查的 A64 文件用于此次对照，也不能把本机结论推广到其他固件或普通版。

| 项目 | 设备读数 | 判读 |
| --- | --- | --- |
| 首次只读快照 | 可用 252,892 KiB，交换总量与可用量均为 174,588 KiB | 只代表采样瞬间。后续采样另记 ZRAM 读写与最低余量 |
| 系统与数据存储 | 根、`/home`、`/kvmcomm` 均报总量 58.06 GiB、可用 53.48 GiB | 不相加。没有正式安装前后对照，无法推算净增量 |
| 视频与原厂服务 | 核对输入宽高、帧率、编码通道 0 状态及输出帧率。监测 NanoKVM-Server、kvm_vin、kvm_ui | 不采集任何画面、按键或会话正文。编码器配置值与当前输出分列 |
| 运行隔离 | 仅本轮私有内存盘、进程、挂载、网络、IPC 与 UTS 命名空间 | 设备上不安装软件，禁用真实外联。测试工具和回环上游也消耗同机资源 |

### 发行物与启动

[发行归档](#发行包核验记录)在开发机验证 SHA-256，只传输目标程序。设备端重新计算
ELF 摘要，程序在空的私有根目录降权执行。19 使用内嵌资源和合成配置。
两个程序均配两核调度和 48 MiB Go 运行时软内存目标。该值不限制全部 RSS。

| 候选 | ARMv7 主程序 SHA-256 | 进程启动至健康就绪 P50 / P95 ms | 就绪 PSS 中位 / 最大 KiB | 停止 P50 / P95 ms | 退出结果 |
| --- | --- | ---: | ---: | ---: | --- |
| 09 v0.71.3 | `bcfdf03931d39a44ddc6d3682b2c2524845a9439017df53f12ad0c1155e32cf4` | 63.076 / 84.123 | 22,352 / 22,440 | 13.529 / 22.646 | 10 次退出码 0 |
| 19 v2.3.1 | `6db779d18f7074b4fadf318e33c41519a6b7edcbbac691df552c2ce49bf2cd84` | 194.642 / 216.879 | 8,268 / 8,324 | 7.740 / 14.919 | 10 次由 SIGTERM 结束 |

每款从内存盘新建进程 10 次，均就绪。启动含降权、切换根目录与每 10 ms 的健康轮询，
不含传输、解包、清缓存、外部登录及上游模型探测。就绪后每次只采一个内存点，不能当作启动峰值。
停止从发送 SIGTERM 到收回子进程，19 的退出结果不证明已执行应用层收尾。
正式测量采用[固定 HDMI 工况](#固定-hdmi-的空闲基线)。无信号预检另存，不能与正式测量合并。

### 固定 HDMI 的空闲基线

三种状态各 3 轮，每轮就绪后预热 5 秒，随后采集 600 秒。为分散顺序影响，首轮按
无网关、09、19，第二轮按 09、19、无网关，第三轮按 19、无网关、09。
每段均有 601 个资源点，合计 5,409 个，未检出缺样。无网关时仍运行相同的合成上游和采样器。
候选已指向合成模型，空闲阶段没有客户端推理或真实账号刷新。

**视频条件**　HDMI 稳定输入 2560 × 1440。接收器帧率字段为 89，
VIN 驱动逐点为 89.99–90.00 帧/秒。9 个窗口首末计数共增加 486,004 帧，
输入丢帧计数没有增加。H.264 通道 0 状态 RESET、输出 0 帧/秒，JPEG 编码计数增加 535。
这组数据覆盖连续 HDMI 采集，未验证持续 H.264 推流、浏览器播放流畅度或键鼠时延。

![固定 HDMI 下九个窗口的最低可用内存、整机忙时占比与网关 PSS](performance-device.svg)

图中每条线按相邻 10 秒汇总。可用内存取最低值，PSS 取最高值，忙时占比由首末 CPU 计数计算。
无网关时对应进程 PSS 为 0。三轮间的传输、预热和回收时间不入图。

| 轮次与路径 | 整机忙时 % | 原厂 CPU % | 网关 CPU % | 工具 CPU % | 可用最低 / P50 KiB | 网关 RSS / PSS 峰值 KiB | ZRAM 读 / 写扇区 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 无网关 | 34.830 | 6.400 | — | 3.728 | 216,068 / 245,592 | — | 808 / 0 |
| 1 09 | 35.776 | 6.510 | 0.000 | 4.088 | 176,068 / 204,452 | 24,112 / 24,108 | 1,400 / 4,360 |
| 1 19 | 34.774 | 6.327 | 0.008 | 3.963 | 230,960 / 233,356 | 8,628 / 8,624 | 56 / 0 |
| 2 09 | 35.139 | 6.378 | 0.000 | 4.108 | 188,956 / 204,608 | 24,136 / 24,132 | 8 / 240 |
| 2 19 | 34.651 | 6.313 | 0.007 | 3.985 | 231,192 / 233,612 | 8,624 / 8,620 | 16 / 0 |
| 2 无网关 | 34.560 | 6.308 | — | 3.708 | 244,316 / 246,740 | — | 32 / 0 |
| 3 19 | 34.932 | 6.375 | 0.008 | 4.008 | 213,784 / 233,084 | 8,676 / 8,672 | 16 / 0 |
| 3 无网关 | 34.515 | 6.317 | — | 3.660 | 244,416 / 246,660 | — | 24 / 0 |
| 3 09 | 34.934 | 6.323 | 0.000 | 4.103 | 201,736 / 203,952 | 24,036 / 24,032 | 64 / 0 |

整机列以全部核心合计为 100%。其余 CPU 列按单核 100%，不能相加核对整机列。
原厂列合计视频采集、UI、服务端三个工作进程，工具列包括采集器、上游和客户端线程，
不含 SSH 服务。09 的空闲 CPU 读数表示 100 Hz 进程时钟在该窗口内未观测到增量。
CPU0 频率采样为 1,200 MHz，最高温度 57.35 ℃。原厂三进程 PSS 峰值 39,943 KiB，
工具 PSS 峰值 13,286 KiB。全部峰值受采样间隔限制。

**资源取舍**　空闲 PSS 峰值为 09 的 23.57 MiB、19 的 8.47 MiB。后者少约
15.10 MiB。09 的私有内存盘占用 36,356 KiB，19 为 8,200 KiB。文件映射可能与
PSS 重叠，禁止相加。整机最低可用量为 171.94 MiB，高于本轮 64 MiB 停测线。
09 首轮还观测到 ZRAM 写入，原厂进程的 PSS 也在变动，不能把整机变化全部归给候选，
或把短时余量作为正式部署预算。

### 普通与流式请求

| 客户端请求 | 返回内容 | 直接访问 P50 / P95 ms | 09 经网关 P50 / P95 ms | 19 经网关 P50 / P95 ms |
| --- | --- | ---: | ---: | ---: |
| 模型列表 | 找到合成模型 | 4.970 / 13.334 | 59.169 / 63.228 | 3.730 / 4.799 |
| 4 KiB 普通 | 完整正文 | 89.020 / 97.214 | 139.730 / 149.534 | 169.508 / 178.942 |
| 4 KiB 流式 | 首个有效内容 | 18.348 / 28.358 | 28.244 / 36.663 | 28.581 / 38.665 |
| 4 KiB 流式 | 收到完整终态 | 159.311 / 169.551 | 168.618 / 177.790 | 169.221 / 179.478 |
| 64 KiB 普通 | 完整正文 | 95.074 / 97.902 | 147.550 / 165.066 | 177.903 / 189.564 |
| 64 KiB 流式 | 首个有效内容 | 17.241 / 33.242 | 36.434 / 56.593 | 36.707 / 55.634 |
| 64 KiB 流式 | 收到完整终态 | 158.375 / 175.172 | 176.932 / 197.632 | 177.281 / 196.557 |

每条路径 5 组各 30 次，共 450 次正常请求全部完成。首内容和终态为同一批流式请求的两个时点。
使用同一台设备上的 HTTP 回环服务、相同模型与固定的 512 B 回复。首段起算点为客户端发起请求，
流式完成还要求内容正确、有停止原因及结束事件。无外部网络、TLS 和模型推理。
各组百分位独立计算，不能用两个 P95 相减代替配对的网关附加时延。

| 客户端正文 B | 09 普通 / 流式上游正文 B | 19 普通 / 流式上游正文 B | 实际上游行为 |
| ---: | ---: | ---: | --- |
| 4,096 | 4,089 / 4,129 | 27,017 / 27,018 | 09 跟随客户端流式选择。19 两种请求均发起流式调用 |
| 65,536 | 65,529 / 65,569 | 88,457 / 88,458 | 19 普通请求的上游正文固定多 22,921 B |

上表为各组 30 次上游 POST 正文字节合计除以 30，不含 HTTP 头。
19 的[请求构造](https://github.com/G-Aman/opencode-router/blob/9a8ee1430c823ab4793a5fc0596e82d04abe088c/main.go#L1209-L1238)
会合并工具等字段并要求流式返回。其普通请求时延还包含将流拼成单次回复的时间。
字节变化无法直接折算 Token 或费用，未验证真实厂商计费或工具语义。

### 并发与资源取舍

**4 路时 09 的完成速率约为 19 的 3.81 倍。** 19 用较低的内存代价处理单路请求。
增加到 4 路后，19 的上游仍同时只生成 1 条流，首内容 P95 从 38.055 ms 增至 540.417 ms。
09 同时生成 4 条，首内容 P95 为 50.033 ms。19 的
[同主机连接上限](https://github.com/G-Aman/opencode-router/blob/9a8ee1430c823ab4793a5fc0596e82d04abe088c/main.go#L131-L161)
与实测排队现象一致。本轮未修改候选源码，也未测其他模型或多个上游主机。

每个客户端通道连续请求 60 秒，上一条完成后才发下一条。每档 3 轮，共 27 个窗口，
每条请求 4 KiB，服务器按[串行请求](#普通与流式请求)的节奏返回 512 B。
完成速率用三轮成功数除以三轮墙钟时长之和，含最后请求收尾。时延对三轮的成功样本合并求分位数。

| 路径 | 客户端路数 | 上游生成峰值 / 平均 | 成功数 | 完成次/s | 首内容 P50 / P95 ms | 完成 P50 / P95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 直连 | 1 | 1 / 0.959 | 1,119 | 6.210 | 18.674 / 28.012 | 159.685 / 169.054 |
| 09 | 1 | 1 / 0.923 | 1,065 | 5.905 | 28.431 / 37.780 | 169.266 / 178.909 |
| 19 | 1 | 1 / 0.918 | 1,054 | 5.848 | 28.962 / 38.055 | 169.600 / 178.566 |
| 直连 | 2 | 2 / 1.913 | 2,230 | 12.365 | 18.773 / 28.537 | 159.724 / 169.788 |
| 09 | 2 | 2 / 1.830 | 2,112 | 11.710 | 28.795 / 39.504 | 169.539 / 180.485 |
| 19 | 2 | 1 / 0.933 | 1,083 | 5.994 | 189.301 / 202.227 | 331.245 / 345.454 |
| 直连 | 4 | 4 / 3.799 | 4,424 | 24.518 | 19.011 / 30.194 | 160.035 / 172.258 |
| 09 | 4 | 4 / 3.571 | 4,122 | 22.847 | 30.511 / 50.033 | 171.066 / 190.672 |
| 19 | 4 | 1 / 0.933 | 1,089 | 5.996 | 527.140 / 540.417 | 667.999 / 683.320 |

共 18,298 次请求均完成内容与终态校验，合成上游计数相同。生成区间从等待首块开始到写完
最后一个内容块，排除结束事件和线程清理。平均并发为各流生成时长之和除以窗口总时长。
只统计处理函数会把收尾误算为并发。直连 1 路时处理函数峰值可达 2，实际内容生成峰值为 1。

| 路径 | 客户端路数 | 网关 CPU 中位 % | 网关 RSS / PSS 峰值 KiB | 整机可用最低 KiB |
| --- | ---: | ---: | ---: | ---: |
| 直连 | 1 | — | — | 243,820 |
| 09 | 1 | 8.809 | 28,232 / 28,228 | 198,584 |
| 19 | 1 | 5.982 | 13,200 / 13,196 | 225,660 |
| 直连 | 2 | — | — | 243,732 |
| 09 | 2 | 16.428 | 28,564 / 28,560 | 197,828 |
| 19 | 2 | 6.114 | 12,872 / 12,868 | 225,672 |
| 直连 | 4 | — | — | 242,924 |
| 09 | 4 | 30.508 | 29,292 / 29,288 | 196,476 |
| 19 | 4 | 6.115 | 13,004 / 13,000 | 225,000 |

CPU 取每窗口网关 CPU 秒除以采样时长，按单核 100% 后取三轮中位。
内存取三轮同一工况的极值。3,293 个采样点未检出缺口。4 路中 09 的网关树 PSS
峰值为 28.60 MiB，19 为 12.70 MiB。负载工具运行在同一台设备上，09 并发组中
工具本身的单窗口平均 CPU 最高为 38.789%。不能把工具开销算作网关开销，
也不能将回环结果直接套到真实推理吞吐。

**排除和补测**　早期直连一轮只记录处理函数，另存于 `calibration`，全部重测。
直连第 2 轮中途本机采集程序以状态 143 结束，未确认原因。
设备控制会话仍在，复核无遗留后重新采集该轮的所有并发档。
中断轮保留资源点和已完成分组，不与补测合并。实际顺序中直连前两轮为补测，
两款候选按计划轮换，时间先后仍可能影响差异。

### 异常与取消

| 注入条件 | 三条路径各 30 次的观测 | 直连 P50 ms | 09 P50 ms | 19 P50 ms |
| --- | --- | ---: | ---: | ---: |
| 首字前拒绝 | 全部返回 HTTP 403 | 5.733 | 58.264 | 58.414 |
| 上游限流 | 全部返回 HTTP 429 | 6.565 | 58.104 | 58.785 |
| 上游等待 500 ms，客户端套接字超时 180 ms | 全部在收到响应头前超时 | 188.727 | 188.624 | 188.432 |
| 第 2 块后断流 | 全部收到 HTTP 200 与 128 B 内容，均缺停止原因及结束事件 | 39.361 | 49.226 | 49.300 |
| 首个 64 B 后主动取消 | 从首个有效内容到本地关闭 | 0.259 | 0.290 | 0.279 |
| 同一取消请求 | 本地关闭后等待合成上游处理函数结束 | 39.767 | 38.172 | 138.711 |

450 次异常与取消请求在合成端各观测到一次 POST。断流的 HTTP 200 全部由测试客户端识别为
不完整，不能只看响应码，也不能据此断言候选已正确记账。未测真实厂商取消、退款、切换或续期。
上游结束时间包含模拟器继续发送与检测断连的等待，不能当作厂商停止执行或停止计费的时间。
表中 900 次只来自固定 HDMI 的三条完整路径。
无信号预检中，09 请求轮在第 75 个结果之后检测到视频信号变化，另有两个空闲窗口
分别因视频读数变化和 SSH 断开而中止。中断记录保留在 `supplement`，均标
`completed=false`。设备重启后的探测记录单列，所有预检数据均未并入正式结果。

### 基础组件实测

按[12 项根包](#系统包依赖测算)核对设备现有索引。已装 `python3-tornado` 6.4.2-3+deb13u2、
`python3-orjson` 3.10.7-2+b1、`python3-freetype` 2.5.1-1，其余 9 项均有候选。
按默认推荐策略对 9 项合并执行一次 APT 模拟，结果为 **59 个新增、2 个升级、0 个移除**。
其中 curl 与 libcurl4t64 均从 8.14.1-2+deb13u4 升至 8.14.1-2+deb13u7。
这触发公共重审条件，未刷新索引或执行安装。完整包名及版本见原始数据的
`probes[].simulation.changes`。实际安装量、缓存增长和卸载影响仍未测。

在隔离网络中用系统 Python 的独立非特权进程检查 23 个导入名。6 项完成代表负载，
FreeType 与 cryptography 只验证导入，15 项缺失。特别是 Python 能导入本地安装的
cryptography 49.0.0，而 APT 并未登记对应绑定，源候选为 43.0.0-3+deb13u1。
后续必须核对遮蔽、服务身份和实际调用。四家官方 SDK、Pydantic 和 grpcio 均未导入成功。
已有原生 libzstd1 无法直接满足 Python 的 zstandard 导入。未临时补装任何缺失绑定。

| 组件与路径 | 4 KiB P50 / P95 µs | 64 KiB P50 / P95 µs | 64 KiB CPU P50 µs | 64 KiB MiB/s | 进程峰值 RSS KiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| 标准库 json 编解码 | 243 / 344 | 2,954 / 3,428 | 2,880 | 20.602 | 8,668 |
| orjson 3.10.7 编解码 | 96 / 135 | 1,748 / 2,143 | 1,735 | 33.549 | 10,408 |
| zlib 1.3.1 压缩与解压 | 277 / 535 | 2,459 / 3,029 | 2,406 | 22.543 | 8,828 |
| SQLite 3.46.1 内存事务 | 158 / 559 | 1,041 / 1,751 | 1,058 | 55.011 | 9,796 |
| urllib.request 回环 | 8,220 / 25,517 | 7,154 / 8,962 | 3,338 | 8.636 | 15,992 |
| Tornado 6.4.2 同步客户端回环 | 15,049 / 23,089 | 15,817 / 19,427 | 11,594 | 4.005 | 19,964 |

每个大小各 30 次，360 次均完成。用单调钟计时，吞吐量按单向输入字节除以操作总时长。
进程 CPU 仅计工作进程，RSS 取两档负载后该进程的 VmHWM。各进程的启动、导入和整组时间另存。
每项在独立解释器中按小到大执行，包含首次调用。JSON 与压缩使用单字段、重复字符，
含回读校验。SQLite 含删除旧行、插入、提交与查询，库在内存中。HTTP 单次创建同步客户端、
POST 并校验回显，含回环服务等待。未测持久连接、TLS、闪存持久化或真实业务数据。

在这个输入下，orjson 的 64 KiB 中位耗时较标准库低约 41%，进程峰值高 1,740 KiB。
若批准复用，可优先考虑频繁的大对象编解码。单次小请求还应计入导入成本。
HTTP 结果没有覆盖长驻事件循环，不宜据此替换异步服务框架。

## NanoKVM 设备适配

### 评级依据

[本项目运行边界](ai-dashboard.md#模块职责与信任边界)要求设备负责持久状态、授权、查询、转发、
管理和网页托管。外部终端只用来操作或发起请求。优先验证表示有匹配架构或针对性的可核查证据。
条件验证表示需要补齐依赖或特定能力。需移植表示还缺宿主、平台版本或必要适配。
参考表示仅借鉴机制或交互。不满足要求表示该具体部署方式违反硬性边界，停止该路线。

[设备屏幕](../_sdk.md#屏幕尺寸与旋转)要适应约 270 × 240 可见区和四向旋转。
两款设备均为双核 Cortex-A53，Go 的 256 MB 与 Go+ 的 512 MB 是整机预算。
[仓库已有 ARMv7 记录](../clash-go/clash-go.md#09-第三方依赖与技术选型)只说明有这种用户空间，
本轮独立核对了被测固件的 armhf、32 位 Python 与 armv7l 内核。下表在相同的 armhf 筛选条件下分别评级，额外内存不会自动补齐 ABI、
平台授权、桌面运行环境和设备 SDK。

### 表 15 双机型适配

运行条件描述上游现状。触屏列指现有界面或组件能否承接 NanoKVM 交互。
即便网页可用，也没有实证证明任一候选可以直接承担本项目全部职责。

| 编号与项目 | 运行环境 | 触屏 | 网页或管理入口 | Go | Go+ |
| --- | --- | --- | --- | --- | --- |
| [01 CC Switch](#01-cc-switch) | 桌面环境 | SDK 需另评 | 桌面设置 | 参考 | 参考 |
| [02 Orca](#02-orca) | 依赖客户端 | SDK 需另评 | 服务与桌面 | 参考 | 参考 |
| [03 Quosparr](#03-quosparr) | 依赖客户端 | SDK 需另评 | 桌面托盘 | 参考 | 参考 |
| [04 Quotio](#04-quotio) | 桌面环境 | 不可直接用 | macOS 界面 | 参考 | 参考 |
| [05 Headroom](#05-headroom) | 依赖客户端 | 需移植 | 本地面板 | 参考 | 参考 |
| [06 Tracker](#06-tracker) | 部分依赖客户端 | 需移植 | 终端输出 | 需移植 | 需移植 |
| [07 CLIProxyAPI](#07-cliproxyapi) | 无头服务 | 需移植 | 候选面板 | 需移植 | 需移植 |
| [08 Bifrost](#08-bifrost) | 库或无头服务 | 需移植 | HTTP 服务界面 | 需移植 | 需移植 |
| [09 Inference Gateway](#09-inference-gateway) | 无头服务 | 需移植 | 未核完整控制台 | 优先验证 | 已测隔离转发 |
| [10 LiteLLM](#10-litellm) | 库或无头服务 | 需移植 | Proxy 控制台 | 参考 | 参考 |
| [11 New API](#11-new-api) | 无头服务 | 需移植 | 内置 | 需移植 | 需移植 |
| [12 Sub2API](#12-sub2api) | 附带数据服务 | 需移植 | 内置 | 参考 | 参考 |
| [13 9Router](#13-9router) | Node 宿主 | 需移植 | 内置 | 参考 | 参考 |
| [14 One API](#14-one-api) | 无头服务 | 需移植 | 内置 | 需移植 | 需移植 |
| [15 Portkey Gateway](#15-portkey-gateway) | JS 宿主 | 需移植 | 开源包未列本机控制台 | 需移植 | 需移植 |
| [16 Helicone AI Gateway](#16-helicone-ai-gateway) | 无头服务 | 需移植 | 本地配置，另有外部控制面 | 参考 | 参考 |
| [17 Ferro Labs AI Gateway](#17-ferro-labs-ai-gateway) | 无头服务 | 需移植 | 按构建选择 | 需移植 | 需移植 |
| [18 Claude Code Router](#18-claude-code-router) | Node 宿主 | 需移植 | 自带管理页 | 需移植 | 需移植 |
| [19 OpenCode Router](#19-opencode-router) | 无头服务 | 需移植 | 内嵌 | 优先验证 | 已测隔离转发 |
| [20 Nano LLM Proxy](#20-nano-llm-proxy) | 无头服务 | 需移植 | 内嵌 | 需移植 | 需移植 |
| [21 Any-LLM](#21-any-llm) | 依赖宿主 | 需移植 | 需宿主 | 需移植 | 需移植 |
| [22 Pydantic AI](#22-pydantic-ai) | 依赖宿主 | 需移植 | 需宿主 | 需移植 | 需移植 |
| [23 Vercel AI SDK](#23-vercel-ai-sdk) | 依赖 JS 宿主 | 需移植 | 需宿主 | 需移植 | 需移植 |
| [24 CloudWeGo Eino](#24-cloudwego-eino) | 依赖 Go 宿主 | 需移植 | 需宿主 | 需移植 | 需移植 |
| [25 Genkit](#25-genkit) | 依赖 Go 宿主 | 需移植 | 开发界面另计 | 需移植 | 需移植 |
| [26 CodexBar](#26-codexbar) | 特定来源需 CLI | 需移植 | CLI 或桌面 | 参考 | 参考 |
| [27 ccusage](#27-ccusage) | 依赖本地记录 | 需移植 | 需宿主 | 参考 | 参考 |
| [28 Tokscale](#28-tokscale) | 依赖本地记录 | 需移植 | 终端为主 | 参考 | 参考 |
| [29 Claude Code Usage Monitor](#29-claude-code-usage-monitor) | 依赖本地记录 | 需移植 | 终端为主 | 参考 | 参考 |
| [30 GenAI Prices](#30-genai-prices) | 依赖宿主 | 需移植 | 需宿主 | 条件验证 | 条件验证 |
| [31 Cline](#31-cline) | VS Code ^1.101.0 扩展宿主，随包为 JS bundle，无 ARM ELF | 不适用 | 不适用 | 不适用 | 不适用 |

### 表 16 优缺点与复用

各项目只按其适合承担的职责比较。先看阻塞条件，再看单项复用价值，不按 Star 或跨类别总分排序。

| 编号与项目 | 优势 | 主要限制 | 复评优先项 |
| --- | --- | --- | --- |
| [01 CC Switch](#01-cc-switch) | 路由队列与额度卡片 | 不能直接用桌面环境 | 看切换与统计的归属 |
| [02 Orca](#02-orca) | 会话归属和窗口提示 | 后台服务仍需客户端 | 核对限额证据及在途归属 |
| [03 Quosparr](#03-quosparr) | 区分配额桶、估价和会话 | 来源和权限依平台变化 | 对照窗口分组和过期显示 |
| [04 Quotio](#04-quotio) | 查询与快照分离 | 网关能力依赖 07 | 对照管理面与网关的分工 |
| [05 Headroom](#05-headroom) | 区分失效、限额和网络故障 | 只覆盖特定客户端 | 比较拒绝切号的情况 |
| [06 Tracker](#06-tracker) | 按账号缓存及限流退避 | 本机凭据不具可迁移性 | 复核失败后是否保留旧值 |
| [07 CLIProxyAPI](#07-cliproxyapi) | 协议覆盖和候选选择 | 原始管理权限过宽 | 优先核对 ARM32 与硬隔离 |
| [08 Bifrost](#08-bifrost) | 区分显式和推断回退 | 核心库不含完整管理面 | 分开评估核心及 HTTP 服务 |
| [09 Inference Gateway](#09-inference-gateway) | 有 ARM32 发布物 | 轮询覆盖的协议有限 | 先核对协议边界与资源 |
| [10 LiteLLM](#10-litellm) | 策略与费用维度齐全 | 服务资源与原生依赖多 | 比较路由语义及计价维度 |
| [11 New API](#11-new-api) | 跨组策略可见 | 业务边界及许可须复审 | 评估管理粒度和组内隔离 |
| [12 Sub2API](#12-sub2api) | 区分同账号重试和切换 | 无法把数据库移到设备外 | 比较失败分类和时间预算 |
| [13 9Router](#13-9router) | 会检查空流和组合回退 | 隐式切换收费范围需防范 | 先复核跨费用策略 |
| [14 One API](#14-one-api) | 指定渠道与通用路由可对照 | 重试错误类别较宽 | 作为旧版渠道语义基线 |
| [15 Portkey Gateway](#15-portkey-gateway) | 多入口和按状态重试 | 托管能力与开源核心须分开 | 复核原生入口和可取消性 |
| [16 Helicone AI Gateway](#16-helicone-ai-gateway) | 路由层配置较集中 | 发行版和主线许可不同 | 单独复核许可与交叉构建 |
| [17 Ferro Labs AI Gateway](#17-ferro-labs-ai-gateway) | 重试次数与换目标分开 | 构建模式影响管理页面 | 对照同组优先级与用户锁定 |
| [18 Claude Code Router](#18-claude-code-router) | 有序回退和请求改写 | 协议实现部分来自外部包 | 复核协议转换及传递依赖 |
| [19 OpenCode Router](#19-opencode-router) | 多种原生客户端入口 | 不等同于通用账号网关 | 仅验证 ARM32 和协议边界 |
| [20 Nano LLM Proxy](#20-nano-llm-proxy) | 分池选择和本地日限额 | Responses 仅限特定模型 | 验证每日切换与授权相容性 |
| [21 Any-LLM](#21-any-llm) | 统一调用及模型能力探测 | 缺设备管理运行面 | 比较目标格式与可用供应商 |
| [22 Pydantic AI](#22-pydantic-ai) | 可限定回退条件 | 模型回退不等于业务授权 | 区分请求错误与输出校验 |
| [23 Vercel AI SDK](#23-vercel-ai-sdk) | 模型命名和中间件清晰 | 网页 SDK 不能承担后台任务 | 验证客户端取消与调用边界 |
| [24 CloudWeGo Eino](#24-cloudwego-eino) | 异常及部分输出可分开判断 | 需要宿主与具体模型适配 | 复核主动取消与部分输出 |
| [25 Genkit](#25-genkit) | 流式、工具和结构化结果分离 | 全框架易引入不必要能力 | 只比较已启用的模型路径 |
| [26 CodexBar](#26-codexbar) | 多来源与不可用原因 | 依赖本机授权环境 | 核实每个服务商的数据来源 |
| [27 ccusage](#27-ccusage) | 分来源解析和分层计价 | 不提供官方订阅余额 | 借鉴计价缺失和去重语义 |
| [28 Tokscale](#28-tokscale) | 按提供方与价格来源查价 | 输入范围和外联须审查 | 核对别名与来源混淆 |
| [29 Claude Code Usage Monitor](#29-claude-code-usage-monitor) | 消耗速度与预警 | 预测不能当作真实配额 | 检查零样本与窗口边界 |
| [30 GenAI Prices](#30-genai-prices) | 按条件和计价单位处理 | 缺价和真实账单需分列 | 优先验证不含原文的估价 |
| [31 Cline](#31-cline) | 档案模型与缺价默认值透明，可直接核对 | 桌面扩展依赖 VS Code 宿主，遥测与机器标识随包存在 | 作为 OpenAI Compatible 下游对照，验缺价、身份头与用量终态 |

## 逐项目源码与复用评估

每项的版本提交链接用于复查当时源码。下文的推送日是仓库活动记录，可能晚于默认分支提交。
[回到专项对比导航](#专项对比导航)

## 账号和切换工具详评

[回到专项对比导航](#专项对比导航) · [表 01 项目与维护](#表-01-项目与维护) · [表 15 双机型适配](#表-15-双机型适配)

### 01 CC Switch

**桌面管理与本地代理**　[farion1231/cc-switch](https://github.com/farion1231/cc-switch) · [v4.0.59](https://github.com/farion1231/cc-switch/releases/tag/v4.0.59) · 2026 年 12 月 19 日 · 版本提交 [f9b7253b18](https://github.com/farion1231/cc-switch/commit/f9b7253b182adb89e7e8196918e0faa25df4bc74) · [MIT](https://github.com/farion1231/cc-switch/blob/f9b7253b182adb89e7e8196918e0faa25df4bc74/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 12 月 20 日。Rust、TS，Tauri、Tokio、rusqlite。SQLite、应用设置和本地代理。

**源码核查**　[provider_router.rs](https://github.com/farion1231/cc-switch/blob/f9b7253b182adb89e7e8196918e0faa25df4bc74/src-tauri/src/proxy/provider_router.rs#L27) · [circuit_breaker.rs](https://github.com/farion1231/cc-switch/blob/f9b7253b182adb89e7e8196918e0faa25df4bc74/src-tauri/src/proxy/circuit_breaker.rs) · [依赖或运行条件](https://github.com/farion1231/cc-switch/blob/f9b7253b182adb89e7e8196918e0faa25df4bc74/src-tauri/Cargo.toml)

选供应商时要分清三种动作。直连更换客户端配置，路由替换后续请求的目标，聚合由模型名选择供应商。用户点开另一张卡片不应改变正在生效的模式。源码在生成候选快照时先检查供应商是否能参加故障转移，不能参加时即使保留旧开关也不能带出整条队列。

**可复用之处**　独立列出订阅剩余量、余额与按请求模型估算的成本，保留手动锁定和熔断状态。对照时用相同模型名、不同收费项目，检查实际使用者、首选和备用能否同时查明。

**限制与代价**　Linux ARM64 的 deb 内主程序仍有桌面动态库依赖。不能将其桌面凭据读取、自定义用量脚本或修改其他客户端配置作为设备接入方案。即使官方登录卡存在，也不能推出可进自动队列。

**适配判断**　Go 参考，Go+ 参考。看切换与统计的归属。[发行物核查](#发行包核验记录)中的 01 号样本只反映所选制品。

### 02 Orca

**账号管理与会话调度**　[stablyai/orca](https://github.com/stablyai/orca) · [v1.4.316](https://github.com/stablyai/orca/releases/tag/v1.4.316) · 2026 年 12 月 20 日 · 版本提交 [2c4d6387ff](https://github.com/stablyai/orca/commit/2c4d6387ff75d332e5c5189f6b1e575cd877dfef) · [MIT](https://github.com/stablyai/orca/blob/2c4d6387ff75d332e5c5189f6b1e575cd877dfef/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 12 月 20 日。TS、Electron，Node、node-pty、React。会话目录、终端和服务运行时。

**源码核查**　[automatic-account-switch.ts](https://github.com/stablyai/orca/blob/2c4d6387ff75d332e5c5189f6b1e575cd877dfef/src/main/providers/accounts/automatic-account-switch.ts#L94) · [antigravity-usage-command.ts](https://github.com/stablyai/orca/blob/2c4d6387ff75d332e5c5189f6b1e575cd877dfef/src/main/rate-limits/providers/antigravity/antigravity-usage-command.ts) · [依赖或运行条件](https://github.com/stablyai/orca/blob/2c4d6387ff75d332e5c5189f6b1e575cd877dfef/package.json)

账号达到已确认的使用限制后，切换入口读取当前身份、持久化冷却信息并复核可用候选。对 Claude 非订阅环境另做判断。未收到当前会话的限额证据时，不应仅凭另一条会话的告警中断所有工作。

另查 [Antigravity 命令选择](https://github.com/stablyai/orca/blob/2c4d6387ff75d332e5c5189f6b1e575cd877dfef/src/main/rate-limits/providers/antigravity/antigravity-usage-command.ts#L8)。1.5.22 及以上优先读取 usage 子命令的 JSON 输出，早期兼容分支使用打印模式。新旧路径的交互登录行为有差异，因此要分别核对无人值守时能否刷新。两条路径都要求官方客户端。

**可复用之处**　Codex 可按不同登录目录隔离会话，Antigravity 的命令行则共用本机当前登录。评审应同时看新请求、已打开会话、已排队请求三个对象的归属，别把换了默认账号理解为所有终端已经迁移。

**限制与代价**　抽查的是 Linux ARM64 服务包，包含 Node 运行时，完整桌面包另计。即使界面可远程打开，额度采集仍要在官方客户端所在主机完成。依赖另一台电脑运行 Orca Server 的路径不符合约束。

**复核表 05、12**　Gemini 独立列为可接入的 CLI，读数按桶解析。确认触限后，程序按宿主上保存的顺序排查当前账号之后的候选。这个顺序决定触限后的接替者，不在健康账号之间逐请求分摊。

依据见 [Gemini 客户端](https://github.com/stablyai/orca/blob/2c4d6387ff75d332e5c5189f6b1e575cd877dfef/docs/site/content/docs/agents/supported.mdx#L40) · [额度桶](https://github.com/stablyai/orca/blob/2c4d6387ff75d332e5c5189f6b1e575cd877dfef/src/main/rate-limits/providers/gemini/gemini-usage-fetcher.ts#L33) · [下一账号](https://github.com/stablyai/orca/blob/2c4d6387ff75d332e5c5189f6b1e575cd877dfef/src/main/providers/accounts/next-account-resolution.ts#L138)。

**适配判断**　Go 参考，Go+ 参考。核对限额证据及在途归属。[发行物核查](#发行包核验记录)中的 02 号样本只反映所选制品。

### 03 Quosparr

**多账号额度托盘**　[Licoy/Quosparr](https://github.com/Licoy/Quosparr) · [v1.13.7](https://github.com/Licoy/Quosparr/releases/tag/v1.13.7) · 2026 年 12 月 16 日 · 版本提交 [5b995a9e65](https://github.com/Licoy/Quosparr/commit/5b995a9e6529a455387284210f47bf64fbf6a634) · [AGPL-3.0](https://github.com/Licoy/Quosparr/blob/5b995a9e6529a455387284210f47bf64fbf6a634/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 12 月 16 日。Go，purego、go-keyring、x/image。会话索引、用量缓存和托盘。

**源码核查**　[quota.go](https://github.com/Licoy/Quosparr/blob/5b995a9e6529a455387284210f47bf64fbf6a634/internal/gemini/quota.go#L74) · [source.go](https://github.com/Licoy/Quosparr/blob/5b995a9e6529a455387284210f47bf64fbf6a634/internal/usage/source.go#L18) · [依赖或运行条件](https://github.com/Licoy/Quosparr/blob/5b995a9e6529a455387284210f47bf64fbf6a634/go.mod)

同一平台把模型配额桶、套餐、余额和验证状态拆开保存。源码既处理可见比例，也处理重置时刻和缓存快照。会话统计还要区分活动记录与归档记录，不能按扫描到的文件数计费。

**可复用之处**　四家来源并不对等。其说明区分 Codex 官方读数与周额度推算、Claude 本机记录的等价费用、已安装 agy 返回的用量。可以借鉴每个数字都带来源和最后成功时间的做法。

**限制与代价**　ARM64 发行物中有多个 ELF，主程序动态链接。托盘、桌面密钥环及部分非公开查询都是独立条件。若设备只获准读取项目费用，只能显示该项目，不能用估算补齐订阅读数。

**复核表 05、12**　此版本的 Gemini 页依赖 Antigravity App 或 agy，明确排除独立 Gemini CLI。切换入口要求用户确认。获取额度遇到 429 会按账号暂停定时读取，缺少服务端等待提示时从 5 分钟开始，最长 1 小时。此退避只约束查询，不能据此判断会自动切换推理账号或分摊请求。

依据见 [兼容范围](https://github.com/Licoy/Quosparr/blob/5b995a9e6529a455387284210f47bf64fbf6a634/README.md#L132) · [账号操作](https://github.com/Licoy/Quosparr/blob/5b995a9e6529a455387284210f47bf64fbf6a634/README.md#L25) · [查询退避](https://github.com/Licoy/Quosparr/blob/5b995a9e6529a455387284210f47bf64fbf6a634/internal/gemini/throttle.go#L9)。

**适配判断**　Go 参考，Go+ 参考。对照窗口分组和过期显示。[发行物核查](#发行包核验记录)中的 03 号样本只反映所选制品。

### 04 Quotio

**订阅管理前端**　[nguyenphutrong/quotio](https://github.com/nguyenphutrong/quotio) · [v0.33.1](https://github.com/nguyenphutrong/quotio/releases/tag/v0.33.1) · 2026 年 10 月 03 日 · 版本提交 [72d0060024](https://github.com/nguyenphutrong/quotio/commit/72d0060024333009ed525ad88555940a5aa550c8) · [MIT](https://github.com/nguyenphutrong/quotio/blob/72d0060024333009ed525ad88555940a5aa550c8/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 12 月 10 日。Swift、Rust，QuotioCore、macOS 应用及 CLI。账号快照、CLIProxyAPI 外部进程。

**源码核查**　[QuotaPorts.swift](https://github.com/nguyenphutrong/quotio/blob/72d0060024333009ed525ad88555940a5aa550c8/Packages/QuotioCore/Sources/QuotioApplication/Quota/QuotaPorts.swift#L62) · [usage_queries.rs](https://github.com/nguyenphutrong/quotio/blob/72d0060024333009ed525ad88555940a5aa550c8/apps/cli/src/server/usage_queries.rs#L11) · [依赖或运行条件](https://github.com/nguyenphutrong/quotio/blob/72d0060024333009ed525ad88555940a5aa550c8/Packages/QuotioCore/Package.swift)

额度端口把发起查询与读写历史快照分开。CLI 查询对象带供应商和账号标识，因此同一个聚合页可以保留上次读数，同时说明本次刷新是否成功。

**可复用之处**　管理账号、显示额度和启动监控 CLIProxyAPI 是不同职责。对照它和 07 时，只把账号操作、快照及交互算作本项目提供的功能。转发协议和重试须回到相应网关版本核实。

**限制与代价**　核对的是稳定版 macOS ZIP，仓库另有预发布序列。核心清单要求 macOS 14，不能将存在 CLI 入口当成已有 ARM Linux 发布包。设备端必须另证可用的授权来源。

**复核表 05、08、09**　Grok 读取器将周使用百分比折算为剩余比例并提取重置时间，按需消费上限另列。周窗口和结束时间可解析但使用比例缺失时，源码按已用零计算，有显示满额的风险。另在 CLI 的 ClawRouter 适配器确认月预算和 actualCostMicros，不能据此声称每个订阅都提供美元账单。

依据见 [Grok 周窗](https://github.com/nguyenphutrong/quotio/blob/72d0060024333009ed525ad88555940a5aa550c8/Packages/QuotioCore/Sources/QuotioInfrastructure/Quota/GrokQuotaFetcher.swift#L136) · [费用字段](https://github.com/nguyenphutrong/quotio/blob/72d0060024333009ed525ad88555940a5aa550c8/apps/cli/src/providers/catalog/gateways.rs#L330)。

**适配判断**　Go 参考，Go+ 参考。对照管理面与网关的分工。[发行物核查](#发行包核验记录)中的 04 号样本只反映所选制品。

### 05 Headroom

**双平台账号调度**　[pauldomanski/headroom](https://github.com/pauldomanski/headroom) · [v0.4.0](https://github.com/pauldomanski/headroom/releases/tag/v0.4.0) · 2026 年 07 月 14 日 · 版本提交 [719d6f287b](https://github.com/pauldomanski/headroom/commit/719d6f287b0eae72788e67c5d09a086560ba43c5) · [MIT](https://github.com/pauldomanski/headroom/blob/719d6f287b0eae72788e67c5d09a086560ba43c5/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 12 月 07 日。Python，标准库、Claude 或 Codex CLI。本地状态、账号环境及命令行。

**源码核查**　[route.py](https://github.com/pauldomanski/headroom/blob/719d6f287b0eae72788e67c5d09a086560ba43c5/headroom/route.py#L37) · [collect.py](https://github.com/pauldomanski/headroom/blob/719d6f287b0eae72788e67c5d09a086560ba43c5/headroom/collect.py#L117) · [依赖或运行条件](https://github.com/pauldomanski/headroom/blob/719d6f287b0eae72788e67c5d09a086560ba43c5/README.md)

路由逻辑将认证失效与订阅到限分别处理。匹配错误文字只是一条线索，身份错误优先于限额提示，不确定的网络状态也有独立处理。采集侧考虑禁止跟随重定向和等待重试的时刻。

**可复用之处**　适合对照相近错误的不同结果。例如同一错误中同时出现账号无效与额度字样，界面应要求核对身份，不应宣告其他账号可以接管。

**限制与代价**　项目说明给出 Python 3.9 以上、macOS 或 Linux 和现有 CLI 等条件。标准库入口很小仍需另计 CLI 的体积和授权。仅取得源码归档，没有把它当成可安装发行物。

**复核表 12**　pick 按可用性和已知余量挑选下一身份，Codex 路径对余量评分。一个命令启动时只选一个身份。属于按条件选优，不属于在健康目标间轮询或按权重分摊。

依据见 [余量排序](https://github.com/pauldomanski/headroom/blob/719d6f287b0eae72788e67c5d09a086560ba43c5/headroom/route.py#L385) · [交互启动](https://github.com/pauldomanski/headroom/blob/719d6f287b0eae72788e67c5d09a086560ba43c5/headroom/route.py#L781)。

**适配判断**　Go 参考，Go+ 参考。比较拒绝切号的情况。[发行物核查](#发行包核验记录)中的 05 号样本只反映所选制品。

### 06 Tracker

**多来源额度命令行**　[SakethKanchi/tracker](https://github.com/SakethKanchi/tracker) · [v0.3.0](https://github.com/SakethKanchi/tracker/releases/tag/v0.3.0) · 2026 年 08 月 29 日 · 版本提交 [54b8b1495f](https://github.com/SakethKanchi/tracker/commit/54b8b1495f49590985d2eba70334d8b7cc9d5df3) · [MIT](https://github.com/SakethKanchi/tracker/blob/54b8b1495f49590985d2eba70334d8b7cc9d5df3/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 08 月 29 日。Python，HTTPX、Rich。SQLite、刷新状态及本机凭据。

**源码核查**　[usage.py](https://github.com/SakethKanchi/tracker/blob/54b8b1495f49590985d2eba70334d8b7cc9d5df3/src/tracker/usage.py#L34) · [store.py](https://github.com/SakethKanchi/tracker/blob/54b8b1495f49590985d2eba70334d8b7cc9d5df3/src/tracker/store.py#L107) · [依赖或运行条件](https://github.com/SakethKanchi/tracker/blob/54b8b1495f49590985d2eba70334d8b7cc9d5df3/pyproject.toml)

采集入口按账号分派处理，区分强制刷新、过期和限流等待。SQLite 层为用量样本、Token 记录、限流事件及最近状态设置不同操作，还包含重复记录清理。

**可复用之处**　其界面把多个账号摆在同一列表，适合检查“读数可见但尚不能刷新”和“从未取得”是否容易分辨。项目凭据查询应再细分为仅调用、可读余额及团队管理。

**限制与代价**　评估的是 ai-quota-tracker 包。通用 wheel 不能解决所有平台的登录来源。不能照搬已有终端的授权文件、聊天机器人或其他外部上报环节，实际可复用部分限于后续获批的组件。

**复核表 05、08、09**　此版注册表包含 Gemini 和 Grok，未列 Antigravity。Gemini 实现校验 AI Studio 项目 Key 并读取模型列表，不能得出个人套餐余量。Grok 解析器以每美元十亿 ticks 换算，零或缺失时估价字段为空。汇总前需区分缺样和确认零费用，不将其推广为所有平台共用的定价表。

依据见 [来源枚举](https://github.com/SakethKanchi/tracker/blob/54b8b1495f49590985d2eba70334d8b7cc9d5df3/src/tracker/store.py#L17) · [Gemini 查询](https://github.com/SakethKanchi/tracker/blob/54b8b1495f49590985d2eba70334d8b7cc9d5df3/src/tracker/providers/gemini.py#L1) · [Grok 换算](https://github.com/SakethKanchi/tracker/blob/54b8b1495f49590985d2eba70334d8b7cc9d5df3/src/tracker/providers/grok.py#L289)。

**适配判断**　Go 需移植，Go+ 需移植。复核失败后是否保留旧值。[发行物核查](#发行包核验记录)中的 06 号样本只反映所选制品。

## API 网关详评

[回到专项对比导航](#专项对比导航) · [表 01 项目与维护](#表-01-项目与维护) · [表 15 双机型适配](#表-15-双机型适配)

### 07 CLIProxyAPI

后续[开发机专项](gateway-evaluation.md#协议与计量)使用同一提交构建了 ARMv7 无插件程序。
该程序并非上游发行的 V7 文件，未连接设备。Gemini 到 Messages 的流式用量缺失仍阻断准入。

**多协议代理及 SDK**　[router-for-me/CLIProxyAPI](https://github.com/router-for-me/CLIProxyAPI) · [v8.1.32](https://github.com/router-for-me/CLIProxyAPI/releases/tag/v8.1.32) · 2026 年 12 月 19 日 · 版本提交 [bdfbde680e](https://github.com/router-for-me/CLIProxyAPI/commit/bdfbde680ea9ab11d8d8565cf4dc451234caea05) · [MIT](https://github.com/router-for-me/CLIProxyAPI/blob/bdfbde680ea9ab11d8d8565cf4dc451234caea05/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 12 月 20 日。Go，Gin、选择器、可选插件。配置、授权目录、内存用量队列。

**源码核查**　[selector.go](https://github.com/router-for-me/CLIProxyAPI/blob/bdfbde680ea9ab11d8d8565cf4dc451234caea05/sdk/cliproxy/auth/selector.go#L870) · [server_routes.go](https://github.com/router-for-me/CLIProxyAPI/blob/bdfbde680ea9ab11d8d8565cf4dc451234caea05/internal/api/server_routes.go) · [依赖或运行条件](https://github.com/router-for-me/CLIProxyAPI/blob/bdfbde680ea9ab11d8d8565cf4dc451234caea05/go.mod)

源码按模型与当前可用性筛选凭据，再按优先级形成选择范围。轮询、加权轮询和优先使用前项具有不同的正常请求分布。只调整优先级并不能证明客户端只能到达所授权的组。

**可复用之处**　同版普通包与无插件包均为 ARM64。两者的动态依赖不同，应分别比较插件是否真的必需。管理 API v8 可用于核对实际策略和冷却状态。用量队列读取即移除，消费后异常退出会带来历史缺口。

**限制与代价**　必须排除未批准的插件、原始配置导出、附带完整密钥的统计和任意上游调用。服务于 API Key 的路径与订阅登录分别验收。即使策略显示手动，也要确认底层不会在失败后换到其他账号。

**适配判断**　Go 需移植，Go+ 需移植。优先核对 ARM32 与硬隔离。[发行物核查](#发行包核验记录)中的 07 号样本只反映所选制品。

### 08 Bifrost

**多供应商核心与 HTTP 服务**　[maximhq/bifrost](https://github.com/maximhq/bifrost) · [transports/v2.9.2](https://github.com/maximhq/bifrost/releases/tag/transports/v2.9.2) · 2026 年 12 月 18 日 · 版本提交 [8dd4e5ce78](https://github.com/maximhq/bifrost/commit/8dd4e5ce78e8571546a0020561ae66b141cc4ceb) · [Apache-2.0](https://github.com/maximhq/bifrost/blob/8dd4e5ce78e8571546a0020561ae66b141cc4ceb/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 12 月 20 日。Go，fasthttp、gRPC、HTTP 层 SQLite。核心库与服务、可选治理插件。

**源码核查**　[bifrost.go](https://github.com/maximhq/bifrost/blob/8dd4e5ce78e8571546a0020561ae66b141cc4ceb/core/bifrost.go#L5827) · [Dockerfile](https://github.com/maximhq/bifrost/blob/8dd4e5ce78e8571546a0020561ae66b141cc4ceb/transports/Dockerfile) · [依赖或运行条件](https://github.com/maximhq/bifrost/blob/8dd4e5ce78e8571546a0020561ae66b141cc4ceb/transports/go.mod)

核心的回退资格判断区分调用方明确列出的链和根据模型目录推断的链。失败类型影响是否尝试其他目标，后续还会准备下一次模型请求。需要检查未显式允许的模型能否经推断链被选中。

**可复用之处**　本次核对 HTTP 2.9.2 的源码和该版本引用的 core 1.21.0 模块。核心适合比较多供应商、流式处理和失败分类。虚拟密钥、预算、管理页面及存储应逐层核实启用条件和开源范围。

**限制与代价**　Go 模块 ZIP 是源码。HTTP 构建文件开启 CGO 并链接 SQLite，不能把核心包的体量或上游基准当成设备服务开销。还须单独核对关闭不需要的插件和外发记录后能保留下来的功能。

**复核表 05、12**　内置供应商表有 Gemini 和 xAI，未列 Antigravity 登录。核心回退按请求判断，按响应头设置跨请求冷却、到时重新尝试的能力见企业版熔断器说明。不能把企业功能计入本次开源核心的现成能力。

依据见 [供应商表](https://github.com/maximhq/bifrost/blob/8dd4e5ce78e8571546a0020561ae66b141cc4ceb/core/schemas/bifrost.go#L54) · [核心回退](https://github.com/maximhq/bifrost/blob/8dd4e5ce78e8571546a0020561ae66b141cc4ceb/core/bifrost.go#L5827) · [企业版冷却](https://github.com/maximhq/bifrost/blob/8dd4e5ce78e8571546a0020561ae66b141cc4ceb/docs/enterprise/circuit-breaker.mdx#L9)。

**适配判断**　Go 需移植，Go+ 需移植。分开评估核心及 HTTP 服务。[发行物核查](#发行包核验记录)中的 08 号样本只反映所选制品。

### 09 Inference Gateway

**轻量模型网关**　[inference-gateway/inference-gateway](https://github.com/inference-gateway/inference-gateway) · [v0.71.3](https://github.com/inference-gateway/inference-gateway/releases/tag/v0.71.3) · 2026 年 12 月 07 日 · 版本提交 [bd4f28a3bd](https://github.com/inference-gateway/inference-gateway/commit/bd4f28a3bd8fe647bea20f10e047ce61f53ec019) · [Apache-2.0](https://github.com/inference-gateway/inference-gateway/blob/bd4f28a3bd8fe647bea20f10e047ce61f53ec019/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 12 月 15 日。Go，Prometheus、OpenTelemetry、HTTP 客户端。配置、模型池与可选遥测。

**源码核查**　[pool.go](https://github.com/inference-gateway/inference-gateway/blob/bd4f28a3bd8fe647bea20f10e047ce61f53ec019/providers/routing/pool.go#L16) · [proxy.go](https://github.com/inference-gateway/inference-gateway/blob/bd4f28a3bd8fe647bea20f10e047ce61f53ec019/api/proxy.go#L25) · [依赖或运行条件](https://github.com/inference-gateway/inference-gateway/blob/bd4f28a3bd8fe647bea20f10e047ce61f53ec019/go.mod)

模型池对逻辑模型别名使用轮询。文档限定其适用范围在 Chat Completions 且未显式指定供应商的情形。Messages 与 Responses 透传分别限 Anthropic 与 OpenAI，不能将轮询能力推及这两种原生入口。

**可复用之处**　ARMv7 和 ARM64 发布物均可取得。原生代理的源码在启用模型允许或禁用列表时明确拒绝请求。这是验证“统一管控与原生透传能否同时使用”的直接反例。

**限制与代价**　优先验证只针对基础转发和硬件可行性。注册表仅列 Groq 等已配置上游。完整优先队列和分权管理超出当前模型池的职责。不能为了接通某种协议关掉模型权限控制，也不能把 ARM32 文件认定为实机已通过。

**复核表 05、11、12、13**　内置注册表有 Google 和 Groq，后者与 Grok 属于不同服务，未列独立 xAI 或 Antigravity。模型目录中的名称不构成可调用的适配器。已确认图像生成和编辑入口。模型池仅接受轮询，不能据此确认失败后自动重发或跨请求冷却。程序注册推理、模型、探测及指标等入口，没有注册本项目所需的完整账号与策略管理面。

依据见 [内置注册表](https://github.com/inference-gateway/inference-gateway/blob/bd4f28a3bd8fe647bea20f10e047ce61f53ec019/providers/registry/registry_data.go#L75) · [模型池策略](https://github.com/inference-gateway/inference-gateway/blob/bd4f28a3bd8fe647bea20f10e047ce61f53ec019/providers/routing/pool.go#L75) · [HTTP 路由](https://github.com/inference-gateway/inference-gateway/blob/bd4f28a3bd8fe647bea20f10e047ce61f53ec019/cmd/gateway/main.go#L357) · [指标服务](https://github.com/inference-gateway/inference-gateway/blob/bd4f28a3bd8fe647bea20f10e047ce61f53ec019/cmd/gateway/main.go#L140)。

**适配判断**　Go 待验证，Go+ 已测[回环与启动](#实机验证)。4 路合成流上游峰值为 4。健康就绪与模型发现成功不能证明厂商授权。[发行物核查](#发行包核验记录)中的 09 号样本只反映所选制品。

### 10 LiteLLM

**路由库与网关服务**　[BerriAI/litellm](https://github.com/BerriAI/litellm) · [v1.114.2](https://github.com/BerriAI/litellm/releases/tag/v1.114.2) · 2026 年 12 月 19 日 · 版本提交 [262abf4f94](https://github.com/BerriAI/litellm/commit/262abf4f94f480c68fa062ce63c3765d0ed68903) · [MIT，企业另计](https://github.com/BerriAI/litellm/blob/262abf4f94f480c68fa062ce63c3765d0ed68903/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 12 月 20 日。Python、Rust，OpenAI、HTTPX、tiktoken、原生扩展。Router、Proxy、可选数据库及缓存。

**源码核查**　[router.py](https://github.com/BerriAI/litellm/blob/262abf4f94f480c68fa062ce63c3765d0ed68903/litellm/router.py) · [proxy_server.py](https://github.com/BerriAI/litellm/blob/262abf4f94f480c68fa062ce63c3765d0ed68903/litellm/proxy/proxy_server.py) · [依赖或运行条件](https://github.com/BerriAI/litellm/blob/262abf4f94f480c68fa062ce63c3765d0ed68903/pyproject.toml)

Router 的请求选择、回退、重试及冷却配置与 Proxy 的服务入口、鉴权和费用管理分属不同边界。只引入路由库不会自动获得团队管理和持久化账单。

**可复用之处**　已核对的 A64 wheel 内有 Rust 共享库。其条件依赖还涉及 tiktoken 等平台包。官方生产配置给出的每 worker 压测起点仅适用于所述服务配置，不能解释为 Python 路由库的最小内存。

**限制与代价**　若要使用虚拟密钥和团队预算，完整的数据库、连接池及后台任务必须纳入设备预算。开源主体和 enterprise 目录许可分开。ARMv7 wheel 缺口和设备进程树资源尚未解决。

**复核表 05**　Interactions 的代理示例将 Antigravity 用作 Google Agent 的基础模型或配置类型。可表达该托管服务请求，文档示例不能证明个人 Antigravity 账号可以第三方登录或读取套餐余量。

依据见 [代理示例](https://github.com/BerriAI/litellm/blob/262abf4f94f480c68fa062ce63c3765d0ed68903/litellm/proxy/google_endpoints/agents_endpoints.py#L206) · [Agent 参数](https://github.com/BerriAI/litellm/blob/262abf4f94f480c68fa062ce63c3765d0ed68903/litellm/interactions/agents/main.py#L289)。

**适配判断**　Go 参考，Go+ 参考。比较路由语义及计价维度。[发行物核查](#发行包核验记录)中的 10 号样本只反映所选制品。

### 11 New API

**渠道管理平台**　[QuantumNous/new-api](https://github.com/QuantumNous/new-api) · [v1.0.0-rc.53](https://github.com/QuantumNous/new-api/releases/tag/v1.0.0-rc.53) · 2026 年 12 月 17 日 · 版本提交 [0143253591](https://github.com/QuantumNous/new-api/commit/0143253591179419b6a1a374ee8e350018dd6c66) · [AGPL-3.0](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 12 月 19 日。Go、网页，Gin、SQLite 驱动、可选 Redis。数据库、渠道管理及统计。

**源码核查**　[channel_select.go](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/service/channel_select.go#L87) · [relay-router.go](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/router/relay-router.go#L95) · [依赖或运行条件](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/go.mod)

选择渠道时不仅检查用户组，还包含自动分组、跨组重试和渠道约束。人工审查应覆盖账号组已经用尽、其他组可达但未批准的情况。只确认前一次请求在正确组内不足以证明备用路径同样受限。

**可复用之处**　路由表可逐项对照 Messages、Responses 和 Gemini 入口。源码中 Messages 的计数入口有明确停用注释，不能从支持消息调用推断所有配套端点都存在。

**限制与代价**　本次版本带 rc 标识，不能写成正式稳定版。需核对模型插件、凭据、账本及鉴权依赖。修改后提供界面的授权声明和原项目链接要求另查对应版本的 README 与 NOTICE。

**复核表 05**　固定版本的渠道类型分别列出 Gemini 和 xAI，未列 Antigravity 专属渠道。用户自配兼容地址或额外插件不计入内置的个人订阅授权范围。

依据见 [渠道枚举](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/constant/channel.go#L28) · [渠道名称](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/constant/channel.go#L169)。

**适配判断**　Go 需移植，Go+ 需移植。评估管理粒度和组内隔离。[发行物核查](#发行包核验记录)中的 11 号样本只反映所选制品。

#### relay 与 RelayKit 的复用边界

**补充结论**　直接引用主仓 `relay/` 仍会引入 [New API 的公共代码](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/relay/common/relay_info.go#L11-L21)。
独立的 [RelayKit](gateway-evaluation.md#new-api-relaykit-独立组件评估) 只承担协议数据转换。
它沿用第 11 项的项目归属，不加入网关或嵌入库排名，原评分仅描述完整网关。

| 证据 | 结果 | 对选型的影响 |
| --- | --- | --- |
| [构建和上游测试](gateway-evaluation.md#独立构建与上游测试) | v0.3.9 和 rc.53 内置快照在 AMD64、QEMU ARMv7 每架构分别通过 219 项和 221 项顶层测试 | 可以按独立模块复核。源码体量不能用于估算宿主内存，双机型未验 |
| [客户端计量](gateway-evaluation.md#流式计量为何未通过) | Gemini 客户端调用 Messages，上游输入 4、输出 2，末事件预期快照为输入 0、输出 2 | 转换结果不满足本项目计量要求，不能用测试通过率抵消 |
| [路线取舍](gateway-evaluation.md#失败后的路线对比) | 可复用转换、诊断和累计状态，宿主仍需承担传输、鉴权、路由及计量 | 优先验证原版库与宿主的计量一致性。AGPL-3.0 分发条件、版本升级和自研范围均待复核 |

### 12 Sub2API

**账号池调度与控制台**　[Wei-Shaw/sub2api](https://github.com/Wei-Shaw/sub2api) · [v0.2.30](https://github.com/Wei-Shaw/sub2api/releases/tag/v0.2.30) · 2026 年 12 月 17 日 · 版本提交 [bbdd6de938](https://github.com/Wei-Shaw/sub2api/commit/bbdd6de93857a7c3c1a678488f9a963ba4406896) · [LGPL-3.0+](https://github.com/Wei-Shaw/sub2api/blob/bbdd6de93857a7c3c1a678488f9a963ba4406896/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 12 月 19 日。Go、网页，PostgreSQL、Redis、后台服务。账号状态、持久账本、缓存和队列。

**源码核查**　[failover_loop.go](https://github.com/Wei-Shaw/sub2api/blob/bbdd6de93857a7c3c1a678488f9a963ba4406896/backend/internal/handler/failover_loop.go#L65) · [gateway.go](https://github.com/Wei-Shaw/sub2api/blob/bbdd6de93857a7c3c1a678488f9a963ba4406896/backend/internal/server/routes/gateway.go) · [依赖或运行条件](https://github.com/Wei-Shaw/sub2api/blob/bbdd6de93857a7c3c1a678488f9a963ba4406896/backend/go.mod)

错误处理把同账号重试、临时不可调度及切换分开，还检查上游提示、重试次数与有效时间窗。WebSocket 另有判断，普通 HTTP 成功不能证明长连接安全。

**可复用之处**　评价管理效果时要区分账号暂不可用、单次请求的临时错误和长期额度问题。逐请求记录实际参与的尝试才能判断一条逻辑请求是否带来多次成本。

**限制与代价**　ARM64 归档只覆盖应用部分。数据库、缓存和更新恢复都要留在同一设备，未确认整套负载能满足任一机型。软件可管理订阅不能证明目标平台允许第三方代转。

**复核表 08**　UsageInfo 的范围随账号而异。Antigravity 按共享模型组记录五小时和周窗口。另有按模型的余额与重置数据。Grok 的字段区分从响应头得到的被动请求窗、Token 窗、等待时间以及本地统计。没有返回窗口的账号不能沿用同组其他身份的值。

依据见 [共享窗口](https://github.com/Wei-Shaw/sub2api/blob/bbdd6de93857a7c3c1a678488f9a963ba4406896/backend/internal/service/account_usage_service.go#L181) · [用量字段](https://github.com/Wei-Shaw/sub2api/blob/bbdd6de93857a7c3c1a678488f9a963ba4406896/backend/internal/service/account_usage_service.go#L222) · [Grok 快照](https://github.com/Wei-Shaw/sub2api/blob/bbdd6de93857a7c3c1a678488f9a963ba4406896/backend/internal/service/account_usage_service.go#L242)。

**适配判断**　Go 参考，Go+ 参考。比较失败分类和时间预算。[发行物核查](#发行包核验记录)中的 12 号样本只反映所选制品。

### 13 9Router

**多账号组合网关**　[decolua/9router](https://github.com/decolua/9router) · [v0.6.3](https://github.com/decolua/9router/releases/tag/v0.6.3) · 2026 年 12 月 15 日 · 版本提交 [44e0aa4ffa](https://github.com/decolua/9router/commit/44e0aa4ffabc1ea8665b12a5de2a5bfb127a9cfd) · [MIT](https://github.com/decolua/9router/blob/44e0aa4ffabc1ea8665b12a5de2a5bfb127a9cfd/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 12 月 15 日。JS、Node，React、数据库适配层、CLI。配置库、账号及网页管理。

**源码核查**　[combo.js](https://github.com/decolua/9router/blob/44e0aa4ffabc1ea8665b12a5de2a5bfb127a9cfd/open-sse/services/combo.js#L19) · [accountFallback.js](https://github.com/decolua/9router/blob/44e0aa4ffabc1ea8665b12a5de2a5bfb127a9cfd/open-sse/services/accountFallback.js) · [依赖或运行条件](https://github.com/decolua/9router/blob/44e0aa4ffabc1ea8665b12a5de2a5bfb127a9cfd/package.json)

组合处理在部分成功响应上先观察流中是否存在有效内容，再决定如何使用已读前缀。HTTP 成功、拿到首段、完整生成和可确认计量是不同条件，测试需要发送只有结束标志的空流。

**可复用之处**　按能力调整模型顺序和检测空流可分别验证，重点是识别已输出的工具事件，避免误判为空。

**版本核对**　同一项目在 GitHub Latest 和 npm latest 指向不同版本。本次用 npm 的 0.6.3 对照同标签源码，另保留 0.5.35 归档。新包需要较新的 Node，直接依赖条数也有变化。

**限制与代价**　上游将不同价位目标之间的自动回退作为功能。项目要求不得静默从订阅转为付费，必须能禁止未批准的候选和副作用。需要复核数据库驱动、运行期间下载及无外部面板时的行为。

**复核表 09、13**　用量库按提供方、模型与 Token 查价，缺输入、没有匹配价格或计算异常都会返回零。这个字段不能单独证明免费。控制台守卫区分公开路径、强制认证和受登录开关影响的路径，模型入口另有调用鉴权。未据此确认统计只读与业务管理员之间可按对象授权。此结论限定于被审 Git 提交，npm 同版本源码标识不同。

依据见 [费用计算](https://github.com/decolua/9router/blob/44e0aa4ffabc1ea8665b12a5de2a5bfb127a9cfd/src/lib/db/repos/usageRepo.js#L137) · [计价单位](https://github.com/decolua/9router/blob/44e0aa4ffabc1ea8665b12a5de2a5bfb127a9cfd/open-sse/providers/pricing.js#L1) · [路由分区](https://github.com/decolua/9router/blob/44e0aa4ffabc1ea8665b12a5de2a5bfb127a9cfd/src/dashboardGuard.js#L22) · [身份检查](https://github.com/decolua/9router/blob/44e0aa4ffabc1ea8665b12a5de2a5bfb127a9cfd/src/dashboardGuard.js#L236)。

**适配判断**　Go 参考，Go+ 参考。先复核跨费用策略。[发行物核查](#发行包核验记录)中的 13 号样本只反映所选制品。

### 14 One API

**密钥与渠道分发**　[songquanpeng/one-api](https://github.com/songquanpeng/one-api) · [v0.6.10](https://github.com/songquanpeng/one-api/releases/tag/v0.6.10) · 2025 年 02 月 02 日 · 版本提交 [3915ce9814](https://github.com/songquanpeng/one-api/commit/3915ce9814b8261a1ab13ed93adec58b463cd75c) · [MIT](https://github.com/songquanpeng/one-api/blob/3915ce9814b8261a1ab13ed93adec58b463cd75c/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 01 月 09 日。Go、网页，SQLite、可选其他数据库。渠道、令牌、用户额度。

**源码核查**　[relay.go](https://github.com/songquanpeng/one-api/blob/3915ce9814b8261a1ab13ed93adec58b463cd75c/controller/relay.go#L105) · [relay.go](https://github.com/songquanpeng/one-api/blob/3915ce9814b8261a1ab13ed93adec58b463cd75c/router/relay.go) · [依赖或运行条件](https://github.com/songquanpeng/one-api/blob/3915ce9814b8261a1ab13ed93adec58b463cd75c/go.mod)

shouldRetry 判断指定渠道时直接停止重试。该版本对限流与服务端错误允许重试，对请求错误中的 400 单独拒绝，其他非成功响应仍需检查。不能把所有认证、余额及权限错误都按临时故障处理。

**可复用之处**　适合与 New API 的分组和渠道约束做同场景比较。先明确测试的是用户指定渠道还是优先队列，随后观察失败时会不会改发第二个目标。

**限制与代价**　抽查的单文件没有在发行页取得上游摘要，只记录本地散列。发布物较旧，最新预览标记与被审版本分列。原生 Messages、Responses 与新版计量均需单独证据。

**复核表 05、10、11**　渠道枚举有 Gemini 和 xAI。抽查的中转路由注册 Chat，未注册独立 Responses、根级 Messages 或原生 Gemini generateContent。线程下的消息占位路由也不能算作 Anthropic 入口。请求有多条消息和图像 URL 的解析路径，能否完整保留图像取决于所选适配器。没有证明会跨上游延续服务端会话。

依据见 [渠道清单](https://github.com/songquanpeng/one-api/blob/3915ce9814b8261a1ab13ed93adec58b463cd75c/relay/channeltype/define.go#L28) · [路由表](https://github.com/songquanpeng/one-api/blob/3915ce9814b8261a1ab13ed93adec58b463cd75c/router/relay.go#L20) · [多轮消息](https://github.com/songquanpeng/one-api/blob/3915ce9814b8261a1ab13ed93adec58b463cd75c/relay/model/general.go#L26) · [图像内容](https://github.com/songquanpeng/one-api/blob/3915ce9814b8261a1ab13ed93adec58b463cd75c/relay/model/message.go#L65)。

**适配判断**　Go 需移植，Go+ 需移植。作为旧版渠道语义基线。[发行物核查](#发行包核验记录)中的 14 号样本只反映所选制品。

### 15 Portkey Gateway

**可组合 HTTP 网关**　[Portkey-AI/gateway](https://github.com/Portkey-AI/gateway) · [v1.15.2](https://github.com/Portkey-AI/gateway/releases/tag/v1.15.2) · 2026 年 01 月 12 日 · 版本提交 [ca7712947e](https://github.com/Portkey-AI/gateway/commit/ca7712947ec8c0887803990b746740d36011c697) · [MIT](https://github.com/Portkey-AI/gateway/blob/ca7712947ec8c0887803990b746740d36011c697/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 11 月 20 日。TypeScript，Hono、ws、zod、ioredis。运行时、可选缓存与观测。

**源码核查**　[retryHandler.ts](https://github.com/Portkey-AI/gateway/blob/ca7712947ec8c0887803990b746740d36011c697/src/handlers/retryHandler.ts#L54) · [index.ts](https://github.com/Portkey-AI/gateway/blob/ca7712947ec8c0887803990b746740d36011c697/src/index.ts#L133) · [依赖或运行条件](https://github.com/Portkey-AI/gateway/blob/ca7712947ec8c0887803990b746740d36011c697/package.json)

源码分别注册 Messages、Chat Completions 和 Responses，另有计数及若干响应状态操作。重试函数接受可重试状态列表，并处理等待时长。入口存在不保证它对每个上游都等价。

**可复用之处**　适合验证 托管控制台之外可单独使用的 HTTP 功能。多目标回退、重试与调用方 SDK 叠加时，应逐次核实名义上限和真正发出的请求数。

**限制与代价**　npm 体积没有囊括 Node、依赖和可选存储。须查清开源网关自身能否提供完整管理、脱敏、费用归属和本地保存，不能直接引用云平台的功能清单。

**复核表 04、05、08、10、12、13、15**　开源服务注册 Chat、Responses 和 Messages。Google 和 xAI 属于上游，未列 Antigravity 登录。通用代理不等于原生 Gemini 路由。预请求校验器由运行环境注入，Redis 令牌桶决定放行和等待，均不提供个人订阅余额。Retry-After 用于同一调用内的重试等待。根页面是文本响应，入口文件未提供完整的本地配置控制台，外部管理产品不计入该开源包。

依据见 [入口与根页面](https://github.com/Portkey-AI/gateway/blob/ca7712947ec8c0887803990b746740d36011c697/src/index.ts#L92) · [供应商常量](https://github.com/Portkey-AI/gateway/blob/ca7712947ec8c0887803990b746740d36011c697/src/globals.ts#L51) · [预算钩子](https://github.com/Portkey-AI/gateway/blob/ca7712947ec8c0887803990b746740d36011c697/src/handlers/services/preRequestValidatorService.ts#L6) · [令牌桶](https://github.com/Portkey-AI/gateway/blob/ca7712947ec8c0887803990b746740d36011c697/src/shared/services/cache/utils/rateLimiter.ts#L41) · [等待处理](https://github.com/Portkey-AI/gateway/blob/ca7712947ec8c0887803990b746740d36011c697/src/handlers/retryHandler.ts#L121)。

**适配判断**　Go 需移植，Go+ 需移植。复核原生入口和可取消性。[发行物核查](#发行包核验记录)中的 15 号样本只反映所选制品。

### 16 Helicone AI Gateway

**Rust 模型网关**　[Helicone/ai-gateway](https://github.com/Helicone/ai-gateway) · [v0.2.0-beta.30](https://github.com/Helicone/ai-gateway/releases/tag/v0.2.0-beta.30) · 2025 年 07 月 21 日 · 版本提交 [081f310be7](https://github.com/Helicone/ai-gateway/commit/081f310be779f27122e6038e81e2359c44db4ecb) · [Apache-2.0¹](https://github.com/Helicone/ai-gateway/blob/081f310be779f27122e6038e81e2359c44db4ecb/LICENSE)

**维护与运行条件**　未标为归档，推送于 2025 年 11 月 21 日。Rust，Cargo、TLS、HTTP 路由。映射、负载均衡和可选缓存。

**源码核查**　[router.rs](https://github.com/Helicone/ai-gateway/blob/081f310be779f27122e6038e81e2359c44db4ecb/ai-gateway/src/config/router.rs#L40) · [provider.rs](https://github.com/Helicone/ai-gateway/blob/081f310be779f27122e6038e81e2359c44db4ecb/ai-gateway/src/types/provider.rs#L72) · [依赖或运行条件](https://github.com/Helicone/ai-gateway/blob/081f310be779f27122e6038e81e2359c44db4ecb/Cargo.toml)

RouterConfig 将均衡策略、模型映射、缓存、重试、速率限制和供应商设置分开。请求可以选择后端类型，不能依据存在某供应商枚举推断已经接受该供应商的所有原生请求。

例如[Google 适配器](https://github.com/Helicone/ai-gateway/blob/081f310be779f27122e6038e81e2359c44db4ecb/ai-gateway/src/endpoints/google/generate_contents.rs#L10)里标出的目标是 OpenAI 兼容的 Chat 路径。仅凭文件名 GenerateContents 就勾选原生 Gemini 入口会高估可用范围。

**可复用之处**　适合比较本机上下文是否跨越后端、缓存是否有账号隔离及错误能否分类。缓存命中与上游真实计费必须分开。

**限制与代价**　此次只确认到 beta 发行序列。该发行标签许可文件和 Cargo 清单均指向 Apache-2.0，而默认分支许可证为 GPL-3.0。Linux x64 文件还依赖 OpenSSL。任何复用必须先固定源码、检查变更及再分发条件。

**复核表 04、05、09、10、11、12、13、15**　入站枚举仅有 Chat Completions，Anthropic Messages 是后端映射。Google 分支也发送 Chat 兼容请求。可配置命名兼容目标，不能推定 xAI 或 Antigravity 原生授权。Bedrock 映射示例逐条处理消息、工具与受限格式的图像。限流器按容量和补充周期工作，重试支持固定与指数等待。未见独立的逐账号费用账本或跨请求故障冷却。配置中所列控制面连接不能作为本机内置完整管理网页的证明。

依据见 [入站与映射](https://github.com/Helicone/ai-gateway/blob/081f310be779f27122e6038e81e2359c44db4ecb/ai-gateway/src/endpoints/mod.rs#L58) · [命名提供方](https://github.com/Helicone/ai-gateway/blob/081f310be779f27122e6038e81e2359c44db4ecb/ai-gateway/src/types/provider.rs#L72) · [工具与图像](https://github.com/Helicone/ai-gateway/blob/081f310be779f27122e6038e81e2359c44db4ecb/ai-gateway/src/middleware/mapper/bedrock.rs#L91) · [限流](https://github.com/Helicone/ai-gateway/blob/081f310be779f27122e6038e81e2359c44db4ecb/ai-gateway/src/config/rate_limit.rs#L28) · [重试](https://github.com/Helicone/ai-gateway/blob/081f310be779f27122e6038e81e2359c44db4ecb/ai-gateway/src/config/retry.rs#L15) · [控制面](https://github.com/Helicone/ai-gateway/blob/081f310be779f27122e6038e81e2359c44db4ecb/ai-gateway/src/config/helicone.rs#L31)。

**适配判断**　Go 参考，Go+ 参考。单独复核许可与交叉构建。[发行物核查](#发行包核验记录)中的 16 号样本只反映所选制品。

### 17 Ferro Labs AI Gateway

**原生多策略网关**　[ferro-labs/ai-gateway](https://github.com/ferro-labs/ai-gateway) · [v1.6.3](https://github.com/ferro-labs/ai-gateway/releases/tag/v1.6.3) · 2026 年 12 月 08 日 · 版本提交 [3d0a76c89b](https://github.com/ferro-labs/ai-gateway/commit/3d0a76c89b99f2a348b9515da1b5ed4e6903c190) · [Apache-2.0](https://github.com/ferro-labs/ai-gateway/blob/3d0a76c89b99f2a348b9515da1b5ed4e6903c190/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 12 月 12 日。Go，modernc SQLite、策略组件。可选 SQLite、嵌入控制台。

**源码核查**　[gateway_retry.go](https://github.com/ferro-labs/ai-gateway/blob/3d0a76c89b99f2a348b9515da1b5ed4e6903c190/gateway_retry.go#L18) · [fallback.go](https://github.com/ferro-labs/ai-gateway/blob/3d0a76c89b99f2a348b9515da1b5ed4e6903c190/internal/strategies/fallback.go) · [依赖或运行条件](https://github.com/ferro-labs/ai-gateway/blob/3d0a76c89b99f2a348b9515da1b5ed4e6903c190/go.mod)

目标级 retry 设置决定同一个目标尝试多少次，路由策略另行决定是否访问第二个目标。对照组应在单目标、回退和均衡模式下分别检查，不能把重试开关当作换账号开关。

具体看[默认可重试状态](https://github.com/ferro-labs/ai-gateway/blob/3d0a76c89b99f2a348b9515da1b5ed4e6903c190/internal/strategies/fallback.go#L52)与[One API 判定](https://github.com/songquanpeng/one-api/blob/3915ce9814b8261a1ab13ed93adec58b463cd75c/controller/relay.go#L105)。前者默认识别超时、限流和服务端错误，后者排除指定渠道、400 和成功状态后，仍可能允许其他错误继续。应重点核对 401 与 403 是否会被错误转交其他身份。

**可复用之处**　源码还有条件路由、负载均衡、粘性目标和按成本选择等策略。区分“绑定同一会话”和“按账号永久锁定”可以避免更换目标后先前上下文丢失。

**限制与代价**　发行版是 A64 无解释器 ELF。上游直接 go install 的构建方式可能不带控制台，不能用它替代完整管理服务。宣传的基础内存没有相同 KVM 负载和测量边界，未计作实测。

**复核表 05、10、12**　上游能力表包含 Anthropic、Gemini 和 xAI，没有列出 Antigravity 登录。OpenAI 风格路由明确注册 Chat 和 Responses。其他 v1 路径可能走透明转发，不能把它当作通用 Messages 转换，亦未见原生 Gemini 入口。目标遇限流后保存截至时刻，默认或服务商提示的等待时间有上限，后续选择会跳过仍处于冷却的目标。

依据见 [提供方范围](https://github.com/ferro-labs/ai-gateway/blob/3d0a76c89b99f2a348b9515da1b5ed4e6903c190/providers/README.md#L32) · [入口与透传](https://github.com/ferro-labs/ai-gateway/blob/3d0a76c89b99f2a348b9515da1b5ed4e6903c190/internal/httpserver/router.go#L563) · [冷却写入](https://github.com/ferro-labs/ai-gateway/blob/3d0a76c89b99f2a348b9515da1b5ed4e6903c190/gateway_pipeline.go#L757) · [目标筛选](https://github.com/ferro-labs/ai-gateway/blob/3d0a76c89b99f2a348b9515da1b5ed4e6903c190/gateway_pipeline.go#L389)。

**适配判断**　Go 需移植，Go+ 需移植。对照同组优先级与用户锁定。[发行物核查](#发行包核验记录)中的 17 号样本只反映所选制品。

### 18 Claude Code Router

**多协议客户端路由**　[musistudio/claude-code-router](https://github.com/musistudio/claude-code-router) · [v3.1.6](https://github.com/musistudio/claude-code-router/releases/tag/v3.1.6) · 2026 年 11 月 21 日 · 版本提交 [beff3fc92b](https://github.com/musistudio/claude-code-router/commit/beff3fc92b4e262ade755fab21fd14427a80f54f) · [MIT](https://github.com/musistudio/claude-code-router/blob/beff3fc92b4e262ade755fab21fd14427a80f54f/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 11 月 21 日。TS、Node，better-sqlite3、undici、网关依赖。本地配置、数据库及网页。

**源码核查**　[router-plugin.ts](https://github.com/musistudio/claude-code-router/blob/beff3fc92b4e262ade755fab21fd14427a80f54f/packages/core/src/gateway/core-runtime/router-plugin.ts#L30) · [gateway-service.ts](https://github.com/musistudio/claude-code-router/blob/beff3fc92b4e262ade755fab21fd14427a80f54f/packages/core/src/gateway/application/gateway-service.ts) · [依赖或运行条件](https://github.com/musistudio/claude-code-router/blob/beff3fc92b4e262ade755fab21fd14427a80f54f/package.json)

路由插件处理回退信息、请求体适配与还原。上游列出 Chat、Responses、Messages 和 Gemini 格式。应重点比较协议转换前后工具调用、模型名和错误体是否还能一一对应。

**可复用之处**　配置界面和网关入口有单独分工，适合评估用户如何允许某个组内的备用目标。设置候选顺序时，明确工具请求和普通文本是否共用转换规则。

**限制与代价**　npm 包实际声明 Node 22、better-sqlite3 及外部网关组件。未闭合 ARMv7 原生绑定与全部下游包的适配证据。不能将桌面客户端配置写入或任意插件当成内网管理功能。

**复核表 05、08、13**　提供方预设含 Gemini，未列内置 Antigravity 账号。Codex 映射主次窗口、用量比例及重置字段，Claude 与 Grok 各有独立映射。手动清零本机统计不能改变官方额度。网页管理服务默认绑定回环地址，通过专门授权和来源校验访问 RPC。完整内网分权和敏感操作二次验证不能从网页存在推导出来。

依据见 [预设](https://github.com/musistudio/claude-code-router/blob/beff3fc92b4e262ade755fab21fd14427a80f54f/packages/core/src/providers/presets/index.ts#L1) · [Codex 窗口](https://github.com/musistudio/claude-code-router/blob/beff3fc92b4e262ade755fab21fd14427a80f54f/packages/core/src/agents/local-providers/codex.ts#L51) · [Claude 额度](https://github.com/musistudio/claude-code-router/blob/beff3fc92b4e262ade755fab21fd14427a80f54f/packages/core/src/agents/local-providers/claude-code.ts#L43) · [Grok 额度](https://github.com/musistudio/claude-code-router/blob/beff3fc92b4e262ade755fab21fd14427a80f54f/packages/core/src/agents/local-providers/grok.ts#L65) · [统计清理](https://github.com/musistudio/claude-code-router/blob/beff3fc92b4e262ade755fab21fd14427a80f54f/packages/core/src/usage/store.ts#L319) · [管理服务](https://github.com/musistudio/claude-code-router/blob/beff3fc92b4e262ade755fab21fd14427a80f54f/packages/core/src/web/management-server.ts#L125)。

**适配判断**　Go 需移植，Go+ 需移植。复核协议转换及传递依赖。[发行物核查](#发行包核验记录)中的 18 号样本只反映所选制品。

### 19 OpenCode Router

**OpenCode 定向转发**　[G-Aman/opencode-router](https://github.com/G-Aman/opencode-router) · [v2.3.1](https://github.com/G-Aman/opencode-router/releases/tag/v2.3.1) · 2026 年 11 月 13 日 · 版本提交 [9a8ee1430c](https://github.com/G-Aman/opencode-router/commit/9a8ee1430c823ab4793a5fc0596e82d04abe088c) · [MIT](https://github.com/G-Aman/opencode-router/blob/9a8ee1430c823ab4793a5fc0596e82d04abe088c/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 11 月 13 日。Go，uTLS 及传递库。内嵌界面、会话状态。

**源码核查**　[main.go](https://github.com/G-Aman/opencode-router/blob/9a8ee1430c823ab4793a5fc0596e82d04abe088c/main.go#L1576) · [responses.go](https://github.com/G-Aman/opencode-router/blob/9a8ee1430c823ab4793a5fc0596e82d04abe088c/responses.go) · [依赖或运行条件](https://github.com/G-Aman/opencode-router/blob/9a8ee1430c823ab4793a5fc0596e82d04abe088c/go.mod)

主程序分别注册模型列表、Chat、Messages 和 Responses。README 中的 fallbackModels 针对符合条件的模型失败提供备用顺序，不代表已经具备独立的多平台账号池。

**可复用之处**　在两款已取得 ARM32 ELF 的项目中，这一项的主文件较小，适合做基线对照。应以目标模型、实际供应商和调用授权为依据，分别判断原生转发与转换能力。

**限制与代价**　本次验证限于指定制品和受限客户端入口。上游身份、客户端特有行为和服务条款未核实前不得接入真实流量。即使协议演示通过，仍缺少通用供应商管理和官方订阅授权证据。

**复核表 05、09、10、11、12**　按 OpenCode 模型名识别 Gemini 和 Grok，该路径没有完成对应官方账号的登录。三个请求入口不含 Gemini 原生路由。Messages 和 Responses 解析图像与多轮输入，不能推定服务端历史引用跨目标可续。一个结果拼装分支把输入量固定为 100、输出按空白分词，不能当作厂商 Token 或费用。默认模型按顺序选取，后台探测维护健康清单，限流等待及移出清单均不能证明健康目标之间有轮询或按固定冷却时限回归。

依据见 [路由表](https://github.com/G-Aman/opencode-router/blob/9a8ee1430c823ab4793a5fc0596e82d04abe088c/main.go#L1576) · [模型归类](https://github.com/G-Aman/opencode-router/blob/9a8ee1430c823ab4793a5fc0596e82d04abe088c/models_sync.go#L345) · [Grok 模式](https://github.com/G-Aman/opencode-router/blob/9a8ee1430c823ab4793a5fc0596e82d04abe088c/main.go#L289) · [图像映射](https://github.com/G-Aman/opencode-router/blob/9a8ee1430c823ab4793a5fc0596e82d04abe088c/anthropic.go#L226) · [多轮转换](https://github.com/G-Aman/opencode-router/blob/9a8ee1430c823ab4793a5fc0596e82d04abe088c/responses.go#L374) · [近似用量](https://github.com/G-Aman/opencode-router/blob/9a8ee1430c823ab4793a5fc0596e82d04abe088c/main.go#L1535) · [顺序选择](https://github.com/G-Aman/opencode-router/blob/9a8ee1430c823ab4793a5fc0596e82d04abe088c/models_sync.go#L88) · [健康清单](https://github.com/G-Aman/opencode-router/blob/9a8ee1430c823ab4793a5fc0596e82d04abe088c/models_sync.go#L599)。

**适配判断**　Go 待验证，Go+ 已测[隔离回环](#实机验证)。同上游 4 路时内容生成峰值为 1。非流式客户端也可能触发上游流式请求，须区分两端开销。[发行物核查](#发行包核验记录)中的 19 号样本只反映所选制品。

### 20 Nano LLM Proxy

**轻量密钥池网关**　[kmmuntasir/nano-llm-proxy](https://github.com/kmmuntasir/nano-llm-proxy) · [v0.3.1](https://github.com/kmmuntasir/nano-llm-proxy/releases/tag/v0.3.1) · 2026 年 10 月 15 日 · 版本提交 [043135b33a](https://github.com/kmmuntasir/nano-llm-proxy/commit/043135b33a9f3b9fa9e3acab5083faaf92fb9b83) · [GPL-3.0](https://github.com/kmmuntasir/nano-llm-proxy/blob/043135b33a9f3b9fa9e3acab5083faaf92fb9b83/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 11 月 26 日。Go，modernc SQLite、x/crypto、MCP SDK。单机 SQLite、用量及内嵌界面。

**源码核查**　[pool.go](https://github.com/kmmuntasir/nano-llm-proxy/blob/043135b33a9f3b9fa9e3acab5083faaf92fb9b83/internal/gateway/pool.go#L46) · [responses_endpoint.go](https://github.com/kmmuntasir/nano-llm-proxy/blob/043135b33a9f3b9fa9e3acab5083faaf92fb9b83/internal/gateway/responses_endpoint.go#L13) · [依赖或运行条件](https://github.com/kmmuntasir/nano-llm-proxy/blob/043135b33a9f3b9fa9e3acab5083faaf92fb9b83/go.mod)

priority 顺序优先、priority-daily 按日改变起点、lru 分摊负载，三者含义不同。源码按本地午夜处理日上限，不能套用到五小时滚动窗口或服务商指定的重置时刻。

在[该版本的权限说明](https://github.com/kmmuntasir/nano-llm-proxy/blob/043135b33a9f3b9fa9e3acab5083faaf92fb9b83/README.md#L466)中，客户端调用密钥、网页会话和上游密钥各有不同用途。评审时要分别检查撤销后下一次调用、网页同源写入和上游凭据的本地保护，不能仅验证管理页能登录。

**可复用之处**　同一程序带管理和统计，有利于估算单机数据库的额外成本。模型列表按调用方范围约束，仍应独立核对直接请求隐藏模型时是否同样拒绝。

**限制与代价**　[上游密钥保存说明](https://github.com/kmmuntasir/nano-llm-proxy/blob/043135b33a9f3b9fa9e3acab5083faaf92fb9b83/README.md#L474)明确指出 SQLite 中的上游凭据没有信封加密。当前形态不满足项目的静态保护要求。Responses 处理程序限定 zen 的部分模型，其他目标明确拒绝。不能把 Chat 或 Anthropic 兼容能力延伸成四平台全覆盖。附加网页工具、外部模型目录和管理授权应分别评估。

**复核表 05、09、10**　显式提供 xAI 预设。Gemini 只能按自定义兼容目标评估，不据此认定原生 Gemini 或 Antigravity 登录。路由注册三个推理入口，未列原生 generateContent。用量概览按请求、错误、输入、输出、缓存和延迟汇总。缓存读取已包含在输入中。该报表没有厂商发票金额或账单匹配字段。

依据见 [供应商预设](https://github.com/kmmuntasir/nano-llm-proxy/blob/043135b33a9f3b9fa9e3acab5083faaf92fb9b83/internal/gateway/providerspec.go#L254) · [自定义转发](https://github.com/kmmuntasir/nano-llm-proxy/blob/043135b33a9f3b9fa9e3acab5083faaf92fb9b83/internal/gateway/providerspec.go#L281) · [路由表](https://github.com/kmmuntasir/nano-llm-proxy/blob/043135b33a9f3b9fa9e3acab5083faaf92fb9b83/internal/gateway/routes.go#L22) · [概览字段](https://github.com/kmmuntasir/nano-llm-proxy/blob/043135b33a9f3b9fa9e3acab5083faaf92fb9b83/internal/store/usage_report.go#L79)。

**适配判断**　Go 需移植，Go+ 需移植。验证每日切换与授权相容性。[发行物核查](#发行包核验记录)中的 20 号样本只反映所选制品。

## 可嵌入库详评

[回到专项对比导航](#专项对比导航) · [表 01 项目与维护](#表-01-项目与维护) · [表 15 双机型适配](#表-15-双机型适配)

### 21 Any-LLM

**多供应商调用库**　[mozilla-ai/any-llm](https://github.com/mozilla-ai/any-llm) · [1.59.2](https://github.com/mozilla-ai/any-llm/releases/tag/1.59.2) · 2026 年 12 月 19 日 · 版本提交 [c2bc1db7b6](https://github.com/mozilla-ai/any-llm/commit/c2bc1db7b6683bde7833a10290212ac104b06034) · [Apache-2.0](https://github.com/mozilla-ai/any-llm/blob/c2bc1db7b6683bde7833a10290212ac104b06034/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 12 月 19 日。Python，OpenAI、Anthropic、Pydantic、HTTPX。按供应商加载客户端。

**源码核查**　[any_llm.py](https://github.com/mozilla-ai/any-llm/blob/c2bc1db7b6683bde7833a10290212ac104b06034/src/any_llm/any_llm.py#L338) · [registry.py](https://github.com/mozilla-ai/any-llm/blob/c2bc1db7b6683bde7833a10290212ac104b06034/src/any_llm/providers/registry.py) · [依赖或运行条件](https://github.com/mozilla-ai/any-llm/blob/c2bc1db7b6683bde7833a10290212ac104b06034/pyproject.toml)

工厂方法按供应商创建客户端。统一类型中分别处理普通完成、流式分块和嵌入请求。源码目录包含 OpenAI、Anthropic、Gemini 与 xAI 适配，实际模型能用哪些输入还要查具体类。

**可复用之处**　同一套调用接口可以减少逐家对照时的概念差异。比较是否支持 Responses 时要检查返回类型与增量事件，不能根据支持普通 completion 就标成全协议网关。

**限制与代价**　本次只统计 any-llm-sdk。README 提到的独立网关不计入该 wheel。四家同时启用时的额外依赖、事件循环及用量字段转换均须核实，未提供设备账号管理闭环。

**复核表 05、12**　可按供应商创建实例，内置注册与适配目录没有专属 Antigravity 登录。max_retries 是否生效由提供方决定，有的直接映射，有的不接受。它只能说明单客户端重试能力，自动分配其他目标、轮询或维护共享冷却均需宿主另行提供。

依据见 [客户端选择](https://github.com/mozilla-ai/any-llm/blob/c2bc1db7b6683bde7833a10290212ac104b06034/src/any_llm/any_llm.py#L338) · [重试条件](https://github.com/mozilla-ai/any-llm/blob/c2bc1db7b6683bde7833a10290212ac104b06034/src/any_llm/any_llm.py#L236) · [兼容提供方](https://github.com/mozilla-ai/any-llm/blob/c2bc1db7b6683bde7833a10290212ac104b06034/src/any_llm/providers/registry.py#L27)。

**适配判断**　Go 需移植，Go+ 需移植。比较目标格式与可用供应商。[发行物核查](#发行包核验记录)中的 21 号样本只反映所选制品。

### 22 Pydantic AI

**模型回退与类型检查**　[pydantic/pydantic-ai](https://github.com/pydantic/pydantic-ai) · [v2.83.0](https://github.com/pydantic/pydantic-ai/releases/tag/v2.83.0) · 2026 年 12 月 19 日 · 版本提交 [673c8b24bd](https://github.com/pydantic/pydantic-ai/commit/673c8b24bda051be5b0c27bf9dbbdcfb6d20b6c7) · [MIT](https://github.com/pydantic/pydantic-ai/blob/673c8b24bda051be5b0c27bf9dbbdcfb6d20b6c7/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 12 月 20 日。Python，Pydantic、pydantic-graph、GenAI Prices。可选模型提供方依赖。

**源码核查**　[fallback.py](https://github.com/pydantic/pydantic-ai/blob/673c8b24bda051be5b0c27bf9dbbdcfb6d20b6c7/pydantic_ai_slim/pydantic_ai/models/fallback.py#L88) · [fallback.py](https://github.com/pydantic/pydantic-ai/blob/673c8b24bda051be5b0c27bf9dbbdcfb6d20b6c7/pydantic_ai_slim/pydantic_ai/models/fallback.py#L111) · [依赖或运行条件](https://github.com/pydantic/pydantic-ai/blob/673c8b24bda051be5b0c27bf9dbbdcfb6d20b6c7/pyproject.toml)

FallbackModel 通过 fallback_on 规定可触发候选切换的条件，默认包含模型 API 异常。源码把普通和流式请求分开，并保留处理已出现响应后错误的专门语义。

**可复用之处**　可以对比“连接失败”“模型已返回但校验失败”“首段后断开”三种情况。即使框架允许后续尝试，本应用也不能自动重放可能触发工具或扣费的请求。

**限制与代价**　抽查 pydantic-ai-slim，模型集成按需另装。存在通用 wheel 仍要核实 Pydantic 原生核心和选定 SDK 的完整版本交集。不能将类型化模型库当作完整网关。

**复核表 05、12**　Google 和 xAI 有各自提供方分支，未列 Antigravity 订阅认证。普通及流式回退按候选顺序尝试。响应关联和恢复时固定特定模型，不构成健康目标轮询或独立的跨请求冷却。

依据见 [供应商判断](https://github.com/pydantic/pydantic-ai/blob/673c8b24bda051be5b0c27bf9dbbdcfb6d20b6c7/pydantic_ai_slim/pydantic_ai/providers/__init__.py#L361) · [xAI 分支](https://github.com/pydantic/pydantic-ai/blob/673c8b24bda051be5b0c27bf9dbbdcfb6d20b6c7/pydantic_ai_slim/pydantic_ai/providers/__init__.py#L413) · [普通候选](https://github.com/pydantic/pydantic-ai/blob/673c8b24bda051be5b0c27bf9dbbdcfb6d20b6c7/pydantic_ai_slim/pydantic_ai/models/fallback.py#L342) · [流式候选](https://github.com/pydantic/pydantic-ai/blob/673c8b24bda051be5b0c27bf9dbbdcfb6d20b6c7/pydantic_ai_slim/pydantic_ai/models/fallback.py#L452)。

**适配判断**　Go 需移植，Go+ 需移植。区分请求错误与输出校验。[发行物核查](#发行包核验记录)中的 22 号样本只反映所选制品。

### 23 Vercel AI SDK

**模型注册与流式调用**　[vercel/ai](https://github.com/vercel/ai) · [ai@7.1.15](https://www.npmjs.com/package/ai/v/7.1.15) · 2026 年 12 月 18 日 · 版本提交 [2c0eaadde7](https://github.com/vercel/ai/commit/2c0eaadde765c073535dfe668dbcea3e1dc56c0c) · [Apache-2.0](https://github.com/vercel/ai/blob/2c0eaadde765c073535dfe668dbcea3e1dc56c0c/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 12 月 18 日。TypeScript，AI SDK Provider、Provider Utils、Gateway。Node 或其他支持的 JS 宿主。

**源码核查**　[provider-registry.ts](https://github.com/vercel/ai/blob/2c0eaadde765c073535dfe668dbcea3e1dc56c0c/packages/ai/src/registry/provider-registry.ts) · [wrap-language-model.ts](https://github.com/vercel/ai/blob/2c0eaadde765c073535dfe668dbcea3e1dc56c0c/packages/ai/src/middleware/wrap-language-model.ts) · [依赖或运行条件](https://github.com/vercel/ai/blob/2c0eaadde765c073535dfe668dbcea3e1dc56c0c/packages/ai/package.json)

注册表依模型标识查找具体提供方，语言模型可以套用中间件。评估时应分别检查模型不存在、别名冲突和替换模型后的工具能力，不能把命名空间当成权限隔离。

**可复用之处**　本次核实 ai 核心包的 Node 版本约束及直接依赖。供应商插件和托管网关是独立项，使用某一适配包不意味着已具备内网的 HTTP 转发入口。

**限制与代价**　若选用其设备端能力，必须由设备上的受支持运行时独立执行。浏览器仅显示和编辑配置，关闭网页后不应停止转发。不得把上游凭据发送到网页或自动依赖托管网关。

**复核表 05、12**　Google 插件含 Antigravity 预览 Agent 标识，不能证明个人订阅可用。Gateway 包可声明后备模型和提供方顺序，实际调度依赖相应网关。核心包只据错误和等待提示处理重试。外部网关决策不能计作设备本地自动切换、负载分摊或持续冷却。

依据见 [Google 插件](https://github.com/vercel/ai/blob/2c0eaadde765c073535dfe668dbcea3e1dc56c0c/packages/google/src/interactions/google-interactions-agent.ts#L15) · [网关参数](https://github.com/vercel/ai/blob/2c0eaadde765c073535dfe668dbcea3e1dc56c0c/packages/gateway/src/gateway-provider-options.ts#L118) · [本地重试](https://github.com/vercel/ai/blob/2c0eaadde765c073535dfe668dbcea3e1dc56c0c/packages/ai/src/util/retry-with-exponential-backoff.ts#L35)。

**适配判断**　Go 需移植，Go+ 需移植。验证客户端取消与调用边界。[发行物核查](#发行包核验记录)中的 23 号样本只反映所选制品。

### 24 CloudWeGo Eino

**Go 对话模型与故障处理**　[cloudwego/eino](https://github.com/cloudwego/eino) · [v0.9.24](https://github.com/cloudwego/eino/releases/tag/v0.9.24) · 2026 年 12 月 14 日 · 版本提交 [2a53e467b0](https://github.com/cloudwego/eino/commit/2a53e467b071335fc9010f829f7a9aae76743668) · [Apache-2.0](https://github.com/cloudwego/eino/blob/2a53e467b071335fc9010f829f7a9aae76743668/LICENSE-APACHE)

**维护与运行条件**　未标为归档，推送于 2026 年 12 月 14 日。Go，Eino ADK、模型接口及流式类型。库随宿主编译，模型扩展另计。

**源码核查**　[failover_chatmodel.go](https://github.com/cloudwego/eino/blob/2a53e467b071335fc9010f829f7a9aae76743668/adk/failover_chatmodel.go#L105) · [failover_chatmodel.go](https://github.com/cloudwego/eino/blob/2a53e467b071335fc9010f829f7a9aae76743668/adk/failover_chatmodel.go#L195) · [依赖或运行条件](https://github.com/cloudwego/eino/blob/2a53e467b071335fc9010f829f7a9aae76743668/go.mod)

FailoverContext 可传递已经出现的部分消息和错误。needFailover 对调用方主动放弃流的情形有独立处理，Generate 与 Stream 分别实施重试或回退判断。

**可复用之处**　对本项目最有价值的是区分“主动取消”和“上游故障”。两种情形都可能只收到一部分结果，只有后者才需要评估后续独立请求是否调整目标。

**限制与代价**　Go 模块没有把各模型扩展、HTTP 管理、持久统计和设备控制台打包在一起。必须先评审这些缺口。模块可下载不证明 ARM 上完整进程的资源足够。

**复核表 05、12**　当前版本的模型接口定义 Generate 与 Stream，供应商由扩展或宿主提供。Grok 可按兼容接口另评，未确认专用 Antigravity 登录。失败后由 GetFailoverModel 回调返回下一个模型，是否在健康目标间分摊以及如何跨请求冷却由调用者决定。

依据见 [模型契约](https://github.com/cloudwego/eino/blob/2a53e467b071335fc9010f829f7a9aae76743668/components/model/interface.go#L36) · [回退上限](https://github.com/cloudwego/eino/blob/2a53e467b071335fc9010f829f7a9aae76743668/adk/failover_chatmodel.go#L127) · [目标回调](https://github.com/cloudwego/eino/blob/2a53e467b071335fc9010f829f7a9aae76743668/adk/failover_chatmodel.go#L214) · [独立扩展的 BaseURL](https://github.com/cloudwego/eino-ext/blob/03db0f5c5bdf69f798db7ca6418fa499cf86a228/components/model/openai/chatmodel.go#L114)。

**适配判断**　Go 需移植，Go+ 需移植。复核主动取消与部分输出。[发行物核查](#发行包核验记录)中的 24 号样本只反映所选制品。

### 25 Genkit

**Go 模型与工具框架**　[genkit-ai/genkit](https://github.com/genkit-ai/genkit) · [go/v1.15.0](https://github.com/genkit-ai/genkit/releases/tag/go/v1.15.0) · 2026 年 12 月 14 日 · 版本提交 [0520e1970f](https://github.com/genkit-ai/genkit/commit/0520e1970fbd76d5ea701f57dff504c8041ca985) · [Apache-2.0](https://github.com/genkit-ai/genkit/blob/0520e1970fbd76d5ea701f57dff504c8041ca985/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 12 月 20 日。Go，Genkit Go、模型插件、可观测组件。注册表、模型及工具运行环境。

**源码核查**　[generate.go](https://github.com/genkit-ai/genkit/blob/0520e1970fbd76d5ea701f57dff504c8041ca985/go/ai/generate.go#L449) · [generate.go](https://github.com/genkit-ai/genkit/blob/0520e1970fbd76d5ea701f57dff504c8041ca985/go/ai/generate.go#L1564) · [依赖或运行条件](https://github.com/genkit-ai/genkit/blob/0520e1970fbd76d5ea701f57dff504c8041ca985/go/go.mod)

Go 子模块暴露注册模型、普通生成、流式生成及结构化结果入口。工具运行器属于额外执行边界，设备只被授权转发时不能让框架自动执行模型提出的任意工具。

**可复用之处**　优点是可以分开比较模型接口、事件序列及插件能力。抽查时固定 go/v1.15.0，不能把同一仓库其他语言的更新和模型插件算作 Go 版已具备。

**限制与代价**　模块源码、编译时依赖、开发界面和遥测导出必须分别评审。若实际功能需要另一台主机运行开发服务或持久状态，则该功能不能成为运行前提。

**复核表 05、12**　只评 Go 子模块。官方清单列出 Gemini、Anthropic、OpenAI、xAI，未列独立 Antigravity 账号。Go 自带 Fallback 中间件，按顺序选择后备模型。特定失败只在本次生成中跳过，下一次调用重新考虑。Retry 中间件负责等待，不提供正常流量轮询或跨请求停用。

依据见 [Go 插件范围](https://github.com/genkit-ai/genkit/blob/0520e1970fbd76d5ea701f57dff504c8041ca985/go/README.md#L20) · [有序回退](https://github.com/genkit-ai/genkit/blob/0520e1970fbd76d5ea701f57dff504c8041ca985/go/plugins/middleware/fallback.go#L40) · [请求内重试](https://github.com/genkit-ai/genkit/blob/0520e1970fbd76d5ea701f57dff504c8041ca985/go/plugins/middleware/retry.go#L18)。

**适配判断**　Go 需移植，Go+ 需移植。只比较已启用的模型路径。[发行物核查](#发行包核验记录)中的 25 号样本只反映所选制品。

## 用量与价格工具详评

[回到专项对比导航](#专项对比导航) · [表 01 项目与维护](#表-01-项目与维护) · [表 15 双机型适配](#表-15-双机型适配)

### 26 CodexBar

**订阅额度客户端**　[steipete/CodexBar](https://github.com/steipete/CodexBar) · [v0.87.0](https://github.com/steipete/CodexBar/releases/tag/v0.87.0) · 2026 年 12 月 13 日 · 版本提交 [edd7b8be10](https://github.com/steipete/CodexBar/commit/edd7b8be10ddb4deb3138c8dd4c443d1b0d88626) · [MIT](https://github.com/steipete/CodexBar/blob/edd7b8be10ddb4deb3138c8dd4c443d1b0d88626/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 12 月 14 日。Swift，CodexBarCore、平台读取器、CLI。账号缓存、客户端和网络查询。

**源码核查**　[CodexUsageDataSource.swift](https://github.com/steipete/CodexBar/blob/edd7b8be10ddb4deb3138c8dd4c443d1b0d88626/Sources/CodexBarCore/Providers/Codex/CodexUsageDataSource.swift#L3) · [ClaudeUsageFetcher.swift](https://github.com/steipete/CodexBar/blob/edd7b8be10ddb4deb3138c8dd4c443d1b0d88626/Sources/CodexBarCore/Providers/Claude/ClaudeUsageFetcher.swift) · [依赖或运行条件](https://github.com/steipete/CodexBar/blob/edd7b8be10ddb4deb3138c8dd4c443d1b0d88626/Package.swift)

Codex 来源枚举区分自动、凭据、OAuth 和 CLI 探测，Claude 的读取器则暴露最新快照、诊断和版本检测。一个客户端能显示多个平台不代表每个平台都有同一种查询接口。

**可复用之处**　适合借鉴账号级来源说明、多个时间窗和重置点的呈现方式。核对失败时需区分权限失效、缺少客户端及服务器暂不可用，个人套餐与项目余额分别展示。

**限制与代价**　主表为 Linux ARM64 CLI 包，展开后可执行文件较大，依赖包括 SQLite 与 libcurl。不能推导 Go+ 可以运行，也不能把读取其他会话凭据或浏览器状态作为设备侧的授权方式。

**适配判断**　Go 参考，Go+ 参考。核实每个服务商的数据来源。[发行物核查](#发行包核验记录)中的 26 号样本只反映所选制品。

### 27 ccusage

**本地记录与费用分析**　[ccusage/ccusage](https://github.com/ccusage/ccusage) · [v20.1.3](https://github.com/ccusage/ccusage/releases/tag/v20.1.3) · 2026 年 12 月 09 日 · 版本提交 [862b4ba960](https://github.com/ccusage/ccusage/commit/862b4ba960e23f65a7c425dfc10b0ee49b547f00) · [MIT](https://github.com/ccusage/ccusage/blob/862b4ba960e23f65a7c425dfc10b0ee49b547f00/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 12 月 20 日。Rust、JS 入口，npm 启动器、平台二进制。多个客户端的本地使用记录。

**源码核查**　[cost.rs](https://github.com/ccusage/ccusage/blob/862b4ba960e23f65a7c425dfc10b0ee49b547f00/rust/crates/ccusage-core/src/cost.rs#L62) · [parser.rs](https://github.com/ccusage/ccusage/blob/862b4ba960e23f65a7c425dfc10b0ee49b547f00/rust/adapters/grok/src/parser.rs) · [依赖或运行条件](https://github.com/ccusage/ccusage/blob/862b4ba960e23f65a7c425dfc10b0ee49b547f00/apps/ccusage/package.json)

计价代码分别处理单项计算、已记录费用以及分层价格。Codex、Claude、Gemini、Antigravity 和 Grok 有不同适配目录。每个来源的字段含义须单独核对，不能用总 Token 推定精确费用。

**可复用之处**　npm 主包的命令行入口与 Linux ARM64 可选发行物是两个归档。主包清单没有非可选直接依赖不代表设备执行时不需要二进制，旧版只按 JS 包判断会低估体量。

**限制与代价**　用户排除电脑采集和历史导入，现有档案读取路径不能满足订阅实时查询。适合对照计量规则与验证样例，不为使用该工具而保存包含原文的会话记录。

**适配判断**　Go 参考，Go+ 参考。借鉴计价缺失和去重语义。[发行物核查](#发行包核验记录)中的 27 号样本只反映所选制品。

### 28 Tokscale

**跨客户端计量工具**　[junhoyeo/tokscale](https://github.com/junhoyeo/tokscale) · [v4.26.1](https://github.com/junhoyeo/tokscale/releases/tag/v4.26.1) · 2026 年 12 月 16 日 · 版本提交 [fa4556adde](https://github.com/junhoyeo/tokscale/commit/fa4556adde26cad9631d6f888556d4ff27306977) · [MIT](https://github.com/junhoyeo/tokscale/blob/fa4556adde26cad9631d6f888556d4ff27306977/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 12 月 19 日。Rust、JS 入口，npm 转接层、原生 CLI。客户端扫描、价格缓存、分组统计。

**源码核查**　[lookup.rs](https://github.com/junhoyeo/tokscale/blob/fa4556adde26cad9631d6f888556d4ff27306977/crates/tokscale-core/src/pricing/lookup.rs#L566) · [cache.rs](https://github.com/junhoyeo/tokscale/blob/fa4556adde26cad9631d6f888556d4ff27306977/crates/tokscale-core/src/pricing/cache.rs#L54) · [依赖或运行条件](https://github.com/junhoyeo/tokscale/blob/fa4556adde26cad9631d6f888556d4ff27306977/Cargo.toml)

查价代码允许按模型、供应商和数据来源区分结果。价格缓存既有普通读取，也有读取任意年龄缓存的入口。显示历史费用时要说明本次采用哪个价格来源，不能把缓存可读当作价格仍然有效。

**可复用之处**　核实了顶层包、CLI 入口包和 Linux ARM64 GNU 子包。三者体量相差显著。下载时只看顶层 npm 包会遗漏实际运行的原生程序。

**限制与代价**　本机统计能力依赖源记录，价格更新与外发功能需要单独查验。排行榜或其他远程展示不得成为设备功能的一部分。未确认全部数据可来自设备自身的合法观测。

**适配判断**　Go 参考，Go+ 参考。核对别名与来源混淆。[发行物核查](#发行包核验记录)中的 28 号样本只反映所选制品。

### 29 Claude Code Usage Monitor

**Claude 消耗和趋势监控**　[Maciek-roboblog/Claude-Code-Usage-Monitor](https://github.com/Maciek-roboblog/Claude-Code-Usage-Monitor) · [v4.0.2](https://github.com/Maciek-roboblog/Claude-Code-Usage-Monitor/releases/tag/v4.0.2) · 2026 年 12 月 16 日 · 版本提交 [c9d1abbf5a](https://github.com/Maciek-roboblog/Claude-Code-Usage-Monitor/commit/c9d1abbf5ae75f2c91d779e120d37fb35a17eaa3) · [MIT](https://github.com/Maciek-roboblog/Claude-Code-Usage-Monitor/blob/c9d1abbf5ae75f2c91d779e120d37fb35a17eaa3/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 12 月 16 日。Python，NumPy、Pydantic、Rich。本地记录、时间窗和终端。

**源码核查**　[calculations.py](https://github.com/Maciek-roboblog/Claude-Code-Usage-Monitor/blob/c9d1abbf5ae75f2c91d779e120d37fb35a17eaa3/src/claude_monitor/core/calculations.py#L31) · [session_monitor.py](https://github.com/Maciek-roboblog/Claude-Code-Usage-Monitor/blob/c9d1abbf5ae75f2c91d779e120d37fb35a17eaa3/src/claude_monitor/monitoring/session_monitor.py#L20) · [依赖或运行条件](https://github.com/Maciek-roboblog/Claude-Code-Usage-Monitor/blob/c9d1abbf5ae75f2c91d779e120d37fb35a17eaa3/pyproject.toml)

BurnRateCalculator 和小时消耗计算按块及时间范围取数。会话监控另行校验输入和变化。它回答当前消耗趋势，无法替代官方账户报告的剩余量和具体重置时刻。

**可复用之处**　适合对照预警显示。近期无有效样本时应显示数据不足，短时间突发不能外推为已耗尽。模型切换后的价格和计量基数也要重新核实。

**限制与代价**　wheel 不大，但依赖 NumPy、Pydantic 等组件，必须核实 ARM 绑定和依赖体量。仅监控 Claude，不覆盖统一网关和设备端跨平台登录要求。

**适配判断**　Go 参考，Go+ 参考。检查零样本与窗口边界。[发行物核查](#发行包核验记录)中的 29 号样本只反映所选制品。

### 30 GenAI Prices

**模型价格与估算组件**　[pydantic/genai-prices](https://github.com/pydantic/genai-prices) · [v0.4.0](https://github.com/pydantic/genai-prices/releases/tag/v0.4.0) · 2026 年 12 月 16 日 · 版本提交 [555477bbe2](https://github.com/pydantic/genai-prices/commit/555477bbe2a59fae337d742407d5971dcbca8df7) · [MIT](https://github.com/pydantic/genai-prices/blob/555477bbe2a59fae337d742407d5971dcbca8df7/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 12 月 20 日。Python、Go 等，本次核对 Python 库及价格数据。按模型、提供方和用量字段计算。

**源码核查**　[types.py](https://github.com/pydantic/genai-prices/blob/555477bbe2a59fae337d742407d5971dcbca8df7/packages/python/genai_prices/types.py#L137) · [types.py](https://github.com/pydantic/genai-prices/blob/555477bbe2a59fae337d742407d5971dcbca8df7/packages/python/genai_prices/types.py#L832) · [依赖或运行条件](https://github.com/pydantic/genai-prices/blob/555477bbe2a59fae337d742407d5971dcbca8df7/packages/python/pyproject.toml)

Python 代码先确定模型引用与提供方，再按价格条件和用量字段计算。模型缺失可能报错，条件价格与分层价格需要额外上下文，不能把输入、输出、缓存和推理 Token 简单相加。

**可复用之处**　可用合成的同名异厂模型、不同缓存范围、价格变动和缺价样本核对结果。适合与 22 的依赖关系一起评估，直接采用库时不应再次计入同一份传递依赖。

**限制与代价**　本次核对的是 Python wheel。其他语言包和数据文件需各自核实许可与覆盖。仅允许用有来源的价格作估算，离线使用应展示价格版本和覆盖率。缺项不得自动记为零。

**适配判断**　Go 条件验证，Go+ 条件验证。优先验证不含原文的估价。[发行物核查](#发行包核验记录)中的 30 号样本只反映所选制品。

## IDE 客户端参考详评

[31 Cline](#31-cline) 不属于网关、账号工具、嵌入库或计量工具，列入编号只是为了把它和其他候选
放进同一套表里对照。它的价值在于说明一台桌面客户端会怎样使用设备网关：怎样保存档案、
怎样解读模型元数据、怎样从响应里取用量，以及哪些行为绝不能被设备照搬。

### 31 Cline

**一句话定位**　[cline/cline](https://github.com/cline/cline) · [v4.1.30](https://github.com/cline/cline/releases/tag/v4.1.30) · 发版日 2026 年 12 月 16 日 · 版本提交 [9989d143](https://github.com/cline/cline/commit/9989d14323e87ca176c90916100e9437751b9129) · [Apache-2.0](https://github.com/cline/cline/blob/9989d14323e87ca176c90916100e9437751b9129/LICENSE)

**维护与运行条件**　未标为归档，推送于 2026 年 12 月 23 日。TypeScript 单仓，扩展在 `apps/vscode`，
智能核心在 `sdk/packages` 的 core、llms、agents、shared、ui 五个包，另有 `apps/cli` 命令行。
扩展清单要求 VS Code ^1.101.0，在 `onStartupFinished` 激活，入口为 `./dist/extension.js`。
随包依赖含 anthropic 与 openai SDK、posthog-node、node-machine-id、simple-git、better-sqlite3、
puppeteer-core 和 nice-grpc。发行物为
[cline-4.1.30.vsix](https://github.com/cline/cline/releases/download/v4.1.30/cline-4.1.30.vsix)，
14,389,948 B，展开 65,795,519 B、134 个文件。最大两份是 26,056,487 B 的扩展 bundle 和
10,658,311 B 的 webview bundle，均为 JavaScript，另带 3,275,344 B 的第三方声明。
本次只静态读取清单、源码和归档目录，未安装扩展、未登录账号、未发起请求。

**源码核查**　[api.ts](https://github.com/cline/cline/blob/9989d14323e87ca176c90916100e9437751b9129/apps/vscode/src/shared/api.ts) · [sdk-api-handler.ts](https://github.com/cline/cline/blob/9989d14323e87ca176c90916100e9437751b9129/apps/vscode/src/sdk/sdk-api-handler.ts) · [extension.ts](https://github.com/cline/cline/blob/9989d14323e87ca176c90916100e9437751b9129/apps/vscode/src/extension.ts) · [oauth.ts](https://github.com/cline/cline/blob/9989d14323e87ca176c90916100e9437751b9129/apps/vscode/src/integrations/openai-codex/oauth.ts) · [运行条件](https://github.com/cline/cline/blob/9989d14323e87ca176c90916100e9437751b9129/apps/vscode/package.json)

`ApiProvider` 联合类型列出数十个档案，默认 `openrouter`。其中只有 `openai` 一类接受自定义
`baseUrl`，也就是本设备网关可以被指向的入口；`openai-native`、`openai-codex`、`anthropic`、
`gemini`、`xai`、`litellm` 等档案直连各自服务，不代表设备能接入。`ModelInfo` 带 `contextWindow`、
`supportsImages`、`supportsPromptCache` 与输入、输出、缓存读写四个单价，`PriceTier` 按输入 Token 上限分层。
`openAiModelInfoSafeDefaults` 对未知兼容模型给出 128,000 上下文、支持图片、单价 0 和 temperature 0，
`openAiCodexModelInfoSafeDefaults` 注明订阅计费、全部费用为 0。因此客户端界面上的 $0 只说明
价目表没有该模型或该档案按订阅处理，不是免费证据。

`buildApiHandler` 已不在 `core/api` 导出，[类型专用文件](https://github.com/cline/cline/blob/9989d14323e87ca176c90916100e9437751b9129/apps/vscode/src/core/api/index.ts)
的注释说明它迁到 `sdk-api-handler.ts`，以免 SDK 运行图被类型导入拉进扩展激活。
新路径把扩展的旧 `ApiConfiguration` 直接交给 `@cline/llms` 的 `createHandler`，统一解析密钥、
`baseUrl`、模型与 fetch，并沿用会话路径的请求头策略，附带 `X-CLINE-TYPE`、`X-CLINE-VERSION`、
`X-PLATFORM` 与 `User-Agent`。注释称缺少这些头时 Cline 网关对受限模型返回 403。
`extension.ts` 通过 `HostProvider` 和宿主桥访问文件、终端、编辑器、SecretStorage 与 globalState，
并保留多代存储迁移：自定义指令并入全局规则、工作区值迁回全局、任务历史迁到文件。
`integrations/openai-codex/oauth.ts` 为 `openai-codex` 档案实现 ChatGPT OAuth，`api.ts` 注释写明
请求发往 `chatgpt.com/backend-api/codex/responses`。`services/telemetry/TelemetryService.ts`
与 `TelemetryProviderFactory.ts` 管理遥测，`.env.example` 列出 PostHog 键、可选 OpenTelemetry
以及 S3/R2 存储适配器。按任务累加用量并按 `ModelInfo` 单价估价的函数已随核心移入 `sdk/packages/core`，
本次未逐行核对其累加逻辑；可确认的是元数据结构、默认值和上述推理路径。

**可复用之处**　只借鉴三样东西。一是把“档案”作为供应商、模型、密钥和 `baseUrl` 的最小配置单位，
切换即换档案，不隐式改写模型或费用范围。二是从每次响应的 `usage` 取数、按模型单价分层估价，
并把未知价格显式留空而不是当作 0。三是把“身份头决定模型准入”列为反例，设备网关的准入只能由
设备侧授权判定。

**限制与代价**　它是桌面 IDE 扩展，VSIX 内没有 ARM ELF，Go 与 Go+ 都不能运行其扩展宿主，
也没有任何组件可随包复用。用量是按任务、按静态单价的客户端估算，不读取订阅额度，不能替代
26 至 30 的任何一项。遥测、机器标识与云存储同步属于客户端外发，不在设备的验收范围，
也不能成为设备网页或网关引入同类外发的理由。Cline 账号、Cline 网关与免费模型属服务条款范围，
Apache-2.0 只覆盖源码，本报告不评估其授权条件。桌面 OAuth 令牌留在扩展宿主，按规范禁止搬运到设备。

依据见 [模型元数据与默认值](https://github.com/cline/cline/blob/9989d14323e87ca176c90916100e9437751b9129/apps/vscode/src/shared/api.ts) ·
[单一推理路径](https://github.com/cline/cline/blob/9989d14323e87ca176c90916100e9437751b9129/apps/vscode/src/sdk/sdk-api-handler.ts)。

**适配判断**　Go 不适用，Go+ 不适用。只作为 OpenAI Compatible 下游客户端对照，
用于验收设备网关的缺价处理、模型准入与用量终态。[发行物核查](#发行包核验记录)中的 31 号样本只反映所选 VSIX。

## 发行包核验记录

### 归档口径与证据

主项目共 38 份样本，包括 31 份代表样本和 7 份不同版本、变体或平台子包。
其中 23 份按 SHA-256 核对、10 份按 npm SHA-512 核对、3 份按 Go h1 核对，均与取得的上游值一致。
05 的自动生成源码归档、14 的独立可执行文件只计算本地 SHA-256，未获得可比上游摘要。
校验相符只确认和对应公开记录一致，并不保证来源签名或运行安全。

- [GitHub 资产](https://docs.github.com/en/rest/releases/assets)依据对应标签展开的资产行和 digest。
  05 的 GitHub 自动归档可能因压缩方式变化而改变文件摘要，应同时核对提交。
- [PyPI](https://docs.pypi.org/api/json/)对照同版本、同文件的 digests.sha256。
  [npm](https://docs.npmjs.com/cli/v11/commands/npm-view)对照 dist.integrity，统计 tar 内普通文件，
  另查 dependencies、optionalDependencies 和 engines。
- [Go 校验和](https://go.dev/ref/mod#authenticating)按模块路径和版本下载 zip，
  逐项计算内容摘要，按文件名排序后对照公开校验数据库的 h1。未执行 Go 构建，未独立验证透明日志签名。
  下表 SHA-256 统一对下载字节计算，不能与 h1 或 npm 的 SHA-512 直接比较。
- 不执行安装或启动脚本。对普通单文件、tar、zip、wheel 和 DEB 数据载荷读取逻辑长度，
  目录和链接不计。最大 ELF 用 readelf 静态读取头、程序段、动态表和 ARM 属性，未用 ldd 加载候选。
  没有解释器的 ELF 仍可能使用运行环境、配置、证书或动态发现的资源。

| 项目及样本 | 发行物 | 下载 B | 展开 B | 文件数 | 核对 | 文件 SHA-256 |
| --- | --- | ---: | ---: | ---: | --- | --- |
| [01 CC Switch](#01-cc-switch) DEB | [`CC-Switch-v4.0.59-Linux-arm64.deb`](https://github.com/farion1231/cc-switch/releases/tag/v4.0.59) | 22,660,104 | 52,230,331 | 5 | SHA-256 | `ad222e33b5d45b084cf29dcee5f407c8a69ceff7bfe2c05f04b7fd097e76f408` |
| [02 Orca](#02-orca) tar.gz | [`orca-server-linux-arm64.tar.gz`](https://github.com/stablyai/orca/releases/tag/v1.4.316) | 70,014,358 | 186,798,121 | 325 | SHA-256 | `49c41e645df3fe0739edb4d42ff09af5e144aa768ebffc445c1cbb4fb956861a` |
| [03 Quosparr](#03-quosparr) tar.gz | [`quosparr-1.13.7-linux-arm64.tar.gz`](https://github.com/Licoy/Quosparr/releases/tag/v1.13.7) | 11,754,853 | 27,674,864 | 4 | SHA-256 | `dd5664fdaa2c51813d2c52393c42e147df777bf07e81ce2e9952bb579e51b95c` |
| [04 Quotio](#04-quotio) ZIP | [`Quotio-0.33.1.zip`](https://github.com/nguyenphutrong/quotio/releases/tag/v0.33.1) | 12,518,629 | 25,544,021 | 74 | SHA-256 | `290f21086b0cd62d133259a701f20b4fb2491822c99d407d175b1ee6a047d9bd` |
| [05 Headroom](#05-headroom) 源码 | [`headroom-0.4.0.tar.gz`](https://github.com/pauldomanski/headroom/releases/tag/v0.4.0) | 1,870,214 | 2,730,241 | 66 | 自算 | `4f039a7537f09d1631dbce78a2926bc8cfa59265d6b683522e0d73677faebdf8` |
| [06 Tracker](#06-tracker) wheel | [`ai_quota_tracker-0.3.0-py3-none-any.whl`](https://pypi.org/project/ai-quota-tracker/0.3.0/#files) | 67,612 | 220,902 | 21 | SHA-256 | `99c2679cff30f3fce93ef4cd3055c755bede794f748f6057d1fdf558e657fbcc` |
| [07 CLIProxyAPI](#07-cliproxyapi) 无插件 | [`CLIProxyAPI_8.1.32_linux_aarch64_no-plugin.tar.gz`](https://github.com/router-for-me/CLIProxyAPI/releases/tag/v8.1.32) | 27,155,199 | 80,645,943 | 5 | SHA-256 | `66671aab294a3b733d511c6e3325e5a1dfcd7121c9847da0fb314c1c22561909` |
| [07 CLIProxyAPI](#07-cliproxyapi) 普通 | [`CLIProxyAPI_8.1.32_linux_aarch64.tar.gz`](https://github.com/router-for-me/CLIProxyAPI/releases/tag/v8.1.32) | 27,302,378 | 80,868,093 | 5 | SHA-256 | `ec798323c011688fce1032803fd9dcffa1068f92dca75523233f76c85f5e58da` |
| [08 Bifrost](#08-bifrost) Go 模块 | [`github.com/maximhq/bifrost/core / v1.21.0.zip`](https://pkg.go.dev/github.com/maximhq/bifrost/core@v1.21.0) | 15,134,925 | 37,261,697 | 1280 | h1 | `c653aafd653a9c922d7c987537085b393f2b7b2d895eb54b1e40b82bfe12f3c7` |
| [09 Inference Gateway](#09-inference-gateway) V7 | [`inference-gateway_Linux_armv7.tar.gz`](https://github.com/inference-gateway/inference-gateway/releases/tag/v0.71.3) | 11,847,816 | 37,600,772 | 4 | SHA-256 | `2962b86a758abc191f1e6496acf53d32e6f3dace8757965884860bf513c025a4` |
| [09 Inference Gateway](#09-inference-gateway) A64 | [`inference-gateway_Linux_arm64.tar.gz`](https://github.com/inference-gateway/inference-gateway/releases/tag/v0.71.3) | 11,386,763 | 37,273,092 | 4 | SHA-256 | `1454db75004d35d93229da242722d1378fe5c0a2cf83481806a8f4be171cb0d7` |
| [10 LiteLLM](#10-litellm) wheel | [`litellm-1.114.2-cp310-abi3-manylinux_2_28_aarch64.whl`](https://pypi.org/project/litellm/1.114.2/#files) | 46,971,730 | 145,820,034 | 3845 | SHA-256 | `b661435b35d4a7709af6f7dc35f3a369f7077058b49f1a8b11e876fb788c1232` |
| [11 New API](#11-new-api) 原始 ELF | [`new-api-arm64-v1.0.0-rc.53`](https://github.com/QuantumNous/new-api/releases/tag/v1.0.0-rc.53) | 139,133,193 | 139,133,193 | 1 | SHA-256 | `c20e69fc05809dbe08d0f326ed5f528291e755ebc46ffddd75c2ab4e383f6930` |
| [12 Sub2API](#12-sub2api) tar.gz | [`sub2api_0.2.30_linux_arm64.tar.gz`](https://github.com/Wei-Shaw/sub2api/releases/tag/v0.2.30) | 37,187,047 | 120,278,104 | 38 | SHA-256 | `c801c19a22ebe0daf02512cad0bc509979413fa129d001ffb87791f29ad95847` |
| [13 9Router](#13-9router) 新包 | [`9router-0.6.3.tgz`](https://www.npmjs.com/package/9router/v/0.6.3) | 13,058,984 | 56,564,000 | 3709 | SHA-512 | `b389511ed6414d1ce230b589b3b07f079cb446923cf826e221e098529aad60ff` |
| [13 9Router](#13-9router) 旧版 | [`9router-0.5.35.tgz`](https://www.npmjs.com/package/9router/v/0.5.35) | 13,744,081 | 49,173,449 | 3187 | SHA-512 | `faec36903c8a0abf5a34b09435f86de20bf8d17e97504d28e6656ee7914c38fd` |
| [14 One API](#14-one-api) 原始 ELF | [`one-api-arm64`](https://github.com/songquanpeng/one-api/releases/tag/v0.6.10) | 66,692,416 | 66,692,416 | 1 | 自算 | `e44f678cfd15758d9d61f37b3ae5de66217f4cb8a551823c3c867c73b0a87633` |
| [15 Portkey Gateway](#15-portkey-gateway) npm | [`gateway-1.15.2.tgz`](https://www.npmjs.com/package/@portkey-ai/gateway/v/1.15.2) | 132,569 | 582,143 | 5 | SHA-512 | `be968d3acd1f20a1b2738a8af274db4c37511d758ebce450ce038fe62820d669` |
| [16 Helicone AI Gateway](#16-helicone-ai-gateway) tar.xz | [`ai-gateway-x86_64-unknown-linux-gnu.tar.xz`](https://github.com/Helicone/ai-gateway/releases/tag/v0.2.0-beta.30) | 6,429,408 | 23,005,995 | 4 | SHA-256 | `065b55995e8ff2da9684329111d737a61c1f185c4f5da39cfd8ecd711ca2c562` |
| [17 Ferro Labs AI Gateway](#17-ferro-labs-ai-gateway) tar.gz | [`ferrogw_1.6.3_linux_arm64.tar.gz`](https://github.com/ferro-labs/ai-gateway/releases/tag/v1.6.3) | 13,130,320 | 43,588,880 | 7 | SHA-256 | `1b588f88265c1662a370ed835c9b08dfbbd5c5fe7f7659e7271856d082d0799f` |
| [18 Claude Code Router](#18-claude-code-router) npm | [`claude-code-router-3.1.6.tgz`](https://www.npmjs.com/package/@musistudio/claude-code-router/v/3.1.6) | 6,891,252 | 45,155,107 | 63 | SHA-512 | `5fcf5ce431d450aee7fad5296da8007b517668b92f1a1dcaf7c4d28f08e2ec52` |
| [19 OpenCode Router](#19-opencode-router) V7 | [`opencode-router-linux-armv7.zip`](https://github.com/G-Aman/opencode-router/releases/tag/v2.3.1) | 3,444,010 | 8,540,581 | 10 | SHA-256 | `560298da196bf40018c0decfcb10e6d41857d4249873a4b74e7ec61b506ce750` |
| [19 OpenCode Router](#19-opencode-router) A64 | [`opencode-router-linux-arm64.zip`](https://github.com/G-Aman/opencode-router/releases/tag/v2.3.1) | 3,286,730 | 8,278,437 | 10 | SHA-256 | `ac14cffcaf0dbec6ad3e690f1e8752b3d0b64954df77ffd23d9ae4f17fd293ad` |
| [20 Nano LLM Proxy](#20-nano-llm-proxy) tar.gz | [`nano-llm-proxy_0.3.1_linux_arm64.tar.gz`](https://github.com/kmmuntasir/nano-llm-proxy/releases/tag/v0.3.1) | 6,714,708 | 16,851,831 | 4 | SHA-256 | `b1e253390c2726ee3686135d17bb6a5d6ad54c82e849ae04091e1a57591979e0` |
| [21 Any-LLM](#21-any-llm) wheel | [`any_llm_sdk-1.59.2-py3-none-any.whl`](https://pypi.org/project/any-llm-sdk/1.59.2/#files) | 460,970 | 1,563,889 | 202 | SHA-256 | `e8e27332cbde9ff43e01dbe6d6743199bef0803c1d98d4782467c562853642f3` |
| [22 Pydantic AI](#22-pydantic-ai) wheel | [`pydantic_ai_slim-2.83.0-py3-none-any.whl`](https://pypi.org/project/pydantic-ai-slim/2.83.0/#files) | 4,212,770 | 14,963,996 | 681 | SHA-256 | `eed91e7a3efc14ca4a47ad26aa6b25f7b6eab0da61af93612b74e725f37061e2` |
| [23 Vercel AI SDK](#23-vercel-ai-sdk) npm | [`ai-7.1.15.tgz`](https://www.npmjs.com/package/ai/v/7.1.15) | 1,967,359 | 8,912,255 | 783 | SHA-512 | `7656ae60124a2e4d71c9b810c48301bcc086e99f1343b60ed545add767f8ac68` |
| [24 CloudWeGo Eino](#24-cloudwego-eino) Go 模块 | [`github.com/cloudwego/eino / v0.9.24.zip`](https://pkg.go.dev/github.com/cloudwego/eino@v0.9.24) | 5,509,325 | 10,247,801 | 387 | h1 | `410870262f87f332efcd75efdcfd827f747f1566c889330fcac72095060b4afe` |
| [25 Genkit](#25-genkit) Go 模块 | [`github.com/firebase/genkit/go / v1.15.0.zip`](https://pkg.go.dev/github.com/firebase/genkit/go@v1.15.0) | 3,187,135 | 8,608,999 | 661 | h1 | `abf8ce67249d39673ba11254f44314cd17cf82f096f5a8a717661eeb754c79cc` |
| [26 CodexBar](#26-codexbar) tar.gz | [`CodexBarCLI-v0.87.0-linux-aarch64.tar.gz`](https://github.com/steipete/CodexBar/releases/tag/v0.87.0) | 56,434,370 | 183,176,737 | 140 | SHA-256 | `6f6ec84bfac56cbe0010a5cab7b8870491fc7e0b7c107db4109c877ca0652c6b` |
| [27 ccusage](#27-ccusage) 入口 | [`ccusage-20.1.3.tgz`](https://www.npmjs.com/package/ccusage/v/20.1.3) | 36,969 | 773,401 | 5 | SHA-512 | `f421727cddb03ad51c1b211e2412235d9c6c858dd11af40f0bbdfccfc8710fe6` |
| [27 ccusage](#27-ccusage) 原生 | [`ccusage-linux-arm64-20.1.3.tgz`](https://www.npmjs.com/package/@ccusage/ccusage-linux-arm64/v/20.1.3) | 3,587,986 | 6,404,296 | 3 | SHA-512 | `4ccfd39ac1b99c4eae33f4785bc3c5bc72f43869149ce2924674416b1a455f12` |
| [28 Tokscale](#28-tokscale) 入口 | [`tokscale-4.26.1.tgz`](https://www.npmjs.com/package/tokscale/v/4.26.1) | 614 | 969 | 3 | SHA-512 | `51c190c470c10e8542117132ba962fca999e03ebc05ecf383a0e2d22f3f6ba0a` |
| [28 Tokscale](#28-tokscale) CLI | [`cli-4.26.1.tgz`](https://www.npmjs.com/package/@tokscale/cli/v/4.26.1) | 4,614 | 16,564 | 6 | SHA-512 | `7845a97643853414c1904cfb71e18becd34bd38fa06e9e8d16766218ebd65834` |
| [28 Tokscale](#28-tokscale) 原生 | [`cli-linux-arm64-gnu-4.26.1.tgz`](https://www.npmjs.com/package/@tokscale/cli-linux-arm64-gnu/v/4.26.1) | 13,371,060 | 28,822,064 | 2 | SHA-512 | `1b1d28fd72143d124491eee8148cec5861cb534b9a107cd6f24b522655044f1d` |
| [29 Claude Code Usage Monitor](#29-claude-code-usage-monitor) wheel | [`claude_monitor-4.0.2-py3-none-any.whl`](https://pypi.org/project/claude-monitor/4.0.2/#files) | 137,601 | 469,384 | 56 | SHA-256 | `ddf1700f8aef5ef1f4402808631c61219840ef0bcbebf21854e69037fdf64f3b` |
| [30 GenAI Prices](#30-genai-prices) wheel | [`genai_prices-0.4.0-py3-none-any.whl`](https://pypi.org/project/genai-prices/0.4.0/#files) | 192,545 | 1,928,074 | 18 | SHA-256 | `5acb8af3e2af554222f24b4f5a9a9ec2ee80b4b1200ef4a9a16e4cdd3e6c6b41` |
| [31 Cline](#31-cline) VSIX | [`cline-4.1.30.vsix`](https://github.com/cline/cline/releases/download/v4.1.30/cline-4.1.30.vsix) | 14,389,948 | 65,795,519 | 134 | SHA-256 | `73f3977fff0746239c4d1084d25168e78b7d9777cff014c726e8cece2b9bec87` |

### 原生依赖与同版本差异

列出含 ELF 的主项目样本。数量为归档内识别到的 ELF 总数。解释器和 NEEDED 只针对其中最大的 ELF，
不能代表全部子程序和系统运行依赖。A64 为 Linux ARM64，ARM32 为 Linux 32 位 ARM，x64 为 Linux x86-64。
包中只有共享库时，解释器项为空是正常现象。

| 项目及样本 | ELF 数 | 最大文件 | 大小及类型 | 解释器 | 直接依赖 |
| --- | --- | --- | --- | --- | --- |
| [01 CC Switch](#01-cc-switch) DEB | 1 | cc-switch | 52,167,128 B · A64 · 动态 · 18 项 | /lib/ld-linux-aarch64.so.1 | libwayland-client.so.0、liblzma.so.5、libssl.so.3、libcrypto.so.3、libgdk-3.so.0、libgdk_pixbuf-2.0.so.0、libcairo.so.2、libgobject-2.0.so.0、libglib-2.0.so.0、libwebkit2gtk-4.1.so.0、libgtk-3.so.0、libsoup-3.0.so.0、libgio-2.0.so.0、libjavascriptcoregtk-4.1.so.0、libgcc_s.so.1、libm.so.6、libc.so.6、ld-linux-aarch64.so.1 |
| [02 Orca](#02-orca) tar.gz | 7 | 内附 Node 运行时 | 123,446,736 B · A64 · 动态 · 7 项 | /lib/ld-linux-aarch64.so.1 | libdl.so.2、libstdc++.so.6、libm.so.6、libgcc_s.so.1、libpthread.so.0、libc.so.6、ld-linux-aarch64.so.1 |
| [03 Quosparr](#03-quosparr) tar.gz | 2 | quosparr | 25,886,983 B · A64 · 动态 · 3 项 | /lib/ld-linux-aarch64.so.1 | libdl.so.2、libpthread.so.0、libc.so.6 |
| [07 CLIProxyAPI](#07-cliproxyapi) 无插件 | 1 | cli-proxy-api | 80,478,370 B · A64 · 无解释器 · 0 项 | 无 | 无直接项 |
| [07 CLIProxyAPI](#07-cliproxyapi) 普通 | 1 | cli-proxy-api | 80,700,520 B · A64 · 动态 · 4 项 | /lib/ld-linux-aarch64.so.1 | libdl.so.2、libresolv.so.2、libpthread.so.0、libc.so.6 |
| [09 Inference Gateway](#09-inference-gateway) V7 | 1 | inference-gateway | 37,224,608 B · ARM32 · 无解释器 · 0 项 | 无 | 无直接项 |
| [09 Inference Gateway](#09-inference-gateway) A64 | 1 | inference-gateway | 36,896,928 B · A64 · 无解释器 · 0 项 | 无 | 无直接项 |
| [10 LiteLLM](#10-litellm) wheel | 1 | _rust.abi3.so | 62,345,512 B · A64 · 共享库 · 5 项 | 无 | libgcc_s.so.1、libpthread.so.0、libm.so.6、libdl.so.2、libc.so.6 |
| [11 New API](#11-new-api) 原始 ELF | 1 | new-api-arm64-v1.0.0-rc.53 | 139,133,193 B · A64 · 动态 · 1 项 | /lib/ld-linux-aarch64.so.1 | libc.so.6 |
| [12 Sub2API](#12-sub2api) tar.gz | 1 | sub2api | 119,799,968 B · A64 · 无解释器 · 0 项 | 无 | 无直接项 |
| [14 One API](#14-one-api) 原始 ELF | 1 | one-api-arm64 | 66,692,416 B · A64 · 无解释器 · 0 项 | 无 | 无直接项 |
| [16 Helicone AI Gateway](#16-helicone-ai-gateway) tar.xz | 1 | ai-gateway | 22,973,112 B · x64 · 动态 · 6 项 | /lib64/ld-linux-x86-64.so.2 | libssl.so.3、libcrypto.so.3、libgcc_s.so.1、libm.so.6、libc.so.6、ld-linux-x86-64.so.2 |
| [17 Ferro Labs AI Gateway](#17-ferro-labs-ai-gateway) tar.gz | 1 | ferrogw | 42,795,170 B · A64 · 无解释器 · 0 项 | 无 | 无直接项 |
| [19 OpenCode Router](#19-opencode-router) V7 | 1 | opencode-router | 8,388,792 B · ARM32 · 无解释器 · 0 项 | 无 | 无直接项 |
| [19 OpenCode Router](#19-opencode-router) A64 | 1 | opencode-router | 8,126,648 B · A64 · 无解释器 · 0 项 | 无 | 无直接项 |
| [20 Nano LLM Proxy](#20-nano-llm-proxy) tar.gz | 1 | nano-llm-proxy | 16,777,378 B · A64 · 无解释器 · 0 项 | 无 | 无直接项 |
| [26 CodexBar](#26-codexbar) tar.gz | 1 | CodexBarCLI | 181,715,208 B · A64 · 动态 · 7 项 | /lib/ld-linux-aarch64.so.1 | libsqlite3.so.0、libcurl.so.4、libm.so.6、libstdc++.so.6、libgcc_s.so.1、libc.so.6、ld-linux-aarch64.so.1 |
| [27 ccusage](#27-ccusage) 原生 | 1 | ccusage | 6,402,752 B · A64 · 无解释器 · 0 项 | 无 | 无直接项 |
| [28 Tokscale](#28-tokscale) 原生 | 1 | tokscale | 28,821,512 B · A64 · 动态 · 4 项 | /lib/ld-linux-aarch64.so.1 | libm.so.6、libpthread.so.0、libc.so.6、libdl.so.2 |

两款 V7 二进制在被测固件上均已执行。启动、模型列表和退出结果仅对应实测制品。
普通包与无插件包、桌面应用与无头服务、GNU 与 musl 产物不能互相替代测试。
未测正式安装后的分配块。内存盘占用与运行时常驻内存分列。

## 官方客户端库与基础组件

### 四家官方 SDK

公开包索引中四个顶层 wheel 均为通用 Python 包。体量为单个 wheel 近似 KiB，
不含平台依赖。直接依赖数按 PyPI 的 `requires_dist` 排除标有额外功能的项，
不等同于设备待安装包数。四者对应发行元数据均声明 Apache-2.0。

| 导入名与抽查版本 | Python | 单包 KiB | 直接依赖数及代表项 | 用途及限制 |
| --- | --- | ---: | --- | --- |
| [openai 3.74.1](https://pypi.org/project/openai/3.74.1/) | ≥3.10 | 2,728 | 6，httpx2、jiter、pydantic | [调用与管理客户端](https://github.com/openai/openai-python)，管理授权另核 |
| [anthropic 2.23.0](https://pypi.org/project/anthropic/2.23.0/) | ≥3.10 | 3,144 | 9，httpx2、jiter、pydantic、truststore | [Messages SDK](https://github.com/anthropics/anthropic-sdk-python)，不授予个人订阅代理权 |
| [google.genai 3.12.0](https://pypi.org/project/google-genai/3.12.0/) | ≥3.11 | 1,545 | 10，google-auth、httpx2、pydantic、tenacity | [Gemini 客户端](https://github.com/googleapis/python-genai)，项目额度与 Antigravity 分开 |
| [xai_sdk 1.21.0](https://pypi.org/project/xai-sdk/1.21.0/) | ≥3.10 | 277 | 9，grpcio、protobuf、aiohttp、pydantic | [Grok 客户端](https://github.com/xai-org/xai-sdk-python)，另验管理报告支持范围 |

[上游 jiter](https://pypi.org/project/jiter/0.21.0/)、[pydantic-core](https://pypi.org/project/pydantic-core/2.50.5/)
和 [grpcio](https://pypi.org/project/grpcio/1.86.1/) 的发行索引可见 CPython 3.13 ARMv7 相关 wheel，
标签与目标系统支持范围仍须匹配。Pydantic 可能锁定特定核心版本，不能任选同名文件。
[LiteLLM](https://pypi.org/project/litellm/1.114.2/) 和 [tiktoken](https://pypi.org/project/tiktoken/0.14.0/)
此次未见相应 ARMv7 wheel。缺包时先查设备 APT，禁止现场编译、强行绕过包管理保护或默认走 pip。
若选网关已完成某项调用，无需为覆盖清单再叠装对应 SDK。

#### 四份 SDK 及平台依赖静态核查

原有 16 份 wheel 和 3 份 npm 包之外，本轮增核 Debian 的 HTTPX 包，共 20 个制品，均与上游校验值一致。
各平台样本按兼容性问题单独抽查。HTTPX 的 wheel 与 DEB 分属不同版本和来源，不能相加作为同一设备安装量。

| 发行物 | 下载 B | 展开 B | 文件数 | 核对 | 文件 SHA-256 |
| --- | ---: | ---: | ---: | --- | --- |
| [`openai-3.74.1-py3-none-any.whl`](https://pypi.org/project/openai/3.74.1/#files) | 2,793,669 | 10,879,373 | 2384 | SHA-256 | `9ec74ea45877387c6eb84c18eeedf2b7ca1327cd164d1a3abe1cb0d36cd28c6a` |
| [`anthropic-2.23.0-py3-none-any.whl`](https://pypi.org/project/anthropic/2.23.0/#files) | 3,218,948 | 10,472,180 | 3717 | SHA-256 | `1a3dd47a77667a093bf5011a004ec481710389c69e9e34f2cdf5d57a2263dcb8` |
| [`google_genai-3.12.0-py3-none-any.whl`](https://pypi.org/project/google-genai/3.12.0/#files) | 1,581,887 | 7,321,222 | 736 | SHA-256 | `5e4568139b26829212b5925462a3d3d17d76f68958289b44575a9c80fb01103c` |
| [`xai_sdk-1.21.0-py3-none-any.whl`](https://pypi.org/project/xai-sdk/1.21.0/#files) | 283,666 | 1,251,147 | 150 | SHA-256 | `405acae81e9f6ebb2da6df2a173d82685f81bd8c83b0ae073d164b3575202e75` |
| [`authlib-1.9.12-py2.py3-none-any.whl`](https://pypi.org/project/Authlib/1.9.12/#files) | 267,995 | 820,324 | 220 | SHA-256 | `a280b16ca395aedf037c8e0137349f2302369a8f0b07b66cf184c9b10f7108e0` |
| [`oauthlib-4.0.1-py3-none-any.whl`](https://pypi.org/project/oauthlib/4.0.1/#files) | 161,934 | 529,725 | 80 | SHA-256 | `498a298876e996301950a5b053d12c31628bb7b895db03666430c69ce182eb61` |
| [`cryptography-51.0.1-cp311-abi3-manylinux_2_31_armv7l.whl`](https://pypi.org/project/cryptography/51.0.1/#files) | 4,534,266 | 11,378,496 | 121 | SHA-256 | `fe98363c62de07fa9ac1644432df4981eeefede15d14284b75dd365493b0a4dd` |
| [`tornado-6.6.2-cp311-abi3-manylinux2014_aarch64.manylinux_2_17_aarch64.manylinux_2_28_aarch64.whl`](https://pypi.org/project/tornado/6.6.2/#files) | 543,492 | 2,247,631 | 101 | SHA-256 | `e8b69793d35ed2a4fae44062ef97a48639c48a58a73bc4d2e5f862ca74345a8f` |
| [`httpx-0.29.0-py3-none-any.whl`](https://pypi.org/project/httpx/0.29.0/#files) | 73,532 | 295,338 | 29 | SHA-256 | `6734dcf742ced6e8018e45d3f9f7728975b6b3e1085a24f3e2c056069d858bd1` |
| [`aiohttp-3.14.5-cp313-cp313-manylinux2014_armv7l.manylinux_2_17_armv7l.manylinux_2_31_armv7l.whl`](https://pypi.org/project/aiohttp/3.14.5/#files) | 1,870,057 | 5,658,323 | 73 | SHA-256 | `42b5e616946dbaf505e2bff18c9af2cd4ef9e7ef300ee58a6e951a5b7cf147ae` |
| [`orjson-3.13.0-cp313-cp313-manylinux2014_armv7l.manylinux_2_17_armv7l.whl`](https://pypi.org/project/orjson/3.13.0/#files) | 113,196 | 287,275 | 11 | SHA-256 | `45e34deb3437509f4ec9888dd9ee5dc426cfe21be10f1eb4ea3a9e4d33034f9e` |
| [`zstandard-0.26.0-cp313-cp313-manylinux2014_aarch64.manylinux_2_17_aarch64.whl`](https://pypi.org/project/zstandard/0.26.0/#files) | 5,066,507 | 22,048,961 | 11 | SHA-256 | `237f2b38d3d6ccf37d3f54d3da4e13c59e0c8e6146f67e18d9d343f60a5a4764` |
| [`jiter-0.21.0-cp313-cp313-manylinux2014_armv7l.manylinux_2_17_armv7l.whl`](https://pypi.org/project/jiter/0.21.0/#files) | 414,157 | 1,016,334 | 9 | SHA-256 | `b5b6765fdd5e74f54a598d105525f5b436d5f4a42d30ae4fee24273bf9ea2aa1` |
| [`pydantic_core-2.50.5-cp313-cp313-manylinux2014_armv7l.manylinux_2_17_armv7l.whl`](https://pypi.org/project/pydantic_core/2.50.5/#files) | 2,197,447 | 5,135,477 | 11 | SHA-256 | `43917f090dfda561575a72f75814f76a0680964b70d7b44c84e44d217bdeade7` |
| [`grpcio-1.86.1-cp313-cp313-linux_armv7l.whl`](https://pypi.org/project/grpcio/1.86.1/#files) | 6,593,280 | 15,976,769 | 66 | SHA-256 | `41c82d31ed82f440c30e9b2b681f7596d1e76ca3b3dfeaba8340dc6b8f22cf90` |
| [`tiktoken-0.14.0-cp313-cp313-manylinux_2_28_aarch64.whl`](https://pypi.org/project/tiktoken/0.14.0/#files) | 1,186,175 | 3,761,315 | 14 | SHA-256 | `2157f52e4b4d7ac5ecc7457b3716834706e7ef9a46f5144029bfeb7cf71f4e06` |
| [`uplot-1.6.32.tgz`](https://www.npmjs.com/package/uplot/v/1.6.32) | 164,279 | 545,468 | 9 | SHA-512 | `4b8a8191e425658e3ea8c8c1314b0fc679c861ee3a1af2b20c7b16ba50b5133d` |
| [`echarts-6.1.0.tgz`](https://www.npmjs.com/package/echarts/v/6.1.0) | 12,178,508 | 60,297,703 | 1347 | SHA-512 | `681aff88cc1038c3fa941a3a53d1b177a52250b05335efc607d6105ae13be481` |
| [`chart.js-4.6.3.tgz`](https://www.npmjs.com/package/chart.js/v/4.6.3) | 1,689,859 | 6,596,820 | 117 | SHA-512 | `669713ee97fa3712f2d7442a69e2c5f63216bbd246e45ad7009c71f0364e6db9` |
| [`python3-httpx_0.28.1-1_all.deb`](https://packages.debian.org/trixie/all/python3-httpx/download) | 76,192 | 314,464 | 33 | SHA-256 | `9a89e48b62973a32b858954b1ec9daf0e681192857ccfdd7e24d9403df420c14` |

#### ARM 扩展的动态依赖

同一发行版可能同时提供通用包与多种平台包。以下是实际抽查的文件。ARM32 项再查 ELF 硬浮点标记。
A64 项只代表所取样本，只有另查过完整文件列表才可作缺包判断。

| 抽查组件 | 最大 ELF | ARM32 标志 | 直接依赖 |
| --- | --- | --- | --- |
| [cryptography 51.0.1](https://pypi.org/project/cryptography/51.0.1/#files) | 10,807,152 B · ARM32 · 共享库 · 5 项 | 已标硬浮点 | libgcc_s.so.1、libpthread.so.0、libdl.so.2、libc.so.6、ld-linux-armhf.so.3 |
| [tornado 6.6.2](https://pypi.org/project/tornado/6.6.2/#files) | 206,632 B · A64 · 共享库 · 2 项 | — | libpthread.so.0、libc.so.6 |
| [aiohttp 3.14.5](https://pypi.org/project/aiohttp/3.14.5/#files) | 2,589,392 B · ARM32 · 共享库 · 3 项 | 已标硬浮点 | libpthread.so.0、libc.so.6、ld-linux-armhf.so.3 |
| [orjson 3.13.0](https://pypi.org/project/orjson/3.13.0/#files) | 189,928 B · ARM32 · 共享库 · 3 项 | 已标硬浮点 | libgcc_s.so.1、libc.so.6、ld-linux-armhf.so.3 |
| [zstandard 0.26.0](https://pypi.org/project/zstandard/0.26.0/#files) | 11,290,384 B · A64 · 共享库 · 2 项 | — | libpthread.so.0、libc.so.6 |
| [jiter 0.21.0](https://pypi.org/project/jiter/0.21.0/#files) | 958,904 B · ARM32 · 共享库 · 5 项 | 已标硬浮点 | libgcc_s.so.1、libpthread.so.0、libdl.so.2、libc.so.6、ld-linux-armhf.so.3 |
| [pydantic_core 2.50.5](https://pypi.org/project/pydantic_core/2.50.5/#files) | 4,790,164 B · ARM32 · 共享库 · 6 项 | 已标硬浮点 | libgcc_s.so.1、librt.so.1、libpthread.so.0、libdl.so.2、libc.so.6、ld-linux-armhf.so.3 |
| [grpcio 1.86.1](https://pypi.org/project/grpcio/1.86.1/#files) | 14,800,408 B · ARM32 · 共享库 · 4 项 | 已标硬浮点 | libstdc++.so.6、libm.so.6、libc.so.6、ld-linux-armhf.so.3 |
| [tiktoken 0.14.0](https://pypi.org/project/tiktoken/0.14.0/#files) | 3,707,448 B · A64 · 共享库 · 4 项 | — | libgcc_s.so.1、libpthread.so.0、libdl.so.2、libc.so.6 |

Pydantic 版本可能严格绑定核心库。xAI SDK 还要核对 gRPC、协议缓冲和异步网络栈。
声明使用 httpx2 的版本不能仅凭设备安装了 httpx 就判断依赖已满足。
原生 wheel 存在也不能代表服务身份下可导入、证书链正确或回调机制可用。

#### 同一解释器下的依赖筛选

用已下载 wheel 的 METADATA 核对项目和版本。按 Linux armv7l、CPython 3.13.5、
不启用 extra 的假设，对公开 Requires-Dist 声明逐条判断环境条件并按包名去重。
这是假设目标环境的静态筛选，未解析完整传递依赖，也未查目标机是否已安装。

| 包 | 全部声明条数 | 满足条件的直接包数 | 为什么需要再查 |
| --- | ---: | ---: | --- |
| OpenAI | 17 | 6 | httpx2、jiter 和 Pydantic 需共同满足版本约束 |
| Anthropic | 18 | 8 | 表内 9 条基础声明中，truststore 只在另两个桌面系统生效 |
| Google Gen AI | 22 | 10 | google-auth 还启用 requests 相关依赖 |
| xAI | 11 | 9 | 包本身较小，但包含 gRPC、异步网络及遥测依赖 |
| Tracker | 2 | 2 | HTTPX、Rich 之外还取决于可用的账号数据源 |
| LiteLLM | 132 | 22 | 基础路径仍引入 tiktoken，代理扩展另计 |
| Any-LLM | 36 | 7 | 基础包已引入 OpenAI 和 Anthropic 客户端 |
| Pydantic AI Slim | 77 | 10 | 直接包含 GenAI Prices，不能重复计算 |
| Claude Code Usage Monitor | 28 | 7 | 数值库与时间兼容项须按系统筛选 |
| GenAI Prices | 6 | 2 | 同一依赖可由互斥的环境条件分别声明 |

四家 SDK 同时启用时，本组样本中 Pydantic 的共同范围要求至少 2.12.5 且低于 3。
前三家共享的 httpx2 版本交集要求至少 2.12.0 且低于 3。
还需核对 SDK 之外是否有收窄约束的其他依赖。只有实际解释器、架构、服务身份和代表输入均通过，
才可把候选改为可复用。

### 系统库与网页组件

下列为 Debian Trixie armhf 或 all 的**源候选**及上游库。kB 为网页标注的直接包安装大小，
没有扣除设备已有部分。被测固件的[依赖检测](#基础组件实测)另列。正式服务身份尚未建立。
许可按项目主体列出，分发时逐一核实绑定、随包文件及传递项。

| 功能 | 来源与抽查版本 | 语言、许可 | 代表依赖和设备影响 | 对比和退回条件 |
| --- | --- | --- | --- | --- |
| 授权 | [python3-authlib 1.6.0 系](https://packages.debian.org/trixie/python3-authlib)，`authlib` | Python、BSD-3-Clause | 871 kB，依赖 cryptography、pycryptodome 等 | 对比厂商 SDK 自带授权。无法满足厂商指定回调时保持不可用 |
| HTTPS 与事件循环 | [python3-tornado 6.4.2 系](https://packages.debian.org/trixie/python3-tornado)，`tornado` | Python/C、Apache-2.0 | 1,744 kB，CA 与 Python 等 | 对比候选自带服务。需核实流式取消与认证边界，避免重复服务 |
| 凭据保护 | [python3-cryptography 43.0.0 系](https://packages.debian.org/trixie/python3-cryptography)，`cryptography` | Python、Rust、C，Apache-2.0 或 BSD | 3,173 kB，依赖 OpenSSL 等 | 对比服务管理器的凭据功能，保护不可用时不得明文降级 |
| 出站 HTTP | [python3-httpx 0.28.1](https://packages.debian.org/trixie/python3-httpx)，`httpx` | Python、BSD-3-Clause | 下载 76,192 B，声明安装量 341 KiB，8 项直接依赖含 anyio、httpcore 和 certifi | 对比系统 libcurl 与内置客户端，注意 httpx 与 httpx2 包名和兼容范围 |
| 解析与存储 | [python3-orjson 3.10.7 系](https://packages.debian.org/trixie/python3-orjson) 与 [SQLite](https://sqlite.org/copyright.html) | Rust、Apache-2.0 或 MIT，C、公有领域 | `orjson` 需匹配 ABI，`sqlite3` 取决于解释器和系统库 | 与标准库 json、网关已有持久化比较，测写放大和崩溃后缺样 |
| 触屏字形 | [python3-freetype 2.5.1](https://packages.debian.org/trixie/python3-freetype)，`freetype` | Python 绑定、BSD，原生 FreeType 另核 | 496 kB，另有原生库和中文字形 | 对比随包字形，需覆盖离线引导及四向可读性 |
| 网页趋势 | [uPlot](https://github.com/leeoniya/uPlot) 1.6.32，参见[仓库先例](../monitor-go/monitor-go.md#依赖决策与替代方案) | JS、MIT | 自有包内离线资源，体量按实际入包测 | 对比浏览器原生表格和 [ECharts](https://echarts.apache.org/)，缺样不可画成连续曲线 |

### 系统包依赖测算

在 [Trixie main 的 armhf 索引](https://deb.debian.org/debian/dists/trixie/main/binary-armhf/Packages.xz)
中同时读取架构为 armhf 和 all 的包。此次 [InRelease](https://deb.debian.org/debian/dists/trixie/InRelease)
标注 13.8，压缩索引为 9,246,996 B，文件 SHA-256 与清单所列值一致。
索引会更新，复查时先核对此摘要。

`d9a47ec60215279a132e7ec4d6cdfabcddd950a9f63b3bc540b61f6b612f7f18`

下表从每个根包出发，按[Debian 依赖字段](https://www.debian.org/doc/debian-policy/ch-relationships.html)
展开 Depends 与 Pre-Depends。按声明顺序取索引中首个满足版本的实际包，
本次遇到的 CFFI 版本化虚包由 python3-cffi-backend 提供。按包名去重，
仅统计硬依赖，不加推荐项。直接项指根包的首层依赖数，闭包包含根包和解释器、系统库等所有可达包。

| 根包 | 索引版本 | 直接项 | 闭包包数 | 单包下载 B | 单包声明 KiB | 闭包下载 B | 闭包声明 KiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [python3-httpx](https://packages.debian.org/trixie/python3-httpx) | 0.28.1-1 | 8 | 53 | 76,192 | 341 | 19,303,016 | 77,665 |
| [python3-authlib](https://packages.debian.org/trixie/python3-authlib) | 1.6.0-1+deb13u1 | 3 | 40 | 123,744 | 871 | 18,328,216 | 74,705 |
| [python3-oauthlib](https://packages.debian.org/trixie/python3-oauthlib) | 3.2.2-3 | 4 | 41 | 95,600 | 562 | 17,272,924 | 70,934 |
| [python3-tornado](https://packages.debian.org/trixie/python3-tornado) | 6.4.2-3+deb13u2 | 4 | 38 | 350,948 | 1,744 | 18,021,372 | 70,626 |
| [python3-cryptography](https://packages.debian.org/trixie/python3-cryptography) | 43.0.0-3+deb13u1 | 8 | 38 | 828,456 | 3,173 | 17,132,980 | 70,209 |
| [python3-aiohttp](https://packages.debian.org/trixie/python3-aiohttp) | 3.11.16-1+deb13u1 | 12 | 46 | 378,708 | 1,585 | 16,906,688 | 70,308 |
| [python3-pycurl](https://packages.debian.org/trixie/python3-pycurl) | 7.45.6-1 | 5 | 62 | 68,664 | 183 | 21,607,156 | 79,937 |
| [python3-orjson](https://packages.debian.org/trixie/python3-orjson) | 3.10.7-2+b1 | 5 | 36 | 253,080 | 656 | 16,276,240 | 66,910 |
| [python3-zstandard](https://packages.debian.org/trixie/python3-zstandard) | 0.23.0-4 | 8 | 37 | 315,680 | 978 | 16,422,928 | 67,460 |
| [python3-freetype](https://packages.debian.org/trixie/python3-freetype) | 2.5.1-1 | 2 | 39 | 89,296 | 496 | 17,044,432 | 68,611 |
| [python3-openai](https://packages.debian.org/trixie/python3-openai) | 1.69.0-1 | 8 | 62 | 236,308 | 2,604 | 21,529,220 | 88,206 |
| [haproxy](https://packages.debian.org/trixie/haproxy) | 3.0.11-1+deb13u4 | 10 | 42 | 2,559,264 | 4,596 | 12,815,528 | 51,299 |

12 项合并去重后共 140 个包，下载 38,622,492 B，声明安装量 139,579 KiB。
多数包共享解释器与系统库，不能逐行相加。该测算未加入 security、updates 或设备自有源，
不解析包冲突和替换，不扣除已装项，也未独立验证仓库签名。**不可把闭包总量当成设备净增量或安装计划。**
实际净增量还取决于固件、现有包状态、推荐项策略和最终选型，必须另做设备预演及前后对比。

- **HTTPX**　直接依赖 click、Pygments、Rich、AnyIO、certifi、httpcore、idna 和 Python 3。
  另从[官方发行页](https://packages.debian.org/trixie/all/python3-httpx/download)核实 DEB，
  载荷的 33 个普通文件合计 314,464 B。控制字段 Installed-Size 为 341 KiB。两项计量口径不同。
- **四家 SDK**　在此索引中查到 python3-openai 1.69.0-1，使用 httpx。未按同名包查到
  python3-anthropic、python3-google-genai 或 python3-xai-sdk，也未找到 python3-httpx2 和 python3-jiter。
  不能用现有同名旧包替代上表抽查的 OpenAI 3.74.1。
- **版本冲突**　索引内 python3-pydantic 为 2.10.6-2，低于这组 SDK 共同要求的 2.12.5。
  python3-grpcio 为 1.51.1-6，低于抽查的 xai-sdk 要求的 1.72.1。
  同一索引有 python3-tiktoken 0.9.0-1+b1，不能从某一 PyPI 版本缺少 V7 wheel 推断 APT 也缺包。
  更换版本须单独核实接口、行为与安装事务。

### 同职责基础库比较

| 职责 | 候选与发行条件 | 适用性与限制 |
| --- | --- | --- |
| OAuth 客户端 | [Authlib](https://pypi.org/project/Authlib/1.9.12/) 与 [OAuthlib](https://packages.debian.org/trixie/python3-oauthlib)，后者 3.2.2-3 标注 562 kB | Authlib 有较完整的客户端集成，OAuthlib 提供协议对象，需配合传输层。两者均不能让未批准的第三方客户端获得服务商权限 |
| 令牌与凭据保护 | [cryptography](https://cryptography.io/) 与 systemd 凭据交付 | 核对系统库和绑定的 ABI、密钥归属、备份与撤销。仅有传输加密不代表本地授权材料得到保护 |
| 事件循环与 HTTP | [Tornado](https://www.tornadoweb.org/)、[HTTPX](https://www.python-httpx.org/)、[aiohttp](https://packages.debian.org/trixie/python3-aiohttp) | 分别比较长连接服务、出站客户端、异步双向功能。aiohttp 3.11.16 系为 Debian 候选，另测 wheel 只作同类对照。应按断流、取消和超时边界验证 |
| 原生网络 | [libcurl](https://curl.se/libcurl/) 与 [python3-pycurl](https://packages.debian.org/trixie/python3-pycurl) | PycURL 7.45.6-1 的 armhf 包标注 183 kB，依赖 GnuTLS 版 libcurl。先查固件已有 TLS 栈，避免将不同后端等同于已满足 |
| 传输代理 | [HAProxy 3.0](https://docs.haproxy.org/3.0/configuration.html)，[armhf 系统包](https://packages.debian.org/trixie/armhf/haproxy) | 可对照连接、健康和传输策略，单独使用缺少模型含义、订阅授权和 Token 计量。另计进程、监听与系统单元 |
| 持久化与序列化 | [SQLite](https://sqlite.org/copyright.html)、[orjson](https://pypi.org/project/orjson/3.13.0/)、[Zstandard](https://packages.debian.org/trixie/python3-zstandard) | 分别解决查询、编码和压缩。Debian python3-zstandard 0.23.0-4 标注 978 kB。三者不能彼此替换，按崩溃恢复、写入和查询负载分列 |
| 网页图表 | [uPlot](https://github.com/leeoniya/uPlot)、[ECharts](https://echarts.apache.org/)、[Chart.js](https://www.chartjs.org/) | 优先比较时序断点、双轴单位、窄屏、键盘阅读和离线许可。设备只提供资源和数据，浏览器负责显示 |

#### 前端发行包与实际使用范围

| npm 包 | 许可 | 直接依赖 | 下载 B | 展开 B | 适合复核 |
| --- | --- | ---: | ---: | ---: | --- |
| [`uplot-1.6.32.tgz`](https://www.npmjs.com/package/uplot/v/1.6.32) | MIT | 0 | 164,279 | 545,468 | 时序、多曲线及缺口显示 |
| [`echarts-6.1.0.tgz`](https://www.npmjs.com/package/echarts/v/6.1.0) | Apache-2.0 | 2 | 12,178,508 | 60,297,703 | 多图种、数据筛选和联动 |
| [`chart.js-4.6.3.tgz`](https://www.npmjs.com/package/chart.js/v/4.6.3) | MIT | 1 | 1,689,859 | 6,596,820 | 基础折线、柱形和时间轴 |

npm 包含开发产物、类型或源文件，不能直接代表网页实际传输字节。
后续同负载对比只计选用功能、随包字体、许可、适配器和离线资源。
性能比较还需记录网页进程与设备进程各自的 CPU 和内存。

[仓库设备记录](../clash-go/clash-go.md#09-第三方依赖与技术选型)只用于确定探测项目。
已有应用使用某个绑定，不代表本应用服务身份可导入，也不得从同级应用路径加载。
开发验证可用现有 unittest、Markdown 检查器、Playwright 与本地 Mermaid，不进设备包。

## 按使用场景比较

**没有单个项目通过完整准入。** 下表按场景列对照对象。完整候选结论见[功能优先的评估](#候选评估与推荐)。
原生程序与嵌入式库属于不同交付方式，对比时把完整服务所需的宿主和后台进程算在同一侧。
在满足授权、设备独立和原厂功能安全之后，才有必要比较性能。

| 使用场景 | 首批对照 | 优势 | 必须先排除的问题 |
| --- | --- | --- | --- |
| ARM32 可执行性 | [09 Inference Gateway](#09-inference-gateway)、[19 OpenCode Router](#19-opencode-router) | 两款的固定 ARMv7 发行物均已在被测内核完成合成转发 | 已用同一合成模型对照，真实上游范围不同，19 不得用来代表任意厂商 |
| 多协议与分组 | [07 CLIProxyAPI](#07-cliproxyapi)、[08 Bifrost](#08-bifrost)、[17 Ferro Labs](#17-ferro-labs-ai-gateway) | 比较凭据选择、模型链和目标内重试 | 目标 ABI、插件权限、组外访问及切换前后的费率 |
| 密钥与用量管理 | [11 New API](#11-new-api)、[14 One API](#14-one-api)、[20 Nano LLM Proxy](#20-nano-llm-proxy) | 比较渠道、日限额和使用端权限，单机数据库条件可列明 | 内部扣点不能替代厂商账单，数据库增长和权限粒度需核实 |
| 登录及额度交互 | [01 CC Switch](#01-cc-switch)、[02 Orca](#02-orca)、[03 Quosparr](#03-quosparr)、[26 CodexBar](#26-codexbar) | 同时展示账号、数据来源、冷却和时间窗 | 所需桌面登录、官方 CLI 或非公开来源在设备上可能均不可用 |
| 模型应用库 | [21 Any-LLM](#21-any-llm)、[22 Pydantic AI](#22-pydantic-ai)、[24 Eino](#24-cloudwego-eino)、[25 Genkit](#25-genkit) | 分别核对模型适配、错误回退、已输出内容和工具边界 | 增加宿主、HTTP 服务、管理面或模型扩展的工作量均需先评审 |
| 本机费用估计 | [27 ccusage](#27-ccusage)、[28 Tokscale](#28-tokscale)、[30 GenAI Prices](#30-genai-prices) | 对照记录重算、价格来源和结构化估价 | 只接受设备已有的合规用量，禁用桌面导入和原文留存 |

### 可比较的组合与未覆盖项

| 组合假设 | 可复用的职责 | 剩余缺口 | 评审结论 |
| --- | --- | --- | --- |
| 现成网关单独部署 | 从 07、09、17、20 中分别评估一个，按其原生入口和控制台核对 | 不保证可接入 SDK 触屏、完整的分权管理和四家订阅读数 | 同负载独立比较，不默认同时安装多个网关 |
| 网关已有记录与独立价格库 | 对照网关统计与 30 的合成用量估价 | 需有可独立授权的计量来源、模型映射和价格版本，同一请求不能重复计量 | 先核查网关自带账本，确认缺口再考虑附加组件 |
| 可嵌入核心与模型 SDK | 08 核心、21 或 24 分别与实际需要的厂商 SDK 比较 | 未提供的认证、路由、协议转换和持久化需要另审 | 库级优势不能直接换算成可交付网关 |
| 桌面切号工具加设备代理 | 可参考账号卡片、窗口和切换记录 | 一旦要求电脑保留会话、提供回调或持续上报即违反独立性 | 不满足要求，排除该部署方式 |

## 候选评估与推荐

**建议先评审 11 New API 的渠道、权限和账本组合。** 它与 12 Sub2API 的功能覆盖同为 83.9%，
综合分相差 1.25 分。11 可用 SQLite 且不强制独立缓存，12 的完整路径需要 PostgreSQL 与 Redis。
优先顺序取决于此项部署代价以及跨组重试能否关闭。两者都没有通过设备准入，
也没有任何候选能证明四家个人订阅可以在两款设备上直接登录、取数并对外提供通用推理。

| 需要做的决定 | 本轮技术建议 | 不能承诺的内容 |
| --- | --- | --- |
| 兼顾管理、转发与核账 | [11 New API](#11-new-api) 优先，[12 Sub2API](#12-sub2api) 作多账号对照 | RC 版本、管理权限、跨组行为、系统服务和 ARM32 均有准入条件 |
| 更重视手动锁定和故障恢复 | [17 Ferro Labs](#17-ferro-labs-ai-gateway) 作路由备选，[07 CLIProxyAPI](#07-cliproxyapi) 作协议备选 | 两者未同时证明原生协议、最小管理权限与 ARM32 就绪 |
| 复用已核验的 V7 文件 | [09 Inference Gateway](#09-inference-gateway) 做轻量转发基线，[19 OpenCode Router](#19-opencode-router) 只作受限对照 | 不能据此交付统一的自动切换、账号和管理功能 |
| 希望单机管理、SQLite 和密钥池 | [20 Nano LLM Proxy](#20-nano-llm-proxy) 仅作为轻量管理对照 | 上游密钥静态保护未满足要求，暂不作为可部署方案 |
| 查订阅及费用 | [平台授权](#四平台授权与计量证据)优先于工具声明，[30 GenAI Prices](#30-genai-prices)仅在已有授权用量时参与估价 | 缺官方读数不能以网关用量、估算费用或其他账号余额代替 |

[评分规则](#网关评分规则) · [总排名](#网关综合排名) · [专项排序](#专项工具排序) ·
[版本复核](#版本维护与校验复核) · [六条路线](#六条候选路线) ·
[分项决策](#逐项评审清单) · [剩余问题](#静态结论与验收缺口)

### 网关评分规则

统一评价 07 至 20 的**开源服务形态**。允许需要移植的候选进入比较。
默认按现有设备能否独立承担相应职责判断。只在企业版、外部托管端、未选插件或其他客户端
可以完成的动作不自动计入。各小项对应表 01 至 16 和逐项源码证据。
实测的 CPU、RSS 和启动时延在资源准入时单独比较，空间净增量仍待验。以上均不进入静态分数。

| 维度 | 权重 | 第 1 项 | 第 2 项 | 第 3 项 | 第 4 项 | 回查 |
| --- | ---: | --- | --- | --- | --- | --- |
| 账号 | 15 | 开发者凭据接入 | 多组上游凭据或目标 | 明确分组或范围限制 | 厂商允许的设备订阅登录与续期闭环 | [表 05](#表-05-平台覆盖)、[表 06](#表-06-登录与授权)、[表 07](#表-07-多账号与隔离) |
| 用量 | 15 | 请求及 Token | 费用或估价 | 可持久查询的历史 | 厂商额度、余额或重置来源 | [表 08](#表-08-额度和重置)、[表 09](#表-09-token-与费用) |
| 协议 | 15 | Chat | Responses | Messages | Gemini 原生请求 | [表 10](#表-10-协议入口)、[表 11](#表-11-高级请求能力) |
| 切换 | 15 | 人工固定目标 | 自动转移 | 健康目标间分发 | 跨请求冷却 | [表 12](#表-12-手动与自动切换) |
| 管理 | 10 | 本机网页 | 凭据维护 | 路由设置 | 可查询统计或观测数据 | [表 13](#表-13-网页与管理接口) |
| 安全 | 10 | 调用与管理身份分开 | 只读与写入区分 | 管理操作审计 | 凭据保护与敏感数据控制 | [表 14](#表-14-隐私和外发)、[权限复核](#权限和数据边界复核) |
| 设备 | 10 | 无头运行 | 无需另一台常开主机 | 取得 Linux ARMv7 程序 | 取得 Linux ARM64 程序 | [表 03](#表-03-发行物体量)、[表 15](#表-15-双机型适配) |
| 部署 | 5 | 原生服务主体 | 无需独立数据库服务 | 无需独立缓存服务 | 管理页可同包离线提供 | [表 02](#表-02-架构和依赖)、[表 04](#表-04-cpu-与内存) |
| 维护 | 5 | 稳定版本标识 | 许可范围可追溯 | 样本有上游校验值 | 同产品近期发版连续性 | [表 01](#表-01-项目与维护)、[发行包核查](#发行包核验记录) |

每个维度四项等权。`2` 为固定版本有直接证据，`1` 为限定条件、仅部分满足或仅能通过适配路径使用，
`0` 为该评分范围不提供、现有证据明确不满足，或未取得指定架构制品。`?` 为缺少足够证据，
当前不加分且不判定为已知不支持。证据完整度按已能判读的项数计算，明确不支持也属于已判读。
账号第 4 项均未得到可覆盖本应用范围的直接授权证明。额度字段存在不代表获得使用许可。

- 协议与切换按照原表逐列换算。原生得 2，条件或转接得 1。适配、无、非轮询、仅同请求退避、
  健康筛选及仅企业版提供的跨请求冷却得 0。正常轮询和故障转移不能互相代替。
- 设备架构项只看实际抽查的发布物。仅有 A64 原生扩展而缺可独立启动的程序得 1。
  部署项以被审功能组合为准，依赖特定配置或只能取得构建说明时最多得 1。
  缺少管理页不会因少了一个进程而获得“离线管理页”加分。
- 维护项按版本、许可、校验和发版分别计算。RC 或 beta 的稳定标识为 0，渠道版本分歧为 1。
  有明确的附加条款可追溯时不按许可证类别扣分，跨目录、版本或分发范围有分歧时得 1。
  仅本地计算摘要得 0。发版样本规则见[版本复核](#版本维护与校验复核)。
- **综合分**为各维度的“权重 × 四项得分之和 ÷ 8”之和。功能分只取前五维，满分 70。
  功能覆盖为功能分除以 70。证据完整度为已判读项数除以 36。
  上界仅把问号按 2 计算，不改变已知限制，不表示预计性能或成功概率。
- 按未舍入的综合分降序排列，再依次比较功能分、已判读数，最后编号小者在前。
  分数四舍五入至两位，比例至一位。仅用于本轮候选比较。未经授权、需要其他常开主机、
  目标 ABI 不匹配、权限不合要求、许可未核清或资源无实测的方案，均不可直接投入设备。

### 网关综合排名

入围优先看功能，前五维占 70%。兼容和治理能力只在对应检查点计分。
第一、第二名的可证分到补证上界之间存在重叠，不能据微小分差断言实际体验存在同等差距。

| 名次 | 网关 | 综合分 | 功能分 / 70 | 功能覆盖 | 证据完整度 | 仅补证据的上界 | 本轮用途 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | [11 New API](#11-new-api) | 82.50 | 58.75 | 83.9% | 97.2% | 86.25 | 管理与账本候选 |
| 2 | [12 Sub2API](#12-sub2api) | 81.25 | 58.75 | 83.9% | 97.2% | 85.00 | 多账号与调度对照 |
| 3 | [17 Ferro Labs AI Gateway](#17-ferro-labs-ai-gateway) | 78.13 | 53.13 | 75.9% | 97.2% | 81.88 | 路由与分权候选 |
| 4 | [20 Nano LLM Proxy](#20-nano-llm-proxy) | 72.50 | 51.25 | 73.2% | 94.4% | 78.75 | 轻量管理受阻 |
| 5 | [07 CLIProxyAPI](#07-cliproxyapi) | 70.63 | 50.63 | 72.3% | 94.4% | 76.88 | 协议优先备选 |
| 6 | [10 LiteLLM](#10-litellm) | 68.13 | 52.50 | 75.0% | 94.4% | 74.38 | 完整代理对照 |
| 7 | [13 9Router](#13-9router) | 65.00 | 50.63 | 72.3% | 88.9% | 76.25 | 多协议参考 |
| 8 | [18 Claude Code Router](#18-claude-code-router) | 65.00 | 46.88 | 67.0% | 94.4% | 71.25 | 客户端协议对照 |
| 9 | [14 One API](#14-one-api) | 64.38 | 45.63 | 65.2% | 91.7% | 73.13 | 传统渠道对照 |
| 10 | [08 Bifrost](#08-bifrost) | 52.50 | 38.75 | 55.4% | 94.4% | 58.75 | 可嵌入核心候选 |
| 11 | [15 Portkey Gateway](#15-portkey-gateway) | 47.50 | 36.88 | 52.7% | 94.4% | 53.75 | 转发组件参考 |
| 12 | [09 Inference Gateway](#09-inference-gateway) | 46.88 | 25.63 | 36.6% | 94.4% | 54.38 | V7 基准 |
| 13 | [19 OpenCode Router](#19-opencode-router) | 46.88 | 25.63 | 36.6% | 86.1% | 61.88 | 受限 V7 对照 |
| 14 | [16 Helicone AI Gateway](#16-helicone-ai-gateway) | 29.38 | 20.00 | 28.6% | 91.7% | 39.38 | 本轮排除 |

### 网关分项依据

每格四个字符，严格按上表从左到右四个检查点排列。比如 07 的协议为 `2222`，表明四种入站路由均有定义。其切换为 `1222`，手动指定目标仍须验证候选不外溢。点击项目名可定位固定版本依据。

| 项目 | 账号 | 用量 | 协议 | 切换 | 管理 | 安全 | 设备 | 部署 | 维护 | 已判定 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| [11 New API](#11-new-api) | `222?` | `2221` | `2122` | `2211` | `2222` | `2221` | `2202` | `2222` | `0220` | 35/36 |
| [12 Sub2API](#12-sub2api) | `222?` | `2221` | `2221` | `1212` | `2222` | `2121` | `2202` | `2002` | `2222` | 35/36 |
| [17 Ferro Labs AI Gateway](#17-ferro-labs-ai-gateway) | `222?` | `2210` | `2110` | `2222` | `2222` | `1221` | `2202` | `2222` | `2222` | 35/36 |
| [20 Nano LLM Proxy](#20-nano-llm-proxy) | `222?` | `2020` | `2120` | `1222` | `2222` | `21?0` | `2202` | `2222` | `2222` | 34/36 |
| [07 CLIProxyAPI](#07-cliproxyapi) | `221?` | `2001` | `2222` | `1222` | `1221` | `20?1` | `2202` | `2220` | `2222` | 34/36 |
| [10 LiteLLM](#10-litellm) | `221?` | `2220` | `2211` | `1222` | `2112` | `210?` | `2201` | `0011` | `2122` | 34/36 |
| [13 9Router](#13-9router) | `221?` | `2121` | `2221` | `1211` | `2112` | `2???` | `2200` | `0221` | `1122` | 32/36 |
| [18 Claude Code Router](#18-claude-code-router) | `221?` | `2121` | `2111` | `1211` | `2112` | `21?1` | `2200` | `0221` | `2222` | 34/36 |
| [14 One API](#14-one-api) | `222?` | `2120` | `2000` | `2211` | `2222` | `21??` | `2202` | `2222` | `2200` | 33/36 |
| [08 Bifrost](#08-bifrost) | `221?` | `1110` | `2111` | `1220` | `1111` | `100?` | `2200` | `1111` | `2222` | 34/36 |
| [15 Portkey Gateway](#15-portkey-gateway) | `221?` | `1100` | `2221` | `1220` | `0001` | `100?` | `2100` | `0210` | `2220` | 34/36 |
| [09 Inference Gateway](#09-inference-gateway) | `21??` | `2100` | `2110` | `1020` | `0001` | `1001` | `2222` | `2220` | `2222` | 34/36 |
| [19 OpenCode Router](#19-opencode-router) | `11??` | `1000` | `2220` | `1100` | `1111` | `1???` | `2222` | `2222` | `2222` | 31/36 |
| [16 Helicone AI Gateway](#16-helicone-ai-gateway) | `21??` | `1000` | `2000` | `1120` | `0001` | `100?` | `2100` | `2110` | `0120` | 33/36 |

### 网关入围与扣分理由

| 项目 | 关键差异、受限原因或缺失证据 |
| --- | --- |
| [11 New API](#11-new-api) | 渠道、令牌、账本和审计链较全。自动跨组重试与插件影响实际边界，余额不能覆盖四家订阅。当前为 RC，修改界面须处理额外声明和链接要求。 |
| [12 Sub2API](#12-sub2api) | 有调度组、用量快照和管理审计。主服务制品之外还须同机运行 PostgreSQL 和 Redis，厂商头部读数只覆盖部分窗口。分摊规则、限额生效时点与管理权限范围须再验。 |
| [17 Ferro Labs AI Gateway](#17-ferro-labs-ai-gateway) | 目标级重试和跨请求冷却分开，带配置历史、分范围密钥和审计。费用记录取决于存储配置。缺原生 Gemini，Messages 只能按通用透传复核，仪表盘会话可按权限发起模型请求。 |
| [20 Nano LLM Proxy](#20-nano-llm-proxy) | 密钥池、SQLite 和管理网页可一起评估。Responses 限定特定模型，无原生 Gemini。概览无金额。默认 SQLite 上游密钥缺少信封加密，不能直接满足凭据保护。 |
| [07 CLIProxyAPI](#07-cliproxyapi) | 四个入口和跨请求冷却有直接证据。前缀与亲和并存，手动锁定需核对实际选中项。用量队列移除后缺历史，插件额度不含普遍的订阅授权。面板可能首次下载，管理端可读取高敏材料。 |
| [10 LiteLLM](#10-litellm) | 代理支持多部署、预算和账单留存。团队密钥涉及数据库，SDK 也可能重试。已查 A64 原生扩展但仍需 Python 宿主。企业目录和代理功能分列。完整版管理审计仅计入企业许可。 |
| [13 9Router](#13-9router) | 内置组合与用量存储。缺价可能计零，回退可能改变计费对象。登录开关与调用授权分开，当前证据未建立专门的统计只读角色。npm 与同名标签提交不一致。 |
| [18 Claude Code Router](#18-claude-code-router) | 能映射部分本地额度和估价。独立管理页默认回环访问，管理凭据与业务分权不能画等号。多种协议依赖实际网关包，另有 Node 和原生 SQLite 绑定。可过滤部分出站头。 |
| [14 One API](#14-one-api) | 指定渠道时停止重试，常规路径对部分错误仍会重试。缺三个原生入口。可独立文件部署但上游未给可比的文件摘要，近窗口没有合格正式版本。 |
| [08 Bifrost](#08-bifrost) | 可用密钥和目标链丰富。核心、HTTP、治理插件分别计，缺少统一构建证明的分项只得条件分。动态熔断来自企业版。核验的是 Go 模块，不能将其当作 Linux 服务制品。企业 RBAC 及审计不计入开源版。 |
| [15 Portkey Gateway](#15-portkey-gateway) | 已核三个直接入口，等待提示只约束当前重试。预算取决于注入的校验器，不能把托管控制台、费用留存和本地完整管理算入开源服务。 |
| [09 Inference Gateway](#09-inference-gateway) | 有两种 ARM 制品和局部请求计价。内置池只轮询，不能按优先级避开冷却目标。模型名单限制透传，指标接口不提供账号和策略管理。 |
| [19 OpenCode Router](#19-opencode-router) | 有双架构制品和三个客户端入口，但绑定特定上游。按顺序选择健康模型不能证明有账号级自动接管，部分计量为近似值，不能支撑费用预算。 |
| [16 Helicone AI Gateway](#16-helicone-ai-gateway) | 入口只有 Chat。模型映射和限流不代表独立账本或跨请求停用。样本为 x64 测试版，控制面须核实独立性，标签与默认分支许可不同。 |

**复算示例**　11 的五项功能得分依次为 11.25、13.125、13.125、11.25、10，
合计 58.75。安全、设备、部署、维护另得 8.75、7.50、5、2.50，综合 82.50。
其唯一问号是本机订阅授权闭环，若将来取得充分证据，最多增加 3.75 分。
12 的功能分相同，维护证据多得 2.50 分，部署和安全合计少 3.75 分。
这里的差异来自静态条件，不能换算成设备运行速度。

**结果敏感性**　07 的四入口都已定位，但其持久计量和高权限管理仍有限制。
即使问号全部有利，分数也只能升到 76.88。09 已有可复核的 V7 隔离样本，
却不能据此抵消缺少故障转移与完整管理的功能差距。顾及这些差异，
[双机型适配表](#表-15-双机型适配)仍按移植条件分级，本节只按产品需求比较。

### 证据不足的具体范围

14 个网关共 504 个检查点，其中 472 个已有静态判断，32 个保留问号。
**问号不构成对部署的默许。** 这里按相同缺口合并到五组，每行可在上方原始分项中逐格定位。
原有 16 张矩阵提供功能和边界证据，下面列的是更严格的准入问题。

| 检查点 | 项目编号 | 数量 | 为何仍不能给分 | 改判需要的证据 |
| --- | --- | ---: | --- | --- |
| 账号 3 | 09、16、19 | 3 | 有目标列表、模型映射或部署池，未证明下游身份能被严格限定在组内 | 固定版本的授权与选择配置能约束主请求、别名、重试和透传，随后用组外目标做拒绝验证 |
| 账号 4 | 07、08、09、10、11、12、13、14、15、16、17、18、19、20 | 14 | 没有任一网关证明覆盖本项目要求的设备独立订阅授权与续期。明确受限的平台路径已在平台表中排除 | 只对厂商明确允许的用途复评，提供正式授权、回调、续期、失效和撤销条件。厂商禁止的用途不进入运行验证 |
| 安全 2 | 13、19 | 2 | 面板登录和下游调用验证不能推出独立的统计只读角色 | 可追溯的对象权限规则，能证明读者无法更改目标、触发调用或读取他人凭据 |
| 安全 3 | 07、13、14、18、19、20 | 6 | 看到了请求记录、配置或操作入口，但不能从中确认完整的管理变更审计 | 受保护的变更记录要能核对操作者、对象、变更范围和最终结果，且不得含密钥正文 |
| 安全 4 | 08、10、13、14、15、16、19 | 7 | 日志选项、插件或部分隐私控制不足以证明所选形态的凭据保护和外发范围 | 固定版本的持久化、备份、错误日志、回调和遥测证据，随后验证实际流量及磁盘内容 |

**适用范围会改变分数。** 09、15、16 以独立开源网关为边界，不计外部管理服务补出的权限与审计。
09 的请求头允许列表仅给局部保护分。15 的可选日志中间件会处理非流式响应，
截断响应并不能证明敏感数据已清除。07 的 v8 管理操作共用管理鉴权，不能由此获得独立统计只读分。
08 的企业角色和审计、10 的企业审计在开源基线记 0。18 的出站头过滤范围有限，仅给部分分。
20 的默认上游密钥存储有明确相反证据，静态保护项记 0。

**排序稳定性**　13 和 18 的综合分同为 65.00，13 以功能分优先。
09 和 19 的综合分及功能分相同，09 的已判读项更多，故排在 19 之前。
如果只补齐当前缺少的证据，不改变现有明确限制，14 项仍都缺目标机型的完整准入验证。

### 专项工具排序

其余 17 项不与完整网关混排。每组按最贴近原始需求的用途排序，再比较是否能基于设备自身数据、
是否有可定位的独立组件，最后看依赖与授权限制。每个名次都要结合用途理解。
例如 26 更适合作为订阅展示参考，30 则优先用于本机估价。不把两个项目当成可以相互替代的登录模块。
账号组先看多平台和切换交互，嵌入库先看流中错误与回退，计量组优先可用脱敏字段完成的工作。

| 类别 | 组内顺序 | 项目 | 优先对照任务 | 保留理由 | 不能承担的职责或限制 |
| --- | --- | --- | --- | --- | --- |
| 账号与切换 | 1 | [01 CC Switch](#01-cc-switch) | 四平台视图、用量和路由关系 | 对照官方卡、优先队列和实际目标 | 桌面代理和账号文件不可随包迁入 |
| 账号与切换 | 2 | [02 Orca](#02-orca) | 多账号与会话归属 | 对照同一轮生成和新会话、共享与隔离登录 | 依赖本机 CLI 的读数不能从用户电脑借用 |
| 账号与切换 | 3 | [03 Quosparr](#03-quosparr) | 多来源额度及预警 | 官方读数和本地折算分列 | Gemini 标签受 Antigravity 登录环境约束 |
| 账号与切换 | 4 | [04 Quotio](#04-quotio) | 管理面与后台代理分工 | 对照周窗缺字段及快照刷新 | macOS 组件及依赖 07 的功能不重复计分 |
| 账号与切换 | 5 | [06 Tracker](#06-tracker) | 分账号缓存、限流等待 | 核对模型访问与订阅余量的区别 | 凭据来源和零费用折算受限 |
| 账号与切换 | 6 | [05 Headroom](#05-headroom) | 限额与登录错误的分类 | 对照明确受限时的账户选择 | 仅双平台，依赖已有客户端 |
| 可嵌入模型库 | 1 | [24 CloudWeGo Eino](#24-cloudwego-eino) | 取消、流异常与候选回调 | 优先比较流中已有部分内容的语义 | 候选由宿主提供，缺网关和管理面 |
| 可嵌入模型库 | 2 | [25 Genkit](#25-genkit) | 有序回退和工具边界 | 内置中间件可区分单次生成与下次重试 | 工具执行及遥测需收敛，无完整内网管理 |
| 可嵌入模型库 | 3 | [22 Pydantic AI](#22-pydantic-ai) | 按异常和输出校验回退 | 对照流式分段失败和模型固定 | Python 核心绑定及可选 SDK 版本未闭合 |
| 可嵌入模型库 | 4 | [21 Any-LLM](#21-any-llm) | 四提供方请求和分块转换 | 比较统一客户端及供应商参数 | 底层 SDK 重试不提供跨账号策略 |
| 可嵌入模型库 | 5 | [23 Vercel AI SDK](#23-vercel-ai-sdk) | 模型注册与网页流事件 | 比较中间件和主动取消的呈现 | Node 宿主及托管网关不能算作设备内现成功能 |
| 计量与价格 | 1 | [30 GenAI Prices](#30-genai-prices) | 本机历史估价 | 可独立比较条件单价、供应商和分层计算 | 依赖版本有缺口，价格偏差不能触发切换 |
| 计量与价格 | 2 | [26 CodexBar](#26-codexbar) | 多平台订阅来源展示 | 比较窗口、重置和不可用原因 | 部分依赖现有会话，Linux CLI 体量较大 |
| 计量与价格 | 3 | [27 ccusage](#27-ccusage) | 本地记录计量 | 比较原始费用与重算规则、重复条目 | 不能要求外部桌面档案，另计平台程序 |
| 计量与价格 | 4 | [28 Tokscale](#28-tokscale) | 多来源查价 | 比较模型别名、价格缓存、版本漂移 | 价格刷新和记录上传需要单独审查 |
| 计量与价格 | 5 | [29 Claude Code Usage Monitor](#29-claude-code-usage-monitor) | 窗口趋势和消耗速度 | 比较低样本与突发消耗的提示 | 只有 Claude，预测不代表官方剩余量 |
| 下游客户端 | 1 | [31 Cline](#31-cline) | OpenAI Compatible 档案的默认值、身份头与用量终态 | 作为设备网关的典型下游对照，缺价与准入反例可直接复核 | 桌面扩展运行时、订阅 OAuth、遥测与自动批准不纳入，不作设备组件 |

**四家 SDK 与基础组件**　[官方 SDK](#四家官方-sdk)不再列为额外的网关或新项目。
当模型调用已由选中的网关覆盖时，无需重复引入厂商客户端。若另有组织查账需求，先确认授权范围，
再单独审查相应接口和依赖。[系统包依赖测算](#系统包依赖测算)里的 12 个根包合并值只用于估算，
不作为默认安装清单。HTTPX 与 httpx2 不能混同。Python 的核心绑定和 gRPC 还需满足共同版本范围。
网页折线、数据缺口和时间窗先比较 uPlot，复杂联动看 ECharts，基础图表可对照 Chart.js。
这些库只负责绘图，不承担设备采集、登录或路由。

复核依据见 [07 共用管理鉴权](https://github.com/router-for-me/CLIProxyAPI/blob/bdfbde680ea9ab11d8d8565cf4dc451234caea05/internal/api/server_management_v8.go#L20)、[08 企业功能](https://github.com/maximhq/bifrost/blob/8dd4e5ce78e8571546a0020561ae66b141cc4ceb/docs/overview.mdx#L122)、[09 透传头限制](https://github.com/inference-gateway/inference-gateway/blob/bd4f28a3bd8fe647bea20f10e047ce61f53ec019/api/proxy.go#L22)、[10 审计写入前提](https://github.com/BerriAI/litellm/blob/262abf4f94f480c68fa062ce63c3765d0ed68903/litellm/proxy/management_helpers/audit_logs.py#L512)、[LiteLLM 审计说明](https://docs.litellm.ai/docs/proxy/audit_logs)、[15 日志内容](https://github.com/Portkey-AI/gateway/blob/ca7712947ec8c0887803990b746740d36011c697/src/middlewares/log/index.ts#L59)、[18 出站头过滤](https://github.com/musistudio/claude-code-router/blob/beff3fc92b4e262ade755fab21fd14427a80f54f/packages/core/src/gateway/core-runtime/upstream-header-sanitizer.ts#L176)。

### 版本维护与校验复核

保留 [31 个原始版本及提交](#表-01-项目与维护)和 [58 份制品记录](#发行包核验记录)。
另查 31 个仓库的公开发布流。发布流有新标签时只读差异，不沿用旧包的摘要证明新包，
也不把预览版、插件、移动版或其他语言绑定当成被评组件的替代品。

- [07 的版本差异](https://github.com/router-for-me/CLIProxyAPI/compare/v8.1.32...v8.1.33)
  涉及 Codex 流式处理和用量翻译。[8.1.33 发布清单](https://github.com/router-for-me/CLIProxyAPI/releases/tag/v8.1.33)
  仍列 Linux amd64 和 aarch64，未见 V7。维持 8.1.32 评分，升级需重新核对流式终态与计量。
- [27 的版本差异](https://github.com/ccusage/ccusage/compare/v20.1.3...v20.1.4)
  涉及 Antigravity 模型解析。[20.1.4](https://github.com/ccusage/ccusage/releases/tag/v20.1.4)
  不替代原 20.1.3 的入口包和平台子包数据。复评重点是同一记录的模型归属和去重结果。
- **05 Headroom**　[0.4.0 发布元数据](https://api.github.com/repos/pauldomanski/headroom/releases/tags/v0.4.0)
  的上传资产为 0，已核对标签对应源码树，未找到对应自动源码压缩包的上游摘要。
  Git 提交固定内容版本，重新归档的压缩字节可以不同，保留“自算”。
- **14 One API**　[0.6.10 发布元数据](https://api.github.com/repos/songquanpeng/one-api/releases/tags/v0.6.10)
  中 4 个资产没有公开 digest。[Linux 发布流程](https://github.com/songquanpeng/one-api/blob/3915ce9814b8261a1ab13ed93adec58b463cd75c/.github/workflows/linux-release.yml#L49)
  可定位 arm64 构建与上传，未见随附的同文件校验清单。该文件不得按已完成上游完整性校验交付。
- 09 另列校验清单和签名材料，17 发布清单含签名及证书。这里只确认发布物登记，不声称已核实签名、
  构建者身份或整个供应链。08 的 h1 只覆盖所核 Go 模块。13 的 npm 和 GitHub 基线、
  16 的许可变化见[版本分歧与历史基线](#版本分歧与历史基线)。

维护抽样取每个网关 [GitHub Releases](https://docs.github.com/en/rest/releases/releases#list-releases)
最近至多 35 条记录，08 再限定 transports 组件。计入 2026 年 7 月至 12 月 20 日间，
未标记预发布且版本形如 x.y.z 的记录，可带 v。两条以上得 2，一条得 1，窗口内未见得 0。
这是固定样本中的发版连续性，不外推全年发布频率、维护者响应时间或漏洞修复速度。
11 的 RC、16 的 beta 被排除。13 只统计 GitHub 正式版本，npm 版本漂移另外记录。

| 项目 | 评分版本 | 匹配记录数 | 窗口内正式标签数 | 最近两个合格标签 |
| --- | --- | ---: | ---: | --- |
| [07 CLIProxyAPI](#07-cliproxyapi) | [v8.1.32](https://github.com/router-for-me/CLIProxyAPI/releases/tag/v8.1.32) | [35](https://api.github.com/repos/router-for-me/CLIProxyAPI/releases?per_page=35) | 35 | v8.1.33、v8.1.32 |
| [08 Bifrost](#08-bifrost) | [transports/v2.9.2](https://github.com/maximhq/bifrost/releases/tag/transports/v2.9.2) | [3](https://api.github.com/repos/maximhq/bifrost/releases?per_page=35) | 3 | transports/v2.9.2、transports/v2.9.1 |
| [09 Inference Gateway](#09-inference-gateway) | [v0.71.3](https://github.com/inference-gateway/inference-gateway/releases/tag/v0.71.3) | [35](https://api.github.com/repos/inference-gateway/inference-gateway/releases?per_page=35) | 35 | v0.71.3、v0.71.2 |
| [10 LiteLLM](#10-litellm) | [v1.114.2](https://github.com/BerriAI/litellm/releases/tag/v1.114.2) | [35](https://api.github.com/repos/BerriAI/litellm/releases?per_page=35) | 26 | v1.114.2、v1.114.1 |
| [11 New API](#11-new-api) | [v1.0.0-rc.53](https://github.com/QuantumNous/new-api/releases/tag/v1.0.0-rc.53) | [35](https://api.github.com/repos/QuantumNous/new-api/releases?per_page=35) | 0 | 此窗口未见合格样本 |
| [12 Sub2API](#12-sub2api) | [v0.2.30](https://github.com/Wei-Shaw/sub2api/releases/tag/v0.2.30) | [35](https://api.github.com/repos/Wei-Shaw/sub2api/releases?per_page=35) | 35 | v0.2.30、v0.2.29 |
| [13 9Router](#13-9router) | [npm 0.6.3](https://www.npmjs.com/package/9router/v/0.6.3) | [35](https://api.github.com/repos/decolua/9router/releases?per_page=35) | 3 | v0.5.35、v0.5.20 |
| [14 One API](#14-one-api) | [v0.6.10](https://github.com/songquanpeng/one-api/releases/tag/v0.6.10) | [35](https://api.github.com/repos/songquanpeng/one-api/releases?per_page=35) | 0 | 此窗口未见合格样本 |
| [15 Portkey Gateway](#15-portkey-gateway) | [v1.15.2](https://github.com/Portkey-AI/gateway/releases/tag/v1.15.2) | [35](https://api.github.com/repos/Portkey-AI/gateway/releases?per_page=35) | 0 | 此窗口未见合格样本 |
| [16 Helicone AI Gateway](#16-helicone-ai-gateway) | [v0.2.0-beta.30](https://github.com/Helicone/ai-gateway/releases/tag/v0.2.0-beta.30) | [22](https://api.github.com/repos/Helicone/ai-gateway/releases?per_page=35) | 0 | 此窗口未见合格样本 |
| [17 Ferro Labs AI Gateway](#17-ferro-labs-ai-gateway) | [v1.6.3](https://github.com/ferro-labs/ai-gateway/releases/tag/v1.6.3) | [35](https://api.github.com/repos/ferro-labs/ai-gateway/releases?per_page=35) | 35 | v1.6.3、v1.6.1 |
| [18 Claude Code Router](#18-claude-code-router) | [v3.1.6](https://github.com/musistudio/claude-code-router/releases/tag/v3.1.6) | [30](https://api.github.com/repos/musistudio/claude-code-router/releases?per_page=35) | 25 | v3.1.6、v3.1.5 |
| [19 OpenCode Router](#19-opencode-router) | [v2.3.1](https://github.com/G-Aman/opencode-router/releases/tag/v2.3.1) | [7](https://api.github.com/repos/G-Aman/opencode-router/releases?per_page=35) | 7 | v2.3.1、v2.3.0 |
| [20 Nano LLM Proxy](#20-nano-llm-proxy) | [v0.3.1](https://github.com/kmmuntasir/nano-llm-proxy/releases/tag/v0.3.1) | [4](https://api.github.com/repos/kmmuntasir/nano-llm-proxy/releases?per_page=35) | 4 | v0.3.1、v0.3.0 |

**许可复审**　[11 的版本声明](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/README.md#L323)列出 AGPL-3.0 和界面署名、原项目链接义务，
需同时核对 NOTICE 与所有依赖。[10 的许可范围](https://github.com/BerriAI/litellm/blob/262abf4f94f480c68fa062ce63c3765d0ed68903/LICENSE#L3)单列企业目录。
[16 的抽查标签](https://github.com/Helicone/ai-gateway/blob/081f310be779f27122e6038e81e2359c44db4ecb/LICENSE#L1)与[其默认分支](https://github.com/Helicone/ai-gateway/blob/9649b27bdc9fb0907d359e899894102a15f3a085/LICENSE)
采用不同许可。仅评对应标签，未对修改后的分发物或服务条款作出授权判断。

### 权限和数据边界复核

对每个网关追加一条会影响入围的具体证据。这里只审查公开源码、文档和配置。
应分开确认允许访问的服务商、选定模型、身份、计费方、附带下载和遥测目的地。
没有实际抓包或进程证据时，不能承诺配置生效后无额外外联。
[功能级授权原则](https://owasp.org/API-Security/editions/2023/en/0xa5-broken-function-level-authorization/)
也适用于页面以外的管理接口。

| 对象 | 固定版本静态结论 | 对本项目的影响 | 证据 |
| --- | --- | --- | --- |
| [07 CLIProxyAPI](#07-cliproxyapi) · 管理页与用量队列 | 管理面有配置、凭据下载和插件操作。关面板自动更新仍可能首次下载。内存统计默认关闭，启用后读取队列会移除条目。 | 必须证明离线资源来源、管理范围和丢样提示。无法隔离凭据下载时不开放原始管理面。 | [面板参数](https://github.com/router-for-me/CLIProxyAPI/blob/bdfbde680ea9ab11d8d8565cf4dc451234caea05/config.example.yaml#L135)、[统计开关](https://github.com/router-for-me/CLIProxyAPI/blob/bdfbde680ea9ab11d8d8565cf4dc451234caea05/config.example.yaml#L1501)、[v8 路由](https://github.com/router-for-me/CLIProxyAPI/blob/bdfbde680ea9ab11d8d8565cf4dc451234caea05/internal/api/server_management_v8.go#L54) |
| [08 Bifrost](#08-bifrost) · 核心与治理 | 虚拟密钥可约束预算，核心有条件回退，动态熔断文档列入企业版。 | 核心库没有获得 HTTP 治理功能的全部分数，插件与控制台需逐项确认。 | [虚拟密钥](https://github.com/maximhq/bifrost/blob/8dd4e5ce78e8571546a0020561ae66b141cc4ceb/docs/features/governance/virtual-keys.mdx#L26)、[企业熔断](https://github.com/maximhq/bifrost/blob/8dd4e5ce78e8571546a0020561ae66b141cc4ceb/docs/enterprise/circuit-breaker.mdx#L9)、[构建依赖](https://github.com/maximhq/bifrost/blob/8dd4e5ce78e8571546a0020561ae66b141cc4ceb/transports/Dockerfile#L27) |
| [09 Inference Gateway](#09-inference-gateway) · 模型范围及费用 | 轮询、路由名单和通用透传有各自的作用范围。Chat 的价格取自随包目录，未知或受限模型可能没有费用。 | 不能以名单失效换原生透传，也不能按零费用开放新调用。 | [名单判断](https://github.com/inference-gateway/inference-gateway/blob/bd4f28a3bd8fe647bea20f10e047ce61f53ec019/api/proxy.go#L41)、[策略集合](https://github.com/inference-gateway/inference-gateway/blob/bd4f28a3bd8fe647bea20f10e047ce61f53ec019/providers/routing/pool.go#L75)、[估价口径](https://github.com/inference-gateway/inference-gateway/blob/bd4f28a3bd8fe647bea20f10e047ce61f53ec019/README.md#L703) |
| [10 LiteLLM](#10-litellm) · 开源与企业边界 | 路由器区分默认回退、上下文和策略错误。虚拟密钥管理依赖代理，企业目录采用独立许可。 | 不将整套代理能力归入 Python Router。SDK 和代理重试须合并评估。 | [回退分类](https://github.com/BerriAI/litellm/blob/262abf4f94f480c68fa062ce63c3765d0ed68903/litellm/router.py#L90)、[许可边界](https://github.com/BerriAI/litellm/blob/262abf4f94f480c68fa062ce63c3765d0ed68903/LICENSE#L3) |
| [11 New API](#11-new-api) · 账号、日志和分组 | 身份检查区分角色。日志有管理员、本人和审计入口。启用自动跨组重试后，一个组的候选耗尽可能继续到下一组。 | 跨组禁止须对所有客户端和失败路径有效。不能仅检查首个请求。 | [身份与角色](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/middleware/auth.go#L52)、[审计路由](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/router/api-router.go#L330)、[跨组策略](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/service/channel_select.go#L87) |
| [12 Sub2API](#12-sub2api) · 应用与后台服务 | 管理组挂有鉴权、访问范围、审计和部分二次验证。特定 Key 窗口按请求后统计，并发时可能超过软上限。 | 不能以软上限替代硬预算。未确认同机数据库、缓存和网关可保留原厂资源。 | [管理分层](https://github.com/Wei-Shaw/sub2api/blob/bbdd6de93857a7c3c1a678488f9a963ba4406896/backend/internal/server/routes/admin.go#L26)、[窗口语义](https://github.com/Wei-Shaw/sub2api/blob/bbdd6de93857a7c3c1a678488f9a963ba4406896/README.md#L739)、[数据服务](https://github.com/Wei-Shaw/sub2api/blob/bbdd6de93857a7c3c1a678488f9a963ba4406896/README.md#L211) |
| [13 9Router](#13-9router) · 计价及外发 | 缺输入、未知价格或计算异常可能给出零费用。控制台和模型调用的授权入口分开。 | 必须能识别价格缺失、限制跨资费回退并关闭无关外联。 | [估价逻辑](https://github.com/decolua/9router/blob/44e0aa4ffabc1ea8665b12a5de2a5bfb127a9cfd/src/lib/db/repos/usageRepo.js#L137)、[管理分区](https://github.com/decolua/9router/blob/44e0aa4ffabc1ea8665b12a5de2a5bfb127a9cfd/src/dashboardGuard.js#L40) |
| [14 One API](#14-one-api) · 旧版渠道和日志 | 指定渠道不再重试。未指定时错误分类较宽，日志查询按本人及管理员划分。 | 须验证认证失败不改发。上游资产摘要缺失单独阻塞分发。 | [重试判定](https://github.com/songquanpeng/one-api/blob/3915ce9814b8261a1ab13ed93adec58b463cd75c/controller/relay.go#L105)、[日志权限](https://github.com/songquanpeng/one-api/blob/3915ce9814b8261a1ab13ed93adec58b463cd75c/router/api.go#L110) |
| [15 Portkey Gateway](#15-portkey-gateway) · 网关与托管服务 | 预算校验通过宿主注入，通用代理路径不能证明具备独立控制台。 | 不得把托管后台算成内网完整管理。 | [预算钩子](https://github.com/Portkey-AI/gateway/blob/ca7712947ec8c0887803990b746740d36011c697/src/handlers/services/preRequestValidatorService.ts#L6)、[HTTP 根入口](https://github.com/Portkey-AI/gateway/blob/ca7712947ec8c0887803990b746740d36011c697/src/index.ts#L92) |
| [16 Helicone AI Gateway](#16-helicone-ai-gateway) · 入站与转换 | Chat 请求可映射到其他后端，目标枚举不等于入站类型集合。 | 限制为协议映射参考，不能据此扩充 Messages 与 Gemini 入口。 | [入口枚举](https://github.com/Helicone/ai-gateway/blob/081f310be779f27122e6038e81e2359c44db4ecb/ai-gateway/src/endpoints/mod.rs#L58)、[后端映射](https://github.com/Helicone/ai-gateway/blob/081f310be779f27122e6038e81e2359c44db4ecb/ai-gateway/src/endpoints/mod.rs#L89) |
| [17 Ferro Labs AI Gateway](#17-ferro-labs-ai-gateway) · 会话、只读和冷却 | 控制台有范围密钥及审计。模型路由也可接受带相应权限的面板会话。目标冷却按时刻生效。 | 复核只读会话能否触发计费。按错误分类区分同一目标重试与更换目标。 | [控制台](https://github.com/ferro-labs/ai-gateway/blob/3d0a76c89b99f2a348b9515da1b5ed4e6903c190/README.md#L159)、[会话范围](https://github.com/ferro-labs/ai-gateway/blob/3d0a76c89b99f2a348b9515da1b5ed4e6903c190/internal/httpserver/router.go#L538)、[冷却写入](https://github.com/ferro-labs/ai-gateway/blob/3d0a76c89b99f2a348b9515da1b5ed4e6903c190/gateway_pipeline.go#L772) |
| [18 Claude Code Router](#18-claude-code-router) · 本机估价和网页授权 | 用量存储优先使用明示费用，否则调用估价器。管理服务默认回环访问。 | 费用须显示来源与覆盖率。网页可编辑不等于内网程序具有受限的管理权。 | [成本优先级](https://github.com/musistudio/claude-code-router/blob/beff3fc92b4e262ade755fab21fd14427a80f54f/packages/core/src/usage/store.ts#L158)、[管理入口](https://github.com/musistudio/claude-code-router/blob/beff3fc92b4e262ade755fab21fd14427a80f54f/packages/core/src/web/management-server.ts#L125) |
| [19 OpenCode Router](#19-opencode-router) · 特定上游和统计 | 发布物存在 32 位程序。一个响应组装路径使用固定输入与分词近似值，不能作为真实用量。 | 只作架构与输入格式对照，不能发放通用调用权或拿近似值结账。 | [响应计量](https://github.com/G-Aman/opencode-router/blob/9a8ee1430c823ab4793a5fc0596e82d04abe088c/main.go#L1535)、[默认选择](https://github.com/G-Aman/opencode-router/blob/9a8ee1430c823ab4793a5fc0596e82d04abe088c/models_sync.go#L88) |
| [20 Nano LLM Proxy](#20-nano-llm-proxy) · 上游密钥与权限 | 用户密钥做摘要，账号、提供方和用量路由有会话与管理员检查。上游密钥保存在 SQLite 中，项目明确说明缺少信封加密。 | 默认方式不满足本项目上游凭据保护。仅回环模式没有登录，不能用它承接内网管理。 | [凭据保存](https://github.com/kmmuntasir/nano-llm-proxy/blob/043135b33a9f3b9fa9e3acab5083faaf92fb9b83/README.md#L474)、[管理对象](https://github.com/kmmuntasir/nano-llm-proxy/blob/043135b33a9f3b9fa9e3acab5083faaf92fb9b83/internal/gateway/routes.go#L49)、[写入与清理](https://github.com/kmmuntasir/nano-llm-proxy/blob/043135b33a9f3b9fa9e3acab5083faaf92fb9b83/internal/gateway/routes.go#L105) |

**必须独立核验的风险**　授权入口和模型调用使用不同身份。不得把厂商网页密码、个人 Cookie、
模型请求正文和原始管理响应保存在报告、日志或网页草稿里。不能通过关闭原厂认证、借用其他应用登录文件、
隐式启用收费渠道或允许任意上游地址补足缺口。对涉及分组、续期、日志、插件和价格更新的候选，
必须复查未启用和启用后的两种行为。

### 六条候选路线

**主选 C，备选 B，轻量化选 D 中的 09。** 这三个位置对应不同的评审目标。
A 保留为协议优先时的替代，E 只比较嵌入能力，F 作为条件补充。每次只评估一个实际负责转发的网关，
避免多层重试、重复授权和重记账。下表按 [表 03 的固定样本](#表-03-发行物体量)列出展开字节，
不含另一种架构、系统包、运行日志和用户数据，不能作为 RAM 或安装增量。

| 路线 | 候选与本轮位置 | 现成覆盖和复用范围 | 构建与存储负担 | 主要缺口与退回条件 |
| --- | --- | --- | --- | --- |
| A 综合网关 | [07 CLIProxyAPI](#07-cliproxyapi) · 协议优先备选 | 四种入口和多密钥选择。先看现有优先与冷却，禁止再叠加第二套独立回退 | 无插件版 A64 展开 80,645,943 B。普通版另有动态库和插件问题 | 缺 V7 实证。未证面板可按要求离线交付、用量历史完整、管理令牌最小化前，不作主选 |
| B 原生路由 | [17 Ferro Labs](#17-ferro-labs-ai-gateway) · 备选，[08 Bifrost](#08-bifrost) 作核心比较 | 17 的手动、自动、分摊与冷却均有直接依据。08 的治理和核心服务分开看 | 17 的 A64 包展开 43,588,880 B。08 的 37,261,697 B 仅是核心源码 | 若四入口必须全部原生，17 在该条件下不入选。08 的企业熔断不能拿来补开源版缺口 |
| C 完整管理 | [11 New API](#11-new-api) · 首选评审，[12 Sub2API](#12-sub2api) 作多账号对照 | 11 的管理、渠道、计量和审核集中，优先复核单机 SQLite 路径。12 可比较账号组调度和软上限 | 11 的 A64 程序 139,133,193 B。12 的 A64 包展开 120,278,104 B，另需数据库和缓存 | 11 有 RC、界面许可、ARM32 和跨组限制。无法证明禁止越组时停止该路线，改比 17 的定向策略。12 的额外服务必须同设备 |
| D 轻量设备 | [09 Inference Gateway](#09-inference-gateway) · V7 基线，[20 Nano LLM Proxy](#20-nano-llm-proxy) 作单机管理对照 | 09 以 4 路回环验证并发能力，19 作低内存单路对照。20 比较本机用户、密钥池和统计 | 09 的 V7 包展开 37,600,772 B。20 的 A64 包展开 16,851,831 B，另计 SQLite 增长 | 09 没有完整优先队列和管理面。20 缺 V7、原生 Gemini 和符合要求的密钥保护。完整需求不降级，不能将任一列为成品 |
| E 可嵌入库 | [24 Eino](#24-cloudwego-eino)、[25 Genkit](#25-genkit)、[08 Core](#08-bifrost) 分别对照 | 对比工具与流式失败的处理。只有明确缺少相应职能才考虑额外厂商 SDK | 24、25 模块源码分别 10,247,801 B、8,608,999 B，均不含可运行宿主 | 缺设备宿主、内网管理、数据留存和双端权限的产品级证据。未批准自研前不将库拼成方案 |
| F 专项补充 | [30 GenAI Prices](#30-genai-prices) · 有条件补充，[26 CodexBar](#26-codexbar) 仅作体验参考 | 计量优先采用厂商正式报告与已选网关已有记录。只在确有缺价且允许估算时比较 30 | 30 的 wheel 展开 1,928,074 B，仍需匹配 Python 依赖。22 可能已引入同一包 | 不用估算代替缺失账单，缺授权时只保留官方入口。不能接受额外外联时不启用依赖联网更新的能力 |

#### 首选如何变化

- **预算、审计和内网改配同等重要**时，先比 C 的 11 和 12。11 的发行文件更大，但可选本机存储。
  12 的主包较小，算上两个独立数据服务后结论可能变化，需要同负载对照。
- **所有客户端原生请求格式不可缺**时，优先比较 A 的 07 与 C 的 11。
  07 入口齐全，但其管理面和队列问题与入口数无关。若凭据权限无法收敛，停止该组合。
- **只允许原生 V7 发行物**时，09 的并发优势与 19 的低内存占用已有[单机实测](#并发与资源取舍)。
  19 虽有三个入口，但受限于特定上游及近似计量。两者都不能独立满足全量需求。
- **任意一项硬性要求无法保留**时，该路线的结论为“不满足当前组合”。
  不能未经批准转为其他收费来源、关闭权限检查、运行外置网关或者改写客户端登录状态。

### 平台、入口与机型的交叉判断

下表列能改变结论的组合。每行以[平台说明](#四平台授权与计量证据)和被选项目的固定版本为界。
未知的协议转换、未授权身份及未列出的模型一律不计入已支持范围。
所有行的真实厂商调用样本均为 0。合成上游的硬件样本另计。V7 和 A64 表示样本架构，不能由设备名称推断实际用户空间。

| 平台与账号 | 入口与关键语义 | 静态结论 | Go 与 Go+ 仍缺的证据 |
| --- | --- | --- | --- |
| ChatGPT 个人计划 | 官方 Responses 计划调用与身份登录分别授权 | [回环回调](https://developers.openai.com/siwc/token-sharing-open-source/sign-in)发生在浏览器所在主机。07 绑定已有登记也不能证明新装设备可从零独立授权 | 两款机型均须证明合规的无桌面登录、续期和撤销。不得以电脑搬运会话替代 |
| OpenAI 开发者项目 | Chat 与 Responses 分开。工具、历史引用、取消和末事件单测 | 07 有两类入口。11 的 Responses 按渠道确认。09 原生 Responses 限 OpenAI | 普通版待确认。增强版样本中 09 已启动，07 和 11 的抽查程序为 A64 |
| Claude 个人订阅 | Claude.ai 登录、订阅余量和对外 Messages | [官方限制](https://code.claude.com/docs/en/legal-and-compliance)排除第三方收集或代理消费端凭据的路径。桌面读数只供参考 | 两机型均不通过该授权路径。硬件增配不能改变适用范围 |
| Claude 开发者项目 | Messages 的内容块、工具、缓存和停止原因 | 07、11 有直接入口，09 限对应上游。计数辅助接口须单独核对 | 两机型分开验证同上游流式终态、组织用量权限和密钥撤销 |
| Antigravity 个人权益 | 官方客户端、额度窗口与原始模型调用分开 | [官方 FAQ](https://antigravity.google/docs/faq/)排除将运行环境用作外部推理代理。Google Agent 参数不代表订阅授权 | 无论机型均不把个人权益并入自动队列。官方环境能否在设备上显示获准读数仍受安装条件限制 |
| Gemini 开发者项目 | generateContent 与流式入口，含多模态 | 07 和 11 有明确入口。17 的供应商适配不能当作同名入站协议。限流按项目识别 | 两款设备都需复核实际用户空间、图像负载和项目内多把密钥共享限额 |
| Grok 个人订阅 | Grok Build 登录及订阅重置 | [订阅与 API 分开计费](https://docs.grok.com/developers/faq/accounts)。未取得通用第三方读取全量信用余额的授权证据 | 保留官方入口，不能将编辑器上下文或团队用量替代订阅余额 |
| xAI 开发者团队 | 指定模型的兼容调用和团队管理报告 | 07、11、17 有 xAI 相关适配。09 只列出名称相近的 Groq。查询[团队用量](https://docs.grok.com/developers/management-api-guide.md)另需管理授权 | 逐机验证调用权限与查账权限独立撤销。验证上游兼容后才展示实际可用的模型 |

### 同一次请求如何判定

| 复核场景 | 已获证据 | 不应给出的结论 |
| --- | --- | --- |
| 手动固定目标后上游拒绝 | 14 的指定渠道有禁止重试分支，11 的自动组存在跨组重试路径 | 不能由页面显示“手动”推断全部底层插件已停止改发 |
| 额度收紧与恢复 | 17 跨请求记录冷却。08 的动态熔断属企业版。25 只在本次生成中跳过 | 不把查询退避、请求内等待和持久冷却算作同一项 |
| 流已输出或工具结果未知 | 24 能分类主动取消和部分流失败，13 有检查空流的处理 | 没有一条静态证据可以保证全部客户端、代理与厂商都不会重复执行 |
| 用量记录与费用 | 07 的队列被消费后移除。13 缺价可能呈现零，18 先看显式费用再估价 | 不把无样本视为免费，不以一次客户端响应断言只有一次计费尝试 |
| 关闭网页或重启 | 现有控制台和进程分工可以核查，[设备公共规则](../_shared.md#运行开关与退出)已经定义后台语义 | 不能由无头进程存在推定其符合本项目的双端生命周期、断电恢复和卸载规范 |

## 逐项评审清单

下面的 A 至 H 是**需求项**，与前文的 A 至 F 组合路线分开编号。
“首选”仅指出应优先核实的职责，表中没有授权新增依赖或确认自研。
验证量沿用小、中、大三档。小为单项静态核对，中为多端联调或异常回归，大为跨协议、
授权、恢复或资源的联合验证。没有团队基线和运行样本，不估算开发人日。

| 需求项 | 优先候选 | 备选或参考 | 排除范围、原因与需评审的缺口 | 验证量与当前决定 |
| --- | --- | --- | --- | --- |
| A 端内网关 | [11 New API](#11-new-api) | 17 路由备选，07 协议备选，09 验证 V7 | 不选外部主机。是否具备可维护的 ARM32 构建、可保留原厂资源和进程退出能力 | 大，推荐未批准 |
| B 订阅与身份 | [各平台获准的登录或项目凭据](#四平台授权与计量证据) | 01、02 的交互，03、26 的来源提示 | 排除复制桌面会话、未授权代转及跨用户共享。仅官方入口的项目不可标为已登录。四家统一订阅闭环尚未成立 | 大，受授权限制 |
| C 计量与留存 | [11 渠道日志与账本](#11-new-api)及各厂商报告 | 12 的窗口、30 条件估价，27 与 28 作口径对照 | 排除只依赖出队记录或未知价格即零。需评审本机统计缺口、去重、恢复与保留要求 | 大，推荐未批准 |
| D 路由与协议 | [07 四入口](#07-cliproxyapi)与[17 切换行为](#17-ferro-labs-ai-gateway)分别比较 | 11 的渠道与 24 的流错误分类 | 不把 09 轮询当故障转移，不把 19 健康筛选当账号轮换。需确认同一候选能否同时满足协议、锁定和终态约束 | 大，推荐未批准 |
| E 内网管理 | [11 权限与审计](#11-new-api) | 17 范围密钥、12 受限管理与二次验证 | 排除公开原始网关高权管理面。需确认统计只读、管理写入、调用权限、敏感操作复核及撤销全部独立 | 大，推荐未批准 |
| F 触屏与网页 | [公共 SDK](../_sdk.md#屏幕尺寸与旋转)与既有设备认证要求 | 01、02、04 作为交互参考，uPlot 作趋势候选 | 排除仅桌面可操作或网页常开才能工作。尚无候选证明已携带 NanoKVM 触屏与网页改配冲突处理 | 中，界面示意已有，适配未批准 |
| G 存储、部署与运行 | [公共部署事务](../_shared.md#系统事务)、[容量与日志](../_shared.md#容量与脱敏日志) | 11 单机 SQLite、20 统计清理作对照 | 排除把数据库或补装代理放至其他主机。需核对应用登记、挂载、开关、原子写入、日志上限及保留重装 | 大，公共约束已定，集成未批准 |
| H 许可和来源 | [版本与校验复核](#版本维护与校验复核)中的固定制品及官方许可 | 09、17 的签名材料可继续审查 | 05、14 的本地散列不足以完成上游制品核验。11 须保留相应界面声明。16 必须区分标签与主线。不能核实来源或满足许可时停止分发 | 中至大，逐组件待确认 |

### 静态结论与验收缺口

| 状态 | 本次能判定的内容 | 下一项有效证据或处理 |
| --- | --- | --- |
| 静态已完成 | 31 项的对应版本和角色、14 项综合评分、17 项专项排序、六路线及八项决策。已对照 58 份原始样本记录与新增版本信息 | 变更版本、功能开关、目标架构、许可证或实际制品时，按变更项复核，不把历史数据改写成新版本结果 |
| 明确不满足 | 09 仅靠内置池不能完成自动故障转移。17 不提供原生 Gemini 入口。20 默认上游密钥保存方式不满足要求。外置常驻主机与产品目标冲突 | 保留失败条件，不改写需求。只有上游新增能力、实际配置可满足或另行批准解决缺口时再评 |
| 受授权限制 | Claude 个人订阅代转、Antigravity 权益代理路径排除。ChatGPT 与 Grok 的授权和可读字段各有不同前提 | 以官方允许的主体、授权范围、设备回调和实际可读字段为准。缺少依据的能力保持不可用 |
| 待来源或版本证据 | 05、14 上游摘要不足，13 制品和源码指向不同提交，16 存在版本许可差异。07 与 27 有新发版 | 需要可信发布记录、对应版本制品或明确许可材料。运行测试不能代替这些证据 |
| 仅实测可判定 | 已核一台设备的 ABI、组件和两款网关的隔离表现。待验普通版、正式安装增量、官方授权、流中断扣费及重装 | 复用[同负载测试矩阵](ai-dashboard.md#同负载测试矩阵)，分本机、模拟、Go 和 Go+ 报告。[本次运行](#实机验证)仅覆盖其中的设备子集 |
| 等待用户决策 | 网关及版本、要开放的厂商用途、允许的移植和自研边界、所需额外组件与实测范围 | 保留未批准状态。隔离验证不等于批准正式部署，不新增应用代码、系统包、持久配置或外部服务 |

### 如何比较候选

1. 保留相同的模型、身份授权、错误场景和输入负载，使用[交叉判断](#平台入口与机型的交叉判断)逐格登记。
   每格记录版本、权限、证据、可运行前提、样本数、失败与缺失原因。硬条件不满足时保留阻塞项。
2. 扩大验证范围时，按[同负载测试矩阵](ai-dashboard.md#同负载测试矩阵)比较正式发行包、
   可复现构建及完整宿主。每个新增组件分别列来源、校验、安装事务、卸载影响、替代及退回条件。
3. 记录 A 至 H 各自的选择、拒绝或继续保留缺口、授权范围和依据。
   如果现有组件无法满足需求，先明确受影响场景和替代代价。获准后才制定相应自研实现和测试。
   当前静态评估已完成，产品功能及发布验收仍处于规划阶段。
