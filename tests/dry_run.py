#!/usr/bin/env python3
"""Run a whole job with a fake herdr: no AI, no tokens. The fake agents use the
real tools on a demo figure, and QA fails the first build on purpose so the fix
loop runs. Then the human review is played: one revision round (with an image),
one re-plan round, approve. Use it after editing the conductor or the prompts.

  pf dryrun          (or: python tests/dry_run.py)

Environment: MOCK_REVIEW=off (no review step), MOCK_RESUME=1 (re-run from the
build phase at the end), MOCK_STALL / MOCK_BLOCK (see tests/mock_herdr.py).
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "herdr"))


def main():
    import pf
    import conductor

    mock_dir = str(conductor.results_dir("dryrun"))
    os.environ.update({
        "MOCK_DIR": mock_dir,
        "PF_ROOT_FOR_MOCK": str(ROOT),
        "PF_HERDR": json.dumps([sys.executable, str(ROOT / "tests" / "mock_herdr.py")]),
        "HERDR_ENV": "1",
        "PF_SLICE": "0",
    })
    review = os.environ.get("MOCK_REVIEW", "on")
    runs = ROOT / "knowledge" / "runs.csv"
    before = runs.read_text(encoding="utf-8") if runs.exists() else None
    job_id = pf.new_job(desc="DRY RUN demo figure", colors="kmeans", name="dry-run", review=review)
    job = ROOT / "jobs" / job_id
    problems = []

    def run(label):
        print(f"\n--- {label} ---\n")
        conductor.Job(job).run()
        return (job / "STATUS").read_text(encoding="utf-8")

    def expect(cond, what):
        if not cond:
            problems.append(what)
            print(f"CHECK FAILED: {what}")

    try:
        st = run("first run")
        if review != "off":
            expect(st.startswith("waiting: review") and (job / "REVIEW.md").exists(),
                   "first run should stop at the review with REVIEW.md")
            pf.add_review_round(job_id, "Make the ears bigger, keep the rest.", images=[job / "out" / "preview.png"])
            st = run("review round 1: revise")
            expect(st.startswith("waiting: review"), "after round 1 the job should wait for review again")
            expect((job / "review" / "round-1.done").exists(), "round 1 should be marked done")
            expect((job / "review" / "round-1" / "preview.png").exists(), "round 1 image should be copied")
            expect((job / "qa" / "iter-3.md").exists(), "round 1 QA should continue the numbering (iter-3)")
            pf.add_review_round(job_id, "Wrong approach: trace the outline instead.", replan=True)
            st = run("review round 2: re-plan")
            expect((job / "plans" / "plan-before-round-2.md").exists(), "re-plan should keep the old plan")
            expect(st.startswith("waiting: review"), "after round 2 the job should wait for review again")
            pf.approve(job_id, "looks good")
            st = run("approved")
        expect(st.startswith("done: QA PASS"), f"job should end with QA PASS, got: {st}")
        if os.environ.get("MOCK_RESUME") == "1":
            # roll back to "judge done" and run again: the second run must close the first
            # run's workspace (agents from an old run are never reused) and pass again
            (job / ".state").write_text("council\njudge\n", encoding="utf-8")
            st = run("MOCK_RESUME: again from the build phase")
            calls = (Path(mock_dir) / "mock_calls.log").read_text(encoding="utf-8")
            expect("workspace close" in calls, "the resumed run should close the earlier workspace")
            expect(st.startswith("done: QA PASS"), f"resumed job should end with QA PASS, got: {st}")
    except conductor.JobFailed as e:
        problems.append(f"job failed: {e}")
    finally:
        if before is not None:  # keep the real scoreboard clean
            runs.write_text(before, encoding="utf-8")
    print(f"\nResult: jobs/{job_id}  (delete that folder when done)")
    print(f"herdr calls the conductor made: {Path(mock_dir) / 'mock_calls.log'}")
    print("DRY RUN OK" if not problems else f"DRY RUN FAILED: {len(problems)} check(s): " + "; ".join(problems))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
