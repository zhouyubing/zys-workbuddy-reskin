---
name: zys-workbuddy-reskin
slug: zys-workbuddy-reskin
display_name: WorkBuddy 换肤
displayName: WorkBuddy 换肤
display_name_en: WorkBuddy Reskin
description: WorkBuddy 借壳换肤：把用户提供的图片做成主题皮肤（官方 skin.v2.css 底稿模式＝自动取色映射 + 全色值重映射 + 背景图本地引用，适配 5.11.3 及 5.13.2+），覆盖到 WorkBuddy 官方内置主题的资源目录（appearance-resources），用户在 设置→外观 选中该主题即通过官方合法路径应用自定义皮肤，选中即生效（5.13.2+ 无冷启动回落；5.11.x 冷启动需再点一次主题）。内置健康自检（doctor 子命令），可检测皮肤因官方更新主题而失效的情况并一键修复。当用户说 「换肤」「换主题」「WorkBuddy 皮肤」「换个背景主题」「reskin」「回滚换肤」「换肤重做」「皮肤失效」「皮肤没了」「换肤失效了」「皮肤变回原版」 或想用自己的图片美化 WorkBuddy 界面时使用。纯 Python 实现，无需 CDP/调试端口，覆盖后切主题即生效。
description_zh: WorkBuddy 换肤：把任意一张图片变成 WorkBuddy 桌面端的官方主题皮肤，借壳官方内置主题生效，选中即生效；内置失效自检与一键修复。
description_en: Turn any image into a WorkBuddy desktop theme skin by hijacking a built-in theme's local resources; applies on theme selection. Includes a health check that detects and repairs skins broken by official theme updates.
examples_zh:
  - 用这张照片帮我换个 WorkBuddy 皮肤
  - 我的皮肤失效了，帮我修复一下
  - 把皮肤回滚成官方原样
examples_en:
  - Turn this photo into a WorkBuddy skin
  - My skin stopped working — please fix it
  - Roll back to the official theme
summary: 把任意一张图片变成 WorkBuddy 桌面端的官方主题皮肤，借壳官方内置主题生效、选中即生效；内置失效自检与一键修复。
category: design
version: 1.6.0
author: 周永三
author_email: izhouyongsan@agent.qq.com
author_url: https://zhouyongsan.cn
license: MIT
visibility: open            # 开源许可：公开仓库，MIT 分发
tags: [WorkBuddy, 换肤, 主题, 皮肤]
agent_created: true
---

# WorkBuddy 换肤（ZYS WorkBuddy Reskin）

把用户的图片变成 WorkBuddy 的官方主题皮肤。原理是「借壳」：WorkBuddy 内置主题缓存于
`~/.workbuddy/appearance-resources/theme-<key>-<updatedAt>/`，主进程命中本地目录即返回、
**不校验内容与云端 zip 的一致性**。把自包含皮肤 CSS 覆盖进去，用户在官方设置里选中该主题，
皮肤即通过官方合法路径生效。此路线已经过本机 5.5.4 版本完整验证（2026-09-09），
并于 5.5.6 复验（2026-09-11：预检通过、已换壳主题目录存活）。

**★ 5.13.2 适配（2026-12-23 实机验证，当前版本口径）**：客户端安装结构版本化为
`<root>/versions/<ver>/resources/app.asar`，主程序改为 `WorkBuddy-app.exe`；官方主题底稿
由约 480KB 膨胀至 **2.6–2.9MB**（4401 选择器 / 29697 变量），且大量使用 `hsl()` 高饱和
浅色。四项同步适配：① 安装目录探测兼容版本化布局；② CSS 体积上限按底稿动态放宽；
③ 官方底稿优先取当前客户端目录（不再误用旧备份）；④ 配色映射扩展至 `hsl()` 与
「主色同相提亮／浅色去饱和」。同时 **5.13.2 已取消冷启动 zip 回落**，磁盘覆盖后选中主题
即生效且无回落，无需 `patch_zip_cache.py`（该脚本对 5.13.2+ 自动优雅退出）。
失效仍主要发生在「打开外观面板触发 `updatedAt` 刷新 → 目录名变化」时，`doctor` / `repair` 可修。

