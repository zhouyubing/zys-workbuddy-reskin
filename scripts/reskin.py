#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""zys-workbuddy-reskin — WorkBuddy 借壳换肤工具（单文件实现）

原理：WorkBuddy 的内置主题缓存于 ~/.workbuddy/appearance-resources/<resourceKey>-<updatedAt>/
主进程 getLocalResource 命中本地目录即返回、不校验内容与云端 zip 的一致性。
把自包含皮肤 CSS（hero 图 base64 内嵌）覆盖到目标主题目录的全部 skin.css，
再在官方 设置→外观 中选中该主题，官方即通过自身合法路径应用我们的皮肤，
且选中后会写入 lastApplied.css 缓存 → 跨重启存活（reconcile 校验通过）。

子命令：
  check             环境预检：平台/安装目录/客户端版本/外观功能支持（只读，exit 0=支持 3=不支持）
  detect            探测外观缓存目录、列出主题与替换状态（只读）
  make              图片 → 压缩/取色/生成 CSS（落在 skins/<name>/，不碰官方目录）
  rebuild           用已有 hero 与配色重建 skin.css（CSS 模板升级后，无需重新给图）
  apply             备份目标主题目录 → 覆盖其全部 skin.css
  status            列出已安装的壳与目标目录当前状态（按该主题「最新目录」判定，非记录目录）
  doctor            健康自检：扫描全部皮肤并报告失效原因；--fix 一键批量修复（含自动备份）
  redo              从 skins/<name>/skin.css 重新覆盖到该主题当前最新目录
  rollback          从 backups/ 恢复官方原样
