# WorkBuddy 5.11.x / 5.13.2 皮肤机制（源码级结论）

> 依据：2026-11-27 对 **5.11.3** 的 app.asar 只读逆向 + 两轮实机验证；
> 2026-12-23 对 **5.13.2** 的实机复验（安装目录版本化、底稿重构、配色重映射）。
> **现行口径（5.13.2）：单路径——只走磁盘，冷启动不再回落。**
> 下文 5.11.3 的双路径结论保留作旧版兼容依据。

---

## ★ 5.13.2 机制变化（2026-12-23，最新口径）

- **安装布局**：`<root>/versions/<ver>/resources/app.asar`，
  主程序 `WorkBuddy-app.exe`；旧版平铺目录 `<root>/resources/app.asar` + `WorkBuddy.exe` 不再存在。
- **`DesktopAppearanceRepo` 未变部分**：`computeDirName = resourceKey-updatedAt`；
  `doGetLocalResource` 仍只读 `<dir>/skin.v2.css`、命中即返回、不联网比对；
  `enforceLru` 上限仍为 8、按目录 mtime 淘汰（`os.utime` 保活仍必需）。
- **已移除部分**：app.asar 中不再含 `workbuddy-appearance-zips-v1`，
  CacheStorage 亦无 appearance-cache 条目 → **冷启动 zip 回落消失**，
  `patch_zip_cache.py` 对本版本自动优雅退出，磁盘覆盖即持久化。
- **底稿规模**：官方 `skin.v2.css` 由约 480KB（818 选择器 / 7118 变量）增至
  **2.6–2.9MB**（同心圆 4401 选择器 / 29697 变量），日志 `cssLen≈2.68MB` 正常 apply；
  旧 500KB 上限与 backups 旧底稿均会导致覆盖不全，须按当前版本底稿与动态上限重建。
- **配色算法**：底稿大量使用 `hsl(36.5 60% 92%)` 类高饱和浅色，且官方主色 `#766538`
  与目标 `#A08A52` 同相（44° vs 43°）；`hue_shift_css` 已扩展 `hsl()/hsla()/小数 rgb()`
  与「浅色去饱和 + 同相提亮」，避免「背景对了、配色没修」。

---

## 一、关键结论（四条）

1. **运行期**（切换主题）：`runtimeLoad` → 主进程 `doGetLocalResource` **只读** `<主题目录>/skin.v2.css`，
   命中即返回、不联网校验 → 覆盖磁盘即可生效，无需重启。
2. **冷启动**（当前主题）：走 `CacheStorage('workbuddy-appearance-zips-v1')` → 解 zip 内 CSS →
   **官方包覆盖 localStorage 快照**。这就是「启动瞬间是皮肤、十几秒后变回官方」的根因。
3. 因此皮肤要「开机即生效」必须**两处同时处理**：磁盘 `skin.v2.css` + 缓存 zip。
4. 失效的三种原因：**打开外观面板**（catalog 刷新 → `updatedAt` 全变，最高频）、
   **官方重发主题包**（效果同上）、**点开第 9 个未缓存主题**触发 LRU 淘汰（上限 8）。
   **因此皮肤的存续期 = 修复完成 → 下次打开外观面板**，这是客户端行为决定的硬约束。

---

## 二、加载链（`main/qimei-ready-signal.js` + `appearance-storage-*.js`）

```js
// DesktopAppearanceRepo.doGetLocalResource(theme, dirName)
dir  = appearance-resources / `${resourceKey}-${updatedAt}`
file = dir + "/skin.v2.css"                 // ★ 唯一读取的文件名
css  = await readFile(file)
if (css !== undefined) return { css }        // ★ 命中即返回，永不联网
// 未命中 → 下载 zip（≤20MB）→ 解压（≤500 条目 / 单文件 10MB / 解压总量 50MB）
//          → 把 zip 内首个 .css 改写 url() 为 local-file:// 绝对路径 → 存为 skin.v2.css
// → 每次调用末尾 enforceLru(8)
```

渲染层（`appearance-storage`）：

```js
async function runtimeLoad(theme) {
  if (localLoader && theme.zipUrl) {
    try { return { css: (await localLoader(theme)).css } }   // ★ 磁盘优先
    catch { /* 回退 zip 路径 */ }
  }
  return zipCache.load(theme)
}
```

**冷启动分支（5.11.3 新增的关键一环）**：

```js
// 启动早期：先注入快照（所以第一帧是皮肤）
(() => { const e = readCachedAppearanceCss(); e?.css && getSkinManager().applyCachedCssSync(e.resourceKey, e.css) })()
// 随后 AppearanceRuntimeHost 应用当前主题 —— 此时走包路径，从 CacheStorage 解出官方 CSS
C.load(theme) → zipCache.get(`${resourceKey}@${updatedAt}`) → buildSkin(解压) → applyTheme
```

