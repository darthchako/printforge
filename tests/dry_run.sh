#!/usr/bin/env bash
# Run a whole job with a fake herdr (no LLM calls, no tokens spent). The fake
# agents use the real tools on a demo figure. Use it after editing run_job.sh,
# lib.sh or the prompts to check the flow still works.
#   bash tests/dry_run.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
export MOCK_DIR; MOCK_DIR="$(mktemp -d)"
mkdir -p "$MOCK_DIR/bin"; cp tests/mock_herdr "$MOCK_DIR/bin/herdr"; chmod +x "$MOCK_DIR/bin/herdr"
ID="$(./pf new --desc "DRY RUN demo figure" --colors kmeans --name dry-run)"
PATH="$MOCK_DIR/bin:$PATH" HERDR_ENV=1 PF_SLICE=0 bash herdr/run_job.sh "jobs/$ID"
echo; echo "Result: jobs/$ID (delete it when done). herdr calls logged in $MOCK_DIR/mock_calls.log"
# keep the scoreboard clean
grep -v ",$ID," knowledge/runs.csv > "$MOCK_DIR/runs.csv" && cp "$MOCK_DIR/runs.csv" knowledge/runs.csv
