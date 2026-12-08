#!/usr/bin/env python3
"""PrintForge conductor: runs one job through every phase using herdr agents.

  python herdr/conductor.py jobs/<job-id>        (or: .\\pf.ps1 run <job-id>)

Must run inside a herdr pane (HERDR_ENV=1). Re-running resumes after the last
finished phase. Works the same on Windows (PowerShell panes), macOS and Linux.

Phases: council (A) -> judge picks plan + builder (B) -> build -> QA loop ->
        human review (pauses; `pf approve` / `pf revise` resume it; each revise
        round = builder revision or re-plan, then the QA loop again) ->
        finalize (views F, params G, colours H, optional slice) -> summary ->
        retrospective (D)

Every herdr command PrintForge sends is in the Herdr class below. If your herdr
version uses different flags, fix them there only, then run `pf selftest`.

Environment
  PF_HERDR       JSON list overriding the herdr command (tests use a fake herdr)
  PF_PANE_SHELL  powershell | posix | cmd  (shell inside new herdr panes; default
                 powershell on Windows, posix elsewhere)
  PF_SLICE       0 to skip the Bambu Studio CLI slice
  PF_NOTIFY_URL  e.g. https://ntfy.sh/<private-topic> - job events are POSTed there
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import pflib  # noqa: E402

PROMPTS = ROOT / "herdr" / "prompts"


def results_dir(kind: str) -> Path:
    """A fresh folder under <project>/results/ for test outputs, e.g. results/selftest-20261206-1930."""
    d = ROOT / "results" / f"{kind}-{datetime.now():%Y%m%d-%H%M%S}"
    d.mkdir(parents=True, exist_ok=True)
    return d


LOG_FILE: Path | None = None


def log(msg: str):
    line = f"[{datetime.now():%H:%M:%S}] {msg}"
    print(line, flush=True)
    if LOG_FILE is not None:
        try:
            with open(LOG_FILE, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass


def dig(d, *paths, default=None):
    """First non-empty value among dotted paths in a nested dict."""
    for p in paths:
        cur = d
        for k in p.split("."):
            cur = cur.get(k) if isinstance(cur, dict) else None
        if cur not in (None, ""):
            return cur
    return default


# =========================================================================== herdr
class HerdrError(RuntimeError):
    pass


class Herdr:
    """Thin wrapper around the herdr CLI (see `herdr --skill`)."""

    def __init__(self, timeout_ms: int = 1_800_000):
        env = os.environ.get("PF_HERDR")
        if env:
            self.cmd = json.loads(env)
        else:
            exe = shutil.which("herdr")
            if not exe:
                raise SystemExit("herdr is not on PATH. Install it, open a new terminal, and retry.")
            self.cmd = [exe]
        self.timeout_ms = timeout_ms
        self.shell = os.environ.get("PF_PANE_SHELL") or ("powershell" if os.name == "nt" else "posix")

    def call(self, *args, check=True):
        r = subprocess.run([*self.cmd, *map(str, args)], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        if check and r.returncode != 0:
            raise HerdrError(f"herdr {' '.join(map(str, args[:3]))} failed: {(r.stderr or r.stdout).strip()[:400]}")
        out = r.stdout.strip()
        if not out:
            return {}
        try:
            return json.loads(out)
        except json.JSONDecodeError:
            return {"raw": out}

    # workspaces / tabs / panes -------------------------------------------------
    def workspace_create(self):
        j = self.call("workspace", "create")
        return (dig(j, "result.workspace.workspace_id", "result.workspace.id"),
                dig(j, "result.root_pane.pane_id", "result.root_pane.id"))

    def workspace_exists(self, ws):
        try:
            j = self.call("workspace", "list")
        except HerdrError:
            return False
        items = dig(j, "result.workspaces", "result", default=[])
        if isinstance(items, list):
            return any(isinstance(w, dict) and ws in (w.get("workspace_id"), w.get("id")) for w in items)
        return f'"{ws}"' in json.dumps(j)

    def workspace_close(self, ws):
        self.call("workspace", "close", ws, check=False)

    def workspace_rename(self, ws, label):
        self.call("workspace", "rename", ws, label, check=False)

    def tab_create(self, ws):
        try:
            j = self.call("tab", "create", "--workspace", ws)
        except HerdrError:
            j = self.call("tab", "create")
        return dig(j, "result.root_pane.pane_id", "result.root_pane.id")

    def pane_run(self, pane, command):
        self.call("pane", "run", pane, command)

    def enter_project(self, pane):
        """cd into the project and activate its virtualenv, in the pane's own shell."""
        root = str(ROOT)
        if self.shell == "powershell":
            cmd = (f"Set-Location -LiteralPath '{root}'; "
                   "if (Test-Path '.venv\\Scripts\\Activate.ps1') { . '.venv\\Scripts\\Activate.ps1' }")
        elif self.shell == "cmd":
            cmd = f'cd /d "{root}" && if exist .venv\\Scripts\\activate.bat call .venv\\Scripts\\activate.bat'
        else:
            cmd = f"cd '{root}' && {{ [ -f .venv/bin/activate ] && . .venv/bin/activate || true; }}"
        self.pane_run(pane, cmd)

    # agents --------------------------------------------------------------------
    def agent_start(self, name, kind, pane, args=()):
        extra = ["--", *args] if args else []
        self.call("agent", "start", name, "--kind", kind, "--pane", pane, *extra)

    # herdr 0.9.x answers {"result": {"agent": {"agent_status": "blocked", ...}}}; older
    # builds used "state". States: idle, working, blocked, done, unknown.
    STATE_PATHS = ("result.agent.agent_status", "result.agent_status", "result.agent.state", "result.state",
                   "result.status")

    def agent_prompt(self, name, text):
        """Send a prompt and block until the agent is idle/done/blocked (or timeout)."""
        try:
            j = self.call("agent", "prompt", name, text, "--wait", "--timeout", self.timeout_ms)
        except HerdrError as e:
            self.last_reply = str(e)
            if "agent_blocked" in str(e):
                # herdr refuses to type into an approval/question dialog: nothing was sent
                return "refused"
            if "agent_prompt_stalled" not in str(e):
                log(str(e))
                return "error"
            # Seen on Windows with Claude Code: the text is typed into the input box
            # but the Enter is not registered. Press Enter ourselves, then wait.
            log(f"{name}: prompt was typed but not submitted - pressing Enter")
            if not self.press_enter(name):
                return "error"
            return self.wait_until_settled(name)
        self.last_reply = json.dumps(j)[:400]
        return dig(j, *self.STATE_PATHS, default="unknown")

    def press_enter(self, name):
        for key in ("enter", "Enter", "return"):
            try:
                self.call("agent", "send-keys", name, key)
                return True
            except HerdrError as e:
                self.last_reply = str(e)
        log(f"{name}: could not send Enter ({self.last_reply[:200]})")
        return False

    def wait_until_settled(self, name, start_grace_s=20):
        """Wait for the agent to start working, then to stop (idle/done/blocked)."""
        t0 = time.time()
        while time.time() - t0 < start_grace_s and self.agent_state(name) not in ("working", "blocked", "done"):
            time.sleep(1)
        self.agent_wait(name)
        while self.agent_state(name) == "working" and time.time() - t0 < self.timeout_ms / 1000:
            time.sleep(5)
        return self.agent_state(name)

    def agent_state(self, name):
        try:
            return dig(self.call("agent", "get", name), *self.STATE_PATHS, default="unknown")
        except HerdrError:
            return "missing"

    def agent_exists(self, name):
        return self.agent_state(name) != "missing"

    def agent_wait(self, name):
        self.call("agent", "wait", name, "--timeout", self.timeout_ms, check=False)

    def agent_read(self, name, lines=80):
        j = self.call("agent", "read", name, "--source", "recent-unwrapped", "--lines", lines, check=False)
        return j.get("raw") or json.dumps(j)

    def pane_read(self, pane, lines=20):
        """What is on a pane's screen (works even when no agent was detected there)."""
        j = self.call("pane", "read", pane, "--source", "recent", "--lines", lines, check=False)
        return j.get("raw") or dig(j, "result.text", "result.content", default="") or json.dumps(j)

    def agent_stop(self, name):
        self.call("agent", "send-keys", name, "ctrl+c", check=False)

    def send_keys(self, name, *keys):
        """Press keys in an agent's pane, e.g. "1" or "enter" to answer a permission
        dialog from the web UI (web/server.py)."""
        for k in keys:
            self.call("agent", "send-keys", name, k)


