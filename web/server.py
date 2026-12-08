#!/usr/bin/env python3
"""PrintForge web UI: run jobs, watch the agents live, write requests with images
and 3D files, review/approve/revise, and edit config/*.md - from a browser.

  pf web [--port 8765] [--host 127.0.0.1] [--no-open] [--mock]

Standard library only (plus pyyaml, already required). Every action that changes a
job runs the same `pf.py` command you would type, as a child process whose output
goes to jobs/<id>/web-run.log, so the CLI and the web UI never disagree.

--mock   children use tests/mock_herdr.py (no herdr, no tokens): for trying the UI.

Security: binds to 127.0.0.1 only by default and has no login. Requests must carry
the right Host header (blocks DNS rebinding) and every POST needs the header
`X-PrintForge: 1` (a web page on another site cannot send it without a CORS
preflight, which this server never approves).
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import mimetypes
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
import uuid
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "herdr"), str(ROOT / "tools")]
import yaml  # noqa: E402

import conductor  # noqa: E402
import pf  # noqa: E402
import pflib  # noqa: E402

STATIC = Path(__file__).resolve().parent / "static"
JOBS = ROOT / "jobs"
STATE = ROOT / "results" / "web"          # git-ignored: uploads, task logs, config backups, settings
UPLOADS = STATE / "uploads"
TASKS = STATE / "tasks"
BACKUPS = STATE / "config-backups"
SETTINGS = STATE / "settings.json"
CONFIGS = {n: ROOT / "config" / f"{n}.md" for n in ("models", "printer", "filaments")}
PHASES = ["council", "judge", "build", "review", "finalize", "summary", "metrics", "retro"]
AREAS = {"jobs": JOBS, "knowledge": ROOT / "knowledge", "config": ROOT / "config", "skills": ROOT / "skills"}
MAX_UPLOAD = 500 * 1024 * 1024
SAFE_KEYS = {"enter", "escape", "esc", "tab", "up", "down", "left", "right", "space", "backspace",
             "y", "n", "1", "2", "3", "4", "5", "6", "7", "8", "9", "ctrl+c"}
MOCK = False


class ApiError(Exception):
    def __init__(self, status, msg):
        super().__init__(msg)
        self.status, self.msg = status, msg


# =========================================================================== small helpers
def read(p: Path, default=""):
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return default


def tail(p: Path, nbytes=8192):
    try:
        with open(p, "rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - nbytes))
            return fh.read().decode("utf-8", "replace")
    except OSError:
        return ""


def load_json(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def inside(base: Path, rel: str) -> Path:
    """base/rel, refusing anything that escapes base (.., absolute paths, drive letters)."""
    p = (base / rel).resolve()
    if p != base.resolve() and base.resolve() not in p.parents:
        raise ApiError(403, "path outside the allowed folder")
    return p


def safe_name(name: str) -> str:
    name = Path(name.replace("\\", "/")).name
    name = re.sub(r"[^\w.\-() ]+", "_", name).strip(" .") or "file"
    return name[-120:]


def pid_alive(pid: int) -> bool:
    if not pid:
        return False
    if os.name == "nt":   # os.kill(pid, 0) would send CTRL_C_EVENT on Windows
        import ctypes
        from ctypes import wintypes
        k = ctypes.windll.kernel32
        k.OpenProcess.restype = wintypes.HANDLE
        h = k.OpenProcess(0x1000, False, int(pid))   # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = wintypes.DWORD()
        ok = k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return bool(ok) and code.value == 259      # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def kill_tree(pid: int):
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    else:
        with contextlib.suppress(OSError):
            os.killpg(pid, signal.SIGTERM)


def settings() -> dict:
    s = {"notify_url": "", "slice": True, "pane_shell": ""}
    s.update(load_json(SETTINGS) or {})
    return s


def child_env() -> dict:
    env = os.environ.copy()
    s = settings()
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    if s.get("notify_url"):
        env["PF_NOTIFY_URL"] = s["notify_url"]
    if not s.get("slice", True):
        env["PF_SLICE"] = "0"
    if s.get("pane_shell"):
        env["PF_PANE_SHELL"] = s["pane_shell"]
    return env


# =========================================================================== processes
class Procs:
    """Child processes started from the web UI. A job's process is also recorded in
    jobs/<id>/.web-run.json so a restarted server still sees (and can stop) it."""

    def __init__(self):
        self.lock = threading.Lock()
        self.items: dict[str, dict] = {}

    def spawn(self, key, args, log_path: Path, job_dir: Path | None = None, label=""):
        with self.lock:
            if self.alive(key):
                raise ApiError(409, "already running")
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(f"\n=== {datetime.now():%Y-%m-%d %H:%M:%S}  pf {' '.join(args)}  (from the web UI) ===\n")
            fh = open(log_path, "ab")
            kw = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt"
                  else {"start_new_session": True})   # Ctrl+C on the server does not stop jobs
            try:
                p = subprocess.Popen([sys.executable, "-u", str(ROOT / "pf.py"), *args], cwd=ROOT, stdout=fh,
                                     stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=child_env(), **kw)
            finally:
                fh.close()
            item = {"key": key, "pid": p.pid, "proc": p, "args": args, "label": label or args[0],
                    "log": str(log_path), "started": time.time(), "exit": None, "job": job_dir.name if job_dir else None}
            self.items[key] = item
            if job_dir:
                (job_dir / ".web-run.json").write_text(json.dumps({"pid": p.pid, "args": args, "started": item["started"]}),
                                                       encoding="utf-8")
            threading.Thread(target=self._reap, args=(item, job_dir), daemon=True).start()
            return item

    def _reap(self, item, job_dir):
        code = item["proc"].wait()
        item["exit"] = code
        with open(item["log"], "a", encoding="utf-8") as fh:
            fh.write(f"=== exited with code {code} at {datetime.now():%H:%M:%S} ===\n")
        if job_dir:
            (job_dir / ".web-run.json").unlink(missing_ok=True)

    def alive(self, key) -> bool:
        it = self.items.get(key)
        if it:
            return it["proc"].poll() is None
        if key.startswith("job:"):   # started by an earlier server run
            rec = load_json(JOBS / key[4:] / ".web-run.json")
            if rec and pid_alive(rec.get("pid", 0)):
                return True
        return False

    def info(self, key):
        it = self.items.get(key)
        if it:
            return {"alive": it["proc"].poll() is None, "pid": it["pid"], "args": it["args"], "exit": it["exit"],
                    "started": it["started"]}
        if key.startswith("job:"):
            rec = load_json(JOBS / key[4:] / ".web-run.json")
            if rec and pid_alive(rec.get("pid", 0)):
                return {"alive": True, "pid": rec["pid"], "args": rec.get("args"), "exit": None,
                        "started": rec.get("started")}
        return None

    def stop(self, key) -> bool:
        info = self.info(key)
        if not info or not info["alive"]:
            return False
        kill_tree(info["pid"])
        return True


PROCS = Procs()


# =========================================================================== herdr
_herdr_cache = {"t": 0.0, "val": None}
_herdr_lock = threading.Lock()


def herdr_status(refresh=False):
    with _herdr_lock:
        if refresh or time.time() - _herdr_cache["t"] > 20 or _herdr_cache["val"] is None:
            try:
                ok, how = conductor.herdr_reachable()
            except Exception as e:  # noqa: BLE001
                ok, how = False, str(e)
            hint = ""
            if not ok:
                hint = ("The herdr server is not running: open a terminal and run `herdr`."
                        if "server_not_running" in how else "Start herdr (`herdr` in a terminal).")
            _herdr_cache.update(t=time.time(), val={"ok": ok, "how": how, "hint": hint, "mock": MOCK})
        return _herdr_cache["val"]


def herdr():
    try:
        return conductor.Herdr(60_000)
    except SystemExit as e:
        raise ApiError(503, str(e))


_screen_cache: dict = {}
POOL = ThreadPoolExecutor(8)


def agent_live(name, lines):
    key = (name, lines)
    hit = _screen_cache.get(key)
    if hit and time.time() - hit[0] < 1.5:
        return hit[1]
    h = herdr()
    state = h.agent_state(name)
    screen = h.agent_read(name, lines) if state != "missing" else ""
    val = {"state": state, "screen": screen}
    _screen_cache[key] = (time.time(), val)
    return val


# =========================================================================== jobs
def job_dir(job_id: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9._-]+", job_id or ""):
        raise ApiError(404, "no such job")
    d = JOBS / job_id
    if not (d / "request.md").exists():
        raise ApiError(404, f"no such job: {job_id}")
    return d


def classify(status: str) -> str:
    s = status.strip()
    for prefix, state in (("running", "running"), ("waiting: questions", "questions"), ("waiting: review", "review"),
                          ("waiting", "waiting"), ("done: QA PASS", "done"), ("done", "done-fail"),
                          ("FAILED", "failed"), ("stopped", "stopped")):
        if s.startswith(prefix):
            return state
    return "new" if not s else "unknown"


def job_agents(d: Path):
    """Agents of the job's current herdr workspace (agents.txt is appended on every run)."""
    ws = read(d / ".workspace").strip()
    agents: dict[str, dict] = {}
    for line in read(d / "agents.txt").splitlines():
        parts = line.split()
        if len(parts) >= 3:
            agents.pop(parts[0], None)
            agents[parts[0]] = {"name": parts[0], "kind": parts[1], "pane": parts[2],
                                "blocked_file": (d / "work" / f"{parts[0]}.blocked.txt").exists()}
    allv = list(agents.values())
    cur = [a for a in allv if ws and a["pane"].startswith(ws + ":")]
    return cur or allv


