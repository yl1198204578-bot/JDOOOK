# -*- coding: utf-8 -*-
"""每日任务运行记录、失败归因与微信提醒（本地保存在 cache/daily_runs/YYYY-MM-DD.json）。"""

import json
import os
import re
import threading
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Tuple

CHINA_TZ = timezone(timedelta(hours=8))
KEEP_DAYS = 7
_LOCK = threading.Lock()

_CODE_BUG_ERRORS = (
    "SyntaxError",
    "IndentationError",
    "TabError",
    "NameError",
    "UnboundLocalError",
    "AttributeError",
    "TypeError",
    "KeyError",
    "IndexError",
    "ValueError",
    "ImportError",
    "ModuleNotFoundError",
    "ZeroDivisionError",
    "JSONDecodeError",
    "UnicodeDecodeError",
    "UnicodeEncodeError",
    "FileNotFoundError",
    "AssertionError",
    "RuntimeError",
    "RecursionError",
)

_BUSINESS_EXCEPTIONS = (
    "ApiError",
    "H5stError",
    "ProxyError",
    "NoAccounts",
    "HotSkip",
    "TlsError",
)

_COOKIE_EXPIRED_PATTERNS = (
    r"Cookie\s*已失效",
    r"网页\s*Cookie\s*已失效",
    r"请先进行登录",
    r"登录已过期",
    r"Cookie\s*已过期",
    r"请重新获取",
)


def today_key() -> str:
    return datetime.now(CHINA_TZ).strftime("%Y-%m-%d")


def _runs_dir(root: str) -> str:
    return os.path.join(root, "cache", "daily_runs")


def _today_path(root: str) -> str:
    return os.path.join(_runs_dir(root), f"{today_key()}.json")


