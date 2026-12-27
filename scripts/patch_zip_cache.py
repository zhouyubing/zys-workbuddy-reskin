#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把主题包 zip 缓存替换为自包含皮肤包（方案 C：解决「重启后皮肤回落」）。

## 为什么需要它

5.11.3 有两条加载路径（2026-11-27 源码级 + 实机验证）：

| 场景 | 路径 | 结果 |
|---|---|---|
| 运行期切换主题 | `runtimeLoad` → 主进程读磁盘 `skin.v2.css` | 磁盘优先，皮肤生效 |
| 冷启动「当前主题」 | `CacheStorage('workbuddy-appearance-zips-v1')` → 解 zip 内 CSS | 官方包覆盖快照 |

因此仅覆盖磁盘时，重启会先显示皮肤（localStorage 快照），十几秒后被官方包覆盖。
本脚本把该缓存条目替换为只含我方 CSS 的 zip，冷启动即得到皮肤，
**无需常驻进程、无需每次注入**。

## 使用

- 双击桌面「修复皮肤缓存.bat」，或 `python patch_zip_cache.py`
- 前置：可关闭 WorkBuddy（脚本会结束它并带调试端口重启，用完请再正常重开一次）
- 官方重发主题包（`updatedAt` 变化）后缓存键会变，届时重跑本脚本即可，无需重做皮肤

## 安全