def last_activity(d: Path) -> float:
    t = 0.0
    for f in d.rglob("*"):
        with contextlib.suppress(OSError):
            if f.is_file():
                t = max(t, f.stat().st_mtime)
    return t


def job_summary(d: Path) -> dict:
    status = read(d / "STATUS").strip()
    state = classify(status)
    proc = PROCS.info(f"job:{d.name}")
    alive = bool(proc and proc["alive"])
    if alive:
        state = "running"
    log_tail = tail(d / "conductor.log", 12000)
    last_line = next((l for l in reversed(log_tail.splitlines()) if l.strip()), "")
    attention = ""
    if state == "running":
        w, a = log_tail.rfind("is waiting for input"), log_tail.rfind("dialog answered")
        if w > a:
            m = re.search(r"agent (\S+) is waiting for input", log_tail[w - 200:w + 30])
            attention = f"agent {m.group(1) if m else ''} is waiting for input (permission or question)"
    stale = False
    act = None
    if state == "running" and not alive:
        act = last_activity(d)
        timeout_s = int(pflib.models_cfg().get("roles", {}).get("prompt_timeout_ms", 1_800_000)) / 1000
        stale = time.time() - act > timeout_s + 600
    phases = read(d / ".state").split()
    try:
        created = datetime.strptime(d.name[:15], "%Y%m%d-%H%M%S").isoformat()
    except ValueError:
        created = None
    return {"id": d.name, "name": d.name[16:] or d.name, "created": created, "status": status, "state": state,
            "phases": [p for p in PHASES if p in phases], "proc": proc, "web_running": alive,
            "external": state == "running" and not alive, "stale": stale, "attention": attention,
            "last_log": last_line, "preview": (d / "out" / "preview.png").exists(),
            "updated": max([(d / n).stat().st_mtime for n in ("STATUS", "conductor.log", "request.md")
                            if (d / n).exists()] or [0])}


def list_jobs():
    if not JOBS.exists():
        return []
    ds = [p for p in JOBS.iterdir() if p.is_dir() and (p / "request.md").exists()]
    return [job_summary(d) for d in sorted(ds, key=lambda p: p.name, reverse=True)]


