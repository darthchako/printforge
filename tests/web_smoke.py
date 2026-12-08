#!/usr/bin/env python3
"""Smoke test for the web UI (web/server.py): no browser, no herdr, no jobs run.

  python tests/web_smoke.py

Checks the comment-keeping config editor on copies of config/*.md (the real files are
never written), and the HTTP guards (Host header, X-PrintForge header, path escapes).
"""
import json
import shutil
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "web"))
import server  # noqa: E402

problems = []


def expect(cond, what):
    print(("ok    " if cond else "FAIL  ") + what)
    if not cond:
        problems.append(what)


def config_checks(tmp: Path):
    for n in server.CONFIGS:
        shutil.copy2(ROOT / "config" / f"{n}.md", tmp / f"{n}.md")
    server.CONFIGS = {n: tmp / f"{n}.md" for n in server.CONFIGS}
    server.BACKUPS = tmp / "backups"
    p = server.config_payload()
    expect(all(not p[n]["error"] for n in server.CONFIGS), "config blocks parse")
    paths = {".".join(f["path"]) for f in p["models"]["fields"]}
    expect({"roles.judge", "roles.council", "agents.claude.args"} <= paths, "models fields found")
    before = (tmp / "models.md").read_text(encoding="utf-8").splitlines()
    judge = p["models"]["data"]["roles"]["judge"]
    other = next(k for k in p["models"]["data"]["agents"] if k != judge)
    server.set_config_value("models", ["roles", "judge"], other)
    after = (tmp / "models.md").read_text(encoding="utf-8").splitlines()
    changed = [(a, b) for a, b in zip(before, after) if a != b]
    expect(len(before) == len(after) and len(changed) == 1, "a set changes exactly one line")
    expect(bool(changed) and "#" in changed[0][1] and changed[0][0].split("#")[1] == changed[0][1].split("#")[1],
           "the line keeps its comment")
    for file, path, val in (("models", ["roles", "judge"], "nobody"), ("printer", ["printer", "nozzle_mm"], "x"),
                            ("printer", ["materials", "PLA"], 1)):
        try:
            server.set_config_value(file, path, val)
            expect(False, f"refuses {'.'.join(path)} = {val!r}")
        except server.ApiError:
            expect(True, f"refuses {'.'.join(path)} = {val!r}")
    expect(server.split_comment('"#FFF"  # c') == ('"#FFF"', "# c"), "a # inside quotes is not a comment")


def http_checks():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    port = httpd.server_address[1]
    server.Handler.allowed_hosts = {f"127.0.0.1:{port}"}
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"

    def call(path, method="GET", headers=None, body=None):
        req = urllib.request.Request(base + path, method=method, headers=headers or {}, data=body)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    expect(call("/")[0] == 200 and b"PrintForge" in call("/")[1], "serves the page")
    st, body = call("/api/config")
    expect(st == 200 and "models" in json.loads(body), "GET /api/config")
    expect(call("/api/overview")[0] == 200, "GET /api/overview")
    expect(call("/api/settings", "POST", body=b"{}")[0] == 403, "POST without X-PrintForge is refused")
    expect(call("/api/overview", headers={"Host": "evil.example"})[0] == 403, "foreign Host header is refused")
    expect(call("/api/raw/jobs/x/..%2F..%2Fpf.py")[0] in (403, 404), "path escape is refused")
    httpd.shutdown()


def main():
    with tempfile.TemporaryDirectory() as tmp:
        config_checks(Path(tmp))
        http_checks()          # still on the copies
    print(f"\n{'web smoke test passed' if not problems else f'{len(problems)} check(s) failed'}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
