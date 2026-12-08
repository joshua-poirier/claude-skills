import json
from pathlib import Path
from typing import Any

import build_reviewer_inputs as bri
import pytest


def test_bogus_reviewer_exits_1_with_single_json_error_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Criterion: Passing `--reviewers bogus` exits 1 with a single JSON line
    whose `status` is `error`."""
    ctx: dict[str, Any] = {"diff_payload": {"base_ref": "abc", "round": 1, "files": []}}
    (tmp_path / "context-round-1.json").write_text(json.dumps(ctx))

    rc = bri.main(
        [
            "reviewers",
            "--run-dir",
            str(tmp_path),
            "--round",
            "1",
            "--reviewers",
            "bogus",
        ]
    )

    lines = capsys.readouterr().out.strip().splitlines()
    assert rc == 1
    assert len(lines) == 1
    assert json.loads(lines[0])["status"] == "error"
