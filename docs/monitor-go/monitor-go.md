# Monitor 详细设计

本轮支持和实测机型仅为 NanoKVM Go+。普通 Go 历史样本、兼容代码和原有预算单列。见[本轮候选](#本轮-go-候选核验)。

Monitor 将 NanoKVM 本机、网络设备和当前物理连接的状态放在一条时间轴上，
供维护人员现场查看、持续记录和事后分析。[使用说明](../../monitor-go/README.md)

**版本与状态**

1.0.0，开发中。已完成本机采集、回环服务、模拟端及离线页面回归。
单台 Go+ 已做[隔离短测](../_shared.md#单台-go-隔离短测)、
[原厂安装与电脑浏览器采集](#原厂安装与电脑浏览器采集)。测试应用已清理。
[Go+ 卸载复测](#单台-go-卸载复测)覆盖本机采样和原厂直接移除。基础版 Go、真实手机、桌面原生采集和实体触屏待验。

**第二阶段结论（部分通过）。** 60 秒倒计时内，Go+ 本机与一台 Linux 电脑浏览器
分别回读 60 和 30 个有效样本，两个来源均可回放，三种导出的 98 条记录一致。
11 端压力测试使用合成来源。真实采集、后续启动修复和本机退出修复分属不同构建，
见[实测包与交付包](#实测包与交付包)。

[本轮开发与验收记录](../release-readiness.md#monitor-go)按制品列出功能、实装和性能结果。下文保留历史版本证据。

**首次部署依赖**

| 环节或条件 | 依赖与首次操作 |
| --- | --- |
| 触屏引导 | 原厂 SDK、Python 3、systemd、随包字形，不需要网络 |
| 基础采集 | Linux 内核只读接口。psutil 补充进程、磁盘与传感器，Fastfetch 提供硬件清单 |
| 网页 | iproute2、原厂账号服务、Tornado、cryptography、自有证书与随包 uPlot |
| 按功能补装 | OpenSSH 客户端、adb、Prometheus 解析器、orjson、Zstandard。按本机预演确认 |
| iOS | 随包两个静态 ARM 辅助程序，手机需开放无线配对、开发者服务和所需权限 |

**目录速查**

| 用途 | 位置与归属 |
| --- | --- |
| 原厂安装根 | `/kvmcomm/apps/monitor-go/`，一个应用独立运行 |
| 持久数据 | `/home/monitor-go/`，配置、凭据与记录隔离 |
| 外置维护 | `/etc/monitor-go/`，保留可独立执行的部署、清理和配置校验程序 |
| 网页入口 | `/kvmapp/server/web/monitor/`，仅两份静态文件 |
| 临时状态 | `/run/monitor-go/` 与 `/run/monitor-go-info/`，服务停止时释放 |

**功能导航**

[专属规范](AGENTS.md) · [应用清单](../../monitor-go/app.json) · [触屏入口](../../monitor-go/main.py) ·
[离线预览](../screenshots/touchscreen-menus.html#monitor) · [接口权限](#通信边界与请求约束) ·
[文件格式](#压缩记录与分析) · [依赖对比](#依赖决策与替代方案) · [iOS 助手安全更新](#原生依赖安全更新) ·
[存储选型](#存储与导出选型依据) · [存储复测](#存储格式与导出复测) · [验收](#复现与验收)

[实装采集和导出](#原厂安装与电脑浏览器采集) · [视频联测](#原厂视频下的隔离联测) ·
[卸载与差异](#实机卸载与差异核对) · [分项验收](#验收范围与证据)

**进度矩阵**

| 章节 | 当前范围 | 状态 |
| --- | --- | --- |
| [01 应用定位与总体架构](#01-应用定位与总体架构) | 采集、展示和归档隔离 | 已实现 |
| [02 服务生命周期与状态管理](#02-服务生命周期与状态管理) | 独立自启、后台与存储开关 | 已实现 |
| [03 核心功能与算法设计](#03-核心功能与算法设计) | 多端采样和换源 | 开发中 |
| [04 设备端界面与菜单](#04-设备端界面与菜单) | 四向菜单和运维入口 | 已实现 |
| [05 网页端界面与双端交互](#05-网页端界面与双端交互) | 管理仪表盘、配对和回放 | 已实现 |
| [06 接口、通信与权限控制](#06-接口通信与权限控制) | 同源认证和受限上报 | 已实现 |
| [07 配置、数据与文件系统](#07-配置数据与文件系统) | 压缩帧与三种导出 | 已实现 |
| [08 系统变更、诊断与异常恢复](#08-系统变更诊断与异常恢复) | 异常处理及容量边界 | 已实现 |
| [09 第三方依赖与技术选型](#09-第三方依赖与技术选型) | 运行依赖、存储与导出选型 | 开发中 |
| [10 安装、升级与卸载](#10-安装升级与卸载) | Go+ 原厂安装、重装、挂载与清理已分项验证 | 已实现 |
| [11 资源预算与性能实测](#11-资源预算与性能实测) | Go+ 与真实电脑浏览器、隔离 11 端和原厂视频 | 开发中 |
| [12 隐私、测试与发布验收](#12-隐私测试与发布验收) | 分环境回归与隐私审计 | 开发中 |

**使用限制**

[原厂硬件](https://wiki.sipeed.com/hardware/zh/kvm/NanoKVM_Go/quick_start.html)主口接收视频并模拟外设。
一根线无法直接给出目标系统全部内部负载。需要对端已有服务或浏览器主动配合。
目标必须能通过内网 IPv4 到达。移动浏览器受系统冻结限制。应用不修改调试开关、
驱动、原厂网络或视频服务。硬件算力规格、实时利用率和采集链路状态分列。

[触屏图库](../screenshots/touchscreen-menus.html#monitor) · [网页图库](../screenshots/web-menus.html#monitor)

## 01 应用定位与总体架构

**已实现**　本机、远端、展示和写入分离。监控项参考
[KVM Status](https://github.com/JoshuaAFerguson/NanoKVM-Go-Apps/tree/main/kvm-status)。
物理链路只对应用户指定的当前设备，切换 KVM 不自动重命名历史。

### 模块职责与信任边界

| 模块 | 输入及职责 | 输出与约束 |
| --- | --- | --- |
| [调度服务](../../monitor-go/monitor/server.py) | 维护每设备截止时间与独立任务 | 统一样本、缺失原因和错过次数 |
| [本机](../../monitor-go/monitor/collect.py)、[远端](../../monitor-go/monitor/remote.py)、[手机](../../monitor-go/monitor/mobile.py) | 读取已授权数据 | 仅固定查询，人员不提供可执行表达式 |
| [配置](../../monitor-go/monitor/store.py)、[记录](../../monitor-go/monitor/records.py) | 串行配置修订和分帧写入 | 原子设置、按时间索引、只读回放 |
| [设备面板](../../monitor-go/monitor/screen.py)、[网页服务](../../monitor-go/monitor/web.py) | 私有套接字或认证 HTTPS | 共享状态，配对上传端不具备管理权限 |

```mermaid
flowchart LR
    local[Linux 本机] --> sampler[每设备采集]
    targets[SSH 与指标服务] --> sampler
    mobile[ADB 与无线配对] --> sampler
    browser[限权浏览器] --> sampler
    sampler --> state[最新状态与短期曲线]
    state --> panel[SDK 触屏]
    state --> web[认证管理页]
    sampler --> archive[单写入队列]
    archive --> export[分段历史与转换]
    export --> web
```

## 02 服务生命周期与状态管理

**已实现**　独立自启、后台与存储开关。

[面板](../../monitor-go/monitor/screen.py)固定安装目录、入口和清单的对象身份。旧安装消失或换包时自行退出。
采集、纯监控和存储开关独立。退出触屏不改变存储选择，已触发的记录按原条件封存。

主服务和核算助手使用 45 秒启动上限。触屏先试连私有套接字，确需启动时通过
已登记的安装器请求一次，等待套接字约 60 秒，退出面板可结束等待。
收到停服信号后，禁止新会话，释放触屏和安装任务的长连接，等待监听结束，
再停止采集和封存。仅断开触屏不会中止独立安装任务。

采用[公共生命周期](../_shared.md#运行开关与退出)。新装 `autoStartEnabled=false`、
`backgroundEnabled=true`。原合并值拆成两项，原 `bootRecord` 不再执行。过去开启者看到
重新授权提示，须手动开启存储。按同一 revision 提交 `settings`，只修改指定的开关或物理设备。
触屏或网页明确停止监控后停止采样，后台运行只维持管理服务。

### 状态转换与退出语义

**完全退出后重开**（已实现，实机待验）。按[公共重开流程](../_shared.md#完全退出后重新打开)等旧实例收尾，
由新面板重连或启动，保留原自启和后台开关。重新采集已配置设备。有持续存储偏好时另开记录。已取消的倒计时及本次预约不续写。
验收时分别从触屏、网页退出后立即打开，核实实例更换、网页重新认证、业务回读及旧客户端停止重连。

| 输入 | 结果 |
| --- | --- |
| 首次安装 | 只启动路径监测，业务未启动。触屏异步请求受信安装器启动 |
| 会话已运行，关页、隐藏、锁屏或断网 | 后台默认开启，持续采集。关闭后台后普通监控按界面规则收尾，已开始的限时录制继续到封存 |
| 关闭开机自启 | 只取消下次开机启动，不改变后台和存储 |
| 手动停止监控 | 结束各通道、同步最后一个完整帧。开启常驻时继续提供管理界面 |
| 已停止且常驻关 | 没有使用者时可停服，最后一个管理网页断开有 30 秒重连期 |
| 开机判断 | 校验部署与配置，仅 autoStartEnabled 开启时启动，按独立存储偏好判断是否记录 |
| 异常退出 | systemd 按失败策略拉起，扫描已提交前缀。新记录使用独立会话编号，手动记录不会冒充连续记录 |

```mermaid
stateDiagram-v2
    [*] --> Stopped
    Stopped --> Sampling : 触屏打开或开机授权
    Sampling --> Recording : 手动或自动记录
    Recording --> Sampling : 到期或结束
    Sampling --> Sampling : 隐藏或关页
    Recording --> Recording : 隐藏或关页
    Recording --> Idle : 明确停止并封存
    Sampling --> Idle : 明确停止
    Idle --> Sampling : 再次启动
    Idle --> Stopped : 无任务无常驻且界面退出
```

[生命周期](../../_shared/lifecycle.py)使用独立的面板、网页和补装任务集合。
关闭后台时，普通采集、存储和采集端连接均不持有管理会话。只在触屏或可见管理页打开时请求容量检查。
删除或更换安装根触发停服，独立检查服务核验后收尾。

### 分阶段启动与复检

**已实现，性能单列验收。** 本机首样本和首份硬件清单分别验证。已配置的 SSH、ADB、Prometheus 按实际来源检查，SSH 身份不缓存。
未使用工具列为选用时检查。曲线、进程和硬件详情按视图构造，触屏只取最近 48 点。连续同列样本复用列摘要，分段或字典重置后仍写入必要的列定义。
核对本机有效指标、记录状态、已启用采集任务及对应依赖。真实终端和合成来源分开统计。

[触屏入口](../screenshots/touchscreen-menus.html#shot-monitor-setup)位于 **菜单 → 依赖**。
管理员可在 **记录与导出 → 启动检查** 查看[桌面](../screenshots/web-menus.html#shot-monitor-startup)和
[窄屏](../screenshots/web-menus.html#shot-monitor-startup-mobile)状态。
强制复检绕过静态缓存，补装仍需独立审批。启动较慢时继续检查，只有实际故障才提示异常。
`data/startup-checks.json` 为 0600 私有缓存，最多 64 KiB，计入程序额度，卸载清除。
[公共时限和资源保护](../_shared.md#分阶段冷启动)适用于首装、升级、再次冷开和自启。

## 03 核心功能与算法设计

**开发中**　采集链路和数据格式已实现，五类远端在不同硬件及系统权限下的字段仍需验证。

### 业务处理与校验

```mermaid
flowchart TD
    timer[单调时钟到期] --> attempt[按设备选择采集器]
    attempt --> ok{取得主通道数据}
    ok -->|是| normalize[归一单位与差分]
    ok -->|否| fallback{自动模式且网页已绑定}
    fallback -->|是| request[按序号请求浏览器]
    request --> normalize
    fallback -->|否| missing[写入缺失原因]
    normalize --> publish[更新短期曲线]
    missing --> publish
    publish --> save{正在记录}
    save -->|是| queue[排队写帧]
    save -->|否| timer
    queue --> timer
```

### 本机与硬件

| 设计项 | 本功能约束 |
| --- | --- |
| 目标与状态 | 已实现逐核、内存、磁盘、网络和系统信息，板载加速器实机待验 |
| 输入、默认值与输出 | 200 至 3600000 ms，默认 1000 ms，输出数值及原始硬件信息 |
| 实现入口 | collect.Local、inventory、slow、Rates |
| 处理顺序 | 先取累计量，再按实际时间求差，合并低频传感器读数 |
| 状态与并发 | 快速采样、每 5 秒传感器和拓扑、每 600 秒清单各自调度 |
| 异常与降级 | 缺少 psutil 保留内核基础读取，首次差分和重置无速率 |
| 取舍与验收 | 对照系统工具和固定计数器，核验重启、热插拔及权限变化 |

CPU 时间取内核前八项之和，空闲包括 idle 和 iowait。忙碌率为一减去空闲增量与总增量之比。
磁盘读写字节、操作数、网络收发除以同源两次观测间隔。读取累计延迟除以操作增量，
无操作时不计算平均延迟。网卡总量排除回环，桥和虚拟口可能重复，分析时可单独选接口。
内存优先使用 psutil 口径，备用为总量减可用量。根卷使用率和各挂载点分别保留。

| 资源 | 来源、单位和限制 |
| --- | --- |
| CPU、RAM、存储 | 每核时间、MHz、负载、缓存、交换区、物理内存及分区。lsblk 获取文件系统、介质、型号、序列号与传输方式 |
| 温度、电源 | thermal 和 hwmon 读取摄氏度、转速、电压和功率。电池目录保留内核原始字段与量纲。总览温度为有效传感器最高值 |
| GPU | Linux DRM 可读忙碌率和显存，桌面可用现有 NVIDIA 查询或 Windows GPU 引擎计数器。各引擎并发不能简单求和 |
| NPU | 仅在驱动提供数据时读取。Intel 累计忙碌微秒除以实际微秒间隔，板载统计仅读已有输出。Go 基础版无板载 NPU |
| Wi-Fi 与网络 | 地址、路由、DNS、接口名、MAC、MTU、信道频率、SSID、BSSID、协商速率、信号和收发错误。虚拟接口与实体并列 |
| 屏幕与 USB | DRM 模式、EDID、USB 树与设备属性。另读视频输入宽高、可读的 fps 节点和 UDC 状态。输入信号和系统显示配置独立 |
| 固件和原厂服务 | DMI、内核、系统、板型、运行时长与能读取的服务状态。读取失败不重启、改驱动或开启调试 |

[原厂视频尺寸接口](https://github.com/sipeed/NanoKVM-Go/blob/f2a142874e9d1e6be697a45d19de0aca5f489443/server/common/screen.go)只确认宽高。
显示刷新率、视频帧率与浏览器渲染频率互不替代。传感器无权限、驱动未开放、
健康或功率计数器缺失时不能推断硬件故障。

### 多设备与切换

| 设计项 | 本功能约束 |
| --- | --- |
| 目标与状态 | 已实现 10 个远端独立调度，ADB 与浏览器切换已模拟验证，原生手机链路待验 |
| 输入、默认值与输出 | 每端 1 至 3600 秒，默认 5 秒。输出设备键、来源、质量、实际起始时间、耗时与指标 |
| 实现入口 | Agent.poll、Desktop、Android、IOS、Browsers 和 parse_prom |
| 处理顺序 | 主动读取、失败退避、自动模式请求已配对浏览器、恢复后切回 |
| 状态与并发 | 每通道单独截止，跨设备错峰，后台主动请求网页，重复序号不更新 |
| 异常与降级 | 权限拒绝、超时、离线、无接口、解析错误与回退分别标识。缺失时曲线断开 |
| 取舍与验收 | 免装采集端，代价是平台字段不完全相同。验证地址更换、授权撤销及数据归属 |

| 平台 | 实际路径与条件 |
| --- | --- |
| Linux | SSH 调用系统 shell 固定脚本，读取 procfs、sysfs、lsblk、ip 和现有驱动工具。无图形会话时显示器信息可能缺失 |
| Windows | OpenSSH 调用非交互 PowerShell。CIM 返回内存、CPU、卷、网络、GPU、硬件与进程计数器。驱动未注册的引擎为空 |
| macOS | 远程登录、top、vm_stat、iostat、netstat、system_profiler、ioreg。内存以可回收页面作估算，保留系统原始信息 |
| Android | 无线调试连接端口与一次性配对端口分开，单端独立 ADB 服务和运行目录。使用定向 dumpsys、wm、getprop、ps 和可读内核接口 |
| iOS | [原生助手](../../monitor-go/native/src/main.rs)发布临时配对服务，限制选定地址，用户在手机确认。通过加密配对、用户态隧道、RSD 和 Sysmontap 请求实际可用属性 |
| Prometheus | 明确配置 HTTP 或 HTTPS 端点，不跟随重定向。内置 node、windows、DCGM 部分字段与自定义标量映射。不会保存任意标签或响应全文 |
| 浏览器 | 每次请求包含序号，仅接收屏幕、窗口、平台、浏览器、逻辑核心、内存提示、连接及电池等允许字段。屏幕单位为 CSS 像素 |

采样计划基于单调时钟。超期跳过已错过的时隙并累计 missed，避免集中补采。
自动模式中主通道失败后尝试浏览器，主通道重试至少间隔约 3 秒，浏览器接入立即唤醒采样，
仍遵守实际采样节拍。切换时不将旧端差分基线应用到另一路。

#### 采样有效性与恢复

每个采集器独立维护样本有效性。主通道失败后清除网络、存储、CPU 和 Prometheus
计数器基线，漏采后在下次查询前清除。恢复后的首帧仅建立新基线。
单核消失再出现、累计工作量回退、PID 复用和退出均不继承旧值。
切换数据源、发生漏采时在下一帧记录 `gapBefore`。实时与历史图的 `breaks`
列出这些时间点，网页绘图时才插入空点。真实样本仍保留最近 600 个。

设备状态与样本用 `lastSuccessMs`、`recoveredAtMs` 记录最近有效样本与主通道恢复时刻，
`missedSamples`、`failedSamples` 分别累计错过的采样时隙与未取得读数的轮次。
计数范围是本设备当前采集器的运行期。浏览器接管时继续显示 `primaryError`。
旧记录没有新字段时按原样读取，不补造成功时间。过期的当前读数不再显示为实时值。

[iOS 适配器](../../monitor-go/monitor/mobile.py)按整帧替换，CPU 为零时保留零，
缺失时清掉旧值。整机和进程分别消费同一最新帧，每类最多一次。进程列表为空时
显示零项，未返回或权限不足单独提示。开启进程采样时底层流按两个周期较短者读取，
两类展示仍保持各自周期。配对与断开会终止旧连接的待处理请求，迟到回包不能更新新连接。
已在合成帧中验证。真机支持范围和锁屏后的行为待验。

#### 服务私有的 OpenSSH 身份解析

网页上报与本机采集不要求远端账号。本轮 Go+ 固件按本地用户文件查名，动态 UID 查找失败。
[预启动程序](../../monitor-go/monitor/ssh_identity.py)以本次动态身份运行，已有解析结果直接退出。
缺失时核对私有运行目录、UID、GID 和 0700 权限，原子发布单条不可登录记录。
`/run/monitor-go/ssh-identity.tmp` 只用于写入，`/run/monitor-go/ssh-identity` 归本次动态用户、模式 0600。
主服务通过 `BindReadOnlyPaths` 仅在自己的挂载命名空间将此文件映射为用户数据库。独立助手和系统用户数据库保持原样。
停服随 RuntimeDirectory 回收。保留身份解析、缺包及自检故障各自的诊断。单次只读版本检查不证明远端采集成功。

### 全进程采样

| 设计项 | 本功能约束 |
| --- | --- |
| 目标与状态 | 可选全部可见进程，已验证大快照跨帧还原 |
| 输入、默认值与输出 | 默认关，每 5 至 3600 秒，默认 30 秒。输出单独的 process 快照 |
| 实现入口 | Local.processes 与各平台进程查询，网页进程页 |
| 处理顺序 | 枚举、收集允许字段、保留快照、按列排序和名称检索 |
| 状态与并发 | 进程查询独立于整机计数。进程 CPU 依赖 PID 和创建时间共同标识 |
| 异常与降级 | 读取中退出的进程跳过。无权读取不伪造 I/O，浏览器与指标端不启用进程枚举 |
| 取舍与验收 | 使用全量可见进程而非排名截断，测试权限、退出、重启和 12000 行回读 |

记录 PID、名称、CPU、驻留内存以及平台可得的启动时间或存活时间、线程数、状态和 I/O。
Linux 与 macOS 远端 ps 使用进程名，CPU 口径沿用 ps。仅本机差分使用持续基线，
多线程进程 CPU 可超过 100%。Windows 返回性能计数器的每秒速率。
不读取进程环境、命令参数、文件内容、网页历史或屏幕图像。

### 压缩记录与分析

| 设计项 | 本功能约束 |
| --- | --- |
| 目标与状态 | 已验证分块记录、压缩回读及三种格式转换 |
| 输入、默认值与输出 | 手动或定时记录，零表示持续，默认导出 JSONL gzip |
| 实现入口 | Archive、Control.recording、Api.download |
| 处理顺序 | 列字典化、按帧压缩、持久化、提交索引、按选定范围转换 |
| 状态与并发 | 一份记录和一个回放或导出任务，转换固定索引前缀，后台可继续追加 |
| 异常与降级 | 缺少 Zstandard 时新记录用 gzip，旧压缩帧需原解码器。写入失败保留已提交前缀 |
| 取舍与验收 | 小帧便于恢复，大快照分片顺序还原。按[选型依据](#存储与导出选型依据)复核写入量、CPU、完整字段、空值和大整数 |

#### 导出文件归属与中断

导出独占一个转换任务。独占创建时保留原始文件描述符，正常写入文件扩展属性。
仅在文件系统返回 ENOTSUP 时继续使用进程内的原始描述符核验。
下载和释放均要求路径与原描述符指向同一设备和 inode，且硬链接数为 1。
文件遭替换时拒绝下载和删除。客户端取消也等待已受理的转换收尾并释放同一文件。
权限错误、空间不足与其他异常仍中止。服务异常退出后无标记的残件保留并报告，
绝不按文件名认领。此处理只涉及临时导出，不改变安装归属、历史记录或保留根的检查。

#### 纯监控、持久存储与预约

默认 `storeDataEnabled=false`。纯监控时仅更新内存中的最新状态、硬件、进程与每设备最近 600 个曲线点，
不创建采样文件和索引。已保存记录仍可查询导出。配置变更和脱敏事件沿用程序目录。
触屏和网页 `record` 操作携带当前修订和持续秒数，0 为持续存储，停止状态会一并启动监控。
`finish` 立即封存并持久关闭，继续纯监控。`stop` 结束监控和记录，保留存储偏好。到期自动持久关闭。
旧 `storeUntilMs` 非零时记录中断并清除旧授权，不按原截止时间续录。写入错误停止落盘，保留完整前缀并提示，
同一会话不循环重试。状态分别给出存储选择、实际 `recording`、剩余秒数和 `recordError`。

触屏或网页 `POST /api/v1/schedule` 遵循[公共定时预约](../_shared.md#录制定时与预约)。
预约保存在 `data/schedule.json`。触发时若监控已停止则启动采样，存储只对本场生效。
开始时服务未运行则下次打开提示定时失败，即使仍在计划时段内也不补录。忙时跳过该场，后续重复保留。
倒计时从受理起用单调钟计算，准备耗时计入。定时场次以设备日历的结束时刻为准。
限时录制的临时保活覆盖写入队列和封存。到期或手动结束后恢复纯监控，若无人且后台关闭则停服。
在采集队列和写入线程分别核对截止点。只有有效 sample 才算采集成功，配置、事件或空快照不能替代。
`history=true` 查看最近 128 条结果，`acknowledge=true` 确认已读。

每 5 秒检查到期写入，或未压缩帧达到 256 KiB 前封存。超过一帧的单条信息按
128 KiB 分片，重组单条上限 16 MiB。每小时或下一帧将令分段超过 64 MiB 时轮换。
帧索引包含最早和最晚时刻、偏移、长度、SHA-256、编码和行数。
先同步数据，再写入并同步索引。读取只处理已提交行，校验失败终止转换，不用空数据填补。

记录按 schema、inventory、sample、process 和 event 分类。时间戳以设备时钟 Unix 毫秒表示，
plannedMs 和 lateMs 标识计划时刻及调度延迟。采样数据用列名序列摘要引用字典。
新建记录写入格式与设备说明，主动请求新硬件信息。不得补写开启前的资源、硬件、进程或历史曲线。
按时间筛选时补带之前最后一份相关硬件配置。导出将样本数值还原为具名字段。

## 04 设备端界面与菜单

**已实现**　SDK 管理刷新和输入。主屏将设备名、CPU、RAM、磁盘和来源放在同一页。
顶部优先显示容量预警和写入错误。详情以原始字段名展示，预绘字形以固定界面词汇为主，
陌生非拉丁文字可能显示替代字符，可到网页查看原文。

[Monitor 卸载](../screenshots/touchscreen-menus.html#shot-monitor-remove)在执行前提示返回原厂 Apps 移除程序。[清理中](../screenshots/touchscreen-menus.html#shot-monitor-done)仅表示操作在途。
成功立即交还触屏，无需再次点击。失败显示未完成，先处理原因再重试。

### 触屏菜单树

```text
Monitor 总览
├── 切换设备 / 资源曲线 / 详情分页（首尾循环，修正原首尾停留）
├── 监控或停止 / 开存储或关存储
└── 设置（右下角固定，统一六组与完全退出）
    ├── 运行设置 → 开机自启、后台运行、在线网页数量（变更均先展示影响并单独确认）
    ├── 网页访问 → 网页端口（4 列数字键盘）、实际地址、路径入口、证书指纹、浏览器配对码
    ├── 存储日志 → 程序、记录、日志与系统余量、清空日志
    ├── 启动检查 → 检查结果、强制复检、依赖检查与独立确认补装（翻页键仅导航）
    ├── 功能设置 → 采样周期、录制计划（倒计时/定时预约/执行记录）、设备配对、刷新硬件
    ├── 应用维护 → 刷新硬件、卸载应用（保留配置 / 二次确认删除配置，历史始终保留）
    └── 完全退出（独立警示色）→ 跳过 30 秒与后台常驻，停止设备采集、封存当前记录并取消进行中限时任务
```

触屏遵守统一最小按键尺寸（普通/分页/确认 ≥48 × 40 px、键盘 ≥36 × 36 px、间距 ≥4 px）与左右 40 px 退出区，`NavStack` 记录调用来源与页码。

| 操作 | SDK 模拟画面 |
| --- | --- |
| 补装 | [预演总量](../screenshots/touchscreen-menus.html#shot-monitor-review) · [软件包明细](../screenshots/touchscreen-menus.html#shot-monitor-package) · [索引异常](../screenshots/touchscreen-menus.html#shot-monitor-blocked) |

[本机资源与运行状态](../screenshots/touchscreen-menus.html#shot-monitor-home)
[被控设备](../screenshots/touchscreen-menus.html#shot-monitor-phone)
[CPU 和内存曲线](../screenshots/touchscreen-menus.html#shot-monitor-curve)
[设备详情](../screenshots/touchscreen-menus.html#shot-monitor-detail)

[离线菜单](../screenshots/touchscreen-menus.html#monitor)由真实 SDK 模拟帧缓冲裁去隐藏边，热点来自按钮的逻辑矩形。
实际面板使用 ctx.width、ctx.height 和 fb.rotate 适配四向显示，保留 40 像素退出边。
刷新上限 16 帧每秒，未变化不重绘，IPC 和运维由单工作线程处理。

[设置菜单](../screenshots/touchscreen-menus.html#shot-monitor-menu)
[采样档位](../screenshots/touchscreen-menus.html#shot-monitor-timing)
[配对入口](../screenshots/touchscreen-menus.html#shot-monitor-pair)
[存储额度](../screenshots/touchscreen-menus.html#shot-monitor-storage)

| 自启与后台 | 定时录制 | 按时长 | 编辑预约 |
| --- | --- | --- | --- |
| [开机自启](../screenshots/touchscreen-menus.html#shot-monitor-auto) | [定时](../screenshots/touchscreen-menus.html#shot-monitor-timers) | [时长](../screenshots/touchscreen-menus.html#shot-monitor-duration) | [预约](../screenshots/touchscreen-menus.html#shot-monitor-edit-time) |

| 临时后台 | 未读执行记录 | 确认失败信息 |
| --- | --- | --- |
| [限时存储](../screenshots/touchscreen-menus.html#shot-monitor-timer-active) | [定时失败](../screenshots/touchscreen-menus.html#shot-monitor-timer-history) | [明确确认](../screenshots/touchscreen-menus.html#shot-monitor-timer-ack) |

## 05 网页端界面与双端交互

**已实现**　桌面、窄屏、录制回放、下载和限权浏览器配对完成本机回环验证。

### 网页界面与菜单

#### 管理网页端口

已实现，触屏 **设置 → 网页访问 → 网页端口** 和认证网页 **设置 → 网页访问** 可修改，默认 19374。
采集端无修改权限。切换后浏览器采集端请用新地址打开 `/report` 并重新配对。保存与恢复默认均需显式提交，重启服务后生效。
手动保存遇到冲突时保留原值，显示原因和建议端口，须再次确认保存。
自动顺延避开全机 TCP 监听、UDP 绑定、其他应用预留及[系统和软件常用端口](../_shared.md#端口避让规则)。
升级按事务迁移命中禁用清单的首选值，保留原端口记录。临时占用只影响实际监听。
`/monitor/` 跳转到实际监听端口，异常时按触屏所列地址直连。

| SDK 触屏 | 桌面网页 | 窄屏网页 |
| --- | --- | --- |
| [触屏端口数字键盘](../screenshots/touchscreen-menus.html#shot-monitor-webport) | [桌面端口设置与实际地址](../screenshots/web-menus.html#shot-monitor-web-port-1280) | [窄屏待生效与自动偏移提示](../screenshots/web-menus.html#shot-monitor-web-port-375) |

以上为本机模拟。网页截图以合成地址演示偏移和待生效同时存在。
使用[公共端口管理](../_shared.md#网页端口与生效时机)，通过 `monitor-go-web-port.socket` 按需调用 `monitor-go-web-port@.service`，
用 `webAccess` 回读，授权的 `webport` 操作单独校验端口修订。
Go+ 已验证默认 HTTPS 19374 监听、原厂会话认证和浏览器上报。
手动换端口、冲突顺延和快捷入口联动仍需两机实测。

#### 管理界面

[管理页](../../monitor-go/assets/web/index.html)首屏选择设备及对比对象。
蓝色和青色表示当前设备，橙色表示对比设备。选取 60、180 或 600 点窗口，
按实际时间合并横轴，通过 uPlot 同步游标。无观测点显示空态。
硬件页搜索任意层级，进程页按列排序与筛选。记录页选择会话、设备与起止时间。

[桌面浏览器同步对比](../screenshots/web-menus.html#shot-monitor-web-desktop)

窄屏把设备区移至顶部，顶栏控件自动换行不横向溢出，限定 SVG 样式作用域，卡片水平切换，图表单列排列。长键名与值可换行，
进程表可以横向滚动；管理页提供响应式设置抽屉（桌面右滑/窄屏全屏，含统一六组与底部「完全退出」，操作键 ≥44 × 44 CSS px），预约日历收拢于历史页。

[窄屏浏览器单列视图](../screenshots/web-menus.html#shot-monitor-web-mobile)

| 功能 | 桌面截图 | 窄屏截图 |
| --- | --- | --- |
| 硬件与系统清单 | [桌面](../screenshots/web-menus.html#shot-monitor-web-hardware) | [窄屏](../screenshots/web-menus.html#shot-monitor-web-hardware-mobile) |
| 进程与资源明细 | [桌面](../screenshots/web-menus.html#shot-monitor-web-process) | [窄屏](../screenshots/web-menus.html#shot-monitor-web-process-mobile) |
| 存储监控数据和时长 | [桌面](../screenshots/web-menus.html#shot-monitor-web-duration) | [窄屏](../screenshots/web-menus.html#shot-monitor-web-duration-mobile) |
| 记录筛选与导出 | [桌面](../screenshots/web-menus.html#shot-monitor-web-history) | [窄屏](../screenshots/web-menus.html#shot-monitor-web-history-mobile) |
| 监控回放与返回实时 | [桌面](../screenshots/web-menus.html#shot-monitor-web-replay) | [窄屏](../screenshots/web-menus.html#shot-monitor-web-replay-mobile) |
| 监控与后台设置 | [桌面](../screenshots/web-menus.html#shot-monitor-web-settings) | [窄屏](../screenshots/web-menus.html#shot-monitor-web-settings-mobile) |
| 浏览器采集设备配置 | [桌面](../screenshots/web-menus.html#shot-monitor-web-device) | [窄屏](../screenshots/web-menus.html#shot-monitor-web-device-mobile) |
| 浏览器配对入口 | [桌面](../screenshots/web-menus.html#shot-monitor-web-pair) | [窄屏](../screenshots/web-menus.html#shot-monitor-web-pair-mobile) |
| 等待原厂登录 | [桌面](../screenshots/web-menus.html#shot-monitor-web-login) | [窄屏](../screenshots/web-menus.html#shot-monitor-web-login-mobile) |
| 监控记录和日志用量 | [桌面](../screenshots/web-menus.html#shot-monitor-web-storage) | [窄屏](../screenshots/web-menus.html#shot-monitor-web-storage-mobile) |
| 采集端配对表单 | [桌面](../screenshots/web-menus.html#shot-monitor-web-reporter) | [窄屏](../screenshots/web-menus.html#shot-monitor-web-reporter-mobile) |

### 双端操作与时序

| 操作 | 设备触屏 | 认证管理网页 | 被控端采集网页 |
| --- | --- | --- | --- |
| 查看资源、切换设备 | 可 | 可 | 无权读取 |
| 采样时间 | 档位 | 精确输入、全进程 | 被动响应 |
| 开始或停止监控、存储 | 可，支持定时和预约 | 可，支持定时和预约 | 无 |
| 常驻与自启 | 两个独立开关 | 与触屏同步，存储单独选择 | 无 |
| 配对 | 浏览器邀请码 | 管理设备、ADB、iOS、撤销 | 仅上报当前浏览器 |
| 回放、导出和删除记录 | 无 | 可，删除单独确认 | 无 |
| 清空日志 | 确认 | 确认 | 无 |
| APT、卸载 | 确认 | 无 | 无 |

```mermaid
sequenceDiagram
    participant UI as 管理页
    participant S as NanoKVM
    participant P as 被控端
    UI->>S: 认证并启动监控
    S->>P: 主动请求样本
    P-->>S: 设备数据
    UI-->>S: 切入后台或离线
    loop 任务仍然运行
        S->>P: 按独立周期采集
        S->>S: 缓存并按需落盘
    end
    UI->>S: 恢复时重验会话
    S-->>UI: 最新状态和短期曲线
```

[浏览器采集页](../../monitor-go/assets/web/report.html)通过[采集脚本](../../monitor-go/assets/web/report.js)
连接受限的 /send 接口。即使不可见仍处理服务端请求，
仅在挂起期间缺少回包。重连时使用标签页内凭据。管理页隐藏暂停渲染和容量轮询，
不发送停止命令。受 [Chrome 生命周期](https://developer.chrome.com/docs/web-platform/page-lifecycle-api)
和 [WebKit 后台策略](https://webkit.org/blog/8970/how-web-content-can-affect-power-usage/) 限制，
冻结或清退的页面无法保证执行，Android 在 ADB 有效时无此依赖。

### 定时录制与预约编辑

在录制页面展开**定时录制与执行记录**，先比对设备时间。选择开始、结束和重复方式，
提交后核对下一次执行时间。列表中的修改和取消仅作用于所选任务。已开始的录制可提前停止。
未读提醒保留至明确确认。插图使用模拟时钟。

| 桌面预约列表 | 窄屏预约列表 |
| --- | --- |
| [桌面预约列表](../screenshots/web-menus.html#shot-monitor-web-calendar) | [窄屏预约列表](../screenshots/web-menus.html#shot-monitor-web-calendar-mobile) |

## 06 接口、通信与权限控制

**已实现**　管理、采集、部署分别授权。

`monitor-go-info.service` 与主服务配置 45 秒启动上限。动态用户名解析不可用时，
以主服务私有运行目录属主、主 PID、进程 UID 和套接字对端凭据共同核实调用身份。
[统一停服与身份核验](../_shared.md#面板归属与停服)不新增远程卸载接口。

### 通信边界与请求约束

| 接口 | 权限与行为 |
| --- | --- |
| HTTPS 默认 19374 | 仅绑定活动局域网及 USB 管理 IPv4。检查 Host、同源 Origin 以及写请求 X-Monitor 头 |
| POST `/api/v1/state`、`detail`、`storage` | 每次由原厂服务验证当前会话。返回设备列表、曲线和选定明细或容量 |
| `device`、`removeDevice`、`settings` | 配置修订号必须匹配。更新后返回新修订号，冲突拒绝覆盖 |
| `start`、`stop`、`record`、`finish`、`refresh` | 固定功能，时长 0 至 31536000 秒。刷新要求运行中的设备 |
| `schedule` | 认证管理端按修订编辑预约、查询执行记录或明确确认失败。与采样历史分开 |
| `history`、`playback`、`export`、`delete` | 仅接受会话编号、设备标识、毫秒范围及格式，删除整次记录需确认 |
| `invite`、`revoke`、`adbPair`、`iosPair`、`public` | 管理员发起。生成的 SSH 公钥可读，私钥和密码不可回读 |
| `/live`、`/send` | 前者仅通知认证客户端刷新，后者受限上传并校验设备票据和序号 |
| 本机 IPC | 校验对端 UID。补装和卸载只允许触屏与固定管理入口，网页命令不能触发 |
| `/monitor/` | 原厂静态根内独立跳转页，冲突不接管，改用直连 |

一次性浏览器配对码八位，120 秒过期。换发或撤销时关闭旧通道。
上传限制为两个阶段的认证和采样应答，消息上限 4096 字节。
网页静态文件白名单公开，业务接口要求原厂登录。原厂关闭认证、证书不可信、
账号验证异常时拒绝业务。管理连接最多六个，配置请求并发上限十六个。
页面使用自有 TLS 证书，触屏显示 SHA-256 指纹。

SSH 只对指定设备执行固定采集任务，不读取本地 SSH 配置、不允许转发。
以用户核对的主机公钥锁定目标，按设备复用控制连接。单次密码由临时私有文件
交给 askpass，参数和环境仅传文件位置。ADB 使用独立密钥目录及本机控制套接字。
iOS 辅助程序仅在配对期间开放临时服务，限定用户配置的源地址。
协议由上游库处理，不实现自定义加密。远端权限仍可能大于采集需要，应使用受限账户。

## 07 配置、数据与文件系统

**已实现**　监控产物与配置、解密材料、脱敏诊断分离。

`/etc/monitor-go-deployment.pyz` 是卸载最后阶段的独立恢复包，root 独占新建，模式 0600。
与同目录同名 JSON 事务配套，按摘要核验，成功后清除，不属于用户产物。

### 文件与数据生命周期

`/home/monitor-go/admin/web-port.json` 由 root 按 0600 原子写入，保存首选端口和修订，
计入程序额度。升级、保留配置卸载与重装沿用该值，清配置时移除。实际偏移不写入首选值。

```text
/home/monitor-go/
  admin/
    device.key
    owner.json
    web-port.json
    dependencies.json
  data/
    settings.json
    schedule.json
    web.pem
    logs/
  history/
    会话编号-分段号.jsonl.zst
    会话编号-分段号.idx
```

| 位置 | 持有者、触发与用途 | 退出、升级及卸载 |
| --- | --- | --- |
| `/kvmcomm/apps/monitor-go/` | 原厂安装，root 受信代码、资源和授权脚本 | 原厂移除 |
| `/home/monitor-go/admin/` | root，端口偏好、归属、补装进度与 32 字节密钥 | 端口按配置选择保留，解密材料随业务配置保留 |
| `/home/monitor-go/data/` | 动态身份，配置、预约、执行历史、证书与日志 | 设置和定时记录默认保留。证书和诊断在卸载时清理 |
| `/home/monitor-go/history/` | 动态身份，压缩帧、索引、临时转换结果 | 记录持续保留，下载收尾释放转换文件 |
| `/var/lib/monitor-go`、`/var/lib/monitor-go-history` | 通过 private 子树隔离绑定源，按身份与挂载表复核 | 服务退出释放挂载，卸载清理已登记空目标 |
| `/run/monitor-go/`、`/run/monitor-go-info/` | 动态服务与只读助手，套接字、短期认证文件和连接 | systemd 停服清理 |
| `/etc/monitor-go/` | root，外置工具与独立校验模块 | 最后清理 |
| `/etc/monitor-go-deployment.json` | root，变更意图和恢复证据 | 成功提交或核验回滚后删除 |

根和 admin 为 root 0700，私有文件 0600。通过 systemd LoadCredential 向主服务投递
应用专用密钥。加密保存 SSH 私钥、密码、认证令牌和手机配对材料。
AES-GCM 关联数据绑定设备键与目标信息，独立随机 nonce，密文损坏禁止静默置空。
主机名、地址、SSID、序列号等按要求保留原始观测值。导出文件含敏感标识，
不随发布包分发。记录内容本身未加密，依赖目录权限和下载端保管。

| 导出格式 | 结构与分析方式 |
| --- | --- |
| JSONL gzip | 默认。每行完整 JSON，对应字典、事件、硬件、资源或进程快照 |
| CSV ZIP | 五张 UTF-8 表，按时间、设备键、名称、来源、类别和 JSON 载荷组织，样本表附十个常用数值列。公式前缀加单引号保护 |
| SQLite | 五张表及设备时间索引。resources 视图展开常用指标，tasks 视图按进程展开，依赖 SQLite JSON 函数 |

程序数据含日志上限 256 MiB，超过 128 MiB 持续预警。保留 8 份各 2 MiB 日志，
按分配块核算。历史和临时导出合计 10 GiB，磁盘另留 256 MiB 余量。
转换需要额外可用空间，大会话可缩短导出时段。浏览器下载使用 Blob，超大结果还需考虑客户端内存。
停录、删历史和清日志是不同操作。运行中会话拒绝删除。

## 08 系统变更、诊断与异常恢复

**已实现**　仅在授权功能范围读取设备数据。单台 Go+ 实装已核对辅助服务身份、
倒计时记录和清理。真实断电、容量耗尽与其他终端权限仍待验。

**异常停服。** 记录写入停止后才可卸载历史挂载。异常停服逐行检查索引、连续偏移、压缩帧长度与 SHA-256，尾部多余字节或无法归属的导出文件均要求人工核对。
状态不明时保留证据。通过专项复核仍须记录告警，不能据卸载结果判定正常停服。

### 系统影响与故障处置

| 场景 | 处理与证据 |
| --- | --- |
| 首帧、计数器倒退 | 缺失速率，等待两次有效观测。系统时间与调度时间分列 |
| 远端离线、超时、浏览器冻结 | 主动重试，保留原始故障类别和实际切换来源 |
| 配对丢失、主机公钥变化 | 停止受影响的连接，需重新确认。其他设备继续 |
| 断电、损坏 | 仅回读有完整索引并校验通过的帧，保留未提交尾部。不修造缺失区间 |
| 额度耗尽、写失败 | 停止记录，报告异常，保留已写内容与实时采样。确认删除后重新开始 |
| 入口冲突或安装根异常 | 跳转入口保留冲突对象。程序或挂载身份异常时拒绝启动 |
| 主服务运行但网页不可用 | 分开核对动态服务的主进程、运行目录属主、核算助手和实际监听。Go+ 曾出现账户名查询失败及启动检查超时，见[修复过程](#原厂安装与电脑浏览器采集) |
| 持续失败 | 每设备每任务按首发、类别变化和确认恢复记脱敏事件，等待重试不产生恢复 |

诊断不写命令输出、原始异常、目标地址和配对信息。未提交的缓冲内容可能在断电时丢失。
兼容接口返回较少字段时保留已取得的值，其余标记未提供。

## 09 第三方依赖与技术选型

**开发中**　已依据开发机实测确定存储和导出方案。设备解释器来源、ABI、版本与新增包事务仍需在目标机回读。

### 存储与导出选型依据

**设备只持续写一份带列字典和校验索引的 JSONL 历史，默认使用 Zstandard 1 级压缩。**
下载时才转换格式，默认导出 JSONL gzip。这样可以保留断电恢复所需的帧边界和校验信息，
同时避免为偶尔使用的查询或表格长期维护第二份数据。

依据为第 11 章的[压缩对照](#压缩对照和空间估计)和[存储复测](#存储格式与导出复测)。
后者在 x86_64 开发机的 ext4 文件系统上，以默认和高频两组负载测试 21 种组合，
每组 5 轮，共 210 次。下表取高频组中位数。每轮重放 10 分钟的 9000 条资源样本和
33000 条进程数据。查询统计本机最后 60 秒的 CPU 样本数与总和，使用热缓存。

| 场景 | 选择 | 实测依据与取舍 |
| --- | --- | --- |
| [持续写入](#持续写入) | 列字典 JSONL + Zstd 1 + 索引 | 文件 1.740 MiB，进程累计写入 2.676 MiB，写入 CPU 时间 78.22 ms。CSV 48 列宽表加 Zstd 仅再省 3.2% 文件空间，耗用 2.19 倍 CPU 时间，还需处理设备字段变化。 |
| [默认导出](#现有三种导出) | JSONL gzip | 现有三种导出中体积最小，3.267 MiB，转换 277.27 ms。逐行保留嵌套结构，便于传输与流式分析。 |
| 表格交换 | CSV ZIP | 3.520 MiB，转换 951.13 ms。现有实现生成五张表时遍历历史五次。若需缩短等待，优先评估一次读取后按表分发，并复核临时空间。 |
| 反复按设备和时段查询 | 按需导出 SQLite | 转换 278.95 ms，与 JSONL gzip 接近。查询耗时从 68.864 ms 降至 0.620 ms，文件增至 16.316 MiB。适合多次查询同一份记录。 |
| [电脑端离线分析](#其他离线转换) | 空间优先可评估 Feather V2，按列筛选可评估 Parquet | 文件分别为 1.651 和 1.901 MiB，查询分别为 8.892 和 3.194 ms。写入峰值 RSS 分别为 103.21 和 111.25 MiB，暂不引入设备端。 |

**持续记录的主要代价是同步和校验。** 现行方案每批依次同步数据与索引，120 批累计耗时
520.38 ms，批次 P95 为 4.87 ms。保留完整键名的 JSONL + Zstd 对照只同步一份文件，
累计耗时 277.18 ms，文件为 2.224 MiB，未实现同等的索引、校验和配额检查。
MessagePack、CBOR 加 Zstd 后分别为 2.190 和 2.180 MiB，均未取得体积优势。

**SQLite 的两种用途分别评估。** 临时导出关闭日志。持续写入对照采用 WAL 和 FULL 同步，
保留 JSON 载荷时进程累计写入 42.680 MiB，拆为 48 列后仍为 26.168 MiB。
这两项是进程 I/O 计数，不能直接换算闪存磨损。普通 JSON 数组和 DuckDB 的离线文件
分别为 15.068 和 7.762 MiB，未列入设备端导出选项。

以上结论用于当前版本选型。Go 与 Go+ 仍需按相同负载复测写入等待、峰值内存、
采样丢失和视频延迟。若调整默认格式，还需验证断电恢复、旧记录回读和字段变化。

### 依赖决策与替代方案

各组件先用当前解释器和服务身份探测，运行依赖与构建依赖隔离。
下列体积为 Debian Trixie armhf 或 all 直接包网页标注的安装大小，未计传递项，
不代表现场安装增量。不同构建或 APT 源以实际预演为准。

| 功能与开源组件 | 来源、许可与语言 | 部署与成本 | 自研边界及对比取舍 |
| --- | --- | --- | --- |
| 本机 [psutil](https://packages.debian.org/trixie/python3-psutil) | Python/C，BSD-3-Clause | python3-psutil 7.0.0-2，1176 kB | 相比 [Glances](https://github.com/nicolargo/glances) 只加载所需采样功能。自读内核 tick 避免跨线程百分比基线和首次伪零 |
| 清单 [Fastfetch](https://packages.debian.org/trixie/armhf/fastfetch) | C，MIT | fastfetch 2.40.4，1408 kB | 对比 [osquery](https://github.com/osquery/osquery)，无需在目标安装查询代理。自读 KVM 视频和 UDC 属性弥补专属字段 |
| SSH [OpenSSH](https://packages.debian.org/trixie/openssh-client) | C，BSD 和 ISC 等 | openssh-client 10.0p1 系，4033 kB，依赖系统加密库 | 对比 [AsyncSSH](https://github.com/ronf/asyncssh) 和 [Paramiko](https://github.com/paramiko/paramiko)，复用系统客户端，承担进程启动和命令输出解析成本 |
| 远端系统信息 | 已有操作系统工具 | PowerShell CIM、ps、iostat、system_profiler 等按能力读取 | 对比 [Telegraf](https://github.com/influxdata/telegraf)，自写固定模板免装驻留程序，需适配字段和系统版本 |
| [ADB](https://packages.debian.org/trixie/armhf/adb) | C++，Apache-2.0 | adb 34.0.5，707 kB，另有 Android、BoringSSL 等库 | 对比 [adb-shell](https://github.com/JeffLIrion/adb_shell)，上游客户端负责配对。自研固定查询、输出选择与切换 |
| iOS [idevice](https://github.com/jkcoxson/idevice) | Rust，MIT，0.1.69 | 两份静态程序，按实际 ABI 选一份执行。依赖清单见 [Cargo.lock](../../monitor-go/native/Cargo.lock) | 对比 [pymobiledevice3](https://github.com/doronz88/pymobiledevice3)、[go-ios](https://github.com/danielpaulus/go-ios) 和 [libimobiledevice](https://github.com/libimobiledevice/libimobiledevice)，选择无线被动配对和用户态隧道。自研只连接配对、发现和采样接口 |
| 指标解析 [Prometheus](https://packages.debian.org/trixie/python3-prometheus-client) | Python，Apache-2.0 | prometheus_client，python3-prometheus-client 0.21.1 系及 decorator | 用官方解析器替代正则拆行，按固定字段和用户映射投影。相对完整 Prometheus 服务无需部署独立数据库 |
| GPU 和 NPU | 现有驱动与只读工具 | 不补装厂商驱动 | 对比 [nvitop](https://github.com/XuehaiPan/nvitop) 和 DCGM Exporter，复用用户已有工具，芯片专属读数需逐驱动核验 |
| 调度与缓存 | Python asyncio、deque | 标准库，按设备限 600 点 | 对比 [APScheduler](https://github.com/agronholm/apscheduler)，固定截止时间独立推进，不加载持久任务存储。自研负责错峰、错过时隙和换源基线 |
| 存储 [orjson](https://packages.debian.org/trixie/armhf/python3-orjson) 与 [Zstandard](https://packages.debian.org/trixie/python3-zstandard) | Rust、C、Python，MIT 或 Apache-2.0、BSD-3-Clause | python3-orjson 3.10.7 系 656 kB，python3-zstandard 0.23.0 系 978 kB | 对比 MessagePack、SQLite 常驻写入及各压缩方法。标准 JSON 便于恢复，自研时间索引和列字典，承担检验与转换成本 |
| 导出 | Python csv、gzip、zipfile、sqlite3 | 标准库，SQLite 系统库 | 对比 [PyArrow](https://arrow.apache.org/docs/python/) 与 pandas，按帧迭代，承担类型还原和大字段处理，限制同时转换数 |
| HTTPS、配对与凭据 | [Tornado](https://www.tornadoweb.org/) Apache-2.0，[cryptography](https://cryptography.io/) Apache-2.0 或 BSD，Python/C/Rust | python3-tornado、python3-cryptography，复用已有 OpenSSL 和 Python ABI | 对比 FastAPI 与系统密钥环，复用已有事件循环、TLS、AES-GCM 和 systemd 凭据。自研原厂会话校验和设备授权 |
| 网页时序 [uPlot](https://github.com/leeoniya/uPlot) | JS，MIT，1.6.32 | 离线随包，页面独立加载 | 对比 D3 和 ECharts，专用于时序。自行合并时间轴及保留缺口，省去通用图表组件 |
| 浏览器上报 | WebSocket、浏览器公开 API | 免装，受页面调度限制 | 对比 Socket.IO 和定时轮询，后端主动请求，避免额外协议栈。自研一次性邀请码、序号和字段白名单 |
| 触屏与部署 | appbase、公共部署模块 | SDK 原件不入包，字形由 Pillow 和 Noto Sans CJK SC 预绘 | 对比 LVGL 与独立安装器，保留官方旋转、退出契约和共享事务。只实现业务菜单和安装策略 |

APT 实际候选版本、下载、展开和直接及传递包由触屏逐项展示。缺少或损坏可选组件
不阻断基础监控，来源异常禁止覆盖。构建与测试另需 Linux、Rust、ARM 目标、
交叉 C 编译器、Ruff、Playwright、Chromium、Pillow 及回环验证所用 Paramiko。
压缩对照脚本使用 libarchive、Brotli 和 LZ4，不进入设备包。

[原件摘要](../../_tools/monitor_checksums.json)锁定字体许可、uPlot、原生程序与
[第三方声明](../../monitor-go/assets/NOTICES)。使用 Rust 1.100.1、
Zig 0.13.0 构建 armv7-unknown-linux-musleabihf 和 aarch64-unknown-linux-musl，
按 [Google Rust 指南](https://google.github.io/styleguide/rustguide.html) 与 rustfmt 管理。
构建必须使用锁文件、剥离符号和编译器注释、重映射绝对源路径，重新核验依赖许可与摘要。
设备不现场编译。[交叉构建核验](../../_tools/verify_monitor_native.sh)在相同工具链下重建并逐字节比较原件。
已复核两份静态 ELF。QEMU 用户态分别验证缺少地址、错误地址和无效配对记录均拒绝且无输出，
未使用真实配对。需要 Rust 的 llvm-tools-preview 组件、两个 ARM 目标及 PATH 中的 zig。

### 原生依赖安全更新

本轮直接依赖更新到 Tokio 1.55.1、mdns-sd 0.23.1、uuid 1.30.0 和 base64 0.23.1。
保留原版 idevice 的 base64 0.22 约束。锁文件现含 186 条外部记录，其中双架构构建树并集 147 条。
uuid-rng-internal 只服务于 WebAssembly，两个 ARM 目标均未引入。
版本差异及约束见[六应用兼容核验](../dependency-upgrades.md)。

**已验证（本机与 QEMU）。** [锁文件](../../monitor-go/native/Cargo.lock)及两种 ARM 目标的实际依赖均为
`monitor-ios → idevice 0.1.69 → rsa 0.10.0`，满足[公告修复下限](https://github.com/advisories/GHSA-c38w-74pg-36hr)。
原有的 curve25519-dalek 4.1.3 随依赖更新至 5.1.1，符合[另一项公告](https://rustsec.org/advisories/RUSTSEC-2026-0620.html)的修复范围。

[上游清单](https://github.com/jkcoxson/idevice/blob/a4a31b1f1e0406dd2c8f4236fb797a35cc434bd3/idevice/Cargo.toml)
仍要求 rsa 0.9。[项目清单](../../monitor-go/native/Cargo.toml)通过 Cargo 的 `patch.crates-io`
引用[本地兼容清单](../../monitor-go/native/idevice/Cargo.toml)。依赖变更仅限 rsa 版本约束和
去掉新版不再提供的 `sha2` 特性。保留独立的 sha2 依赖，原样启用无线配对、RSD、隧道和 Sysmontap。
仅验证本应用选定的特性组合。上游正式兼容后应撤销本地清单，按同样流程复验。

[核验工具](../../_tools/monitor_rsa.py)校验两个原始 crate 的 SHA-256，逐项比较注册表清单。
另外只允许将源文件和 README 指向隔离目录、移除作者元数据，版权原文保留在随包声明中。
从原包提取源文件，不改上游 Rust 代码、Cargo 缓存或系统程序。工具在工程外构建，设备不需要 Rust。
打包时[整体指纹](../../_tools/build_monitor.py)绑定原生源码、两份清单、锁文件、两种助手和许可。

构建机需 Python 3.11 以上版本、上述工具链、Cargo 1.100.1、两种架构的静态 QEMU 和完整的
`CARGO_HOME` 缓存。经授权联网备料时，在工程外执行 `cargo info --registry crates-io idevice@0.1.69`
缓存上游原包，再从工程根执行 `cargo fetch --locked --manifest-path monitor-go/native/Cargo.toml`。
离线检查时，`ADVISORY_DB` 指向已核实的 RustSec 公告库。以下命令不访问实机。

```sh
python3 -B -m _tools.monitor_rsa
cargo audit --no-fetch --deny warnings --db "$ADVISORY_DB" -f monitor-go/native/Cargo.lock
_tools/verify_monitor_native.sh
```

交叉核验用 `--frozen` 固定解析结果，两轮构建使用独立目录。逐字节比较两次输出和随包助手，
复核两架构正常及构建依赖的 147 条许可记录。需要保留独立产物时执行
`python3 -B -m _tools.monitor_rsa --stage "$CANDIDATE"`，指定工程外不存在的目录。
候选仅供审查，不自动替换文件。随包程序变更后另验真实无线配对、重连与持续采样。

## 10 安装、升级与卸载

**已实现**　Go+ 原厂安装、重装、挂载与清理已分项验证。归属冲突与中断续清有
模拟目录回归，基础版和掉电路径待验。

### 卸载成功与中断恢复

[独立入口](../../monitor-go/monitor/install.py)和原厂路径检查共用应用锁，配置默认保留，删除须二次确认。
始终保留 history 下的记录。保留设置或预约时保留对应 device.key，清配置不得清历史。复装核对采集源授权并抽查回放。
原厂直接移除时独立检查确认持续缺失，排队 `monitor-go-reload.service`，
待 `monitor-go-check.service` 结束后重载。快速重装优先核实新目录。
提交后按[有序清单与游标](../_shared.md#提交后续清与独立恢复)恢复。
发现额外子项、归属异常或未登记缺失时停止，保留未删工具与事务。

`monitor-go-web-port@.service` 逐连接核验对端。停服或本应用部署锁忙时
拒绝新请求，不重新分配端口。移除前须验证所有已接入的实例完成，超时或失败时保留工具，
见[端口请求与卸载互斥](../_shared.md#端口请求与卸载互斥)。

### 部署事务与卸载边界

[安装入口](../../monitor-go/scripts/install.sh)核验包身份、原厂阶段与安装根，
清除继承环境，调用[安装器](../../monitor-go/monitor/install.py)。
安装前检查目录、账号、systemd 单元及别名冲突。按摘要跳过未变化文件。
只给固定脚本和两份辅助程序分配执行权限。安装无直接 APT 写入，
触屏使用[补装流程](../../monitor-go/monitor/setup.py)，刷新源、安装分别确认，
预演与执行均禁止推荐项、升级及移除。未完成复检先检查实际状态。

| 资源 | 安装与运行 | 移除 |
| --- | --- | --- |
| monitor-go.service、monitor-go-info.service | 主服务使用动态身份，助手仅返回容量与原厂公开证书 | 停止并核验自有单元 |
| monitor-go-boot.service | 开机验配置。multi-user.target.wants 下相对链接指向上级同名单元 | 卸载撤销对应链接 |
| monitor-go-check.service、monitor-go-watch.path | 开机和删除后检查，分别登记同名启用链接 | 完成其他清理后移除 |
| monitor-go-web-port.socket、monitor-go-web-port@.service | 独立端口配置与入口发布 | 随主服务按需工作，卸载核验移除 |
| monitor-go-setup.service | 触屏确认后的独立临时任务 | 不继承旧批准，保留共享包 |
| `var-lib-private-monitor\x2dgo.mount` | data 绑定至主状态目录 | 核验卸载映射 |
| `var-lib-private-monitor\x2dgo\x2dhistory.mount` | history 绑定至产物目录 | 保留记录 |
| `/kvmapp/server/web/monitor/` | 仅 index.html、redirect.js，复用原厂 HTTPS | 验目录标记、签名摘要和未知对象后清理 |

```mermaid
flowchart TD
    guard[应用锁与归属校验] --> prior{既有事务}
    prior -->|有| restore[核验步骤和恢复]
    prior -->|无| plan[登记资源意图]
    restore --> plan
    plan --> setup[双挂载与单元安装]
    setup --> check[回读后启动移除监测]
    check --> use[触屏按需启动]
    use --> remove[触屏或原厂直接移除]
    remove --> verify{资源均属于此应用}
    verify -->|否| protect[保留未知对象和恢复依据]
    verify -->|是| keep[保留监控产物和选定配置]
```

用户选择删除配置需二次确认。直接移除按保留策略。保留设置时保留同一设备密钥，
重装先核验根扩展属性、配置结构和私有目录。仅保留产物时重新生成设备密钥。
[系统共用规则](../_shared.md)规定回滚、续清、保留根和隔离要求。

## 11 资源预算与性能实测

**开发中**　已测单台 Go+ 与真实电脑浏览器、隔离 11 端和原厂视频。长期实装、
KVM 延迟和耐久性待验。

**端口收尾修复包。** 1.0.0 共 58 项，压缩 1,823,819 B，展开 3,677,997 B。
SHA-256 为 `31bf452530d49429754e4830e2d12680e4cc02c4b433603ac6e2b04cc65c2064`。
设备安装与退出计时见[单台 Go+ 卸载复测](#单台-go-卸载复测)。

**端口收尾修复前，本机计量。** 候选 1.0.0 含 58 项，压缩 1,822,999 B，展开 3,675,176 B。
SHA-256 为 `be41eb05f83c445c0782c498201c5eac3e2bfe96c0934a0794fd9fa4d5d790ff`。
另有按事务临时创建的恢复包，未计入用户产物。设备分配块增量和实际清理耗时待测。

### 原厂安装与电脑浏览器采集

**已验证（单台 Go+ 与一台 Linux 电脑）。** 设备为 armv7l，32 位 CPython 3.13.5，
可见内存 349436 KiB。预检可见 Tornado、cryptography、orjson、Fastfetch 与 OpenSSH，
未检测到 psutil、Zstandard、Prometheus 解析器和 adb。没有调整软件源或补装系统包。
预检只验证可见性。下表按[实测包摘要](#实测包与交付包)区分三个安装阶段。

| 阶段 | 现场现象 | 处置与复核 |
| --- | --- | --- |
| 首装 `c975c0559ecf` | 初装仅启用路径监测。启动后主服务存在，辅助服务反复退出，HTTPS 未监听。按名称查询动态用户失败 | 未安装额外的名称解析组件。改用 systemd 主进程与私有运行目录共同确认身份 |
| 身份修复 `2692f5daa5c1` | 账户名查询问题消失，固件默认 5 秒仍会中断启动前检查。重试后两个服务运行，HTTPS 19374 可用 | 在这一包上完成下述电脑浏览器实测。没有把该次重试算为首次启动成功 |
| 超时修复 `205c811d925a` | 主服务、辅助服务的启动上限均回读为 45 秒，两者运行，观察时重启计数均为 0 | 通过注册入口启动，确认两个监听地址使用同一端口，纯监控状态下历史目录为空。未重复前一包的 60 秒录制 |

[核算助手](../../monitor-go/monitor/info.py)核对 `/run/monitor-go/` 是无链接的
0700 目录，读取 systemd 的 `MainPID`，核实进程和目录属于同一非 root 用户。
每次请求还要匹配 Unix 套接字对端 PID 和 UID。缺项和不符均拒绝。
[安装器](../../monitor-go/monitor/install.py)为两个服务显式设置启动上限，
[触屏连接](../../monitor-go/monitor/screen.py)在首次连接失败后只请求一次启动，
异步等待就绪。完整冷启动触控时延仍需实测。

#### 实装采集、回放和导出

使用原厂登录会话，核对原厂与 Monitor 证书后访问管理页。确认界面处于纯监控，
只有本机，历史为空。生成一次性邀请，在同一台电脑的 Chromium 采集页完成以下操作。
管理页与采集页分别验证，采集端仅获上传自身指标权限。操作位置见
[设备设置](../screenshots/web-menus.html#shot-monitor-web-device)、
[配对](../screenshots/web-menus.html#shot-monitor-web-pair)、
[采集页](../screenshots/web-menus.html#shot-monitor-web-reporter)和
[窄屏采集页](../screenshots/web-menus.html#shot-monitor-web-reporter-mobile)。
图库使用演示数据，现场没有保存截图。

| 操作 | 实际结果 |
| --- | --- |
| 添加 Linux 电脑、采集方式选“仅浏览器” | 设备列表从 1 个变为 2 个，实际采集来源为浏览器 |
| 首次绑定、刷新、撤销、再次配对 | 首次有上报。刷新后恢复上报。管理端撤销后旧连接要求重新配对，新邀请恢复上报 |
| [倒计时录制](../screenshots/web-menus.html#shot-monitor-web-duration) | 从服务受理计时 60 秒，含准备时间。到期自动封存，存储开关关闭，继续纯监控 |
| [记录与导出](../screenshots/web-menus.html#shot-monitor-web-history) | 仅增加本次记录。由同一个封存会话分别下载 JSONL gzip、CSV ZIP、SQLite |
| [回放](../screenshots/web-menus.html#shot-monitor-web-replay) | 两个来源均可选，完成回放后可返回实时视图 |
| 停止及清理 | 电脑主动停止上报，管理端撤销配对，删除本次记录和测试设备。列表恢复为仅本机，复核历史目录为空 |

| 来源 | 周期（秒） | 有效样本 / 总样本（个） | 记录内断点（个） | 样本所载累计漏采最大值（次） |
| --- | ---: | ---: | ---: | ---: |
| Go+ 本机 | 1 | 60 / 60 | 0 | 1 |
| 电脑 Chromium | 2 | 30 / 30 | 0 | 0 |

[比对程序](../../monitor-go/tests/field_exports.py)要求 `quality` 为 `ok`，本机有
内存比例 `ramPct`，浏览器有可用核心数 `cores`。断点按样本的 `gapBefore` 计数。
`missedSamples` 自监控开始累计，本机所见的 1 不能定位到这 60 秒。
有效样本数也不保证每个硬件指标都有读数。浏览器未提供的字段仍按受限处理。

两端共 90 条资源样本，另有 8 条非资源样本记录，共 **98 条**。将每条记录的
时间、设备、名称、来源、类型和载荷还原为同一结构，处理 CSV 的转义，
比较三份导出中每种记录及其重复次数。三者一致。网页首次等待倒计时状态时超时，
读取历史列表时也曾早于页面刷新。重新读取后确认录制在途、最终仅一个新增会话，
没有重发录制请求。下载件仅在临时目录核对，工程只保留
[汇总计数](../clash-monitor-field.json)的 `installed.monitor`。

#### 隔离采集页对照

另用 `c975c0559ecf` 和[隔离采集程序](../../monitor-go/tests/field_report.py)
复核原版 `/report` 页面。[本机 Chromium](../../_tools/phase_two_browser.py)
通过双端回环和已核验的 SSH 会话传送 TLS 数据，浏览器与本机读数均为合成输入。
配对、刷新重连、撤销、再次连接和主动停止均通过。首次因前后快照差异作废，
复测快照一致。此项不计入原厂认证或真实远端采集。

| 倒计时（秒） | 本机有效 / 总数（个） | 浏览器有效 / 总数（个） | 两端断点 / 累计漏采（次） | 浏览器回放（个） | 三格式总记录（条） |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 16 | 16 / 16 | 16 / 16 | 0 / 0 | 16 | 40 |

### 原厂视频下的隔离联测

**已验证（Go+ 运行候选程序、11 个合成来源）。** Monitor `c975c0559ecf`
和 Clash `8e65f523976c` 在相同隔离环境内分别降权运行。原厂 HDMI 输入读数
2560 × 1440、89 帧/秒，H.264 编码分辨率相同。两个场景改变的是
[Clash 探测并发](../clash-go/clash-go.md#原厂视频与-monitor-合成负载)。
每 10 秒一轮，每轮 8 次受控 HTTPS 探测、1 次 Mixed CONNECT，端点固定等待 150 ms。
两档各完成 576 次探测和 72 次 CONNECT，未增加 Monitor 采集端数量。

[负载程序](../../monitor-go/tests/device_lab.py)以合成本机 1 秒、十个合成远端各
5 秒采样，只有本机每 5 秒另取 150 个合成进程。先在纯监控模式验证没有历史，
再开始记录。Clash 结束后才封存，记录时长包括启动、预热、稳态和等待退出，
不含后续导出。设备没有 Zstandard，本次使用 gzip。两档均通过配对、封存和导出，
JSONL 回读逐条相等，CSV 和 SQLite 分别核对样本行数。

| Clash 并发（路） | Monitor 记录（秒） | 已回读样本（个） | 漏采（次） | Monitor 单核 CPU（%） | Monitor 峰值 PSS（KiB） |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 732.619 | 2204 | 0 | 1.412 | 23756 |
| 2 | 733.378 | 2204 | 0 | 1.447 | 23760 |

| 场景 | 预热 / 观察（秒） | 资源采样点（个） | 整机 CPU（%） | 最低可用内存（KiB） |
| --- | ---: | ---: | ---: | ---: |
| 原厂视频，未装应用 | 120 / 600 | 110 | 64.279 | 211004 |
| 单路测速与合成采集 | 120 / 600.051 | 120 | 64.888 | 112092 |
| 双路测速与合成采集 | 120 / 600.062 | 120 | 64.450 | 112920 |
| 实装管理短测 | 0 / 31 | 6 | 78.846 | 145828 |

| 场景 | 视频输入（帧） | 输入丢帧增量（帧） | H.264 编码（帧） | 编码速率中位数（帧/秒） |
| --- | ---: | ---: | ---: | ---: |
| 原厂视频，未装应用 | 54045 | 0 | 53208 | 89.17 |
| 单路测速与合成采集 | 53993 | 0 | 53047 | 89.365 |
| 双路测速与合成采集 | 54001 | 0 | 53078 | 88.935 |
| 实装管理短测 | 2805 | 0 | 2726 | 86.905 |

前三组每组一个完整窗口，资源约每 5 秒采一次，另有核验开销。上表的 CPU 按全部核心
计，Monitor 单独按单核计。资源峰值仅代表实际采样点。每档的稳态窗口均短于记录窗口。
输入丢帧按驱动计数器取差值，编码量独立测量。没有采集观看端视频时延或触摸延迟。
两档退出快照均无变化。低于 64 MiB、原厂服务失效、输入变化或编码停滞会中止测试。

**实装管理短测。** 在 Monitor `205c811d925a` 和 Clash `2eca2ff8f8cd`
同时运行、尚未导入转发内核时取得末行数据。三个服务进程合计单核 CPU 为
3.467%，PSS 中位数 55480 KiB、峰值 55593 KiB，描述符末减初为 +1。
Monitor 主服务与核算助手合计峰值 PSS 为 30671 KiB。短测未单列其 CPU 或 RSS。
不能用这 6 个点推断十端真机持续采集、长期闪存写入或资源增长趋势。

### 单台 Go+ 合成短测

[前期四轮数据](../clash-monitor-isolated.json)与上面的并发实验分开计时。
这里先后运行两个应用，Monitor 使用合成本机 200 ms、十个合成远端各 1 秒，
每端每 5 秒返回 150 个合成进程。降权进程树资源约每 200 ms 采样。
运行窗口含解释器启动、导入、记录、导出和退出。记录列只计开始记录至停采封存。

| 轮次 | Monitor 包摘要前缀 | 运行 / 记录（秒） | 资源点 / 样本（个） | 峰值 PSS（KiB） | 最低可用（KiB） | 三格式导出 |
| ---: | --- | ---: | ---: | ---: | ---: | --- |
| 1 | `795aae631344` | 12.638 / 6.029 | 57 / 101 | 28044 | 196412 | 三种均不支持 |
| 2 | `c975c0559ecf` | 13.186 / 6.022 | 58 / 101 | 29143 | 195632 | 全部通过 |
| 3 | `c975c0559ecf` | 14.329 / 6.017 | 63 / 101 | 29150 | 196460 | Monitor 通过，同轮 Clash 加载字体失败 |
| 4 | `c975c0559ecf` | 13.459 / 6.050 | 60 / 90 | 29071 | 195896 | 全部通过 |

四轮均为 11 个合成来源，HTTPS 页面和脚本可读，WSS 单次上报及撤销成功，
纯监控未写历史，记录使用 gzip，漏采计数均为 0。窗口边界可能遇到在途采集，
以实际回读数为准。首轮内存盘不支持导出文件扩展属性，后续仅在明确不支持时
持有原文件描述符验证身份并清理，未放宽卸载对保留根的校验。
四轮退出均无快照变化。逐字段、空值、大整数和 12000 行进程快照保留本机回归口径。

### 预算与实测口径

| 环境 | 预算与约束 | 实测与复现 |
| --- | --- | --- |
| 本机 | Linux x86_64，CPython 3.13.15 | 下表为采集到停服同步全程。CPU 为进程时间，RSS 为本进程高水位 |
| 模拟环境 | 十个远端各一秒、每端 150 个进程、10 ms 模拟延迟 | 使用生产调度和记录器。远端不包含真实网络和子进程成本 |
| Go | 256 MB 整机，与视频服务共享 | 待验。分别测空闲、触屏、十端、全部进程、录制和导出并发 |
| Go+ | 512 MB 整机，额外复核 NPU | [原厂安装与电脑浏览器采集](#原厂安装与电脑浏览器采集)已分项验证。AI 负载及调试接口不可读时的降级待验 |

### 本机与浏览器性能实测

[原始时序](performance-local.json)由[短测程序](../../monitor-go/tests/benchmark.py)生成。
每个工况一轮，持续约 6 秒，本机周期 200 ms，全进程周期 5 秒。
包括服务启动后的实际本机采集、异步写入、停采、封尾。两组共用进程，
后一次峰值可能继承前一次。该结果不能外推十台真实手机或 SSH 连接的占用。

| 工况 | 样本数 | 总耗时 ms | CPU ms | 峰值 RSS KiB | 本机间隔 ms | 文件字节 / 分配字节 | 错过时隙 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 本机 | 31 | 6021.4 | 139.3 | 40472 | 199～201 | 18729 / 28672 | 0 |
| 本机与模拟十端 | 91 | 6015.51 | 141.89 | 40844 | 199～201 | 20099 / 28672 | 0 |

浏览器测试覆盖桌面和窄屏单列布局、双端曲线、配置保存、实际 HTTPS 请求、
WebSocket 上传、开停记录、回放与下载。认证通过隔离替身控制，未连接原厂账号。未登录、跨站和远程补装分别验证拒绝。
真实机型的渲染时延、后台冻结和长时连接仍需实测。

### 压缩对照和空间估计

[基准脚本](../../monitor-go/tests/compression.py)和[原始结果](compression.json)保留 56 组组合。
开发机 Python 3.12.3，基础 9000 行、每行 48 个值，原始 2500691 B。
混合负载增加 33000 条进程样本，原始 4298765 B。每组五次取 CPU 中位数。
分块为 120 个五秒块，整文件为同一输入一次压缩。峰值增量以子进程 RSS 高水位差估计，
包含缓冲区，不含序列化及真实磁盘。ZIP 使用 Deflate，7z 使用 libarchive LZMA2。

| 编码 | 基础分块占比 | 整文件占比 | 混合分块占比 | 混合压缩 / 解压 CPU ms | 混合峰值增量 MiB |
| --- | --- | --- | --- | --- | --- |
| Zstd 1 | 31.85% | 31.29% | 26.94% | 6.105 / 2.263 | 1.92 |
| LZ4 | 58.64% | 62.87% | 51.85% | 6.991 / 2.120 | 0.57 |
| gzip 1 | 37.79% | 36.94% | 33.96% | 23.675 / 10.186 | 0.79 |
| ZIP 6 | 36.67% | 34.08% | 30.54% | 78.007 / 12.856 | 0.95 |
| XZ 6 | 32.29% | 30.73% | 26.02% | 548.173 / 57.750 | 18.29 |
| 7z 6 | 32.50% | 30.73% | 26.14% | 568.718 / 63.273 | 19.28 |
| Bzip2 9 | 31.06% | 29.07% | 27.45% | 200.425 / 73.599 | 1.32 |
| Brotli 4 | 32.77% | 31.44% | 27.68% | 37.730 / 8.908 | 3.04 |

混合负载下 XZ 和 7z 的 6 级比 Zstd 1 节省约 3% 文件空间，压缩时间约 90 倍。
选择 Zstd 1 为持续记录默认。早期仅按压缩内存样本十分钟 1158088 B 折算约 159 MiB 每日。该负载使用短数组，
未计完整元数据、索引及分配块。容量规划优先参考下方的落盘复测与设备实际用量。

二阶段三份实装包和最新候选的大小见[实测包与交付包](#实测包与交付包)。
定时录制修订版 ZIP 共 49 项，压缩 1789739 B，展开 3579615 B。
独立运行开关阶段 ZIP 共 49 项，压缩 1781499 B，展开 3546934 B。
前版本地 ZIP 共 46 项，压缩 1770273 B，展开 3511957 B。
原厂安装期间仅压缩包与展开同时存在就需要约 5.1 MiB，另计旧版、块对齐、
事务备份与包管理器缓存。依赖安装峰值取实际预演，缺少前后基线不标实机净增量。
历史 10 GiB 是上限，实际可用空间以设备剩余存储为准。

### 存储格式与导出复测

**已验证（开发机合成负载）**　[离线可排序对比](storage-benchmark.html) ·
[逐轮原始结果](storage-benchmark.json) · [复测程序](../../monitor-go/tests/storage_benchmark.py) ·
[数据与结果回归](../../monitor-go/tests/test_storage_benchmark.py)

本节保留[存储与导出选型依据](#存储与导出选型依据)所用的负载、测量边界和完整对照。
现行内部记录和三种导出均调用正式实现。另测的 17 种组合仅为开发机对照，
未增加运行依赖或用户可选格式。

#### 负载和可比性

在 Linux x86_64、ext4、本机 CPython 3.13.15、SQLite 3.53.1 上运行。
每种组合用新的子进程和空目标目录，按轮打乱顺序、串行执行。每轮重放
10 分钟合成数据，不等待真实 10 分钟。应用部署、采集、网络和浏览器下载均不计时。
每种负载有 21 种组合，每种 5 轮，210 次均成功。以下为各指标分别取中位数。

| 场景 | 本机 / 十个远端的每台周期 | 资源样本 | 进程快照 / 进程行 | 最后 60 秒本机样本 |
| --- | --- | --- | --- | --- |
| 默认 | 1000 / 5000 ms | 1800 | 0 / 0 | 60 |
| 高频与进程 | 200 / 1000 ms | 9000 | 220 / 33000 | 300 |

每条样本含 48 项指标及设备、来源、质量和时间元数据。高频组每台每 30 秒记录
150 个进程。两组另含 11 份设备清单、2 条事件和 2 条结构定义。
原始业务行先与正式 Archive 还原结果核对，所有候选再分五类按类内顺序校验
规范化 JSON 摘要，覆盖嵌套结构、中文、引号、换行、空值及超过 2 的 53 次方的整数。
表间交错顺序不作为多表格式的契约。

全读指逐条还原为 Python 对象。查询指重新打开文件，按本机和末 60 秒筛选，
统计 CPU 样本数与数值之和，每轮三次取中位数。SQLite 走设备时间索引，
CSV 读取已展开的 CPU 列，Parquet 选择必需列，Feather 在读取批次后选列，
流式格式顺序扫描。当前 Monitor 回放要逐帧验摘要并解析记录。
均为热缓存结果，不能推断冷启动、复杂聚合或长达数月的查询成本。

#### 现有三种导出

实际调用 [Archive.export](../../monitor-go/monitor/records.py)，含读取和还原历史、
配额检查、转换及关闭文件。表中不计关闭后另外测量的文件与目录同步耗时，
该项独立保留于原始结果。格式均保持现有软件的实际结构。

| 负载 | 格式 | 体积 MiB | 转换 ms | CPU ms | 全读 ms | 查询 ms | 写入峰值 MiB |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 默认 | JSONL gzip | 0.525 | 47.77 | 47.77 | 10.45 | 10.453 | 34.25 |
| 默认 | CSV ZIP | 0.588 | 156.39 | 156.40 | 24.59 | 17.380 | 34.37 |
| 默认 | SQLite | 2.438 | 75.84 | 45.49 | 7.31 | 0.200 | 35.10 |
| 高频与进程 | JSONL gzip | 3.267 | 277.27 | 277.25 | 69.56 | 68.864 | 34.30 |
| 高频与进程 | CSV ZIP | 3.520 | 951.13 | 950.84 | 151.15 | 85.342 | 34.32 |
| 高频与进程 | SQLite | 16.316 | 278.95 | 247.79 | 44.43 | 0.620 | 34.96 |

高频组 JSONL gzip 转换耗时五轮为 274.44～282.86 ms，SQLite 为
276.94～283.21 ms，范围重叠。SQLite 文件约为前者 4.99 倍，
查询约快 111 倍。默认组对应约 4.65 倍和 52 倍。
CSV ZIP 的五个成员按表分别遍历同一份历史，包含五遍解压与解析。
样本表又保存 JSON 载荷和常用指标列。高频组导出时间为 JSONL gzip 的约
3.43 倍。这个差距包含现有实现的开销，不能据此判断 CSV 编码本身慢 3.43 倍。

#### 持续写入

每五秒一批，共 120 批。从预先准备的对象开始，计入序列化、压缩、写入、
每批持久化和收尾，排除按批准备输入及文件大小探测。各流式对照每批同步一个文件。
正式记录还要计算字典和校验值、核验容量、分别同步数据及索引。
SQLite 对照开启 [WAL](https://sqlite.org/wal.html) 和 FULL 同步，每批提交，
收尾执行截断检查点。临时导出 SQLite 使用关闭日志的独立实现。
各对照的故障恢复语义不同，未经真机断电验证。

表中体积为关闭后逻辑长度，现行记录含索引。进程写入为 Linux 进程
`write_bytes` 计数增量，包含重复写入，不能解释为闪存物理写入量。
批次 P95 为每轮 120 批写入耗时的第 95 百分位，再对五轮取中位数。

| 记录方式 | 默认体积 MiB | 高频体积 MiB | 高频写入 ms | 高频 CPU ms | 高频批次 P95 ms | 高频进程写入 MiB | 高频查询 ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Monitor 列字典 Zstd 1 + 索引 | 0.301 | 1.740 | 520.38 | 78.22 | 4.87 | 2.676 | 97.626 |
| CSV 载荷 + 10 列 | 2.431 | 16.889 | 439.67 | 214.61 | 5.69 | 17.355 | 74.352 |
| CSV 载荷 + 10 列 Zstd 1 | 0.447 | 2.524 | 470.86 | 243.97 | 6.66 | 2.992 | 80.799 |
| CSV 48 列 | 0.929 | 9.383 | 421.58 | 153.35 | 5.65 | 9.852 | 47.249 |
| CSV 48 列 Zstd 1 | 0.281 | 1.684 | 434.23 | 171.35 | 5.66 | 2.152 | 50.868 |
| JSONL | 2.191 | 15.068 | 274.18 | 24.50 | 2.68 | 15.535 | 34.708 |
| JSONL gzip 1 | 0.577 | 3.315 | 304.99 | 86.40 | 3.69 | 3.781 | 71.779 |
| JSONL Zstd 1 | 0.395 | 2.224 | 277.18 | 46.78 | 2.70 | 2.691 | 40.365 |
| SQLite WAL 载荷 | 2.438 | 16.316 | 329.27 | 75.27 | 6.14 | 42.680 | 0.706 |
| SQLite WAL 48 列 | 0.789 | 8.094 | 321.10 | 80.59 | 4.27 | 26.168 | 0.243 |
| MessagePack | 1.749 | 11.893 | 275.09 | 43.25 | 2.74 | 12.359 | 57.729 |
| MessagePack Zstd 1 | 0.422 | 2.190 | 281.43 | 59.58 | 2.94 | 2.656 | 64.835 |
| CBOR | 1.749 | 11.903 | 300.27 | 76.42 | 3.73 | 12.371 | 77.331 |
| CBOR Zstd 1 | 0.420 | 2.180 | 313.53 | 91.63 | 3.70 | 2.648 | 172.701 |

- 高频下，现行记录占用数据和索引文件约 1.74 MiB，分配块 1.75 MiB。
  按相同负载和 10 分钟测得的分配块线性外推约 252 MiB/日，默认组约 45 MiB/日。
  每小时分段、热插拔和进程数会改变实际增长速度。
- 未压缩 JSONL 的写 CPU 较低。保留字段名的 JSONL + Zstd 也比正式记录省 CPU，
  但省去了正式记录的索引、摘要、配额和第二份文件同步。
- CSV 宽表将固定 48 列从载荷中移出，空位保留。叠加 Zstd 后比正式记录小约 3.2%，
  写 CPU 是其 2.19 倍。实际指标会随硬件、网卡和权限变化，宽表另需处理演进。
- SQLite 将 48 个指标独立建列后，高频组文件缩小约 50.4%，查询从
  0.706 ms 降至 0.243 ms。含 WAL、共享内存和主库的批次后分配块峰值
  分别为 20.05 MiB 和 11.73 MiB。进程累计写入 42.68 MiB 和 26.17 MiB。
  对重视写入量的设备，优先保留按需转换。
- MessagePack 与 CBOR 的未压缩结果均小于未压缩 JSONL，叠加 Zstd 后约
  2.19 和 2.18 MiB。在对照中保留重复字段名，未看到替代现行记录的空间优势。

#### 其他离线转换

从与正式导出相同的压缩历史开始。常规 JSON 写成单一数组。
其余三种将 48 个数值展开为有类型的列，嵌套信息保留 JSON，按 1024 行处理。
Parquet 和 Feather 使用 Zstd 1，DuckDB 使用其默认内部压缩和单线程连接。
实验对照未执行正式导出的逐行配额检查，也没有设备部署和恢复机制。

| 格式 | 默认体积 MiB | 高频体积 MiB | 高频转换 ms | 额外导入 ms | 高频全读 ms | 高频查询 ms | 写入峰值 MiB |
| --- | --- | --- | --- | --- | --- | --- | --- |
| JSON 数组 | 2.191 | 15.068 | 137.01 | 0.00 | 67.50 | 53.233 | 34.12 |
| Parquet | 0.300 | 1.901 | 209.21 | 131.61 | 69.78 | 3.194 | 111.25 |
| Feather V2 | 0.242 | 1.651 | 193.67 | 124.76 | 64.30 | 8.892 | 103.21 |
| DuckDB | 1.012 | 7.762 | 263.01 | 208.12 | 85.46 | 12.196 | 184.43 |

写入峰值为每个 Linux 子进程写完后读取的 `VmHWM`，含解释器、库、输入与输出缓冲，
未扣除基线。对照使用 PyArrow 或 DuckDB 的额外导入时间已单列，未计入转换耗时。
普通 JSON 在全读时会将数组整体载入，完整读写峰值另见离线对比。
Feather 在两种负载中均产生最小离线文件。Parquet 在这次按列查询中更快。
实验程序中两者的写入峰值均超过 90 MiB，在 Go 的 256 MB 整机预算内仍需衡量。
可将它们作为电脑端二次转换候选，尤其适合固定指标分析。

#### 存储复测依赖与方法

开发机隔离环境使用 [MessagePack](https://pypi.org/project/msgpack/) 1.2.4
（Apache-2.0）、[cbor2](https://pypi.org/project/cbor2/) 6.3.0（MIT）、
[PyArrow](https://pypi.org/project/pyarrow/) 26.0.1（Apache-2.0）和
[DuckDB](https://pypi.org/project/duckdb/) 2.0.1（MIT）。Feather V2 使用
[Arrow IPC 文件](https://arrow.apache.org/docs/python/feather.html)读写。
这些库不进入应用 ZIP。先在隔离测试环境安装逐轮结果中列出的版本，然后在仓库根运行。

```sh
PYTHONPATH=monitor-go python3 -B monitor-go/tests/storage_benchmark.py --seconds 600 --rounds 5
```

标准输出仅在全量校验成功后打印 JSON，进度走标准错误。用 `--temp` 指定实际磁盘目录，
避免把内存文件系统结果当成闪存数据。只复核现行路径时可添加
`--methods monitor export.jsonl.gz export.csv.zip export.sqlite`。
目标 Go 与 Go+ 需同负载另测写入等待、峰值、采样丢失和 KVM 视频时延。

### 冷启动计时与验证

**开发中。** 以[分阶段目标](../_shared.md#分阶段冷启动)和[本轮对照](../runtime-performance.md)为准。
首装或升级后首次运行按冷启动计时，其后区分自启、停服重开和热重连。
**仅在全程未开视频流时考核启动时限。** 开流仍验采样、漏样、记录及回放。设备采集时限与启动时限分开。
本轮结果按[候选摘要](../release-readiness.md#性能结果)单列，旧包实测保留原判定。
下列旧包结果采用当时的完整自检及时间要求，未测独立业务就绪终点。

本机资源读数、实体菜单和认证网页已分别核实。SSH 程序存在，但动态身份无法解析，
复检仍报故障。缺失的可选项不影响本机监测，不能以本机读数代替全部自检成功。
[分组记录与复现方法](../startup-field.md)保留各制品、视频负载、样本量、超时和实测边界。
早期功能记录只覆盖当时的版本和项目。

## 12 隐私、测试与发布验收

**开发中**　本机、隔离目录及浏览器分别验收。单台 Go+ 和一台电脑浏览器已分项验证。

**当前候选短测。** 原厂回读 65 项。当前开发机真实浏览器上报、重连、撤销与回放均已执行，16 条有效，另记 1 次漏采。没有可复用的开发机 SSH 服务。实装面板首次核心 11.065 秒，超出 5 秒目标。
[本轮项目与缺口](../release-readiness.md#monitor-go)按制品摘要区分历史，长测独立安排。

**卸载回归。** [本机面板与隔离验证](../_shared.md#六应用卸载回归)覆盖保留、清配置、
入口消失和同名重装。前期虚拟机使用空业务目录验证安装、管理员清理、直接移除和独立收尾，
异常停服使用合成服务。下列实测使用原厂系统、实际应用代码和模拟触摸输入。

### iOS 助手安全更新复测

**已验证（本机）。** 版本 1.0.0，ZIP 64 项，压缩 1887907 B，展开 3851619 B。
SHA-256 `e3925ea262517b7a7aea24a0c9b022d13be309bb7a3aa6776f0162eab0f696f7`。
开发机重建后整包一致，解包验证面板退出、端口设置、两种 SSH 回环认证、HTTPS、窄屏和上报。
触屏 17 页、网页 10 个视图的交互检查通过。未安装到设备，历史实机记录仅适用于所列旧包。

两种静态 ELF 均通过 QEMU 8.2.2 的三项拒绝检查。cargo-audit 0.23.0 使用
[公告库快照](https://github.com/RustSec/advisory-db/tree/a2b2d223778c83426a56eee2f20ae3eb3127c50e)
核对 196 条锁记录，未报告漏洞或警告。上游 idevice 在该特性组合下仍有 3 条弃用和 11 条未使用代码提示。
GitHub 告警状态须在默认分支更新后另行读取。

### 依赖升级后单台 Go+ 补装

[原厂安装复核](../functional-go-plus.md#制品与范围)使用 `9485ab6f2047`。
首轮旧包中，外置脚本已导入精简共享包，补装时找不到保活模块，未执行系统写入。
新包在锁内验证程序后再引入应用内的运行模块。原厂安装后，64 个成员中
63 个逐字节相同，仅原厂清单重排，完整 JSON 等价。

通过应用补装入口实测预演、确认、重算、安装和服务身份复检。按确认的设备现有源，
新增四个直接包及九个传递包。复核版本、架构、摘要及包管理状态，
未刷新索引、升级或移除其他包。清理应用时保留共享包。

| 服务功能 | 直接包 | 设备版本 | 复检输入 |
| --- | --- | --- | --- |
| 本机资源 | python3-psutil | 7.0.0-2 | 读取虚拟内存统计 |
| 指标解析 | python3-prometheus-client | 0.21.1+ds1-1 | 解析合成文本指标 |
| 压缩 | python3-zstandard | 0.23.0-4 | 内存样本压缩再解压 |
| Android 连接工具 | adb | 1:34.0.5-12 | 核对来源并执行版本查询 |

补装后四项缺失消除，本机采样持续更新。SSH 仍报 `unresolvedIdentity`，
动态服务账号不能由设备的名称解析服务识别。未改动系统账号或登录策略。
强制复检 9 项中 8 项通过。ADB 只验证命令可用，未验证外接终端配对或采集。

### 第二阶段功能复测

见[跨应用复测](../functional-followup.md)与[脱敏证据](../functional-device-stage2.json)。
该阶段 Go+ 候选包 58 项，ZIP 1824427 B，展开 3679617 B。
SHA-256 `3bd0e3acb28080064f25c07dec1ce261b0a32c0408c3a07f81a8239f9c820fbc`。

该包经原厂安装、四向面板、本机采样、网页认证和移除。本机返回 16 点，纯监控历史为零。
[能力探测](../../monitor-go/monitor/probe.py)在服务身份下运行 SSH，账户无法解析时报
`unresolvedIdentity`，与命令缺失和来源冲突分开。缺少 adb、psutil、prometheus_client 与 zstandard，
双端单独提示 SSH 身份受阻。只做 APT 预演，预演新增 13 项，含设备规则包，未安装。
隔离环境本机加十个模拟端，使用 gzip，三种导出成功。浏览器上报倒计时 16 秒，两端各 16 个有效点。
实端 SSH、Android、iOS、Prometheus、Zstandard 和连续多端采集仍待验。

### 首轮 Go+ 功能核查

见[跨应用验收矩阵](../functional-acceptance.md)及[分项证据](../functional-device.json)。
首轮内测包 58 项，ZIP 1823962 B，展开 3678278 B。
SHA-256 `9b1ddbdf328957b44d6c25d3864dbdfe5fb6a51f0b9693369adc897b510553da`。
原厂实装包与此包仅许可说明不同，保留原摘要。设备隔离转发联测在原包通过，
新摘要复测因原厂编码停滞中断，未将旧实测结果转记给新摘要。

### 单台 Go+ 卸载复测

首轮 `be41eb05f83c` 与修复包 `31bf452530d4` 各一次。原厂安装树 58 项中 57 项逐字节相同，
app.json 语义一致，主辅服务均为 active，启动时限各 45 秒，重启次数均为零。
两次从模拟面板开始轮询到首次同时观察到状态和连接，分别为 17514.86、13286.12 ms。
修复包识别 1 台本机设备，CPU、内存、磁盘均返回数值，采样质量正常，历史写入关闭。
启动初期两次扫描的进程或端点计数有变化，重新取稳定样本后各有 3 个关联进程。

保留 1 条面板连接，从原厂 Apps 直接移除。观察到目录缺失后，面板分别在
770.23、559.27 ms 返回 False。修复包主服务从 stopping 到 stopped 约 0.057 秒，
检查与重载任务依次用时 16.541、3.293 秒。两轮均未发现残留、失败单元或新历史。
这一步覆盖本机纯监控与直接移除。电脑浏览器采集和历史回放见前轮记录，
真实手机、原生桌面客户端、记录中停服及实体触屏仍需分项验收。

[四包实测条件与恢复结果](../_shared.md#单台-go-四包卸载复验)和[分轮数据](../uninstall-field.json)
记录同一 2630.463 秒窗口。原始防火墙摘要存在动态计数差异，去计数后的内容及顺序一致。

### 实测包与交付包

这次验收共用一台 Go+、一台 Linux 电脑和一个计时窗口。自首次获取主机公钥至
关闭临时 SSH 连接共 **6314.755 秒（约 1 小时 45 分 15 秒）**，上限 7200 秒。
登录、等待、两应用测试、重试和清理均计时。最后一次 Mixed 复核任务从相对起点
5954.516 秒持续到 6063.887 秒，跨过第 100 分钟的收尾界线。两份详设的时长不能相加。
关闭设备窗口后只进行了开发机验证。

以下各包文件名同为 `monitor-go-1.0.0.zip`，均含 58 项。用
[现场记录](../clash-monitor-field.json)的 `isolated.archives`、`installed.monitor`、
`installed.lastVerifiedPair` 和[本机候选表](../_shared.md#四包候选复验)
分别核对。没有使用当前 ZIP 代替历史实装包计算验收结果。

| 阶段 | 压缩 / 展开（B） | ZIP 的 SHA-256 | 结果 |
| --- | ---: | --- | --- |
| 隔离测试与原厂首装 | 1815757 / 3649617 | `c975c0559ecf4cefe8ef04c93dcc5ec18fb454b89add720517c1a233d0ae70df` | 合成来源和视频联测通过，实装时核算助手无法按名称解析动态用户 |
| 核算助手身份修复 | 1816039 / 3650483 | `2692f5daa5c1f6e8eb1aa9dc5cc5984764a37b15bd08a1f92eac4e5725de50c7` | 启动检查曾超时重试，恢复后通过真实电脑采集、倒计时和三种导出比对 |
| 启动时限修复 | 1816031 / 3650447 | `205c811d925aa051a7a5de21cc7e3b57961ccf3ad5f80d39adcefb4bff12438a` | 重新安装并回读 45 秒时限，两服务正常运行，完成实装管理短测 |
| 本机退出修复候选 | 1816210 / 3650957 | `b734c45af07af25c6b11c01c9d7fd1101ac747a013292e320716e5ed5f9563e0` | 已完成本机重建、解包与浏览器回归，未再上机 |

前三次均从原厂 Apps 上传，安装树 57 项逐字节一致，另 1 项为原厂重新序列化的
`app.json`，八个字段语义一致且未增加字段。无缺项、权限模式变化或不安全文件，
部署记录存在。设备 `appbase.py` 与工程原件匹配。重装走应用清理和原厂移除，
没有手工替换设备脚本。首次换包选择保留配置，后续仅对本轮配置做二次确认清理。

### 实机卸载与差异核对

**追加检查。** 原有 96 个位置的清单无法排除所有原厂启动的面板进程。
补查未发现 Monitor 面板或采集进程残留。同期 Clash 旧面板需人工退出。
两次稳定扫描未发现两款应用的失效目录、打开文件、映射、专属监听或失败单元。
原始防火墙和 UDP 差异保留。见[两应用补充核对](../_shared.md#卸载后的补充核对)。
Monitor 旧脚本在主服务超时与助手异常时的差异由模拟发现，现场未复现该组合。

采集页先停止上报，撤销本轮配对。复核测试记录已删除、历史目录为空后，
执行应用登记的清理入口，最后通过原厂 Apps 移除。核对
`/kvmcomm/apps/monitor-go/`、`/home/monitor-go/`、`/etc/monitor-go/`、
`/run/monitor-go/`、`/run/monitor-go-info/`、`/kvmapp/server/web/monitor/`、
数据和历史挂载、专属单元及启用链接。未改原厂程序、网络或证书。
下表为[共同收尾结果](../clash-monitor-field.json)中的 `cleanup`，统计两应用和关联资源。

| 对照范围 | 收尾结果 | 判定依据 |
| --- | --- | --- |
| 两应用及关联资源 | 96 个受管位置恢复安装前状态 | 覆盖安装根、持久目录、外置助手、运行目录、快捷入口、单元和链接。按对象核对，目录限首层条目和属性 |
| 应用占用 | 试验挂载、降权任务、测试监听、应用 Unix 套接字、Clash 标记规则、相关失败单元均为 0 | 只在按身份和本轮失败原因复核后清除两条已移除 Clash 单元的失败状态 |
| 开测原始对比 | **自动比较未通过**，差异为 `iptables`、`ip6tables`、`listeners-udp`、`listeners-udp6` | 原始防火墙摘要含动态计数，无法从摘要逆推出开测时不含计数的规则 |
| 首次安装前另存的规则对比 | **自动比较仍未通过**，只剩两类 UDP 监听差异 | 仅去除链声明末尾的包数和字节数，IPv4、IPv6 策略、规则内容及顺序均一致 |
| UDP 归属 | IPv4 15 个，IPv6 6 个，全部归其他进程 | 这是收尾存量。无法据此确定具体增删项或原因，未改动其他进程 |
| 其余对照项 | 地址、路由、策略路由、转发参数、DNS、TCP 监听、包管理状态、受检原厂文件及服务一致 | 两组比较均无缺失项。仅就核对范围报告恢复结果 |

带触屏连接的两次停服超时发生在 Clash。Monitor 也使用 Unix 长连接，
所以本机候选同步调用[共享退出处理](../../_shared/lifecycle.py)，先释放已登记的
面板和安装任务连接，再等待监听器关闭。CPython 3.13.5 本机保留连接时旧路径
等待 1 秒未完成，修复后单次约 0.07 ms 返回。Python 3.12 和 3.13 双连接测试通过。
此数值仅衡量监听收尾。后续已验面板打开时直接移除。带记录封存并重新进入仍待验。

[现场记录](../clash-monitor-field.json)的 `isolated.discarded` 保留六次无效尝试。
首次视频对照因执行会话中断作废。短测一次传输提前断开，重试时定位到宿主服务
身份核验问题，另一次封存时还没有新进程样本。首个长测无法核实内核子进程，首次隔离浏览器测试
遇到快照差异。后续从隔离外核实服务身份，按父进程、启动标识及可执行文件核验内核，
等进程样本产生后再封存。完整重跑通过的窗口单列，不拼接失败片段。

#### 现场复现与待验边界

1. 沿用[现场验收步骤](../_shared.md#clash-与-monitor-两小时现场验收)，记录版本、SDK、
   主机身份及两套恢复基线。原厂安装后用 `inspect` 核对实际文件和部署记录。
2. 实装用原厂会话登录，配置 Linux 电脑的仅浏览器来源和 2 秒周期。
   确认初始纯监控与空历史，复测邀请、刷新、撤销、再配对、60 秒录制、回放及
   [三格式比对](../../monitor-go/tests/field_exports.py)。只保留汇总计数。
3. 合成浏览器单独使用 `report`。与 Clash 隔离联测使用同一核验过的 ARMv7 内核，
   运行两档 `field --synthetic-monitor`，保留各自资源窗口和记录窗口。
4. 退出和移除后分别运行 `recheck`、`compare`，复核差异归属。
   基础版 Go、原生电脑 SSH 或 Prometheus、Android 无线 ADB、iOS 配对、
   锁屏重连、真实断电恢复和长期写入另列验收，不从浏览器或合成端结果推断。

### 本轮 Go+ 候选核验

**已验证（开发机），Go+ 实装待验。** 本地 ZIP 摘要前 16 位为 `6d8210c152d116f8`。
[发布表](../release-readiness.md#monitor-go)按当前制品记录缺失项。历史成绩只认原包。
[执行性能](../release-readiness.md#性能结果)单列本机操作、指纹计算、启动与强制复检。

面板曲线只从环形缓存尾部读取所需点数，完整视图直接按原顺序取值。
私有动态身份继续与宿主用户库隔离。两个 ARM 助手分别二次构建后比对程序、许可和拒绝路径。
解包实测管理及上报网页，真实 SSH、Prometheus、ADB、iOS 以及十端持续采样另验。

### 验收范围与证据

**浏览器采集修复。** 旧版 57 项包漏装 report.html，访问 /report 返回 404。
本次 58 项安装包摘要及实机核对方法见[四包候选复验](../_shared.md#四包候选复验)。
已将该页加入白名单。[归档检查](../../_tools/app_archive.py)独立核对两个 HTML 入口
及其样式和脚本引用，删除任一必需条目会导致构建失败。
在[四包回归](../../_tools/verify_candidates.py)中从解包目录启动，
验证采集端首次配对、上报、刷新后重连、管理端撤销、重新配对和主动停止。
另用两种本机 SSH 认证方式测试模拟终端。覆盖十端并发、单端变慢、计数器间断、
空进程快照和真实零值，保留原有三格式及大快照回读回归。

**公共图库与许可整理，已验证（本机）。** 版本 1.0.0，ZIP 57 项，压缩 1811647 B，展开 3636118 B。
SHA-256 为 `71fe79048d1a3c01eac52e86eb2bab222567a0d7cdb076c82d8cc027e479ed68`。
本次更新公共存储组件和第三方声明，图像收录于离线 HTML，不随安装包发布。

**默认端口与避让阶段，已验证（本机）。** 版本 1.0.0，ZIP 57 项，压缩 1811770 B，展开 3636521 B。
SHA-256 为 `52089e1d47164599029e70e767819b5dc1de654ab33e085957f11c851b59c63a`。
使用隔离的运行文件复核浏览器设置、跨站拒绝、UDP 占用、IANA 登记、常用软件和应用预留冲突，
验证「选用建议端口」只填入草稿。应用测试覆盖旧首选值迁移。实机监听与升级待验。

**网页端口配置阶段，已验证（本机）。** 版本 1.0.0，ZIP 56 项，压缩 1806429 B，展开 3623689 B。
SHA-256 为 `e3b2debbc690187126eed2d07258085d5197162366afcba950896578825d6c63`。
对解包后的应用运行[管理网页回环测试](../../_shared/tests/webport_browser.py)，
核验管理权限、冲突提示、保存后维持连接、恢复默认及桌面与窄屏布局。
模拟安装验证端口偏好保留、重装及确认清除。Go、Go+ 实机端口分配和入口联动待验。

**定时录制阶段，已验证（本机与隔离模拟）。** 本机 37 项 Monitor 测试通过。模拟时钟验证系统校时不提前终止倒计时、空样本失败和旧截止时间迁移。
隔离虚拟机从独立开关版升级，关闭后台，启动 20 秒倒计时后立即释放面板，复核服务临时保活、采集、落盘和停服。
另安排一次 16 秒预约，开始后退出面板仍持续到截止。停服期间错过每天预约，重开仍在原窗口内，验证未补录、
未读计数、明确确认和后续场次保留。保留配置卸载、重装及删除配置通过。
浏览器使用 Chromium 本机模拟认证，验证修改、取消、失败记录和已读确认。虚拟机为 x86_64 QEMU 与 systemd 255。
Go、Go+ 实机仍需复核校时、重启、低存储和长时录制。

该阶段 1.0.0 开发包 SHA-256 为 `88fcda7381386ec94043a94ac3a61c2830d1a70333d69646227d591f734badd7`。

**独立开关阶段，已验证（本机与隔离模拟）。** 通过 32 项应用测试。Chromium 回环复核预约、记录切换和导出。虚拟机核对纯监控启动没有生成历史，后台关闭时退出末面板会停采。
系统单元在隔离的 x86_64 QEMU、systemd 255 中分步触发，未替代 Go 或 Go+ 的整机重启验收。

独立开关阶段的历史 1.0.0 包 SHA-256 为 `a9844fc92dca4dc70775ae9f107f526f46e91ff2b4aae15e7600085fbbfc8c60`。

| 项目 | 已覆盖 | 待验 |
| --- | --- | --- |
| 入口与触屏 | SDK 无硬件导入、四向旋转、边缘点击、32 张模拟画面，Go+ 启动与 HTTPS 直连 | 真实四向触控、面板退出后重新进入与持有连接停服 |
| 生命周期 | 无网页持续采样、自启、后台和存储独立，Go+ 60 秒倒计时自动封存并恢复纯监控 | 真机预约、校时、断电、开机与厂商直接移除 |
| 远端 | 计数器、模拟换源、Prometheus、OpenSSH 回环两种认证、实装 Go+ 与 Linux 电脑浏览器 | Windows、Linux、macOS 原生采集、Android、iOS 真机授权和字段 |
| 手机 | 采集页绑定、过期和撤销、ADB 回退及恢复模拟 | 无线调试更换端口、锁屏、iOS 主动配对及服务可用性 |
| 记录 | 实装 98 条记录三格式逐条一致，两个来源回放。模拟大快照、额度拒绝、损坏、清日志隔离 | 闪存压力、持续大文件、真实全进程与掉电实测 |
| 安装 | 隔离目录重复安装、保留重装、升级失败回滚、直接移除、未知对象、入口冲突，Go+ 原厂上传、重装、挂载、启动与清理 | Go 全流程、Go+ 真实补装、掉电和录制中停服 |

历史本机基线含 3 项存储基准回归共 29 项 Monitor 自动测试通过。浏览器回环覆盖管理页、认证拒绝、配对上报、
设备设置、记录下载与回放。离线菜单包含 32 张模拟触屏画面和 79 个跳转热点。
系统 OpenSSH 客户端在回环模拟端分别完成密码与专用密钥认证，未访问外部登录目标。
该历史归档 SHA-256 为
`bd6f6054d83dfaa47c972563876cb7e6e8a1b27b0c723218ea388af283fc82a5`。

### 复现与验收

从根目录执行。构建使用已核对的原生程序，不调用设备安装器。
浏览器实验默认使用 Playwright Chromium，也可通过 MONITOR_CHROMIUM 指定已有可执行文件。
回环 SSH 实验需要系统 OpenSSH、测试端 Paramiko 和临时生成的账户数据。

```sh
export PYTHONPATH=.:_sdk:monitor-go:monitor-go/tests
python3 -B -m unittest discover -s monitor-go/tests -v
python3 -B monitor-go/tests/ssh_lab.py
python3 -B monitor-go/tests/browser.py
python3 -B monitor-go/tests/preview.py
python3 -B monitor-go/tests/benchmark.py
python3 -B monitor-go/tests/compression.py
python3 -B _tools/build_monitor.py
python3 -B -m unittest discover -s _shared/tests -v
python3 -B -m unittest discover -s _tools/tests -v
python3 -B _tools/check_design.py
python3 -B _tools/check_privacy.py
```

[构建器](../../_tools/build_monitor.py)只纳入清单、入口、运行模块、白名单资源和安装脚本。
设备输出、原生工程源码、截图、测试及性能样本都不入 ZIP。发布前核验图像、文件路径、
第三方声明、ELF 可读字符串、工作区和暂存区。第三方程序中的固定协议示例和许可称呼
按原件路径及 SHA-256 严格限定。更换工具链或上游库后重新审计。
