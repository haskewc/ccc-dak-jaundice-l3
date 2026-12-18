"""Compile CQL to ELM with the CQF cql-translation-service and report errors.

Needs the service running locally (see README):
  docker run -d --name cqlts -p 127.0.0.1:18080:8080 cqframework/cql-translation-service@sha256:11b1b14c6179c9e9a515ed0295e2394ecb93747076ce8e7ae89150c25ed679af

Usage:
  python3 scripts/compile.py OUT_DIR main.cql [included.cql ...]
Writes OUT_DIR/<library>.json for every library returned, prints each ELM error/warning,
and exits 1 if the main library has errors.
"""
import json
import re
import sys
import urllib.request
import uuid
from pathlib import Path

URL = "http://127.0.0.1:18080/cql/translator?annotations=true&locators=true&result-types=true" \
      "&signatures=Overloads&disable-list-promotion=true"


def lib_name(text):
    m = re.search(r"^\s*library\s+\"?([A-Za-z0-9_.]+)\"?", text, re.M)
    return m.group(1) if m else "main"


def main():
    out_dir, files = Path(sys.argv[1]), [Path(p) for p in sys.argv[2:]]
    out_dir.mkdir(parents=True, exist_ok=True)
    texts = [(lib_name(f.read_text()), f.read_text()) for f in files]
    boundary = uuid.uuid4().hex
    body = b""
    for name, text in texts:
        body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; filename=\"{name}.cql\"\r\n"
                 f"Content-Type: application/cql\r\n\r\n").encode() + text.encode() + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    req = urllib.request.Request(URL, data=body, method="POST", headers={
        "Content-Type": f"multipart/form-data;boundary={boundary}", "Accept": "multipart/form-data"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        ctype, raw = resp.headers["Content-Type"], resp.read()
    rb = re.search(r"boundary=([^;]+)", ctype).group(1).strip('"').encode()
    main_name, main_errors = texts[0][0], 0
    for part in raw.split(b"--" + rb):
        if b"\r\n\r\n" not in part:
            continue
        head, payload = part.split(b"\r\n\r\n", 1)
        m = re.search(rb'name="([^"]+)"', head)
        if not m:
            continue
        name = m.group(1).decode()
        elm = json.loads(payload.rstrip(b"\r\n-"))
        (out_dir / f"{name}.json").write_text(json.dumps(elm, indent=1))
        errs = [a for a in elm["library"].get("annotation", []) if a.get("type") == "CqlToElmError"]
        n_err = sum(1 for a in errs if a.get("errorSeverity") == "error")
        print(f"{name}: {n_err} errors, {len(errs) - n_err} warnings/info")
        for a in errs:
            print(f"  {a.get('errorSeverity')} line {a.get('startLine')}: {a.get('message')}")
        if name == main_name:
            main_errors = n_err
    sys.exit(1 if main_errors else 0)


if __name__ == "__main__":
    main()
