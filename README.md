# NanoKVM Go 应用

本轮六款仅面向 NanoKVM Go+，现有普通 Go 兼容路径保留。安装前请查阅[候选包核验表](docs/release-readiness.md)，按摘要核对本地 `dist/` 中的 ZIP，再通过原厂 Apps 安装。首次运行按各应用说明检查设备能力和依赖。

- [AI Dashboard](ai-dashboard/README.md) 可使用当前电脑会话版候选 ZIP。四家个人订阅尚未完成真实验收。
- [Clash](clash-go/README.md)
- [Dice](dice-go/README.md)
- [Monitor](monitor-go/README.md)
- [Voice Record](voice-record/README.md)
- [Pet](pet-go/README.md) 已接入 epet_core，提供本地候选包。

可离线查看[触屏操作](docs/screenshots/touchscreen-menus.html)和[桌面与窄屏网页](docs/screenshots/web-menus.html)。图库使用合成数据。

选择 **设置 → 完全退出** 后，在设备 Apps 重新打开应用，等待收尾和启动检查完成。
原有常驻功能按有效授权恢复。网页不会唤醒已退出的应用。
[网页快捷入口](docs/_shared.md#网页快捷入口)会跳到触屏显示的实际 HTTPS 端口。

启动时检查当前所需能力，未启用项可在使用时验证。点击**强制复检**可跳过缓存并重测全部本机能力。操作位置见各应用说明。

本地开发先按 [SDK 获取与校验](docs/_sdk.md) 准备运行环境。

应用程序通过原厂 Apps 手动升级。Clash 可开启内核版本提醒，每次安装都需确认。
AI Dashboard 可单独更新价格数据库，详见[价目管理](ai-dashboard/README.md#价格数据库)。

## 许可证

AI Dashboard 的 Go 转发宿主和 RelayKit 组合按 AGPL-3.0 提供。其余自研代码采用 [Apache License 2.0](LICENSE)。第三方代码、派生文件、字体、模型、SDK 和素材保留其原有版权和许可。具体适用范围、来源与分发说明见[第三方许可声明](THIRD_PARTY_NOTICES.md)。
