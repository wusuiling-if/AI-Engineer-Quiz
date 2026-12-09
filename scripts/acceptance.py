"""One-command live HTTP acceptance: uv run --locked python scripts/acceptance.py.

Uses only stdlib plus the application's runtime dependencies. No existing server,
database, credentials, browser, model, or external API is used.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ["uuid", "title", "description", "filename", "media_type", "tags", "created_at"]
# Bind the socket inside the child, retaining ownership until Uvicorn takes it.
# This avoids the bind/close/rebind race when choosing a free port.
SERVER = """
import socket, sys
from pathlib import Path
import uvicorn
sock = socket.socket()
sock.bind(('127.0.0.1', 0))
Path(sys.argv[1]).write_text(str(sock.getsockname()[1]))
uvicorn.Server(uvicorn.Config('keepstack.app:app', log_level='warning')).run(sockets=[sock])
"""


def verify(base, checks):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    token = ""

    def check(label, condition):
        checks.append({"check": label, "passed": bool(condition)})
        print(f"[{'PASS' if condition else 'FAIL'}] {label}", flush=True)
        if not condition:
            raise RuntimeError(label)

    def request(path, query=None, *, body=None, method=None, status=200, auth=True):
        url = base + path + ("?" + urllib.parse.urlencode(query, doseq=True) if query else "")
        headers = {"Authorization": "Bearer " + token} if token and auth else {}
        if body is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                     headers=headers, method=method)
        try:
            response = opener.open(req, timeout=10)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            if response.code != status:
                raise RuntimeError(f"{method or ('POST' if body is not None else 'GET')} {path}: "
                                   f"expected HTTP {status}, got {response.code}")
            raw = response.read()
        return json.loads(raw) if path != "/api/assets/export.csv" else raw

    def export(query):
        raw = request("/api/assets/export.csv", query)
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
        rows = list(reader)
        check("CSV header and UTF-8 BOM", reader.fieldnames == FIELDS and raw.startswith(b"\xef\xbb\xbf"))
        return rows

    for path in ("/api/assets", "/api/assets/export.csv"):
        request(path, status=401, auth=False)
    check("List and CSV require authentication", True)
    token = request("/api/auth/login", body={"username": "admin", "password": "admin"})["token"]
    collections = request("/api/collections")["collections"]
    check("Isolated generated collection", len(collections) == 1 and collections[0]["name"] == "Harbor campaign")
    query = {"q": "harbor", "collection_id": collections[0]["id"], "media_type": "image",
             "include_tags": ["APPROVED", "campaign", "approved"], "exclude_tags": ["internal"]}
    target = None
    for sort in ("oldest", "newest", "name", "largest"):
        items = []
        for offset in range(0, 37, 12):
            page = request("/api/assets", {**query, "sort": sort, "limit": 12, "offset": offset})
            check(f"{sort}: page {offset // 12 + 1} total/count",
                  page["total"] == 37 and len(page["items"]) == min(12, 37 - offset))
            items.extend(page["items"])
        ids = [a["uuid"] for a in items]
        key = {"oldest": lambda a: (a["created_at"], a["id"]),
               "newest": lambda a: (a["created_at"], a["id"]),
               "name": lambda a: (a["title"], a["id"]),
               "largest": lambda a: (a["size"], a["id"])}[sort]
        check(f"{sort}: stable order, no duplicates", len(set(ids)) == 37 and
              items == sorted(items, key=key, reverse=sort in ("newest", "largest")))
        rows = export({**query, "sort": sort, "limit": 12, "offset": 24})
        check(f"{sort}: full CSV equals all pages", [r["uuid"] for r in rows] == ids)
        check("Chinese, comma, quote, newline and tags round-trip",
              rows[0]["title"].startswith('Harbor 港口, "宣传"\n素材 ') and
              rows[0]["description"] == '中文说明, "quoted"\nsecond line' and
              json.loads(rows[0]["tags"]) == ["approved", "campaign", '中文, "标签"'])
        target = ids[0]
    for overrides in ({"q": '"() : * ,?!'}, {"q": "' OR 1=1 --"}, {"exclude_tags": ["approved"]}):
        empty = {**query, **overrides}
        check("Special input or conflicting tags gives zero matches", request("/api/assets", empty)["total"] == 0)
        check("Zero results still export a header", export(empty) == [])
    for invalid in ({"limit": 0}, {"offset": -1}):
        request("/api/assets", invalid, status=422)
    check("Illegal pagination rejected", True)
    detail = request(f"/api/assets/{target}")
    for tag in detail["tags"]:
        request(f"/api/assets/{target}/tags/" + urllib.parse.quote(tag["name"], safe=""), method="DELETE")
    plain = export({"q": "harbor"})
    check("Untagged asset exports []", next(r for r in plain if r["uuid"] == target)["tags"] == "[]")
    request(f"/api/assets/{target}", method="PATCH", body={"title": "Acceptance Beacon",
            "description": '灯塔, "更新"\nsecond line'})
    changed = export({"q": "beacon"})
    check("Metadata edit refreshes FTS and CSV", len(changed) == 1 and changed[0]["uuid"] == target and
          changed[0]["title"] == "Acceptance Beacon" and changed[0]["description"] == '灯塔, "更新"\nsecond line')
    request(f"/api/assets/{target}/tags", body={"name": "FreshTag"})
    check("Added tag refreshes keyword and exact filter", request("/api/assets", {
        "q": "freshtag", "include_tags": ["FRESHTAG"]})["total"] == 1)
    request(f"/api/assets/{target}/tags/freshtag", method="DELETE")
    check("Removed tag disappears from FTS and export", export({"q": "freshtag"}) == [])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, help="Write a JSON result (contains no credentials)")
    args = parser.parse_args(argv)
    report = {"schema_version": 1, "passed": False, "checks": []}
    started = time.monotonic()
    server = None
    with tempfile.TemporaryDirectory(prefix="keepstack-acceptance-") as temp:
        data = Path(temp)
        report["data_dir"] = temp
        # A caller's custom server settings or provider credentials must not
        # alter this disposable acceptance instance.
        env = {k: v for k, v in os.environ.items() if not k.startswith("KEEPSTACK_")
               and k not in ("GROQ_API_KEY", "COHERE_API_KEY")}
        env.update(KEEPSTACK_DATA_DIR=temp, KEEPSTACK_AI_ENABLED="false", KEEPSTACK_OCR_ENABLED="false")
        try:
            seed = subprocess.run([sys.executable, "-m", "tests.catalog_data"], cwd=ROOT, env=env,
                                  capture_output=True, text=True, timeout=60)
            if seed.returncode:
                raise RuntimeError("Data generation failed: " + seed.stderr[-2000:])
            with (data / "server.log").open("w") as log:
                ready = data / "port.txt"
                server = subprocess.Popen([sys.executable, "-c", SERVER, str(ready)], cwd=ROOT,
                                          env=env, stdout=log, stderr=log)
                report["server_pid"] = server.pid
                deadline = time.monotonic() + 20
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                while time.monotonic() < deadline:
                    if server.poll() is not None:
                        raise RuntimeError("Acceptance server exited before becoming ready")
                    if ready.exists() and ready.read_text().strip():
                        report["base_url"] = "http://127.0.0.1:" + ready.read_text().strip()
                        try:
                            with opener.open(report["base_url"] + "/api/version", timeout=1):
                                break
                        except OSError:
                            pass
                    time.sleep(.05)
                else:
                    raise RuntimeError("Acceptance server startup timed out")
                verify(report["base_url"], report["checks"])
                report["passed"] = True
        except Exception as error:
            report["error"] = str(error)
            print("[FAIL] " + str(error), file=sys.stderr)
        finally:
            if server is not None:
                if server.poll() is None:
                    server.terminate()
                    try:
                        server.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        server.kill()
                        server.wait(timeout=5)
                report["server_stopped"] = server.poll() is not None
            if not report["passed"] and (data / "server.log").exists():
                report["server_log_tail"] = (data / "server.log").read_text()[-2000:]
    report["data_removed"] = not Path(temp).exists()
    report["elapsed_seconds"] = round(time.monotonic() - started, 3)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{'PASS' if report['passed'] else 'FAIL'}: {len(report['checks'])} checks; "
          f"{report['elapsed_seconds']}s; temporary service and data cleaned up")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
