#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Codex 多账号管理器

本地 Windows 桌面工具：把多个 ChatGPT（Codex）账号的登录凭据分别存档，
一键写入 ~/.codex/auth.json 完成切换，并可选择重启 Codex 使新账号生效。
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog

# --------------------------------------------------------------------------- 常量

APP_NAME = "Codex 多账号管理器"
APP_VERSION = "1.2.0"  # 每次功能更新都要递增（与 README 更新日志、EXE 版本信息保持一致）
PROJECT_URL = "https://github.com/taiyangyukeji/codex-account-manager"

CODEX_HOME = Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))
AUTH_PATH = CODEX_HOME / "auth.json"

MANAGER_HOME = Path(os.environ.get("CODEX_MANAGER_HOME") or (Path.home() / ".codex-manager"))
ACCOUNTS_DIR = MANAGER_HOME / "accounts"
BACKUPS_DIR = MANAGER_HOME / "backups"
SETTINGS_PATH = MANAGER_HOME / "settings.json"
LOGIN_HOME = MANAGER_HOME / "login-session"

OAUTH_TOKEN_URL = "https://auth.openai.com/oauth/token"
OAUTH_CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann"

USAGE_URL = "https://chatgpt.com/backend-api/wham/usage"
USAGE_TTL = 300  # 自动刷新额度的最短间隔（秒）

CODEX_APP_AUMID = "OpenAI.Codex_2p2nqsd0c76g0!App"
CODEX_APP_EXE = "ChatGPT.exe"

CREATE_NO_WINDOW = 0x08000000

# --------------------------------------------------------------------------- 配色

C_BG = "#161719"
C_CARD = "#1f2125"
C_CARD_HOVER = "#25282d"
C_BORDER = "#2d3037"
C_BORDER_HOVER = "#3d414a"
C_TEXT = "#edeef2"
C_MUTED = "#8f949f"
C_FAINT = "#5f646d"
C_ACCENT = "#10a37f"
C_ACCENT_HOVER = "#12b98f"
C_DANGER = "#ef5b5b"

PLAN_STYLES = {
    "plus": ("#11342c", "#4ade9d"),
    "pro": ("#2c2340", "#c4a2ff"),
    "team": ("#1a2b44", "#7cb4ff"),
    "business": ("#1a2b44", "#7cb4ff"),
    "enterprise": ("#3a2b12", "#e7b96b"),
    "free": ("#2a2c31", "#a3a7b0"),
}
PLAN_DEFAULT_STYLE = ("#2a2c31", "#a3a7b0")
PLAN_LABELS = {
    "plus": "Plus",
    "pro": "Pro",
    "free": "Free",
    "team": "Team",
    "business": "Business",
    "enterprise": "Enterprise",
    "eduk12": "Edu",
}

FONT_TITLE = ("Microsoft YaHei UI", 14, "bold")
FONT_BOLD = ("Microsoft YaHei UI", 10, "bold")
FONT_SMALL = ("Microsoft YaHei UI", 9)
FONT_TINY = ("Microsoft YaHei UI", 8)
FONT_BUTTON = ("Microsoft YaHei UI", 9)
FONT_CHIP = ("Microsoft YaHei UI", 8, "bold")

# --------------------------------------------------------------------------- 基础工具


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def open_url(url: str) -> None:
    """调用系统默认浏览器打开链接。"""
    try:
        webbrowser.open(url, new=2)
    except Exception:
        pass


def iso_to_epoch(value: str) -> float:
    if not value:
        return 0.0
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0.0


def format_day(value: str) -> str:
    ts = iso_to_epoch(value)
    if not ts:
        return ""
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def format_datetime(value: str) -> str:
    ts = iso_to_epoch(value)
    if not ts:
        return ""
    return datetime.fromtimestamp(ts).strftime("%m-%d %H:%M")


def read_json(path: Path, retries: int = 4) -> dict:
    last: Optional[Exception] = None
    for _ in range(retries):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except (FileNotFoundError, PermissionError, json.JSONDecodeError) as exc:
            last = exc
            time.sleep(0.06)
    raise last if last else RuntimeError("读取失败")


def write_json_atomic(path: Path, data: dict, retries: int = 8) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp{os.getpid()}")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.flush()
        os.fsync(fh.fileno())
    last: Optional[Exception] = None
    for _ in range(retries):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as exc:
            last = exc
            time.sleep(0.12)
    try:
        tmp.unlink()
    except OSError:
        pass
    raise last if last else RuntimeError(f"无法写入 {path}")


def jwt_claims(token: str) -> dict:
    if not token or token.count(".") < 2:
        return {}
    try:
        seg = token.split(".")[1]
        seg += "=" * (-len(seg) % 4)
        return json.loads(base64.urlsafe_b64decode(seg.encode("utf-8")))
    except Exception:
        return {}


def plan_label(plan: str) -> str:
    plan = (plan or "").lower()
    if not plan:
        return "未知"
    return PLAN_LABELS.get(plan, plan.capitalize())


# --------------------------------------------------------------------------- 账号模型


@dataclass
class Profile:
    email: str = ""
    name: str = ""
    plan: str = ""
    account_id: str = ""
    user_id: str = ""
    sub_until: str = ""
    access_exp: int = 0
    refresh_token: str = ""

    @property
    def plan_text(self) -> str:
        return plan_label(self.plan)


def profile_from_auth(auth: Optional[dict]) -> Profile:
    auth = auth or {}
    tokens = auth.get("tokens") or {}
    id_claims = jwt_claims(tokens.get("id_token") or "")
    at_claims = jwt_claims(tokens.get("access_token") or "")
    id_auth = id_claims.get("https://api.openai.com/auth") or {}
    at_auth = at_claims.get("https://api.openai.com/auth") or {}

    plan = (
        id_auth.get("chatgpt_plan_type")
        or at_auth.get("chatgpt_plan_type")
        or auth.get("plan_type")
        or ""
    )
    return Profile(
        email=str(id_claims.get("email") or at_claims.get("email") or "").strip(),
        name=str(id_claims.get("name") or "").strip(),
        plan=str(plan).strip().lower(),
        account_id=str(tokens.get("account_id") or id_auth.get("chatgpt_account_id") or at_auth.get("chatgpt_account_id") or ""),
        user_id=str(id_auth.get("chatgpt_user_id") or id_auth.get("user_id") or ""),
        sub_until=str(id_auth.get("chatgpt_subscription_active_until") or ""),
        access_exp=int(at_claims.get("exp") or 0),
        refresh_token=str(tokens.get("refresh_token") or ""),
    )


@dataclass
class Account:
    key: str
    auth: dict
    meta: dict = field(default_factory=dict)
    profile: Profile = field(default_factory=Profile)
    unsaved: bool = False

    @property
    def display_name(self) -> str:
        custom = str(self.meta.get("custom_name") or "").strip()
        return custom or self.profile.email or "未知账号"

    @property
    def last_used(self) -> str:
        return str(self.meta.get("last_used_at") or self.meta.get("added_at") or "")

    @property
    def token_expired(self) -> bool:
        exp = self.profile.access_exp
        return bool(exp) and exp < time.time() - 60

    @property
    def usage(self) -> dict:
        value = self.meta.get("usage")
        return value if isinstance(value, dict) else {}

    @property
    def usage_at(self) -> str:
        return str(self.meta.get("usage_at") or "")


