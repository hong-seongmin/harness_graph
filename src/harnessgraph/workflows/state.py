from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Annotated, Any, NotRequired

from typing_extensions import TypedDict

WORKFLOW_STATE_SCHEMA_VERSION = 1
MAX_STATE_SERIALIZED_BYTES = 65_536
MAX_STATE_STRING_LENGTH = 4_096
MAX_STATE_REF_LIST_ITEMS = 256

STABLE_STATE_KEYS = {
    "schema_version",
    "run_id",
    "task_type",
    "target_repo_ids",
    "current_repo_id",
    "artifact_refs",
    "retrieval_refs",
    "evidence_refs",
    "event_refs",
    "decision_log",
    "errors",
    "final_report_ref",
}


def merge_dicts(left: dict[str, str] | None, right: dict[str, str] | None) -> dict[str, str]:
    merged = dict(left or {})
    merged.update(right or {})
    return merged


def append_unique(left: list[str] | None, right: list[str] | None) -> list[str]:
    values = list(left or [])
    seen = set(values)
    for value in right or []:
        if value not in seen:
            values.append(value)
            seen.add(value)
    return values[:MAX_STATE_REF_LIST_ITEMS]


class WorkflowState(TypedDict):
    schema_version: int
    run_id: str
    task_type: str
    target_repo_ids: list[str]
    current_repo_id: NotRequired[str | None]
    artifact_refs: Annotated[dict[str, str], merge_dicts]
    retrieval_refs: Annotated[list[str], append_unique]
    evidence_refs: Annotated[list[str], append_unique]
    event_refs: Annotated[list[str], append_unique]
    decision_log: Annotated[list[str], append_unique]
    errors: Annotated[list[str], append_unique]
    final_report_ref: NotRequired[str | None]


def initial_workflow_state(
    *,
    run_id: str,
    task_type: str,
    target_repo_ids: list[str],
    current_repo_id: str | None = None,
) -> WorkflowState:
    return {
        "schema_version": WORKFLOW_STATE_SCHEMA_VERSION,
        "run_id": run_id,
        "task_type": task_type,
        "target_repo_ids": target_repo_ids,
        "current_repo_id": current_repo_id or (target_repo_ids[0] if target_repo_ids else None),
        "artifact_refs": {},
        "retrieval_refs": [],
        "evidence_refs": [],
        "event_refs": [],
        "decision_log": [],
        "errors": [],
        "final_report_ref": None,
    }


def migrate_state_if_needed(value: Mapping[str, Any]) -> WorkflowState:
    """Return current-schema workflow state without preserving legacy payload keys."""
    schema_version = _int_value(value.get("schema_version"), default=0)
    if schema_version > WORKFLOW_STATE_SCHEMA_VERSION:
        raise ValueError(f"Unsupported workflow state schema_version: {schema_version}")

    migrated: dict[str, Any] = {key: value[key] for key in STABLE_STATE_KEYS if key in value}
    if "run_id" not in migrated:
        migrated["run_id"] = value.get("id", "")
    if "task_type" not in migrated:
        migrated["task_type"] = value.get("kind", "")
    if "target_repo_ids" not in migrated:
        repo_id = value.get("repo_id") or value.get("current_repo_id")
        migrated["target_repo_ids"] = [repo_id] if repo_id else []
    if "current_repo_id" not in migrated and migrated.get("target_repo_ids"):
        target_repo_ids = migrated["target_repo_ids"]
        if isinstance(target_repo_ids, list) and target_repo_ids:
            migrated["current_repo_id"] = target_repo_ids[0]
    if "artifact_refs" not in migrated and isinstance(value.get("artifacts"), dict):
        migrated["artifact_refs"] = {
            str(item_key): str(item_value)
            for item_key, item_value in value["artifacts"].items()
            if isinstance(item_value, str)
        }
    migrated["schema_version"] = WORKFLOW_STATE_SCHEMA_VERSION
    state = _normalize_workflow_state_v1(migrated)
    assert_artifact_ref_state(state)
    return state


def normalize_workflow_state(value: Mapping[str, Any]) -> WorkflowState:
    return migrate_state_if_needed(value)


