# NanoKVM Go 应用的第三方许可

共享代码及一般自研应用采用 Apache-2.0。AI Dashboard 的 Go 转发宿主及其与 RelayKit 的组合按 AGPL-3.0 提供，完整组合分发时一并提供适用的对应源码、构建指令及下列声明。每个安装包内的 assets/LICENSE 和 assets/THIRD_PARTY_NOTICES 保存主许可证和本清单。下表按应用列出所用资源，其他应用的条目不表示该包包含这些组件。版权归各上游权利人所有，原文见对应资源目录。

## 随包组件

| 应用 | 组件和来源 | 许可与随包文件 |
| --- | --- | --- |
| AI Dashboard | [RelayKit v0.3.9](https://github.com/QuantumNous/new-api/tree/5456425f98d8c64a5caedfd6e1398339c7edbc46/relaykit)、[GenAI Prices v0.4.1](https://pkg.go.dev/github.com/pydantic/genai-prices/packages/go)、[uPlot 1.6.32](https://github.com/leeoniya/uPlot) | 依次为 AGPL-3.0、MIT、MIT。原版许可、声明及 Go 链接依赖见 assets/licenses，uPlot 见 assets/web/LICENSE，字形见 assets/OFL。未修改第三方代码。 |
| 管理网页 | [IANA 服务名与端口号登记表](https://www.iana.org/assignments/service-names-port-numbers/)，仅提取端口数字位图 | [IANA 和 IETF 协议登记数据许可](https://www.iana.org/help/licensing-terms)，CC0 1.0。随 shared/port_policy.py 提供。 |
| Clash | [MetaCubeXD 1.281.1](https://github.com/MetaCubeX/metacubexd/tree/v1.281.1) 的节点与显示辅助函数 | MIT，assets/web/LICENSE。外部面板由用户另行访问。 |
| Clash 管理页 | [uPlot 1.6.32](https://github.com/leeoniya/uPlot)、[TanStack Table Core 8.21.3](https://github.com/TanStack/table)、[SortableJS 1.15.7](https://github.com/SortableJS/Sortable)、[jsdiff 10.0.1](https://github.com/kpdecker/jsdiff) | 前三项 MIT，jsdiff 为 BSD-3-Clause。原文分别保存在 assets/licenses/ 下的 uplot、table-core、sortablejs、diff。 |
| Dice | [Icepool 2.2.2](https://pypi.org/project/icepool/2.2.2/)、[Three.js r188](https://github.com/mrdoob/three.js/tree/r188)、[cannon-es](https://github.com/pmndrs/cannon-es)、[open-dice-dnd](https://github.com/richardhealy/open-dice)、[D3 7.9.2](https://github.com/d3/d3/releases/tag/v7.9.2) | 前四项 MIT，D3 为 ISC。原始声明及嵌套组件说明保留在 assets/licenses/。 |
| Monitor | [uPlot 1.6.32](https://github.com/leeoniya/uPlot)、采用 [idevice 0.1.69](https://github.com/jkcoxson/idevice/tree/a4a31b1f1e0406dd2c8f4236fb797a35cc434bd3) 的 iOS 助手 | uPlot 为 MIT，见 assets/web/LICENSE。idevice 为 MIT，保留无线配对，使用[兼容清单](monitor-go/native/idevice/Cargo.toml)接入 [rsa 0.10.0](https://crates.io/crates/rsa/0.10.0)。两个架构的依赖版本、许可和版权见 assets/NOTICES 及源码中的 native/Cargo.lock。 |
| Pet | [epet_core 347ceafc](https://github.com/pliashkou/epet/tree/347ceafcb6cbefdf94e019f1d5ae98bea9247e27/components/epet_core) | MIT，许可原文见 [assets/licenses/epet](pet-go/assets/licenses/epet)。只使用状态与事件代码，不含原作角色或平台程序。 |
| Pet | [Three.js r188](https://github.com/mrdoob/three.js/tree/r188) | MIT，见 assets/licenses/three。随包提供两个原版浏览器模块。 |
| 字体及字形 | Adobe 与 Google 的字体资源，按界面需求制作子集或字形 | SIL OFL 1.1。Clash 见 assets/fonts/OFL 和 assets/fonts/UNICODE，其他应用见 assets/OFL。字体衍生文件继续遵守 OFL 及保留名称条款。 |

AI Dashboard 保留 [New API 上游](https://github.com/QuantumNous/new-api) 声明。
Frontend design and development by New API contributors.
该声明归属上游，新应用网页和设备触屏为本项目独立实现。

## 设备提供或单独安装的组件

- [Sipeed 共享 SDK](https://github.com/sipeed/NanoKVM-Go-Apps/tree/b47bee927ba0f78ff416e468bdb4db26302202e5) 由设备提供。开发机可跟踪两份[固定版本原件](docs/_sdk.md)，应用包不携带。项目主许可不涵盖 SDK，公开分发授权仍需向上游核实。
- Clash 用独立进程和控制接口管理 [Mihomo](https://github.com/MetaCubeX/mihomo/blob/v1.19.36/LICENSE)，基线版本 v1.19.36 使用 GPL-3.0。安装包不含内核。自行转发内核时须核对所选版本并随附 GPL 及对应源码或合规的获取方式。用户提供的订阅、地理库和规则另按来源授权。
- Voice Record 调用 aiortc 和 PyAV（BSD-3-Clause），底层 FFmpeg 以实际系统构建许可为准。服务依赖还包括 Tornado（Apache-2.0）和 cryptography（Apache-2.0 或 BSD-3-Clause）。
- Monitor 使用设备端 psutil（BSD-3-Clause）、OpenSSH（BSD、ISC 等）、Fastfetch（MIT）、ADB 和 Prometheus 客户端（Apache-2.0）等。Clash 按环境使用 PyYAML（MIT）、PycURL、FreeType 等。各应用的设备包版本、可选项和来源见源码 docs 目录内对应设计第 09 章。系统包的原始版权声明见设备安装记录。
