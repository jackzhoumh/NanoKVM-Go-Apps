# 共享 SDK 接入详细设计

所有应用使用同一套 [官方 Python SDK][base]。开发机引用固定版本的快照，
设备依靠启动器提供运行环境。应用安装包不携带 SDK。项目规则见
[开发规范](AGENTS.md)，接口说明见 [官方中文指南][guide]。

## 来源与完整性

当前版本来自 `sipeed/NanoKVM-Go-Apps` 的 `base` 分支，锁定到
[提交 `b47bee927ba0f78ff416e468bdb4db26302202e5`][pin]。
`_sdk/` 允许 Git 跟踪以下两份配对原件。缺失时从[固定提交][pin]取得并核验摘要。
原件不适用本项目的 Apache-2.0。该提交未见明确的再分发许可，公开分发前须核实上游授权。
设备启动器提供运行环境，应用 ZIP 继续排除 SDK。

- `appbase.py` 提供运行时实现。直接使用 Python 标准库
  和 Linux 设备接口，导入依赖 `fcntl`。
- `appbase.pyi` 提供公共类型声明，供编辑器、类型检查器
  和接口评审使用。业务代码只依赖公开接口。

在工程根目录执行 `sha256sum _sdk/appbase.py _sdk/appbase.pyi`。
SHA-256 应与下列内容一致，自动测试也读取这份清单。

```text
b261264ea9c602665ec401c2e0c661db53489f65e7a7208aee4502cb70b7e82e  _sdk/appbase.py
f7dbe7d3ceebb072d14f946f220efbf58eaf11d71627148b6f2e769115f25940  _sdk/appbase.pyi
```

本地按命令设置模块搜索路径，避免把开发环境路径写进应用。下面的检查不打开设备。

```sh
PYTHONPATH=_sdk python3 -B -c 'import appbase; print(appbase.AppContext)'
```

## 应用发现与配置

[官方主分支][catalog] 展示独立的顶层应用目录。安装后，应用目录位于
`launcher.apps_dir` 下，默认是 `/kvmcomm/apps`。启用 `launcher.enabled`
后，启动器扫描直接子目录。目录名不能以 `_` 开头，须包含普通文件
`main.py` 及合法的 `app.json`。清单变更后允许启动器完成周期性刷新。

新建应用时复制 [清单模板](../_template/app.json) 到应用目录。将
`<display_name>` 换成显示名称，`<app_name>` 换成目录名中所有连字符改为
下划线后的结果。目录 `example-app` 的清单示例如下。

```json
{
  "app_id": "io.github.jackzhoumh.example_app",
  "name": "Example",
  "creator": "Zhou Minghao",
  "create_time": "unspecified",
  "version": "1.0.0"
}
```

五个字段均为非空字符串。SDK 要求倒置域名的末段与应用目录匹配。
本项目固定使用 `io.github.jackzhoumh.` 前缀，`creator` 必须与模板完全一致。
调整显示名称或升级版本时保持包标识稳定。`create_time` 保留中性占位值。
当前 SDK 接受上述清单，目标固件的安装表单还需实测。

可选字段 `desc`、`category`、`icon` 分别描述用途、分类和图标。
`icon` 使用应用内相对资源路径。仅在需要时声明 `pre_script` 或
`post_script`，安装器以高权限执行。脚本应可重复执行，检查退出状态，
对自身创建的资源设计清理流程。前置失败会阻止安装，后置失败会移除新应用目录，
目录外的副作用需由脚本处理。

部署参数放在 `app.json` 的 `env` 对象中。键为环境变量名，值为配置对象。
SDK 按名称读取进程环境，变量不存在时读取 `value`，结果为空时使用
`default`。必填项缺失时装饰器抛出异常。应用只读 `ctx.env`，敏感项由
设备配置表单注入，禁止在清单、独立配置、日志及界面错误中泄露实际值。

## 入口与生命周期

启动器将共享目录加入 `PYTHONPATH`，设置屏幕方向，切换到应用目录并启动
入口脚本。应用代码不修改模块搜索路径。与入口脚本分离的模块通过模块自身位置
解析资源，避免依赖调用者当前目录。

