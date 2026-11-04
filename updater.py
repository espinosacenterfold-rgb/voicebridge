"""VoiceBridge 自动更新器（updater.py）— 安装包式更新（0.9.2）

只用 Python 标准库，不新增任何依赖。配合 speech_app.py 使用：
主程序启动、激活通过之后，在后台线程检查有没有新版本；
有新版就弹中文确认框，用户点“立即更新”才下载；
下载的是新版安装包（VoiceBridge-Setup-x.y.z.exe），先验 SHA-256，
通过后由一个小的助手脚本（.bat）等应用退出后启动安装程序，
由安装程序完成升级（保留个人声音档案和 AI 设置）。

设计见同目录 DESIGN.md。关键规则（和已定下来的激活规则不冲突）：

  - 更新检查绝不干扰激活：激活是硬门（没过就打不开），更新检查
    只在激活通过后才跑；检查失败（断网、服务器异常）一律静默跳过，
    不弹窗、不报错、不阻塞启动。
  - 安装程序不能在应用还在运行时安装：新版安装包先下载到
    %TEMP%\\VoiceBridge\\，校验通过后写一个助手脚本，由它在应用
    退出后启动安装程序。updater.py 自己不安装任何东西。
  - 许可证文件 license.dat 在 %APPDATA%\\VoiceBridge\\，不在安装
    目录里；更新过程永远不碰许可证文件。
  - 下载必须验 SHA-256：哈希不对就拒绝安装、删掉下载的文件，
    当前版本继续用，绝不装一个损坏或来历不明的安装包。
  - 清单（manifest）里只有版本号、下载地址、哈希、大小、更新说明，
    不含任何密钥；下载地址必须是 https。

本文件不含任何密钥。清单接口 GET /version（激活 Worker 上已部署）
返回最新安装包的下载地址、哈希与大小。

（0.9.2 改动：旧版按“替换单个冻结 .exe”写；发版产物是 NSIS 安装包，
不是冻结 exe，旧逻辑只会返回“已下载，未替换”。本版改成安装包式。）
"""

import hashlib
import os
import queue
import re
import subprocess
import tempfile
import threading
import urllib.error
import urllib.request

# 当前版本：发新版时改这里（打包前和清单里的 latest_version 保持一致）。
CURRENT_VERSION = "0.9.2"

# 版本清单接口：复用已部署的激活 Worker（见 DESIGN.md 第 2 节）。
# GET {UPDATE_API_URL}/version -> {"latest_version", "download_url",
# "sha256", "size", "release_notes", ...}。本次不部署，只设计。
UPDATE_API_URL = "https://voicebridge-license.espinosacenterfold.workers.dev"
UPDATE_CHECK_PATH = "/version"

# 清单检查超时（秒）：短一点，查不到就当没新版，绝不拖慢启动。
CHECK_TIMEOUT = 5
# 下载超时（秒）：安装包约 1 GB，留够时间（慢速网络也够下完）。
DOWNLOAD_TIMEOUT = 1800

_USER_AGENT = "VoiceBridge/%s (updater)" % CURRENT_VERSION

# 每个进程只检查一次：用户点“暂不更新”后，本次启动不再问。
_check_started = False


# ---------------------------------------------------------------- 版本号

def parse_version(text):
    """解析版本号，返回 (数字元组, 是否预发布)，解析不了返回 None。

    接受 "0.9.1"、"v0.9.2"、"0.10.0"、"0.9.1-beta"、"1.0.0+build"。
    数字部分按数值比（0.10.0 > 0.9.9，不是按字符串比）；
    同样数字时，带 -beta/-rc 这类后缀的预发布版比正式版旧。
    """
    if text is None:
        return None
    s = str(text).strip()
    if s[:1] in ("v", "V"):
        s = s[1:]
    if not s:
        return None
    # 去掉构建元数据（+ 后面的部分不参与比较）。
    s = s.split("+", 1)[0]
    prerelease = False
    if "-" in s:
        s, _suffix = s.split("-", 1)
        prerelease = True
    parts = s.split(".")
    if not 1 <= len(parts) <= 4:
        return None
    numbers = []
    for p in parts:
        if not p.isdigit():
            return None
        numbers.append(int(p))
    return (tuple(numbers), prerelease)


