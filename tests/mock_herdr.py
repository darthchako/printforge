#!/usr/bin/env python3
"""Fake herdr CLI for dry runs. Each 'agent' writes the files its task expects;
builders use the real tools on the demo figure. QA fails iteration 1 on purpose
so the fix loop is exercised. State lives in $MOCK_DIR.

Answers use herdr 0.9.x's shape: {"result": {"agent": {"agent_status": ...}}}.
  MOCK_STALL=<agent>  prompt typed but Enter not registered (Windows Claude Code)
  MOCK_BLOCK=<agent>  the agent's first task opens a permission dialog; herdr refuses
                      prompts meanwhile (agent_blocked); after a few `agent get`
                      calls a "human" answers it and the agent finishes the task"""
import json
import os
import pathlib
import re
import subprocess
import sys

MOCK = pathlib.Path(os.environ.get("MOCK_DIR", "."))
args = sys.argv[1:]
with open(MOCK / "mock_calls.log", "a", encoding="utf-8") as fh:
    fh.write(" ".join(args) + "\n")
st = MOCK / "mock_state.json"
LOCK = MOCK / "mock_state.lock"


def take_lock():
    """Parallel council agents = parallel mock processes. Each one loads, changes and saves
    the state, so hold one lock for the whole call or their updates overwrite each other."""
    import atexit
    import time
    for _ in range(6000):  # up to ~2 min (a fake build runs the real tools while holding it)
        try:
            os.close(os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except (FileExistsError, PermissionError):  # Windows: lock being deleted -> EACCES
            time.sleep(0.02)
    atexit.register(lambda: retry(lambda: LOCK.unlink(missing_ok=True)))


def retry(fn, tries=100):
    """Windows: a file another process (or the virus scanner) has open for a moment
    cannot be replaced or deleted (PermissionError). Wait and try again."""
    import time
    for i in range(tries):
        try:
            return fn()
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.02)


take_lock()


def load_state():
    import time
    for _ in range(50):  # parallel fake agents: retry if another process is mid-write
        try:
            return json.loads(st.read_text(encoding="utf-8")) if st.exists() else {"agents": {}, "n": 0}
        except (json.JSONDecodeError, OSError):
            time.sleep(0.05)
    return {"agents": {}, "n": 0}


