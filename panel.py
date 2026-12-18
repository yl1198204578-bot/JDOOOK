# -*- coding: utf-8 -*-
"""JDOOK 本地手动面板：列出全部脚本，点哪个跑哪个。另附领券中心的单任务明细。

启动：
    D:\\Program Files\\Python37\\python.exe -u panel.py
然后浏览器打开 http://127.0.0.1:8765

- 脚本页：扫描项目根目录所有 jd_*.py，点「运行」用子进程执行（自动带登录补丁）。
- 任务页：领券中心拉真实任务列表，逐个点执行。
- 互斥：同一时间只允许一个任务/脚本在跑。
"""
import atexit
import io
import hmac
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

HOST = os.environ.get("PANEL_HOST") or "0.0.0.0"
PORT = int(os.environ.get("PANEL_PORT") or 8765)


def _load_env():
    path = os.path.join(ROOT, ".env")
    if not os.path.isfile(path):
        return
    with open(path, "r", encoding="utf-8", errors="ignore") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key, value = key.strip(), value.strip()
            if key and value and not os.environ.get(key):
                os.environ[key] = value


_load_env()

_ssl_dir = os.path.join(ROOT, "utils", "openssl")
if os.path.isdir(_ssl_dir) and _ssl_dir not in os.environ.get("PATH", ""):
    os.environ["PATH"] = _ssl_dir + os.pathsep + os.environ.get("PATH", "")

if not os.environ.get("FARM_BROWSER"):
    for candidate in (
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ):
        if os.path.isfile(candidate):
            os.environ["FARM_BROWSER"] = candidate
            break

import _boot  # noqa: F401,E402
import _patch_login  # noqa: E402
import daily_tracker  # noqa: E402

_patch_login.apply()

import jd_lqzx as L  # noqa: E402
from account_common import account_session, ready_accounts  # noqa: E402
from task_common import TYPE_BROWSE, as_int, task_done  # noqa: E402

from flask import Flask, Response, request  # noqa: E402

app = Flask(__name__)

STATE = {
    "client": None,
    "profiles": None,
    "tasks": [],
    "ext": {},
    "fetched_at": 0.0,
    "busy": False,
    "phase": "",
    "current": "",
    "proc": None,
    "scripts": None,
    "on_demand": None,
    "last_log_at": 0.0,
}
BUSY_LOCK = threading.Lock()
LOGS = []
LOG_SEQ = 0
LOG_LOCK = threading.Lock()
STOP = [False]
STALL_LIMIT = int(os.environ.get("PANEL_STALL_LIMIT", "600"))
WATCHDOG_TICK = 10


# ---------------------------------------------------------------- 日志
class _Tee(io.TextIOBase):
    def __init__(self, origin):
        self.origin = origin
        self.buf = ""

    def write(self, text):
        if not text:
            return 0
        try:
            self.origin.write(text)
            self.origin.flush()
        except Exception:
            pass
        self.buf += text
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            _push_log(line)
        return len(text)

    def flush(self):
        if self.buf:
            _push_log(self.buf)
            self.buf = ""
        try:
            self.origin.flush()
        except Exception:
            pass

    @property
    def encoding(self):
        return "utf-8"


def _push_log(text):
    global LOG_SEQ
    text = (text or "").rstrip()
    if not text:
        return
    with LOG_LOCK:
        LOG_SEQ += 1
        LOGS.append((LOG_SEQ, text))
        STATE["last_log_at"] = time.time()
        if len(LOGS) > 800:
            del LOGS[:300]


def _logs_since(seq):
    with LOG_LOCK:
        return [{"n": n, "t": t} for n, t in LOGS if n > seq]


# ---------------------------------------------------------------- 脚本清单
ON_DEMAND_FILES = ("jd_pingjia.py", "jd_beans_7days_new.py", "jd_sytj.py")


def _scan_scripts():
    if STATE["scripts"] is not None:
        return STATE["scripts"]
    items = []
    on_demand_map = {}
    for filename in sorted(os.listdir(ROOT)):
        if not (filename.startswith("jd_") and filename.endswith(".py")):
            continue
        if filename == "jd_yjwc.py":
            continue
        full = os.path.join(ROOT, filename)
        if not os.path.isfile(full):
            continue
        name, sched, version = "", "", ""
        try:
            with open(full, "r", encoding="utf-8", errors="ignore") as handle:
                head = handle.read(1500)
        except Exception:
            head = ""
        for raw in head.splitlines():
            line = raw.strip().strip("'\";")
            if not line:
                continue
            matched = re.search(r"new\s+Env\(\s*['\"]([^'\"]+)['\"]\s*\)", line)
            if matched:
                name = matched.group(1).strip()
                continue
            if line.startswith("版本"):
                version = line.split("：", 1)[-1].split(":", 1)[-1].strip()
                continue
            if re.match(r"^[\d\*/\-, ]+\s+\S+\.py$", line):
                sched = line
        entry = {
            "file": filename,
            "name": name or filename[:-3],
            "sched": sched,
            "version": version,
        }
        if filename in ON_DEMAND_FILES:
            on_demand_map[filename] = entry
        else:
            items.append(entry)
    items.sort(key=lambda item: item["name"])
    STATE["scripts"] = items
    STATE["on_demand"] = [on_demand_map[f] for f in ON_DEMAND_FILES if f in on_demand_map]
    return items


# ---------------------------------------------------------------- 账号 / 客户端
def _ensure_accounts():
    if STATE["profiles"] is None:
        profiles = ready_accounts()
        if not profiles:
            raise RuntimeError("没有可用账号，请检查 .env 里的 JD_COOKIE")
        STATE["profiles"] = profiles
        for profile in profiles:
            _push_log("载入账号：%s" % profile.pt_pin)
    return STATE["profiles"]


def _client():
    if STATE["client"] is None:
        profile = _ensure_accounts()[0]
        STATE["client"] = L.CouponClient(cookie=profile.cookie)
        _push_log("已为账号 %s 创建客户端（首次拉任务会启动 Edge）" % profile.pt_pin)
    return STATE["client"]


# ---------------------------------------------------------------- 领券中心任务
def _describe(task):
    aid = str(task.get("encryptAssignmentId") or "")
    atype = as_int(task.get("assignmentType"))
    widget_id = str((STATE["ext"] or {}).get("widgetsTaskId") or "")
    is_widget = bool(widget_id) and aid == widget_id
    bean = L.bean_task(task)
    cnt = as_int(task.get("completionCnt"))
    limit = max(as_int(task.get("assignmentTimesLimit"), 1), 1)
    bean_qty = 0
    coupon = 0
    for row in task.get("rewards") or []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("rewardName") or "")
        rtype = as_int(row.get("rewardType"))
        if name in L.CHANNEL_BEAN:
            coupon += 1
            continue
        if name == "京豆" or rtype == 3:
            bean_qty += as_int(row.get("quantity"))
        elif rtype == 8:
            coupon += 1
    if not bean:
        supported, reason = False, "已排除任务（每日分享领红包）"
    elif is_widget or atype == TYPE_BROWSE:
        supported, reason = True, ""
    else:
        supported, reason = False, "类型 %s 不支持" % atype
    return {
        "aid": aid,
        "name": str(task.get("assignmentName") or task.get("title") or "未命名"),
        "type": atype,
        "widget": is_widget,
        "done": task_done(task),
        "cnt": cnt,
        "limit": limit,
        "bean": bean,
        "bean_qty": bean_qty,
        "coupon": coupon,
        "supported": supported,
        "reason": reason,
        "can": task.get("canParticipation") is not False and as_int(task.get("timeStatus"), 1) == 1,
    }


