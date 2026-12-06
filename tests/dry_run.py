#!/usr/bin/env python3
"""Run a whole job with a fake herdr: no AI, no tokens. The fake agents use the
real tools on a demo figure, and QA fails the first build on purpose so the fix
loop runs. Use it after editing the conductor or the prompts.

  pf dryrun          (or: python tests/dry_run.py)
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
    runs = ROOT / "knowledge" / "runs.csv"
    before = runs.read_text(encoding="utf-8") if runs.exists() else None
    job_id = pf.new_job(desc="DRY RUN demo figure", colors="kmeans", name="dry-run")
    try:
        conductor.Job(ROOT / "jobs" / job_id).run()
        code = 0
        if os.environ.get("MOCK_RESUME") == "1":
            # resume test: roll back to "judge done", run again; the second run must close the
            # first run's workspace (agents from an old run are never reused) and pass again
            print("\n--- MOCK_RESUME: running the job again from the build phase ---\n")
            state = ROOT / "jobs" / job_id / ".state"
            state.write_text("council\njudge\n", encoding="utf-8")
            conductor.Job(ROOT / "jobs" / job_id).run()
            calls = (Path(mock_dir) / "mock_calls.log").read_text(encoding="utf-8")
            if "workspace close" not in calls:
                print("RESUME CHECK FAILED: the second run did not close the first run's workspace")
                code = 1
            else:
                print("resume check ok: old workspace closed, fresh agents started")
    except conductor.JobFailed:
        code = 1
    finally:
        if before is not None:  # keep the real scoreboard clean
            runs.write_text(before, encoding="utf-8")
    print(f"\nResult: jobs/{job_id}  (delete that folder when done)")
    print(f"herdr calls the conductor made: {Path(mock_dir) / 'mock_calls.log'}")
    return code


if __name__ == "__main__":
    sys.exit(main())
