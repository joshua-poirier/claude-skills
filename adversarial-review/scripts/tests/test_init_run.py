from init_run import parse_overrides


def test_defaults_are_none_or_false():
    ns = parse_overrides("")
    assert ns.base is None
    assert ns.no_comment is False
    assert ns.max_rounds is None
    assert ns.reviewers is None
    assert ns.dry_run is False
    assert ns.strict_head is False
    assert ns.post_implementation_review is False
    assert ns.no_post_implementation_review is False


def test_parses_all_flags():
    ns = parse_overrides(
        "--base origin/develop --no-comment --max-rounds 3 "
        "--reviewers generalist,security --dry-run --strict-head "
        "--post-implementation-review"
    )
    assert ns.base == "origin/develop"
    assert ns.no_comment is True
    assert ns.max_rounds == 3
    assert ns.reviewers == "generalist,security"
    assert ns.dry_run is True
    assert ns.strict_head is True
    assert ns.post_implementation_review is True


def test_no_post_implementation_review_flag():
    ns = parse_overrides("--no-post-implementation-review")
    assert ns.no_post_implementation_review is True