def _fetch_tasks():
    client = _client()
    _push_log("正在拉取领券中心任务列表……")
    tasks, ext = client.task_list()
    STATE["tasks"] = tasks
    STATE["ext"] = ext if isinstance(ext, dict) else {}
    STATE["fetched_at"] = time.time()
    count = len([task for task in tasks if _describe(task)["supported"]])
    _push_log("任务列表已更新：共 %d 个，其中可做任务 %d 个" % (len(tasks), count))


def _run_task(task):
    client = _client()
    aid = str(task.get("encryptAssignmentId") or "")
    name = str(task.get("assignmentName") or "")
    fresh = None
    try:
        fresh = client.refetch(aid)
    except Exception as exc:
        _push_log("刷新任务状态失败（用本地缓存继续）：%s" % exc)
    target = fresh or task
    if not L.bean_task(target):
        _push_log("跳过「%s」：已排除任务" % name)
        return
    widget_id = str((STATE["ext"] or {}).get("widgetsTaskId") or "")
    if aid == widget_id:
        client.direct(target, "添加", True)
    elif as_int(target.get("assignmentType")) == TYPE_BROWSE:
        client.browse(target)
    else:
        _push_log("跳过「%s」：类型 %s 暂不支持" % (name, as_int(target.get("assignmentType"))))


# ---------------------------------------------------------------- 执行
def _active_pin():
    summary = _cookie_summary()
    if summary["jd_pins"]:
        return summary["jd_pins"][0]
    if summary["cached_pins"]:
        return summary["cached_pins"][0]
    return "default"


def _script_name_for(filename):
    _scan_scripts()
    for item in (STATE["scripts"] or []) + (STATE["on_demand"] or []):
        if item["file"] == filename:
            return item["name"]
    return filename[:-3]


def _run_script(filename, gap):
    path = os.path.join(ROOT, filename)
    if not os.path.isfile(path):
        _push_log("找不到脚本：%s" % filename)
        return
    runner = os.path.join(ROOT, "_run2.py")
    if not os.path.isfile(runner):
        _push_log("缺少 _run2.py，无法带登录补丁运行")
        return
    env = os.environ.copy()
    env["JD_REQUEST_GAP"] = str(gap)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    cmd = [sys.executable, "-u", runner, path]
    if filename != "jd_yjwc.py":
        daily_tracker.mark_running(ROOT, _active_pin(), filename, _script_name_for(filename))
    _push_log("启动脚本：%s（间隔 %s 秒）" % (filename, gap))
    proc = subprocess.Popen(
        cmd, cwd=ROOT, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
    )
    STATE["proc"] = proc
    captured = []
    try:
        for line in proc.stdout:
            captured.append(line)
            _push_log(line.rstrip())
            if STOP[0]:
                _push_log("收到停止请求，正在结束进程……")
                proc.terminate()
                break
        code = proc.wait()
        _push_log("—— 脚本结束，退出码 %s ——" % code)
        if filename != "jd_yjwc.py" and not STOP[0]:
            entry = daily_tracker.record_run(
                ROOT, _active_pin(), filename, _script_name_for(filename),
                code, "".join(captured),
            )
            if code != 0:
                _push_log("失败归因：[%s] %s" % (entry["category"], entry["reason"]))
                if daily_tracker.is_cookie_expired("".join(captured)):
                    _ok, _msg = daily_tracker.send_wechat_alert(
                        "JDOOK 账号 %s Cookie 已失效" % _active_pin(),
                        "运行【%s】(%s) 时检测到 Cookie 失效：%s" % (_script_name_for(filename), filename, entry["reason"]),
                    )
                    _push_log("微信提醒：%s" % _msg)
    finally:
        STATE["proc"] = None


def _do_task_kind(kind, payload):
    if kind == "refresh":
        _fetch_tasks()
        return
    if kind == "run":
        aid = payload.get("aid", "")
        task = next((item for item in STATE["tasks"]
                     if str(item.get("encryptAssignmentId") or "") == aid), None)
        if task is None:
            _push_log("任务已不在当前列表，请先刷新")
            return
        label = str(task.get("assignmentName") or "")
        _push_log("开始执行：%s" % label)
        _run_task(task)
        _push_log("执行结束：%s" % label)
        _fetch_tasks()
        return
    if kind == "all":
        targets = [item for item in STATE["tasks"]
                   if _describe(item)["supported"] and not task_done(item)]
        _push_log("准备执行 %d 个未完成的京豆任务" % len(targets))
        for index, task in enumerate(targets, 1):
            if STOP[0]:
                _push_log("已手动停止")
                break
            _push_log("[%d/%d] %s" % (index, len(targets),
                                     str(task.get("assignmentName") or "")))
            try:
                _run_task(task)
            except Exception as exc:
                _push_log("出错：%s" % exc)
            if index < len(targets) and not STOP[0]:
                time.sleep(6)
        _fetch_tasks()


def _kill_proc_tree(proc):
    """结束进程及其子进程树（Windows），避免签名桥等子进程残留。"""
    try:
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=12)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _watchdog():
    """脚本超过 STALL_LIMIT 秒无日志输出则判定卡死，强制结束以释放 busy 锁。"""
    while True:
        time.sleep(WATCHDOG_TICK)
        try:
            if not STATE["busy"] or STATE.get("proc") is None:
                continue
            proc = STATE["proc"]
            if proc.poll() is not None:
                continue
            last = STATE.get("last_log_at") or 0.0
            if not last:
                continue
            idle = time.time() - last
            if idle <= STALL_LIMIT:
                continue
            _push_log("【看门狗】脚本已 %.0f 秒无输出，判定卡死，强制结束" % idle)
            STOP[0] = True
            _kill_proc_tree(proc)
        except Exception as exc:
            _push_log("【看门狗】异常：%s" % exc)


def _worker(kind, payload):
    STOP[0] = False
    try:
        if kind == "script":
            _run_script(payload.get("file", ""), payload.get("gap", 6))
        else:
            profile = _ensure_accounts()[0]
            tee = _Tee(sys.__stdout__)
            try:
                with account_session(profile), redirect_stdout(tee):
                    _do_task_kind(kind, payload)
            finally:
                tee.flush()
    except Exception as exc:
        _push_log("失败：%s" % exc)
    finally:
        STATE["busy"] = False
        STATE["phase"] = ""
        STATE["current"] = ""
        STATE["proc"] = None