"""

import argparse
import base64
import collections
import colorsys
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

SKILL_DIR = Path(__file__).resolve().parent.parent
SKINS_DIR = SKILL_DIR / "skins"
BACKUPS_DIR = SKILL_DIR / "backups"
APPEARANCE_DIR = Path.home() / ".workbuddy" / "appearance-resources"

SKIN_MARK = "WORKBUDDY_SKIN:"
# 官方 512KB CSS 缓存上限（app.asar 实测 APPEARANCE_CSS_MAX_LEN）
CSS_MAX_BYTES = 512 * 1024
# 安全余量：以 500KB 为工程上限（≤5.11.x）
CSS_TARGET_BYTES = 500 * 1024


def css_size_limit(base_css_len=0):
    """按官方底稿规模动态确定 CSS 工程上限。

    5.13.2 起官方主题包底稿膨胀至 2.6–2.9MB（4401 选择器），实测可正常 apply，
    500KB 旧红线会使 make/rebuild 直接中止；故底稿超过 500KB 时按底稿 +256KB
    放宽（封顶 4MB），旧版底稿仍守 500KB 红线。
    """
    if base_css_len > CSS_TARGET_BYTES:
        return min(4 * 1024 * 1024, base_css_len + 256 * 1024)
    return CSS_TARGET_BYTES


def detect_base_version(base_css):
    """根据底稿特征判定客户端机制版本，用于生成 CSS 头部溯源注释。"""
    if "--wb-skin-ui-canvas" in base_css or len(base_css) > 1_000_000:
        return "5.13.2"
    return "5.11.3" if "local-file://" in base_css else "legacy"

# ── 客户端兼容性预检 ────────────────────────────────────────────────────
# 外观（主题皮肤）功能于 WorkBuddy 5.5.3 正式上线（官方更新日志与媒体实测确认，
# 2026-09-08 集中上线首批主题）。更早版本无 appearance facade，本 skill 不适用。
# 注意：小程序端与手机 App 端均无外观功能，且本 skill 只能运行于桌面端 Agent。
SUPPORT_MIN_VERSION = "5.5.3"
# app.asar 中的外观功能特征字符串（版本号判断可能被改名/误判，特征检测更可靠；
# 两者并用，任一支持即视为支持）。EnableAppearance 为云端灰度开关的 feature key，
# 存在于客户端只说明"客户端有此能力"，云端开关/账号版位仍可能关闭它。
FEATURE_MARKERS = (b"appearance-resources", b"EnableAppearance")

# 常见安装位置（Windows；macOS 见 find_install_dir）
# 5.13.2 起改为版本化安装：<root>/versions/<ver>/resources/app.asar，故除平铺目录外
# find_install_dir 会进一步扫描 <cand>/versions/*（按版本号倒序优先）。
INSTALL_CANDIDATES = [
    Path("D:/Program/WorkBuddy"),
    Path("C:/Program Files/WorkBuddy"),
    Path("C:/Program Files (x86)/WorkBuddy"),
    Path.home() / "AppData/Local/Programs/WorkBuddy",
]
EXE_NAMES = ("WorkBuddy.exe", "WorkBuddy-app.exe")
MAC_INSTALL = Path("/Applications/WorkBuddy.app/Contents/Resources")

# ── resourceKey → 官方主题名映射（2026-09-11 用户实测校正；五项全部 confirmed）──
# 校正记录（重要，勿重蹈）：初版依据「子皮肤资源名」反推映射（mint→涟漪、purple→同行、
# 猫咪视频包→伙伴），经用户逐一核对本地缓存目录后**证伪**——子皮肤标识与产品主题名并非
# 一一对应，该推断法不可靠。现行五项映射均由用户实测确认，不得再改；如需扩展新主题，
# 一律以用户在 设置→外观 启用该主题后的实测结果（或目标目录中文自述名）为准。
THEME_MAP = {
    "confirmed": {
        "tkboqn": "经典QQ",   # 子皮肤 qq-buddy
        "tkbdzr": "涟漪",     # ripples
        "tkbera": "有风",     # breeze
        "tkbe90": "洄游",     # migration（2026-11-27 用户实测校正，原记「同行」）
        "tkbdx8": "奇思妙想",  # imagination（2026-11-27 用户实测校正，原记「伙伴」）
        "touwkh": "晴天牧场",  # sunny
        "touwls": "语翼",     # language
        # 2026-11-27 用户逐款切换实测
        "touwn6": "你好 Ada",
        "touwoa": "达特茅斯之夏",
        "touwaq": "小雪·钟鼓楼",
        "touwht": "同心圆",
        "touwj6": "折枝",
    },
    # 兼容旧流程保留；新版长期主题已全部确认，此表常态为空
    "probable": {},
    # 限时/联名主题（官方可能下架，不推荐作为壳）；括号内为本地目录资源名佐证。
    # 名称不带「（限时）」后缀——detect 输出会自动追加「（限时款，勿选）」标注。
    "known_extra": {
        "tozk1u": "异人之下游戏-传承",        # yiren（2026-11-27 确认，限时）
        "tkhlwz": "张韶涵联名",              # 张韶涵主题皮肤-v11（已过期）
        "tkhm0p": "Jane金",                 # workbuddy-skin-jane-gold（已下架）
        "tkmw7j": "激战金秋-龙狮城",         # WorkBuddy皮肤_激战金秋-龙狮城_v10（限时）
    },
}

DEFAULT_COLORS = {
    "accent": "#A08A52",
    "secondary": "#C9825F",
    "surface": "#F6F4EF",
    "text": "#2F2B26",
}

# ── 通用工具 ────────────────────────────────────────────────────────────

def die(msg, code=1):
    print(f"[reskin] ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def require_pillow():
    try:
        from PIL import Image  # noqa: F401
        return True
    except ImportError:
        print(
            "[reskin] 需要 Pillow 图像库。请执行以下任一命令安装：\n"
            "  1) python -m pip install --user pillow\n"
            "  2) 若使用 WorkBuddy 自带 Python，请用其完整路径，例如：\n"
            '     "C:\\Users\\<你>\\.workbuddy\\binaries\\python\\versions\\<版本>\\python.exe" -m pip install pillow\n'
            "安装完成后重试。",
            file=sys.stderr,
        )
        sys.exit(2)


def hex_ok(v):
    return isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v) is not None


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def css_escape_id(name):
    return re.sub(r"[^a-z0-9_-]", "", name.lower()) or "custom"


# ── check（环境预检）────────────────────────────────────────────────────

def find_install_dir(explicit=None):
    """定位桌面端安装目录（含 resources/app.asar 的目录）。

    兼容两种布局：
      · ≤5.12：<root>/resources/app.asar
      · ≥5.13：<root>/versions/<ver>/resources/app.asar（返回 <root>/versions/<ver>）
    """
    cands = []
    if explicit:
        cands.append(Path(explicit))
    if os.name == "nt":
        cands += INSTALL_CANDIDATES
    elif sys.platform == "darwin":
        cands.append(MAC_INSTALL.parent.parent)
    for c in cands:
        if (c / "resources" / "app.asar").is_file():
            return c
        vroot = c / "versions"
        if vroot.is_dir():
            vers = sorted(
                (d for d in vroot.iterdir() if d.is_dir() and (d / "resources" / "app.asar").is_file()),
                key=lambda d: version_tuple(d.name), reverse=True,
            )
            if vers:
                return vers[0]
    return None


def read_product_version(exe_path):
    """Windows 下读 exe 的 ProductVersion（非 Windows 返回 None）。"""
    if os.name != "nt":
        return None
    try:
        import ctypes
        import struct

        path = str(exe_path)
        size = ctypes.windll.version.GetFileVersionInfoSizeW(path, None)
        if not size:
            return None
        data = ctypes.create_string_buffer(size)
        ctypes.windll.version.GetFileVersionInfoW(path, 0, size, data)
        val = ctypes.c_void_p()
        n = ctypes.c_uint()
        if not ctypes.windll.version.VerQueryValueW(
            data, "\\VarFileInfo\\Translation", ctypes.byref(val), ctypes.byref(n)
        ):
            return None
        lang, cp = struct.unpack("HH", ctypes.string_at(val.value, 4))
        sub = f"\\StringFileInfo\\{lang:04X}{cp:04X}\\ProductVersion"
        if not ctypes.windll.version.VerQueryValueW(data, sub, ctypes.byref(val), ctypes.byref(n)):
            return None
        return ctypes.wstring_at(val.value, n.value - 1)
    except Exception:
        return None


def version_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3]) if v else ()


def asar_feature_support(asar_path):
    """分块扫描 app.asar，返回命中的特征字符串集合。"""
    found = set()
    chunk_size = 8 * 1024 * 1024
    overlap = 64
    try:
        with open(asar_path, "rb") as f:
            prev = b""
            while True:
                chunk = f.read(chunk_size)
                if not chunk:
                    break
                buf = prev + chunk
                for m in FEATURE_MARKERS:
                    if m in buf:
                        found.add(m.decode())
                prev = chunk[-overlap:]
    except OSError:
        return None
    return found


def preflight(install_dir_arg=None):
    """执行环境预检，返回 (verdict_dict, exit_code)。exit 0=支持, 3=不支持。"""
    v = {"platform": sys.platform, "os": os.name}
    # 1) 平台：手机 App / 小程序端无法运行本 skill（也根本没有外观功能）
    if os.name != "nt" and sys.platform != "darwin":
        v["verdict"] = "unsupported_platform"
        v["message"] = ("本 skill 仅支持 WorkBuddy 桌面端（Windows / macOS）。"
                        "小程序端与手机 App 端没有外观主题功能，也无法运行本 skill。")
        return v, 3
    # 2) 安装目录
    inst = find_install_dir(install_dir_arg)
    v["install_dir"] = str(inst) if inst else None
    if inst is None:
        v["verdict"] = "install_not_found"
        v["message"] = ("未找到 WorkBuddy 桌面端安装目录。请确认已安装桌面版，"
                        "或用 --install-dir 指定 WorkBuddy.exe 所在目录。")
        return v, 3
    asar = inst / "resources" / "app.asar"
    # 3) 版本号（展示用）
    exe = next((inst / n for n in EXE_NAMES if (inst / n).is_file()), None)
    ver = read_product_version(exe) if exe else None
    v["client_version"] = ver
    if ver:
        vt = version_tuple(ver)
        minv = version_tuple(SUPPORT_MIN_VERSION)
        v["version_ok"] = vt >= minv
    else:
        v["version_ok"] = None  # 读不到版本号时不凭此判死
    # 4) asar 特征检测（比版本号更可靠）
    markers = asar_feature_support(asar)
    v["feature_markers"] = sorted(markers) if markers is not None else None
    if markers is None:
        v["verdict"] = "asar_unreadable"
        v["message"] = f"无法读取 {asar}（权限或路径异常），无法判定功能支持。"
        return v, 3
    client_supports = len(markers) == len(FEATURE_MARKERS)
    v["client_supports_appearance"] = client_supports
    if not client_supports:
        v["verdict"] = "client_too_old"
        v["message"] = (f"当前客户端（{ver or '版本未知'}）未包含外观主题功能"
                        f"（该功能自 {SUPPORT_MIN_VERSION} 起提供）。请先升级 WorkBuddy 桌面端"
                        f"至 {SUPPORT_MIN_VERSION} 或更高版本，再使用本 skill。")
        return v, 3
    # 5) 运行时证据：外观缓存目录
    theme_count = len(list_theme_dirs())
    v["appearance_dir"] = str(APPEARANCE_DIR)
    v["theme_dir_count"] = theme_count
    if APPEARANCE_DIR.is_dir() and theme_count > 0:
        v["verdict"] = "supported"
        v["message"] = (f"客户端 {ver or ''} 支持外观主题功能，且已缓存 {theme_count} 个主题，"
                        "可以换肤。")
        return v, 0
    # 客户端支持但从未用过主题：还需云端灰度开关与账号版位两道检查（客户端无法程序化
    # 读取），引导用户自查「设置 → 外观」入口。
    v["verdict"] = "supported_not_activated"
    v["message"] = (f"客户端 {ver or ''} 具备外观功能，但尚未使用过任何主题"
                    "（未发现本地缓存）。请让用户打开 设置→外观："
                    "① 有主题入口 → 随意选中一款主题后重跑 detect；"
                    "② 无外观入口 → 可能是云端灰度未放开或账号非个人版"
                    "（外观功能仅对个人版开放，企业版/ultimate/exclusive 不支持）。")
    return v, 0


def cmd_check(args):
    v, code = preflight(args.install_dir)
    print(json.dumps(v, ensure_ascii=False, indent=2))
    sys.exit(code)


# ── detect ──────────────────────────────────────────────────────────────

# 外观缓存目录命名：theme-<resourceKey>-<updatedAt(ms)>
DIR_NAME_RE = re.compile(r"(theme-[a-z0-9]+)-(\d+)")

# 主题包内的主样式文件名。5.5.x 为 skin.css；**5.6.2 起官方改用 skin.v2.css**
# （2026-09-22 实测：同一主题目录内出现 skin.v2.css，客户端优先加载它；漏覆盖即皮肤失效）。
# 用正则一并匹配，避免客户端再次改名或追加版本后缀时漏覆盖。
SKIN_CSS_RE = re.compile(r"^skin(\.v\d+)?\.css$", re.IGNORECASE)


def find_skin_css(theme_dir):
    """列出主题目录内全部待覆盖的皮肤样式文件（skin.css / skin.v2.css / …）。"""
    return [p for p in theme_dir.rglob("*.css") if SKIN_CSS_RE.match(p.name)]


def dir_timestamp(dir_name):
    """提取目录名尾部的 updatedAt（毫秒）；取不到返回 -1（排序时排最前）。"""
    m = DIR_NAME_RE.fullmatch(dir_name)
    return int(m.group(2)) if m else -1


def is_reskinned(theme_dir):
    """该主题目录是否已替换为自定义皮肤。

    **5.11.3 起主进程只读 `<dir>/skin.v2.css`**（`DesktopAppearanceRepo.doGetLocalResource`，
    读到即返回、不联网校验），故以其为唯一生效基准：只要有它带标记即判「已替换」。
    旧版（≤5.8.x）两者皆读，此时退回「全部 skin*.css 都带标记」的严格判定——
    2026-09-22 曾因只覆盖一部分而静默失效，该口径保留作兜底。
    """
    v2 = theme_dir / "skin.v2.css"
    if v2.is_file():
        try:
            return SKIN_MARK in v2.read_text(encoding="utf-8", errors="ignore")[:200]
        except Exception:
            return False
    files = find_skin_css(theme_dir)
    if not files:
        return False
    try:
        return all(SKIN_MARK in p.read_text(encoding="utf-8", errors="ignore")[:200]
                   for p in files)
    except Exception:
        return False


def latest_theme_dir(key, dirs=None):
    """按 resourceKey 取该主题**当前最新**的缓存目录（不依赖字典序）。

    key 可带或不带 `theme-` 前缀。返回 list_theme_dirs() 的元素或 None。
    官方更新主题时会新建 updatedAt 更大的目录，客户端改用新目录——因此
    「最新目录」才是客户端实际加载的那个，健康判定必须基于它。
    """
    k = key if key.startswith("theme-") else f"theme-{key}"
    pool = dirs if dirs is not None else list_theme_dirs()
    cands = [d for d in pool if d["resource_key"] == k]
    if not cands:
        return None
    return max(cands, key=lambda x: dir_timestamp(x["dir_name"]))


def list_theme_dirs():
    """返回 [ {resource_key, dir_name, mtime, skin_label, reskinned} ]"""
    if not APPEARANCE_DIR.is_dir():
        return []
    out = []
    for d in sorted(APPEARANCE_DIR.iterdir()):
        m = DIR_NAME_RE.fullmatch(d.name)
        if not d.is_dir() or not m:
            continue
        key = m.group(1)
        label = ""
        cjk_hint = ""
        # 从子目录名推断皮肤标识（workbuddy-skin-xxx / 中文包名）
        subs = [p.name for p in d.iterdir() if p.is_dir()]
        if subs:
            label = subs[0]
            # 官方限时主题常带中文自述目录名（如「张韶涵主题皮肤-v11」），
            # 可作为未知 resourceKey 的名称佐证，避免仅靠推断误认主题
            for s in subs:
                if re.search(r"[\u4e00-\u9fff]", s):
                    cjk_hint = s
                    break
        reskinned = is_reskinned(d)
        out.append({
            "resource_key": key,
            "dir_name": d.name,
            "mtime": int(d.stat().st_mtime),
            "mtime_h": time.strftime("%Y-%m-%d %H:%M", time.localtime(d.stat().st_mtime)),
            "skin_label": label,
            "cjk_hint": cjk_hint,
            "reskinned": reskinned,
        })
    return out


def cmd_detect(_args):
    # 先做环境预检（客户端是否支持外观功能），不支持则终止并给出指引
    v, code = preflight(None)
    print(f"[reskin] 预检：{v['message']}")
    if code != 0:
        sys.exit(code)
    if not APPEARANCE_DIR.is_dir():
        die(f"未找到外观缓存目录：{APPEARANCE_DIR}\n请确认 WorkBuddy 已安装，并在 设置→外观 中启用过任意主题一次。")
    dirs = list_theme_dirs()
    name_of = {}
    for k, v in THEME_MAP["confirmed"].items():
        name_of[f"theme-{k}"] = (v, "confirmed")
    for k, v in THEME_MAP["probable"].items():
        name_of.setdefault(f"theme-{k}", (v, "probable"))
    for k, v in THEME_MAP["known_extra"].items():
        name_of.setdefault(f"theme-{k}", (v, "limited"))
    dirs.sort(key=lambda x: -x["mtime"])
    print(f"外观缓存目录：{APPEARANCE_DIR}")
    print(f"共 {len(dirs)} 个主题目录（按最近使用排序）：\n")
    for d in dirs:
        label, conf = name_of.get(d["resource_key"], ("?", "unknown"))
        flag = "  ← 已替换为自定义皮肤" if d["reskinned"] else ""
        note = {"confirmed": "", "probable": "（推断，请向用户确认）",
                "limited": "（限时款，勿选）", "unknown": "（未知主题）"}[conf]
        if conf == "unknown" and d.get("cjk_hint"):
            label, note = d["cjk_hint"], "（本地目录自述名，供参考；请与用户确认）"
        print(f"  {d['dir_name']}  mtime={d['mtime_h']}  子皮肤={d['skin_label']}")
        print(f"      → {label}{note}{flag}")
    print("\n提示：若目标主题不在列表或映射存疑，让用户在 设置→外观 点选一次该主题"
          "（触发缓存下载/更新目录 mtime），然后重新运行 detect。")


# ── 取色 ────────────────────────────────────────────────────────────────

def sample_image(im, size=160):
    small = im.resize((size, size))
    px = small.load()
    return [px[x, y] for y in range(size) for x in range(size)]


def pick_accent(pixels):
    """HSV 30° 桶统计，饱和度加权；返回 (hex, confidence)"""
    buckets = {}
    for r, g, b in pixels:
        h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        if not (0.22 <= s <= 0.85 and 0.30 <= v <= 0.92):
            continue
        bk = int(h * 12) % 12
        w = s
        e = buckets.setdefault(bk, [0.0, [], []])
        e[0] += w
        e[1].append((r, g, b))
        e[2].append(s)
    if not buckets:
        return None, 0.0
    bk = max(buckets, key=lambda k: buckets[k][0])
    total_w, cols, sats = buckets[bk]
    conf = clamp(total_w / (len(pixels) * 0.5), 0, 1)
    avg = tuple(round(sum(c[i] for c in cols) / len(cols)) for i in range(3))
    return "#%02X%02X%02X" % avg, conf


def lighten_to(hex_color, l_target=0.93):
    r, g, b = int(hex_color[1:3], 16), int(hex_color[3:5], 16), int(hex_color[5:7], 16)
    h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
    r2, g2, b2 = colorsys.hls_to_rgb(h, l_target, min(s, 0.10))
    return "#%02X%02X%02X" % (round(r2 * 255), round(g2 * 255), round(b2 * 255))


def shift_hue(hex_color, deg, s_mul=0.9, l_mul=1.0):
    r, g, b = int(hex_color[1:3], 16), int(hex_color[3:5], 16), int(hex_color[5:7], 16)
    h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
    r2, g2, b2 = colorsys.hls_to_rgb((h + deg / 360) % 1.0, clamp(l * l_mul, 0, 1), clamp(s * s_mul, 0, 1))
    return "#%02X%02X%02X" % (round(r2 * 255), round(g2 * 255), round(b2 * 255))


def luminance(hex_color):
    def ch(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = int(hex_color[1:3], 16), int(hex_color[3:5], 16), int(hex_color[5:7], 16)
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast(a, b):
    la, lb = luminance(a), luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def derive_colors(im):
    """从图片派生四色；置信不足或对比度不足时逐项回退默认。"""
    pixels = sample_image(im)
    colors, notes = {}, []
    accent, conf = pick_accent(pixels)
    if accent and conf >= 0.15:
        colors["accent"] = accent
        notes.append(f"accent 取自图片主色（置信度 {conf:.2f}）")
    else:
        colors["accent"] = DEFAULT_COLORS["accent"]
        notes.append("accent 置信不足，回退默认暖金")
    colors["secondary"] = shift_hue(colors["accent"], 25, s_mul=0.95, l_mul=0.95)
    surface_src = lighten_to(colors["accent"], 0.93)
    colors["surface"] = surface_src
    text_cand = shift_hue(colors["accent"], 0, s_mul=0.35, l_mul=0.16)
    colors["text"] = text_cand if contrast(colors["surface"], text_cand) >= 7.0 else DEFAULT_COLORS["text"]
    if contrast(colors["surface"], colors["text"]) < 7.0:
        colors["text"] = DEFAULT_COLORS["text"]
        notes.append("text 对比度不足，回退默认深棕")
    return colors, notes


# ── CSS 模板（移植自 skin-studio src/skin-css.mjs，规则一字不差）────────

CSS_TEMPLATE = """/* %%MARK%%%%ID%% | generated by zys-workbuddy-reskin */
body[data-application-name=workbuddy] {
  --wb-accent: %%ACCENT%%;
  --wb-secondary: %%SECONDARY%%;
  --wb-surface: %%SURFACE%%;
  --wb-text: %%TEXT%%;

  --cb-bg-primary: var(--wb-surface) !important;
  --cb-bg-secondary: color-mix(in srgb, var(--wb-surface) 94%, transparent) !important;
  --cb-panel-bg-primary: color-mix(in srgb, var(--wb-surface) 88%, transparent) !important;
  --cb-team-member-card-background: color-mix(in srgb, var(--wb-surface) 88%, transparent) !important;

  --cb-text-primary: var(--wb-text) !important;
  --cb-text-secondary: color-mix(in srgb, var(--wb-text) 70%, transparent) !important;
  --cb-text-disabled: color-mix(in srgb, var(--wb-text) 42%, transparent) !important;
  --cb-text-link: var(--wb-accent) !important;
  --cb-text-error-active: var(--wb-accent) !important;

  --cb-vscode-editor-background: var(--wb-surface) !important;
  --cb-vscode-sideBar-background: color-mix(in srgb, var(--wb-surface) 90%, transparent) !important;
  --cb-vscode-foreground: var(--wb-text) !important;
  --cb-vscode-editor-foreground: var(--wb-text) !important;
  --cb-vscode-descriptionForeground: color-mix(in srgb, var(--wb-text) 70%, transparent) !important;
  --cb-vscode-titleBar-activeBackground: var(--wb-accent) !important;
  --cb-vscode-titleBar-activeForeground: #ffffff !important;
  --cb-vscode-titleBar-inactiveBackground: color-mix(in srgb, var(--wb-accent) 80%, var(--wb-surface)) !important;
  --cb-vscode-titleBar-inactiveForeground: color-mix(in srgb, #ffffff 70%, transparent) !important;
  --cb-titlebar-control-hover-background: color-mix(in srgb, var(--wb-accent) 16%, transparent) !important;
  --cb-vscode-input-background: color-mix(in srgb, var(--wb-surface) 88%, transparent) !important;
  --cb-vscode-dropdown-background: color-mix(in srgb, var(--wb-surface) 94%, transparent) !important;
  --cb-vscode-list-hoverBackground: color-mix(in srgb, var(--wb-accent) 16%, transparent) !important;
  --cb-vscode-toolbar-hoverBackground: color-mix(in srgb, var(--wb-accent) 16%, transparent) !important;
  --cb-vscode-scrollbarSlider-background: color-mix(in srgb, var(--wb-accent) 30%, transparent) !important;
  --cb-vscode-scrollbarSlider-hoverBackground: color-mix(in srgb, var(--wb-accent) 50%, transparent) !important;
  --cb-vscode-textLink-foreground: var(--wb-accent) !important;
  --cb-vscode-widget-border: color-mix(in srgb, var(--wb-accent) 45%, transparent) !important;
  --cb-vscode-panel-border: color-mix(in srgb, var(--wb-accent) 30%, transparent) !important;

  --cb-button-dark-background: var(--wb-accent) !important;
  --cb-button-dark-foreground: #ffffff !important;
  --cb-button-dark-hover-background: color-mix(in srgb, var(--wb-accent) 85%, #000000) !important;
  --cb-vscode-button-background: var(--wb-accent) !important;
  --cb-vscode-button-foreground: #ffffff !important;
  --cb-vscode-button-hoverBackground: color-mix(in srgb, var(--wb-accent) 85%, #000000) !important;

  --cb-stroke-secondary: color-mix(in srgb, var(--wb-accent) 45%, transparent) !important;
  --cb-markdown-hr-border-color: color-mix(in srgb, var(--wb-accent) 30%, transparent) !important;
}

/* ── 背景图载体（跨版本兼容）─────────────────────────────────────────
   v1（≤5.5.x）：整屏背景挂在 #root。
   v2（5.6.2+）：客户端改用新容器——页面主区为 .wb-home-route（新路由 modules/home）
   或 .main-content--welcome（旧路由），最外层为 .teams-container。
   实测 5.6.2 官方主题包中 #root / [data-view-id] 出现 0 次，故必须并列书写。 */
/* 背景图统一存于 CSS 变量：base64 约 350KB，若在多个规则块内联会突破官方
   512KB 上限，故只在此声明一次，其余规则一律 var() 引用。 */
:root, body { --zys-skin-hero: url("%%HERO%%"); }

#root,
:root .teams-container,
body .teams-container,
:root .workbuddy-app,
:root .teams-main-content,
:root [data-view-id="main-content"],
:root .wb-home-route,
:root .teams-content-wrapper .teams-main-content .main-content--welcome {
  color: var(--wb-text) !important;
  background:
    linear-gradient(90deg, color-mix(in srgb, var(--wb-surface) 96%, transparent) 0 22%, transparent 46%),
    linear-gradient(180deg, transparent 0 45%, color-mix(in srgb, var(--wb-surface) 78%, transparent) 78% 100%),
    var(--zys-skin-hero) right center / cover no-repeat fixed !important;
}

:root .wb-home-route > .workbuddy-topbar,
:root .wb-home-route .wb-home-cloud-header { background: var(--wb-surface) !important; }

/* ── v2 独立视图页面 ────────────────────────────────────────────────
   以下页面不在 [data-view-id] 体系内，主容器自带不透明背景、会挡住外层图，
   故单独为它们承载背景图（2026-09-22 实测：「助理」与「定时任务」曾被挡）。
     · 助理              → claw 工作区
     · 定时任务          → automation
     · 专家·技能·连接器  → expert-center */
:root .automation-main-page,
:root .code-buddy-automation,
:root .automation-workspace__content,
:root .claw-workspace__main,
:root [class*="claw-workspace"],
:root .expert-center-light .ec-page-layout .ec-main-content,
:root .ec-main-content {
  background:
    linear-gradient(90deg, color-mix(in srgb, var(--wb-surface) 96%, transparent) 0 22%, transparent 46%),
    linear-gradient(180deg, transparent 0 45%, color-mix(in srgb, var(--wb-surface) 78%, transparent) 78% 100%),
    var(--zys-skin-hero) right center / cover no-repeat fixed !important;
}

.conversation-list,
.main-content,
.main-content--welcome,
.sidebar-next { background: transparent !important; }

[data-view-id=sidebar] {
  background: color-mix(in srgb, var(--wb-surface) 88%, transparent) !important;
  border-right: 1px solid color-mix(in srgb, var(--wb-accent) 45%, transparent) !important;
  backdrop-filter: blur(20px) saturate(1.12);
}

/* 注：v2（5.6.2+）下 [data-view-id="main-content"] 由「背景图载体」承载背景图，
   不再置透明；v1 场景该元素本就透明（图在外层 #root），两层同为 fixed 同图不冲突。 */

[data-view-id=main-content] .workbuddy-topbar,
div[data-testid=conversation-topbar] {
  background: var(--wb-surface) !important;
  background-color: var(--wb-surface) !important;
  opacity: 1 !important;
  border-bottom: 1px solid color-mix(in srgb, var(--wb-accent) 30%, transparent) !important;
}

div#workbuddy-menubar-container {
  background: var(--wb-surface) !important;
  background-color: var(--wb-surface) !important;
  opacity: 1 !important;
  border-bottom: 1px solid color-mix(in srgb, var(--wb-accent) 30%, transparent) !important;
}

main.wb-home-route { background: transparent !important; }

.conversation-shell {
  background: color-mix(in srgb, var(--wb-surface) 33%, transparent) !important;
}

[data-view-id=detail-panel] {
  background: color-mix(in srgb, var(--wb-surface) 88%, transparent) !important;
  backdrop-filter: blur(18px) saturate(1.08);
}
%%BRAND%%"""

BRAND_TMPL = """
#root::before {
  position: fixed;
  z-index: 20;
  top: 60px;
  left: max(300px, 22vw);
  content: %%BRAND%%;
  color: var(--wb-accent);
  font: 800 clamp(16px, 2vw, 30px)/1.2 ui-rounded, system-ui;
  text-shadow: 0 2px 10px white;
  pointer-events: none;
}

#root::after {
  position: fixed;
  z-index: 20;
  top: 104px;
  left: max(300px, 22vw);
  max-width: 42vw;
  content: %%HEADLINE%%;
  color: var(--wb-text);
  font: 750 clamp(18px, 2.7vw, 42px)/1.15 ui-rounded, system-ui;
  text-shadow: 0 2px 12px white;
  pointer-events: none;
}
"""


def official_base_from_cache(theme_key=None):
    """从本机主题缓存直接取官方原版底稿（**新用户首次使用的唯一来源**）。

    背景（2026-11-27 修复）：`official_base_css()` 原先只认 `backups/`，
    而新装用户的 `backups/` 为空 → `rebuild --from-official` 直接报错，
    首次换肤只能退回只覆盖 100 个选择器的自研模板。
    但官方原版其实就在 `appearance-resources/<主题目录>/skin.v2.css`，
    这里直接读取，并把结果拷进 `backups/` 供后续复用。
    """
    if not APPEARANCE_DIR.is_dir():
        return None
    want = (theme_key or "").replace("theme-", "")
    cands = []
    for d in APPEARANCE_DIR.iterdir():
        m = DIR_NAME_RE.fullmatch(d.name)
        if not d.is_dir() or not m:
            continue
        p = d / "skin.v2.css"
        if not p.is_file():
            continue
        try:
            head = p.read_text(encoding="utf-8", errors="ignore")[:200]
        except Exception:
            continue
        if SKIN_MARK in head:          # 已被我们覆盖，不是官方原版
            continue
        key = m.group(1).replace("theme-", "")
        # 排序：同 key 优先 → updatedAt 最新者优先（官方重发会新建目录）→ 文件更大者优先
        cands.append((0 if key == want else 1, -dir_timestamp(d.name), -p.stat().st_size, p))
    if not cands:
        return None
    # 指定了 theme_key 时**只允许同 key**：绝不能拿别的主题底稿顶替，
    # 否则色相偏移的源色与变量体系都来自另一个主题，配色必然跑偏
    # （2026-11-27 实测：tkbera 被覆盖后误取到「小雪」的底稿）。
    if want:
        same = [c for c in cands if c[0] == 0]
        if not same:
            return None
        cands = same
    cands.sort()
    src = cands[0][3]
    # 顺手备份，后续 rebuild 可直接命中 backups/（命名含 orig5 以命中优先规则）
    try:
        dest = BACKUPS_DIR / (src.parent.name + ".orig5auto")
        dest.mkdir(parents=True, exist_ok=True)
        dst = dest / "skin.v2.css"
        if not dst.is_file() or dst.stat().st_size != src.stat().st_size:
            shutil.copy2(src, dst)
    except Exception:
        pass
    return src


def official_base_css(theme_key=None):
    """取官方原版底稿。

    顺序：① **当前客户端主题目录中的官方原版**（保证与客户端版本同步；
             5.13.2 底稿 2.6–2.9MB，若误用 backups 里 5.11.x 的 488KB 底稿会覆盖不全）；
          ② `backups/` 中同 key 的官方原版（离线兜底）；
          ③ 任意备份（仅 theme_key 未指定时）。
    关键：**按主题 key 精确匹配**。若只按 mtime 取最新，会拿到别的主题的备份
    （实测曾取到「伙伴」的蓝色底稿，导致暖金被偏移成橙色）。
    """
    def pick(pattern):
        cands = []
        for d in BACKUPS_DIR.glob("*.orig*"):   # 兼容 .orig_<时间戳> 与 .orig5.11.3
            if pattern and pattern not in d.name:
                continue
            for name in ("skin.v2.css", "skin.css"):
                p = d / name
                if p.is_file():
                    cands.append(p)
        # 优先大底稿（新版选择器更全），其次按 mtime
        cands.sort(key=lambda p: (p.stat().st_size, p.stat().st_mtime), reverse=True)
        return cands[0] if cands else None

    live = official_base_from_cache(theme_key)
    if live:
        return live
    if theme_key:
        return pick(f"theme-{theme_key}-")
    # 未指定壳：优先有风（默认壳），再退回任意
    return pick("theme-tkbera-") or pick(None)


def _hls(hexstr):
    r, g, b = (int(hexstr[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return colorsys.rgb_to_hls(r, g, b)


def hue_shift_css(base_css, from_hex, to_hex, surface_hex=None):
    """把 base_css 中所有颜色从官方主色系映射到皮肤定稿色系。

    五类颜色分别处理（5.13.2 兼容，2026-12-23 实证）：
      1. 纯灰（s<0.08）                     → 原样保留，保住文字对比度
      2. 目标色相附近的浅色（l>0.72）        → 色度压至 surface 的 chroma，保留明度层次
         （5.13.2 底稿大量 hsl(36.5 60% 92%) 高饱和奶黄，旧逻辑不处理 hsl 致配色残留）
      3. 目标色相附近的中暗色且主色同相      → 按目标/源明度差提亮，避免 delta≈0 不改色
         （同心圆 #766538 与定稿 #A08A52 同为 44°/43°，纯色相偏移等于没做）；
         **文字色除外**（`color:` 与 `--*-text-*`/`--*-foreground*` 变量保持原明度，
         2026-12-24 实测：全量提亮会把深棕文字 #59452B 抬成 #89753D，致可读性下降）
      4. 其他浅色（s<0.22 且 l>0.72）        → 归一到 surface 色相，保留明度
      5. 其余（强调色与功能色）              → 整体色相偏移

    支持 hex / rgb（整数或小数、空格或逗号、含 alpha）/ hsl / hsla 写法。
    """
    fh, f_l, f_s = _hls(from_hex)
    th, t_l, t_s = _hls(to_hex)
    fh_deg, th_deg = fh * 360, th * 360
    delta = ((th_deg - fh_deg + 180) % 360) - 180
    same_hue = abs(delta) < 8
    lift = clamp(t_l - f_l, 0.0, 0.18) if same_hue else 0.0
    sat_scale = clamp(t_s / max(0.05, f_s), 0.85, 1.30) if same_hue else 1.0

    if surface_hex:
        sh, s_l, s_s = colorsys.rgb_to_hls(*(int(surface_hex[i:i + 2], 16) / 255 for i in (1, 3, 5)))
    else:
        sh, s_l, s_s = th, 0.95, 0.06
    surf_chroma = (1 - abs(2 * s_l - 1)) * s_s

    def is_text_decl(src, pos):
        """判定颜色是否处于文字用途声明（color: / --*-text-* / --*-foreground*）。

        排除 background-color / border-color / outline-color 等非文字属性，
        避免把按钮、边框等主色块误判为文字而漏提亮。
        """
        left = max(src.rfind(";", 0, pos), src.rfind("{", 0, pos), src.rfind("}", 0, pos))
        decl = src[left + 1:pos].lstrip().lower()
        if re.match(r"^(?:[\w-]*-)?color\s*:", decl):
            if not re.match(r"^(background|border|outline|caret|column-rule|accent|text-decoration)", decl):
                return True
        if re.match(r"^--[\w-]*(?:text|foreground|font)[\w-]*\s*:", decl):
            return True
        return False

    def transform(h, l, s, allow_lift=True):
        if s < 0.08:
            return None
        hdeg = h * 360
        near = abs(((hdeg - th_deg + 180) % 360) - 180) <= 28
        pull = (((th_deg - hdeg + 180) % 360) - 180) / 360.0 * 0.35
        if l > 0.72:
            if near:
                max_s = min(surf_chroma / max(0.02, 1 - abs(2 * l - 1)), 0.22)
                return (h + pull) % 1.0, l, min(s, max_s)
            if s < 0.22:
                return sh, min(l, 0.985), s_s
            return (h + delta / 360.0) % 1.0, l, s
        if allow_lift and near and same_hue and 0.18 < l <= 0.65:
            return (h + pull) % 1.0, min(0.64, l + lift), min(0.55, s * sat_scale)
        return (h + delta / 360.0) % 1.0, l, s

    def from_rgb(r, g, b, allow_lift=True):
        return transform(*colorsys.rgb_to_hls(r / 255, g / 255, b / 255), allow_lift=allow_lift)

    def to_rgb255(got):
        nr, ng, nb = colorsys.hls_to_rgb(got[0] % 1.0, clamp(got[1], 0.0, 1.0),
                                         clamp(got[2], 0.0, 1.0))
        return round(nr * 255), round(ng * 255), round(nb * 255)

    def sub_hex(m, src):
        orig = m.group(0)
        hx = orig[:7]
        try:
            r8, g8, b8 = (int(hx[i:i + 2], 16) for i in (1, 3, 5))
        except Exception:
            return orig
        got = from_rgb(r8, g8, b8, allow_lift=not is_text_decl(src, m.start()))
        if got is None:
            return orig
        out = "#%02X%02X%02X" % to_rgb255(got)
        return out + orig[7:] if len(orig) > 7 else out

    def sub_rgb(m, src):
        whole, body = m.group(0), m.group(1)
        mm = re.match(r"^\s*([\d.]+)\s*([, ])\s*([\d.]+)\s*([, ])\s*([\d.]+)(.*)$", body)
        if not mm:
            return whole
        try:
            r, g, b = float(mm.group(1)), float(mm.group(3)), float(mm.group(5))
        except ValueError:
            return whole
        got = from_rgb(r, g, b, allow_lift=not is_text_decl(src, m.start()))
        if got is None:
            return whole
        rr, gg, bb = to_rgb255(got)
        fn = "rgba" if m.group(0).lower().startswith("rgba") else "rgb"
        return f"{fn}({rr}{mm.group(2)}{gg}{mm.group(4)}{bb}{mm.group(6)})"

    def sub_hsl(m, src):
        h = float(m.group(1)) / 360.0
        s = float(m.group(2)) / 100.0
        l = float(m.group(3)) / 100.0
        got = transform(h, l, s, allow_lift=not is_text_decl(src, m.start()))
        if got is None:
            return m.group(0)
        tail = m.group(4) or ""
        fn = "hsla" if (m.group(0).lower().startswith("hsla") or tail.strip().startswith(",")) else "hsl"
        return fn + "(%.4f %.4f%% %.4f%%%s)" % (got[0] * 360, got[2] * 100, got[1] * 100, tail)

    css = re.sub(r"#[0-9A-Fa-f]{6}(?:[0-9A-Fa-f]{2})?(?![0-9A-Fa-f])",
                 lambda m: sub_hex(m, base_css), base_css)
    css = re.sub(r"rgba?\(([^)]*)\)", lambda m: sub_rgb(m, css), css, flags=re.I)
    css = re.sub(r"hsla?\(\s*([\d.]+)(?:deg)?[, ]\s*([\d.]+)%[, ]\s*([\d.]+)%([^)]*)\)",
                 lambda m: sub_hsl(m, css), css, flags=re.I)
    return css


STRUCTURE_PATCH = """

