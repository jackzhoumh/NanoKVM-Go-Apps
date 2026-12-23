# AI Dashboard 详细设计

本轮支持和实测机型仅为 NanoKVM Go+。普通 Go 历史样本、兼容代码和原有预算单列。见[本轮候选](#本轮-go-候选核验)。

在 NanoKVM Go+ 上查看 AI 账号还能用多少、何时重置、哪个上游正在服务，
并让自己的内网客户端通过设备调用模型。用户可以在触屏操作，也能在网页修改配置。
设备承担授权管理、用量监控、路由、转发、记录和管理。关闭网页后是否继续服务由设备的后台开关决定。

**版本与状态**

开发版本 1.0.0，工程名 `ai-dashboard`。技术路线已确认。已接入设备服务和双端操作。当前电脑会话版仍在开发。原连接池版已通过[两小时隔离验收](#连接池优化版完整验收与内测包)，其包和证据只适用于当时的清单。
[当前短时回归](#当前版本的短时验证)覆盖多账号多模型、单条与批量切换、整组核实、断连找回及合成订阅。原生协议样本按对应版本单列。
已接入电脑端 Codex 会话协议并完成合成回归。四家真实登录另验。BigQuery 仅以合成账单验证。
当前版本直接生成本地候选 ZIP。Go+ 按项验收，耐久测试连续 1 小时。[早期两轮](#第二轮停止与现场回收)及[第三轮](#两小时方案的中断和第三次正式实测)未进入长测。
已完成[历史单机隔离验证](#单机实测)与[原版网关开发机评估](gateway-evaluation.md)。
CLIProxyAPI 无插件版协议及隔离未达准入条件。[New API RelayKit](gateway-evaluation.md#new-api-relaykit-独立组件评估)
原库有客户端计量缺口。[自研宿主](../../ai-dashboard/native/relay.go)在隔离环境下通过两组反例。真实账号接入及启动性能仍需单独验收。

[本轮开发与验收记录](../release-readiness.md#ai-dashboard)按制品列出功能、实装和性能结果。下文保留历史版本证据。

**首次部署依赖**

| 环节或条件 | 依赖与首次操作 |
| --- | --- |
| 离线引导 | 公共 SDK、系统 Python 3、标准库与随包显示资源。先能查看缺项、重试和取消 |
| 系统集成 | 核验用户空间、systemd、持久根、权限、时钟及证书。部署与补装复用公共规则，已登记应用，历史 Go+ 临装分项通过 |
| 账号及用量 | 各厂商许可的设备授权与查询接口。持有人完成必要的官方确认。Gemini 独立查账可选，需要已有的 Cloud Billing 导出、对应的只读授权和查询费用限制 |
| 内网服务 | 设备托管认证网页和已授权的模型、管理入口。Tornado、cryptography、SQLite、原版库与自研 Go 宿主。默认 HTTPS 19373 |
| 开发验证 | SSH 采样工具、隔离合成上游、文档检查和浏览器只用于验证。产品运行不依赖开发机 |
| 原版网关专项 | 仅开发机使用 Go 工具链、QEMU 用户态模拟、Docker、Python 标准库、OpenSSL 与 strace。详见[复现步骤](gateway-evaluation.md#复现与复算) |

**目录速查**

| 用途 | 位置与归属 |
| --- | --- |
| 评审资料 | [第三方库评估](ai-dashboard-library-evaluation.md)、[专属规范](AGENTS.md)、[触屏操作](../screenshots/touchscreen-menus.html#ai) |
| 应用安装根 | 规划 `/kvmcomm/apps/ai-dashboard/`，交由原厂安装器管理 |
| 持久根 | 规划 `/home/ai-dashboard/`，配置与身份、统计产物分开 |
| 外置维护与运行状态 | 规划 `/etc/ai-dashboard/`、`/run/ai-dashboard/`，实际目录及单元所需变更见第 07、08 章 |

**功能导航**

[平台授权](#多平台账号与授权) · [额度口径](#用量额度与历史) · [模型协议](#统一模型调用与协议兼容) ·
[切换](#手动选择与自动切换) · [内网管理](#内网管理与审计) · [配置协同](#触屏与网页配置协同) ·
[触屏](#触屏菜单树) · [网页](#网页界面与菜单) · [候选排名](ai-dashboard-library-evaluation.md#网关综合排名) ·
[组合比较](ai-dashboard-library-evaluation.md#六条候选路线) · [评审清单](ai-dashboard-library-evaluation.md#逐项评审清单) ·
[本机验收矩阵](#本机实现与验收对照) · [设备实测](#单机实测) · [脱敏样本](performance-device.json) · [复测步骤](#复现与验收)

**进度矩阵**

| 章节 | 当前范围 | 状态 |
| --- | --- | --- |
| [01 应用定位与总体架构](#01-应用定位与总体架构) | 设备独立与使用者边界 | 开发中 |
| [02 服务生命周期与状态管理](#02-服务生命周期与状态管理) | 启动、后台、关闭与恢复 | 开发中 |
| [03 核心功能与算法设计](#03-核心功能与算法设计) | 已实现多账号多模型、整批切换及六项业务通用流程，订阅验证限合成数据 | 开发中 |
| [04 设备端界面与菜单](#04-设备端界面与菜单) | 触屏路径、命中及操作反馈 | 开发中 |
| [05 网页端界面与双端交互](#05-网页端界面与双端交互) | 桌面及窄屏、改配冲突 | 开发中 |
| [06 接口、通信与权限控制](#06-接口通信与权限控制) | 四种请求格式、三类内网授权及设备端复核 | 开发中 |
| [07 配置、数据与文件系统](#07-配置数据与文件系统) | 数据归属、容量与留存 | 开发中 |
| [08 系统变更、诊断与异常恢复](#08-系统变更诊断与异常恢复) | 预计影响与故障验收 | 开发中 |
| [09 第三方依赖与技术选型](#09-第三方依赖与技术选型) | 原版模块与宿主、估价、价格更新 | 开发中 |
| [10 安装、升级与卸载](#10-安装升级与卸载) | 部署及撤销边界 | 开发中 |
| [11 资源预算与性能实测](#11-资源预算与性能实测) | 开发机、模拟及 Go+ 两小时隔离验证通过，启动时限未达标 | 开发中 |
| [12 隐私、测试与发布验收](#12-隐私测试与发布验收) | 原内测包单独留档，当前版本待准入 | 开发中 |

**使用限制**

- 开发者功能不依赖电脑。只有个人订阅会话需要配对电脑在线，禁用日志导入、外部网关及凭据搬运。
- 模型推理由用户明确授权的服务商执行。设备只联系相应的授权、用量和模型服务及固定的官方价格数据源。
  本稿不要求在设备上运行大模型权重。断网时无法获得新读数或云端推理结果。
- 个人订阅与开发者接口有不同的授权、额度和计费方式。部分账号只能提供官方入口。
  能否接入取决于[各平台的公开条件](ai-dashboard-library-evaluation.md#四平台授权与计量证据)。
- 图中数值为合成样例。保留静态评审页面，公共图库另存实际 SDK 模拟与 Chromium 离线截图。
  新增或替换组件须先比较自研和原版库，用户确认后才调整路线。

[触屏图库](../screenshots/touchscreen-menus.html#ai) · [网页图库](../screenshots/web-menus.html#ai)

## 01 应用定位与总体架构

**开发中**　设备独立管理开发者项目。个人会话由配对电脑上的原版客户端持有。
关闭电脑后，已开启后台的开发者项目仍须独立完成刷新和调用。生产服务只加载随包代码，测试用的合成适配器只存在于测试进程。

### 模块职责与信任边界

[SDK 入口](../../ai-dashboard/main.py)只驱动触屏，面板与动态用户服务通过私有套接字通信。
[服务](../../ai-dashboard/dashboard/server.py)串行处理配置、授权、选路和本机账本，最多三个独立查账任务并行。
[网关](../../ai-dashboard/native/main.go)常驻本机，只接受私有 Unix 套接字上的单目标任务。
只允许随包宿主读取经校验的价格数据。受信辅助进程只读原厂证书、管理端口和容量，不能发起推理。
触屏和网页可管理，内网程序按授权访问，厂商只接收执行获准操作所必需的数据。

```mermaid
flowchart LR
    accTitle: 仪表盘的设备边界
    accDescr: 触屏、网页和内网客户端均连接同一台设备。设备直接访问获准的厂商服务。
    panel[设备触屏] --> device[AI Dashboard 设备]
    web[认证网页] -->|查状态及改配置| device
    client[内网客户端] -->|调用或管理| device
    device -->|官方授权| identity[账号服务]
    device -->|查询| usage[用量或账单]
    device -->|选定的模型请求| model[模型服务]
    device --> records[本机配置和脱敏历史]
```

| 使用者或对象 | 关心的结果 | 边界与验收 |
| --- | --- | --- |
| 持有人 | 哪个账号可用、剩余多少、何时重置、如何撤销 | 使用官方交互页确认，不要求提供厂商网页密码、个人 Cookie 或其他机器上的令牌 |
| 触屏及网页管理员 | 哪些改动已生效，下一次请求使用什么 | 同一份设置与授权。端侧可完成配置与维护，网页不承担定时运行 |
| 内网调用程序 | 可访问的模型、请求结果及用量 | 仅看到授权范围。不能指定未登记的上游地址、查其他人的明细或管理账号 |
| 内网管理程序 | 完整维护账号、密钥、路由、运行和审计 | 专门的管理员授权，敏感操作二次验证。不得绕过厂商要求的本人登录或触屏补装授权 |
| 设备 | 区分请求、上游尝试、授权及读数 | 不依赖外部常驻进程。设备之外不保存业务所必需的唯一副本 |
| 服务商 | 执行目标账号获准的操作 | 只向已批准的目标发送请求。跨供应商授权须涵盖数据去向、模型和费用 |

### 应当能回答的问题

当页面同时显示“已用 84%”“订阅未取得”“乙正在使用”时，用户应能逐项查看它们的依据。
示例中 84% 来自本机预算，订阅读数缺少获准来源，乙因首选项目甲被限流而接收新请求。
三者相互独立。任何一项缺失都不能推导其他两项。

## 02 服务生命周期与状态管理

**开发中**　遵循[公共运行开关](../_shared.md#运行开关与退出)。
评审默认值为开机自启关、后台运行开，模型调用与外部管理均未授权。
开机自启只决定下次开机是否请求启动，后台运行只决定没有界面时是否继续运行。

[面板](../../ai-dashboard/dashboard/screen.py)固定安装目录、入口和清单的对象身份。旧安装消失或换包时自行退出。
关闭前台后按后台设置管理中继服务，停服与解除上游授权分别处理。

重装保留的账号需要重新建立绑定记录。主服务与容量助手启动有先后差异，
旧版可能在首次写入时尚无容量读数，导致恢复失败。已在本机模拟助手缺席复现，
现场可见服务反复退出，未直接捕获现场异常栈。修复后仅在启动恢复确实要写入时等待首次可用连接，
上限沿用助手 45 秒启动保护。拒绝连接或套接字尚未建立可短暂等待，不放宽来源、归属和空间验证。
新装无需恢复写入即可进入本地核心，未知容量不能授权写入。[启动回归](../../ai-dashboard/tests/test_service.py)
分别验证助手迟到、缺席和保留配置恢复。

### 状态转换与退出语义

**完全退出后重开**（已实现，实机待验）。按[公共重开流程](../_shared.md#完全退出后重新打开)等旧实例收尾，
由新面板重连或启动，保留原自启和后台开关。按仍有效的授权恢复监控和模型网关。保留上次调用结果，不重发未完成请求。
验收时分别从触屏、网页退出后立即打开，核实实例更换、网页重新认证、业务回读及旧客户端停止重连。

```mermaid
flowchart TD
    accTitle: 使用界面与后台服务
    accDescr: 明确开机自启和手动启动的差异，最后一个可见界面退出后按后台偏好处理。
    boot[开机且自启获准] --> waiting[等待首次使用]
    waiting -->|打开触屏或可见认证页| active[服务可用]
    start[手动打开] --> active
    active -->|最后界面离开| pref{允许后台运行}
    pref -->|是| live[继续已启用的业务]
    pref -->|否| close[按界面类型收尾]
    close -->|网页宽限内重连| active
    close -->|无人且宽限结束| stop[停止服务]
    live -->|界面再次打开| active
    live -->|明确停服| stop
```

| 场景 | 用户能观察到的行为 |
| --- | --- |
| 首次安装 | 只提供离线引导和检查。没有账号时不探测付费接口、不自动开通外部访问 |
| 开机等待 | 等待公共首次使用条件。外部普通调用不冒充在场界面，不擅自解除等待。区分待使用与已开始业务 |
| 运行且后台开 | 即使没有界面，仍按已启用策略刷新、转发和记录。无使用者时停止容量巡检，保留写前检查 |
| 后台关且最后触屏退出 | 无可见管理页时立即开始收尾。普通模型流不能无限拖住服务 |
| 后台关且最后网页隐藏或断开 | 保留 30 秒重连期。期间恢复可见认证会话则取消收尾，未认证刷新和外部查询不延长宽限 |
| 明确停服、卸载或设备关机 | 停止接受新请求，已输出的流不续发。能确认完成的按终态记录，其他标中断或结果未知 |
| 异常重启 | 核验身份、配置、授权、历史和挂载。不得重发先前的推理、工具请求或失效的管理确认 |

运行、认证、监控和路由状态分别展示。账号刷新失败不停止其他订阅的刷新。
服务运行中仍可能没有任何可用模型。关闭监控不撤销账号，也不表示额度无限。
正在修改的草稿不影响已生效的策略。

### 分阶段启动与复检

**已实现，性能单列验收。** 保留账号、计量与未决请求核验。网关启动复用私有就绪应答，手动全检才额外调用原生检查。
常规启动先核对实际解释器和依赖来源，复用生产网页导入及 TLS 绑定。
网关在来源核验通过后启动，自定义价目由 Python 解析和实际 Go 进程再次解析，切换前复验文件摘要。
系统能力、加密与动态码自检按指纹复用。手动全检仍在独立进程生成临时证书并验证宿主。
服务本地记录导入、挂载、配置、恢复、依赖、网页模块、网关、TLS、端口和检查累计时间，
认证响应、触控及业务就绪由外部测量。面板使用整块字形解码，按需加载部署检查。
同一统计视图统一使用一个时间点判断过期。没有读数权限的请求跳过读数复制和过期计算。网页合并在途刷新，保留待处理的最后一次通知。
核对本机账号状态、价目与网关私有就绪应答。隔离启动和合成负载均不替代正式网关验收。

[触屏入口](../screenshots/touchscreen-menus.html#shot-ai-setup)位于 **设置 → 启动检查**。
管理员可在 **设置 → 启动检查** 查看[桌面](../screenshots/web-menus.html#shot-ai-startup)和
[窄屏](../screenshots/web-menus.html#shot-ai-startup-mobile)状态。
强制复检绕过静态缓存，补装仍需独立审批。启动较慢时继续检查，只有实际故障才提示异常。
`data/startup-checks.json` 为 0600 私有缓存，最多 64 KiB，计入程序额度，卸载清除。
[公共时限和资源保护](../_shared.md#分阶段冷启动)适用于首装、升级、再次冷开和自启。

## 03 核心功能与算法设计

**开发中**　定义用户需要的结果、计量口径与候选必须证明的行为。
运行接口见第 06 章。选路发生在请求开始前，宿主每次只取得一个上游凭据。

### 业务处理与校验

以下为逐账号的能力核对流程。一个账号可以只满足其中一部分。
管理员在授权前能看到用途、可能的费用和数据范围。

```mermaid
flowchart TD
    accTitle: 单项能力的授权判断
    accDescr: 将账号登录、查询用量和执行推理分开核实。缺少许可时保留未支持原因。
    item[选择平台与账号类型] --> grant{官方允许目标用途}
    grant -->|否或未确认| reason[标明原因及官方入口]
    grant -->|是| ready{仅设备可完成授权}
    ready -->|否| reason
    ready -->|是| scope[核实获准范围]
    scope --> login[登录或项目状态]
    scope --> reading[可读额度与账单]
    scope --> inference[可用模型和协议]
    inference --> route[另行核对组内切换资格]
```

### 多平台账号与授权

| 设计项 | 本功能约束 |
| --- | --- |
| 目标与状态 | 开发中。一个平台可登记多个身份和项目，逐项显示可用能力 |
| 输入、默认值与输出 | 输入平台、授权类型、别名、分组和本人授权。默认不进入自动队列，输出身份范围与授权状态 |
| 实现入口 | [授权证据表](ai-dashboard-library-evaluation.md#四平台授权与计量证据)及各厂商官方入口。[账号与授权](../../ai-dashboard/dashboard/store.py) |
| 处理顺序 | 先说明用途与费用，再确认授权，核实范围后分别报告登录、查询、调用和切换资格 |
| 状态与并发 | 同名账号、同账号多工作区和共享项目分别显示，重新授权期间不得错绑其他身份 |
| 异常与降级 | 拒绝、取消、授权过期、无权限、环境不支持和网络失败分别提示。官方链接不算已登录 |
| 取舍与验收 | 不导入客户端凭据。验收换号、轮换、撤销、删除和撤销结果未知，确保旧授权不可继续调用 |

#### 多账号与模型绑定

**已实现，本机合成验证。** [账号服务](../../ai-dashboard/dashboard/accounts.py)把 OpenAI Chat 和 Responses 归为同一供应商，其他接口按 Anthropic、Google、xAI 分列。
账号在供应商内使用唯一别名，跨供应商重名时另分配唯一的内部名称。配置按内部名称查找，业务归属按账号引用核对。
同一账号共享加密调用凭据、独立查账材料和监控设置，每个模型绑定保存稳定引用、接口、上游名称及启用状态。
每个路由可为每个成员指定一个绑定。同一账号可通过不同路由使用多个模型。
改默认模型仅影响新选择。轮换凭据覆盖所有绑定，已关联模型须先解除路由引用才能移除。
仅查账账号允许模型列表为空。新增登记不授予网关调用权。

触屏可从[供应商列表](../screenshots/touchscreen-menus.html#shot-ai-providers)进入[账号分组](../screenshots/touchscreen-menus.html#shot-ai-supplier)，
在[模型管理](../screenshots/touchscreen-menus.html#shot-ai-modelList)添加、启停、设默认或移除。
网页在[桌面](../screenshots/web-menus.html#shot-ai-model-list)和[窄屏](../screenshots/web-menus.html#shot-ai-model-list-narrow)显示模型和关联路由。

#### 账号卡片与操作

首版正式交付要求四家分别完成开发者调用、独立查账和个人订阅验证。
每家个人订阅均须在配对电脑完成官方登录和续期，读取真实窗口、经网页直接对话，
验证两个独立获准账号之间的后续会话切换及上游撤销。只有官方链接不能通过。
内网模型 API 禁用个人订阅。本轮只验合成业务及官方公开价目，真实账户另约，任何新增费用须逐家确认。受限期间两端展示原因，允许开发者功能继续内部验收。

账号卡片展示本地别名、平台、订阅或项目类型、授权范围、最近确认状态、受影响组和可执行操作。
登录成功不代表具备全部权限。仅验证过调用密钥的项目显示“项目凭据已验证”，不能冒充个人订阅登录。
同一个项目拥有两把密钥时可以分别停用，但显示同一个共享计费范围。

| 平台 | 订阅侧预期与限制 | 开发者侧可评估路径 |
| --- | --- | --- |
| ChatGPT / Codex | 官方计划授权适用时独立登记。回环回调、设备登录及可读取的额度窗口分别待验 | OpenAI 项目调用和组织查询分开授权 |
| Anthropic | Claude 官方登录由厂商控制。个人套餐代转不开放，缺少可用的设备读数时保留说明 | Claude Messages、符合条件的 Console 组织用量和费用 |
| Google | Antigravity 仅评估获准的官方运行环境。Gemini 登录不能替代其订阅授权 | Gemini 项目调用、请求用量、项目限流和可选 Cloud Billing 导出查账 |
| xAI | Grok 与 Grok Build 订阅显示可用的官方入口。全量订阅读数未确认 | Grok API 及团队管理报告独立授权 |

[设备授权任务](../../ai-dashboard/dashboard/identity.py)由服务托管。管理命令
`linkStart`、`linkCancel`、`linkRenew`、`linkRevoke` 走配置修订及二次确认。
适配器仅由经过评审的代码注册，禁止传入目标地址和授权文件。官方交互链接仅随当次请求返回，
设备接收经适配器验证的结果。按授权别名互斥，同一主体及工作区校验后加密替换凭据。
到期前 300 秒检查续期，失败退避并保留状态。上游撤销前持久标记为未知，只有收到确认才清除本机令牌对。
API Key 使用人工轮换。模型目录可见不代表已验证推理权限。

**已实现，四家合成适配器已验证。** 管理命令 `account` 用 `ref` 指定既有账号，`newName` 只改变别名，
同步更新组成员和锁定项。不同授权主体与工作区使用独立引用和本地别名，不用显示名合并身份。
更换供应商、模型、额度范围或订阅引用前须先移出路由组，新登记不继承旧统计范围。
`identityRef` 只可关联同一平台授权范围内的模型。订阅登记与开发者凭据互斥，禁止混组。
`linkForget` 仅删除已解除关联的本机登记，不能据此宣称上游授权已撤销。

[设备适配器](../../ai-dashboard/dashboard/identity.py)在接收及续期时核对主体和工作区，
用设备密钥生成不可逆引用。授权范围单列 `usage`、`invoke`、`switch` 和模型清单，续期不得增加权限。
请求由对应适配器处理，订阅材料不会送至开发者接口。普通响应只接收一个完整结果，流式终态暂缓发送，
逐格式检查结束信号、上下文和计量一致性。空成功、重复终态、中断和计量冲突均按未完成处理。
[回环用例](../../ai-dashboard/tests/test_subscription_flow.py)在临时服务上为每家注入两个独立合成授权。
测试注册随进程退出消失，生产注册表仍为空。真实厂商接入需提供适用的批准范围、回调方式、查询口径、
模型权限及撤销契约，另验设备独立运行。

[OpenAI 自托管授权](https://developers.openai.com/siwc/token-sharing-open-source/self-hosted-vms)
的[回环地址](https://developers.openai.com/siwc/token-sharing-open-source/sign-in)属于浏览器所在终端，
设备回调仍待解决。[Claude 身份登录](https://platform.claude.com/docs/en/manage-claude/oauth-apps/sign-in-with-claude)
仅验证用户身份，未授予代为推理或计费权限。
[Claude Code 授权条件](https://code.claude.com/docs/en/legal-and-compliance)
和 [Antigravity 运行条件](https://antigravity.google/docs/faq/)限制将个人权益交给第三方通用代理。
[Grok Build 应用授权](https://docs.grok.com/build/agents-window/security/oauth-applications)
面向获准伙伴，仍需核实查额和推理的适用权限。没有适用的厂商依据和当前机型验证时维持阻塞。

停用只影响本机后续选择。解绑需列出受影响的组、未完成请求和保留的统计。
本地删除与服务商撤销分开反馈。验证失败时不得把旧授权关联到新身份。
电脑端仅允许官方客户端及 Orca 原有接口。禁止新增自研监听器或读取厂商会话材料。

#### 电脑端个人会话

[配对电脑桌面布局](../screenshots/web-menus.html#shot-ai-desktop-session) ·
[窄屏布局](../screenshots/web-menus.html#shot-ai-desktop-session-mobile)

当前[电脑会话版运行清单](runtime-v9.json)共 74 项。对应[协议回归](protocol-v9.json)
分别覆盖开发机和 ARMv7 模拟。每种架构 4,290 个模块级样本、3,180 个完整 HTTP 样本和 116 组短检。
在已安装的原版 CLI 和隔离取得的原版程序中检查无账号行为。未做个人真实登录或付费调用。

旧版[运行清单](runtime-desktop.json)和[协议记录](protocol-v8.json)另存。本轮账号页面按 `desktopClients` 显示客户端的可配对状态、验证范围和受限原因。
配对时 `client` 缺省兼容 Codex，未知或未获准的客户端在动态码校验和联网前拒绝。
查额前后各复核一次登录身份，期间换号即关闭连接，禁止把读数记到旧账号。

开发者 API、费用统计和路由继续在设备独立运行。个人订阅限本人使用的原版官方客户端和 Orca，
不新增电脑端自研服务。电脑上选择目录、登录并处理操作权限。设备不读取电脑登录文件、不保存对话正文，
不将个人订阅加入内网模型列表。推理写入队列再次拒绝含订阅身份的组，包括旧授权和并发修改。

[连接管理](../../ai-dashboard/dashboard/desktop.py)与[原厂认证网页](../../ai-dashboard/dashboard/web.py)
通过 `POST /api/v1/desktop` 提供配对、查询、选择、发送和断开。只有同源、可见、原厂已登录的管理网页
可使用自己的连接。配对另验动态码，地址固定为浏览器所在局域网电脑，要求受信任证书、专用连接凭据和 WSS。
每台设备同时最多四个临时连接，每连接至多一个在途操作。关闭最后一页、完全退出或闲置 15 分钟收回连接。
触屏只显示别名、会话状态、额度及选择操作。切换不会重新派发已受理消息。

当前实现 [Codex App Server](https://learn.chatgpt.com/docs/app-server) 适配，
要求已有启用鉴权与 TLS 的兼容入口。官方 WebSocket 传输仍属实验功能。
当前隔离验证的原版 Codex 监听帮助仅列出标准输入输出、Unix 套接字、WS 和关闭监听。
未发现可直接启用的受信 WSS 入口，保留合成测试结论。禁止以明文远端连接、自研桥接或代理替代。
本机 Orca 1.4.322 的 `account list --help` 明确拒绝远端环境和配对码，未读取任何真实账号。
[原版客户端与适配边界](../release-readiness.md#验证方法)按本轮版本记录。
登录必须由原版客户端完成。用 `account/read` 区分个人计划与 API Key，读取可用的额度窗口，
按线程与回合匹配完成事件。中断或收到需要电脑处理的请求时不自动授权、不重放。
[合成测试](../../ai-dashboard/tests/test_desktop.py)覆盖过期、换号、不可用、额度、切换、失败和断连。
原版无账号路径与真实账号验证分开记录。

[Orca 账号管理](https://orca.dev/docs/cli/reference)中的部分操作限定宿主。
[Antigravity 的活动登录](https://orca.dev/docs/agents/antigravity-accounts)按电脑共享。
尚未验证 Orca、Claude Code、Antigravity、Grok 的兼容远端会话及逐账号查额。
这些入口显示具体限制。旧订阅模拟仅用于审计计量、续期和撤权，不开放转发。

### 用量、额度与历史

| 设计项 | 本功能约束 |
| --- | --- |
| 目标与状态 | 开发中。解释剩余量、重置时间、使用趋势及具体数据来源 |
| 输入、默认值与输出 | 账号可独立开启监控和选择周期。首次未授权不轮询，输出窗口、余额、请求统计和新鲜度 |
| 实现入口 | [Orca 额度参考](https://orca.dev/docs/agents/usage-tracking)、[官方用量证据](ai-dashboard-library-evaluation.md#四平台授权与计量证据)与[采集器](../../ai-dashboard/dashboard/relay.py)、[本机账本](../../ai-dashboard/dashboard/history.py) |
| 处理顺序 | 明确范围和单位，读取可用来源，核对时间窗和覆盖面，分列展示当前读数、历史与提醒 |
| 状态与并发 | 手动单项、全部刷新与独立周期并存。迟到结果不得覆盖更晚的有效读数，慢账号不阻塞其他账号 |
| 异常与降级 | 区分从未取得、过期、接口缺失、限流、未授权与真实耗尽。失败保留最近完整读数和失败原因 |
| 取舍与验收 | 不追加猜测值或跨缺口连线。按共享范围、不同窗口、重复刷新、缺价、时钟异常和重置边界回归 |

#### 读数范围与统计定义

| 来源 | 可展示内容 | 不能推导 |
| --- | --- | --- |
| 官方订阅 | 套餐、模型或额度桶、给定窗口、已用或剩余比例、重置点、独立余额 | 项目账单、其他账号余量、未披露的 Token 总量 |
| 官方开发者报告 | 组织、项目或团队在报告周期的调用和实际费用，注明延迟及币种 | 消费端套餐余量或本机独占消费 |
| 本机转发记录 | 逻辑请求数、上游尝试、实际目标、终态、耗时、可见 Token | 未经过设备的调用或完整账单 |
| 估算与预算 | 按可用用量和适用价目表估算的金额、本机预算进度及预警 | 厂商实时余额或实际扣款 |

- **额度。** 五小时、日、周、月和模型专属窗口按原始范围并列。仅当同一窗口、单位和范围一致且总量为正时，
  才可由总量与已用量得剩余量。仅返回比例时不反推绝对数。显示最紧张的有效窗口及最近重置，
  两者可属于不同窗口。重置时间到达但仍未拿到新读数时显示“等待刷新”。
- **刷新。** 每个来源显示最后成功、最后尝试、下一次允许刷新和错误类别。
  关闭自动刷新仍可明确手查。只要上游仍在限流，手查也要显示等待原因。
  全部刷新逐项呈现成功、失败、跳过和未完成数。过期状态不能作为已恢复的依据。
- **提醒。** 支持按账号和窗口查看临界及耗尽状态。示例采用 80% 已用提醒线，
  仅为评审样例。提醒不改变路由，不花费重置权益。金额和百分比不直接排序。
- **请求。** 设备受理一次形成一个逻辑请求，多次上游尝试另列。按受理时间筛选时，
  成功率为已确认成功数除以已结束的逻辑请求数，分母包含失败、中断、取消及结果未知，
  处理中单列，分母为零显示无样本。认证被拒和健康检查另计。首字延迟从受理到首个有效内容，
  总耗时到终态，输出速度仅在输出量和生成时间可核实时显示，并注明窗口。
- **计费。** 输入、输出、缓存读写和推理 Token 分列，子项已包含在总项时不得再次计入。
  估价注明模型、价格来源、版本、单位、币种和覆盖率。费用归属看实际尝试，不能因客户端只收到一次回复就抹掉其他已计费尝试。
  缺价或缺终态保留未知部分，不用零填补。不同币种及官方账单与估价不相加。
- **历史。** 按供应商、账号、项目、模型及时间范围筛选，注明时区和区间边界。
  同一报表由多把密钥可见时只计一次。日、周、月汇总提供缺样数、来源和最后更新。
  图上缺口保留断点。关闭留存后旧记录不自动删除，也不补写停用期数据。

#### 批次与来源回读

单次最多 64 个账号。管理端 `refresh` 可选择单一 `name`、一组 `names` 或全部。
返回 `batchId` 和本次新增任务数 `started`，重复请求复用当前代次的任务。
管理端 `refreshStatus` 按批次返回逐项结果，`state.refreshBatch` 展示最近批次。
并行上限三路覆盖读配置、解密、查询和保存。已受理的任务等待写队列容量，
不因队列暂满丢弃。保留最近 16 批，停服标记中断，失去终态的审计在重启后标记未知。

`multiPeriod` 默认关。开启时额外取 UTC 本周（周一起）及本月截至查询时的开发者报告。
各窗口分别保留上次成功、尝试、过期与错误。跨窗口和同一共享范围均不累加。
个人五小时、周等额度只接受已授权订阅来源，禁止从这些开发者报表折算。
[触屏进度](../screenshots/touchscreen-menus.html#shot-ai-batch)与[网页账号](../screenshots/web-menus.html#shot-ai-accounts)使用同一批次。

**按来源回读。** 发起方保留自己的 `batchId`，重复操作共享同代任务，查询 `refreshStatus.details` 取得下一可查时间和原因。
429 退避期间不再访问该账号。未发出的子查询显示跳过，保留上次真实尝试时间。UTC 跨日、周一和月初分别使过期报告失效。
[窗口合并](../../ai-dashboard/dashboard/monitoring.py)以来源、模型、单位、周期和额度桶为键，
按上游观测时间和请求受理序号保留最新一条。每账号最多保留 32 个窗口。
同一订阅、同一模型的多个别名共享额度依据，确认耗尽后要读到新值才可恢复。临界提示沿用账号设置的提醒比例，
仅有比例时不换算绝对值。时钟异常时不显示剩余秒数。

#### 供应商汇总与读数有效性

[汇总](../../ai-dashboard/dashboard/monitoring.py)按账号合计设备请求、成功、Token 和已计价金额，按模型名称去重，分列可用、停用、冷却与异常。
可用表示当前配置和本地状态允许候选，具体协议、权限、费用仍按请求核验。
手动切换数取保留的配置审计，自动选择及首选恢复取最近 30 条实际选路记录。官方报告按供应商、项目或查账来源、窗口、起点、币种保留最近读数。
导出按项目、服务和表区分。覆盖范围不明时分别显示，不计算跨来源总金额。多个模型共用一轮独立查账，模型目录和订阅窗口按启用的绑定检查。

订阅查询失败将该主体、该工作区和模型的旧窗口一并标旧。过期值退出临界提醒、最紧张窗口和最近重置计算。
从未取得或失效的读数不改变原选路。已确认耗尽按主体、模型和额度桶独立记账，断电、续期、重置点到达、32 窗口裁剪均不能解除。
只有更新的有效恢复证据可解除对应限制。查账失败不影响独立模型调用的限流读数。
[预算提醒](../screenshots/touchscreen-menus.html#shot-ai-budgetAlerts)使用已确认本机估价除以累计预算，零预算关闭，默认提醒线 80%。
未知金额单列，部分计价显示覆盖率。达到提醒线不切换路由。

#### 分批查询及 CSV 导出

[触屏历史](../screenshots/touchscreen-menus.html#shot-ai-historyResult)每批 12 个桶，批内上下页循环。
网页[桌面](../screenshots/web-menus.html#shot-ai-usage)与[窄屏](../screenshots/web-menus.html#shot-ai-usage-narrow)
由查询条件决定下载范围。新查询冻结 SQLite 行号上界。游标使用现有设备密钥加密认证，
绑定筛选、可见范围、页长、修订及留存代次。后续写入不会挤掉前一批的边界记录。
每页重验查询授权。清除历史或改配使原游标失效，旧调用方仍可直接取第一页。

[CSV 实现](../../ai-dashboard/dashboard/history_export.py)按全范围输出汇总、缺口、时间桶和可选展开项。
逐次文件按行号递增，仅含时间、匿名关联、模型、结果、延迟、Token 和计价字段。
同一文件内的引用可关联，不同下载独立生成映射。保留缺失值，文本防公式执行。
每批最多 512 个桶或请求，不跨网络发送持有数据库游标。单实例一次一个导出，
每批写出前复核原厂会话、修订及代次。断流记中断，重试需重新发起。
设备不保存 CSV。文件由浏览器接收，下载到终端后由本人妥善保管。

#### Gemini 开发者项目独立查账

**已实现，合成验证。** 选用 [Google Cloud Billing 已有的标准或明细导出](https://docs.cloud.google.com/billing/docs/how-to/export-data-bigquery-tables/standard-usage)。
设备不创建导出表，不改云端权限。账号的 `billing` 使用独立短时访问令牌，禁止复用模型凭据。
`exportBilling` 提交用量项目 `project`、执行项目 `queryProject`、完整表名 `table`、地区 `location`、
服务标识 `serviceId` 和每次扫描上限 `maxBytes`。账号材料按字段用途加密，管理查询只回显配置状态和上限。

[Go 查询器](../../ai-dashboard/native/export.go)仅接受受限导出表名和固定 HTTPS 目的地。
调用 [BigQuery jobs.query](https://docs.cloud.google.com/bigquery/docs/reference/rest/v2/jobs/query)，先以 `dryRun` 预估，
再对相同的只读模板强制 `maximumBytesBilled`，上限为 1 B 至 1 TiB。项目、服务与 UTC 时间边界使用参数，
禁止客户端指定 SQL、网址、代理或文件。实际查询可能计费，开启周月报告会分别发起日、周、月查询。
这些费用不占模型组的月预算。预估失败或超限不执行，作业未完成不重发。

按用量发生时间筛选常规费用，逐行归集抵扣后再汇总。回读常规费用、抵扣、币种、导出时间、时间窗与计费字节。
混合币种、分页未完或字段异常时失败，无行时保留未知。旧读数保留并标过期，不能据此推算个人订阅余额。
[合成传输测试](../../ai-dashboard/native/reports_test.go)核对主机、授权头、执行次数、过滤条件及拒绝路径，
未访问真实数据集，未核实实际计费和导出延迟。

#### 合成验收样例

项目甲、乙合计 68 次，项目丙 22 次，项目丁 10 次，合计 100 次已结束请求。
其中 96 次成功、4 次失败，成功率 96%。若 1 次调用尝试过两个目标，其余只尝试一次，
上游尝试为 101 次。月预算 10.00 USD，已知估价 8.40 USD，进度 84%。
上述数据均不能计算出 ChatGPT 或 Claude 的订阅余额。

### 统一模型调用与协议兼容

| 设计项 | 本功能约束 |
| --- | --- |
| 目标与状态 | 开发中。经同一设备访问公开支持的模型和四种请求格式 |
| 输入、默认值与输出 | 调用授权、目标模型、请求格式与所需能力。默认只显示明确可用的组合，返回对应格式的结果和终态 |
| 实现入口 | [网关能力与限制](ai-dashboard-library-evaluation.md#网关能力与限制)及[请求转换](../../ai-dashboard/native/convert.go)、[独立计量](../../ai-dashboard/native/meter.go) |
| 处理顺序 | 确认客户端权限、请求能力、费用与目标范围，发起被允许的请求，核实终态并记录可见用量 |
| 状态与并发 | 每个流与其实际目标、账号和模型保持一致。手动修改只影响符合条件的新请求 |
| 异常与降级 | 不能保留工具语义、附件或上下文时拒绝该组合，返回可识别的限制。禁止无提示截断或改成普通文本 |
| 取舍与验收 | 对每一入口和每一上游分别验收原生透传、格式转换和不支持的组合，不能凭统一模型列表推定兼容 |

#### 兼容性需要证明的内容

| 能力 | 成功要求 | 失败时可观察的结果 |
| --- | --- | --- |
| 模型发现 | 同时展示可用模型、适用协议及已授权范围。管理员能区分请求名、映射目标与实际返回名 | 上游目录失效时提示陈旧，不能扩大原有权限 |
| 普通与流式文本 | 内容顺序、结束原因、取消和用量保持原语义 | 连接建立或收到首段后仍可能失败，不提前报成功 |
| 工具 | 保留调用标识、完整参数、并行关系及工具结果的对应关系 | 不能确认工具是否执行时禁止重放。设备不替客户端运行任意工具 |
| 多模态 | 核对类型、大小及厂商接受方式。额外的数据去向须在授权范围内 | 不静默丢图或音频，不让任意外部地址借设备访问内网 |
| 多轮上下文 | 分清客户端携带的历史与特定账号下的服务端会话引用 | 不把某一上游专属标识带到另一上游。不允许越权重建历史 |
| 用量 | 区分增量与累计、正常结束及终态缺失 | 只汇总已证实的数据，缺失单独统计 |

### 手动选择与自动切换

| 设计项 | 本功能约束 |
| --- | --- |
| 目标与状态 | 开发中。用户能预见新请求将由谁处理，并追查切换原因 |
| 输入、默认值与输出 | 选择供应商、账号、模型、优先组和费用范围。默认手动，自动须明确开启。显示首选、实际目标与可用备用项 |
| 实现入口 | [CC Switch 故障转移](https://github.com/farion1231/cc-switch/blob/main/docs/user-manual/zh/4-proxy/4.3-failover.md)与 [Orca 切换语义](https://orca.dev/docs/agents/codex-hot-swap)供对照。[控制服务](../../ai-dashboard/dashboard/store.py)固定目标 |
| 处理顺序 | 用户审阅组内授权和优先级后启用。目标变更须说明影响范围，回读生效结果并留下脱敏记录 |
| 状态与并发 | 在途请求保留原归属。组变更不覆盖正在进行的切换结果，带私有上下文的会话不可静默跨账号 |
| 异常与降级 | 超限、鉴权失败、请求无效、上游故障、已生成部分内容分别显示。无授权备用时明确失败 |
| 取舍与验收 | 优先保持权限、数据去向和扣费边界。验证手动锁定、优先恢复、禁跨组、禁重放和无可用目标 |

#### 用户可见的切换规则

手动模式只允许用户当前选定的目标。自动模式根据明确授权的组和优先顺序工作，默认同模型。
跨供应商或换模型前需显示目标、能力差异、数据去向和费用，并取得对应授权。
订阅耗尽不自动转付费。不得绕过服务商限制，也不得以未获取的额度推定候选仍有余额。

| 观测事件 | 对正在处理的请求 | 对后续请求与提示 |
| --- | --- | --- |
| 浏览备用项或修改草稿 | 保持原目标 | 未提交前无影响 |
| 明确手动锁定乙 | 当前流仍归甲 | 新请求走乙。乙不可用时显示原因，不回退甲 |
| 临近提醒线、读数过期或重置倒计时结束 | 不更改请求 | 提醒或复核，不能单凭倒计时认定已恢复 |
| 已确认限流或额度耗尽 | 遵守服务商限制，结果不明确时不重发 | 识别影响模型、账号或共享项目的范围。只评估有独立许可、未受限的组内目标 |
| 认证失效、权限不足 | 展示授权错误，不能借更高权限代发 | 提示重新授权，受影响范围内禁止继续使用失效凭据 |
| 不支持的工具、参数无效或输入过大 | 原样说明失败类别 | 不判为供应商整体故障 |
| 连接失败、超时或上游服务故障 | 本次失败立即结束，不重试 | 显示故障、冷却与备用去向。全部不可用时停止转发并说明原因 |
| 首个有效内容已经输出或工具结果不明 | 终止并报告中断，禁止跨上游拼接、自动重放或重复工具执行 | 独立新请求按生效策略处理，留存原归属和用量完整性 |
| 首选目标重新验证通过 | 不抢占正在运行的流 | 自动模式后续独立请求恢复优先级，手动锁定保持不变 |

审计中区分“用户改了默认值”“本次由备用处理”和“首选恢复”。保留操作者类别、组、
原目标与实际目标的脱敏标识、原因、影响范围和最终结果。不得记录原文和认证头。
认证拒绝冻结对应调用凭据，轮换后重新核验。429 按同厂商共享范围冷却，
优先采用以秒返回的 Retry-After，缺失时 60 秒。上游故障按本次账号与模型绑定冷却 30 秒，同账号的其他模型仍须逐项核验共享限制。
到期后允许新请求检查实际结果，不能推定已经恢复。不主动发起付费探测。

#### 单条与批量账号切换

从[选择目标](../screenshots/touchscreen-menus.html#shot-ai-switchStart)进入[切换方式](../screenshots/touchscreen-menus.html#shot-ai-switchMode)，
[逐条选择](../screenshots/touchscreen-menus.html#shot-ai-switchRows)需要改变的路由。网页见[桌面](../screenshots/web-menus.html#shot-ai-switch-preview)和[窄屏](../screenshots/web-menus.html#shot-ai-switch-preview-narrow)。
单条模式从配置首选或锁定账号出发。批量模式选择目标和来源，匹配来源当前担任首选或锁定的路由。
临时备用接管不改变筛选范围。目标必须同供应商、同授权类型、同接口、同模型。目标若已作为其他模型成员出现，需到路由编辑中调整。
默认勾选合规的现有成员。新增成员逐项显式同意，展示对已有组内调用授权的影响，不追加跨组统计及官方读数权限。

```mermaid
flowchart TD
    accTitle: 账号切换事务
    accDescr: 按引用选择路由，复核全部成员后写一次设置。配置变更和实际调用分别记录。
    select[选择来源和目标] --> preview[核对绑定、权限、额度和费用]
    preview --> include[勾选路由并逐条批准新成员]
    include --> confirm[确认锁定或自动首选]
    confirm --> check{写队列复核全部通过}
    check -->|否| keep[保持原配置并提示原因]
    check -->|是| save[一次原子写入并回读同一修订]
    save --> next[下次独立请求按新配置选路]
    save --> active[在途请求按受理时引用结算]
```

手动锁定只改变锁定项和模式，保留其他成员顺序。自动首选将目标移到首位，开启自动且保留其他成员相对顺序。
每批仅递增一次配置修订。提交前冲突无写入，写入后无法回读时阻止后续操作并复核磁盘状态。
在途列表、最近结果和账本均按原始组引用匹配，已删除组单列。同名新组不继承调用、待核账或授权。

[共享限制](../../ai-dashboard/dashboard/quota_scope.py)在配置变更及启动时按供应商和授权类型生成私有索引。
开发者账号使用额度别名、项目及调用凭据的分用途摘要，订阅按已核验的主体与工作区，单独共用查账密钥不合并。
并查集合并直接与间接关联，限制期间保留原有关系。新增成员继承限制，删除中间账号或改名不自动恢复。
受理时保存原范围证据，异步拒绝按原范围生效。摘要不投影到管理状态、日志或历史。
整组核实要求账号引用、配置修订和计费限制修订匹配，展示全部成员、受影响路由和保留限制。
一次状态写入只解除该范围的计费暂停，继续保留凭据冻结、未结束冷却、订阅耗尽和月预算。

#### 路由费用与结算

[服务入口](../../ai-dashboard/dashboard/server.py)在同一次调度中收集已经到达的调用，
上限 4 条，不增加定时等待。进入写队列前封闭本批，后到的调用重新排队。
[预占事务](../../ai-dashboard/dashboard/store.py)先完成上一笔待归档记录，
对每条调用复验主体、权限、模型、共享限制和价格。后一条按已经扣除前一条预占的余额判断。
独立返回授权拒绝或限额拒绝，获准记录使用各自的请求引用、受理月份和预算。
一次原子写入并回读全部获准预占后才允许分别发送。写入失败回滚待处理状态，回读不确定时阻断新写入。
断连、撤销和重启沿用逐次结算规则。[并发回归](../../ai-dashboard/tests/test_recovery.py)验证同批越权、
预算不足、持久化失败和四条并发记录的两次恢复。

[单价与预占](../../ai-dashboard/dashboard/fees.py)按稳定路由组引用和 UTC 受理月记账。
管理字段 `inputPriceMicros`、`outputPriceMicros` 为每百万 Token 的微美元单价，
`monthCents` 为月度美分。三项同时为正才可调用，手动与自动共用门槛。
本轮内置价目为 v0.4.1，预算覆盖 164 个模型。宿主与 Python 从同一原件核对摘要，旧报价及历史账单保留原版本。
按 GenAI Prices v0.4.1 数据中精确模型的上下文和输入、输出最高档（含缓存、历史档）提取
[单价上界](../../ai-dashboard/assets/limits.json)。可以用[复算工具](../../_tools/ai_gateway/check_prices.py)重验。
价格数据库更新时同步更换预占表。缺价、未知计费维度、多候选、额外收费模式不明均拒绝。

预占微美元为上下文长度乘输入、输出单价之和，除以一百万并向上取整。
按完整窗口预留输入和输出，避免把图片编码字节当作 Token 上界。代价是短请求也可能因预算不足被拒。
在一次状态落盘中固定目标并登记预占。本机宿主不可用、报文校验不通过等已知未发送的请求释放预占，尝试数记为零。成功且价目版本一致时按本机估价结算，
其余转待核实。管理员通过 `unsettled` 按 `offset` 每页读取 30 项待核账目。
`reconcile` 使用 `groupRef`、`period`、`unknownMicros`、`actualMicros` 和明确核实标记，校验修订和原未决总额。
组已删除仍可核销，旧版组名参数只解析当前组。有同名新组时不得把旧账计入新组。
账本独立于可清理的历史。预算只限制经过设备的本机估算，无法覆盖厂商侧其他消费。
[故障解析](../../ai-dashboard/native/faults.go)仅读前 16 KiB 范围内的完整结构化错误。
按厂商码区分限流、支出上限与耗尽，含义未明的 402 标记计费待核实。
共享额度范围暂停选择，管理员核对完整成员后以 `verifyBilling` 整组恢复，认证冻结和冷却单独保留。
403 禁止借备用账号提升权限。

### 内网管理与审计

| 设计项 | 本功能约束 |
| --- | --- |
| 目标与状态 | 开发中。获授权的内网管理员可以完成全部业务配置并追溯操作 |
| 输入、默认值与输出 | 专用授权、操作范围与待审变更。默认无外部管理权，输出脱敏状态、影响范围与操作结果 |
| 实现入口 | [权限矩阵](#通信边界与请求约束)与[管理接口](../../ai-dashboard/dashboard/web.py) |
| 处理顺序 | 核对访问范围和主体，展示影响，敏感操作再验证，执行后回读并提供审计结果 |
| 状态与并发 | 调用、统计与管理授权独立。换钥、撤销和批量修改不能使旧授权重新生效 |
| 异常与降级 | 无权或身份无法确认时拒绝，部分生效和结果未知时列出受影响对象，禁止盲目重复写入 |
| 取舍与验收 | 审核敏感写操作、失效、重放、跨账号和撤销时序。查询与备份均不得导出上游明文 |

管理员可以创建账号登记、发起授权、维护上游凭据、管理下游调用密钥、查用量、变更分组、
控制监控和路由、查看审计与明确停止业务。高风险动作包括扩大权限、换钥、删除、改变付费范围、
开启新数据去向和清理历史。二次验证应对应本次变更，确认之前必须展示涉及的凭据别名与作用域。
原厂操作系统维护、远程脚本、安装插件和直接导出凭据不属于管理功能。

已实现带操作引用的意图和终态，含脱敏主体、对象、前后修订及相对业务结果。
拒绝、冲突、部分完成、失败、取消和未知分别回读。先写意图，再执行敏感变更。
审计最多 200 项，保留进行中的操作。管理与统计请求在串行执行前复验授权。管理端 `audit` 按 `offset` 返回每页 30 条。
端口、更新、手动刷新及授权任务在结束时关联原操作。日志清理不删除审计。完全退出受理后保持进行中，服务清理并结束网关后才写终态。
`rotateGrant` 按引用原子换发访问凭据，沿用原权限、账号引用及到期时间。旧值立即失效，新值仅返回一次。
`operationStatus` 用 `operationId` 查询终态，结果已淘汰时报告未知，不自动重交。

触屏私有通道在预览时分配一次性操作号，绑定服务实例及命令摘要。确认后按同一编号记录意图及终态。
连接中断自动查原编号，重开应用后从[未确认结果](../screenshots/touchscreen-menus.html#shot-ai-unread)进入[详情](../screenshots/touchscreen-menus.html#shot-ai-receiptInfo)。
查看并确认后清除未读标志，保留审计。断电时未得到终态的操作标未知，不重交，不再次显示签发凭据，完全退出不为回读启动服务。
预览未提交时不创建持久操作。审计上限内优先保护进行中及最近未确认记录。

### 触屏与网页配置协同

| 设计项 | 本功能约束 |
| --- | --- |
| 目标与状态 | 开发中。设备、网页和内网管理程序看到一致的生效结果 |
| 输入、默认值与输出 | 读取当前设置后形成修改草稿。默认不自动覆盖其他人的更新，显示保存结果与实际生效值 |
| 实现入口 | [公共生命周期](../_shared.md#运行开关与退出)、[界面示意](../screenshots/ai-dashboard/touchscreen-menus.html#settings)、[面板](../../ai-dashboard/dashboard/screen.py)及[管理网页](../../ai-dashboard/assets/web/app.js) |
| 处理顺序 | 对照设备当前值、显示差异、确认、复核并回读。未成功时保留可安全展示的草稿 |
| 状态与并发 | 按设备修订识别冲突，浏览器隐藏或关闭不承担业务保活。敏感输入不可进入持久草稿 |
| 异常与降级 | 提交中断后先查询结果。遇到冲突提示原值、本次修改和设备当前值，禁止过期页面强制覆盖 |
| 取舍与验收 | 设备端保存和执行。验证双页冲突、触屏改配、网页重开及管理程序并发更新 |

触屏能独立完成日常配置。需要厂商本人确认的环节可展示官方交互入口及取消选项。
不能要求复制授权文件或填写个人登录口令。网页和内网管理程序应获得同样的变更影响说明，
包括停止服务会断开连接、停用账号会导致某个组为空等后果。

## 04 设备端界面与菜单

**开发中**　[SDK 模拟总览](../screenshots/touchscreen-menus.html#shot-ai-home)使用文件帧缓冲绘制，按
[SDK 参考面板](../_sdk.md#屏幕尺寸与旋转)裁到逻辑可见区。四个方向均有本机命中测试，实机待验。

[AI Dashboard 卸载](../screenshots/touchscreen-menus.html#shot-ai-uninstall)在执行前提示返回原厂 Apps 移除程序。[清理中](../screenshots/touchscreen-menus.html#shot-ai-removed)仅表示操作在途。
成功立即交还触屏，无需再次点击。失败显示未完成，先处理原因再重试。

[设备总览、内网授权状态和入口](../screenshots/touchscreen-menus.html#shot-plate-ai-touch)

[离线触屏预览](../screenshots/ai-dashboard/touchscreen-menus.html#touch)为早期静态示意。
点开账号可核对未知原因。路由详情同时列出首选、实际目标、优先顺序和生效状态。
当前页面的 84% 只对应预算。未取得的订阅不绘制空额度条。

### 触屏菜单树

```text
设备总览
├── 切换 → 目标账号 → 来源账号 → 手动锁定 / 自动首选 → 逐项选择与复核
├── 账号 → 平台 → 账号详情（循环翻页；文本编辑采用 4 列 × 7 页 ≥36 × 36 px 字符键盘）
│   ├── 添加开发者账号、查看订阅条件、更新凭据、核对已有账单导出
│   └── 供应商、模型管理、切换到此账号、别名、分组、启停、解绑与删除
├── 用量 → 单项刷新、全部刷新、窗口、余额、最近成功
│   └── 历史筛选、刷新进度、提醒、监控开关与周期
├── 路由 → 当前目标、首选和备用、切换记录
│   ├── 单条切换、批量切换、成员模型 → 供应商、账号、模型
│   ├── 自动切换 → 组成员、顺序、映射、费用范围与复核
│   └── 待核账 → 跨月和已删组 → 复核原金额与实际支出
├── 授权 → 内网访问、模型、调用密钥、管理授权、轮换及撤销
└── 设置（右下角固定，统一六组与完全退出）
    ├── 运行设置 → 开机自启、后台运行、在线网页数量（均先展示变更影响并单独确认）
    ├── 网页访问 → 实际地址、/ai/ 快捷入口、网页端口（4 列数字键盘）、证书指纹
    ├── 存储日志 → 程序、历史、日志占用、清空日志、统计留存与清历史
    ├── 启动检查 → 检查结果、强制复检、依赖预演与独立确认补装（翻页键仅导航）
    ├── 功能设置 → 验证器绑定、内网授权、统计留存、价格数据库（返回设置）
    ├── 应用维护 → 版本信息、运行审计、卸载应用（保留配置 / 二次确认删除配置）
    └── 完全退出（独立警示色）→ 已绑定验动态码，未绑定现场确认。跳过 30 秒与后台常驻，停新调用并结束网关，保留审计
```

| 操作 | SDK 模拟画面 |
| --- | --- |
| 账号 | [操作菜单](../screenshots/touchscreen-menus.html#shot-ai-account) · [用量详情](../screenshots/touchscreen-menus.html#shot-ai-info) · [凭据与监控](../screenshots/touchscreen-menus.html#shot-ai-edit-2) · [订阅条件](../screenshots/touchscreen-menus.html#shot-ai-subscriptions) |
| 路由 | [路由管理](../screenshots/touchscreen-menus.html#shot-ai-group) · [最近目标](../screenshots/touchscreen-menus.html#shot-ai-routeInfo-2) · [月预算](../screenshots/touchscreen-menus.html#shot-ai-routeInfo-3) · [单价设置](../screenshots/touchscreen-menus.html#shot-ai-editGroup) · [切换记录](../screenshots/touchscreen-menus.html#shot-ai-switches) |
| 授权 | [签发](../screenshots/touchscreen-menus.html#shot-ai-grant) · [访问凭据](../screenshots/touchscreen-menus.html#shot-ai-grantCard) · [轮换](../screenshots/touchscreen-menus.html#shot-ai-rotateGrant) · [撤销确认](../screenshots/touchscreen-menus.html#shot-ai-revoke) |
| 运行 | [端口键盘](../screenshots/touchscreen-menus.html#shot-ai-webport) · [保存确认](../screenshots/touchscreen-menus.html#shot-ai-portSave) · [展开明细、失败原因与价目版本](../screenshots/touchscreen-menus.html#shot-ai-history-2) · [历史结果](../screenshots/touchscreen-menus.html#shot-ai-historyResult) · [审计](../screenshots/touchscreen-menus.html#shot-ai-audit) |
| 维护 | [服务未连接](../screenshots/touchscreen-menus.html#shot-ai-disconnected) · [补装预演](../screenshots/touchscreen-menus.html#shot-ai-setupPlan) · [软件包明细](../screenshots/touchscreen-menus.html#shot-ai-setupPlan-2) · [索引异常](../screenshots/touchscreen-menus.html#shot-ai-setupBlocked) · [价目与程序版本](../screenshots/touchscreen-menus.html#shot-ai-versions) |
| 卸载 | [应用维护](../screenshots/touchscreen-menus.html#shot-ai-settings-2) · [保留配置](../screenshots/touchscreen-menus.html#shot-ai-keep) · [删除配置](../screenshots/touchscreen-menus.html#shot-ai-purge) · [再次确认](../screenshots/touchscreen-menus.html#shot-ai-again) · [退出提示](../screenshots/touchscreen-menus.html#shot-ai-removed) |

[账号](../screenshots/touchscreen-menus.html#shot-ai-accounts) · [用量](../screenshots/touchscreen-menus.html#shot-ai-usage) ·
[路由](../screenshots/touchscreen-menus.html#shot-ai-groups) · [授权](../screenshots/touchscreen-menus.html#shot-ai-grants) ·
[设置](../screenshots/touchscreen-menus.html#shot-ai-settings) · [开关](../screenshots/touchscreen-menus.html#shot-ai-runtime) ·
[网页入口](../screenshots/touchscreen-menus.html#shot-ai-web) · [价格库](../screenshots/touchscreen-menus.html#shot-ai-updates) ·
[依赖](../screenshots/touchscreen-menus.html#shot-ai-setup) · [存储](../screenshots/touchscreen-menus.html#shot-ai-storage) ·
[卸载](../screenshots/touchscreen-menus.html#shot-ai-uninstall)

[历史筛选](../screenshots/touchscreen-menus.html#shot-ai-history)支持账号、平台、实际模型、额度范围、
组、日期和分桶，日期按 UTC 输入八位年月日，包含结束日。
[路由详情](../screenshots/touchscreen-menus.html#shot-ai-routeInfo)分列首选、在途、最近完成及组内顺序。
[订阅条件](../screenshots/touchscreen-menus.html#shot-ai-subscriptions)列出各平台阻塞原因与官方入口。

#### 大配置、变更复核与分项验收

触屏在账号、路由组和内网授权合计达到 32 项时读取索引。打开卡片或编辑时按对象名、类型和修订请求详情，
只合并同修订结果。路由组按[账号顺序](../screenshots/touchscreen-menus.html#shot-ai-members)逐项加入、移除、上移或下移，
[锁定账号](../screenshots/touchscreen-menus.html#shot-ai-lockAccount)从组内选取。
签发 API 凭据时在[分组](../screenshots/touchscreen-menus.html#shot-ai-grantGroups)逐项核对路由全名。
保存前逐页核对设备返回的影响。发现[修订冲突](../screenshots/touchscreen-menus.html#shot-ai-conflict-2)时清除密钥和动态码，
保留非敏感草稿，对照原值、当前值和草稿。对象引用变化时返回重开，不把旧草稿提交给同名新对象。

- **账号 → 订阅 → 平台 → 授权范围** 分列[设备登录、查额、调用和切换资格](../screenshots/touchscreen-menus.html#shot-ai-capabilities)。
  受限平台只列限制和[官方入口](../screenshots/touchscreen-menus.html#shot-ai-capabilities-2)。已准入的适配器按权限提供登录、取消、续期和撤销入口。
- **账号 → Gemini 账号 → 编辑** 查看[查账说明](../screenshots/touchscreen-menus.html#shot-ai-billingHelp)，
  选择[设导出](../screenshots/touchscreen-menus.html#shot-ai-exportBilling-2)，用独立短时只读令牌设置
  [项目、已有导出表、地区、服务标识和单次扫描上限](../screenshots/touchscreen-menus.html#shot-ai-exportBilling-3)。
  独立查询可能计费。清查账会移除导出设置。
- **用量 → 刷新进度** 按[本批次](../screenshots/touchscreen-menus.html#shot-ai-batch)逐项显示结果、原因与下次可刷新时间。
  **历史筛选** 可按[账号](../screenshots/touchscreen-menus.html#shot-ai-breakdown-2)或[模型](../screenshots/touchscreen-menus.html#shot-ai-breakdown-3)展开，
  保留失败原因、价目版本筛选和缺口区间。**路由 → [待核账](../screenshots/touchscreen-menus.html#shot-ai-unsettled)** 同时列出跨月和已删除组。
  [核账](../screenshots/touchscreen-menus.html#shot-ai-reconcile)时核对原组引用、UTC 月、原待结算额及实付合计，金额以微美元输入。
- **设置 → 启动检查 → [检查结果](../screenshots/touchscreen-menus.html#shot-ai-startupDetail)** 列出 iproute2、系统信任根和 SQLite 文件事务的独立检查结果。
  **应用维护 → [操作审计](../screenshots/touchscreen-menus.html#shot-ai-audit)** 每次读取 30 条，每屏 3 条，首尾循环，点开[详情](../screenshots/touchscreen-menus.html#shot-ai-auditInfo)核对主体、对象、修订与终态。
  **设置 → [完全退出](../screenshots/touchscreen-menus.html#shot-ai-stop)** 在绑定验证器时须输入[动态码](../screenshots/touchscreen-menus.html#shot-ai-stopOtp)，未绑定时执行现场确认。两种路径均核验服务实例。

**已验证，本机模拟。** [触屏回归](../../ai-dashboard/tests/test_panel_flows.py)以文件帧缓冲检查四向实际命中、40 字中文别名排序及 128 字符路由组选择。
本机临时 Unix 套接字使用正式面板处理程序，合成 64 个账号、64 个路由组和 64 份只读授权，
每组 32 个成员，每账号 32 个窗口。完整状态超过 1 MiB，索引与单项详情均低于上限。
已验证按需读取、改组预览、提交、审计结果、回读及旧修订拒绝。未使用真实账号，实体触摸、设备资源和厂商授权仍待验。

### 操作反馈与触控验收

| 场景 | 显示与操作 |
| --- | --- |
| 添加或轮换凭据 | 设备端受保护输入、遮蔽、取消与清空均需验收。仅显示别名和权限，不能从详情回看密钥 |
| 监控变慢 | 立即显示受理与各来源状态。允许返回和查看其他账号，保留最后成功数据及其采样时间 |
| 目标变更 | 明示当前组、目标、费用变化及影响的下一次请求。取消不改变选择，失败给出原因 |
| 屏幕旋转 | 覆盖 0°、90°、180° 和 270°，绘制与命中共享逻辑矩形。长别名可展开，不靠颜色区分状态 |
| 退出或危险操作 | 预留两侧边缘手势，停服、撤销、清除与删除从内部区域进入，显示影响后再确认 |

## 05 网页端界面与双端交互

**开发中**　网页由设备托管，使用本地资源。公共图库来自实际管理页配合隔离的合成接口。
旧版静态示意不读取真实状态，也不执行保存、授权或模型调用。

### 网页界面与菜单

开发中。管理员可在触屏和认证管理网页设置首选 HTTPS 端口，遵循[公共端口规则](../_shared.md#网页端口与生效时机)。
管理网页默认 19373，未安装不预留。拒绝已占用、常用与预留端口并建议替代值。
下次服务启动生效，自动向上顺延并保留首选值。
两端显示实际地址和待生效状态，调用与统计授权无权修改。支持端口直连和 [`/ai/` 快捷入口](../_shared.md#网页快捷入口)。
安装时仅在无冲突的原厂静态根新增 `/kvmapp/server/web/ai/`，登记目录身份、扩展属性及两个文件摘要。
开机只修复已登记入口，监听核验完成后更新实际端口。卸载只清理本包可核实的对象。
触屏及认证管理页显示可用入口，模型、统计、管理 API 保留原直连协议。

桌面横向对照实际路由、本机预算和各来源读数。账号、用量、路由、API、设置分区操作。
首屏把“首选”和“正在使用”并列，管理者能直接判断切换是否已发生。

[桌面总览中的首选、当前或最近路由与本机用量](../screenshots/web-menus.html#shot-ai-web)

[桌面总览](../screenshots/ai-dashboard/touchscreen-menus.html#web) · [窄屏总览](../screenshots/ai-dashboard/touchscreen-menus.html#narrow)

窄屏将路由顺序改为纵向，读数、范围和不可用原因同列展示。
重要信息不依赖悬停。历史表可按账号和模型展开，筛选条件在返回列表后保留。

[窄屏总览按路由及账号查看本机用量](../screenshots/web-menus.html#shot-ai-narrow)

| 网页菜单 | 主要操作 | 保存前需要看见 |
| --- | --- | --- |
| 总览、账号 | 全部刷新、账号绑定、启停、轮换和撤销 | 服务商、账号范围、用途、受影响路由和撤销结果 |
| 用量 | 时间筛选、多窗口、成本对照、配置提醒、留存及刷新周期 | 单位、时区、额外查询权限、预计访问频率和记录缺口 |
| 路由 | 修改模式、组成员顺序、模型映射、备用和允许费用 | 新旧目标、协议能力差异、可能外发的数据和费用变化 |
| API | 查看入口、分配与收回调用及管理授权 | 可访问对象、权限变化、失效范围、确认要求 |
| 设置抽屉 | 桌面右滑/窄屏全屏，同序展示六组与底部「完全退出」（保留动态码复核），审计列表循环分页，窄屏图表图例防裁切，停服后终止轮询，操作按钮 ≥44 × 44 CSS px | 当前值、修改值、影响、是否可能断开管理连接 |

| 操作 | 桌面视口 | 窄屏视口 |
| --- | --- | --- |
| 账号 | [开发者与订阅入口](../screenshots/web-menus.html#shot-ai-accounts) | [账号卡片](../screenshots/web-menus.html#shot-ai-accounts-narrow) |
| 用量 | [趋势及明细](../screenshots/web-menus.html#shot-ai-usage) | [筛选和图表](../screenshots/web-menus.html#shot-ai-usage-narrow) |
| 路由 | [优先级](../screenshots/web-menus.html#shot-ai-routes) | [当前组](../screenshots/web-menus.html#shot-ai-routes-narrow) |
| 授权 | [API 入口](../screenshots/web-menus.html#shot-ai-access) | [权限与到期](../screenshots/web-menus.html#shot-ai-access-narrow) |
| 维护 | [系统设置](../screenshots/web-menus.html#shot-ai-settings) | [价格数据库](../screenshots/web-menus.html#shot-ai-settings-narrow) |

| 功能 | 桌面截图 | 窄屏截图 |
| --- | --- | --- |
| 原厂登录提示 | [桌面](../screenshots/web-menus.html#shot-ai-login) | [窄屏](../screenshots/web-menus.html#shot-ai-login-narrow) |
| 添加开发者账号 | [桌面](../screenshots/web-menus.html#shot-ai-add) | [窄屏](../screenshots/web-menus.html#shot-ai-add-narrow) |
| 编辑账号和查账授权 | [桌面](../screenshots/web-menus.html#shot-ai-account-edit) | [窄屏](../screenshots/web-menus.html#shot-ai-account-edit-narrow) |
| 路由单价与月预算 | [桌面](../screenshots/web-menus.html#shot-ai-route-edit) | [窄屏](../screenshots/web-menus.html#shot-ai-route-edit-narrow) |
| 签发凭据与统计范围 | [桌面](../screenshots/web-menus.html#shot-ai-grant) | [窄屏](../screenshots/web-menus.html#shot-ai-grant-narrow) |
| 开机自启与后台运行 | [桌面](../screenshots/web-menus.html#shot-ai-runtime) | [窄屏](../screenshots/web-menus.html#shot-ai-runtime-narrow) |
| 首选 HTTPS 端口 | [桌面](../screenshots/web-menus.html#shot-ai-port) | [窄屏](../screenshots/web-menus.html#shot-ai-port-narrow) |
| 敏感变更复核 | [桌面](../screenshots/web-menus.html#shot-ai-verify) | [窄屏](../screenshots/web-menus.html#shot-ai-verify-narrow) |

| 新增工作流 | 桌面视口 | 窄屏视口 |
| --- | --- | --- |
| 选择已有账单导出和单次扫描上限 | [BigQuery 配置](../screenshots/web-menus.html#shot-ai-export) | [BigQuery 配置](../screenshots/web-menus.html#shot-ai-export-narrow) |
| 按原组和受理月份核账 | [核账确认](../screenshots/web-menus.html#shot-ai-reconcile) | [核账确认](../screenshots/web-menus.html#shot-ai-reconcile-narrow) |
| 原值、草稿及设备当前值 | [冲突提示](../screenshots/web-menus.html#shot-ai-conflict) | [冲突提示](../screenshots/web-menus.html#shot-ai-conflict-narrow) |
| 查询操作终态和修订 | [审计记录](../screenshots/web-menus.html#shot-ai-audit) | [审计记录](../screenshots/web-menus.html#shot-ai-audit-narrow) |

### 双端操作与时序

[网页回归](../../ai-dashboard/tests/browser.py)以 24 小时为原周期，网页改为 48 小时，触屏先提交 36 小时。旧修订返回 409，保留 48 小时的非敏感草稿，回读生效值为 36 小时。

另一个静态示例中网页基于 75% 编辑，触屏先将提醒线改为 80%，网页草稿为 90%。
此时设备显示月预算已用 84%。若无冲突提醒，用户可能错过当前告警。
[配置复核示意](../screenshots/ai-dashboard/touchscreen-menus.html#settings)将三个值并列，便于决定是否重新提交。

[网页运行偏好、端口、更新和审计](../screenshots/web-menus.html#shot-ai-settings)

```mermaid
flowchart TD
    accTitle: 网页和触屏并发修改
    accDescr: 网页提交后核对是否有更新，冲突时以设备当前设置为准，保留非敏感草稿供重新确认。
    read[网页读取设备配置] --> draft[编辑草稿]
    read --> screen[触屏或管理程序先提交]
    screen --> verify{设备修订仍相同}
    draft --> verify
    verify -->|否| compare[对照原值和最新值]
    compare -->|复核后再编辑| draft
    compare -->|放弃修改| show[展示设备当前值]
    verify -->|是且授权有效| update[确认变更并回读]
    update --> show
```

| 能力 | 触屏 | 认证网页 | 操作约束 |
| --- | --- | --- | --- |
| 总览、账号、额度和刷新 | 完整日常操作 | 完整日常操作 | 失败按账号呈现，最近成功可追溯 |
| 手动、自动、监控和 API 配置 | 分步复核 | 批量对照 | 权限相同的管理员有相同生效边界 |
| 历史和统计 | 概览及筛选 | 完整筛选、趋势及明细 | 统计不含请求原文，缺样显式标记 |
| 运行、日志和存储 | 支持 | 支持 | 清理前列明对象，保存后回读 |
| 系统补装、卸载 | 遵循公共设备确认 | 说明影响与设备确认路径 | 网页无任意系统写权限 |

网页隐藏时停止绘图、界面轮询和会话占用，重新可见先复核身份和全量现状。
后台开启时，已提交的配置继续生效。刷新或重开网页不能恢复已提交过的敏感输入。


## 06 接口、通信与权限控制

**开发中**　对外提供内网模型调用、只读统计和完整业务管理。管理操作由设备执行，
即使网页未打开，获授权程序也应能在服务运行期间使用所分配的能力。
管理和模型入口共用一个端口。外部程序默认禁用，需先建立业务授权、开启内网访问。
触屏直连本机管理通道。网页需要可核验的原厂会话，控制接口限制同源与专用请求头。

`ai-dashboard-info.service` 与主服务配置 45 秒启动上限。动态用户名解析不可用时，
以主服务私有运行目录属主、主 PID、进程 UID 和套接字对端凭据共同核实调用身份。
[统一停服与身份核验](../_shared.md#面板归属与停服)不新增远程卸载接口。

### 设备端服务契约

| 方法和路径 | 主体与处理语义 |
| --- | --- |
| `GET /v1/models` | 调用授权。复用接单的组、权限、冷却、计费和预算检查，返回当前可选别名与 `protocols`。具体请求仍按输入复核，不能预先承诺工具与媒体兼容 |
| `GET /stats/v1/state` 与 `GET /stats/v1/history` | 只读默认按受理时的组引用隔离。筛选项为 account、vendor、model、project、groupRef、reason、priceVersion、start、end、bucket。秒级 UTC 左闭右开，小时、日、周、月分桶，`pageSize` 默认及上限 512。按 `nextCursor` 续传 `cursor`，返回该批时间桶和全范围汇总。`breakdown` 可按 account 或 model 展开 |
| `GET /manage/v1/state` 与 `POST /manage/v1/command` | 专用管理授权。请求使用 op、revision 及操作参数。先展示影响并取得 challenge，再以相同内容、挑战和动态码提交。90 秒有效且仅一次，修订冲突返回 409 |
| `GET /api/v1/state` 与 `POST /api/v1/command` | 原厂认证的网页管理操作。可见时通过 `/api/v1/live` 收取失效通知，隐藏关闭。控制命令和表单见[管理页](../../ai-dashboard/assets/web/app.js) |
| `POST /api/v1/history/export` | 仅原厂认证网页同源 JSON。传 `op=historyExport`、`kind=summary/details`、`filters`、`revision`、`historyEpoch`。逐次明细先取得一次性挑战，再随原请求提交挑战和动态码 |
| 设备内部 `/infer`、`/lookup` 和 `/ready` | 前两者仅接收单一厂商、模型、用途和该次所需凭据，最后一项只验证进程响应。无远程执行、外部代理或原始密钥导出能力 |

| 管理操作 | 请求字段与回读 |
| --- | --- |
| `enroll`、`bind`、`unbind` | 仅触屏。已有绑定时先凭旧动态码重新登记或解绑。换绑只在新码验证成功后替换。解绑清除管理授权、待确认操作和在途绑定材料，调用与统计授权范围、有效期不变 |
| `providerAccounts`、`accountModels` | 可选 `provider` 查询供应商摘要和账号，按账号 `ref` 读取模型列表及默认引用 |
| `addModel`、`updateModel`、`removeModel` | 指定账号 `ref`，添加时提供 `target` 和 `model`，编辑或删除按 `modelRef`。可设置 `enabled`、`default` |
| `group` | `bindings` 将账号引用映射到模型引用。单模型兼容原调用，多模型必须明确选择 |
| `switchPreview` | `revision`、`fromRef`、`toRef`、`mode`（`lock` 或 `prefer`）。逐条返回 `groupRef`、模型、费用、`eligible`、`needsApproval` 和原因 |
| `switchAccount` | 以上字段加 `groupRefs` 与明确批准新增成员的 `addRefs`。整批复核，返回单一修订和操作号 |
| `switchHistory` | `offset` 分页读取配置操作，另列实际请求选路和终态 |
| `verifyBilling` | `name`、`ref`、`verified`、`billingRevision` 和配置修订，范围变化需重新预览 |
| `ackOperation` | 仅触屏按 `operationId` 确认已查看的终态。网页及外部程序无权确认 |
| `preview` | 用 `command` 提交待改内容，返回当前修订和 `impact`。远程写入首次请求另带 `challenge` 和拟用操作号，挑战绑定主体与请求摘要，提交前复核 |
| `state`、`detail` | 面板大配置只获取索引，`detail` 带 `kind`、`name`、`revision`，返回同版 `item` 或冲突。网页保留完整结构 |
| `operationStatus`、`audit` | 按操作号查终态，或按 `offset` 查脱敏审计。断连先查结果，不重发写入或重新展示已发密钥 |
| `account`、`linkForget` | 改名沿用稳定引用。仅移除已解除账号关联的本机订阅登记，保留单独的上游撤销结果 |
| `rotateGrant`、`revoke` | 轮换保留权限快照与到期时间，撤销移除授权，串行执行时复验原管理凭据 |
| `unsettled`、`reconcile` | 按原组引用和 UTC 月列举并核销。统计与调用授权不可操作 |

签发只读授权时 `accountTotals` 与 `officialReadings` 独立，默认均关。
前者允许查看显式范围内的跨组账号累计和历史，后者允许查看共享官方读数。
授予时固定账号引用，组内新成员不得自动获得这两项扩大授权。查询在单写入线程复验权限。历史查询在当前可见账号范围内取组内记录与获准跨组记录的并集，同一请求只返回一次。查账授权或范围变化时移除旧的扩大权限引用。

独立业务授权用 Bearer 头，模型调用兼容厂商常用密钥头。签发值只显示一次，设备保存摘要。
账号编辑用本地别名和不透明引用，调用与查账材料分别使用 AES-GCM，认证附加信息包含字段用途和账号引用。
触屏[验证器菜单](../screenshots/touchscreen-menus.html#shot-ai-authenticator)提供
[换绑](../screenshots/touchscreen-menus.html#shot-ai-enroll)及[解绑确认](../screenshots/touchscreen-menus.html#shot-ai-unbind)。
换绑期间旧授权继续有效，绑定材料有效期 120 秒且绑定配置修订。解绑后禁止远程敏感写入。
触屏初次绑定验证器后，远程敏感操作使用 cryptography TOTP，
动态码 30 秒一轮，连续 5 次失败暂停 300 秒，已使用时间步与单次确认分别检查。
本地停用、更新密钥和服务商撤销分开反馈。

[厂商查询](../../ai-dashboard/native/reports.go)限制 HTTPS 目的地，拒绝重定向。默认按当天 UTC 读取
[OpenAI 组织用量](https://developers.openai.com/api/reference/resources/admin/subresources/organization/subresources/usage/methods/completions)
和费用、[Anthropic 组织分析](https://platform.claude.com/docs/en/manage-claude/usage-cost-analytics-api)
及 [xAI 团队用量](https://docs.grok.com/developers/rest-api-reference/management/billing.md)。
xAI 预付余额按美分换算，单价与用量乘积标识为目录计价。
周月查询另核对[上月账单](https://docs.grok.com/developers/rest-api-reference/management/billing)。
仅统计已付月结单的含税金额，团队或账期不符、重复票据及截断结果拒绝入账。
无已付账单时保留未知，明细与标识不出宿主。真实账号和账单口径仍待验。Gemini 基础模式只接项目模型和请求用量。另行授权后可查[已有项目账单导出](#gemini-开发者项目独立查账)。
[OpenAI](https://developers.openai.com/api/docs/guides/rate-limits)和
[Anthropic](https://platform.claude.com/docs/en/api/rate-limits)仅按实际响应头显示剩余值与重置点。
不推算个人订阅余额。官方报告按各自授权显示，不按密钥跨项目合计。

网关支持 Chat、Responses、Messages 和 Gemini 文本普通及流式。Messages 目标缺输出上限时，
由宿主通过原版公开选项提供 1024 Token。客户端提交的有损、未知跨格式字段提前拒绝。
[请求校核](../../ai-dashboard/native/verify.go)检查函数声明、参数、结果对应关系、
消息顺序与内嵌图片摘要。原版库仅注册内存媒体解析器，拒绝服务端历史引用及外部媒体下载。
[工具响应](../../ai-dashboard/native/tool_trace.go)按索引累计分片，
在成功终态前核对名称、调用标识和完整参数，缺失或不一致时终止。
单请求上限 4 MiB，原生读写及取消边界见[宿主](../../ai-dashboard/native/relay.go)。
开发期同时受理上限 4 个请求，尚待实机核定。
名义上每个请求仅一次上游尝试，结束前检查完整传输及厂商终态。订阅和实际付费不在合成验证内。

### 通信边界与请求约束

| 权限范围 | 可执行操作 | 明确禁止 |
| --- | --- | --- |
| 未认证 | 查看不含业务数据的认证提示 | 获取账号、模型、负载、用量或任何管理结果 |
| 模型调用 | 在获准分组查看模型、发起推理、读取本次结果 | 修改组、读取上游凭据、访问网关管理面 |
| 统计只读 | 查授权范围内的额度、用量、费用、刷新状态和脱敏历史 | 调用模型、修改策略、触发额外计费或读取无关账号 |
| 专用业务管理员 | 管理账号、组、模型、调用密钥、监控、运行偏好、权限、策略及审计 | 代替用户完成厂商本人验证、导出已存上游明文、执行系统命令 |
| 设备维护 | 按公共流程检查、补装和清理 | 以业务管理员令牌绕开设备确认或扩大系统权限 |

允许同一主体显式获取多类权限，逐项校验。查询账号只返回受控别名、权限和必要状态。
管理程序可以写入或轮换秘密，列表及回读只确认是否可用和影响范围。
管理授权失效时拒绝请求，敏感操作再次确认，审计可追溯操作者和结果。
复评参考 [OWASP 功能级授权](https://owasp.org/API-Security/editions/2023/en/0xa5-broken-function-level-authorization/)。

### 模型入口验收矩阵

以下路径是客户端已有协议的对照基线。列在这里不表示已有设备监听或每个厂商都接受全部格式。
同一组合只有通过请求、响应、错误和用量四项对照后，才能宣称支持。

| 客户端契约 | 代表输入与输出 | 需要单独验证 |
| --- | --- | --- |
| [OpenAI Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) · `POST /v1/chat/completions` | 多轮消息、文本及工具调用，普通结果或增量 | 流式末尾用量缺失、多个工具参数片段、结束原因 |
| [OpenAI Responses](https://developers.openai.com/api/docs/guides/streaming-responses) · `POST /v1/responses` | 输入项、输出项及事件流 | 完成、失败、不完整、断开及订阅授权特有的工具和历史限制 |
| [Anthropic Messages](https://platform.claude.com/docs/en/api/messages/create) · `POST /v1/messages` | 系统指令、内容块、工具结果和停止原因 | 版本约束、内容块顺序、缓存计量及流中错误 |
| [Gemini](https://ai.google.dev/api/generate-content) · `POST /v1beta/models/{model}:generateContent` 与 `:streamGenerateContent` | 多段内容、候选、函数调用和用量元数据 | 路径模型权限、流式分块、安全终态与多模态限制 |
| [Grok 上游](https://docs.grok.com/developers/rest-api-reference/inference/responses.md) | 在验证过的协议下调用获准模型 | 供应商扩展工具、费用范围与错误映射，不把 API 调用记作消费端订阅请求 |

每个请求需明确协议、模型、附件体积、流式时长、并发和取消边界。
达到上限时拒绝新增负载并说明重试条件，不挤占触屏、设备管理与在途流的资源。
限额数值须以同机型实测为依据。

### 管理面与网络验收

- 设备管理网页使用独立 HTTPS 访问，验证原厂会话和同源写入。业务程序使用专门授权。
  访问范围仅限明确允许的内网，默认关闭外部服务，不配置公网转发、隧道或端口映射。
- 各管理对象明确可读、可变更、可撤销范围。敏感信息只用于其获准的上游，
  不能把本机管理凭据、原厂会话或其他账号的认证头带给模型服务商。
- 读取额度不得获得模型调用权。服务商管理凭据本身权限过大时必须说明风险，
  用户拒绝后只停用依赖其权限的功能。内网完整管理不意味着公开第三方网关的原始管理接口。
- 验证目标身份、可信证书、主机范围和超时。拒绝目标漂移、未授权跳转、任意代理、
  恶意超长输入、跨组访问和已失效的二次确认。对外错误不得包含上游原始敏感响应。

## 07 配置、数据与文件系统

**开发中**　以下均为按[公共持久存储约束](../_shared.md#应用持久存储)推导的路径要求。
已登记持久目录与容量策略。历史 Go+ 临装已验证链接目录的读写和清理。

`/etc/ai-dashboard-deployment.pyz` 是卸载最后阶段的独立恢复包，root 独占新建，模式 0600。
与同目录同名 JSON 事务配套，按摘要核验，成功后清除，不属于用户产物。

### 文件与数据生命周期

```text
/kvmcomm/apps/ai-dashboard/        原厂安装根
/home/ai-dashboard/                持久根
├── admin/                         设备身份、解密材料、归属和恢复依据
├── data/                          配置、授权密文与必要状态
│   ├── settings.json              加密凭据、权限、路由和独立开关
│   ├── status.json                在途标志、累计量、限流与刷新记录
│   ├── audit.json                 独立管理审计
│   ├── guard.json                 防重放及登录失败状态
│   ├── prices/                    当前、上一价目与切换暂存
│   └── logs/                      脱敏运维事件
└── history/                       可选的 history.sqlite 统计产物及事务日志
/etc/ai-dashboard/                 外置维护工具
/run/ai-dashboard/                 运行状态与临时通信
/run/ai-dashboard-boot/            开机引导状态
```

| 位置或对象 | 写入者与触发时机 | 安全与占用 | 退出、升级与卸载 |
| --- | --- | --- | --- |
| 安装根 | 原厂安装和升级 | 仅运行白名单、许可和离线资源，禁止写凭据、配置和用户数据 | 退出不变，升级替换程序，原厂移除 |
| 持久根、`admin` | 受信部署、授权维护及恢复 | root 所有，私有目录 0700、文件 0600，计程序额度 | 完成清理前保留归属。配置或保留产物依赖的解密材料不可误删 |
| `data` | 业务服务在提交配置、授权及更新状态时写入 | 动态身份隔离，凭据受保护，写前检查临时副本与恢复空间 | 退出保留提交结果，升级核验兼容。卸载默认保留配置，删除需二次确认 |
| `data/prices` | 服务按需从 a.json、b.json、c.json 轮换，配置中登记活动与上一份，检查进度存 status.json | 私有目录 0700，数据 0600，单份最多 4 MiB，稳定两份，切换时另计一份及原子写入空间 | 退出和升级复核保留，卸载清理，重装回到随包版 |
| `data/logs` | 运行、故障变化和恢复时写入 | 最多 8 份，每份 2 MiB，含当前文件，共用程序额度 | 双端可确认清除并复核用量。卸载清除应用日志，不清系统日志 |
| `history` | 仅当用户启用统计留存 | 独立产物额度，使用脱敏账号标识，禁止保存对话、登录材料和授权链接 | 关闭后停止新增，升级和卸载保留。删历史另行确认 |
| `/etc/ai-dashboard/` | 部署事务登记可独立执行的维护文件 | 仅固定特权动作，可核验摘要及归属 | 退出保留，升级按摘要替换，清理完成后移除已登记文件 |
| `/run/ai-dashboard/`、`/run/ai-dashboard-boot/` | 服务启动、引导、临时通信 | 本应用私有，限制临时文件峰值，不作为持久数据 | 正常退出释放，异常后核验归属再恢复 |
| 暂存与缓存 | 升级、补装或原子替换时按需产生 | 与相应目标同一可信文件系统，重复副本计峰值。第三方缓存位置和限额待选型核实 | 成功后清已登记暂存，中断保留恢复证据，不认领未知缓存 |
| 包管理器目录 | 仅在触屏确认预演及事务后由包管理器写 | APT 索引、缓存、包数据库和依赖文件单列，不能当作本应用私有空间 | 卸载保留共享包及系统管理记录 |

数据和产物按公共约束分别考虑绑定到 `/var/lib/private/ai-dashboard/` 和
`/var/lib/private/ai-dashboard-history/`，服务侧使用 `/var/lib/ai-dashboard`、
`/var/lib/ai-dashboard-history` 指向对应 private 目录的相对链接。
启动必须核验挂载和实际文件身份，禁止把失效挂载下的空目录当成新装。
不得把多个视图重复计量。重启时把未完成请求标为结果未知。保留统计时按请求引用去重，关闭留存后不补写空档。

### 配置归属与容量

配置版本 4 兼容版本 1、2、3，启动、保存、外置移除和重装使用同一 2 MiB 上限。
每个旧账号保留原账号引用、历史和加密材料，原接口与模型转为唯一的默认绑定，原路由引用对应绑定。
迁移不因密钥相同合并账号。运行状态另存共享限制、订阅耗尽证据及刷新顺序，审计文件增加触屏未确认标志。
各最多 64 个账号、路由组、授权和订阅登记。每账号最多 64 个模型，每组至多 32 个成员，各上限同时受字节容量限制。
触屏模型总数达到 64 或账号、组和授权合计达到 32 即使用精简索引，按修订另读详情，批量命令只传引用。
旧组生成稳定引用，旧统计密钥收紧为组内，旧路由暂停并等待确认费用。
通过校验和容量检查后原子写入并回读。SQLite 在首次写入时事务追加组引用、
额度范围摘要和故障类型。旧历史不补猜组别，管理员及获准账号汇总保留可见性。
卸载保留配置时清理订阅授权、BigQuery 导出设置与令牌、内网密钥、动态码及付费额度许可，重装后需重新确认。
读回配置与状态时，按稳定账号引用和授权版本清除不匹配的旧读数。无法确认提交结果时停止写入和调用，重启复核。

#### 请求结算和可选历史的恢复

[必要账本](../../ai-dashboard/dashboard/ledger.py)独立于[可选历史](../../ai-dashboard/dashboard/history.py)。
状态文件上限 1 MiB，在途请求每个预留 12 KiB 收尾余量。所有状态变更在同一写入队列串行完成。
`historyEpoch` 记录留存代次，切换留存或清历史即递增。仅在受理和结束时处于同一开启代次才归档。
`historyPauses` 只存最近 128 段留存开关时间，不存关闭期间的请求。归档失败另保留最近 128 段缺口和累计数，
管理员视图以断点展示。清除历史前先记 `clearingHistory`，重启可续清，预算和累计不随之删除。

```mermaid
flowchart TD
    accTitle: 调用账本与历史恢复
    accDescr: 先原子提交终态和必要预算，再按同一请求引用写入可选历史。
    begin[固定目标和受理月份，持久预占] --> result{有可核实的终态}
    result -->|有| settle[结算或释放，累计已确认计量]
    result -->|无| pending[保留待核实金额，禁止重发]
    settle --> save[终态、累计、预算与待归档行共同写入并回读]
    pending --> save
    save --> keep{同一开启代次}
    keep -->|否| endNode[保留必要账本]
    keep -->|是| insert[按请求引用写入 SQLite]
    insert --> verify{内容核对}
    verify -->|相同| complete[去除待归档标记]
    verify -->|写入失败未归档| gap[记录缺口]
    verify -->|同引用内容冲突| block[保留现场并阻断]
```

旧版若在历史提交后、状态落盘前中断，恢复只接纳请求引用、账号、时间、厂商、组和项目相符的原终态。
新版在 SQLite 提交前或提交后中断时只续办归档，不重复累计。缺失完整终态的流将可确认的部分计量放在
`observed` 诊断字段，不能据此入账为成功或完整估价。

| 类别 | 保存和展示要求 | 达到限制时 |
| --- | --- | --- |
| 程序数据 | 含配置、身份、恢复、必要状态和日志，按实际分配块计，超过 128 MiB 持续提醒，上限 256 MiB | 拒绝无空间安全完成的新写入，保留原值与恢复空间 |
| 统计产物 | 可选历史合计上限 10 GiB，计目录和在写文件，展示实际剩余空间 | 提示停止新增和缺口，不自动删除历史。依赖完整账本的限制不得默认为已满足 |
| 用量巡检 | 打开触屏或认证网页可见时立即异步检查，之后每 10 秒一次，最后界面离开停止巡检 | 写前检查一直有效，无法核实容量时不接受不可恢复的写入 |

清除运维日志不会解除授权、删除统计产物或破坏部署恢复。审计和可清运维日志应说明各自留存范围，
不能通过清日志绕过凭据撤销、恢复校验或费用限制。统计窗口仅保留必要汇总与缺口说明。

## 08 系统变更、诊断与异常恢复

**开发中**　下表列正式部署预计涉及的资源。候选测试只在独立进程、挂载和网络
命名空间中使用私有内存盘、非特权进程及回环接口，结束后逐项核对回收。

**异常停服。** 异常停服核对本地中继、调用入口、历史库 history.sqlite 和未结日志。只读检查失败时不写库、不重新发起调用。
状态不明时保留证据。通过专项复核仍须记录告警，不能据卸载结果判定正常停服。

### 系统影响与故障处置

| 预计资源 | 归属与使用条件 | 冲突或退出处理 |
| --- | --- | --- |
| `/etc/systemd/system/` | 按公共规则核对 `ai-dashboard.service`、`ai-dashboard-boot.service`、`ai-dashboard-check.service`、`ai-dashboard-watch.path` 、`ai-dashboard-info.service`、`ai-dashboard-web-port.socket`、`ai-dashboard-web-port@.service` 和按需的 `ai-dashboard-setup.service` | 核实全部单元搜索路径、别名、覆盖片段和登记摘要。不得停用同名外来服务 |
| `/etc/systemd/system/multi-user.target.wants/` | 开机、检查及路径监测按公共生命周期核对同名相对链接，目标为上级同名单元 | 只有归属和目标都一致才可维护。自启偏好与监测链接分开 |
| 绑定挂载 | 按目标转义为 `var-lib-private-ai\x2ddashboard.mount` 与 `var-lib-private-ai\x2ddashboard\x2dhistory.mount` | 未挂载、错挂或目录异常均阻断对应写入，停服释放映射并保护原数据 |
| 原厂网页、登录、证书、网络与监听 | 仅读取受支持的身份验证和基础系统信息，管理网页默认 19373，启动时复核冲突。按归属维护独立 `ai/` 目录和其中的 `index.html`、`redirect.js` | 不改原厂已有目录、页面、服务、证书、DNS、防火墙或配置，不挤占现有端口 |
| 网关附带资源 | 原生程序置于安装根 assets/bin，私有套接字在 /run/ai-dashboard/，由同一服务拉起，不附加监听端口 | 未披露路径、强制外联、额外常驻主机或系统级凭据共享均不能默认通过 |

#### 隔离验证的实际系统影响

| 资源 | 实际操作 | 退出与复核 |
| --- | --- | --- |
| 原厂环境 | 读取系统、处理器、温度、HDMI、编码器、服务及进程统计。APT 使用现有索引、关闭缓存文件输出，仅模拟缺项事务 | 复核 `nanokvm-go.service`、`kvmcomm.service` 的状态及包版本，不读凭据和画面 |
| 私有挂载 | 测试进程在独立挂载空间把 56 MiB 上限的 tmpfs 挂在 `/dev/shm`。其中 `pids/` 为测试 procfs，`sandbox/` 放核验后的单个主程序和 19 的合成配置 | 主进程结束时由内核回收命名空间，原有共享内存目录保留。检查测试挂载、进程、监听和应用目录 |
| 回环服务 | 网关及合成上游只在隔离网络使用测试端口 18361、18362。只有回环接口启用，无默认路由，固件自建的 sit0 必须为 DOWN | 不开放宿主端口，不接管路由，不写原厂网页。测试端口不进入产品首选端口方案 |
| 权限 | SSH 启动受控采集器，网关在私有根内以无特权数字身份运行，核查实际 UID、有效能力清零及禁止提权 | 单测独立会话，无服务登记。连接关闭、原厂进程消失或资源压力触发停测，保留不完整轮 |

内核 4.19 不提供本机 util-linux 的 `--kill-child` 所需接口。以私有 PID 命名空间的
首进程监控控制管道，退出后清空该命名空间内的子进程。运行中从原厂 procfs 核对
进程名、服务控制组和启动时钟，不依赖隔离环境连接宿主的 systemd 总线。
设备缺少常用的换页计数，改取 ZRAM 块设备读写扇区差值，不把扇区数写成换页次数。

**实机回收复核**　固定 HDMI 测试前后，两个原厂单元均为 active。
[探测记录](performance-device.json)中系统包、源候选和模拟事务一致。收尾时逐进程检查，
仍持有私有测试挂载的任务、网关进程、宿主测试监听和新增应用目录均为零，未发现应用主单元。
`/dev/shm` 宿主已用量仍为 4 KiB，文件系统可用量较前减少 232 KiB。
没有逐文件写入归因，不将差值视作安装增量。未安装、卸载或调整网络。
无信号阶段发生过外部设备重启，两种工况不跨重启比较资源差值。

#### 故障与恢复判据

| 故障 | 保留与反馈 | 恢复依据 |
| --- | --- | --- |
| 无网络、时间未同步、证书校验失败 | 显示旧读数和失败来源。时钟不可信时暂停依赖绝对时间的授权与倒计时 | 目标校验成功且重新取得有效结果 |
| 无权、令牌失效、本人取消 | 单独标记用途，保留其他来源。禁止静默换高权限身份 | 对应主体和用途重新验证成功 |
| 限流、服务异常、读数过期 | 记录影响范围和允许重试信息，取消重复告警 | 对应范围实际成功，不能把等待结束或探测跳过当恢复 |
| 路由改动失败、结果未知 | 展示最近确认值与待核验内容，暂停依赖不确定策略的新请求 | 重新读取确认目标和权限，必要时撤销变更 |
| 统计队列丢失或空间不足 | 标出缺口、未知费用及受影响历史范围 | 写入和回读复核正常，既有缺口保留 |
| 意外断电、配置损坏或挂载冲突 | 保留事务依据和原对象，不从不明来源重建凭据 | 归属、摘要、挂载及已提交状态复核一致 |

独立操作分别计数。持续故障按任务、对象及类别控制记录，只写首发、类别变化与确认恢复。
复现信息只包含必要的类别、目标别名、请求阶段与脱敏结果，不记录异常里的原始网址和认证内容。

## 09 第三方依赖与技术选型

**开发中**　[开源库评估](ai-dashboard-library-evaluation.md#专项对比导航)覆盖 31 个项目和 16 张专项表，
四家官方 SDK 与基础组件另列。候选比较保留历史结论，产品选型见下文。

### 依赖决策与替代方案

| 类别 | 功能与候选 | 先验限制和替代比较 |
| --- | --- | --- |
| 平台必需 | `appbase`、标准库、系统 Python 3、原厂认证、systemd | SDK 由设备提供，版本与[仓库固定原件](../_sdk.md#来源与完整性)核对，禁止复制覆盖 |
| 调用与转发的历史候选 | [14 个网关](ai-dashboard-library-evaluation.md#api-网关详评)，包括 CLIProxyAPI、Bifrost、Inference Gateway、LiteLLM 和 Nano LLM Proxy | 逐项核对入站协议、上游模型、授权与路由隔离。完整服务、核心库及必需后台进程分开计量 |
| 协议转换候选 | [New API 的独立 RelayKit](gateway-evaluation.md#组件边界)，Go，AGPL-3.0 | 独立构建不依赖主模块。已由宿主处理 HTTP、SSE、鉴权、切换和计量。版本固定、许可和联动升级均须复审 |
| 模型调用库 | [Any-LLM、Pydantic AI、Vercel AI SDK、Eino、Genkit](ai-dashboard-library-evaluation.md#可嵌入库详评) | 对比模型选择和部分流失败的处理。这些库仍需宿主，不能据此宣布已有可用的内网服务 |
| 按平台可选 | openai、anthropic、google.genai、xai_sdk、Authlib、OAuthlib | 按网关实际需要选择。查账与调用分别授权，通用授权库不会授予订阅权限 |
| 设备及网页候选 | FreeType、Tornado、cryptography、HTTPX、aiohttp、libcurl、HAProxy、SQLite、orjson、Zstandard、uPlot、ECharts、Chart.js | 比较[同职责组件](ai-dashboard-library-evaluation.md#同职责基础库比较)，优先系统已有原生组件。网页资源须离线可用 |
| 账号操作参考 | [6 个账号工具](ai-dashboard-library-evaluation.md#账号和切换工具详评)，包括 CC Switch、Orca 和 Quotio | 个人订阅仅允许原版官方客户端和 Orca，禁止搬运登录凭据或采集客户端日志 |
| 用量与费用参考 | [5 个计量项目](ai-dashboard-library-evaluation.md#用量与价格工具详评)，包括 CodexBar、ccusage、Tokscale 和 GenAI Prices | 桌面记录、官方收费、额度和本机估价分列。禁止用历史记录反推未取得的订阅余额 |
| 下游客户端对照 | [31 Cline](ai-dashboard-library-evaluation.md#31-cline)，VS Code 智能体扩展 | 只核对 OpenAI Compatible 档案的缺价默认值、身份头准入与按任务估价的口径。扩展运行时、桌面 OAuth、遥测与自动批准不纳入，不作设备组件 |
| 仅开发测试 | unittest、Playwright、本地 Mermaid、合成协议样本 | 不进设备 ZIP，验证工具的开销与正式运行分开 |

[官方客户端库与基础组件](ai-dashboard-library-evaluation.md#官方客户端库与基础组件)
列出导入名、上游版本、系统包、许可、直接与传递依赖示例、安装大小与替代路径。
区分原厂配方、系统源候选、其他应用的历史设备记录和当前实机检测。
本机[基础组件实测](ai-dashboard-library-evaluation.md#基础组件实测)覆盖 23 个导入名、12 个 APT 根包和补充依赖。
已有 Tornado、orjson 和 FreeType 绑定。四家 SDK 缺失，cryptography 可从本地安装目录导入，
对应 Debian 绑定未装。9 个缺项合并预演涉及新增 59 个包、升级 2 个包，未执行变更。
临时低权限身份的结果仅作筛选。正式部署还需以真实服务身份核对依赖来源、遮蔽及功能。

### 候选评审结果

本轮已完成[功能优先的静态比较](ai-dashboard-library-evaluation.md#候选评估与推荐)。
14 个网关按统一权重比较，功能占 70%，其余为安全、设备、部署和维护条件。
另外 17 项按账号、嵌入库、计量和下游客户端职责分别排序。分数反映固定版本的静态证据，
与隔离性能结果分列。当前没有通过部署准入的完整候选。此结论保留原版比较范围，新宿主按本章确认方案独立验证。

已核对 New API 主模块的 ARM32 编译限制，并验证完整 CLIProxyAPI v8.1.32 无插件版。
[原版专项结果](gateway-evaluation.md)显示四个原生入口、独立 xAI 文本样本可完成，
12 个有向转换中 Gemini 客户端到 Claude Messages 的流式用量丢失。
官方 AMD64 与 QEMU ARMv7、两种进程模式均复现。

独立 RelayKit 的 v0.3.9 和 rc.53 快照分别通过两种架构的上游测试。两版的
[流式计量反例](gateway-evaluation.md#流式计量为何未通过)显示，起始事件提供的 4 个输入 Token
在客户端预期末事件中变为 0。已确认并实现原版 RelayKit 与自研宿主。
需独立比对原始事件、转换状态和客户端读数，再验证完整宿主的资源预算、隔离及 12 个方向。
下表为原静态排序时的比较范围。

| 评审目标 | 优先比较 | 保留条件 |
| --- | --- | --- |
| 完整管理与账本 | New API 与 Sub2API 功能分相同，优先评审可选 SQLite 的 New API | 查清 RC、分发许可、禁止跨组及 ARM32 构建。Sub2API 另计同机数据库和缓存 |
| 路由及协议备选 | Ferro Labs 验证跨请求冷却与权限，CLIProxyAPI 验证四种入口 | 前者缺原生 Gemini。后者的管理权限、面板下载、用量队列与版本变化需分开复核 |
| 轻量与 V7 | Inference Gateway 作为基础转发基线，OpenCode Router 只作受限对照 | 两者均未证明完整管理和通用故障转移。Nano LLM Proxy 默认上游凭据保存方式不能直接采用 |
| 专项能力 | GenAI Prices 只在确需估价时评审，Eino、Genkit 对照流式行为 | 保留厂商授权、价格版本、工具执行和用户审批约束，不能用估价代替账单 |

详见[分项依据](ai-dashboard-library-evaluation.md#网关分项依据)和
[静态结论与验收缺口](ai-dashboard-library-evaluation.md#静态结论与验收缺口)。

### 发行物初筛结果

[发行包核验记录](ai-dashboard-library-evaluation.md#发行包核验记录)中，Inference Gateway
与 OpenCode Router 的 ARMv7 文件都含 32 位 ARM ELF。前者的模型名单限制原生透传，
后者的上游范围受限。两个文件均在本机型完成启动和合成请求。CLIProxyAPI 同版普通包与无插件包的
动态依赖不同。ccusage 与 Tokscale 已分别核对入口和样本平台子包，换版须重新核验。
详见[按使用场景比较](ai-dashboard-library-evaluation.md#按使用场景比较)。

按[静态复核结果](ai-dashboard-library-evaluation.md#静态复核范围)，比较切换能力时需检查
下一次独立请求能否避开故障目标。查询退避、仅本次生成跳过、健康轮询和跨请求冷却分别验收。
比较费用时另测缺价返回零、缺失百分比被折成满额、近似 Token 与真实计费混用。
这些读数都不能单独触发切换或解除费用限制。

[系统包依赖测算](ai-dashboard-library-evaluation.md#系统包依赖测算)按 Debian armhf 索引给出
硬依赖范围。该索引的 Pydantic 和 grpcio 版本低于本次抽查的部分 SDK 要求，
设计中没有把它们列为已满足或批准升级的依赖。

### 评审顺序与不通过条件

按功能覆盖优先确定评审顺序，允许需移植的项目入围。决定部署前独立核查厂商许可、
设备独立、ABI、权限和再分发条件，最后比较同负载时的效率、资源和维护代价。
任何硬条件都不能由评分抵消。未明确获准的真实调用、设备验证和新增依赖继续保留为未执行。
没有满足需求的成熟组件时，先呈交[缺口与取舍](ai-dashboard-library-evaluation.md#逐项评审清单)。
已确认以下产品选型。增换组件或准入失败须先比较原版库和自实现，再交用户确认。

### 产品选型与准入顺序

| 职责 | 确认方案 | 取舍及退回条件 |
| --- | --- | --- |
| 协议 | 自研 Go 宿主调用原版 RelayKit v0.3.9 | 复用公开转换及诊断接口，避免自写四套协议。单独校核上游、累计量和输出，失败保留原证据重新评审 |
| 入口和存储 | Python、Tornado、cryptography、SQLite | 复用设备绑定及原厂认证，不再引入四家 SDK、aiohttp 或数据库服务。动态身份验证失败停止相应能力 |
| 估价 | [GenAI Prices Go v0.4.1](https://pkg.go.dev/github.com/pydantic/genai-prices/packages/go)，MIT，上游要求 regexp2 v1.11.5，宿主解析至 v1.12.0 | 原始模块 190,458 B，展开 1,153,841 B。Python 版另需 httpx2 和 pydantic。自研需维护分层模型。按实际厂商、模型、时间及费率核对，缺价未知 |
| 导出查账 | 复用 Go 标准库 HTTPS、JSON 和固定查询模板 | 不新增 SDK、服务或系统包。仅支持约定的既有表，凭据到期手工轮换。无权或超限保留失败原因，不改查其他项目。真实费用与性能待验 |
| 显示 | 随包字形、原版 uPlot 1.6.32 和表格 | JS 51,081 B，CSS 1,857 B。避免额外运行时，原件对照 npm 完整性校验和许可 |
| 价格数据 | [GenAI Prices 官方 v2 接口](https://pkg.go.dev/github.com/pydantic/genai-prices/packages/go#RemoteDataURL)，复用标准库 HTTPS 与现有 Go 计算器 | 不增加运行库和常驻进程。v3 自定义单位无法沿用现有预算上限，拒绝载入。数据与程序的发布周期分开 |
| 构建 | [Go 1.27.5](https://go.dev/dl/)，遵循 [Google Go 指南](https://google.github.io/styleguide/go/guide) | 宿主模块要求 Go 1.27。保留既有 CLIProxyAPI 复现环境，分开记录。模块大小均非设备安装增量 |

宿主独占官方上游通信，Tornado 在单个 HTTPS 入口鉴权、选路和记录，
通过私有 Unix 套接字为一次请求交付一个目标及其授权。禁止重试原请求。
高风险远程操作采用 cryptography TOTP 和单次变更确认，现场由触屏复核。绑定验证器后，触屏完全退出也要校验动态码。
服务运行期间按偏好复查价格，默认周期 24 小时。运行文件按摘要绑定当前机型完整报告，
实际发布须同时保留适用的 AGPL 对应源码、构建指令、上游许可及声明，见[准备方法](#转发宿主对应源码)。

## 10 安装、升级与卸载

**开发中**　安装和移除执行[公共部署事务](../_shared.md#系统事务)约束。
[安装脚本](../../ai-dashboard/scripts/install.sh)检查原厂上下文。临时根内已验证回滚和重装，正式安装待验。

### 卸载成功与中断恢复

**端口助手的资源组。** [systemd 实例默认行为](https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html)
会为模板建立同名资源组。第一轮原厂移除后，应用程序和配置检查分别显示残留及保留通过。
复核该模板的空资源组，无任务、线程、子组、挂载、作业、覆盖配置或依赖。持本应用部署锁，
间隔两秒核对两次后只停止该空组。软件和保留项复核通过。跨整机重启的原厂进程、网络地址、
路由与 UDP 监听摘要不同，保留跨启动的系统差异，另采集同次启动的基线。

[本应用安装脚本](../../ai-dashboard/dashboard/install.py)给端口模板指定 `Slice=system.slice`，
由每个请求实例独立执行身份、部署和挂载校验。保留 CPUQuota、Nice、15 秒运行保护和收尾等待。
无需创建应用专用的隐式组，禁止停用或清理共享的 system.slice。其他应用的模板不变。
本次修改仅涉及部署文件，仍须按新指纹重新验收。

[独立入口](../../ai-dashboard/dashboard/install.py)和原厂路径检查共用应用锁，配置默认保留，删除须二次确认。
始终保留统计历史。仅随保留配置留下 device.key。卸载不替代上游撤销，恢复后须重新确认内网授权。
原厂直接移除时独立检查确认持续缺失，排队 `ai-dashboard-reload.service`，
待 `ai-dashboard-check.service` 结束后重载。快速重装优先核实新目录。
提交后按[有序清单与游标](../_shared.md#提交后续清与独立恢复)恢复。
发现额外子项、归属异常或未登记缺失时停止，保留未删工具与事务。

`ai-dashboard-web-port@.service` 逐连接核验对端。停服或本应用部署锁忙时
拒绝新请求，不重新分配端口。移除前须验证所有已接入的实例完成，超时或失败时保留工具，
见[端口请求与卸载互斥](../_shared.md#端口请求与卸载互斥)。

### 价格数据库与程序更新

**已实现，本机验证。** 程序升级由管理员通过原厂 Apps 安装单应用 ZIP。
转发宿主、RelayKit、GenAI Prices Go 计算库及 uPlot JS、CSS 只从随包路径加载。
旧组件目录仅在部署和卸载时逐项检查归属后随事务清理。未知对象阻断清理，保留恢复入口。
系统依赖只允许在触屏明确确认后补装，SDK 由固件提供，系统升级预演只读。

[价格管理器](../../ai-dashboard/dashboard/components.py)只获取完整 v2 数据数组。
[上游 Go 模块](https://pkg.go.dev/github.com/pydantic/genai-prices/packages/go#RemoteDataURL)
的固定 HTTPS 地址为 `https://genai-prices.pydantic.dev/v1/prices`。
网络请求只含通用请求头和库版本，不携带账号、调用内容、Cookie 或设备标识。
使用系统证书，单次网络等待上限 10 秒，读取循环按 25 秒截止检查。拒绝重定向、压缩响应、
非 JSON 及超限内容。信任官方 HTTPS 来源，SHA-256 用于版本识别与一致性检查。
手动文件需另从可信渠道核对摘要。两种来源均不提供独立发布签名、密钥轮换或防旧数据重放保证。

| 入口 | 权限与参数 | 生效及结果 |
| --- | --- | --- |
| [触屏价格库](../screenshots/touchscreen-menus.html#shot-ai-updates)和[网页设置](../screenshots/web-menus.html#shot-ai-settings) | `updatePrices` 获取官方数据。网页或专用管理接口沿用修订、单次确认及 TOTP，触屏本地确认 | 即时更新不改变定期偏好。返回操作编号，按审计终态确认结果 |
| [定期更新](../screenshots/web-menus.html#shot-ai-price-options)和[窄屏设置](../screenshots/web-menus.html#shot-ai-price-options-narrow) | `runtime` 配置 `priceAutoUpdate`、`priceUpdateHours`，周期 1 至 720 小时 | 新装开启，默认 24 小时。首次使用且自检、网关就绪后检查，停服不唤醒，恢复后到期即查。失败一小时后重试 |
| 认证网页 `POST /api/v1/prices` | 请求体为单个原始 JSON，最多 4 MiB。禁止传文件名、路径、URL 或归档 | 预检后仅暂存在内存，最多一份，五分钟失效。回传 `uploadId`、`sha256`、`models` |
| [导入确认](../screenshots/touchscreen-menus.html#shot-ai-importPrices) | `importPrices` 绑定同一上传会话或现场触屏、上传编号、摘要和配置修订 | 一次性使用。确认内容改变或过期必须重新上传，成功后暂停定期更新 |
| [回退确认](../screenshots/touchscreen-menus.html#shot-ai-rollbackPrices) | `rollbackPrices` 绑定目标摘要 `sha256`，默认上一版，`bundled` 为真时选随包版 | 重新校验后切换，成功时原子暂停定期更新。两端可显式恢复 |
| 状态与兼容 | `priceUpdate` 返回来源、摘要、可计价模型数、上次检查、成功时间、下次检查、忙闲和异常。上传标识仅向上传会话及触屏展示 | 配置版本 4。版本 1、2 不继承旧更新授权，保留有效周期。保留配置重装回到内置价目并关闭定期更新。旧通用上传入口和组件操作拒绝执行 |

执行过程中持有部署互斥，网络与文件校验在工作线程完成。JSON 拒绝重复字段、重复厂商或模型、
非有限值和不兼容的计价结构。使用相同原始数据生成 Python 预算上限并由原版 Go
`NewCalculatorFromJSON` 校验。数据中附带的网址不参与联网。缺价模型拒绝计费调用，
用户授权单价和月预算不变。相同摘要免切换。手动导入同一快照仍会暂停定期更新。

```mermaid
flowchart TD
    accTitle: 价格快照切换
    accDescr: 仅加载单一价格数据，复核预算与宿主就绪后切换，失败保留可用版本。
    obtain[手动获取或定期获取或确认导入] --> validate{格式与摘要可用}
    validate -->|否| keep[保留当前版本并提示]
    validate -->|相同| done[记录检查结果]
    validate -->|变化| stage[私有暂存及回读]
    rollback[确认回退] --> check
    stage --> check{预算上限和宿主校验通过}
    check -->|否| keep
    check -->|是| wait[等待调用与查询空闲]
    wait --> ready{随包宿主加载快照并就绪}
    ready -->|否| keep
    ready -->|是| write{配置修订有效且原子提交}
    write -->|否| keep
    write -->|是| live[切换进程和预算表并关闭旧进程]
    live --> done
```

只在空闲切换阶段暂缓受理新调用，不中断或重放在途请求。配置一次提交当前和上一版本引用、
摘要及暂停状态。重启复核文件权限、摘要、预算和宿主，当前版本损坏时尝试上一版，再回到内置版。
保留原账本与历史的计价版本，不追溯改价。已用本机合成数据验证 HTTPS、拒绝跳转、
不同会话和过期确认、异常数据、写入失败、并发改配及损坏恢复。
本机另用一次官方 HTTPS 快照验证到期获取、Go 宿主切换和随包价目回退，未使用账号或付费请求。
该次快照有 164 个可用于预算的模型，当时的 v0.4.0 内置版有 159 个。回退后定期更新暂停，宿主文件摘要不变。
模型数量随上游变化，实机断电和峰值资源待验。

### 部署事务与卸载边界

更新程序须重新核对适用源码、原件许可、机型、构建摘要和正式验证报告。
业务数据更新不得修改程序清单或触发系统升级。

```mermaid
flowchart TD
    accTitle: 设备安装与退出要求
    accDescr: 受理操作前先核对登记与冲突。补装须确认，卸载须核对保留内容，出错时保留依据。
    operation[安装升级或清理] --> owner{归属和事务可核实}
    owner -->|否| hold[保留现场并报告未完成]
    owner -->|是| intent[记录意图并区分操作]
    intent --> deploy[离线引导和缺项预演]
    deploy --> review[必要时触屏确认补装]
    review --> check[逐项回读并复检]
    intent --> remove[停服和确认保留内容]
    remove --> check
    check -->|一致| complete[记录结果并完成收尾]
    check -->|冲突| hold
```

| 环节 | 交付前必须验证 |
| --- | --- |
| 安装 | 路径与包标识一致，SDK、文档、示意和测试不入包。见[公共 SDK 发现与配置](../_sdk.md#应用发现与配置) |
| 依赖补装 | 用服务实际解释器、身份、ABI 和代表输入验证。触屏只为缺项预演，列来源、直接和传递依赖、增量和影响。刷新与安装分别确认 |
| 执行核对 | 预演与执行的包列表、推荐策略和摘要一致。涉及升级、降级、移除和覆盖时重新评审。系统级 pip 另行确认，只考虑可验证的兼容 wheel |
| 升级 | 按应用互斥、登记后变更，未变化的已核实文件跳过。回读已生效路由、权限、预算及读数来源。禁止无提示启用新模型或转付费 |
| 卸载 | 停止服务和入口，复核本地授权及厂商撤销结果，保留统计产物。默认保留配置及必要解密材料，删除配置需二次确认 |
| 中断和重装 | 原厂直接移除由独立监测和开机检查收尾。依据已登记摘要续清，未知对象原地保留。复核保留根、归属、授权有效性和新旧配置，防止自动恢复外部访问 |

遵循[卸载与自动收尾](../_shared.md#卸载与自动收尾)。
设备离线时只能确认本地停用，须告诉用户尚未确认的上游撤销项和官方管理途径。
未验证归属不得删除外部文件或共享依赖。


## 11 资源预算与性能实测

**开发中**　当前 Go+ 整轮隔离验证通过，启动性能仍有超时。单机隔离测试与产品验收分开记录。
下方同负载矩阵用于实测对照，历史设备覆盖见[单机实测](#单机实测)。

**历史口径，端口收尾修复后本机计量。** 运行白名单 76 项，共 21,953,710 B，未生成 ZIP。
另有按事务临时创建的恢复包，未计入用户产物。设备分配块增量和实际清理耗时待测。

### 预算与实测口径

[硬件约束](../_sdk.md#屏幕尺寸与旋转)中的 256 MB 和 512 MB 是整机内存。
优先保留 KVM 视频、输入和原厂管理能力。各机型先记录相同原厂负载下的最低可用内存，
对比运行前后整机可用量和新增进程峰值。实测保护阈值只用于本轮停测，不作为部署限额。
不得通过增加外部主机、停用原厂功能或依赖交换空间掩盖超限。

| 环境 | 预算边界 | 实测 | 计划样本与复现 |
| --- | --- | --- | --- |
| 本机 | 同一输入、编译选项及计时边界 | [07 官方 AMD64 无插件版](gateway-evaluation.md#资源与性能) | 冷启动 10 次，固定场景各 30 次，正式应用待测 |
| 模拟环境 | 隔离合成上游与被测进程 | [07 原样交叉构建与 QEMU ARMv7](gateway-evaluation.md#资源与性能) | 计入模拟器开销。详见[故障与隔离](gateway-evaluation.md#账号隔离与切换) |
| Go | 256 MB 整机，双核 Cortex-A53，保留原厂负载 | 未测，ABI 待确认 | 同一固件、视频和输入工况，执行下表各轮，记录基线和失败 |
| Go+ | 512 MB 整机，双核 Cortex-A53 | 32 位 armhf，持续视频下完成[同轮短测与长测](#连接池优化版完整验收与内测包) | 与 Go 使用同样样本，另列并发余量。NPU 不计为通用转发收益 |

#### 同负载测试矩阵

| 场景 | 每个候选、每机型的样本 | 计时与观测边界 |
| --- | --- | --- |
| 空载基线 | 同 KVM 负载下未启动、启动无账号、已授权无人后台各 10 分钟，3 轮 | 每秒记录可用内存、全部相关进程 CPU 和 RSS，另列视频与输入表现 |
| 全部刷新 | 每平台 1 个与 3 个合成授权范围，合计 4 与 12 个来源，各 30 轮 | 从发起到最后一项给出结果，含等待、失败、超时、序列化和写入 |
| 转发对照 | 同协议和上游响应，直连及候选各 30 次，正文 4 KiB 与 64 KiB 分列 | 含接收、校验、转发和拷贝，记录首个有效内容、末事件、终态与总字节 |
| 设备并发 | 150 ms 流的 1、2、4 路各 3 轮 60 秒，1 秒流另测四路 3 轮 60 秒，叠加后台刷新及面板和网页状态读取 | 记录首字、总时长、取消延迟、资源峰值、触控和原厂功能。出现资源压力时停止加压并记失败 |
| 故障切换 | 首字前拒绝、首字后中断、超时、模型权限拒绝、工具结果未知各 30 次 | 分列逻辑请求、上游尝试、切换耗时、重复处理、结果未知与费用缺口 |
| 长时间运行 | 通过短测后再进行 2 小时连续混合负载，当前 Go+ 每候选 1 轮 | 记录内存趋势、断连重连、日志轮换、历史增长及停服回收 |

合成上游只用于隔离测试。所有候选采用相同输入、分块节奏与终态。
设备独立验收需断开辅助程序后另测获准的官方能力，真实计费测试须单独许可。
按场景列轮次、成功及失败样本、P50、P95 和峰值。CPU 用进程树消耗的 CPU 秒除以经过秒数，
以单核 100% 计。RSS 逐进程列出，求和可能重复计算共享页，另报可获得的 PSS 和整机内存变化。
峰值注明采样间隔。计时用单调钟，不能把服务商响应差异归为网关收益。

#### 存储、安装与增长

| 统计项 | 估算依据与待验量 |
| --- | --- |
| 应用 ZIP 和展开 | 旧版内测 ZIP 4,997,302 B，73 项展开 13,345,498 B。早期精简版白名单复核 63 项、合计 12,880,363 B，含转发宿主 10,879,136 B。原独立更新程序 9,044,128 B 已移除。早期压缩量及设备分配块待验。候选下载大小见[评估表](ai-dashboard-library-evaluation.md#版本维护与体量) |
| 系统依赖增量 | 已有 APT 模拟事务，未做安装。未来对比安装前后文件、包数据库与缓存，区分复用项和传递新增项 |
| 安装及升级暂存峰值 | 同时计原版本、新版本、归档、目标副本、依赖暂存、日志、事务与回退空间，按实际并存对象测量 |
| 运维日志 | 公共轮换名义上限 8 × 2 MiB = 16 MiB，计入 256 MiB 程序额度，另计分配块和临时副本 |
| 用户统计增长 | 每日新增分配块按有效记录、索引、压缩和目录增量测量。例示 4 个来源每 5 分钟一次、持续一天，对应 1,152 个计划采样机会，不能直接换算磁盘用量 |
| 整机空间 | `/home` 可用量与产物上限取更严格者，为系统、事务和未完成记录留余量。超限不删除历史 |

### 单机实测

**已验证（单台 Go+ 资源档、同机回环）**　设备树仅报告 NanoKVM-Go，按 Linux
可见 341.25 MiB 和 352 MiB 启动分配归类。系统为 Debian 13.6、Linux 4.19.125、
armv7l、CPython 3.13.5 armhf。首次 SSH 快照中可用内存 246.96 MiB，另有
170.50 MiB 交换空间。后续每轮重新采样，交换空间不计入应用余量。

[实机验证](ai-dashboard-library-evaluation.md#实机验证)列出发行物摘要、代表性负载与结果。
[原始记录](performance-device.json)保留探测、逐轮原始相对计数和失败。复测时须核对以下口径。

- **环境**　固定 HDMI 输入为 2560 × 1440，采集约 90 帧/秒。
  原厂通道 0 预设 H.264，实测为 RESET、0 fps。未采集浏览器画面。
  输入、编码与播放分别验收，现有证据不能证明持续视频推流与键鼠共存性能。
- **资源**　基线每秒，负载每 500 ms，保护循环另按 200 ms 目标间隔运行。
  可用量低于 64 MiB、信号变化、原厂工作进程异常或控制连接断开时退出。
  整机忙时占比由 CPU 总计数扣除 idle 和 iowait。原厂三项主要工作进程、
  网关树及测试进程按单核 100% 分开。采样器含同机上游和客户端线程。
  临时文件与进程可能共享内存页，内存盘占用不可再与 PSS 简单相加。
- **启动**　两份主程序各新建进程 10 次，均返回健康响应。09、19 的就绪 P50
  分别为 63.076、194.642 ms，就绪时 PSS 中位数为 22,352、8,268 KiB。
  测试使用已加载到内存盘的文件，没有清除系统缓存。
- **空闲**　无网关、09、19 轮换顺序，每种状态各 3 × 600 秒。
  5,409 个采样点无缺口。09 与 19 空闲进程 PSS 峰值分别为 23.57 和 8.47 MiB。
  整机最低可用量 171.94 MiB，见[逐轮结果与曲线](ai-dashboard-library-evaluation.md#固定-hdmi-的空闲基线)。
- **请求**　模型发现、4 / 64 KiB 的普通与流式 Chat 请求每种 30 次。
  合成上游普通回复等待 80 ms，流式回复分成 8 块各 64 B，每块请求等待 10 ms，
  实际间隔受内核定时粒度影响。以首个非空内容和完整终态计时。
  使用相同逻辑模型，09 额外带供应商前缀。记录转换后的实际上游字节和尝试数。
- **并发**　每个客户端通道串行发起 4 KiB 流式请求，持续 60 秒，计入最后请求收尾。
  1、2、4 路逐级增加，直连、09 和 19 各 3 轮。按合成上游生成第一块之前到写完最后
  一块的区间统计并发，不含结束事件及线程清理。27 个窗口完成 18,298 次，
  [4 路实测](ai-dashboard-library-evaluation.md#并发与资源取舍)中 09 和 19 每秒分别完成 22.847、5.996 次。
  19 的内存占用较低，同主机实际生成并发峰值为 1，09 为 4。
- **异常**　固定 HDMI 共 450 次正常请求和 450 次受控异常及取消。
  [断流](ai-dashboard-library-evaluation.md#异常与取消)均在 HTTP 200 后缺失终态。
  直连首轮因改进并发计数重测，第 2 轮因本机采集退出重测。
  无信号预检中，09 的一次请求轮和两次空闲轮中断，记录另存，整轮排除。
  按耗时升序取第 `ceil(p × n)` 个样本。缺失项保留空值，异常不计入成功耗时。

### Go+ 实机预检与并发诊断

[独立试验记录](go-plus-preflight.json)只包含合成流量和脱敏观测，不能用于安装包准入。
按 Go+ 内存档、armv7l、Debian 13.6、CPython 3.13.5 的实机环境复核 73 个文件，
历史清单摘要为 `07dc6658c9aab5607761917a2c8435608ab7fad53920ed290ece0bc0cf5be440`，不适用于当前构建。SSH 连接使用原先已核验的设备主机密钥。
本轮临时根中的低权限进程实际使用 Tornado 6.4.2、SQLite 3.46.1 和 cryptography 49.0.0。
后者来自设备本地安装目录，非 APT 登记的绑定。代表性加解密、动态码、TLS、内存数据库
及当时的两个原生程序自检通过。现版只保留转发宿主，须按新运行清单复验。原厂系统、应用与包管理目录均未写入测试文件。

| 诊断批次 | 条件及结果 | 处理 |
| --- | --- | --- |
| 独立自检 | 有 HDMI 输入、主编码未开启。自检和回收通过，最低可用 191,252 KiB | 只核实运行环境，不纳入视频负载结果 |
| 01 至 03 | 01 中用户开启原厂视频。02、03 在编码时完成 46 组单样本检查，在模拟服务完整性检查报错 | 保留中断。03 定位到已处理过请求的 TLS 连接等下一条请求行时收到 BrokenPipeError |
| 04 至 05 | 分别在客户端同步前、后用 15 秒四路小窗口复测，每轮实际峰值均为 3 | 只有已成功接收上一条且尚未收到下一条请求行的空闲关闭单独计数。请求期间的异常仍阻断试验 |
| 06 至 07 | 各 12 批四客户端，第一条到最后一条进入模拟厂商的间距中位数分别 261.5、246.0 ms。未见同批四条同时处理 | 将模拟服务握手移至独立处理线程，TLS 和发送前同步仍计入窗口 |
| 08 | 第一轮 60.333 秒完成 268 次，67 批中 23 批峰值 2、43 批峰值 3、1 批峰值 4。后续窗口触发客户端校验失败 | 初版没有拆分内容和时序原因，不推断具体根因。保留异常，后续整批等待完成后再传播失败 |
| 09 | 46 组各 1 个样本。150 ms 四客户端的 15 批峰值不超过 3，1 秒工况 10 批均实测四路重叠 | 仅为数秒短窗口诊断，不能取代正式每轮 60 秒试验 |

并发指模拟厂商同时处理的推理请求，不包含查账、面板或模型目录操作。
150 ms 和 1 秒都是模拟上游输出首段后的等待时间，不是整次请求用时。
客户端先建立 HTTPS，再同步发起并发请求。按各批峰值 1、2、3、4 记录四个批次数，
按请求数核对批次完整性。150 ms 四客户端窗口报告实测分布，单独的 1 秒窗口每轮都须达到四路。
不得将一次峰值描述为持续四路。每次只向上游发起一次请求的应用约束保持不变。

预检退出时各次均无测试进程及测试挂载残留。除 01 中已知的用户开启编码外，
检查的服务、目录、监听、信号和进程快照相同。未连接真实厂商，未触发真实计费。

#### 首次正式短测中止记录

[首轮隔离流水](go-plus-attempt-01.jsonl)包含已完成窗口、逐次相对计时和中止原因。
采集时显示 2560 × 1440 HDMI 输入，主通道持续 H.264 编码。此轮的客户端和
服务端同处一个 Python 进程。下列数字不合并到独立客户端的正式结果。

- 基线、无账号、授权空闲各完整 3 轮。46 组短测各 30 次，共 1,380 个样本。
  流式 510 次，首段 P50 / P95 为 101.938 / 150.418 ms。
- 150 ms 单路和双路各完成 3 轮，分别完成 440、628 次。四客户端前两轮完成
  272、276 次，68 批中有 2 批、69 批中有 1 批实测四路同时处理。
  第三轮中一次客户端解析出首个有效内容时，距模拟服务发出末段的计时点已晚 18.552 ms。
  该样本的文本、计量与终态检查先通过，随后时序检查失败，未进入后续长测。
  这个时间差包括接收线程的调度，不足以定位服务端或客户端各自引入的耗时。
- 另做 1 秒四路独立诊断，3 个窗口分别 60.158、61.549、60.524 秒，
  共 428 次，107 批均观测到四路重叠。该诊断为预检批次 10，未补作首轮缺失样本。
- 分离客户端后，预检批次 11 第一窗口完成 276 次，下一窗口有一次首段晚到
  62.854 ms。保留该批失败，未放宽时序、内容、计量或并发判据。
  批次 12 额外观察各段计时，三轮 60 秒完成 272、268、268 次，
  上游峰值各 3，最小首段时序余量为 23.596 ms。未再观察到晚到，不能据此排除偶发延迟。
  latencyWitnesses 的每一项包含观测数及距失败最近的四组时间。以模拟厂商首段输出为零点，
  依次列宿主请求开始、管理服务读到首段、应用 flush 返回、客户端首段观测与模拟厂商末段发送，
  单位毫秒。异步 flush 返回和客户端读取分别测量，不对两者先后作假定。

[独立测量客户端](../../_tools/ai_gateway/device_client.py)从私有管道取得合成请求参数，
单独启动、核验非特权身份和回环解析。客户端用 HTTPS 实际接收并解析 SSE，
返回相对计时所需的单调钟读数和固定错误类别。宿主进程保留模拟厂商实际收到的请求、
目标、次数、内容与末段发送观测。两进程对照同机时钟，保留原来的严格不等式。
第一段到达的管道通知只用来唤醒普通流式试验的等待，不改变两种负载窗口的分块间隔。
按批保留上游并发分布，独立客户端计入相应负载的进程树开销。

#### 第二轮停止与现场回收

[第二轮隔离流水](go-plus-attempt-02.jsonl)记录到用户要求收尾为止。
本轮启用独立客户端方案，从基线重新开始。阶段停止在无账号空闲的第 3 轮，
尚未进入后面的授权空闲、客户端请求、并发与连续长测阶段。
最后一条进度在当轮第 5 分钟，已有 574 个观测点。该窗口未收到结束事件，
不把最后进度当作结束时刻，也不把 574 个观测并入完整窗口。

| 完整阶段 | 轮数 | 总秒数 | 采样点数 | 最低可用 MiB | 峰值 PSS MiB | 最大采样间隔秒 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 第二轮基线 | 3 | 1,800.172 | 3,458 | 192.01 | 12.65 | 0.590 |
| 第二轮无账号空闲 | 2 | 1,200.410 | 2,293 | 139.50 | 24.68 | 0.590 |

基线采样对象为隔离监督进程，无账号窗口为应用及模拟服务进程树。
不以两者的 PSS 差值推断净安装或运行增量。第一轮的 17 个完整窗口与
第二轮的 5 个完整窗口分别保存，不能合并为验收记录。两轮均未启动当时要求的 4 小时长测。
该阶段未满足旧版双机准入条件。现行规则只验当前 Go+，验收须绑定同一份候选。

结束时只中断本次本机采集器，关闭私有管道，隔离监督进程随之退出。
回读原厂服务、视频、监听、目录及挂载与本轮开始前一致。复核临时身份进程、
各存活挂载命名空间中的测试挂载、应用监听、应用目录与专属单元均为零。
视频仍在编码且帧计数递增，已关闭本轮 SSH 复用连接。未安装应用或系统包。
[预检与收尾索引](go-plus-preflight.json)保存分轮原因、流水摘要及回收结果。

#### 两小时方案的中断和第三次正式实测

[暂停记录](go-plus-paused.json)与[原始流水](go-plus-paused.jsonl)保留已完成的 9 个窗口。
暂停时尚无完整的协议结果，停止预览后资源保护退出，采集器未能在持续编码条件下复核。
后续另行核实原厂服务、隔离资源、保留配置和登录撤销，详见暂停记录。
[第三次正式流水](go-plus-attempt-03.jsonl)从基线独立重测，未合入暂停窗口。
本轮程序指纹为 `a21f74b85c3309cae926aa1b5cfd42f18955f0ac16164a608f047d23459bcc26`。
以下只汇总已完整结束的窗口，以原厂 H.264 预览为负载，不含真实厂商账号。

| 场景 | 完整窗口（个） | 时长（s） | 采样（次） | 最大间隔（s） | 最低可用（KiB） | 进程树峰值 PSS（KiB） | 推理完成（次） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 基线 | 3 | 1800.184 | 3371 | 0.613 | 190764 | 12997 | 0 |
| 无账号 | 3 | 1800.474 | 3239 | 0.650 | 164404 | 42850 | 0 |
| 授权空闲 | 3 | 1800.507 | 3243 | 0.660 | 165064 | 43754 | 0 |
| 单路 | 3 | 181.306 | 304 | 0.769 | 176056 | 63460 | 223 |
| 双路 | 3 | 181.387 | 308 | 0.730 | 175752 | 63659 | 408 |
| 四客户端 | 2 | 121.654 | 210 | 0.768 | 173420 | 63910 | 424 |

116 个用例各 30 次，3,480 个计时样本齐全，64 账号刷新中位数 4,795.285 ms、
P95 为 5,426.896 ms。双路三个窗口均见两路重叠，204 批中有 198 批观测到两路。
四客户端前两窗合计 106 批，其中 25 批达到四路。第三窗有一条流首段迟到，
未通过准入。以上游首段发送前的记录为零点，上游末段发送为 159.5113 ms，
服务读取为 286.6413 ms，独立客户端解析为 289.3209 ms，晚到 129.8096 ms。
由此可知服务读取之前已超时，尚不能单凭本条记录区分模拟上游写出、Go 宿主转换、
进程调度和应用读取的耗时。未进入 1 秒四路重叠或连续长测，不出具打包凭据。
[后续收尾复核](go-plus-attempt-03.json)确认隔离工作进程及挂载释放，程序未安装，配置保留。
原厂登出返回 200，再查账号返回 401，独立 SSH 连接已关闭。
双次资源审计和系统策略对照通过。原始比较仍单列防火墙计数差异。

#### 四客户端首段时序独立诊断

[四轮对照结果](go-plus-stream-diagnostic.json)仅供定位。每轮保留原厂 H.264 预览、独立 HTTPS 客户端、
64 个合成账号、刷新任务、面板和网页状态查询。使用同一隔离、资源和传输检查，运行功能矩阵各一次，
150 ms 四客户端每轮以负载线程运行 60 秒为目标，共三个窗口。其余负载为功能短窗口。
任一请求不满足首段、计量或终态要求即中止。本组不签发功能或者正式打包记录。

对照前的 Go 宿主最多保留 4 个空闲连接，Go 1.27.5 默认每个目标主机最多保留 2 个。
工程外对照仅调整 `http.Transport` 的 `MaxIdleConns` 为 10、`MaxIdleConnsPerHost` 为 7，
覆盖同一目标最多 4 个推理与 3 个刷新任务，继续使用原版 RelayKit v0.3.9。
超时、重定向、鉴权、单次尝试和转发协议不变。此处测量的是空闲连接复用策略，
应用仍独立限制在途调用。两份 ARMv7 程序均为 11,010,208 B，核对模块和构建参数一致。

| 轮次 | 空闲连接总数 / 单主机上限（个） | 四客户端已结束窗口（个） | 已结束窗口的请求数（次） | 达到四路的批次 / 总批次 | 首段结果（ms） |
| ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 4 / 2 | 1 | 164 | 1 / 41 | 第二窗口迟到 9.301 |
| 2 | 10 / 7 | 3 | 524 | 128 / 131 | 最小余量 38.307 |
| 3 | 4 / 2 | 0 | 0 | 无完整窗口 | 首个窗口迟到 42.293 |
| 4 | 10 / 7 | 3 | 532 | 128 / 133 | 最小余量 35.454 |

第 1、3 轮失败样本的模拟上游首段写入返回分别为 0.120、0.948 ms，
服务读取时刻为 154.624、222.271 ms，客户端观察为 170.225、226.763 ms。
每 10 ms 安排一次事件循环回调，失败样本等待期间所见最长间隔分别为 69.452 和 35.835 ms。
两次均未观察到同时段的 Python 垃圾回收停顿。第 2 轮起按连接统计首次 POST，
其间可能已有 GET，不能直接当作 TLS 握手次数。上述观测不能把全部时延归因于单一原因。

第 2 轮第二窗采样器读得 59.924 秒，未达正式 60 秒下限，不能计为正式达标窗口。
六个已结束窗口的时长依次为 61.174、59.924、60.632、60.823、60.771 和 61.120 秒。
已完成的 1,056 次首段观测保留短窗内的 172 次，仅供诊断。只看采样时长达标的五个窗口为
884 次，221 批中 213 批达到四路，最小余量仍为 35.454 ms。
[离线复算测试](../../_tools/tests/test_dashboard_product.py)核对原始失败时序、
诊断窗口、并发批数及首段余量，并确认将 59.924 秒填入正式报告会被拒绝。

两轮扩大连接池对照的六个已结束窗口内，进程树峰值 PSS 为 62,356 KiB，
最低可用内存 175,064 KiB。四轮前后原厂快照均一致。
四客户端的 1 秒重叠仅做短窗检查，未覆盖正式基线、各 30 次协议矩阵和连续两小时混合负载。
对照结果不替代准入，原版库的流式计量限制仍按[网关评估](gateway-evaluation.md)保留。

#### 连接池优化版首次正式轮次

[第四轮概览](go-plus-attempt-04.json)及[独立流水](go-plus-attempt-04.jsonl)保留全部完整窗口。
[连接池优化版](runtime-inventory.json)在同一台 Go+ 上执行原厂 H.264 负载，视频源为
2560 × 1440，报告帧率 89。预检五秒内输入增加 460 帧，编码增加 426 帧。

| 场景 | 完整窗口（个） | 采样（次） | 最大间隔（s） | 最低可用（KiB） | 进程树峰值 PSS（KiB） |
| --- | ---: | ---: | ---: | ---: | ---: |
| 基线 | 3 | 3373 | 0.610 | 194968 | 13002 |
| 无账号 | 2 | 2164 | 0.661 | 157236 | 42846 |

第三个无账号窗口内原厂进程监测触发退出，未进入协议和连续负载阶段。
中止后首次复核，触屏进程已经运行 39 秒，视频采集与网页服务进程均已运行逾 23,900 秒。
原厂两个服务均活动，系统服务重启计数均为零。原厂 kvmcomm 单元日志在触屏进程本次启动前
约 290 ms 记录一次段错误，消息未点明故障进程。不能据此认定具体故障源或关联应用。
未主动重启原厂服务或整机。双次资源审计、保留配置及同次启动的系统策略对照通过。
再查触屏进程已连续运行 128 秒，视频及原厂快照复核通过。后续正式轮次从基线独立开始。

#### 连接池优化版第二次正式轮次

[第五轮概览](go-plus-attempt-05.json)和[原始流水](go-plus-attempt-05.jsonl)独立于第四轮。
以相同运行指纹从基线重测，原厂主通道 H.264，首检五秒内视频输入增加 459 帧、编码增加 440 帧。
全部 116 组各 30 次，3,480 次观测通过逐组检查。64 个账号刷新中位数为 4,668.737 ms，
P95 为 4,988.470 ms。下表只计已结束窗口。

| 场景 | 窗口（个） | 时长（s） | 样本（次） | 最低可用（KiB） | 进程树峰值 PSS（KiB） | 完成调用（次） | 最小首段余量（ms） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 基线 | 3 | 1800.178 | 3371 | 213732 | 13010 | 0 | — |
| 无账号 | 3 | 1800.544 | 3239 | 189724 | 42826 | 0 | — |
| 授权空闲 | 3 | 1800.496 | 3239 | 189364 | 43824 | 0 | — |
| 150 ms 单路 | 3 | 181.117 | 307 | 171544 | 63305 | 235 | 51.730 |
| 150 ms 双路 | 3 | 181.229 | 318 | 171272 | 63504 | 516 | 92.221 |
| 150 ms 四客户端 | 3 | 180.672 | 302 | 170568 | 64060 | 520 | 51.527 |
| 1 秒四路 | 3 | 183.308 | 314 | 170644 | 64067 | 356 | 899.740 |

双路窗口 258 批中有 257 批观测到双路。150 ms 四客户端窗口共 130 批，
其中 126 批四路、4 批三路，未出现第三轮记录的首段迟到。
1 秒场景三个窗口均达标，89 批均见四路重叠。两小时连续混合负载最后一个完整进度点为
30 分钟、3,068 个样本，最低可用内存为 139,980 KiB，进程树峰值 PSS 为 64,872 KiB。
原厂进程保护随后触发，未收到长测结束事件。进度点不能充当完整窗口。

中止后首次核对显示触屏进程已运行 8 秒，采集与网页服务主进程均已运行超过 33,300 秒。
原厂 kvmcomm 单元在相近时段出现本次开机的第二条段错误记录，未指明失败进程。
采集器前后快照有差异，原始记录没有分项，不能事后推定具体字段。
关闭本轮预览后，独立双次审计确认没有程序、挂载和端口残留，合成配置保留，
系统策略对照通过。保留原始快照异常，不合并轮次，不签发通过报告。
后续采集仅增记预先确认的进程角色、异常类别和前后差异字段名，不保存进程编号、地址或异常原文。

#### 连接池优化版完整验收与内测包

**已验证，限本轮 Go+ 隔离合成负载。** [第六轮结果与包摘要](go-plus-attempt-06.json)
和[独立采样流水](go-plus-attempt-06.jsonl)对应[运行清单](runtime-inventory.json)的 73 个文件。
本轮从基线开始，未复用此前任何窗口。采集器仅增加中断诊断，应用与第四、五轮逐字节一致。
设备为 ARMv7、Python 3.13，原厂 H.264 主通道持续编码，视频源 2560 × 1440，
报告帧率 89。正式预检五秒内输入和编码分别增加 460 和 426 帧。
116 组各 30 次，合计 3,480 次，覆盖 12 个有向转换、4 个原生方向、独立 xAI 路径、
合成查额、大小报文、错误、断流、超时和取消。64 账号刷新中位数为 4,803.625 ms，P95 为 5,188.414 ms。

| 场景 | 窗口（个） | 时长（s） | 样本（次） | 最低可用（KiB） | 进程树峰值 PSS（KiB） | 调用（次） | 首段最小余量（ms） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 基线 | 3 | 1800.158 | 3372 | 216652 | 13020 | 0 | — |
| 无账号 | 3 | 1800.519 | 3238 | 190012 | 42646 | 0 | — |
| 授权空闲 | 3 | 1800.436 | 3232 | 189960 | 44056 | 0 | — |
| 150 ms 单路 | 3 | 180.558 | 306 | 170540 | 63777 | 238 | 55.330 |
| 150 ms 双路 | 3 | 182.352 | 307 | 169848 | 63788 | 378 | 14.621 |
| 150 ms 四客户端 | 3 | 182.629 | 304 | 169688 | 64244 | 528 | 27.096 |
| 1 秒四路重叠 | 3 | 181.943 | 311 | 170464 | 64254 | 356 | 911.872 |
| 连续混合负载 | 1 | 7201.004 | 12288 | 169332 | 65060 | 4187 | 39.745 |

22 个完整窗口共 13,329.599 秒、23,358 个样本，另计矩阵、准备及回收时间。
各窗口均无记录错误。150 ms 双客户端共有 189 批，186 批达到两路，三个窗口都测到双路。
四客户端 132 批中，1 批达到两路、2 批达到三路、129 批达到四路。
1 秒四路重叠测试三轮各完成 30、30、29 批，均观测到四路同时处理。
最小余量为模拟厂商发送末段与独立客户端解析首个有效内容的时间差，所有样本均为正。
完成一个请求后等候下一条请求行时发生的 57 次空闲断开单列，传输中错误不适用该分类。

连续混合负载为单路流式推理、4 个账号刷新及触屏与网页状态查询并行，每批后等 1 秒。
连续运行 7,201.004 秒，4,187 次调用均有首段时序，记录 12,288 个样本及 121 个分钟点，
最大采样间隔 0.751 秒。被测进程树含同机模拟上游、网关与独立客户端，
CPU 2,010.37 秒，折合单核平均 27.92%，RSS 峰值 79,572 KiB，PSS 峰值 65,060 KiB。
首末分钟点 PSS 分别为 63,978 和 63,846 KiB。最低系统可用内存为 169,332 KiB。
本轮原厂进程与编码保护持续有效，未发现新增段错误。该结果不保证长期无泄漏或原厂问题已消失。

设备验证结束后原厂快照匹配。关闭本轮预览、登出返回 200，随后账号查询返回 401。
关闭本次 SSH 连接并清除本轮地址与主机信任临时文件。应用未安装，合成配置保留。
双次审计未见应用进程、监听、挂载或隔离残留。原始比较中仅防火墙计数变化，系统策略对照通过。

[构建器](../../_tools/build_ai_dashboard.py)仅使用该轮独立的工程外正式报告生成
`dist/ai-dashboard-1.0.0.zip`，压缩 4,997,302 B，展开 13,345,498 B。
ZIP SHA-256 为 `b15a9db1a755f9c85ff9ee5cc0b83116f73a0a0d1db63fe13c2be1da0aeeb129`。
二次复建逐字节一致，解包核对 73 项内容、模式、CRC 和元数据。首次解包启动检查时，
测试包装器依赖被子进程清除的环境变量，未能就绪。改为在临时包装器中指定本机模拟器与解包宿主后，
同一份 ZIP 通过原生自检、启动、等待首次使用、HTTPS 匿名拒绝及退出。
本机测试只模拟 ARMv7 宿主。此次未在原厂 Apps 安装新 ZIP，早期临装记录按各自清单保留。
完整验收报告仅在工程外用于复建，仓库内的脱敏汇总及流水不授予打包权限。

### 当前版本的短时验证

#### 连接池优化版

已按确认的方案调整[自研宿主](../../ai-dashboard/native/main.go)的空闲连接池。
所有上游共保留至多 10 个空闲连接，单主机至多 7 个，空闲 30 秒回收。
同一主机可同时承接 4 个推理和 3 个刷新任务，其余空闲连接可用于其他上游。
这些参数控制可复用的连接数，在途调用、授权范围、重定向拒绝、预算预占和一次上游尝试规则不变。
[原生测试](../../ai-dashboard/native/relay_test.go)核对连接池参数、过期时间及重定向行为。

[本版运行清单](runtime-inventory.json)共 73 项，展开 13,345,498 B。
运行指纹 `179acdafa1999b0d1fdf674f8cb70222d560452cc5c5c03c0700a4562d39f341`。
与[前版清单](runtime-before-pool.json)逐项核对，仅 ARMv7 宿主内容有变化。
Go 1.27.5 复建后与前述独立诊断的连接池对照版逐字节一致，
SHA-256 为 `45dff6b4fa05c053b787a2c6e88a6668810a47db78f69c5e14bf9b290c235b6c`。
原版 RelayKit v0.3.9 及其余锁定模块未变。诊断轮次不计入本版实机准入。

[第七版协议和浏览器样本](protocol-v7.json)使用同一版业务代码和合成上游。
各架构单独执行 143 组宿主检查、106 组 HTTPS 检查，各 30 次，另外各测 116 组混合短测一次。
HTTPS 计时含握手和设备服务，首段取客户端解析出首个生成内容的时刻。
模拟环境仅在 QEMU 中运行 ARMv7 宿主，其余进程仍在开发机。两架构均无协议断言失败。
桌面和窄屏浏览器各运行 30 轮，未连接真实厂商。

| 架构 | 宿主检查（次） | HTTPS 检查（次） | 流式首段 P50 / P95 / 最大（ms） | 64 账号刷新（ms） |
| --- | ---: | ---: | ---: | ---: |
| AMD64 | 4290 | 3180 | 3.411 / 4.678 / 6.271 | 94.779 |
| ARMv7 模拟 | 4290 | 3180 | 5.164 / 7.476 / 12.685 | 116.686 |

#### 保留配置恢复及并发预占修复版

[连接池调整前清单](runtime-before-pool.json)共 73 项、13,345,498 B，运行指纹为
`a21f74b85c3309cae926aa1b5cfd42f18955f0ac16164a608f047d23459bcc26`。
[协议及页面样本](protocol-v6.json)沿用同一原生宿主的双架构各 4,290 次协议对照。
从本版白名单重新展开两份站点，分别验证 3,180 次 HTTPS、116 组短测。
首段 P95 分别为 4.365、8.355 ms，64 账号单批刷新分别为 104.757、253.313 ms。
桌面与窄屏各 30 轮。应用 144 项测试通过。

[未通过的现场轮次](incomplete-field.json)按独立清单保留。第 2、4、5 轮至少一个双路窗口
只观测到一个上游请求在处理。第 3 轮在混合负载末端被拒绝，旧工具未区分模拟服务异常和历史缺口，
不补填原因。后续按固定类别记录两者。客户端在同步前构造完整请求头，
仍在握手前开始计时。第 6 轮装前通过，保留配置重装后主服务反复退出，
已停服并移除该轮程序。第 7 轮修复恢复流程后，应用无自动重启，安装回读短测 18 个窗口均完成，
但末尾模拟上游报告一次处理异常、历史缺口为零。该轮未判通过。后续继续记录失败阶段。
各负载窗口计实际发送、上游重叠和客户端收到有效生成内容的时刻。
不重试窗口内请求，不以另一轮替代失败项。

#### 端口模板修复版

[模板修复清单](runtime-slice.json)的 73 项共 13,342,644 B，
SHA-256 为 `58ddb2281ed6b1f29998e59c4bc5a8665b5e93bf50b594f110ec59d3dca709f8`。
逐项对照上轮，只有安装脚本变化。两架构原生程序不变，复核各 4,290 次协议结果，
并从新清单重新展开 Python 站点，各跑 3,180 次 HTTPS 及 116 组混合短测。
[分架构数据及浏览器记录](protocol-v5.json)按原有计时范围复算。流式首段 P95
分别为 7.540 和 9.331 ms，64 账号刷新单次分别为 138.006 和 331.122 ms。
测试使用合成账户，运行清单与实机出包资格分别核验。

#### 端口模板修复前的开发机回归

**已验证，限开发机和 ARMv7 模拟。** 端口模板修复前的[运行清单](runtime-before-slice.json)共 73 项、13,342,382 B。
SHA-256 为 `96be6302518f13fb110e4f82dfbb5822c144d855b3c1657d3c639483087336a6`。
Go 1.27.5 重建 ARMv7 宿主逐字节一致。内置价目预算覆盖 164 个模型。
[协议原始样本](protocol-v4.json)由双架构独立容器在回环合成厂商环境采集。
各 143 组协议和 106 组 HTTPS 用例分别执行 30 次，另跑 116 组各 1 次。
143 组中有 510 次按契约在上游发送前拒绝不支持的历史引用。流式首段以客户端读到生成内容为准。
QEMU 仅模拟原生进程，表中包含隔离测试开销，不外推实机性能。

| 架构 | 协议采样（次） | HTTPS 采样（次） | 普通响应 P95（ms） | 流式首段 P95（ms） | 流式完整 P95（ms） | 64 账号刷新一次（ms） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| AMD64 | 4,290 | 3,180 | 8.275 | 4.640 | 8.961 | 114.801 |
| ARMv7 模拟 | 4,290 | 3,180 | 11.120 | 8.051 | 13.458 | 253.965 |

[本机网页回归](../../ai-dashboard/tests/browser.py)在 1,280 和 390 CSS px 各跑 30 轮。
从页面打开、提交至回读、重载至回读三个起点分别计算 P95，桌面为 52.526、118.279、53.629 ms，
窄屏为 53.117、114.232、71.950 ms。另验两份 CSV 下载和原厂会话失效。
[权限回归](../../ai-dashboard/tests/test_access.py)用 513 个桶核对续页、并发追加、权限变化、留存清除及完整导出。
[实机启动和运行采样](startup-go-plus.json)按清单与编码负载分列，不能替代出包验收。

#### 多账号初版短时验证

**已验证，限本机及合成输入。** 多账号版本共 72 项运行文件、13,249,985 B。
本地读取白名单并校验锁定资产，未重建原生程序。路径、模式、长度及内容摘要合并后的 SHA-256 为
`a7e65eaf454fb442d0e9329cfd99edd9a38198908ab6d4bdd86e2862f8b56f6a`。
[业务回归](../../ai-dashboard/tests/test_accounts.py)验证 1、8、32、64 条路由整批选择、授权与失败回滚，
以及同一供应商多账号、64 个模型、凭据复用和同名重建。触屏在四向分别复核新增成员的未选中初态、授权和批量复核。
[订阅测试](../../ai-dashboard/tests/test_subscription_flow.py)逐家注入两个合成身份及多个模型，验证目标凭据、窗口失效与重启恢复。

| Chromium 宽度 (CSS px) | 轮数 | 打开 P50 / P95 / 最大 (ms) | 提交至回读 P50 / P95 / 最大 (ms) | 重载至回读 P50 / P95 / 最大 (ms) |
| ---: | ---: | ---: | ---: | ---: |
| 1280 | 30 | 38.214 / 41.733 / 45.620 | 100.255 / 117.132 / 117.403 | 39.571 / 51.735 / 54.063 |
| 390 | 30 | 38.995 / 44.237 / 49.175 | 101.066 / 116.917 / 117.344 | 37.849 / 43.066 / 56.281 |

[浏览器业务回归](../../ai-dashboard/tests/browser.py)用回环 HTTPS、临时证书和模拟原厂登录，[分宽度的原始样本](accounts-browser.json)保留运行清单摘要及各 30 轮相对耗时。
每轮依次记录页面打开、后台开关确认至回读、重载至回读。P95 取从小到大第 29 项，P50 取中间两项平均值。
两种布局另跑一次模型增删、批量锁定、授权加入及单条自动首选，复核 320、375 CSS px 下弹框边界。
各轮断言通过。计时不含真实上游和硬件触摸。缺少固定 Go 工具链、匹配 QEMU 及本机构建的宿主，
未重新执行两种架构的原生协议矩阵，未测实机 CPU、内存和长测。本版不继承以下历史结果。

#### 多账号改造前的第三版协议样本

**已验证，限本机和 ARMv7 用户态模拟。** [第三版协议和浏览器样本](protocol-v3.json)由
[复算工具](../../_tools/ai_gateway/host_report.py)核对。运行白名单 69 项、13,172,367 B，
其中 ARMv7 宿主 10,944,672 B，未生成安装包。文件路径、安装模式、长度及内容摘要合并后的 SHA-256 为
`3b4de01d1edfa2fd1ad4105998f2f4e48c44a36e01da6162019137ed6b173d30`。
Go 1.27.5、CGO 关闭，AMD64 原生和 ARMv7/QEMU 使用同一锁定模块集合。
开发机构建与 CPU 竞争会影响时间。两种架构在同一开发机的独立容器中执行，回环模拟上游，禁用外部网络。
下表为应用 HTTPS 入口到合成上游的端到端时间，包含本机连接、数据转换和回读，不含真人操作或真实厂商时间。

| 架构 | 宿主用例数 | HTTPS 用例数 | 首段 P50 / P95 / 最大 (ms) | 流式总时长 P95 (ms) | 普通总时长 P95 / 最大 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| AMD64 | 4,290 | 3,180 | 3.548 / 4.867 / 6.427 | 9.645 | 8.159 / 13.323 |
| ARMv7/QEMU | 4,290 | 3,180 | 5.370 / 8.288 / 10.983 | 13.785 | 11.375 / 164.981 |

每架构宿主 143 组各 30 次，包含预期发送前拒绝 510 次。HTTPS 入口 106 组各 30 次，
含 17 条实际路径、普通和流式文本、工具历史和结果、内嵌图片，以及两档报文的直连和转发对照。
每种架构的首段分位数取 1,530 次流式模型请求。逐次比对目标、请求次数、原事件和下游读数，未出现断言失败。
模型主动发起工具调用另由 [Go 用例](../../ai-dashboard/native/feature_test.go)逐格式检查调用标识、
分片参数、并行工具和异常结束。另用单轮合成短检覆盖每架构 116 组，含 4、12、33、64 账号刷新及异常。
短检和长测分开，短检不进入持续负载阶段。`shortChecks` 独立保留短检数据。
下表为每档一次的合成查询，计时从客户端发起刷新到逐项轮询完成，含调度等待和本地写入。
实际厂商响应时间、计费与限流均未计入，不能据单样本估算尾延迟。

| 环境 | 4 账号 (ms) | 12 账号 (ms) | 33 账号 (ms) | 64 账号 (ms) |
| --- | ---: | ---: | ---: | ---: |
| AMD64 | 11.762 | 22.563 | 52.335 | 104.296 |
| ARMv7/QEMU | 11.374 | 44.163 | 84.636 | 180.108 |

| 管理网页宽度 (CSS px) | 轮数 | 打开 P50 / P95 / 最大 (ms) | 确认至回读 P50 / P95 / 最大 (ms) | 刷新至回读 P50 / P95 / 最大 (ms) |
| ---: | ---: | ---: | ---: | ---: |
| 1,280 | 30 | 44.837 / 54.710 / 57.821 | 100.693 / 203.136 / 831.283 | 43.007 / 57.665 / 59.391 |
| 390 | 30 | 46.133 / 56.742 / 454.265 | 100.799 / 117.554 / 203.819 | 47.544 / 89.750 / 90.262 |

[浏览器测试](../../ai-dashboard/tests/browser.py)在 Chromium 中打开总览，切换后台偏好，从点击动态码确认到按钮状态改变，
再重载至运行偏好可见。使用实际 Tornado 处理器、模拟原厂身份和临时证书。桌面和窄屏分别核验改名、授权、
凭据轮换、价格、待核账、跨端冲突及会话过期。窄屏授权操作按记录纵向排列，
在 320、375 和 390 CSS px 复核轮换及撤销按钮完全可见。浏览器与协议回归在同一开发机并行，
保留了高延迟样本，尚未单独定位峰值原因。页面控制与测试数据不作为真实厂商验收材料。

本轮未执行长时间压力或耐久测试，未复测原厂编码共存、RSS、PSS、设备 CPU、真实安装增量或实体触摸。
以下旧版结果保留各自原始口径。新清单不能继承旧设备报告，短时数据不能换算设备吞吐或长测结论。

### 本机与浏览器性能实测

#### 扩展协议与启动回归

[第二版合成样本](protocol-v2.json)仅含开发机、模拟架构及浏览器数据。
Go 1.27.5、Python 3.12、Tornado 6.6.2、cryptography 41.0.7。
AMD64 与 ARMv7/QEMU 各按 143 组各 30 次核对 4,290 次宿主输入，
其中服务端历史引用 510 次应提前拒绝。17 条路径含 12 向转换、4 个原生方向和独立 xAI。
各路径分别核对普通与流式文本、函数声明及结果历史、内嵌图片，另测计量细项及故障。
[工具输出夹具](../../ai-dashboard/native/feature_test.go)另外核对模型返回的函数调用及流式参数。
每架构再经 HTTPS 验证 106 组各 30 次，共 3,180 次。桌面及窄屏各 30 轮，
另核对预算单位、默认统计权限和路由组筛选。实验使用隔离合成价目、账号和证书，
无真实厂商声明。旧版冷启动和资源数据仅作历史参考。
[正式模块测试](../../ai-dashboard/tests/test_service.py)从未压缩白名单运行服务，
模拟设备辅助接口，实测启动、TLS、触屏连接及离开收尾。
[策略回归](../../ai-dashboard/tests/test_policy.py)覆盖并发预占、跨月、失败审计、迁移及权限。

本次 HTTP 计时从客户端开始连接至首个生成内容或完整响应，包含本机合成上游。
下表单位均为毫秒。每个架构有 17 条路径，每条 3 种能力、每种 30 个流式样本，
共 1,530 个首段观测。工具场景提交合成的历史调用与结果，输出为分段文本。
模型发起函数调用的独立单测不计入首段耗时。

| 本机环境 | 首段 P50 | 首段 P95 | 首段最大 | 完整流 P95 | 普通响应 P95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| AMD64 | 3.507 | 4.919 | 6.114 | 8.011 | 6.742 |
| ARMv7/QEMU | 5.605 | 8.275 | 11.277 | 12.939 | 11.491 |

两套环境各完成 116 组合成混合冒烟检查，每组一次，时长缩短，仅用于验证负载工具。
本机结果不代表原厂主通道连续编码时的首段时序。两次旧版中断均保留，
该版没有新的实机通过记录，当时未获得内测或正式交付资格。

#### 初版历史性能基线

[本机原始样本](performance-local.json)可使用[独立复算器](../../_tools/ai_gateway/host_report.py)检查。这组记录独立于历史 CLIProxyAPI 与设备采样。开发机 Ubuntu 24.04、Python 3.12、
Tornado 6.4.2、cryptography 41.0.7，Go 1.27.5 静态构建，禁用 CGO。
两条路径分别使用本机 AMD64 程序和 QEMU 8.2.2 用户态 Cortex-A15 模拟 ARMv7。
第二条路径只模拟 Go 进程，Python 服务和模拟厂商仍在本机运行。使用只读容器、
降权身份、隔离回环、临时证书和每轮新建的合成账号。没有真实推理、付费或设备登录。

#### 协议、计量与故障

- [宿主输入](../../ai-dashboard/native/convert.go)通过公开选项设置 Messages 缺省 Token 上限。
  转换前后按角色、顺序、文本逐轮核对。高级能力只开放通过验证的组合。
- [流处理](../../ai-dashboard/native/relay.go)先保留原始计量，按事件转换内容，
  暂存终态直到确认服务商结束、传输完整和计量一致。可用时核对原库的累计状态。
  按客户端契约输出计量，不发送内部计费结构。缓存和推理子项不重复相加。
- [两组反例](../../ai-dashboard/native/relay_test.go)分别核对原始输入、原库累计状态、
  Gemini 客户端末事件和归一化结果。原样例为输入 4、输出 2、合计 6，
  独立 HTTP 样例为输入 13、输出 7、合计 20。原始快照保持原样。
- 每个架构 [108 组](../../_tools/ai_gateway/host_lab.py)，每组 30 次，合计 3,240 次。
  17 种路径各有普通和流式，含四种原生、12 个方向及独立 xAI Responses。
  另按每条路径检查工具、内嵌图片、缓存与推理、服务端历史引用。1,230 次在发送前正确拒绝，
  其余 2,010 次恰好一次上游尝试。401、403、429、503、传输中断和提前 EOF
  各 30 次。全部符合断言，正确拒绝不计作支持该功能。
- 首轮冒烟发现私有 HTTP 的 Host 头设置不正确，修正试验连接后，另发现
  Messages 的缺省输出上限和 Gemini 到 Chat 的助手角色问题。宿主现已通过公开选项
  与客户端事件序列化修正。上游源码、预期数据与独立客户端判据均未放宽。

#### 管理入口与首段耗时

[完整调用试验](../../_tools/ai_gateway/product_lab.py)每种设置 1,140 次，
其中普通和流式各 510 次，另有两个报文尺寸的直连与转发对照各 30 次。
每种设置经设备服务 1,080 次，直连模拟厂商 60 次。检查客户端内容、状态、增量、目标、尝试数及经服务请求的 SQLite 账本。
从合成客户端发起 HTTPS 连接前计到收到第一段有效文本或完整结束。
包含调用授权、Unix 套接字、编码、转发和读取响应，不包含真实推理时间。

| 架构与条件 | 普通总耗时 P50 / P95 ms | 流式首段 P50 / P95 ms | 流式总耗时 P50 / P95 ms | 失败数 |
| --- | ---: | ---: | ---: | ---: |
| AMD64 默认 TCP | 3.819 / 4.631 | 42.120 / 43.167 | 44.517 / 45.855 | 0 |
| AMD64 流式立即发送 | 3.804 / 4.819 | 2.642 / 3.536 | 4.293 / 5.470 | 0 |
| ARMv7 模拟默认 TCP | 5.539 / 8.024 | 42.178 / 43.306 | 45.561 / 47.405 | 0 |
| ARMv7 模拟流式立即发送 | 5.425 / 7.256 | 4.162 / 5.524 | 6.793 / 9.007 | 0 |

只在流式请求启用 Tornado 的 [set_nodelay](https://www.tornadoweb.org/en/stable/iostream.html#tornado.iostream.BaseIOStream.set_nodelay)。
对照组关闭本应用的该项处理。模拟厂商在发出首段后等待客户端观测，防止整段缓冲通过检查。
本机测试按条件先后执行，不能把差值直接折算为云端加速收益。

| 架构 | 请求大小 KiB | HTTPS 直连 P50 / P95 ms | 设备服务路径 P50 / P95 ms |
| --- | ---: | ---: | ---: |
| AMD64 | 4 | 1.745 / 1.876 | 4.164 / 5.315 |
| AMD64 | 64 | 2.479 / 2.612 | 5.232 / 6.512 |
| ARMv7 模拟 | 4 | 1.794 / 2.084 | 5.705 / 7.092 |
| ARMv7 模拟 | 64 | 2.140 / 2.478 | 12.931 / 17.126 |

#### 原生进程冷启动及资源

[资源测量](../../_tools/ai_gateway/host_resources.py)从启动进程到私有套接字可连接。
每组独立启动 10 次，AMD64 中位数 23.396 ms，P95 为 25.958 ms。
ARMv7 模拟中位数 273.719 ms，P95 为 276.304 ms。修正前 ARMv7 两批分别在第 6 次、
第 2 次就绪后停服时中止。第二次复现时进程收到 SIGTERM，遗留套接字。
现已在监听前注册退出处理，私有服务额外执行就绪请求。原失败不合入后续 10 次成功样本。

下表只统计独立宿主进程，模拟环境包含 QEMU。CPU 以单核 100% 计，各轮按 CPU 时钟增量
除以实际时长，列三轮中位数。RSS、PSS 为观测峰值。空闲每秒采样，并发每 500 ms 采样。
两种架构和负载分属不同容器，在同一开发机并行运行。并发场景由模拟厂商将首段和后续内容
间隔约 150 ms。计时从私有客户端发起调用到第一段有效文本，不包含管理网页和外层 HTTPS。

| 架构 | 并发 | 轮次 × 秒 | 完成数 | CPU % | 峰值 RSS KiB | 峰值 PSS KiB | 首段 P95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| AMD64 | 0 | 3 × 600 | 0 | 0.002 | 17,620 | 17,612 | 不适用 |
| AMD64 | 1 | 3 × 60 | 1,193 | 0.617 | 23,100 | 18,544 | 1.025 |
| AMD64 | 2 | 3 × 60 | 2,382 | 0.967 | 23,184 | 18,568 | 1.325 |
| AMD64 | 4 | 3 × 60 | 4,764 | 1.750 | 24,196 | 19,582 | 1.425 |
| ARMv7 模拟 | 0 | 3 × 600 | 0 | 0.007 | 39,812 | 39,524 | 不适用 |
| ARMv7 模拟 | 1 | 3 × 60 | 1,175 | 3.250 | 54,488 | 48,672 | 3.853 |
| ARMv7 模拟 | 2 | 3 × 60 | 2,352 | 5.217 | 54,520 | 48,672 | 3.721 |
| ARMv7 模拟 | 4 | 3 × 60 | 4,704 | 10.233 | 55,132 | 49,284 | 3.774 |

每架构空闲 1,803 个样本，压力 1,089 个样本。最终各轮未缺样、无失败。
为单独核对吞吐，按并发流实际完成的请求数统计，不以设定并发数代替成功数。
`runs` 按架构保存 core、http、standard、start、idle、load。
资源行依次为相对毫秒、累计 CPU 时钟、RSS KiB、PSS KiB 和临时文件分配字节。
http 与 standard 每次保留总耗时和首段耗时，单位毫秒。分位统计为中位数、
最近秩 P95、最大值。原版历史记录继续按原方法复算。

#### 浏览器与配置冲突

[浏览器试验](../../ai-dashboard/tests/browser.py)使用临时数据目录和本机 HTTPS 服务，
仅在测试进程替换原厂身份检查，测试浏览器只额外信任当次测试证书公钥。
每种视口 30 轮。打开计到总览可见，写入从确认动态码计到界面读回新后台开关，
重新载入计到恢复该值。时间包含自动化操作与画面呈现。分别验证旧修订拒绝、草稿保留、
会话撤销和重新登录提示。真实原厂校验、硬件触摸和设备端浏览器资源仍待验。

| 视口宽度 px | 打开 P50 / P95 ms | 保存回读 P50 / P95 ms | 重载 P50 / P95 ms | 失败数 |
| ---: | ---: | ---: | ---: | ---: |
| 1280 | 28.565 / 38.183 | 101.788 / 115.444 | 29.300 / 32.686 | 0 |
| 390 | 29.672 / 48.061 | 101.547 / 115.596 | 31.228 / 39.635 | 0 |

### 冷启动计时与验证

#### 端口模板版运行与启动计时

[修复版原始采样](startup-go-plus.json)标为 `slice`。沿用下文的独立隔离入口、
四阶段、同机视频负载与资源保护。各入口每组一次，网页仅计匿名检查。
首次、重开、自启均未达到三阶段预算。关闭编码时热重连满足隔离时限，开启时超标。
每组另有三轮只读查询，均为 10 Hz、每轮 600 次，缺失的内核写盘量仍留空。

| 主编码 | 核心、网页、必检、业务（s） | 入口 | 进程树峰值 PSS（KiB） | 点击至刷新（ms） |
| --- | --- | --- | ---: | ---: |
| 关闭 | 4.3764 / 14.7338 / 13.7341 / 14.7442 | 首次 | 40360 | 36.398 |
| 关闭 | 4.5068 / 8.0675 / 6.2056 / 8.0806 | 重开 | 37843 | 85.292 |
| 关闭 | 3.3960 / 7.6864 / 5.5969 / 7.6971 | 模拟自启 | 38000 | 无点击 |
| 关闭 | 1.9462 / 0.1016 / 0.0478 / 1.9573 | 热重连 | 未单列 | 45.692 |
| 开启 | 6.5289 / 20.5672 / 18.4043 / 20.5902 | 首次 | 40412 | 117.119 |
| 开启 | 7.2553 / 16.6816 / 12.8088 / 16.7103 | 重开 | 38513 | 87.342 |
| 开启 | 6.3068 / 21.1116 / 11.6488 / 21.1400 | 模拟自启 | 38425 | 无点击 |
| 开启 | 3.4097 / 0.1358 / 0.0576 / 3.4361 | 热重连 | 未单列 | 75.199 |

| 主编码 | 查询时长（s） | 单次 CPU（μs） | 单次 P95（μs） | 峰值 PSS（KiB） | 峰值 RSS（KiB） |
| --- | ---: | ---: | ---: | ---: | ---: |
| 关闭 | 60.005 | 238.01 | 296.371 | 24313 | 30416 |
| 关闭 | 60.006 | 242.431 | 301.332 | 24313 | 30416 |
| 关闭 | 60.006 | 237.919 | 295.499 | 24313 | 30416 |
| 开启 | 60.003 | 311.054 | 1062.918 | 24316 | 30416 |
| 开启 | 60.004 | 343.239 | 649.376 | 24313 | 30416 |
| 开启 | 60.005 | 353.487 | 946.835 | 24313 | 30416 |

#### 端口模板修复前的 Go+ 启动对照

[实测数据](startup-go-plus.json)以 `beforeSlice` 标出[原清单](runtime-before-slice.json)。
Go+、ARMv7、Python 3.13，视频源 2560 × 1440，主通道 H.264。每格一次隔离样本。
计时包含创建解释器、SDK 合成设置点击、真实服务、HTTPS 匿名拒绝和业务回读，
模拟原厂辅助接口与开机入口，不含实体触摸、真实登录和原厂调度。
网页和必检共同受第二阶段时限约束。热重连核对原服务实例，不重复计入原来的冷启动。

| 编码 | 入口 | 核心（s） | 网页（s） | 必检（s） | 业务（s） | 进程树峰值 PSS（KiB） |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 关闭 | 首次 | 4.0746 | 11.8320 | 10.3848 | 11.8441 | 40204 |
| 关闭 | 重开 | 4.1085 | 7.8500 | 5.9562 | 7.8629 | 38421 |
| 关闭 | 模拟自启 | 3.0388 | 7.8721 | 5.4799 | 7.8837 | 38793 |
| 关闭 | 热重连 | 2.0287 | 0.1149 | 0.0443 | 2.0374 | 未单列 |
| 开启 | 首次 | 7.3105 | 19.1187 | 16.0692 | 19.1447 | 39836 |
| 开启 | 重开 | 7.2581 | 16.1908 | 12.6265 | 16.2068 | 38689 |
| 开启 | 模拟自启 | 4.4217 | 18.6862 | 10.6926 | 18.7080 | 38828 |
| 开启 | 热重连 | 3.2515 | 0.1177 | 0.0442 | 3.2725 | 未单列 |

本轮启动专项未通过。编码关闭的旧版 `initial-off` 首次业务就绪为 54.3008 秒，
重开为 8.6917 秒。中间版 `third-off` 首次为 9.4809 秒，同组重开仍超时。
本轮首次业务就绪两种负载均在 20 秒内，但管理网页超时，热重连均超过 2 秒核心时限。
脚本已排除面板误载服务夹具的开销，不能把跨轮差值全部归因于应用优化。
编码关闭组采样 171 次、可用内存最低 187,668 KiB，开启组采样 325 次、最低 185,960 KiB。
两组输入均无丢帧。热重连未单列 PSS，开机使用等待首次使用状态。后续需重测登录至真实状态响应。

另用已授权的两个合成路由组，在每秒 10 次只读查询下测三轮各 60 秒。
每轮 600 次，不含初始配置和数据准备。CPU 为进程时间除以调用次数，P95 取第 570 个有序样本。
PSS 每秒采样，RSS 为系统返回的进程峰值。旧测试在读取设备缺失的进程 I/O 文件时中断，
保留 `usage-off` 失败轮。现将该计数留空，未取得物理写盘量。

| 主编码 | 轮次 | 时长（s） | CPU（μs/次） | P95（μs） | 峰值 PSS（KiB） | 峰值 RSS（KiB） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 关闭 | 1 | 60.007 | 241.712 | 792.001 | 24417 | 30504 |
| 关闭 | 2 | 60.009 | 219.366 | 273.0 | 24422 | 30504 |
| 关闭 | 3 | 60.003 | 236.312 | 296.208 | 24417 | 30504 |
| 开启 | 1 | 60.004 | 318.147 | 1021.625 | 24417 | 30504 |
| 开启 | 2 | 60.006 | 340.832 | 639.709 | 24421 | 30504 |
| 开启 | 3 | 60.008 | 337.189 | 755.667 | 24417 | 30504 |

复现时使用同一清单，分别保持主通道停止和持续编码，运行以下命令。
每次使用独立设备连接参数，输出仅留相对时间、分类和数量。

```sh
python3 -B -m _tools.startup_isolated ai-dashboard --video "$VIDEO" \
  --target "$PLUS_TARGET" --socket "$PLUS_SOCKET"
python3 -B -m _tools.startup_isolated ai-dashboard --video "$VIDEO" --runtime \
  --target "$PLUS_TARGET" --socket "$PLUS_SOCKET"
```

#### 早期启动验证

**开发中。** 以[分阶段目标](../_shared.md#分阶段冷启动)和[本轮对照](../runtime-performance.md)为准。
首装或升级后首次运行按冷启动计时，其后区分自启、停服重开和热重连。
**仅在全程未开视频流时考核启动时限。** 开流仍验协议、并发、流式首段和恢复。原厂视频负载及独立长测分别核对。
本轮结果按[候选摘要](../release-readiness.md#性能结果)单列，旧包实测保留原判定。
下列旧包结果采用当时的完整自检及时间要求，未测独立业务就绪终点。

仅用 Go+ 隔离命名空间、合成授权和回环网络测当前 ARM 清单。视频关闭首次三阶段
分别为 2.28、6.47、13.79 秒。重启命中两项，网页 4.37 秒，已超过 3 秒。
持续编码下两次自检均超时。未实装，未执行长测，正式构建门槛不变。
[分组记录与复现方法](../startup-field.md)保留各制品、视频负载、样本量、超时和实测边界。
早期功能记录只覆盖当时的版本和项目。

## 12 隐私、测试与发布验收

**开发中**　当前运行清单已生成独立本地候选。真实厂商与正式发布条件待验。

**电脑会话版临装短测。** 运行清单 `741cf133f92914b5` 的 74 项通过原厂回读。独立临装前和回读后分别执行
116 组用例及 18 个原厂 H.264 负载短窗口，均未报告功能失败。最低可用内存分别为 176,412 KiB 与 149,044 KiB。
初次浏览器交接在上传前中断，另一次入口检查遇到未分类的运行异常。两次均保留为中断证据，
不计入成功轮次。隔离脚本对入口退出、初始等待、首用、匿名拒绝及停止异常只上报固定类别。
本轮未启动保留账号的正式服务，未做长测。详见[本轮验收](../release-readiness.md#ai-dashboard)。


**卸载回归。** [本机面板与隔离验证](../_shared.md#六应用卸载回归)覆盖保留、清配置、
入口消失和同名重装。虚拟机仅验证合成服务和恢复步骤。本轮在设备隔离目录运行新构建，未安装新包。
核对中继进程、外部监听、调用历史和授权边界。本轮仅声明 Go+，设备验证与本地打包分离。
按[只读审计](../_shared.md#只读卸载审计)分别判定移除、保留数据和系统差异。

### 本轮 Go+ 候选核验

**已验证（开发机），Go+ 实装待验。** 本地 ZIP 摘要前 16 位为 `78d45dc2640f7598`。
[发布表](../release-readiness.md#ai-dashboard)按当前制品记录缺失项。历史成绩只认原包。
[执行性能](../release-readiness.md#性能结果)单列本机操作、指纹计算、启动与强制复检。

构建只核对锁定的原生宿主、共享代码和资源。使用[独立负载采集](../../_tools/ai_dashboard_product.py)
验证 [Go+ 各分项](#正式应用的单机打包条件)。认证网页只为明确支持的客户端发起连接，
拒绝将受限客户端隐式作为 Codex。查量跨越换号时关闭连接。两种架构的协议和 HTTP 回归、解包启动与回收均属开发机证据。
按[对应源码准备](#转发宿主对应源码)复建 ARMv7 程序。真实四家订阅、开发者权限、原厂实装以及视频负载待验。

### 转发宿主对应源码

[源码准备工具](../../_tools/dashboard_source.py)将宿主、锁定模块、原版声明及构建说明放在工程外独立归档。
临时空缓存仅使用归档中的本地模块源重建，字节须匹配 ZIP 中的宿主。应用 ZIP 不含 SDK、测试或构建缓存。
分发时同时提供对应源码和获取说明并核对许可覆盖范围。本轮未公开上传。

```sh
python3 -B -m _tools.dashboard_source --output "$RELAY_SOURCE_ZIP"
```

### 验收范围与证据

| 验收对象 | 可判定通过的行为 | 当前证据 |
| --- | --- | --- |
| 文档 | 十二章、进度矩阵和六项业务同名同序。来源可定位，未验证能力有原因 | 专属规范、评估表、静态示意及本章复核命令 |
| 设备独立 | 浏览器关闭、无外置网关及采集程序，后台开启，设备仍可完成授权范围内的刷新、续期和调用 | 待当前机型验证 |
| 账号与权限 | 同名不同工作区隔离。取消、过期、撤销、删除均不误用旧授权，无法查询时不给假零 | 待厂商与设备验证 |
| 用量 | 共享额度不重复计数，窗口重置有证据。迟到结果不覆盖新值，官方账单、估价和本机观测可区分 | 第 03 章合成算例及 [RelayKit 计量反例](gateway-evaluation.md#流式计量为何未通过)，宿主合成反例已通过 |
| 外部调用 | 逐个入口验证普通、流式、工具、多模态，失败或中断不会被记为完成 | [CLIProxyAPI 端到端矩阵](gateway-evaluation.md#协议与计量)与 [RelayKit 库级路径](gateway-evaluation.md#四种协议的转换路径)分列，应用Go+ 待验 |
| 路由 | 锁定不漂移，组外不可达，授权范围不扩大，不自动转付费或重放在途结果 | 本机已验证限流冷却、隔离和单次尝试，实机待验 |
| 完整管理 | 授权管理员可维护账号和策略，普通调用及只读程序不能改配。敏感确认过期或重放被拒 | 本机已验证拒绝越权、旧修订和动态码重放，实机待验 |
| 双端 | 四向命中、边缘退出、桌面及窄屏可改配，旧修订冲突时保留当前值，关闭网页后配置仍在 | 本机四向 SDK 模拟与管理服务回读已测。设备原厂登录待验 |
| 恢复与隐私 | 中断后按已确认状态恢复，目录冲突不覆盖，卸载不误删。日志、历史、截图、错误和 ZIP 无真实敏感样本 | 本机临时根下安装中断、重装、保留和未知对象拒绝通过，安装包待验 |
| 资源 | 同一负载可重复，未造成 KVM 中断、资源耗尽或持续泄漏，测量涵盖所有进程和失败 | [单机实测](#单机实测)已取得候选数据，原厂视频共存、触屏、真实账号与耐久验收待补 |

禁止在评审、日志、诊断和示例中保存真实的账号标识、IP、密钥、Cookie、授权回调参数、
厂商响应原文、对话、附件、工具参数、原始账单或主机路径。敏感测试样本仅在隔离环境中动态构造，
清除后复核。遇到不能完整脱敏的响应，仅保留判定所需类别和覆盖情况。

### 本机实现与验收对照

连接池优化版应用 144 项、共享 145 项、工具 244 项通过，无跳过。原生测试在 AMD64 和 ARMv7 模拟分别执行。

端口模板修复版应用 139 项、共享 145 项、工具 237 项通过，均无跳过。修复前分别为 138、145 和 236 项。
早期多账号版本应用 Python 共 128 项，122 项通过，6 项需要本机原生宿主的价目测试跳过。
公共模块 143 项和工具 197 项通过。
历史第三版协议清单曾通过应用 Python 102 项、公共 143 项、工具 197 项。原生宿主在 AMD64 和 ARMv7/QEMU 各通过
20 个顶层测试，含子项各 85 个通过事件，未跳过。仅以合成身份、账单和模型响应验证业务。

| 章节 | 本机检验与实现入口 | 外部条件 |
| --- | --- | --- |
| 01 设备独立 | [模块入口](../../ai-dashboard/tests/test_service.py)从白名单展开目录启动，确认核心、TLS、首用等待及退出 | 待设备脱离辅助程序后复验 |
| 02 生命周期 | [服务调度](../../ai-dashboard/dashboard/server.py)区分在场、自启、后台和收尾，验证动态码、实例、终态及在途归属 | 待原厂开机、重开和抢占时序 |
| 03 多平台授权 | [合成订阅](../../ai-dashboard/tests/test_subscription_flow.py)四家双身份，核对工作区、续期、拒绝扩权、撤销及本机移除 | 四家真实授权、使用范围和双账号另约 |
| 03 用量、额度与历史 | [批量调度](../../ai-dashboard/tests/test_service.py)、[合成查账](../../ai-dashboard/native/reports_test.go)及[恢复](../../ai-dashboard/tests/test_recovery.py)覆盖部分失败、过期、限流、原币种和留存缺口 | 未使用客户数据，未查付费项目 |
| 03 统一调用 | 历史[原始样本](protocol-v3.json)核对 12 向转换、4 个原生方向和独立 xAI 路径，拒绝未经支持的历史引用 | 待获准厂商兼容性验证 |
| 03 自动与手动路由 | [策略](../../ai-dashboard/tests/test_policy.py)和[账本](../../ai-dashboard/tests/test_recovery.py)覆盖手动锁定、首选恢复、共享限流、并发预占、旧月和删组核销 | 待实际额度与费用核验 |
| 03 内网管理 | [权限](../../ai-dashboard/tests/test_access.py)验证登录、角色、来源、上传隔离，重验排队期间失效的管理凭据 | 本轮验证原厂登录和登出 |
| 03 配置协同 | [浏览器](../../ai-dashboard/tests/browser.py)和[面板](../../ai-dashboard/tests/test_panel_flows.py)覆盖修订冲突、改名、密钥轮换及各自刷新批次 | 待实体双端并发 |
| 04 触屏 | [SDK 操作](../screenshots/touchscreen-menus.html#ai)共 183 个应用画面，另有一张补充图，582 处可点击跳转。专项抽测 20 页、153 键，四向命中合格 | 使用者实按验证器路径，其余热区仅模拟 |
| 05 网页 | [网页操作](../screenshots/web-menus.html#ai)共 22 对。公共检查 1,280、375、320 CSS px 视口，覆盖 11 个视图、112 个按钮。另验快捷入口与直连 | 已验证本轮原厂浏览器登录 |
| 06 接口 | [入口控制](../../ai-dashboard/dashboard/web.py)执行专用授权、HTTPS、同源写入、模型列表过滤和断流处理 | 待真实证书与访问网段 |
| 07 持久化 | [故障注入](../../ai-dashboard/tests/test_recovery.py)模拟 SQLite 提交两侧中断、配置与状态跨文件中断、二次重启和清历史续办 | 未实机断电 |
| 08 恢复与诊断 | [依赖检查](../../ai-dashboard/tests/test_probe.py)核对固定 iproute2 查询、CA 和 SQLite 文件事务，时钟倒退暂停时效授权 | 待固件动态身份与硬件异常 |
| 09 选型 | [锁定依赖](../../ai-dashboard/native/go.mod)与复建 ARM 程序逐字节核对，无新增设备运行库 | 当前 Go+ 资源已测，其他机型待验 |
| 10 升级与清理 | [部署](../../ai-dashboard/tests/test_deploy.py)与[价目事务](../../ai-dashboard/tests/test_updates.py)核对保留、未知对象、中断、回退和修订失效 | 待原厂安装、升级、移除和保留重装 |
| 11 资源 | [短时验证](#当前版本的短时验证)保留架构、样本、分位数和失败口径 | [同轮连续两小时已通过](#连接池优化版完整验收与内测包)，启动专项待改进 |
| 12 发布 | [打包检查](../../_tools/tests/test_dashboard_product.py)拒绝短检、模拟结果、错清单、时序及负载缺失 | 已生成 Go+ 内测 ZIP，真实厂商待验 |

### 复现与验收

开发机专项见[CLIProxyAPI 复现与复算](gateway-evaluation.md#复现与复算)，
只读复算用 `python3 -B -m _tools.ai_gateway replay`。RelayKit 的
[模块复核命令](gateway-evaluation.md#复核方法与升级约束)独立运行。以下设备工具保留原数据格式。

#### 复算已有结果

[开发机工具](../../_tools/ai_dashboard_benchmark.py)负责验证发行物、传输、整理与复算。
[设备采样器](../../_tools/ai_dashboard_device.py)通过 SSH 标准输入临时运行。
离线复算只需 Python 标准库，使用现有 JSON 时不连接设备。

```sh
python3 -B _tools/ai_dashboard_benchmark.py replay \
  --output docs/ai-dashboard/performance-device.json
```

- `preflight` 是首次环境快照，`probes` 是本轮前后探测。`supplement` 单列无信号验证、
  重启后探测及中断证据。`calibration` 单列早期并发计数校准，不进入正式统计。
  具备九个完整空闲窗口时可给 `replay` 增加 `--chart` 和新 SVG 路径。
  APT 变化依次为动作、包名、
  原版本分段和目标版本分段，分段用英文句点连接，空数组表示无原版本。
- `runs` 以阶段、候选编号和轮次区分。`direct` 在空闲阶段只有测试框架，
  负载阶段则为直连合成上游。仅比较同工况下 `completed=true` 的完整窗口。
  `aborted` 保存中断原因。丢样按相邻时间差与标称周期推算，不能跨缺口插值。
- `sampleColumns`、`requestColumns`、`parallelColumns` 分别定义资源、
  串行请求及并发各客户端通道的数据列。CPU 时钟和 ZRAM 计数减去窗口起点。
  HTTP 状态 0 表示尚无响应头，`firstMs` 为空表示无流式首内容时点。
  `drainMs` 从客户端返回计至模拟处理结束，不含此前耗时。并发数据用 `upPeak`
  记录处理函数峰值，`contentPeak` 为同时生成内容的峰值，`contentMs` 为所有流的
  内容生成毫秒数之和。除以实测窗口时长可得平均生成并发数。
- 基础组件的 `batches` 依次为输入字节、输出字节和每次的墙钟、进程 CPU 微秒对。
  `importMs` 只计工作进程内的导入调用，已被解释器载入的模块可能命中缓存。
  `wallMs` 含启动、导入、两组测试及回收。工作进程峰值来自自身地址空间的 VmHWM。

#### 在设备上复测

仅在获准的机型和负载下运行。核对主机公钥，由独立密码弹框建立本轮专用的 OpenSSH
复用连接。以 `TARGET`、`SOCKET` 指定目标及私有目录下的活动套接字，连接失效时直接退出。
在开发机将[两个固定版 ARMv7 归档](ai-dashboard-library-evaluation.md#发行物与启动)
放入 `PACKAGES`。新建记录目录与输出文件分别由 `RUN_DIR` 和 `REPORT` 指定，
均应在工程外且事先不存在。保持单个原厂视频会话和既有设置。运行前检查输入信号和编码器。

```sh
python3 -B _tools/ai_dashboard_benchmark.py suite \
  --target "$TARGET" --socket "$SOCKET" --packages "$PACKAGES" \
  --video-confirmed --hdmi-input --output "$RUN_DIR"
python3 -B _tools/ai_dashboard_benchmark.py pack \
  --input "$RUN_DIR" --output "$REPORT"
python3 -B _tools/ai_dashboard_benchmark.py replay --output "$REPORT"
```

上述 `--hdmi-input` 要求有输入、无主通道持续编码，对应本轮工况。测持续编码时去掉该选项。
仅复现无信号对照时改为 `--no-signal`。三种工况使用不同目录。
单独阶段支持 `probe`、`smoke`、`libraries`、`startup`、`requests`、`idle`、
`streams`。用 `--code direct`、`--code 09` 或 `--code 19` 选择路径，
`--round` 指定轮次，`--output` 指向独立的新 JSONL 文件。设备依赖探测只执行只读查询
及 APT 模拟。若隔离、信号或保护检查失败，先查回收与环境，再用新文件重跑受影响轮次。
退出本轮专用连接后检查套接字已消失。保留脱敏记录，不提交归档、密钥、临时日志或设备地址。

#### 产品样本离线复算

[离线依赖检查](../dependency-upgrades.md#离线复核)可比较已打包 ARMv7 宿主的模块名、版本、校验值和目标架构。
缺少固定编译器时，仅能核对构建记录。第三版历史协议样本继续绑定原清单与当时宿主摘要。
其他第三版记录必须匹配当前白名单和实际 ARMv7 程序。历史样本复算不授予新包资格。

```sh
python3 -B -m _tools.ai_gateway.host_report
python3 -B -m _tools.ai_gateway.host_report --output docs/ai-dashboard/protocol-v2.json
python3 -B -m _tools.ai_gateway.host_report --output docs/ai-dashboard/protocol-v3.json
```

#### 开发构建与回归

SDK 校验遵循[共享约定](../_sdk.md#来源与完整性)。开发机固定 Go 1.27.5，
依赖按转发宿主的 go.mod 和 go.sum 校验，保持 GOWORK 关闭及 CGO 禁用。
开发机准备 Tornado、cryptography、Playwright、Pillow 和 Chromium。
下列开发构建只在独立工作目录生成本机宿主及原生测试程序。
如浏览器安装路径不同，DASHBOARD_BROWSER 指定现有 Chromium 可执行文件。
DASHBOARD_NATIVE 仅供本机宿主、价目切换和回退测试，设备不会从该环境读取程序。

```sh
export GOWORK=off CGO_ENABLED=0 GOTOOLCHAIN=local
export DASHBOARD_NATIVE="$(mktemp -d)"
export PYTHONPATH="_sdk:ai-dashboard:."
(
  cd ai-dashboard/native
  go mod verify
  go test -mod=readonly -count=1 ./...
  GOARCH=arm GOARM=7 go test -mod=readonly -count=1 \
    -exec 'qemu-arm-static -cpu cortex-a15' ./...
  go build -mod=readonly -trimpath -buildvcs=false -ldflags="-s -w" \
    -o "$DASHBOARD_NATIVE/host" .
)
python3 -B -m unittest discover -s ai-dashboard/tests -v
python3 -B ai-dashboard/tests/preview.py
python3 -B ai-dashboard/tests/browser.py
python3 -B -m _tools.ai_gateway.check_prices
python3 -B -m _tools.build_ai_dashboard
python3 -B -m _tools.build_ai_dashboard --inventory "$DASHBOARD_NATIVE/runtime-inventory.json"
python3 -B -m _tools.ai_gateway.host_report --output docs/ai-dashboard/protocol-v4.json
python3 -B -m _tools.ai_gateway.host_report --output docs/ai-dashboard/protocol-v5.json
python3 -B -m _tools.ai_gateway.host_report --output docs/ai-dashboard/protocol-v6.json
python3 -B -m _tools.ai_gateway.host_report --output docs/ai-dashboard/protocol-v7.json
```

[构建检查](../../_tools/build_ai_dashboard.py)开发机有 Go 时在临时目录交叉重建。
使用 `--check` 可只读核对锁定资源。无参数构建 ZIP，实机采集和打包均要求可重建，
要求 ARMv7 宿主与[已审核运行文件](../../_tools/ai_dashboard_checksums.json)逐字节相同。
[价格测试](../../ai-dashboard/tests/test_updates.py)使用临时 HTTPS 源、合成价目和本机 Go 宿主，
验证导入、自动更新、手动暂停、切换失败和恢复。
升级时重新核对库源码、实际链接模块、许可、版本和二进制可读内容，
不得在本地修改第三方源码或更新原始预期快照。发布中提供对应源码与构建说明。

[宿主验证工具](../../_tools/ai_gateway/host_check.py)复用固定容器镜像与模拟器校验。
在工程外建立一个空结果目录，环境变量 QEMU 指向已核验的模拟器原件。
每个架构独立采样，重复运行选择新目录。结果保留相对计时与错误类别。
使用 `--product --variant load1`、`load2`、`load4` 或 `overlap4` 可在开发机单独运行对应 60 秒窗口，
从原始批次计数复核真实并发和首段到达次序。模拟记录不包含设备视频及内存保护证明。
原始协议历史、产品宿主和设备采样分别复算，禁止将模拟记录交给安装包验收。

```sh
RESULTS="$(mktemp -d)"
python3 -B -c 'from _tools import build_ai_dashboard as b; print(b.fingerprint(b.candidate()))' > "$RESULTS/manifest"
python3 -B ai-dashboard/tests/browser.py --output "$RESULTS/browser.json"
for arch in amd64 armv7; do
  dir="$RESULTS/$arch"
  mkdir "$dir"
  set -- "$DASHBOARD_NATIVE/host"
  if [ "$arch" = armv7 ]; then
    set -- ai-dashboard/assets/bin/relay-armv7 --emulator "$QEMU"
  fi
  python3 -B -m _tools.ai_gateway.host_check "$@" --output "$dir/core.json"
  python3 -B -m _tools.ai_gateway.host_check "$@" --product \
    --output "$dir/http.json"
  python3 -B -m _tools.ai_gateway.host_check "$@" --product --variant mixed --smoke \
    --output "$dir/functional.json"
done
python3 -B -m _tools.ai_gateway.host_report --collect "$RESULTS" \
  --protocol-only --output "$RESULTS/report.json"
```

上面是本轮短时复现流程，运行前准备好与工程摘要一致的 QEMU 和固定容器镜像，禁止自动拉取。
`manifest` 必须与收集时的运行白名单相符，旧版数据沿用当时锁定的原生摘要。
完整资源基线另行安排。进行该专项时，每个架构在循环内增加下列对照和资源采样，
汇总时移除 `--protocol-only`，使用独立输出文件。

```sh
python3 -B -m _tools.ai_gateway.host_check "$@" --product \
  --variant standard --output "$dir/standard.json"
for mode in start idle load; do
  python3 -B -m _tools.ai_gateway.host_resources "$@" \
    --mode "$mode" --output "$dir/$mode.jsonl"
done
```

### 第二阶段功能复测

[第二阶段数据](../functional-device-stage2.json)绑定当时的历史清单
`c103142b0f7696cddb01951f17aa008c3ff981eb9b33df06e894927167df0691`。
单台 Go+ 恢复原厂播放后，五秒内输入增加 457 帧，主编码增加 425 帧。
运行入口已核验，116 组各执行一次。四路重叠连续三个短窗各完成四次。可用内存最低 159796 KiB，
PSS 峰值 27732 KiB。设备恢复通过。开发机认证回环浏览器桌面和窄屏各 30 轮。
这批样本仅覆盖合成输入，不能推断长时间首段延时、跨日计量与真实厂商兼容性。

[分项采集](../../_tools/ai_dashboard_product.py)采用[构建器](../../_tools/build_ai_dashboard.py)生成的 ZIP。
构建器不接收设备报告。临装前后在同一受信连接上复核短测、原厂成员和清单。
[厂商授权复核](ai-dashboard-library-evaluation.md#个人订阅接入复核)与产品调用资格单列，
价格来源固定，真实订阅适配器尚未配置。

### 原厂 Apps 临装验收

#### 端口模板修复前的安装与回读

[本轮 Go+ 分项证据](field-go-plus.json)对应 73 个运行文件。H.264 主通道保持编码，
装前和停服回读后各完成 116 组合成用例及 18 个功能窗口。原厂重排清单格式，其余 72 项字节一致，
权限、SDK 与部署记录符合预期。临装包 4,996,256 B，SHA-256 为
`c248a6964e7125cc8d9dcc406b8b0a1614a3b9ed04d8cfb33dfe4d3f8d2d014d`。
临装目录及临时 ZIP 在回读前删除。短测仅用于本轮临装。

| 阶段 | 输入增加（帧） | 编码增加（帧） | 最低可用（KiB） | 进程树 PSS 峰值（KiB） | 四客户端 150 ms 并发 | 1 秒并发 |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| 装前 | 459 | 450 | 185,580 | 61,335 | 3、2、3 | 4、4、4 |
| 回读后 | 461 | 427 | 185,616 | 61,618 | 2、2、2 | 4、4、4 |

实装使用 5 个合成账号、6 个模型绑定、2 个组，关闭真实业务外发，核对批量锁定与首选。
自动和手动查询官方价目均成功。三份无效上传被拒绝，单模型合成价目导入后回退到官方 164 个模型，
两次操作均暂停自动更新。临时验证器的旧动态码被拒绝，新码解绑只撤销管理授权，
核对调用和统计授权后撤销本轮测试授权。登录时检查匿名 401、认证 200 和快捷入口 200，
完全退出、主动重开后再次核对。原厂登出 200，随后账号查询 401。
实装网页 1,366 和 390 CSS px 各打开五个主页面及功能设置。实机四向 SDK 测试使用匿名帧缓冲和
合成坐标。使用者另在实体屏幕确认设置、功能设置、验证器、逐级返回和边缘退出。

| 入口及编码状态 | 服务核心（s） | 必检完成（s） | 监听发布（s） | 独立强制复检（s） |
| --- | ---: | ---: | ---: | ---: |
| 首次，开启 | 15.656 | 30.513 | 68.724 | 225.209 |
| 重开，关闭 | 9.217 | 14.606 | 25.508 | — |
| 首次服务，关闭 | — | — | — | 63.102 |

每项各一次，服务核心、必检和发布为进程内累计时刻。强制复检另从本机请求计时，
两次均验证 2 项、复用 0 项，均超过 20 秒。首次曾出现网页暂不可用，
重开期间也遇到证书与端口未发布，后续回读成功。首轮端口助手三个实例的日志跨度约为
9.903、6.906、8.315 秒，均无失败，仅凭这些跨度不能归因。诊断时刻和授权登录结果分别保存，
缺少同一时钟的端到端认证响应上界，启动专项未通过。

#### 真实重启与首次在场

同连接临装回读完成后，关闭本次预览、退出原厂会话，核验服务停稳、启动判断单元及合成账号配置。
获准正常重启一次，比较内核启动代次确认已换代。SSH 重连后先读取私有状态，
首次使用等待为真、没有面板，网关实际检查通过，静态检查复用一项。5 个合成账号、2 个路由组和
官方价目可用，内网调用关闭，无在途请求，服务无自动重启。打开模拟 SDK 面板后等待状态解除，
各启动标记保持不变。本轮随后关闭测试自启。

服务自报核心 10.476 秒、检查完成 15.488 秒、网页发布 23.380 秒，自启性能未达标。
首次连接面板的进程内计时为 1.161 秒，不含 SSH 和外部认证。
四向合成触摸到刷新耗时分别为 25.589、32.273、41.834、28.986 ms。
上述数值仅代表本次启动，不代表断电恢复或长期稳定性。

#### 保留配置重装及原厂直接移除

[分轮记录](field-go-plus.json)的 `followup` 分开保存两次保留配置重装。
第 6 轮实装未能启动。停止该轮专属服务，核对程序归属、数据与未执行的请求，
原厂移除后保留配置。审计确认程序及端口助手已退出，无残留、无失败单元。

第 7 轮安装使用[连接池调整前清单](runtime-before-pool.json)。装前验证 116 组、18 窗口。
临装包 4,997,297 B，SHA-256 为
`f31950d67d9047d59adb7bb8f6980db24e0c93c6d300b4d1a28263fbc6e491c2`。
回读确认 72 个成员逐字节一致，清单仅重排。容量助手首次读数为 17.743 秒，
恢复完成 17.866 秒、核心 17.908 秒、必检 26.879 秒、网页发布 43.715 秒，启动仍超标。
5 账号、6 模型和 2 组恢复，内网入口关闭，原授权清除，预算复核前禁止付费调用。
四向 SDK 合成触控、原厂认证、快捷入口、双宽度网页和临时动态码解绑通过。
停止服务后已删除临装包。回读短测出现一次模拟服务异常，保留失败项，不作为完整通过。
本轮又经原厂直接移除，独立清理入口自动完成收尾。两次资源清点无残留，
验证合成配置保留且无新增停止警告，同次开机内的系统策略比较通过。

#### 早期临装修复

首轮临装复现服务目录链接导致的证书和设置写入失败。
[存储实现](../../ai-dashboard/dashboard/store.py)使用配额对象已解析的实际挂载目录，
原子写入和历史私有文件校验仍拒绝未知链接。隔离入口也通过两个链接访问专用临时目录。
后续实装复现网关主动复检的内层超时。[受限复检](../../ai-dashboard/dashboard/probe.py)
仅对 `--check` 子进程设置 8 秒 CPU 上限，并保留更严格的继承上限。
外层仍累计最多 45 秒获准执行时间，退出时回收整个探测进程组。授权补装时的直接探测
仍有 8 秒墙钟上限。见[逐轮实机证据](../functional-go-plus.md#dashboard-原厂安装与回读)。

**开发中。** 本轮只为指定 Go+ 的原厂安装增加独立入口。它在工程外新建私有目录，
先用锁定工具链复建宿主，核验主连接和视频进度，再实时采集 116 组功能用例。
只有本次进程取得的有效 Go+ 功能报告可以继续，不接受历史文件作为输入。
临装与正式构建共用同一运行白名单、文件摘要和权限，均排除测试代码和凭据。
功能报告、临装摘要和回读结果均不能进入正式准入流程。

```sh
python3 -B -m _tools.dashboard_field --target "$PLUS_TARGET" \
  --socket "$PLUS_SOCKET" --output "$NEW_PRIVATE_DIR"
```

1. [临装工具](../../_tools/dashboard_field.py)给出临时子目录、文件名和摘要后，
   用原厂 Apps 检查并安装。核对登记、服务、启动检查、登录、权限、配置、账本与价目。
   实装实例不外发合成账号，价格联网仅限获准的官方公开地址。
2. 停服并保留安装目录，输入 `replay`。工具删除本地 ZIP 后，验证部署记录和 SDK，
   从安装根逐个读取已核验的程序文件。仅允许原厂重排清单，内容等价后按原字节还原。
   从已安装文件重跑独立隔离矩阵，保留两次短检和安装核对结果，不复制设备业务数据。
3. 中断或输入结束也清理临时包。原厂卸载、配置及产物清理和双次资源审计独立执行。
   实装实例、隔离合成上游、长测及真实厂商资格分开记录。程序变动后从短检重新开始。

### 正式应用的单机打包条件

**本地打包。** 使用 Go 1.27.5 重建原版 RelayKit v0.3.9 与宿主，按锁定摘要比对 ARMv7 文件。
验证白名单、许可、共享代码、权限与清单，生成本地候选。打包无设备报告前置条件。
分发准备需附上[对应源码与构建方法](../../THIRD_PARTY_NOTICES.md)。本轮不发布。

**Go+ 分项验收。** 原厂主通道 H.264 稳定推进后，在独立命名空间、只读系统绑定和降权回环环境
使用合成上游。私有内存盘限 56 MiB，数据盘预留 256 MiB，实际增长不超过 16 MiB。
每 200 ms 检查可用内存、视频和原厂服务，低于 64 MiB、进程更替或视频异常即停。
约每 500 ms 采样进程树，结束核对监听、挂载、目录、进程和原厂状态。
各项独立运行，允许针对同一 ZIP 重测失败项，不拼接中断窗口。真实账号另验。

| 入口或分项 | 时长或次数 | 判定 |
| --- | --- | --- |
| functional-only | 116 组各一次，缩短窗口 | 功能预检，不能替代持续负载 |
| protocol | 116 组各 30 次 | 原生与转换、计量、4/12/33/64 账号、故障与恢复 |
| baseline、disabled、idle | 各 600 秒 | 原厂基线、未配置和授权空闲，分别记录进程与资源 |
| load1、load2、load4 | 分别 60 秒 | 150 ms 流真实并发，四客户端实报，独立客户端收到生成内容早于上游末段 |
| overlap4 | 60 秒 | 1 秒流实测四路重叠，逐批检查首段时序 |
| soak | 连续 3600 秒 | 至少 3600 个资源采样点、60 个分钟点、360 次混合调用，无错误及缺口 |

每项单独指定工程外新文件。以下示例展示本地打包及获准后单独执行耐久负载的方法。

```sh
python3 -B -m _tools.build_ai_dashboard
python3 -B -m _tools.ai_dashboard_product --device Go+ --section soak \
  --target "$PLUS_TARGET" --socket "$PLUS_SOCKET" --output "$SOAK_REPORT"
```

[验收复核](../../_tools/dashboard_evidence.py)保留历史两小时报告的原判据。
本轮运行文件与 ZIP 分别绑定并复验。旧包的完整报告不能替代当前候选对应的分项结果。
公开发布还需四家真实订阅、开发者服务、价目与费用、双端操作、实装、升级和卸载通过。

#### 历史清单与现场记录

卸载改动前的开发版运行清单 SHA-256 为
`1cd953ec97412ef5613ad5ebc2f15d6913426e17923e2196ba06d77b477c2a93`。
前轮卸载修复清单为
`d8cb2761ac33716ff3e1a74689d19d9816c1fd85ed7df8c73162dc38e777e6b6`。
本轮端口变更后，原生程序从锁定源码重建并逐字节比对通过。加入 epet_core 许可说明前的运行清单 SHA-256 为
`1443b756168f29cdae72024fb6c0894a774976e8b7583298a602539f56239997`。
该值识别候选文件集合及权限，安装 ZIP 尚不存在。
上述清单完成 116 组各一次的设备功能试验。共享声明变更后的清单为
`c103142b0f7696cddb01951f17aa008c3ff981eb9b33df06e894927167df0691`，首轮复验遇原厂编码停滞。后续合成功能复测见[第二阶段](#第二阶段功能复测)。
见[逐项证据](../functional-acceptance.md)，禁止把前一清单的测试报告用于新清单验收。
随包资源或其他运行文件发生变化时，必须重新生成待验清单并复测。

功能检查与正式报告使用工程外独立新文件。功能模式只跑一次各组，缩短负载窗口，不启动基线和长测。检查时间样本、逐批并发、独立客户端首段时序、资源保护与回收结果，不签发正式报告。
机型不符、中断、缺少窗口、超出内存保护值或运行文件变化，均拒绝相应的验收结论。
早期 Go+ 功能检查覆盖 116 组各一次。连接池旧版[已完成正式轮次并生成内测 ZIP](#连接池优化版完整验收与内测包)。安装器、动态用户、共享系统包变更、
真实账号与计费、原厂登录以及设备价目更新仍需按各自条件验收。

#### 工程回归

在仓库根执行以下检查。文档工具会发现已登记但没有启动器的规划应用。
公共规范与每一份专属规范分别相加，均须小于 32 KiB。

```sh
python3 -B _tools/check_design.py
python3 -B -m unittest discover -s _shared/tests -v
python3 -B -m unittest discover -s _tools/tests -v
python3 -B _tools/check_privacy.py
for spec in docs/*/AGENTS.md; do
  wc -c docs/AGENTS.md "$spec"
done
```

有现成的 Mermaid 浏览器包和 Chromium 时，可另行进行亮色、深色离线渲染。
变量填写本地已核验的资源，勿把开发机路径写入文档。

```sh
python3 -B _tools/check_design.py --mermaid "$MERMAID_BUNDLE" --browser "$BROWSER"
```

打开[触屏操作](../screenshots/touchscreen-menus.html#ai)，依次切换触屏、桌面、窄屏与改配视图。
检查文字不裁切、无外部请求，三种提醒线取值与本机预算进度符合示例。
静态示意无法证明真实接口、SDK 命中、认证或设备性能。
[应用测试](../../ai-dashboard/tests/)与[准入工具](../../_tools/ai_gateway/host_check.py)单独执行。
发布还须满足[隐私与发布检查](../_privacy.md)和关联应用回归要求。
