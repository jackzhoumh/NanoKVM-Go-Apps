# 电子宠物开源库全景评估报告

**选型结论**　如果希望在 NanoKVM Go 上养一只关机后仍会成长的宠物，优先验证**设备保存一份状态、按经过时间更新、触屏和网页分别绘制**的方案。用 [tama96](#09-tama96) 研究照料与进化，用 [ESP32-TamaPetchi](#12-esp32-tamapetchi) 研究两端如何操作同一只宠物。前者提供规则与存档范例，后者揭示了只存当前数值会遗漏的关机时间。两者都需要适配。

如果目标只是在网页里养宠物，优先评估 [lilgotchi](#06-lilgotchi)。如果需要宠物回应用户说的话，先看 [FUMI](#27-fumi) 如何把宠物状态传给对话服务。无论选哪条路线，都要先弄清**离开后会发生什么、谁能修改存档、哪些资源允许随包分发**。

| 想解决的问题 | 先读这里 |
| --- | --- |
| 三个养成核心如何取舍 | [Go+ 实测表、限制与接入决定](#三款养成核心实机对照) |
| Pet 最终要求、哪些库已经确认 | [Pet 选型复评](#pet-选型复评) · [逐项确认记录](#逐项确认记录) · [双端详细设计](pet-go.md) |
| 最近有无维护，Star 数和仓库大小是多少 | [项目、版本与维护](#项目版本与维护) |
| 下载多大，有哪些优点和缺点 | [30 项横向对照](#下载大小与优缺点) · [单包下载与展开量](#可直接获取的发行包体量) |
| 怎样做 Tamagotchi 式喂养、成长和分支进化 | [养成库](#03-宠物养成库与组件) · [完整应用](#04-tamagotchi-类养成应用) · [离开四天的差异](#离开四天会发生什么) |
| 怎样实现小屏操作，是否需要游戏 ROM | [嵌入式宠物](#05-嵌入式电子宠物) · [硬件模拟](#06-tamagotchi-模拟器) |
| 想给现有产品增加角色和表情 | [桌宠与网页组件](#07-桌面与网页宠物) · [动画组件](#08-表情与动画组件) |
| 哪些 AI 方案可以自行部署，哪些数据会离开设备 | [智能宠物](#09-ai-陪伴与智能宠物) · [语音与数据路径](#语音与数据路径) |
| 想直接看建议和验证清单 | [分场景推荐](#11-分场景选型建议) · [NanoKVM 逐项适配](#12-nanokvm-go-与-go-适配分析) |

## 01 评估范围与方法

本次为技术预研，覆盖 **7 类 30 个项目**。其中有 6 个养成库或组件、3 款养成应用、4 个嵌入式项目、3 个模拟项目、6 个桌面或网页宠物、2 个动画组件和 6 个智能宠物或伴侣项目。同一项目只计一次。表中的完整应用、开发框架和模拟器用于比较玩法或架构，只有明确提供调用接口的部分才按库评估。共享 TamaLIB 的三个项目按库、桌面工具、单片机移植分别介绍，统计玩法时归为同一技术路线。

### 检索与筛选

- 在 GitHub、PyPI、npm 及项目官网用「电子宠物」「桌宠」「养成」「Tamagotchi」「virtual pet」「desktop pet」「AI companion」等词交叉检索，再沿官方文档追溯上游库、组件和发行包。优先保留具备可核查接口、特色玩法、移植对照或许可差异的代表项目。没有设置 Star 门槛。
- 排除与宠物养成无关的同名包、仅换皮的重复分支和没有公开实现的产品。保留能说明开放范围差异的项目，例如只公开设备固件的 AI Pets。名为 [pypet](https://pypi.org/project/pypet/) 的 Python 包用于数值实验参数探索。本文的 [tamagotchi](#04-tamagotchi) 特指 PyPI 包。
- 参照 [Dice 库评估报告](../dice-go/dice-library-evaluation.md) 的分类、版本快照、专项矩阵与双端适配评估。宠物的关键问题是时间推进、照料结果和存档一致性。按全景评估范围，阅读项目说明、清单与许可证，抽查影响结论的代码和发行包。未运行候选程序、调用模型、测试帧率或在设备上安装。

### 证据与读表规则

1. **仓库动态**取 [GitHub 仓库接口](https://docs.github.com/en/rest/repos/repos#get-a-repository)的公开数据。Star 按 `stargazers_count` 计，仓库更新日取 `updated_at`，最近推送日取 `pushed_at`。更新可能只涉及仓库信息，推送也可能来自其他分支。看代码是否仍在维护，先查默认分支提交，再看发布物。
2. **提交与发版**按 UTC 记录外部项目的公开日期。提交日取默认分支最近提交的 `committedDate`，附固定提交链接。发版取 PyPI 的 wheel 上传时间、npm 的 latest 版本发布时间、VPet 核心包的 NuGet 发布记录，其他项目取 [GitHub Releases](https://docs.github.com/en/rest/releases/releases#get-the-latest-release) 的 Latest 条目。未列 Release 仅说明这个渠道没有记录。
3. **许可**以所列版本的许可正文为先。标「声明」时请查看正文的核验缺口。GPL 版本按所见文本标注，是否接受后续版本以具体文件授权为准。表中软件许可不能单独证明角色、字体、声音、模型、ROM 或外部服务可分发。
4. **结论**中，项目功能依据链接中的上游说明，标明函数或发行文件的差异来自静态抽查。「未见」仅表示资料未确认，「待验」表示要运行才能确认。推荐和适配评级是工程判断。各类承担的任务不同，不按 Star 或跨类别总分排序。

## 02 核心多维对比总表

### 项目、版本与维护

项目名可跳到详评。点击仓库更新日可核对 Star、仓库大小和更新信息，点击提交号可查看对应改动。详评另列最近推送日。数据取自 2026 年 12 月的公开资料，动态指标会变化。

- **仓库大小**沿用 [GitHub 的容量口径](https://docs.github.com/en/search-github/searching-on-github/searching-for-repositories#search-by-repository-size)，表中 KB 为 `size` 原值。仓库可能包含历史、示例、文档和资源，不能用它估计发布包或设备安装增量。
- **缺失与异常**　27 项有仓库数据。02～04 的 PyPI 登记仓库返回 404，未用同名项目代替，未知与零 Star 分开列出。07 Krepagotchi 的分支头部含未来日期，表中采用提交历史里最近的有效记录。07 和 11 的仓库更新日早于所列提交日，按各字段原值保留。

| 编号与项目 | 主要形态 | Star | 仓库大小（KB） | 仓库更新 | 默认分支最近提交 | 最新发版 | 代码许可与范围 |
| --- | --- | ---: | ---: | --- | --- | --- | --- |
| [01 libvpet](#01-libvpet) | Python 类库 | 2 | 3 | [2025 年 06 月 01 日](https://api.github.com/repos/sctech-tr/libvpet) | [746720fc](https://github.com/sctech-tr/libvpet/commit/746720fc1c77966fc2f1382ac516433263148d88) · 2024 年 11 月 25 日 | [PyPI 0.2.0](https://pypi.org/project/libvpet/0.2.0/) · 2024 年 11 月 25 日 | [MIT](https://github.com/sctech-tr/libvpet/blob/746720fc1c77966fc2f1382ac516433263148d88/LICENSE) |
| [02 pymagotchi](#02-pymagotchi) | Python 库／CLI | 未知 | 未知 | 未知 | 未知 | [PyPI 1.1.0](https://pypi.org/project/pymagotchi/1.1.0/) · 2024 年 11 月 04 日 | GPL-3.0 |
| [03 petmagotchi](#03-petmagotchi) | Python 库／CLI | 未知 | 未知 | 未知 | 未知 | [PyPI 0.1.4](https://pypi.org/project/petmagotchi/0.1.4/) · 2023 年 11 月 08 日 | GPL-3.0 |
| [04 tamagotchi](#04-tamagotchi) | Python／Tk | 未知 | 未知 | 未知 | 未知 | [PyPI 0.1.2](https://pypi.org/project/tamagotchi/0.1.2/) · 2024 年 11 月 04 日 | MIT |
| [05 hyligotchi-js](#05-hyligotchi-js) | TS／React 组件 | 1 | 9,717 | [2025 年 07 月 11 日](https://api.github.com/repos/hyli-org/hyligotchi) | [a27cda4c](https://github.com/hyli-org/hyligotchi/commit/a27cda4c81d3706467d1bfdb5a96181ac7964b85) · 2025 年 07 月 02 日 | [npm 1.2.5](https://registry.npmjs.org/hyligotchi-js/1.2.5) · 2025 年 07 月 01 日 | MIT 声明 |
| [06 lilgotchi](#06-lilgotchi) | JS 网页组件 | 1 | 16,074 | [2026 年 11 月 14 日](https://api.github.com/repos/TaylorOD/lilgotchi) | [0bb0a985](https://github.com/TaylorOD/lilgotchi/commit/0bb0a985184723f027d2eb9c3039200bf935506b) · 2026 年 11 月 13 日 | [npm 3.0.7](https://registry.npmjs.org/lilgotchi/3.0.7) · 2026 年 11 月 13 日 | [MIT](https://github.com/TaylorOD/lilgotchi/blob/0bb0a985184723f027d2eb9c3039200bf935506b/LICENSE.md)，素材另列 |
| [07 Krepagotchi](#07-krepagotchi) | JS／Phaser 游戏 | 51 | 62,913 | [2026 年 11 月 05 日](https://api.github.com/repos/danielbrendel/krepagotchi-game) | [0b4ff903](https://github.com/danielbrendel/krepagotchi-game/commit/0b4ff903bd2b64e0db430bd9cea8c3bc3a145039) · 2026 年 12 月 03 日 | [v1.1](https://github.com/danielbrendel/krepagotchi-game/releases/tag/v1.1) · 2026 年 10 月 30 日 | [MIT](https://github.com/danielbrendel/krepagotchi-game/blob/0b4ff903bd2b64e0db430bd9cea8c3bc3a145039/LICENSE.txt) |
| [08 Companion](#08-companion) | HTML／JS 应用 | 0 | 141 | [2026 年 08 月 26 日](https://api.github.com/repos/iamwillie/companion) | [fbd93647](https://github.com/iamwillie/companion/commit/fbd93647346b0cd6d5cc20fb58adee81ad96437f) · 2026 年 08 月 26 日 | [未列 Release](https://github.com/iamwillie/companion/releases) | [MIT](https://github.com/iamwillie/companion/blob/fbd93647346b0cd6d5cc20fb58adee81ad96437f/LICENSE) |
| [09 tama96](#09-tama96) | Rust 核心与应用 | 32 | 11,121 | [2026 年 12 月 07 日](https://api.github.com/repos/siegerts/tama96) | [30ae3306](https://github.com/siegerts/tama96/commit/30ae3306016b05f0407d6ca4c725c9d62c64e6e5) · 2026 年 11 月 19 日 | [v0.1.15](https://github.com/siegerts/tama96/releases/tag/v0.1.15) · 2026 年 11 月 19 日 | MIT 声明 |
| [10 Tamaguino](#10-tamaguino) | Arduino C++ | 224 | 6,999 | [2026 年 10 月 27 日](https://api.github.com/repos/alojzjakob/Tamaguino) | [994cb7ea](https://github.com/alojzjakob/Tamaguino/commit/994cb7eace61b782ba9e2bde5ddb4b6846ee8830) · 2024 年 04 月 08 日 | [未列 Release](https://github.com/alojzjakob/Tamaguino/releases) | [GPL-3.0](https://github.com/alojzjakob/Tamaguino/blob/994cb7eace61b782ba9e2bde5ddb4b6846ee8830/LICENSE) |
| [11 TamaBouchi](#11-tamabouchi) | ESP32 C++ | 8 | 11,846 | [2026 年 09 月 27 日](https://api.github.com/repos/benda95280/TamaBouchi) | [23534bad](https://github.com/benda95280/TamaBouchi/commit/23534bade58c57884afede711364bf05cb9f57b3) · 2026 年 12 月 19 日 | [未列 Release](https://github.com/benda95280/TamaBouchi/releases) | [GPL-3.0](https://github.com/benda95280/TamaBouchi/blob/23534bade58c57884afede711364bf05cb9f57b3/LICENSE) |
| [12 ESP32-TamaPetchi](#12-esp32-tamapetchi) | Arduino C++／JS | 70 | 52,197 | [2026 年 12 月 16 日](https://api.github.com/repos/CyberXcyborg/ESP32-TamaPetchi) | [9df0c22c](https://github.com/CyberXcyborg/ESP32-TamaPetchi/commit/9df0c22cbcaea4c93be27b2da25b6bb75e94c347) · 2026 年 12 月 03 日 | [v1.1.0](https://github.com/CyberXcyborg/ESP32-TamaPetchi/releases/tag/v1.1.0) · 2026 年 12 月 03 日 | [MIT](https://github.com/CyberXcyborg/ESP32-TamaPetchi/blob/9df0c22cbcaea4c93be27b2da25b6bb75e94c347/LICENSE)，角色另查 |
| [13 TamaFi](#13-tamafi) | ESP32-S3 固件 | 508 | 13,775 | [2026 年 12 月 15 日](https://api.github.com/repos/cifertech/TamaFi) | [91aab7d4](https://github.com/cifertech/TamaFi/commit/91aab7d4a73bbd78e17b86d0a35ee92c7b070995) · 2026 年 11 月 08 日 | [v2.5.0](https://github.com/cifertech/TamaFi/releases/tag/v2.5.0) · 2026 年 11 月 08 日 | [MIT](https://github.com/cifertech/TamaFi/blob/91aab7d4a73bbd78e17b86d0a35ee92c7b070995/LICENSE) |
| [14 TamaLIB](#14-tamalib) | C 模拟库 | 295 | 87 | [2026 年 12 月 18 日](https://api.github.com/repos/jcrona/tamalib) | [daff0223](https://github.com/jcrona/tamalib/commit/daff0223dfb05cbdc50c062bb5819b63d8d3cb37) · 2026 年 12 月 04 日 | [未列 Release](https://github.com/jcrona/tamalib/releases) | [GPL-2.0 或更新版](https://github.com/jcrona/tamalib/blob/daff0223dfb05cbdc50c062bb5819b63d8d3cb37/tamalib.h#L6-L10) |
| [15 TamaTool](#15-tamatool) | C／SDL2 工具 | 212 | 27,825 | [2026 年 12 月 17 日](https://api.github.com/repos/jcrona/tamatool) | [04747d89](https://github.com/jcrona/tamatool/commit/04747d89ceb9568e875372429918bdbf6db5aa76) · 2026 年 12 月 04 日 | [v1.0](https://github.com/jcrona/tamatool/releases/tag/v1.0) · 2026 年 12 月 04 日 | [GPL-2.0](https://github.com/jcrona/tamatool/blob/04747d89ceb9568e875372429918bdbf6db5aa76/LICENSE) |
| [16 ArduinoGotchi](#16-arduinogotchi) | Arduino／C | 262 | 711 | [2026 年 12 月 18 日](https://api.github.com/repos/GaryZ88/ArduinoGotchi) | [900b4192](https://github.com/GaryZ88/ArduinoGotchi/commit/900b4192c450cb692b91690aea7658d4016d563d) · 2022 年 03 月 25 日 | [未列 Release](https://github.com/GaryZ88/ArduinoGotchi/releases) | [GPL-2.0](https://github.com/GaryZ88/ArduinoGotchi/blob/900b4192c450cb692b91690aea7658d4016d563d/LICENSE) |
| [17 VPet](#17-vpet) | C#／WPF 框架 | 7,387 | 1,627,392 | [2026 年 12 月 19 日](https://api.github.com/repos/LorisYounger/VPet) | [7ededb13](https://github.com/LorisYounger/VPet/commit/7ededb13c53f2f9a609bcdd2329eac21a84c410a) · 2026 年 12 月 18 日 | [NuGet 1.1.0 修订 72](https://www.nuget.org/packages/VPet-Simulator.Core) · 2026 年 10 月 21 日 | [Apache-2.0](https://github.com/LorisYounger/VPet/blob/7ededb13c53f2f9a609bcdd2329eac21a84c410a/LICENSE)，素材另列 |
| [18 DyberPet](#18-dyberpet) | Python／PySide6 | 1,037 | 122,277 | [2026 年 12 月 18 日](https://api.github.com/repos/ChaozhongLiu/DyberPet) | [20e2ff33](https://github.com/ChaozhongLiu/DyberPet/commit/20e2ff3366f8d6785a517bb8a7f0dc3f5a9b0a10) · 2026 年 10 月 16 日 | [v0.11.5](https://github.com/ChaozhongLiu/DyberPet/releases/tag/v0.11.5) · 2026 年 10 月 16 日 | [GPL-3.0](https://github.com/ChaozhongLiu/DyberPet/blob/20e2ff3366f8d6785a517bb8a7f0dc3f5a9b0a10/LICENSE)，部分公开 |
| [19 VS Code Pets](#19-vs-code-pets) | TS 编辑器扩展 | 4,218 | 47,463 | [2026 年 12 月 19 日](https://api.github.com/repos/tonybaloney/vscode-pets) | [c9ed4f73](https://github.com/tonybaloney/vscode-pets/commit/c9ed4f736bda011f361e052e252b947928501d68) · 2026 年 11 月 10 日 | [1.37.0](https://github.com/tonybaloney/vscode-pets/releases/tag/1.37.0) · 2026 年 11 月 04 日 | [MIT](https://github.com/tonybaloney/vscode-pets/blob/c9ed4f736bda011f361e052e252b947928501d68/LICENSE)，素材另查 |
| [20 oneko.js](#20-onekojs) | JS 脚本 | 1,366 | 68 | [2026 年 12 月 19 日](https://api.github.com/repos/adryd325/oneko.js) | [d41f4e51](https://github.com/adryd325/oneko.js/commit/d41f4e5101a0d8aacb6f0f26847ce3c235383a14) · 2026 年 12 月 02 日 | [未列 Release](https://github.com/adryd325/oneko.js/releases) | [MIT](https://github.com/adryd325/oneko.js/blob/d41f4e5101a0d8aacb6f0f26847ce3c235383a14/LICENSE) |
| [21 pet-panda](#21-pet-panda) | JS 网页组件 | 9 | 167 | [2024 年 09 月 26 日](https://api.github.com/repos/MattIPv4/pet-panda) | [6663d2ea](https://github.com/MattIPv4/pet-panda/commit/6663d2ea3b150b9a3068abc57147d59da9256d1d) · 2021 年 10 月 31 日 | [npm 2.1.1](https://registry.npmjs.org/pet-panda/2.1.1) · 2021 年 10 月 31 日 | [Apache-2.0](https://github.com/MattIPv4/pet-panda/blob/6663d2ea3b150b9a3068abc57147d59da9256d1d/LICENSE) |
| [22 pixel-pet](#22-pixel-pet) | TS 网页组件 | 3 | 2,493 | [2026 年 12 月 19 日](https://api.github.com/repos/luantaoliu/pixel-pet) | [4248bb06](https://github.com/luantaoliu/pixel-pet/commit/4248bb06b70d059772db6d17cbc3b74c1f7a0ea1) · 2026 年 12 月 14 日 | [npm 0.1.7](https://registry.npmjs.org/pixel-pet/0.1.7) · 2026 年 12 月 14 日 | [MIT](https://github.com/luantaoliu/pixel-pet/blob/4248bb06b70d059772db6d17cbc3b74c1f7a0ea1/LICENSE) |
| [23 BoopFace](#23-boopface) | JS 组件／C++ 库 | 269 | 8,482 | [2026 年 12 月 19 日](https://api.github.com/repos/CX-ArtLab/BoopFace) | [704a574d](https://github.com/CX-ArtLab/BoopFace/commit/704a574d3699deea4c3c3f066112d17c432a00d7) · 2026 年 12 月 15 日 | [v0.10.3](https://github.com/CX-ArtLab/BoopFace/releases/tag/v0.10.3) · 2026 年 12 月 15 日 | [MIT](https://github.com/CX-ArtLab/BoopFace/blob/704a574d3699deea4c3c3f066112d17c432a00d7/LICENSE) |
| [24 RoboEyes](#24-roboeyes) | Arduino C++ 库 | 1,007 | 72 | [2026 年 12 月 17 日](https://api.github.com/repos/FluxGarage/RoboEyes) | [0cacfa83](https://github.com/FluxGarage/RoboEyes/commit/0cacfa83e748b2ddd1a14891f55133bd866900ce) · 2026 年 11 月 17 日 | [v1.1.2](https://github.com/FluxGarage/RoboEyes/releases/tag/v1.1.2) · 2026 年 01 月 19 日 | [GPL-3.0](https://github.com/FluxGarage/RoboEyes/blob/0cacfa83e748b2ddd1a14891f55133bd866900ce/LICENSE.txt) |
| [25 AIRI](#25-airi) | TS 虚拟角色框架 | 52,462 | 657,042 | [2026 年 12 月 19 日](https://api.github.com/repos/moeru-ai/airi) | [59f0d408](https://github.com/moeru-ai/airi/commit/59f0d40895c02357f71f2c5361e59485204b1fc8) · 2026 年 12 月 19 日 | [v0.16.2](https://github.com/moeru-ai/airi/releases/tag/v0.16.2) · 2026 年 12 月 15 日 | [MIT](https://github.com/moeru-ai/airi/blob/59f0d40895c02357f71f2c5361e59485204b1fc8/LICENSE) |
| [26 Open-LLM-VTuber](#26-open-llm-vtuber) | Python 伴侣框架 | 15,345 | 46,740 | [2026 年 12 月 19 日](https://api.github.com/repos/Open-LLM-VTuber/Open-LLM-VTuber) | [992309c0](https://github.com/Open-LLM-VTuber/Open-LLM-VTuber/commit/992309c0aa19845960228f880013d4685fde93b5) · 2026 年 05 月 15 日 | [v1.2.1](https://github.com/Open-LLM-VTuber/Open-LLM-VTuber/releases/tag/v1.2.1) · 2025 年 08 月 26 日 | [MIT](https://github.com/Open-LLM-VTuber/Open-LLM-VTuber/blob/992309c0aa19845960228f880013d4685fde93b5/LICENSE)，示例模型另列 |
| [27 FUMI](#27-fumi) | ESP32-S3／Node.js | 22 | 6,604 | [2026 年 12 月 17 日](https://api.github.com/repos/imaaiagent/fumi) | [84e6d306](https://github.com/imaaiagent/fumi/commit/84e6d306e5a62a88f9bb2b64708a2f7b192fee12) · 2026 年 12 月 17 日 | [v0.1.1](https://github.com/imaaiagent/fumi/releases/tag/v0.1.1) · 2026 年 10 月 14 日 | [MIT 声明](https://github.com/imaaiagent/fumi/blob/84e6d306e5a62a88f9bb2b64708a2f7b192fee12/LICENSE)，见正文 |
| [28 AI Pets Firmware](#28-ai-pets-firmware) | ESP-IDF 固件 | 2 | 1,795 | [2026 年 12 月 18 日](https://api.github.com/repos/veiovi/aipets-firmware) | [d958b439](https://github.com/veiovi/aipets-firmware/commit/d958b43933e02446bbc724969a90b4f43e192429) · 2026 年 11 月 13 日 | [v0.1.0](https://github.com/veiovi/aipets-firmware/releases/tag/v0.1.0) · 2026 年 10 月 05 日 | [Apache-2.0](https://github.com/veiovi/aipets-firmware/blob/d958b43933e02446bbc724969a90b4f43e192429/LICENSE)，仅固件 |
| [29 virtual_pet](#29-virtual_pet) | ESP-IDF／Python | 1 | 12,806 | [2026 年 09 月 30 日](https://api.github.com/repos/Kz0514/virtual_pet) | [3e79fbc4](https://github.com/Kz0514/virtual_pet/commit/3e79fbc435ed97cc3a55dd2b3b23650935e74524) · 2026 年 09 月 30 日 | [未列 Release](https://github.com/Kz0514/virtual_pet/releases) | [Apache-2.0](https://github.com/Kz0514/virtual_pet/blob/3e79fbc435ed97cc3a55dd2b3b23650935e74524/LICENSE)，素材另列 |
| [30 Dosidicus](#30-dosidicus) | Python／Qt 模拟器 | 345 | 98,246 | [2026 年 12 月 18 日](https://api.github.com/repos/ViciousSquid/Dosidicus) | [aaa22ace](https://github.com/ViciousSquid/Dosidicus/commit/aaa22acea23336fe4a18b779bf0cf266d8c78c2e) · 2026 年 12 月 17 日 | [v3.5.0](https://github.com/ViciousSquid/Dosidicus/releases/tag/v3.5.0) · 2026 年 11 月 11 日 | [GPL-2.0](https://github.com/ViciousSquid/Dosidicus/blob/aaa22acea23336fe4a18b779bf0cf266d8c78c2e/LICENSE) |

### 下载大小与优缺点

比较部署成本时先看下载项的类型。例如 tama96 的 Linux 终端压缩包约 602 KB，桌面 DEB 约 5.34 MB，两者都不能直接代表 32 位 ARM 设备的安装量。点击下载项可查对应的版本或源码快照。

| 项目 | 代表性下载与大小 | 优点 | 缺点与复用限制 |
| --- | --- | --- | --- |
| [01 libvpet](#01-libvpet) | [wheel 3.37 KiB](https://pypi.org/project/libvpet/0.2.0/) | 只依赖标准库，喂食、玩耍和睡眠各自有冷却时间 | 增龄靠调用方，冷却期仍写盘，损坏存档处理需改造 |
| [02 pymagotchi](#02-pymagotchi) | [wheel 32.14 KiB](https://pypi.org/project/pymagotchi/1.1.0/) | 三项需求随时间变化，可调节衰减周期并选择不死模式 | 逐次取整会丢失余数，查询频率可能影响数值 |
| [03 petmagotchi](#03-petmagotchi) | [wheel 32.55 KiB](https://pypi.org/project/petmagotchi/0.1.4/) | 猫狗各有偏好，玩具、出行、饮食和清洁可组合 | 漏报 Pillow 依赖，pickle 存档不适合接收外来数据 |
| [04 tamagotchi](#04-tamagotchi) | [wheel 160.48 KiB](https://pypi.org/project/tamagotchi/0.1.2/) | 能将图像转成字符画，基础互动容易理解 | 启动依赖 Tk 窗口，未见持续衰减和成长分支 |
| [05 hyligotchi-js](#05-hyligotchi-js) | [npm tgz 12.28 MiB](https://registry.npmjs.org/hyligotchi-js/1.2.5) | 迷你与完整界面可切换，React 宿主能收到状态变化 | 文档包名和发行名不一致，外部恢复与授权待核 |
| [06 lilgotchi](#06-lilgotchi) | [npm tgz 1.41 MiB](https://registry.npmjs.org/lilgotchi/3.0.7) | 照料分支、小游戏、休假和备份齐全，可静态托管 | 各浏览器独立保存，两代角色图不在 MIT 许可内 |
| [07 Krepagotchi](#07-krepagotchi) | [标签源码 ZIP 32.25 MiB](https://github.com/danielbrendel/krepagotchi-game/releases/tag/v1.1) | 清洁与关爱会影响健康，季节和信件丰富长期体验 | 部署链路较长，信件依赖后端，离线行为待核 |
| [08 Companion](#08-companion) | [提交源码 ZIP 22.35 KiB](https://github.com/iamwillie/companion/tree/fbd93647346b0cd6d5cc20fb58adee81ad96437f) | 纯网页即可孵化，物种寿命和偏好可分别调整 | 跨设备不能自然续养，时间到达阈值就换形 |
| [09 tama96](#09-tama96) | [Linux x64 终端 602 KB、桌面 DEB 5.34 MB](https://github.com/siegerts/tama96/releases/tag/v0.1.15) | 共用 Rust 核心，照料与管教会影响不同的成长结果 | 逐分钟恢复可能漏扣，许可正文与 ARM 兼容性待核 |
| [10 Tamaguino](#10-tamaguino) | [提交源码 ZIP 6.68 MiB](https://github.com/alojzjakob/Tamaguino/tree/994cb7eace61b782ba9e2bde5ddb4b6846ee8830) | 三个按键就能串起照料、游戏和状态菜单 | 属性随循环次数变化，换平台后节奏可能漂移 |
| [11 TamaBouchi](#11-tamabouchi) | [提交源码 ZIP 939.93 KiB](https://github.com/benda95280/TamaBouchi/tree/23534bade58c57884afede711364bf05cb9f57b3) | 单色屏提供场景、深睡结算和网页虚拟按键 | 依赖板级驱动，深睡恢复不保证掉电后仍能补算 |
| [12 ESP32-TamaPetchi](#12-esp32-tamapetchi) | [标签源码 ZIP 760.82 KiB](https://github.com/CyberXcyborg/ESP32-TamaPetchi/releases/tag/v1.1.0) | 触屏和网页操作同一只宠物，动作与表情相互对应 | 初始化先等待联网，存档缺少关机补算基准 |
| [13 TamaFi](#13-tamafi) | [标签源码 ZIP 11.99 MiB](https://github.com/cifertech/TamaFi/releases/tag/v2.5.0) | 程序绘脸，六项属性、年龄与环境共同驱动行为 | 依赖定制硬件和环境输入，迁移时要重设感知来源 |
| [14 TamaLIB](#14-tamalib) | [提交源码 ZIP 32.28 KiB](https://github.com/jcrona/tamalib/tree/daff0223dfb05cbdc50c062bb5819b63d8d3cb37) | C 核心与硬件抽象层分离，可单步推进 | 需要兼容程序，缺少直接操作养成规则的接口 |
| [15 TamaTool](#15-tamatool) | [Linux ZIP 1.31 MB](https://github.com/jcrona/tamatool/releases/tag/v1.0) | 能保存和恢复模拟状态，便于桌面观察 | 需要独立程序数据和 SDL2 图形环境，接入成本高 |
| [16 ArduinoGotchi](#16-arduinogotchi) | [提交源码 ZIP 702.18 KiB](https://github.com/GaryZ88/ArduinoGotchi/tree/900b4192c450cb692b91690aea7658d4016d563d) | 展示低内存设备上的显示降频与定期存档 | 针对 UNO 定制，检查点之间的进度可能丢失 |
| [17 VPet](#17-vpet) | [NuGet 包 154.33 KiB](https://www.nuget.org/packages/VPet-Simulator.Core) | 存档、道具、分层动画和插件各有接口，可嵌入 WPF | Windows 依赖较强，自带动画和图库另有授权条件 |
| [18 DyberPet](#18-dyberpet) | [Windows 完整 ZIP 132 MB](https://github.com/ChaozhongLiu/DyberPet/releases/tag/v0.11.5) | 角色和动作可以用 JSON 配置，基础玩法能独立于 AI | 依赖 PySide6，部分大模型功能无法从公开源码重建 |
| [19 VS Code Pets](#19-vs-code-pets) | [VSIX 扩展 13.4 MB](https://github.com/tonybaloney/vscode-pets/releases/tag/1.37.0) | 支持多宠同屏、抛球互动和名单迁移 | 依赖编辑器宿主，名单不能证明完整养成状态可迁移 |
| [20 oneko.js](#20-onekojs) | [提交源码 ZIP 11.71 KiB](https://github.com/adryd325/oneko.js/tree/d41f4e5101a0d8aacb6f0f26847ce3c235383a14) | 脚本与图集简单，可关闭动态效果、恢复位置 | 依赖鼠标移动，没有持续养成机制 |
| [21 pet-panda](#21-pet-panda) | [npm tgz 18.71 KiB](https://registry.npmjs.org/pet-panda/2.1.1) | 指定容器即可生成熊猫与竹林，可调整场景比例 | 公开控制项偏向布景，缺少明确的养成和存档接口 |
| [22 pixel-pet](#22-pixel-pet) | [npm tgz 131.25 KiB](https://registry.npmjs.org/pixel-pet/0.1.7) | 行为受需求和亲密度影响，原生网页可控制和销毁实例 | 组件自主更新状态，设备共养时要避免重复计量 |
| [23 BoopFace](#23-boopface) | [npm tgz 691.75 KiB](https://registry.npmjs.org/boopface/0.10.3) | 表情名称可跨端复用，网页和嵌入式都有实现 | 两个渲染器功能不同，嵌入式版只绘眼部且仍在实验 |
| [24 RoboEyes](#24-roboeyes) | [标签源码 ZIP 40.07 KiB](https://github.com/FluxGarage/RoboEyes/releases/tag/v1.1.2) | 少量几何参数就能表达情绪和视线，支持限帧 | 依赖 Arduino 与 GFX，不提供身体动画或养成规则 |
| [25 AIRI](#25-airi) | [Linux amd64 DEB 491 MB、ARM64 DEB 478 MB](https://github.com/moeru-ai/airi/releases/tag/v0.16.2) | 浏览器和桌面均可接入语音、Live2D 与 VRM | 纯浏览器推理和长期记忆仍需验证，图形与模型有额外成本 |
| [26 Open-LLM-VTuber](#26-open-llm-vtuber) | [中文 ZIP 226 MB](https://github.com/Open-LLM-VTuber/Open-LLM-VTuber/releases/tag/v1.2.1) | 电脑可组合本地识别、对话与合成，支持语音打断 | 依赖清单排除 Python 3.13，示例模型另有条款 |
| [27 FUMI](#27-fumi) | [标签源码 ZIP 5.92 MiB](https://github.com/imaaiagent/fumi/releases/tag/v0.1.1) | 能把养成数值传给对话服务，并约束返回动作与表情 | 默认转写走云端，进程内的近期记录不能保证重启保留 |
| [28 AI Pets Firmware](#28-ai-pets-firmware) | [LCD 1.85B 完整固件 7.25 MB](https://github.com/veiovi/aipets-firmware/releases/tag/v0.1.0) | 故事、互动和动画包分工清楚，可改接自有服务 | 缺少可直接部署的后台，官方角色未随固件开放 |
| [29 virtual_pet](#29-virtual_pet) | [提交源码 ZIP 10.12 MiB](https://github.com/Kz0514/virtual_pet/tree/3e79fbc435ed97cc3a55dd2b3b23650935e74524) | 能用时段与历史偏好决定何时问候，支持日记 | 依赖数据库和外部服务，感知数据与角色授权均需审查 |
| [30 Dosidicus](#30-dosidicus) | [Linux x64 压缩包 83 MB](https://github.com/ViciousSquid/Dosidicus/releases/tag/v3.5.0) | 可回看行为学习的原因，能区分先天遗传与后天经验 | 桌面端需要 Qt 与 NumPy，无界面训练也要另测资源需求 |

**大小的来源与复核**

- **10 个包**取 PyPI、npm 或 NuGet 下载的实际字节数，按 1,024 B 等于 1 KiB、1,024 KiB 等于 1 MiB 换算，保留两位小数。BoopFace 取与网页 Release 同版本的 npm 包，VPet 取核心库。下表另列其中八个 Python 和 JavaScript 包的精确字节数与展开量。
- **12 个源码 ZIP**取 GitHub 自动生成的压缩快照，按归档字节数换算。其中 5 个按表中发布标签下载，7 个按固定提交下载。可在对应页面选择源码 ZIP 复核。压缩包可能只有源代码与资源，不包含构建环境、子模块内容或依赖。
- **8 个发布项目**按上游附件列表的显示值记录，保留页面的 KB、MB 单位与精度。桌面程序、终端程序、固件和扩展的范围不同。表中没有推算解压、模型权重、系统依赖和运行时内存。

### 可直接获取的发行包体量

下表按同一口径比较原评估抽查的四个 PyPI wheel 和四个 npm 压缩包。下载量取归档实际字节数，展开量为归档内普通文件逻辑长度之和。逐包核对 PyPI 的 SHA-256 或 npm 的 SHA-512 完整性记录。未执行安装脚本。其他项目没有纳入这组统一的单包比较。

| 项目 | 格式 | 下载量（B） | 展开量（B） | 直接依赖与运行条件 |
| --- | --- | ---: | ---: | --- |
| [01 libvpet](#01-libvpet) | wheel | 3,453 | 7,318 | 标准库，无外部运行依赖声明 |
| [02 pymagotchi](#02-pymagotchi) | wheel | 32,915 | 93,792 | 标准库，测试依赖单列 |
| [03 petmagotchi](#03-petmagotchi) | wheel | 33,333 | 98,984 | 元数据无必需包，模块导入 Pillow |
| [04 tamagotchi](#04-tamagotchi) | wheel | 164,335 | 193,048 | 声明 NumPy、Pillow，另需 Tk 窗口 |
| [05 hyligotchi-js](#05-hyligotchi-js) | tgz | 12,881,315 | 19,848,185 | ajv，宿主提供 React 与 React DOM 18 或 19 |
| [06 lilgotchi](#06-lilgotchi) | tgz | 1,474,041 | 2,036,045 | 浏览器，全套静态资源同目录部署 |
| [21 pet-panda](#21-pet-panda) | tgz | 19,154 | 42,709 | random-weighted-choice，浏览器 DOM |
| [22 pixel-pet](#22-pixel-pet) | tgz | 134,395 | 438,758 | 原生 JS 可用，Vue、React 为可选宿主 |

这组数字适合估算随包资源的量级。以 hyligotchi-js 为例，归档同时含多种模块格式、源码映射和图像，浏览器首屏用量需按实际请求计算。libvpet 的小体积也不包含解释器、文件系统和显示层。没有设备安装前后基线，不能由此推算净增量、内存、CPU 或帧率。

**复核方法**　从总表中的版本链接进入 PyPI 的下载文件页或 npm 的版本元数据，选取 wheel 或 `dist.tarball`。校验归档后，分别累加 ZIP 的 `file_size` 和 tar 普通文件的 `size`，再对照 wheel 的 `METADATA`、npm 的 `package.json` 与实际导入语句。npm 的四个归档展开量均与 `dist.unpackedSize` 一致。

## 03 宠物养成库与组件

Python 的四个包分别体现了动作冷却、时间衰减、偏好与物品、图像交互。选择时先问宿主能否自己控制时间和存档。界面每秒读取十次状态时，宠物应和每分钟读取一次时老得一样快。

### 01 libvpet

> **JSON 存档与照料冷却**　[2 Star · 仓库 3 KB](https://api.github.com/repos/sctech-tr/libvpet) · 推送 2024 年 11 月 25 日 · [提交 746720fc](https://github.com/sctech-tr/libvpet/commit/746720fc1c77966fc2f1382ac516433263148d88) 2024 年 11 月 25 日
>
> [PyPI 0.2.0](https://pypi.org/project/libvpet/0.2.0/) · 2024 年 11 月 25 日 · wheel 3.37 KiB

**最小的文件型原型。** [PyPI 发行包](https://pypi.org/project/libvpet/0.2.0/) 的 `VirtualPet` 接受存档路径和可选名称。它保存饥饿、快乐、健康、年龄及三种动作时间，用饥饿和快乐等数值判断情绪。照料动作各有冷却，喂食 2 小时、玩耍 1 小时、睡眠 8 小时。没有外部图形依赖。

[实现](https://github.com/sctech-tr/libvpet/blob/746720fc1c77966fc2f1382ac516433263148d88/libvpet/libvpet.py)中的 `age_pet()` 每调用一次增加一天年龄。上次喂食时间决定能否再喂，不会主动替宿主补足离开的天数。创建时三个时间也都初始化为当前时刻，新宠物可能暂时无法响应首次照料。即使仍处于冷却期，动作函数也会写文件。

**复用建议**　适合研究最小字段集。接入前要处理损坏存档与首次创建的区分、写入原子性和标准输出中的宠物名字。仓库有 MIT 正文，抽查的 wheel 没有独立 LICENSE 文件，分发时需保留相应声明。

### 02 pymagotchi

> **按时间更新三项需求**　PyPI 登记的仓库返回 404，仓库更新、提交、Star 和仓库大小均未知。
>
> [PyPI 1.1.0](https://pypi.org/project/pymagotchi/1.1.0/) · 2024 年 11 月 04 日 · wheel 32.14 KiB

**观察按时间扣减的好样本。** [1.1.0 发行包](https://pypi.org/project/pymagotchi/1.1.0/) 中的 `pymagotchi/pet.py` 把食物、睡眠、快乐三项汇总为健康值，支持不死模式和字符画。命令行以健康归零作为结束条件。实际对象入口为 `pymagotchi.pet.Pet`，同模块也有独立的 `new_pet()`，发行包顶层没有按介绍示例重新导出这个类。

**决定适配性的细节**　`update_stats()` 每次重置计时起点，再用整数秒差除以每点耗时。以自定义周期 10 分钟、上限 100 点为例，每点需要 6 秒。若连续六次都恰好间隔 1 秒，六次相除取整均为零，一次等待 6 秒却会扣一点。这是对发行代码的推算。做实时界面应保留未消耗的时间余数，并分开查询与更新。未见可直接接管的跨进程存档机制。

### 03 petmagotchi

> **猫狗偏好、出行与清洁**　PyPI 登记的仓库返回 404，仓库更新、提交、Star 和仓库大小均未知。
>
> [PyPI 0.1.4](https://pypi.org/project/petmagotchi/0.1.4/) · 2023 年 11 月 08 日 · wheel 32.55 KiB

**适合比较宠物偏好与行动代价。** [0.1.4 发行包](https://pypi.org/project/petmagotchi/0.1.4/) 中 `petmagotchi/pet.py` 提供猫、狗两类宠物，区分饮食、饮水、卫生、心情和体力，还包含喜好玩具、饮品以及有冷却和属性代价的出行。状态按经过时间更新，调用 `get_status()` 也会改变数值和计时起点。

**移植代价**　模块顶层导入 `PIL.Image`，包元数据仅列出开发测试依赖。单看安装清单会遗漏 Pillow。保存与恢复使用 Python pickle，不能把网页上传的文件直接交给此加载器，原因见 [Python 对不可信反序列化的警告](https://docs.python.org/3/library/pickle.html)。需要跨设备存档时，建议借鉴物品和偏好表，用带版本的结构化字段交换。

### 04 tamagotchi

> **文字宠物与图片转字符**　PyPI 登记的仓库返回 404，仓库更新、提交、Star 和仓库大小均未知。
>
> [PyPI 0.1.2](https://pypi.org/project/tamagotchi/0.1.2/) · 2024 年 11 月 04 日 · wheel 160.48 KiB

**名称最接近，功能集中在展示。** [PyPI 的 tamagotchi 0.1.2](https://pypi.org/project/tamagotchi/0.1.2/) 提供字符画、背景色、食物选择和轻拍反馈。`tamagotchi/tamagotchi.py` 的 `Tamagotchi.run_game()` 创建 Tk 窗口并进入事件循环。发行包声明 NumPy 和 Pillow。

抽查的 `feed()` 记录所选食物并打印消息，`pat()` 输出反馈。未找到持续饥饿衰减、生命阶段或照料分支。可以参考如何把角色压缩为低分辨率图案。要在设备上展示，可在构建时处理自有图像，让触屏使用 SDK 精灵，省去 Tk 窗口和第二套事件循环。

### 05 hyligotchi-js

> **迷你窗口和状态回调**　[1 Star · 仓库 9,717 KB](https://api.github.com/repos/hyli-org/hyligotchi) · 推送 2025 年 07 月 02 日 · [提交 a27cda4c](https://github.com/hyli-org/hyligotchi/commit/a27cda4c81d3706467d1bfdb5a96181ac7964b85) 2025 年 07 月 02 日
>
> [npm 1.2.5](https://registry.npmjs.org/hyligotchi-js/1.2.5) · 2025 年 07 月 01 日 · npm tgz 12.28 MiB

**适合现有 React 页面里的折叠宠物。** [npm 登记的版本和依赖](https://registry.npmjs.org/hyligotchi-js/1.2.5) 与[包说明](https://registry.npmjs.org/hyligotchi-js)列出迷你及展开视图、可配置教程、可替换背景和 `onStateChange` 回调，可观察饥饿、快乐和清理需求。回调能通知宿主，外部存档能否完整还原仍需单独验证。

**接入前的两个问题**　包元数据登记为 `hyligotchi-js`，说明中的安装及导入示例却写作 `hyligotchi`。[所指仓库](https://github.com/hyli-org/hyligotchi)是一个含多种组件的工程，不能据包名推断所有模块的许可。npm 声明 MIT，本次在发行归档和仓库根都未找到独立 LICENSE 正文。核对导出对象、图像来源和授权后再考虑复用。

### 06 lilgotchi

> **五个家族、照料分支与备份**　[1 Star · 仓库 16,074 KB](https://api.github.com/repos/TaylorOD/lilgotchi) · 推送 2026 年 11 月 13 日 · [提交 0bb0a985](https://github.com/TaylorOD/lilgotchi/commit/0bb0a985184723f027d2eb9c3039200bf935506b) 2026 年 11 月 13 日
>
> [npm 3.0.7](https://registry.npmjs.org/lilgotchi/3.0.7) · 2026 年 11 月 13 日 · npm tgz 1.41 MiB

**浏览器独立养成的首选验证对象。** [项目说明](https://github.com/TaylorOD/lilgotchi/blob/0bb0a985184723f027d2eb9c3039200bf935506b/README.md)提供五个家族、各自的成长路线和独立进度。玩家可以在菜单里喂养、清理、治疗、管教和玩八种小游戏。照料评价提供反馈，进化还受失误与管教影响。角色成长树见[家族说明](https://github.com/TaylorOD/lilgotchi/blob/0bb0a985184723f027d2eb9c3039200bf935506b/docs/characters.md)。

[照料与恢复规则](https://github.com/TaylorOD/lilgotchi/blob/0bb0a985184723f027d2eb9c3039200bf935506b/docs/care.md)区分关闭面板、暂停照料、停用某只宠物和真正离线。离开后最多补算 8 小时。支持本地备份及导入前预览，备份不含去世宠物的纪念历史。另一标签页占用存档时有重试提示，跨设备同步仍需另外设计。

**复用建议**　按[自托管说明](https://github.com/TaylorOD/lilgotchi/blob/0bb0a985184723f027d2eb9c3039200bf935506b/docs/install.md)保持静态文件相对位置，入口是 `embed.js`。代码使用 MIT。[第三方素材说明](https://github.com/TaylorOD/lilgotchi/blob/0bb0a985184723f027d2eb9c3039200bf935506b/pets/NOTICE.md)明确排除两代原作角色图像。用于新产品时优先评估规则和交互，自备授权清楚的角色、字体与声音。

## 04 Tamagotchi 类养成应用

三款应用回答了三个不同问题。Krepagotchi 把环境状况转为健康后果，Companion 用寿命比例推动换形，tama96 让过去的照料行为决定成长分支。选择玩法时，先明确希望玩家改变的是当下心情、成长速度，还是最终形态。

### 07 Krepagotchi

> **疾病、治疗与环境反馈**　[51 Star · 仓库 62,913 KB](https://api.github.com/repos/danielbrendel/krepagotchi-game) · 推送 2026 年 11 月 05 日 · [提交 0b4ff903](https://github.com/danielbrendel/krepagotchi-game/commit/0b4ff903bd2b64e0db430bd9cea8c3bc3a145039) 2026 年 12 月 03 日
>
> [v1.1](https://github.com/danielbrendel/krepagotchi-game/releases/tag/v1.1) · 2026 年 10 月 30 日 · 标签源码 ZIP 32.25 MiB

**适合研究如何让玩家看懂照料后果。** [玩法与部署说明](https://github.com/danielbrendel/krepagotchi-game/blob/0b4ff903bd2b64e0db430bd9cea8c3bc3a145039/README.md)把饥饿、缺少关爱、住处脏乱和健康下降联系起来。玩家能清洁、治疗、抚摸或参加球类与泡泡小游戏。健康归零后显示生平信息并可重新开始，天气、季节与生日提供长期反馈。

网页使用 Phaser，上游给出 Docker 或 PHP、MySQL 开发部署方案，并可构建 HTML5 与桌面版本。信件功能可配置后端。比较时应分别计算游戏资源、构建工具和在线信件服务成本。推荐参考反馈与重开流程，现有资料不足以确认所有构建的离线计时一致。

### 08 Companion

> **按物种计算寿命与外观**　[0 Star · 仓库 141 KB](https://api.github.com/repos/iamwillie/companion) · 推送 2026 年 08 月 26 日 · [提交 fbd93647](https://github.com/iamwillie/companion/commit/fbd93647346b0cd6d5cc20fb58adee81ad96437f) 2026 年 08 月 26 日
>
> 未列 Release，使用上表所列提交 · 提交源码 ZIP 22.35 KiB

**适合短周期验证多物种养成。** [项目说明](https://github.com/iamwillie/companion/blob/fbd93647346b0cd6d5cc20fb58adee81ad96437f/README.md)列出五个物种，各有偏好、寿命和属性变化速率。数据放在浏览器本地，图像使用 SVG。仓库快照的入口为 [index.html](https://github.com/iamwillie/companion/blob/fbd93647346b0cd6d5cc20fb58adee81ad96437f/index.html)，与说明中的示例文件名有差异。

[生命周期实现](https://github.com/iamwillie/companion/blob/fbd93647346b0cd6d5cc20fb58adee81ad96437f/index.html#L1223-L1255)按年龄占物种寿命的比例切换幼年、少年、成年、老年，成年门槛为 45%。对寿命 30 天的宠物，按此规则约 13.5 天成年。选择不同物种会改变节奏。相同物种下，当前换形条件看年龄，不能据此推断喂养路线可以改变成年品种。

[离线结算](https://github.com/iamwillie/companion/blob/fbd93647346b0cd6d5cc20fb58adee81ad96437f/index.html#L1313-L1340)分别处理年龄与需求，两者的补算上限不同。适合低依赖网页原型。若要触屏和网页共养，应把存档及时间推进从单页抽离，否则更换浏览器后无法自然接续。

### 09 tama96

> **照料失误、作息、共享存档**　[32 Star · 仓库 11,121 KB](https://api.github.com/repos/siegerts/tama96) · 推送 2026 年 11 月 19 日 · [提交 30ae3306](https://github.com/siegerts/tama96/commit/30ae3306016b05f0407d6ca4c725c9d62c64e6e5) 2026 年 11 月 19 日
>
> [v0.1.15](https://github.com/siegerts/tama96/releases/tag/v0.1.15) · 2026 年 11 月 19 日 · Linux x64 终端 602 KB、桌面 DEB 5.34 MB

**研究照料分支和多入口共养的优先对象。** [玩法与架构](https://github.com/siegerts/tama96/blob/30ae3306016b05f0407d6ca4c725c9d62c64e6e5/README.md)将喂食、零食、游戏、清洁、用药、管教与关灯放在同一个生命周期中。饥饿或快乐归零会触发限时照料，错过时机和管教失误影响后续形态。睡眠、醒来增龄、疾病、死亡和重新孵化形成跨天循环。

[共享核心](https://github.com/siegerts/tama96/blob/30ae3306016b05f0407d6ca4c725c9d62c64e6e5/tama-core/src/lib.rs)独立组织动作、状态、进化和持久化。桌面端和终端可共用 Rust 核心，进程锁约束谁能推进时间。模型上下文协议（MCP）把照料动作提供给外部智能体，宠物的数值规则仍由核心处理。这比让每个客户端各自维护一份时间线更容易保持一致。

**需要先验证的偏差**　[恢复代码](https://github.com/siegerts/tama96/blob/30ae3306016b05f0407d6ca4c725c9d62c64e6e5/tama-core/src/persistence.rs#L120-L146)逐分钟调用更新，死亡则提前停止。[心数扣减](https://github.com/siegerts/tama96/blob/30ae3306016b05f0407d6ca4c725c9d62c64e6e5/tama-core/src/engine.rs#L7-L29)按整段分钟数除以角色周期取整，而[每步结尾](https://github.com/siegerts/tama96/blob/30ae3306016b05f0407d6ca4c725c9d62c64e6e5/tama-core/src/engine.rs#L177-L231)又更新计时起点。对于[周期大于一分钟的角色](https://github.com/siegerts/tama96/blob/30ae3306016b05f0407d6ca4c725c9d62c64e6e5/tama-core/src/characters.rs#L25-L60)，这条路径存在漏扣风险。可用相同初态比较一次推进完整周期与逐分钟推进的结果。这里是静态发现，尚未运行复现。

README 末尾声明 MIT，所查根目录未见独立 LICENSE，[核心清单](https://github.com/siegerts/tama96/blob/30ae3306016b05f0407d6ca4c725c9d62c64e6e5/tama-core/Cargo.toml)也未列许可证字段。优先借鉴架构，直接分发核心前补齐授权依据。

## 05 嵌入式电子宠物

小屏项目的价值在于操作、反馈和省电策略。Arduino 的循环、微控制器深睡和设备断电对应三种时间条件。移植到 Linux 时，需要明确由谁记录退出时刻，以及再次打开后哪些事件允许补算。

### 10 Tamaguino

> **三键菜单、照料与游戏**　[224 Star · 仓库 6,999 KB](https://api.github.com/repos/alojzjakob/Tamaguino) · 推送 2024 年 04 月 08 日 · [提交 994cb7ea](https://github.com/alojzjakob/Tamaguino/commit/994cb7eace61b782ba9e2bde5ddb4b6846ee8830) 2024 年 04 月 08 日
>
> 未列 Release，使用上表所列提交 · 提交源码 ZIP 6.68 MiB

**三键输入的菜单样本。** [硬件与屏幕说明](https://alojzjakob.github.io/Tamaguino/)采用 Arduino、OLED 与三个按钮。仓库含多套板型，本次抽查[基础示例](https://github.com/alojzjakob/Tamaguino/blob/994cb7eace61b782ba9e2bde5ddb4b6846ee8830/Tamaguino/Tamaguino.ino#L347-L389)，其菜单涵盖饮食、小游戏、睡眠、清洁、就医、管教、状态及设置。一个小屏也能承载多层决策。

[主循环](https://github.com/alojzjakob/Tamaguino/blob/994cb7eace61b782ba9e2bde5ddb4b6846ee8830/Tamaguino/Tamaguino.ino#L454-L525)按每轮固定增减量更新年龄、饥饿和健康，睡眠时速率有变化，排泄物会影响健康。原样搬到不同帧率的主循环可能改变养成速度。可借鉴按钮分组，计时改用经过时长。其他板型的存档行为需要分开确认。

### 11 TamaBouchi

> **单色场景、深睡与唤醒**　[8 Star · 仓库 11,846 KB](https://api.github.com/repos/benda95280/TamaBouchi) · 推送 2026 年 12 月 19 日 · [提交 23534bad](https://github.com/benda95280/TamaBouchi/commit/23534bade58c57884afede711364bf05cb9f57b3) 2026 年 12 月 19 日
>
> 未列 Release，使用上表所列提交 · 提交源码 ZIP 939.93 KiB

**单色动画与休眠恢复样本。** [TamaBouchi](https://github.com/benda95280/TamaBouchi/blob/23534bade58c57884afede711364bf05cb9f57b3/readme.md)以 ESP32 WROOM、128 × 64 OLED、PlatformIO 和 EDGE 场景系统为基础。菜单、属性、剧情与小游戏分别占据场景。新版通过 WebSocket 把单色屏幕画面发送到网页，支持虚拟按键。与 ESP32-TamaPetchi 分别绘制两套界面的做法相比，屏幕镜像减少了界面重复开发，但移动端布局受原屏幕约束。

[启动逻辑](https://github.com/benda95280/TamaBouchi/blob/23534bade58c57884afede711364bf05cb9f57b3/src/Main.cpp#L343-L367)先载入游戏属性，再处理唤醒。[深睡控制器](https://github.com/benda95280/TamaBouchi/blob/23534bade58c57884afede711364bf05cb9f57b3/src/System/DeepSleepController.cpp#L42-L82)读取睡眠起止时间，限制异常跨度，再将有效分钟数交给游戏状态。它说明了深睡期间怎样恢复进度，但不能据此确认完全掉电后仍有可靠时钟。Linux 应用可参考恢复次序，设备电源管理仍交给宿主。

### 12 ESP32-TamaPetchi

> **触屏和网页操作同一只宠物**　[70 Star · 仓库 52,197 KB](https://api.github.com/repos/CyberXcyborg/ESP32-TamaPetchi) · 推送 2026 年 12 月 03 日 · [提交 9df0c22c](https://github.com/CyberXcyborg/ESP32-TamaPetchi/commit/9df0c22cbcaea4c93be27b2da25b6bb75e94c347) 2026 年 12 月 03 日
>
> [v1.1.0](https://github.com/CyberXcyborg/ESP32-TamaPetchi/releases/tag/v1.1.0) · 2026 年 12 月 03 日 · 标签源码 ZIP 760.82 KiB

**最接近触屏和网页共养需求的设备案例。** [ESP32-TamaPetchi](https://github.com/CyberXcyborg/ESP32-TamaPetchi/blob/9df0c22cbcaea4c93be27b2da25b6bb75e94c347/README.md)使用 240 × 320 触屏、RGB565 角色图和五项属性。触屏与网页都可以喂食、玩耍、清洁、睡觉、治疗。状态决定眼神、动作和生病等反馈。

[启动与更新](https://github.com/CyberXcyborg/ESP32-TamaPetchi/blob/9df0c22cbcaea4c93be27b2da25b6bb75e94c347/ESP32-TamaPetchi/ESP32-TamaPetchi.ino#L53-L105)先等待 Wi-Fi 配置或连接，随后读档并提供网页。运行时按约一分钟的间隔推进。[存档字段](https://github.com/CyberXcyborg/ESP32-TamaPetchi/blob/9df0c22cbcaea4c93be27b2da25b6bb75e94c347/ESP32-TamaPetchi/ESP32-TamaPetchi.ino#L521-L576)保存年龄、状态和属性，未见用于计算关机时长的墙上时钟时间戳。能恢复数值，不能据此保证关机期间持续成长。

**移植建议**　保留一只宠物、两套输入和统一动作的思路。触屏应能在无网时先工作，网页由认证服务转交操作，重试不得二次喂食。原固件依赖 ESP32 显示、触摸、网络和闪存库。角色图来自另一项目，图像授权单独核对。

### 13 TamaFi

> **环境感知、程序绘脸与成长**　[508 Star · 仓库 13,775 KB](https://api.github.com/repos/cifertech/TamaFi) · 推送 2026 年 11 月 08 日 · [提交 91aab7d4](https://github.com/cifertech/TamaFi/commit/91aab7d4a73bbd78e17b86d0a35ee92c7b070995) 2026 年 11 月 08 日
>
> [v2.5.0](https://github.com/cifertech/TamaFi/releases/tag/v2.5.0) · 2026 年 11 月 08 日 · 标签源码 ZIP 11.99 MiB

**从环境获得行为变化的样本。** [TamaFi 的设计](https://github.com/cifertech/TamaFi/blob/91aab7d4a73bbd78e17b86d0a35ee92c7b070995/README.md)包括饥饿、精力、快乐、健康、好奇和舒适六项属性，按年龄经历幼年到老年，年龄写入非易失存储。它通过程序绘制面部，按优先级安排动作、声音响应与宠物活动，另有 Windows 配套工具。

特色在于把外部信号转为宠物行为，代价是依赖 ESP32-S3 的传感器和无线环境。NanoKVM 可借鉴表情优先级，用已发生的本机操作或应用自身状态驱动反应。默认无需收集附近无线设备、麦克风声音或被控端内容。

## 06 Tamagotchi 模拟器

**是否必须兼容既有程序，是模拟路线的分界。** 前三章的养成规则可以独立设计。此处的库和工具需要兼容的程序数据才能表现相应玩法。软件、游戏 ROM、角色图案和商标分别核查。评估只涉及公开工程与接口，未获取或运行游戏 ROM。

### 14 TamaLIB

> **模拟处理器及外设**　[295 Star · 仓库 87 KB](https://api.github.com/repos/jcrona/tamalib) · 推送 2026 年 12 月 04 日 · [提交 daff0223](https://github.com/jcrona/tamalib/commit/daff0223dfb05cbdc50c062bb5819b63d8d3cb37) 2026 年 12 月 04 日
>
> 未列 Release，使用上表所列提交 · 提交源码 ZIP 32.28 KiB

**底层模拟库。** [TamaLIB](https://github.com/jcrona/tamalib/blob/daff0223dfb05cbdc50c062bb5819b63d8d3cb37/README.md)用 C 模拟初代设备所用的 E0C6S46/48 系列处理器。宿主用硬件抽象层（HAL）接入时钟、屏幕、按键和声音。[公开头文件](https://github.com/jcrona/tamalib/blob/daff0223dfb05cbdc50c062bb5819b63d8d3cb37/tamalib.h)提供初始化、主循环及单步运行能力。它没有直接代表喂食、疾病或进化的业务接口。

窄位宽数据打包能降低所模拟内存的缓冲区占用。上游所述约 550 B 仅涉及这一缓冲区，未包括处理器状态、显示、程序数据与宿主。适合有授权程序兼容需求的专门研究。自定义照料规则时，自主定义状态和动作会更直接。

### 15 TamaTool

> **桌面模拟与状态快照**　[212 Star · 仓库 27,825 KB](https://api.github.com/repos/jcrona/tamatool) · 推送 2026 年 12 月 04 日 · [提交 04747d89](https://github.com/jcrona/tamatool/commit/04747d89ceb9568e875372429918bdbf6db5aa76) 2026 年 12 月 04 日
>
> [v1.0](https://github.com/jcrona/tamatool/releases/tag/v1.0) · 2026 年 12 月 04 日 · Linux ZIP 1.31 MB

**桌面模拟与检查工具。** [TamaTool](https://github.com/jcrona/tamatool/blob/04747d89ceb9568e875372429918bdbf6db5aa76/README.md)把 TamaLIB 接到桌面显示与输入，提供单步观察、状态保存和恢复。构建涉及 SDL2、SDL2_image 与 libpng。上游说明明确指出需要另备兼容 ROM。

它的存档保存模拟机器当时的执行状态。想回答「为什么这次照料改变了成长分支」时，还要理解被模拟程序如何表示这些字段。适合在桌面检查模拟状态，直接嵌入 Python 触屏既要处理图形宿主差异，也缺少可直接读写的宠物业务模型。

### 16 ArduinoGotchi

> **资源受限的模拟器移植**　[262 Star · 仓库 711 KB](https://api.github.com/repos/GaryZ88/ArduinoGotchi) · 推送 2023 年 10 月 16 日 · [提交 900b4192](https://github.com/GaryZ88/ArduinoGotchi/commit/900b4192c450cb692b91690aea7658d4016d563d) 2022 年 03 月 25 日
>
> 未列 Release，使用上表所列提交 · 提交源码 ZIP 702.18 KiB

**单片机移植案例。** [ArduinoGotchi](https://github.com/GaryZ88/ArduinoGotchi/blob/900b4192c450cb692b91690aea7658d4016d563d/README.md)将基于 TamaLIB 的模拟核心适配到 Arduino UNO，面向 128 × 64 OLED，说明给出约每小时保存 EEPROM 状态的配置以减少写入。原游戏程序仍须独立提供。

可借鉴显示降频与存档频率分离。代价是最后一个保存点之后的进度可能丢失。NanoKVM 的持久化介质及操作要求不同，关键动作确认和低频检查点应分别考虑。三项模拟工程不作为原创养成玩法的首选依赖。

## 07 桌面与网页宠物

如果主要目标是陪伴，关键能力是动作能否响应用户、是否妨碍操作、界面关闭后能否停止运行。桌面框架擅长模组，浏览器组件容易嵌入。两类项目都未必提供从出生到死亡的完整养成规则。

### 17 VPet

> **动画分层、投喂与模组**　[7,387 Star · 仓库 1,627,392 KB](https://api.github.com/repos/LorisYounger/VPet) · 推送 2026 年 12 月 18 日 · [提交 7ededb13](https://github.com/LorisYounger/VPet/commit/7ededb13c53f2f9a609bcdd2329eac21a84c410a) 2026 年 12 月 18 日
>
> [NuGet 1.1.0 修订 72](https://www.nuget.org/packages/VPet-Simulator.Core) · 2026 年 10 月 21 日 · NuGet 包 154.33 KiB

**适合 Windows 桌宠和模组生态。** [VPet 的组件划分](https://github.com/LorisYounger/VPet/blob/7ededb13c53f2f9a609bcdd2329eac21a84c410a/README.md?plain=1#L73-L115)将游戏数据、存档、食品接口、图像加载与动画播放分开，支持 PNG 帧和多层投喂动画。项目通过 [NuGet 发布 VPet-Simulator.Core](https://www.nuget.org/packages/VPet-Simulator.Core)，可查到 2026-10 发布的 1.1.0 系列修订版 72。只查 GitHub Releases 会漏掉这个渠道。

[工程清单](https://github.com/LorisYounger/VPet/blob/7ededb13c53f2f9a609bcdd2329eac21a84c410a/VPet-Simulator.Core/VPet-Simulator.Core.csproj)面向 .NET 8 的 Windows 目标，涉及 WPF 组件。可复用的工程思想是按动作与状态检索动画，避免每个动作都硬编码到绘制函数。软件为 Apache-2.0，自带动画、图片和照片图库各有条件，详见[动画与图片授权](https://github.com/LorisYounger/VPet/blob/7ededb13c53f2f9a609bcdd2329eac21a84c410a/README.md?plain=1#L134-L164)。

### 18 DyberPet

> **可配置角色、任务与道具**　[1,037 Star · 仓库 122,277 KB](https://api.github.com/repos/ChaozhongLiu/DyberPet) · 推送 2026 年 10 月 16 日 · [提交 20e2ff33](https://github.com/ChaozhongLiu/DyberPet/commit/20e2ff3366f8d6785a517bb8a7f0dc3f5a9b0a10) 2026 年 10 月 16 日
>
> [v0.11.5](https://github.com/ChaozhongLiu/DyberPet/releases/tag/v0.11.5) · 2026 年 10 月 16 日 · Windows 完整 ZIP 132 MB

**适合研究可配置的桌面养成。** [DyberPet](https://github.com/ChaozhongLiu/DyberPet/blob/20e2ff3366f8d6785a517bb8a7f0dc3f5a9b0a10/README.md)将互动、任务、商店、物品、声音和迷你宠物结合，支持用 JSON 描述模组。[模组开发说明](https://github.com/ChaozhongLiu/DyberPet/blob/20e2ff3366f8d6785a517bb8a7f0dc3f5a9b0a10/docs/art_dev.md?plain=1#L238-L262)给出了饱食度与动作权重的关系，例如同一个活跃动作在正常饱食度下权重可降为四分之一。日常桌宠功能可以在不开启大模型的情况下使用。

[项目状态与运行说明](https://github.com/ChaozhongLiu/DyberPet/blob/20e2ff3366f8d6785a517bb8a7f0dc3f5a9b0a10/README.md?plain=1#L45-L96)把 Windows 打包版和部分平台的源码可用范围分开，注明大模型相关能力尚未完全公开。应按可见源码评价可复用范围。PySide6 及桌面窗口体系与设备帧缓冲不同，建议研究数据组织、模组约定和互动反馈。

### 19 VS Code Pets

> **多宠同屏、抛球与名单**　[4,218 Star · 仓库 47,463 KB](https://api.github.com/repos/tonybaloney/vscode-pets) · 推送 2026 年 12 月 08 日 · [提交 c9ed4f73](https://github.com/tonybaloney/vscode-pets/commit/c9ed4f736bda011f361e052e252b947928501d68) 2026 年 11 月 10 日
>
> [1.37.0](https://github.com/tonybaloney/vscode-pets/releases/tag/1.37.0) · 2026 年 11 月 04 日 · VSIX 扩展 13.4 MB

**多只宠物同屏的交互参考。** [VS Code Pets](https://github.com/tonybaloney/vscode-pets/blob/c9ed4f736bda011f361e052e252b947928501d68/README.md)在编辑器中提供多物种、切换布景和抛球互动。[扩展命令清单](https://github.com/tonybaloney/vscode-pets/blob/c9ed4f736bda011f361e052e252b947928501d68/package.json)包含创建、删除、导出和导入宠物名单。可借鉴如何让多只角色共享一个场景，且只在用户发起动作时集中响应。

名单导入不等于恢复每只宠物的年龄、疾病或离线事件。要移植到普通网页，需要替换编辑器命令和宿主通信。上游分列多位素材提供方，移植示例中的角色前应核实对应来源和授权。

### 20 oneko.js

> **跟随指针与待机**　[1,366 Star · 仓库 68 KB](https://api.github.com/repos/adryd325/oneko.js) · 推送 2026 年 12 月 02 日 · [提交 d41f4e51](https://github.com/adryd325/oneko.js/commit/d41f4e5101a0d8aacb6f0f26847ce3c235383a14) 2026 年 12 月 02 日
>
> 未列 Release，使用上表所列提交 · 提交源码 ZIP 11.71 KiB

**目标仅为鼠标跟随时的简洁选择。** [oneko.js](https://github.com/adryd325/oneko.js/blob/d41f4e5101a0d8aacb6f0f26847ce3c235383a14/README.md)由脚本和精灵图构成，可替换图集。[脚本](https://github.com/adryd325/oneko.js/blob/d41f4e5101a0d8aacb6f0f26847ce3c235383a14/oneko.js)读取减少动态效果偏好，监听鼠标移动，使用帧序列展示追逐、闲置与抓挠，也有保存位置的逻辑。

适合桌面网页的装饰性陪伴。保存位置不会产生饥饿、成长或长期照料。手机和设备触屏没有持续悬停指针，需另设计点按或自主游走，尤其不能把跟随手势占满左右退出区。

### 21 pet-panda

> **容器内的熊猫与竹林**　[9 Star · 仓库 167 KB](https://api.github.com/repos/MattIPv4/pet-panda) · 推送 2021 年 10 月 31 日 · [提交 6663d2ea](https://github.com/MattIPv4/pet-panda/commit/6663d2ea3b150b9a3068abc57147d59da9256d1d) 2021 年 10 月 31 日
>
> [npm 2.1.1](https://registry.npmjs.org/pet-panda/2.1.1) · 2021 年 10 月 31 日 · npm tgz 18.71 KiB

**适合固定网页区域内的环境动画。** [pet-panda](https://github.com/MattIPv4/pet-panda/blob/6663d2ea3b150b9a3068abc57147d59da9256d1d/README.md)将熊猫放进指定容器，沿底部探索，竹子随时间生长。可调世界缩放、竹笋数量和高度，适合在已有布局中保留一块不遮挡按钮的区域。

[npm 清单](https://registry.npmjs.org/pet-panda/2.1.1)依赖加权随机选择组件。公开选项聚焦场景，未见可直接接管的喂养、生命阶段或存档接口。若产品需要外部事件控制角色表情，优先比较下一个项目或 BoopFace。

### 22 pixel-pet

> **需求驱动行为与道具**　[3 Star · 仓库 2,493 KB](https://api.github.com/repos/luantaoliu/pixel-pet) · 推送 2026 年 12 月 14 日 · [提交 4248bb06](https://github.com/luantaoliu/pixel-pet/commit/4248bb06b70d059772db6d17cbc3b74c1f7a0ea1) 2026 年 12 月 14 日
>
> [npm 0.1.7](https://registry.npmjs.org/pixel-pet/0.1.7) · 2026 年 12 月 14 日 · npm tgz 131.25 KiB

**现有网页增加互动宠物的首选。** [pixel-pet](https://github.com/luantaoliu/pixel-pet/blob/4248bb06b70d059772db6d17cbc3b74c1f7a0ea1/README.md)可用原生 JavaScript 接入，另有 Vue 与 React 入口。猫狗能在页面元素间移动、追逐道具和休息，需求、昼夜和重复互动影响动作选择。通过 `petId` 可跨刷新保留位置、亲密度和精力。音效用 Web Audio 合成，可以关闭。

**可控性高于单纯跟随。** [控制接口](https://github.com/luantaoliu/pixel-pet/blob/4248bb06b70d059772db6d17cbc3b74c1f7a0ea1/README.md?plain=1#L113-L161)提供事件反应、减弱动效、读取状态和销毁实例。若设备已经决定宠物饥饿度，可将组件内的需求增长速度设为零，另测哪些行为仍由组件自行决定。要能从设备快照恢复所有画面，再考虑作为双端系统的网页层。

## 08 表情与动画组件

需要一个能对「饥饿」「等待」「互动成功」作出反应的角色时，表情库的接入成本往往低于整套游戏。两项都需要宿主提供宠物状态、动作规则和存档。

### 23 BoopFace

> **网页表情和嵌入式眼睛**　[269 Star · 仓库 8,482 KB](https://api.github.com/repos/CX-ArtLab/BoopFace) · 推送 2026 年 12 月 15 日 · [提交 704a574d](https://github.com/CX-ArtLab/BoopFace/commit/704a574d3699deea4c3c3f066112d17c432a00d7) 2026 年 12 月 15 日
>
> [v0.10.3](https://github.com/CX-ArtLab/BoopFace/releases/tag/v0.10.3) · 2026 年 12 月 15 日 · npm tgz 691.75 KiB

**适合把同一种情绪显示在网页和小屏。** [BoopFace Web](https://github.com/CX-ArtLab/BoopFace/blob/704a574d3699deea4c3c3f066112d17c432a00d7/README.md)提供原生 Web Component，用 SVG 和 JavaScript 表示空闲、等待、说话等状态，可播放一次性表情或持续等待。核心显示无需接入 AI 服务。对话事件适配器只是其中一种输入来源。

[Embedded 0.2.3](https://github.com/CX-ArtLab/BoopFace/blob/704a574d3699deea4c3c3f066112d17c432a00d7/embedded/README.md?plain=1#L68-L88)是实验性的独立 C++11 渲染器，接收宿主时钟和像素缓冲，绘制 41 种眼部动作。网页组件与此核心共享表情名称和设计，渲染代码不同。上游还有将该 C++ 核心编译到 WebAssembly 的模拟器，适合核对同一动作在两端的表现。

在 NanoKVM 上可先用同一套表情名称映射到 SDK 精灵和网页组件。确需两端共用几何插值时，再评估原生绑定、单色掩码转 RGB565 及浏览器 WASM 的代价。C++ 版不含网页的完整头部、拖拽与声音功能。

### 24 RoboEyes

> **参数化眼睛与眨眼动画**　[1,007 Star · 仓库 72 KB](https://api.github.com/repos/FluxGarage/RoboEyes) · 推送 2026 年 11 月 17 日 · [提交 0cacfa83](https://github.com/FluxGarage/RoboEyes/commit/0cacfa83e748b2ddd1a14891f55133bd866900ce) 2026 年 11 月 17 日
>
> [v1.1.2](https://github.com/FluxGarage/RoboEyes/releases/tag/v1.1.2) · 2026 年 01 月 19 日 · 标签源码 ZIP 40.07 KiB

**适合只画一双眼睛。** [RoboEyes](https://github.com/FluxGarage/RoboEyes/blob/0cacfa83e748b2ddd1a14891f55133bd866900ce/README.md)通过眼睛宽高、间距、圆角、视线和眨眼参数表达情绪，提供开心、困倦、生气、笑和疑惑等效果。可由主循环调用 `update()` 限制刷新，也可以由宿主控制绘制时机。

[库清单](https://github.com/FluxGarage/RoboEyes/blob/0cacfa83e748b2ddd1a14891f55133bd866900ce/library.properties)及示例基于 Arduino 与 Adafruit GFX。优点是动作由少量几何参数生成，缺点是与显示接口相关，完整宠物身体和动作编排需要额外实现。上游提示下一主版本正在调整内部结构。若复用，需锁定接口并核对 GPL 条件。

## 09 AI 陪伴与智能宠物

本章把「能聊天」「会根据记忆主动互动」「从环境中学习」分开。语音识别（ASR）、对话模型、语音合成（TTS）可以分别部署。任何一段由远端处理，都需要重新评估断网体验和数据流向。

### 25 AIRI

> **网页与桌面、VRM 与 Live2D**　[52,462 Star · 仓库 657,042 KB](https://api.github.com/repos/moeru-ai/airi) · 推送 2026 年 12 月 19 日 · [提交 59f0d408](https://github.com/moeru-ai/airi/commit/59f0d40895c02357f71f2c5361e59485204b1fc8) 2026 年 12 月 19 日
>
> [v0.16.2](https://github.com/moeru-ai/airi/releases/tag/v0.16.2) · 2026 年 12 月 15 日 · Linux amd64 DEB 491 MB、ARM64 DEB 478 MB

**适合浏览器和桌面共用角色体验。** [AIRI](https://github.com/moeru-ai/airi/blob/59f0d40895c02357f71f2c5361e59485204b1fc8/README.md)面向可自托管的虚拟伴侣，支持浏览器音频、客户端语音识别、多种语音合成和模型服务。Live2D 与 VRM 路线都能表现视线、眨眼及待机动作。对需要可替换角色和语音提供方的项目有吸引力。

[项目进度清单](https://github.com/moeru-ai/airi/blob/59f0d40895c02357f71f2c5361e59485204b1fc8/README.md?plain=1#L262-L285)把浏览器数据库、长期记忆系统和浏览器内 WebGPU 推理分成独立条目。前者有实现，后两者在所查清单中尚未标为完成。不能仅凭支持浏览器就承诺全程本地离线。适合放在用户电脑或有图形能力的浏览器侧，另核查模型权重与角色文件许可。

### 26 Open-LLM-VTuber

> **本地语音链路、打断与视觉**　[15,345 Star · 仓库 46,740 KB](https://api.github.com/repos/Open-LLM-VTuber/Open-LLM-VTuber) · 推送 2026 年 05 月 15 日 · [提交 992309c0](https://github.com/Open-LLM-VTuber/Open-LLM-VTuber/commit/992309c0aa19845960228f880013d4685fde93b5) 2026 年 05 月 15 日
>
> [v1.2.1](https://github.com/Open-LLM-VTuber/Open-LLM-VTuber/releases/tag/v1.2.1) · 2025 年 08 月 26 日 · 中文 ZIP 226 MB

**已有电脑，想离线语音对话时优先验证。** [Open-LLM-VTuber](https://github.com/Open-LLM-VTuber/Open-LLM-VTuber/blob/992309c0aa19845960228f880013d4685fde93b5/README.md)支持本地模型组合、语音打断、Live2D 表情和可选视觉输入。可分别选择本地识别、语言模型和语音合成组件。上游指出会话记录可持久化，所查版本的长期记忆功能暂时移除。续接聊天记录和跨会话提炼偏好需分开验收。

[依赖清单](https://github.com/Open-LLM-VTuber/Open-LLM-VTuber/blob/992309c0aa19845960228f880013d4685fde93b5/pyproject.toml)要求 Python 至少 3.10 且低于 3.13，并列出 ONNX Runtime、NumPy 等依赖。这与本工程历史设备的 Python 3.13 环境直接冲突。建议部署在独立电脑上，离线测试时分别断开语音、文本和合成服务。代码许可另列 [Live2D 示例数据条款](https://github.com/Open-LLM-VTuber/Open-LLM-VTuber/blob/992309c0aa19845960228f880013d4685fde93b5/LICENSE-Live2D.md)。

### 27 FUMI

> **宠物状态、触摸与按键语音**　[22 Star · 仓库 6,604 KB](https://api.github.com/repos/imaaiagent/fumi) · 推送 2026 年 12 月 17 日 · [提交 84e6d306](https://github.com/imaaiagent/fumi/commit/84e6d306e5a62a88f9bb2b64708a2f7b192fee12) 2026 年 12 月 17 日
>
> [v0.1.1](https://github.com/imaaiagent/fumi/releases/tag/v0.1.1) · 2026 年 10 月 14 日 · 标签源码 ZIP 5.92 MiB

**适合把养成状态接到 AI 对话。** [FUMI](https://github.com/imaaiagent/fumi/blob/84e6d306e5a62a88f9bb2b64708a2f7b192fee12/README.md)将触摸、饥饿、体力、快乐、亲密度、成长和小游戏放在 ESP32-S3 体验中。[参考后端](https://github.com/imaaiagent/fumi/blob/84e6d306e5a62a88f9bb2b64708a2f7b192fee12/backend/package.json)要求 Node.js 20.6 及以上，能选择 Ollama 或远程文本模型。

[状态事件处理](https://github.com/imaaiagent/fumi/blob/84e6d306e5a62a88f9bb2b64708a2f7b192fee12/backend/server.mjs#L197-L223)允许模型返回短消息、动作和表情，再检查动作与表情是否在允许集合中。事件与语音的近期记录放在进程内，不能依赖其跨重启保留。[转写实现](https://github.com/imaaiagent/fumi/blob/84e6d306e5a62a88f9bb2b64708a2f7b192fee12/backend/server.mjs#L142-L185)默认使用 OpenAI，还含其他云端选项。仅切换到本地文本模型仍会留下语音外发路径。

**复用边界**　值得参考的是状态摘要和返回值约束。设备仍应校验哪些动作能发生，模型断开时保留本地照料。项目标为实验阶段，LICENSE 标题为 MIT，正文较常见的 MIT 模板短，分发前需按原文件复核。

### 28 AI Pets Firmware

> **语音、故事与动画包**　[2 Star · 仓库 1,795 KB](https://api.github.com/repos/veiovi/aipets-firmware) · 推送 2026 年 11 月 13 日 · [提交 d958b439](https://github.com/veiovi/aipets-firmware/commit/d958b43933e02446bbc724969a90b4f43e192429) 2026 年 11 月 13 日
>
> [v0.1.0](https://github.com/veiovi/aipets-firmware/releases/tag/v0.1.0) · 2026 年 10 月 05 日 · LCD 1.85B 完整固件 7.25 MB

**适合研究触摸语音终端和角色包。** [AI Pets Firmware](https://github.com/veiovi/aipets-firmware/blob/d958b43933e02446bbc724969a90b4f43e192429/README.md)支持按下讲话、长按互动、故事及动画包。源码所列布局一次安装一只宠物，动画包上限为 10,739,712 B。这个数字来自特定分区布局，不能当成平均包体或运行内存。源码与历史二进制的布局有差异。

[后端说明](https://github.com/veiovi/aipets-firmware/blob/d958b43933e02446bbc724969a90b4f43e192429/docs/backend.md)明确把识别、人格、记忆、语音和内容分发交给后端。仓库允许配置自有后端，未提供可直接部署的配套服务器。选择该路线需另计服务实现与运行成本。固件 Apache-2.0，另见[第三方资源](https://github.com/veiovi/aipets-firmware/blob/d958b43933e02446bbc724969a90b4f43e192429/THIRD_PARTY_NOTICES.md)与[名称和角色限制](https://github.com/veiovi/aipets-firmware/blob/d958b43933e02446bbc724969a90b4f43e192429/TRADEMARKS.md)。

### 29 virtual_pet

> **主动关怀、偏好摘要与日记**　[1 Star · 仓库 12,806 KB](https://api.github.com/repos/Kz0514/virtual_pet) · 推送 2026 年 09 月 30 日 · [提交 3e79fbc4](https://github.com/Kz0514/virtual_pet/commit/3e79fbc435ed97cc3a55dd2b3b23650935e74524) 2026 年 09 月 30 日
>
> 未列 Release，使用上表所列提交 · 提交源码 ZIP 10.12 MiB

**适合研究何时主动搭话。** [virtual_pet](https://github.com/Kz0514/virtual_pet/blob/3e79fbc435ed97cc3a55dd2b3b23650935e74524/README.md)结合历史互动、常用时段、环境和动作反馈生成问候、提醒或日记，说明中还包括对偏好的归纳。触摸、摇晃和传感器输入由 ESP32-S3 端处理，服务侧使用 FastAPI，涉及 PostgreSQL、Redis、语音模型和若干外部查询服务。

与纯聊天窗口相比，需要额外评估哪些数据用于决定触发时机、摘要保存在哪里，以及用户能否关闭和清除。建议只借鉴主动交互节奏，首次原型采用用户设置的安静时段与宠物自身事件。官方明确提醒修改、分发时处理 VPet 形象和动画授权。

### 30 Dosidicus

> **可观察的行为学习**　[345 Star · 仓库 98,246 KB](https://api.github.com/repos/ViciousSquid/Dosidicus) · 推送 2026 年 12 月 17 日 · [提交 aaa22ace](https://github.com/ViciousSquid/Dosidicus/commit/aaa22acea23336fe4a18b779bf0cf266d8c78c2e) 2026 年 12 月 17 日
>
> [v3.5.0](https://github.com/ViciousSquid/Dosidicus/releases/tag/v3.5.0) · 2026 年 11 月 11 日 · Linux x64 压缩包 83 MB

**适合做具有个体差异的学习型宠物。** [Dosidicus](https://github.com/ViciousSquid/Dosidicus/blob/aaa22acea23336fe4a18b779bf0cf266d8c78c2e/README.md)用可观察的神经网络连接照料、环境、行动和结果。玩家可以喂食、清洁、观察神经活动和回看成长轨迹。它提供无界面训练方式，[桌面依赖](https://github.com/ViciousSquid/Dosidicus/blob/aaa22acea23336fe4a18b779bf0cf266d8c78c2e/requirements.txt)包括 PyQt5 与 NumPy。这里的智能体现在学习行为上，不要求用户先配置对话大模型。

[配套工具](https://github.com/ViciousSquid/Dosidicus/blob/aaa22acea23336fe4a18b779bf0cf266d8c78c2e/extras/README.md?plain=1#L65-L77)支持以两份存档生成后代。默认繁殖模式从双亲的先天连接中取样并引入变异，后天学会或新生的连接不参与默认遗传。这个设计可以帮助区分遗传、后天记忆和普通升级换形。若要上小屏，可先让外部主机运行模拟，触屏展示少量可解释的行动原因。

## 10 专项能力对比

### 养成深度与玩家选择

以下列出有养成、照料或互动状态的代表。每行名称链接到逐项证据。模拟项目的玩法取决于兼容程序，纯表达组件没有独立的成长判定，均不填入此表。

| 项目 | 照料和反馈 | 成长与结果 | 影响长期体验的选择 |
| --- | --- | --- | --- |
| [01 libvpet](#01-libvpet) | 喂、玩、睡，数值与心情 | 由调用方增龄 | 调整动作间隔，分支需补充 |
| [02 pymagotchi](#02-pymagotchi) | 食物、睡眠、快乐影响健康 | 健康耗尽结束，支持不死模式 | 选择衰减时间，需核对更新时间粒度 |
| [03 petmagotchi](#03-petmagotchi) | 饮食、饮水、洗护、旅行 | 个体喜好，未确认进化树 | 选择玩具和目的地，承担资源代价 |
| [04 tamagotchi](#04-tamagotchi) | 喂食与轻拍反馈 | 未见连续成长 | 文字、图像和背景定制 |
| [05 hyligotchi-js](#05-hyligotchi-js) | 饥饿、快乐、清理与道具状态 | 未确认完整生命阶段 | 在迷你与完整视图之间切换 |
| [06 lilgotchi](#06-lilgotchi) | 进食、睡眠、清洁、疾病、管教 | 孵化、多路线进化、死亡与纪念 | 照料失误、管教与暂停方式 |
| [07 Krepagotchi](#07-krepagotchi) | 饮食、关爱、卫生与治疗 | 健康归零后重新开始 | 兼顾住处与宠物，游戏增加关爱 |
| [08 Companion](#08-companion) | 饱腹、快乐、体力、清洁 | 孵化到老年，按寿命比例进化 | 各物种偏好与寿命不同 |
| [09 tama96](#09-tama96) | 喂食、游戏、关灯、清理、用药 | 分支进化、死亡与再孵化 | 错过照料窗口与管教失误分开累计 |
| [10 Tamaguino](#10-tamaguino) | 饮食、睡眠、清洁、医疗、管教 | 年龄和死亡判定 | 在少量按键中安排日常照料 |
| [11 TamaBouchi](#11-tamabouchi) | 体力、饥饿、快乐、健康 | 积分对应年龄阶段 | 游戏积分与睡眠时长影响不同属性 |
| [12 ESP32-TamaPetchi](#12-esp32-tamapetchi) | 五项状态、五种动作、表情反馈 | 计龄、死亡、手动重置 | 同一只宠物可由两端照料 |
| [13 TamaFi](#13-tamafi) | 六项属性、休息、环境反馈 | 幼年、少年、成年、老年 | 环境变化参与活动选择 |
| [17 VPet](#17-vpet) | 喂食、道具、分层动作 | 提供游戏存档与扩展接口 | 模组决定额外玩法 |
| [18 DyberPet](#18-dyberpet) | 饱食度、好感、任务和商店 | 状态分级影响动作权重 | 物品、任务和角色模组 |
| [22 pixel-pet](#22-pixel-pet) | 饥饿、无聊、梳理与社交 | 亲密度积累，未确认世代更替 | 在恰当时机回应需求，重复动作收益下降 |
| [27 FUMI](#27-fumi) | 饥饿、精力、快乐、亲密度 | 上游列出成长，分支待查 | 本地交互与模型建议结合 |
| [30 Dosidicus](#30-dosidicus) | 喂食、清洁、环境学习 | 学习和繁殖，记录个体经历 | 先天特质与后天行为各有来源 |

**怎样判断养成深度**　可以给两只初态相同的宠物安排不同照料，然后比较同龄时的结果。Companion 的成年门槛取决于寿命比例。tama96 的[进化判定](https://github.com/siegerts/tama96/blob/30ae3306016b05f0407d6ca4c725c9d62c64e6e5/tama-core/src/evolution.rs#L18-L75)会在对应阶段分别检查照料与管教失误，阈值两侧可能出现不同结果。Dosidicus 还允许比较后代继承的先天连接。三者分别适合按时解锁、让日常选择改变结局、观察跨代差异。

### 多宠、道具与可重复玩法

| 想要的体验 | 已有证据较清楚的项目 | 仍需核实的边界 |
| --- | --- | --- |
| 养多个品种，互不覆盖 | lilgotchi 分家族存档，Companion 有五个物种，petmagotchi 有猫狗偏好 | 可选多种和同时养多只分开验证 |
| 多只宠物同时出现 | VS Code Pets 支持增删、名单导入导出，pixel-pet 可分实例标识，DyberPet 有迷你宠物 | 分别检查状态隔离、同屏遮挡和移除后的定时器 |
| 物品、货币与日常目标 | VPet 食品与模组，DyberPet 背包、商店和任务，petmagotchi 玩具及旅行 | 任务进度、物品消耗能否与存档一起提交 |
| 拉长游玩时间 | lilgotchi 八种小游戏，Krepagotchi 季节与信件，tama96 累计游戏星数解锁形态 | 节庆、成就与成长阶段是否分别保存 |
| 引入偶发事件 | tama96 的随机管教请求，petmagotchi 的随机偏好，DyberPet 的状态加权动作 | 重载存档是否重复触发，同一事件是否重复奖励 |
| 有遗传与繁殖 | Dosidicus 的默认繁殖规则与后代存档 | 区别双亲特质传递、实验性混合和普通死亡重开 |

### 离开四天会发生什么

假设一只已孵化的宠物正常保存后，相关程序完全退出 96 小时，系统时钟可信，没有主动暂停。以下根据规则和代码推算。深睡与进程完全退出单独说明，不能用此表推断存活率。

| 项目 | 回来时能确定什么 | 产品上的取舍 |
| --- | --- | --- |
| [01 libvpet](#01-libvpet) | 上次动作时间仍在，若宿主没有调用增龄函数，四天不会自动加到年龄里 | 适合等玩家回来再继续，连续成长需补调度 |
| [06 lilgotchi](#06-lilgotchi) | 按上游说明最多补算 8 小时，休假模式则暂停照料与成长 | 避免长时间离开后积累过多照料负担 |
| [08 Companion](#08-companion) | 假设期间没有到寿命终点，年龄增加 96 小时，饱腹等需求按至多 72 小时结算 | 即使限制饥饿惩罚，寿命仍会走完 |
| [09 tama96](#09-tama96) | 最多进入 5,760 次分钟更新，若中途死亡会提前终止。各项衰减是否正确还需验证 | 便于按事件先后还原，离开越久越要检查启动耗时 |
| [11 TamaBouchi](#11-tamabouchi) | 有效深睡时长有上限，完全断电后的补算未证实 | 睡眠恢复和意外掉电需要两个用例 |
| [12 ESP32-TamaPetchi](#12-esp32-tamapetchi) | 已保存的属性可加载，当前所查代码未提供计算四天间隔的存档时间戳 | 恢复到上次成功保存的状态，网络初始化还会影响启动 |
| [15 TamaTool](#15-tamatool) | 可以加载模拟状态快照，是否自动追赶现实时间待查 | 暂停在某一时刻和离开期间持续运行属于不同体验 |

同样写着「最多 8 小时」，对象也可能不同。TamaBouchi 的[常量和增龄逻辑](https://github.com/benda95280/TamaBouchi/blob/23534bade58c57884afede711364bf05cb9f57b3/src/GameStats.cpp#L18-L24)与[深睡结算](https://github.com/benda95280/TamaBouchi/blob/23534bade58c57884afede711364bf05cb9f57b3/src/GameStats.cpp#L168-L211)把有效睡眠限制为 480 分钟。满足相应等级条件时，饥饿等需求使用约四分之一的分钟数，恢复则按有效时长。lilgotchi 的 8 小时是离开后的补算上限。两种策略不能互换。

**对 NanoKVM 的启示**　使用者可能数天都不打开管理界面。建议把关闭面板、停止进程和用户主动暂停作为三种状态考虑。若希望保留长期陪伴感，可限制无人时的惩罚并保留手动休假。是否让年龄继续增加、是否允许离开期间死亡，应和用户可见的规则一起确定，不能由后台运行开关暗中决定。

### 动画、触摸与双端复用

| 呈现方式 | 代表项目 | 能共享的内容 | 跨端仍要做什么 |
| --- | --- | --- | --- |
| 像素角色与帧动画 | lilgotchi、ESP32-TamaPetchi、VS Code Pets | 经授权的图集、动作表、帧时长 | 浏览器处理缩放，设备预转换颜色及透明区，验证小图可读性 |
| 参数化眼睛与表情 | BoopFace、RoboEyes、TamaFi | 表情名称、优先级、几何参数 | 网页显示 SVG，触屏用精灵或掩码。校验相同状态能否被识别 |
| 场景移动与物体互动 | oneko.js、pet-panda、pixel-pet | 待机、靠近、玩耍等行为语义 | 鼠标移动、DOM 碰撞要重新映射为小屏点按与有限场景 |
| 可扩展多层动画 | VPet、DyberPet | 动作编排、道具锚点、条件与权重 | 替换 WPF、Qt 宿主，控制图集和解码缓存 |
| 骨骼或模型驱动 | AIRI、Open-LLM-VTuber | 表情事件、视线与说话状态 | 核查 Live2D 模型、VRM 资源及运行时，复杂图形由浏览器或电脑绘制 |

**双端复用要看复用的层次。** ESP32-TamaPetchi 给两端提供同一只宠物。tama96 演示多个入口共享规则核心与存档。BoopFace 两套界面可共享表情名称，嵌入式模拟器还能复用 C++ 渲染逻辑。若只把同一个网页组件部署到两台浏览器，各自的本地存档仍会分开。

### 语音与数据路径

| 项目 | 对话与声音 | 情绪、记忆和主动性 | 离线与外部依赖 |
| --- | --- | --- | --- |
| [25 AIRI](#25-airi) | 多模型服务、客户端识别、多种 TTS | Live2D／VRM 反馈，记忆系统有在研项 | 可接本机服务，纯浏览器推理需另验 |
| [26 Open-LLM-VTuber](#26-open-llm-vtuber) | 支持识别、打断、文本生成和语音合成 | 录入角色设定，保存会话，长期记忆暂移除 | 上游支持电脑全本地组合，远端模型与视觉输入各自评估 |
| [27 FUMI](#27-fumi) | 按键录音交后端转写，再发给文本模型 | 状态事件触发表情，保留近期上下文 | 转写服务需单独配置，语音输出方式须另核 |
| [28 AI Pets Firmware](#28-ai-pets-firmware) | 终端录音，后端识别并返回语音 | 人格、记忆和故事依赖配套服务 | 自建需另实现后端，固件本身无法覆盖完整对话 |
| [29 virtual_pet](#29-virtual_pet) | ASR、大模型、TTS 与工具服务 | 偏好归纳、安静时段、提醒、日记 | 自建服务仍需逐项检查外部模型、位置和天气接口 |
| [30 Dosidicus](#30-dosidicus) | 核心为行为学习 | 经历、神经连接和遗传可回看 | 可研究本地模拟和离线读档，不承担语音伴侣职责 |

**部署成本随数据路径变化。** 在设备上做固定规则和气泡，主要成本是状态存储与绘制。接入局域网主机后增加主机内存、推理时延和断线处理。采用云服务时，还要统计识别音频时长、文本输入输出、合成用量和网络请求。不同服务按各自口径计费，未指定模型及使用负载时不估算月费。

上游宣称可离线运行的组合也要逐段断网验证。先验证喂养和读档，再逐项验证录音、识别、对话、合成与记忆检索。只要一段仍需外部服务，就明确标出无法离线使用的功能，并保留本地交互。

### 分发和隐私检查重点

| 复用对象 | 项目中的实际差异 | 进入开发前需要的证据 |
| --- | --- | --- |
| 库与固件代码 | hyligotchi-js、tama96 的许可声明需要补核，部分组件采用 GPL | 固定版本、许可正文、适用范围、署名和分发义务清单 |
| 角色、图集、声音和字体 | lilgotchi 两代图像有独立归属，VPet 的动画有专门条款，AI Pets 区分官方角色与开源固件 | 逐项来源、修改和再分发条件，缺失时改用自有原创素材 |
| 模型与角色文件 | 对话框架、模型权重、Live2D 示例和合成音色可能来自不同提供方 | 分开核对模型及素材许可、服务使用条件和部署位置 |
| 运行服务 | DyberPet 有部分未公开功能，AI Pets 仓库没有配套服务端实现 | 说明哪些功能能从源码重建，哪些要外接或自研 |
| 数据与权限 | 对话、声音、屏幕、位置与日志的数据接收方可能不同 | 默认只处理宠物状态。额外采集须可选择、可停止，能说明发送对象与留存方式 |

## 11 分场景选型建议

先选玩法，再看项目能否嵌入目标宿主、能否离线保存、素材能否随包分发。下表的首选指最值得先验证的对象。若目标环境与上游不同，应先验证最后一列，再决定是否直接采用。

| 使用场景 | 优先验证 | 备选 | 决策依据与首要验证 |
| --- | --- | --- | --- |
| 经典 Tamagotchi 式成长 | [06 lilgotchi](#06-lilgotchi) | [09 tama96](#09-tama96) | 前者已有网页养成、休假与备份，后者适合研究照料分支、共用核心。分别核对素材与计时 |
| 轻量离线 Python 宠物 | [01 libvpet](#01-libvpet) | [02 pymagotchi](#02-pymagotchi) | 前者最容易看清完整存档，后者可调衰减。若要求掉电续养，需自行补足计时和可靠写入 |
| 无后端、可安装的网页养成 | [08 Companion](#08-companion) | [06 lilgotchi](#06-lilgotchi) | 前者易改物种与寿命，后者小游戏和分支更丰富。优先测试清站点数据前的恢复能力 |
| 给现有网页添加陪伴角色 | [22 pixel-pet](#22-pixel-pet) | [20 oneko.js](#20-onekojs) | 需要动作接口和道具时选前者，只要跟随指针时选后者。移动端另测触摸和遮挡 |
| 可扩展桌面宠物 | [17 VPet](#17-vpet) | [18 DyberPet](#18-dyberpet) | Windows WPF 宿主与 Python 模组分别适用。确认素材和可用源码版本 |
| 触屏与网页共同照料 | [12 ESP32-TamaPetchi](#12-esp32-tamapetchi) | [09 tama96](#09-tama96) | 前者展示一台设备两种输入，后者展示多入口如何共用状态。先测无网启动与重复提交 |
| 单色小屏和低功耗设备 | [11 TamaBouchi](#11-tamabouchi) | [10 Tamaguino](#10-tamaguino) | 比较场景切换与三键菜单。需要深睡恢复时先验证时钟及睡眠上限 |
| 只要表情，无需完整宠物 | [23 BoopFace](#23-boopface) | [24 RoboEyes](#24-roboeyes) | 网页与小屏共用表情含义选前者，已有 Adafruit GFX 显示链路可先看后者 |
| 智能语音宠物 | [27 FUMI](#27-fumi) | [29 virtual_pet](#29-virtual_pet) | 用现有养成状态驱动对话选前者，需要主动提醒和偏好摘要时比较后者。检查转写去向 |
| 电脑上运行的语音伴侣 | [26 Open-LLM-VTuber](#26-open-llm-vtuber) | [25 AIRI](#25-airi) | 全本地语音链路优先前者，重视浏览器与 VRM 时优先后者。验证断网后各阶段 |
| 研究行为学习与繁殖 | [30 Dosidicus](#30-dosidicus) | [13 TamaFi](#13-tamafi) | 只有前者在本组明确展示遗传。若只需环境驱动的行为变化，后者的规则更简单 |
| 已有授权程序的兼容性研究 | [14 TamaLIB](#14-tamalib) | [15 TamaTool](#15-tamatool) | 自定义平台研究 HAL，桌面评估用现成工具。需要原创玩法时回到养成核心 |

### 哪些差异会改变选择

- **需要手机和设备共养**时，单浏览器存档即使支持导出，也只能解决迁移。优先选择能从同一份状态生成画面、把动作交给同一入口的方案。
- **计划长期无人值守**时，先选择离开策略。对偶尔打开一次的管理设备，离开后能恢复互动的价值通常高于完整重放每一分钟。若追求严格的实时养成，则需验证所有跨天事件的次序。
- **打算公开发布**时，先查清代码、素材与模型能否共同交付。最完整的角色包有时只适合做体验评估，可以保留对机制的研究，改用自主设计的角色。
- **需要语音完全离线**时，先断网逐段验证。只有文本、识别和合成都能在受控本地环境工作时，再把组合列入离线方案。

## 12 NanoKVM Go 与 Go+ 适配分析

### 基线与成本

[Sipeed 机型对照](https://wiki.sipeed.com/hardware/zh/kvm/NanoKVM_Go/introduction.html)列出两者共用双核 Cortex-A53。Go 有 256 MB、Go+ 有 512 MB 整机内存，增强版另有 NPU。应用可用余量要在 KVM 视频和其他服务运行时测量。当前评估未连接硬件。

| 设备约束 | 对本次选型的影响 |
| --- | --- |
| [历史固件与运行库记录](../dice-go/dice-go.md#依赖与选型)为 armhf、Python 3.13 系列 | 用作 32 位 ARM 兼容性筛选线。实际装机要复核解释器与 ABI，桌面 wheel 或 MCU 二进制无法证明兼容 |
| [共享 SDK 屏幕约定](../_sdk.md#屏幕尺寸与旋转)以 284 × 240 为参考，物理一侧有 14 列遮挡 | 可见区按旋转约为 270 × 240 或 240 × 270。运行时按 SDK 尺寸与方向布局。保留左右默认各 40 像素的主机退出手势 |
| [SDK 绘制与主循环](../../_sdk/appbase.py)使用 RGB565、精灵、矩形和限帧回调 | 设备优先少帧像素图或程序几何绘制。网页脚本、SVG、WebGL 由访问者浏览器运行 |
| [运行开关与退出](../_shared.md#运行开关与退出)区分开机自启与后台常驻 | 养成时钟可从存档恢复。后台关闭时，最后一个触屏面板退出且没有可见网页就立即收尾。最后一个网页隐藏或断开后保留 30 秒重连期 |
| [公共存储与日志](../_shared.md#容量与脱敏日志)按分配块计量 | 程序数据含日志，上限 256 MiB，超过 128 MiB 提醒。动画缓存、历史和模型文件按实际归属另算，避免每帧写盘 |
| [依赖选择流程](../AGENTS.md#设备运行依赖选型)优先复用当前系统、SDK 和兼容绑定 | 对新增原生依赖先查设备已配 APT 源与完整安装预演，单列运行与构建依赖。本次未安装任何候选包 |

**可复算的体量示例。** 在行尾无填充的条件下，284 × 240 × 2 = 136,320 B，单帧约 133.1 KiB。若每秒完整刷新 15 次，提交的像素约 1.95 MiB/s。SDK 实际缓冲按行跨度乘物理高度分配，另有后备缓冲。即使只重画眼睛，当前 `flush()` 仍复制整个后备缓冲。上述算式没有计算 Python 对象、驱动或绘制成本。

以 64 × 64 像素、8 帧为例，未压缩 RGB565 像素合计 64 KiB。BoopFace 的 240 × 160 单色掩码只需 4,800 B，但还要转色并合成到显示缓冲。比较方案时必须计入转换与拷贝，不能把掩码大小直接当作进程内存。以上是计算示例，未测帧率或功耗。

### 逐项目适配评级

下表分别判断设备业务或触屏层、用户浏览器层。以 Go 为底线，Go+ 沿用相同判断。额外内存可以放宽经实测确认的缓存上限，不能解决操作系统、图形接口、授权和服务缺口。未发现足够证据将任一完整 AI 方案列为可直接在两款设备上推理。

- **可试**　目标层已有相近运行方式，可优先做小规模接入测试。此评级不表示已通过安装或许可验收。
- **需移植**　存在可用逻辑，但须替换驱动、存档、界面宿主或编写跨语言接口。
- **参考**　主要借鉴交互或机制。移植完整工程的代价较高，或缺少独立运行条件。
- **外接**　主要功能放到电脑或独立服务，NanoKVM 只交换必要状态。
- **不适用**　项目本身不提供该层，或该路线依赖本次不使用的程序数据。

| 项目 | 设备侧 | 浏览器侧 | 最小可用部分与主要成本 |
| --- | --- | --- | --- |
| [01 libvpet](#01-libvpet) | 可试 | 不适用 | 纯 Python 行为，需补可靠保存、退出时间和状态输出 |
| [02 pymagotchi](#02-pymagotchi) | 可试 | 不适用 | 可测属性变化，需修正时间余数并自备存档 |
| [03 petmagotchi](#03-petmagotchi) | 需移植 | 不适用 | 偏好与出行逻辑，先处理 Pillow 和存档格式 |
| [04 tamagotchi](#04-tamagotchi) | 参考 | 不适用 | 参考字符化，替换 Tk 事件循环和窗口 |
| [05 hyligotchi-js](#05-hyligotchi-js) | 不适用 | 需移植 | 解决包名与许可差异，需 React 宿主及受控恢复能力 |
| [06 lilgotchi](#06-lilgotchi) | 参考 | 可试 | 可做本地静态站点，双端共养须替换浏览器存档并核对图像 |
| [07 Krepagotchi](#07-krepagotchi) | 参考 | 需移植 | 评估 HTML5 产物，隔离信件服务和 PHP 构建环境 |
| [08 Companion](#08-companion) | 参考 | 可试 | 单页原型可用，双端需要抽离时间与存储 |
| [09 tama96](#09-tama96) | 需移植 | 参考 | 研究 Rust 核心与单一写入者，待核时间、许可、ARM 构建和接口 |
| [10 Tamaguino](#10-tamaguino) | 参考 | 不适用 | 借鉴按钮式菜单，去除循环次数对年龄的影响 |
| [11 TamaBouchi](#11-tamabouchi) | 参考 | 需移植 | 参考深睡结算，网页镜像和虚拟按键需适配帧格式、输入与认证 |
| [12 ESP32-TamaPetchi](#12-esp32-tamapetchi) | 需移植 | 需移植 | 保留双端动作模型，替换显示驱动、网络引导、认证和闪存 |
| [13 TamaFi](#13-tamafi) | 参考 | 不适用 | 参考参数化面部与优先级，减少传感器依赖 |
| [14 TamaLIB](#14-tamalib) | 不适用 | 不适用 | 当前无 ROM 兼容目标。若单独立项需审查程序来源、HAL 与原生构建 |
| [15 TamaTool](#15-tamatool) | 不适用 | 不适用 | 桌面模拟和状态观察，仅作技术路线对照 |
| [16 ArduinoGotchi](#16-arduinogotchi) | 不适用 | 不适用 | UNO 专用模拟器，借鉴检查点频率 |
| [17 VPet](#17-vpet) | 参考 | 不适用 | 拆解动作、存档与模组接口，WPF 需替换 |
| [18 DyberPet](#18-dyberpet) | 参考 | 不适用 | 借鉴状态分级和模组描述，Qt 及部分未公开模块限制直接复用 |
| [19 VS Code Pets](#19-vs-code-pets) | 参考 | 需移植 | 借鉴多宠场景，移除编辑器依赖并复核素材 |
| [20 oneko.js](#20-onekojs) | 不适用 | 可试 | 鼠标网页可用，触摸端需另做输入，替换或核实图集 |
| [21 pet-panda](#21-pet-panda) | 不适用 | 可试 | 固定容器装饰，需要静态构建并核查传递依赖 |
| [22 pixel-pet](#22-pixel-pet) | 不适用 | 可试 | 使用控制接口响应事件，避免两端各自累积需求 |
| [23 BoopFace](#23-boopface) | 需移植 | 可试 | 网页直接驱动表情，原生核心另需 ARM 接口或移植眼部绘制 |
| [24 RoboEyes](#24-roboeyes) | 需移植 | 不适用 | 替换 Arduino 时钟和 GFX 接口，需核对分发条件 |
| [25 AIRI](#25-airi) | 外接 | 需移植 | 独立网页角色与模型服务，测试浏览器图形能力和提供方 |
| [26 Open-LLM-VTuber](#26-open-llm-vtuber) | 外接 | 外接 | 保留独立电脑服务及其前端，不在设备上改 Python 版本 |
| [27 FUMI](#27-fumi) | 需移植 | 外接 | 设备保留动作校验，另设参考后端。网页演示只覆盖部分输入 |
| [28 AI Pets Firmware](#28-ai-pets-firmware) | 参考 | 外接 | 可研究角色包和故事控制，配套后端需要另外准备 |
| [29 virtual_pet](#29-virtual_pet) | 外接 | 参考 | 只借鉴交互触发和摘要，控制数据库、第三方服务和个人数据范围 |
| [30 Dosidicus](#30-dosidicus) | 外接 | 可试 | 外部运行学习模拟，浏览器可单独评估离线存档查看器 |

### 三条落地路线

| 路线 | 建议组合 | 收益 | 主要代价和退化方式 |
| --- | --- | --- | --- |
| A　离线触屏养成 | Python 标准库实现最小规则和存档，SDK 绘制原创精灵。用 libvpet 对照字段、tama96 对照成长分支 | 不依赖常驻模型和桌面窗口，首轮验证集中在时间正确性 | 自研规则需要维护事件顺序、旧档和损坏恢复。失败时保留原存档并提示，避免静默重建 |
| B　触屏与网页共养 | A 的设备核心统一读写。参考 ESP32-TamaPetchi 组织输入，网页按角色风格试用 pixel-pet 或 BoopFace | 设备确定唯一结果，网页可以有更丰富的动画 | 需要认证、动作去重、重连和状态版本。网页失效时保留触屏 |
| C　可选 AI 陪伴 | 在 A 或 B 上增加外部对话服务，参考 FUMI 只传必要的状态。需要本地语音时可在电脑上验证 Open-LLM-VTuber | 保持数值逻辑可解释，AI 改善语言与表情反馈 | 增加服务延迟和隐私审查。断网、超时或模型不可用时退回固定短句与本地动作 |

**首轮建议走 A，优先验证时间与存档，再按需要增加 B 或 C。** 本次候选中，轻量 Python 库仍需补时间推进或可靠持久化，完整养成实现又多与其他宿主绑定。自研核心可以直接覆盖这部分缺口，代价是自行承担平衡性、成长规则及存档兼容测试。若最终只要独立网页宠物，直接验证 lilgotchi 即可，不必建设设备服务。

### 后续验证清单

以下是准备进入开发时的验收建议。当前状态均为**待验**，不能作为设备已支持的依据。

| 环境 | 代表工况 | 记录与通过条件 |
| --- | --- | --- |
| 本机规则测试 | 固定初态与随机输入，比较一次推进和分段推进。覆盖 6 秒、跨午夜、8 小时、72 小时、96 小时、时钟回拨 | 记录年龄、需求、成长分支、事件顺序和余数。同一策略的结果一致，不重复奖励或倒退 |
| 存储与恢复 | 首次打开、重复照料、写入中断、旧版与损坏存档、空间不足 | 能回到最近一次成功提交，保留异常现场，失败操作不广播成功 |
| SDK 模拟与两机触屏 | 四向旋转，短按、连续操作、边缘滑动，动画中退出、重开 | 角色与按钮在可见区，绘制和命中一致，退出手势可用，重开不重复推进 |
| 手机与桌面网页 | 两端同时喂食、请求重发、网页隐藏与断线重连、浏览器本地数据清空 | 相同请求只生效一次，两端最终状态一致。动画卡顿不能改变养成进度 |
| Go、Go+ 分开实测 | 冷启动各 5 次，静置与互动各 3 轮，每轮 60 秒。分别以 KVM 视频关闭、开启为背景 | 记录首帧、输入至画面更新、CPU、峰值 RSS、可用内存、实际帧率、写入量、失败次数及退出后残留。与相同视频负载的基线比较 |
| 外部服务与隐私 | 关闭麦克风权限，分别断开识别、对话、合成和记忆服务，测试异常回复 | 无授权不采集，断开后基础养成继续。记录首个响应时延、降级次数和实际外发字段，清除记录后复查 |
| 交付复核 | 清点代码、图像、字体、音效、模型和服务，复查安装预演及独立发布包 | 逐项可说明来源、许可、安装位置和删除策略。发布包与持久数据、开发工具及评估资料隔离 |

## Pet 选型复评

本节补充前述 30 项横向调研，保留原始快照和原建议。转入 Pet 产品设计后，
A、B、C 均为交付要求，不能只做 A。设备必须实际使用一个获批的现成开源养成库。
客户要求覆盖各项目的玩法并集，并允许多宠同屏、全局主宠同步、可继承的行为开关、
离线温和续养和经授权的自动照料。由此增加的门槛如下。

| 产品要求 | 对比时应验证的事实 |
| --- | --- |
| 同一只主宠 | 一个服务持有同一版本规则和存档，多宠切换后旧请求不被转移 |
| 完整行为 | 上游公开动作逐项映射，设备和网页都能执行或看到禁用原因 |
| 休假和 8 小时上限 | 可注入时间、保留时间余数、分段等价、与后台和刷新频率无关 |
| 学习与繁殖 | 区分先天特征、后天权重和长期记忆，多宠实例与随机序列能隔离 |
| 低配和分发 | 原厂 armhf 解释器、动态身份及代表动作可用，代码与素材各自授权清晰，真实单包通过检查 |

[详细设计](pet-go.md)给出完整行为清单及[验收矩阵](pet-go.md#验收范围与证据)。
第一阶段只静态核对发行包和源码。第二阶段对三个候选做了隔离实测，均未使用上游角色和美术资源。

### 六个待选养成核心

| 候选与固定来源 | 可复用能力 | 风险、替代成本及首个测试 |
| --- | --- | --- |
| [libvpet 0.2.0](https://pypi.org/project/libvpet/0.2.0/) | MIT，纯 Python，无外部运行依赖。基础动作、情绪和增龄实现短小，便于审查 | 维护规模小。直接保存、输出名称、冷却和当前时间耦合。验证虚构代称、隔离存储、首次喂养与失败回滚 |
| [pymagotchi 1.1.0](https://pypi.org/project/pymagotchi/1.1.0/) | 可调时间和不死模式，纯 Python，未声明必需运行包 | GPL-3.0。完整保存及持续维护依据不足。对比 6 次 1 秒与 1 次 6 秒的衰减，验证可保留余数 |
| [petmagotchi 0.1.4](https://pypi.org/project/petmagotchi/0.1.4/) | 饮食、洗护、旅行、玩具与物种偏好 | GPL-3.0。导入 Pillow，现有授权只限构建。检查查询副作用和可否完全隔离 pickle 路径 |
| [tama96 0.1.15 核心](https://github.com/siegerts/tama96/tree/30ae3306016b05f0407d6ca4c725c9d62c64e6e5/tama-core) | Rust 规则独立、共享核心、护理分支和多类测试 | 先核许可正文。需复核 ARM 构建、跨语言调用、时钟、随机和锁。按相同种子比较逐分钟恢复与正常推进 |
| [epet_core 347ceafc](https://github.com/pliashkou/epet/tree/347ceafcb6cbefdf94e019f1d5ae98bea9247e27/components/epet_core) | MIT，平台独立 C 核心，已有饥饿、快乐、精力、卫生、健康、睡眠、年龄和事件。上游有八组测试 | 社区使用证据少，需交叉编译。核对全局活动对象、随机状态、计时回绕和宿主隔离。不得引入平台驱动、外部字节码或上游图集 |
| [Dosidicus aaa22ace](https://github.com/ViciousSquid/Dosidicus/tree/aaa22acea23336fe4a18b779bf0cf266d8c78c2e/headless) | GPL-2.0，具备无界面训练、神经活动、行动原因与学习轨迹，适合长期行为差异 | 无界面入口仍依赖项目内部模块及 NumPy，后者未批准。先测单宠与多宠常驻内存、长期图增长、暂停及存档重放，验证可否完整接管养成 |

**发行包核对**　内存读取 PyPI wheel 并核对仓库提供的 SHA-256，只查看源文件、依赖和许可。
下表可用于验证后续样本一致性，不表示已批准随包分发。

| wheel | 字节数 | SHA-256 |
| --- | ---: | --- |
| libvpet 0.2.0 | 3,453 | `41031562e9e3127c61d1794a590021c57e981bd51ee57ef63e9c26da3c8e8503` |
| pymagotchi 1.1.0 | 32,915 | `2d4f3b0893a69badf6997d2ffab39c1441e0a3318790596a6025a6182ef5970e` |
| petmagotchi 0.1.4 | 33,333 | `464fa9d424214dbb9c9f44e875180ec434f04dccc77978ff725fa664324b27f2` |

**原生候选复核**　epet 的[状态结构](https://github.com/pliashkou/epet/blob/347ceafcb6cbefdf94e019f1d5ae98bea9247e27/components/epet_core/epet.h)
以 32 位无符号毫秒保存年龄，若连续累加，2³² 毫秒约为 49.71 天。
[状态实现](https://github.com/pliashkou/epet/blob/347ceafcb6cbefdf94e019f1d5ae98bea9247e27/components/epet_core/epet_state.c)
有进程级活动对象和随机状态。需比较 A、B 两宠交错操作与各自独立重放，
并测试第 49 至 51 天的跨界推进。以上均为代码风险，尚未在目标固件复现。

**学习候选复核**　[无界面训练入口](https://github.com/ViciousSquid/Dosidicus/blob/aaa22acea23336fe4a18b779bf0cf266d8c78c2e/headless/headless_trainer.py)
导入项目的传播和决策模块。[传播模块](https://github.com/ViciousSquid/Dosidicus/blob/aaa22acea23336fe4a18b779bf0cf266d8c78c2e/src/propagation.py)
直接导入 NumPy。无界面调用与桌面 Qt 路径分开核实。
[Debian armhf NumPy](https://packages.debian.org/trixie/python3-numpy) 单包安装量约 17,553 kB，
仍需审查设备现状、BLAS 等传递依赖和内存。不能从桌面演示或仓库热度推断实机可用性。

**初轮决定**　六项当时均保持待选。后续选型以[实机对照与决定](#三款养成核心实机对照)为准。
先按许可、维护证据、目标平台和可隔离性缩小范围，再呈现验证方案、适配工作量和取舍，
取得相应确认。最终选择必须能解释哪些结果由开源库计算、哪些由设备统一补齐。

### 三款养成核心实机对照

**决定**　使用 [epet_core 固定提交](https://github.com/pliashkou/epet/tree/347ceafcb6cbefdf94e019f1d5ae98bea9247e27/components/epet_core)
作为唯一养成核心。主要依据为时间分段结果、损坏数据识别和已有照料行为。随机状态、年龄和文件事务由设备适配器约束。
静态复评后仅获准在当前 Go+ 上运行前三个候选。另三项保留原评估，不作为隐含后备实现。

| 候选 | 语言及许可 | 维护与 Stars 快照 | 核对的体量（B） | 直接复用收益 | 局限与决定 |
| --- | --- | --- | ---: | --- | --- |
| [epet_core](https://github.com/pliashkou/epet) | C，MIT | 未归档，0 | 1,177,698 | 时间、睡眠、清洁、喂食、玩耍、情绪、疾病、事件与原生存取接口 | 核心子树含素材，实际仅引入状态和事件源文件。随机状态全局共享，年龄会回绕。已选 |
| [libvpet 0.2.0](https://pypi.org/project/libvpet/0.2.0/) | Python，MIT | 未归档，2，PyPI 3 版 | 3,453 | 最小 wheel，无外部运行依赖，JSON 易检查 | 直接写文件、初次喂食冷却、坏档自动重建，缺秒级更新。不选 |
| [pymagotchi 1.1.0](https://pypi.org/project/pymagotchi/1.1.0/) | Python，GPL-3.0 | PyPI 6 版，项目仓库查询返回 404，Stars 未核实 | 32,915 | 饮食、睡眠、玩耍、可调衰减和不死模式 | 丢余数、时钟倒退、存档需外接。不选 |
| [petmagotchi 0.1.4](https://pypi.org/project/petmagotchi/0.1.4/) | Python，GPL-3.0 | PyPI 4 版，项目仓库查询返回 404，Stars 未核实 | 33,333 | 洗护、饮水、旅行与道具 | Pillow 的原授权仅用于开发机，另需隔离 pickle。未实测 |
| [tama96](https://github.com/siegerts/tama96) | Rust，固定树未见根许可原文 | 未归档，32 | 147,174 | 独立规则、护理和分支 | 先核授权，再验 ARM、时钟和跨语言调用。未实测 |
| [Dosidicus](https://github.com/ViciousSquid/Dosidicus) | Python，GPL-2.0 | 未归档，345 | 85,545 | 行为解释和学习轨迹 | 只有 headless 子树的体量，仍依赖项目其他模块及 NumPy。未实测 |

上表 Python 发行版列压缩 wheel 字节，三个 Git 项目列固定提交中 epet_core、tama-core、
headless 子树普通文件的逻辑大小，不能据此比较安装增量。Stars 和归档状态按查询时记录，
不代表维护质量。项目仓库不可读时以能取得的固定发行包为证，不将 404 解释为停止维护。

#### 时间、行为和存档结果

| 检验项 | epet_core | libvpet | pymagotchi |
| --- | --- | --- | --- |
| 6 次 1 秒和一次 6 秒 | 年龄均 6000 ms，饥饿值均 27.2000504 | 两次年龄均为 0 天，查询未推进，增龄须显式按天调用 | 默认参数食物值 94 / 94，慢速参数 100 / 99，逐秒调用丢弃余数 |
| 首次喂食 | 成功，另一实例饥饿值不变 | 创建时即记录上次进食时刻，首次状态无变化。两小时后再喂可保存 | 可显式给出喂食量，需宿主核对库存和饱和 |
| 时钟边界 | 将毫秒计数置于回绕前 1 秒，再推进 2 秒，读回 1000 ms | 暴露的是本地日历冷却接口，回拨保护未获证实 | 将时间从 6 秒拨回到负 6 秒，食物值从 99 到 101 |
| 多宠对照 | 交错喂食不串数值，另一只取随机数会改变后续序列 | 两个独立文件，单独增龄不串档 | 两个独立对象，恢复后原对象喂食不改副本 |
| 存档恢复 | 60 B 原生存档，重新装入后年龄、饥饿一致 | 独立 JSON 读回一致 | 未发现四个常用读写方法，仅测试程序用 JSON 恢复对象属性 |
| 破损数据 | 翻转一字节后拒绝装载 | 截断 JSON 并提供名字重开会创建新档 | 无原生存档，本项不适用 |
| 必要适配 | 单写入者、每宠独立状态、年龄扩展、离线额度、动作开关 | 隔离写盘和打印、时钟注入、冷却规则、坏档保护 | 补足存储、时钟余数、回拨和导入校验 |

#### 进程启动至状态恢复

[脱敏原始样本](core-comparison.json)来自同一台 Go+ 资源档、32 位 ARM 用户空间、
隔离回环和私有内存盘。独立启动三种测试程序，每种 30 次，轮换先后顺序。计时从创建进程前
至读回保存长度并回收进程。C 侧调用原版状态、动作、保存及恢复函数，使用合成物种，
图形回调留空。Python 侧包含解释器、导入和单个对象的保存与恢复。libvpet 首次喂食受冷却限制，
pymagotchi 使用外置序列化。各列对应这种调用方式，不能推算常驻服务的每次交互成本。

| 项目 | 轮数 | 端到端中位数（ms） | P95（ms） | 最大（ms） | 进程 CPU 中位数（ms） | 子进程峰值 RSS 中位数（KiB） | 记录中位数（B） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| epet_core | 30 | 4.702 | 13.565 | 17.042 | 1.334 | 84 | 60 |
| libvpet | 30 | 578.265 | 751.527 | 1059.951 | 365.003 | 8464 | 232 |
| pymagotchi | 30 | 623.351 | 856.756 | 859.184 | 398.956 | 8200 | 184 |

每行原始数据按墙钟微秒、用户加内核 CPU 微秒、子进程退出前读取的 VmHWM KiB、
记录字节数排列。中位数取第 15 和 16 项均值，P95 取升序第 29 项。行为对照另跑每项 30 次，
原始记录仅保存末次行为值和耗时统计，不能据此断言每轮的值都相同。监控共 176 个样本，
合计 39.305 秒，测试进程树峰值 PSS 11855 KiB，最低整机可用量 205652 KiB。
三个候选均正常结束，前后快照相同。存档大小随字段和时钟格式变化，未测闪存持久化耗时。

#### 复现步骤

1. 在工程外准备上述两个 Python wheel，核对前表摘要，按包名解开源码。将固定提交的
   epet_core 目录下对应的 C 和头文件直接放在同一准备目录，保持
   [输入清单](../../_tools/pet_trials/inputs.json)指定的相对路径和字节。
2. 开发机使用 Zig 0.13.0 交叉构建[测试程序](../../_tools/pet_trials/core_test.c)。
   [比较入口](../../_tools/pet_trials/compare.py)自动核验输入、编译及传入受限测试目录。
   [测试负载](../../_tools/pet_trials/cases.py)只用合成状态。
3. 复用已核验的 SSH 临时连接，执行下方命令。确认结果含三组各 30 条原始样本，
   并检查测试身份、前后差异、异常退出和缺失轮次。其他候选、平台驱动、测试存档和测试工具不得混入发布包。

```sh
python3 -B -m _tools.pet_trials.compare --sources "$SOURCES" \
  --target "$TARGET" --socket "$MASTER"
```

### 丰富角色与动作的外观复评

优先增加可区分的角色、动作、成长形态和换装。用同一只角色在小屏、手机与桌面的
奔跑、进食、困倦、对话和道具交互作为比较条件。表现组件不得决定宠物状态或产生奖励。

| 路线与候选 | 适合的表现 | 成本和客户决定 |
| --- | --- | --- |
| 像素图集与分层 2D | 小屏轮廓清晰，身体、毛色、耳尾、服饰可组合 | 需维护插槽和遮挡关系。已确认 Pillow 预处理，设备 SDK 绘制，网页使用原生 Canvas |
| [pixel-pet 0.1.7](#22-pixel-pet) | 现成动物行为、道具和互动丰富 | 虽可关闭需求增长和好感增长，仍需证明能接管自主动作、状态与恢复。未批准 |
| [PixiJS 8.24.0](https://pixijs.com/8.x/examples/sprite/animated-sprite-jet/) | 多角色图集、场景组织与逐帧动画 | 完整浏览器脚本与依赖审查有额外成本。未批准 |
| [Lottie Web 5.13.0](https://github.com/airbnb/lottie-web) | 矢量过渡、表情和节拍可控 | 设备需额外转帧，复杂互动和资源导入要再处理。未批准 |
| [BoopFace 0.10.3](#23-boopface) | 丰富眼神、待机、等待和说话反馈 | 全身与道具需补，网页和嵌入式表现不同。未批准，采用自有参数化表情 |
| [Blender 4.5 LTS](https://www.blender.org/releases/4-5/) 与[随附导出器](https://github.com/KhronosGroup/glTF-Blender-IO) | 同套原创模型、骨骼和动作兼顾预渲染转帧和实时展示 | 建模绑定和材质回放成本高。两项分别确认，仅开发机使用 |
| [Three.js r184](https://threejs.org/manual/pages/animation-system.html) | 网页实时 3D、视角、骨骼和表情动画 | 已确认同版核心和 GLTFLoader、BufferGeometryUtils、SkeletonUtils。需释放显存及验证无 WebGL 2 的回退 |

从 npm 固定版本元数据取 tarball，在内存核对 integrity 后读取原始成员。
下表为浏览器文件逻辑字节数，未执行候选脚本。gzip 列按各成员独立 9 级压缩相加，
未计场景、模型、纹理、解码缓存、响应头及实际服务器策略。

| 版本与成员 | 原始 B | gzip B |
| --- | ---: | ---: |
| [pixi.js 8.24.0](https://registry.npmjs.org/pixi.js/8.24.0) 的 dist/pixi.min.js | 919,821 | 257,381 |
| [lottie-web 5.13.0](https://registry.npmjs.org/lottie-web/5.13.0) 的 lottie.min.js | 305,704 | 76,122 |
| 同版 lottie_light.min.js | 168,394 | 46,460 |
| [three 0.184.0](https://registry.npmjs.org/three/0.184.0) 两个核心及三个辅助文件合计 | 911,253 | 223,579 |

Three.js 的 `three.core.min.js` 和 `three.module.min.js` 分别为 384,222 B 和 364,998 B，
原件摘要与项目既有核验记录一致。同版 GLTFLoader 为 114,959 B，
BufferGeometryUtils 为 35,539 B，SkeletonUtils 为 11,535 B。
Pet 须自行按原件白名单和许可打包，不能从 Dice 安装目录取文件。

**外观决定**　五种表现均纳入设计，首批 12 个物种各至少 48 个可辨动作。
网页实时 3D 在设备侧有对应的立体转帧。原生 Canvas 负责网页二维表现。
[动作覆盖与回退](pet-go.md#角色动作与资源包)和[合成负载记录](pet-go.md#本机与浏览器性能实测)
用于后续对照。首包包含全部基础功能，额外高清材质可离线导入。
若基础内容超出原厂限制，优先优化共享动作、图集和材质，不得直接减少物种或动作。

### 逐项确认记录

| 组件或服务 | 客户决定 | 主要优点与限制 |
| --- | --- | --- |
| SQLite | 确认，设备本地事务 | 去重和库存一致，需控制写并发与事务空间 |
| Tornado | 确认，HTTPS 与 WSS | 复用异步服务，缺依赖时保留离线触屏 |
| cryptography | 确认，证书及敏感数据保护 | 成熟接口，核验原生绑定和密钥生命周期 |
| iproute2 | 确认，只读地址检测 | 能识别活动管理地址，缺失时不通配监听 |
| libasound | 确认，独立声卡底层 | 依赖声卡及受限设备权限，原厂媒体通道不在范围内 |
| alsa-utils | 确认，仅 arecord 与 aplay | 无新增 Python 音频绑定，成本为子进程和系统依赖 |
| pyalsaaudio、PyAudio | 未选 | Python 访问方便，须另审 ABI、底层依赖与设备兼容性 |
| Pillow | 确认，仅开发机 | 预制图集，设备免装，改素材需重建 |
| Noto Sans CJK SC | 确认，中文点阵 | 离线显示，需保留许可及缺字处理 |
| Blender 4.5 LTS | 确认，仅制作端 | 动作和模型共用，需维护骨骼与导出流程 |
| Khronos glTF-Blender-IO | 确认，Blender 随附版本 | 生成独立 GLB，须对照回放并禁用额外解码依赖 |
| Three.js r184 | 确认，仅上述浏览器五个文件 | 长处是可交互立体展示，限制是客户端能力 |
| Playwright | 确认，仅开发机 | 可复核窄屏和多页面，模拟不能取代实机 |
| Chromium | 确认，仅开发机 | 离线浏览器回归，其他浏览器单验 |
| Mermaid | 确认，仅文档本地核验 | 保留流程源码，渲染结果与版本有关 |
| 外部识别、对话、合成 | 允许分项配置自托管和云端 | 未选具体供应商、SDK、模型或音色，使用前确认接收方和费用 |

[依赖决策及设备单包数据](pet-go.md#依赖决策与替代方案)与本表互相核对。
选型确认不等于实际设备安装、录音、传输个人数据或部署云服务的授权。
新增或替换任何第三方库，先展示优缺点，再交客户逐项确认。
