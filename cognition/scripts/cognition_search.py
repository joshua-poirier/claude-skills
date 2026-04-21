def search(
    query: str, wiki_path: str, category: str = "all"
) -> list[tuple[str, float, str]]:
    """
    Search docs/cognition/ pages using BM25 relevance ranking.

    Args:
        query: Search query string
        wiki_path: Absolute path to docs/cognition/
        category: Filter to "papers", "concepts", or "all"

    Returns:
        List of (filename, score, excerpt) tuples, sorted by score descending

    Example:
        >>> search("Tolles-Lawson aeromagnetic compensation", "/path/to/docs/cognition")
        [("gnadt_2022.md", 4.82, "...aeromagnetic compensation using..."), ...]
    """
    # TODO: implement BM25
    raise NotImplementedError
