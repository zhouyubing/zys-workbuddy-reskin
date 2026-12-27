# CHANGELOG · WorkBuddy 换肤（zys-workbuddy-reskin）

> 版本语义：**major** = 换肤机制或命令契约不兼容变更；**minor** = 新皮肤机制适配／新子命令；**patch** = 兼容性修复与文档校准。
> **补建说明**：本文件于 **2026-12-04** 按 git 提交（`05-Projects/GitHub/zys-workbuddy-reskin`，公开仓库）与工作日志回溯补建。2026-10-20 之前的版本号未逐一登记，按提交时序归入「未打标签阶段」。

---

## v1.6.0 · 2026-12-23

**性质**：minor——新客户端版本机制适配（WorkBuddy 5.13.2）与配色重建算法修正。

**依据（实机验证）**：5.13.2 安装结构版本化（`<WorkBuddy 安装根>/versions/<ver>/`、主程序 `WorkBuddy-app.exe`）；主题底稿由约 480KB 增至 2.6–2.9MB（4401 选择器 / 29697 变量），且大量使用 `hsl()` 高饱和浅色；官方主色 `#766538` 与定稿 `#A08A52` 同相导致色相偏移量为 0；冷启动 zip 回落机制已移除。

- `reskin.py`：安装目录探测兼容版本化布局与 `WorkBuddy-app.exe`；新增 `css_size_limit()` 按底稿动态放宽 CSS 体积上限；`official_base_css()` 优先取当前客户端目录的官方底稿；`hue_shift_css()` 支持 `hsl()`／`hsla()` 与小数 `rgb()`，新增「目标色相附近浅色去饱和 + 主色同相提亮」，并**排除文字色**（`color:` 与 `--*-text-*`/`--*-foreground*` 变量保持原明度，2026-12-24 修正深棕文字被提亮变淡的问题）；`detect_base_version()` 动态标注底稿版本。
- `patch_zip_cache.py`：兼容版本化安装路径；对 5.13.2+ 自动检测并优雅退出，不再关闭客户端或生成桌面修复图标。
- 文档：`SKILL.md`／`README.md` 校准 5.13.2 口径与面向用户文案；`references/mechanism-5.11.md` 增补 5.13.2 结论；补齐安装态 `LICENSE`，修复 README 版本徽章滞后（R-33）。

---

## v1.5.0 · 2026-11-28

**性质**：minor——运行时数据声明与版本自检。

- 新增 `edition.json`：声明运行时数据（`.env`、日志、备份、皮肤运行产物）不进渠道包与 GitHub 工作副本。
- 新增 `scripts/check_update.py`：只读、静默、5s 超时、缓存 24h，`--json` 可查。
- 标签 `v1.5.0`（`c84151e`）。

### 1.5.x 渠道专包（2026-11-29，未打标签）

- 专包剔除注入脚本 + `channel` 自声明。
- 开放平台要求版本严格递增，`1.4.10` 被拒 → 改 `1.5.1` 重新提交。

---

## v1.4.4 · 2026-11-27

**性质**：patch——产品定位调整。默认「切一次主题即生效」，缓存写入降为进阶用法。

---

## v1.4.3 · 2026-11-27

**性质**：patch——修复新用户首次使用阻断；明确平台能力边界。

---

## v1.4.2 · 2026-11-27

**性质**：minor——适配 5.11.3 双路径 + 方案 C 缓存写入；移除弃用的守护组件与运行残留。

- `scripts/reskin.py` 子命令收敛为 9 个：`check/detect/make/rebuild/apply/status/doctor/redo/rollback`（无 `repair`）。
- 清理开发残留（`.webp` 重复件、`.bak_hero`、原始素材 `source.png`），移入 `~/.workbuddy/_recycle/reskin-v140-backup-cleanup_20261127/`。

---

## v1.4.1 · 2026-11-27

**性质**：minor——适配客户端 5.11.3 双路径，解决「重启后皮肤回落」。

- 引入方案 C（zip 缓存写入），新增 `cmd_repair` / `_fixed_hero` / `validate_assets` / `patch_zip_cache`。
- 新建 `references/mechanism-5.11.md`（初版：无双路径、无缓存解法）。

---

## v1.4.0 · 2026-11-27

**性质**：minor——只覆盖磁盘（不含缓存改写）。

- 保留当晚补录的 5 款主题 key（`touwn6` 你好Ada / `touwoa` 达特茅斯之夏 / `touwaq` 小雪·钟鼓楼 / `touwht` 同心圆 / `touwj6` 折枝）。
- 备份：`05-Projects/_versions/zys-workbuddy-reskin-v1.4.0/`（**依据改动记录重建**，原始 15:5x 快照未留存）。

---

## v1.3.0 · 2026-10-20

**性质**：minor——双方案（省心 / 全自动）；适配客户端 5.8.3 官方底稿色相偏移。标签 `v1.3.0`（`7880d5e`）。

---

## 未打标签阶段 · 2026-09-11 ～ 2026-10-20

按提交时序登记（版本号未逐一记录）：

- **2026-09-22**：适配 WorkBuddy 5.6.2 皮肤机制 v2，新增 `rebuild` 重建命令（`9a4c1a6`）。
- **2026-09-15**：新增 `doctor` 健康自检与一键修复；修正皮肤失效判定（`87ee69a`）。
- **2026-09-11**：首版（Initial commit `9909c9d`）；同日补充效果示例截图与安装章节。

---

## 文档级变更（不升版）

- **2026-11-25**：README 顶部增「开源版」声明，划清开源版与付费版边界（`205f0d7`）。
- **2026-12-04**：README 补作者信息段（`author` / `author_email` / `author_url`，`e8db46d`）；同步 1.5.x 渠道配置与自检脚本、移除旧日志（`b290f5b`）。
- **2026-12-04**：frontmatter 增 `visibility: open`（`license: MIT` 不变）——开源许可 + 公开仓库，改为**显式声明**（此前依赖 `build_versions.py` 的「无字段→按 open」隐式推断）。不升版本号。
- **2026-12-04**：补建本 CHANGELOG。

---

## 记录缺口

- 1.0.0 ～ 1.2.x 的版本号与对应提交未能一一对应（早期未打标签）；本表以提交时序替代。
- `check_update.py` 在 1.5.0 引入时为旧版（无 `source` / GitHub 后端），按周老师口径**等下次迭代随版本刷新**。