def _prune_old(folder: str) -> None:
    if not os.path.isdir(folder):
        return
    cutoff = (datetime.now(CHINA_TZ) - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
    for name in os.listdir(folder):
        if not name.endswith(".json"):
            continue
        stem = name[:-5]
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", stem) and stem < cutoff:
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass


def load_today(root: str) -> Dict[str, Dict[str, Dict[str, Any]]]:
    path = _today_path(root)
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_today(root: str, pin: str, filename: str, entry: Dict[str, Any]) -> Dict[str, Any]:
    pin_key = (pin or "default").strip() or "default"
    with _LOCK:
        folder = _runs_dir(root)
        os.makedirs(folder, exist_ok=True)
        _prune_old(folder)
        data = load_today(root)
        bucket = data.setdefault(pin_key, {})
        bucket[filename] = entry
        path = _today_path(root)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    return entry


def is_cookie_expired(output_text: str, filename: str = "") -> bool:
    text = output_text or ""
    if filename == "jd_wyqdzx.py" or re.search(r"网页\s*Cookie\s*已失效", text, re.I):
        return False
    return any(re.search(pat, text, re.I) for pat in _COOKIE_EXPIRED_PATTERNS)


def mark_running(root: str, pin: str, filename: str, name: str) -> Dict[str, Any]:
    entry = {
        "name": name or filename[:-3],
        "file": filename,
        "status": "running",
        "code": None,
        "category": "",
        "reason": "正在运行",
        "updated_at": datetime.now(CHINA_TZ).strftime("%H:%M:%S"),
    }
    return _write_today(root, pin, filename, entry)


def _last_meaningful_line(lines: List[str]) -> str:
    ignore_prefixes = (
        "完成情况没有上报",
        "等待 ",
        "全部账号处理完毕",
        "—— 脚本结束",
        "Traceback",
    )
    for line in reversed(lines):
        s = line.strip()
        if not s:
            continue
        if any(s.startswith(p) for p in ignore_prefixes):
            continue
        if re.fullmatch(r"\d+/\d+\s*个账号失败", s):
            continue
        return s[:180]
    for line in reversed(lines):
        if line.strip():
            return line.strip()[:180]
    return ""


def _extract_traceback_tail(lines: List[str]) -> str:
    for line in reversed(lines):
        s = line.strip()
        if s:
            return s[:180]
    return ""


def classify_failure(output_text: str, code: int) -> Tuple[str, str]:
    """根据子进程日志输出把失败归类为：账号/配置原因、网络/环境原因、程序Bug、系统/风控原因。"""
    text = output_text or ""
    lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]
    tail = _last_meaningful_line(lines)

    # 1. 账号/配置原因
    account_patterns = (
        r"请配置环境变量\s*JD_COOKIE",
        r"没有可用账号",
        r"Cookie\s*已失效",
        r"网页\s*Cookie\s*已失效",
        r"未登录|请先进行登录|登录已过期|登录失败",
        r"缺少\s*(?:wg-sdk-token|unionId|定位|area|longitude|latitude)",
        r"NoAccounts",
        r"没有获取到.*(?:Cookie|token)",
    )
    for pat in account_patterns:
        m = re.search(pat, text, re.I)
        if m:
            matched_line = next((ln.strip() for ln in reversed(lines) if re.search(pat, ln, re.I)), tail)
            return "账号/配置原因", (matched_line or m.group(0))[:180]

    # 2. 网络/环境原因
    env_patterns = (
        r"找不到 OpenSSL|TlsError",
        r"没有 node 可执行文件|node 可执行",
        r"签名脚本加载失败|Failed to fetch",
        r"ProxyError|代理.*(?:失败|异常|不可用)",
        r"ReadTimeout|ConnectTimeout|TimeoutError|WinError\s*100(?:53|54|60|61)|timed out|超时|ConnectionError|ConnectionResetError|ConnectionAbortedError|RemoteDisconnected|SSLError|Max retries exceeded",
        r"找不到\s*Edge|找不到浏览器|FARM_BROWSER",
    )
    for pat in env_patterns:
        m = re.search(pat, text, re.I)
        if m:
            matched_line = next((ln.strip() for ln in reversed(lines) if re.search(pat, ln, re.I)), tail)
            return "网络/环境原因", (matched_line or m.group(0))[:180]

    # 3. 程序Bug（Python Traceback 且末尾是代码级异常，而非业务 ApiError/H5stError）
    has_tb = "Traceback (most recent call last):" in text
    if has_tb:
        tb_tail = _extract_traceback_tail(lines)
        is_business = any(exc in tb_tail for exc in _BUSINESS_EXCEPTIONS)
        is_code_bug = any(
            re.search(rf"\b{re.escape(err)}\b", tb_tail) for err in _CODE_BUG_ERRORS
        )
        if is_code_bug and not is_business:
            return "程序Bug", tb_tail

    # 4. 系统/风控原因（HTTP 403/405/429/5xx、火爆、风控、频繁、ApiError/H5stError 等）
    system_patterns = (
        r"HTTP\s*(?:403|405|429|5\d{2})",
        r"火爆|活动太火爆|风控|频繁|请求太快|系统繁忙|网络开小差|活动已结束|已下线",
        r"ApiError|H5stError|HotSkip",
        r"个任务失败|个账号失败|失败\s*\d+/\d+",
    )
    for pat in system_patterns:
        m = re.search(pat, text, re.I)
        if m:
            matched_line = next(
                (
                    ln.strip()
                    for ln in reversed(lines)
                    if re.search(pat, ln, re.I)
                    and not re.fullmatch(r"\d+/\d+\s*个账号失败", ln.strip())
                ),
                tail,
            )
            return "系统/风控原因", (matched_line or m.group(0))[:180]

    if has_tb:
        return "程序Bug", _extract_traceback_tail(lines)

    return "系统/风控原因", (tail or f"退出码 {code}")[:180]


def record_run(
    root: str,
    pin: str,
    filename: str,
    name: str,
    code: int,
    output_text: str,
) -> Dict[str, Any]:
    status = "ok" if code == 0 else "fail"
    if status == "ok":
        category = ""
        reason = "已完成"
    else:
        category, reason = classify_failure(output_text, code)
    entry = {
        "name": name or filename[:-3],
        "file": filename,
        "status": status,
        "code": int(code),
        "category": category,
        "reason": reason,
        "updated_at": datetime.now(CHINA_TZ).strftime("%H:%M:%S"),
    }
    return _write_today(root, pin, filename, entry)