def save_state():
    tmp = st.with_name(f"{st.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(S), encoding="utf-8")
    retry(lambda: os.replace(tmp, st))  # atomic


S = load_state()
S["n"] += 1
n = S["n"]


def out(obj, code=0):
    save_state()
    print(json.dumps(obj))
    sys.exit(code)


def tool(*a):
    subprocess.run([sys.executable, *map(str, a)], check=False, capture_output=True)


def fake_agent(name, text):
    root = pathlib.Path(os.environ["PF_ROOT_FOR_MOCK"])
    m = re.search(r"Create the file (\S+) containing", text)
    if m:
        (root / m.group(1)).write_text("PRINTFORGE_OK", encoding="utf-8")
        return
    m = re.search(r"task file (\S+)", text) or re.search(r"Re-read (\S+?\.md)", text)
    if not m:
        return
    tp = root / m.group(1)
    body = tp.read_text(encoding="utf-8")
    J = root / re.search(r"Job: `([^`]+)`", body).group(1)
    # the agent's config name (e.g. "gemini"), as written in the task file's Role line
    m_role = re.search(r"Role: [^`]*`([^`]+)`", body)
    kind = m_role.group(1) if m_role else S["agents"][name]
    base = tp.name
    if base.startswith("propose"):
        (J / "plans" / f"{kind}.md").write_text(f"plan by {kind}", encoding="utf-8")
    elif base.startswith("critique"):
        (J / "critiques" / f"{kind}.md").write_text("critique", encoding="utf-8")
    elif base == "judge.md" or base.startswith("replan"):
        (J / "plan.md").write_text("final plan", encoding="utf-8")
        (J / "plan.json").write_text(json.dumps({
            "job_type": "multicolor_figure", "builder": "codex", "route": "gen3d",
            "colors": {"mode": "kmeans", "n": 5}, "needs_human": False, "questions": []}), encoding="utf-8")
    elif base.startswith(("build", "fix", "revise")):
        o, w, T = J / "out", J / "work", root / "tools"
        tool(T / "demo_mesh.py", "--out-dir", w)
        tool(T / "mesh_check.py", w / "figure.ply", "--repair", "--target-height", "70", "--export", w / "scaled.ply",
             "--out", o / "report.json")
        tool(T / "reduce_colors.py", w / "scaled.ply", "--mode", "kmeans", "--subdivide", "1.2", "--out-dir", o)
        tool(T / "make_3mf.py", o / "colored.ply", "--out", o / "model.3mf")
        tool(T / "render_views.py", o / "colored.ply", "--colors", "--out-dir", o)
        tool(T / "print_params.py", o / "report.json", "--job-type", "multicolor_figure", "--palette",
             o / "palette.json", "--out-dir", o)
        (J / "notes.md").write_text("## Learnings\n- dry run", encoding="utf-8")
    elif base.startswith("qa-"):
        it = int(re.search(r"qa-(\d+)", base).group(1))
        (J / "qa" / f"iter-{it}.md").write_text("VERDICT: FAIL\nfix the eyes" if it == 1 else "VERDICT: PASS\n",
                                               encoding="utf-8")
    elif base == "summary.md":
        (J / "summary.md").write_text("summary (dry run)", encoding="utf-8")
    elif base == "retro.md":
        (J / "retro.md").write_text("retro (dry run)", encoding="utf-8")


def agent_out(name, status):
    out({"result": {"agent": {"name": name, "agent_status": status}, "type": "agent_info"}})


blocked = S.setdefault("blocked", {})   # agent name -> [pending prompt, gets seen]

if args[:2] == ["workspace", "create"]:
    out({"result": {"workspace": {"workspace_id": "w9"}, "root_pane": {"pane_id": f"w9:p{n}"}}})
elif args[:2] == ["workspace", "close"]:
    S["agents"] = {}          # the mock has one workspace: closing it removes every agent
    out({"result": {}})
elif args[:2] == ["workspace", "list"]:
    out({"result": [{"workspace_id": "w9"}]})
elif args[:2] == ["tab", "create"]:
    out({"result": {"tab": {"tab_id": f"w9:t{n}"}, "root_pane": {"pane_id": f"w9:p{n}"}}})
elif args[:2] == ["agent", "start"]:
    S["agents"][args[2]] = args[args.index("--kind") + 1]
    agent_out(args[2], "idle")
elif args[:2] == ["agent", "get"] or args[:2] == ["agent", "wait"]:
    name = args[2]
    if name not in S["agents"]:
        out({"error": {"code": "agent_not_found", "message": "no such agent"}}, 1)
    if name in blocked:
        blocked[name][1] += 1
        if blocked[name][1] >= 3:          # the human answered the dialog
            text = blocked.pop(name)[0]
            fake_agent(name, text)
            agent_out(name, "idle")
        agent_out(name, "blocked")
    agent_out(name, "idle")
elif args[:2] == ["agent", "prompt"]:
    name = args[2]
    if name in blocked:
        out({"error": {"code": "agent_blocked",
                       "message": f"agent {name} is blocked and requires interactive input"}}, 1)
    if os.environ.get("MOCK_STALL") == S["agents"].get(name):
        S.setdefault("pending", {})[name] = args[3]
        out({"error": {"code": "agent_prompt_stalled", "message": "no working state within 5000 ms"}}, 1)
    if os.environ.get("MOCK_BLOCK") == S["agents"].get(name) and name not in S.setdefault("was_blocked", []):
        S["was_blocked"].append(name)
        blocked[name] = [args[3], 0]
        agent_out(name, "blocked")
    fake_agent(name, args[3])
    agent_out(name, "idle")
elif args[:2] == ["agent", "send-keys"]:
    text = S.get("pending", {}).pop(args[2], None)
    if text and args[3].lower() == "enter":
        fake_agent(args[2], text)
    out({"result": {}})
elif args[:2] == ["agent", "read"]:
    save_state()
    print("PRINTFORGE_OK (mock)" + (" | Do you want to proceed? 1. Yes" if args[2] in blocked else ""))
else:
    out({"result": {}})
