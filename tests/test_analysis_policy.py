from __future__ import annotations

from tests.support.embeddings import QUERY_SYNONYMS as TEST_QUERY_SYNONYMS

from harnessgraph.analysis_policy import get_analysis_policy, policy_version, query_expansions
from harnessgraph.qdrant_index import QUERY_SYNONYMS


def test_analysis_policy_is_versioned_and_shared_by_retrieval() -> None:
    policy = get_analysis_policy()

    assert policy_version() == "analysis_policy.v1"
    assert policy["policy_version"] == policy_version()
    assert query_expansions()["review"] == {"review", "gate", "check", "verify", "validation", "qa"}
    assert QUERY_SYNONYMS == query_expansions()
    assert TEST_QUERY_SYNONYMS == query_expansions()