def _start(kind, payload=None):
    payload = payload or {}
    with BUSY_LOCK:
        if STATE["busy"]:
            return False
        STATE["busy"] = True
        STATE["phase"] = kind
        STATE["current"] = payload.get("label", "")
    threading.Thread(target=_worker, args=(kind, payload), daemon=True).start()
    return True


# ---------------------------------------------------------------- 路由
@app.route("/")
def index():
    return Response(PAGE, mimetype="text/html; charset=utf-8")


def _with_today(items, pin_records):
    out = []
    for item in items:
        rec = pin_records.get(item["file"]) or {}
        out.append({
            **item,
            "today_status": rec.get("status", ""),
            "today_category": rec.get("category", ""),
            "today_reason": rec.get("reason", ""),
        })
    return out


@app.route("/api/scripts")
def api_scripts():
    scripts = _scan_scripts()
    pin_records = daily_tracker.load_today(ROOT).get(_active_pin(), {})
    payload = {"scripts": _with_today(scripts, pin_records),
               "on_demand": _with_today(STATE["on_demand"] or [], pin_records),
               "busy": STATE["busy"], "current": STATE["current"], "role": "scripts",
               "has_run_all": os.path.isfile(os.path.join(ROOT, "jd_yjwc.py"))}
    return Response(json.dumps(payload, ensure_ascii=False), mimetype="application/json")


@app.route("/api/tasks")
def api_tasks():
    items = [_describe(task) for task in STATE["tasks"]]
    payload = {
        "account": STATE["profiles"][0].pt_pin if STATE["profiles"] else "",
        "busy": STATE["busy"],
        "phase": STATE["phase"],
        "current": STATE["current"],
        "fetched_at": STATE["fetched_at"],
        "tasks": items,
    }
    return Response(json.dumps(payload, ensure_ascii=False), mimetype="application/json")


@app.route("/api/logs")
def api_logs():
    try:
        since = int(request.args.get("since") or 0)
    except ValueError:
        since = 0
    payload = {
        "busy": STATE["busy"],
        "phase": STATE["phase"],
        "current": STATE["current"],
        "logs": _logs_since(since),
    }
    return Response(json.dumps(payload, ensure_ascii=False), mimetype="application/json")


@app.route("/api/script", methods=["POST"])
def api_script():
    data = request.get_json(silent=True) or {}
    filename = str(data.get("file") or "")
    gap = data.get("gap") or 6
    try:
        gap = max(int(gap), 1)
    except (TypeError, ValueError):
        gap = 6
    if not filename.endswith(".py"):
        return Response(json.dumps({"ok": False, "msg": "脚本名不对"}),
                        mimetype="application/json")
    started = _start("script", {"file": filename, "gap": gap, "label": filename})
    return Response(json.dumps({"ok": started}), mimetype="application/json")


@app.route("/api/refresh", methods=["POST"])
def api_refresh():
    return Response(json.dumps({"ok": _start("refresh")}), mimetype="application/json")


@app.route("/api/run", methods=["POST"])
def api_run():
    data = request.get_json(silent=True) or {}
    aid = str(data.get("aid") or "")
    if not aid:
        return Response(json.dumps({"ok": False, "msg": "缺少任务号"}),
                        mimetype="application/json")
    return Response(json.dumps({"ok": _start("run", {"aid": aid})}),
                    mimetype="application/json")


@app.route("/api/all", methods=["POST"])
def api_all():
    return Response(json.dumps({"ok": _start("all")}), mimetype="application/json")


@app.route("/api/stop", methods=["POST"])
def api_stop():
    STOP[0] = True
    proc = STATE["proc"]
    _push_log("收到停止请求")
    if proc is not None and proc.poll() is None:
        try:
            _kill_proc_tree(proc)
        except Exception as exc:
            _push_log("结束进程失败：%s" % exc)
    return Response(json.dumps({"ok": True}), mimetype="application/json")


def _normalize_cookie_input(raw):
    text = (raw or "").strip()
    if not text:
        return ""
    if text.lower().startswith("curl "):
        text = re.sub(r"\\\s*\r?\n\s*", " ", text)
        return " ".join(line.strip() for line in text.splitlines() if line.strip())
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return "&".join(lines)


def _save_env_vars(updates):
    env_path = os.path.join(ROOT, ".env")
    existing = []
    if os.path.isfile(env_path):
        with open(env_path, "r", encoding="utf-8", errors="ignore") as handle:
            existing = handle.read().splitlines()
    seen = set()
    out = []
    for line in existing:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in line:
            k = line.split("=", 1)[0].strip()
            if k in updates:
                out.append("%s=%s" % (k, updates[k]))
                seen.add(k)
                continue
        out.append(line)
    for k, v in updates.items():
        if k not in seen:
            out.append("%s=%s" % (k, v))
    with open(env_path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(out) + "\n")
    for k, v in updates.items():
        os.environ[k] = v
    if STATE["client"] is not None:
        try:
            STATE["client"].close()
        except Exception:
            pass
        STATE["client"] = None
    STATE["profiles"] = None


def _cookie_summary():
    jd_raw = os.environ.get("JD_COOKIE") or ""
    web_raw = os.environ.get("WEBJD_COOKIE") or ""
    jd_pins = list(dict.fromkeys(re.findall(r"pt_pin=([^;,\s&'\x22]+)", jd_raw)))
    web_pins = list(dict.fromkeys(re.findall(r"(?:^|[;\s&])(?:pin|_pst)=([^;,\s&'\x22]+)", web_raw)))
    cache_dir = os.path.join(ROOT, "cache", "accounts")
    cached = []
    if os.path.isdir(cache_dir):
        cached = sorted(fn[:-5] for fn in os.listdir(cache_dir) if fn.endswith(".json"))
    lan_ip = _detect_lan_ip()
    tok = _ensure_push_token()
    return {
        "has_jd": bool(jd_raw.strip()),
        "jd_pins": jd_pins,
        "has_web": bool(web_raw.strip()),
        "web_pins": web_pins,
        "cached_pins": cached,
        "lan_ip": lan_ip,
        "push_url": f"http://{lan_ip}:{PORT}/api/push_cookie?token={tok}&auto_run=1",
        "has_wechat": bool((os.environ.get("WECHAT_PUSH_TOKEN") or os.environ.get("PUSHPLUS_TOKEN") or os.environ.get("SERVERCHAN_KEY") or os.environ.get("WECOM_WEBHOOK") or "").strip()),
    }



def _detect_lan_ip():
    try:
        infos = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
        for info in infos:
            ip = info[4][0]
            if not (ip.startswith("127.") or ip.startswith("169.254.") or ip.startswith("198.18.")):
                return ip
    except Exception:
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("223.5.5.5", 80))
            ip = s.getsockname()[0]
            if not ip.startswith("198.18."):
                return ip
        finally:
            s.close()
    except Exception:
        pass
    return "127.0.0.1"