**实测证据**（`renderer.log`，同一次启动）：

```
applyCachedCssSync  cssLen=486974   ← 快照（我方）
applyTheme-with-css cssLen=474900   ← 包内官方 skin.css，覆盖快照
```

替换缓存后同一位置变为 `cssLen=487136`（我方 CSS 经 `trim()` 后），启动即保持。

> 与 5.8.3 的关系：5.8.3 已发现「当前主题启动走包路径」，5.11.3 依然如此；
> 差别在于 5.8.3 认为包路径不可改，而 5.11.3 的 CacheStorage 在 `updatedAt` 不变时**命中即用、不会重新下载**
> （实测 15:00 后 `f_*` HTTP 缓存零新增，可证），因此替换缓存条目成为可行的持久解法。

---

## 三、目录与 LRU

| 项 | 值 | 说明 |
|---|---|---|
| 目录名 | `<resourceKey>-<updatedAt>` | `updatedAt` 来自服务端 catalog，**不是本地时间** |
| 重建触发 | `updatedAt` 变化 | 与客户端重启**无关**；真正触发源是**打开外观面板 → catalog 刷新**（实测同一主题的 `updatedAt` 在约 23 小时内被整体替换） |
| 上限 | 8 个目录 | `enforceLru` 按**目录 mtime** 升序删除最旧 |
| 保活 | `os.utime(dir)` | **覆盖文件不改目录 mtime** → 必须主动 touch，否则永远排在淘汰队首 |
| 主题总数 | 13 款皮肤主题 | 8 个缓存位装不下 → 点开第 9 款即开始淘汰 |

> 命中读取时 `tryReadCachedCss` 只 `stat`、不 touch，所以「常用」不会自动续命。

---

## 四、两处体积红线（不同上限，勿混用）

| 位置 | 上限 | 超限后果 |
|---|---|---|
| 主进程 `sanitizeThemeCss` | **1 MB** | 抛错，整个皮肤不加载 |
| localStorage 首帧快照 `workbuddy.appearance.lastApplied.css` | **512 KB** | 静默不写入 → 启动第一帧显示官方主题（随后切回），功能正常但有闪变 |

结论：**CSS 控制在 500KB 以内**最稳。5.11.3 官方底稿约 488KB，若再把 hero 内联（约 190KB）必定双超 → 必须走下面第五节的 local-file 方案。

---

## 四之二、冷启动包缓存的解法（方案 C）

**目标**：让冷启动解出的 CSS 变成我们的皮肤。

| 项 | 值 |
|---|---|
| CacheStorage 名 | `workbuddy-appearance-zips-v1` |
| 键（Request URL） | `https://appearance-cache.workbuddy.invalid/skin/<resourceKey>/<updatedAt>` |
| `resourceKey` | **带 `theme-` 前缀**（如 `theme-tkbera`），与目录名不同（目录名是 `theme-tkbera-<ts>`） |
| 写入方式 | 页面上下文 `caches.open(...).put(new Request(url), new Response(zipBytes))` |
| zip 要求 | `validateArchive`：条目 ≤500、单文件 ≤10MB、解压总量 ≤50MB；只需一个 `skin.css` 即可 |
| 图片引用 | zip 路径下 `rewriteCssUrls` 只改写非 `http/data/blob/#` 的 url；我方 `local-file://` 会被原样保留 |

**工具**：`scripts/patch_zip_cache.py`（桌面快捷入口「修复皮肤缓存.bat」）
自动完成：解析最新目录（必要时补覆盖皮肤）→ 打包 → 关闭客户端 → 带 `--remote-debugging-port` 重启 →
写入缓存 → 读回校验。**完成后需再正常重开一次客户端**（脚本启动的那个实例内存里仍是旧包）。

**注意**：启动子进程必须 `stdout/stderr=DEVNULL`，否则客户端 NetLog 会灌满批处理窗口，
把脚本输出挤掉（2026-11-27 实际踩过，误判为「脚本卡住 3 小时」）。

---

## 四之三、hero 必须用固定路径（2026-11-27 实测教训）

若 hero 写在 `<主题目录>/assets/custom/zys-hero.webp` 再用 local-file 引用，
则只要 `updatedAt` 变（打开外观面板即会变），旧 CSS 里的路径立刻 404，
表现为**配色正常、背景空白**。

**正确做法**：hero 固定放在 `skills/zys-workbuddy-reskin/skins/<皮肤名>/hero.webp`，
CSS 引用该绝对路径。实测 `local-file://` 允许指向主题目录之外的路径。

好处：CSS 不再随目录变化失效；修复时只需「按新目录重建配色 + 覆盖 + 写缓存」，
不必重新生成图片引用。

## 四之四、标准修复流程（面板刷新后）

```bash
python scripts/reskin.py repair --name <皮肤名>        # ① 同步最新目录 + 官方底稿重建 + 覆盖
python scripts/patch_zip_cache.py                      # ② 更新冷启动缓存（会重启客户端）
```