def make_key(profile: Profile) -> str:
    ident = profile.account_id or profile.user_id or profile.email or json.dumps({})
    return hashlib.sha256(ident.encode("utf-8")).hexdigest()[:12]


# --------------------------------------------------------------------------- 账号仓库


class Store:
    """账号快照仓库：每个账号一个目录，内含 auth.json 与 meta.json。"""

    def load(self) -> list[Account]:
        accounts: list[Account] = []
        if not ACCOUNTS_DIR.exists():
            return accounts
        for folder in sorted(ACCOUNTS_DIR.iterdir()):
            if not folder.is_dir():
                continue
            auth_file = folder / "auth.json"
            if not auth_file.exists():
                continue
            try:
                auth = read_json(auth_file)
            except Exception:
                continue
            meta: dict = {}
            meta_file = folder / "meta.json"
            if meta_file.exists():
                try:
                    meta = read_json(meta_file)
                except Exception:
                    meta = {}
            accounts.append(
                Account(key=folder.name, auth=auth, meta=meta, profile=profile_from_auth(auth))
            )
        return accounts

    def upsert(self, auth: dict, extra_meta: Optional[dict] = None) -> Account:
        profile = profile_from_auth(auth)
        key = make_key(profile)
        folder = ACCOUNTS_DIR / key
        folder.mkdir(parents=True, exist_ok=True)
        meta: dict = {}
        meta_file = folder / "meta.json"
        if meta_file.exists():
            try:
                meta = read_json(meta_file)
            except Exception:
                meta = {}
        meta.setdefault("added_at", now_iso())
        meta.setdefault("custom_name", "")
        meta.setdefault("last_used_at", "")
        meta.update(
            {
                "email": profile.email,
                "plan": profile.plan,
                "account_id": profile.account_id,
                "user_id": profile.user_id,
                "updated_at": now_iso(),
            }
        )
        if extra_meta:
            meta.update(extra_meta)
        write_json_atomic(folder / "auth.json", auth)
        write_json_atomic(meta_file, meta)
        return Account(key=key, auth=auth, meta=meta, profile=profile)

    def touch_used(self, key: str) -> None:
        meta_file = ACCOUNTS_DIR / key / "meta.json"
        if not meta_file.exists():
            return
        try:
            meta = read_json(meta_file)
        except Exception:
            return
        meta["last_used_at"] = now_iso()
        write_json_atomic(meta_file, meta)

    def rename(self, key: str, name: str) -> None:
        meta_file = ACCOUNTS_DIR / key / "meta.json"
        if not meta_file.exists():
            return
        meta = read_json(meta_file)
        meta["custom_name"] = name.strip()
        write_json_atomic(meta_file, meta)

    def save_usage(self, key: str, usage: dict) -> None:
        meta_file = ACCOUNTS_DIR / key / "meta.json"
        if not meta_file.exists():
            return
        try:
            meta = read_json(meta_file)
        except Exception:
            return
        meta["usage"] = usage
        meta["usage_at"] = now_iso()
        try:
            write_json_atomic(meta_file, meta)
        except Exception:
            pass

    def delete(self, key: str) -> None:
        folder = ACCOUNTS_DIR / key
        if folder.exists():
            shutil.rmtree(folder, ignore_errors=True)


# --------------------------------------------------------------------------- 凭据读写


def read_live_auth() -> Optional[dict]:
    if not AUTH_PATH.exists():
        return None
    try:
        auth = read_json(AUTH_PATH)
    except Exception:
        return None
    return auth if isinstance(auth, dict) and auth.get("tokens") else None


def write_live_auth(auth: dict) -> None:
    write_json_atomic(AUTH_PATH, auth)


def backup_live_auth() -> Optional[Path]:
    if not AUTH_PATH.exists():
        return None
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = BACKUPS_DIR / f"auth-{stamp}.json"
    index = 1
    while dest.exists():
        dest = BACKUPS_DIR / f"auth-{stamp}-{index}.json"
        index += 1
    shutil.copy2(AUTH_PATH, dest)
    # 只保留最近 30 份备份
    for old in sorted(BACKUPS_DIR.glob("auth-*.json"), reverse=True)[30:]:
        try:
            old.unlink()
        except OSError:
            pass
    return dest


def refresh_tokens(auth: dict, proxy: str = "") -> dict:
    """用 refresh_token 换取新的 access/id token，返回更新后的 auth 结构。"""
    tokens = dict((auth or {}).get("tokens") or {})
    refresh_token = tokens.get("refresh_token")
    if not refresh_token:
        raise RuntimeError("该账号缺少 refresh_token，无法在线续期")
    payload = json.dumps(
        {
            "client_id": OAUTH_CLIENT_ID,
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "scope": "openid profile email",
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        OAUTH_TOKEN_URL,
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "codex-account-manager/1.0",
        },
    )
    handlers = []
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    opener = urllib.request.build_opener(*handlers)
    try:
        with opener.open(request, timeout=25) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")[:300]
        except Exception:
            pass
        if "unsupported_country_region_territory" in detail:
            raise RuntimeError(
                "当前网络被 OpenAI 判定为不支持的地区（403）。\n请在「设置」中填写可用代理，例如 http://127.0.0.1:7897"
            ) from exc
        raise RuntimeError(f"续期失败（HTTP {exc.code}）{detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"网络不可用：{exc.reason}") from exc

    if not data.get("access_token"):
        raise RuntimeError("续期返回内容异常")

    for name in ("access_token", "refresh_token", "id_token"):
        if data.get(name):
            tokens[name] = data[name]
    new_id = jwt_claims(tokens.get("id_token") or "")
    new_auth = dict(auth)
    new_auth["tokens"] = tokens
    if new_id.get("https://api.openai.com/auth", {}).get("chatgpt_account_id"):
        tokens["account_id"] = new_id["https://api.openai.com/auth"]["chatgpt_account_id"]
    new_auth.setdefault("auth_mode", "chatgpt")
    new_auth["last_refresh"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return new_auth


# --------------------------------------------------------------------------- 额度


class UsageAuthError(RuntimeError):
    """查询额度时遇到 401：访问令牌已失效。"""


def fetch_usage(auth: dict, proxy: str = "") -> dict:
    """调用 ChatGPT 的 wham/usage 接口，读取该账号的 Codex 额度。"""
    tokens = (auth or {}).get("tokens") or {}
    access_token = tokens.get("access_token")
    if not access_token:
        raise RuntimeError("该账号缺少 access_token，无法查询额度")
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/json",
        "User-Agent": "codex-account-manager/1.0",
    }
    if tokens.get("account_id"):
        headers["ChatGPT-Account-Id"] = str(tokens["account_id"])
    request = urllib.request.Request(USAGE_URL, headers=headers, method="GET")
    handlers = []
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    opener = urllib.request.build_opener(*handlers)
    try:
        with opener.open(request, timeout=25) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            raise UsageAuthError("访问令牌已失效（HTTP 401）") from exc
        if exc.code == 403:
            raise RuntimeError("额度查询被拒绝（403），可能需要代理或令牌权限不足") from exc
        raise RuntimeError(f"额度查询失败（HTTP {exc.code}）") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"网络不可用：{exc.reason}") from exc


