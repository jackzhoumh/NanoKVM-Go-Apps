# NanoKVM Go 上的 AdGuard Home 与 Pi-hole 资源对比

普通版 Go 如需与 KVM 共用，建议优先验证 **Pi-hole FTL 精简部署**。
在 10 万条规则的仿真中，每秒 100 次查询阶段结束时，FTL 比 AdGuard Home
少占约 41 MiB 进程内存。若希望直接运行带 Web 界面的官方单文件程序，
可试用 AdGuard Home 配小规则集。两者都需要在目标固件上复核可用内存和端口。

## 硬件与版本

- [Sipeed 硬件规格](https://github.com/sipeed/NanoKVM-Go/blob/main/README.zh.md)
  列出普通版双核 Cortex-A53、256 MB 内存和 16 GB 存储。
  [系统编译说明](https://en.wiki.sipeed.com/hardware/en/kvm/NanoKVM_Go/system/introduction.html)
  指定 Debian armhf 用户空间，本次选用 32 位 Linux ARMv7 包。
- [固件的内存配置](https://github.com/sipeed/maix_ax620e_sdk/blob/d781b0bc65f268080a18cdb957aa8df8ca5ae86d/build/projects/AX620Q_emmc_arm32_k419_sipeed_nanoagent/partition.mak#L47-L53)
  为 256 MB 机型定义 128 MiB 的系统内存选项。
  [启动代码](https://github.com/sipeed/maix_ax620e_sdk/blob/d781b0bc65f268080a18cdb957aa8df8ca5ae86d/boot/uboot/u-boot-2020.04/cmd/axera/sd_boot/sd_boot.c#L480-L552)
  会根据板型及多媒体内存配置决定最终值。实机看视频开启时的 `MemAvailable`。
- [AdGuard Home v1.0.2](https://github.com/AdguardTeam/AdGuardHome/releases/tag/v1.0.2)
  使用官方 ARMv7 程序和内嵌 Web 界面。
  [Pi-hole FTL v6.9](https://github.com/pi-hole/FTL/releases/tag/v6.9)
  使用 [Core v6.6 表结构](https://github.com/pi-hole/pi-hole/blob/v6.6/advanced/Templates/gravity.db.sql)
  和 [Web v6.6.1](https://github.com/pi-hole/web/tree/v6.6.1) 文件。
  两份 ARMv7 下载均按官方发布摘要核验。
- [Pi-hole 官方要求](https://docs.pi-hole.net/main/prerequisites/)
  为 512 MB 内存，至少 2 GB 可用存储，建议 4 GB。普通版 Go 低于内存要求。
  本次直接运行 FTL，未执行完整安装脚本。

## ARM 模拟测试

QEMU 8.2.2 全系统仿真，双核 Cortex-A15，128 MiB 内存，无交换分区。
内核为 Debian armhf 6.12.117，最小 BusyBox 用户空间，ext4 虚拟磁盘。
使用隔离的本机回环网络，启动 Web 服务但不操作页面。保留查询记录。
主表各项分别取三次独立启动测试的中位数，详见[逐轮数据](dns-resource-usage.csv)。

| 指标 | AdGuard Home | Pi-hole FTL |
| --- | ---: | ---: |
| 空闲 CPU | 0.2% | 1.1% |
| 每秒 10 次查询的 CPU | 6.9% | 6.3% |
| 每秒 100 次查询的 CPU | 69.2% | 45.1% |
| 空闲 PSS | 35.9 MiB | 7.9 MiB |
| 每秒 10 次查询阶段末 PSS | 38.2 MiB | 10.5 MiB |
| 每秒 100 次查询阶段末 PSS | 55.8 MiB | 14.9 MiB |
| 各轮截至请求结束的峰值 RSS 中位数 | 55.8 MiB | 15.1 MiB |
| 程序与 Web 文件 | 32.39 MiB | 31.91 MiB |
| 10 万条规则对应的文本或索引库 | 2.77 MiB | 5.72 MiB |
| 请求前合计，含配置和初始数据库 | 35.21 MiB | 37.89 MiB |
| 结束并停服后合计 | 38.02 MiB | 40.78 MiB |
| 上述两次磁盘采样的差值 | 2.82 MiB | 2.89 MiB |

1. 10 万个合成域名，AdGuard Home 用 hosts 格式，Pi-hole 使用已建索引
   的 gravity.db。关闭请求限速以便压测。每轮预热两次，然后空闲 15 秒，
   每秒 10 次持续 30 秒，再每秒 100 次持续 97 秒。实际每轮 10,000 次 UDP A
   查询全部返回预期地址，5,000 次命中拦截，5,000 次由模拟上游回答。
2. CPU 取进程用户态和内核态耗时之和除以阶段时长，100% 为一个虚拟核。
   虚拟机并发运行，调度和指令翻译会影响数值。CPU 仅用于本次对比。
   PSS 按比例分摊共享页，RSS 峰值取内核 VmHWM。均只计 DNS 服务进程。
3. 磁盘以 ext4 分配块统计。AdGuard Home 计程序工作目录，Pi-hole 计 FTL、
   Web 目录、配置数据库目录和应用日志目录。未计入系统依赖、完整安装脚本、
   Git 历史、旧版备份和更新暂存。运行增加量包含两次预热和正常退出写入。
   停服后仅统计仍存在的文件，避免重复计入已合并的 SQLite 预写日志。
   实际写入量及磨损未测。
4. 每轮含预热的查询日志都有 10,002 条。请求结束后立即正常停服，在 Pi-hole
   的 SQLite 查询表中分别读到 9,945、9,979、10,002 行。查询成功数由客户端
   逐条校验。此处仅报告停服时文件状态，不推断长期历史记录完整性。

## 配置影响

以下每种额外配置各跑一轮，与主表采用同一请求序列。

| 场景 | AdGuard Home | Pi-hole FTL |
| --- | ---: | ---: |
| 缩小到 1 万条规则，保留记录，空闲 PSS | 27.1 MiB | 7.8 MiB |
| 缩小到 1 万条规则，保留记录，结束 PSS | 42.6 MiB | 12.3 MiB |
| 10 万条规则，关闭下列记录，结束 PSS | 53.7 MiB | 14.8 MiB |
| 10 万条规则，关闭下列记录，磁盘变化 | +0.01 MiB | +0.52 MiB |

- [AdGuard Home](https://adguard-dns.io/kb/adguard-home/configuration/#querylog)
  关闭查询日志和统计。小内存设备还需控制列表大小，单独评估
  [规则更新时的内存峰值](https://github.com/AdguardTeam/AdGuardHome/issues/8491)。
- [Pi-hole](https://docs.pi-hole.net/ftldns/configfile/#maxdbdays)
  设 `dns.queryLogging=false` 和 `database.maxDBdays=0`。停服后，
  `query_storage` 为空，`domain_by_id` 仍有 9,951 行。限制查询历史后
  仍需核查数据库占用和域名留存。
- 普通版优先从小规则表、短统计窗口开始。先检查原厂
  [热点配网 DNS](https://github.com/sipeed/NanoKVM-Go/blob/f2a142874e9d1e6be697a45d19de0aca5f489443/server/captive_dns.go#L24-L35)
  的 TCP、UDP 53 端口和管理页面端口。若与 Clash 共用，核查每条上游路径避免循环转发。
- 未在 Go 或 Go+ 实机上安装。未测试原厂视频、Clash 共用、规则更新、
  加密上游、管理页面操作和长期运行。仿真结果仅支持选择实机验证对象。
