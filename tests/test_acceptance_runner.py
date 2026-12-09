"""Prove the live acceptance runner isolates data and rejects a broken app."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import urllib.parse

ROOT = Path(__file__).resolve().parents[1]


def run_acceptance(root, report, env=None):
    result = subprocess.run([sys.executable, str(root / "scripts" / "acceptance.py"),
                             "--report", str(report)], cwd=root, env=env,
                            capture_output=True, text=True, timeout=90)
    return result, json.loads(report.read_text(encoding="utf-8"))


def assert_cleaned(report):
    assert report["server_stopped"] and report["data_removed"]
    assert not Path(report["data_dir"]).exists()
    port = urllib.parse.urlsplit(report["base_url"]).port
    with socket.socket() as sock:
        sock.settimeout(1)
        assert sock.connect_ex(("127.0.0.1", port)) != 0


def test_runner_isolates_caller_configuration_and_cleans_up(tmp_path):
    existing = tmp_path / "existing-data"
    existing.mkdir()
    marker = existing / "keep-me.txt"
    marker.write_text("Existing user data", encoding="utf-8")
    env = {**os.environ, "KEEPSTACK_DATA_DIR": str(existing),
           "KEEPSTACK_ADMIN_USER": "different-user", "KEEPSTACK_ADMIN_PASSWORD": "different-password",
           "KEEPSTACK_AI_ENABLED": "true", "KEEPSTACK_PORT": "not-a-port"}
    result, report = run_acceptance(ROOT, tmp_path / "success.json", env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert report["passed"] and report["checks"]
    assert all(check["passed"] for check in report["checks"])
    assert list(existing.iterdir()) == [marker]
    assert marker.read_text(encoding="utf-8") == "Existing user data"
    assert_cleaned(report)


def test_runner_rejects_incorrect_totals_in_disposable_source_copy(tmp_path):
    # Mutate only a disposable copy. The real application and its tests remain
    # untouched; a false-green acceptance runner must fail this test.
    root = tmp_path / "broken-app"
    shutil.copytree(ROOT / "keepstack", root / "keepstack", ignore=shutil.ignore_patterns("__pycache__"))
    for directory, names in {"scripts": ["acceptance.py"], "tests": ["__init__.py", "catalog_data.py"]}.items():
        (root / directory).mkdir()
        for name in names:
            shutil.copyfile(ROOT / directory / name, root / directory / name)
    source = root / "keepstack" / "search.py"
    text = source.read_text(encoding="utf-8")
    assert text.count('return {"total": total,') == 1
    source.write_text(text.replace('return {"total": total,', 'return {"total": total + 1,'), encoding="utf-8")
    result, report = run_acceptance(root, tmp_path / "failure.json")
    assert result.returncode != 0
    assert report["passed"] is False
    assert report["checks"][-1] == {"check": "oldest: page 1 total/count", "passed": False}
    assert_cleaned(report)
