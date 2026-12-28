from sentry_inspector import scan


def test_node_imports_and_shell_context(tmp_path):
    source = """
import {exec as launch} from 'node:child_process';
import * as fs from 'node:fs';
const {execSync: run} = require('child_process');
const cp = require('node:child_process');
function example(cmd) {
    launch(cmd);
    run(cmd);
    cp.exec(`example ${cmd}`);
    cp.spawn(cmd, [], {shell: true});
    require("child_process").exec(cmd);
    fs.rmSync('/', {recursive: true});
}
"""
    (tmp_path / "example.mjs").write_text(source)
    report = scan(tmp_path)
    assert report["status"] == "complete"
    assert [f["rule_id"] for f in report["findings"]] == ["RUN004"] * 5 + ["FS002"]


def test_typescript_and_tsx(tmp_path):
    (tmp_path / "example.ts").write_text("""
function build(body: string) {
  new Function("x", body);
  eval(
    Buffer.from(body, "base64").toString()
  );
}
""")
    (tmp_path / "view.tsx").write_text("const Demo = () => <div>{eval(atob(value))}</div>;")
    report = scan(tmp_path)
    assert report["status"] == "complete"
    assert sorted((r["rule_id"], r["line_start"], r["line_end"]) for r in report["findings"]) == [
        ("JS001", 3, 3), ("RUN005", 1, 1), ("RUN005", 4, 6)]


def test_ordinary_js_and_quoted_examples_are_quiet(tmp_path):
    (tmp_path / "example.js").write_text("""
const cp = require("child_process");
// eval(input)
/* new Function(code) */
function demo(user) {
  /x/.exec(user);
  custom.exec(user);
  console.log('eval(user)');
  cp.exec("echo example");
  cp.spawn("tool", [user]);
  fetch(user);
  fs.rmSync('dist', {recursive: true});
  const str = `eval(user)`;
}
""")
    result = scan(tmp_path)
    assert result["status"] == "complete" and not result["findings"]