def rounds(d: Path):
    rdir = d / "review"
    out = []
    for p in rdir.glob("round-*.md") if rdir.exists() else []:
        n = p.stem.split("-")[1]
        if not n.isdigit():
            continue
        text = read(p)
        imgs = sorted(f"review/round-{n}/{f.name}" for f in (rdir / f"round-{n}").glob("*")) \
            if (rdir / f"round-{n}").is_dir() else []
        done = rdir / f"round-{n}.done"
        out.append({"n": int(n), "mode": "replan" if "mode: replan" in text.splitlines()[:4] else "revise",
                    "text": "\n".join(text.splitlines()[2:]).strip(), "images": imgs,
                    "done": read(done).strip() if done.exists() else None})
    return sorted(out, key=lambda r: r["n"])


def qa_verdicts(d: Path):
    out = []
    for p in (d / "qa").glob("iter-*.md"):
        n = p.stem.split("-")[1]
        if not n.isdigit():
            continue
        head = read(p).splitlines()[:8]
        verdict = next((l.split(":", 1)[1].strip() for l in head if l.upper().startswith("VERDICT")), "")
        scores = {m.group(1): m.group(2) for l in head
                  if (m := re.match(r"^\s*(\w[\w ]*?)\s*\(1-10\)\s*:\s*(\d+)", l))}
        out.append({"n": int(n), "path": f"qa/{p.name}", "verdict": verdict, "scores": scores,
                    "blind": next((l.split(":", 1)[1].strip() for l in head if l.startswith("Blind look")), "")})
    return sorted(out, key=lambda r: r["n"])


def job_detail(d: Path):
    s = job_summary(d)
    files = []
    for f in sorted(d.rglob("*")):
        if f.is_file():
            rel = f.relative_to(d).as_posix()
            if rel.startswith(".") or "/." in rel:
                continue
            st = f.stat()
            files.append({"path": rel, "size": st.st_size, "mtime": st.st_mtime})
    s.update({
        "request": read(d / "request.md"),
        "plan": load_json(d / "plan.json"),
        "report": load_json(d / "out" / "report.json"),
        "questions": read(d / "QUESTIONS.md") if (d / "QUESTIONS.md").exists() else "",
        "review_md": read(d / "REVIEW.md") if (d / "REVIEW.md").exists() else "",
        "approved": (d / "review" / "APPROVED").exists(),
        "rounds": rounds(d),
        "qa": qa_verdicts(d),
        "agents": job_agents(d),
        "files": files,
        "has_console": (d / "web-run.log").exists(),
    })
    return s


def request_template(d: Path):
    """The options, description and input files of a job, to start a new one like it."""
    text = read(d / "request.md")
    opts = {k: "" for k in ("size", "colors", "material", "review")}
    for line in text.splitlines():
        m = re.match(r"^(size|colors|material|review):\s*(.*)$", line)
        if m:
            opts[m.group(1)] = m.group(2).strip()
    desc = re.search(r"## Description\s*\n(.*?)(?=\n## |\Z)", text, re.S)
    desc = desc.group(1).strip() if desc else ""
    if desc.startswith("(none"):
        desc = ""
    files = []
    sect = re.search(r"## Input files\s*\n(.*?)(?=\n## |\Z)", text, re.S)
    for line in (sect.group(1) if sect else "").splitlines():
        m = re.match(r"^- (input/[^\s].*?)(?: - (.*))?$", line.strip())
        if m and (d / m.group(1)).exists():
            files.append({"job": d.name, "path": m.group(1), "note": (m.group(2) or "").strip(),
                          "name": Path(m.group(1)).name})
    return {"desc": desc, **opts, "files": files}


def resolve_inputs(items):
    """Web file entries -> local paths: {"upload": token} or {"job": id, "path": "input/x"}."""
    paths, notes = [], {}
    for it in items or []:
        if it.get("upload"):
            tok = it["upload"]
            if not re.fullmatch(r"[0-9a-f]{32}/[^/\\]+", tok):
                raise ApiError(400, "bad upload token")
            p = UPLOADS / tok
        elif it.get("job"):
            p = inside(job_dir(it["job"]), it.get("path", ""))
        else:
            continue
        if not p.is_file():
            raise ApiError(400, f"uploaded file is gone: {p.name} (add it again)")
        paths.append(p)
        if (it.get("note") or "").strip():
            notes[p.name] = it["note"].strip()
    return paths, notes


def require_not_running(d: Path, force=False):
    if PROCS.alive(f"job:{d.name}"):
        raise ApiError(409, "this job is already running from the web UI")
    if not force and read(d / "STATUS").startswith("running"):
        raise ApiError(409, "STATUS says this job is running (maybe in a herdr pane). If its conductor "
                            "really stopped, use Stop/Mark stopped first, or confirm to resume anyway.")


def require_herdr():
    st = herdr_status(refresh=True)
    if not st["ok"]:
        raise ApiError(503, f"herdr is not reachable: {st['how']}. {st['hint']}")


def spawn_job(d: Path, args, label):
    return PROCS.spawn(f"job:{d.name}", args, d / "web-run.log", d, label)


# =========================================================================== config (markdown + YAML block)
BLOCK_RE = re.compile(r"(```yaml[ \t]*\r?\n)(.*?)(```)", re.S)
KEY_RE = re.compile(r"^(\s*)([A-Za-z0-9_][A-Za-z0-9_.\-]*)\s*:(?:[ \t]+(.*))?$")
PLAIN_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./()+\-]*")


def split_comment(s: str):
    """'value  # comment' -> ('value', '# comment'), aware of quotes ("#FFFFFF")."""
    q, prev, i = None, " ", 0
    while i < len(s):
        c = s[i]
        if q:
            if c == "\\" and q == '"':
                i += 2
                continue
            if c == q:
                q = None
        elif c in "\"'" and prev in " \t[{,:":
            q = c
        elif c == "#" and prev in " \t":
            return s[:i].rstrip(), s[i:]
        prev = c
        i += 1
    return s.rstrip(), ""