def _to_float(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def window_label(seconds: int) -> str:
    if not seconds:
        return "额度"
    if 4 * 3600 <= seconds <= 6 * 3600:
        return "5 小时"
    if 6 * 86400 <= seconds <= 8 * 86400:
        return "每周"
    if seconds % 86400 == 0:
        return f"{seconds // 86400} 天"
    return f"{max(1, round(seconds / 3600))} 小时"


def parse_usage_payload(data: dict) -> dict:
    """把 wham/usage 的响应压缩成便于展示的剩余额度。"""
    usage: dict = {"windows": [], "resets": 0}
    rate_limit = data.get("rate_limit") or {}
    for key in ("primary_window", "secondary_window"):
        window = rate_limit.get(key) or {}
        if not isinstance(window, dict) or not window:
            continue
        seconds = int(_to_float(window.get("limit_window_seconds")))
        usage["windows"].append(
            {
                "label": window_label(seconds),
                "remaining": max(0.0, min(100.0, 100.0 - _to_float(window.get("used_percent")))),
                "reset_at": int(_to_float(window.get("reset_at"))),
                "seconds": seconds,
            }
        )
    # 按额度计费的工作区没有时间窗口，只有月度额度
    spend = (data.get("spend_control") or {}).get("individual_limit") or data.get("individual_limit") or {}
    if isinstance(spend, dict) and spend:
        used_percent = _to_float(spend.get("used_percent"))
        usage["credit"] = {
            "remaining": max(
                0.0, min(100.0, _to_float(spend.get("remaining_percent"), 100.0 - used_percent))
            ),
            "reset_at": int(_to_float(spend.get("reset_at"))),
        }
    credits = data.get("rate_limit_reset_credits") or {}
    usage["resets"] = int(_to_float(credits.get("available_count")))
    return usage


def format_reset_time(ts: int) -> str:
    if not ts:
        return ""
    try:
        moment = datetime.fromtimestamp(int(ts))
    except (OverflowError, OSError, ValueError):
        return ""
    if moment.date() == datetime.now().date():
        return moment.strftime("%H:%M")
    return moment.strftime("%m-%d %H:%M")


def format_usage_line(usage: dict) -> str:
    bits = []
    for window in usage.get("windows") or []:
        reset = format_reset_time(int(window.get("reset_at") or 0))
        text = f"{window.get('label')} 剩余 {_to_float(window.get('remaining')):.0f}%"
        bits.append(text + (f"（{reset} 重置）" if reset else ""))
    credit = usage.get("credit") or {}
    if credit:
        reset = format_reset_time(int(credit.get("reset_at") or 0))
        text = f"本月额度 剩余 {_to_float(credit.get('remaining')):.0f}%"
        bits.append(text + (f"（{reset} 重置）" if reset else ""))
    if usage.get("resets"):
        bits.append(f"可重置 {usage['resets']} 次")
    return " · ".join(bits)


def usage_is_low(usage: dict) -> bool:
    if any(_to_float(w.get("remaining")) <= 10 for w in usage.get("windows") or []):
        return True
    credit = usage.get("credit") or {}
    return bool(credit) and _to_float(credit.get("remaining")) <= 10


def usage_rows(usage: dict) -> list[tuple[str, str]]:
    """把额度拆成「键, 值」行，供账号管理对话框使用。"""
    rows: list[tuple[str, str]] = []
    for window in usage.get("windows") or []:
        reset = format_reset_time(int(window.get("reset_at") or 0))
        value = f"剩余 {_to_float(window.get('remaining')):.0f}%"
        rows.append((f"{window.get('label')}额度", value + (f" · {reset} 重置" if reset else "")))
    credit = usage.get("credit") or {}
    if credit:
        reset = format_reset_time(int(credit.get("reset_at") or 0))
        value = f"剩余 {_to_float(credit.get('remaining')):.0f}%"
        rows.append(("本月额度", value + (f" · {reset} 重置" if reset else "")))
    if usage.get("resets"):
        rows.append(("重置次数", f"可用 {usage['resets']} 次"))
    return rows


def sync_usage(store: "Store", accounts: list[Account], proxy: str = "") -> tuple[int, list[str]]:
    """并发查询各账号额度并写入存档，返回（成功数，错误描述列表）。"""
    if not accounts:
        return 0, []

    def one(account: Account) -> tuple[Account, Optional[dict], str]:
        try:
            try:
                data = fetch_usage(account.auth, proxy)
            except UsageAuthError:
                if not account.profile.refresh_token:
                    raise
                auth = refresh_tokens(account.auth, proxy)
                store.upsert(auth)
                data = fetch_usage(auth, proxy)
            return account, parse_usage_payload(data), ""
        except Exception as exc:  # noqa: BLE001
            return account, None, str(exc)

    done, errors = 0, []
    with ThreadPoolExecutor(max_workers=min(4, len(accounts))) as pool:
        for account, usage, error in pool.map(one, accounts):
            if usage is None:
                errors.append(f"{account.display_name}：{error}")
                continue
            store.save_usage(account.key, usage)
            done += 1
    return done, errors


# --------------------------------------------------------------------------- 进程控制


def run_hidden(cmd: list[str], timeout: int = 20) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=CREATE_NO_WINDOW,
    )


def app_running() -> bool:
    try:
        result = run_hidden(["tasklist", "/FI", f"IMAGENAME eq {CODEX_APP_EXE}", "/NH"], timeout=15)
        return CODEX_APP_EXE.lower() in (result.stdout or "").lower()
    except Exception:
        return False


def kill_app(timeout: float = 8.0) -> bool:
    try:
        run_hidden(["taskkill", "/F", "/T", "/IM", CODEX_APP_EXE], timeout=15)
    except Exception:
        pass
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not app_running():
            return True
        time.sleep(0.25)
    return not app_running()


def launch_app(wait: float = 6.0) -> bool:
    """启动（或激活）Codex 桌面版，返回是否检测到进程。"""
    for attempt in (0, 1):
        try:
            if attempt == 0:
                os.startfile(f"shell:AppsFolder\\{CODEX_APP_AUMID}")
            else:
                subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{CODEX_APP_AUMID}"], close_fds=True)
        except OSError:
            pass
        deadline = time.time() + max(wait / 2, 1.0)
        while time.time() < deadline:
            if app_running():
                return True
            time.sleep(0.3)
    return app_running()


def detect_codex_exe() -> str:
    local = os.environ.get("LOCALAPPDATA") or ""
    if local:
        base = Path(local) / "OpenAI" / "Codex" / "bin"
        if base.exists():
            found = [p for p in base.glob("*/codex.exe") if p.is_file()]
            if found:
                found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
                return str(found[0])
    which = shutil.which("codex")
    return which or ""


# --------------------------------------------------------------------------- 设置


DEFAULT_SETTINGS = {
    "auto_restart": True,
    "codex_exe": "",
    "proxy": "",
}

PROXY_PORTS = (7897, 7890, 10809, 10808, 2080, 8888, 1080)


def probe_port(port: int, host: str = "127.0.0.1", timeout: float = 0.15) -> bool:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        return sock.connect_ex((host, port)) == 0


def detect_proxy() -> str:
    """优先取环境变量，其次探测本机常见代理端口。"""
    for name in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
        value = (os.environ.get(name) or "").strip()
        if value.startswith("http"):
            return value
    for port in PROXY_PORTS:
        if probe_port(port):
            return f"http://127.0.0.1:{port}"
    return ""


