import json

import copilot_review as cr
import pytest

ARGS = ["fetch", "--pr", "7", "--repo", "o/r"]


def _comment(id, review_id=3, login="someone", line=5, body="text"):
    return {
        "id": id,
        "pull_request_review_id": review_id,
        "user": {"login": login},
        "path": "a.py",
        "line": line,
        "original_line": 9,
        "body": body,
    }


def _shell(*pages):
    def run(cmd):
        assert "repos/o/r/pulls/7/comments" in " ".join(cmd)
        # Only a paginated read sees past the first page.
        served = pages if "--paginate" in cmd else pages[:1]
        return "".join(json.dumps(page) for page in served)

    return run


def _fetch(tmp_path, *pages):
    out = tmp_path / "comments.json"
    result = cr.fetch(7, "o/r", 3, str(out), _shell(*pages))
    return result, out


def test_c1_return_shape(tmp_path):
    result, out = _fetch(tmp_path, [_comment(1), _comment(2)])
    assert result == {"status": "fetched", "count": 2, "path": str(out)}


def test_c2_cli(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cr, "_default_run_shell", _shell([_comment(1)]))
    out = tmp_path / "comments.json"
    assert cr.main([*ARGS, "--review-id", "3", "--out", str(out)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "fetched"
    assert [c["id"] for c in json.loads(out.read_text())] == [1]


@pytest.mark.parametrize("given", [["--review-id", "3"], ["--out", "unused"]])
def test_c2_cli_required_flags(monkeypatch, given):
    monkeypatch.setattr(cr, "_default_run_shell", _shell([]))
    with pytest.raises(SystemExit) as exc:
        cr.main([*ARGS, *given])
    assert exc.value.code == 2


def test_c3_file_format(tmp_path):
    file_level = {**_comment(2), "subject_type": "file"}
    _, out = _fetch(tmp_path, [_comment(1), file_level])
    items = json.loads(out.read_text())
    assert [set(item) for item in items] == [{"id", "path", "line", "body"}] * 2
    assert [item["line"] for item in items] == [5, None]


def test_c4_all_pages_by_review_id_not_login(tmp_path):
    first = [
        _comment(1, login="copilot-pull-request-reviewer[bot]"),
        _comment(2, review_id=99),
    ]
    _, out = _fetch(tmp_path, first, [_comment(3, login="Copilot")])
    assert [c["id"] for c in json.loads(out.read_text())] == [1, 3]


def test_c5_line_falls_back_to_original_line(tmp_path):
    _, out = _fetch(tmp_path, [_comment(1, line=None)])
    assert json.loads(out.read_text())[0]["line"] == 9


def test_c6_body_redacted_and_file_stays_json(tmp_path):
    token = "ghp_" + "a1" * 18
    _, out = _fetch(tmp_path, [_comment(1, body=f'say "{token}"\nend')])
    assert token not in out.read_text()
    body = json.loads(out.read_text())[0]["body"]
    assert body.startswith('say "') and body.endswith("\nend")