def _cmp_version(a, b):
    """比较两个已解析的版本号：a < b 返回 -1，相等 0，a > b 返回 1。"""
    nums_a, pre_a = a
    nums_b, pre_b = b
    n = max(len(nums_a), len(nums_b))
    pa = nums_a + (0,) * (n - len(nums_a))
    pb = nums_b + (0,) * (n - len(nums_b))
    if pa != pb:
        return -1 if pa < pb else 1
    if pre_a == pre_b:
        return 0
    # 同样数字时，预发布版更旧。
    return -1 if pre_a else 1


def is_newer_version(latest, current):
    """latest 是不是比 current 新。任一解析不了就返回 False（不瞎提示）。"""
    a = parse_version(latest)
    b = parse_version(current)
    if a is None or b is None:
        return False
    return _cmp_version(a, b) > 0


# ---------------------------------------------------------------- 清单

def _default_http_get(url, timeout):
    """默认的清单拉取：urllib GET，带非默认 User-Agent（和 license.py
    一样的原因：Cloudflare 会拦 Python 默认请求头）。"""
    req = urllib.request.Request(
        url, headers={"User-Agent": _USER_AGENT}, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _valid_manifest(data):
    """校验清单：必须是 dict，关键字段齐全且格式对。下载地址只接受 https；
    哈希必须是 64 位小写十六进制；版本号必须能解析。有一项不对就拒收。"""
    if not isinstance(data, dict):
        return False
    version = data.get("latest_version")
    url = data.get("download_url")
    sha256 = data.get("sha256")
    if not isinstance(version, str) or parse_version(version) is None:
        return False
    if not isinstance(url, str) or not url.startswith("https://"):
        return False
    if not isinstance(sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", sha256):
        return False
    size = data.get("size")
    if size is not None and (not isinstance(size, int) or size <= 0):
        return False
    notes = data.get("release_notes")
    if notes is not None and not isinstance(notes, str):
        return False
    return True


def fetch_manifest(api_url=UPDATE_API_URL, http_get=None):
    """拉取版本清单。成功返回 dict；任何失败（断网、超时、服务器异常、
    内容不对）都返回 None——调用方静默跳过，绝不因此报错。"""
    get = http_get or _default_http_get
    url = api_url.rstrip("/") + UPDATE_CHECK_PATH
    try:
        import json
        raw = get(url, CHECK_TIMEOUT)
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        return None
    if not _valid_manifest(data):
        return None
    return data


def check_for_update(api_url=UPDATE_API_URL, current_version=CURRENT_VERSION,
                     http_get=None):
    """有新版时返回清单 dict，没有新版或查不到时返回 None。"""
    manifest = fetch_manifest(api_url=api_url, http_get=http_get)
    if manifest is None:
        return None
    if not is_newer_version(manifest["latest_version"], current_version):
        return None
    return manifest


# ---------------------------------------------------------------- 下载与校验

def sha256_file(path):
    """算文件的 SHA-256（小写十六进制）。"""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def download_file(url, dest_path, expected_sha256=None, expected_size=None,
                  progress_callback=None, urlopen=None, should_stop=None):
    """下载文件到 dest_path（先写 .part，成功后改名）。

    expected_sha256 / expected_size 有传就必须对上，对不上返回 False
    并删掉下载的文件；网络失败、取消也返回 False，不抛错。
    progress_callback(已下载字节数, 总字节数或 None) 用于进度条。
    urlopen 可注入（测试用），默认 urllib.request.urlopen。
    """
    opener = urlopen or urllib.request.urlopen
    part_path = dest_path + ".part"
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": _USER_AGENT}, method="GET")
        resp = opener(req, timeout=DOWNLOAD_TIMEOUT)
        total = None
        headers = getattr(resp, "headers", None)
        if headers is not None:
            try:
                total = int(headers.get("Content-Length"))
            except (TypeError, ValueError):
                total = None
        downloaded = 0
        with open(part_path, "wb") as f:
            while True:
                if should_stop is not None and should_stop():
                    return False
                chunk = resp.read(1024 * 256)
                if not chunk:
                    break
                f.write(chunk)
                downloaded += len(chunk)
                if progress_callback is not None:
                    try:
                        progress_callback(downloaded, total)
                    except Exception:
                        pass
        if expected_size is not None and downloaded != expected_size:
            return False
        if expected_sha256 is not None:
            if sha256_file(part_path) != expected_sha256.lower():
                return False
        os.replace(part_path, dest_path)
        return True
    except Exception:
        return False
    finally:
        try:
            if os.path.exists(part_path):
                os.remove(part_path)
        except Exception:
            pass


# ---------------------------------------------------------------- 助手脚本

def _bat_quote(path):
    """给批处理里的路径加双引号（路径里可能有空格）。"""
    return '"%s"' % str(path).replace('"', '')


def build_update_script(new_installer_path, pid):
    """生成助手脚本（Windows .bat）的内容。

    流程：等应用进程（pid）退出（安装程序的互斥锁要求应用已关，
    否则安装会被拒绝；最多等约 120 秒）；然后启动新版安装程序
    （向导模式，用户确认安装位置）；最后脚本自删。脚本不替换、
    不删除任何文件，绝不碰许可证文件。
    """
    setup_q = _bat_quote(new_installer_path)
    failed_q = _bat_quote(
        os.path.join(os.path.dirname(new_installer_path), "update-failed.txt"))
    lines = [
        "@echo off",
        "rem VoiceBridge 自动更新助手脚本（updater.py 生成，执行完自删）。",
        "rem 只启动新版安装程序，不替换、不删除任何文件。",
        "setlocal",
        "set \"SETUP=%s\"" % new_installer_path,
        "set \"PID=%d\"" % int(pid),
        "",
        "rem 等应用进程退出（安装程序要求应用已关闭，最多等约 120 秒）。",
        "set /a tries=0",
        ":wait",
        "tasklist /FI \"PID eq %PID%\" 2>nul | find /I \"%PID%\" >nul",
        "if %errorlevel%==1 goto start",
        "set /a tries+=1",
        "if %tries% GEQ 120 goto failed",
        "timeout /t 1 /nobreak >nul",
        "goto wait",
        "",
        ":start",
        "if not exist %s goto failed" % setup_q,
        "start \"\" %s" % setup_q,
        "del \"%~f0\"",
        "exit /b 0",
        "",
        ":failed",
        "rem 安装程序没能启动：应用已退出，新版安装包还在临时文件夹，",
        "rem 下次启动时应用会提示用户手动处理。",
        "echo VoiceBridge 更新失败：新版安装程序无法启动，请手动打开临时文件夹里的安装包。 > %s" % failed_q,
        "echo 安装包位置：%s >> %s" % (new_installer_path, failed_q),
        "exit /b 1",
    ]
    return "\r\n".join(lines) + "\r\n"


def _safe_installer_name(version):
    """由版本号拼新版安装包文件名；版本号解析不了就返回 None（不拼怪名字）。"""
    parsed = parse_version(version)
    if parsed is None:
        return None
    nums, _pre = parsed
    return "VoiceBridge-Setup-%s.exe" % ".".join(str(n) for n in nums)


def prepare_update(manifest, tmp_dir=None, urlopen=None,
                   progress_callback=None, should_stop=None):
    """下载新版安装包并写好助手脚本。

    成功返回 (新版安装包路径, 助手脚本路径)；失败返回 None
    （下载失败、哈希不对、清单不对都算失败，且不留残余文件）。
    注意：这一步不启动脚本、不退出应用——启动和退出由调用方决定。
    """
    if not isinstance(manifest, dict) or not _valid_manifest(manifest):
        return None
    setup_name = _safe_installer_name(manifest["latest_version"])
    if setup_name is None:
        return None
    base = tmp_dir or os.path.join(tempfile.gettempdir(), "VoiceBridge")
    try:
        os.makedirs(base, exist_ok=True)
    except Exception:
        return None
    new_setup_path = os.path.join(base, setup_name)
    ok = download_file(
        manifest["download_url"], new_setup_path,
        expected_sha256=manifest["sha256"],
        expected_size=manifest.get("size"),
        progress_callback=progress_callback,
        urlopen=urlopen, should_stop=should_stop)
    if not ok:
        return None
    script_path = os.path.join(base, "update-voicebridge.bat")
    try:
        content = build_update_script(new_setup_path, os.getpid())
        with open(script_path, "w", encoding="utf-8", newline="") as f:
            f.write(content)
    except Exception:
        try:
            os.remove(new_setup_path)
        except Exception:
            pass
        return None
    return (new_setup_path, script_path)


def run_update_script(script_path, launcher=None):
    """脱离启动助手脚本。Windows 下用 cmd /c 脱离启动，不弹黑窗口；
    launcher 可注入（测试用）。成功返回 True。"""
    if launcher is not None:
        try:
            launcher(script_path)
            return True
        except Exception:
            return False
    if os.name != "nt":
        return False
    try:
        flags = 0
        flags |= getattr(subprocess, "DETACHED_PROCESS", 0)
        flags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen(
            ["cmd.exe", "/c", script_path],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, creationflags=flags,
            close_fds=True)
        return True
    except Exception:
        return False


def install_update(manifest, tmp_dir=None, urlopen=None,
                   progress_callback=None, should_stop=None, launcher=None):
    """下载 + 校验 + 写助手脚本 + 启动脚本。

    返回 (状态, 说明)：("installed", 脚本路径) 表示脚本已启动，
    调用方应立即退出应用；("failed", 原因) 表示没装成，
    当前版本继续用。
    """
    prepared = prepare_update(
        manifest, tmp_dir=tmp_dir, urlopen=urlopen,
        progress_callback=progress_callback, should_stop=should_stop)
    if prepared is None:
        return ("failed", "下载或校验失败")
    _new_setup_path, script_path = prepared
    if not run_update_script(script_path, launcher=launcher):
        return ("failed", "无法启动更新助手脚本")
    return ("installed", script_path)


# ---------------------------------------------------------------- 界面

def show_update_dialog(root, manifest):
    """弹“发现新版本”确认框（tkinter，须在主线程调用）。

    返回 True：用户点“立即更新”；False：点“暂不更新”或关掉窗口。
    """
    import tkinter as tk
    from tkinter import ttk

    current = CURRENT_VERSION
    latest = str(manifest.get("latest_version", ""))
    notes = str(manifest.get("release_notes", "") or "").strip()
    size = manifest.get("size")
    result = {"update": False}

    dialog = tk.Toplevel(root)
    dialog.title("发现新版本")
    dialog.geometry("460x280")
    dialog.resizable(False, False)
    try:
        dialog.transient(root)
        dialog.grab_set()
    except Exception:
        pass
    tk.Label(dialog, text="发现新版本 %s（当前 %s）" % (latest, current),
             font=("", 11, "bold")).pack(pady=(16, 4))
    if size:
        tk.Label(dialog, text="更新大小约 %.1f MB" % (size / 1024 / 1024)).pack()
    if notes:
        tk.Label(dialog, text="更新内容：", anchor="w").pack(fill="x", padx=20, pady=(8, 0))
        tk.Label(dialog, text=notes[:500], wraplength=400, anchor="w",
                 justify="left").pack(fill="x", padx=20)
    tk.Label(dialog, text="更新后会打开新版安装程序，按提示完成安装即可，许可证不用重新激活。",
             fg="gray").pack(pady=(10, 0))

    def on_update():
        result["update"] = True
        dialog.destroy()

    def on_later():
        dialog.destroy()

    btns = tk.Frame(dialog)
    btns.pack(pady=12)
    ttk.Button(btns, text="立即更新", command=on_update).pack(side="left", padx=6)
    ttk.Button(btns, text="暂不更新", command=on_later).pack(side="left", padx=6)
    dialog.protocol("WM_DELETE_WINDOW", on_later)
    try:
        dialog.wait_window()
    except Exception:
        return False
    return result["update"]


def _download_and_install(root, manifest, exit_app):
    """用户点了“立即更新”后的流程：进度窗口里下载，成功后启动助手
    脚本并退出应用；失败则在窗口里提示，当前版本继续用。

    线程安全（重要）：tkinter 只能在主线程碰。下载在后台线程跑，
    只往 queue 里放事件；进度条和窗口的更新都在主线程的轮询里做。
    """
    import tkinter as tk
    from tkinter import ttk

    window = tk.Toplevel(root)
    window.title("正在更新")
    window.geometry("420x150")
    window.resizable(False, False)
    try:
        window.transient(root)
        window.grab_set()
    except Exception:
        pass
    label = tk.Label(window, text="正在下载更新，请稍候…")
    label.pack(pady=(16, 6))
    bar = ttk.Progressbar(window, length=340, mode="determinate")
    bar.pack(pady=4)
    bar["maximum"] = 100
    stop_event = threading.Event()
    events = queue.Queue()
    state = {"done": False}

    def on_cancel():
        stop_event.set()
        label.config(text="正在取消…")

    cancel_btn = ttk.Button(window, text="取消", command=on_cancel)
    cancel_btn.pack(pady=6)

    def _apply_progress(downloaded, total):
        try:
            if total:
                bar["value"] = downloaded * 100.0 / total
                label.config(text="正在下载更新… %.1f MB / %.1f MB" % (
                    downloaded / 1024 / 1024, total / 1024 / 1024))
            else:
                bar.config(mode="indeterminate")
                bar.start(10)
                label.config(text="正在下载更新… %.1f MB" % (
                    downloaded / 1024 / 1024))
        except Exception:
            pass

    def _apply_done(status, info):
        if state["done"]:
            return
        state["done"] = True
        try:
            cancel_btn.pack_forget()
        except Exception:
            pass
        if status == "installed":
            label.config(text="新版安装程序已启动，正在退出当前版本…")
            try:
                window.destroy()
            except Exception:
                pass
            if exit_app is not None:
                try:
                    exit_app()
                except SystemExit:
                    raise
                except Exception:
                    pass
        else:
            label.config(text="更新下载失败，请稍后重试。当前版本可以继续使用。")
            ttk.Button(window, text="确定",
                       command=window.destroy).pack(pady=6)

    def _poll():
        # 只在主线程跑：把后台线程放进队列的事件取出来更新界面。
        try:
            while True:
                kind, payload = events.get_nowait()
                if kind == "progress":
                    _apply_progress(*payload)
                elif kind == "done":
                    _apply_done(*payload)
        except queue.Empty:
            pass
        if not state["done"]:
            try:
                if window.winfo_exists():
                    window.after(100, _poll)
            except Exception:
                pass

    def worker():
        status, info = install_update(
            manifest,
            progress_callback=lambda d, t: events.put(("progress", (d, t))),
            should_stop=stop_event.is_set)
        events.put(("done", (status, info)))

    threading.Thread(target=worker, daemon=True).start()
    try:
        window.after(100, _poll)
    except Exception:
        pass


def _handle_found(root, manifest, exit_app):
    """检查线程发现新版后，在主线程里走确认流程。"""
    try:
        if show_update_dialog(root, manifest):
            _download_and_install(root, manifest, exit_app)
    except Exception:
        pass


def reset_for_tests():
    """仅供测试：把“本次已检查”标志清掉。"""
    global _check_started
    _check_started = False


def start_update_check(root, api_url=UPDATE_API_URL,
                       current_version=CURRENT_VERSION, http_get=None,
                       exit_app=None):
    """启动时调用：后台线程检查更新，有新版时在主线程弹确认框。

    每个进程只启动一次；root 为空或没有 after() 时返回 False。
    检查本身绝不抛错：断网、超时、服务器异常都静默跳过，不影响启动。
    返回 True 表示检查线程已启动。

    线程安全（重要）：tkinter 只能在主线程碰。后台线程只把结果放进
    queue，主线程用 after() 轮询取结果——绝不在后台线程里调 root.after()
    或任何 tk 方法。
    """
    global _check_started
    if _check_started:
        return False
    if root is None or not hasattr(root, "after"):
        return False
    _check_started = True
    results = queue.Queue()

    def _run():
        try:
            manifest = check_for_update(api_url=api_url,
                                        current_version=current_version,
                                        http_get=http_get)
        except Exception:
            manifest = None
        results.put(manifest)

    def _poll():
        try:
            manifest = results.get_nowait()
        except queue.Empty:
            try:
                if root.winfo_exists():
                    root.after(500, _poll)
            except Exception:
                pass
            return
        if manifest is None:
            return
        _handle_found(root, manifest, exit_app)

    threading.Thread(target=_run, daemon=True).start()
    try:
        root.after(500, _poll)
    except Exception:
        return False
    return True
