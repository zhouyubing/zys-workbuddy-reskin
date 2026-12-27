<p align="center">
  <img src="icon.png" alt="WorkBuddy 换肤" title="WorkBuddy 换肤" width="128" height="128">
</p>

<h1 align="center">WorkBuddy 换肤（ZYS WorkBuddy Reskin）</h1>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-yellow.svg" alt="License: MIT"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.10%2B-blue.svg" alt="Python 3.10+"></a>
  <a href="#适用环境重要"><img src="https://img.shields.io/badge/Platform-Windows-lightgrey.svg" alt="Platform: Windows"></a>
  <a href="#版本"><img src="https://img.shields.io/badge/Version-1.6.0-informational.svg" alt="Version 1.6.0"></a>
</p>

把任意一张图片变成 WorkBuddy 桌面端的主题皮肤——背景图与整套配色一起换。

- **5.13.2 及以上**：在「设置 → 外观」点一下主题即生效，且**重新启动后不会回落**，无需任何后台程序或额外入口。
- **5.11.x**：在「设置 → 外观」点一下主题即生效；每次重开客户端后再点一次即可恢复，进阶可选部署桌面入口。

> 由 [workbuddy-skin-studio](https://github.com/cdredfox/workbuddy-skin-studio) 项目启发，
> 实现完全独立：纯 Python 标准库 + Pillow，单文件 CLI。

## 作者

周永三 · <izhouyongsan@agent.qq.com> · https://zhouyongsan.cn

## 效果示例

| 首页 | 会话页 |
| :---: | :---: |
| ![首页](docs/screenshots/home.png) | ![会话页](docs/screenshots/conversation.png) |

上图为使用一张人物图自动取色生成的效果：主色取自图片暖金调，首页背景整体铺陈、
会话内容区覆盖 33% 薄纱以保证文字可读。

## 安装

把下面这句话发给 WorkBuddy：

```
请帮我安装这个技能：https://github.com/zhouyubing/zys-workbuddy-reskin
```

WorkBuddy 会拉取仓库并安装到技能目录。安装后无需额外配置，直接在会话里说「换肤」即可。

## 工作原理

### 一、借壳官方主题

WorkBuddy 把服务端主题缓存于 `~/.workbuddy/appearance-resources/theme-<key>-<updatedAt>/`。
5.11.3 的主进程只读其中的 **`skin.v2.css`**，读到就用、不联网校验，
因此把自包含的皮肤 CSS 写入该文件，借官方主题的位置即可生效。

### 二、配色来自官方底稿（v1.4.0 起）

5.11.3 的官方主题包含 **810 个选择器 / 813 个变量 / 5000+ 处直接色值**。
自研模板只能覆盖其中一小部分，会出现「主体变了、局部不跟随」。

因此改用 **官方 CSS 底稿 + 整体色相偏移**：

1. 取该主题的官方 `skin.v2.css` 作为底稿；
2. 计算「官方强调色 → 目标主色」的色相差，对全文件 hex / `rgb()` / `rgb(r g b / a%)` 统一偏移
   （纯灰保留，浅色归一，保住文字对比度）；
3. 分类替换背景引用：吉祥物、首页视频、助理头像关闭；首屏海报与底图换成你的壁纸；
4. 叠加结构补丁（会话薄纱、侧栏磨砂、顶栏不透明）并把强调色显式提亮。

壁纸以 `local-file://` 指向固定路径（技能目录内），**不随主题目录版本变化失效**，
因此 CSS 体积可控（约 480 KB，低于客户端 512 KB 的首帧快照上限）。

### 三、双路径与缓存（v1.4.1 关键发现）

5.11.3 有两条加载路径，这也是「默认需点一次、进阶可自动」的由来：

| 场景 | 路径 | 若不处理 |
| --- | --- | --- |
| 运行期切换主题 | 主进程读磁盘 `skin.v2.css` | — |
| **冷启动当前主题** | CacheStorage `workbuddy-appearance-zips-v1` 解 zip 内 CSS | 启动先显示皮肤，十几秒后被官方包覆盖 |

`patch_zip_cache.py` 会把该缓存条目替换为只含本皮肤的 zip（约 66 KB），
冷启动即得到皮肤。**一次性写入，不需要常驻进程。**

完整机制（含源码级依据与实测日志）见 [`references/mechanism-5.11.md`](references/mechanism-5.11.md)。

## 适用环境（重要）

| 条件 | 要求 |
| --- | --- |
| 客户端 | WorkBuddy **桌面端** |
| 版本 | **≥ 5.5.3**（外观功能自 5.5.3 上线）；**5.11.x 机制已完整适配** |
| 账号 | **个人版**（外观功能不对企业版开放） |
| 平台 | **Windows：全功能**；**macOS：仅换肤**（重启保持不可用，且路径未实测） |
| 不支持 | 小程序端、手机 App 端 |

首次使用时 skill 会自动运行环境预检（`python scripts/reskin.py check`）。

## 使用

安装后在会话里说「**换肤**」即可，AI 会引导完成。标准流程两步：

1. `make --image <图> --name <名> --theme-key <壳key>`：收图、压缩壁纸、自动取色
2. `rebuild --name <名> --from-official --theme-key <壳key> --apply`：官方底稿配色并覆盖

完成后在「设置 → 外观」点一下该主题，**界面立即生效**。

> `--theme-key` 决定使用哪个主题的官方底稿取色。新装用户的 `backups/` 为空时，
> 工具会自动从本机主题缓存读取官方原版并备份，无需预置任何文件。

### 重启后自动生效（进阶，可选，仅 Windows）

默认行为是：每次重开 WorkBuddy 会先显示官方主题，点一下主题即恢复。
如果不希望每次手动点：

```bash
python scripts/patch_zip_cache.py --create-launcher   # 桌面生成「WorkBuddy皮肤修复.bat」
python scripts/patch_zip_cache.py                     # 写入冷启动缓存（会重启客户端一次）
```

配置完成后，以后遇到皮肤变回原版，双击桌面那个图标即可自动修好。

### 常用命令

```bash
python scripts/reskin.py check                          # 环境预检
python scripts/reskin.py detect                         # 查看主题目录与替换状态
python scripts/reskin.py make --image <图> --name <名> --theme-key <壳key>   # 收图 + 取色
python scripts/reskin.py rebuild --name <名> --from-official --theme-key <壳key> --apply  # 底稿配色并覆盖
python scripts/reskin.py repair --name <名>             # 一键修复（面板刷新后首选）
python scripts/reskin.py status                         # 查看皮肤及其覆盖的主题
python scripts/reskin.py doctor                         # 健康自检
python scripts/reskin.py doctor --fix                   # 一键修复失效皮肤
python scripts/reskin.py redo --name <名>               # 重新覆盖到最新目录
python scripts/reskin.py rollback --name <名>           # 恢复官方原样

python scripts/patch_zip_cache.py --create-launcher     # 【进阶】桌面生成修复入口（Windows）
python scripts/patch_zip_cache.py                       # 【进阶】写入冷启动缓存（会重启客户端）
```

## 皮肤失效了怎么办？

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| 打开「外观」面板后变回官方 | 面板刷新 catalog，所有主题的 `updatedAt` 被替换 | `repair --name <名>`，再跑 `patch_zip_cache.py` |
| 重开客户端后是官方主题 | **默认行为**（冷启动读官方包） | 在「外观」点一下主题即恢复；想自动生效见「进阶」 |
| 配色正常但背景空白 | 壁纸路径指向了已过期的目录 | `repair --name <名>`（会重建配色与路径） |
| 点了主题还是官方 | 官方重发了主题包 | `doctor --fix` 或 `repair --name <名>` |
| 换了图但配色没变 | 用了旧底稿生成的 CSS | `rebuild --name <名> --from-official --apply` |

> **一条硬约束**：皮肤的存续期 = 修复完成 → 下次打开「设置 → 外观」面板。
> 这不是缺陷，是客户端行为；面板刷新后重新 `repair` + `patch_zip_cache` 即可，不必重做皮肤。

## 已知限制

1. **默认不做到「开机自动」**：每次重开客户端需在「外观」点一次主题。若要自动化，用进阶方案（仅 Windows）。
2. **打开外观面板会导致 `updatedAt` 全量刷新**，旧目录被旁路。修复只需 `repair` 一条命令，无需重新给图。
3. **缓存位 8 个 < 主题 13 款**：客户端按目录 mtime 淘汰，本工具覆盖后会主动保活目录时间；
   但若短期内点开多款未缓存主题，仍可能被挤出，`doctor` 会提示。
4. **进阶方案需一次调试端口启动**（`--remote-debugging-port`，仅监听 `127.0.0.1`，
   不联网、不上传数据），完成后可正常使用原图标。
5. **限时活动主题**（如联名款）过期后目录会残留但不再显示；写入无副作用，`doctor` 会标注。
6. **CSS 体积受限**：主进程上限 1 MB、首帧快照 512 KB，实用红线 500 KB，本工具会自动压缩达标。
7. 企业版 / 小程序端无外观功能，不支持。
8. **macOS 仅支持换肤**：磁盘覆盖有效，但冷启动缓存写入目前仅 Windows 实现；
   macOS 上重启后会回到官方主题，需在「设置 → 外观」手动切一次主题恢复。
9. v1.3.0 的「全自动守护」方案**已移除**（v1.4.2）：5.11.3 下磁盘皮肤优先，无需常驻进程或调试端口。

## 版本

| 版本 | 主要变化 |
| --- | --- |
| **1.6.0** | 适配 WorkBuddy 5.13.2：版本化安装目录探测、动态 CSS 体积上限、官方底稿优先当前客户端目录、`hue_shift_css` 支持 `hsl()` 与同相提亮/浅色去饱和；冷启动 zip 回落已移除，相关脚本自动跳过；同步校准文档与版本徽章 |
| 1.5.0 | 新增 `edition.json` 运行时数据声明与 `check_update.py` 只读版本自检 |
| 1.4.4 | 产品定位调整：默认「切一次主题即生效」，冷启动缓存写入降为进阶可选；技能面向用户的引导文案、README 与清理说明同步改写 |
| 1.4.3 | 修复新用户首次使用阻断：底稿新增「从本机主题缓存取官方原版」来源（`backups/` 为空也能用底稿模式）；`make` 改走固定路径，避免壁纸 base64 内联突破 500KB；`rebuild` 新增 `--theme-key`；新增 `--create-launcher` 自动生成桌面批处理；明确 macOS 仅支持换肤 |
| 1.4.2 | 移除弃用的守护组件（`guard.py` / `_launch_guard.vbs` / `install_guard.bat` / `uninstall_guard.bat`）与运行残留；清理文档中的对应表述 |
| 1.4.1 | 解决「重启后回落」：定位 5.11.3 双路径（运行期读磁盘、冷启动读包缓存），新增 `patch_zip_cache.py` 写入缓存；新增 `repair` 一键修复（同步最新目录 + 官方底稿重建）；壁纸改为固定路径防失效；打包前校验图片引用；补录 13 款主题 key；文档新增 `mechanism-5.11.md` |
| 1.4.0 | 适配 5.11.3：主样式改读 `skin.v2.css`；官方底稿升级至 810 选择器；覆盖后主动保活目录 mtime；主题映射校正（洄游 / 奇思妙想等） |
| 1.3.0 | 新增「省心版 / 全自动版」双方案；配色改用官方底稿整体色相偏移；`apply` 支持写入全部可用主题 |
| 1.2.0 | 适配 5.6.2 皮肤机制 v2；新增 `rebuild` 重建命令 |
| 1.1.0 | 新增 `doctor` 健康自检与一键修复 |
| 1.0.0 | 首版：图片取色 → 生成 CSS → 借壳官方主题 |

## 免责声明

本项目通过修改 WorkBuddy 本地主题缓存文件实现换肤，属于对客户端本地资源的自定义。
使用前请知晓：

- 客户端升级可能改变主题机制，导致皮肤失效（本工具提供修复命令，但不保证永久兼容）；
- 修改前会自动备份官方原样，可随时 `rollback` 还原；
- 请使用你拥有合法使用权的图片作为壁纸；
- 本项目与 WorkBuddy 官方无关，仅供个人学习与自用。

## 反馈与贡献

欢迎提 Issue 反馈问题或建议。提交前请先运行 `python scripts/reskin.py doctor` 并附上输出，便于定位。

## License

[MIT](LICENSE)