def lookup(data, path):
    cur = data
    for k in path:
        if not isinstance(cur, dict) or k not in cur:
            return KeyError
        cur = cur[k]
    return cur


def scan_block(block: str):
    """Every `key: value` line of a YAML block with its path, inline comment and the
    comment lines just above it. Only lines whose value parses to the same thing as
    the whole block at that path are returned (so editing the line is safe)."""
    data = yaml.safe_load(block) or {}
    lines = block.split("\n")
    stack: list[tuple[int, str]] = []
    out, doc = [], []
    for i, line in enumerate(lines):
        s = line.strip()
        if not s:
            doc = []
            continue
        if s.startswith("#"):
            doc.append(s.lstrip("#").strip())
            continue
        m = KEY_RE.match(line)
        if s.startswith("-") or not m:
            doc = []
            continue
        indent, key = len(m.group(1)), m.group(2)
        while stack and stack[-1][0] >= indent:
            stack.pop()
        value, comment = split_comment(m.group(3) or "")
        path = [k for _, k in stack] + [key]
        if not value:
            stack.append((indent, key))
        else:
            try:
                parsed = yaml.safe_load(value)
            except yaml.YAMLError:
                parsed = KeyError
            full = lookup(data, path)
            if full is not KeyError and parsed == full:
                editable = not isinstance(full, dict) and not (
                    isinstance(full, list) and any(isinstance(x, (dict, list)) for x in full))
                out.append({"path": path, "line": i, "value": full, "text": value, "comment_raw": comment,
                            "comment": comment.lstrip("#").strip(), "doc": doc, "editable": editable})
        doc = []
    return lines, out, data


def yaml_value(v, quote=False):
    if isinstance(v, bool):
        return "true" if v else "false"
    if v is None:
        return "null"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        if not quote and PLAIN_RE.fullmatch(v) and yaml.safe_load(v) == v:
            return v
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, list):
        return "[" + ", ".join(yaml_value(x, quote) for x in v) + "]"
    raise ApiError(400, "only single values and lists can be set here; use the raw YAML editor")


def coerce(old, new):
    bad = ApiError(400, f"expected {type(old).__name__}, got {type(new).__name__}")
    if isinstance(old, bool):
        if not isinstance(new, bool):
            raise bad
    elif isinstance(old, (int, float)):
        if isinstance(new, bool) or not isinstance(new, (int, float)):
            raise bad
        if isinstance(old, int) and isinstance(new, float) and new.is_integer():
            new = int(new)
    elif isinstance(old, list):
        if not isinstance(new, list):
            raise bad
    elif isinstance(old, str):
        if isinstance(new, (dict, list)):
            raise bad
        new = "" if new is None else str(new)
    return new


def get_block(name):
    if name not in CONFIGS:
        raise ApiError(404, "unknown config file")
    text = read(CONFIGS[name])
    m = BLOCK_RE.search(text)
    if not m:
        raise ApiError(500, f"config/{name}.md has no ```yaml block")
    return text, m


def validate_config(name, data):
    errs = []
    if not isinstance(data, dict):
        return ["the YAML must be a mapping (key: value)"]
    if name == "models":
        agents, roles = data.get("agents"), data.get("roles")
        if not isinstance(agents, dict) or not agents:
            errs.append("agents: must list at least one agent")
            agents = {}
        if not isinstance(roles, dict):
            errs.append("roles: is missing")
            roles = {}
        for k, v in agents.items():
            if not isinstance(v, dict) or not v.get("kind"):
                errs.append(f"agents.{k}: needs a kind")
            elif v.get("args") is not None and not isinstance(v["args"], list):
                errs.append(f"agents.{k}.args must be a list")
        for role in ("judge", "qa", "qa_fallback", "librarian"):
            if roles.get(role) and roles[role] not in agents:
                errs.append(f"roles.{role}: '{roles[role]}' is not an agent")
        for k in roles.get("council") or []:
            if k not in agents:
                errs.append(f"roles.council: '{k}' is not an agent")
        if not any(isinstance(v, dict) and v.get("enabled", True) is not False for v in agents.values()):
            errs.append("at least one agent must be enabled")
    elif name == "printer":
        bv = lookup(data, ["printer", "build_volume_mm"])
        if bv is KeyError or not (isinstance(bv, list) and len(bv) == 3 and all(isinstance(x, (int, float)) for x in bv)):
            errs.append("printer.build_volume_mm must be [x, y, z] in mm")
        mc = lookup(data, ["multicolor", "max_colors"])
        if mc is not KeyError and not (isinstance(mc, int) and 1 <= mc <= 32):
            errs.append("multicolor.max_colors must be a whole number 1-32")
    elif name == "filaments":
        slots = data.get("slots")
        if not isinstance(slots, list):
            errs.append("slots: must be a list")
        for s in slots or []:
            if not isinstance(s, dict) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", str(s.get("hex", ""))):
                errs.append(f"slot {s.get('slot') if isinstance(s, dict) else s}: hex must look like #A1B2C3")
    return errs


def write_config(name, old_text, new_text):
    m = BLOCK_RE.search(new_text)
    try:
        data = yaml.safe_load(m.group(2)) if m else None
    except yaml.YAMLError as e:
        raise ApiError(400, f"YAML error: {e}")
    errs = validate_config(name, data)
    if errs:
        raise ApiError(400, "; ".join(errs))
    BACKUPS.mkdir(parents=True, exist_ok=True)
    (BACKUPS / f"{name}-{datetime.now():%Y%m%d-%H%M%S}.md").write_text(old_text, encoding="utf-8")
    CONFIGS[name].write_text(new_text, encoding="utf-8")