**5.11.3（2026-11-27 源码级复验 + 实机验证，历史口径）**：主进程改为**只读 `<dir>/skin.v2.css`**，
读到即返回、不联网比对，且**切换主题当天即生效、无需重启**。皮肤失效只发生在「官方重发
主题包导致目录名里的 `updatedAt` 变化」时。同时暴露两处新细节：
① 缓存位仍为 8 个，而主题已增至 **13 款**，LRU 按**目录 mtime** 淘汰，而覆盖文件不改目录
mtime → 必须主动 `os.utime()` 保活（`overwrite_css` 已内建）；
② CSS 存在双上限——主进程 1MB、localStorage 首帧快照 **512KB**，实用红线仍是 500KB。
完整机制见 `references/mechanism-5.11.md`（旧 `mechanism-5.8.md` 的「当前主题本地无效」结论已作废）。

## 工具

单文件 CLI：`scripts/reskin.py`（纯 Python 标准库；仅 `make` 需要 Pillow）。

| 子命令 | 作用 |
| --- | --- |
| `check` | 环境预检：平台/安装目录/客户端版本/外观功能支持（只读；exit 0=支持 3=不支持） |
| `detect` | 探测外观缓存目录、列出主题/映射/替换状态（只读，内置预检） |
| `make --image <图> --name <英文名>` | 压缩图片+自动取色+生成 CSS → `skins/<name>/` |
| `rebuild --name <名> [--from-official] [--apply]` | 用已有 hero 与配色重建 CSS。**`--from-official` = 以官方底稿做整体色相偏移**（5.11.3 底稿含 810 选择器 / 813 变量；hero 以 `local-file` 写入目标目录，CSS 不再随图膨胀） |
| `apply --name <名> --all-carriers` | **默认**：写入全部可见主题（重启后切任意其他主题即可恢复） |
| `apply --name <名> --theme-key <key> --single` | 单主题模式（仅写指定主题，高级用户/多皮肤分配） |
| `repair --name <名> [--dry-run]` | **一键修复（面板刷新后首选）**：把 manifest 同步到最新主题目录 → 用 5.11.3 官方底稿重建 → 覆盖。解决「底稿过期 / hero 路径失效」两类隐性故障 |
| `patch_zip_cache.py` | **修「重启后皮肤回落」**：把 CacheStorage 里该主题的 zip 换成我方 CSS 包。会关闭并带调试端口重启客户端，完成后需再正常重开一次。官方重发主题包后重跑即可 |
| `status` | 查看已安装壳状态（按该主题**最新目录**判定，非 manifest 记录目录） |
| `doctor [--fix]` | 健康自检：扫描全部皮肤并报告失效原因；`--fix` 一键修复（覆盖前自动备份） |
| `redo --name <名> [--dry-run]` | 重新覆盖到**全部 carrier** 的当前最新目录（官方更新/LRU 淘汰后） |
| `rollback --name <名>` | 从备份**逐个恢复全部 carrier** 为官方原样 |

运行方式：`python <skill目录>/scripts/reskin.py <子命令>`。Python 优先用 WorkBuddy 自带的
（`~/.workbuddy/binaries/python/versions/*/python.exe`），兜底系统 `python`。

## v1.4.0 行为规则（最高优先级，必须先判断再动手）

### 入口判断

```
用户调用
├─ 未提供图片 / 未明确要皮肤 → 【规则3】输出完整教程，不写任何文件
└─ 提供图片 / 明确要皮肤
    ├─ 无已有皮肤 → 【规则1】制作（make 取色 → rebuild --from-official）→ 输出【4.1】
    └─ 已有皮肤   → 【规则2】新增皮肤：旧皮肤留原壳，新皮肤接管新壳 → 输出【4.1】

用户说「让它开机就生效 / 不想每次点主题 / 开机自动是皮肤」
  → 5.13.2+ 已默认无冷启动回落，无需额外部署；仅 5.11.x 按【规则1b】处理
```

**主题数量口径（必须准确，勿说 8 个）**：
- 目录数（含重复版本、过期残留）≠ 可见主题数
- **面向用户一律说「可见主题」**（5.11.3 共 **13 款**皮肤主题：旧版 3 款——经典QQ、涟漪、有风；
  新版 10 款——洄游、奇思妙想、晴天牧场、语翼、异人之下游戏-传承等）
- **缓存位只有 8 个 < 主题 13 款**：默认只保 1 个壳（`apply --theme-key <key> --single`），不要默认铺满
- 内置「浅色/深色」不落盘、不可写入，不计入

