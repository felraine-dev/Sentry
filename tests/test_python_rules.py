"""Source strings are data only. Never import fixtures."""
import json

from sentry_inspector import scan


def test_python_imports_nesting_and_locations(tmp_path):
    text = """import base64 as b
from subprocess import run as launch
from pickle import loads as restore
import requests as http
import shutil

def sample(user, payload):
    exec(
        b.b64decode(payload).decode()
    )
    launch(f"example {user}", shell=True)
    restore(payload)
    eval(http.get(user).text)
    shutil.rmtree("/")
    eval(user)
"""
    (tmp_path / "sample.py").write_text(text)
    report = scan(tmp_path)
    assert report["status"] == "complete"
    assert [(f["rule_id"], f["line_start"], f["line_end"]) for f in report["findings"]] == [
        ("RUN005", 8, 10), ("RUN004", 11, 11), ("PY001", 12, 12),
        ("RUN006", 13, 13), ("FS002", 14, 14), ("RUN002", 15, 15)]
    assert "payload" not in json.dumps(report)


def test_python_context_controls(tmp_path):
    text = '''"""eval(user)"""
# pickle.loads(data)
def example(user):
    print("exec(user)")
    subprocess.run(["tool", user])
    subprocess.run("echo demo", shell=True)
    subprocess.run(user, shell=False)
    requests.get(user)
    shutil.rmtree("build")
    obj.eval(user)
    ast.literal_eval(user)
'''
    (tmp_path / "example.py").write_text(text)
    report = scan(tmp_path)
    assert report["status"] == "complete" and not report["findings"]


def test_parse_errors_do_not_suppress_other_checks(tmp_path):
    text = "# password='synthetic-value-123'\n# \u202e\ndef incomplete("
    (tmp_path / "broken.py").write_text(text, encoding="utf-8")
    report = scan(tmp_path)
    assert report["status"] == "partial"
    assert report["skipped"][0]["reason"] == "syntax_error"
    assert {f["rule_id"] for f in report["findings"]} == {"TXT001", "SEC001"}
    assert "synthetic-value" not in json.dumps(report)


def test_encoded_literal_is_never_echoed(tmp_path):
    payload = "A" * 160
    (tmp_path / "code.py").write_text(f"def demo():\n    base64.b64decode(b'{payload}')\n")
    report = scan(tmp_path)
    assert [f["rule_id"] for f in report["findings"]] == ["ENC002"]
    assert payload not in json.dumps(report)


def test_keyword_order_preserves_actual_command_operand(tmp_path):
    (tmp_path / "sample.py").write_text("""
def demo(user):
    subprocess.run(shell=True, args="echo demo")
    subprocess.run(shell=True, args=user)
    shutil.rmtree(ignore_errors=True, path="/")
""")
    report = scan(tmp_path)
    assert [(f["rule_id"], f["line_start"]) for f in report["findings"]] == [
        ("RUN004", 4), ("FS002", 5)]