def load_settings() -> dict:
    data = dict(DEFAULT_SETTINGS)
    if SETTINGS_PATH.exists():
        try:
            data.update(read_json(SETTINGS_PATH))
        except Exception:
            pass
    return data


def save_settings(data: dict) -> None:
    write_json_atomic(SETTINGS_PATH, data)


# --------------------------------------------------------------------------- 控件


class FlatButton(tk.Label):
    """扁平按钮（Label 实现，便于统一深色配色）。"""

    MIN_WIDTH = 68

    def __init__(self, master, text: str, command: Callable[[], None], kind: str = "ghost", **kwargs):
        if kind == "primary":
            bg, hover, fg, disabled_fg = C_ACCENT, C_ACCENT_HOVER, "#ffffff", "#9fd9c9"
        elif kind == "danger":
            bg, hover, fg, disabled_fg = "#2a2022", C_DANGER, "#f0a0a0", C_FAINT
        elif kind == "bare":
            bg, hover, fg, disabled_fg = master.cget("bg"), C_CARD_HOVER, C_MUTED, C_FAINT
        else:
            bg, hover, fg, disabled_fg = C_CARD, C_CARD_HOVER, C_TEXT, C_FAINT
        super().__init__(
            master,
            text=text,
            bg=bg,
            fg=fg,
            font=FONT_BUTTON,
            padx=14,
            pady=6,
            bd=0,
            cursor="hand2",
            disabledforeground=disabled_fg,
            **kwargs,
        )
        self._bg = bg
        self._hover = hover
        self._command = command
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)

    def _on_enter(self, _event=None):
        if str(self["state"]) != "disabled":
            self.configure(bg=self._hover)

    def _on_leave(self, _event=None):
        self.configure(bg=self._bg)

    def _on_click(self, _event=None):
        if str(self["state"]) == "disabled":
            return
        self._command()

    def set_enabled(self, enabled: bool) -> None:
        self.configure(state="normal" if enabled else "disabled", cursor="hand2" if enabled else "arrow")


class ScrollArea(tk.Frame):
    def __init__(self, master, bg: str):
        super().__init__(master, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._window, width=e.width))
        self.canvas.bind_all("<MouseWheel>", self._on_wheel)

    def _on_wheel(self, event):
        if not self.canvas.winfo_exists():
            return
        try:
            self.canvas.yview_scroll(int(-event.delta / 120), "units")
        except tk.TclError:
            pass


class PlanChip(tk.Label):
    def __init__(self, master, plan: str):
        bg, fg = PLAN_STYLES.get((plan or "").lower(), PLAN_DEFAULT_STYLE)
        super().__init__(master, text=plan_label(plan), bg=bg, fg=fg, font=FONT_CHIP, padx=7, pady=1)


class AccountRow(tk.Frame):
    def __init__(self, master, app: "App", account: Account, current: bool):
        super().__init__(master, bg=C_CARD, highlightthickness=1, highlightbackground=C_BORDER)
        self.app = app
        self.account = account
        self.current = current

        bar = tk.Frame(self, width=3, bg=C_ACCENT if current else C_CARD)
        bar.pack(side="left", fill="y")

        body = tk.Frame(self, bg=C_CARD)
        body.pack(side="left", fill="both", expand=True, padx=14, pady=10)

        right = tk.Frame(body, bg=C_CARD)
        right.pack(side="right")

        left = tk.Frame(body, bg=C_CARD)
        left.pack(side="left", fill="x", expand=True)

        line1 = tk.Frame(left, bg=C_CARD)
        line1.pack(anchor="w")
        dot = tk.Label(
            line1,
            text="●" if current else "○",
            bg=C_CARD,
            fg=C_ACCENT if current else C_FAINT,
            font=("Segoe UI", 9),
        )
        dot.pack(side="left", padx=(0, 8))
        name = tk.Label(line1, text=account.display_name, bg=C_CARD, fg=C_TEXT, font=FONT_BOLD)
        name.pack(side="left")
        if account.unsaved:
            badge = tk.Label(line1, text="未保存", bg="#3a2e18", fg="#e7b96b", font=FONT_TINY, padx=6, pady=1)
            badge.pack(side="left", padx=(8, 0))
        chip = PlanChip(line1, account.profile.plan)
        chip.pack(side="left", padx=(8, 0))

        meta_bits = []
        if account.profile.sub_until:
            meta_bits.append(f"套餐到期 {format_day(account.profile.sub_until)}")
        if account.last_used:
            meta_bits.append(f"上次使用 {format_datetime(account.last_used)}")
        if account.token_expired:
            meta_bits.append("令牌已过期，切换后自动续期")
        meta = tk.Label(
            left,
            text=" · ".join(meta_bits) or "尚未使用",
            bg=C_CARD,
            fg=C_MUTED,
            font=FONT_SMALL,
            anchor="w",
            justify="left",
        )
        meta.pack(anchor="w", pady=(5, 0))

        quota = None
        usage_text = format_usage_line(account.usage)
        if usage_text:
            quota = tk.Label(
                left,
                text=usage_text,
                bg=C_CARD,
                fg=C_DANGER if usage_is_low(account.usage) else "#9fd9c9",
                font=FONT_SMALL,
                anchor="w",
                justify="left",
            )
            quota.pack(anchor="w", pady=(3, 0))

        status_text = "当前使用" if current else ("未保存" if account.unsaved else "已登录")
        status_fg = C_ACCENT if current else C_MUTED
        status = tk.Label(right, text=status_text, bg=C_CARD, fg=status_fg, font=FONT_SMALL)
        status.pack(side="left", padx=(0, 10))

        if account.unsaved:
            action = FlatButton(right, "保存", self.app.save_live_account, kind="primary")
        elif current:
            action = FlatButton(right, "管理", lambda: self.app.open_manage(self.account))
        else:
            action = FlatButton(right, "切换", lambda: self.app.switch_to(self.account))
        action.pack(side="left")

        hover_targets = [self, body, left, line1, dot, name, meta, chip]
        if quota is not None:
            hover_targets.append(quota)
        for widget in hover_targets:
            widget.bind("<Enter>", self._on_enter)
            widget.bind("<Leave>", self._on_leave)

    def _on_enter(self, _event=None):
        if self.current:
            return
        self.configure(highlightbackground=C_BORDER_HOVER)

    def _on_leave(self, _event=None):
        self.configure(highlightbackground=C_BORDER)


# --------------------------------------------------------------------------- 对话框基类


class Dialog(tk.Toplevel):
    def __init__(self, master, title: str, width: int = 460):
        super().__init__(master)
        self.withdraw()
        self.title(title)
        self.configure(bg=C_BG)
        self.resizable(False, False)
        self.transient(master)
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self._preferred_width = width

    def finalize(self):
        """按内容实际尺寸定窗口大小并居中显示（适配系统缩放）。"""
        self.update_idletasks()
        width = max(self._preferred_width, self.winfo_reqwidth())
        height = self.winfo_reqheight()
        parent = self.master
        x = parent.winfo_rootx() + (parent.winfo_width() - width) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - height) // 2
        x = max(20, min(x, self.winfo_screenwidth() - width - 20))
        y = max(20, min(y, self.winfo_screenheight() - height - 40))
        self.geometry(f"{width}x{height}+{x}+{y}")
        self.deiconify()
        self.grab_set()
        self.focus_set()