### 规则 1：初次换肤（标准两步，缓存写入属可选项）

1. `make --image <图> --name <英文名> --theme-key <壳key>`：压缩壁纸、自动取色，
   落在 `skins/<名>/`。**必须带 `--theme-key`**——它决定用哪个主题的官方底稿取色。
2. `rebuild --name <名> --from-official --theme-key <壳key> --apply`：以该主题**当前客户端**
   官方 `skin.v2.css` 为底稿（5.11.3 为 810 选择器；5.13.2 达 4401 选择器 / 29697 变量）
   → 全色值映射（含 hsl）→ 壁纸以 `local-file` 指向技能目录内固定路径 → 覆盖并保活目录。

- **到此即为交付**：请用户在「设置 → 外观」点一下该主题，界面立即生效。
- **默认只写 1 个壳**（缓存位 8 < 主题 13 款）。
- 完成后输出 **4.1 文案**。
- **不要默认执行缓存写入**。5.13.2+ 已无冷启动回落；仅 5.11.x 且用户明确要求「开机就自动是皮肤」时才进入规则 1b。

### 规则 1b：开机自动生效（进阶，仅在用户主动要求时）

1. `python scripts/patch_zip_cache.py --create-launcher`：在桌面生成「WorkBuddy皮肤修复.bat」
2. `python scripts/patch_zip_cache.py`：写入冷启动缓存 —— 会关闭并带调试端口重启客户端，
   **完成后需再正常重开一次**才生效。

- **仅 Windows**。macOS 上该脚本会优雅退出并提示「重启后手动切一次主题」，不报错、不改文件。
- 实现原理（缓存键、写入方式）见 `references/mechanism-5.11.md`，**不要对用户解释这些**。

### 规则 2：新增皮肤（不是替换）

- 新皮肤走同一套两步：`make` → `rebuild --from-official --apply`
- 旧皮肤的 `keep_shell` 原样保留，新皮肤接管一个新的壳
- 完成后输出 **4.1 文案**


### 规则 3：无图先给教程

只输出 **4.2 文案**，**不执行任何写盘操作**。

---

### 4.1 换肤完成后的注意事项（原样输出）

> **换肤完成 ✅**
>
> 皮肤已经装好了。接下来这一步请做一次：
>
> **打开「设置 → 外观」，点一下您的皮肤主题** —— 界面会立刻变成您的风格。
>
> ---
>
> **一、以后重新打开 WorkBuddy**
>
> 5.13.2 及以上版本会直接进入您的皮肤，无需每次再点主题；
> 5.11.x 旧版重新打开后需再点一次主题。
>
> **二、其他**
>
> - 想换一张图 → 直接发新图，说「用这张」；
> - 想恢复成官方样子 → 说「**还原官方**」；
> - 打开外观面板或 WorkBuddy 大更新后皮肤没了 → 说「**修复皮肤**」。

---

### 4.2 初次使用 · 完整教程（原样输出）

> **这个技能是做什么的？**
>
> 给它一张图，它把 WorkBuddy 的界面换成这张图的风格——背景图 + 整套配色一起变。
> 换成什么样，随时可以改；不满意随时能还原。
>
> ---
>
> **一、怎么用**
>
> 1. 发我一张图片，说「**用这张做皮肤**」；
> 2. 等我做完，打开「**设置 → 外观**」，点一下这个主题——界面立刻变；
> 3. 以后重新打开 WorkBuddy 会直接进入皮肤（5.13.2+）；
>    旧版 5.11.x 需再点一次主题。
>
> ---
>
> **二、这个技能还能做什么**
>
> | 您想要 | 怎么说 |
> |---|---|
> | 换一张图 | 发图 +「用这张」 |
> | 再加一套皮肤（保留原来那套） | 发新图 +「再加一套」 |
> | 调整颜色 | 告诉我想要的色调，或直接说「换成暖金/深蓝」 |
> | 恢复官方原样 | 「还原官方」 |
> | 检查皮肤是否正常 | 「检查一下皮肤」 |
> | WorkBuddy 更新后修复 | 「修复皮肤」 |
>
> ---
>
> **三、出问题怎么办**
>
> | 情况 | 处理 |
> |---|---|
> | 打开外观面板或更新后变回原版 | 跟我说「修复皮肤」 |
> | 点了主题还是原版 | 跟我说「检查一下皮肤」 |
> | WorkBuddy 更新后皮肤没了 | 跟我说「修复皮肤」 |
> | 界面颜色不对/图片没显示 | 跟我说「修复皮肤」，或发新图重做 |
> | 想彻底恢复官方 | 说「还原官方」，我会清理干净 |
>
> **图片建议**：横版、明亮、主体清楚的风景或人像，效果最好。

