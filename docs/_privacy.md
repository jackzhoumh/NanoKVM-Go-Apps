# 工程隐私与应用发布检查详细设计

本工具在开发机本地审查工程文件、Git 索引和待发布的单应用 ZIP。
目标是发现开发环境信息、隐私数据和误打包文件。它只读检查输入，
不上传内容、不运行应用或安装脚本、不修改暂存区。
相关约定见 [开发规范](AGENTS.md) 与 [SDK 清单设计](_sdk.md)。

## 使用方法

在工程根目录使用 Python 3.10 或更新版本运行。工具只依赖标准库。
检查 Git 索引需要 Git，完整 SDK 测试需要 Linux。

```sh
python3 -B _tools/check_privacy.py
python3 -B -m unittest discover -s _tools/tests -v
```

检查器默认定位到自身所在工程，传入 `--root` 可指定另一份待检工程。
标准输出分别报告文件、应用、发布包和问题数量。标准错误提供来源、相对位置、
问题类别和修复建议。路径本身命中隐私规则时，改用路径摘要的前十位标识。
ZIP 内部使用条目序号定位。报告不打印匹配内容、密钥、绝对路径或底层异常文本。

| 退出码 | 处理方式 |
| --- | --- |
| `0` | 本次覆盖的输入未命中规则，继续人工复核 |
| `1` | 发现违规或无法验证的文件，修复后重跑 |
| `2` | 参数、目录或 Git 读取异常，检查未完成，先排查环境 |

工程没有可用的 Git 元数据时明确提示只检查工作区。此时不能声称已检查索引。
执行提交前检查时，应确认报告同时列出工作区和 Git 索引。

## 扫描流程

```mermaid
flowchart TD
    A[确定工程根目录] --> B[遍历工作区]
    A --> C{存在 Git 元数据}
    C -->|有| D[列出索引和已跟踪的忽略文件]
    D --> E[按对象标识读取暂存内容]
    B --> F[按文件名和类型分派]
    E --> F
    F --> G[路径及文本和资源检查]
    F --> H[应用清单与独立忽略规则检查]
    F --> I[ZIP 布局、内容及元数据检查]
    G --> J[汇总脱敏报告和退出码]
    H --> J
    I --> J
    C -->|无| K[注明未检查索引]
    K --> J
```

### 工作区与 Git 索引

[检查入口](../_tools/check_privacy.py) 对两个来源分别累计检查结果。

1. 工作区遍历包含隐藏文件、未跟踪文件和本地敏感配置。跳过 Git 内部数据、
   Python 虚拟环境、字节码及已列明的工具缓存。软链接只检查名称和目标文本，
   不进入链接指向的目录。外部路径及发布目录中的软链接会被报告。
   [登记表](../_tools/guidance.py)固定根规范和六个应用入口。仅后六个精确允许
   `<应用>/AGENTS.md` 指向 `../docs/<同一应用>/AGENTS.md`。逐字比对原始目标，
   在当前快照中独立核对末端非空普通文件，禁止跨应用、别名路径、额外父级、链接链、
   目录及失效目标。索引不能借工作区补齐，工作区也不能借索引补齐。
2. 使用 `git ls-files --stage -z` 读取完整索引，通过 `git cat-file blob`
   检查对象本身。即使工作区已清除敏感内容，仍能发现暂存版本中的问题。
   未解决的冲突和不可审计的索引条目会被报告。
3. 依据工程的分级忽略规则找出已被跟踪的过程文件，覆盖强制添加的情况。
   索引中的文件不享受工作区缓存目录的跳过规则。
4. 包含 `main.py` 或 `app.json` 的顶层应用目录必须有独立的
   `.gitignore`，至少包含一条有效规则。空文件和只有注释的文件不合格。
   工具目录、文档目录和发布目录不计为应用。

检查范围止于当前工作区和索引。历史提交、远端、归档备份及设备运行时数据
需另行审查。工具不会改写历史，也不会自动删除用户文件。

### 文件、配置与资源

[隐私规则](../_tools/privacy_rules.py) 以重叠数据块读取普通文件和 ZIP 成员。
文本按 UTF-8 解码，二进制额外检查可读字符串和含空字节的宽字符片段。
规则只返回问题类别和建议。命中相同规则时合并同一文件的重复报告。