```mermaid
flowchart TD
    A[启动器选择应用] --> B[导入入口模块]
    B --> C{清单与环境校验}
    C -->|失败| D[返回配置错误]
    C -->|通过| E{是否直接运行}
    E -->|仅导入| F[读取元数据]
    E -->|运行| G[SDK 创建显示和触摸对象]
    G --> H[调用 main 并传入 AppContext]
    H --> I[事件分发与帧循环]
    I -->|返回或异常| J[应用清理自有资源]
    J --> K[SDK 关闭触摸和显示设备]
    K --> L[主机恢复界面]
```

标准入口如下。装饰器在导入阶段读取清单并暴露 `main.__app_info__`，
调用包装后的入口才会接触真实设备。

```python
import appbase


@appbase.app()
def main(ctx: appbase.AppContext) -> None:
    """Draws a counter at the logical center of the display."""
    elapsed = 0.0

    def tick(dt: float) -> None:
        nonlocal elapsed
        elapsed += dt
        ctx.fb.clear(appbase.BLACK)
        ctx.fb.text_center(
            ctx.width // 2, ctx.height // 2, str(int(elapsed)), appbase.WHITE, 2
        )

    ctx.run(tick, fps=5)


if __name__ == "__main__":
    main()
```

| 接口 | 输入和行为 |
| --- | --- |
| `ctx.run` | 按帧分发手势、调用 `tick(dt)`、提交缓冲并限帧 |
| `ctx.poll()` | 返回本轮未读取的 `(kind, x, y)`，坐标为按下点 |
| `ctx.taps()` | 只返回点击坐标，其他手势被消费 |
| `ctx.button` | 绘制按钮并返回用于命中检测的 `Rect` |
| `ctx.fb` | 提供 RGB565 绘制、文字、精灵和缓冲操作 |
| `ctx.flush()` | 手动提交后备缓冲，使用 `ctx.run` 时由 SDK 负责 |

`tick` 的 `dt` 是单调时钟测得的秒数，显式返回 `False` 会在本帧提交前结束。
`on_tap(x, y)` 与 `on_swipe(kind, x, y)` 在绘制前执行。已使用回调时避免
在同一帧再次轮询。主循环仅更新状态和绘制，后台任务通过有界队列传递结果。
使用 `try/finally` 释放自有文件、网络连接和工作线程。禁止重复开关 SDK 设备。

## 显示、触摸与硬件差异

### 触屏菜单速查

