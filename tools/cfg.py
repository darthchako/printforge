#!/usr/bin/env python3
"""Read a value from the YAML block of a config markdown file (for shell scripts).

  python tools/cfg.py config/models.md roles.judge          -> claude
  python tools/cfg.py config/models.md roles.council        -> claude codex gemini
  python tools/cfg.py config/models.md agents.codex.args    -> --full-auto
  python tools/cfg.py jobs/x/plan.json builder              -> codex   (JSON files work too)
Lists print space-separated, dicts print as JSON, missing keys print nothing.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pflib  # noqa: E402


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    path, key = sys.argv[1], sys.argv[2]
    data = json.loads(Path(path).read_text(encoding="utf-8")) if path.endswith(".json") else pflib.read_md_yaml(path)
    for k in key.split("."):
        if isinstance(data, dict) and k in data:
            data = data[k]
        else:
            return
    if isinstance(data, list):
        print(" ".join(str(x) for x in data))
    elif isinstance(data, dict):
        print(json.dumps(data))
    elif isinstance(data, bool):
        print("true" if data else "false")
    else:
        print(data)


if __name__ == "__main__":
    main()
