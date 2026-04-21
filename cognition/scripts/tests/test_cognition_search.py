import inspect

import pytest

from cognition.scripts.cognition_search import search


def test_search_is_callable():
    assert callable(search)


def test_search_signature():
    sig = inspect.signature(search)
    params = list(sig.parameters.keys())
    assert params == ["query", "wiki_path", "category"]


def test_search_category_default_is_all():
    sig = inspect.signature(search)
    assert sig.parameters["category"].default == "all"


def test_search_raises_not_implemented():
    with pytest.raises(NotImplementedError):
        search("test query", "/some/path")