def _ensure_push_token():
    tok = (os.environ.get("PANEL_PUSH_TOKEN") or "").strip()
    if tok:
        return tok
    tok = secrets.token_hex(16)
    _save_env_vars({"PANEL_PUSH_TOKEN": tok})
    return tok


def _request_token(data=None):
    tok = (request.args.get("token") or request.headers.get("X-Push-Token") or "").strip()
    if not tok and isinstance(data, dict):
        tok = str(data.get("token") or "").strip()
    return tok


def _is_authorized(data=None, require_token=False):
    remote = request.remote_addr or ""
    if not require_token and remote in ("127.0.0.1", "::1"):
        return True
    expected = _ensure_push_token()
    got = _request_token(data)
    return bool(expected and got and hmac.compare_digest(got, expected))


def _extract_pt_pair(text):
    m_key = re.search(r"pt_key=([^;,\s&'\x22]+)", text or "")
    m_pin = re.search(r"pt_pin=([^;,\s&'\x22]+)", text or "")
    return (m_key.group(1) if m_key else ""), (m_pin.group(1) if m_pin else "")


def _current_pt_key_for(pin):
    jd_raw = os.environ.get("JD_COOKIE") or ""
    for chunk in re.split(r"[&\r\n]+", jd_raw):
        k, p = _extract_pt_pair(chunk)
        if p == pin and k:
            return k
    return ""


@app.before_request
def _guard_remote_requests():
    if request.path == "/api/push_cookie":
        return None
    if not _is_authorized(require_token=False):
        return Response(json.dumps({"ok": False, "msg": "仅限本机访问，或请携带 token"}, ensure_ascii=False),
                        status=403, mimetype="application/json")
    return None


@app.route("/api/push_cookie", methods=["POST"])
def api_push_cookie():
    data = request.get_json(silent=True)
    if not _is_authorized(data, require_token=True):
        return Response(json.dumps({"ok": False, "msg": "token 无效"}, ensure_ascii=False),
                        status=403, mimetype="application/json")
    raw_cookie = ""
    pt_key, pt_pin = "", ""
    auto_run_arg = request.args.get("auto_run")
    auto_run = False
    if isinstance(data, dict):
        raw_cookie = str(data.get("jd_cookie") or data.get("cookie") or "").strip()
        pt_key = str(data.get("pt_key") or "").strip()
        pt_pin = str(data.get("pt_pin") or "").strip()
        if "auto_run" in data:
            auto_run = str(data.get("auto_run")).lower() in ("1", "true", "yes", "on")
    else:
        raw_cookie = request.get_data(as_text=True).strip()
    if auto_run_arg is not None:
        auto_run = str(auto_run_arg).lower() in ("1", "true", "yes", "on")

    norm = _normalize_cookie_input(raw_cookie) if raw_cookie else ""
    if not (pt_key and pt_pin) and norm:
        k2, p2 = _extract_pt_pair(norm)
        pt_key = pt_key or k2
        pt_pin = pt_pin or p2

    if not pt_key or not pt_pin:
        return Response(json.dumps({"ok": False, "msg": "未提取到 pt_key 和 pt_pin"}, ensure_ascii=False),
                        status=400, mimetype="application/json")

    if _current_pt_key_for(pt_pin) == pt_key:
        return Response(json.dumps({
            "ok": True, "changed": False, "pin": pt_pin,
            "msg": "pt_key 未变化，已忽略重复推送",
        }, ensure_ascii=False), mimetype="application/json")

    cache_file = os.path.join(ROOT, "cache", "accounts", f"{pt_pin}.json")
    if norm and (norm.lower().startswith("curl ") or "User-Agent=" in norm):
        to_save = norm
    elif os.path.isfile(cache_file):
        to_save = f"pt_key={pt_key};pt_pin={pt_pin};"
    else:
        to_save = norm or f"pt_key={pt_key};pt_pin={pt_pin};"

    _save_env_vars({"JD_COOKIE": to_save})
    daily_tracker.clear_cookie_expired_failures(ROOT, pt_pin)
    try:
        profiles = ready_accounts(start_author=False)
        STATE["profiles"] = profiles
    except Exception as exc:
        _push_log("手机推送 Cookie 解析提示：%s" % exc)
    _push_log("收到手机自动推送的新 Cookie（账号：%s），已写入 .env" % pt_pin)

    started = False
    if auto_run and not STATE["busy"]:
        started = _start("script", {"file": "jd_yjwc.py", "gap": 6, "label": "jd_yjwc.py"})
        if started:
            _push_log("已自动触发「一键完成全部任务」（只跑今日未跑任务）")
    return Response(json.dumps({
        "ok": True, "changed": True, "pin": pt_pin, "auto_started": started,
        "msg": "新 Cookie 已更新" + ("并已自动开始一键完成" if started else ""),
    }, ensure_ascii=False), mimetype="application/json")


@app.route("/api/cookie", methods=["GET", "POST"])
def api_cookie():
    if request.method == "GET":
        return Response(json.dumps({"ok": True, **_cookie_summary()}, ensure_ascii=False),
                        mimetype="application/json")
    if STATE["busy"]:
        return Response(json.dumps({"ok": False, "msg": "有任务在跑，请先停止或等待结束"}, ensure_ascii=False),
                        mimetype="application/json")
    data = request.get_json(silent=True) or {}
    jd_val = _normalize_cookie_input(data.get("jd_cookie"))
    web_val = _normalize_cookie_input(data.get("webjd_cookie"))
    wx_val = str(data.get("wechat_token") or "").strip()
    updates = {}
    if jd_val:
        updates["JD_COOKIE"] = jd_val
    if web_val:
        updates["WEBJD_COOKIE"] = web_val
    if wx_val:
        updates["WECHAT_PUSH_TOKEN"] = wx_val
    if not updates:
        return Response(json.dumps({"ok": False, "msg": "请至少填写 Cookie 或微信提醒 Token"}, ensure_ascii=False),
                        mimetype="application/json")
    _save_env_vars(updates)
    if "JD_COOKIE" in updates:
        for _pin in _cookie_summary().get("jd_pins") or []:
            daily_tracker.clear_cookie_expired_failures(ROOT, _pin)
    pins = []
    warn = ""
    if "JD_COOKIE" in updates:
        try:
            profiles = ready_accounts(start_author=False)
            STATE["profiles"] = profiles
            pins = [p.pt_pin for p in profiles]
            if not pins:
                warn = "已写入 .env，但未识别出完整手机端账号（请确认含 pt_key/pt_pin 及设备字段或已有账号缓存）"
        except Exception as exc:
            warn = "已写入 .env，解析账号时提示：%s" % exc
    summary = _cookie_summary()
    if not pins:
        pins = summary["jd_pins"]
    updated_keys = "、".join(updates.keys())
    _push_log("已更新 %s 到 .env（账号：%s）" % (updated_keys, "、".join(pins) if pins else "已保存"))
    msg = warn or ("Cookie 已更新并生效（账号：%s）" % ("、".join(pins) if pins else "已保存"))
    return Response(json.dumps({"ok": True, "pins": pins, "msg": msg, "warn": bool(warn), **summary}, ensure_ascii=False),
                    mimetype="application/json")