def send_wechat_alert(title: str, content: str, token: str = "") -> Tuple[bool, str]:
    """发送微信提醒。自动识别：企业微信 Webhook / Server酱(SCT...) / PushPlus Token。"""
    tok = (
        token
        or os.environ.get("WECHAT_PUSH_TOKEN")
        or os.environ.get("PUSHPLUS_TOKEN")
        or os.environ.get("SERVERCHAN_KEY")
        or os.environ.get("WECOM_WEBHOOK")
        or ""
    ).strip()
    if not tok:
        return False, "未配置微信提醒 Token（可在面板「更新 Cookie」里填 PushPlus / Server酱 / 企业微信 Webhook）"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        if tok.startswith("http://") or tok.startswith("https://"):
            payload = json.dumps({
                "msgtype": "markdown",
                "markdown": {"content": f"### {title}\n{content}"},
            }).encode("utf-8")
            req = urllib.request.Request(
                tok, data=payload, headers={"Content-Type": "application/json"}, method="POST"
            )
            resp = json.loads(opener.open(req, timeout=10).read().decode("utf-8", errors="ignore"))
            if resp.get("errcode") == 0:
                return True, "已通过企业微信机器人发送提醒"
            return False, f"企业微信发送失败: {resp.get('errmsg') or resp}"
        if tok.upper().startswith("SCT"):
            url = f"https://sctapi.ftqq.com/{tok}.send"
            body = urllib.parse.urlencode({"title": title, "desp": content}).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=body,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                method="POST",
            )
            resp = json.loads(opener.open(req, timeout=10).read().decode("utf-8", errors="ignore"))
            if resp.get("code") == 0:
                return True, "已通过 Server酱发送微信提醒"
            return False, f"Server酱发送失败: {resp.get('message') or resp}"
        payload = json.dumps({
            "token": tok,
            "title": title,
            "content": content.replace("\n", "<br>"),
            "template": "html",
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://www.pushplus.plus/send",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        resp = json.loads(opener.open(req, timeout=10).read().decode("utf-8", errors="ignore"))
        if resp.get("code") == 200:
            return True, "已通过 PushPlus 发送微信提醒"
        return False, f"PushPlus 发送失败: {resp.get('msg') or resp}"
    except Exception as exc:
        return False, f"微信提醒发送异常: {exc}"


def format_failure_report(pin: str, failures: List[Dict[str, Any]]) -> str:
    if not failures:
        return f"\n[汇总] 账号 {pin} 今日没有失败任务"
    lines = [f"\n[失败汇总] 账号 {pin} 今日共 {len(failures)} 个任务失败（今日内不再重跑）："]
    by_cat: Dict[str, List[Dict[str, Any]]] = {}
    for item in failures:
        cat = str(item.get("category") or "系统/风控原因")
        by_cat.setdefault(cat, []).append(item)
    order = ("程序Bug", "账号/配置原因", "网络/环境原因", "系统/风控原因")
    cats = [c for c in order if c in by_cat] + [c for c in by_cat if c not in order]
    for cat in cats:
        lines.append(f"  【{cat}】({len(by_cat[cat])} 个)")
        for item in by_cat[cat]:
            lines.append(f"    - {item.get('name')} ({item.get('file')}): {item.get('reason')}")
    return "\n".join(lines)

def clear_cookie_expired_failures(root: str, pin: str) -> int:
    """更新 Cookie 后清除今天因 Cookie 失效导致的失败记录，方便续跑。"""
    pin_key = (pin or "default").strip() or "default"
    removed = 0
    with _LOCK:
        data = load_today(root)
        bucket = data.get(pin_key)
        if not isinstance(bucket, dict):
            return 0
        for fn in list(bucket.keys()):
            rec = bucket.get(fn) or {}
            if rec.get("status") == "fail" and is_cookie_expired(str(rec.get("reason") or "")):
                del bucket[fn]
                removed += 1
        if removed:
            path = _today_path(root)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
    return removed
