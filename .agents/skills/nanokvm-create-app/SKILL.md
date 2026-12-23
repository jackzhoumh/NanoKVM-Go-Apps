---
name: nanokvm-create-app
description: 在 NanoKVM-Go-Apps 新增应用、接入官方 SDK、登记清单和构建检查。已有应用的小改动跳过。
---

# 创建独立触屏应用

仅限 NanoKVM-Go-Apps。先从 Git 根核对 `docs/AGENTS.md` 与 `_sdk/appbase.py`，
按影响范围读 `docs/<app>/AGENTS.md` 和同名设计。路径相对工程根。

## 初始化和登记

先确认新功能范围、分类、机型与命名。在 `docs/_sdk.md`、`docs/_privacy.md` 和现有应用
索引中查重。尚无专属规范时先建规范和同名详细设计，按公共十二章及并集规则补齐。

1. 应用直接位于顶层。目录以小写字母开头，限小写字母、数字和分词连字符。
   创建 main.py、README.md、tests/，复制 `_template/.gitignore` 和 `_template/app.json`。
   核五项非空及发布身份，app_id 末段连字符改下划线，敏感参数无默认值。
2. 使用原件 appbase，导入不启服务、设备或交互。按 SDK 装饰器、AppContext、主入口、
   ctx.run 和 tick(dt) 契约实现。先测无硬件导入，再测旋转、命中、异常释放和双端权限。
3. 独立安装，公共模块由构建器白名单随包提供。逐项登记持久根、日志、端口和系统资源，
   不借用其他应用或开发机。第三方依赖和新网页入口先按公共规则评审，禁止擅自扩展白名单。
4. 同步公共索引、专属规范与设计、SDK 清单、隐私规则、构建器和测试。新增源码规范入口时
   单独登记并审查精确链接和加载预算，不放宽已有路径检查。

## 验收

先跑 `python3 -B -m unittest _tools.tests.test_sdk -v`，再核设计、隐私和候选解包。
报告清单、资源归属、安装和卸载路径、已验证环境及缺口。未经授权不部署。
