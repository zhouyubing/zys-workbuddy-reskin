#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_update.py — 技能自身版本检查（只读、静默、绝不改动技能文件）

由 zys-skill-studio 的 `--with-update-check` 注入到技能 scripts/ 下，随技能分发。

设计约束（务必保持）：
  1. 只发起一次 GET，超时 5 秒（可用 SKILL_UPDATE_TIMEOUT 覆盖）；任何失败都静默退出 0，不打断任务；
  2. 结果缓存 24 小时（`~/.workbuddy/.update-cache/<id>.json`），缓存命中不发请求；
  3. 只读：除缓存外不写任何文件，**绝不修改技能目录**；
  4. 按安装来源推断档位：平台安装（`_skillhub_meta.json` 等）只提示「去市场更新」，
     GitHub 安装（`.skill-origin.json` 带 repo）才提示可直接更新，本机自建不提示；
  5. 端点可被环境变量覆盖（`SKILL_UPDATE_ENDPOINT`），便于付费版/私有部署换源。

用法：
  python scripts/check_update.py           # 正常检查（缓存过期才联网）
  python scripts/check_update.py --force   # 忽略缓存
  python scripts/check_update.py --json    # 输出机器可读结果
  python scripts/check_update.py --quiet   # 无更新时不输出

退出码：恒为 0（检查失败不是错误）；--json 模式下语义相同。
"""
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

TTL_SECONDS = 24 * 3600
# 超时默认 5 秒：正式站实测 1.2–1.9s（跨境 + Cloudflare），3 秒余量偏紧
TIMEOUT = float(os.environ.get("SKILL_UPDATE_TIMEOUT", "5"))

# 端点模板：付费版 / 私有部署改这里，或用环境变量 SKILL_UPDATE_ENDPOINT 覆盖
DEFAULT_ENDPOINT = "https://skills.zhouyongsan.cn/skills/{id}/latest.json"

# 安装来源痕迹 → 档位键（与 manifest 的 channels 键一致）
PLATFORM_MARKERS = {
    "_skillhub_meta.json": "skillhub",
    "_knot_meta.json": "wbstore",
}

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def read_local():
    """读技能自身 SKILL.md 的 id 与 version"""
    here = Path(__file__).resolve().parent.parent
    fm = {}
    p = here / "SKILL.md"
    if not p.is_file():
        return None, None, here
    text = p.read_text(encoding="utf-8", errors="replace")
    m = re.match(r"^---\r?\n(.*?)\r?\n---", text, re.S)
    if m:
        for line in m.group(1).splitlines():
            if not line.strip() or line.lstrip() != line or ":" not in line:
                continue
            k, v = line.split(":", 1)
            v = v.strip()
            if v and not v.startswith(("'", '"')):
                v = re.sub(r"\s+#.*$", "", v)
            fm[k.strip()] = v.strip().strip("'\"")
    sid = fm.get("slug") or fm.get("name") or here.name
    return sid, fm.get("version"), here


def detect_edition(skill_dir: Path):
    """推断安装来源；返回 channels 键（github / skillhub / wbstore）或 None（本机自建）"""
    for marker, key in PLATFORM_MARKERS.items():
        if (skill_dir / marker).is_file():
            return key
    origin = skill_dir / ".skill-origin.json"
    if origin.is_file():
        try:
            data = json.loads(origin.read_text(encoding="utf-8"))
            if data.get("repo"):
                return "github"
        except Exception:
            pass
    return None


def vkey(v):
    parts = re.findall(r"\d+", v or "")
    nums = [int(x) for x in parts[:3]]
    return tuple(nums + [0] * (3 - len(nums)))


def cache_path(sid: str) -> Path:
    return Path.home() / ".workbuddy" / ".update-cache" / f"{sid}.json"


def load_cache(sid: str):
    p = cache_path(sid)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if time.time() - float(data.get("checked_at", 0)) < TTL_SECONDS:
            return data
    except Exception:
        pass
    return None


def save_cache(sid: str, payload: dict):
    p = cache_path(sid)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        payload = dict(payload)
        payload["checked_at"] = time.time()
        p.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def endpoint_for(sid: str) -> str:
    """端点解析：含 {id} 则格式化；以 .json 结尾视为完整地址；否则当基址拼路径"""
    tpl = (os.environ.get("SKILL_UPDATE_ENDPOINT") or DEFAULT_ENDPOINT).strip()
    if "{id}" in tpl:
        return tpl.format(id=sid)
    if tpl.lower().endswith(".json"):
        return tpl
    return tpl.rstrip("/") + f"/{sid}/latest.json"


def fetch(url: str):
    """一次 GET；任何异常返回 None（静默）。兼容 file://（无 status 属性）"""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "skill-update-check/1"})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            code = getattr(resp, "status", None)
            if code not in (None, 200):
                return None
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def main():
    force = "--force" in sys.argv
    as_json = "--json" in sys.argv
    quiet = "--quiet" in sys.argv

    sid, local_ver, skill_dir = read_local()
    if not sid or not local_ver:
        if as_json:
            print(json.dumps({"ok": False, "reason": "no-local-version"}, ensure_ascii=False))
        return 0

    edition_key = detect_edition(skill_dir)
    if edition_key is None:
        if as_json:
            print(json.dumps({"ok": True, "edition": "local", "update": False,
                              "reason": "本机自建，跳过"}, ensure_ascii=False))
        return 0

    cached = None if force else load_cache(sid)
    if cached is not None:
        manifest = cached.get("manifest")
    else:
        manifest = fetch(endpoint_for(sid))
        if manifest is None:
            if as_json:
                print(json.dumps({"ok": False, "reason": "fetch-failed"}, ensure_ascii=False))
            return 0
        save_cache(sid, {"manifest": manifest})

    ch = (manifest.get("channels") or {}).get(edition_key) or {}
    remote_ver = ch.get("version") or manifest.get("latest")
    if not remote_ver:
        if as_json:
            print(json.dumps({"ok": True, "edition": edition_key, "update": False,
                              "reason": "清单无该渠道版本"}, ensure_ascii=False))
        return 0

    update = vkey(remote_ver) > vkey(local_ver)
    if as_json:
        print(json.dumps({"ok": True, "id": sid, "edition": edition_key,
                          "local": local_ver, "remote": remote_ver, "update": update,
                          "notes_url": manifest.get("notes_url")}, ensure_ascii=False))
        return 0

    if update and not quiet:
        notes = manifest.get("notes_url") or ""
        if edition_key == "github":
            print(f"[更新] {sid} 有新版本 {remote_ver}（当前 {local_ver}）"
                  f"→ 说「更新这个技能」即可；详情 {notes}")
        else:
            print(f"[更新] {sid} 新版本 {remote_ver} 已在平台市场上架（当前 {local_ver}）"
                  f"→ 请在 WorkBuddy 技能市场更新；详情 {notes}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
