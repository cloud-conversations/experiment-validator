from typing import Any

import pytest

from experiment_validator.evaluate import evaluate
from experiment_validator.rubric import DEFAULT_KINDS, Check, Rubric

CASES: list[tuple[str, dict[str, Any], dict[str, Any], dict[str, str], bool]] = [
    ("cpu_arch", {}, {"eq": "x86_64"}, {"cpu_arch": "X86_64"}, True),
    ("package_installed", {"target": "jq"}, {"eq": True}, {"x": "false"}, False),
    ("disk_gb", {}, {"gte": 20}, {"disk_gb": "9"}, False),
    ("os_release", {}, {"prefix": "Ubuntu 22.04"}, {"os_release": "Ubuntu 24.04"}, False),
    ("kernel", {}, {"version_gte": "5.15"}, {"kernel": "5.4.0-42-generic"}, False),
    ("python_version", {}, {"version_eq": "3.12"}, {"x": "3.1.2"}, False),
    ("command", {"run": "docker -v"}, {"version_gte": "24"}, {"x.output": "Docker 24.0.7"}, True),
    ("path", {"path": "~/build"}, {"kind": "any"}, {"x": "dir"}, True),
    ("pip_package", {"target": "torch"}, {"version_gte": "0"}, {}, False),
]


@pytest.mark.parametrize(
    ("kind", "fields", "expect", "facts", "passed"), CASES,
    ids=[
        "eq ignores case", "false is not true", "gte is a minimum", "prefix",
        "versions compare as numbers", "version_eq matches whole parts",
        "version inside text", "any path kind", "missing value fails",
    ],
)
def test_check_passes_or_fails(
    kind: str, fields: dict[str, Any], expect: dict[str, Any], facts: dict[str, str],
    passed: bool,
) -> None:
    ((comparator, expected),) = expect.items()
    check_id = kind if kind in DEFAULT_KINDS else "x"
    check = Check(check_id, "env_setup", "description", kind, comparator, expected, **fields)
    results = evaluate(Rubric((check,)), facts, ssh_reachable=True)
    (result,) = [r for r in results if r.check is check]
    assert result.passed is passed


def test_default_check_fails_without_a_value() -> None:
    results = evaluate(Rubric(), {"cpu_count": "4"}, ssh_reachable=None)
    passed = {r.check.id: r.passed for r in results}
    assert (passed["cpu_count"], passed["disk_gb"]) == (None, False)
