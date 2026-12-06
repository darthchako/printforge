#!/usr/bin/env python3
"""Generate a 3D mesh from an image or a text prompt with the backend set in
config/models.md (gen3d section).

  python tools/gen3d.py --image work/clean.png --out work/raw.glb [--texture]
  python tools/gen3d.py --prompt "stylised fox figurine, sitting" --out work/raw.glb
  python tools/gen3d.py --backend local --image work/clean.png --out work/raw.glb

Backends
  tripo_api  Tripo REST API v3 (needs TRIPO_API_KEY). Image: POST /files, then
             POST /generation/image-to-model; text: POST /generation/text-to-model;
             poll GET /tasks/{id}; download output.model_url (GLB).
             Docs: https://developers.tripo3d.com/en/docs/introduction
  meshy_api  Meshy REST API (needs MESHY_API_KEY). Endpoints follow Meshy's
             public OpenAPI v1/v2 docs; check docs.meshy.ai if a call fails and
             record any change in knowledge/LEARNINGS.md.
  command    any local generator (Hunyuan3D, TRELLIS 2, ComfyUI...) run as a
             shell command template with {image} {prompt} {out} placeholders.

Adding a backend (Rodin, ...): add a function `run_<type>(cfg, args)` and
a backend entry in config/models.md.
"""
from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import os
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pflib  # noqa: E402

MESHY = "https://api.meshy.ai/openapi"


def _http(method, url, key, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode())


def _poll(url, key, timeout_s=1800):
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        st = _http("GET", url, key)
        status = st.get("status")
        print(f"  {status} {st.get('progress', '')}", file=sys.stderr)
        if status == "SUCCEEDED":
            return st
        if status in ("FAILED", "CANCELED", "EXPIRED"):
            raise SystemExit(f"generation {status}: {st.get('task_error')}")
        time.sleep(10)
    raise SystemExit("generation timed out")


def run_meshy_api(cfg, a):
    key = os.environ.get(cfg.get("api_key_env", "MESHY_API_KEY"))
    if not key:
        raise SystemExit(f"set {cfg.get('api_key_env', 'MESHY_API_KEY')}")
    if a.image:
        mime = mimetypes.guess_type(a.image)[0] or "image/png"
        uri = f"data:{mime};base64," + base64.b64encode(Path(a.image).read_bytes()).decode()
        body = {"image_url": uri, "should_texture": bool(a.texture), "enable_pbr": False,
                "should_remesh": True, "target_polycount": a.polycount}
        if a.prompt:
            body["texture_prompt"] = a.prompt
        tid = _http("POST", f"{MESHY}/v1/image-to-3d", key, body)["result"]
        st = _poll(f"{MESHY}/v1/image-to-3d/{tid}", key)
    else:
        body = {"mode": "preview", "prompt": a.prompt, "should_remesh": True,
                "target_polycount": a.polycount}
        tid = _http("POST", f"{MESHY}/v2/text-to-3d", key, body)["result"]
        st = _poll(f"{MESHY}/v2/text-to-3d/{tid}", key)
        if a.texture:
            tid = _http("POST", f"{MESHY}/v2/text-to-3d", key,
                        {"mode": "refine", "preview_task_id": tid})["result"]
            st = _poll(f"{MESHY}/v2/text-to-3d/{tid}", key)
    url = st["model_urls"]["glb"]
    urllib.request.urlretrieve(url, a.out)
    return {"task_id": tid, "source_url": url}


# --------------------------------------------------------------------------- Tripo v3
def _tripo_json(method, url, key, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    return _tripo_read(req)


def _tripo_read(req):
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            j = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read().decode())
        except Exception:
            raise SystemExit(f"Tripo HTTP {e.code}: {e.reason}")
    if j.get("code", 0) != 0:
        raise SystemExit(f"Tripo error {j.get('code')}: {j.get('message')} {j.get('suggestion') or ''}".strip())
    return j.get("data", {})


def _tripo_upload(base, key, path: Path) -> str:
    boundary = "----PrintForge" + os.urandom(8).hex()
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{path.name}\"\r\n"
            f"Content-Type: {mime}\r\n\r\n").encode() + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(f"{base}/files", data=body, method="POST",
                                 headers={"Authorization": f"Bearer {key}",
                                          "Content-Type": f"multipart/form-data; boundary={boundary}"})
    return _tripo_read(req)["file_token"]