class AddAccountDialog(Dialog):
    def __init__(self, master: "App"):
        super().__init__(master, "添加账号", 440)
        self.app = master
        tk.Label(self, text="添加账号", bg=C_BG, fg=C_TEXT, font=("Microsoft YaHei UI", 12, "bold")).pack(
            anchor="w", padx=22, pady=(20, 4)
        )
        tk.Label(
            self,
            text="两种方式都可以，登录完成后账号会被单独存档，不会影响其他账号。",
            bg=C_BG,
            fg=C_MUTED,
            font=FONT_SMALL,
            wraplength=400,
            justify="left",
        ).pack(anchor="w", padx=22, pady=(0, 14))

        flat = tk.Frame(self, bg=C_BG)
        flat.pack(fill="x", padx=22)
        for title, desc, command in (
            ("登录新账号", "打开浏览器完成 ChatGPT 授权，凭据直接写入存档", self._login_new),
            ("保存当前已登录账号", "把 Codex 当前登录的账号存进管理器", self._save_current),
        ):
            card = tk.Frame(flat, bg=C_CARD, highlightthickness=1, highlightbackground=C_BORDER)
            card.pack(fill="x", pady=5)
            inner = tk.Frame(card, bg=C_CARD)
            inner.pack(fill="x", padx=14, pady=10)
            tk.Label(inner, text=title, bg=C_CARD, fg=C_TEXT, font=FONT_BOLD, anchor="w").pack(anchor="w")
            tk.Label(inner, text=desc, bg=C_CARD, fg=C_MUTED, font=FONT_SMALL, anchor="w").pack(anchor="w", pady=(3, 0))
            button = FlatButton(inner, "选择", lambda cmd=command: cmd(), kind="primary")
            button.pack(side="right", padx=(12, 0))
            for widget in (card, inner):
                widget.bind("<Button-1>", lambda _e, cmd=command: cmd())
                widget.bind("<Enter>", lambda _e, c=card: c.configure(highlightbackground=C_BORDER_HOVER))
                widget.bind("<Leave>", lambda _e, c=card: c.configure(highlightbackground=C_BORDER))

        FlatButton(self, "取消", self.destroy).pack(anchor="e", padx=22, pady=14)
        self.finalize()

    def _login_new(self):
        self.destroy()
        self.app.start_login()

    def _save_current(self):
        self.destroy()
        self.app.save_live_account()


class ManageDialog(Dialog):
    def __init__(self, master: "App", account: Account):
        super().__init__(master, "账号管理", 470)
        self.app = master
        self.account = account
        prof = account.profile

        tk.Label(self, text=account.display_name, bg=C_BG, fg=C_TEXT, font=("Microsoft YaHei UI", 12, "bold")).pack(
            anchor="w", padx=22, pady=(20, 2)
        )
        tk.Label(
            self,
            text=f"{prof.plan_text} 套餐"
            + (f" · 到期 {format_day(prof.sub_until)}" if prof.sub_until else ""),
            bg=C_BG,
            fg=C_MUTED,
            font=FONT_SMALL,
        ).pack(anchor="w", padx=22, pady=(0, 16))

        info = tk.Frame(self, bg=C_CARD, highlightthickness=1, highlightbackground=C_BORDER)
        info.pack(fill="x", padx=22)
        rows = [
            ("邮箱", prof.email or "—"),
            ("账号 ID", (prof.account_id or "—")),
            ("访问令牌", "有效至 " + format_datetime_from_epoch(prof.access_exp) if prof.access_exp else "未知"),
            ("存档时间", format_datetime(account.meta.get("added_at", "")) or "—"),
            ("上次使用", format_datetime(account.meta.get("last_used_at", "")) or "—"),
        ]
        rows.extend(usage_rows(account.usage))
        if account.usage:
            rows.append(("额度更新", format_datetime(account.usage_at) or "—"))
        for index, (key, value) in enumerate(rows):
            line = tk.Frame(info, bg=C_CARD)
            line.pack(fill="x", padx=14, pady=(10 if index == 0 else 4, 10 if index == len(rows) - 1 else 0))
            tk.Label(line, text=key, bg=C_CARD, fg=C_MUTED, font=FONT_SMALL, width=8, anchor="w").pack(side="left")
            tk.Label(line, text=value, bg=C_CARD, fg=C_TEXT, font=FONT_SMALL, anchor="w").pack(side="left")

        actions = tk.Frame(self, bg=C_BG)
        actions.pack(fill="x", padx=22, pady=(16, 0))
        FlatButton(actions, "重命名", self._rename).pack(side="left", padx=(0, 8))
        FlatButton(actions, "续期令牌", self._refresh).pack(side="left", padx=(0, 8))
        FlatButton(actions, "导出", self._export).pack(side="left", padx=(0, 8))
        FlatButton(actions, "删除", self._delete, kind="danger").pack(side="right")

        FlatButton(self, "关闭", self.destroy).pack(anchor="e", padx=22, pady=14)
        self.finalize()

    def _rename(self):
        name = simpledialog.askstring("重命名", "给这个账号起一个便于识别的名字：", parent=self)
        if name is None:
            return
        self.app.store.rename(self.account.key, name)
        self.app.render()
        self.destroy()

    def _refresh(self):
        self.destroy()
        self.app.refresh_account_tokens(self.account)

    def _export(self):
        path = filedialog.asksaveasfilename(
            parent=self,
            title="导出 auth.json",
            defaultextension=".json",
            initialfile=f"auth-{self.account.profile.email or self.account.key}.json",
            filetypes=[("JSON 文件", "*.json")],
        )
        if not path:
            return
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self.account.auth, fh, ensure_ascii=False, indent=2)
        messagebox.showinfo("导出完成", f"已导出到\n{path}", parent=self)

    def _delete(self):
        if not messagebox.askyesno(
            "删除账号",
            f"确定要删除 {self.account.display_name} 的本地存档吗？\n（不会影响该账号在其他设备上的登录）",
            parent=self,
        ):
            return
        self.app.store.delete(self.account.key)
        self.app.render()
        self.destroy()


def format_datetime_from_epoch(value: int) -> str:
    if not value:
        return ""
    try:
        return datetime.fromtimestamp(int(value)).strftime("%m-%d %H:%M")
    except Exception:
        return ""