设备专属路径按完整目录段识别。仅允许 `/home/clash-go/`、`/home/monitor-go/`、`/home/dice-go/`、
`/home/voice-record/`、`/home/pet-go/` 及其登记的 data、admin 子树、录音的 recordings、
Dice、Monitor 和 Pet 的 history 及 Clash 的旧 recovery 子树。
[AI Dashboard 持久目录](ai-dashboard/ai-dashboard.md#文件与数据生命周期)仅登记
`/home/ai-dashboard/`、其 admin、data、data/logs 和 history 目录本身。
仅补充 systemd 凭据源和只读用量映射匹配，其他内部文件仍受路径检查。账号、凭据、对话和真实用量不得进入示意或测试。
[Pet 的存档边界](pet-go/pet-go.md#文件与数据生命周期)允许描述设备路径。
Pet 忽略根下的 admin、data 和 history。构建工具先查运行文件清单与许可摘要，
Pet 唯一养成核心为 epet_core。按[固定清单](../_tools/pet_checksums.json)复核 ARM 库和 MIT 许可，
开发机库、C 源码、候选比较程序与临时存档均排除在包外。
真实宠物名、家园、录音、对话、偏好摘要、密钥和用户资源包均不得入库或随包分发。
相似前缀、大小写变体、个人主目录、点段和越界路径仍会报错。
例外仅用于识别设备路径，凭据、文件名、软链接和 ZIP 白名单检查继续生效。

| 检查项 | 主要判定与修复 |
| --- | --- |
| 文件名称 | 凭据、私钥和环境配置移出工程，清除路径中的个人信息 |
| 开发环境 | 删除个人目录、盘符、共享路径、真实日期和时间 |
| 身份与设备 | 删除账号、邮箱、网络地址、设备标识及序列号等具体值 |
| 认证数据 | 移除硬编码的口令、令牌、私钥和认证头，改为设备端注入 |
| 图片资源 | 检查常见 PNG 时间和文本块、Exif、XMP 等标记，清理后重新导出 |
| 应用清单 | 校验必填字段、完整包标识、重复字段、公开创建者和时间占位值 |
| 部署配置 | 敏感环境变量的 `value` 和 `default` 必须为空或省略 |

工作区、Git 索引和 ZIP 内的应用清单都按 [清单模板](../_template/app.json)
精确校验发布身份。`creator` 须与模板一致，`app_id` 必须由指定前缀和
应用目录名转换后的末段组成。其他命名空间、额外层级或未替换的占位符均不通过。
该约定仅限于发布身份，其他字段仍执行隐私检查。

清单同时检查原始内容与 JSON 解码结果。保持公开项目链接、设备节点、
相对资源路径、文件摘要及帧率等正常技术信息。

自动检查以可识别模式为限。发布前人工检查未标注姓名、业务内容、图片像素、
专有二进制、其他编码及未支持的元数据。不要仅依据文件后缀或一次扫描结果
判断隐私已完全清除。

### 离线图库

[公共工具](../_tools/gallery.py)将截图直接嵌入[触屏图库](screenshots/touchscreen-menus.html)和[网页图库](screenshots/web-menus.html)。
同目录的 [AI Dashboard](screenshots/ai-dashboard/touchscreen-menus.html) 与
[Pet](screenshots/pet-go/touchscreen-menus.html) 保留独立设计预览。
Git 仅对上述四份 HTML 开放跟踪，独立截图和其余临时输出继续忽略。
检查器分别解析工作区与暂存区的画面数据，检查页面文本、画面说明、图像引用及解码后的
PNG 原件。图库不入 ZIP。脱敏需另查图中地址、动态时间、设备凭据和业务信息。

### 第三方开源许可

[原件登记](../_tools/licenses.json)覆盖所有应用的上游许可、版权声明、字体条款、嵌套组件声明及混合文件许可段落。
工作区、索引和 ZIP 独立核验归属路径、完整 SHA-256。纯许可文件跳过文本隐私检查，保留
上游姓名、邮箱、年份等原文。混合文件仅排除登记的字节区间，其余代码和说明照常扫描。
新增组件按原始发行包核对许可并登记摘要，禁止按文件名、目录或扩展名放行。篡改、拼接
或原件不符报告完整性错误。路径、链接、运行白名单、ZIP 结构和 CRC 均照常检查。

AI Dashboard 的 [资源清单](../_tools/ai_dashboard_checksums.json) 锁定 uPlot、字形、派生的模型单价上限、原生程序及第三方许可。
Go 模块伪版本、厂商 API 版本标识、内置价目有效期、标准库 X.509 文本与二进制误报
按[精确路径和摘要](../_tools/privacy_rules.py)复核。任何版本或构建变动均重新检查。
仅打包转发宿主，排除独立更新程序、更新源配置、离线价目及测试材料。打包直接核对源码、宿主与白名单。Go+ 各测试项分别绑定候选摘要，不以短测替代连续一小时的验收。

Monitor 的 [运行原件](../_tools/monitor_checksums.json) 包含 uPlot、许可和两个 ARM 辅助程序。
原生库协议示例和机器码按路径及摘要复核，仅排除对应误报类别。

Dice 的第三方原件按[运行文件摘要](../_tools/dice_checksums.json)校验。
扫描仍检查全部文件。仅在路径和 SHA-256 同时匹配时，消除三个已审阅的误报来源。
Icepool 的模块说明命中认证模式，D3 的格式表达式和日期解析常量命中路径和时间，
cannon-es 的公开文献链接命中时间。文件改名、编辑或附加内容均恢复完整检查。
工作区、索引及 ZIP 使用同一规则，新增版本须重新审阅。保留第三方发布许可和声明。

## Git 文件管理

根目录 [通用规则](../.gitignore) 排除开发环境、缓存、编译中间文件、测试报告、
备份、调试数据、运行记录和归档。工程根的 `.claude/`、`.codex/`
以及各层级的 `node_modules/` 和 `playwright-report/` 均不入库。
根 `.agents/` 默认忽略，仅允许[项目登记的十六项](_guidance.md#专项流程)各自的
`SKILL.md` 普通文件入库。个人技能、旁置脚本、私有参数与同名前缀均不随工程分发。
已忽略的工作区内容仍受隐私检查，索引中的未登记技能文件即使强制添加也要报告。
项目技能和规范入口不进 ZIP，不给个人或全局技能目录写入任何内容。
各层级的 `credentials` 和 `secrets` 无论有无扩展名均忽略，同时忽略
`.git-credentials`、`.netrc`、`_netrc`、`.npmrc` 和 `.pypirc`。
工作区和索引按文件名检查这些敏感配置，空文件也会报告，报告隐藏原路径。
新增应用时复制
[应用规则模板](../_template/.gitignore)，并在应用内补充工具实际生成的路径。

为防止从设备复制的设置、密钥和恢复记录入库，模板和各应用均忽略应用根目录
下的 `data/` 和 `admin/`。AI Dashboard、Dice、Monitor 和 Pet 还忽略同级
`history/`。[Clash 的规则](../clash-go/.gitignore)还忽略旧版
`recovery/`。这些规则只匹配应用根目录的直接子目录，保留嵌套在资源和测试目录中
的同名目录。源码、正式资源和测试用例须可跟踪。Git 可跟踪 `_sdk/appbase.py` 和 `_sdk/appbase.pyi`，其他 SDK 文件忽略。应用 ZIP 排除整个 SDK 目录。各包在 assets 下保留主许可证和第三方声明。

[AI Dashboard 的规则](../ai-dashboard/.gitignore)在 `native/` 下排除 `bin/`、
`ai-dashboard`、`ai-dashboard.test` 和 `host`。保留 Go 源码、`go.mod`、
`go.sum` 和已核验的 `assets/bin/relay-armv7`。Monitor 保留 Rust 源码、
`Cargo.lock` 和两个设备助手。Pet 保留 ARM 核心与本机测试库，只有 ARM 核心入包。

Git 忽略所有层级的 `dist/` 目录及其全部内容，包括正式应用 ZIP。
根目录 `dist/` 仅用于存放本地发布包。工作区检查仍会读取这些包并校验其内容。
已跟踪或强制加入索引的发布包会触发检查失败，移出索引时保留本地文件。

| 路径 | Git 预期 |
| --- | --- |
| `dist/example-app-1.0.0.zip` | 忽略，仍需检查本地包内容 |
| `dist/example-app-1.0.0.zip.sha256` | 忽略 |
| `dist/example-app/main.py` | 忽略 |
| `example-app/dist/example-app-1.0.0.zip` | 忽略 |
| `example-app/runtime/state.json` | 忽略 |
| `voice-record/data/settings.json`、`voice-record/admin/owner.json` | 忽略 |
| `clash-go/data/current.json`、`clash-go/recovery/install.json` | 忽略 |
| `example-app/assets/data/icon.png`、`example-app/tests/admin/test_ui.py` | 允许 |
| `example-app/assets/icon.png` | 允许 |
| `example-app/tests/test_ui.py` | 允许 |

使用 `git check-ignore -v --no-index` 逐个核对路径。
[Git 忽略规则][ignore] 对已经跟踪的文件不会自动生效。
发现问题时先确认文件用途，清理受影响内容，复核索引和工作区的差异。

## 发布包检查

[归档检查模块](../_tools/app_archive.py) 只接收工程根目录
`dist/<app-name>-<version>.zip`。每个 ZIP 必须独立可安装。

[公共构建适配器](../_tools/shared_archive.py)在 ZIP 写入时将唯一的
`_shared/` 源码映射到应用下的 `shared/`。逐成员复核路径和摘要，排除源码树的
开发导入入口和公共测试。网页端口规则仅携带数字位图和源摘要，原始 IANA 表、联系人及登记日期不入库、不入包。历史开发 ZIP 保留、提示并参与检查，交付使用当前清单版本。

1. 按运行时白名单选择文件。顶层仅一个应用目录，包含 `app.json`、
   `main.py`、运行所需 Python 模块、`assets/` 资源及清单声明的安装脚本。
   同步验证图标和脚本的相对路径。排除隐藏文件、测试、文档、开发工具、
   缓存、数据库、其他压缩包及共享 SDK。
2. 从清单读取版本，与顶层目录、包标识和 ZIP 名称交叉核对。
   不接受重复条目、绝对路径、父目录跳转、软链接、加密或特殊文件。
   拒绝伪装为资源的 ZIP、嵌套归档和包首尾的异常附加数据。
3. 构建时按相对路径排序，使用 [ZipInfo][zipinfo] 创建新条目并保留格式的固定
   默认时间。明确设置运行权限。清空归档和成员注释及扩展字段，避免继承源文件
   的时间、属主和本机路径。
4. 检查中央目录和本地文件头的时间与扩展字段。逐个读取成员并校验完整性，
   对内部路径、内容和清单执行与工程一致的检查。无法解析、解压或核对的包
   不得放行。检查过程不解压到工作区。

以下示例展示构建脚本写入单个已审核条目的方式。`archive_name` 是带有
应用顶层目录的 POSIX 相对路径，脚本执行权限由已声明的安装清单决定。

```python
import zipfile


def write_member(
    archive: zipfile.ZipFile, archive_name: str, data: bytes, executable: bool
) -> None:
    """Writes one approved runtime file with normalized metadata."""
    entry = zipfile.ZipInfo(archive_name)
    entry.create_system = 3
    entry.external_attr = (0o100755 if executable else 0o100644) << 16
    archive.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)
```

## 验收与问题处理

[回归测试](../_tools/tests/test_privacy.py) 使用隔离的临时 Git 工程、
动态模拟数据和内存 ZIP。覆盖正常文件、边界路径、错误清单、敏感配置、
二进制字符串、图片标记、损坏包、双份文件头、强制添加和仅存于索引的内容。
临时工程在测试结束后自动清理，禁止把测试凭据或输出留在仓库。

本地已验证工作区检查、隔离 Git 索引检查和模拟应用包。使用 SDK 设计中的
清单与入口示例，按上述写入方式生成的临时发布包通过检查。每个正式应用交付前
还需重新核对实际资源、配置及最终 ZIP。

发现违规时先修复来源，重新构建受影响资源和压缩包，再复跑检查。
若真实凭据已经披露，需在相应服务中撤销或轮换。报告仅保留脱敏后的问题类别、
覆盖范围和验证结论。

[ignore]: https://git-scm.com/docs/gitignore
[zipinfo]: https://docs.python.org/3/library/zipfile.html#zipfile.ZipInfo
