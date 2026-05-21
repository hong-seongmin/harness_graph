from __future__ import annotations

import json
import re
from functools import lru_cache
from importlib.resources import files
from re import Pattern
from typing import Any

POLICY_RESOURCE = "analysis_policy.v1.json"


@lru_cache(maxsize=1)
def get_analysis_policy() -> dict[str, Any]:
    resource = files("harnessgraph.resources").joinpath(POLICY_RESOURCE)
    return json.loads(resource.read_text(encoding="utf-8"))


def policy_version() -> str:
    return str(get_analysis_policy().get("policy_version") or "analysis_policy.unknown")


def policy_int(path: str, default: int) -> int:
    value = policy_value(path, default)
    return int(value) if isinstance(value, int | float) and not isinstance(value, bool) else default


def policy_float(path: str, default: float) -> float:
    value = policy_value(path, default)
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else default


def policy_dict(path: str) -> dict[str, Any]:
    value = policy_value(path, {})
    return value if isinstance(value, dict) else {}


def policy_list(path: str) -> list[Any]:
    value = policy_value(path, [])
    return value if isinstance(value, list) else []


def policy_str_set(path: str) -> set[str]:
    return {str(item).lower() for item in policy_list(path) if isinstance(item, str)}


def query_expansions() -> dict[str, set[str]]:
    raw = policy_dict("retrieval.query_expansions")
    return {
        str(key).lower(): {str(item).lower() for item in value if isinstance(item, str)}
        for key, value in raw.items()
        if isinstance(value, list)
    }


@lru_cache(maxsize=1)
def noisy_command_pattern() -> Pattern[str]:
    pattern = str(policy_value("command_noise.pattern", r"^$"))
    return re.compile(pattern)


def policy_value(path: str, default: Any = None) -> Any:
    current: Any = get_analysis_policy()
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return default
        current = current[part]
    return current
