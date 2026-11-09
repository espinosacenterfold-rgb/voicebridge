"""VoiceBridge 许可证模块（license.py）

只用 Python 标准库，不新增任何依赖。
配合 Cloudflare Worker 激活服务使用（见 ../DESIGN.md、../DEPLOY.md）。

一句话说明（已定下来的规则，2026-11-03）：
  第一次打开软件，要输入一次性激活码联网激活；
  激活成功后发回一个许可证令牌，加密存在本机；
  之后每次打开软件都要联网验证一次——没有网络就打不开，
  没有离线宽限。

诚实说明（重要）：
  - 本地许可证文件的“加密”是 HMAC 流加密 + 防篡改校验，
    不是 AES。标准库没有 AES，这里不假装它是。
    真正的锁是服务器：令牌是服务器签发的，每次打开都要联网到
    Worker 的 /verify 接口核对，作废了就立即失效。
  - 应用里没有服务器密钥，所以离线时只能检查令牌的
    过期时间和设备是否匹配，不能自己验证签名。
    离线检查通过不等于“绝对可信”，也不能单独用来放行——
    它只是启动前的一道本地完整性检查，真正放行靠联网验证。
  - 本地 Python 程序永远做不到“破解不了”，这套东西
    防的是“随手转发安装包就能用”，不是防专业破解。
"""

import base64
import hashlib
import hmac
import json
import os
import platform
import re
import time
import urllib.error
import urllib.request
import uuid

# 已部署的 Worker 地址（2026-11-03 部署并实测通过）：
#   https://voicebridge-license.espinosacenterfold.workers.dev
LICENSE_API_URL = "https://voicebridge-license.espinosacenterfold.workers.dev"

# 没有离线宽限：用户已决定每次打开都要联网验证（2026-11-03）。
# 因此这里不再保留 OFFLINE_GRACE_DAYS——不要再加回一个“离线几天能用”的
# 配置，否则会和已定规则冲突。

_LICENSE_FILE = "license.dat"
_PROMPT_FILE = "prompt.txt"  # 自定义翻译提示词（用户改过才有，没有就用程序自带的）


class LicenseError(Exception):
    """许可证相关错误，message 一律是给用户看的中文。"""


# ---------------------------------------------------------------- 设备 ID

def device_id():
    """本机设备 ID：64 位小写十六进制（SHA-256 哈希）。

    Windows：注册表 MachineGuid + 网卡 MAC 地址，拼起来再哈希。
    只发哈希，不发原始的 MachineGuid 和 MAC 地址。
    Linux（仅供测试）：/etc/machine-id，读不到就用 MAC 地址。
    """
    parts = []
    if platform.system() == "Windows":
        try:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Cryptography",
            ) as key:
                guid, _ = winreg.QueryValueEx(key, "MachineGuid")
                parts.append(str(guid))
        except Exception:
            pass
    else:
        try:
            with open("/etc/machine-id", "r", encoding="utf-8") as f:
                parts.append(f.read().strip())
        except Exception:
            pass
    parts.append(format(uuid.getnode(), "012x"))
    raw = "|".join(p for p in parts if p)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def is_device_id(value):
    return bool(re.fullmatch(r"[0-9a-f]{64}", str(value or "")))


# ---------------------------------------------------------------- 本地文件

def license_dir():
    """许可证文件存放目录。测试时可用环境变量 VOICEBRIDGE_LICENSE_DIR 覆盖。"""
    override = os.environ.get("VOICEBRIDGE_LICENSE_DIR")
    if override:
        return override
    if platform.system() == "Windows":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        return os.path.join(base, "VoiceBridge")
    return os.path.join(os.path.expanduser("~"), ".config", "VoiceBridge")


def license_path():
    return os.path.join(license_dir(), _LICENSE_FILE)


def prompt_path():
    """自定义翻译提示词的存放位置（和许可证同一个目录）。"""
    return os.path.join(license_dir(), _PROMPT_FILE)


def _local_key(dev_id):
    """本地文件加密密钥：由设备 ID 派生。换电脑就解不开本机的许可证文件。"""
    return hashlib.sha256(("voicebridge-license-v1:" + dev_id).encode("utf-8")).digest()


def _xor_stream(key, data):
    """HMAC 流加密/解密（对称，加密解密是同一个操作）。

    密钥流 = HMAC-SHA256(key, 计数器) 一块一块拼起来，再和数据异或。
    这是混淆 + 防篡改层，不是 AES；不要把它当成军用级加密。
    """
    out = bytearray()
    counter = 0
    while len(out) < len(data):
        block = hmac.new(key, counter.to_bytes(4, "big"), hashlib.sha256).digest()
        out.extend(block)
        counter += 1
    return bytes(b ^ out[i] for i, b in enumerate(data))


