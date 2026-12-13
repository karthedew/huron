"""One relevant result per scientific query with fixed K and explicit misses."""

import pytest
from scripts.performance.relevance import Judgment, scores


def test_short_pages_and_misses_count_toward_precision_and_recall() -> None:
    first = Judgment("identifier", "ace", ("ace",))
    second = Judgment("semantic", "sst", ("mag", "sst"))
    miss = Judgment("semantic", "cryo", ())
    assert second.rank(1) == 0 and second.rank(2) == 2
    assert scores([first, second, miss], 2) == {
        "identifier_accuracy": 1,
        "mrr": 0.5,
        "semantic_success": 0.5,
        "precision@2": 1 / 3,
        "recall@2": 2 / 3,
    }
    with pytest.raises(ValueError):
        scores([], 5)
    with pytest.raises(ValueError):
        scores([first], 0)