---

## 首次流程（用户首次触发「换肤」）

1. **环境预检（必须最先做）**：运行 `check`（只读，exit 0=支持 / 3=不支持），按 `verdict`
    分支处理：
    - `supported` → 继续，把预检结论（客户端版本、已缓存主题数）告知用户；
    - `unsupported_platform` → 告知用户：本 skill 仅适用 WorkBuddy **桌面端**（Windows/macOS），
        **小程序端与手机 App 端没有外观主题功能、也无法运行本 skill**；
    - `install_not_found` → 请用户确认已安装桌面版，或用 `--install-dir` 指定 WorkBuddy.exe
        所在目录后重跑；
    - `client_too_old` → 告知：外观（主题皮肤）功能自 **5.5.3** 版本起提供，当前客户端版本
        过低，请先升级 WorkBuddy 桌面端后再来换肤，**流程到此终止**；
    - `supported_not_activated` → 客户端支持但从未用过主题：请用户打开 设置→外观——
        ① 有主题入口 → 随意选中一款主题后重跑 `detect`；② 无外观入口 → 云端灰度未放开或
        账号非个人版（**外观功能仅对个人版开放**，企业版/ultimate/exclusive 不支持）。
        注意：`check` 用「app.asar 特征检测」而非仅版本号判断（版本号可能读不到或被改名），
        两者并用；即使版本够，云端灰度开关（EnableAppearance）与企业版限制仍可能关闭该功能，
        所以 `supported_not_activated` 的引导必须交给用户自查外观入口。
2. **引导与说明**：向用户介绍本 skill 的能力与注意事项（见下），然后运行 `detect`。
3. **选壳（单选）**：向用户提供官方长期主题选项，**单选**：
   「经典QQ、涟漪、有风、同行、伙伴」。
   映射**已实测建档、全部 confirmed**（`tkboqn`=经典QQ、`tkbdzr`=涟漪、`tkbera`=有风、
   `tkbe90`=**洄游**、`tkbdx8`=**奇思妙想**、`touwkh`=晴天牧场、`touwls`=语翼、
   `tozk1u`=异人之下游戏-传承〔限时〕），直接按 `detect` 输出匹配即可，
   **不要再依据子皮肤资源名（qqblue/green/mint/purple/blue-video-fallback）反推主题名**——
   此推断法已于 2026-09-11 经用户实测证伪。
   显示 `unknown`（未建档主题）时，看 `detect` 给出的「本地目录自述名」并向用户确认，
   或让用户在 设置→外观 点选一次目标主题（触发缓存下载、目录 mtime 更新），
   重新 `detect` 后按 mtime 最新者判断。
    **若目标主题目录不存在 → 提示用户先启用一次该主题**（切回浅色主题非必须，但建议统一
    验收起点）。**限时联名主题（张韶涵/Jane金/激战金秋）一律不推荐**，官方可能下架致壳失效。
4. **收图**：请用户提供一张图片，参考建议：**明亮、低饱和的风景或人像图**；横版最佳
    （≥1600px 宽更清晰，过大也没关系会自动压缩）；避免大面积纯色或深色调图片。
    图片复制到 `skins/<英文名>/`（`make` 自动完成，不修改用户源文件）。
5. **制作**：运行 `make --image <图> --name <名> --theme-key <第 3 步选定的壳 key>`。自动取色基于图片主色（accent 主色、secondary 邻近色、
    surface 提亮至 L≥0.93、text 深色并校验对比度 ≥7:1，任一环节失败回退内置暖金默认值），
    并沿用已定稿的透明度参数（首页透明、会话页 33% 薄纱、菜单栏/标题栏不透 hero、侧栏磨砂）。
    CSS 总体积自动压到 500KB 内（官方上限 512KB）。把生成的四色汇报给用户，允许手动指定
    （`--accent` 等参数）后重跑。