# =========================================================================== job
class JobFailed(RuntimeError):
    pass


class Job:
    def __init__(self, job_dir: str | Path):
        p = Path(job_dir)
        self.dir = p if p.is_absolute() else (ROOT / p)
        self.dir = self.dir.resolve()
        if not (self.dir / "request.md").exists():
            raise SystemExit(f"{self.dir / 'request.md'} not found")
        self.rel = self.dir.relative_to(ROOT).as_posix()          # jobs/<id>, forward slashes for prompts
        self.id = self.dir.name
        s = "".join(c for c in self.id.lower() if c.isalnum())[-6:]
        self.s = s or "job"
        for sub in ("tasks", "plans", "critiques", "work", "out", "qa"):
            (self.dir / sub).mkdir(parents=True, exist_ok=True)
        global LOG_FILE
        LOG_FILE = self.dir / "conductor.log"
        self.state_file = self.dir / ".state"
        self.state_file.touch()
        self.models = pflib.models_cfg()
        self.printer = pflib.printer_cfg()
        self.roles = self.models.get("roles", {})
        self.h = Herdr(int(self.roles.get("prompt_timeout_ms", 1_800_000)))
        self.ws = None
        self.colors = self._request_option("colors") or dig(self.printer, "multicolor.default_mode", default="ask")
        self._lock = threading.Lock()
        try:  # on drives without links .claude/skills is a copy: bring it up to date
            if (ROOT / ".claude" / "skills" / pflib.SKILLS_COPY_MARKER).exists():
                pflib.link_skills(verbose=False)
        except OSError as e:
            log(f"could not refresh .claude/skills: {e}")

    # small helpers -------------------------------------------------------------
    def _request_option(self, key):
        for line in (self.dir / "request.md").read_text(encoding="utf-8").splitlines():
            if line.lower().startswith(key + ":"):
                return line.split(":", 1)[1].strip()
        return None

    def done(self, phase):
        return phase in self.state_file.read_text(encoding="utf-8").split()

    def mark(self, phase):
        with open(self.state_file, "a", encoding="utf-8") as fh:
            fh.write(phase + "\n")
        log(f"phase done: {phase}")

    def status(self, text):
        (self.dir / "STATUS").write_text(text, encoding="utf-8")
        log(f"STATUS: {text}")

    def notify(self, text):
        log(f"NOTIFY: {text}")
        url = os.environ.get("PF_NOTIFY_URL")
        if url:
            try:
                urllib.request.urlopen(urllib.request.Request(url, data=f"[{self.id}] {text}".encode(), method="POST"),
                                       timeout=15)
            except Exception as e:  # never fail a job over a notification
                log(f"notify failed: {e}")

    def fail(self, why):
        self.status(f"FAILED: {why}")
        self.notify(f"failed: {why}")
        raise JobFailed(why)

    def plan(self):
        return json.loads((self.dir / "plan.json").read_text(encoding="utf-8"))

    # agents ------------------------------------------------------------------------
    def ensure_workspace(self):
        """One herdr workspace per conductor run. On a resume, close the workspace the
        previous run made for this job: its agents may sit at a dialog or run with old
        args, and they share nothing we need (agents talk through files only, D2)."""
        if self.ws:
            return
        wf = self.dir / ".workspace"
        old = wf.read_text(encoding="utf-8").strip() if wf.exists() else ""
        if old and old != os.environ.get("HERDR_WORKSPACE_ID") and self.h.workspace_exists(old):
            log(f"closing herdr workspace {old} left by an earlier run of this job")
            self.h.workspace_close(old)
        self.ws, _ = self.h.workspace_create()
        wf.write_text(self.ws or "", encoding="utf-8")
        if self.ws:
            self.h.workspace_rename(self.ws, f"pf {self.id[16:] or self.id}")  # job name without the timestamp

    def ensure_agent(self, name, key):
        with self._lock:
            self.ensure_workspace()   # first: on a resume this closes the old run's agents
            if self.h.agent_exists(name):
                return
            spec = pflib.enabled_agents(self.models).get(key)
            if not spec:
                self.fail(f"agent '{key}' is not defined or not enabled in config/models.md")
            pane = self.h.tab_create(self.ws)
            self.h.enter_project(pane)
            time.sleep(1.5)
            log(f"starting {name} ({spec['kind']}) in pane {pane}")
            self.h.agent_start(name, spec["kind"], pane, spec.get("args") or [])
            with open(self.dir / "agents.txt", "a", encoding="utf-8") as fh:
                fh.write(f"{name} {spec['kind']} {pane}\n")

    def render(self, template, agent, out_name, **extra):
        text = (PROMPTS / template).read_text(encoding="utf-8")
        vals = {"JOB": self.rel, "AGENT": agent, "COLORS": self.colors,
                "AVAILABLE": getattr(self, "available", ""), **{k: str(v) for k, v in extra.items()}}
        for k, v in vals.items():
            text = text.replace("{{" + k + "}}", v)
        out = self.dir / "tasks" / out_name
        out.write_text(text, encoding="utf-8")
        return f"{self.rel}/tasks/{out_name}"

    UNKNOWN_GRACE_S = 120   # herdr "unknown" = cannot classify; treat as working this long, then as stopped
    POLL_S = 5

    def wait_for_human(self, name) -> float:
        """The agent shows an approval/question dialog. Save what it asks, notify, wait until
        someone answers it in the herdr pane. Returns the seconds spent waiting."""
        t0 = time.time()
        screen = self.h.agent_read(name, 40)
        (self.dir / "work" / f"{name}.blocked.txt").write_text(screen, encoding="utf-8")
        self.notify(f"agent {name} is waiting for input (permission or question) - answer it in its herdr pane. "
                    f"Its screen: {self.rel}/work/{name}.blocked.txt")
        while self.h.agent_state(name) == "blocked":
            time.sleep(10)
        log(f"{name}: dialog answered after {time.time() - t0:.0f} s, continuing")
        return time.time() - t0

    def run_task(self, name, task, expect: Path) -> bool:
        """Prompt an agent and wait until it has written `expect`.

        working/unknown -> keep waiting (unknown only for UNKNOWN_GRACE_S at a stretch);
        blocked -> wait for a human, not counted as a try; idle/done without the file -> nudge (max 3).
        The time limit (prompt_timeout_ms) excludes time spent waiting for a human."""
        def have():
            return expect.exists() and expect.stat().st_size > 0

        log(f"{name} <- {task}")
        prompt = (f"Read the task file {task} (paths are relative to {ROOT}) and carry it out "
                  "exactly. Reply DONE when the required files are written.")
        deadline = time.time() + self.h.timeout_ms / 1000
        pending = prompt          # a prompt herdr refused because the agent sat in a dialog
        nudges, unknown_since = 0, None
        while not have():
            if pending:
                if self.h.agent_prompt(name, pending) == "refused":
                    deadline += self.wait_for_human(name)
                    continue          # nothing was typed: send the same prompt again
                pending = None
                continue
            st = self.h.agent_state(name)
            if st == "missing":
                log(f"{name}: agent is gone (pane closed?)")
                break
            if st == "blocked":
                deadline += self.wait_for_human(name)
                unknown_since = None
                continue
            if time.time() >= deadline:
                log(f"{name}: time limit ({self.h.timeout_ms // 60000} min) reached")
                break
            if st == "unknown":
                unknown_since = unknown_since or time.time()
                if time.time() - unknown_since < self.UNKNOWN_GRACE_S:
                    time.sleep(self.POLL_S)
                    continue
            elif st == "working":
                unknown_since = None
                time.sleep(self.POLL_S)
                continue
            # idle / done / error / unknown for too long, and still no file
            time.sleep(2)             # a file written just before the agent settled
            if have():
                break
            if nudges >= 3:
                break
            nudges += 1
            unknown_since = None
            log(f"{name} stopped ({st}) but {expect.name} is missing - nudging ({nudges}/3)")
            pending = (f"The required file {expect.relative_to(ROOT).as_posix()} does not exist "
                       f"yet. Re-read {task} and write it now. Reply DONE when it exists.")
        if have():
            return True
        log(f"FAILED: {name} did not produce {expect.name}")
        (self.dir / "work" / f"{name}.tail.txt").write_text(self.h.agent_read(name, 40), encoding="utf-8")
        return False

    def parallel(self, jobs):
        """jobs: list of (agent_name, task, expect). Returns number that succeeded."""
        results = []

        def go(args):
            try:
                results.append(self.run_task(*args))
            except Exception as e:  # keep the other council members running
                log(f"error in {args[0]}: {e}")
                results.append(False)

        threads = [threading.Thread(target=go, args=(j,)) for j in jobs]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        return sum(results)

    def run_tool(self, *args):
        r = subprocess.run([sys.executable, *map(str, args)], cwd=ROOT, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        if r.returncode not in (0, 3):  # mesh_check exits 3 when a check fails; still a result
            log(f"tool {args[0]} failed: {r.stderr.strip()[:300]}")
        return r.returncode

    # QA loop and human review ----------------------------------------------------------
    def qa_loop(self, builder, bname, qa, qname):
        """QA the current build; on FAIL let the builder fix it, up to max_build_iterations
        verdicts. QA files are numbered across the whole job (qa/iter-1.md, -2, ...), so
        review rounds continue the count. Returns (outcome, last iteration number)."""
        max_it = int(self.roles.get("max_build_iterations", 3))
        preview = self.dir / "out" / "preview.png"
        done_its = [int(p.stem.split("-")[1]) for p in (self.dir / "qa").glob("iter-*.md")
                    if p.stem.split("-")[1].isdigit()]
        it = first = max(done_its, default=0) + 1
        while True:
            verdict = self.dir / "qa" / f"iter-{it}.md"
            if not self.run_task(qname, self.render("qa.md", qa, f"qa-{it}.md", ITER=it), verdict):
                self.fail("QA wrote no verdict")
            lines = verdict.read_text(encoding="utf-8").splitlines()
            if lines and "PASS" in lines[0]:
                return "PASS", it
            if it - first + 1 >= max_it:
                return "FAIL", it
            it += 1
            preview.unlink(missing_ok=True)
            if not self.run_task(bname, self.render("fix.md", builder, f"fix-{it}.md", ITER=it, PREV=it - 1), preview):
                self.fail("builder fix produced no preview")

    def review_enabled(self):
        """`review: off` in request.md (or roles.human_review: false) skips the human review."""
        opt = (self._request_option("review") or "").lower()
        if opt in ("off", "no", "false", "0"):
            return False
        if opt in ("on", "yes", "true", "1"):
            return True
        return self.roles.get("human_review", True) is not False

    def next_review_round(self):
        """(n, "revise" | "replan") for the oldest review/round-<n>.md without a .done file."""
        rdir = self.dir / "review"
        rounds = sorted((int(p.stem.split("-")[1]), p) for p in rdir.glob("round-*.md")
                        if p.stem.split("-")[1].isdigit()) if rdir.exists() else []
        for n, p in rounds:
            if not (rdir / f"round-{n}.done").exists():
                head = p.read_text(encoding="utf-8").splitlines()[:6]
                return n, ("replan" if any(l.strip().lower() == "mode: replan" for l in head) else "revise")
        return None

    def ask_for_review(self):
        """Write REVIEW.md, set STATUS to waiting and notify. The job stops here until the
        person runs `pf approve` or `pf revise` (both resume it)."""
        out, rdir = self.dir / "out", self.dir / "review"
        outcome, it = (self.dir / ".build_result").read_text(encoding="utf-8").split()
        rounds = sorted(rdir.glob("round-*.md")) if rdir.exists() else []
        L = [f"# Review: {self.id}", "",
             f"Build ready for your review (review round {len(rounds) + 1}). "
             f"QA: **{outcome}** after {it} iteration(s).", "", "## Look at", ""]
        for f in ["preview.png", *sorted(p.name for p in out.glob("*.png") if p.name != "preview.png")]:
            if (out / f).exists():
                L.append(f"- `{self.rel}/out/{f}`")
        try:
            rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
            target = self.plan().get("target_bbox_mm")
            L += ["", "## Size", "", f"- built: {' x '.join(str(v) for v in rep.get('bbox_mm', []))} mm"
                  + (f"   (plan: {' x '.join(str(v) for v in target)} mm)" if target else ""),
                  f"- watertight: {rep.get('watertight')}, fits the plate: {rep.get('fits_bed')}"]
        except (OSError, ValueError):
            pass
        verdicts = sorted((self.dir / "qa").glob("iter-*.md"), key=lambda p: int(p.stem.split("-")[1]))
        if verdicts:
            head = verdicts[-1].read_text(encoding="utf-8").splitlines()[:7]
            L += ["", f"## Last QA ({verdicts[-1].name})", "", *[f"> {l}" for l in head]]
        if rounds:
            L += ["", "## Your earlier rounds", ""]
            for r in rounds:
                body = [l for l in r.read_text(encoding="utf-8").splitlines()[2:] if l.strip()]
                L.append(f"- {r.stem}: {(body[0] if body else '')[:150]}")
        L += ["", "## Your answer (PowerShell, in the project folder)", "",
              f"- happy with it:  `.\\pf.ps1 approve {self.id}`",
              f"- change it:      `.\\pf.ps1 revise {self.id} \"what to change\" [--image sketch.png]`",
              f"- wrong approach: `.\\pf.ps1 revise {self.id} \"what is wrong\" --replan`  (the judge re-plans)",
              "", "Be concrete: what you see, what you want instead, and what to keep. "
              "An image (sketch, photo, a model you like) helps more than words."]
        (self.dir / "REVIEW.md").write_text("\n".join(L) + "\n", encoding="utf-8")
        self.status(f"waiting: review {self.rel}/REVIEW.md, then .\\pf.ps1 approve {self.id} "
                    f"or .\\pf.ps1 revise {self.id} \"...\"")
        self.notify(f"ready for your review (QA {outcome}): {self.rel}/REVIEW.md")

    # phases --------------------------------------------------------------------------
    def run(self):
        agents_cfg = pflib.enabled_agents(self.models)
        if not agents_cfg:
            self.fail("no agent is enabled in config/models.md")
        council = [k for k in self.roles.get("council", []) if k in agents_cfg] or list(agents_cfg)
        rounds = int(self.roles.get("council_rounds", 2))

        def pick(role_value, fallback):
            return role_value if role_value in agents_cfg else fallback

        judge = pick(self.roles.get("judge"), council[0])
        self.available = ", ".join(agents_cfg)
        self.status("running")

        # A) council ----------------------------------------------------------------
        if not self.done("council"):
            for k in council:
                self.ensure_agent(f"plan-{k}-{self.s}", k)
            ok = self.parallel([(f"plan-{k}-{self.s}", self.render("propose.md", k, f"propose-{k}.md"),
                                 self.dir / "plans" / f"{k}.md") for k in council])
            if ok < 1:
                self.fail("no council plan was written")
            if rounds >= 2 and ok >= 2:
                self.parallel([(f"plan-{k}-{self.s}", self.render("critique.md", k, f"critique-{k}.md"),
                                self.dir / "critiques" / f"{k}.md")
                               for k in council if (self.dir / "plans" / f"{k}.md").exists()])
            self.mark("council")

        # B) judge ------------------------------------------------------------------
        if not self.done("judge"):
            jname = f"plan-{judge}-{self.s}"
            self.ensure_agent(jname, judge)
            (self.dir / "plan.json").unlink(missing_ok=True)
            if not self.run_task(jname, self.render("judge.md", judge, "judge.md"), self.dir / "plan.json"):
                self.fail("judge did not write plan.json")
            try:
                self.plan()
            except json.JSONDecodeError:
                self.fail("plan.json is not valid JSON")
            self.mark("judge")

        plan = self.plan()
        if plan.get("needs_human") and not (self.dir / "ANSWERS.md").exists():
            qs = "\n".join(f"- {q}" for q in plan.get("questions", []))
            (self.dir / "QUESTIONS.md").write_text(qs + "\n", encoding="utf-8")
            self.status(f"waiting: questions in {self.rel}/QUESTIONS.md (answer with: .\\pf.ps1 answer {self.id} \"...\")")
            self.notify("needs your input: " + qs.replace("\n", " "))
            return

        # build + QA loop -------------------------------------------------------------
        def crew(plan):
            builder = plan.get("builder") if plan.get("builder") in agents_cfg else judge
            qa = pick(self.roles.get("qa"), judge)
            if qa == builder:
                qa = pick(self.roles.get("qa_fallback"), judge)
            if qa == builder:
                qa = next((k for k in council if k != builder), builder)
            return builder, qa, f"build-{builder}-{self.s}", f"qa-{qa}-{self.s}"

        builder, qa, bname, qname = crew(plan)
        result_file = self.dir / ".build_result"
        preview = self.dir / "out" / "preview.png"

        if not self.done("build"):
            self.ensure_agent(bname, builder)
            self.ensure_agent(qname, qa)
            preview.unlink(missing_ok=True)
            if not self.run_task(bname, self.render("build.md", builder, "build.md"), preview):
                self.fail("builder produced no preview")
            outcome, it = self.qa_loop(builder, bname, qa, qname)
            result_file.write_text(f"{outcome} {it}", encoding="utf-8")
            self.mark("build")

        # human review: the person approves, or sends the design back -----------------------
        if not self.done("review"):
            if not self.review_enabled():
                self.mark("review")
            else:
                while (rnd := self.next_review_round()) is not None:
                    n, mode = rnd
                    log(f"review round {n}: {mode}")
                    if mode == "replan":
                        jname = f"plan-{judge}-{self.s}"
                        self.ensure_agent(jname, judge)
                        shutil.copy2(self.dir / "plan.md", self.dir / "plans" / f"plan-before-round-{n}.md")
                        shutil.copy2(self.dir / "plan.json", self.dir / "plans" / f"plan-before-round-{n}.json")
                        (self.dir / "plan.json").unlink()
                        if not self.run_task(jname, self.render("replan.md", judge, f"replan-{n}.md", ROUND=n),
                                             self.dir / "plan.json"):
                            self.fail(f"judge did not re-plan after review round {n}")
                        plan = self.plan()
                        builder, qa, bname, qname = crew(plan)
                        task = self.render("build.md", builder, f"build-round-{n}.md")
                    else:
                        task = self.render("revise.md", builder, f"revise-{n}.md", ROUND=n)
                    self.ensure_agent(bname, builder)
                    self.ensure_agent(qname, qa)
                    preview.unlink(missing_ok=True)
                    if not self.run_task(bname, task, preview):
                        self.fail(f"builder produced no preview in review round {n}")
                    outcome, it = self.qa_loop(builder, bname, qa, qname)
                    result_file.write_text(f"{outcome} {it}", encoding="utf-8")
                    (self.dir / "review" / f"round-{n}.done").write_text(f"{outcome} {it}\n", encoding="utf-8")
                if not (self.dir / "review" / "APPROVED").exists():
                    self.ask_for_review()
                    return
                self.mark("review")
        outcome, iters = result_file.read_text(encoding="utf-8").split()

        # finalize (deterministic) -------------------------------------------------------
        if not self.done("finalize"):
            out = self.dir / "out"
            if not (out / "model.3mf").exists() and (out / "model.stl").exists():
                self.run_tool("tools/make_3mf.py", out / "model.stl", "--out", out / "model.3mf", "--name", self.id)
            for v in ("front", "side", "iso"):
                if not (out / f"views_{v}.png").exists():
                    log(f"WARNING: views_{v}.png missing")
            if os.environ.get("PF_SLICE", "1") == "1":
                self.run_tool("tools/slice.py", self.dir)
            self.mark("finalize")

        if not self.done("summary"):
            if not self.run_task(bname, self.render("summary.md", builder, "summary.md"), self.dir / "summary.md"):
                log("no summary written")
            self.mark("summary")

        # D) retrospective ---------------------------------------------------------------
        if not self.done("metrics"):
            runs = ROOT / "knowledge" / "runs.csv"
            header = "date,job,job_type,builder,qa,iterations,outcome,review_rounds"
            lines = runs.read_text(encoding="utf-8").splitlines() if runs.exists() else [header]
            if lines and not lines[0].endswith(",review_rounds"):
                lines[0] = lines[0] + ",review_rounds"     # older file: add the column
            lines = [l for l in lines if f",{self.id}," not in l]  # a revised job replaces its row
            n_rounds = len(list((self.dir / "review").glob("round-*.done"))) if (self.dir / "review").exists() else 0
            lines.append(f"{datetime.now():%Y-%m-%d},{self.id},{plan.get('job_type', '')},{builder},{qa},"
                         f"{iters},{outcome},{n_rounds}")
            runs.write_text("\n".join(lines) + "\n", encoding="utf-8")
            self.mark("metrics")
        if not self.done("retro"):
            lib = pick(self.roles.get("librarian"), judge)
            lname = f"lib-{lib}-{self.s}"
            self.ensure_agent(lname, lib)
            if not self.run_task(lname, self.render("retro.md", lib, "retro.md",
                                                    OUTCOME=f"{outcome} after {iters} iteration(s)"),
                                 self.dir / "retro.md"):
                log("retrospective not written")
            self.mark("retro")

        if outcome == "PASS":
            self.status(f"done: QA PASS after {iters} iteration(s) - see {self.rel}/summary.md and {self.rel}/out/preview.png")
        else:
            self.status(f"done with QA FAIL after {iters} iteration(s) - review {self.rel}/qa/ before printing")
        self.notify((self.dir / "STATUS").read_text(encoding="utf-8"))


def herdr_reachable():
    """(ok, how). Inside a herdr pane herdr sets HERDR_ENV=1 (plus HERDR_PANE_ID,
    HERDR_WORKSPACE_ID). The herdr desktop app may not, so fall back to asking the
    herdr CLI directly: if it answers, PrintForge can drive herdr from here."""
    if os.environ.get("HERDR_ENV") == "1":
        return True, "HERDR_ENV=1 (inside a herdr pane)"
    for var in ("HERDR_PANE_ID", "HERDR_WORKSPACE_ID", "HERDR_TAB_ID"):
        if os.environ.get(var):
            return True, f"{var} is set (inside a herdr pane)"
    try:
        h = Herdr()
        j = h.call("workspace", "list")
        if j:
            return True, "the herdr CLI answers (herdr is running)"
        return False, "the herdr CLI returned nothing"
    except (HerdrError, SystemExit, OSError) as e:
        return False, str(e)


def require_herdr_env():
    ok, how = herdr_reachable()
    if not ok:
        if "server_not_running" in how:
            raise SystemExit("The herdr server is not running (it stops when its session is quit or the PC "
                             "restarts; the herdr app alone does not start it). Start it: open a terminal and "
                             "run `herdr`, then run the PrintForge command again.")
        raise SystemExit("Cannot reach herdr (" + how + "). Start herdr (`herdr` in a terminal) "
                         "and run this again.")
    log(f"herdr: {how}")


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    if len(argv) != 1:
        raise SystemExit(__doc__)
    require_herdr_env()
    try:
        Job(argv[0]).run()
    except JobFailed:
        sys.exit(1)


if __name__ == "__main__":
    main()
