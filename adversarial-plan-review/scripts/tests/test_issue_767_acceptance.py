from pathlib import Path

import pytest
from validate_verdicts import validate_verdicts


@pytest.mark.parametrize("verdict", ["rejected", "deferred"])
@pytest.mark.parametrize("unit", ["alphabet ", "reasoning about\nwrappers, ", "of "])
def test_long_justification_is_whole_or_marked(
    tmp_path: Path, verdict: str, unit: str
) -> None:
    """#767 AC: "A justification longer than the cap is either stored whole or
    ends with an explicit truncation marker at a word boundary."
    """
    text = (unit * 2000).strip()
    entry = {"issue_id": "APR-1-001", "verdict": verdict, "justification": text}

    out = validate_verdicts([entry], "plan", None, tmp_path)
    stored = out["verdict_detail"][0]["justification"]

    if stored != text:
        assert stored.endswith("…")
        body = stored.removesuffix("…")
        assert body and text.startswith(body)
        assert not body[-1].isspace()
        assert text[len(body)].isspace()