def set_config_value(name, path, value):
    text, m = get_block(name)
    lines, leaves, _ = scan_block(m.group(2))
    leaf = next((l for l in leaves if l["path"] == path), None)
    if not leaf:
        raise ApiError(404, f"{'.'.join(path)} is not a single-line value in config/{name}.md (use raw YAML)")
    if not leaf["editable"]:
        raise ApiError(400, f"{'.'.join(path)} is a nested value: use the raw YAML editor")
    value = coerce(leaf["value"], value)
    orig = lines[leaf["line"]]
    km = KEY_RE.match(orig)
    head = f"{km.group(1)}{km.group(2)}: {yaml_value(value, quote=was_quoted(leaf['text']))}"
    if leaf["comment_raw"]:
        col = orig.rfind(leaf["comment_raw"])
        head += " " * max(col - len(head), 2) + leaf["comment_raw"]
    lines[leaf["line"]] = head
    block = "\n".join(lines)
    if lookup(yaml.safe_load(block) or {}, path) != value:
        raise ApiError(500, "the edit did not round-trip; nothing written")
    write_config(name, text, text[:m.start(2)] + block + text[m.end(2):])
    return value


def was_quoted(text):
    return text.lstrip("[ ").startswith('"')


def flow_map(d: dict, keys):
    return "{" + ", ".join(f"{k}: {yaml_value(d[k], quote=isinstance(d[k], str))}" for k in keys if k in d) + "}"


def replace_list(block: str, key: str, items: list[str]) -> str:
    """Replace the `- ...` lines under a top-level `key:` with items (one per line)."""
    lines = block.split("\n")
    start = next((i for i, l in enumerate(lines) if re.match(rf"^{key}\s*:\s*(#.*)?$", l)), None)
    new = [f"  - {it}" for it in items]
    if start is None:
        return block.rstrip("\n") + f"\n\n{key}:\n" + "\n".join(new) + "\n"
    end = start + 1
    while end < len(lines) and lines[end].startswith("  -"):
        end += 1
    return "\n".join(lines[:start + 1] + new + lines[end:])


def config_payload():
    out = {}
    for name in CONFIGS:
        text, m = get_block(name)
        try:
            _, leaves, data = scan_block(m.group(2))
            err = ""
        except yaml.YAMLError as e:
            leaves, data, err = [], {}, str(e)
        out[name] = {"yaml": m.group(2), "data": data, "error": err, "file": f"config/{name}.md",
                     "blocks": len(BLOCK_RE.findall(text)),
                     "fields": [{k: v for k, v in l.items() if k not in ("line", "comment_raw", "text")} for l in leaves]}
    models = out["models"]["data"]
    printer = out["printer"]["data"]
    checks = {"agents": {}, "env": {}}
    for k, v in (models.get("agents") or {}).items():
        if isinstance(v, dict):
            cmd = v.get("command") or k
            checks["agents"][k] = {"command": cmd, "found": bool(shutil.which(cmd))}
    for k, v in ((models.get("gen3d") or {}).get("backends") or {}).items():
        if isinstance(v, dict) and v.get("api_key_env"):
            checks["env"][v["api_key_env"]] = bool(os.environ.get(v["api_key_env"]))
    slicer = lookup(printer, ["printer", "slicer", "binary"])
    checks["slicer"] = {"path": slicer if slicer is not KeyError else "",
                        "found": slicer is not KeyError and bool(slicer) and Path(str(slicer)).exists()}
    checks["herdr"] = bool(shutil.which("herdr"))
    out["checks"] = checks
    return out


# =========================================================================== tasks (global commands)
TASK_CMDS = {
    "selftest-tools": (["selftest", "--tools"], "Self-test: tools only (no AI)"),
    "selftest": (["selftest"], "Self-test: herdr + every agent (uses tokens)"),
    "dryrun": (["dryrun"], "Dry run: whole job with a fake herdr"),
    "setup": (["setup"], "Setup: link skills, create folders"),
    "agents": (["agents"], "List agents and roles"),
    "status": (["status"], "Job status list"),
    "watch": (["watch"], "Inbox watcher (runs until stopped)"),
}


def list_tasks():
    out = []
    for key, it in sorted(PROCS.items.items(), key=lambda kv: -kv[1]["started"]):
        if key.startswith("task:"):
            out.append({"id": key[5:], "label": it["label"], "alive": it["proc"].poll() is None,
                        "exit": it["exit"], "started": it["started"], "log": Path(it["log"]).name})
    known = {t["log"] for t in out}
    if TASKS.exists():   # logs from earlier server runs
        for f in sorted(TASKS.glob("*.log"), reverse=True)[:15]:
            if f.name not in known:
                out.append({"id": f.stem, "label": f.stem.split("-", 2)[-1], "alive": False, "exit": None,
                            "started": f.stat().st_mtime, "log": f.name})
    return out[:25]


# =========================================================================== routes
ROUTES: list = []


def route(method, pattern):
    def deco(fn):
        ROUTES.append((method, re.compile("^" + pattern + "$"), fn))
        return fn
    return deco


@route("GET", r"/api/overview")
def api_overview(req):
    return {"herdr": herdr_status(), "jobs": list_jobs(), "tasks": list_tasks(), "mock": MOCK,
            "root": str(ROOT), "time": time.time()}


@route("GET", r"/api/herdr")
def api_herdr(req):
    return herdr_status(refresh=req.query.get("refresh") == "1")


@route("GET", r"/api/jobs/([^/]+)")
def api_job(req, job_id):
    return job_detail(job_dir(job_id))


@route("GET", r"/api/jobs/([^/]+)/template")
def api_template(req, job_id):
    return request_template(job_dir(job_id))


@route("GET", r"/api/jobs/([^/]+)/log")
def api_log(req, job_id):
    d = job_dir(job_id)
    f = d / ("web-run.log" if req.query.get("file") == "console" else "conductor.log")
    pos = int(req.query.get("pos", "-1"))
    if not f.exists():
        return {"text": "", "pos": 0, "reset": True}
    size = f.stat().st_size
    reset = pos < 0 or pos > size
    if reset:
        pos = max(0, size - 200_000)
    with open(f, "rb") as fh:
        fh.seek(pos)
        data = fh.read(1_000_000)
    return {"text": data.decode("utf-8", "replace"), "pos": pos + len(data), "reset": reset}


