#!/usr/bin/env python3
"""PrintForge command line. On Windows run it through pf.ps1, elsewhere through ./pf.

  pf new  [--image F]... [--file F]... [--note F TEXT]... [--desc TEXT] [--size TEXT]
          [--colors ask|off|palette|kmeans] [--material PLA] [--name SLUG] [--review on|off]
  pf go   (same options as new)     create a job and run it
  pf run  <job-id>                  run or resume a job (inside a herdr pane)
  pf answer <job-id> "TEXT"         answer the judge's questions, then resume
  pf review [job]                   show what to review (REVIEW.md) and open the preview
  pf approve <job> ["TEXT"]         accept the design: the job finishes (3MF, slice, summary)
  pf revise <job> "TEXT" [--image F]... [--replan]
                                    send the design back with your feedback (--replan: the
                                    judge makes a new plan); the job pauses for review again
                                    (<job>: full id, any unique part of it, or "last")
  pf status                         list jobs and their status
  pf follow [job-id]                live view of a job (default: the newest); Ctrl+C to stop
  pf watch                          process folders dropped into inbox/
  pf feedback <job-id> "TEXT" [--photo F]   record how the print went
  pf learn <job-id>                 re-run the retrospective (after feedback)
  pf agents [--enable NAME] [--disable NAME]   list models / switch one on or off
  pf setup                          one-time: link skills for Claude Code, create folders
  pf selftest [--tools]             check tools, herdr and every agent
  pf dryrun                         whole job with a fake herdr, no tokens
  pf web [--port 8765] [--no-open] [--mock]
                                    web UI: run jobs, watch agents live, review, edit config
                                    (--mock: fake herdr, no tokens, to try it out)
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


def new_job(images=(), files=(), desc="", size="", colors="", material="", name="", notes=None, review=""):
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
    lines += [f"{k}: {v}" for k, v in (("size", size), ("colors", colors), ("material", material), ("review", review)) if v]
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


REVIEW_PHASES = ("review", "finalize", "summary", "metrics", "retro")


def resolve_job(arg):
    """A job id from: the full id, any unique part of it, or "last" (the newest job)."""
    jobs = sorted(p.name for p in (ROOT / "jobs").glob("*/") if (p / "request.md").exists())
    if not jobs:
        raise SystemExit("no jobs yet")
    if arg in (None, "", "last"):
        return jobs[-1]
    if arg in jobs:
        return arg
    hits = [j for j in jobs if arg.lower() in j.lower()]
    if len(hits) == 1:
        return hits[0]
    raise SystemExit(f"'{arg}' matches {len(hits)} jobs" + (": " + ", ".join(hits) if hits else "")
                     + ". Give more of the job id (see: pf status).")


def refuse_if_running(job_id):
    st = ROOT / "jobs" / job_id / "STATUS"
    if st.exists() and st.read_text(encoding="utf-8").startswith("running"):
        raise SystemExit(f"{job_id} is still running. Wait until it asks for review "
                         "(or, if its conductor really stopped, run: pf run " + job_id + ")")


def herdr_first():
    """Check herdr before recording anything, so a failed start leaves no half-done round."""
    import conductor
    conductor.require_herdr_env()


def add_review_round(job_id, text, images=(), replan=False):
    """Write review/round-<n>.md (+ images in review/round-<n>/) and reopen the job from
    the review phase. Works on a job waiting for review and on a finished job."""
    rdir = ROOT / "jobs" / job_id / "review"
    rdir.mkdir(exist_ok=True)
    nums = [int(p.stem.split("-")[1]) for p in rdir.glob("round-*.md") if p.stem.split("-")[1].isdigit()]
    n = max(nums, default=0) + 1
    lines = [f"# Review round {n} ({datetime.now():%Y-%m-%d %H:%M})", f"mode: {'replan' if replan else 'revise'}",
             "", text.strip(), ""]
    if images:
        (rdir / f"round-{n}").mkdir(exist_ok=True)
        lines.append("Images:")
        for img in images:
            src = Path(img)
            if not src.exists():
                raise SystemExit(f"{img} not found")
            shutil.copy2(src, rdir / f"round-{n}" / src.name)
            lines.append(f"- review/round-{n}/{src.name}")
    (rdir / f"round-{n}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (rdir / "APPROVED").unlink(missing_ok=True)
    for ph in REVIEW_PHASES:
        drop_phase(job_id, ph)
    return n


def approve(job_id, text=""):
    rdir = ROOT / "jobs" / job_id / "review"
    rdir.mkdir(exist_ok=True)
    (rdir / "APPROVED").write_text(f"approved {datetime.now():%Y-%m-%d %H:%M}\n{text.strip()}\n", encoding="utf-8")


def cmd_review(job_id, open_files=True):
    job = ROOT / "jobs" / job_id
    st = (job / "STATUS").read_text(encoding="utf-8").strip() if (job / "STATUS").exists() else "new"
    print(f"{job_id}: {st}\n")
    if (job / "REVIEW.md").exists() and st.startswith("waiting: review"):
        print((job / "REVIEW.md").read_text(encoding="utf-8"))
    else:
        print(f"preview: {job / 'out' / 'preview.png'}")
        print(f"Not waiting for review, but you can still send it back: "
              f'.\\pf.ps1 revise {job_id} "what to change"')
    preview = job / "out" / "preview.png"
    if open_files and preview.exists() and hasattr(os, "startfile"):
        os.startfile(preview)  # Windows: opens in the default image viewer
    return 0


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
                m = re.match(r"^(size|colors|material|review)\s*:\s*(.+)$", line, re.I)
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
        p.add_argument("--review", default="", choices=["", "on", "off"],
                       help="pause for your review before finishing (default: roles.human_review)")
    sub.add_parser("run").add_argument("job")
    p = sub.add_parser("answer"); p.add_argument("job"); p.add_argument("text")
    p = sub.add_parser("review"); p.add_argument("job", nargs="?"); p.add_argument("--no-open", action="store_true")
    p = sub.add_parser("approve"); p.add_argument("job"); p.add_argument("text", nargs="?", default="")
    p = sub.add_parser("revise"); p.add_argument("job"); p.add_argument("text")
    p.add_argument("--image", action="append", default=[], help="a sketch, photo or example (repeatable)")
    p.add_argument("--replan", action="store_true", help="wrong approach: the judge writes a new plan first")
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
    p = sub.add_parser("web")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-open", action="store_true")
    p.add_argument("--mock", action="store_true", help="fake herdr: no agents, no tokens")
    a = ap.parse_args(argv)

    if a.cmd in ("new", "go"):
        job_id = new_job(a.image, a.file, a.desc, a.size, a.colors, a.material, a.name,
                         notes={f: t for f, t in a.note}, review=a.review)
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
    if a.cmd == "review":
        return cmd_review(resolve_job(a.job), not a.no_open)
    if a.cmd == "approve":
        job_id = resolve_job(a.job)
        refuse_if_running(job_id)
        herdr_first()
        approve(job_id, a.text)
        print(f"approved {job_id}: finishing it (3MF, slice, summary, retrospective)")
        return run_job(job_id)
    if a.cmd == "revise":
        job_id = resolve_job(a.job)
        refuse_if_running(job_id)
        herdr_first()
        n = add_review_round(job_id, a.text, a.image, a.replan)
        print(f"{job_id}: review round {n} recorded ({'re-plan' if a.replan else 'revision'}); running it")
        return run_job(job_id)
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
    if a.cmd == "web":
        sys.path.insert(0, str(ROOT / "web"))
        import server
        return server.main(["--host", a.host, "--port", str(a.port), *(["--no-open"] if a.no_open else []),
                            *(["--mock"] if a.mock else [])])


if __name__ == "__main__":
    sys.exit(main() or 0)
