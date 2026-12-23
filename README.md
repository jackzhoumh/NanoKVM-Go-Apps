# NanoKVM Go 应用

从本地 `dist/` 选择单个应用的 ZIP，通过设备应用管理页面安装。首次运行请按各应用说明检查设备能力和依赖。

- [AI Dashboard](ai-dashboard/README.md) 开发中，待 Go+ 完整验收，尚无安装包。
- [Clash](clash-go/README.md)
- [Dice](dice-go/README.md)
- [Monitor](monitor-go/README.md)
- [Voice Record](voice-record/README.md)
- [Pet](pet-go/README.md) 已接入 epet_core，提供 Go+ 内测包。

可离线查看[触屏操作](docs/screenshots/touchscreen-menus.html)和[桌面与窄屏网页](docs/screenshots/web-menus.html)。图库使用合成数据。

启动时检查当前所需能力，未启用项可在使用时验证。点击**强制复检**可跳过缓存并重测全部本机能力。操作位置见各应用说明。

本地开发先按 [SDK 获取与校验](docs/_sdk.md) 准备运行环境。

应用程序通过原厂 Apps 手动升级。Clash 可开启内核版本提醒，每次安装都需确认。
AI Dashboard 可单独更新价格数据库，详见[价目管理](ai-dashboard/README.md#价格数据库)。

## 许可证

AI Dashboard 的 Go 转发宿主和 RelayKit 组合按 AGPL-3.0 提供。其余自研代码采用 [Apache License 2.0](LICENSE)。第三方代码、派生文件、字体、模型、SDK 和素材保留其原有版权和许可。具体适用范围、来源与分发说明见[第三方许可声明](THIRD_PARTY_NOTICES.md)。