@route("GET", r"/api/jobs/([^/]+)/agents")
def api_agents(req, job_id):
    d = job_dir(job_id)
    lines = max(10, min(int(req.query.get("lines", "60")), 400))
    agents = job_agents(d)
    if not agents:
        return {"agents": []}
    if not herdr_status()["ok"]:
        return {"agents": [{**a, "state": "unknown", "screen": ""} for a in agents],
                "error": "herdr is not reachable: " + herdr_status()["how"]}
    results = list(POOL.map(lambda a: {**a, **agent_live(a["name"], lines)}, agents))
    return {"agents": results}


@route("POST", r"/api/jobs/([^/]+)/agents/([^/]+)/keys")
def api_keys(req, job_id, name):
    d = job_dir(job_id)
    if name not in {a["name"] for a in job_agents(d)}:
        raise ApiError(404, "not an agent of this job")
    keys = req.json().get("keys") or []
    bad = [k for k in keys if str(k).lower() not in SAFE_KEYS]
    if bad or not keys:
        raise ApiError(400, f"keys not allowed: {bad}" if bad else "no keys given")
    try:
        herdr().send_keys(name, *[str(k).lower() for k in keys])
    except conductor.HerdrError as e:
        raise ApiError(502, str(e))
    _screen_cache.clear()
    return {"ok": True}


@route("POST", r"/api/jobs")
def api_new_job(req):
    b = req.json()
    paths, notes = resolve_inputs(b.get("files"))
    exts = pf.IMAGE_EXT | pf.MODEL_EXT | pf.REF_EXT
    bad = [p.name for p in paths if p.suffix.lower() not in exts]
    if bad:
        raise ApiError(400, f"unsupported file type: {', '.join(bad)} (allowed: {', '.join(sorted(exts))})")
    if b.get("run"):
        require_herdr()
    job_id = pf.new_job(images=[p for p in paths if p.suffix.lower() in pf.IMAGE_EXT],
                        files=[p for p in paths if p.suffix.lower() not in pf.IMAGE_EXT],
                        desc=(b.get("desc") or "").strip(), size=(b.get("size") or "").strip(),
                        colors=b.get("colors") or "", material=(b.get("material") or "").strip(),
                        name=(b.get("name") or "").strip(), notes=notes, review=b.get("review") or "")
    for p in paths:   # uploads are copied into the job: drop the staging copies
        if UPLOADS in p.parents:
            shutil.rmtree(p.parent, ignore_errors=True)
    if b.get("run"):
        spawn_job(JOBS / job_id, ["run", job_id], "run")
    return {"id": job_id}


@route("POST", r"/api/jobs/([^/]+)/run")
def api_run(req, job_id):
    d = job_dir(job_id)
    require_not_running(d, force=bool(req.json().get("force")))
    require_herdr()
    spawn_job(d, ["run", job_id], "run")
    return {"ok": True}


@route("POST", r"/api/jobs/([^/]+)/answer")
def api_answer(req, job_id):
    d = job_dir(job_id)
    text = (req.json().get("text") or "").strip()
    if not text:
        raise ApiError(400, "write your answers first")
    require_not_running(d)
    require_herdr()
    spawn_job(d, ["answer", "--", job_id, text], "answer")
    return {"ok": True}


@route("POST", r"/api/jobs/([^/]+)/approve")
def api_approve(req, job_id):
    d = job_dir(job_id)
    require_not_running(d)
    require_herdr()
    text = (req.json().get("text") or "").strip()
    spawn_job(d, ["approve", "--", job_id, *([text] if text else [])], "approve")
    return {"ok": True}


@route("POST", r"/api/jobs/([^/]+)/revise")
def api_revise(req, job_id):
    d = job_dir(job_id)
    b = req.json()
    text = (b.get("text") or "").strip()
    if not text:
        raise ApiError(400, "describe what to change")
    require_not_running(d)
    require_herdr()
    paths, _ = resolve_inputs(b.get("images"))
    args = ["revise", *(["--replan"] if b.get("replan") else [])]
    for p in paths:
        args += ["--image", str(p)]
    spawn_job(d, [*args, "--", job_id, text], "replan" if b.get("replan") else "revise")
    return {"ok": True}


@route("POST", r"/api/jobs/([^/]+)/learn")
def api_learn(req, job_id):
    d = job_dir(job_id)
    require_not_running(d)
    require_herdr()
    spawn_job(d, ["learn", job_id], "learn")
    return {"ok": True}


@route("POST", r"/api/jobs/([^/]+)/feedback")
def api_feedback(req, job_id):
    d = job_dir(job_id)
    b = req.json()
    text = (b.get("text") or "").strip()
    if not text:
        raise ApiError(400, "write how the print went")
    paths, _ = resolve_inputs(b.get("photos"))
    args = ["feedback", *(["--photo", str(paths[0])] if paths else []), "--", job_id, text]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        pf.main(args)
    for p in paths[1:]:
        shutil.copy2(p, d / "feedback" / p.name)
    return {"ok": True, "message": buf.getvalue().strip()}


@route("POST", r"/api/jobs/([^/]+)/stop")
def api_stop(req, job_id):
    """Stop the conductor started from the web UI (if any), optionally press Ctrl+C in
    the job's agents, and mark the job stopped so it can be resumed or revised."""
    d = job_dir(job_id)
    b = req.json()
    killed = PROCS.stop(f"job:{job_id}")
    interrupted = []
    if b.get("agents") and herdr_status()["ok"]:
        h = herdr()
        for a in job_agents(d):
            if h.agent_state(a["name"]) == "working":
                h.agent_stop(a["name"])
                interrupted.append(a["name"])
    if read(d / "STATUS").startswith("running"):
        (d / "STATUS").write_text(f"stopped: from the web UI at {datetime.now():%Y-%m-%d %H:%M} "
                                  f"(resume with Run)", encoding="utf-8")
    with open(d / "web-run.log", "a", encoding="utf-8") as fh:
        fh.write(f"=== stop from the web UI: conductor {'killed' if killed else 'not running here'}; "
                 f"agents interrupted: {', '.join(interrupted) or 'none'} ===\n")
    (d / ".web-run.json").unlink(missing_ok=True)
    return {"killed": killed, "interrupted": interrupted}


