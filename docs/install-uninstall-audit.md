# Clash 与 Voice Record 安装、卸载和留存核查

**本地开发包均为 1.0.0。** 以下结果适用于已安装本轮 ZIP 的应用。
已经部署的旧包仍按旧版逻辑清理，需按旧版说明完成升级。只更新本地 ZIP
不会改变设备上正在运行的程序。

六应用现行流程见[卸载与自动收尾](_shared.md#卸载与自动收尾)。
本页保留这两款应用的专属操作与早期实测。另见[Go+ 四包实装与端口收尾修复](_shared.md#单台-go-四包卸载复验)。交付包以[候选摘要](_shared.md#卸载修复候选)为准。
原厂 Apps 移除后，须[独立复核](_shared.md#只读卸载审计)已删目录引用和面板进程。

## 入口和结果

| 操作 | 结果 |
| --- | --- |
| 触屏或管理员选择保留配置 | 停服并清理外置资源后，面板自动退出，再到原厂 Apps 移除程序目录。两款应用分别保留下面列出的内容 |
| 触屏二次确认删除配置，或管理员明确指定删除 | 清除用户配置，保留全部录音产物，成功后仍需到原厂 Apps 移除程序目录 |
| 直接在原厂 Apps 移除 | 监测服务确认目录持续缺失，自动按保留配置处理。无需业务后台运行，不会弹出配置选择框 |
| 仅关闭触屏或网页 | 不卸载应用。普通录音按后台设置执行，限时录制临时保活至封尾 |
| 卸载发生冲突 | 保护未知对象及必要恢复依据，核查冲突后重试。不能据此认定已卸载 |

[原厂安装](https://github.com/sipeed/NanoKVM-Go/blob/f2a142874e9d1e6be697a45d19de0aca5f489443/server/service/apps/service.go#L343-L412)
将应用解包并调用清单中的后置脚本。[原厂移除](https://github.com/sipeed/NanoKVM-Go/blob/f2a142874e9d1e6be697a45d19de0aca5f489443/server/service/apps/service.go#L159-L171)
只删除程序目录。新版由两个独立的路径监测单元补足外置清理，每个应用另有开机检查。
自动清理是异步的，原厂操作返回时可能还在封尾。部署锁被占用时会延后重试。

安装时分别尝试添加[网页快捷入口](_shared.md#网页快捷入口)。原厂网页根下只新增
各自的子目录和 `index.html`、`redirect.js`，不覆盖原厂文件、代码、页面或配置。
同名对象已存在且未登记时保留原状，端口直连不受影响。卸载时核对原厂首页及
同级应用内容、权限保持不变。入口内容被替换或出现额外文件时保留并报告冲突。

## 允许留下的文件

| 应用 | 始终保留的用户产物 | 选择保留配置时额外留下 |
| --- | --- | --- |
| Clash | 本机无用户产物目录 | `/home/clash-go/` 内的 `admin/device.key`、`data/current.json`、`data/revisions/1.enc` 和当前配置所引用的私有 `data/objects/*.enc` |
| Voice Record | `/home/voice-record/recordings/` 下的录音、分段、`index.json`、`events-*.json` 及异常片段 `*.partial` | 已有的 `/home/voice-record/data/settings.json` 和 `/home/voice-record/data/schedule.json` |

- 选择保留配置时，两应用还可保留已保存的首选端口 admin/web-port.json，
  Clash 可保留独立运行偏好 data/runtime.enc。清配置时均移除。
- Clash 仅留一份加密配置。订阅、认证头、节点及规则编辑保留，来源改为停用草稿。
  删除旧修订、缓存和运行授权，重装需重新审查网络接管等操作。
- 录音索引中的原录制参数属于产物。选择删除配置不会改动这些历史信息。
- 无需保留内容时移除应用持久根。若有内容，根目录使用 `user.nanokvm.appId`
  扩展属性标识所属应用，不另留 `owner.json`、`retained.json` 或补装记录。
  不能验证所有权时停止，不自动认领陌生目录。

## 成功卸载后需要消失的资源

| 设备位置 | Clash | Voice Record |
| --- | --- | --- |
| 原厂安装根 | `/kvmcomm/apps/clash-go/`，含安装的内核与扩展字库 | `/kvmcomm/apps/voice-record/` |
| 本应用登记的网页入口 | `/kvmapp/server/web/clash/` | `/kvmapp/server/web/record/` |
| 独立外置工具 | `/usr/local/libexec/clash-go/` | `/etc/voice-record/` |
| 状态链接及私有挂载点 | `/var/lib/` 和 `/var/lib/private/` 下的 `clash-go` | 相同父目录下的 `voice-record` 和 `voice-record-recordings` |
| 运行目录 | `/run/clash-go/`、`/run/clash-go-core/`、`/run/clash-go-ops/`、`/run/clash-go-core-verify/` | `/run/voice-record/`、`/run/voice-record-mcp/` |
| 部署事务和暂存 | `/var/lib/clash-go-deployment.json` 及自有暂存 | `/etc/voice-record-deployment.json`、`/var/cache/voice-record/` 及自有暂存 |
| 私有数据 | 两款应用均删除日志、应用生成的证书和私钥、安装与补装记录。Clash 同时清理管理策略、批准记录、版本记录及已完成的恢复事务 | 删除整个 `admin/`、`data/web.pem` 和 `data/logs/` |

最后阶段的恢复包与部署 JSON 同目录、同主名，后缀为 .pyz。两者均须消失。
独立检查排队的临时重载任务须完成并退出。核实每个应用对应的端口服务及实例，详见
[现行验收清单](_shared.md#六应用卸载回归)。

以下为早期双包在 `/etc/systemd/system/` 下的固定文件。另需核对
`multi-user.target.wants/` 中已登记的启用链接。一并移除两个应用各自的监测
和检查链接、各自的开机判断链接及 Clash 恢复链接。升级时核对并撤销旧主服务启用链接。

```text
Clash
  clash-go.service
  clash-go-boot.service
  clash-go-core@.service
  clash-go-core@<实例>.service  实例名固定为 tun
  clash-go-ops.socket
  clash-go-ops@.service
  clash-go-watch.path
  clash-go-check.service
  clash-go-recover.service
  var-lib-private-clash\x2dgo.mount

Voice Record
  voice-record.service
  voice-record-boot.service
  voice-record-mcp.service
  voice-record-watch.path
  voice-record-check.service
  var-lib-private-voice\x2drecord.mount
  var-lib-private-voice\x2drecord\x2drecordings.mount
```

## 管理员操作

也可使用以下设备命令代替触屏卸载。按应用选用，默认保留配置。
已确认要删除配置时才将对应的 `--keep` 替换为 `--purge-confirmed`。
清理成功后再在原厂 Apps 移除应用。

```sh
/usr/local/libexec/clash-go/ops stop &&
  /usr/local/libexec/clash-go/uninstall --keep
```

```sh
/usr/bin/python3 -I -B /etc/voice-record/remove.py remove --keep
```

不会清除已安装的共享依赖、APT 和 dpkg 数据库、系统日志、原厂 SDK、
已确认的无线设置、原厂 MCP 设置与凭据、浏览器下载或 WebDAV 远端副本。
共享父目录及系统锁由系统管理。

## 验证依据

- 本机共 319 项测试通过，无跳过。两份 ZIP 已按源码重建并逐字节复核，详见
  [Clash 设计](clash-go/clash-go.md#卸载时的配置筛选)与
  [Voice Record 设计](voice-record/voice-record.md#卸载与录音保护)。
- 本机通过合成 WebRTC 回环在录音中触发卸载，模拟服务停止，核对实际音频封尾和
  三声道 WAV 解码。Clash 用模拟网络操作检查恢复失败时保护数据和工具。
- [隔离 QEMU 验证](_shared.md#统一卸载验证)运行真实 systemd 与包内原始
  脚本，使用合成数据，覆盖目录移除、手动卸载、重装、升级、中断与互斥。
  未在 NanoKVM Go 或 Go+ 实机操作，仍需核对原厂网页、真实音轨、网络接管和物理断电。