/* ═══ 结构补丁：透明层次与顶栏 ═════════════════════════════════════════
   官方底稿只含颜色与背景图，不含本皮肤的「薄纱 / 磨砂 / 顶栏不透明」设计，
   故追加在最末以保证优先级（同特异性下后者胜）。
   注意：不要对 .wb-home-route 置透明——官方底稿的背景图就挂在该元素上。 */

/* ── 背景图载体（关键）─────────────────────────────────────────────
   官方底稿只把背景图挂在首页 .wb-home-route 上，会话页/外层容器是**纯色**。
   因此换用官方底稿后，会话页会"透出一片纯色"而不是图。
   这里按自研模板的成熟做法，给会话页与外层容器统一铺同一张图（fixed 保证位置一致）。 */
#root,
:root .teams-container,
body .teams-container,
:root .workbuddy-app,
:root .teams-main-content,
:root .teams-content-wrapper,
:root [data-view-id="main-content"],
:root .wb-home-route,
:root .teams-content-wrapper .teams-main-content .main-content--welcome,
:root .conversation-page-chrome,
:root .conversation-page-chrome__shell,
:root .conversation-page-chrome__content {
  background-image: var(--zys-skin-hero) !important;
  background-size: cover !important;
  background-position: right center !important;
  background-repeat: no-repeat !important;
  background-attachment: fixed !important;
}

