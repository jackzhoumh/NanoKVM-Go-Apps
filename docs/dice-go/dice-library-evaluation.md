# 开源骰子库评估报告

本报告面向 `dice-go` 前期技术预研，对市面上 **4 大类共 22 款代表性开源骰子库**进行横向评估与源码核验，覆盖**语法、依赖、公平性、多面体骰子支持、多骰子支持、动画、运行效率、大小、Star 数、最后更新时间、许可证**等核心维度，并专项分析**网页端/设备端双端同库适配**与 **NanoKVM Go / Go+ 选型建议**（紧扣 [工程公共规范](../AGENTS.md) 与 [共享 SDK 设计](../_sdk.md)）。

> **NanoKVM Go 选型结论速览**（完整论证见 [08 NanoKVM Go 选型建议](#08-nanokvm-go-选型建议)）：
> - **首版纯触屏离线应用（最推荐，Go / Go+ 通用）**：**不引入第三方骰子库**，基于 Python 标准库 `secrets.randbelow` 自研轻量记法引擎 + `_sdk/appbase.py` 帧缓冲 2D 缓动动画（零系统包增量、免首启补装、原生 CSPRNG 无偏、千次 `4d6kh3` 仅 3.11 ms、峰值分配 < 1 KiB）。
> - **若需增加“精确概率分布预览”功能**：随包引入纯 Python 零依赖的 **`icepool`**（MIT，138 KiB wheel，兼容固件 CPython 3.13），掷骰出数仍由自研 `secrets` 核心负责。
> - **若扩展“浏览器端 3D 物理骰子展示”（推荐 Go+ 或按需开启）**：采用**后端 `secrets` 出数 + 前端演绎解耦架构**，浏览器端优先在 **`open-dice`**（`open-dice-dnd`，MIT、现代 Three.js `>=0.162`、支持 `{ dice, rolled }` 权威结果注入与 `addDice()` 中途加骰）与 **`@3d-dice/dice-box-threejs`**（MIT、含 `dF`/`d2`、支持 `@` 预设结果）间择一，仅 `d6` 场景用 **`roll-a-die`**（MIT，105 KiB）。
> - **若确需“网页端与设备端复用同一款三方库”**（详见 [表 5](#表-5网页端与设备端可同时适配的三方库) 与 [双端同库适配策略](#网页端与设备端同库双端适配策略)）：
>   - 概率计算双端一致（免编译）：**`icepool`**（设备端原生 CPython 3.13 + 网页端官方 Pyodide，注意 Pyodide 运行时流量偏大）；
>   - 中文 TRPG 完整脚本双端同核（官方双端产物）：**`sealdice/dicescript`**（Apache-2.0，设备端 Go `armhf` 服务 + 网页端官方 npm `dicescript` `0.2.0`）；
>   - 高公平性轻量记法双端同核（自建薄胶水编译）：**`caith`**（MIT，Rust 单套源码交叉编译设备端 `armhf` 与网页端 WebAssembly，双端 CSPRNG 无偏）。
> - **多骰子支持与小屏落地要点**（详见 [表 6](#表-6多骰子支持能力专项对比) 与 [多骰子交互与选型建议](#多骰子场景在-nanokvm-go-上的交互与选型建议)）：`droll` 与 `justinian/dice` 无法混合不同骰型（如 `1d20 + 2d6`），`react-dice-complete` 与 `roll-a-die` 仅支持同型 `d6`；在 NanoKVM Go 284×240 触屏上须按颗数三级自适应呈现并限制单次总颗数，路线 C 浏览器 3D 应额外设置物理托盘渲染上限（如 20–30 颗）并在超限时降级为明细列表。
> - **重点 3D 库避坑结论**：**`@3d-dice/dice-box`** 与 **`zerodi`（`@dice-o-rolla/*`）** 均由物理落点直接决定点数（不支持外部预设面映射，且 WASM/资源重），不适合作为可审计随机源；**`pydice3d`** 为 `AGPL-3.0-only`、渲染强依赖 OpenGL 3.3 且其核心依赖在 PyPI/Debian 缺失 `armhf` 轮包，**无法部署在 NanoKVM Go 触屏端**。

## 01 评估范围、口径与实测方法

### 评估对象分组

1. **Python 逻辑、解析、概率与 3D 模拟库（7 款）**：`d20`、`python-dice`、`icepool`、`dyce`、`GNOLL`、`py-rolldice`、`pydice3d`。直接对照 NanoKVM Go 触屏运行的 Python 3.13 环境。
2. **JavaScript / TypeScript 逻辑与解析库（3 款）**：`rpg-dice-roller`、`droll`、`dice-roller-parser`。代表 Web 端 TRPG 语法事实标准与轻量解析器。
3. **Web 3D / CSS 动画与物理骰子库（7 款）**：`@3d-dice/dice-box`、`threejs-dice`、`react-dice-complete`、`dice-box-threejs`、`roll-a-die`、`open-dice`（`open-dice-dnd`）、`zerodi`（`@dice-o-rolla/*`）。重点评估视觉动画与物理模拟对公平性的影响。
4. **跨语言与原生引擎代表库（5 款）**：`BCDice`（Ruby）、`DiceParser`（C++）、`caith`（Rust）、`justinian/dice`（Go）、`dicescript`（Go）。用于对照原生语言实现、规则生态广度与跨端移植成本。

另在第 07 节补充应用级/VTT 强耦合项目及同名项目消歧（包括 `google/open-dice`、`SirDarcanos/opendice`、`AsamMax/OpenDice`、npm 依赖注入库 `zerodi`、`sealdice-core`、`MajorVictory/3DDiceRoller`、`owlbear-rodeo/dice`、`Dice So Nice!` 及 Debian Trixie 源内置 C 工具 `rolldice`），并在第 08 节纳入 **Python 标准库 `secrets` 自研核心**作工程对照基准。

### 统计口径与核验边界

- **Star 数、版本与最后更新时间**：为各项目 GitHub 仓库与官方包注册表（PyPI、npm、crates.io、RubyGems）查询快照，各库均绑定具体核验版本号或仓库默认分支提交短哈希。**最后更新时间**统一以**年月（`YYYY-MM`）**分别标注默认分支最新提交与最新包版本发布月份（遵循[隐私与发布检查](../_privacy.md)不写入具体日及以下时间戳），用于评估项目维护活跃度。
- **许可证**：以仓库根目录 `LICENSE` 文件与构建清单（`pyproject.toml`、`package.json`、`Cargo.toml`、`*.gemspec`）人工复核为准，对 GitHub 页面识别为 `NOASSERTION`/`None` 或 PyPI 分类器冲突的情况在文中明确指出。
- **公平性**：全部 22 款库均拉取源码直接审计随机数调用、取模/拒绝采样方式及可替换性，区分四级：
  - **高（CSPRNG 无偏）**：默认使用操作系统加密随机源且无取模偏差（如 Rust `rand::thread_rng` 配合 `gen_range`、Python `secrets.randbelow`）。
  - **可配 CSPRNG（默认 PRNG 无偏）**：默认使用非加密伪随机（MT19937 / PCG / `Math.random`），但官方暴露 RNG 注入接口，可一行切换至加密随机源。
  - **中（PRNG 无偏不可直接注入）**：使用无偏整数映射（如 `random.randrange`、`std::uniform_int_distribution`），但不提供原生 RNG 注入入口，或依赖非加密 PRNG。
  - **低（存在偏差或物理耦合）**：直接使用不可验证的 `Math.random()` 浮点截断、存在取模偏差（`% sides`），或完全由 3D 刚体物理落点决定点数（受初速度、碰撞盒与步长影响，无法证明数学均匀分布）。
- **体量大小**：分别区分单包下载体积（wheel / `.gem` / `.crate`）、包内展开体积（npm `unpackedSize`）、含传递依赖后的隔离环境实际占用（`site-packages` / `node_modules`），不将单包体积等同于设备端净增量。
- **多骰子支持**：独立于“多面体面数（`dN`）”单独核验，围绕源码重点审查 5 项子能力：**同型多颗（`NdS`）**、**异型混合投掷（如 `1d20 + 2d6 + 1d4`）**、**分组/骰池与单颗明细（含保/弃、爆炸与来源追溯）**、**3D 并发渲染与中途加骰（如 `addDice()`/`add()` 及碰撞冲突处理）**，以及**内置数量上限/拥挤超时保护**。
- **运行效率与验证范围**：
  - **本机隔离实测**：在 Linux `x86_64` 开发机（CPython `3.12.3`、Node.js `v22.23.1`）的临时隔离虚拟环境与临时 `node_modules` 中执行，测试后自动清理。冷导入取 5 次独立子进程中位数；吞吐在预热后关闭内存追踪运行 5 轮（每轮 1,000 次调用）取中位数；峰值内存另行采集 `tracemalloc` 与进程 RSS。
  - **未测项说明**：WebGL 3D 渲染帧率、未交叉编译的 C++/Rust/Go/Ruby 库，以及 NanoKVM Go（双核 Cortex-A53、256 MB 内存、Debian 13 armhf、CPython 3.13）实机表现均属于**架构评估 / 实机待验证**，不以桌面数据冒充设备结果。

## 02 核心多维对比总表

### 表 1：22 款开源骰子库核心指标总览

| 序号 | 库名称与版本 | 分类 / 语言 | 语法能力 | 核心依赖 | 公平性（默认 / 可配） | 多面体支持 | 动画能力 | 运行效率 | 体量大小（单包 / 含依赖） | GitHub Star | 最后更新（提交 / 发版） | 许可证 |
| ---: | --- | --- | --- | --- | --- | --- | --- | --- | --- | ---: | --- | --- |
| 1 | [d20](#d20) `1.1.2` | Python 逻辑 | 极强（Avrae 规范） | `lark-parser`、`cachetools` | 中（`random.randrange`，无注入） | 任意 `dN`、`d%`（十位），无 `dF` | 无 | 极快（AST LRU 缓存，千次 5–14 ms） | 20.2 KiB whl / 373 KiB | 142 | `2022-11` / `2021-07` | MIT |
| 2 | [python-dice](#python-dice) `4.0.0` | Python 逻辑 | 强（非标准符号） | `pyparsing` | 可配 CSPRNG（默认 `random`，支持 `random=`） | 任意 `dN`、`d%`、`dF`、`uS`、狂野骰 | 无 | 较慢（每次重解析，千次 1.2–1.8 s） | 21.5 KiB whl / 531 KiB | 88 | `2023-05` / `2023-05` | MIT |
| 3 | [icepool](#icepool) `2.2.2` | Python 概率 | 编程 API（非字符串） | 零第三方依赖（Python >= 3.12） | 中（精确分布；采样用 `random.randrange`） | 任意 `dN`、自定义权重/面、牌库 | 无 | 精确算极快；预构采样千次 2.1 ms | 138 KiB whl / 550 KiB | 84 | `2026-12` / `2026-07` | MIT |
| 4 | [dyce](#dyce) `0.7.0` | Python 概率 | 编程 API（非字符串） | `optype`（Py<3.13 另需 `typing_extensions`） | 可配 CSPRNG（默认 MT/PCG64，可换 `rng.RNG`） | 任意 `dN`、任意自定义面与混合池 | 无（可选图表） | 预构采样千次 5.2 ms；现算 `4d6kh3` 253 ms | 68.9 KiB whl / 889 KiB | 52 | `2026-12` / `2026-10` | MIT |
| 5 | [GNOLL](#gnoll) `4.5.5` | Python / C 核心 | 极强（TTRPG 广覆盖） | 运行零 Python 依赖（自带 C 扩展） | 偏低（默认 PCG64 + `%` 取模；编时可选 `arc4random`） | 任意 `dN`、`d%`、`dF`、符号骰 | 无 | 极快（冷导入 4.5 ms，千次 28 ms） | 325 KiB x86 whl / 804 KiB（无 armhf whl） | 52 | `2026-03` / `2025-05` | GPL-3.0 |
| 6 | [py-rolldice](#py-rolldice) `0.4.0` | Python 逻辑 | 中强（D&D 风格） | `regex`（C 扩展） | 中（`random.randint`，无注入） | 任意 `dN`、`d%`，无 `dF` | 无 | 中等（千次 73–110 ms） | 13.4 KiB whl / 3.01 MiB | 32 | `2026-06` / `2020-04` | LGPL-3.0（注） |
| 7 | [pydice3d](#pydice3d) `1.0.0` | Python 3D 物理 | 字典 API（无字符串记法） | `numpy>=2.4`、`pybullet`、`PyOpenGL`、`PyOpenGL-accelerate`、`sounddevice` | 默认物理（`random` 初态）；**支持 `targets` 预录重映射** | `d4`、`d6`、`d8`、`d10`、`d12`、`d20`、`d100`、`dF` | 3D 物理（PyBullet + OpenGL 3.3 + 音效；可无头跑物理） | 架构评估：桌面可行；缺 `armhf` 轮包且无头跑 Bullet 对 A53 极重（未实测） | 175.5 KiB whl / 原生依赖数十 MiB（缺 armhf whl） | 0 | `2026-06` / `2026-06` | **AGPL-3.0-only** |
| 8 | [rpg-dice-roller](#rpg-dice-roller) `5.5.4` | JS/TS 逻辑 | 极强（Roll20 全集） | `mathjs`、`random-js` | 可配 CSPRNG（默认 `Math.random`，内置 `nodeCrypto`/`browserCrypto`） | 任意 `dN`、`d%`、`dF`、自定义组合 | 无 | 吞吐快（千次 5–11 ms），但导入 241 ms、内存高 | 570 KiB 展开 / 11.36 MiB | 287 | `2026-11` / `2026-11` | MIT |
| 9 | [droll](#droll) `0.2.1` | JS 逻辑 | 基础（仅 `XdY+Z`） | 零依赖 | 低（`Math.random()` 浮点截断） | 任意 `dN`，无 `d%`/`dF` | 无 | 极快（导入 1.6 ms，千次 0.63 ms） | 约 12 KiB / 12.1 KiB | 21 | `2017-04` / `2017-04` | MIT |
| 10 | [dice-roller-parser](#dice-roller-parser) `0.2.6` | TS 逻辑 | 极强（Roll20 规范） | 零运行依赖（预编译 PEG） | 可配（默认 `Math.random`，支持注入 `randFunction`） | 任意 `dN`、`d%`、`dF` | 无 | 快（导入 7.6 ms，千次 3.5–6.2 ms） | 272 KiB 展开 / 272 KiB | 17 | `2022-05` / `2022-05` | MIT |
| 11 | [@3d-dice/dice-box](#3d-dicedice-box) `1.1.4` | Web 3D 物理 | 基础（高级需外挂解析器） | `@babylonjs/*`、Ammo.js WASM | 低（3D 物理决定落点；虚拟骰用 `crypto` 浮点） | 3D 含 `d4`–`d20`、`d100`、`dF`；余下虚拟 | 3D 物理（Babylon + Worker + Offscreen） | 桌面浏览器流畅；高内存/GPU，不适用设备触屏 | 10.87 MiB / 依赖超 45 MiB | 255 | `2024-10` / `2024-08` | MIT |
| 12 | [threejs-dice](#threejs-dice) `1.1.0` | Web 3D 物理 | 无（纯对象 API） | `three` `^0.90`、`cannon` `^0.6.2` | **可解耦公平**（`prepareValues` 预设结果再演动画） | `d4`、`d6`、`d8`、`d10`、`d12`、`d20`（无 `d100`/`dF`） | 3D 物理（Three.js + Cannon） | 需预演一遍物理再播放，CPU 开销翻倍（未实测） | 288 KiB / `three` 13.5 MiB | 203 | `2022-05` / `2019-02` | MIT |
| 13 | [react-dice-complete](#react-dice-complete) `2.3.2` | Web CSS 动画 | 无（组件 Props） | `react`（peer） | 可外部注入点数（默认 `Math.random()`） | **仅 `d6`** | CSS 3D 立方体翻转 | 极轻（无 WebGL/物理引擎，未实测） | 25.3 KiB / 仅依赖 React | 84 | `2026-11` / `2026-06` | ISC |
| 14 | [dice-box-threejs](#dice-box-threejs) `0.0.12` | Web 3D 物理 | 简单表达式 + `@` 强制结果 | `three` `^0.143`、`cannon-es` `^0.20` | **可解耦公平**（支持 `4d6@1,2,3,4` 外部注入） | `d2`、`d4`、`d6`、`d8`、`d10`、`d12`、`d20`、`d100`、`dF` | 3D 物理 + 材质 + 音效（Three.js） | 主线程物理渲染，中等 WebGL 开销（未实测） | 3.23 MiB / 依赖超 35 MiB | 77 | `2022-10` / `2022-10` | MIT |
| 15 | [roll-a-die](#roll-a-die) `2.0.1` | Web CSS 动画 | 无（JS 参数） | 零依赖 | 可外部注入点数（`values` 参数；默认 `Math.random()`） | **仅 `d6`** | 纯 CSS3 3D 动画 + 音效 | 极轻（零框架零 WebGL，未实测） | 105 KiB / 105 KiB | 55 | `2023-12` / `2021-04` | MIT |
| 16 | [open-dice](#open-dice) `2.0.0`（`open-dice-dnd`） | Web 3D 物理 | 对象数组 API（无字符串记法） | `cannon-es` `^0.20`、peer `three>=0.162` | **可解耦公平**（`{ dice, rolled }` 权威结果预演贴面） | `d4`、`d6`、`d8`、`d10`、`d12`、`d20`、`d100` + 自定义 GLB（无 `dF`） | 3D 物理 + 阴影 + 碰撞音效 + 法术/落地特效（Three.js + Cannon-es） | 预演录制后回放，现代浏览器流畅；不适用设备触屏（未实测） | 1.92 MiB / 含 `three` 约 22.7 MiB | 7 | `2026-12` / `2026-12` | MIT |
| 17 | [zerodi](#zerodi) `0.6.0`（`@dice-o-rolla/*`） | Web 3D 物理 / TS 模块化 | 中强（`kh/kl/dh/dl`、分值映射 `s{}`、`d66`/`d100`） | `@dimforge/rapier3d-compat`、`three` `^0.185`（`dice-core` 零依赖） | 物理决定落点（Web Crypto 53 位抛掷；支持种子 `simulate`/`replay`，**无预设面重映射**） | `d4`、`d6`、`d8`、`d10`、`d12`、`d20`、`d100`、`d66`（无 `dF`） | 3D 物理（Rapier WASM + Three.js WebGL2 + 可选 KTX2 PBR/音效） | `dice-core` 解析极快（千次 0.6–0.9 ms）；完整 3D 需 WebGL2 + WASM（未实测） | `dice-core` 40.8 KiB / 完整引擎约 32.1 MiB | 0 | `2026-11` / `2026-11` | Apache-2.0 |
| 18 | [BCDice](#bcdice) `3.17.0` | Ruby 引擎 | 极强（百余套 TRPG 规则） | Ruby 运行时、`i18n`、`racc` | 可配（默认 Ruby `Kernel.rand` MT19937，可覆写 `Randomizer`） | 任意 `dN`、`d66`、`d100`、规则专用骰 | 无 | 架构评估：中等，Ruby 解释器常驻开销大（未实测） | 1.77 MiB gem / 源码 12.5 MiB | 161 | `2026-11` / `2026-08` | BSD-3-Clause |
| 19 | [DiceParser](#diceparser) `1.9.0` | C++ 引擎 | 极强（脚本级算子与别名） | **Qt 6**（Core、Gui、Svg） | 中（`std::mt19937` + `uniform_int_distribution`） | 任意 `dN`、列表/文字骰、范围自定义 | 无（支持 SVG 静态绘图） | 架构评估：C++ 原生计算快，但 Qt6 运行时重（未实测） | 源码 649 KiB（Qt6 运行时数十 MiB） | 134 | `2026-04` / — | GPL-3.0 |
| 20 | [caith](#caith) `4.2.4` | Rust 逻辑 | 极强（TRPG 常见全集） | `pest`、`rand` | **高**（默认 `thread_rng` ChaCha12 CSPRNG + 无偏 `gen_range` + `roll_with`） | 任意 `dN`、`dF`、兼抽卡 | 无 | 架构评估：编译原生代码极快、内存极低（未实测） | 24.9 KiB crate（静态编译产物小） | 28 | `2025-03` / `2025-03` | MIT |
| 21 | [justinian/dice](#justiniandice) `v1.0.3` | Go 逻辑 | 中等（标准/Fudge/Versus/EotE） | Go 标准库（测试外零运行依赖） | 中偏低（全局 `math/rand.Intn`，不可注入） | 任意 `dN`、`dF`、星战 EotE 符号骰 | 无 | 架构评估：正则/简单解析 + Go 原生极快（未实测） | 源码 25.4 KiB（Go 二进制约 2–3 MiB） | 22 | `2024-09` / — | MIT |
| 22 | [dicescript](#dicescript) `HEAD` | Go 脚本引擎 | 极强（完整脚本语言 + COC/DND/WOD/FATE） | `golang.org/x/exp/rand`（核心轻量） | **可配 CSPRNG**（默认可序列化 PCG；内置 `NewCryptoDiceSource` + 拒绝采样无偏） | 任意 `dN`、`dF`、奖惩骰、自定义流式骰 | 无 | 架构评估：字节码虚拟机 + Go 原生快，可编译 JS（未实测） | 源码 558 KiB（Go 二进制含 VM） | 15 | `2026-07` / `2026-05`（npm） | Apache-2.0 |

> 注：`py-rolldice` 仓库根目录 `LICENSE` 文件正文为 **LGPL-3.0**，但 PyPI `0.4.0` 元数据分类器误标为 `GPLv3`；`pydice3d` 在 GitHub 页面与 PyPI 传统分类器中未识别出许可，但 `pyproject.toml` 明确声明 `license = "AGPL-3.0-only"`；`dicescript` 尚无正式语义化 Release 标签，本次核验提交为 `c4c99fe`（其母项目海豹核心 `sealdice/sealdice-core` 为 314 Star）；同名项目（如 `google/open-dice`、`SirDarcanos/opendice` 与 npm 依赖注入包 `zerodi`）的消歧见 [07 生态补充与同名消歧](#07-生态补充与同名消歧)。

### 表 2：语法特性与多面体骰子支持细分矩阵

图例：`✓` 原生支持，`△` 部分/非标准写法或需外挂模块，`✗` 不支持。

| 库名称 | 标准 `XdY+Z` | 保留/丢弃 (`kh/kl/dh/dl`) | 爆炸骰 (`!`) | 重投 (`r/ro`) | 成功计数 / 目标数 | 命运骰 (`dF`) | 百分骰 (`d%` / `d100`) | 任意面 `dN` | 自定义面 / 符号骰 | 精确概率分布 | 防 DoS 次数上限 |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `d20` | ✓ | ✓（`k`/`p`） | ✓（`e`） | ✓（`rr`/`ro`/`ra`） | △（比较算符） | ✗ | ✓（`d%` 为 0–90 十位） | ✓ | ✗ | ✗ | ✓（默认 1000） |
| `python-dice` | ✓ | ✓（`^`/`v`） | ✓（`x`/`a`） | ✓ | ✓（成功/失败） | ✓（`f`、`uS`） | ✓（`%` = `d100`） | ✓ | ✗ | ✗ | ✓（`MAX_ROLL_DICE`） |
| `icepool` | △（Python 表达式） | ✓（`.highest()`） | ✓（`.explode()`） | ✓（`.reroll()`） | ✓ | ✓（`d3 - 2`） | ✓（`d(100)`） | ✓ | ✓（任意可哈希对象） | **✓** | △（内存/算力受限于分布规模） |
| `dyce` | △（Python 表达式） | ✓（`P.at()`） | ✓（`explode()`） | ✓（`substitute()`） | ✓ | ✓（`H((-1,0,1))`） | ✓（`H(100)`） | ✓ | ✓（任意可加权面） | **✓** | △（受限于状态空间） |
| `GNOLL` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓（符号骰） | ✗ | ✓（内置防溢出/死循环） |
| `py-rolldice` | ✓ | ✓（`K`/`k`/`X`/`x`） | ✓ | ✓ | ✗ | ✗ | ✓（`%`） | ✓ | ✗ | ✗ | ✗（仅幂上限 40，无骰数上限） |
| `pydice3d` | ✗（字典 API） | ✗ | ✗ | ✗ | ✗ | ✓（`df` 3D 模型） | ✓（双 d10 模型） | ✗（8 种模型） | ✗ | ✗ | ✗ |
| `rpg-dice-roller` | ✓ | ✓ | ✓（含复合/穿透） | ✓ | ✓（含扣减失败） | ✓ | ✓ | ✓ | △（扩展骰类） | △（min/max/avg） | ✓（单组 `qty` 上限 999） |
| `droll` | ✓ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗（需写 `d100`） | ✓ | ✗ | ✗ | ✗ |
| `dice-roller-parser` | ✓ | ✓ | ✓（Roll20 全套） | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✗ | ✓（`maxRollCount=1000`） |
| `@3d-dice/dice-box` | ✓（简式） | △（外挂解析器） | △（外挂解析器） | △ | △ | ✓（3D 模型） | ✓（双 d10 模型） | △（非标转虚拟） | △（主题贴图） | ✗ | ✗ |
| `threejs-dice` | ✗（代码构造） | ✗ | ✗ | ✗ | ✗ | ✗ | ✗（需自拼两颗 d10） | ✗（仅 6 种） | △（自绘贴图） | ✗ | ✗ |
| `react-dice-complete` | ✗（Props） | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗（仅 `d6`） | ✗ | ✗ | ✗ |
| `dice-box-threejs` | ✓（简式 + `@`） | ✗ | ✗ | ✗ | ✗ | ✓（模型） | ✓（模型） | ✗（8 种模型） | △（材质颜色集） | ✗ | ✗ |
| `roll-a-die` | ✗（JS 配置） | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗（仅 `d6`） | ✗ | ✗ | ✗ |
| `open-dice`（`open-dice-dnd`） | ✗（数组配置） | ✗ | ✗ | ✗ | ✗ | ✗ | ✓（双 d10 模型） | ✗（7 种 + GLB） | ✓（SVG 贴图 / GLB 模型） | ✗ | ✗ |
| `zerodi`（`@dice-o-rolla/*`） | ✓ | ✓（`kh/kl/dh/dl`） | ✗ | ✗ | ✓（`s{...}` 分值映射） | ✗ | ✓（`d100`/`d66`） | ✗（标准物理多面体） | △（程序化 PBR 纹理） | ✗ | ✓（`dice-engine` 默认 50 颗/队列 8） |
| `BCDice` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓（含规则系） | ✓（`D100`/`D66`） | ✓ | ✓（百余规则表） | ✗ | ✓（上限 200 骰/10000 次） |
| `DiceParser` | ✓ | ✓（`k`/`kl`） | ✓（`e`） | ✓（`r`/`R`） | ✓（`c`） | △（`L[-, ,+]`） | ✓ | ✓ | ✓（列表骰 `L[...]`） | ✗ | △（支持极大数需自行限流） |
| `caith` | ✓ | ✓（`K`/`k`/`D`/`d`） | ✓（`e`/`ie`/`!`） | ✓（`r`/`ir`） | ✓（`t`/`f`） | ✓（`dF`） | ✓（`d100`） | ✓ | △（另提供牌库） | ✗ | ✓（5000 骰/5000 面，爆/重投 100） |
| `justinian/dice` | ✓ | ✓（`kh/kl/dh/dl`） | △（仅 Versus） | ✗ | ✓（Versus `vt`） | ✓（`dF`） | ✗（需写 `d100`） | ✓ | ✓（星战 EotE） | ✗ | ✗ |
| `dicescript` | ✓ | ✓（`kh/kl/dh/dl`） | ✓（WOD/DC/脚本） | ✓（脚本/规则） | ✓（WOD/COC） | ✓（`dF`） | ✓（`d100` 与奖惩） | ✓ | ✓（自定义流式/正则） | ✗ | ✓（步数与骰数计数器） |

### 表 3：公平性与随机数生成机制源码审计表

| 库名称 | 源码定位 | 默认随机数后端 | 是否 CSPRNG | 取模偏差风险 | 可注入自定义 RNG / 种子 | 物理动画与随机结果解耦 |
| --- | --- | --- | :---: | --- | --- | --- |
| `d20` | `d20/expression.py` | Python `random.randrange`（MT19937） | 否 | 无（`randrange` 内部拒绝采样） | 否（直接调全局 `random`） | 不适用（无动画） |
| `python-dice` | `dice/elements.py` | Python `random.randint`（MT19937） | 否 | 无（内部调用 `randrange`） | **是**（支持 `random=secrets.SystemRandom()`） | 不适用 |
| `icepool` | `src/icepool/population/base.py` | `random.randrange(denominator)` | 否 | 无（刻意避开浮点 `choices`，整数精确无偏） | 否（概率计算确定性精确；采样调全局 `random`） | 不适用 |
| `dyce` | `dyce/rng.py` | 有 NumPy 时用 `PCG64DXSM`，否则 `random.Random` | 否 | 无（复用 `Random.getrandbits` 拒绝采样） | **是**（可替换 `dyce.rng.RNG = secrets.SystemRandom()`） | 不适用 |
| `GNOLL` | `src/grammar/rolls/randomness.c`、`dice_core.c` | 默认 `pcg64_boundedrand_r`；编译开关 `USE_SECURE_RANDOM=1` 可切 `arc4random` | 默认否 | **存在理论取模偏差**（`value % (big + 1 - small)`） | 仅测试 Mock，无运行期 RNG 注入 | 不适用 |
| `py-rolldice` | `rolldice/rolldice.py` | Python `random.randint` / `randrange` | 否 | 无 | 否（硬编码全局 `random`） | 不适用 |
| `pydice3d` | `src/pydice3d/physics.py`、`simulation.py` | PyBullet 物理 + Python `random.uniform`/`gauss` 初态；支持 `targets` 预录重映射 | 默认否；注入时由外部决定 | 裸物理存在初态/碰撞偏差；传 `targets` 接外部 CSPRNG 可消除 | **是**（通过 `targets={"d20": [20]}` 注入） | **是（`RiggedRecording` 预录回放）** |
| `rpg-dice-roller` | `src/utilities/NumberGenerator.js` | `random-js` 的 `nativeMath`（`Math.random()`） | 默认否 | 切换 `nodeCrypto`/`browserCrypto` 后由 `random-js` 拒绝采样消除 | **是**（内置 `browserCrypto`、`nodeCrypto`、`MersenneTwister19937` 与自定义接口） | 不适用 |
| `droll` | `droll.js` | `Math.floor(Math.random() * sides) + 1` | 否 | 存在浮点缩放/实现相关弱随机性 | 否 | 不适用 |
| `dice-roller-parser` | `src/diceRoller.ts` | `Math.random`（浮点缩放） | 默认否 | 浮点缩放（取决于注入函数精度） | **是**（构造函数或 `randFunction` 属性） | 不适用 |
| `@3d-dice/dice-box` | `src/components/physics.worker.js`、`src/helpers/index.js` | 3D 骰：Ammo.js 刚体物理 + `Math.random` 初速度；虚拟骰：`crypto.getRandomValues / 2**32` | 3D 否；虚拟骰用加密熵 | 3D 存在物理模型/初态偏差；虚拟骰浮点缩放 | 否（不支持预设 3D 落地结果） | **否（强耦合）** |
| `threejs-dice` | `lib/dice.js` | 调用方施加物理力，或 `prepareValues()` 预模拟后翻转贴图映射 | 由调用方决定 | 配合外部 CSPRNG + `prepareValues()` 可达**完全无偏** | **是**（外部算好点数再传入） | **是（预模拟 + 面重映射）** |
| `react-dice-complete` | `lib/Die.tsx` | `Math.floor(Math.random() * 6) + 1` | 默认否 | 外部传入 `rollAll([values])` 时由调用方保证 | **是**（通过 `rollAll(values)` 注入结果） | **是** |
| `dice-box-threejs` | `src/DiceBox.js`、`src/DiceNotation.js` | 默认 Cannon-es 物理 + `Math.random` 初速度；支持 `@v1,v2` 预模拟重映射 | 默认否；注入时由外部决定 | 配合 `@` 注入外部 CSPRNG 结果可消除物理偏差 | **是**（支持记法后缀 `@` 注入结果） | **是（Teall 预模拟机制）** |
| `roll-a-die` | `js/roll-a-die.js` | `values ? values[i] : Math.floor(Math.random() * 6) + 1` | 默认否 | 外部传入 `values` 时由调用方保证 | **是**（通过 `values` 数组注入） | **是** |
| `open-dice`（`open-dice-dnd`） | `src/DiceRoller.js` | Cannon-es 预模拟（`Math.random()` 抛掷初态）+ 将权威 `rolled` 值绘制到朝上面并回放 | 注入时由外部决定 | 配合服务端 CSPRNG 传入 `rolled` 可达**完全无偏**（并发碰撞改向会报告 `variances`） | **是**（`roll([{ dice, rolled }])` 权威注入） | **是（预录贴面回放）** |
| `zerodi`（`@dice-o-rolla/*`） | `packages/dice-core/src/random/random-source.ts` | Rapier 3D 刚体物理落点决定结果；抛掷随机源默认 `cryptoRandomSource`（53 位 Web Crypto） | 抛掷熵为 CSPRNG；结果属物理模拟 | 物理模型/初速度仍可能引入微弱分布偏差，无数学均匀证明 | **是**（支持 `SeededRandomSource` + 确定性 `simulate`/`replay`） | **否（结果由刚体落地决定）** |
| `BCDice` | `lib/bcdice/randomizer.rb` | Ruby `Kernel.rand(sides) + 1`（MT19937） | 否 | 无（Ruby 整数 `rand` 使用无偏拒绝采样） | **是**（子类覆写 `Randomizer#rand_inner`，可接 `SecureRandom`） | 不适用 |
| `DiceParser` | `src/libparser/die.cpp` | `std::mt19937`（`seed_seq` 初始化）+ `std::uniform_int_distribution` | 否 | 无 | 有限（静态类成员 `s_rng`，无独立实例注入接口） | 不适用 |
| `caith` | `src/lib.rs` | Rust `rand::thread_rng()`（`rand 0.8` 为 ChaCha12 CSPRNG）+ `gen_range` | **是** | 无（`rand` 内部 Lemire / 拒绝采样） | **是**（`roll_with(&mut rng)` 支持任意 `rand::Rng`） | 不适用 |
| `justinian/dice` | `std.go`、`fudge.go` | Go 全局 `math/rand.Intn` | 否 | 无（`math/rand.Intn` 内部拒绝采样） | 否（仅能改全局 `rand.Seed`） | 不适用 |
| `dicescript` | `rand_source.go`、`roll_func.go` | 默认 `PCGSource`（毫秒时间种子，16 B 状态可序列化）；内置 `NewCryptoDiceSource()` | 默认否；**内置可选是** | 无（`_roll64`/`_roll32` 手写位掩码 + 拒绝采样） | **是**（`ctx.RandSrc` 接受任意 `DiceSource`，可切 `crypto/rand`） | 不适用 |

### 表 4：本机隔离运行效率与安装体量实测对比

**测试环境**：Linux `x86_64`，CPython `3.12.3`，Node.js `v22.23.1`。Python 端在全新 `uv` 隔离虚拟环境中逐一安装，Node.js 端在全新临时目录执行 `npm install`；冷导入通过 5 次独立子进程（JS 使用动态 `await import()` 避开静态导入提升）测中位数；表达式吞吐关闭 `tracemalloc`，预热后测 5 轮 × 1,000 次取中位数；峰值内存另行采集。**注意：本表为开发机 `x86_64` 数据，NanoKVM Go（双核 Cortex-A53 32 位 `armhf`）耗时预计显著高于本表，实机性能待验证。**

| 测试对象（版本） | 运行时 | 隔离安装体积（含依赖 / 包数） | 冷导入耗时 | `1d20+5` 千次耗时 | `4d6kh3` 千次耗时 | Python 峰值分配 (`tracemalloc`) | 进程 RSS |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| **对照基准：Python 标准库 `secrets`** | CPython 3.12 | 0 B（0 包） | 2.18 ms | 0.78 ms | 3.11 ms | 0.69 KiB | 15.7 MiB |
| `d20` (`1.1.2`) | CPython 3.12 | 373 KiB（3 包） | 87.58 ms | 5.03 ms（缓存） | 13.93 ms（缓存） | 66.9 KiB | 23.4 MiB |
| `python-dice` (`4.0.0`) | CPython 3.12 | 531 KiB（2 包） | 65.83 ms | 1,802.05 ms | 1,206.08 ms | 3,558 KiB | 30.9 MiB |
| `icepool` (`2.2.2`) | CPython 3.12 | 550 KiB（1 包） | 64.25 ms | 42.04 ms（含构型） | 73.07 ms（含构型；预构采样 2.05 ms） | 9.4 KiB | 18.8 MiB |
| `dyce` (`0.7.0`) | CPython 3.12 | 889 KiB（3 包） | 67.55 ms | 17.48 ms（含构型） | 252.55 ms（含构型；预构采样 5.24 ms） | 178.0 KiB | 26.1 MiB |
| `py-rolldice` (`0.4.0`) | CPython 3.12 | 3.01 MiB（2 包，含 `regex`） | 31.48 ms | 110.42 ms | 72.95 ms | 64.6 KiB | 23.9 MiB |
| `gnoll` (`4.5.5`) | CPython 3.12 + C | 804 KiB（1 包，仅 x86_64 whl） | 4.49 ms | 28.17 ms | 28.34 ms | 14.9 KiB | 14.6 MiB |
| `rpg-dice-roller` (`5.5.4`) | Node v22 | 11.36 MiB（12 包，含 `mathjs`） | 241.13 ms | 10.71 ms | 5.41 ms | 不适用 | 130.6 MiB |
| `droll` (`0.2.1`) | Node v22 | 12.1 KiB（1 包） | 1.60 ms | 0.63 ms | 不支持 | 不适用 | 50.7 MiB |
| `dice-roller-parser` (`0.2.6`) | Node v22 | 272 KiB（1 包） | 7.56 ms | 6.21 ms | 3.52 ms | 不适用 | 56.0 MiB |
| `@dice-o-rolla/dice-core` (`0.6.0`，`zerodi`) | Node v22 | 40.8 KiB（1 包） | 2.36 ms | 0.95 ms（仅解析） | 0.57 ms（仅解析） | 不适用 | 53.8 MiB |
| 同名补充：`opendice` (`2.0.0`，`SirDarcanos`) | Node v22 | 97.5 KiB（1 包） | 3.53 ms | 2.33 ms（CSPRNG） | 2.40 ms（CSPRNG） | 不适用 | 54.1 MiB |

关键实测发现：

1. **`d20` 的 LRU 缓存效应显著**：重复表达式命中 `cachetools` 缓存后千次仅 5–14 ms；另测 1,000 条**各不相同的未缓存表达式**（`d20.parse(f"4d6kh3+{i}")`）耗时为 **24.58 ms**，依然比无缓存的 `python-dice`（1,206 ms）快约两个数量级。
2. **`rpg-dice-roller` 的重量源自 `mathjs`**：单库展开仅 570 KiB，但直接依赖 `mathjs@15.2.0`（单包展开即达 9.00 MiB），导致冷导入耗时 241 ms、Node RSS 飙升至 130.6 MiB；相比之下，零依赖的 `@dice-o-rolla/dice-core`（40.8 KiB）与 `opendice`（97.5 KiB，默认 CSPRNG 拒绝采样）冷导入仅 2.4–3.5 ms。
3. **概率库与掷骰库分工明显**：`icepool` 与 `dyce` 每次调用都在做**精确组合概率求解**；若预先构建好分布对象再重复 `.sample()`，千次仅需 **2.05 ms / 5.24 ms**。
4. **3D 物理与渲染引擎依赖体量对照**（包注册表 `unpackedSize` 快照；浏览器打包经 Tree-Shaking 后通常压缩至 1–4 MiB 级，但仍包含 WASM 与材质资源）：
   - `@3d-dice/dice-box`：本体 10.87 MiB + `@babylonjs/core`（32.60 MiB）+ `loaders`（1.45 MiB）+ `materials`（966 KiB）。
   - `zerodi`（`@dice-o-rolla/dice-engine`）：核心 6 个包合计约 297 KiB + `@dimforge/rapier3d-compat`（9.70 MiB）+ `three@0.185.0`（22.10 MiB）；可选 `@dice-o-rolla/dice-assets` 另增 2.68 MiB。
   - `dice-box-threejs`：本体 3.23 MiB + `three@0.143.0`（31.39 MiB）+ `cannon-es`（756 KiB）。
   - `open-dice`（`open-dice-dnd`）：本体 1.92 MiB + `cannon-es`（756 KiB）+ peer `three@0.187.0`（20.06 MiB）。
   - `threejs-dice`：本体 288 KiB + `three@0.90.0`（13.55 MiB）+ `cannon@0.6.2`。
   - `pydice3d`：纯 Python 轮包 175.5 KiB，但强依赖 `numpy>=2.4`、`pybullet>=3.2`、`PyOpenGL`、`PyOpenGL-accelerate`、`sounddevice`（要求 Python `>=3.13`，本机 CPython 3.12 环境未安装，且 PyPI 对其中 3 个原生扩展均**无 `armhf` 轮包**）。

### 表 5：网页端与设备端可同时适配的三方库

从全部 22 款库中筛选出**同一套源码或官方双端发行包可同时运行于“NanoKVM Go 设备端（Linux `armhf` / CPython 3.13）”与“浏览器网页端（JS / WASM）”**的三方库，并明确其双端运行机制、额外代价与适用边界：

| 适配级别 | 库名称与许可 | 设备端适配方式（NanoKVM Go `armhf`） | 网页端适配方式（浏览器） | 双端公平性一致度 | 动画能力 | 双端综合代价与 NanoKVM Go 适配结论 |
| --- | --- | --- | --- | --- | --- | --- |
| **官方双端发行** | [dicescript](#dicescript)（Apache-2.0） | Go 原生交叉编译 `GOARCH=arm GOARM=7` 服务/CLI，无 Python 依赖 | 官方 `jsport/`（GopherJS + Webpack）发布 npm `dicescript`（`0.2.0`，1.59 MiB） | 高：设备端可切 `NewCryptoDiceSource()` + 拒绝采样无偏，双端共用同一 VM 与语法 | 无 | **官方开箱最完整的双端逻辑引擎**；需在设备端运行 Go 进程，适合中文 TRPG 复杂脚本路线，对纯 Python 触屏略重。 |
| **官方双端运行** | [icepool](#icepool)（MIT） | 纯 Python 零依赖 wheel（138 KiB / 展开 550 KiB），原生运行于固件 CPython 3.13 | 官方原生支持 **Pyodide**（浏览器 WASM 版 Python，已上线 Icecup 纯前端应用） | 精确大整数分布双端完全一致；采样依赖 `random.randrange`（非 CSPRNG） | 无 | **Python 零编译双端概率引擎**；缺点是网页端加载 Pyodide 运行时约十余 MiB，且无文本记法解析。 |
| **原生单核双编（需薄胶水）** | [caith](#caith)（MIT） | 纯 Rust（仅 `pest` + `rand`）交叉编译 `armv7-unknown-linux-gnueabihf` 原生程序或 PyO3 扩展 | 编写薄封装 crate 启用 `getrandom/js` + `wasm-bindgen` 编译为轻量 WASM | **极高**：默认 ChaCha12 CSPRNG + 无偏 `gen_range`，浏览器端直连 `crypto.getRandomValues` | 无 | **综合性能、体积、许可与公平性最优的双端逻辑路径**；无官方预编译包，需项目自维护 Rust 交叉编译与 WASM 胶水层。 |
| **官方双端绑定（存在硬阻塞）** | [GNOLL](#gnoll)（**GPL-3.0**） | C 核心交叉编译 `armhf` 共享库供 Python 调用（PyPI 缺 `armhf` 轮包） | 仓库 `Makefile` 支持 Emscripten (`emcc`) 编译 JS/WASM（无官方 npm 包） | 偏低：默认 PCG64 且 `dice_core.c` 用 `%` 取模 | 无 | 虽以跨语言同核为目标，但 **GPL-3.0 强传染** + 缺 `armhf` 轮包 + 取模偏差，**不建议选用**。 |
| **官方双端发行（体量超标）** | [BCDice](#bcdice)（BSD-3-Clause） | 需在设备安装完整 Ruby 运行时 + 12.5 MiB 规则库 | 官方 Opal 移植仓库 `bcdice/bcdice-js`（26 Star），npm `bcdice` `4.10.0` 展开 **45.83 MiB** | 高（可注入 `SecureRandom` / 定制随机源） | 无 | 虽官方提供双端包，但设备端 Ruby 运行时与网页端 45.8 MiB 体积双双远超 256 MB 嵌入式预算，**明确排除**。 |
| **间接双端（Pyodide / Go WASM）** | [d20](#d20) / [python-dice](#python-dice) / [dyce](#dyce) / [justinian/dice](#justiniandice)（MIT） | Python 三库原生跑于 CPython 3.13；`justinian/dice` 交叉编译 Go `armhf` | Python 三库可借助 Pyodide 在浏览器运行；`justinian/dice` 可用 `GOOS=js GOARCH=wasm` 编译 | 除 `python-dice`/`dyce` 可切 `SystemRandom` 外，其余默认非 CSPRNG | 无 | 均无官方网页发行包，网页端需额外承载 Pyodide（十余 MiB）或 Go WASM（约 2 MiB+）运行时，双端复用性价比低。 |

> **关键边界说明**：
> 1. **纯 JS/TS 逻辑库**（`rpg-dice-roller`、`dice-roller-parser`、`droll`、`@dice-o-rolla/dice-core`、`opendice`）仅原生适配网页端；NanoKVM Go 固件**未预装 Node.js / Deno / Bun**（空 Node 进程 RSS 已超 50 MiB，见表 4），不宜为跑骰子库在 256 MB 设备上引入 JS 运行时。
> 2. **全部 3D / CSS 动画库**（`@3d-dice/dice-box`、`open-dice`、`zerodi`、`dice-box-threejs`、`threejs-dice`、`react-dice-complete`、`roll-a-die`、`pydice3d`）**均无法同时覆盖设备触屏与浏览器端**：Web 3D 库依赖浏览器 WebGL/DOM，而 `pydice3d` 依赖桌面 OpenGL 3.3 与缺失 `armhf` 轮包的 `pybullet`，无法在 `/dev/fb0` 与浏览器中共用。

### 表 6：多骰子支持能力专项对比

“多面体支持（`d4`–`d100` / 任意 `dN`）”解决的是**单颗骰子有几面**，而“多骰子支持”决定的是**一次投掷能否可靠处理多颗同型骰、异型混合组（如 `1d20 + 2d6 + 1d4`）、分组筛选与单颗明细、3D 托盘并发/中途加骰以及超大颗数防护**。下表基于源码审计逐库对比全部 22 款开源库的多骰子能力：

| 库名称 | 同型多颗 (`NdS`) | 异型混合（如 `1d20+2d6`） | 分组 / 骰池与单颗明细 | 3D 并发 / 中途加骰 | 内置数量上限 / 拥挤保护 | 多骰子综合评价 |
| --- | --- | --- | --- | --- | --- | --- |
| [d20](#d20) | ✓（全套 `k`/`p`/`e`/`rr`） | ✓（完整四则表达式与括号） | ✓（原生集合 `(1d4+1, 2d6kl1)kh1`、AST 含每颗明细与 `[fire]` 标注） | 不适用 | `RollContext(max_rolls=1000)` 全局总骰次上限 | 逻辑层标杆，混合组与分组 AST 明细最清晰 |
| [python-dice](#python-dice) | ✓（返回 `IntegerList` 单颗列表，含狂野骰 `w`） | ✓（算术 + 逗号列表 `1d20, 2d6` + `\|` 列表合并） | ✓（列表逐项加减 `.+`/`.-`、排序 `s`、`verbose_print` 明细） | 不适用 | `MAX_ROLL_DICE = 2**20`（1,048,576，可配 `max_dice=`）、`MAX_EXPLOSIONS = 256` | 列表化多骰表达强，但默认上限过高且解析慢 |
| [icepool](#icepool) | ✓（`d(6).pool(N)` 精确 DP 求解大骰池） | ✓（`Pool([d(6), d(8), d(20)])` 与分布算术组合） | △（专注精确多集合分布与牌库，单次 `.sample()` 无文本明细树） | 不适用 | 无硬上限；DP 算法在大同型池高效，超大异型状态空间受算力/内存限制 | 大规模多骰池精确概率计算最强 |
| [dyce](#dyce) | ✓（`4 @ P(6)` / `4 @ H(6)`） | ✓（`P(6, 8, 20)` 异型骰池与直方图算术） | △（`P` 保留有序单颗支持 `.at()` 切片与 `P.survey`，无文本明细） | 不适用 | 无硬上限；多颗异型混合池状态空间膨胀快于 `icepool` | 中小规模异型骰池概率探索直观 |
| [GNOLL](#gnoll) | ✓（C 原生循环；大数可启 CLT 近似，放弃单颗明细） | ✓（完整混合算术、过滤与分号多掷） | ✓（返回总值与 `breakdown` 数组，支持符号骰池） | 不适用 | `GNOLL_MAX_DICE_PER_ROLL = 1,000,000`、`EXPLOSION_LIMIT = 50`、`MAX_ITERATION = 20` | C 原生大骰量吞吐高、限流明确，但 GPL/缺 `armhf` 轮包 |
| [py-rolldice](#py-rolldice) | ✓（含 `K`/`k`/`X`/`x` 与单颗加减乘 `a`/`s`/`m`） | ✓（支持 `2d6 + 1d4` 与 `max(2d6, 3d4)` 等函数） | △（仅输出扁平 `explanation` 字符串，无结构化单颗/分组对象） | 不适用 | **无骰数上限**（仅幂上限 `MAX_POWER = 40`，超大 `N` 易 OOM） | 支持混合算术，但缺结构化明细与骰数限流 |
| [pydice3d](#pydice3d) | ✓（`spec={"d6": 4}`） | ✓（`spec={"d6": 2, "d20": 1, "d100": 1}`，`d100` 自动拆双 `d10`） | △（`result.as_dict()` 按骰型分组返回每颗点数，无 `kh`/`dl` 规则） | **仅单次整盘投掷**（每轮重建 PyBullet 世界，无中途加骰；支持全量 `targets` 预录） | **无硬数量上限**；`spawner.py` 用半径防重叠放置（`max_attempts=60`），过多易拥挤卡顿 | 桌面 PyBullet 异型多骰完整，但无中途加骰与数量上限 |
| [rpg-dice-roller](#rpg-dice-roller) | ✓（Roll20 全套修饰符） | ✓（混合算术、嵌套与数学函数） | ✓（原生 Roll20 分组 `{4d6, 3d8}kh1`、`RollResults` 树与 JSON 导出） | 不适用 | `StandardDice` 硬限制单组 `qty` 为 **`1..999`**（超限抛 `RangeError`） | JS 逻辑层多骰分组与明细最完整（唯 `mathjs` 偏重） |
| [droll](#droll) | ✓（仅单一 `XdY[+/-Z]`，返回 `rolls[]` 与 `total`） | **✗**（正则 `/^([1-9]\d*)?d([1-9]\d*)([+-]\d+)?$/i` 硬拒绝 `1d20+2d6`） | △（仅单组扁平 `rolls[]`，无分组、无保弃） | 不适用 | **无任何上限**（大 `X` 无保护） | **多骰能力极弱**，仅限单组同型基础投掷 |
| [dice-roller-parser](#dice-roller-parser) | ✓（Roll20 修饰符、排序与匹配） | ✓（混合四则运算与内联表达式） | ✓（Roll20 分组 `{...}` 与子组修饰、AST 保留每颗 `valid`/`drop`/`explode`/`order`） | 不适用 | 默认 **`maxRollCount = 1000`**（按单组骰数及爆炸次数限流） | 轻量且多骰分组、明细与限流最均衡的 JS 解析库 |
| [@3d-dice/dice-box](#3d-dicedice-box) | ✓（`"4d6"`，Worker + Ammo.js 物理） | ✓（数组 `roll(["2d20", "4d6", "1d8"])`） | ✓（按 `groupId`/`rollId` 维护 `rollGroupData` 组小计与单颗值；`kh`/`dl` 需外挂解析器） | **✓**：原生 **`add()`** 中途追加骰子至现有桌面并支持按组 **`reroll()`** | **无硬数量上限**；Worker 化对 ~10–30 颗较稳，过多易在托盘内堆积延缓静止 | 3D 视觉多骰并发与增删体验最优，但结果与物理强耦合 |
| [threejs-dice](#threejs-dice) | △（需调用方循环手动实例化并分配初始位置与速度） | △（可混装 `DiceD4`–`DiceD20` 后传入 `prepareValues([...])`） | ✗（无分组概念，需业务层自行遍历实例聚合） | **✗**（`prepareValues()` 遇 `throwRunning` 直接抛错，禁止中途加骰或并发） | **无上限与防重叠布局**；主线程双倍步进在大骰数下易卡顿 | 底层原始，多骰排布与编排全靠业务自建 |
| [react-dice-complete](#react-dice-complete) | △（仅 `d6`，通过 `numDice` 指定颗数，可点击单颗重投） | **✗**（视觉与逻辑仅 `d6`，不支持多面体混投） | △（`rollDone(total, values[])` 返回总和与每颗数组，无分组） | ✗（仅 `rollAll([values])` 整组翻转或单颗点击，无物理碰撞） | 无硬上限（受 DOM/CSS 网格空间约束） | 仅限少量同型 `d6` 轻量网格 |
| [dice-box-threejs](#dice-box-threejs) | ✓（`"6d6@4,4,4,4,4,4"`） | ✓（`DiceNotation` 支持混合记法与 `@` 全量预设值） | △（含 `groupID`/`sets` 扁平分组与单颗结果，不支持 `kh`/`dl` 筛选） | **✗**（单次整盘重投，**无中途加骰**；支持全量 `@` 预设结果） | 解析器循环设 `breaklimit = 30` 组，但**无物理总颗数上限**；主线程 >20–30 颗易卡顿 | 支持异型混合 + 预设公平结果，但缺中途加骰 |
| [roll-a-die](#roll-a-die) | △（仅 `d6`，通过 `numberOfDice` 与 `values[]` 指定） | **✗**（仅 `d6`） | △（`callback(values[])` 返回点数数组，无分组聚合） | ✗（独立 CSS3 动画，无物理交互与中途追加） | 无硬上限（受容器排版尺寸限制） | 仅限少量同型 `d6` 超轻场景 |
| [open-dice](#open-dice)（`open-dice-dnd`） | ✓（对象数组传入多颗配置） | ✓（任意混合数组 `[{ dice: "d20", rolled: 15 }, { dice: "d6", rolled: 4 }]`，`d100` 自动拆双 `d10`） | ✓（按 `diceBatches[]` 分批追踪，每批独立返回 `{ total, results, variances }` 与 `onBatchSettled`） | **✓（预设公平并发最强）**：原生 **`addDice()`** 排队追加批次并在活世界副本预演贴面，撞翻旧骰显式报 `variances` | 无硬总颗数上限（由调用方按屏效限流）；多批并发自动排队预演，避免预测冲突 | **唯一兼顾异型混合 + 权威预设公平 + 中途加骰的 Web 3D 引擎** |
| [zerodi](#zerodi)（`@dice-o-rolla/*`） | ✓（回归测试覆盖 `20d6`/`50d6`） | ✓（多相加项 `1d8 + 2d6 - 1`，禁负骰项；`d100`/`d66` 拆双物理体） | ✓（保留每颗 `included` 保弃标记、项/逻辑骰/物理体来源坐标与配对角色元数据） | △（**FIFO 串行队列**，新 `roll()` 等待前一次完成并换桌，**不支持中途同桌加骰**；支持 `AbortSignal` 取消） | **保护最完善**：`dice-engine` 默认 **`maxLogicalDice=50`、`maxPhysicalDice=50`、`maxQueuedRolls=8`、`maxNotationLength=256`** + 10 s 静止硬超时 | 限流、排队与来源追溯工程最规范，但无中途加骰且结果与物理强耦合 |
| [BCDice](#bcdice) | ✓（`roll_sum` / `roll_barabara` 多骰池） | ✓（标准 `2D6+1D4` 及百余规则专用多骰组合） | ✓（`detailed_rand_results` 记录每颗种类/面数/点数，规则引擎输出完整明细） | 不适用 | 严格硬上限 **`UPPER_LIMIT_DICE_TIMES = 200`**（单次）、**`UPPER_LIMIT_RANDS = 10000`**（单指令累计） | 多骰限流与规则级骰池支持极为严谨 |
| [DiceParser](#diceparser) | ✓（支持超大颗数、排序、爆炸与条件计数） | ✓（复杂混合算术、分号 `;` 多指令链、合并算子） | ✓（指令树保留每步骰值列表、支持排序与分类结果） | 不适用 | 无严格小默认上限（官方示例支持十万颗级，需调用方限流） | 大批量与多指令链能力极强，但须外部限流 |
| [caith](#caith) | ✓（含 `^` / `^+` / `^#` 整组重复投掷、求和与排序） | ✓（`2d6 + 3d10` 等混合算术，并暴露 `Roller::dices()` 枚举所有骰子） | ✓（`RollResult` 区分单次与重复组，保留每颗原始值、爆炸/重投记录与总计） | 不适用 | **内置防 OOM 硬上限**：`MAX_NUMBER_OF_DICE = 5000`、`MAX_DICE_SIDES = 5000`，爆炸与重投各上限 100 次 | 原生高性能 + 重复组 + 完备限流 + CSPRNG，逻辑多骰极佳 |
| [justinian/dice](#justiniandice) | ✓（`xdy[kh/kl/dh/dl]`、`xdf`、`xdyvt`） | **✗**（标准正则模板仅匹配单组 `xdy`，不支持 `2d6 + 1d4`；仅 EotE 叙事骰支持多色组合如 `2g 1p`） | △（`StdResult` 含 `Rolls`/`Dropped` 切片，无多组聚合） | 不适用 | **无任何上限**（大 `x` 无保护） | 仅适合单组同型骰或 EotE，不支持通用异型混合 |
| [dicescript](#dicescript) | ✓（常规、WOD 骰池、COC 多颗奖惩骰、DC 双十字） | ✓（完整脚本语言：任意混合算术、数组/循环批量掷骰与函数封装） | ✓（`GetDetailText()` 与按 `Tag` 分类详情，保留每组与每颗明细） | 不适用 | 内置 **`OpCountLimit`**（每次 `NdS` 按 `times` 累加操作计数）与 **`ParseExprLimit`**，堆栈限深 1,000 | 脚本级多骰批处理与中式规则骰池支持最全 |

**多骰子专项核验关键结论**：

1. **警惕逻辑层“伪多骰”局限**：`droll` 与 `justinian/dice` 虽能掷 `4d6` 这类同型多颗，但源码正则仅匹配单一骰项，**无法解析 `1d20 + 2d6 + 1d4` 之类的异型混合公式**；凡涉及标准 RPG 攻击/伤害混合掷骰，均应排除此类单模板解析器。
2. **Web 3D 引擎的多骰分水岭在于“中途加骰”与“公平预设”能否兼得**：
   - **`open-dice`（`open-dice-dnd`）** 是全部 Web 3D 库中唯一同时实现**异型混合 + 权威预设公平结果 + `addDice()` 中途加骰**的方案，且在活桌碰撞改变旧骰朝向时会通过 `variances` 显式告警；
   - **`@3d-dice/dice-box`** 的 `add()`/`reroll()` 与 `groupId` 分组交互最顺手，但结果由 Ammo.js 物理直接决定，无法接入后端 CSPRNG；
   - **`zerodi`（`@dice-o-rolla/*`）** 的多骰防护（默认 50 颗上限、8 深度 FIFO 队列、10 s 静止硬超时与每颗 `included`/来源坐标追溯）工程设计最严密，但不支持中途同桌加骰且同样缺乏预设面重映射；
   - **`dice-box-threejs`** 与 **`pydice3d`** 支持异型混合与预设结果，但均为单次整盘投掷，不支持中途加骰。
3. **概率引擎与逻辑引擎的多骰伸缩性不同**：在精确概率模式下，`icepool` 借助动态规划能快速求解较大规模同型/多集合骰池（如 `20d6kh3`），而 `dyce` 在高维异型混合池上状态空间增长明显更快；若仅需单次随机抽样而非精确分布，轻量逻辑引擎（或自研 `secrets` 核心）在任意多骰规模下的内存与时间开销均远低于概率引擎。
4. **防 DoS 数量上限不可缺省**：22 款库中仅 `d20`、`python-dice`（默认 104 万偏大）、`GNOLL`、`rpg-dice-roller`、`dice-roller-parser`、`zerodi`、`BCDice`、`caith`、`dicescript` 具备明确的骰数或操作次数硬上限；在 256 MB 嵌入式设备或对外 Web 接口中，无论是否采用第三方库，都必须在入口层将总颗数、总爆炸次数与 3D 物理渲染颗数收紧到设备可承载范围。

## 03 Python 开源骰子库详述

### `d20`

`avrae/d20` 是知名 D&D 5e Discord 机器人 Avrae 的官方掷骰引擎，使用 Lark 语法分析器构建 AST，并内建执行步数上限与 Markdown 格式化输出，是目前 Python 生态中最成熟、工程化程度最高的 TRPG 掷骰库。

- **版本 / 最后更新 / Star / 许可**：`1.1.2`（提交 `ad2ce25`）｜提交 `2022-11` / PyPI `2021-07`｜142 Star｜MIT
- **依赖与 Debian 适配**：依赖 `lark-parser (~=0.9.0)` 与 `cachetools (>=3.1.0)`，隔离安装总计 373 KiB。Debian Trixie 源无 `python3-d20`，且系统源的 `python3-lark`（`1.2.2-1`）与旧包名 `lark-parser` 不一致，部署需注意兼容验证。
- **语法、多面体与公平性**：支持四则运算、比较、`k`/`p`（保/弃）、`rr`/`ro`/`ra`（重投）、`e`（爆炸）、`mi`/`ma`（上下限）、注释与标注；支持任意 `dN` 与 `d%`（注意其 `d%` 表示十位 0–90 而非 1–100），**不支持 `dF` 命运骰**。`d20/expression.py` 直接调用 `random.randrange(self.size) + 1`，无取模偏差但非 CSPRNG，且未提供按次注入 RNG 的参数。
- **动画与效率**：无动画；LRU 缓存下千次 `1d20+5` 仅 5.03 ms，冷导入 87.58 ms（主要消耗在 Lark 语法表加载）。

**优点**

- AST 结构清晰、可扩展自定义 `Stringifier` 与节点遍历，内置 `RollContext(max_rolls=1000)` 防止恶意表达式死循环。
- 语法贴合 D&D / d20 主流习惯，重复表达式执行极快，MIT 许可友好。

**缺点**

- 依赖已停更的旧包名 `lark-parser (~=0.9.0)`，在新版本环境或 Debian APT 体系中容易产生命名与依赖管理摩擦。
- 不支持注入 `secrets.SystemRandom()`，无法原生满足密码学公平要求；原生不支持 `dF`。

**使用方法**

```python
import d20

result = d20.roll("4d6kh3 + 2 [str]")
print(result.total)       # 最终整数总值
print(str(result))        # 带弃骰删除线的格式化过程
print(result.crit)        # CritType 枚举（针对 d20 检定）
```

**库链接**

- GitHub：[avrae/d20](https://github.com/avrae/d20)
- PyPI：[d20](https://pypi.org/project/d20/)
- 文档：[d20 Read the Docs](https://d20.readthedocs.io/en/latest/)

---

### `python-dice`

`borntyping/python-dice`（PyPI 包名 `dice`）是老牌轻量级 Python 掷骰库及 `roll` 命令行工具，基于 `pyparsing` 实现，作者已将其标注为功能完结（仅维护缺陷与安全修复）。

- **版本 / 最后更新 / Star / 许可**：`4.0.0`（提交 `742ce6a`）｜提交 `2023-05` / PyPI `2023-05`｜88 Star｜MIT
- **依赖与 Debian 适配**：仅依赖 `pyparsing>=2.4.1`，总计 531 KiB。Debian Trixie 提供 `python3-pyparsing`（`3.1.2-1`，展开 472 KiB），但无 `python3-dice` 系统包。
- **语法、多面体与公平性**：支持任意 `dN`、`%`（`d100`）、命运骰（`f`/`uS`）、狂野骰（`w`）、爆炸（`x`/`a`）、重投、成功计数及向量运算，但保留最高/最低采用非标准符号 `^`/`v`（如 `4d6^3`）。**源码亮点**：`dice/elements.py` 接受 `random=` 关键字参数，可直接传入 `secrets.SystemRandom()` 实现加密安全无偏掷骰。
- **动画与效率**：无动画；由于每次调用均由 `pyparsing` 重新解析，千次 `1d20+5` 高达 1,802 ms，是所有实测 Python 库中最慢的一款。

**优点**

- 原生支持传入 `random=secrets.SystemRandom()`，公平性改造门槛极低。
- 语法覆盖狂野骰与命运骰，支持 `roll_min`/`roll_max` 边界计算，依赖单一且可复用 Debian `python3-pyparsing`。

**缺点**

- `pyparsing` 无 AST 缓存且解析开销高，千次级批量计算性能极差，在 Cortex-A53 上单次响应可能出现可感知卡顿。
- 保留/丢弃算符使用 `^`/`v` 而非主流 `kh`/`kl`/`dl`，用户学习成本高，且项目不再新增特性。

**使用方法**

```python
import secrets
import dice

csprng = secrets.SystemRandom()
rolls = dice.roll("4d6^3", random=csprng)
print(list(rolls), sum(rolls))
```

**库链接**

- GitHub：[borntyping/python-dice](https://github.com/borntyping/python-dice)
- PyPI：[dice](https://pypi.org/project/dice/)

---

### `icepool`

`HighDiceRoller/icepool` 是面向桌游机制设计与精确概率计算的纯 Python 库，擅长用动态规划高效求解大规模骰池的精确离散分布，同时也提供精确采样能力。

- **版本 / 最后更新 / Star / 许可**：`2.2.2`（提交 `8927d60`）｜提交 `2026-12` / PyPI `2026-07`｜84 Star｜MIT
- **依赖与 Debian 适配**：**零第三方依赖**，仅要求 Python `>=3.12`（契合 NanoKVM Go 固件 CPython 3.13），隔离安装 550 KiB。
- **语法、多面体与公平性**：无文本记法解析器，通过 Python 运算符与链式 API（如 `d(6).pool(4).highest(3).sum()`）建模；支持任意面数 `d(N)`、非均匀自定义面、牌库（无放回抽样）与复杂对抗机制。分布结果为精确大整数分子/分母；`.sample()` 使用 `random.randrange(self.denominator())`，刻意避开浮点 `random.choices` 带来的精度偏差，但默认使用全局 `random`（非 CSPRNG）。
- **动画与效率**：无动画；实时构建分布并采样千次需 42–73 ms，若先构建分布对象再连续 `.sample()`，千次仅需 **2.05 ms**，峰值内存极低（9.4 KiB）。

**优点**

- 零第三方依赖、纯标准库、完美兼容 Python 3.12+，甚至可直接运行在浏览器 Pyodide 中。
- 精确求解大骰池（如 20d6 取高、凑顺子/对子、Risk 对抗）的算法效率在 Python 生态中处于领先水平。

**缺点**

- 不提供字符串骰子记法解析（不能直接解析 `"4d6kh3+2"`），不适合直接作为交互式记法计算器。
- `.sample()` 未暴露独立的 RNG 参数注入，需要密码学随机时需二次封装。

**使用方法**

```python
import icepool

dist = icepool.d(6).pool(4).highest(3).sum()
print(f"期望值: {dist.mean():.4f}")
print(f"单次采样: {dist.sample()}")
```

**库链接**

- GitHub：[HighDiceRoller/icepool](https://github.com/HighDiceRoller/icepool)
- PyPI：[icepool](https://pypi.org/project/icepool/)
- 在线工具：[Icecup](https://highdiceroller.github.io/icepool/apps/icecup.html)

---

### `dyce`

`posita/dyce` 是另一款知名 Python 离散概率探索库（定位类似本地 Python 版 AnyDice），以直方图 `H` 和骰池 `P` 为核心抽象，注重直观的概率建模与可视化。

- **版本 / 最后更新 / Star / 许可**：`0.7.0`（提交 `6cdee01`）｜提交 `2026-12` / PyPI `2026-10`｜52 Star｜MIT（仓库 `LICENSE` 正文为 MIT，因含 Markdown 标题导致 GitHub API 识别为 `NOASSERTION`）
- **依赖与 Debian 适配**：核心依赖 `optype`（CPython 3.13 下无需 `typing_extensions`），可选 `matplotlib` 与 `numpy`；本机隔离安装 889 KiB。Debian Trixie 源无 `python3-dyce` 与 `python3-optype`。
- **语法、多面体与公平性**：无文本记法解析器，采用 `4 @ P(6)`、`P.at(slice(1, None))` 等 Python 表达式建模；支持任意面数与自定义面值/权重。**源码亮点**：`dyce/rng.py` 在存在 NumPy 时默认使用 `PCG64DXSM`，缺失时平滑回退到标准库 `random.Random`，且允许全局替换 `dyce.rng.RNG = secrets.SystemRandom()`。
- **动画与效率**：无实时滚动动画（仅提供文本条形图与可选静态分布图）。预构对象后 `.sample()` 千次需 5.24 ms；每次重建 `4d6kh3` 分布并采样千次需 252.55 ms。注意 `0.7.0` 中 `H.sample()` 仍带 `ExperimentalWarning` 提示。

**优点**

- `H`/`P` 抽象优雅，自带终端 ASCII 概率直方图格式化输出（`.format()`），非常便于机制验证。
- `dyce.rng.RNG` 设计规范，可一行切换为 `secrets.SystemRandom()` 或固定种子复现。

**缺点**

- 同样不解析文本骰子表达式，且比 `icepool` 多了 `optype` 等外部依赖，大骰池计算速度慢于 `icepool`。
- 采样接口在 `0.7.0` 中仍标记为实验性，API 随小版本演进较频繁（例如旧版 `.roll()` 与 `.h(slice)` 均已变更为 `.sample()` 与 `.at(slice)`）。

**使用方法**

```python
import secrets
from dyce import P, rng

rng.RNG = secrets.SystemRandom()
dist = (4 @ P(6)).at(slice(1, None))  # 4d6 保留最高 3 颗
print(f"期望值: {dist.mean():.4f}")
print(f"单次采样: {dist.sample()}")
```

**库链接**

- GitHub：[posita/dyce](https://github.com/posita/dyce)
- PyPI：[dyce](https://pypi.org/project/dyce/)
- 文档：[dyce Documentation](https://posita.github.io/dyce/latest/)

---

### `GNOLL`

`ianfhunter/GNOLL` 是一款以 C（Bison/Flex）为核心、面向多语言绑定（Python、C++、Go、JS 等）的高性能骰子记法引擎，在 JOSS（Journal of Open Source Software）发表过论文。

- **版本 / 最后更新 / Star / 许可**：`4.5.5`（提交 `d9c57f2`）｜提交 `2026-03` / PyPI `2025-05`｜52 Star｜**GPL-3.0**（强传染性开源许可；PyPI 分类器曾同时列出 MIT，但仓库 `LICENSE` 正文为完整 GNU GPL v3）
- **依赖与 Debian 适配**：Python 包运行时零外部依赖，通过内置 C 共享库调用。**重大限制**：PyPI 仅发布 `x86_64` 的 `manylinux` wheel，**既无 `armhf`/`armv7l` 预编译轮包，也未发布源码包（sdist）**，无法在 NanoKVM Go 上直接通过 `pip` 或 APT 安装，需自行交叉编译。
- **语法、多面体与公平性**：覆盖绝大多数主流 TTRPG 记法（保留/丢弃、重投、爆炸、过滤、符号骰、`dF`、`d%` 及防溢出保护）。**源码审计发现**：`Makefile` 默认 `USE_SECURE_RANDOM=0` 使用 PCG64（开启 `=1` 才改用 `libbsd` 的 `arc4random_uniform`），且 `src/grammar/rolls/dice_core.c` 直接执行 `value % (big + 1 - small) + small`，存在理论取模偏差（对小面数极微小，但未做拒绝采样）。
- **动画与效率**：无动画；C 原生解析使冷导入仅需 **4.49 ms**、RSS 仅 **14.6 MiB**，且千次简单与复杂表达式几乎恒定在 **28.2 ms**。

**优点**

- 冷启动极快、进程常驻内存最低、无 Python 解析器瓶颈，跨语言共享一套语法规范。
- 对超大骰数和异常递归有较完善的安全保护，适合后端高并发服务。

**缺点**

- **GPL-3.0 许可证**对闭源或不同许可组件链接约束强；PyPI 缺少 ARM32 (`armhf`) wheel，嵌入式 Linux 部署成本高。
- 默认构建非 CSPRNG 且采用取模映射，不支持运行期替换随机源。

**使用方法**

```python
from gnoll import roll

code, total, breakdown = roll("4d6kh3 + 2")
print(code, total, breakdown)
```

**库链接**

- GitHub：[ianfhunter/GNOLL](https://github.com/ianfhunter/GNOLL)
- PyPI：[gnoll](https://pypi.org/project/gnoll/)

---

### `py-rolldice`

`fionafibration/py-rolldice` 是一款主打轻量与易用的 D&D 骰子记法解析模块，同时支持浮点数与少量内置函数（如 `max()`）。

- **版本 / 最后更新 / Star / 许可**：`0.4.0`（提交 `12dd12d`）｜提交 `2026-06` / PyPI `2020-04`｜32 Star｜仓库 `LICENSE` 为 **LGPL-3.0**（PyPI 分类器误标为 `GPLv3`）
- **依赖与 Debian 适配**：直接依赖第三方 C 扩展库 `regex`（而非标准库 `re`），导致隔离环境展开达 **3.01 MiB**（其中 `regex` 占绝大部分）。Debian Trixie 有 `python3-regex`，但无 `python3-rolldice`。
- **语法、多面体与公平性**：支持 `XdY`、`%`、保留最高/最低（`K`/`k`）、丢弃最高/最低（`X`/`x`）、爆炸、重投、基础数学运算与 `max()` 等；不支持 `dF` 命运骰。`rolldice/rolldice.py` 硬编码调用 `random.randint` 与 `random.randrange`，无偏但非 CSPRNG，不支持注入自定义 RNG。
- **动画与效率**：无动画；实测冷导入 31.48 ms，千次 `1d20+5` 为 110.42 ms、千次 `4d6K3` 为 72.95 ms，性能居中。

**优点**

- API 极简，单次调用 `roll_dice()` 直接同时返回总值与展开过程字符串。
- 语法对 D&D 常见规则支持完整，比 `python-dice` 快约 15 倍。

**缺点**

- 仅为一个 13 KiB 的解析脚本引入了约 3 MiB 的原生 `regex` 依赖，在 256 MB 嵌入式设备上性价比低。
- 保留/丢弃采用大小写区分（`K`/`k`/`X`/`x`），不兼容标准 `kh`/`kl`/`dh`/`dl`；PyPI 自 `2020-04` 后长期未发新版本（仓库虽有零星提交至 `2026-06`），且存在 LGPL/GPL 许可元数据不一致问题。

**使用方法**

```python
import rolldice

total, explanation = rolldice.roll_dice("4d6K3 + 2")
print(total, explanation)
```

**库链接**

- GitHub：[fionafibration/py-rolldice](https://github.com/fionafibration/py-rolldice)
- PyPI：[py-rolldice](https://pypi.org/project/py-rolldice/)

---

### `pydice3d`

`kriptolix/Pydice3d`（PyPI 包名 `pydice3d`）是一款面向 Python 3.13+ 桌面应用的 3D 物理多面体骰子模拟与 OpenGL 渲染库，不绑定特定 GUI 框架（可嵌入 GTK、Qt、Pygame、SDL 等提供 OpenGL 3.3 上下文的宿主），也支持无渲染纯物理模式。

- **版本 / 最后更新 / Star / 许可**：`1.0.0`（提交 `72937fa`）｜提交 `2026-06` / PyPI `2026-06`｜0 Star｜**`AGPL-3.0-only`**（声明于 `pyproject.toml`，属最强传染性开源许可；若通过网络接口对外提供服务亦须开放完整源码）
- **依赖与 NanoKVM Go 适配**：强依赖 `numpy>=2.4,<3`、`pybullet>=3.2`、`PyOpenGL>=3.1`、`PyOpenGL-accelerate>=3.1`、`sounddevice>=0.5`，要求 Python `>=3.13`；自身 wheel 为 175.5 KiB，但完整原生依赖栈达数十 MiB。**Debian Trixie 与 PyPI 实查结果**：Debian 13 源**不存在** `python3-pybullet`，且系统 `python3-numpy`（`1:2.2.4+ds-1`）低于 `>=2.4` 要求；PyPI 上 `pybullet`、`PyOpenGL-accelerate`、`numpy 2.5` 均**无 Linux `armhf`/`armv7l` 预编译轮包**。同时渲染层需要桌面级 **OpenGL 3.3** 上下文，NanoKVM Go 的 `/dev/fb0` 帧缓冲无法提供。
- **语法、多面体与公平性**：无文本记法解析器，通过字典指定骰组（如 `sim.roll({"d6": 2, "d20": 1})`）；支持 `d4`、`d6`、`d8`、`d10`、`d12`、`d20`、`d100`（双 d10）与 `df`（Fudge/FATE）。**源码审计亮点**：`src/pydice3d/simulation.py` 每次投掷先全速无头运行一遍 PyBullet 物理录制帧轨迹，默认使用 `random.uniform`/`random.gauss` 设定抛掷初态，但提供 `targets={"d6": [6], "d20": [20]}` 参数通过 `RiggedRecording` 实现指定点数的物理重映射回放，可与外部 `secrets` CSPRNG 解耦。
- **动画与效率**：桌面 OpenGL 3.3 环境下自带着色器、MSDF 字形图集与 `sounddevice` 碰撞音频；在嵌入式双核 Cortex-A53 上既无法运行 OpenGL 3.3 渲染，也不值得为一次掷骰启动重型 C++ PyBullet 物理世界。

**优点**

- Python 生态中罕见的完整 3D 多面体物理 + OpenGL 3.3 渲染库，覆盖标准七件套与 `dF`，支持无头运行与 `targets` 预设结果回放。
- 与具体 GUI 工具包解耦，便于桌面 Linux（GTK/Qt/Pygame）Python 应用集成。

**缺点**

- **`AGPL-3.0-only` 强传染许可**，对商业或非 AGPL 生态集成限制极严。
- 依赖链重（PyBullet + NumPy>=2.4 + PyOpenGL + PortAudio），在 NanoKVM Go 的 32 位 `armhf` 固件下**既缺 APT 包又缺 PyPI 预编译轮包**，且 `/dev/fb0` 无 OpenGL 3.3 环境，无法落地。
- 项目极早期（0 Star），无文本骰子记法解析器。

**使用方法**

```python
from pydice3d.simulation import DiceSimulation

sim = DiceSimulation()
# 无头模式模拟；传入 targets 可对接外部 CSPRNG 预设点数
sim.roll({"d6": 2, "d20": 1}, targets={"d6": [4, 6], "d20": [18]})

while not sim.is_done:
    sim.step()

print(sim.result.as_dict())
```

**库链接**

- GitHub：[kriptolix/pydice3d](https://github.com/kriptolix/pydice3d)
- PyPI：[pydice3d](https://pypi.org/project/pydice3d/)

## 04 JavaScript / TypeScript 逻辑与解析库详述

### `rpg-dice-roller`

`dice-roller/rpg-dice-roller` 是目前 GitHub Star 数最高（287 Star）的通用 JS/TS 骰子逻辑库，完整覆盖 Roll20 绝大部分语法规范并提供模块化随机引擎与结果序列化。

- **版本 / 最后更新 / Star / 许可**：`5.5.4`（仓库已推进 `6.0.0-rc`）｜提交 `2026-11` / npm `2026-11`｜287 Star｜MIT
- **依赖与体量**：直接依赖 `mathjs`（`^15.2.0`）和 `random-js`（`^2.1.0`）；包本体展开 570 KiB，但 `node_modules` 完整依赖树达 **11.36 MiB**（12 个包，其中 `mathjs` 占 9.00 MiB）。
- **语法、多面体与公平性**：支持任意 `dN`、`d%`、`dF`、保留/丢弃、爆炸/复合爆炸/穿透爆炸、重投、成功与失败计数、分组骰池、数学函数（`floor`/`ceil`/`round`/`abs` 等）及 `minTotal`/`maxTotal`/`averageTotal` 计算。`NumberGenerator` 默认使用 `nativeMath`（`Math.random()`），但可一行切换为 `engines.browserCrypto` 或 `engines.nodeCrypto`（加密安全且由 `random-js` 消除取模偏差）。
- **动画与效率**：无动画；热路径吞吐优秀（千次 5.4–10.7 ms），但受 `mathjs` 拖累，Node.js 冷导入高达 **241.13 ms**，进程 RSS 达 **130.6 MiB**。

**优点**

- JS/TS 生态中语法最完整、文档最详尽、社区最活跃的通用骰子引擎。
- 内置 `browserCrypto`/`nodeCrypto`/`MersenneTwister19937` 多引擎切换，兼顾加密公平与种子回放。

**缺点**

- 强绑定庞大的 `mathjs` 依赖，在轻量前端或低配硬件上带来显著包体积、解析启动时间与内存负担。
- 默认引擎仍为 `nativeMath`，部署时必须显式切换才能达到密码学公平。

**使用方法**

```javascript
import { DiceRoll, NumberGenerator } from "@dice-roller/rpg-dice-roller";

// 切换为加密安全随机源（浏览器端可改用 browserCrypto）
NumberGenerator.generator.engine = NumberGenerator.engines.nodeCrypto;

const roll = new DiceRoll("4d6kh3 + 2");
console.log(roll.total, roll.output);
```

**库链接**

- GitHub：[dice-roller/rpg-dice-roller](https://github.com/dice-roller/rpg-dice-roller)
- npm：[@dice-roller/rpg-dice-roller](https://www.npmjs.com/package/@dice-roller/rpg-dice-roller)
- 文档：[RPG Dice Roller Docs](https://dice-roller.github.io/documentation/)

---

### `droll`

`thebinarypenguin/droll` 是一款极简、零依赖的 JavaScript 基础骰子库，仅专注解析标准 `XdY+Z` 表达式并返回结构化结果。

- **版本 / 最后更新 / Star / 许可**：`0.2.1`（提交 `65a6bf0`）｜提交 `2017-04` / npm `2017-04`｜21 Star｜MIT
- **依赖与体量**：**零依赖**，总安装体积仅 **12.1 KiB**。
- **语法、多面体与公平性**：仅支持单一 `XdY[+/-Z]`（任意正整数面数 `dN`），不支持多组相加（如 `1d8+1d6`）、不支持 `kh`/`kl`/`!`、`d%`、`dF`。公平性较弱：`droll.js` 硬编码 `1 + Math.floor(Math.random() * pieces.numSides)`，不可替换 RNG。
- **动画与效率**：无动画；冷导入 **1.60 ms**，千次 `1d20+5` 仅 **0.63 ms**，是实测 JS 库中最快的。

**优点**

- 体积微乎其微、零依赖、源码仅百余行，极易审查与嵌入简单场景。
- 执行延迟低至亚微秒级。

**缺点**

- 语法功能过于单薄，无法满足稍复杂的桌游与 TRPG 需求。
- 长期未更新，固定使用 `Math.random()` 且无上限保护，不适合高公平性或不可信输入场景。

**使用方法**

```javascript
import droll from "droll";

const result = droll.roll("3d6+2");
if (result) {
  console.log(result.total, result.rolls);
}
```

**库链接**

- GitHub：[thebinarypenguin/droll](https://github.com/thebinarypenguin/droll)
- npm：[droll](https://www.npmjs.com/package/droll)

---

### `dice-roller-parser`

`3d-dice/dice-roller-parser` 是 `@3d-dice` 组织维护的 Roll20 规范 TypeScript 语法解析器（源自 `tomas/dice-roller-parser`），基于预编译的 PEG 语法生成，专为配合 `@3d-dice/dice-box` 或独立 Web 应用设计。

- **版本 / 最后更新 / Star / 许可**：`0.2.6`（提交 `0e7387b`）｜提交 `2022-05` / npm `2022-05`｜17 Star｜MIT
- **依赖与体量**：**零运行依赖**，完整安装体积仅 **272 KiB**（不到 `rpg-dice-roller` 的四十分之一）。
- **语法、多面体与公平性**：支持 Roll20 主流语法（算术、分组、`kh/kl/dh/dl`、爆炸、重投、成功计数、`d%`、`dF`、任意 `dN`、内联表达式），默认设 `maxRollCount = 1000` 防止滥用。默认使用 `Math.random`，但构造函数和 `randFunction` 属性支持注入自定义 `[0, 1)` 随机函数（可替换为基于 `crypto.getRandomValues` 的生成器）。
- **动画与效率**：无内置动画（但输出结构化 AST 供 3D 渲染器消费）。实测冷导入仅 **7.56 ms**，千次 `1d20+5` 耗时 **6.21 ms**、千次 `4d6kh3` 耗时 **3.52 ms**，综合效率极为突出。

**优点**

- 在零运行依赖、272 KiB 体积下实现了完整的 Roll20 级语法与 DoS 限流，性价比远高于捆绑 `mathjs` 的重型库。
- 支持注入自定义 `randFunction` 和分离 `parse()`/`rollParsed()` 阶段，便于与后端或 3D 前端联动。

**缺点**

- npm 包以 CommonJS 导出（在纯 ESM 环境中需通过默认导入解构），且 `randFunction` 接口约定返回 `[0, 1)` 浮点数而非无偏整数接口，仍需调用方注意浮点量化精度。
- 社区 Star 数与独立文档不如 `rpg-dice-roller` 丰富。

**使用方法**

```javascript
import pkg from "@3d-dice/dice-roller-parser";

const { DiceRoller } = pkg;
const roller = new DiceRoller(() => {
  const buf = new Uint32Array(1);
  crypto.getRandomValues(buf);
  return buf[0] / 2 ** 32;
}, 1000);

const result = roller.roll("4d6kh3 + 2");
console.log(result.value);
```

**库链接**

- GitHub：[3d-dice/dice-roller-parser](https://github.com/3d-dice/dice-roller-parser)
- npm：[@3d-dice/dice-roller-parser](https://www.npmjs.com/package/@3d-dice/dice-roller-parser)

## 05 Web 3D / CSS 动画与物理骰子库详述

### `@3d-dice/dice-box`

`3d-dice/dice-box`（npm 包名 `@3d-dice/dice-box`）是目前最受欢迎的现代独立 Web 3D 物理骰子库（255 Star），基于 Babylon.js 渲染与 Ammo.js（Bullet 物理引擎的 WASM 移植），并利用 Web Worker 与 `OffscreenCanvas` 将物理与渲染移出主线程。

- **版本 / 最后更新 / Star / 许可**：`1.1.4`（仓库标签 `v1.1.14`）｜提交 `2024-10` / npm `2024-08`｜255 Star｜MIT
- **依赖与体量**：直接依赖 `@babylonjs/core`、`@babylonjs/loaders`、`@babylonjs/materials`（版本锁定 `5.57.1`）及内置 Ammo.js WASM；包自身展开 **10.87 MiB**（含 3D 模型、纹理与 WASM），完整 npm 依赖展开超过 **45 MiB**，需单独托管静态 `assets` 目录。
- **语法、多面体与公平性**：内置基础简式记法（如 `"2d20"`、`["4d6", "1d8"]`），复杂 TRPG 语法需配合 `@3d-dice/dice-parser-interface` 与 `dice-roller-parser`。3D 网格覆盖标准七件套（`d4`、`d6`、`d8`、`d10`、`d12`、`d20`、`d100`）与命运骰（`fate`），其余非常规面数降级为无 3D 模型的虚拟骰。**公平性短板**：3D 骰结果完全由 Ammo.js 物理落地决定（`physics.worker.js` 用 `Math.random()` 施加初始位置、抛力与自旋），**不支持外部预设/强制结果**，因此可能受模型质心、桌面碰撞边界与初始抛力分布的微弱物理偏置影响；仅虚拟骰调用 `crypto.getRandomValues`。
- **动画与效率**：现代桌面/移动浏览器上 3D 光影、材质主题与碰撞动画表现一流，Worker 化避免卡住页面交互；但要求 WebGL 与 WASM 支持，无法直接在 NanoKVM Go 的无 GPU 触屏上运行（仅适用于用户浏览器访问的 Web 页面）。

**优点**

- 视觉效果出众、主题系统完善、OffscreenCanvas + Web Worker 架构成熟，不阻塞浏览器 UI 主线程。
- 面向通用应用解耦设计，不绑定特定 VTT 平台，支持多套 3D 主题与全套多面体模型。

**缺点**

- **无法解耦随机结果与物理动画**：不能注入服务端 CSPRNG 点数来“演”出指定结果，不满足严格可审计公平要求。
- 依赖 Babylon.js 与 Ammo.js WASM，静态资源与打包体积非常大，移动端低配浏览器加载与耗电明显。

**使用方法**

```javascript
import DiceBox from "@3d-dice/dice-box";

const diceBox = new DiceBox("#dice-canvas-container", {
  assetPath: "/assets/dice-box/",
  theme: "default",
  scale: 6,
});

await diceBox.init();
const results = await diceBox.roll(["2d20", "1d6"]);
console.log(results);
```

**库链接**

- GitHub：[3d-dice/dice-box](https://github.com/3d-dice/dice-box)
- npm：[@3d-dice/dice-box](https://www.npmjs.com/package/@3d-dice/dice-box)
- 文档：[Fantastic Dice Docs](https://fantasticdice.games/)

---

### `threejs-dice`

`byWulf/threejs-dice` 是经典且高 Star（203 Star）的 Three.js + Cannon.js 3D 骰子库，最核心的工程价值在于实现了 **`DiceManager.prepareValues()` 预设点数机制**。

- **版本 / 最后更新 / Star / 许可**：`1.1.0`（提交 `fbefa73`）｜提交 `2022-05` / npm `2019-02`｜203 Star｜MIT
- **依赖与体量**：依赖 `three@^0.90.0` 与 `cannon@^0.6.2`；本体展开 288 KiB，但所依赖的 Three.js 版本非常陈旧（`0.90`）。
- **语法、多面体与公平性**：不带记法解析器，需通过代码实例化 `DiceD4`、`DiceD6`、`DiceD8`、`DiceD10`、`DiceD12`、`DiceD20`（无现成 `d100`/`dF`，需自行组合）。**公平性核心机制**：调用 `prepareValues([{ dice, value }])` 时，库会先在内存中离线静默执行一遍 Cannon 物理步进，测得自然停止时朝上的面，再通过 `shiftUpperValue()` 旋转骰子贴图/面值映射表，最后回放同一套物理轨迹——从而在不破坏真实物理观感的前提下，**100% 精准呈现由后端 CSPRNG 预先算出的公平点数**。
- **动画与效率**：物理轨迹真实自然，但因需要双倍物理仿真（预跑 + 实时播放），CPU 耗时约为直接模拟的两倍，且未采用 Web Worker。

**优点**

- `prepareValues()` 完美解决了“3D 物理动画真实感”与“服务端 CSPRNG 严格公平性”之间的根本矛盾，是所有可验证 3D 骰子系统的参考范式。
- 接口轻量，可完全融入开发者既有的 Three.js 场景与灯光。

**缺点**

- 仓库多年未维护，硬依赖已严重过时的 `three@0.90` 与未维护的 `cannon@0.6.2`（与现代 Three.js `0.160+` 几何体 API `Geometry` 移除不兼容）。
- 无开箱即用的场景/相机封装与记法解析，集成代码量较大。

**使用方法**

```javascript
import * as THREE from "three";
import * as CANNON from "cannon";
import { DiceManager, DiceD20 } from "threejs-dice";

const world = new CANNON.World();
DiceManager.setWorld(world);

const d20 = new DiceD20({ size: 1.5, backColor: "#1f2937", fontColor: "#ffffff" });
// 先由后端 CSPRNG 决定结果 18，再预计算面映射以保证物理落点为 18
d20.getObject().position.set(0, 6, 0);
d20.getObject().body.velocity.set(8, 2, -4);
DiceManager.prepareValues([{ dice: d20, value: 18 }]);
```

**库链接**

- GitHub：[byWulf/threejs-dice](https://github.com/byWulf/threejs-dice)
- npm：[threejs-dice](https://www.npmjs.com/package/threejs-dice)

---

### `react-dice-complete`

`AdamTyler/react-dice-complete` 是 React 生态中常用的纯 CSS 3D 翻滚骰子组件，无需 WebGL 或物理引擎即可呈现流畅的六面骰翻转动画。

- **版本 / 最后更新 / Star / 许可**：`2.3.2`（提交 `2eb540d`）｜提交 `2026-11` / npm `2026-06`｜84 Star｜ISC
- **依赖与体量**：零运行依赖（仅 `peerDependencies` 要求 React `16.8`/`17`/`18`），包展开仅 **25.3 KiB**。
- **语法、多面体与公平性**：无记法解析，通过 React Props（`numDice`、`faceColor`、`dotColor`、`rollTime`）配置；**仅支持标准六面骰（`d6`）**。内部默认使用 `Math.floor(Math.random() * 6) + 1`，但暴露命令式方法 `rollAll([3, 6])`，可直接接收后端 CSPRNG 生成的点数组来驱动动画落地。
- **动画与效率**：基于 CSS3 `transform: rotateX/rotateY` 硬件加速过渡，CPU/内存占用极低，手机与低配电脑浏览器均流畅无压力。

**优点**

- 体积极小（25 KiB）、零 WebGL 负担、开箱即用，非常适合只需要六面骰的轻量 Web 界面。
- 支持通过 `rollAll(values)` 注入外部公平点数，动画与随机源可彻底解耦。

**缺点**

- 强绑定 React 框架，且**仅支持 `d6`**，完全无法扩展至 `d4`/`d8`/`d10`/`d12`/`d20` 多面体。
- CSS 3D 立方体翻转属于关键帧/缓动动画，缺乏真实桌面碰撞反弹质感。

**使用方法**

```tsx
import { useRef } from "react";
import ReactDice, { ReactDiceRef } from "react-dice-complete";

export function DicePanel() {
  const diceRef = useRef<ReactDiceRef>(null);
  return (
    <div>
      <ReactDice
        ref={diceRef}
        numDice={2}
        rollDone={(total, values) => console.log(total, values)}
      />
      <button onClick={() => diceRef.current?.rollAll([4, 6])}>
        按指定公平点数投掷
      </button>
    </div>
  );
}
```

**库链接**

- GitHub：[AdamTyler/react-dice-complete](https://github.com/AdamTyler/react-dice-complete)
- npm：[react-dice-complete](https://www.npmjs.com/package/react-dice-complete)

---

### `dice-box-threejs`

`3d-dice/dice-box-threejs` 是 `@3d-dice` 组织基于 Major's 3D Dice（源出 Teall 3D Dice）精简解耦出的 Three.js + Cannon-es 3D 物理骰子模块，专门补足了主库 `@3d-dice/dice-box` **缺乏预设结果能力**的缺口。

- **版本 / 最后更新 / Star / 许可**：`0.0.12`（提交 `6945e00`）｜提交 `2022-10` / npm `2022-10`｜77 Star｜MIT
- **依赖与体量**：依赖 `three@^0.143.0` 与 `cannon-es@^0.20.0`；包自身展开 **3.23 MiB**（含纹理贴图与碰撞音效），`three@0.143.0` 展开 31.39 MiB、`cannon-es` 展开 756 KiB。
- **语法、多面体与公平性**：内置基础记法解析并支持 **`@` 后缀强制指定结果**（如 `"4d6@1,2,3,4"` 或 `"2d20@20,1"`）；3D 几何体覆盖 `d2`、`d4`、`d6`、`d8`、`d10`、`d12`、`d20`、`d100`、`dF`。采用 Teall 预模拟面重映射机制，外部只需用 CSPRNG 算好点数拼接在 `@` 后，即可同时拥有真实 3D 物理反弹动画与严格数学公平性。
- **动画与效率**：支持金属/木质/玻璃/塑料材质、阴影、聚光灯与碰撞音效；在主线程运行 Cannon-es，单次投掷十几颗骰子表现流畅，但未做 OffscreenCanvas Worker 隔离，不适用无 WebGL 的设备触屏。

**优点**

- 同时兼顾**全套 RPG 多面体 3D 物理动画**、**较新 Three.js + Cannon-es 技术栈**与 **`@` 预设公平结果能力**，在 Web 3D 骰子库中工程实用性最高。
- API 极简（`await box.roll("2d20@15,8")`），无需手写 Three.js 灯光、相机与物理世界初始化。

**缺点**

- 版本号停留在 `0.0.12`，社区活跃度与主题丰富度低于 `@3d-dice/dice-box`；依赖 `three@^0.143.0` 在升级至最新 Three.js 时需留意兼容。
- 贴图与音频资源随包携带，前端首次加载仍有数兆字节开销。

**使用方法**

```javascript
import DiceBox from "@3d-dice/dice-box-threejs";

const box = new DiceBox("#scene-container", {
  theme_colorset: "white",
  theme_material: "plastic",
  shadows: true,
});

await box.initialize();
// 通过 @ 后缀传入服务端 CSPRNG 预先生成的点数 18 与 7
const result = await box.roll("2d20@18,7");
console.log(result);
```

**库链接**

- GitHub：[3d-dice/dice-box-threejs](https://github.com/3d-dice/dice-box-threejs)
- npm：[@3d-dice/dice-box-threejs](https://www.npmjs.com/package/@3d-dice/dice-box-threejs)

---

### `roll-a-die`

`chukwumaijem/roll-a-die` 是一款无前端框架依赖的纯 JavaScript + CSS3 3D 六面骰动画库，体积极轻且支持外部指定落点与音效。

- **版本 / 最后更新 / Star / 许可**：`2.0.1`（提交 `935a659`）｜提交 `2023-12` / npm `2021-04`｜55 Star｜MIT
- **依赖与体量**：**零依赖**，npm 包展开 **105 KiB**（含内嵌音频资源）。
- **语法、多面体与公平性**：无记法解析，通过选项对象传入骰子颗数与颜色；**仅支持 `d6`**。`js/roll-a-die.js` 在未传 `values` 时使用 `Math.floor(Math.random() * 6) + 1`，传入 `values` 数组时严格按外部指定点数落地。
- **动画与效率**：纯 CSS3 3D 旋转与过渡动画，零 WebGL、零 React/Vue 绑定，适合直接嵌入轻量原生 HTML 页面（例如 NanoKVM Go 的嵌入式 Web 控制页）。

**优点**

- 零框架依赖、105 KiB 极轻体量，原生 HTML/ES Module 页面即可一键集成。
- 支持 `values` 参数注入外部 CSPRNG 点数，并支持关闭音效与自定义回调。

**缺点**

- 仅支持 `d6`，不支持任何其他多面体。
- 动画样式较单一，定制外观与交互手势的灵活度有限。

**使用方法**

```javascript
import rollADie from "roll-a-die";

rollADie({
  element: document.getElementById("dice-stage"),
  numberOfDice: 2,
  values: [5, 2], // 外部 CSPRNG 预生成点数
  noSound: true,
  callback: (values) => console.log("落地结果:", values),
});
```

**库链接**

- GitHub：[chukwumaijem/roll-a-die](https://github.com/chukwumaijem/roll-a-die)
- npm：[roll-a-die](https://www.npmjs.com/package/roll-a-die)

---

### `open-dice`

`richardhealy/open-dice`（npm 包名 `open-dice-dnd`）是一款面向现代 Three.js（`r162+`）与 `cannon-es` 的 Web 3D 物理骰子引擎，核心定位是**支持服务端权威预设结果（Authoritative Pre-determined Results）**与丰富的法术/落地视觉特效。

> 同名消歧：若检索的是纯逻辑 CSPRNG 解析库 `SirDarcanos/opendice`（npm `opendice`）、Python 概率库 `AsamMax/OpenDice` 或 Google 硬件安全认证项目 `google/open-dice`，请见 [07 生态补充与同名消歧](#07-生态补充与同名消歧)。

- **版本 / 最后更新 / Star / 许可**：`2.0.0`（提交 `6ec0cef`）｜提交 `2026-12` / npm `2026-12`｜7 Star｜MIT
- **依赖与体量**：直接依赖 `cannon-es`（`^0.20.0`，756 KiB），`peerDependencies` 要求现代 `three >= 0.162.0`（已在 r162 与 r187 验证；`three@0.187.0` 展开 20.06 MiB）；包本体展开 **1.92 MiB**，提供 ESM/UMD 构建与 TypeScript 类型声明，以及可选 `./gltf` 子入口。
- **语法、多面体与公平性**：无文本记法解析器，采用结构化对象数组 `roll([{ dice: "d20", rolled: 15 }])`；支持 `d4`、`d6`、`d8`、`d10`、`d12`、`d20`、`d100` 及自定义 GLB 3D 模型骰，**不含 `dF` 命运骰**。**源码审计亮点**：`src/DiceRoller.js` 离线预跑 Cannon-es 物理轨迹，将调用方传入的权威点数 `rolled` 贴涂到自然落定朝上的面（`closestIndex`）再回放；若多批次并发投掷时后发骰子撞翻已定格的骰子，还会显式上报 `variances` 区分权威值与可视面，非常适合“设备后端 `secrets` 出数 + 浏览器 3D 演绎”的公平解耦架构。
- **动画与效率**：支持阴影、SVG 定制贴图、碰撞力度音效、9 种法术伤害特效、7 种落地特效与暗骰模式；完全运行于浏览器 WebGL，不占用设备端 GPU，但无法直接运行在 NanoKVM Go `/dev/fb0` 触屏。

**优点**

- 相比依赖陈旧 `three@0.90` 的 `threejs-dice` 和停留在 `0.0.12`（`three@^0.143`）的 `dice-box-threejs`，原生适配现代 Three.js `>=0.162` 并自带完整 TypeScript 类型。
- 以**服务端权威结果注入**为核心一等特性，天然兼顾严格 CSPRNG 公平性与流畅 3D 物理动画，MIT 许可宽松。

**缺点**

- 社区尚处早期（7 Star），长期维护稳定性与生产案例规模远不及 `@3d-dice/dice-box`。
- 不支持 `dF` 命运骰且不内置文本记法解析器（需由后端或搭配轻量解析器先将公式转为骰子数组）。

**使用方法**

```javascript
import { DiceRoller } from "open-dice-dnd";

const roller = new DiceRoller({
  container: document.getElementById("dice-container"),
  onRollComplete: (result) => console.log("总计:", result.total),
});

// 由设备后端 CSPRNG 预先算出点数 15 与 4，前端仅负责物理演绎
await roller.roll([
  { dice: "d20", rolled: 15 },
  { dice: "d6", rolled: 4 },
]);
```

**库链接**

- GitHub：[richardhealy/open-dice](https://github.com/richardhealy/open-dice)
- npm：[open-dice-dnd](https://www.npmjs.com/package/open-dice-dnd)

---

### `zerodi`

在开源骰子生态中，`zerodi` 对应 npm 发布者 `~zerodi`（仓库 `creepiest-space/dice-o-rolla`）维护的模块化 TypeScript 3D 物理骰子引擎套件 **`@dice-o-rolla/*`**，基于严格 TypeScript、**Rapier 3D（WASM）** 与 **Three.js（WebGL 2）** 分层解耦实现。

> 同名消歧：npm 上另有一个独立同名包 `zerodi`（`0.1.1`，MIT，维护者 `hoffme`），它是 TypeScript 编译期**依赖注入容器**，与骰子无关，详情见 [07 生态补充与同名消歧](#07-生态补充与同名消歧)。

- **版本 / 最后更新 / Star / 许可**：`0.6.0`（提交 `f341c43`）｜提交 `2026-11` / npm `2026-11`｜0 Star｜Apache-2.0
- **依赖与体量**：采用高度分层 monorepo，可按需拆分安装：
  - 逻辑核心 `@dice-o-rolla/dice-core`（**零依赖**，40.8 KiB）；
  - 完整浏览器组合 `@dice-o-rolla/dice-engine`（串联 `dice-core`、`dice-geometry`、`dice-physics`、`dice-physics-rapier`、`dice-renderer`、`dice-renderer-three`），引入 `@dimforge/rapier3d-compat`（9.70 MiB）与 `three@^0.185.0`（22.10 MiB），完整依赖树展开约 **32.1 MiB**；可选 `@dice-o-rolla/dice-assets`（2.68 MiB）提供 KTX2 PBR 纹理与 Web Audio 碰撞音库。
- **语法、多面体与公平性**：`dice-core` 内置记法解析器，支持 `XdY+Z`、`kh/kl/dh/dl`、分值映射 `s{1=-2,17..19=1,20=2}`、`d100` 与 `d66`，不支持爆炸骰 `!`、重投 `r` 与 `dF` 命运骰。**源码审计结论**：README 与 `packages/dice-core/src/random/random-source.ts` 明确规定**“骰子点数由刚体静止朝向决定，随机源仅用于生成物理抛掷参数”**——浏览器端默认以 53 位精度 Web Crypto（`cryptoRandomSource`）生成抛掷初态，且提供 `SeededRandomSource` 与 `simulate()`/`replay()` 确定性帧回放，但**不支持像 `open-dice` 或 `dice-box-threejs` 那样注入任意后端 CSPRNG 点数再做面重映射**。
- **动画与效率**：本机实测独立逻辑包 `@dice-o-rolla/dice-core` 冷导入仅 **2.36 ms**、千次 `1d20+5` 解析 **0.95 ms**、千次 `4d6kh3` 解析 **0.57 ms**；完整 3D 渲染要求现代 **WebGL 2** 浏览器与 Rapier WASM，无法运行在 NanoKVM Go `/dev/fb0` 触屏。

**优点**

- 工程架构极为规范（严格 TypeScript、领域/几何/物理/渲染四层契约完全解耦、Apache-2.0 许可、`dice-core` 零依赖且解析速度极快）。
- 内置 `simulate(notation, { seed, captureFrames: true })` → `replay(trace)` 确定性物理录制与回放能力，并采用现代 Rapier WASM + Three.js `0.185` 技术栈。

**缺点**

- **物理落点与结果强耦合**：不支持注入外部服务端 CSPRNG 点数来反推骰面，无法满足与设备后端完全一致的数学无偏公平契约。
- 仓库尚处于 0 Star 早期预览阶段（`0.6.0`），生态与社区验证极少；不支持 `dF`、爆炸骰与重投，且完整 3D 依赖需 WebGL 2 与 ~10 MiB Rapier WASM 包体。

**使用方法**

```typescript
import { createDefaultDiceEngine } from "@dice-o-rolla/dice-engine/browser";

const container = document.querySelector<HTMLElement>("#dice-tray");
if (!container) {
  throw new Error("Missing dice tray container");
}

const engine = await createDefaultDiceEngine({ container });
const result = await engine.roll("4d6kh3 + 2");
console.log(result.total, result.dice);
engine.destroy();
```

**库链接**

- GitHub：[creepiest-space/dice-o-rolla](https://github.com/creepiest-space/dice-o-rolla)
- npm 维护者主页：[npmjs.com/~zerodi](https://www.npmjs.com/~zerodi)
- npm 核心包：[@dice-o-rolla/dice-engine](https://www.npmjs.com/package/@dice-o-rolla/dice-engine) · [@dice-o-rolla/dice-core](https://www.npmjs.com/package/@dice-o-rolla/dice-core)

## 06 跨语言与原生引擎代表库详述

### `BCDice`

`bcdice/BCDice` 是日本 TRPG 社区事实标准的开源骰子引擎（161 Star），以极其庞大的规则系统支持（超过 100 套日系及欧美跑团规则，含克苏鲁 6/7 版、剑世界、忍神、双十字等）著称。

- **版本 / 最后更新 / Star / 许可**：`3.17.0`（提交 `8034de7`）｜提交 `2026-11` / RubyGems `2026-08`｜161 Star｜BSD-3-Clause
- **依赖与体量**：需完整 Ruby 运行时，依赖 `i18n` 与 `racc`；`.gem` 包 1.77 MiB，完整源码工作树达 12.5 MiB（主要为上百个规则系统实现与多语种本地化文本）。
- **语法、多面体与公平性**：覆盖各规则体系特有的判定、大成功/大失败、奖励/惩罚骰、D66 查表、任意 `dN` 与复杂算术，并内置上限（`UPPER_LIMIT_DICE_TIMES = 200`、`UPPER_LIMIT_RANDS = 10000`）。`lib/bcdice/randomizer.rb` 默认调用 Ruby `Kernel.rand(sides) + 1`（无偏 MT19937），但把随机生成封装为 `Randomizer#rand_inner(sides)`，子类可轻松替换为 `SecureRandom.random_number(sides) + 1`。
- **动画与效率**：无动画；Ruby 运行时本身在 256 MB 嵌入式设备上内存与安装体量均偏重（未在实机验证）。

**优点**

- 规则系统生态无出其右，内置丰富的 TRPG 专用查表与成败判定，测试覆盖极高。
- `Randomizer` 抽象清晰，天然支持无偏替换加密随机源与内置防 DoS 限流，BSD-3-Clause 许可宽松。

**缺点**

- 强依赖 Ruby 运行时（NanoKVM Go 默认固件不含 Ruby，引入完整 Ruby 环境代价高昂）。
- 规则语法偏日系 TRPG 生态，若仅需通用掷骰则体量过于庞大。

**使用方法**

```ruby
require "bcdice"
require "bcdice/game_system/Cthulhu7th"

system = BCDice::GameSystem::Cthulhu7th.new("CC<=65")
result = system.eval
puts result.text
```

**库链接**

- GitHub：[bcdice/BCDice](https://github.com/bcdice/BCDice) · JS 移植：[bcdice/bcdice-js](https://github.com/bcdice/bcdice-js)
- RubyGems：[bcdice](https://rubygems.org/gems/bcdice) · npm：[bcdice](https://www.npmjs.com/package/bcdice)

---

### `DiceParser`

`Rolisteam/DiceParser` 是老牌开源虚拟桌面软件 Rolisteam 的 C++ 骰子核心（134 Star），既可作为共享库嵌入，也提供命令行工具 `dice` 与 Discord/IRC 机器人后端。

- **版本 / 最后更新 / Star / 许可**：`1.9.0`（提交 `0bc1aea`）｜提交 `2026-04`｜134 Star｜**GPL-3.0**
- **依赖与体量**：源码仅 649 KiB，但**源码审计 `src/libparser/CMakeLists.txt` 发现其硬依赖 Qt 6（`Qt6::Core`、`Qt6::Gui`、`Qt6::Svg`）**，即使关闭 CLI 的绘制算子仍需 `Qt6Core` 与 `Qt6Svg`，在精简 Debian armhf 上运行时依赖体积可达数十 MiB。
- **语法、多面体与公平性**：算子极为丰富，支持任意超大面数 `dN`、列表/文字骰 `L[a,b,c]`、排序 `s`、爆炸 `e`、条件计数 `c[>7]`、自定义别名宏与多指令分号链。`src/libparser/die.cpp` 使用 `std::mt19937`（经 `seed_seq` 初始化）配合 `std::uniform_int_distribution<qint64>`，数学无偏但非 CSPRNG，且静态成员 `s_rng` 不便按请求隔离。
- **动画与效率**：无实时动画（支持生成静态 SVG 结果图）；C++ 原生解析计算快，但 Qt6 运行时启动与内存开销不适合 256 MB 嵌入式终端。

**优点**

- 语法表达能力极强，原生支持列表骰、别名宏与自定义验证条件，适合复杂规则系统。
- 使用 C++ 标准 `uniform_int_distribution`，规避取模偏差。

**缺点**

- 强绑定 Qt 6（含 Gui/Svg）且采用 GPL-3.0 许可，在 NanoKVM Go 无桌面环境下部署代价过高。
- 默认 MT19937 非密码学安全，且无内置低成本的每会话 RNG 注入机制。

**使用方法**

```sh
# 编译安装 CLI 后可直接命令行调用
dice "10D10e[=10]s"
dice "4D6k3+2"
```

**库链接**

- GitHub：[Rolisteam/DiceParser](https://github.com/Rolisteam/DiceParser)

---

### `caith`

`Geobert/caith` 是 Rust 生态中代表性的 TRPG 骰子库（兼支持牌库抽卡），以极佳的安全性、公平性与原生性能著称。

- **版本 / 最后更新 / Star / 许可**：`4.2.4`（提交 `ad1c892`）｜提交 `2025-03` / crates.io `2025-03`｜28 Star｜MIT（声明于 `Cargo.toml` 与 crates.io，仓库根目录未单独放 `LICENSE` 文件）
- **依赖与体量**：仅依赖 `pest`、`pest_derive` 与 `rand ^0.8.5`；`.crate` 包仅 **24.9 KiB**，编译成静态原生库或 ARM32 独立可执行文件体积极小且无外部解释器依赖。
- **语法、多面体与公平性**：支持任意 `dN`、`dF`、四则运算、`K`/`k`/`D`/`d`（保/弃高低）、爆炸（`e`/`ie`/`!`）、重投（`r`/`ir`）、目标成功/失败计数与原因注释。**公平性在全部 22 库中居于首位**：默认直接调用 Rust `rand::thread_rng()`（`rand 0.8` 底层为操作系统熵源周期重种的 **ChaCha12 CSPRNG**）配合 `gen_range(1..1 + sides)`（无偏拒绝采样），同时暴露 `roll_with(&mut rng)` 支持注入任意自定义或固定种子 RNG。
- **动画与效率**：无动画；Rust 原生零成本抽象与编译期 PEG 语法生成带来微秒级解析与极低内存占用（ARM32 实机未实测）。

**优点**

- **开箱即 CSPRNG + 无偏采样 + 支持自定义 RNG 注入**，公平性设计堪称标杆。
- 体量极小、无运行期虚拟机开销、MIT 许可宽松，若未来通过 PyO3 或轻量 CLI 集成到 ARM32 设备非常契合“原生实现优先”原则。

**缺点**

- 若用于 Python 触屏应用，需要额外维护 Rust 交叉编译（`armv7-unknown-linux-gnueabihf`）及 IPC/绑定层。
- 语法保留/丢弃使用大小写单字母（`K`/`k`/`D`/`d`），与 D&D 常见的 `kh`/`kl`/`dh`/`dl` 略有差异；虽然内置了 5,000 颗/5,000 面的通用防 OOM 上限，但在 256 MB 嵌入式设备上仍建议由调用方进一步收紧至百颗级。

**使用方法**

```rust
use caith::Roller;

fn main() {
    let result = Roller::new("4d6K3 + 2 : strength")
        .expect("valid syntax")
        .roll()
        .expect("roll succeeded");
    println!("{result}");
}
```

**库链接**

- GitHub：[Geobert/caith](https://github.com/Geobert/caith)
- crates.io：[caith](https://crates.io/crates/caith)
- 文档：[docs.rs/caith](https://docs.rs/caith)

---

### `justinian/dice`

`justinian/dice` 是 Go 生态中经典、零运行依赖的轻量级骰子库，除标准 D&D 语法外还内建了命运骰、对抗骰及《星球大战：帝国边缘》（EotE）叙事符号骰。

- **版本 / 最后更新 / Star / 许可**：`v1.0.3`（提交 `dd15cf0`）｜提交 `2024-09`｜22 Star｜MIT
- **依赖与体量**：运行时仅依赖 Go 标准库，源码总计 **25.4 KiB**。
- **语法、多面体与公平性**：支持标准 `xdy[k|d][h|l]z[+/-c]`、命运骰 `xdf[+/-c]`、对抗成功数 `xdy[e|r]vt` 及 EotE 符号骰，但不支持复杂括号四则混合表达式。公平性偏弱：所有滚骰器均硬编码调用全局 `math/rand.Intn`，虽无取模偏差但非 CSPRNG，且不能按调用注入 `crypto/rand`。
- **动画与效率**：无动画；Go 原生实现速度极快，但独立 Go 二进制体积通常约 2–3 MiB，若仅服务 Python 触屏则引入跨语言边界收益不高。

**优点**

- 代码极简（25 KiB）、零外部运行依赖、MIT 许可，开箱支持标准 `kh`/`kl`/`dh`/`dl` 与 Fudge 骰。
- 适合纯 Go 服务端或命令行工具快速接入。

**缺点**

- 语法表达能力局限于四种固定模板，不支持复合表达式（如 `2d6 + 1d4`）。
- 硬编码全局 `math/rand`，无法在库层面切换加密随机源，且缺少最大骰数限制。

**使用方法**

```go
package main

import (
	"fmt"
	"github.com/justinian/dice"
)

func main() {
	res, _, err := dice.Roll("4d6kh3+2")
	if err != nil {
		panic(err)
	}
	fmt.Println(res.String())
}
```

**库链接**

- GitHub：[justinian/dice](https://github.com/justinian/dice)
- Go 文档：[pkg.go.dev/github.com/justinian/dice](https://pkg.go.dev/github.com/justinian/dice)

---

### `dicescript`

`sealdice/dicescript` 是中文 TRPG 开源骰子机器人“海豹骰”（`sealdice/sealdice-core`，314 Star）重构拆分出的独立骰点脚本引擎，采用字节码虚拟机架构，可同时服务 Go 后端与经 GopherJS/Webpack 编译的前端环境。

- **版本 / 最后更新 / Star / 许可**：提交 `c4c99fe`（无正式 Tag）｜提交 `2026-07` / npm `2026-05`｜15 Star（母项目 314 Star）｜Apache-2.0
- **依赖与体量**：Go `1.21+`，核心随机源依赖 `golang.org/x/exp/rand`（PCG）；源码 558 KiB，还提供 `jsport` 前端编译目标。
- **语法、多面体与公平性**：远超普通骰子解析器，是支持整数、浮点、数组、字典、函数、条件/循环与模板字符串的完整脚本语言；原生支持 FoundryVTT 风格（`kh`/`kl`/`dh`/`dl`/`min`/`max`）、COC 奖励/惩罚骰、WOD 骰池、双十字、FATE 及自定义流式/正则骰点语法，内置操作计数保护防死循环。**源码审计亮点**：`roll_func.go` 的 `_roll64`/`_roll32` 手写了位掩码 + 拒绝采样，彻底消除取模偏差；默认使用可序列化 16 字节状态的 `PCGSource`（便于审计与回放），同时原生提供 `NewCryptoDiceSource()` 接入 Go `crypto/rand.Reader`。
- **动画与效率**：无动画；字节码 VM 架构性能优秀，但作为 Python 触屏应用的依赖引入 Go 工具链与 VM 属于明显过度设计（未在实机测试）。

**优点**

- 中文 TRPG 规则覆盖极全，兼具脚本扩展性、防死循环步数限制、无偏拒绝采样与一键切换 `crypto/rand` 或可序列化 PCG 状态。
- Apache-2.0 许可明确友好，支持编译到 JavaScript。

**缺点**

- 体量与复杂度属于完整脚本解释器/VM 级别，且尚无稳定语义化 Release 版本。
- 面向 Go/JS 生态，与 NanoKVM Go 原生 Python 触屏无直接进程内绑定。

**使用方法**

```go
package main

import (
	"fmt"
	ds "github.com/sealdice/dicescript"
)

func main() {
	vm := ds.NewVM()
	vm.RandSrc = ds.NewCryptoDiceSource()
	if err := vm.Run("4d6kh3 + 2"); err != nil {
		panic(err)
	}
	fmt.Println(vm.Ret.ToString(), vm.GetDetailText())
}
```

**库链接**

- GitHub：[sealdice/dicescript](https://github.com/sealdice/dicescript)
- npm（官方 JS 移植）：[dicescript](https://www.npmjs.com/package/dicescript)
- 在线演示：[DiceScript Playground](https://sealdice.github.io/dicescript/)

## 07 生态补充与同名消歧

调研中还核查了以下高关注度应用级项目、宿主插件及容易与候选库混淆的同名包，此处一并说明其定位与未入主表原因：

| 项目 | 语言 / 形态 | Star 数 | 最后更新 | 许可证 | 简评与消歧说明 |
| --- | --- | ---: | --- | --- | --- |
| [google/open-dice](https://github.com/google/open-dice) | C / C++ 硬件安全库 | 45 | `2026-12` | Apache-2.0 | **同名非骰子项目**：TCG DICE（Device Identifier Composition Engine）可信计算硬件启动认证实现，与桌游/随机掷骰完全无关，切勿混淆。 |
| [SirDarcanos/opendice](https://github.com/SirDarcanos/opendice)（npm `opendice` `2.0.0`） | TS 零依赖逻辑库 | 0 | `2026-08` | MIT | **同名纯逻辑解析库**：基于平台 `crypto.getRandomValues` + 拒绝采样无偏映射（绑定 `getRandomValues` 防页面篡改），本机实测冷导入 3.53 ms、千次 `4d6kh3` 2.40 ms、安装 97.5 KiB；若仅需极简公平 JS 逻辑库值得关注，但社区为 0 Star 早期阶段。 |
| [AsamMax/OpenDice](https://github.com/AsamMax/OpenDice)（PyPI `opendice` `0.2.0`） | Python 概率库 | 0 | `2026-08` | MIT | **同名 Python 概率库**：仿 AnyDice 的小型概率计算库，功能与性能均不及主表中的 `icepool` 与 `dyce`。 |
| npm [`zerodi`](https://www.npmjs.com/package/zerodi)（`0.1.1`） | TS 依赖注入库 | 非骰子库 | `2025-11` | MIT | **同名非骰子项目**：由 `hoffme` 发布的编译期依赖注入容器；骰子领域的 `zerodi` 指 npm 维护者 `~zerodi` 发布的 `@dice-o-rolla/*`（已纳入主表第 17 项）。 |
| [sealdice/sealdice-core](https://github.com/sealdice/sealdice-core) | Go 完整 IM 机器人 | 314 | `2026-12` | MIT | 面向 QQ/Discord 等平台的完整跑团机器人程序，其可复用骰点引擎已作为 `sealdice/dicescript` 纳入主表。 |
| [MajorVictory/3DDiceRoller](https://github.com/MajorVictory/3DDiceRoller) | JS 完整网页应用 | 71 | `2021-11` | Unlicense | 承袭 Teall 3D Dice 的独立 WebGL 网页应用；其解耦后的模块版已作为 `3d-dice/dice-box-threejs` 纳入主表。 |
| [owlbear-rodeo/dice](https://github.com/owlbear-rodeo/dice) | TS / React 扩展 | 28 | `2024-04` | GPL-3.0 | 专为 Owlbear Rodeo 虚拟桌面打造的 3D 骰子插件（Three.js + Rapier），与宿主 SDK 强耦合且为 GPL-3.0。 |
| [Dice So Nice!](https://gitlab.com/riccisi/foundryvtt-dice-so-nice) | JS FoundryVTT 模块 | GitLab 托管 | 持续维护 | MIT | FoundryVTT 生态最知名的 3D 物理骰子插件，深度依赖 FoundryVTT 客户端 API 与 `Roll` 对象，无法独立脱离宿主使用。 |
| [Debian `rolldice`](https://packages.debian.org/trixie/rolldice) | C 命令行工具 (`1.16-1`) | 非 GitHub 项目 | Trixie 冻结版 | GPL-2.0+ | **唯一在 Debian 13 (Trixie) armhf 官方源中直接存在的骰子包**（下载 10.4 kB，展开 27.0 kB）。仅提供传统 CLI，语法陈旧且缺乏结构化输出，不推荐作为现代应用核心，但可用于排查系统源基线。 |

## 08 NanoKVM Go 选型建议

本节紧扣 [工程公共规范](../AGENTS.md#设备运行依赖选型)、[共享 SDK 设计](../_sdk.md) 与 [硬件资源调研](../dns-resource-usage.md)，逐项落位 NanoKVM Go（基础版）与 NanoKVM Go+（增强版）的硬件、固件、显示、部署及共存约束，给出全部 22 款库的设备适配评级、重点 3D 候选库专项对比、决策流程与可执行落地方案。

### NanoKVM Go 与 Go+ 硬件及软件约束基线

| 维度 | NanoKVM Go（基础版，作为选型底线） | NanoKVM Go+（增强版，扩展能力） | 对骰子库选型的直接影响 |
| --- | --- | --- | --- |
| 处理器与架构 | 双核 Cortex-A53，Debian 13 (Trixie) 32 位 `armhf` 用户空间 | 同左，附加 NPU | 任何仅提供 `x86_64` wheel（如 PyPI `gnoll`、`pybullet`、`PyOpenGL-accelerate`、`numpy>=2.4`）或需现场编译的原生包均不可直接安装。 |
| 内存预算 | 整机 256 MB；多媒体预留后系统可用内存紧张（固件分区配置含 128 MiB 系统内存档位） | 整机 512 MB | 禁止引入 Qt 6、Ruby 运行时、Node.js、PyBullet 物理进程或高常驻内存后台；触屏应用冷启动与常驻 RSS 应尽量控制在十余 MiB 级。 |
| 存储与配额 | 16 GB 闪存；应用持久程序数据（含日志）上限 256 MiB，超 128 MiB 提醒 | 同左 | 优先零新增系统包或极小纯 Python 随包；若带 Web 3D 静态资源须控制打包体积。 |
| 触屏与图形能力 | 284×240 RGB565 帧缓冲（14 px 隐藏边，4 种旋转，左右各保留 40 px 主机退出手势区）；`_sdk/appbase.py` 仅提供 `put_pixel`、`fill_rect`、`draw_line`、`draw_vline`、`draw_text`（8×8 英文位图）、`draw_sprite` | 同左 | **无 WebGL / OpenGL 3.3 / 硬件 3D 加速暴露给 Python 触屏**；所有 Web 3D 库只能在用户浏览器运行，桌面 OpenGL Python 库（如 `pydice3d`）无法直接绘制到 `/dev/fb0`，触屏端须采用 2D 帧缓冲轻量绘制。 |
| Python 与 APT 源 | 固件 CPython 3.13；Debian Trixie `armhf` 源仅含传统 C CLI `rolldice`，**无任何 `python3-*` 骰子库**，且无 `python3-pybullet` | 同左 | 引入第三方 Python 骰子库无法通过 APT 一键复装，只能随 ZIP 打包纯 Python 包或走高成本自定义补装/交叉编译。 |
| 公平性与许可要求 | 工具类应用面向用户直接信任；工程避免引入 GPL/AGPL 强传染性依赖并禁止篡改系统源 | 同左 | 默认随机源须为 **CSPRNG + 无取模偏差**；优先 MIT / BSD / Apache-2.0 宽松许可或纯标准库自研。 |

### 重点 3D 候选库专项对比（`open-dice` / `@3d-dice/dice-box` / `zerodi` / `pydice3d`）

针对用户重点关注的 4 款 3D 物理骰子库，结合 NanoKVM Go 的**触屏端（Python + `/dev/fb0`）**与**浏览器端（Web UI）**两类运行环境做直接横向裁决：

| 对比项 | `open-dice`（`open-dice-dnd` `2.0.0`） | `@3d-dice/dice-box`（`1.1.4`） | `zerodi`（`@dice-o-rolla/*` `0.6.0`） | `pydice3d`（`1.0.0`） |
| --- | --- | --- | --- | --- |
| 运行位置 | 用户浏览器（WebGL） | 用户浏览器（WebGL + WASM + Worker） | 用户浏览器（WebGL 2 + WASM） | 本机桌面 Python（OpenGL 3.3 + PyBullet） |
| 能否运行在 Go 触屏 (`/dev/fb0`) | 否（浏览器 JS 库） | 否（浏览器 JS 库） | 否（浏览器 JS 库） | **否**：无 OpenGL 3.3 环境，且 `pybullet`/`PyOpenGL-accelerate`/`numpy>=2.4` 均缺 `armhf` 轮包 |
| 能否用于 Go/Go+ 浏览器 Web 页 | **可以（推荐候选）** | 可运行，但**公平性与体积不达标** | 可运行，但**公平性解耦缺失** | 否（非 Web 前端库） |
| 物理与后端 CSPRNG 公平解耦 | **支持**：`roll([{ dice, rolled }])` 权威贴面回放 | **不支持**：Ammo.js 物理直接决定 3D 点数 | **不支持**：Rapier 刚体朝向直接决定点数（仅支持种子回放） | 支持（`targets` 预录回放），但设备端装不上 |
| 多面体覆盖 | `d4`–`d20`、`d100`、自定义 GLB（缺 `dF`） | `d4`–`d20`、`d100`、`dF` + 虚拟非标骰 | `d4`–`d20`、`d100`、`d66`（缺 `dF`） | `d4`–`d20`、`d100`、`dF` |
| 多骰子与中途加骰 | **支持异型混合 + `addDice()` 中途加骰**（分批回调 + `variances` 碰撞差异上报，无硬数量上限） | **支持异型数组 + `add()`/`reroll()`**（按 `groupId` 分组追踪，无硬数量上限） | 支持异型混合 + **50 颗/队列 8 硬上限与 10 s 超时**，FIFO 串行换桌（**无中途加骰**） | 支持异型字典 `spec`（`d100` 拆双 `d10`，半径防重叠），**每轮重建世界，无中途加骰** |
| 渲染与物理栈 | Three.js `>=0.162` + `cannon-es`（现代轻量） | Babylon.js `5.57` + Ammo.js WASM（重） | Three.js `^0.185` + Rapier3D WASM（中重） | PyOpenGL 3.3 + C++ PyBullet + PortAudio |
| 体量与社区成熟度 | 1.92 MiB（+ `three`），7 Star | 10.87 MiB（+ Babylon >45 MiB），**255 Star** | 核心 40.8 KiB / 引擎 ~32.1 MiB，0 Star | 175.5 KiB whl（+ 原生依赖数十 MiB），0 Star |
| 最后更新（提交 / 发版） | `2026-12` / `2026-12`（活跃） | `2024-10` / `2024-08`（久未发版） | `2026-11` / `2026-11`（活跃） | `2026-06` / `2026-06` |
| 许可证风险 | MIT（安全） | MIT（安全） | Apache-2.0（安全） | **`AGPL-3.0-only`（高风险，网络服务亦传染）** |
| **NanoKVM Go 选型裁决** | **路线 C 浏览器端优选之一**（与 `2022-10` 后停更的 `dice-box-threejs` 互补：缺 `dF` 但 Three.js 更现代且维护活跃） | **不选作随机源**：仅适合不要求严格可验证公平的纯娱乐演示 | **不选完整 3D 引擎**：架构优雅但无法注入后端点数；仅可参考其分层设计或拆用零依赖 `dice-core` | **明确淘汰**：许可、OpenGL 3.3、`armhf` 依赖与 256 MB 内存四重硬阻塞 |

### 22 款开源库在 NanoKVM Go 上的逐库适配评级

下表按 **设备端触屏（Python 3）**、**设备端后台** 与 **浏览器端 Web 页** 区分每一款开源库在 NanoKVM Go 上的落地可行性：

| 适配评级 | 库名称 | 可适用位置 | NanoKVM Go 落地可行性与阻塞原因 | 处置建议 |
| --- | --- | --- | --- | --- |
| **推荐随包（按需 / 可双端）** | `icepool` (`2.2.2`) | **设备端 Python + 网页端（Pyodide）** | 纯 Python 零第三方依赖、MIT、兼容 Python 3.12+/3.13，wheel 仅 138 KiB，官方已支持浏览器 Pyodide 运行，精确求解骰池概率极快。 | 仅当 `dice-go` 需要“精确概率分布图/胜率预览”功能时随包引入；网页端如不愿承担 Pyodide 体积，可改由设备接口返回分布 JSON。 |
| **推荐浏览器端（按需）** | `open-dice` (`2.0.0`，`open-dice-dnd`) | 仅用户浏览器 Web 页 | MIT、适配现代 Three.js `>=0.162` + `cannon-es`、支持 `{ dice, rolled }` 权威结果注入与方差报告、本体 1.92 MiB；不足在于无 `dF` 且仅 7 Star。 | 路线 C 若不需要 `dF` 且偏好现代 Three.js 与清晰 JSON 权威接口，优先试用并固定版本。 |
| **推荐浏览器端（按需）** | `dice-box-threejs` (`0.0.12`) | 仅用户浏览器 Web 页 | MIT，覆盖 `d2`–`d100`/`dF` 3D 物理动画，且支持 `@` 预设结果，可 100% 承接设备端 `secrets` 点数，算力由浏览器承担。 | 路线 C 若必须原生覆盖 `dF`/`d2` 与快捷记法，可选作前端静态包并裁剪未用贴图与音频。 |
| **推荐浏览器端（仅 d6）** | `roll-a-die` (`2.0.1`) | 仅用户浏览器 Web 页 | MIT、零框架依赖、105 KiB、支持 `values` 注入外部公平点数，极适合超轻原生 HTML 页。 | 若网页端仅需普通六面骰动画，直接选用以避开 Three.js 的数兆字节资源开销。 |
| **备选浏览器端（解析）** | `dice-roller-parser` (`0.2.6`) | 仅用户浏览器 Web 页 | MIT、零运行依赖、272 KiB、支持 Roll20 规范与 `maxRollCount` 限流；冷导入 7.6 ms。 | 仅在前端需要本地即时语法校验/高亮预览时引入，最终点数仍以设备后端为准。 |
| **备选双端同核（需自编译）** | `caith` (`4.2.4`) | **设备端原生 (`armhf`) + 网页端 (WASM)** | MIT、开箱即 ChaCha12 CSPRNG + 无偏采样，纯 Rust 无 C 依赖，单套源码可交叉编译设备端 `armhf` 与浏览器端轻量 WASM；缺点是需自建薄胶水与 Rust 交叉编译链。 | 仅当项目明确需要“双端离线独立算骰且语法/公平性严格一致”时引入；首版纯 Python 触屏无需引入。 |
| **备选双端同核（Go 栈）** | `dicescript` (`HEAD` / npm `0.2.0`) | **设备端 Go (`armhf`) + 网页端官方 JS (`dicescript`)** | Apache-2.0，设备端支持 `NewCryptoDiceSource()` + 拒绝采样无偏，官方已发布 npm `dicescript`（1.59 MiB）实现同语法同 VM；但不适合纯 Python 触屏，更适合 Go 后台架构。 | 若未来规划重度中文 TRPG 脚本（COC/WOD/FATE）且愿以 Go 提供设备端后台，可作为官方双端引擎。 |
| **谨慎参考（仅浏览器）** | `zerodi` (`0.6.0`，`@dice-o-rolla/*`) | 仅浏览器端参考 / `dice-core` | Apache-2.0、严格 TS 与分层设计优秀，`dice-core` 零依赖 40.8 KiB 解析极快；但完整 3D 引擎依赖 Rapier WASM + WebGL 2、**不支持外部预设面重映射**且为 0 Star 早期版本。 | 完整 3D 引擎不作为路线 C 首选；仅前端需要轻解析时可对照 `dice-core` 与 `dice-roller-parser`。 |
| **谨慎参考（不直接装）** | `d20` (`1.1.2`) | 设备端参考（网页仅可借 Pyodide） | MIT、缓存后吞吐快，但硬编码非 CSPRNG 的 `random.randrange`、不支持 `dF`，且依赖已停更的旧包名 `lark-parser (~=0.9.0)`（与 Debian `python3-lark` 命名不匹配）。 | 借鉴其 AST 节点、防死循环 `RollContext` 与过程格式化设计，不直接打入设备依赖。 |
| **谨慎参考（不直接装）** | `dyce` (`0.7.0`) | 设备端备选（网页仅可借 Pyodide） | MIT、可切 `secrets.SystemRandom()`，但多出 `optype` 依赖、`4d6kh3` 现算耗时 253 ms 慢于 `icepool`，且 `.sample()` 仍带实验警告。 | 需概率计算时优先选用零依赖的 `icepool`。 |
| **不推荐设备端** | `python-dice` (`4.0.0`) | 设备端（网页仅可借 Pyodide） | 虽支持传入 `secrets.SystemRandom()`，但 `pyparsing` 每次重解析千次耗 1.2–1.8 s（比自研慢约 400–2,000 倍），在 Cortex-A53 上易拖慢触屏帧循环，且 `^`/`v` 符号非标准。 | 放弃选用。 |
| **不推荐设备端** | `py-rolldice` (`0.4.0`) | 仅设备端 | 13 KiB 业务代码却绑定 3.01 MiB 原生 `regex` C 扩展、硬编码全局 `random`、非标准 `K/k/X/x` 记法、LGPL/GPL 元数据冲突且维护停滞。 | 放弃选用。 |
| **不推荐浏览器端** | `@3d-dice/dice-box` (`1.1.4`) | 仅浏览器端 | 虽然 3D 视觉与社区热度最高（255 Star），但**不支持预设 3D 落地结果**（物理模拟直接决定点数，无法接入服务端 CSPRNG 保证数学公平），且含 Babylon.js + Ammo.js WASM 静态资源过重。 | **切忌作为可信掷骰随机源**；需 3D 公平动画改选 `open-dice` 或 `dice-box-threejs`。 |
| **不推荐浏览器端** | `threejs-dice` (`1.1.0`) | 仅浏览器端原理参考 | 虽开创 `prepareValues()` 预设落点范式，但多年失修并锁定陈旧的 `three@^0.90` 与 `cannon@^0.6.2`，无 `d100`/`dF`。 | 改用其现代继承者 `open-dice` 或 `dice-box-threejs`。 |
| **不推荐浏览器端** | `rpg-dice-roller` (`5.5.4`) | 仅浏览器端 | 虽语法最全且内置 `browserCrypto`，但强绑 9 MiB 的 `mathjs`，导入耗时 241 ms、内存占用高，在嵌入式设备托管的轻前端中过重。 | 前端需轻量 Roll20 解析时改用 `dice-roller-parser`（272 KiB）。 |
| **不推荐浏览器端** | `react-dice-complete` (`2.3.2`) | 仅浏览器端 | 强绑定 React 且仅支持 `d6`，对本项目无 React 依赖的轻网页不如零框架的 `roll-a-die`。 | 仅 `d6` 场景改用 `roll-a-die`。 |
| **不推荐浏览器端** | `droll` (`0.2.1`) | 仅浏览器端 | 仅支持单一 `XdY+Z` 且硬编码 `Math.random()`，无上限保护，价值低于几十行自研或 `dice-roller-parser`。 | 放弃选用。 |
| **不可用 / 强阻塞** | `pydice3d` (`1.0.0`) | 仅桌面 Python（不支持 Go 触屏与网页） | **`AGPL-3.0-only` 强传染许可**；渲染强依赖桌面 **OpenGL 3.3**（`/dev/fb0` 不支持）；`pybullet`/`PyOpenGL-accelerate`/`numpy>=2.4` 在 Debian 13 与 PyPI 均缺 `armhf` 轮包。 | 明确排除。 |
| **不可用 / 强阻塞** | `GNOLL` (`4.5.5`) | 理论双端（C 交叉编译 + Emscripten WASM），但设备阻塞 | **GPL-3.0 强传染许可**；PyPI **无 `armhf` 轮包也无 sdist** 无法在 NanoKVM Go 安装；默认编译非 CSPRNG 且源码用 `%` 取模。 | 明确排除。 |
| **不可用 / 强阻塞** | `DiceParser` (`1.9.0`) | 仅桌面 C++/Qt6 | **GPL-3.0** 且硬依赖 **Qt 6（Core、Gui、Svg）**，在 256 MB 精简 Debian armhf 上部署代价过高。 | 明确排除。 |
| **不可用 / 强阻塞** | `BCDice` (`3.17.0`) | 理论双端（Ruby + `bcdice-js`），但双端超标 | 设备端强依赖完整 **Ruby 运行时**，网页端 npm `bcdice` 展开高达 **45.83 MiB**，双端均严重超标。 | 明确排除。 |
| **不匹配设备栈** | `justinian/dice` (`v1.0.3`) | 理论双端（Go `armhf` + Go WASM），性价比低 | Go 生态，不可换 CSPRNG、无复杂括号表达式，Go WASM 产物又自带数 MiB 运行时，综合远不如 `caith` 或 `dicescript`。 | 不引入。 |

### 网页端与设备端同库双端适配策略

针对“能否只维护一套三方骰子库同时跑在网页端与设备端”这一问题，需要严格区分**“逻辑/概率层双端同核”**与**“动画/渲染层双端同库”**：

1. **动画/渲染层不存在通用双端同库方案**：NanoKVM Go 触屏基于无 GPU 的 `/dev/fb0`（284×240 RGB565，`_sdk/appbase.py` 帧缓冲绘制），网页端基于浏览器 DOM / CSS3 / WebGL。两端图形栈本质异构，必须分离渲染层（设备端 2D 帧缓冲动画，网页端按需选用 `open-dice`、`dice-box-threejs` 或 `roll-a-die`）。
2. **逻辑/概率层的两种双端架构选择**：
   - **方案一（最推荐 NanoKVM Go 采用）：单源权威出数，而非双端各算各的**。在 `dice-go` 中，浏览器访问的正是 NanoKVM Go 本机 Web 服务，因此将掷骰记法解析与 CSPRNG 抽样**唯一收口在设备端 Python（`secrets` 自研核心 + 可选随包 `icepool`）**，网页端仅提交公式并接收设备端返回的权威结果与明细再做 2D/3D 演绎。此架构天然保证双端结果 100% 一致、不可在浏览器被篡改，且设备端免增额外运行时。
   - **方案二（确需网页端脱离设备离线运算或前端零延迟本地执行同套引擎）**：按 [表 5](#表-5网页端与设备端可同时适配的三方库) 核验结果，仅建议在以下三款许可安全的三方库中按场景择一：
     - **概率分布计算双端同库**：选 **`icepool`**（MIT，设备端原生 Python 3.13 + 网页端官方 Pyodide；若网页端无法接受 Pyodide 体积，应回退方案一由设备端下发分布数据）。
     - **极致轻量与高公平性记法双端同库**：选 **`caith`**（MIT，Rust 单套源码分别编译为设备端 `armhf` 原生模块与网页端 WASM，双端均走 CSPRNG 无偏采样，代价是需维护 Rust 交叉编译链与薄胶水层）。
     - **中文 TRPG 全功能脚本双端同库**：选 **`sealdice/dicescript`**（Apache-2.0，设备端跑 Go `armhf` 服务 + 网页端直接使用官方 npm `dicescript` `0.2.0`，无需 Pyodide，但需将设备后端改由 Go 承担）。

### 为什么优先“Python 标准库 `secrets` 自研核心”

按 [工程公共规范](../AGENTS.md#设备运行依赖选型) 的依赖选型原则，在引入外部库前须权衡来源、许可、安装增量、系统影响与自实现成本。结合本机实测数据对比如下：

| 对比维度 | Python 标准库 `secrets` 自研核心（推荐） | `avrae/d20`（MIT） | `python-dice`（MIT） | `icepool`（MIT） |
| --- | --- | --- | --- | --- |
| 新增设备依赖 / 首启补装 | **0 B / 免补装（即装即用）** | 373 KiB（`lark-parser`、`cachetools`，APT 缺包） | 531 KiB（APT 有 `pyparsing`，缺 `dice`） | 550 KiB（零外部依赖，可纯随包） |
| 公平性（默认） | **CSPRNG 无偏**（`secrets.randbelow` 底层 `os.urandom` 拒绝采样） | 非 CSPRNG（MT19937，无注入） | 默认非 CSPRNG（需显式传 `SystemRandom`） | 分布精确；采样非 CSPRNG |
| 冷导入耗时（x86_64 基线） | **2.18 ms** | 87.58 ms | 65.83 ms | 64.25 ms |
| 千次 `4d6kh3` 耗时（x86_64 基线） | **3.11 ms** | 13.93 ms（缓存命中） | 1,206.08 ms | 73.07 ms（含构型）/ 2.05 ms（预构采样） |
| Python 峰值内存分配 | **0.69 KiB** | 66.9 KiB | 3,558 KiB | 9.4 KiB |
| 自研维护成本 | **低**（约 250–400 行纯 Python 递归下降解析器 + 单元测试，完全自主可控） | 无需自写解析器，但改 CSPRNG 需打补丁 | 无需自写，但性能与非标准记法难调优 | 不提供字符串记法解析，不能替代解析器 |

结论非常明确：**骰子核心语法的递归下降解析器加 `secrets.randbelow` 抽样复杂度很低、安全边界清晰、运行时零额外依赖**，在 NanoKVM Go 的 256 MB 内存与免补装目标下，自研核心的综合工程收益显著高于强行适配任一现有 Python 骰子库。

### 分场景决策流程与三条推荐路线

```mermaid
flowchart TD
    Start["明确 dice-go 产品定位"] --> Q1{"是否需要浏览器端 3D 物理动画？"}
    Q1 -->|否，纯触屏离线工具| Q2{"是否需要在触屏展示精确概率分布？"}
    Q2 -->|否，专注快速公平掷骰| RouteA["路线 A（最推荐）：纯标准库 secrets 自研核心 + 触屏 2D 缓动动画"]
    Q2 -->|是，附带期望与分布柱图| RouteB["路线 B：secrets 自研掷骰 + 随包零依赖 icepool 算分布"]
    Q1 -->|是，双端联动| Q3{"目标机型与内存余量？"}
    Q3 -->|基础版 Go 256 MB 需共存 KVM| RouteC1["路线 C-精简：触屏默认离线，按需短时开启轻量 Web；前端仅 d6 用 roll-a-die 或裁剪版 open-dice / dice-box-threejs"]
    Q3 -->|增强版 Go+ 512 MB| RouteC2["路线 C-完整：后端 secrets 出数 + Tornado 受控 Web + 前端 open-dice 或 dice-box-threejs 预设落点"]
```

| 路线 | 定位与适用机型 | 核心引擎与动画组合 | 设备端新增依赖与补装影响 | 预计运行资源与共存影响 |
| --- | --- | --- | --- | --- |
| **路线 A（首版 MVP 最推荐）** | **Go / Go+ 全系通用**：即装即用的离线触屏多面体骰子 | 引擎：**Python 标准库 `secrets` 自研**（`d2`/`d4`/`d6`/`d8`/`d10`/`d12`/`d20`/`d100`/`d%`/`dF`/任意 `dN` + `kh/kl/dh/dl` + `!` + `r/ro` + 历史记录）；动画：`appbase.py` 2D 帧缓冲翻滚与弹跳过渡 | **0 B，零第三方包，无需首启补装**，也不需后台常驻 systemd 服务 | 仅前台打开时运行单个 Python 进程，退出即释放全部内存，对原厂 KVM、Clash、Voice Record 零后台干扰。 |
| **路线 B（进阶桌游分析）** | **Go / Go+ 通用**：触屏掷骰 + 概率曲线/胜率预览 | 掷骰引擎沿用路线 A 自研 `secrets` 核心；概率引擎随包引入纯 Python **`icepool`**（MIT，零外部依赖） | 随 ZIP 增加约 138 KiB wheel（展开 550 KiB），**仍无需 APT 补装** | `icepool` 按需延迟导入（不打开“概率分析”页不占内存），需限制大骰池面数/颗数防止 256 MB 机型算力阻塞。 |
| **路线 C（双端 3D 展示）** | **优先 Go+（512 MB）**；基础版 Go 仅建议手动按需启停 Web 服务 | 后端：路线 A 自研 `secrets` 核心 + 受控 HTTPS/HTTP 接口（复用 Tornado）；触屏保持 2D 动画；浏览器端按需求选用 **`open-dice`（`open-dice-dnd`）**（现代 Three.js、JSON `{ dice, rolled }` 权威注入，缺 `dF`）、**`@3d-dice/dice-box-threejs`**（含 `dF`/`d2`、`@` 预设结果）或仅 `d6` 用 **`roll-a-die`** | 如引入常驻 Web 服务复用 `python3-tornado`，须按 [公共部署设计](../_shared.md) 接入首次补装流程；前端打包后随应用约 1–3 MiB 静态资源（全部在用户浏览器渲染，不占设备 GPU） | 后台服务增加约十余至二十余 MiB 常驻 RSS（参考同仓库应用经验，具体以实机测量为准），基础版 Go 并发开启视频流与其他应用时需谨慎控制常驻服务。 |

### 路线 A（首版推荐）与路线 C 的具体落地要点

1. **核心模块边界与公平性保障**
   - 统一通过 `secrets.randbelow(sides) + 1` 生成单颗骰子结果，不调用 `random` 模块作为默认随机源；若为回放/单元测试提供确定性种子，须与正式模式隔离并在界面显式标明“演示/测试模式”。
   - 解析器内置硬上限（例如单次表达式最多 100 颗骰子、单颗最大 10,000 面、单骰爆炸/重投最多 100 次、表达式长度不超过 128 字符），避免非法或极端输入在双核 Cortex-A53 上触发长时间卡死或 OOM。
   - 若未来保留掷骰历史日志，严格遵守工程存储规范：脱敏写入应用持久数据目录，受 256 MiB 限额与日志轮转约束，且默认无敏感信息。
2. **NanoKVM Go 触屏 2D 动画与交互适配**
   - 充分复用 `_sdk/appbase.py` 已有原语：静止态用预绘精灵（`draw_sprite`）或矢量折线（`draw_line`）绘制不同多面体轮廓（三角形 `d4`、正方形 `d6`、菱形 `d8`、五边形 `d12`、六边形 `d20` 等）与醒目大字号点数；投掷触发后通过 `ctx.run(tick, fps=20)` 执行 0.4–0.7 秒减速翻滚/数字跳变 + 轻微弹跳缓动，末帧定格在 `secrets` 早已算定的真实点数上。
   - **动态降帧省 CPU**：无动画交互静止期主动降低重绘频率（仅脏区重绘或事件触发刷新），避免空跑 20 fps 整帧刷屏占用 Cortex-A53 算力。
   - **面板与手势安全**：布局严格读取 `ctx.width`、`ctx.height`、`ctx.fb.rotate`，适配 0°/90°/180°/270° 四种旋转并避让 14 px 隐藏边；左右边缘各 40 px 保留给主机退出手势，不将“清空历史”或“切换模式”等易误触按钮紧贴屏幕左右边沿。
   - **中文显示策略**：SDK 内置字体为 8×8 英文位图，若触屏菜单使用中文，在开发机构建阶段预生成固定精简字形表随包分发（与仓库现有 `voice-record` 方案一致），避免在设备端额外安装 FreeType 或大字库。
3. **路线 C 的结果与 3D 动画解耦架构**

   若后续扩展浏览器端 3D 物理展示，须严格保持“设备端 CSPRNG 出数 → 浏览器端物理演绎指定点数”的单向数据流：

```mermaid
flowchart LR
    User["用户发起掷骰（触屏或浏览器）"] --> Parser["自研 Python 记法解析器（含上限校验）"]
    Parser --> RNG["CSPRNG 抽样（secrets.randbelow 无偏）"]
    RNG --> Record["生成结构化结果与掷骰明细"]
    Record --> Screen["触屏 284x240 RGB565 2D 帧动画"]
    Record --> WebAPI["本机 Web 接口下发权威点数（rolled 或 @ 记法）"]
    WebAPI --> Anim3D["浏览器 open-dice 或 dice-box-threejs 预模拟面重映射"]
    Anim3D --> Render["WebGL 真实物理反弹落地至精确点数"]
```

### 多骰子场景在 NanoKVM Go 上的交互与选型建议

相比桌面网页的大画布，NanoKVM Go 触屏物理分辨率仅 **284×240（RGB565）**；扣除 14 px 隐藏边后横屏可见宽 270 px（竖屏 240 px），再扣除左右边缘各 40 px 主机退出手势安全区，**防误触的中央交互净宽横屏仅约 190 px、竖屏仅约 160 px**。因此，多骰子支持在 `dice-go` 中不能照搬桌面“同屏铺满十余颗立体骰子”的做法，而应从**触屏分级呈现、设备核心数据结构与限流、路线 B/C 降级边界**三层协同设计：

1. **触屏端按颗数与骰型三级自适应呈现**

| 投掷规模与类型 | 典型场景 | NanoKVM Go 284×240 触屏推荐布局 | 视觉与交互要点 |
| --- | --- | --- | --- |
| **单颗 / 双颗同型**（1–2 颗） | `1d20`、`2d20kh1`（优势/劣势）、`2d6`、`1d100` | 大尺寸多面体矢量/精灵轮廓 + 独立 2D 翻滚动画 + 底部总计与修正值 | 单颗轮廓可占 64–80 px，清晰区分 `d4`/`d6`/`d8`/`d10`/`d12`/`d20` 外形；优势/劣势直接用高亮框与灰显区分保留骰与弃骰。 |
| **中小规模同型**（3–6 颗） | `4d6kh3`、`6d6`、`4dF` | 紧凑 2×2 / 3×2 点数卡片网格 + 顶部醒目总和 | 每张卡片含骰型角标与单颗点数，被 `kh`/`kl`/`dh`/`dl` 丢弃的骰子以灰显/删线标注，避免在 190 px 安全宽内绘制重叠多边形。 |
| **大颗数或异型混合组**（>= 7 颗，或含 2 种以上骰型） | `1d20 + 2d6 + 1d4`、`10d6`、`8d10` | 顶部大号总和主动画 + 下方按组分栏的可滚动/翻页明细条 | **绝不强行同屏塞入数十颗小骰图形**；按表达式分组展示小计（如 `d20:15`、`2d6:[4,6]`、`d4:3`），点击某组再展开单颗详情，兼顾 4 种屏幕旋转与左右退出手势。 |

2. **设备端逻辑核心的多骰数据结构与硬限额**
   - 自研 Python 核心从首版起就应支持**异型混合算术（如 `1d20 + 2d6 + 1d4 + 3`）**与**分组级结构化明细**（按组记录骰型、原始单颗列表、`kept`/`dropped`/`exploded`/`rerolled` 状态及分组小计），避免落入 `droll`、`justinian/dice` 的“仅单组同型”局限。
   - 面向 256 MB 内存与双核 Cortex-A53，除单次总颗数（建议 `<= 100`）、单颗面数（`<= 10,000`）与爆炸/重投累计次数（`<= 100`）外，还应限制**单次表达式内的骰组数（如 `<= 8` 组）**，确保触屏翻页与 JSON 序列化均在毫秒级完成。
3. **路线 B（精确概率）与路线 C（浏览器 3D）的多骰降级边界**
   - **路线 B（`icepool`）**：`icepool` 对大同型池（如 `10d6kh3`）求解极快，但高面数或复杂异型组合（如多组爆炸叠加）仍会抬升状态空间与 CPU 耗时；在设备端调用前应对参与精确计算的骰数与面数设置独立阈值（例如总骰数 `<= 20`、单骰面数 `<= 100` 且限定爆炸深度），超限时降级仅展示最小/最大/数学期望，防止阻塞触屏。
   - **路线 C（浏览器 3D 物理）**：**逻辑计算上限与 3D 物理渲染上限必须解耦**。设备后端仍可按 `secrets` 精确结算最多 100 颗骰子，但浏览器 3D 物理托盘建议设置**实体渲染上限（如 20–30 颗物理骰）**——超出时自动切换为 2D 卡片汇总与明细列表，防止手机浏览器因刚体拥挤导致长时间无法静止或掉帧。若产品希望在桌面保留“先掷 `1d20` 检定、命中后在同桌追加 `2d6 + 1d4` 伤害骰”的连续交互，应优先选用支持 `addDice()` 与 `variances` 碰撞差异上报的 **`open-dice`（`open-dice-dnd`）**；若每次投掷均清桌重掷且需 `dF`/`d2`，选用 **`@3d-dice/dice-box-threejs`** 即可。

### 选型避坑清单与实机待验证项

**必须避开的 6 类陷阱**

1. **避免引入 GPL/AGPL 或缺 ARM32 轮包的原生依赖**：`pydice3d`（`AGPL-3.0-only`、需 OpenGL 3.3 且 `pybullet`/`PyOpenGL-accelerate`/`numpy>=2.4` 缺 `armhf` 轮包）、`GNOLL`（GPL-3.0、PyPI 无 `armhf` wheel）、`Rolisteam/DiceParser`（GPL-3.0、硬依赖 Qt6）与 `BCDice`（需整套 Ruby）均不适合部署到 NanoKVM Go。
2. **避免用 `python-dice` 支撑交互式高频解析**：`pyparsing` 千次解析耗 1.2–1.8 s 且采用非标准 `^`/`v` 符号，性价比远不如自研解析器。
3. **避免在浏览器轻页面捆绑 `rpg-dice-roller`**：其 `mathjs` 依赖使安装体积膨胀至 11.36 MiB、冷导入 241 ms；纯语法解析需要时应选用零依赖的 `@3d-dice/dice-roller-parser`（272 KiB）或 `@dice-o-rolla/dice-core`（40.8 KiB）。
4. **避免将不可预设结果的 3D 物理引擎作为随机源**：`@3d-dice/dice-box`（Ammo.js）与 `zerodi`（`@dice-o-rolla/*`，Rapier）的 3D 落点均由刚体物理直接决定，无法承接后端 `secrets` 点数，不能证明数学无偏。
5. **避免误选仅支持单组同型骰的解析器或放任大颗数 3D 拥挤**：`droll` 与 `justinian/dice` 无法处理 `1d20 + 2d6` 等异型混合公式；同时在 284×240 触屏或手机浏览器 3D 托盘中不加颗数上限地同屏渲染几十上百颗骰子，会直接引发显示不可读、误触退出手势或物理长时无法静止。
6. **避免首版为基础版 Go 引入不必要的常驻后台服务**：纯触屏骰子工具完全可以按需在前台启动、退出即清空内存，把 256 MB 整机内存留给原厂 KVM 视频与用户已装的常驻应用。

**验证状态与后续实机待验证清单**

本报告的 22 库元数据、源码公平性与多骰子机制审计、Debian Trixie 源核查与 `x86_64` 本机基准均已完成验证；以下项目属**实机待验证**，须在 `dice-go` 正式进入实现阶段后分别在 NanoKVM Go（256 MB）与 Go+（512 MB）上补齐实测记录：

1. 设备端 CPython 3.13（`armhf`）下自研核心与（若选用）`icepool` 的真实冷启动耗时、单次多骰混合解析延迟与峰值 RSS。
2. 284×240 RGB565 触屏在 15–20 fps 2D 翻滚动画期间的 CPU 占用、视觉流畅度，以及静止期降刷后的空闲功耗/CPU。
3. 四种旋转方向（0°/90°/180°/270°）下 1–2 颗、3–6 颗与 >= 7 颗/异型混合组三级布局的实际可读性、按钮命中精度与左右 40 px 主机退出手势兼容性。
4. 在基础版 Go 同时开启原厂视频流（及可选 Clash / Voice Record）时的系统 `MemAvailable` 与并发稳定性。
5. 若后续实施路线 C，实测手机/桌面浏览器加载裁剪版 `open-dice` 或 `dice-box-threejs` 的首屏体积、多骰（如 10 颗 / 20 颗及 `addDice()` 追加）预模拟延迟、静止耗时与 3D 帧率。