def run_tripo_api(cfg, a):
    key = os.environ.get(cfg.get("api_key_env", "TRIPO_API_KEY"))
    if not key:
        raise SystemExit(f"set {cfg.get('api_key_env', 'TRIPO_API_KEY')} (PowerShell: setx TRIPO_API_KEY \"...\", "
                         "then open a new window / restart herdr)")
    base = cfg.get("base_url", "https://openapi.tripo3d.ai/v3").rstrip("/")
    body = {
        "model": cfg.get("model", "v3.1-20260211"),
        "texture": bool(a.texture),      # colour only when the job needs it (multicolour)
        "pbr": False,                    # metallic/roughness maps are useless for printing
        "face_limit": a.polycount,
        "geometry_quality": cfg.get("geometry_quality", "standard"),
    }
    if a.texture:
        body["texture_quality"] = cfg.get("texture_quality", "standard")
    if a.image:
        token = _tripo_upload(base, key, Path(a.image))
        body["input"] = token
        if a.texture:
            body["orientation"] = "align_image"
        tid = _tripo_json("POST", f"{base}/generation/image-to-model", key, body)["task_id"]
    else:
        body["prompt"] = a.prompt
        tid = _tripo_json("POST", f"{base}/generation/text-to-model", key, body)["task_id"]
    print(f"  tripo task {tid}", file=sys.stderr)
    t0, poll_s = time.time(), float(cfg.get("poll_seconds", 3))
    while True:
        d = _tripo_json("GET", f"{base}/tasks/{tid}", key)
        status = d.get("status")
        print(f"  {status} {d.get('progress', '')}", file=sys.stderr)
        if status == "success":
            break
        if status in ("failed", "cancelled", "expired"):
            raise SystemExit(f"Tripo task {status}: error_code={d.get('error_code')} {d.get('error_msg', '')}")
        if time.time() - t0 > float(cfg.get("timeout_seconds", 1800)):
            raise SystemExit(f"Tripo task {tid} timed out")
        time.sleep(poll_s)
    url = d["output"]["model_url"]
    urllib.request.urlretrieve(url, a.out)
    return {"task_id": tid, "source_url": url, "credits_consumed": d.get("credits_consumed"),
            "preview_url": d.get("output", {}).get("rendered_image_url"), "request": body}


def run_command(cfg, a):
    q = (lambda x: subprocess.list2cmdline([x])) if os.name == "nt" else shlex.quote
    cmd = cfg["command"].format(image=q(a.image or ""), prompt=q(a.prompt or ""), out=q(a.out))
    print(f"$ {cmd}", file=sys.stderr)
    subprocess.run(cmd, shell=True, check=True)
    if not Path(a.out).exists():
        raise SystemExit(f"backend command did not write {a.out}")
    return {"command": cmd}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--image")
    ap.add_argument("--prompt")
    ap.add_argument("--out", required=True)
    ap.add_argument("--backend")
    ap.add_argument("--texture", action="store_true", help="request colour texture (multicolour jobs)")
    ap.add_argument("--polycount", type=int, default=150000)
    a = ap.parse_args(argv)
    if not a.image and not a.prompt:
        ap.error("give --image and/or --prompt")

    g = pflib.models_cfg().get("gen3d", {})
    name = a.backend or g.get("default")
    cfg = g.get("backends", {}).get(name)
    if not cfg:
        raise SystemExit(f"unknown gen3d backend '{name}' (see config/models.md)")
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    fn = globals().get(f"run_{cfg['type']}")
    if fn is None:
        raise SystemExit(f"backend type {cfg['type']} not implemented in tools/gen3d.py")
    t0 = time.time()
    info = fn(cfg, a)
    info.update({"backend": name, "seconds": round(time.time() - t0), "out": a.out})
    log = Path(a.out).with_suffix(".gen3d.json")
    log.write_text(json.dumps(info, indent=2), encoding="utf-8")
    print(json.dumps(info, indent=2))


if __name__ == "__main__":
    main()
