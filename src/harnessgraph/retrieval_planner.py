from __future__ import annotations

from typing import Any, Literal

QuestionType = Literal["operation_flow", "definition", "comparison", "evolution", "source_file", "general"]
RetrieverName = Literal["operation", "exact", "semantic", "graph", "graphrag"]

QUESTION_TYPES: set[str] = {"operation_flow", "definition", "comparison", "evolution", "source_file", "general"}
RETRIEVER_NAMES: tuple[str, ...] = ("operation", "exact", "semantic", "graph", "graphrag")

QUESTION_STOPWORDS = {
    "about",
    "and",
    "are",
    "can",
    "could",
    "does",
    "explain",
    "for",
    "from",
    "handle",
    "handles",
    "how",
    "into",
    "is",
    "execute",
    "executed",
    "execution",
    "operation",
    "show",
    "tell",
    "that",
    "the",
    "this",
    "what",
    "where",
    "which",
    "with",
}

RELATIONSHIP_TERMS = {
    "between",
    "calls",
    "connect",
    "connected",
    "connection",
    "depends",
    "dispatch",
    "dispatches",
    "handoff",
    "invoke",
    "invokes",
    "path",
    "relationship",
    "related",
    "route",
    "routes",
    "spawn",
    "spawns",
    "trace",
}


def classify_query_rule(query: str) -> dict[str, Any]:
    normalized = query.lower()
    relationship_terms = set(_terms(normalized)) & RELATIONSHIP_TERMS
    rules: list[tuple[str, tuple[str, ...], float]] = [
        ("comparison", ("compare", "difference", "versus", " vs ", "비교", "차이"), 0.86),
        ("evolution", ("when", "introduced", "changed", "evolution", "timeline", "언제", "도입", "변화"), 0.84),
        ("source_file", ("which files", "where is", "where are", "defined", "handled", "어디", "파일", "정의"), 0.82),
        (
            "operation_flow",
            ("how does", "execute", "execution", "trigger", "spawn", "runtime", "operation", "실행", "호출", "트리거"),
            0.82,
        ),
    ]
    for question_type, needles, confidence in rules:
        if any(needle in normalized for needle in needles):
            return {"question_type": question_type, "classifier": "rule", "confidence": confidence}
    if relationship_terms:
        return {"question_type": "operation_flow", "classifier": "rule", "confidence": 0.83}
    if any(needle in normalized for needle in ("what is", "what does", "define", "meaning", "뭐야", "무엇", "설명")):
        return {"question_type": "definition", "classifier": "rule", "confidence": 0.8}
    if any(term in normalized for term in ("skill", "hook", "agent", "command", "workflow", "state")):
        return {"question_type": "definition", "classifier": "rule-low-confidence", "confidence": 0.62}
    return {"question_type": "general", "classifier": "rule-low-confidence", "confidence": 0.51}


def build_retrieval_plan(
    question_type: str,
    classifier: str,
    *,
    query: str = "",
    allow_graphrag: bool = False,
) -> dict[str, Any]:
    normalized_type = question_type if question_type in QUESTION_TYPES else "general"
    plans: dict[str, tuple[list[str], list[str], list[dict[str, str]]]] = {
        "operation_flow": (
            ["operation", "graph"],
            ["exact", "semantic"],
            [{"retriever": "evolution", "reason": "operation flow questions do not need timeline retrieval by default"}],
        ),
        "definition": (
            ["semantic"],
            ["exact", "graph"],
            [{"retriever": "evolution", "reason": "definition questions are answered from current source evidence"}],
        ),
        "comparison": (
            ["semantic", "graph"],
            ["exact", "operation"],
            [
                {
                    "retriever": "evolution",
                    "reason": "comparison MVP compares current surfaces; timeline comparison is explicit evolution scope",
                }
            ],
        ),
        "evolution": (
            ["exact", "semantic"],
            ["graph"],
            [
                {
                    "retriever": "evolution",
                    "reason": "dedicated evolution retrieval is not implemented in this workflow; source and semantic evidence are used instead",
                },
                {"retriever": "operation", "reason": "operation projection is used only when evolution evidence names a matching operation"},
            ],
        ),
        "source_file": (
            ["exact"],
            ["semantic"],
            [
                {"retriever": "operation", "reason": "source/file questions prefer file and line evidence"},
                {"retriever": "evolution", "reason": "not a time-based question"},
            ],
        ),
        "general": (
            ["exact", "semantic"],
            ["graph"],
            [{"retriever": "evolution", "reason": "question type was not specific enough for timeline retrieval"}],
        ),
    }
    primary, fallback, skipped = plans.get(normalized_type, plans["general"])
    primary = list(primary)
    fallback = list(fallback)
    skipped = list(skipped)

    if allow_graphrag and should_use_graphrag(normalized_type, query):
        if "graphrag" not in primary:
            primary.append("graphrag")
        # GraphRAG already performs semantic seed retrieval; keep semantic as
        # fallback unless the query type explicitly needs standalone semantic
        # results for definition/current-source lookup.
        if normalized_type not in {"definition", "source_file"} and "semantic" in primary:
            primary.remove("semantic")
            if "semantic" not in fallback:
                fallback.append("semantic")
    else:
        skipped.append(
            {
                "retriever": "graphrag",
                "reason": "GraphRAG is reserved for relationship, multi-hop, and operation-path questions",
            }
        )

    return {
        "question_type": normalized_type,
        "classifier": classifier,
        "primary": primary,
        "fallback": fallback,
        "skipped": _dedupe_skipped(skipped),
    }


def should_use_graphrag(question_type: str, query: str) -> bool:
    terms = set(_terms(query))
    if terms & RELATIONSHIP_TERMS:
        return True
    return question_type in {"operation_flow", "comparison"} and bool(
        terms & {"team", "runtime", "operation", "agent", "subagent", "skill", "workflow"}
    )


def retrieval_query(query: str, repo_ids: list[str] | None = None) -> str:
    repo_terms: set[str] = set()
    for repo_id in repo_ids or []:
        repo_terms.update(_terms(repo_id.replace("-", " ").replace("_", " ")))
    kept = [
        term
        for term in _terms(query.replace("?", " ").replace("!", " ").replace("-", " ").replace("_", " "))
        if term not in QUESTION_STOPWORDS and term not in repo_terms and len(term) >= 3
    ]
    return " ".join(kept) or query


def selected_retrievers(plan: dict[str, Any]) -> list[str]:
    raw_primary = plan.get("primary")
    raw_fallback = plan.get("fallback")
    primary = raw_primary if isinstance(raw_primary, list) else []
    fallback = raw_fallback if isinstance(raw_fallback, list) else []
    values = primary + fallback
    return list(dict.fromkeys(str(item) for item in values))


def _dedupe_skipped(skipped: list[dict[str, str]]) -> list[dict[str, str]]:
    by_retriever: dict[str, dict[str, str]] = {}
    for item in skipped:
        retriever = str(item.get("retriever") or "")
        if not retriever or retriever in by_retriever:
            continue
        by_retriever[retriever] = {"retriever": retriever, "reason": str(item.get("reason") or "not selected")}
    return list(by_retriever.values())


def _terms(query: str) -> list[str]:
    terms: list[str] = []
    seen: set[str] = set()
    for raw in query.lower().replace("?", " ").replace("!", " ").split():
        term = raw.strip("`'\".,:;()[]{}")
        if not term or term in seen:
            continue
        seen.add(term)
        terms.append(term)
    return terms