def save_license(data):
    """保存许可证（加密写盘）。data 至少包含 device_id、license_token、
    issued_at、expires_at、last_verified_at。"""
    dev_id = data["device_id"]
    key = _local_key(dev_id)
    plain = json.dumps(data, ensure_ascii=False, sort_keys=True).encode("utf-8")
    cipher = _xor_stream(key, plain)
    tag = hmac.new(key, b"tag:" + cipher, hashlib.sha256).hexdigest()
    envelope = {
        "v": 1,
        "blob": base64.b64encode(cipher).decode("ascii"),
        "tag": tag,
    }
    os.makedirs(license_dir(), exist_ok=True)
    path = license_path()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(envelope, f)
    try:
        os.chmod(path, 0o600)
    except Exception:
        pass
    return path


def load_license():
    """读取并解密许可证。文件不存在、被篡改、格式不对、不是本机的，
    一律返回 None（不抛错，由调用方按“未激活”处理）。"""
    try:
        with open(license_path(), "r", encoding="utf-8") as f:
            envelope = json.load(f)
        if envelope.get("v") != 1:
            return None
        cipher = base64.b64decode(envelope["blob"])
        # 先验防篡改校验：tag 不对说明文件被改过，直接拒绝。
        # 注意：密钥由本机设备 ID 派生，换电脑也解不开。
        # 先用当前设备 ID 验签；如果这台机器的设备 ID 没变，tag 一定能对上。
        dev_id = device_id()
        key = _local_key(dev_id)
        expect = hmac.new(key, b"tag:" + cipher, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expect, str(envelope.get("tag", ""))):
            return None
        plain = _xor_stream(key, cipher)
        data = json.loads(plain.decode("utf-8"))
        if data.get("device_id") != dev_id:
            return None
        return data
    except Exception:
        return None


# ---------------------------------------------------------------- 令牌

def _b64url_decode(text):
    padded = text.replace("-", "+").replace("_", "/")
    padded += "=" * ((4 - len(padded) % 4) % 4)
    return base64.b64decode(padded)


def token_payload(token):
    """解析令牌里的明文信息（只读，不验证签名——应用里没有服务器密钥，
    验证签名必须联网调 /verify）。格式不对返回 None。"""
    try:
        payload_b64 = str(token).split(".")[0]
        return json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except Exception:
        return None


def verify_cached_license():
    """本地完整性检查：本机已存的许可证文件是否完好、是否本机的、令牌是否过期。

    返回 (ok, 中文原因)。通过条件（缺一不可）：
      1. 本机有许可证文件，且没被篡改、就是本机的；
      2. 令牌没过期。
    注意：这一步不验证签名，也不单独授权启动——它只是启动前的一道
    本地检查。真正放行必须靠 verify_online() 联网验证成功。
    没有网络时，check_activation() 会直接拦住，不会用这一步放行。
    """
    data = load_license()
    if not data:
        return False, "本机还没有激活，请先输入激活码激活。"
    now = int(time.time())
    if int(data.get("expires_at", 0)) <= now:
        return False, "许可证已过期，请联系管理员重新激活。"
    return True, "许可证文件完好（仍需联网验证才能打开）。"


# ---------------------------------------------------------------- 联网

def _post(api_url, path, payload, timeout=15, error_messages=None,
          error_default=None):
    """调 Worker 接口。网络问题和服务器错误都转成中文 LicenseError。

    error_messages / error_default 只在调提示词密码接口时传，用来换一套
    提示词密码的中文报错；不传就还是激活码那套，行为不变。
    """
    url = api_url.rstrip("/") + path
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        # 必须带一个非默认的 User-Agent：不带的话 Cloudflare 会把
        # Python-urllib 默认请求头当成机器人，直接返回 403，导致激活失败。
        headers={"content-type": "application/json",
                 "User-Agent": "VoiceBridge/0.9.1"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode("utf-8"))
        except Exception:
            body = {}
        raise LicenseError(_server_error_message(
            body.get("error", ""), e.code, error_messages,
            error_default or "激活失败，请稍后再试。"))
    except (urllib.error.URLError, TimeoutError, OSError):
        raise LicenseError("请连接网络后再尝试。如果无法解决请联系管理员。")
    except LicenseError:
        raise
    except Exception:
        raise LicenseError(error_default or "激活服务器返回异常，请稍后再试。")


_ERROR_MESSAGES = {
    "invalid": "激活码无效，请检查是否输错。",
    "already_used": "这个激活码已经用过一次，不能重复使用。",
    "expired": "这个激活码已过期，请联系管理员。",
    "revoked": "这个激活码已被作废，请联系管理员。",
    "rate_limited": "尝试次数太多，请一小时后再试。",
    "bad_request": "激活码或设备信息不正确。",
    "server_error": "激活服务器出了点问题，请稍后再试。",
}


def _server_error_message(error, status=None, messages=None,
                          default="激活失败，请稍后再试。"):
    if status == 429:
        return "尝试次数太多，请一小时后再试。"
    return (messages or _ERROR_MESSAGES).get(error, default)