def _normalize_workflow_state_v1(value: Mapping[str, Any]) -> WorkflowState:
    state = initial_workflow_state(
        run_id=str(value.get("run_id", "")),
        task_type=str(value.get("task_type", "")),
        target_repo_ids=[str(repo_id) for repo_id in value.get("target_repo_ids", [])],
        current_repo_id=value.get("current_repo_id"),
    )
    incoming_artifact_refs = value.get("artifact_refs", {})
    if isinstance(incoming_artifact_refs, dict):
        state["artifact_refs"] = {str(item_key): str(item_value) for item_key, item_value in incoming_artifact_refs.items()}
    incoming_retrieval_refs = value.get("retrieval_refs", [])
    if isinstance(incoming_retrieval_refs, list):
        state["retrieval_refs"] = _bounded_str_list(incoming_retrieval_refs)
    incoming_evidence_refs = value.get("evidence_refs", [])
    if isinstance(incoming_evidence_refs, list):
        state["evidence_refs"] = _bounded_str_list(incoming_evidence_refs)
    incoming_event_refs = value.get("event_refs", [])
    if isinstance(incoming_event_refs, list):
        state["event_refs"] = _bounded_str_list(incoming_event_refs)
    incoming_decision_log = value.get("decision_log", [])
    if isinstance(incoming_decision_log, list):
        state["decision_log"] = _bounded_str_list(incoming_decision_log)
    incoming_errors = value.get("errors", [])
    if isinstance(incoming_errors, list):
        state["errors"] = _bounded_str_list(incoming_errors)
    state["schema_version"] = int(value.get("schema_version", WORKFLOW_STATE_SCHEMA_VERSION))
    state["final_report_ref"] = value.get("final_report_ref")
    if state["final_report_ref"] is not None:
        state["final_report_ref"] = str(state["final_report_ref"])
    return state


def assert_artifact_ref_state(state: Mapping[str, Any]) -> None:
    extra_keys = set(state) - STABLE_STATE_KEYS
    if extra_keys:
        raise ValueError(f"Workflow state contains unstable keys: {sorted(extra_keys)}")
    if int(state.get("schema_version", 0)) != WORKFLOW_STATE_SCHEMA_VERSION:
        raise ValueError(f"Unsupported workflow state schema_version: {state.get('schema_version')}")
    artifact_refs = state.get("artifact_refs", {})
    if not isinstance(artifact_refs, dict) or not all(isinstance(key, str) and isinstance(value, str) for key, value in artifact_refs.items()):
        raise ValueError("artifact_refs must be a string-to-string map.")
    for key in ("retrieval_refs", "evidence_refs", "event_refs", "decision_log", "errors", "target_repo_ids"):
        values = state.get(key, [])
        if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
            raise ValueError(f"{key} must be a list of strings.")
    final_report_ref = state.get("final_report_ref")
    if final_report_ref is not None and not isinstance(final_report_ref, str):
        raise ValueError("final_report_ref must be a string or null.")
    _assert_bounded_state_payload(state)


def _assert_bounded_state_payload(state: Mapping[str, Any]) -> None:
    encoded = json.dumps(dict(state), sort_keys=True, default=str).encode("utf-8")
    if len(encoded) > MAX_STATE_SERIALIZED_BYTES:
        raise ValueError("Workflow state exceeds artifact-ref size budget.")
    strings: list[tuple[str, str]] = []
    for key, value in state.items():
        if isinstance(value, str):
            strings.append((key, value))
        elif isinstance(value, dict):
            strings.extend((f"{key}.{item_key}", item_value) for item_key, item_value in value.items() if isinstance(item_value, str))
        elif isinstance(value, list):
            strings.extend((f"{key}[]", item_value) for item_value in value if isinstance(item_value, str))
    for key, value in strings:
        if len(value) > MAX_STATE_STRING_LENGTH:
            raise ValueError(f"Workflow state field {key} is too large; store payloads as artifacts.")


def _int_value(value: Any, *, default: int) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    return default


def _bounded_str_list(values: list[Any]) -> list[str]:
    return [str(item) for item in values[:MAX_STATE_REF_LIST_ITEMS]]