class SettingsDialog(Dialog):
    def __init__(self, master: "App"):
        super().__init__(master, "设置", 520)
        self.app = master
        settings = dict(master.settings)

        tk.Label(self, text="设置", bg=C_BG, fg=C_TEXT, font=("Microsoft YaHei UI", 12, "bold")).pack(
            anchor="w", padx=22, pady=(20, 12)
        )

        self.auto_restart = tk.BooleanVar(value=bool(settings.get("auto_restart", True)))
        check = tk.Checkbutton(
            self,
            text="切换账号后自动重启 Codex（会强制结束正在运行的任务）",
            variable=self.auto_restart,
            bg=C_BG,
            fg=C_TEXT,
            selectcolor=C_CARD,
            activebackground=C_BG,
            activeforeground=C_TEXT,
            font=FONT_SMALL,
            anchor="w",
            bd=0,
            highlightthickness=0,
        )
        check.pack(anchor="w", padx=20)

        row = tk.Frame(self, bg=C_BG)
        row.pack(fill="x", padx=22, pady=(18, 0))
        tk.Label(row, text="codex.exe", bg=C_BG, fg=C_MUTED, font=FONT_SMALL, width=10, anchor="w").pack(side="left")
        self.exe_var = tk.StringVar(value=settings.get("codex_exe") or detect_codex_exe())
        entry = tk.Entry(
            row,
            textvariable=self.exe_var,
            bg=C_CARD,
            fg=C_TEXT,
            insertbackground=C_TEXT,
            relief="flat",
            font=FONT_SMALL,
        )
        entry.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 8))
        FlatButton(row, "浏览", self._browse).pack(side="left")

        tk.Label(
            self,
            text="用于「登录新账号」时拉起官方授权流程，留空则自动查找。",
            bg=C_BG,
            fg=C_FAINT,
            font=FONT_TINY,
        ).pack(anchor="w", padx=22, pady=(6, 0))

        proxy_row = tk.Frame(self, bg=C_BG)
        proxy_row.pack(fill="x", padx=22, pady=(16, 0))
        tk.Label(proxy_row, text="代理", bg=C_BG, fg=C_MUTED, font=FONT_SMALL, width=10, anchor="w").pack(side="left")
        self.proxy_var = tk.StringVar(value=settings.get("proxy") or "")
        proxy_entry = tk.Entry(
            proxy_row,
            textvariable=self.proxy_var,
            bg=C_CARD,
            fg=C_TEXT,
            insertbackground=C_TEXT,
            relief="flat",
            font=FONT_SMALL,
        )
        proxy_entry.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 8))
        FlatButton(proxy_row, "自动检测", self._detect_proxy).pack(side="left")

        tk.Label(
            self,
            text="仅用于「续期令牌」和命令行登录，例如 http://127.0.0.1:7897；留空则直连。",
            bg=C_BG,
            fg=C_FAINT,
            font=FONT_TINY,
        ).pack(anchor="w", padx=22, pady=(6, 0))

        FlatButton(self, "打开数据目录", self._open_dir, kind="bare").pack(anchor="w", padx=16, pady=(14, 0))

        tk.Label(self, text=f"当前版本 v{APP_VERSION}", bg=C_BG, fg=C_FAINT, font=FONT_TINY).pack(
            anchor="w", padx=22, pady=(10, 0)
        )

        footer = tk.Frame(self, bg=C_BG)
        footer.pack(fill="x", padx=22, pady=14, side="bottom")
        FlatButton(footer, "保存", self._save, kind="primary").pack(side="right")
        FlatButton(footer, "取消", self.destroy).pack(side="right", padx=(0, 8))
        self.finalize()

    def _browse(self):
        path = filedialog.askopenfilename(
            parent=self, title="选择 codex.exe", filetypes=[("可执行文件", "*.exe")]
        )
        if path:
            self.exe_var.set(path)

    def _open_dir(self):
        MANAGER_HOME.mkdir(parents=True, exist_ok=True)
        os.startfile(str(MANAGER_HOME))

    def _detect_proxy(self):
        found = detect_proxy()
        self.proxy_var.set(found)
        if not found:
            messagebox.showinfo("自动检测", "没有发现本机代理端口，可以手动填写。", parent=self)

    def _save(self):
        self.app.settings["auto_restart"] = bool(self.auto_restart.get())
        self.app.settings["codex_exe"] = self.exe_var.get().strip()
        self.app.settings["proxy"] = self.proxy_var.get().strip()
        save_settings(self.app.settings)
        self.app.set_status("设置已保存")
        self.destroy()


class LoginDialog(Dialog):
    """调用 codex login，在独立 CODEX_HOME 中完成授权并读取结果。"""

    def __init__(self, master: "App", codex_exe: str, on_success: Callable[[dict], None]):
        super().__init__(master, "登录新账号", 470)
        self.app = master
        self.codex_exe = codex_exe
        self.on_success = on_success
        self.lines: list[str] = []
        self.proc: Optional[subprocess.Popen] = None
        self._cancelled = False
        self._deadline = time.time() + 300
        self.session_home = LOGIN_HOME
        before = read_live_auth()
        self._live_before = profile_from_auth(before).account_id if before else ""

        tk.Label(self, text="请在浏览器中完成登录", bg=C_BG, fg=C_TEXT, font=("Microsoft YaHei UI", 12, "bold")).pack(
            anchor="w", padx=22, pady=(20, 6)
        )
        self.hint = tk.Label(
            self,
            text="已打开 ChatGPT 授权页面，登录后会写入存档。\n若浏览器没有自动打开，请查看下方提示信息。",
            bg=C_BG,
            fg=C_MUTED,
            font=FONT_SMALL,
            justify="left",
            wraplength=430,
        )
        self.hint.pack(anchor="w", padx=22)

        self.detail = tk.Label(self, text="", bg=C_BG, fg=C_FAINT, font=FONT_TINY, justify="left", wraplength=430)
        self.detail.pack(anchor="w", padx=22, pady=(10, 0))

        footer = tk.Frame(self, bg=C_BG)
        footer.pack(fill="x", padx=22, pady=14, side="bottom")
        FlatButton(footer, "取消", self.cancel).pack(side="right")

        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.finalize()
        self._start()

    def _start(self):
        try:
            shutil.rmtree(self.session_home, ignore_errors=True)
        except Exception:
            pass
        self.session_home.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        env["CODEX_HOME"] = str(self.session_home)
        env["RUST_BACKTRACE"] = "0"
        proxy = self.app.proxy()
        if proxy:
            env["HTTPS_PROXY"] = proxy
            env["HTTP_PROXY"] = proxy
            env["ALL_PROXY"] = proxy
        try:
            self.proc = subprocess.Popen(
                [self.codex_exe, "login"],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
            )
        except Exception as exc:
            self._fail(f"无法启动 codex.exe：{exc}")
            return
        threading.Thread(target=self._drain, daemon=True).start()
        self.after(600, self._poll)

    def _drain(self):
        try:
            for line in self.proc.stdout:  # type: ignore[union-attr]
                line = line.strip()
                if line:
                    self.lines.append(line)
                    del self.lines[:-30]
        except Exception:
            pass

    def _poll(self):
        if self._cancelled or not self.winfo_exists():
            return
        auth_file = self.session_home / "auth.json"
        if auth_file.exists():
            try:
                auth = read_json(auth_file, retries=2)
            except Exception:
                auth = None
            if auth and auth.get("tokens") and auth["tokens"].get("access_token"):
                self._finish(auth)
                return
        # 兜底：某些版本会把凭据写回真实的 CODEX_HOME，此时以真实登录结果为准
        live = read_live_auth()
        if live:
            live_id = profile_from_auth(live).account_id
            if live_id and live_id != self._live_before:
                self._finish(live)
                return
        if self.lines:
            self.detail.configure(text="\n".join(self.lines[-3:])[:400])
        if self.proc and self.proc.poll() is not None and not auth_file.exists():
            tail = "\n".join(self.lines[-6:]) or "（无输出）"
            self._fail(f"登录未完成，codex login 已退出：\n{tail}")
            return
        if time.time() > self._deadline:
            self._fail("等待授权超时（5 分钟），请重试。")
            return
        self.after(700, self._poll)

    def _finish(self, auth: dict):
        self._stop_proc()
        self.destroy()
        self.on_success(auth)

    def _fail(self, message: str):
        self._stop_proc()
        self.destroy()
        messagebox.showerror("登录失败", message, parent=self.app)

    def _stop_proc(self):
        self._cancelled = True
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.kill()
            except Exception:
                pass

    def cancel(self):
        self._stop_proc()
        self.destroy()


