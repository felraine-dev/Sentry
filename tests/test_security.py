"""Cross-boundary security checks using only synthetic data."""
from io import BytesIO
import json
from zipfile import ZipFile

import pytest

from sentry_inspector.scanner import Limits, scan, scan_snapshot


def inspect_fixture(root, files, snapshot, limits=Limits()):
    if snapshot:
        stream = BytesIO()
        with ZipFile(stream, "w") as archive:
            for name, content in files.items():
                archive.writestr("project/" + name, content)
        return scan_snapshot(stream, limits)
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return scan(root, limits)


@pytest.mark.parametrize("snapshot", [False, True], ids=["local", "snapshot"])
def test_credential_in_filename_cannot_resurface_in_extension_summary(tmp_path, snapshot):
    value = ".synthetic-value-1234"
    files = {
        f"demo.password='{value}'": b"inert",
        f"key.secret='{value}'.md": b"\xe2\x80\xae",
        f"private.api_key='{value}'": b"\0",
    }
    report = inspect_fixture(tmp_path, files, snapshot)
    assert value not in json.dumps(report).lower()
    assert report["inventory"]["extensions"] == {"[credential redacted]": 2, ".md": 1}
    assert report["coverage"]["skip_counts"] == {"binary": 1}
    assert [f["rule_id"] for f in report["findings"]] == ["TXT001"]
