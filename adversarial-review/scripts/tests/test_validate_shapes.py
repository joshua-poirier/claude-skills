import pytest
from validate_shapes import _validate_location


def _valid_location():
    return {"file": "src/app.py", "side": "new", "start_line": 10, "end_line": 12}


def test_validate_location_accepts_valid_location():
    _validate_location(_valid_location(), "ctx")  # must not raise


def test_validate_location_rejects_non_dict():
    with pytest.raises(ValueError, match="location"):
        _validate_location("not a dict", "ctx")


def test_validate_location_rejects_missing_file():
    loc = _valid_location()
    del loc["file"]
    with pytest.raises(ValueError, match="file"):
        _validate_location(loc, "ctx")


def test_validate_location_rejects_bad_side():
    loc = _valid_location()
    loc["side"] = "sideways"
    with pytest.raises(ValueError, match="side"):
        _validate_location(loc, "ctx")


def test_validate_location_rejects_non_integer_line():
    loc = _valid_location()
    loc["start_line"] = "10"
    with pytest.raises(ValueError, match="start_line"):
        _validate_location(loc, "ctx")