.conversation-list,
.main-content,
.main-content--welcome,
.sidebar-next { background: transparent !important; }

/* 会话页的网格容器（CSS Modules 类名，带 hash）会铺实色挡住背景图 → 置透明 */
[class*="gridViewItem"],
[class*="gridView"],
.teams-grid-scroll-content {
  background-color: transparent !important;
  background-image: none !important;
}

[data-view-id="sidebar"] {
  background: %%PANEL%% !important;
  border-right: 1px solid %%ACCENT_LINE%% !important;
  backdrop-filter: blur(20px) saturate(1.12);
  -webkit-backdrop-filter: blur(20px) saturate(1.12);
}

[data-view-id="main-content"] .workbuddy-topbar,
div[data-testid="conversation-topbar"],
div#workbuddy-menubar-container {
  background: var(--wb-surface) !important;
  background-color: var(--wb-surface) !important;
  opacity: 1 !important;
  border-bottom: 1px solid color-mix(in srgb, var(--wb-accent) 30%, transparent) !important;
}

/* 会话内容区：33% 暖金薄纱，让背景图隐约透出
   注：这里用显式 rgba 而非 color-mix——实测 color-mix 在本元素上未解析成功
   （计算值退化为全透明），改用字面量可稳定生效。%%VEIL%% 由生成器替换。 */
.conversation-shell {
  background: %%VEIL%% !important;
}

[data-view-id="detail-panel"] {
  background: %%PANEL%% !important;
  backdrop-filter: blur(18px) saturate(1.08);
  -webkit-backdrop-filter: blur(18px) saturate(1.08);
}
"""


STRUCTURE_PATCH_5113 = """

/* ═══ ZYS 结构补丁（5.11.3 适配）════════════════════════════════════════
   官方底稿只把背景图挂在首页，会话页与独立视图仍是纯色；此处按旧版验证过的
   层次参数补齐：外层与主区铺图、会话内容 33% 薄纱、侧栏 88% 磨砂、顶栏不透。
   变量名以 5.11.3 为准（--wb-bg-primary / --wb-bg-secondary 等；
   旧版的 --wb-surface / --wb-text-primary 在该版本已不存在）。 */

#root,
:root .teams-container,
body .teams-container,
:root .workbuddy-app,
:root .teams-main-content,
:root .teams-content-wrapper,
:root [data-view-id="main-content"],
:root .wb-home-route,
:root .teams-content-wrapper .teams-main-content .main-content--welcome,
:root .conversation-page-chrome,
:root .conversation-page-chrome__shell,
:root .conversation-page-chrome__content,
:root .claw-workspace__main,
:root [data-view-id="main-content"] > div {
  background-image: var(--zys-skin-hero) !important;
  background-size: cover !important;
  background-position: right center !important;
  background-repeat: no-repeat !important;
  background-attachment: fixed !important;
}