@app.route("/api/test_wechat", methods=["POST"])
def api_test_wechat():
    data = request.get_json(silent=True) or {}
    tok = str(data.get("wechat_token") or "").strip()
    ok, msg = daily_tracker.send_wechat_alert(
        "JDOOK 微信提醒测试",
        "配置成功！以后当账号 Cookie 失效时，系统会立即停止后续任务并第一时间通过微信通知你。",
        token=tok,
    )
    return Response(json.dumps({"ok": ok, "msg": msg}, ensure_ascii=False), mimetype="application/json")


# ---------------------------------------------------------------- 页面
PAGE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>JDOOK · 手动面板</title>
<style>
  :root{
    --bg:#f5f6f8; --card:#fff; --line:#e4e6eb; --text:#1d2129; --sub:#6b7280;
    --blue:#2f6fed; --green:#0f9d58; --amber:#b7791f; --gray:#9aa0a6; --red:#d93025;
  }
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--text);
       font:14px/1.6 -apple-system,"Segoe UI","Microsoft YaHei",system-ui,sans-serif}
  header{background:var(--card);border-bottom:1px solid var(--line);padding:12px 20px;
         display:flex;align-items:center;gap:12px;flex-wrap:wrap;position:sticky;top:0;z-index:6}
  h1{font-size:16px;margin:0;font-weight:600}
  .acct{color:var(--sub);font-size:13px}
  .pill{padding:2px 9px;border-radius:999px;font-size:12px;border:1px solid var(--line);color:var(--sub)}
  .pill.on{background:#eaf5ee;color:var(--green);border-color:#bfe3cb}
  .pill.busy{background:#fff5e6;color:var(--amber);border-color:#f0d9b5}
  .spacer{flex:1}
  .gapwrap{color:var(--sub);font-size:13px;display:flex;align-items:center;gap:6px}
  .gapwrap input{width:52px;padding:4px 6px;border:1px solid var(--line);border-radius:6px;font:inherit;text-align:center}
  button{font:inherit;cursor:pointer;border-radius:7px;border:1px solid var(--line);
         background:#fff;color:var(--text);padding:5px 12px;transition:.15s}
  button:hover:not(:disabled){border-color:#c9cdd4;background:#fafbfc}
  button.primary{background:var(--blue);color:#fff;border-color:var(--blue)}
  button.primary:hover:not(:disabled){background:#255ed6}
  button.danger{color:var(--red);border-color:#f3c6c1}
  button:disabled{opacity:.45;cursor:not-allowed}
  nav{display:flex;gap:6px;padding:12px 20px 0}
  .tab{padding:6px 14px;border-radius:8px 8px 0 0;border:1px solid transparent;
       color:var(--sub);cursor:pointer;font-size:13.5px}
  .tab.active{background:var(--card);border-color:var(--line);border-bottom-color:var(--card);color:var(--text);font-weight:600}
  main{padding:0 20px 36px;display:grid;grid-template-columns:minmax(0,1.3fr) minmax(0,1fr);gap:16px;align-items:start}
  @media(max-width:1080px){main{grid-template-columns:1fr}}
  .card{background:var(--card);border:1px solid var(--line);border-radius:0 12px 12px 12px;overflow:hidden}
  .card.plain{border-radius:12px}
  .card h2{font-size:13px;font-weight:600;color:var(--sub);margin:0;padding:11px 16px;
           border-bottom:1px solid var(--line);display:flex;align-items:center;gap:10px}
  .card h2 input{flex:1;max-width:220px;padding:4px 9px;border:1px solid var(--line);
                 border-radius:6px;font:inherit;font-size:13px;font-weight:400}
  .ondemand{display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:10px 16px;
            border-bottom:1px solid var(--line);background:#fbfcfe}
  .od-label{font-size:12px;color:var(--sub);font-weight:600;white-space:nowrap}
  .od-btns{display:flex;gap:8px;flex-wrap:wrap}
  .ondemand button.active{border-color:var(--blue);color:var(--blue);background:#eef4ff}
  .list{max-height:min(70vh,660px);overflow:auto}
  .item{display:flex;align-items:center;gap:12px;padding:9px 16px;border-bottom:1px solid #f2f3f5;cursor:pointer}
  .item:hover{background:#fafbfc}
  .item.active{background:#eef4ff}
  .item.running{background:#d1fae5;border-left:4px solid #059669}
  .item.running .nm{color:#065f46;font-weight:700}
  .item.failed{background:#fee2e2;border-left:4px solid var(--red)}
  .item.failed .nm{color:#991b1b}
  .item .nm{font-weight:500;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .item .meta{color:var(--sub);font-size:12px;font-family:ui-monospace,Consolas,monospace;
              margin-left:auto;white-space:nowrap}
  .item button{opacity:.85}
  table{width:100%;border-collapse:collapse}
  th,td{padding:9px 12px;text-align:left;border-bottom:1px solid #f0f1f3;vertical-align:middle}
  th{font-size:12px;color:var(--sub);font-weight:500;background:#fbfbfc}
  tr:last-child td{border-bottom:none}
  tr.done td{color:#98a0ab}
  tr.done .nm{text-decoration:line-through}
  .nm{font-weight:500}
  .tag{display:inline-block;padding:1px 8px;border-radius:6px;font-size:12px;white-space:nowrap}
  .tag.bean{background:#eaf5ee;color:var(--green)}
  .tag.no{background:#f2f3f5;color:var(--gray)}
  .tag.warn{background:#fff5e6;color:var(--amber)}
  @keyframes jdPulse{0%,100%{opacity:1}50%{opacity:.55}}
  .tag.running{background:#059669;color:#fff;font-weight:700;animation:jdPulse 1.4s infinite}
  .tag.done_ok{background:#edf2ff;color:var(--blue)}
  .tag.fail{background:#fdecea;color:var(--red);font-weight:600}
  .prog{font-variant-numeric:tabular-nums;color:var(--sub);font-size:13px;white-space:nowrap}
  .prog b{color:var(--text)}
  #log{height:min(70vh,660px);overflow:auto;padding:12px 14px;background:#1e2126;color:#d7dae0;
       font:12.5px/1.7 ui-monospace,Consolas,"Courier New",monospace;white-space:pre-wrap;
       word-break:break-all;border-radius:0 0 12px 12px}
  #log .ln{display:block}
  #log .hint{color:#8b929c}
  #log .err{color:#ff9b8a}
  .empty{padding:26px 16px;color:var(--sub);text-align:center}
  .foot{padding:9px 16px;border-top:1px solid var(--line);color:var(--sub);font-size:12px;
        display:flex;gap:14px;align-items:center;flex-wrap:wrap}
  .count{color:var(--gray);font-size:12px;font-weight:400}
  .modal{position:fixed;inset:0;background:rgba(15,23,42,.42);display:flex;align-items:center;justify-content:center;padding:16px;z-index:20}
  .modal[hidden]{display:none}
  .modal-box{width:min(640px,100%);background:#fff;border-radius:12px;border:1px solid var(--line);padding:16px 18px;box-shadow:0 12px 32px rgba(0,0,0,.16)}
  .modal-box h3{margin:0 0 8px;font-size:15px}
  .modal-box .sub{font-size:12px;color:var(--sub);margin-bottom:10px}
  .modal-box label{display:block;font-size:12px;font-weight:600;color:var(--sub);margin:10px 0 4px}
  .modal-box textarea{width:100%;min-height:86px;padding:8px 10px;border:1px solid var(--line);border-radius:8px;font:12px/1.5 ui-monospace,Consolas,monospace;resize:vertical}
  .modal-msg{min-height:18px;font-size:12px;margin-top:8px;color:var(--green)}
  .modal-msg.err{color:var(--red)}
  .modal-acts{display:flex;gap:8px;justify-content:flex-end;margin-top:12px;flex-wrap:wrap}
</style>
</head>
<body>
<header>
  <h1>JDOOK · 手动面板</h1>
  <span class="acct" id="acct">—</span>
  <span class="pill" id="status">空闲</span>
  <span class="spacer"></span>
  <label class="gapwrap">请求间隔 <input id="gap" type="number" min="1" max="60" value="6"> 秒</label>
  <button id="btnCookie">更新 Cookie</button>
  <button id="btnRunAll" class="primary" title="按账号依次运行全部活动脚本（自动跳过今日已完成、统计类与禁用脚本）">一键完成全部任务</button>
  <button id="btnStop" class="danger" disabled>停止</button>
</header>

<nav>
  <div class="tab active" data-tab="scripts">全部脚本</div>
  <div class="tab" data-tab="tasks">领券中心 · 单任务</div>
</nav>

<main>
  <section class="card" id="paneScripts">
    <div class="ondemand" id="onDemandBar" hidden>
      <span class="od-label">按需工具（不参与一键完成）</span>
      <div class="od-btns" id="onDemandList"></div>
    </div>
    <h2>点名称直接运行 <span class="count" id="sCount"></span>
        <input id="q" placeholder="搜索脚本名称"></h2>
    <div class="list" id="scriptList"><div class="empty">加载中…</div></div>
    <div class="foot">
      <span>点一行即用子进程运行该脚本，等同命令行执行</span>
      <span id="tip"></span>
    </div>
  </section>

  <section class="card plain" id="paneTasks" hidden>
    <h2>领券中心任务 <span class="count" id="tMeta"></span>
        <span class="spacer"></span></h2>
    <div id="tableWrap"><div class="empty">点「刷新列表」拉取真实任务。</div></div>
    <div class="foot">
      <button id="btnRefresh">刷新列表</button>
      <button id="btnAll" class="primary">执行全部京豆任务</button>
      <label><input type="checkbox" id="onlyBean" checked> 只看京豆</label>
      <label><input type="checkbox" id="hideDone"> 隐藏已完成</label>
    </div>
  </section>

  <aside class="card plain">
    <h2>运行日志</h2>
    <div id="log"><span class="hint">等待操作…</span></div>
  </aside>
</main>

<div class="modal" id="cookieModal" hidden>
  <div class="modal-box">
    <h3>每日更新 Cookie</h3>
    <div class="sub" id="cookieInfo">加载当前账号状态…</div>
    <label for="inJdCookie">手机端 JD_COOKIE（支持粘贴整段 cURL，或每天新的 pt_key=...;pt_pin=...;；留空保持不变）</label>
    <textarea id="inJdCookie" placeholder="例如：pt_key=app_open...;pt_pin=jd_xxx; 或直接粘贴抓包复制的整段 curl ..."></textarea>
    <label for="inWebCookie">网页端 WEBJD_COOKIE（可选，仅网页签到中心用；留空保持不变）</label>
    <textarea id="inWebCookie" style="min-height:60px" placeholder="例如：包含 thor=...; pin=...; 的完整 Cookie 串"></textarea>
    <label for="inWechatToken">微信失效提醒 Token / Webhook（可选：支持 PushPlus Token / Server酱 SCT... / 企业微信机器人 Webhook）</label>
    <div style="display:flex;gap:8px;align-items:center">
      <input id="inWechatToken" placeholder="填 PushPlus Token、Server酱 SCT... 或企业微信 Webhook（留空保持不变）" style="flex:1;padding:6px 8px;border:1px solid var(--line);border-radius:6px;font:12px ui-monospace,Consolas,monospace">
      <button id="btnTestWechat" type="button">测试微信提醒</button>
    </div>
    <label for="pushUrlBox">手机自动推送地址（同一 Wi-Fi 下供 Quantumult X / Surge / Loon / 快捷指令自动同步）</label>
    <div style="display:flex;gap:8px;align-items:center">
      <input id="pushUrlBox" readonly style="flex:1;padding:6px 8px;border:1px solid var(--line);border-radius:6px;font:12px ui-monospace,Consolas,monospace;background:#f8fafc">
      <button id="btnCopyPush" type="button">复制地址</button>
    </div>
    <div class="modal-msg" id="cookieMsg"></div>
    <div class="modal-acts">
      <button id="btnCookieCancel">取消</button>
      <button id="btnCookieSave">仅保存</button>
      <button id="btnCookieRun" class="primary">保存并一键完成全部任务</button>
    </div>
  </div>
</div>
<script>
let SEQ=0, SCRIPTS=[], ON_DEMAND=[], TASKS=[], FETCHED=0, BUSY=false, TIMER=null, TAB="scripts", CUR="", POLL_N=0;
const $ = (id)=>document.getElementById(id);

function fmtTime(ts){
  if(!ts) return "";
  const d=new Date(ts*1000), p=(n)=>String(n).padStart(2,"0");
  return p(d.getHours())+":"+p(d.getMinutes())+":"+p(d.getSeconds());
}
function escapeHtml(s){
  return String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
}

function setStatus(){
  const el=$("status");
  if(BUSY){
    el.className="pill busy";
    el.textContent = CUR === "jd_yjwc.py" ? "运行中：一键完成全部任务" : (CUR ? ("运行中：" + CUR) : "运行中");
  }
  else { el.className="pill on"; el.textContent="空闲"; }
  $("btnCookie").disabled=BUSY;
  $("btnRunAll").disabled=BUSY;
  $("btnStop").disabled=!BUSY;
}

/* ---------- 脚本列表 ---------- */
function renderOnDemand(){
  const bar=$("onDemandBar"), box=$("onDemandList");
  if(!ON_DEMAND.length){ bar.hidden=true; box.innerHTML=""; return; }
  bar.hidden=false;
  box.innerHTML=ON_DEMAND.map(s=>{
    const active=CUR&&CUR===s.file;
    return '<button data-run="'+escapeHtml(s.file)+'" class="'+(active?"active":"")+'" title="'+escapeHtml(s.file)+'" '+(BUSY?"disabled":"")+'>'+escapeHtml(s.name)+'</button>';
  }).join("");
  box.querySelectorAll("button[data-run]").forEach(btn=>{
    btn.onclick=()=>runScript(btn.getAttribute("data-run"));
  });
}
function renderScripts(){
  const q=$("q").value.trim().toLowerCase();
  let rows=SCRIPTS.filter(s=>!q||s.name.toLowerCase().includes(q)||s.file.toLowerCase().includes(q));
  $("sCount").textContent = "共 " + SCRIPTS.length + " 个" + (q ? "，匹配 "+rows.length+" 个" : "");
  if(!rows.length){ $("scriptList").innerHTML='<div class="empty">没有匹配的脚本</div>'; return; }
  let html="";
  rows.forEach(s=>{
    const isRunning = (CUR && CUR===s.file) || s.today_status==="running";
    const isFailed = !isRunning && s.today_status==="fail";
    const rowCls = isRunning ? " running" : (isFailed ? " failed" : "");
    let badge="";
    if(isRunning) badge='<span class="tag running">● 运行中</span>';
    else if(isFailed) badge='<span class="tag fail" title="'+escapeHtml(s.today_reason||"")+'">今日失败 · '+escapeHtml(s.today_category||"系统/风控原因")+'</span>';
    else if(s.today_status==="ok") badge='<span class="tag done_ok">今日已完成</span>';
    html += '<div class="item'+rowCls+'" data-file="'+escapeHtml(s.file)+'">'
      + '<span class="nm">'+escapeHtml(s.name)+'</span>'
      + '<span class="meta">'+escapeHtml(s.sched||s.file)+'</span>'
      + badge
      + '<button data-run="'+escapeHtml(s.file)+'" '+(BUSY?"disabled":"")+'>运行</button>'
      + '</div>';
  });
  $("scriptList").innerHTML=html;
  $("scriptList").querySelectorAll("button[data-run]").forEach(btn=>{
    btn.onclick=(ev)=>{ ev.stopPropagation(); runScript(btn.getAttribute("data-run")); };
  });
  $("scriptList").querySelectorAll(".item[data-file]").forEach(row=>{
    row.onclick=()=>runScript(row.getAttribute("data-file"));
  });
}

async function runScript(file){
  if(BUSY){ $("tip").textContent="有任务在跑，等它结束"; return; }
  const gap=parseInt($("gap").value||"6",10)||6;
  const r=await fetch("/api/script",{method:"POST",headers:{"Content-Type":"application/json"},
                                     body:JSON.stringify({file:file,gap:gap})});
  const d=await r.json();
  if(!d.ok){ $("tip").textContent="有任务在跑，等它结束"; return; }
  $("tip").textContent="";
  CUR=file; BUSY=true; setStatus(); renderOnDemand(); renderScripts();
  startPoll();
}

/* ---------- 领券任务 ---------- */
function tagFor(t){
  if(t.supported && t.done) return '<span class="tag bean">已完成</span>';
  if(t.supported) return '<span class="tag bean">京豆任务</span>';
  if(t.bean) return '<span class="tag warn">京豆·不支持</span>';
  return '<span class="tag no">非京豆</span>';
}
function renderTasks(){
  const onlyBean=$("onlyBean").checked, hideDone=$("hideDone").checked;
  let rows=TASKS.slice();
  if(onlyBean) rows=rows.filter(t=>t.bean||t.supported);
  if(hideDone) rows=rows.filter(t=>!t.done);
  $("tMeta").textContent = TASKS.length?("共 "+TASKS.length+" 个 · 更新于 "+fmtTime(FETCHED)):"";
  if(!rows.length){
    $("tableWrap").innerHTML='<div class="empty">'+(TASKS.length?"当前筛选下没有任务":"点「刷新列表」拉取真实任务。")+'</div>';
    return;
  }
  let html='<table><thead><tr><th style="width:34px">#</th><th>任务</th><th style="width:80px">进度</th>'
    +'<th style="width:92px">奖励</th><th style="width:112px">状态</th><th style="width:82px"></th></tr></thead><tbody>';
  rows.forEach((t,i)=>{
    const can=t.supported && !t.done && t.can && !BUSY;
    const reward=t.bean?("京豆 +"+(t.bean_qty||0)):("优惠券 ×"+t.coupon);
    html+='<tr class="'+(t.done?"done":"")+'"><td class="prog">'+(i+1)+'</td>'
      +'<td class="nm">'+escapeHtml(t.name)+(t.widget?' <span class="tag warn">小组件</span>':'')+'</td>'
      +'<td class="prog"><b>'+t.cnt+'</b>/'+t.limit+'</td><td class="prog">'+reward+'</td>'
      +'<td>'+tagFor(t)+'</td>'
      +'<td><button data-aid="'+t.aid+'" '+(can?"":"disabled")+'>'+(t.done?"已领取":(t.can?"执行":"暂不可做"))+'</button></td></tr>';
  });
  $("tableWrap").innerHTML=html+'</tbody></table>';
  $("tableWrap").querySelectorAll("button[data-aid]").forEach(btn=>{
    btn.onclick=()=>runOne(btn.getAttribute("data-aid"));
  });
}

async function loadTasks(){
  const r=await fetch("/api/tasks"); const d=await r.json();
  TASKS=d.tasks||[]; FETCHED=d.fetched_at||0;
  if(d.account) $("acct").textContent="账号 "+d.account;
  BUSY=!!d.busy; CUR=d.current||"";
  if(!TAB||TAB==="tasks"){ renderTasks(); }
  setStatus(); renderOnDemand(); renderScripts();
}

async function runOne(aid){
  const r=await fetch("/api/run",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({aid:aid})});
  const d=await r.json();
  if(!d.ok){ return; }
  BUSY=true; setStatus(); renderTasks(); renderOnDemand(); renderScripts(); startPoll();
}

/* ---------- 日志 ---------- */
function startPoll(){
  if(!TIMER) TIMER=setInterval(poll,1200);
  poll();
}
async function poll(){
  let d;
  try{ const r=await fetch("/api/logs?since="+SEQ); d=await r.json(); }catch(e){ return; }
  if(d.logs&&d.logs.length){
    const box=$("log");
    if(SEQ===0) box.innerHTML="";
    const frag=document.createDocumentFragment();
    d.logs.forEach(item=>{
      SEQ=Math.max(SEQ,item.n);
      const line=document.createElement("span");
      line.className="ln"+(/失败|错误|Error|Traceback|退出码 [1-9]/.test(item.t)?" err":"");
      line.textContent=item.t;
      frag.appendChild(line);
    });
    box.appendChild(frag); box.scrollTop=box.scrollHeight;
  }
  const wasBusy=BUSY;
  BUSY=!!d.busy; CUR=d.current||"";
  if(wasBusy&&!BUSY){
    clearInterval(TIMER); TIMER=null;
    await reloadScripts();
    if(TAB==="tasks") await loadTasks();
  } else {
    setStatus();
    POLL_N++;
    if(BUSY && POLL_N % 2 === 0){ try{ await reloadScripts(); }catch(e){} }
  }
}

/* ---------- 交互 ---------- */
document.querySelectorAll(".tab").forEach(tab=>{
  tab.onclick=()=>{
    document.querySelectorAll(".tab").forEach(t=>t.classList.remove("active"));
    tab.classList.add("active");
    TAB=tab.getAttribute("data-tab");
    $("paneScripts").hidden = TAB!=="scripts";
    $("paneTasks").hidden = TAB!=="tasks";
    if(TAB==="tasks") loadTasks();
    if(TAB==="scripts"){ renderOnDemand(); renderScripts(); }
  };
});
$("q").oninput=renderScripts;
$("onlyBean").onchange=renderTasks;
$("hideDone").onchange=renderTasks;

async function openCookieModal(){
  $("cookieMsg").textContent=""; $("cookieMsg").className="modal-msg";
  $("inJdCookie").value=""; $("inWebCookie").value=""; $("inWechatToken").value="";
  $("cookieModal").hidden=false;
  const r=await fetch("/api/cookie"); const d=await r.json();
  const jdText = d.jd_pins && d.jd_pins.length ? d.jd_pins.join("、") : (d.has_jd ? "已配置" : "未配置");
  const webText = d.web_pins && d.web_pins.length ? d.web_pins.join("、") : (d.has_web ? "已配置" : "未配置");
  const cacheText = d.cached_pins && d.cached_pins.length ? d.cached_pins.join("、") : "无";
  const wxText = d.has_wechat ? "已配置" : "未配置";
  $("cookieInfo").textContent = "JD_COOKIE：" + jdText + " ｜ WEBJD_COOKIE：" + webText + " ｜ 微信提醒：" + wxText;
  if(d.push_url) $("pushUrlBox").value = d.push_url;
  if(d.jd_pins && d.jd_pins.length) $("acct").textContent="账号 " + d.jd_pins.join("、");
}
async function saveCookie(andRunAll){
  const jd=$("inJdCookie").value.trim(), web=$("inWebCookie").value.trim(), wx=$("inWechatToken").value.trim();
  if(!jd && !web && !wx){
    $("cookieMsg").className="modal-msg err";
    $("cookieMsg").textContent="请至少填写 Cookie 或微信提醒 Token";
    return;
  }
  $("btnCookieSave").disabled=true; $("btnCookieRun").disabled=true;
  try{
    const r=await fetch("/api/cookie",{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({jd_cookie:jd, webjd_cookie:web, wechat_token:wx})});
    const d=await r.json();
    if(!d.ok){
      $("cookieMsg").className="modal-msg err";
      $("cookieMsg").textContent=d.msg||"保存失败";
      return;
    }
    if(d.pins && d.pins.length) $("acct").textContent="账号 " + d.pins.join("、");
    $("cookieMsg").className=d.warn ? "modal-msg err" : "modal-msg";
    $("cookieMsg").textContent=d.msg||"已保存";
    if(andRunAll){
      $("cookieModal").hidden=true;
      await runScript("jd_yjwc.py");
    } else {
      setTimeout(()=>{ $("cookieModal").hidden=true; }, 650);
    }
  } finally {
    $("btnCookieSave").disabled=false; $("btnCookieRun").disabled=false;
  }
}
$("btnCookie").onclick=openCookieModal;
$("btnTestWechat").onclick=async()=>{
  const wx=$("inWechatToken").value.trim();
  $("cookieMsg").className="modal-msg"; $("cookieMsg").textContent="正在发送测试提醒…";
  const r=await fetch("/api/test_wechat",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({wechat_token:wx})});
  const d=await r.json();
  $("cookieMsg").className=d.ok?"modal-msg":"modal-msg err";
  $("cookieMsg").textContent=d.msg||(d.ok?"已发送":"发送失败");
};
$("btnCopyPush").onclick=async()=>{
  const v=$("pushUrlBox").value;
  if(!v) return;
  try{ await navigator.clipboard.writeText(v); $("cookieMsg").className="modal-msg"; $("cookieMsg").textContent="已复制手机推送地址"; }
  catch(e){ $("pushUrlBox").select(); document.execCommand("copy"); $("cookieMsg").className="modal-msg"; $("cookieMsg").textContent="已复制手机推送地址"; }
};
$("btnCookieCancel").onclick=()=>{ $("cookieModal").hidden=true; };
$("cookieModal").onclick=(ev)=>{ if(ev.target===$("cookieModal")) $("cookieModal").hidden=true; };
$("btnCookieSave").onclick=()=>saveCookie(false);
$("btnCookieRun").onclick=()=>saveCookie(true);

$("btnRunAll").onclick=()=>runScript("jd_yjwc.py");
$("btnStop").onclick=()=>fetch("/api/stop",{method:"POST"});
$("btnRefresh").onclick=async()=>{
  const r=await fetch("/api/refresh",{method:"POST"}); const d=await r.json();
  if(!d.ok){ return; }
  BUSY=true; setStatus(); startPoll();
};
$("btnAll").onclick=async()=>{
  const r=await fetch("/api/all",{method:"POST"}); const d=await r.json();
  if(!d.ok){ return; }
  BUSY=true; setStatus(); renderTasks(); startPoll();
};

async function reloadScripts(){
  const r=await fetch("/api/scripts"); const d=await r.json();
  SCRIPTS=d.scripts||[]; ON_DEMAND=d.on_demand||[]; BUSY=!!d.busy; CUR=d.current||"";
  if(d.has_run_all === false) $("btnRunAll").hidden = true;
  renderOnDemand(); renderScripts(); setStatus();
}
(async function init(){
  await reloadScripts();
  try{ const cr=await fetch("/api/cookie"); const cd=await cr.json(); if(cd.jd_pins&&cd.jd_pins.length) $("acct").textContent="账号 "+cd.jd_pins.join("、"); }catch(e){}
  if(BUSY) startPoll();
})();
setInterval(()=>{ if(!BUSY) return; poll(); },1500);
</script>
</body>
</html>
"""


def main():
    atexit.register(lambda: STATE["client"] and STATE["client"].close())
    threading.Thread(target=_watchdog, daemon=True).start()
    _push_log("面板已启动：http://127.0.0.1:%d" % PORT)
    _push_log("脚本页点一行即可运行；领券中心页可逐个任务点执行")
    url = "http://127.0.0.1:%d" % PORT
    if "--no-open" not in sys.argv:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    _ensure_push_token()
    _push_log("手机局域网推送地址：http://%s:%d/api/push_cookie?token=***&auto_run=1" % (_detect_lan_ip(), PORT))
    app.run(host=HOST, port=PORT, debug=False, use_reloader=False, threaded=True)


if __name__ == "__main__":
    main()