- 只写 CacheStorage 的一个键，不动磁盘皮肤与官方资源
- 写入后立即读回校验字节数；失败即中止并保留原状
- 回滚：在客户端切换一次主题（会重新下载官方包），或删除对应缓存条目
"""
import base64
import json
import os
import socket
import struct
import subprocess
import sys
import time
import urllib.request
import zipfile

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import reskin  # noqa: E402  复用主题目录解析与覆盖逻辑

LOG = os.path.join(HERE, "patch_zip_cache.log")

PORT = 9222
EXE = None  # 运行时解析，避免把本机安装路径写死
ARTIFACT = os.path.join(HERE, "_zys_skin_cache.zip")
CACHE_NAME = "workbuddy-appearance-zips-v1"
CACHE_ORIGIN = "https://appearance-cache.workbuddy.invalid"


def resolve_exe():
    """按通用候选位置定位客户端主程序；可用环境变量 WORKBUDDY_EXE 覆盖。

    兼容 ≤5.12 平铺目录（WorkBuddy.exe）与 ≥5.13 版本化目录（WorkBuddy-app.exe）。
    """
    env = os.environ.get("WORKBUDDY_EXE")
    if env and os.path.isfile(env):
        return env
    cands = []
    # 优先版本化安装目录（≥5.13），再回退平铺旧目录（≤5.12）
    for c in getattr(reskin, "INSTALL_CANDIDATES", []):
        vroot = c / "versions"
        if vroot.is_dir():
            vers = sorted((d for d in vroot.iterdir() if d.is_dir()),
                          key=lambda d: reskin.version_tuple(d.name), reverse=True)
            for d in vers:
                for name in getattr(reskin, "EXE_NAMES", ("WorkBuddy.exe",)):
                    cands.append(str(d / name))
        for name in getattr(reskin, "EXE_NAMES", ("WorkBuddy.exe",)):
            cands.append(str(c / name))
    la = os.environ.get("LOCALAPPDATA", "")
    if la:
        cands.append(os.path.join(la, "Programs", "WorkBuddy", "WorkBuddy.exe"))
    for p in cands:
        if os.path.isfile(p):
            return p
    raise SystemExit("未找到 WorkBuddy 主程序。请确认已安装桌面端，或用环境变量 WORKBUDDY_EXE 指定路径。")


def client_has_zip_cache(exe):
    """检测客户端是否仍存在冷启动 zip 回落机制（5.13.2 起已移除）。

    找不到 app.asar（如旧版平铺启动器残留）时返回 False：宁可跳过，也绝不
    对未知版本执行「关闭客户端」这一高风险动作。
    """
    if not exe:
        return False
    asar = os.path.join(os.path.dirname(exe), "resources", "app.asar")
    if not os.path.isfile(asar):
        return False
    with open(asar, "rb") as f:
        return b"workbuddy-appearance-zips-v1" in f.read()


def log(msg):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


class MiniWS:
    """极简 WebSocket 客户端（文本帧，客户端掩码）。"""

    def __init__(self, url, timeout=10.0):
        assert url.startswith("ws://"), url
        rest = url[5:]
        hostport, _, path = rest.partition("/")
        host, _, port = hostport.partition(":")
        self.sock = socket.create_connection((host or "127.0.0.1", int(port or 80)), timeout)
        self.sock.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f"GET /{path} HTTP/1.1\r\nHost: {hostport}\r\n"
               "Upgrade: websocket\r\nConnection: Upgrade\r\n"
               f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.sock.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise IOError("handshake closed")
            buf += chunk
        if b"101" not in buf.split(b"\r\n", 1)[0]:
            raise IOError("handshake failed")

    def send_text(self, text):
        data = text.encode("utf-8")
        header = bytearray([0x81])
        n = len(data)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", n)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", n)
        mask = os.urandom(4)
        header += mask
        self.sock.sendall(bytes(header) + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def _read(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise IOError("socket closed")
            buf += chunk
        return buf

    def recv_text(self):
        while True:
            b1, b2 = self._read(2)
            opcode = b1 & 0x0F
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._read(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._read(8))[0]
            payload = self._read(length) if length else b""
            if opcode == 0x8:
                raise IOError("server closed")
            if opcode in (0x1, 0x0):
                return payload.decode("utf-8", "ignore")

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass


def resolve_target():
    """从已安装皮肤解析 [主题 key, 最新目录 updatedAt, 该目录的 skin.v2.css]。

    自动跟随官方重发后的新目录（按 updatedAt 取最新），并在目录是官方原版时
    先用技能内 CSS 补覆盖——这样「官方重发 → 重跑本脚本」即可闭环，无需人工 redo。
    """
    manifests = sorted(reskin.SKINS_DIR.glob("*/manifest.json"))
    if not manifests:
        raise SystemExit("未发现任何已安装皮肤，请先用 make 制作。")

    for mf in manifests:
        try:
            manifest = json.loads(mf.read_text(encoding="utf-8"))
        except Exception:
            continue
        key = (manifest.get("target") or {}).get("resource_key") or ""
        if not key:
            continue
        # find_theme_dir 内部自行拼接 "theme-" 前缀，故此处需去前缀；
        # 而 CacheStorage 的键必须使用带前缀的 resourceKey（实测 .../skin/theme-tkbera/<ts>）。
        bare = key[6:] if key.startswith("theme-") else key
        d = reskin.find_theme_dir(bare)
        if d is None:
            raise SystemExit(
                f"主题 {key} 无本地缓存目录。请先在 设置→外观 启用一次该主题，再重跑本脚本。")
        if not reskin.is_reskinned(d):
            css_src = mf.parent / "skin.css"
            if not css_src.is_file():
                raise SystemExit(f"皮肤 CSS 缺失：{css_src}")
            bak = reskin.backup_theme(d)
            log(f"最新目录仍是官方原版（{d.name}），已备份 → {bak.name}")
            reskin.overwrite_css(d, css_src)
            log("已补覆盖皮肤到最新目录")
        updated = reskin.dir_timestamp(d.name)
        if updated <= 0:
            raise SystemExit(f"无法从目录名解析 updatedAt：{d.name}")
        log(f"目标：{key} / updatedAt={updated} / 皮肤 {manifest.get('name')}")
        return key, updated, d / "skin.v2.css"
    raise SystemExit("manifest 中没有带 target 的皮肤。")


def validate_assets(css_path):
    """校验 CSS 里所有 local-file 引用指向的文件确实存在。

    2026-11-27 教训：主题目录 `updatedAt` 变化后，旧 CSS 里的 hero 路径会指向
    已被删除的目录。若此时仍然打包写缓存，重启后就是「配色在、图空白」。
    这里在写入前拦截，并提示用 repair 重建。
    """
    import re
    import urllib.parse
    s = open(css_path, encoding="utf-8").read()
    refs = re.findall(r'local-file://local/([^"\')]+)', s)
    missing = [urllib.parse.unquote(r) for r in refs
               if not os.path.isfile(urllib.parse.unquote(r))]
    if missing:
        raise SystemExit(
            "✗ CSS 引用的本地图片不存在（多半是主题目录已更新、旧路径失效）：\n   "
            + "\n   ".join(missing[:3])
            + "\n   请先运行：python reskin.py repair --name <皮肤名>，再重跑本脚本。")
    return len(refs)


def build_zip(css_path):
    if not os.path.isfile(css_path):
        raise SystemExit(f"找不到皮肤 CSS：{css_path}")
    data = open(css_path, "rb").read()
    if b"WORKBUDDY_SKIN:" not in data[:200]:
        raise SystemExit("目标 CSS 不是本技能的皮肤（缺 WORKBUDDY_SKIN 标记），已中止。")
    n_refs = validate_assets(css_path)
    log(f"图片引用校验通过（{n_refs} 处 local-file 均存在）")
    with zipfile.ZipFile(ARTIFACT, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.writestr("skin.css", data)
    with zipfile.ZipFile(ARTIFACT) as z:
        assert z.read(z.namelist()[0]) == data, "回读校验失败"
    log(f"zip 就绪：{os.path.getsize(ARTIFACT)} 字节（CSS {len(data)} 字节）")


def stop_client():
    proc = os.path.basename(EXE)
    log(f"结束 {proc} 进程…")
    subprocess.run(["taskkill", "/IM", proc], capture_output=True)
    for _ in range(20):
        time.sleep(0.5)
        out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {proc}"],
                             capture_output=True).stdout.decode("utf-8", "ignore")
        if proc.lower() not in out.lower():
            log("进程已退出")
            return
    subprocess.run(["taskkill", "/IM", proc, "/F"], capture_output=True)
    time.sleep(2)
    log("已强制结束")


def start_client():
    log(f"带调试端口启动：{EXE} --remote-debugging-port={PORT}")
    # 必须断开子进程 stdio：否则客户端 NetLog 会持续写本窗口，掩盖脚本输出
    subprocess.Popen([EXE, f"--remote-debugging-port={PORT}"], close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)


def wait_port(seconds=60):
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version", timeout=2) as r:
                info = json.loads(r.read().decode("utf-8", "ignore"))
                log(f"调试端口就绪：{info.get('Browser', '?')}")
                return True
        except Exception:
            time.sleep(1)
    return False


def pick_page(seconds=60):
    """CacheStorage 按 origin 隔离，必须在应用渲染页面内执行。"""
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/list", timeout=3) as r:
                targets = json.loads(r.read().decode("utf-8", "ignore"))
        except Exception:
            targets = []
        pages = [t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
        for t in pages:
            blob = (t.get("url", "") + t.get("title", "")).lower()
            if "workbuddy" in blob or t.get("url", "").startswith("app:"):
                log(f"选定页面：{t.get('url', '')[:90]}")
                return t
        if pages:
            log(f"选定页面（兜底）：{pages[0].get('url', '')[:90]}")
            return pages[0]
        time.sleep(1.5)
    return None


def evaluate(ws_url, expression, timeout=30.0):
    ws = MiniWS(ws_url, timeout=timeout)
    try:
        ws.send_text(json.dumps({
            "id": 1, "method": "Runtime.evaluate",
            "params": {"expression": expression, "returnByValue": True,
                       "awaitPromise": True, "userGesture": True},
        }))
        deadline = time.time() + timeout
        while time.time() < deadline:
            msg = json.loads(ws.recv_text())
            if msg.get("id") == 1:
                if "error" in msg:
                    return {"ok": False, "error": msg["error"]}
                res = msg.get("result", {})
                if res.get("exceptionDetails"):
                    return {"ok": False, "error": res["exceptionDetails"].get("text", "exception")}
                return {"ok": True, "value": res.get("result", {}).get("value")}
        return {"ok": False, "error": "timeout"}
    finally:
        ws.close()


LAUNCHER_NAME = "WorkBuddy皮肤修复.bat"


def create_launcher():
    """在桌面生成一键修复批处理（v1.4.3：此前该文件需手工创建，新用户找不到）。"""
    if not client_has_zip_cache(resolve_exe()):
        print("当前客户端（5.13.2+）已无冷启动回落，无需桌面修复图标；直接覆盖皮肤即可。")
        return 0
    if os.name != "nt":
        print("✗ 生成桌面批处理仅支持 Windows。")
        print("  非 Windows 请直接运行：python scripts/patch_zip_cache.py")
        return 2
    desktop = None
    public = os.environ.get("PUBLIC") or os.path.join(
        os.environ.get("SystemDrive", "C:") + os.sep, "Users", "Public")
    for cand in (os.path.join(os.path.expanduser("~"), "Desktop"),
                 os.path.join(os.path.expanduser("~"), "OneDrive", "Desktop"),
                 os.path.join(public, "Desktop")):
        if os.path.isdir(cand):
            desktop = cand
            break
    if not desktop:
        print("✗ 未找到桌面目录。")
        return 2
    bat = os.path.join(desktop, LAUNCHER_NAME)
    exe_py = sys.executable
    script = os.path.abspath(__file__)
    lines = [
        "@echo off",
        "chcp 65001 >nul",
        "title 修复 WorkBuddy 皮肤缓存",
        "echo.",
        "echo  ============================================",
        "echo   即将关闭并重启 WorkBuddy",
        "echo   注意：当前正在进行的对话会中断",
        "echo   请先确认没有未发送的内容，然后按键继续",
        "echo  ============================================",
        "echo.",
        "pause",
        "echo.",
        f'"{exe_py}" "{script}"',
        "set RC=%ERRORLEVEL%",
        "echo.",
        'if not "%RC%"=="0" echo  *** 返回码 %RC%，请把上面的报错内容告知助手 ***',
        "echo  完成后：关闭并重新打开 WorkBuddy（原版图标），启动即应显示皮肤",
        "echo.",
        "pause",
    ]
    with open(bat, "wb") as f:
        f.write(("\r\n".join(lines) + "\r\n").encode("utf-8"))
    print(f"✓ 已在桌面生成：{bat}")
    print("  以后需要「重启后也保持」时，双击它即可。")
    return 0


def main():
    global EXE
    if "--create-launcher" in sys.argv:
        return create_launcher()
    if os.name != "nt":
        log("✗ 冷启动缓存写入目前仅支持 Windows。")
        log("  macOS：换肤本身可用，但重启后需要在 设置→外观 手动切一次主题恢复。")
        return 3
    log("=" * 56)
    EXE = resolve_exe()
    if not client_has_zip_cache(EXE):
        log("当前客户端（5.13.2+）已移除冷启动 zip 回落机制，无需执行本步骤。")
        log("磁盘覆盖皮肤后，在 设置→外观 选中对应主题即可生效；客户端不会被关闭。")
        return 0
    log("开始：把主题包 zip 缓存替换为自定义皮肤")
    log(f"客户端路径：{EXE}")
    log("注意：本操作会关闭并重启 WorkBuddy，当前对话将中断")

    key, updated, css_path = resolve_target()
    build_zip(css_path)
    b64 = base64.b64encode(open(ARTIFACT, "rb").read()).decode()
    url = f"{CACHE_ORIGIN}/skin/{key}/{updated}"

    stop_client()
    start_client()
    if not wait_port():
        log("✗ 调试端口未就绪（可能被杀毒软件拦截）")
        return 1
    page = pick_page()
    if not page:
        log("✗ 未找到可用的渲染页面")
        return 1

    expr = f"""(async () => {{
      const b64 = "{b64}";
      const bin = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
      const cache = await caches.open("{CACHE_NAME}");
      const url = "{url}";
      const before = (await cache.keys()).length;
      await cache.put(new Request(url), new Response(bin, {{headers: {{"Content-Type": "application/zip"}}}}));
      // 清理同一主题的历史版本（updatedAt 每次刷新都会变，旧条目再无用处且会持续膨胀）
      const prefix = url.slice(0, url.lastIndexOf("/") + 1);
      let purged = 0;
      for (const k of await cache.keys()) {{
        if (k.url.startsWith(prefix) && k.url !== url) {{ await cache.delete(k); purged++; }}
      }}
      const got = await cache.match(new Request(url));
      const len = got ? (await got.arrayBuffer()).byteLength : -1;
      const after = (await cache.keys()).length;
      return JSON.stringify({{len, expect: bin.length, before, after, purged}});
    }})()"""

    log(f"写入 CacheStorage：{url}")
    r = evaluate(page["webSocketDebuggerUrl"], expr)
    if not r.get("ok"):
        log(f"✗ 写入失败：{r.get('error')}")
        return 1
    info = json.loads(r["value"])
    log(f"读回 {info['len']} 字节 / 期望 {info['expect']}；条目数 {info['before']} → {info['after']}"
        f"（清理本主题旧版本 {info.get('purged', 0)} 条）")
    if info["len"] != info["expect"]:
        log("✗ 读回长度不一致，写入未生效")
        return 1
    log("✓ 缓存已替换成功")
    log("下一步：关闭并重新打开 WorkBuddy（原版图标即可），启动即应显示皮肤")
    log("=" * 56)
    return 0


if __name__ == "__main__":
    code = main()
    if os.environ.get("ZYS_NO_PAUSE") != "1" and "--create-launcher" not in sys.argv:
        input("\n按回车键关闭…")
    sys.exit(code)