.conversation-list,
.main-content,
.main-content--welcome,
.sidebar-next,
[class*="gridViewItem"],
[class*="gridView"],
.teams-grid-scroll-content {
  background-color: transparent !important;
  background-image: none !important;
}

[data-view-id="sidebar"] {
  background: %%PANEL%% !important;
  border-right: 1px solid %%ACCENT_LINE%% !important;
  backdrop-filter: blur(20px) saturate(1.12);
  -webkit-backdrop-filter: blur(20px) saturate(1.12);
}

[data-view-id="main-content"] .workbuddy-topbar,
div[data-testid="conversation-topbar"],
div#workbuddy-menubar-container {
  background: var(--wb-bg-primary) !important;
  background-color: var(--wb-bg-primary) !important;
  opacity: 1 !important;
  border-bottom: 1px solid %%ACCENT_LINE%% !important;
}

.conversation-shell {
  background: %%VEIL%% !important;
}

[data-view-id="detail-panel"] {
  background: %%PANEL%% !important;
  backdrop-filter: blur(18px) saturate(1.08);
  -webkit-backdrop-filter: blur(18px) saturate(1.08);
}

/* 强调色显式提亮：色相偏移只改 H/S、保留原明度，深绿（L≈0.30）会变成偏暗的褐金，
   与目标暖金观感不符，故对强调类变量直接覆盖为目标值。 */
:root, body,
body.light, .light, .cb-light {
  --wb-brand-accent: %%ACCENT%% !important;
  --wb-accent: %%ACCENT%% !important;
  --wb-accent-blue: %%ACCENT%% !important;
  --wb-brand-bright: %%ACCENT%% !important;
  --wb-text-link: %%ACCENT%% !important;
  --cb-text-link: %%ACCENT%% !important;
  --cb-button-primary: %%ACCENT%% !important;
  --vscode-textLink-foreground: %%ACCENT%% !important;
}
"""


def to_local_file(p):
    """Windows 绝对路径 → 客户端可识别的 local-file:// URL（官方主题包同款写法）。"""
    import urllib.parse
    posix = str(p).replace("\\", "/")
    return "local-file://local/" + "/".join(
        urllib.parse.quote(seg, safe="") for seg in posix.split("/"))


def build_css_from_official(base_css, accent_hex, hero_data_url, skin_id,
                            surface_hex=None, theme_dir=None):
    """官方底稿 + 整体色相偏移 + 换背景图（覆盖全部变量，免疫界面改版）。

    **5.11.3 行为**：官方底稿里的图片引用已是主进程改写后的绝对路径
    `url("local-file://local/.../<主题目录>/assets/custom/xxx.png")`。据此分类处理：
      · 吉祥物 `--wb-custom-img-img`、首页视频 `--wb-home-bg-video`、助理头像 svg → 关闭
        （不关会被官方素材盖住我们的背景，或出现官方角色形象）
      · 其余本地位图（首屏海报 / 浅色底图） → 统一换成我们的 hero

    hero 承载两种方式：
      · 传入 theme_dir → 把 hero 写入 `<theme_dir>/assets/custom/zys-hero.webp`，
        CSS 用 local-file 引用（**CSS 体积几乎不增**，可容纳 488KB 官方底稿且不超快照上限）
      · 未传 theme_dir → 退回 base64 内联（旧行为，体积紧张）
    """
    # 取出现频次最高的主色（避免 5.13.2 底稿中局部变量 #765a38 抢先于 :root 主色 #766538）
    hits = []
    for pat in (r"--wb-brand-accent\s*:\s*(#[0-9A-Fa-f]{6})",
                r"--cb-button-primary\s*:\s*(#[0-9A-Fa-f]{6})"):
        hits += re.findall(pat, base_css)
    official_accent = collections.Counter(h.upper() for h in hits).most_common(1)[0][0] \
        if hits else "#3c8c4e"

    css = hue_shift_css(base_css, official_accent, accent_hex, surface_hex)
    is_5113 = "local-file://" in css

    # hero 引用
    # 优先固定路径（技能目录内），**不随主题目录 updatedAt 变化**——
    # 否则每次面板刷新都会让旧 CSS 里的 hero 路径 404（2026-11-27 实际踩坑）。
    _fixed_hero = SKINS_DIR / skin_id / "hero.webp"
    if _fixed_hero.is_file():
        hero_ref = f'url("{to_local_file(_fixed_hero)}")'
    elif theme_dir and is_5113 and hero_data_url.startswith("data:"):
        try:
            raw = base64.b64decode(hero_data_url.split(",", 1)[1])
            dst = Path(theme_dir) / "assets" / "custom" / "zys-hero.webp"
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(raw)
            hero_ref = f'url("{to_local_file(dst)}")'
        except Exception:
            hero_ref = f'url("{hero_data_url}")'
    else:
        hero_ref = f'url("{hero_data_url}")'

    if is_5113:
        css = re.sub(r"--wb-custom-img-img:\s*url\([^)]*\)",
                     "--wb-custom-img-img: none", css)
        css = re.sub(r"--wb-home-bg-video:\s*url\([^)]*\)",
                     "--wb-home-bg-video: none", css)
        css = re.sub(r'url\("local-file://[^"]*local-assistant[^"]*"\)', "none", css)
        css = re.sub(r'url\("local-file://[^"]*"\)', hero_ref, css)
    else:
        # 旧底稿（≤5.8.x）图片是相对路径，注入后本就失效 → 全量换成 hero
        css = re.sub(r'url\("local-file://[^"]*"\)', hero_ref, css)
        css = re.sub(r"url\('local-file://[^']*'\)", hero_ref, css)
        css = re.sub(r"url\(local-file://[^)]*\)", hero_ref, css)

    header = (
        f"/* {SKIN_MARK}{skin_id} | base=official"
        f"{detect_base_version(base_css)}({official_accent}) "
        f"-> accent({accent_hex}) | generated by zys-workbuddy-reskin */\n"
        f":root, body {{ --zys-skin-hero: {hero_ref}; }}\n"
    )

    surf = surface_hex or "#F6F4EF"
    try:
        sr, sg, sb = (int(surf[i:i + 2], 16) for i in (1, 3, 5))
    except Exception:
        sr, sg, sb = 246, 244, 239
    try:
        ar, ag, ab = (int(accent_hex[i:i + 2], 16) for i in (1, 3, 5))
    except Exception:
        ar, ag, ab = 160, 138, 82

    if is_5113:
        patch = (STRUCTURE_PATCH_5113
                 .replace("%%PANEL%%", f"rgba({sr}, {sg}, {sb}, 0.88)")
                 .replace("%%ACCENT_LINE%%", f"rgba({ar}, {ag}, {ab}, 0.45)")
                 .replace("%%VEIL%%", f"rgba({sr}, {sg}, {sb}, 0.33)")
                 .replace("%%ACCENT%%", accent_hex))
    else:
        patch = STRUCTURE_PATCH.replace("%%VEIL%%", f"rgba({sr}, {sg}, {sb}, 0.33)")
        patch = patch.replace("%%PANEL%%", f"rgba({sr}, {sg}, {sb}, 0.88)")
        patch = patch.replace("%%ACCENT_LINE%%", f"rgba({ar}, {ag}, {ab}, 0.45)")
    return header + css + patch


def build_css(skin_id, colors, hero_data_url, brand="", headline=""):
    """自研模板路径（v1.3.0 之前的方式，保留兼容）。"""
    if brand or headline:
        brand_block = BRAND_TMPL.replace("%%BRAND%%", json.dumps(brand or " "))
        brand_block = brand_block.replace("%%HEADLINE%%", json.dumps(headline or " "))
    else:
        brand_block = ""
    css = CSS_TEMPLATE
    css = css.replace("%%MARK%%", SKIN_MARK)
    css = css.replace("%%ID%%", skin_id)
    css = css.replace("%%ACCENT%%", colors["accent"])
    css = css.replace("%%SECONDARY%%", colors["secondary"])
    css = css.replace("%%SURFACE%%", colors["surface"])
    css = css.replace("%%TEXT%%", colors["text"])
    css = css.replace("%%HERO%%", hero_data_url)
    css = css.replace("%%BRAND%%", brand_block)
    return css


# ── make ────────────────────────────────────────────────────────────────