6. **生成并覆盖（5.11.3 必用底稿模式）**：运行
    `rebuild --name <名> --from-official --theme-key <壳key> --apply`。
    以该主题官方 `skin.v2.css` 为底稿（810 选择器全覆盖）→ 色相偏移 → 壁纸以 local-file
    指向技能目录内固定路径 → 覆盖并保活目录 mtime。**首次覆盖自动整目录备份到 `backups/`**。
    **底稿来源**：`backups/` 优先；新装用户为空时自动从本机主题缓存取官方原版并备份。
    然后输出验收指引（见下）。
7. **（可选，仅 Windows）生成桌面修复入口**：`python scripts/patch_zip_cache.py --create-launcher`。
    生成「WorkBuddy皮肤修复.bat」，供用户以后遇到「重启后变回官方」时双击使用。
    不生成也能用，只是需要用户记住命令行。

### 验收指引（apply / redo 成功后必须完整输出，防用户失去上下文）

```
1. 设置 → 外观：点一下「<所选主题>」即可生效（无需重启）
2. 验收：首页、会话页、设置面板应一致呈现您提供的图片与配色
3. 以后用原版快捷方式正常启动；重新打开后需再点一次主题
   （若用户要「开机就自动是皮肤」，走规则 1b 部署进阶方案）
```

并告知用户：

- 效果不满意可回来微调：换图（重新 make → rebuild --from-official --apply）、调色（make 支持 --accent 等）、
    调透明度档位（薄纱 20%~50% 之间报数字即可）
- 本 skill 具备 **回滚（恢复官方原样）/ 重做（主题被淘汰后重新覆盖）/ 换壳（替换其他主题）**
    能力，随时说「回滚换肤」「换肤重做」「换个主题壳」即可
- 主题选择器里的缩略图仍显示官方原图（封面来自云端 CDN），属正常现象，选中后即是新皮肤

## 再次触发的分支路由

**第 0 步（任何再次触发都先做）：健康自检 `doctor`。** 见下节「皮肤失效自检」。

- **换壳**（把另一个内置主题也换成用户皮肤，或对已替换壳整体重来）→ **重走首次流程**
    （第 2 步起）：重新列出**已实测 key 的 8 款主题**单选——用户可能希望多个主题换成不同皮肤，
    不能默认沿用上次的壳。`status` 可先展示已替换的壳供参考。
- **换图**（只换某个壳的图片素材）→ `status` 列出已有壳，单壳自动选定、多壳请用户挑，
    然后从第 3 步收图开始（跳过选壳）。
- **回滚** → `rollback --name <名>`（多壳时先让用户挑）。
- **重启后皮肤回落 / 打开外观面板后失效**（启动先显示皮肤、十几秒后变回官方；或换主题后变原版）→
    ① `python scripts/reskin.py repair --name <皮肤名>`：同步最新目录 + 官方底稿重建 + 覆盖
    ② 仅 **5.11.x** 需再跑 `python scripts/patch_zip_cache.py` 更新冷启动缓存；
       **5.13.2+ 已取消该回落机制，跳过此步**（脚本会自动优雅退出）。
    ③ 在「设置 → 外观」先选其他主题、再选回目标主题刷新即可，无需重启。
- **重做 / 皮肤失效**（用户报告「皮肤没了」「变回原版了」）→ 直接跑 `doctor`，按报告处理：
    可修项用 `doctor --fix`（或对单个壳 `redo --name <名>`）；
    若报「该主题已无本地缓存」→ 先请用户在 设置→外观 启用一次该主题，再 `redo`。

## 皮肤失效自检（每次会话开始或用户提到换肤时执行）

`~/.workbuddy/skills/zys-workbuddy-reskin` 里若已存在皮肤（`skins/*/manifest.json`），
**在会话开始、或用户谈及换肤/皮肤异常时，先运行一次**：

```bash
python <skill目录>/scripts/reskin.py doctor
```

- 退出码 `0` = 全部正常；`1` = 存在异常。
- 读到 `[FAIL]` 项即皮肤已失效。**不要等用户自己发现**——主动告知并询问是否修复，
  或直接执行：

```bash
python <skill目录>/scripts/reskin.py doctor --fix
```

`doctor --fix` 会自动把失效皮肤重新覆盖到该主题的**当前最新目录**，覆盖前对官方原版
自动整目录备份（可回滚），随后按验收指引提示用户刷新。