# 提示词修改密码的中文报错（和激活码同一套错误码，换一套说法）。
_PROMPT_ERROR_MESSAGES = {
    "invalid": "密码无效，请检查是否输错。",
    "already_used": "这个密码已经用过一次，不能重复使用。",
    "expired": "这个密码已过期，请重新发放。",
    "revoked": "这个密码已被作废，请联系管理员。",
    "rate_limited": "尝试次数太多，请一小时后再试。",
    "bad_request": "密码或设备信息不正确。",
    "server_error": "服务器出了点问题，请稍后再试。",
}


def verify_prompt_code(code, dev_id=None, api_url=LICENSE_API_URL):
    """验证一次提示词修改密码。成功返回 True（密码即刻作废），失败抛 LicenseError。

    和激活码同一套规则：密码只能用一次、绑定本机、24 小时过期、联网验证。
    这个接口不发许可证令牌，只回答“这个密码能不能用”。
    """
    dev_id = dev_id or device_id()
    clean = normalize_code(code)
    if not clean:
        raise LicenseError("请输入提示词修改密码。")
    result = _post(api_url, "/verify-prompt-code",
                   {"code": clean, "device_id": dev_id},
                   error_messages=_PROMPT_ERROR_MESSAGES,
                   error_default="验证失败，请稍后再试。")
    if not result.get("ok"):
        raise LicenseError(_server_error_message(
            result.get("error", ""), messages=_PROMPT_ERROR_MESSAGES,
            default="验证失败，请稍后再试。"))
    return True


def normalize_code(code):
    """激活码规整：去空格、转大写。用户输小写也能用。"""
    return re.sub(r"[\s-]", "", str(code or "").upper())


def activate(code, dev_id=None, api_url=LICENSE_API_URL):
    """用一次性激活码激活本机。成功返回许可证 dict，失败抛 LicenseError。"""
    dev_id = dev_id or device_id()
    clean = normalize_code(code)
    if not clean:
        raise LicenseError("请输入激活码。")
    result = _post(api_url, "/activate", {"code": clean, "device_id": dev_id})
    if not result.get("ok"):
        raise LicenseError(_server_error_message(result.get("error", "")))
    now = int(time.time())
    data = {
        "device_id": dev_id,
        "license_token": result["license_token"],
        "issued_at": now,
        "expires_at": int(result.get("expires_at", now + 30 * 86400)),
        "last_verified_at": now,
    }
    save_license(data)
    return data


def verify_online(dev_id=None, api_url=LICENSE_API_URL):
    """联网验证本机许可证是否仍然有效（作废检查靠这一步）。

    返回 (ok, 中文原因)。每次打开都要调这一步：
    网络不通时返回 (False, '请连接网络后再尝试。如果无法解决请联系管理员。')，
    没有离线放行——调用方 check_activation() 会直接拦住。
    验证通过会刷新 last_verified_at（只作记录，不产生离线宽限）。
    """
    data = load_license()
    if not data:
        return False, "本机还没有激活，请先输入激活码激活。"
    dev_id = dev_id or device_id()
    try:
        result = _post(api_url, "/verify", {
            "license_token": data["license_token"],
            "device_id": dev_id,
        })
    except LicenseError as e:
        return False, str(e)
    if result.get("ok") and result.get("valid"):
        data["last_verified_at"] = int(time.time())
        data["expires_at"] = int(result.get("expires_at", data["expires_at"]))
        save_license(data)
        return True, "许可证有效。"
    reason = result.get("reason", "")
    messages = {
        "revoked": "许可证已被管理员作废，请联系管理员。",
        "expired": "许可证已过期，请联系管理员重新激活。",
        "wrong_device": "许可证与本机不符，请重新激活。",
        "bad_signature": "许可证无效，请重新激活。",
        "mismatch": "许可证无效，请重新激活。",
    }
    return False, messages.get(reason, "许可证无效，请重新激活。")


def check_activation(api_url=LICENSE_API_URL):
    """给 speech_app.py 启动时用的总入口（见 INTEGRATION.md）。

    已定规则（2026-11-03）：每次打开都要联网验证，没有离线宽限。
    顺序：
      1. 本机没有许可证文件 → 返回 (False, '本机还没有激活…')，弹激活窗口；
      2. 本机许可证文件被篡改/过期/不是本机的 → 返回对应原因，不联网；
      3. 文件完好 → 必须联网调 /verify 验证一次：
         通过才放行；作废/过期/无效按服务器返回的原因拒绝；
         网络不通（任何网络错误）也拒绝，提示
         “请连接网络后再尝试。如果无法解决请联系管理员。”——
         没有网络时软件打不开，这是已定规则的代价。
    """
    ok, reason = verify_cached_license()
    if not ok:
        return False, reason
    online_ok, online_reason = verify_online(api_url=api_url)
    if online_ok:
        return True, online_reason
    # 联网验证没过：网络问题给一句明确的提示，其余按服务器的原因说。
    if "网络" in online_reason:
        return False, "请连接网络后再尝试。如果无法解决请联系管理员。"
    return False, online_reason
