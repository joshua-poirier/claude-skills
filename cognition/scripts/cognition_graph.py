def analyze(wiki_path: str) -> dict[str, object]:
    """
    Analyze the cognition wiki knowledge graph.

    Args:
        wiki_path: Absolute path to docs/cognition/

    Returns:
        {
            "node_count": int,
            "edge_count": int,
            "orphaned_pages": list[str],       # pages with no inbound [[wikilinks]]
            "most_connected": list[str],        # top 5 pages by inbound link count
            "split_candidates": list[str],      # categories with 8+ pages
        }

    Example:
        >>> analyze("/path/to/docs/cognition")
        {"node_count": 12, "edge_count": 34, "orphaned_pages": ["gnadt_2022.md"], ...}
    """
    # TODO: implement graph analysis
    raise NotImplementedError