**为什么会失效（必须向用户解释清楚）**：官方更新某主题时会**新建**
`theme-<key>-<updatedAt>` 目录并重新下载，客户端随之改用新目录，旧目录里我们的
自定义 CSS 不再被读取 —— 于是界面回到官方原样。这不是皮肤损坏，`doctor --fix`
即可恢复，无需重新制作。

## 注意事项（务必遵守）

1. **常见失效原因有两种，都靠 `doctor --fix` / `redo` 恢复**：
   ① **官方更新主题 → 换缓存目录**（目录名 `<key>-<updatedAt>` 的 updatedAt 变化）：缓存未命中、
   重新下载官方 zip，我们所在的旧目录被旁路（2026-09-14 实例：客户端启动后批量刷新 4 个主题目录）。
   ② **主样式文件名变化**：5.11.3 主进程**只读 `skin.v2.css`**（`DesktopAppearanceRepo.
   doGetLocalResource` 里硬编码），`skin.css` 已成旁路。`is_reskinned()` 因此改为
   **以 `skin.v2.css` 为唯一生效基准**；仅当该文件缺失时才回退到「全部 `skin*.css` 都带标记」
   的旧严格口径（兜底 5.8.x 及更早版本）。`overwrite_css()` 仍同时写两个文件，
   保证跨版本都可读。若未来又出现 `skin.v3.css` 之类新名，先 `detect` 看目录内真实文件名，
   再同步修改 `SKIN_CSS_RE` 与本判定。
2. **appearance-resources 上限 8 个目录，LRU 按 mtime 淘汰**：用户下载新官方主题可能挤掉
    已替换的壳。被挤掉后 `doctor` 会报「该主题已无本地缓存」，必须先请用户在 设置→外观
    启用一次该主题（触发重新下载），再 `redo`。
3. **健康判定必须基于「该主题当前最新目录」，不能看 manifest 记录的 dir_name**——记录会随
    官方更新而过期。`status` / `doctor` 已按此实现；自行排查时若只看记录目录，会把失效误判为正常。
4. **备份不能放在 appearance-resources 里面**（可能被目录扫描误读），只放本 skill 的 `backups/`。
5. **只覆盖 `skin.css` / `skin.v2.css`，不动官方 png/mp4 等资源**。5.11.3 起 hero 写入
    `<主题目录>/assets/custom/zys-hero.webp` 并以 `local-file://` 引用（CSS 体积几乎不增）；
    若走 base64 内联模式则须把总体积压在 500KB 内。
    官方资源成为死重不影响呈现。
6. **不要直写 localStorage**（workbuddy.appearance.*）——冷启动会被云端目录校验重置回 light，
    此路已验证不通，勿再尝试。
7. **版本适用性**：外观（主题皮肤）功能自 **WorkBuddy 5.5.3** 起提供（官方更新日志确认，
    2026-09-08 前后上线），且**仅对个人版账号开放**（客户端代码实测：企业版
    ultimate/exclusive 被排除）；**小程序端与手机 App 端无此功能**。机制细节验证于
    5.5.4 / Windows，5.5.6 复验通过（2026-09-11），**5.6.2 复验并适配**（2026-09-22：
    主题包主样式已改名 `skin.v2.css`，现已纳入覆盖范围）。`check` 子命令以 app.asar 特征检测为主、版本号为辅做预检；
    macOS 路径已适配探测但未实测。**WorkBuddy 大版本升级可能改变主样式文件名、锚点类名或缓存机制**
    ——升版后若皮肤失效，先跑 `detect` 查看目录内真实文件名（见注意事项 1-②）。
8. **备份纪律**：`apply`、`redo` 与 `doctor --fix` 在**目标为官方原版**时都会先整目录备份；
    目标已是自定义皮肤则跳过（避免无意义重复备份）。`rollback` **按目录名匹配各自的官方备份**，
    逐个恢复全部 carrier（不再只恢复最后一份）。
    即最新版官方原样，不会出现版本错配。
9. **生效方式**：在 设置→外观 先选其他主题、再重新选中目标主题，即可刷新缓存
    （2026-09-14 实测**无需重启**）；仅在界面未刷新时才需要重启客户端。
