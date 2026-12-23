# AI Dashboard 原版网关构建与隔离评估

> 本文记录选型时点的历史结果。后续已确认原版 RelayKit 与自研 Go 宿主，
> [产品实现、隔离验证及当前 Go+ 准入条件](ai-dashboard.md#产品选型与准入顺序)另列。
> 本文的原版失败样本、候选顺序、评分和许可结论保持原样。

**结论　两条路线均未达到产品准入要求。** [New API RelayKit](#new-api-relaykit-独立组件评估)
可独立构建，两个版本的上游测试均通过，但上游预期的 Gemini 流式回复已丢失输入 Token。
建议优先验证原版 RelayKit 配合宿主计量校核，尚未批准集成。

**完整网关实测。** CLIProxyAPI v8.1.32 无插件版可从未改动的源码构建 ARMv7 静态程序。
四种客户端格式之间 **11 / 12** 个方向同时通过普通和流式文本验证。
Gemini 客户端请求 Claude Messages 时，120 次流式回复全部把已知的 13 个输入 Token 报成 0。
这一个结果就足以阻止进入 APP 规划。另有启动时额外域名查询、模拟环境启动异常和工具参数变化。

完整网关使用官方 AMD64 程序和本地构建的 ARMv7 程序，独立库另行运行上游测试。
ARMv7 均为 QEMU 用户态模拟。没有连接 NanoKVM、
使用真实账号、访问真实推理接口、修改上游或创建 APP。测试未获任何订阅或查账权限，
也没有验证真实费用、退款或设备兼容性。构建物只用于隔离评估。

[原评估](ai-dashboard-library-evaluation.md) · [CLIProxyAPI 原始样本](gateway-results.json) ·
[RelayKit 计量证据](#流式计量为何未通过) ·
[判定与备选路线](#失败后的路线对比) · [复算入口](#复现与复算) ·
[应用评审稿](ai-dashboard.md)

## 原版构建与来源

New API v1.0.0-rc.53 的[额度代码](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/common/quota_math.go#L13-L25)
将常量 `2⁵³−1` 与 `int` 比较，并在[钱包计算](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/common/quota_math.go#L174)
将它传给 `int` 参数。按 [Go 常量转换规则](https://go.dev/ref/spec#Operators)和
[ARM 字长](https://go.dev/src/go/types/sizes.go#L237)，该值在 32 位目标溢出。
这是对主模块的静态判定。独立子模块的验证见 [RelayKit 构建与上游测试](#独立构建与上游测试)。
下面的制品、协议、隔离和性能数据均属于 CLIProxyAPI。

| 对象 | 来源与核验 | 结果 |
| --- | --- | --- |
| 上游源码 | [v8.1.32 固定提交](https://github.com/router-for-me/CLIProxyAPI/tree/bdfbde680ea9ab11d8d8565cf4dc451234caea05)及 [MIT 许可](https://github.com/router-for-me/CLIProxyAPI/blob/bdfbde680ea9ab11d8d8565cf4dc451234caea05/LICENSE) | 3,345 个文件逐个复核，构建前后树摘要一致。官方包与源码许可原件一致 |
| 官方 AMD64 | [Linux 无插件包](https://github.com/router-for-me/CLIProxyAPI/releases/tag/v8.1.32)，归档 30,212,915 B，核对 GitHub 资产 SHA-256 | 主程序 89,428,130 B，ELF64，Linux AMD64，CGO 关闭 |
| 本地 ARMv7 | [Go 1.26.10](https://go.dev/dl/)，[上游无插件参数](https://github.com/router-for-me/CLIProxyAPI/blob/bdfbde680ea9ab11d8d8565cf4dc451234caea05/.github/workflows/release.yaml#L371-L435) | 主程序 76,087,458 B，ELF32 小端 ARM EABI5，静态链接。两次独立构建缓存及重新下载复测均产生相同字节 |
| 工具与隔离 | 开发机 Ubuntu 24.04，Python 3.12，Ubuntu 的 qemu-user-static 8.2.2 系、Docker、OpenSSL 和 strace | QEMU 使用 Cortex-A15 指令模型执行用户态程序。只使用临时解出的模拟器，无系统安装或 binfmt 注册 |

构建固定 `CGO_ENABLED=0 GOOS=linux GOARCH=arm GOARM=7`，目标 `./cmd/server/`。
先下载并校验模块，再关闭模块代理，使用只读依赖、去除路径和 VCS 构建信息的选项。
上游[发版刷新脚本](https://github.com/router-for-me/CLIProxyAPI/blob/bdfbde680ea9ab11d8d8565cf4dc451234caea05/.github/scripts/refresh-model-catalogs.sh)
会重写模型目录，本次跳过，保留提交中的三个目录文件。构建日期字段置为 `unspecified`。
两种程序均记录 98 条 Go 依赖，未证明官方发布流水线和本地目录快照完全一致。
跨架构差异不能仅归因于 CPU。

| 校验对象 | SHA-256 |
| --- | --- |
| 源文件清单 | `02c30db169088283592c323f47f96b47c28253acff1e6c0c31a6454267eec2b5` |
| 官方 AMD64 ELF | `636b9ec5fe2c79e544fcf10ef19e0afe4283836c7b693b32f1a4fc0966e80019` |
| 本地 ARMv7 ELF | `d3f317896fa2d426c624955409a6c8a55a21a62661d59defcd9455d52adee7a0` |

源文件清单按相对路径的字节序排列，每行由 SHA-256、两个空格、`./` 开头的路径和换行组成。
源码归档摘要为本地固定值，GitHub 标签与 Go 模块索引的提交已交叉核对。
工具链核对 Go 发布清单，QEMU 包核对已有 APT 索引。其他摘要见
[构建核验工具](../../_tools/ai_gateway/build.py)和原始样本的 `artifacts`。
上述摘要可复核本次输入，不能替代后续发布签名。现有设备采样器只允许 38,000,000 B 单文件和
56 MiB 内存盘，容不下本次 ARMv7 程序，未修改这两个保护条件。

## 协议与计量

### 12 个方向与四个原生入口

表中每格为普通通过数 / 流式通过数。每一项的分母均为 120，即两个架构、两种进程模式、
每组合 30 次。行表示客户端发出的请求，列表示实际抵达的模拟上游。
每一列的协议入口独立检查，禁止用另一条成功的请求路径抵数。

| 客户端 | OpenAI Chat | OpenAI Responses | Claude Messages | Gemini generateContent |
| --- | ---: | ---: | ---: | ---: |
| Chat | 120 / 120 | 120 / 120 | 120 / 120 | 120 / 120 |
| Responses | 120 / 120 | 120 / 120 | 120 / 120 | 120 / 120 |
| Messages | 120 / 120 | 120 / 120 | 120 / 120 | 120 / 120 |
| Gemini | 120 / 120 | 120 / 120 | **120 / 0** | 120 / 120 |

- 非对角线共 2,880 次，2,760 次通过。对角线 960 次全部通过。独立的
  [xAI Responses](https://docs.grok.com/developers/rest-api-reference/inference/responses.md)
  普通与流式各 120 次全部通过，未代替 OpenAI Responses。
- [四种客户端路径](https://github.com/router-for-me/CLIProxyAPI/blob/bdfbde680ea9ab11d8d8565cf4dc451234caea05/internal/api/server_routes.go)
  对照 HTTPS 模拟服务实际接收的主机、路径、调用凭据、模型、三轮角色与文本。
  两种 OpenAI 入口分别使用 API Key 配置的 OpenAI 兼容组和指定开发者地址的 Codex 组，
  关闭身份伪装。仅有 `/v1/chat/completions` 记录不能认定抵达 `/v1/responses`。
- 客户端普通请求中，有 960 次由上游 SSE 汇总，覆盖所有发往 Responses 的请求、
  其他三种格式发往 Messages 的请求及独立 xAI 项。允许这种传输差异。
  流式测试由模拟上游先发一部分，收到客户端首段观测信号或达到 500 ms 上限后再发后续部分。
  检查增量、顺序、终态与用量。仅 HTTP 200 不计成功。
- 判定依据为 [Chat 结构](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)、
  [Responses 完成和失败事件](https://developers.openai.com/api/docs/guides/streaming-responses)、
  [Claude 流事件](https://platform.claude.com/docs/en/build-with-claude/streaming)及
  [Gemini 候选和计量字段](https://ai.google.dev/api/generate-content)。上游只返回合成数据。
  未对真实厂商的全量字段、模型权限或计费行为做兼容承诺。

### Gemini 请求转换为 Messages 的失败复现

| 模拟上游提供的累计计数 | Gemini 客户端看到的输入 / 输出 Token | 样本 | 结论 |
| --- | ---: | ---: | --- |
| 起始事件给出输入 13，末增量只给输出 7 | 0 / 7 | 120 | 全部失败，内容和结束事件正常 |
| 起始事件给出输入 13，末增量再次给出输入 13 和输出 7 | 13 / 7 | 120 | 全部通过，仅作对照 |

[Anthropic 流式示例](https://platform.claude.com/docs/en/build-with-claude/streaming)中可见这两种末增量。
[原版转换器初始化](https://github.com/router-for-me/CLIProxyAPI/blob/bdfbde680ea9ab11d8d8565cf4dc451234caea05/internal/translator/claude/gemini/claude_gemini_response.go#L79-L99)
在 `message_start` 处理模型和标识。
[末增量处理](https://github.com/router-for-me/CLIProxyAPI/blob/bdfbde680ea9ab11d8d8565cf4dc451234caea05/internal/translator/claude/gemini/claude_gemini_response.go#L229-L245)
从当前 `message_delta` 取输入数，未使用起始计数。该路径解释了本次差异。
两种模式都会丢失相同计数。仅凭客户端结果无法还原输入值，不能用 0 计费或据此切换。

### 高级能力边界

以下检查独立于基本文本矩阵。每个格式组合、每种环境各 30 次普通客户端请求。
工具样本包含声明、参数、一次历史调用及对应结果。图片为内存内合成的单像素 PNG。
不运行工具，不下载外部附件。

| 项目 | 观测与范围 | 判定 |
| --- | --- | --- |
| 工具声明与关联 | AMD64 两种模式的 17 个组合均保留被测工具。ARMv7 的 Messages 到 OpenAI Responses 两种模式各 30 次均未满足参数或关联检查。另见 Chat 到 Messages 单进程 3 次、八进程 7 次，Responses 到 Messages 八进程 3 次出现结构检查异常 | 存在字段名为空、缺参数等现象。只证实该构建与模拟器组合，未判定为实机缺陷 |
| 附加工具 | 默认发往 OpenAI Responses 的四种工具历史请求中，每组合都看到额外 `image_generation`。使用[上游公开开关](https://github.com/router-for-me/CLIProxyAPI/blob/bdfbde680ea9ab11d8d8565cf4dc451234caea05/config.example.yaml#L1456-L1467)禁用后，另起 30 批进程、每批两次 Messages 到 Responses，未再观察到追加 | 禁用后 AMD64 120 次通过，ARMv7 120 次仍异常，其中 63 次有空字段名。未执行图像生成 |
| 多模态 | 17 个组合各 120 次，均保留输入图片字节和 MIME。按 [ProtoJSON 规则](https://protobuf.dev/programming-guides/json/)识别原始字段名与小驼峰形式 | 仅限内嵌图片输入。音频、外部资源、输出媒体与真实模型未验 |
| 缓存与推理 | 合成缓存读 3、可表达时推理 2。缓存字段均可读。Gemini 客户端到 Chat 的 120 次样本中，候选数为 7，另列思考数 2，未按测试的 5 加 2 拆分 | 不把子项再次加到总项。Messages 未提供独立推理字段的场景不比较该字段 |
| 服务端上下文 | 仅测 Responses 到 OpenAI Responses 与到 xAI Responses，两条路径各 120 次未原样传递 `previous_response_id` | 按上下文引用不兼容处理，禁止静默跨账号重建历史 |

高级项的检查维度可以重叠，不将各类异常简单相加。工具检查核对定义与请求内的关联，
未覆盖并行工具执行或外部副作用。计量细分取值取自 `features` 记录，不用估算补齐。

## 账号隔离与切换

### 运行边界

以 [Docker 无网络模式](https://docs.docker.com/engine/network/drivers/none/)隔离进程，容器只保留回环。
网关进程无特权，禁止权限提升，根目录和输入均为只读，配置目录为私有 tmpfs，
目录 0700，配置 0600，禁止转储。每次启动保留两核 Go 调度和 48 MiB 的运行时软目标。
每个容器上限 1,536 MiB，供开发机试验使用，不用于模拟目标整机内存。

- 每家两个独立合成账号。OpenAI 的每个账号有 Chat 和 Responses 两个目标，
  共八个账号、十条模型前缀。单进程使用一个内部调用凭据，八进程各自独立。
  真实调用密钥从未进入实验。网关在业务测试中直接把 HTTPS 请求发给回环模拟服务，
  验证临时测试证书，主机名映射只作用于本次容器。不存在外部代理、在线转发器或付费请求。
- 依据[上游配置](https://github.com/router-for-me/CLIProxyAPI/blob/bdfbde680ea9ab11d8d8565cf4dc451234caea05/config.example.yaml#L131-L159)
  禁用控制面板，清空管理授权来源，关闭文件日志、请求记录、调试、插件、发现和持久缓存。
  不记录正文或原始头。用 `-local-model` 加载随源码提供的目录。空闲与冷启动不接模拟厂商。
- [重试参数](https://github.com/router-for-me/CLIProxyAPI/blob/bdfbde680ea9ab11d8d8565cf4dc451234caea05/config.example.yaml#L260-L285)
  使用额外轮数 0、单轮最多 1 把凭据、最大等待 0、流式启动重试 0。
  只把轮数设为 0 不能约束首轮。关闭会话亲和，保留跨请求冷却，以实际尝试数核查。
- 配置以外的私有网关文件检查凭据副本、合成内容标记、额外文件和链接。
  终端只接收分类、相对耗时和数值，结束后移除该批网关配置和临时输出，由容器销毁内存盘。
  检查的是指定逻辑目录和可观测输出，不能证明进程内存中从未有过明文。

### 访问控制、停用和轮换

每实例每项检查 30 次。旧管理接口、新管理接口、控制面板和调试入口均为 HTTP 404，
未认证模型列表为 401。每组做 30 轮八账号并发调用，共 960 次，目标、密钥和模型均符合预期。
无前缀、未知前缀均未触发上游。八进程另验证把另一账号的前缀送到错误端口，均拒绝。
四组各 30 次移除第一个账号、保留第二账号、同时换入站及上游密钥并恢复，
旧入站密钥均返回 401，新调用均抵达正确目标。

单进程模型前缀只验证选择能力。掌握内部调用密钥的主体能使用配置内的其他合法前缀。
本轮没有实现业务调用者的逐组授权。八个进程在同一容器内使用不同工作目录、凭据和端口，
采用相同的非特权身份。该测试不能证明实例间存在独立操作系统安全边界。

### 429 切换、断流和重复调用

同厂商选择两把 OpenAI 凭据。跨厂商明确设置 OpenAI Chat 为首选、Claude Messages 为备用，
使用同一获准别名，两个目标的优先级分别为 20 和 10。其余目标不在该组。
每轮先成功一次，首选收到一次 429 后提交**新的独立请求**。下表记录完整序列的成功轮数。

| 环境 | 同厂商 / 30 | 跨厂商 / 30 | 加目标观测后立即重测 / 30 | 等待 250 ms 重测 / 30 |
| --- | ---: | ---: | ---: | ---: |
| AMD64 单进程 | 30 | 30 | 30 | 30 |
| AMD64 八进程 | 30 | 30 | 30 | 30 |
| ARMv7 模拟单进程 | 30 | 29 | 30 | 30 |
| ARMv7 模拟八进程 | 30 | 30 | 29 | 30 |

- 单进程由网关原生优先级和冷却选择后续目标。ARMv7 首轮跨厂商第 3 轮未命中预期备用，
  观测到上游一次请求，目标、凭据、路径和模型不符。首轮未记录实际账号编号，
  无法判定是否仍为已授权首选，不能据此断言向组外泄露。后续两批独立记录账号和厂商编号，
  不能用重测成功覆盖原失败，也不把 250 ms 设为生产等待值。
- 八进程先向原端口再次请求，预期本地返回 429、上游 0 次，再由测试端明确选择另一个实例。
  表内通过代表此序列符合预期。网关自身不跨进程自动改发。
  ARMv7 的立即重测中有 1 轮启动崩溃，未发出业务请求。
- 每组另测 401、403、429、503、超时、声明长度未发完、无终态正常 EOF、首段后取消，
  每种 30 次，共 960 次，模拟上游各收到一次尝试。前四种状态码按原码返回。
  超时设置为客户端 200 ms、模拟上游等待 550 ms。两类断流均不能靠 HTTP 200 宣告成功。
  取消测试从首段开始关闭客户端，模拟上游还会等待约 150 ms 再写，不能由此判断真实厂商停止扣费。
- 四组还分别做了 30 轮 401 后手选同厂商备用及 429 后手选另一厂商备用。
  这是独立目标调用对照，未授予绕开权限或额度的能力。数据去向、费用等授权仍需业务层单独保证。

### 额外联网与启动异常

使用独立的回环 DNS 服务对查询返回 NXDOMAIN，通过 strace 只观察连接目的地。
每个进程都尝试查询 npm 注册表及 Antigravity 版本服务，各 2 次。
单进程每环境 4 次，八进程每环境 32 次。四组共 **72 次**，未与外部服务建立连接。
模拟入口之外的联网意图仍存在。控制面板和模型目录开关不能消除这两类查询。

[服务启动代码](https://github.com/router-for-me/CLIProxyAPI/blob/bdfbde680ea9ab11d8d8565cf4dc451234caea05/sdk/cliproxy/service_lifecycle.go#L458-L470)
分别启动 [Grok CLI 版本刷新](https://github.com/router-for-me/CLIProxyAPI/blob/bdfbde680ea9ab11d8d8565cf4dc451234caea05/internal/runtime/executor/helps/xai_version.go#L52-L87)
和 [Antigravity 版本刷新](https://github.com/router-for-me/CLIProxyAPI/blob/bdfbde680ea9ab11d8d8565cf4dc451234caea05/internal/misc/antigravity_version.go#L90-L131)。
测试观测到启动查询，周期行为仅由源码确认。这是客户端版本元数据查询，未观察到网关二进制升级。

ARMv7 八进程另有三次故障批次在第 6、4、3 轮启动中断，已完成的 5、3、2 轮另存
`supplement`，不并入完整批次。首次仅记录到启动失败，第二次记录到进程 panic，
第三次定位到 Gemini 模型注册。后续切换复核另有一次同类崩溃，计在上表的立即重测。
其中一次同时记录到内嵌目录解析失败类别和空指针调用栈。

[目录初始化](https://github.com/router-for-me/CLIProxyAPI/blob/bdfbde680ea9ab11d8d8565cf4dc451234caea05/internal/registry/model_updater.go#L67-L71)
在发布失败后可继续运行。[发布函数](https://github.com/router-for-me/CLIProxyAPI/blob/bdfbde680ea9ab11d8d8565cf4dc451234caea05/internal/registry/catalog_sources.go#L385-L400)
在解析、校验通过后才保存目录。
[Gemini 取目录](https://github.com/router-for-me/CLIProxyAPI/blob/bdfbde680ea9ab11d8d8565cf4dc451234caea05/internal/registry/model_definitions.go#L58-L61)
直接读取返回对象字段，与观察到的栈一致。尚未区分目录解析、目标架构、并发或模拟器差异，
不将所有启动失败归为同一根因。

## 资源与性能

### 样本口径

官方 AMD64 与 ARMv7 模拟各分单进程和八进程。进程 CPU 按单核 100% 计算，
每个窗口使用进程 CPU tick 差除以实际墙钟时长，取三个窗口的中位数。
RSS 与 PSS 来自每次采样时所有网关进程的和，RSS 可能重复计算共享页。
临时占用为私有工作目录内对象的分配块。ARMv7 的数值包含 QEMU，模拟上游、
采样器和容器其余进程不计入网关数值。未安装正式应用，无设备净增量或整机余量数据。

四个空闲组使用独立网络空间，在同一开发机同时运行，负载对照也在此期间执行。
同一架构的单进程与八进程压测依次执行。共享映射页会影响 PSS 分摊，其他进程会影响调度。
因此使用本次同负载结果比较方案，禁止将其当作 Go 或 Go+ 的性能验收。

### 冷启动

每组 10 次，全数就绪并正常退出。每次新建进程，未清理宿主页缓存。
从启动整组到所有实例返回已认证非空目录，含启动、轮询和身份检查。
退出从向整组发送终止信号到全部回收。各进程就绪时的 VmHWM 加总取最大值，
该数值只表示各自启动高水位之和。

| 环境 | 就绪 P50 / P95 ms | 退出 P50 / P95 ms | 就绪 PSS 中位 KiB | 启动 VmHWM 之和最大 KiB |
| --- | ---: | ---: | ---: | ---: |
| AMD64 单进程 | 53.749 / 54.468 | 114.003 / 115.824 | 32,274 | 73,676 |
| AMD64 八进程 | 60.120 / 65.395 | 113.731 / 113.758 | 239,995 | 567,584 |
| ARMv7 模拟单进程 | 524.563 / 576.286 | 163.647 / 163.762 | 61,053 | 103,156 |
| ARMv7 模拟八进程 | 649.639 / 693.610 | 19.581 / 31.458 | 489,572.5 | 824,332 |

### 空闲资源

每组重新启动三轮，每轮 600 秒，无客户端推理请求。就绪后立即采样，再每秒一次，
按相邻采样的单调时间差估算缺口，不补点。合计 12 个窗口、7,212 个样本，进程均正常退出。
私有盘占用含临时配置和测试捕获的进程输出，不包含只读程序。CPU 使用三个窗口的中位数。

| 环境 | 样本数 | 缺样数 | CPU 中位 % | RSS / PSS 峰值 KiB | 临时峰值 B |
| --- | ---: | ---: | ---: | ---: | ---: |
| AMD64 单进程 | 1,803 | 0 | 0.003 | 77,856 / 39,127 | 8,192 |
| AMD64 八进程 | 1,803 | 0 | 0.030 | 586,540 / 274,415 | 65,536 |
| ARMv7 模拟单进程 | 1,803 | 0 | 0.025 | 107,392 / 68,554 | 8,192 |
| ARMv7 模拟八进程 | 1,803 | 0 | 0.097 | 825,168 / 514,856 | 65,536 |

### 并发与临时存储

每档 3 轮，每轮连续请求 60 秒，含最后请求收尾。请求 4 KiB，首段与余下内容间隔 150 ms。
1 路调用 Chat，2 路增加 Messages，4 路再增加 Gemini 与 xAI Responses。
每路交替使用该厂商的两个账号。每 500 ms 及收尾采样，首段与完成分位数按成功请求合并，
P50 为中位数，P95 取升序第 `ceil(0.95 × n)` 个。首段从发起请求到首个非空文本，
完成测至流结束和本地连接关闭，含回环 TLS 和测试端读写。上游峰值按处理函数同时在途数统计。
各档观测峰值均等于客户端路数，不代表实际云端生成并发。

| 环境 | 路数 | 成功数 | 完成次/s | 首段 P50 / P95 ms | 完成 P50 / P95 ms | CPU 中位 % | RSS / PSS 峰值 KiB | 临时峰值 B |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| AMD64 单进程 | 1 | 1,191 | 6.603 | 1.048 / 1.402 | 151.302 / 151.686 | 0.832 | 91,892 / 52,301 | 167,936 |
| AMD64 单进程 | 2 | 2,367 | 13.132 | 1.666 / 2.908 | 151.977 / 153.164 | 2.430 | 94,152 / 54,575 | 471,040 |
| AMD64 单进程 | 4 | 4,743 | 26.297 | 1.482 / 2.750 | 151.867 / 152.994 | 4.008 | 96,884 / 57,147 | 1,298,432 |
| AMD64 八进程 | 1 | 1,188 | 6.593 | 1.322 / 1.574 | 151.586 / 151.930 | 1.015 | 621,700 / 287,458 | 225,280 |
| AMD64 八进程 | 2 | 2,367 | 13.122 | 1.825 / 2.988 | 152.201 / 153.230 | 2.578 | 653,032 / 309,926 | 528,384 |
| AMD64 八进程 | 4 | 4,742 | 26.285 | 1.422 / 2.869 | 151.737 / 153.120 | 4.589 | 738,836 / 376,233 | 1,355,776 |
| ARMv7 模拟单进程 | 1 | 1,150 | 6.382 | 5.107 / 8.205 | 156.104 / 159.324 | 5.747 | 128,452 / 89,852 | 163,840 |
| ARMv7 模拟单进程 | 2 | 2,252 | 12.488 | 9.175 / 16.157 | 160.321 / 166.976 | 16.031 | 136,056 / 97,369 | 454,656 |
| ARMv7 模拟单进程 | 4 | 4,529 | 25.099 | 7.023 / 14.522 | 157.953 / 165.249 | 29.971 | 144,484 / 106,252 | 1,241,088 |
| ARMv7 模拟八进程 | 1 | 1,145 | 6.353 | 5.690 / 9.150 | 156.591 / 160.198 | 6.257 | 876,640 / 538,926 | 225,280 |
| ARMv7 模拟八进程 | 2 | 2,225 | 12.347 | 10.211 / 18.796 | 161.240 / 169.538 | 19.123 | 926,564 / 581,493 | 512,000 |
| ARMv7 模拟八进程 | 4 | 4,520 | 25.058 | 7.197 / 14.377 | 158.187 / 165.237 | 32.322 | 1,040,592 / 681,473 | 1,294,336 |

36 个窗口共 32,419 次成功，0 次失败，32,419 次上游尝试，无采样缺口。
四路时，八进程相对单进程的峰值 PSS 在 AMD64 约为 6.58 倍，在 ARMv7 模拟约为 6.41 倍。
合成负载的完成速率接近。**以节省内存为目标应优先复测单进程，当前两个模式均不准入。**

另有 Chat 单项大小测试，4 KiB 和 64 KiB、普通和流式每组每项 30 次，
共 480 次均通过，测试仅核实数据完整性，不加压。历史 09、19 的回环节奏、
上游内容、处理器及设备负载不同，不能直接按每秒完成数排在同一张性能榜。

## New API RelayKit 独立组件评估

**可独立编译，适合作为转换库候选。** `relaykit/` 可以避开主模块的 ARM32 额度计算限制。
它不提供独立的 HTTP 网关。完整转发、账号隔离、计量等价和升级兼容仍待验证。
本节是[第 11 项 New API](ai-dashboard-library-evaluation.md#11-new-api)的子模块复核，
保留原来的 31 个项目、14 个网关排序、16 张专项表及 58 份发行样本统计。

### 组件边界

| 核对项 | 主仓 `relay/` | 独立 `relaykit/` |
| --- | --- | --- |
| 构建边界 | [转发上下文](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/relay/common/relay_info.go#L3-L26)直接引用主模块 `common`、计费及配置，主仓转发还依赖渠道、模型与服务层 | [独立 go.mod](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/relaykit/go.mod)要求 Go 1.25.1 及以上。关闭工作区后，用 `go list -deps` 核到的运行模块不含主仓、Gin 或数据库驱动 |
| 运行职责 | 结合 New API 宿主处理 HTTP、请求分发和渠道适配，仍受[主模块限制](#原版构建与来源) | [公开转换接口](https://pkg.go.dev/github.com/QuantumNous/new-api/relaykit/relayconvert)处理四种格式的请求、普通响应和流事件。HTTP、SSE 收发、鉴权、凭据、选路、取消、计费和持久化由宿主负责 |
| 版本与升级 | [主仓依赖清单](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/go.mod#L170-L182)声明 v0.3.8 并用 `replace` 指向同一提交中的 `./relaykit` | 独立标签 `relaykit/v0.3.9` 与主仓 rc.53 快照分别固定。两份源码存在差异，禁止按主仓声明的版本号混用 |

### 独立构建与上游测试

在开发机隔离容器中使用 Go 1.26.10。将固定源码及依赖预置在私有内存盘，关闭网络、Go 工作区和 CGO。
分别在 Linux AMD64 原生环境和 QEMU 用户态 ARMv7 环境运行原有测试。
每个顶层测试函数只计一次，排除子用例和 `TestMain`，每版本、每架构各执行一轮。

| 模块来源 | 文件数 | 展开 B | 展开 MiB | AMD64 构建 | AMD64 通过 / 总数 | ARMv7 构建 | QEMU ARMv7 通过 / 总数 |
| --- | ---: | ---: | ---: | --- | ---: | --- | ---: |
| [RelayKit v0.3.9](https://github.com/QuantumNous/new-api/tree/5456425f98d8c64a5caedfd6e1398339c7edbc46/relaykit) | 163 | 1,487,309 | 1.42 | 通过 | 219 / 219 | 通过 | 219 / 219 |
| [New API v1.0.0-rc.53 内置 RelayKit](https://github.com/QuantumNous/new-api/tree/0143253591179419b6a1a374ee8e350018dd6c66/relaykit) | 164 | 1,506,227 | 1.44 | 通过 | 221 / 221 | 通过 | 221 / 221 |

四组顶层测试失败、跳过均为 0，两版 `go mod verify` 通过。展开量是 Go 模块归档内的文件字节和，
含测试及预期快照。未构建完整宿主，无法从中推算可执行文件大小、安装增量、CPU、内存或吞吐量。

| 版本 | Go 模块 ZIP SHA-256 | 测试前后源文件清单 SHA-256 |
| --- | --- | --- |
| v0.3.9 | `2f55c4267567beee50c734980cae6d64458cc60a66b113088d306f4ebc56cae6` | `0c88a4fd26944a4dcebfc6c9ffb32035eaa42c91924ad6ee3d5d71723b71e289` |
| rc.53 快照 | `c195d55d26c367ae2e9fa658e2c8b57975e58bbfd230111da8036bf703b64c27` | `ff67374ecff6db9ab41181b9da09493fd26342f9bc9ad7601a67031ba83810fb` |

归档来自 Go 模块代理。复核模块 `github.com/QuantumNous/new-api/relaykit` 时分别按
`v0.3.9` 和提交 `0143253591179419b6a1a374ee8e350018dd6c66` 解析版本。
第一列摘要取自模块 ZIP 原始字节。去除模块归档顶层前缀后，
沿用[源文件清单口径](#原版构建与来源)。两版本各自的清单在测试前后均一致。
对照 [v0.3.9 清单](https://github.com/QuantumNous/new-api/blob/5456425f98d8c64a5caedfd6e1398339c7edbc46/relaykit/go.mod)
与 rc.53 的实际导入，直接运行依赖为 `moego` v0.1.0-alpha.5、`uuid` v1.6.0 和 `lo` v1.53.0。
传递依赖 `x/text` 分别为 v0.35.0 和 v0.41.0。`testify` v1.11.1 用于测试。
上游 README 仍列出 `gjson`、`sjson`，本次以固定源码和依赖输出为准。

### 四种协议的转换路径

下表按[转换注册表](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/relaykit/relayconvert/text_converter_registry.go#L49-L252)
静态核对。行是客户端格式，列是目标上游，格内为**请求步数 / 返回步数**，返回沿反方向查表。
1 表示直接转换，2 表示在程序内经 Chat 表示转换两次，不会因此额外调用 OpenAI。
同格式直传不计入 12 个方向。

| 客户端格式 | Chat | Responses | Messages | Gemini |
| --- | ---: | ---: | ---: | ---: |
| Chat | — | 1 / 1 | 1 / 1 | 1 / 1 |
| Responses | 1 / 1 | — | 1 / 2 | 1 / 2 |
| Messages | 1 / 1 | 1 / 1 | — | 2 / 2 |
| Gemini | 1 / 1 | 2 / 2 | 2 / 2 | — |

[上游分级](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/relaykit/README.md#L7-L18)
将 Chat 与 Responses 双向标为 `good`，Messages 与 Gemini 双向标为 `discouraged`，
其余八个方向为 `fair`。两版的[固定快照测试](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/relaykit/relayconvert/golden_test.go#L290-L369)
各自覆盖请求 4、普通响应 8、流事件 12 个方向。该计数只覆盖这三组快照。
本项目尚未对 RelayKit 做 12 个方向的普通与流式端到端验收，不能套用 CLIProxyAPI 的 11/12 结果。

| 功能 | 原版接口与边界 | 仍需核验 |
| --- | --- | --- |
| 转换诊断 | `ConvertRequest`、`ConvertResponse` 返回 `Steps`、`Quality` 和 `Diagnostics`。请求的 `ToolLossPolicy` 默认 `allow`，`safe` 拒绝错误级损耗，`strict` 拒绝全部诊断 | 响应及流式路径仍会返回结果与诊断，不能依赖请求开关阻止所有内容丢失 |
| 工具与多模态 | 函数工具可传递定义、调用和结果。部分工具需状态还原，无法表示的能力产生诊断。部分图片或文件转换需要宿主提供 `SetMediaResolver` | 核对函数参数、调用标识、并行顺序、文件类型与内容。未授权的外部地址禁止下载 |
| 流式与计量 | 每条流独立维护 `ResponseStreamState`，按事件转换，结束时调用 `FinalizeStreamResponse`。`dto.Usage` 保存统一计数，`BillingUsage` 标识来源和上游结构 | 分别核对原始事件、累计状态和客户端最终字段。测缓存分项、推理 Token、取消、异常终态和缺失值 |

### 流式计量为何未通过

场景是 **Gemini 客户端调用 Claude Messages 上游**。请求为 Gemini → Messages，
响应为 Messages → Gemini，因此复核文件名为 `claude_to_gemini`。
两版的[测试输入](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/relaykit/relayconvert/golden_test.go#L257-L264)
和[客户端预期输出](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/relaykit/relayconvert/testdata/golden/stream/claude_to_gemini.golden.json#L43-L60)
分别相同，均在原版上游测试中通过。

| 证据 | 输入 Token | 输出 Token | 总 Token |
| --- | ---: | ---: | ---: |
| Claude `message_start` | 4 | 0 | 未提供 |
| Claude `message_delta` | 未提供 | 2 | 未提供 |
| 按本项目要求合并 | 4 | 2 | 6 |
| Gemini 末事件预期快照 | 0 | 2 | 2 |

末增量未提供输入数，不能据此清空起始事件的 4。快照校验比较的是客户端事件值，
因此匹配上游快照仍少报 4 个输入 Token。两版该输出文件的 SHA-256 均为
`37bec6e3a793c65759bbfab4a75878b45f80e69103f0b7add537e8276ce92d44`。
这组 4 / 2 数据独立于前文 CLIProxyAPI 的 13 / 7 合成请求。

源码显示，[流状态](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/relaykit/relayconvert/response_registry.go#L667-L671)
通过 `MergeUsageNonZero` 保留已有计数，但[Claude 转 Chat](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/relaykit/relayconvert/response_registry.go#L1156-L1174)
把当前事件的用量附给中间结果，[Chat 转 Gemini](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/relaykit/relayconvert/internal/oai_chat/to_gemini_chat_resp.go#L311-L321)
可直接据此生成客户端事件。主仓[原生 Claude 分支](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/relay/channel/claude/relay-claude.go#L128-L145)
有补齐末增量的逻辑，[Gemini 分支](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/relay/channel/claude/relay-claude.go#L188-L202)
先转换后更新宿主统计。仅凭内部有累计状态，不能认定客户端或最终账单已正确。
未实测完整 New API 账本，也未验证自研宿主能否消除差异。

### 复核方法与升级约束

分别在固定版本的模块根执行，使用隔离环境内已校验的依赖和 QEMU 8.2.2 系。
以下命令假定静态模拟器以 `qemu-arm` 名称位于搜索路径。保持源码只读，不传快照更新参数。

```sh
export GOWORK=off CGO_ENABLED=0 GOOS=linux GOARM=7 GOTOOLCHAIN=local
GOARCH=arm go list -mod=readonly -deps -f '{{if .Module}}{{.Module.Path}}{{end}}' ./... | sort -u
GOARCH=amd64 go build -mod=readonly -trimpath ./...
GOARCH=amd64 go test -mod=readonly -count=1 -p 2 -json ./...
GOARCH=arm go build -mod=readonly -trimpath ./...
GOARCH=arm go test -mod=readonly -count=1 -p 2 -exec 'qemu-arm -cpu cortex-a15' -json ./...
go mod verify
```

从测试 JSON 中筛选有 `Test` 且名称不含 `/` 的结束记录，按 `pass`、`fail`、`skip` 分别计数。
本节保存汇总、摘要和上游样本定位，未留存逐条测试输出。`gateway-results.json` 仅记录 CLIProxyAPI。

RelayKit 遵循 [AGPL-3.0](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/LICENSE)，
正式集成前按实际组合与分发方式复核[上游声明](https://github.com/QuantumNous/new-api/blob/0143253591179419b6a1a374ee8e350018dd6c66/NOTICE)。
上游提示 v0.x 的接口与序列化格式可能变化。若采用，固定模块版本和摘要，保留原件，
升级时重建宿主并回归 12 个方向及计量反例，再由原厂 Apps 手动升级整包。宿主的后续选型见[应用设计](ai-dashboard.md#产品选型与准入顺序)。

## 失败后的路线对比

准入要求同时满足协议、计量、授权、隔离和稳定运行。当前没有达到该标准的方案。
下表比较继续验证的成本。已运行完整 CLIProxyAPI 的两种进程模式和 RelayKit 的原版库测试。
新增依赖和自研工作均待确认。

| 候选 | 已有能力与来源 | 需自研或解决的问题 | ARMv7、升级和验证成本 |
| --- | --- | --- | --- |
| **原版 RelayKit 配合自研宿主** | Go，AGPL-3.0，具备四种格式转换、分步诊断及累计用量接口 | 宿主承担传输、鉴权、选路、状态和计费。须验证原始计量、流状态和下游输出一致，不能修改库或由测试端补值 | 库构建通过，宿主体积与运行开销待测。升级需重建宿主、复核许可及协议回归，维护量中高。优先验证，未批准 |
| 完整 New API 或直接引用主仓 `relay/` | 渠道、管理与账本集成度较高 | 直接引用仍引入主模块及额度代码，需上游解决 32 位兼容性 | 主仓发布与数据库升级联动，阻塞解除前不选用 |
| 暂停选型，等待上游发布修复 | 保留现有完整 CLIProxyAPI 无插件服务，复用其多协议入口、选择器和冷却 | 等待流式计量、背景联网控制等上游改进。仅调整账号数量无法解决转换缺陷 | 维护量最小。抽查 [v8.1.34 对应转换文件](https://github.com/router-for-me/CLIProxyAPI/blob/v8.1.34/internal/translator/claude/gemini/claude_gemini_response.go)与 v8.1.32 摘要相同，版本刷新启动调用仍在。新版本未构建或运行，不能推断已有修复 |
| 仅用 CLIProxyAPI [转换 SDK](https://pkg.go.dev/github.com/router-for-me/CLIProxyAPI/v8/sdk/translator) | Go，MIT。能调用请求、普通响应和流事件变换，主应用可独立管理权限与网络 | 复用相同转换器会保留本次用量缺口。须另审是否允许在应用层读取获准的原始上游计量、校核转换结果和拒绝有损组合 | 仍要交叉构建，实测完整网关的体积和 PSS 不能套用。每次升级重测全部有向组合、取消和计量，维护量中高 |
| 自研协议适配与选路，复用原版基础库 | 可用系统 HTTPS、SQLite 与凭据保护组件。获准后才考虑按厂商接口维护协议 | 自行负责四类入站、上游授权、增量与累计计数、错误、流中断、工具及模型映射。能独立验证每一跳，不能靠客户端已丢失的信息补数 | 依赖可按功能收敛。无完整实现数据，不能承诺更快或更省内存。业务开发与长期回归量最大 |
| [Inference Gateway v0.71.3](ai-dashboard-library-evaluation.md#09-inference-gateway) 配合应用层 | Go，Apache-2.0，现有 ARMv7 程序 37,224,608 B，历史单机四路合成流可并发 | 模型池轮询无法替代分组冷却，原生透传有限，需补足协议、xAI、权限和计量。不能叠加两套独立重试 | 可复用上游 V7 发布和摘要。跨协议适配验证量大，当前完整条件不满足 |
| [Ferro Labs v1.6.3](ai-dashboard-library-evaluation.md#17-ferro-labs-ai-gateway) | Go，Apache-2.0，目标重试、优先级和冷却有静态依据 | 没有原生 Gemini 入口，Messages 透传也不能证明转换等价。仍需独立处理入站和计量 | 已查 ARM64，ARMv7 构建与隔离待验。网关和协议层各自更新时都须重验 |
| 四家[官方客户端库](ai-dashboard-library-evaluation.md#四家官方-sdk)加自研服务 | Python，报告所查顶层包均为 Apache-2.0。减少部分请求格式和客户端维护 | 四家 SDK 都不提供全套跨协议网关，须自研入站、权限、重试协调与记录。不能由 SDK 获得个人订阅代理权 | 历史设备源的 Pydantic、gRPC 不满足报告所查版本。须核对每项 ABI、安装事务、授权与自动重试，依赖升级负担高 |

若要求保留完整第三方网关并减少自研，建议等待能说明修复的上游版本后复测。
若接受自研宿主，优先验证宿主能否核对原版 RelayKit 的计量结果，再按同一套样本比较完全自研适配。
首要判据是起始事件独有的输入数能否保留到最终回复。所有路线均须满足既定的 12 个方向要求。

程序随包手动升级。独立价目更新需核验定期与手动获取、离线导入和回退。
共享系统包仍须单独触屏确认。验证新版本时重新锁定源、依赖与可执行文件摘要，
对照原版差异和上述每个失败样本，不修改开源库来满足测试。

## 复现与复算

以下为 CLIProxyAPI 的[开发机测试工具](../../_tools/ai_gateway/driver.py)。
RelayKit 单独按[模块复核方法](#复核方法与升级约束)重测。
复算不联网，不执行网关，不触发设备采集。命令从仓库根运行。

```sh
python3 -B -m _tools.ai_gateway replay
python3 -B -m unittest _tools.tests.test_ai_gateway -v
```

如需独立重测，使用 Linux AMD64、Python 3.12、Docker、curl、tar、dpkg-deb、
OpenSSL 及 strace。运行器只读挂载 Ubuntu 24.04 对应的 Python 3.12 及少量动态库，
具体路径和镜像摘要见[容器启动参数](../../_tools/ai_gateway/driver.py)。镜像须已存在，
不从运行环境自动拉取。构建阶段访问上游、Ubuntu 包源和 Go 模块服务。
输入目录必须是仓库外的新目录，运行时不需要主机 Go、QEMU 注册或任何用户账号。

```sh
work="$(mktemp -d)/lab"
python3 -B -m _tools.ai_gateway prepare --work "$work"
python3 -B -m _tools.ai_gateway verify --work "$work"
python3 -B -m _tools.ai_gateway suite --work "$work"
python3 -B -m _tools.ai_gateway pack --work "$work" --report "$work/report.json"
python3 -B -m _tools.ai_gateway replay --report "$work/report.json"
```

- `prepare` 校验下载、按固定版本解出工具并两次离线编译。源码、编译缓存和 ELF 留在专用工作目录，
  禁止提交或直接用于发布。`verify` 复核输入文件、字节摘要和 ELF。无匹配来源时停止，不自动换版本。
- `suite` 只运行固定的两种架构、两种模式及已定义场景。单项复测可在独立新工作目录
  完成 `prepare` 后执行 `collect --arch armv7 --mode pool --phase matrix --work "$work"`，
  命令前缀为 `python3 -B -m _tools.ai_gateway`。已有完整或部分记录禁止覆盖。
- `pack` 只接受完整场景集合，按独立文件写入。[离线复算器](../../_tools/ai_gateway/replay.py)
  校验制品、组合、样本数、窗口长度、计量和失败记录，输出 `eligible` 及分组结果。
  空列表代表没有准入模式。因环境、调度与版本差异，重新实测的数值和非确定性故障次数可能变化。

### 数据字典

本次 `gateway-results.json` 为 2,160,107 B，SHA-256 为
`c67ae7e87b10d187431a5bb320595d2c7a8377deb966d667faa0a9ca1a1843bc`。
主记录覆盖 3,582 个网关进程退出结果，3,581 个退出码为 0，1 个为 2。
退出码异常已计入复核失败，未发现额外凭据副本、诊断正文标记或未登记文件。
三批中断记录另列，不纳入上述退出计数。

| 位置 | 含义 |
| --- | --- |
| `groups` | `amd64` 为官方包，`armv7` 为 QEMU 模拟。`pool` 表示单进程，`split` 表示八进程 |
| `startup`、`idle`、`load` | 冷启动、空闲、并发。`samples` 顺序为相对毫秒、累计 CPU tick 差、RSS KiB、PSS KiB 和临时分配 B。`ticks` 表示每秒 tick 数 |
| `matrix`、`sizes`、`features` | 核心矩阵、大小对照和高级能力。`src` 为客户端，`dst` 为目标，`fullDelta` 单独存放补充对照 |
| `columns` | 每次请求依次记录 HTTP 状态、上游尝试数、上游流式标志、首段 ms、总时长 ms、本地结束至模拟处理完成 ms、问题分类、输入和输出 Token。普通请求按整包读完记录首段 |
| `details` 用量用例 | 在上述请求列后另列缓存和推理 Token。字段不可见记空，HTTP 0 代表未收到状态行。诊断分类仅保留固定英文标识 |
| `network`、`identity`、`faults` | 管理入口和 DNS、并发与轮换、故障注入。`stop` 分列回收时长、退出码和文件检查标记 |
| `switching`、`followup`、`stability` | 切换、带目标编号的重测、禁用图像工具后的冷启动对照。`witnesses` 只存模拟厂商序号及匹配的合成账号序号 |
| `supplement` | 中断的故障批次，保留此前完整轮次、失败类别及可得的上游源码位置，不替代正式样本 |

[历史设备复算](ai-dashboard.md#复算已有结果)仍使用原有工具和 `performance-device.json`。
没有将开发机或 QEMU 的结果合并到历史设备样本。
