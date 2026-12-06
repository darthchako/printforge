#!/usr/bin/env python3
"""PrintForge command line. On Windows run it through pf.ps1, elsewhere through ./pf.

  pf new  [--image F]... [--file F]... [--note F TEXT]... [--desc TEXT] [--size TEXT]
          [--colors ask|off|palette|kmeans] [--material PLA] [--name SLUG]
  pf go   (same options as new)     create a job and run it
  pf run  <job-id>                  run or resume a job (inside a herdr pane)
  pf answer <job-id> "TEXT"         answer the judge's questions, then resume
  pf status                         list jobs and their status
  pf follow [job-id]                live view of a job (default: the newest); Ctrl+C to stop
  pf watch                          process folders dropped into inbox/
  pf feedback <job-id> "TEXT" [--photo F]   record how the print went
  pf learn <job-id>                 re-run the retrospective (after feedback)
  pf agents [--enable NAME] [--disable NAME]   list models / switch one on or off
  pf setup                          one-time: link skills for Claude Code, create folders
  pf selftest [--tools]             check tools, herdr and every agent
  pf dryrun                         whole job with a fake herdr, no tokens
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "herdr"))
sys.path.insert(0, str(ROOT / "tools"))
import pflib  # noqa: E402,F401  (sets UTF-8 console output)

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}
MODEL_EXT = {".stl", ".3mf", ".step", ".stp", ".obj", ".glb", ".ply"}
REF_EXT = {".pdf", ".svg", ".dxf", ".txt", ".csv"}   # drawings, datasheets, notes


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:30] or "model"


def new_job(images=(), files=(), desc="", size="", colors="", material="", name="", notes=None):
    """notes: {file name: what this file is for}, e.g. {"rail.jpg": "the real rail, measure it"}."""
    if not (desc or name or images or files):
        raise SystemExit("give at least --desc, --image or --file")
    notes = {Path(k).name.lower(): v for k, v in (notes or {}).items()}
    unknown = set(notes) - {Path(f).name.lower() for f in [*images, *files]}
    if unknown:
        raise SystemExit(f"--note given for files that are not inputs: {', '.join(sorted(unknown))}")
    job_id = f"{datetime.now():%Y%m%d-%H%M%S}-{slug(name or desc or 'model')}"
    job = ROOT / "jobs" / job_id
    (job / "input").mkdir(parents=True)
    copied = []  # (name in job, original name)
    for f in [*images, *files]:
        f = Path(f)
        if not f.is_file():
            raise SystemExit(f"input file not found: {f}")
        dest = job / "input" / f.name
        n = 2
        while dest.exists():  # two inputs with the same name: keep both
            dest = job / "input" / f"{f.stem}-{n}{f.suffix}"
            n += 1
        shutil.copy2(f, dest)
        copied.append((dest.name, f.name))
    lines = [f"# Request {job_id}", ""]
    lines += [f"{k}: {v}" for k, v in (("size", size), ("colors", colors), ("material", material)) if v]
    lines += ["", "## Description", "", desc or "(none - work from the input files)", "", "## Input files", ""]
    if copied:
        lines += ["What each file is for (as the person said; files without a note: work out their role).", ""]
    for job_name, orig in sorted(copied):
        note = notes.get(orig.lower())
        lines.append(f"- input/{job_name}" + (f" - {note}" if note else ""))
    (job / "request.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return job_id


def run_job(job_id):
    import conductor
    conductor.require_herdr_env()
    try:
        conductor.Job(ROOT / "jobs" / job_id).run()
    except conductor.JobFailed:
        return 1
    return 0


def drop_phase(job_id, phase):
    st = ROOT / "jobs" / job_id / ".state"
    if st.exists():
        st.write_text("".join(l + "\n" for l in st.read_text(encoding="utf-8").split() if l != phase), encoding="utf-8")


def cmd_status():
    for j in sorted((ROOT / "jobs").glob("*/")):
        if (j / "request.md").exists():
            s = (j / "STATUS").read_text(encoding="utf-8") if (j / "STATUS").exists() else "new"
            print(f"{j.name:<45} {s}")


def cmd_follow(job_id=None):
    jobs = sorted(p for p in (ROOT / "jobs").glob("*/") if (p / "request.md").exists())
    if not jobs:
        print("no jobs yet")
        return 1
    job = (ROOT / "jobs" / job_id) if job_id else jobs[-1]
    print(f"following {job.name}  (Ctrl+C stops watching; the job keeps running)\n")
    seen, log_pos, last_status = {}, 0, None
    labels = {"plans": "plan", "critiques": "critique", "qa": "QA verdict", "out": "output"}
    while True:
        logf = job / "conductor.log"
        if logf.exists():
            with open(logf, encoding="utf-8", errors="replace") as fh:
                fh.seek(log_pos)
                chunk = fh.read()
                log_pos = fh.tell()
            for line in chunk.splitlines():
                print(line)
        for f in sorted(job.rglob("*")):
            if not f.is_file() or f.name in ("conductor.log", ".state", "STATUS", "agents.txt") or "work" in f.parts[len(job.parts):-1]:
                continue
            m = f.stat().st_mtime
            if seen.get(f) != m:
                if f in seen or seen.get("_ready"):
                    rel = f.relative_to(job).as_posix()
                    kind = labels.get(f.relative_to(job).parts[0], "file")
                    print(f"           + {kind}: {rel}")
                    if f.parent.name == "qa" and f.suffix == ".md":
                        first = f.read_text(encoding="utf-8", errors="replace").splitlines()[:1]
                        print(f"             {first[0] if first else ''}")
                seen[f] = m
        seen["_ready"] = True
        st = (job / "STATUS").read_text(encoding="utf-8").strip() if (job / "STATUS").exists() else ""
        if st != last_status:
            last_status = st
            if st.startswith(("done", "FAILED", "waiting")):
                print(f"\n==> {st}")
                if (job / "out" / "preview.png").exists():
                    print(f"    preview: {job / 'out' / 'preview.png'}")
                return 0
        time.sleep(2)


def folder_is_quiet(d: Path, seconds=15):
    now = time.time()
    return all(now - f.stat().st_mtime > seconds for f in d.rglob("*") if f.is_file())


def cmd_watch():
    inbox = ROOT / "inbox"
    done = inbox / ".done"
    done.mkdir(parents=True, exist_ok=True)
    print(f"watching {inbox} (Ctrl+C to stop)")
    while True:
        for d in sorted(p for p in inbox.iterdir() if p.is_dir() and not p.name.startswith(".")):
            req = next((d / n for n in ("request.txt", "request.md") if (d / n).exists()), None)
            if not req or not folder_is_quiet(d):
                continue
            files = [f for f in d.iterdir() if f.is_file() and f != req]
            names = {f.name.lower() for f in files}
            opts, desc, notes = {}, [], {}
            for line in req.read_text(encoding="utf-8", errors="replace").splitlines():
                m = re.match(r"^(size|colors|material)\s*:\s*(.+)$", line, re.I)
                n = re.match(r"^\s*([^:]+\.[A-Za-z0-9]{2,5})\s*:\s*(.+)$", line)
                if m:
                    opts[m.group(1).lower()] = m.group(2).strip()
                elif n and n.group(1).strip().lower() in names:   # "photo.jpg: what it shows"
                    notes[n.group(1).strip()] = n.group(2).strip()
                else:
                    desc.append(line)
            job_id = new_job(images=[f for f in files if f.suffix.lower() in IMAGE_EXT],
                             files=[f for f in files if f.suffix.lower() in MODEL_EXT | REF_EXT],
                             desc="\n".join(desc).strip(), name=d.name, notes=notes, **opts)
            shutil.move(str(d), str(done / f"{d.name}-{job_id}"))
            print(f"new job {job_id}")
            if run_job(job_id):
                print(f"job {job_id} failed - see jobs/{job_id}/STATUS")
        time.sleep(10)


def cmd_setup():
    """Link .claude/skills -> skills (a junction on Windows, needs no admin rights;
    a self-refreshing copy on drives that cannot hold links, such as exFAT)."""
    for d in ("jobs", "inbox", ".claude"):
        (ROOT / d).mkdir(exist_ok=True)
    how = pflib.link_skills()
    if how == "kept":
        print("skills already linked for Claude Code")
    print("setup done")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="pf", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("new", "go"):
        p = sub.add_parser(name)
        p.add_argument("--image", action="append", default=[])
        p.add_argument("--file", action="append", default=[])
        p.add_argument("--desc", default="")
        p.add_argument("--size", default="")
        p.add_argument("--colors", default="", choices=["", "ask", "off", "palette", "kmeans"])
        p.add_argument("--material", default="")
        p.add_argument("--name", default="")
        p.add_argument("--note", nargs=2, action="append", default=[], metavar=("FILE", "TEXT"),
                       help='what an input file is for, e.g. --note rail.jpg "the real rail; measure it"')
    sub.add_parser("run").add_argument("job")
    p = sub.add_parser("answer"); p.add_argument("job"); p.add_argument("text")
    sub.add_parser("status")
    sub.add_parser("follow").add_argument("job", nargs="?")
    sub.add_parser("watch")
    p = sub.add_parser("feedback"); p.add_argument("job"); p.add_argument("text"); p.add_argument("--photo")
    sub.add_parser("learn").add_argument("job")
    p = sub.add_parser("agents")
    p.add_argument("--enable", action="append", default=[])
    p.add_argument("--disable", action="append", default=[])
    sub.add_parser("setup")
    sub.add_parser("selftest").add_argument("--tools", action="store_true")
    sub.add_parser("dryrun")
    a = ap.parse_args(argv)

    if a.cmd in ("new", "go"):
        job_id = new_job(a.image, a.file, a.desc, a.size, a.colors, a.material, a.name,
                         notes={f: t for f, t in a.note})
        print(job_id)
        return run_job(job_id) if a.cmd == "go" else 0
    if a.cmd == "run":
        return run_job(a.job)
    if a.cmd == "answer":
        job = ROOT / "jobs" / a.job
        stamp = f"{datetime.now():%Y-%m-%d}"
        with open(job / "ANSWERS.md", "a", encoding="utf-8") as fh:
            fh.write(f"## Answers ({stamp})\n\n{a.text}\n\n")
        with open(job / "request.md", "a", encoding="utf-8") as fh:
            fh.write(f"\n## Answers to the judge's questions\n\n{a.text}\n")
        drop_phase(a.job, "judge")
        return run_job(a.job)
    if a.cmd == "status":
        return cmd_status()
    if a.cmd == "follow":
        try:
            return cmd_follow(a.job)
        except KeyboardInterrupt:
            print("\nstopped watching (the job keeps running)")
            return 0
    if a.cmd == "watch":
        return cmd_watch()
    if a.cmd == "feedback":
        job = ROOT / "jobs" / a.job
        (job / "feedback").mkdir(exist_ok=True)
        if a.photo:
            shutil.copy2(a.photo, job / "feedback" / Path(a.photo).name)
        stamp = f"{datetime.now():%Y-%m-%d}"
        with open(job / "feedback.md", "a", encoding="utf-8") as fh:
            fh.write(f"## Print feedback ({stamp})\n\n{a.text}\n\n")
        with open(ROOT / "knowledge" / "print-feedback.md", "a", encoding="utf-8") as fh:
            fh.write(f"- [{stamp}] {a.job}: {a.text}\n")
        print(f"Recorded. Run 'pf learn {a.job}' inside herdr to turn it into learnings.")
        return 0
    if a.cmd == "learn":
        drop_phase(a.job, "retro")
        return run_job(a.job)
    if a.cmd == "agents":
        for n in a.enable:
            pflib.set_agent_enabled(n, True)
        for n in a.disable:
            pflib.set_agent_enabled(n, False)
        models = pflib.models_cfg()
        on = pflib.enabled_agents(models)
        roles = models.get("roles", {})
        for k, v in (models.get("agents") or {}).items():
            print(f"  {'on ' if k in on else 'off'}  {k:<10} kind={v.get('kind')}")
        council = [k for k in roles.get("council", []) if k in on]
        print(f"\ncouncil: {', '.join(council) or '(none)'}   judge: {roles.get('judge')}   "
              f"qa: {roles.get('qa')} (fallback {roles.get('qa_fallback')})   librarian: {roles.get('librarian')}")
        for role in ("judge", "qa", "librarian"):
            if roles.get(role) and roles.get(role) not in on:
                print(f"  note: {role} '{roles.get(role)}' is off; the conductor will use another enabled agent")
        if len(on) < 2:
            print("  note: with fewer than 2 models there is no debate and QA checks its own work")
        return 0
    if a.cmd == "setup":
        return cmd_setup()
    if a.cmd == "selftest":
        import selftest
        return selftest.main(["--tools"] if a.tools else [])
    if a.cmd == "dryrun":
        sys.path.insert(0, str(ROOT / "tests"))
        import dry_run
        return dry_run.main()


if __name__ == "__main__":
    sys.exit(main() or 0)