10. 对外开源分发时附 README.md 免责声明（见文件）。
11. **WorkBuddy 5.11.3 机制（2026-11-27 源码级复验 + 实机验证）**：
    - 主进程**只读** `<dir>/skin.v2.css`，**命中即返回、不联网校验** → 覆盖后切主题当天生效
    - **但冷启动另有包路径**：启动时的「当前主题」从 CacheStorage
      `workbuddy-appearance-zips-v1` 解 zip 内 CSS → 官方包覆盖快照（实测 474900 字符 = 官方 skin.css）。
      因此仅覆盖磁盘时，重启会「先皮肤、十几秒后回落」，需 `patch_zip_cache.py` 一并替换该缓存
    - **CacheStorage 键格式**：`https://appearance-cache.workbuddy.invalid/skin/<resourceKey>/<updatedAt>`
      （resourceKey **带 `theme-` 前缀**）；cache 名 `workbuddy-appearance-zips-v1`
    - **最高频失效场景：打开「设置→外观」面板**。一旦客户端重新拉 catalog，`updatedAt` 会被
      全部替换（实测同一主题的 `updatedAt` 在约 23 小时内被整体替换），目录名随之变化，
      旧目录立即旁路；且 CacheStorage 会**新建**条目而非复用（同主题并存不同大小的包可证）。
      **结论：皮肤的存续期 = 从修复完成到下次打开外观面板。** 用户换主题后需再修复一次。
    - CacheStorage 条目不会自动清理，会持续膨胀（实测单次打开面板后总量已超 71MB）。
      `patch_zip_cache.py` 会在写入时一并清除同主题的历史版本条目。
    - 与客户端重启**无关**：目录名里的 `updatedAt` 由服务端决定，只有官方重发主题包才重建
    - 缓存 8 位 vs 主题 13 款：LRU 按**目录 mtime** 淘汰，覆盖不改目录 mtime → `overwrite_css`
      末尾已 `os.utime()` 保活
    - CSS 双上限：主进程 1MB、localStorage 首帧快照 512KB → 实用红线 500KB
    - 官方主题包图片走 `local-file://local/<URL编码绝对路径>`，我们的 hero 同样写法放进
      `<主题目录>/assets/custom/zys-hero.webp`，可让 488KB 官方底稿不超限
    - 完整机制见 `references/mechanism-5.11.md`（`mechanism-5.8.md` 的相反结论已作废）
    - **不要再尝试**：直写 localStorage、改/删 CacheStorage、改 HTTP 缓存 `f_*`、
      原始包+派生包双改、断网（均已实证无效）

12. **面向用户的文案禁止出现技术词**：不要出现「CDP」「调试端口」「缓存」「asar」「注入」等，
    对外不要提技术细节，直接说「我帮您修一下」即可。
13. **客户端大版本升级可能更换「背景承载容器」**（2026-09-22 实测：5.6.2 = v2 机制）。
    **5.11.3 起改用官方底稿模式后，此问题自然消失**——底稿自带全部容器与组件规则，
 
14. **平台能力矩阵（上架口径，务必如实告知）**：
    - **Windows**：全功能——换肤；5.11.x 另支持 `patch_zip_cache.py` 重启保持与桌面批处理，
      5.13.2+ 已无冷启动回落，这两项自动跳过。
    - **macOS**：**仅换肤**。磁盘覆盖有效、切主题即生效；`patch_zip_cache.py` 在 macOS 会
      **优雅退出并提示**「重启后需在 设置→外观 手动切一次主题」，不报错、不改动任何文件。
      `reskin.py` 的 macOS 安装路径已适配但**从未实测**，首次使用以 `check` 结果为准。
    - 小程序端 / 手机 App 端：无外观功能，不支持。
   无需再按类名逐个补；下列自研模板方案仅作旧版兼容与 fallback 保留：
    5.5.x 用 `#root` 整屏铺图；5.6.2 起改用 `.wb-home-route`（首页新路由）/
    `.main-content--welcome` / `.teams-container` / `.workbuddy-app` / `[data-view-id="main-content"]`，
    独立视图另用 `.claw-workspace__main`（助理）、`.automation-main-page` /
    `.code-buddy-automation` / `.automation-workspace__content`（定时任务）、`.ec-main-content`（专家中心）。
    `CSS_TEMPLATE` 已并列承载上述全部容器（两块：「背景图载体」＋「v2 独立视图页面」）。
    **某页面无图 = 该页主容器不在列表中** → 按「从 app.asar 反查类名 → 补入选择器 → `rebuild --apply`」处理。
    **体积红线**：背景图以 `--zys-skin-hero` 变量只存一份 base64，新增规则块必须用 `var()` 引用；
    若多处内联 base64（约 350KB/份）会突破官方 512KB 上限，导致整个皮肤静默失效。

