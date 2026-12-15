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
import json
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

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
def _scan_scripts():
    if STATE["scripts"] is not None:
        return STATE["scripts"]
    items = []
    for filename in sorted(os.listdir(ROOT)):
        if not (filename.startswith("jd_") and filename.endswith(".py")):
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
        items.append({
            "file": filename,
            "name": name or filename[:-3],
            "sched": sched,
            "version": version,
        })
    items.sort(key=lambda item: item["name"])
    STATE["scripts"] = items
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
        supported, reason = False, "奖励不是京豆"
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
    _push_log("任务列表已更新：共 %d 个，其中京豆任务 %d 个" % (len(tasks), count))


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
        _push_log("跳过「%s」：奖励不是京豆" % name)
        return
    widget_id = str((STATE["ext"] or {}).get("widgetsTaskId") or "")
    if aid == widget_id:
        client.direct(target, "添加", True)
    elif as_int(target.get("assignmentType")) == TYPE_BROWSE:
        client.browse(target)
    else:
        _push_log("跳过「%s」：类型 %s 暂不支持" % (name, as_int(target.get("assignmentType"))))


# ---------------------------------------------------------------- 执行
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
    _push_log("启动脚本：%s（间隔 %s 秒）" % (filename, gap))
    proc = subprocess.Popen(
        cmd, cwd=ROOT, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
    )
    STATE["proc"] = proc
    try:
        for line in proc.stdout:
            _push_log(line.rstrip())
            if STOP[0]:
                _push_log("收到停止请求，正在结束进程……")
                proc.terminate()
                break
        code = proc.wait()
        _push_log("—— 脚本结束，退出码 %s ——" % code)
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


@app.route("/api/scripts")
def api_scripts():
    payload = {"scripts": _scan_scripts(), "busy": STATE["busy"],
               "current": STATE["current"], "role": "scripts"}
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
  .list{max-height:min(70vh,660px);overflow:auto}
  .item{display:flex;align-items:center;gap:12px;padding:9px 16px;border-bottom:1px solid #f2f3f5;cursor:pointer}
  .item:hover{background:#fafbfc}
  .item.active{background:#eef4ff}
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
</style>
</head>
<body>
<header>
  <h1>JDOOK · 手动面板</h1>
  <span class="acct" id="acct">—</span>
  <span class="pill" id="status">空闲</span>
  <span class="spacer"></span>
  <label class="gapwrap">请求间隔 <input id="gap" type="number" min="1" max="60" value="6"> 秒</label>
  <button id="btnStop" class="danger" disabled>停止</button>
</header>

<nav>
  <div class="tab active" data-tab="scripts">全部脚本</div>
  <div class="tab" data-tab="tasks">领券中心 · 单任务</div>
</nav>

<main>
  <section class="card" id="paneScripts">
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

<script>
let SEQ=0, SCRIPTS=[], TASKS=[], FETCHED=0, BUSY=false, TIMER=null, TAB="scripts", CUR="";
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
  if(BUSY){ el.className="pill busy"; el.textContent = CUR ? ("运行中：" + CUR) : "运行中"; }
  else { el.className="pill on"; el.textContent="空闲"; }
  $("btnStop").disabled=!BUSY;
}

/* ---------- 脚本列表 ---------- */
function renderScripts(){
  const q=$("q").value.trim().toLowerCase();
  let rows=SCRIPTS.filter(s=>!q||s.name.toLowerCase().includes(q)||s.file.toLowerCase().includes(q));
  $("sCount").textContent = "共 " + SCRIPTS.length + " 个" + (q ? "，匹配 "+rows.length+" 个" : "");
  if(!rows.length){ $("scriptList").innerHTML='<div class="empty">没有匹配的脚本</div>'; return; }
  let html="";
  rows.forEach(s=>{
    const active = CUR && CUR===s.file;
    html += '<div class="item'+(active?" active":"")+'" data-file="'+escapeHtml(s.file)+'">'
      + '<span class="nm">'+escapeHtml(s.name)+'</span>'
      + '<span class="meta">'+escapeHtml(s.sched||s.file)+'</span>'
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
  CUR=file; BUSY=true; setStatus(); renderScripts();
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
  setStatus(); renderScripts();
}

async function runOne(aid){
  const r=await fetch("/api/run",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({aid:aid})});
  const d=await r.json();
  if(!d.ok){ return; }
  BUSY=true; setStatus(); renderTasks(); renderScripts(); startPoll();
}

/* ---------- 日志 ---------- */
function startPoll(){
  if(!TIMER) TIMER=setInterval(poll,1200);
  poll();
}
async function poll(){
  const r=await fetch("/api/logs?since="+SEQ); const d=await r.json();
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
    setStatus(); renderScripts();
    if(TAB==="tasks") await loadTasks();
  } else { setStatus(); }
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
    if(TAB==="scripts") renderScripts();
  };
});
$("q").oninput=renderScripts;
$("onlyBean").onchange=renderTasks;
$("hideDone").onchange=renderTasks;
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

(async function init(){
  const r=await fetch("/api/scripts"); const d=await r.json();
  SCRIPTS=d.scripts||[]; BUSY=!!d.busy; CUR=d.current||"";
  renderScripts(); setStatus();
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
    app.run(host="127.0.0.1", port=PORT, debug=False, use_reloader=False, threaded=True)


if __name__ == "__main__":
    main()