# --------------------------------------------------------------------------- 主窗口


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME} v{APP_VERSION}")
        self.configure(bg=C_BG)
        self.minsize(540, 460)

        self.store = Store()
        self.settings = load_settings()
        if not self.settings.get("proxy"):
            found = detect_proxy()
            if found:
                self.settings["proxy"] = found
                save_settings(self.settings)
        self.accounts: list[Account] = []
        self.live_auth: Optional[dict] = None
        self.live_profile: Optional[Profile] = None
        self.busy = False
        self.buttons: list[FlatButton] = []

        self._build_ui()
        self._apply_icon()
        self.render()
        self._fit_window()
        self.after(600, self._auto_refresh_usage)

    def _fit_window(self):
        """按内容与屏幕尺寸自适应初始窗口大小（兼顾系统缩放）。"""
        self.update_idletasks()
        screen_w, screen_h = self.winfo_screenwidth(), self.winfo_screenheight()
        width = max(640, self.winfo_reqwidth() + 48)
        height = max(560, self.winfo_reqheight() + 32)
        width = min(width, int(screen_w * 0.9))
        height = min(height, int(screen_h * 0.85))
        self.geometry(f"{width}x{height}+{(screen_w - width) // 2}+{max(20, (screen_h - height) // 3)}")

    # ------------------------------------------------------------------ UI

    def _apply_icon(self):
        icon = resource_path("app.ico")
        if icon and icon.exists():
            try:
                self.iconbitmap(str(icon))
            except tk.TclError:
                pass

    def _build_ui(self):
        header = tk.Frame(self, bg=C_BG)
        header.pack(fill="x", padx=22, pady=(20, 6))
        titles = tk.Frame(header, bg=C_BG)
        titles.pack(side="left", fill="x", expand=True)
        tk.Label(titles, text=APP_NAME, bg=C_BG, fg=C_TEXT, font=FONT_TITLE).pack(anchor="w")
        self.subtitle = tk.Label(titles, text="", bg=C_BG, fg=C_MUTED, font=FONT_SMALL, anchor="w")
        self.subtitle.pack(anchor="w", pady=(4, 0))
        settings_btn = FlatButton(header, "设置", self.open_settings, kind="bare")
        settings_btn.pack(side="right", anchor="n")
        tk.Label(header, text=f"v{APP_VERSION}", bg=C_BG, fg=C_FAINT, font=FONT_TINY).pack(
            side="right", anchor="n", padx=(0, 10), pady=(6, 0)
        )

        self.list_area = ScrollArea(self, C_BG)
        self.list_area.pack(fill="both", expand=True, padx=16, pady=(8, 4))

        footer = tk.Frame(self, bg=C_BG)
        footer.pack(fill="x", padx=22, pady=(6, 4))
        add_btn = FlatButton(footer, "+ 添加账号", self.open_add_dialog, kind="primary")
        add_btn.pack(side="left")
        launch_btn = FlatButton(footer, "启动 Codex", self.launch_codex)
        launch_btn.pack(side="left", padx=(8, 0))
        refresh_btn = FlatButton(footer, "刷新状态", self.refresh_status)
        refresh_btn.pack(side="left", padx=(8, 0))
        self.buttons = [add_btn, launch_btn, refresh_btn]

        bottom = tk.Frame(self, bg=C_BG)
        bottom.pack(fill="x", padx=22, pady=(0, 12))
        self.status = tk.Label(bottom, text="", bg=C_BG, fg=C_FAINT, font=FONT_TINY, anchor="w")
        self.status.pack(side="left", fill="x", expand=True)
        self.link = tk.Label(
            bottom,
            text="GitHub 源码",
            bg=C_BG,
            fg=C_MUTED,
            font=("Microsoft YaHei UI", 8, "underline"),
            cursor="hand2",
        )
        self.link.pack(side="right", padx=(12, 0))
        self.link.bind("<Button-1>", lambda _e: open_url(PROJECT_URL))
        self.link.bind("<Enter>", lambda _e: self.link.configure(fg=C_ACCENT))
        self.link.bind("<Leave>", lambda _e: self.link.configure(fg=C_MUTED))

        self.bind("<F5>", lambda _e: self.refresh_status())
        self.bind("<Escape>", lambda _e: self.set_status(""))

    def render(self) -> None:
        try:
            self.accounts = self.store.load()
        except Exception as exc:
            self.accounts = []
            self.set_status(f"读取存档失败：{exc}")
        self.live_auth = read_live_auth()
        self.live_profile = profile_from_auth(self.live_auth) if self.live_auth else None

        current_key = None
        if self.live_profile and (self.live_profile.account_id or self.live_profile.email):
            for acc in self.accounts:
                if self.live_profile.account_id and acc.profile.account_id == self.live_profile.account_id:
                    current_key = acc.key
                    break

        for child in self.list_area.inner.winfo_children():
            child.destroy()

        if self.live_profile and self.live_profile.email and not current_key:
            unsaved = Account(
                key="",
                auth=self.live_auth or {},
                meta={},
                profile=self.live_profile,
                unsaved=True,
            )
            AccountRow(self.list_area.inner, self, unsaved, True).pack(fill="x", padx=2, pady=5)

        ordered = sorted(
            self.accounts,
            key=lambda a: (
                0 if a.key == current_key else 1,
                -iso_to_epoch(a.last_used),
            ),
        )
        for acc in ordered:
            AccountRow(self.list_area.inner, self, acc, acc.key == current_key).pack(fill="x", padx=2, pady=5)

        if not self.accounts and not (self.live_profile and self.live_profile.email):
            empty = tk.Frame(self.list_area.inner, bg=C_BG)
            empty.pack(fill="x", pady=40)
            tk.Label(empty, text="还没有任何账号", bg=C_BG, fg=C_TEXT, font=FONT_BOLD).pack()
            tk.Label(
                empty,
                text="点击左下角「+ 添加账号」：\n可以登录新账号，也可以把当前 Codex 登录的账号保存下来。",
                bg=C_BG,
                fg=C_MUTED,
                font=FONT_SMALL,
                justify="center",
            ).pack(pady=(8, 0))

        if self.live_profile and self.live_profile.email:
            current = f"当前 {self.live_profile.email}（{self.live_profile.plan_text}）"
            if not current_key:
                current += " 尚未保存"
            self.subtitle.configure(text=f"共 {len(self.accounts)} 个账号 · {current}")
        else:
            self.subtitle.configure(text=f"共 {len(self.accounts)} 个账号 · 未检测到已登录账号")

    def proxy(self) -> str:
        return str(self.settings.get("proxy") or "").strip()

    def set_status(self, text: str, error: bool = False) -> None:
        self.status.configure(text=text, fg=C_DANGER if error else C_FAINT)

    def set_busy(self, busy: bool, text: str = "") -> None:
        self.busy = busy
        for button in self.buttons:
            button.set_enabled(not busy)
        if text:
            self.set_status(text)

    def run_async(self, work: Callable[[], str], error_title: str = "操作失败") -> None:
        def runner():
            try:
                message = work()
            except Exception as exc:  # noqa: BLE001
                error = exc

                def failed():
                    self.set_busy(False)
                    self.set_status(str(error), error=True)
                    messagebox.showerror(error_title, str(error), parent=self)

                self.after(0, failed)
                return

            def done():
                self.set_busy(False)
                self.set_status(message)
                self.render()

            self.after(0, done)

        threading.Thread(target=runner, daemon=True).start()

    # ------------------------------------------------------------------ 操作

    def open_add_dialog(self):
        if self.busy:
            return
        AddAccountDialog(self)

    def open_settings(self):
        SettingsDialog(self)

    def open_manage(self, account: Account):
        ManageDialog(self, account)

    def save_live_account(self):
        live = read_live_auth()
        if not live:
            messagebox.showwarning(
                "没有可保存的账号",
                "未检测到 Codex 已登录账号。\n请先在 Codex 中完成登录，或使用「登录新账号」。",
                parent=self,
            )
            return
        profile = profile_from_auth(live)
        if not profile.email and not profile.account_id:
            messagebox.showwarning("无法识别账号", "当前 auth.json 中缺少账号信息，无法存档。", parent=self)
            return
        self.store.upsert(live)
        self.set_status(f"已保存账号 {profile.email or profile.account_id}")
        self.render()

    def switch_to(self, account: Account) -> None:
        if self.busy or account.unsaved:
            return
        self.set_busy(True, f"正在切换到 {account.profile.email or account.key}…")

        def work() -> str:
            auto_restart = bool(self.settings.get("auto_restart", True))
            was_running = app_running()
            restarted = False
            if auto_restart and was_running:
                restarted = kill_app()

            live = read_live_auth()
            if live:
                live_profile = profile_from_auth(live)
                other = live_profile.account_id and live_profile.account_id != account.profile.account_id
                if other:
                    # 先把即将被覆盖的账号最新令牌存回仓库，避免丢失
                    self.store.upsert(live)
            backup_live_auth()
            write_live_auth(account.auth)
            self.store.touch_used(account.key)

            who = account.profile.email or account.display_name
            if was_running and auto_restart:
                if not restarted:
                    return f"已切换到 {who}，但无法关闭 Codex，请手动重启"
                if launch_app():
                    return f"已切换到 {who}，Codex 已重启"
                return f"已切换到 {who}，但 Codex 未能自动启动，请手动打开"
            if was_running:
                return f"已切换到 {who}，重启 Codex 后生效"
            return f"已切换到 {who}"

        self.run_async(work, "切换失败")

    def refresh_account_tokens(self, account: Account) -> None:
        if self.busy:
            return
        live = read_live_auth()
        live_profile = profile_from_auth(live) if live else None
        is_live = bool(
            live_profile and live_profile.account_id and live_profile.account_id == account.profile.account_id
        )
        if is_live and app_running():
            if not messagebox.askyesno(
                "该账号正在使用中",
                "在线续期会刷新 refresh_token，运行中的 Codex 可能仍持有旧令牌。\n"
                "建议先关闭 Codex 再续期。是否仍然继续？",
                parent=self,
            ):
                return
        self.set_busy(True, "正在续期令牌…")

        def work() -> str:
            new_auth = refresh_tokens(account.auth, self.proxy())
            self.store.upsert(new_auth)
            profile = profile_from_auth(new_auth)
            if is_live:
                if app_running():
                    return f"{profile.email or account.display_name} 令牌已续期，重启 Codex 后生效"
                write_live_auth(new_auth)
            return f"{profile.email or account.display_name} 令牌已续期（{profile.plan_text}）"

        self.run_async(work, "续期失败")

    def refresh_status(self) -> None:
        if self.busy:
            return
        self.set_busy(True, "正在刷新…")

        def work() -> str:
            accounts = self.store.load()
            now = time.time()
            renewed, failed = 0, 0
            live_auth = read_live_auth()
            live_profile = profile_from_auth(live_auth) if live_auth else None
            running = app_running()
            proxy = self.proxy()
            for acc in accounts:
                expired = acc.profile.access_exp and acc.profile.access_exp < now - 60
                if not expired or not acc.profile.refresh_token:
                    continue
                try:
                    new_auth = refresh_tokens(acc.auth, proxy)
                except Exception:
                    failed += 1
                    continue
                self.store.upsert(new_auth)
                renewed += 1
                if (
                    live_profile
                    and live_profile.account_id
                    and live_profile.account_id == acc.profile.account_id
                    and not running
                ):
                    write_live_auth(new_auth)
            done, errors = sync_usage(self.store, self.store.load(), proxy)
            bits = []
            if renewed:
                bits.append(f"已续期 {renewed} 个过期账号")
            if failed:
                bits.append(f"{failed} 个续期失败")
            if done:
                bits.append(f"已更新 {done} 个账号额度")
            if errors:
                bits.append(f"{len(errors)} 个额度获取失败（{errors[0]}）")
            return " · ".join(bits) or "状态已刷新"

        self.run_async(work, "刷新失败")

    def _usage_stale(self) -> bool:
        now = time.time()
        for account in self.accounts:
            stamp = iso_to_epoch(account.usage_at)
            if not stamp or now - stamp > USAGE_TTL:
                return True
        return False

    def _auto_refresh_usage(self) -> None:
        """启动后静默补一次额度（失败不弹窗）。"""
        if self.busy or not self.accounts or not self._usage_stale():
            return
        self.set_busy(True)

        def work() -> None:
            try:
                sync_usage(self.store, self.store.load(), self.proxy())
            except Exception:  # noqa: BLE001
                pass
            self.after(0, self._auto_refresh_done)

        threading.Thread(target=work, daemon=True).start()

    def _auto_refresh_done(self) -> None:
        self.set_busy(False)
        self.render()

    def launch_codex(self) -> None:
        if self.busy:
            return
        self.set_status("正在启动 Codex…")

        def work() -> str:
            if app_running():
                launch_app(wait=3)
                return "Codex 已在运行，已切到前台"
            if launch_app():
                return "Codex 已启动"
            raise RuntimeError("已发出启动请求，但未检测到 Codex 进程，请手动启动一次。")

        self.run_async(work, "启动失败")

    def start_login(self) -> None:
        if self.busy:
            return
        codex_exe = (self.settings.get("codex_exe") or detect_codex_exe()).strip()
        if not codex_exe or not Path(codex_exe).exists():
            messagebox.showwarning(
                "找不到 codex.exe",
                "未找到 codex 命令行程序，无法自动打开授权页。\n\n"
                "可以：\n"
                "1. 在「设置」中手动指定 codex.exe 路径；或\n"
                "2. 直接在 Codex 里登录目标账号，再点「保存当前已登录账号」。",
                parent=self,
            )
            return
        LoginDialog(self, codex_exe, self._on_login_success)

    def _on_login_success(self, auth: dict) -> None:
        account = self.store.upsert(auth)
        profile = account.profile
        self.render()
        if messagebox.askyesno(
            "登录成功",
            f"已添加账号：{profile.email or profile.account_id}（{profile.plan_text}）\n\n是否立即切换到这个账号？",
            parent=self,
        ):
            self.switch_to(account)
        else:
            self.set_status(f"已添加 {profile.email or profile.account_id}，需要时再切换")


# --------------------------------------------------------------------------- 图标资源


def resource_path(name: str) -> Optional[Path]:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        candidate = Path(base) / name
        if candidate.exists():
            return candidate
    candidate = Path(__file__).resolve().parent / name
    return candidate if candidate.exists() else None


def enable_dpi_awareness() -> None:
    if os.name != "nt":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def main() -> None:
    enable_dpi_awareness()
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
