#!/usr/bin/env python3
"""Check that everything PrintForge needs works on this machine.

  pf selftest            tools + herdr + every agent in config/models.md
  pf selftest --tools    only the Python pipeline (no herdr needed)
"""
from __future__ import annotations

import importlib
import json
import os
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "herdr"))
import pflib  # noqa: E402

counts = {"ok": 0, "bad": 0}


def ok(msg):
    print(f"  [ok]   {msg}")
    counts["ok"] += 1


def bad(msg):
    print(f"  [FAIL] {msg}")
    counts["bad"] += 1


def info(msg):
    print(f"  [--]   {msg}")


def tool(*args):
    r = subprocess.run([sys.executable, *map(str, args)], cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return r.returncode, (r.stderr or r.stdout).strip()


def check_tools():
    print("1. Python pipeline")
    missing = [m for m in ("numpy", "matplotlib", "PIL", "yaml", "scipy", "sklearn") if not _has(m)]
    ok("core packages") if not missing else bad(f"missing {missing}: pip install -r requirements.txt")
    ok("trimesh (GLB/OBJ import, repair)") if _has("trimesh") else bad(
        "trimesh missing: pip install \"trimesh[easy]\" (needed for GLB files from 3D generators)")
    import conductor
    t = conductor.results_dir("selftest")
    o = t / "o"
    steps = [
        ("tools/demo_mesh.py", "--out-dir", t),
        ("tools/trace_outline.py", t / "figure.ply", "--view", "front", "--height", "60", "--out", t / "outline.json",
         "--preview", t / "outline.png"),
        ("tools/mesh_check.py", t / "figure.ply", "--repair", "--orient", "auto", "--target-height", "70",
         "--export", t / "s.ply", "--out", t / "r.json"),
        ("tools/reduce_colors.py", t / "s.ply", "--mode", "palette", "--subdivide", "1.5", "--out-dir", o),
        ("tools/make_3mf.py", o / "colored.ply", "--out", o / "model.3mf"),
        ("tools/render_views.py", o / "colored.ply", "--colors", "--out-dir", o),
        ("tools/print_params.py", t / "r.json", "--job-type", "multicolor_figure", "--palette", o / "palette.json",
         "--out-dir", o),
    ]
    for s in steps:
        code, err = tool(*s)
        if code not in (0, 3):
            bad(f"{s[0]} failed: {err[-300:]}")
            break
    else:
        ok(f"demo figure -> outline -> check -> colours -> 3MF -> preview -> params  ({o / 'preview.png'})")
    info("openscad found") if shutil.which("openscad") else info("openscad not found (optional, for OpenSCAD builds)")
    info("build123d found") if _has("build123d") else info("build123d not found (optional, recommended for CAD)")
    binary = pflib.printer_cfg().get("printer", {}).get("slicer", {}).get("binary", "")
    if binary and (Path(binary).exists() or shutil.which(binary)):
        ok(f"slicer: {binary}")
    else:
        info(f"slicer '{binary}' not found (optional: jobs then stop at a 3MF you open in Bambu Studio)")


def _has(mod):
    try:
        importlib.import_module(mod)
        return True
    except Exception:
        return False


def check_herdr():
    import conductor
    print("2. herdr")
    herdr_vars = {k: v for k, v in os.environ.items() if k.startswith("HERDR")}
    info(f"HERDR_* variables in this pane: {herdr_vars or 'none'}")
    reachable, how = conductor.herdr_reachable()
    if not reachable:
        bad(f"cannot reach herdr ({how}) - start herdr and run this from one of its panes")
        return
    ok(f"herdr reachable: {how}")
    h = conductor.Herdr(180_000)
    try:
        ws, _ = h.workspace_create()
        ok(f"workspace create -> {ws}") if ws else bad("workspace create returned no id (fix Herdr.workspace_create)")
        pane = h.tab_create(ws)
        ok(f"tab create -> {pane}") if pane else bad("tab create returned no pane id (fix Herdr.tab_create)")
    except conductor.HerdrError as e:
        bad(f"{e}  -> fix the Herdr class in herdr/conductor.py")
        return
    print(f"3. agents (each must run a python command and write its output to a file; pane shell: {h.shell})")
    judge = str(pflib.models_cfg().get("roles", {}).get("judge", ""))
    out_dir = conductor.results_dir("selftest-agents")
    def show_screen(pane):
        text = h.pane_read(pane, 20).strip().splitlines()[-12:]
        print("         what its tab shows (last lines):")
        for line in text:
            print(f"         | {line[:110]}")

    all_agents = pflib.models_cfg().get("agents", {})
    enabled = pflib.enabled_agents()
    for key in all_agents:
        if key not in enabled:
            info(f"{key}: disabled in config/models.md (skipped)")
    for key, spec in enabled.items():
        name = f"selftest-{key}-{random.randint(1000, 9999)}"
        cmd_name = spec.get("command", key)
        exe = shutil.which(cmd_name)
        info(f"{key}: command '{cmd_name}' {'found at ' + exe if exe else 'NOT on PATH in this window'}")
        p = None
        try:
            p = h.tab_create(ws)
            h.enter_project(p)
            time.sleep(1.5)
            h.agent_start(name, spec["kind"], p, spec.get("args") or [])
        except conductor.HerdrError as e:
            if "agent_not_ready" in str(e):
                bad(f"{key}: started but is waiting at a question (login, trust folder, mode opt-in...)")
                show_screen(p)
                print(f"         -> answer it once in that herdr tab, or run `{cmd_name} {' '.join(spec.get('args') or [])}`")
                print(f"            by hand once in {ROOT}. Then run the self-test again.")
                continue
            bad(f"{key}: could not start (kind '{spec['kind']}'): {e}")
            if p:
                show_screen(p)
            if exe:
                kinds = h.call("agent", "start", "--help", check=False)
                text = kinds.get("raw") or json.dumps(kinds)
                lines = [l for l in text.splitlines() if "kind" in l.lower() or "possible" in l.lower()]
                print(f"         -> '{cmd_name}' is installed, so the kind '{spec['kind']}' may be wrong. "
                      "herdr agent start --help says:")
                for l in (lines or text.splitlines())[:12]:
                    print(f"            {l[:110]}")
                print(f"            Put the right kind under agents.{key}.kind in config/models.md.")
            if not exe:
                print(f"         -> '{cmd_name}' is not installed or not on herdr's PATH. Check in a NEW PowerShell window")
                print(f"            with: Get-Command {cmd_name}. Not found -> install it (see guide step 1).")
                print("            Found there -> quit herdr completely and start it again, so its panes get the new PATH.")
            continue
        # Same mechanism as real jobs: the agent must run a tool AND write a file, without
        # asking. (Writing alone passes in acceptEdits mode, yet every real build runs python.)
        target = out_dir / f"{key}.ok"
        rel = target.relative_to(ROOT).as_posix()
        state = h.agent_prompt(name, f"Create the file {rel} containing exactly the text PRINTFORGE_OK followed by "
                                     "a space and the output of this command: "
                                     "python tools/cfg.py config/models.md roles.judge  "
                                     "Do nothing else, then reply DONE.")
        deadline = time.time() + 180
        while time.time() < deadline and not target.exists() and state != "blocked":
            time.sleep(3)
            state = h.agent_state(name)
        text = target.read_text(encoding="utf-8", errors="replace") if target.exists() else ""
        if "PRINTFORGE_OK" in text and judge in text:
            ok(f"{key} ({spec['kind']}) ran python and wrote {rel} [state: {state}]")
        elif state == "blocked":
            bad(f"{key} ({spec['kind']}) stopped at a permission/question dialog: jobs would stall here")
            show_screen(p)
            print(f"         -> its args {spec.get('args') or []} do not let it run commands unattended. Use an")
            print("            auto mode in config/models.md (claude: --permission-mode auto, agy: --mode auto).")
        elif "PRINTFORGE_OK" in text:
            bad(f"{key} ({spec['kind']}) wrote {rel} but without the command output ({text.strip()[:80]!r})")
        else:
            bad(f"{key} ({spec['kind']}) did not write {rel} within 3 min (state: {state})")
            print(f"         herdr's reply to the prompt: {getattr(h, 'last_reply', '')[:300]}")
            show_screen(p)
        h.agent_stop(name)
    if counts["bad"]:
        print("\nIf an agent shows a 'trust this folder', login or update question above: open that tab in herdr,")
        print(f"answer it once, or run the CLI by hand once in {ROOT} and accept. Then run the self-test again.")
    if counts["bad"]:
        print(f"\nThe selftest workspace ({ws}) stays open so you can look at the agents; close it in herdr when done.")
    else:
        h.workspace_close(ws)
        print(f"\nClosed the selftest workspace ({ws}).")


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    check_tools()
    if "--tools" not in argv:
        check_herdr()
    print(f"\n{counts['ok']} ok, {counts['bad']} failed")
    return 1 if counts["bad"] else 0


if __name__ == "__main__":
    sys.exit(main())