六款应用触屏首页右下角统一固定 **设置**，设置首页统一六组入口（运行设置、网页访问、存储日志、启动检查、功能设置、应用维护）与底部独立警示色 **完全退出**。在 **设置 → 网页访问** 查看并点按端口，保存后下次服务启动生效；在 **设置 → 应用维护 → 卸载** 执行卸载前清理。
通过[路径快捷入口](_shared.md#网页快捷入口)访问时，按触屏指纹核对跳转后的应用证书。
完全退出后请从 Apps 重新进入，等待旧实例收尾。网页只连接运行中的应用。
Clash 优先复用已授权管理地址；AI Dashboard 安装后可通过 `/ai/` 跳转。

| 应用 | 界面与菜单 | 卸载入口 | SDK 触屏 | 网页对照 |
| --- | --- | --- | --- | --- |
| Clash | [主屏与菜单树](clash-go/clash-go.md#触屏菜单树) · [网页端](clash-go/clash-go.md#网页界面与菜单) · [性能实测](clash-go/clash-go.md#本机与浏览器性能实测) | [设置 → 应用维护 → 卸载](clash-go/clash-go.md#退出与卸载) | [35 张画面](screenshots/touchscreen-menus.html#clash) | [27 组](screenshots/web-menus.html#clash) |
| Voice Record | [主屏与菜单树](voice-record/voice-record.md#触屏菜单树) · [网页端](voice-record/voice-record.md#网页界面与菜单) · [性能实测](voice-record/voice-record.md#本机与浏览器性能实测) | [设置 → 应用维护 → 卸载](voice-record/voice-record.md#存储网页与卸载) | [27 张画面](screenshots/touchscreen-menus.html#voice) | [11 组](screenshots/web-menus.html#voice) |
| Dice | [主屏与菜单树](dice-go/dice-go.md#触屏菜单树) · [后台运行](dice-go/dice-go.md#状态转换与退出语义) · [网页端](dice-go/dice-go.md#网页界面与菜单) · [性能实测](dice-go/dice-go.md#本机与浏览器性能实测) | [设置 → 应用维护 → 卸载](dice-go/dice-go.md#存储清理与卸载) | [75 张画面](screenshots/touchscreen-menus.html#dice) | [16 组](screenshots/web-menus.html#dice) |
| Monitor | [设备与采样](monitor-go/monitor-go.md#触屏菜单树) · [网页](monitor-go/monitor-go.md#网页界面与菜单) | [设置 → 应用维护 → 卸载](monitor-go/monitor-go.md#部署事务与卸载边界) | [35 张画面](screenshots/touchscreen-menus.html#monitor) | [15 组](screenshots/web-menus.html#monitor) |
| Pet | [家园与菜单](pet-go/pet-go.md#触屏菜单树) · [网页](pet-go/pet-go.md#网页界面与菜单) | [设置 → 应用维护 → 卸载](pet-go/pet-go.md#部署事务与卸载边界) | [51 张画面](screenshots/touchscreen-menus.html#pet) | [19 组](screenshots/web-menus.html#pet) |
| AI Dashboard | [账号与路由](ai-dashboard/ai-dashboard.md#触屏菜单树) · [网页](ai-dashboard/ai-dashboard.md#网页界面与菜单) | [设置 → 应用维护 → 卸载](screenshots/touchscreen-menus.html#shot-ai-uninstall) | [180 张画面](screenshots/touchscreen-menus.html#ai) | [22 组](screenshots/web-menus.html#ai) |

单台 Go+ 的[实体触屏反馈和连接时间](startup-field.md#实体触屏与用户反馈)
与合成点击分列。四款应用可进入本地菜单或设置。Clash 首次点击未观察到检查请求，
再次点按进入接口选择。后续面板绘制优化与双端界面统一在 SDK 内存帧缓冲复测，未替代实体结论。

[触屏图库](screenshots/touchscreen-menus.html)与[网页图库](screenshots/web-menus.html)收录六款应用的画面。
触屏收录 370 个 SDK 页面和 5 张补充图，含 1,032 个跳转热区。相同画面保留各自操作路径，共用图像数据。
网页按应用和功能匹配 108 组桌面与窄屏截图。两份 HTML 可分别复制后离线打开，规划示意另行标明。
应用入口沿用分类锚点。画面链接使用稳定的 `#shot-画面标识`。点开网页卡片可切换原图和桌面窄屏对照。
[归档工具](../_tools/gallery.py)按解码像素去重，保留标题与热区。用
`PYTHONPATH=. python3 -B _tools/gallery_check.py` 核验全部嵌入图和离线导航。
插图由应用调用 SDK 在模拟帧缓冲中绘制。可按按钮文字搜索，点按卡片放大画面或沿高亮按钮跳转。
另见 [AI Dashboard 菜单树](ai-dashboard/ai-dashboard.md#触屏菜单树)与
[离线界面示意](screenshots/ai-dashboard/touchscreen-menus.html#touch)。示意图使用合成数据，未计入 SDK 画面。
Clash 另见[订阅用量](clash-go/clash-go.md#触屏订阅用量)和[网络与自启](clash-go/clash-go.md#网络与自启)，录音另见[声道配置](voice-record/voice-record.md#录音设置与声道配置)。
也可[对照六款应用的卸载步骤](screenshots/touchscreen-menus.html#uninstall)。
最后一帧演示清理中。成功时 tick 或 draw 当帧返回 False，进入应用 finally 和 SDK 退出路径。
无需点返回，也不等待倒计时。原厂移除、管理员清理或快速换包时，旧面板自行退出，
详见[面板归属与停服](_shared.md#面板归属与停服)。
预览只切换本地画面。地址、指纹、音源、骰面、软件包和容量均为示例，不能代替设备测量。

[Pet 双端设计预览](screenshots/pet-go/touchscreen-menus.html#pet)独立于上述图库。
初版由 **菜单 → 设置 → 网页** 查看和修改首选端口（默认 19376），核对实际地址与 `/pet/`。
当前 SDK 在松手后提供点击或滑动。触屏两次点击录音和网页按住说话仍为规划。
预览图由浏览器生成，不计入 SDK 帧缓冲样本。

### 屏幕尺寸与旋转

`APPBASE_FB_DEVICE`、`APPBASE_TOUCH_DEVICE` 默认分别为 `/dev/fb0`、
`/dev/input/event0`。`APPBASE_FB_ROTATE` 由主机设置，未指定时默认零度。
绘图与触摸共享旋转后的逻辑坐标，禁止对 SDK 已转换的触摸事件二次旋转。

SDK 探测物理尺寸和行跨度。官方指南描述的面板为 284 × 240，物理左侧
14 列不可见。该面板的布局参考下表，不能把参考尺寸写死在业务逻辑中。

| 旋转角 | 逻辑尺寸 | 隐藏边 | 可见区域的半开区间 |
| --- | --- | --- | --- |
| 0° | 284 × 240 | 左 | x ∈ [14, 284)，y ∈ [0, 240) |
| 90° | 240 × 284 | 下 | x ∈ [0, 240)，y ∈ [0, 270) |
| 180° | 284 × 240 | 右 | x ∈ [0, 270)，y ∈ [0, 240) |
| 270° | 240 × 284 | 上 | x ∈ [0, 240)，y ∈ [14, 284) |

布局使用 `ctx.width`、`ctx.height` 和 `ctx.fb.rotate`。以边缘标记和
触摸命中在目标固件上核对实际可见区域，记录与官方参考的差异。
内置文字为 8 × 8 位图，只支持整数倍缩放，中文应用需另行验证字形资源。

点击与滑动通过 `TAP`、`UP`、`DOWN`、`LEFT`、`RIGHT` 区分。
按官方指南，主机保留左右边缘退出区域，默认各 40 像素。向内滑动达到
屏宽八分之一可触发主机确认框。松手后再确认退出或取消，应用不得争抢该手势。
触摸设备不可用时，启动器可能拒绝启动，直接使用 SDK 时也可能读到空事件。

[基础版和增强版][device] 共享双核 Cortex-A53 及触摸交互方式。
Go 的 256 MB、Go+ 的 512 MB 为整机总内存。按实际剩余资源限制缓存、
帧率和并发度，避免整帧对象反复分配。依赖 Go+ NPU 的功能先探测能力，
在 Go 上关闭专属入口或提供轻量实现。具体资源指标由应用实测给出。

## 验证与升级

1. 在 Linux 本机运行 `python3 -B -m unittest discover -s _tools/tests -v`。
   核对文件摘要、公开类型、清单读取、无硬件导入和模拟显示坐标。
2. 对目标应用执行语法、单元、资源路径及 [发布包检查](_privacy.md)。
   对缺失配置、接口不兼容、网络中断和退出中断执行异常测试。
3. 核实目标设备共享 SDK 支持所需接口。通过设备 Apps 页面运行，检查方向、
   触摸、文字、颜色、退出确认和主界面恢复。不要在主界面运行时并发直启应用。
4. 升级前解析官方 `base` 的提交号，对照变更审查运行时与类型声明。
   用该提交的两份原件一起替换，复算摘要，更新本页链接、约束和受影响的应用文档。
   回归失败时恢复上一套配对文件及对应版本记录。

## 验证状态

[本机测试](../_tools/tests/test_sdk.py) 已验证上述摘要、声明中的公开符号与方法、
示例清单和入口语法、配置只读性、模块导入时机及模拟设备清理。
以临时文件模拟 framebuffer，四个方向的绘制坐标均能映射回原逻辑触摸点。
尚未验证 Go 或 Go+ 的实际可见区域、触摸手势、性能、安装与退出恢复。

[base]: https://github.com/sipeed/NanoKVM-Go-Apps/tree/base
[pin]: https://github.com/sipeed/NanoKVM-Go-Apps/tree/b47bee927ba0f78ff416e468bdb4db26302202e5
[guide]: https://github.com/sipeed/NanoKVM-Go-Apps/blob/base/README_zh.md
[catalog]: https://github.com/sipeed/NanoKVM-Go-Apps
[device]: https://wiki.sipeed.com/hardware/zh/kvm/NanoKVM_Go/introduction.html