def cmd_make(args):
    require_pillow()
    from PIL import Image, ImageOps

    src = Path(args.image)
    if not src.is_file():
        die(f"图片不存在：{src}")
    name = css_escape_id(args.name)
    out_dir = SKINS_DIR / name
    out_dir.mkdir(parents=True, exist_ok=True)

    im = Image.open(src)
    im = ImageOps.exif_transpose(im)
    if im.mode != "RGB":
        im = im.convert("RGB")

    # 亮度评估（均值）
    px = sample_image(im)
    mean_v = sum((p[0] + p[1] + p[2]) / 3 for p in px) / len(px)
    if mean_v < 90:
        print(f"[reskin] WARN: 图片平均亮度偏低（{mean_v:.0f}/255），建议换用明亮、低饱和的图片，否则界面可能偏暗。")

    colors, notes = derive_colors(im)
    for k, v in args.__dict__.items():
        if k in DEFAULT_COLORS and v:
            if not hex_ok(v):
                die(f"--{k} 需为 #RRGGBB 格式")
            colors[k] = v
            notes.append(f"{k} 手动指定 {v}")

    target_w = args.width
    q = args.quality
    hero_bytes = None
    data_url = ""
    # 优先使用官方底稿（覆盖 650+ 变量，5.8.x 必需）；缺失时退回自研模板
    _base = official_base_css(getattr(args, "theme_key", None))
    base_css = _base.read_text(encoding="utf-8", errors="ignore") if _base else None
    if base_css:
        print(f"[reskin] 底稿：{_base.parent.name}（官方底稿 + 色相偏移，{detect_base_version(base_css)}）")
    else:
        print("[reskin] 警告：未找到官方底稿，退回自研模板（5.8.x 下可能缺配色）")
    limit = css_size_limit(len(base_css.encode("utf-8")) if base_css else 0)
    for attempt in range(6):
        w, h = im.size
        if w > target_w:
            im2 = im.resize((target_w, round(h * target_w / w)), Image.LANCZOS)
        else:
            im2 = im
        # 先落盘壁纸：build_css_from_official 检测到 skins/<名>/hero.webp 存在时，
        # 会用 local-file 固定路径引用它，CSS 体积几乎不随图片增长
        # （否则 base64 内联会让 488KB 底稿直接突破 500KB 上限，新用户首次即失败）。
        hero_path = out_dir / "hero.webp"
        im2.save(hero_path, "WEBP", quality=q, method=4)
        hero_bytes = hero_path.read_bytes()
        data_url = "data:image/webp;base64," + base64.b64encode(hero_bytes).decode()
        if base_css:
            css = build_css_from_official(base_css, colors["accent"], data_url,
                                          name, colors.get("surface"))
        else:
            css = build_css(name, colors, data_url, args.brand, args.headline)
        if len(css.encode("utf-8")) <= limit:
            break
        if q > 50:
            q = max(50, q - 10)
        else:
            target_w = int(target_w * 0.85)
    else:
        die(f"无法压缩到 {limit // 1024}KB 以内，请提供更简洁的图片。")

    final_css = out_dir / "skin.css"
    final_css.write_text(css, encoding="utf-8")
    shutil.copy2(src, out_dir / f"source{src.suffix.lower()}")
    shutil.copy2(src, out_dir / f"source{src.suffix.lower()}")
    manifest = {
        "name": name,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source_image": str(src),
        "colors": colors,
        "notes": notes,
        "hero": {"width": target_w, "quality": q, "bytes": len(hero_bytes)},
        "css_bytes": len(css.encode("utf-8")),
        "target": None,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[reskin] 皮肤已生成：{out_dir}")
    print(f"  配色：{json.dumps(colors, ensure_ascii=False)}")
    for n in notes:
        print(f"  · {n}")
    print(f"  hero：宽{target_w}px / q{q} / {len(hero_bytes)//1024}KB；CSS 总计 {manifest['css_bytes']//1024}KB（上限 {limit//1024}KB）")
    _tk = getattr(args, "theme_key", None) or "<壳key>"
    print(f"  下一步：python scripts/reskin.py rebuild --name {name} "
          f"--from-official --theme-key {_tk} --apply")
    print("  （如需重启后也保持，再跑：python scripts/patch_zip_cache.py）")


def cmd_rebuild(args):
    """用皮肤目录内已有的 hero 与配色重新生成 skin.css（模板升级后重建）。

    不重新取色、不重新压缩——完全复用 make 时定稿的素材与颜色，结果稳定可预期。
    用途：CSS 模板升级（例如适配客户端新版皮肤机制）后批量重建已有皮肤，
    无需用户重新提供图片。
    """
    import base64 as _b64

    manifest, skin_dir = load_manifest(args.name)
    hero_path = skin_dir / "hero.webp"
    if not hero_path.is_file():
        die(f"未找到 hero 素材：{hero_path}（无法重建，请重新 make）")
    colors = manifest.get("colors") or DEFAULT_COLORS
    data_url = "data:image/webp;base64," + _b64.b64encode(hero_path.read_bytes()).decode()
    if getattr(args, "from_official", False):
        shell = (manifest.get("keep_shell")
                 or (manifest.get("target") or {}).get("dir_name") or "")
        mm = re.match(r"theme-([a-z0-9]+)-", shell)
        theme_key = (getattr(args, "theme_key", None)
                     or (mm.group(1) if mm else None))
        base = official_base_css(theme_key)
        if not base:
            die("找不到官方原版底稿。\n"
                f"  指定主题：{theme_key or '（未指定）'}\n"
                "  可能原因：该主题的缓存已被自定义皮肤覆盖，无法再取到官方原版。\n"
                "  处理：换一个**未被覆盖**的主题作壳，如\n"
                "        python scripts/reskin.py rebuild --name <名> --from-official --theme-key <key> --apply\n"
                "        或在 设置→外观 启用一次该主题后重试。")
        base_css = base.read_text(encoding="utf-8", errors="ignore")
        limit = css_size_limit(len(base_css.encode("utf-8")))
        print(f"[reskin] 底稿：{base.parent.name}（{len(base_css) // 1024} KB，"
              f"{detect_base_version(base_css)}，主题 {theme_key or '自动'}，上限 {limit // 1024} KB）")
        # 5.11.3+：hero 以固定路径 local-file 引用，CSS 体积几乎不随底稿增长
        tdir = find_theme_dir(theme_key) if theme_key else None
        css = build_css_from_official(base_css, colors["accent"], data_url,
                                      manifest.get("name", args.name),
                                      colors.get("surface"), theme_dir=tdir)
        hero_is_local = "--zys-skin-hero: url(\"local-file:" in css
    else:
        limit = CSS_TARGET_BYTES
        hero_is_local = False
        css = build_css(manifest.get("name", args.name), colors, data_url,
                        manifest.get("brand", ""), manifest.get("headline", ""))
    size = len(css.encode("utf-8"))
    if size > limit and getattr(args, "from_official", False) and not hero_is_local:
        # 官方底稿本身占 ~54KB，壁纸需要更小 → 自动递进压缩重试
        require_pillow()
        import io as _io
        from PIL import Image as _Image
        base_css = base.read_text(encoding="utf-8", errors="ignore")
        im = _Image.open(hero_path).convert("RGB")
        for q, w in ((78, None), (70, None), (70, 1600), (62, 1400), (55, 1200), (48, 1100)):
            tmp = im.copy()
            if w and tmp.width > w:
                tmp = tmp.resize((w, round(tmp.height * w / tmp.width)), _Image.LANCZOS)
            buf = _io.BytesIO()
            tmp.save(buf, "WEBP", quality=q, method=6)
            data_url = "data:image/webp;base64," + _b64.b64encode(buf.getvalue()).decode()
            css = build_css_from_official(base_css, colors["accent"], data_url,
                                          manifest.get("name", args.name),
                                          colors.get("surface"))
            size = len(css.encode("utf-8"))
            print(f"[reskin] 超限，压缩壁纸重试 q={q} w={w or 'orig'} → {size // 1024}KB")
            if size <= limit:
                break
    if size > limit:
        die(f"重建后 CSS 超限（{size // 1024}KB > {limit // 1024}KB），请重新 make 压缩 hero。")
    css_path = skin_dir / "skin.css"
    if args.dry_run:
        print(f"[reskin] DRY-RUN：将重建 {css_path}（{size // 1024}KB，配色 {colors.get('accent')}）")
        return
    css_path.write_text(css, encoding="utf-8")
    manifest["css_bytes"] = size
    manifest["rebuilt_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    (skin_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[reskin] 已重建 {css_path}（{size // 1024}KB，配色 {colors.get('accent')}）")
    if args.apply:
        r = reskin_carriers(args.name)
        print(f"[reskin] 已同步覆盖 {r['n_files']} 个主题目录：{', '.join(r['written'])}")
        print("生效方式：设置 → 外观 先选其他主题、再重新选中该主题（通常无需重启）。")
    else:
        print("下一步：python scripts/reskin.py redo --name %s" % args.name)


# ── apply / redo / rollback / status ───────────────────────────────────

def load_manifest(name):
    p = SKINS_DIR / css_escape_id(name) / "manifest.json"
    if not p.is_file():
        die(f"未找到皮肤 {name} 的 manifest：{p}\n请先运行 make。")
    return json.loads(p.read_text(encoding="utf-8")), p.parent


def find_theme_dir(theme_key):
    """定位该主题**当前最新**的缓存目录。

    按目录名尾部的 updatedAt 数值比较（而非字典序）——官方更新主题会新建
    updatedAt 更大的目录，客户端随即改用新目录，旧目录里的皮肤被旁路。
    """
    if not APPEARANCE_DIR.is_dir():
        die(f"未找到外观缓存目录：{APPEARANCE_DIR}")
    best, best_ts = None, -1
    for d in APPEARANCE_DIR.glob(f"theme-{theme_key}-*"):
        if not d.is_dir():
            continue
        ts = dir_timestamp(d.name)
        if ts > best_ts:
            best, best_ts = d, ts
    return best


def backup_theme(theme_dir):
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = BACKUPS_DIR / f"{theme_dir.name}.orig_{stamp}"
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(theme_dir, dest)
    return dest


def overwrite_css(theme_dir, css_path):
    css_text = css_path.read_text(encoding="utf-8")
    targets = find_skin_css(theme_dir)
    if not targets:
        die(f"目标目录中未找到皮肤样式文件（skin.css / skin.v2.css）：{theme_dir}")
    for t in targets:
        t.write_text(css_text, encoding="utf-8")
    # 5.11.3 LRU 按「目录 mtime」淘汰，而覆盖已存在文件只更新文件 mtime、不动目录 mtime；
    # 不主动保活，我们的壳会永远排在淘汰队首（2026-11-27 实测发现）。
    try:
        os.utime(theme_dir, None)
    except OSError:
        pass
    return targets


# 已过期/下架的限时主题：目录可能残留，但外观设置中已不可见。
# 2026-10-17 实测：张韶涵已过期；Jane金已下架；激战金秋仍有效（至 2026-11-02）。
EXPIRED_KEYS = {"tkhlwz", "tkhm0p"}


def is_visible_key(key):
    """该 resourceKey 是否在外观设置中可见（内置浅色/深色不落盘，不在此判断内）。"""
    k = re.sub(r"^theme-", "", key)
    if k in THEME_MAP["confirmed"]:
        return True
    return k in THEME_MAP["known_extra"] and k not in EXPIRED_KEYS


def theme_label_of(key):
    """resourceKey（可带 theme- 前缀）→ 官方主题名。"""
    k = re.sub(r"^theme-", "", key)
    return (THEME_MAP["confirmed"].get(k)
            or THEME_MAP["known_extra"].get(k)
            or "")


def all_carrier_dirs():
    """全部「可见主题」目录：按 resourceKey 去重，取每个 key 的最新目录。

    注意口径：
      - 目录数（含重复版本、过期残留）≥ 唯一 key 数
      - 「可见主题」指 confirmed 表中的长期主题（内置浅色/深色不落盘、不在此列）
    """
    dirs = list_theme_dirs()
    best = {}
    for d in dirs:
        k = d["resource_key"]
        if k not in best or dir_timestamp(d["dir_name"]) > dir_timestamp(best[k]["dir_name"]):
            best[k] = d
    out = []
    for k, d in best.items():
        out.append({"key": k, "dir": APPEARANCE_DIR / d["dir_name"],
                    "label": theme_label_of(k),
                    "visible": is_visible_key(k)})
    out.sort(key=lambda x: (not x["visible"], x["label"] or x["key"]))
    return out


def other_skins(current_name):
    """列出除当前皮肤外的其他已 apply 皮肤：[(manifest, manifest_path)]。"""
    out = []
    for mf in sorted(SKINS_DIR.glob("*/manifest.json")):
        try:
            m = json.loads(mf.read_text(encoding="utf-8"))
        except Exception:
            continue
        if m.get("name") == current_name:
            continue
        if m.get("target") or m.get("carriers"):
            out.append((m, mf))
    return out


def cmd_apply(args):
    manifest, skin_dir = load_manifest(args.name)
    css_path = skin_dir / "skin.css"
    if not css_path.is_file():
        die(f"皮肤 CSS 不存在：{css_path}，请先 make。")

    # ---------- 确定目标目录 ----------
    if args.all_carriers:
        carriers = all_carrier_dirs()
        # 规则④：其他皮肤的「原借壳主题」予以保留，其余主题交给当前皮肤接管
        others = other_skins(args.name)
        reserved = set()
        for om, _ in others:
            shell = om.get("keep_shell") or (om.get("target") or {}).get("dir_name")
            if shell:
                reserved.add(shell)
        targets = [c["dir"] for c in carriers if c["dir"].name not in reserved]
        skipped = [c["dir"].name for c in carriers if c["dir"].name in reserved]
        print(f"[reskin] 模式：写入全部主题（可见 {sum(1 for c in carriers if c['visible'])} 个 / 目录 {len(carriers)} 个）")
        if reserved:
            print(f"[reskin] 规则④：保留其他皮肤的原壳 {len(reserved)} 个 → {', '.join(sorted(reserved))}")
        if skipped:
            print(f"[reskin] 本次跳过（保留给旧皮肤）：{', '.join(skipped)}")
    else:
        if not args.theme_key:
            die("请指定 --all-carriers（推荐）或 --theme-key <key>（单主题模式）。")
        theme_key = re.sub(r"^theme-", "", args.theme_key)
        d = find_theme_dir(theme_key)
        if d is None:
            die(f"resourceKey theme-{theme_key} 无本地缓存目录——该主题可能尚未启用。\n"
                "请让用户在 设置→外观 点选一次该主题（触发下载），然后重试。")
        targets = [d]
        print(f"[reskin] 模式：单主题（--theme-key {theme_key}）")

    if not targets:
        die("没有可写入的主题目录（可能全部被其他皮肤保留）。")

    # ---------- 备份 ----------
    if not args.dry_run:
        for d in targets:
            if is_reskinned(d):
                continue
            bak = backup_theme(d)
            manifest.setdefault("backups", []).append(str(bak))
            print(f"[reskin] 已备份官方原目录 → {bak.name}")

    if args.dry_run:
        print(f"[reskin] DRY-RUN：将覆盖 {len(targets)} 个主题目录：")
        for d in targets:
            print(f"    {d.name}")
        return

    # ---------- 写入 ----------
    total = 0
    written = []
    for d in targets:
        n = len(overwrite_css(d, css_path))
        total += n
        written.append(d.name)
        print(f"[reskin] 已覆盖 {n} 个 skin.css → {d.name}")

    # ---------- 记录 ----------
    if args.all_carriers:
        manifest["mode"] = "all-carriers"
        manifest["carriers"] = written
        manifest["carriers_visible"] = sum(
            1 for n in written if is_visible_key(n.rsplit("-", 1)[0]))
        # keep_shell：首次分配时的借壳主题；若已有则保持不变
        if not manifest.get("keep_shell"):
            prev = (manifest.get("target") or {}).get("dir_name")
            manifest["keep_shell"] = prev if prev in written else written[0]
        # 同步其他皮肤的 carriers（被接管的主题从它们记录中移除）
        for om, omf in other_skins(args.name):
            oc = om.get("carriers") or []
            shell = om.get("keep_shell") or (om.get("target") or {}).get("dir_name")
            kept = [c for c in oc if c == shell]
            if oc != kept:
                om["carriers"] = kept
                om["carriers_visible"] = 1 if shell else 0
                om["mode"] = "all-carriers"
                omf.write_text(json.dumps(om, ensure_ascii=False, indent=2), encoding="utf-8")
                print(f"[reskin] 已回收 {om.get('name')} 的主题，仅保留原壳 {shell}")
    else:
        manifest["mode"] = "single"
        manifest["carriers"] = written
        manifest["carriers_visible"] = 1

    manifest["target"] = {
        "resource_key": re.sub(r"-\d+$", "", written[0]),
        "dir_name": written[0],
        "official_label": args.label or theme_label_of(written[0]),
    }
    manifest["applied_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    (skin_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print()
    print(f"[reskin] 完成：{len(targets)} 个主题目录 / {total} 个 skin.css")
    print(f"[reskin] 其中外观设置中可见：{manifest['carriers_visible']} 个")
    print("\n=== 请用户验收 ===")
    print("1. 设置 → 外观：先选其他主题，再重新选中目标主题")
    print("2. 若界面仍未刷新，再重启 WorkBuddy")
    print("3. 重启后会先显示官方主题（正常），切一下其他主题即可恢复皮肤")


# 皮肤健康状态
ST_OK = "ok"                          # 最新目录已是自定义皮肤，且记录一致
ST_RECORD_STALE = "record_stale"      # 皮肤有效，但 manifest 记录的目录已过期（需同步）
ST_OFFICIAL_UPDATE = "official_update"  # 官方更新了该主题 → 新目录为官方原版，皮肤被旁路
ST_OVERWRITTEN = "overwritten"        # 同一目录被官方覆盖回原样
ST_NO_THEME_DIR = "no_theme_dir"      # 该主题已无本地缓存（LRU 淘汰 / 从未启用）
ST_UNAPPLIED = "unapplied"            # 尚未 apply

HEALTH_DESC = {
    ST_OK: "正常",
    ST_RECORD_STALE: "皮肤有效，但 manifest 记录的目录已过期（同步记录即可，不影响使用）",
    ST_OFFICIAL_UPDATE: "失效 · 官方更新了该主题（新目录为官方原版），自定义皮肤被旁路",
    ST_OVERWRITTEN: "失效 · 目标目录被官方覆盖回原样",
    ST_NO_THEME_DIR: "失效 · 该主题已无本地缓存（被 LRU 淘汰），需先在 设置→外观 启用一次该主题",
    ST_UNAPPLIED: "未 apply",
}

# 可自动修复的状态：重新覆盖（幂等；覆盖前若目标为官方原版会自动备份）
FIXABLE = (ST_RECORD_STALE, ST_OFFICIAL_UPDATE, ST_OVERWRITTEN)


def assess_skin(manifest, theme_dirs=None):
    """判定单个皮肤的健康状态。

    判定基准是**该主题当前最新的目录**（即客户端实际加载的那个），而非
    manifest 里记录的 dir_name——记录会随官方主题更新而过期，这正是
    「皮肤静默失效但 status 仍显示正常」的根因。
    """
    name = manifest.get("name", "?")
    t = manifest.get("target")
    if not t:
        return {"status": ST_UNAPPLIED, "name": name, "label": "", "latest": None,
                "recorded": None, "recorded_stale": False}
    key = t["resource_key"]
    label = (t.get("official_label")
             or THEME_MAP["confirmed"].get(key.replace("theme-", ""), "")
             or "(未知)")
    pool = theme_dirs if theme_dirs is not None else list_theme_dirs()
    latest = latest_theme_dir(key, pool)
    recorded = next((d for d in pool if d["dir_name"] == t.get("dir_name")), None)
    stale = latest is not None and latest["dir_name"] != t.get("dir_name")
    if latest is None:
        status = ST_NO_THEME_DIR
    elif latest["reskinned"]:
        status = ST_RECORD_STALE if stale else ST_OK
    elif stale:
        status = ST_OFFICIAL_UPDATE
    else:
        status = ST_OVERWRITTEN
    return {"status": status, "name": name, "label": label, "latest": latest,
            "recorded": recorded, "recorded_stale": stale}


def cmd_repair(args):
    """一键修复：把 manifest 同步到**最新**主题目录，再用 5.11.3 官方底稿重建并覆盖。

    存在的意义（2026-11-27 教训）：每次打开外观面板 `updatedAt` 都会变，
    手工「把旧 skin.css 覆盖到新目录」会导致两个隐性故障——
    ① CSS 基于旧底稿生成（缺 local-file 处理与强调色覆盖）；
    ② hero 路径仍指向已过期目录，图片 404。
    本命令强制以最新目录为基准重建，从源头消除这两类问题。
    """
    manifest, skin_dir = load_manifest(args.name)
    t = manifest.get("target") or {}
    key = t.get("resource_key") or ""
    if not key:
        die("manifest 缺 target.resource_key，请先 make + apply。")
    bare = key[6:] if key.startswith("theme-") else key
    d = find_theme_dir(bare)
    if d is None:
        die(f"主题 {key} 无本地缓存目录。请先在 设置→外观 启用一次该主题。")

    old_dir = t.get("dir_name") or ""
    print(f"[reskin] 最新目录：{d.name}" + (f"（记录中为 {old_dir}）" if old_dir != d.name else ""))
    if not getattr(args, "dry_run", False):
        t["dir_name"] = d.name
        manifest["target"] = t
        manifest["carriers"] = [d.name]
        manifest["carriers_visible"] = 1
        manifest["keep_shell"] = d.name
        (skin_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    class _NS:
        pass

    ns = _NS()
    ns.name = args.name
    ns.from_official = True
    ns.apply = True
    ns.dry_run = getattr(args, "dry_run", False)
    cmd_rebuild(ns)

    if not ns.dry_run:
        print("\n[reskin] 生效方式：在 设置→外观 先选其他主题、再点回目标主题即可刷新。")
        print("        5.13.2+ 已无冷启动回落，无需额外处理。")


def cmd_status(_args):
    manifests = sorted(SKINS_DIR.glob("*/manifest.json"))
    if not manifests:
        print("当前没有任何已生成的皮肤。")
        return
    theme_dirs = list_theme_dirs()
    bad = 0
    for mf in manifests:
        m = json.loads(mf.read_text(encoding="utf-8"))
        a = assess_skin(m, theme_dirs)
        line = f"· {a['name']}  colors={m['colors'].get('accent')}"
        carriers = m.get("carriers") or []
        if carriers:
            pool = {d["dir_name"]: d for d in theme_dirs}
            alive = sum(1 for c in carriers if pool.get(c, {}).get("reskinned"))
            line += f"  carriers={alive}/{len(carriers)}"
            if alive < len(carriers):
                line += " ⚠"
        if a["status"] == ST_UNAPPLIED:
            print(line + "  （未 apply）")
            continue
        latest_name = a["latest"]["dir_name"] if a["latest"] else "(无缓存目录)"
        extra = ""
        if a["recorded_stale"]:
            extra = f"  [记录目录 {m['target'].get('dir_name')} 已过期]"
        if a["status"] == ST_OK:
            print(line + f"  → {latest_name}（{a['label']}）已生效")
        elif a["status"] == ST_RECORD_STALE:
            print(line + f"  → {latest_name}（{a['label']}）已生效{extra}，可用 redo 同步")
        else:
            bad += 1
            print(line + f"  → {latest_name}（{a['label']}）⚠ {HEALTH_DESC[a['status']]}{extra}")
            if a["status"] in FIXABLE:
                print(f"    修复：python scripts/reskin.py redo --name {a['name']}")
            else:
                print("    修复：先在 设置→外观 启用一次该主题（触发缓存下载），再 redo")
    if bad:
        print(f"\n共 {bad} 个皮肤需要修复；可运行 doctor --fix 一键处理。")
    else:
        print("\n全部皮肤状态正常。")


def resolve_carrier_dirs(manifest):
    """解析皮肤应覆盖的全部主题目录（兼容 v1.2 的单 target 与 v1.3 的 carriers）。

    按 resourceKey 取**当前最新目录**——官方更新主题时会新建 updatedAt 更大的目录，
    旧目录仍存在但也已被旁路；若优先沿用记录目录，doctor --fix 会「假修复」。
    """
    out = []
    seen = set()
    names = list(manifest.get("carriers") or [])
    t = manifest.get("target") or {}
    if not names and t.get("dir_name"):
        names = [t["dir_name"]]
    for dn in names:
        m = re.match(r"theme-([a-z0-9]+)-", dn)
        latest = find_theme_dir(m.group(1)) if m else None
        chosen = latest or (APPEARANCE_DIR / dn)
        if chosen.is_dir() and chosen not in seen:
            seen.add(chosen)
            out.append(chosen)
    return out


def reskin_carriers(skin_name, do_backup=True):
    """把皮肤覆盖到**全部 carrier 的当前最新目录**，并同步 manifest。

    供 redo / doctor --fix 共用。v1.3 引入多壳后，只修主壳会导致其余主题永久失修。
    """
    manifest, skin_dir = load_manifest(skin_name)
    css_path = skin_dir / "skin.css"
    if not css_path.is_file():
        die(f"皮肤 CSS 不存在：{css_path}，请先 make。")
    dirs = resolve_carrier_dirs(manifest)
    if not dirs:
        die(f"皮肤 {skin_name} 找不到任何可用的主题目录，请先在 设置→外观 启用一次。")

    written, backups = [], list(manifest.get("backups") or [])
    for theme_dir in dirs:
        if not is_reskinned(theme_dir) and do_backup:
            bak = backup_theme(theme_dir)
            backups.append(str(bak))
            print(f"[reskin] 已备份官方原样 → {bak.name}")
        overwrite_css(theme_dir, css_path)
        written.append(theme_dir.name)
        print(f"[reskin] 已覆盖 → {theme_dir.name}")

    manifest["carriers"] = written
    manifest["backups"] = backups
    manifest["applied_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    if written:
        manifest["target"] = {
            "resource_key": re.sub(r"-\d+$", "", written[0]),
            "dir_name": written[0],
            "official_label": theme_label_of(written[0]),
        }
    (skin_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"dirs": dirs, "written": written, "n_files": len(written)}


def reskin_target(skin_name, do_backup=True):
    """把皮肤覆盖到其目标主题的**当前最新**目录，并同步 manifest 记录。

    供 redo 与 doctor --fix 共用。返回 {theme_dir, n_files, changed, backup}。
    覆盖前若目标目录是官方原版，默认先整目录备份（保证可回滚）。
    """
    manifest, skin_dir = load_manifest(skin_name)
    t = manifest.get("target")
    if not t:
        die(f"皮肤 {skin_name} 从未 apply 过，请先用 apply。")
    css_path = skin_dir / "skin.css"
    if not css_path.is_file():
        die(f"皮肤 CSS 不存在：{css_path}，请先 make。")
    theme_dir = find_theme_dir(t["resource_key"].replace("theme-", ""))
    if theme_dir is None:
        die(f"主题 {t['resource_key']} 无本地缓存目录。\n"
            "请让用户在 设置→外观 启用一次该主题（触发下载），然后重试。")
    changed = theme_dir.name != t.get("dir_name")
    bak = None
    if is_reskinned(theme_dir):
        print("[reskin] 目标目录已是自定义皮肤，跳过备份。")
    elif do_backup:
        bak = backup_theme(theme_dir)
        manifest.setdefault("backups", []).append(str(bak))
        print(f"[reskin] 已备份官方原样 → {bak}")
    else:
        print("[reskin] 目标目录为官方原版（本次未备份）")
    tgts = overwrite_css(theme_dir, css_path)
    # 关键修复：把记录同步到实际生效目录，避免 status 一直盯着过期目录
    manifest["target"] = {
        "resource_key": t["resource_key"],
        "dir_name": theme_dir.name,
        "official_label": t.get("official_label", ""),
    }
    manifest["applied_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    (skin_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"theme_dir": theme_dir, "n_files": len(tgts), "changed": changed, "backup": bak}


def cmd_redo(args):
    manifest, _ = load_manifest(args.name)
    if not (manifest.get("target") or manifest.get("carriers")):
        die("该皮肤从未 apply 过，请先用 apply。")
    if args.dry_run:
        dirs = resolve_carrier_dirs(manifest)
        print(f"[reskin] DRY-RUN：将覆盖 {len(dirs)} 个主题目录：")
        for d in dirs:
            print("   ", d.name)
        return
    r = reskin_carriers(args.name)
    print(f"[reskin] redo 完成：{r['n_files']} 个主题目录已重新覆盖。")
    print("生效方式：设置 → 外观 先选其他主题、再重新选中该主题"
          "（实测无需重启）；若界面未刷新则重启 WorkBuddy。")


def cmd_doctor(args):
    """健康自检：扫描全部皮肤，报告失效原因；--fix 自动修复可修项。

    退出码：0 = 全部正常；1 = 存在异常（含修复后仍有异常）。
    """
    manifests = sorted(SKINS_DIR.glob("*/manifest.json"))
    if not manifests:
        print("当前没有任何已生成的皮肤。")
        sys.exit(0)
    theme_dirs = list_theme_dirs()
    print(f"外观缓存目录：{APPEARANCE_DIR}")
    print(f"缓存主题目录数：{len(theme_dirs)}（客户端上限 8，超出后按 mtime LRU 淘汰）\n")
    problems = []
    for mf in manifests:
        m = json.loads(mf.read_text(encoding="utf-8"))
        a = assess_skin(m, theme_dirs)
        # 多壳统计：carriers 中有多少个仍是自定义皮肤
        cs = m.get("carriers") or []
        pool = {d["dir_name"]: d for d in theme_dirs}
        alive = sum(1 for c in cs if pool.get(c, {}).get("reskinned"))
        carrier_note = f"  [壳 {alive}/{len(cs)}]" if cs else ""
        latest = a["latest"]["dir_name"] if a["latest"] else "(无缓存目录)"
        if a["status"] == ST_OK:
            print(f"[ OK ] {a['name']:16s} → {latest}（{a['label']}）{carrier_note}")
            continue
        if a["status"] == ST_UNAPPLIED:
            print(f"[ -- ] {a['name']:16s} 尚未 apply")
            continue
        if a["status"] == ST_RECORD_STALE:
            print(f"[ OK ] {a['name']:16s} → {latest}（{a['label']}）皮肤有效；"
                  f"记录目录 {m['target'].get('dir_name')} 已过期")
        else:
            print(f"[FAIL] {a['name']:16s} → {latest}（{a['label']}）")
            print(f"       {HEALTH_DESC[a['status']]}")
            if a["recorded_stale"]:
                print(f"       manifest 记录的目录 {m['target'].get('dir_name')} 已过期")
        problems.append(a)

    fixable = [a for a in problems if a["status"] in FIXABLE]
    unfixable = [a for a in problems if a["status"] not in FIXABLE]
    print()
    if not problems:
        print("结论：全部皮肤状态正常，无需处理。")
        sys.exit(0)
    if unfixable:
        print("以下皮肤需人工介入（先让用户在 设置→外观 启用对应主题，再重跑）：")
        for a in unfixable:
            print(f"  - {a['name']}（{a['label']}）：{HEALTH_DESC[a['status']]}")
    if not args.fix:
        print(f"发现 {len(problems)} 个异常，其中 {len(fixable)} 个可自动修复。")
        print("自动修复：python scripts/reskin.py doctor --fix")
        sys.exit(1)
    if not fixable:
        print("没有可自动修复的项。")
        sys.exit(1)
    print(f"开始自动修复 {len(fixable)} 个皮肤…\n")
    failed = []
    for a in fixable:
        print(f"--- 修复 {a['name']} ---")
        try:
            r = reskin_carriers(a["name"])
            print(f"[reskin] 完成：{r['n_files']} 个主题目录已覆盖\n")
        except SystemExit:
            failed.append(a["name"])
            print(f"[reskin] 修复失败：{a['name']}\n", file=sys.stderr)
    print("修复完毕。请在 设置→外观 重新选中对应主题以刷新缓存。")
    sys.exit(1 if (failed or unfixable) else 0)


def cmd_rollback(args):
    manifest, _ = load_manifest(args.name)
    if not (manifest.get("target") or manifest.get("carriers")):
        die("该皮肤从未 apply 过，无需回滚。")
    baks = manifest.get("backups") or []
    if not baks:
        die("manifest 中没有备份记录（可能 apply 时目标已是自定义皮肤）。")

    dirs = resolve_carrier_dirs(manifest)
    if not dirs:
        die("找不到目标主题目录，无法回滚。")
    if args.dry_run:
        print(f"[reskin] DRY-RUN：将回滚 {len(dirs)} 个主题目录：")
        for d in dirs:
            print("   ", d.name)
        return

    restored, missed = 0, []
    for theme_dir in dirs:
        # 按目录名前缀匹配该目录自己的官方备份
        cand = [Path(b) for b in baks
                if Path(b).name.startswith(theme_dir.name + ".orig_") and Path(b).is_dir()]
        if not cand:
            missed.append(theme_dir.name)
            continue
        bak = sorted(cand, key=lambda p: p.stat().st_mtime)[0]  # 取最早那份（原始官方）
        for src in bak.rglob("*"):
            if src.is_file():
                rel = src.relative_to(bak)
                dst = theme_dir / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
        restored += 1
        print(f"[reskin] 已还原 → {theme_dir.name}")

    if missed:
        print(f"[reskin] 以下目录无备份，未还原：{', '.join(missed)}")
    print(f"[reskin] 回滚完成：{restored} 个目录已恢复官方原样。")
    print("提示：请在 设置→外观 先选其他主题、再重新选中该主题以刷新缓存（通常无需重启）。")


def main():
    ap = argparse.ArgumentParser(prog="reskin.py", description="zys-workbuddy-reskin")
    sub = ap.add_subparsers(dest="cmd", required=True)

    pc = sub.add_parser("check", help="环境预检：平台/安装目录/版本/外观功能支持（只读）")
    pc.add_argument("--install-dir", default=None,
                    help="WorkBuddy 安装目录（含 WorkBuddy.exe 与 resources/），找不到时手动指定")
    pc.set_defaults(func=cmd_check)

    sub.add_parser("detect", help="探测外观缓存目录与主题（只读）").set_defaults(func=cmd_detect)

    pm = sub.add_parser("make", help="图片 → 生成皮肤 CSS")
    pm.add_argument("--image", required=True)
    pm.add_argument("--name", required=True, help="皮肤名（英文/拼音，将作 CSS id 与目录名）")
    pm.add_argument("--width", type=int, default=2200)
    pm.add_argument("--quality", type=int, default=78)
    pm.add_argument("--accent"), pm.add_argument("--secondary")
    pm.add_argument("--surface"), pm.add_argument("--text")
    pm.add_argument("--brand", default=""), pm.add_argument("--headline", default="")
    pm.add_argument("--theme-key", default=None,
                    help="指定用哪个主题的官方底稿（默认 tkbera 有风）")
    pm.set_defaults(func=cmd_make)

    prb = sub.add_parser("rebuild", help="用已有 hero 与配色重建 skin.css（CSS 模板升级后）")
    prb.add_argument("--name", required=True)
    prb.add_argument("--apply", action="store_true", help="重建后立即覆盖到主题目录")
    prb.add_argument("--dry-run", action="store_true")
    prb.add_argument("--from-official", action="store_true",
                     help="以官方原版 CSS 为底稿做整体色相偏移（覆盖全部变量，推荐 5.8.x）")
    prb.add_argument("--theme-key", default=None,
                     help="指定用哪个主题的官方底稿（首次使用/换壳时建议显式给出，如 tkbera）")
    prb.set_defaults(func=cmd_rebuild)

    pa = sub.add_parser("apply", help="写入皮肤（默认单主题；缓存位 8 < 主题 13 款）")
    pa.add_argument("--name", required=True)
    pa.add_argument("--all-carriers", action="store_true",
                    help="写入全部可见主题（5.11.3 不推荐：13 款主题 > 8 缓存位，必然触发 LRU 互踢）")
    pa.add_argument("--theme-key", default=None,
                    help="单主题模式：只写入该主题（如 tkbera），需显式指定")
    pa.add_argument("--single", action="store_true",
                    help="单主题模式的显式开关（与 --theme-key 搭配，供高级用户）")
    pa.add_argument("--label", default="", help="主题官方名（用于汇报）")
    pa.add_argument("--dry-run", action="store_true")
    pa.set_defaults(func=cmd_apply)

    sub.add_parser("status", help="查看已安装壳状态（按主题最新目录判定）").set_defaults(func=cmd_status)

    pd = sub.add_parser("doctor", help="健康自检：扫描全部皮肤并报告失效原因（--fix 自动修复）")
    pd.add_argument("--fix", action="store_true",
                    help="自动修复可修项（重新覆盖到最新目录，覆盖前自动备份官方原样）")
    pd.set_defaults(func=cmd_doctor)

    pr = sub.add_parser("repair", help="一键修复：同步最新目录 → 官方底稿重建 → 覆盖（面板刷新后用）")
    pr.add_argument("--name", required=True)
    pr.add_argument("--dry-run", action="store_true")
    pr.set_defaults(func=cmd_repair)

    pr = sub.add_parser("redo", help="重新覆盖到该主题当前最新目录（官方更新/LRU 淘汰后）")
    pr.add_argument("--name", required=True)
    pr.add_argument("--dry-run", action="store_true")
    pr.set_defaults(func=cmd_redo)

    pb = sub.add_parser("rollback", help="恢复官方原样")
    pb.add_argument("--name", required=True)
    pb.add_argument("--dry-run", action="store_true")
    pb.set_defaults(func=cmd_rollback)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