@route("POST", r"/api/jobs/([^/]+)/open")
def api_open(req, job_id):
    d = job_dir(job_id)
    p = inside(d, req.json().get("path") or ".")
    if not p.exists():
        raise ApiError(404, "not found")
    if hasattr(os, "startfile"):
        os.startfile(p)  # noqa: S606 - local app, path checked to be inside the job
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(p)])
    return {"ok": True}


@route("POST", r"/api/upload")
def api_upload(req):
    name = safe_name(req.query.get("name", "file"))
    n = int(req.headers.get("Content-Length") or 0)
    if n > MAX_UPLOAD:
        raise ApiError(413, "file too large (max 500 MB)")
    tok = uuid.uuid4().hex
    dest = UPLOADS / tok / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    left = n
    with open(dest, "wb") as fh:
        while left > 0:
            chunk = req.rfile.read(min(left, 1 << 20))
            if not chunk:
                break
            fh.write(chunk)
            left -= len(chunk)
    return {"token": f"{tok}/{name}", "name": name, "size": n - left}


@route("GET", r"/api/raw/(jobs|knowledge|config|skills)/(.+)")
def api_raw(req, area, rel):
    p = inside(AREAS[area], rel)
    if not p.is_file():
        raise ApiError(404, "not found")
    # ?t=<mtime> URLs change whenever the file does, so the browser may keep them
    req.send_file(p, download=req.query.get("download") == "1", cache="t" in req.query)


@route("GET", r"/api/config")
def api_config(req):
    return config_payload()


@route("POST", r"/api/config/(models|printer|filaments)/set")
def api_config_set(req, name):
    b = req.json()
    path = b.get("path")
    if not isinstance(path, list) or not path or not all(isinstance(k, str) for k in path):
        raise ApiError(400, "path must be a list of keys")
    if name == "models" and len(path) == 3 and path[0] == "agents" and path[2] == "enabled":
        text = read(CONFIGS[name])
        pflib.set_agent_enabled(path[1], bool(b.get("value")))   # adds the line when missing
        data = pflib.models_cfg()
        errs = validate_config("models", data)
        if errs:
            CONFIGS[name].write_text(text, encoding="utf-8")
            raise ApiError(400, "; ".join(errs))
        BACKUPS.mkdir(parents=True, exist_ok=True)
        (BACKUPS / f"models-{datetime.now():%Y%m%d-%H%M%S}.md").write_text(text, encoding="utf-8")
        return {"value": bool(b.get("value"))}
    return {"value": set_config_value(name, path, b.get("value"))}


@route("POST", r"/api/config/(models|printer|filaments)/yaml")
def api_config_yaml(req, name):
    text, m = get_block(name)
    new = req.json().get("yaml")
    if not isinstance(new, str):
        raise ApiError(400, "yaml missing")
    if "```" in new:
        raise ApiError(400, "the YAML may not contain ``` fences")
    write_config(name, text, text[:m.start(2)] + new.rstrip("\n") + "\n" + text[m.end(2):])
    return {"ok": True}


@route("POST", r"/api/config/filaments/slots")
def api_slots(req):
    b = req.json()
    text, m = get_block("filaments")
    block = m.group(2)
    slots, shelf = [], []
    for i, s in enumerate(b.get("slots") or [], 1):
        hexv = str(s.get("hex", "")).upper()
        slots.append(flow_map({"slot": int(s.get("slot") or i), "where": str(s.get("where", "")),
                               "material": str(s.get("material", "PLA")), "name": str(s.get("name", "")),
                               "hex": hexv}, ["slot", "where", "material", "name", "hex"]))
    for s in b.get("shelf") or []:
        shelf.append(flow_map({"material": str(s.get("material", "PLA")), "name": str(s.get("name", "")),
                               "hex": str(s.get("hex", "")).upper()}, ["material", "name", "hex"]))
    block = replace_list(block, "slots", slots)
    block = replace_list(block, "shelf", shelf)
    write_config("filaments", text, text[:m.start(2)] + block + text[m.end(2):])
    return {"ok": True}


@route("GET", r"/api/settings")
def api_settings(req):
    return settings()


@route("POST", r"/api/settings")
def api_settings_set(req):
    b = req.json()
    s = settings()
    if "notify_url" in b:
        url = (b["notify_url"] or "").strip()
        if url and not re.match(r"^https?://", url):
            raise ApiError(400, "notify URL must start with http:// or https://")
        s["notify_url"] = url
    if "slice" in b:
        s["slice"] = bool(b["slice"])
    if "pane_shell" in b:
        if b["pane_shell"] not in ("", "powershell", "cmd", "posix"):
            raise ApiError(400, "pane shell: powershell, cmd or posix")
        s["pane_shell"] = b["pane_shell"]
    STATE.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(s, indent=2), encoding="utf-8")
    return s


@route("GET", r"/api/knowledge")
def api_knowledge(req):
    files = [{"area": "knowledge", "path": f.name} for f in sorted((ROOT / "knowledge").glob("*"))
             if f.suffix in (".md", ".csv")]
    files.append({"area": "skills", "path": "INDEX.md"})
    files += [{"area": "skills", "path": f"{d.name}/SKILL.md"} for d in sorted((ROOT / "skills").iterdir())
              if (d / "SKILL.md").exists()]
    files += [{"area": "config", "path": f"{n}.md"} for n in CONFIGS]
    return {"files": files}


