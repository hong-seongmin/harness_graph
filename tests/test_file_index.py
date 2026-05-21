from __future__ import annotations

from harnessgraph.file_index import classify_path


def test_tests_under_hook_directories_remain_tests() -> None:
    assert classify_path("src/hooks/__tests__/keyword-detector.test.ts") == "tests"
    assert classify_path("hooks/pre-commit.sh") == "hooks"