15. **WorkBuddy 5.13.2 适配（2026-12-23 实机验证）**：
    - 安装目录版本化为 `<root>/versions/<ver>/resources/app.asar`，进程名 `WorkBuddy-app.exe`；
      `find_install_dir` / `resolve_exe` 已同时兼容平铺与版本化布局，`check` / `detect` 不再误报。
    - 官方底稿膨胀至 **2.6–2.9MB**（4401 选择器 / 29697 变量），实测可正常 apply；
      `css_size_limit()` 按底稿动态放宽上限（旧版仍守 500KB），`official_base_css()` 优先取
      当前客户端目录的官方底稿，避免误用 backups 中 5.11.x 的小底稿导致覆盖不全。
    - `hue_shift_css()` 扩展支持 `hsl()` / `hsla()` 与小数 `rgb()`；对目标色相附近浅色按
      surface 的 chroma 去饱和（消除 5.13.2 底稿 `hsl(36.5 60% 92%)` 类奶黄），对「官方主色与
      定稿色同相」场景按明度差提亮（消除同心圆 `#766538` → `#A08A52` 偏移量为 0 的问题）；
      **提亮不作用于文字色**（`color:` 与 `--*-text-*`/`--*-foreground*` 变量保持原明度，
      2026-12-24 修正深棕文字被提亮至 `#89753D` 导致可读性下降的问题）。
    - **冷启动 zip 回落机制已移除**（app.asar 不含 `workbuddy-appearance-zips-v1`）：
      磁盘覆盖即生效且无回落，无需 `patch_zip_cache.py`；该脚本对 5.13.2+ 自动优雅退出，
      不会关闭客户端。**剩余失效场景仍是打开外观面板触发 `updatedAt` 刷新与 8 位 LRU 淘汰**，
      `doctor` / `repair` / `redo` 口径不变。

## 版本与更新（v1.5.0 起）

本技能随包携带 `scripts/check_update.py`：被调用时可发现新版本并提示，**只读、不改任何文件**。

- 触发：技能被调用时；同一技能 24 小时内最多查一次（缓存 `~/.workbuddy/.update-cache/`）。
- 失败静默：超时 5 秒、断网或接口异常一律不提示，不打断换肤流程。
- 提示话术按安装来源区分：
  - GitHub 直装（存在 `.skill-origin.json`）→ 「说『更新这个技能』即可」；
  - 平台安装（存在 `_skillhub_meta.json` / `_knot_meta.json`）→ 「请在技能市场更新」；
  - 本机自建（本机开发副本）→ **不提示**。
- 手动检查：`python scripts/check_update.py --force`；机器可读：加 `--json`。

---

## 变更记录

> 每次改版本在此**新增一条**（新的在上）；与根目录 `CHANGELOG.md` 顶版保持同步。

- **1.6.0**（2026-12-23）：适配 WorkBuddy 5.13.2——安装目录版本化探测、动态 CSS 体积上限、官方底稿优先当前缓存、`hue_shift_css` 支持 `hsl()` 与主色同相提亮/浅色去饱和；标识冷启动 zip 回落已移除并同步校准面向用户文案；补齐安装态 `LICENSE` 与 README 版本徽章。
- **1.5.0**（2026-11-28）：新增 `edition.json`：声明运行时数据（`.env`、日志、备份、皮肤运行产物）不进渠道包与 GitHub 工作副本。
- **1.4.4**（2026-11-27）：待补条目
- **1.4.3**（2026-11-27）：待补条目
- **1.4.2**（2026-11-27）：`scripts/reskin.py` 子命令收敛为 9 个：`check/detect/make/rebuild/apply/status/doctor/redo/rollback`（无 `repair`）。
- **1.4.1**（2026-11-27）：引入方案 C（zip 缓存写入），新增 `cmd_repair` / `_fixed_hero` / `validate_assets` / `patch_zip_cache`。
- **1.4.0**（2026-11-27）：保留当晚补录的 5 款主题 key（`touwn6` 你好Ada / `touwoa` 达特茅斯之夏 / `touwaq` 小雪·钟鼓楼 / `touwht` 同心圆 / `touwj6` 折枝）。

> 完整迭代说明见 `CHANGELOG.md`。