@route("POST", r"/api/tasks")
def api_task_start(req):
    cmd = req.json().get("cmd")
    if cmd not in TASK_CMDS:
        raise ApiError(400, "unknown command")
    if cmd == "watch" and any(k.startswith("task:") and PROCS.alive(k) and it["label"] == TASK_CMDS["watch"][1]
                              for k, it in PROCS.items.items()):
        raise ApiError(409, "the inbox watcher is already running")
    args, label = TASK_CMDS[cmd]
    tid = f"{datetime.now():%Y%m%d-%H%M%S}-{cmd}"
    PROCS.spawn(f"task:{tid}", args, TASKS / f"{tid}.log", None, label)
    return {"id": tid}


@route("GET", r"/api/tasks/([\w.-]+)/log")
def api_task_log(req, tid):
    f = TASKS / f"{tid}.log"
    if not f.exists():
        raise ApiError(404, "no such task")
    pos = int(req.query.get("pos", "0"))
    size = f.stat().st_size
    if pos > size:
        pos = 0
    with open(f, "rb") as fh:
        fh.seek(pos)
        data = fh.read(1_000_000)
    it = PROCS.items.get(f"task:{tid}")
    return {"text": data.decode("utf-8", "replace"), "pos": pos + len(data),
            "alive": bool(it and it["proc"].poll() is None), "exit": it["exit"] if it else None}


@route("POST", r"/api/tasks/([\w.-]+)/stop")
def api_task_stop(req, tid):
    return {"stopped": PROCS.stop(f"task:{tid}")}


# =========================================================================== HTTP plumbing
class Handler(BaseHTTPRequestHandler):
    server_version = "PrintForgeWeb/1"
    allowed_hosts: set = set()

    def log_message(self, fmt, *args):   # keep the console quiet (the UI polls a lot)
        pass

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def json(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 5_000_000:
            raise ApiError(413, "request too large")
        try:
            return json.loads(self.rfile.read(n) or b"{}") if n else {}
        except ValueError:
            raise ApiError(400, "invalid JSON")

    def dispatch(self, method):
        try:
            host = (self.headers.get("Host") or "").lower()
            if self.allowed_hosts and host not in self.allowed_hosts:
                raise ApiError(403, "unexpected Host header")
            u = urlparse(self.path)
            self.query = {k: v[-1] for k, v in parse_qs(u.query).items()}
            path = unquote(u.path)
            if method == "POST" and self.headers.get("X-PrintForge") != "1":
                raise ApiError(403, "missing X-PrintForge header")
            for m, rx, fn in ROUTES:
                mt = rx.match(path) if m == method else None
                if mt:
                    try:
                        res = fn(self, *mt.groups())
                    except SystemExit as e:   # pf.py helpers report user errors this way
                        raise ApiError(400, str(e))
                    if res is not None:
                        self.send_json(res)
                    return
            if method == "GET" and not path.startswith("/api/"):
                return self.serve_static(path)
            raise ApiError(404, "not found")
        except ApiError as e:
            self.send_json({"error": e.msg}, e.status)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            with contextlib.suppress(Exception):
                self.send_json({"error": f"{type(e).__name__}: {e}"}, 500)

    def send_json(self, obj, status=200):
        data = json.dumps(obj, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def send_file(self, p: Path, download=False, cache=False):
        ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        if p.suffix.lower() in (".md", ".py", ".log", ".txt", ".csv", ".json", ".scad", ".yaml", ".yml", ".sh", ".ps1"):
            ctype = "text/plain; charset=utf-8"
        if p.suffix.lower() in (".html", ".htm", ".svg"):
            ctype = "text/plain; charset=utf-8"   # never render job files as active content
        size = p.stat().st_size
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "private, max-age=86400" if cache else "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{safe_name(p.name)}"')
        self.end_headers()
        with open(p, "rb") as fh:
            shutil.copyfileobj(fh, self.wfile, 1 << 20)

    def serve_static(self, path):
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        if rel.startswith("static/"):
            rel = rel[len("static/"):]
        p = inside(STATIC, rel)
        if not p.is_file():
            p = STATIC / "index.html"
        data = p.read_bytes()
        ctype = {".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".svg": "image/svg+xml"}.get(
            p.suffix, mimetypes.guess_type(p.name)[0] or "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)


def cleanup_uploads(days=3):
    if UPLOADS.exists():
        for d in UPLOADS.iterdir():
            if d.is_dir() and time.time() - d.stat().st_mtime > days * 86400:
                shutil.rmtree(d, ignore_errors=True)


def use_mock():
    global MOCK
    MOCK = True
    mock_dir = STATE / "mock"
    mock_dir.mkdir(parents=True, exist_ok=True)
    os.environ.update({"MOCK_DIR": str(mock_dir), "PF_ROOT_FOR_MOCK": str(ROOT), "HERDR_ENV": "1", "PF_SLICE": "0",
                       "PF_HERDR": json.dumps([sys.executable, str(ROOT / "tests" / "mock_herdr.py")])})


def main(argv=None):
    ap = argparse.ArgumentParser(prog="pf web", description="PrintForge web UI")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-open", action="store_true", help="do not open a browser")
    ap.add_argument("--mock", action="store_true", help="fake herdr (tests/mock_herdr.py): no agents, no tokens")
    a = ap.parse_args(argv)
    if a.mock:
        use_mock()
    for d in (STATE, UPLOADS, TASKS):
        d.mkdir(parents=True, exist_ok=True)
    cleanup_uploads()
    local = a.host in ("127.0.0.1", "localhost", "::1")
    Handler.allowed_hosts = {f"{h}:{a.port}" for h in ("127.0.0.1", "localhost", "[::1]")} | \
                            {"127.0.0.1", "localhost"} if local else set()
    httpd = ThreadingHTTPServer((a.host, a.port), Handler)
    httpd.daemon_threads = True
    url = f"http://{'127.0.0.1' if local else a.host}:{a.port}/"
    print(f"PrintForge web UI: {url}" + ("   [MOCK herdr: no agents, no tokens]" if a.mock else ""))
    if not local:
        print("WARNING: listening beyond this computer with no login. Anyone who can reach this port can run jobs.")
    print("Ctrl+C stops the web UI; jobs it started keep running (close their console to stop them).")
    if not a.no_open:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nweb UI stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
