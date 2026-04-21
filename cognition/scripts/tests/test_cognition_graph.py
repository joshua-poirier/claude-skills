import inspect

import pytest

from cognition.scripts.cognition_graph import analyze


def test_analyze_is_callable():
    assert callable(analyze)


def test_analyze_signature():
    sig = inspect.signature(analyze)
    params = list(sig.parameters.keys())
    assert params == ["wiki_path"]


def test_analyze_raises_not_implemented():
    with pytest.raises(NotImplementedError):
        analyze("/some/path")
