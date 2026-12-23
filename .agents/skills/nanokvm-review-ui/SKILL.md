---
name: nanokvm-review-ui
description: 检查 NanoKVM 的触屏和网页布局、命中、弹窗、分页、截图与双端状态。纯算法变更无需界面巡检。
---

# 核验触屏与网页

仅限 NanoKVM-Go-Apps。先从 Git 根核对 `docs/AGENTS.md` 与 `_sdk/appbase.py`，
按影响范围读 `docs/<app>/AGENTS.md` 和同名设计。路径相对工程根。

## 交互验收

按 `docs/_sdk.md` 和 `docs/_shared.md` 的双端界面规则列出入口、调用来源、动作与权限。

1. 保持应用配色，核对右下设置、六组顺序、独立开关和警示色完全退出。
   旋转 0、90、180、270 度。左右 40 px 退出区不可占用。按可见 Rect 实测普通键
   48×40、键盘 36×36 px 下限，至少间隔 4 px，普通最多三列、键盘四列。
2. 点中心、边界及间隙，换页清旧热区。空和单页不翻页，多页正反各两轮首尾循环。
   返回恢复原页与选中项。上页、返回、下页禁变确认键，触屏取消并入返回。逐页审批不能跳过。
3. 浏览器离线核验 1280、375、320 px 宽度。键至少 44×44 CSS px，间隔至少 6 px。
   检查遮挡、横溢、换行、草稿、修订冲突与隐藏停采。已知页数循环，Dice 历史保留游标。
4. 用合成数据更新 `docs/screenshots/touchscreen-menus.html` 和
   `docs/screenshots/web-menus.html`。按真实命中区映射，保留其他应用卡片和导航。
   危险热点只演示跳转。网页桌面、窄屏成对，清除元数据，复查截图中的地址和凭据。

## 复现与输出

`python3 -B _tools/verify_ui_contract.py --gallery` 检查模拟触屏。
`python3 -B _tools/verify_web_contract.py` 检查网页，另用
`python3 -B -m _tools.gallery_check` 验证离线图库。分端报告最小尺寸、误触、重连、
失败页面和未测项。模拟点击不能证明实体触摸通过。