`repair` 内部做三件事：把 manifest 的 `target/carriers` 指向**最新**目录 →
用 5.11.3 官方底稿做色相偏移重建 → 覆盖并 `os.utime()` 保活。
两步缺一不可：只做 ① 重启会回落；只做 ② 可能沿用过期图片路径。

`patch_zip_cache.py` 在打包前会校验 CSS 里所有 `local-file` 引用是否存在，
缺失即中止并提示先跑 `repair`——这道校验就是为拦截上述两种故障加的。

---

## 五、local-file 协议与底稿模式（5.11.3 新能力）

官方主题包的图片全部写作：

```css
--wb-custom-img-main-content-welcome: url("local-file://local/<用户目录>/theme-tkbera-<ts>/assets/custom/breeze-home-poster.jpg") !important;
```

即**绝对路径 + `local-file://local/` 前缀 + 逐段 URL 编码**（冒号编码为 `%3A`，斜杠保留）。
该协议在渲染层可用（实测），且不限于原始主题目录——我们把 hero 写入 `<主题目录>/assets/custom/zys-hero.webp` 后引用即可：

- CSS 体积**几乎不增长**（一行 URL），可容纳 488KB 官方底稿
- 图片保持原始分辨率（当前 342KB WebP）
- 目录改名后需重新 `apply`（hero 文件随目录走）

**底稿模式的三个必做处理**（`build_css_from_official` 已实现）：

1. 色相偏移：以 `--wb-brand-accent`（5.11.3）或 `--cb-button-primary`（旧）为源色
2. **分类替换**背景引用：
   - `--wb-custom-img-img`（吉祥物）、`--wb-home-bg-video`（首页视频）、`local-assistant*.svg` → `none`
   - 其余 `local-file://` 位图（首屏海报 / 浅色底图） → 我们的 hero
3. 强调色显式提亮：色相偏移只改 H/S、保留明度，官方深绿（`#2e6943`, L≈0.30）会变偏暗的褐金，故对 `--wb-brand-accent` 等直接覆盖为目标值

---

## 六、5.11.3 的 DOM 与变量（相对 5.6.2 的变化）

- 容器类名**仍然有效**：`.wb-home-route`、`.main-content--welcome`、`.teams-container`、`.claw-workspace__main`、`[data-view-id="main-content"]`、`.ec-main-content` 均在 renderer 中找到。
- 变量体系换代：`--wb-surface`、`--wb-text-primary` **已不存在**；改用 `--wb-bg-primary`、`--wb-bg-secondary`、`--wb-bg-card`。旧模板引用旧变量名 → 这是「配色生效但局部不跟随」的根因之一。
- 官方主题规模：**810 选择器 / 813 变量 / 5053 处硬编码色**（我方自研模板仅 100 选择器）→ 自研模板永远追不上，底稿模式是唯一可维护路线。

---

## 七、主题 key 清单（2026-11-27 实测）

| key | 名称 | 系列 | 备注 |
|---|---|---|---|
| `tkboqn` | 经典QQ | 旧版 | |
| `tkbdzr` | 涟漪 | 旧版 | 含首页循环视频 |
| `tkbera` | 有风 | 旧版 | 含首页循环视频 |
| `tkbe90` | 洄游 | 新版 | 资源名 `migration`；**旧记录误记为「同行」** |
| `tkbdx8` | 奇思妙想 | 新版 | 资源名 `imagination`；**旧记录误记为「伙伴」** |
| `touwkh` | 晴天牧场 | 新版 | 资源名 `sunny` |
| `touwls` | 语翼 | 新版 | 资源名 `language` |
| `tozk1u` | 异人之下游戏-传承 | 新版 | **限时**，勿作长期壳 |

**尚未获得 key（本地无缓存，点开一次后才可探测）**：你好 Ada、达特茅斯之夏、小雪·钟鼓楼、同心圆、折枝。

---

## 八、官方 Mods 皮肤（未来路线，当前不可用）

5.11.3 的 asar 内已带完整能力，但**客户端尚未放出入口**（2026-11-27 用户确认）：

- `cli/builtin/mod-templates/skin/`：皮肤 Mod 模板，`ctx.theme.register(id, {name, light, dark, tokens, radius, font})`
- `cli/builtin/skills/mods-create/references/appearance.md`：`skinSave` / `skinApply` / `skinDelete` / `Theme.listTokens`
- skin 定义支持 `background{image,size,position,opacity,overlayOpacity,panelOpacity,sidebarOpacity,surfaceBlur}` 与 `welcome{image}`，资源走 `assets.read()`（单文件 8MB）
- 限制：仅 **authenticated Web UI Creator 会话**可创作；数据存 Gateway，本地库无相关表

一旦入口放出，这是唯一能彻底摆脱「官方重发主题包」的路线，届时应优先迁移。
