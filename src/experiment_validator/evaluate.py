"""Pass or fail each check."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from experiment_validator.rubric import DEFAULT_KINDS, KINDS, Check, Rubric

_VERSION = re.compile(r"v?([0-9]+(?:\.[0-9]+)*)")


class ComparisonError(Exception):
    """A value that cannot be compared."""


@dataclass(frozen=True)
class Result:
    check: Check
    measured: str | int | bool | None
    # None for a reported check.
    passed: bool | None


def evaluate(rubric: Rubric, facts: dict[str, str], ssh_reachable: bool | None) -> list[Result]:
    """Pass or fail each check, default checks first.

    Pass ssh_reachable=None for the local host.
    """
    results = []
    for check in _all_checks(rubric):
        if check.kind == "ssh_reachable" and ssh_reachable is None:
            continue
        measured = ssh_reachable if check.kind == "ssh_reachable" else _measured(check, facts)
        passed = None if measured is not None else False
        if check.comparator is not None:
            try:
                passed = compare(check.comparator, check.expected, measured)
            except ComparisonError:
                passed = False
        results.append(Result(check, measured, passed))
    return results


def compare(comparator: str, expected: Any, actual: Any) -> bool:
    if actual is None:
        return False
    if comparator in ("exit", "gpus"):
        return bool(actual == expected)
    if comparator == "kind":
        return bool(actual != "missing" if expected == "any" else actual == expected)
    if comparator == "eq":
        if isinstance(expected, int | float) and isinstance(actual, int | float):
            return expected == actual
        return str(expected).strip().lower() == str(actual).strip().lower()
    if comparator == "gte":
        try:
            return float(actual) >= float(expected)
        except (TypeError, ValueError) as exc:
            raise ComparisonError(f"{actual!r} is not a number") from exc
    if comparator == "prefix":
        return str(actual).strip().lower().startswith(str(expected).strip().lower())
    if comparator == "contains":
        return str(expected).strip().lower() in str(actual).strip().lower()
    if comparator == "version_eq":
        wanted = _version(expected)
        return _version(actual)[: len(wanted)] == wanted
    if comparator == "version_gte":
        wanted, seen = _version(expected), _version(actual)
        width = max(len(wanted), len(seen))
        return seen + (0,) * (width - len(seen)) >= wanted + (0,) * (width - len(wanted))
    raise ComparisonError(f"unknown comparator {comparator!r}")


def _all_checks(rubric: Rubric) -> list[Check]:
    """Every check to run, defaults first."""
    checks: list[Check] = []
    for kind in DEFAULT_KINDS:
        own = [c for c in rubric.checks if c.kind == kind]
        checks += own or [_default_check(kind, rubric)]
    return checks + [c for c in rubric.checks if c.kind not in DEFAULT_KINDS]


def _default_check(kind: str, rubric: Rubric) -> Check:
    description = {
        "ssh_reachable": "The host answers over SSH",
        "dns_resolves": f"The host resolves {rubric.dns_host}",
        "cpu_arch": "The CPU architecture",
        "cpu_count": "The number of CPUs",
        "mem_gb": "The memory, in GiB",
        "disk_gb": "The size of the largest disk, in GB",
        "os_release": "The operating system and its version",
        "kernel": "The kernel version",
        "gpu_model": "The model of the first GPU",
        "gpu_count": "The number of GPUs on the PCI bus",
    }[kind]
    if kind in ("ssh_reachable", "dns_resolves"):
        return Check(kind, "env_setup", description, kind, "eq", True)
    return Check(kind, "env_setup", description, kind, None)


def _measured(check: Check, facts: dict[str, str]) -> str | int | bool | None:
    if check.kind == "command" and check.comparator != "exit":
        return facts.get(f"{check.id}.output")
    raw = facts.get(check.kind if check.kind in DEFAULT_KINDS else check.id)
    if raw is None:
        return None
    value = KINDS[check.kind].value
    if check.kind == "command" or value == "int":
        try:
            return int(raw)
        except ValueError:
            return None
    if value == "bool":
        return raw == "true"
    return raw


def _version(value: Any) -> tuple[int, ...]:
    match = _VERSION.search(str(value))
    if match is None:
        raise ComparisonError(f"{value!r} is not a version")
    return tuple(int(part) for part in match.group(1).split("."))
