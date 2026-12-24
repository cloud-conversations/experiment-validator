"""Pass or fail each check."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from experiment_validator.rubric import DEFAULT_KINDS, KINDS, Check, Rubric

_COLOR = re.compile(r"\x1b\[[0-9;]*m")
_SHELL_ERROR = re.compile(r"(command not found|No such file or directory)\s*$")
# In order of preference. Java prints its first releases as a whole number.
_VERSIONS = (
    re.compile(r"^(?:openjdk|java)(?: version)? \"?([0-9]+(?:\.[0-9]+)*)"),
    # A dotted number, but not the seconds of a clock time.
    re.compile(r"(?<![0-9]:)(?<![0-9.])([0-9]+(?:\.[0-9]+)+)"),
    re.compile(r"([0-9]+)"),
)
_NUMBER = re.compile(r"[+-]?[0-9]+(\.[0-9]+)?([eE][+-]?[0-9]+)?")
# On a command check, these compare a value only if the command worked.
_NEEDS_SUCCESS = frozenset({"version_eq", "version_gte", "version_lt", "gte", "lte"})


class ComparisonError(Exception):
    """A value that cannot be compared."""


@dataclass(frozen=True)
class Result:
    check: Check
    measured: str | int | bool | None
    # None for a reported check.
    passed: bool | None
    # The exit code of a command check.
    exit_code: int | None = None
    # Whether the check ran out of time.
    timed_out: bool = False


def evaluate(rubric: Rubric, facts: dict[str, str], ssh_reachable: bool | None) -> list[Result]:
    """Pass or fail each check, default checks first.

    Pass ssh_reachable=None for the local host.
    """
    results = []
    for check in _all_checks(rubric):
        if check.kind == "ssh_reachable" and ssh_reachable is None:
            continue
        measured = ssh_reachable if check.kind == "ssh_reachable" else _measured(check, facts)
        exit_code = _int(facts.get(check.id)) if check.kind == "command" else None
        passed = None if measured is not None else False
        if check.comparator is not None:
            passed = _passes(check.kind, check.comparator, check.expected, measured, exit_code)
        timed_out = f"{_fact_name(check)}.timed_out" in facts
        if timed_out:
            passed = False
        results.append(Result(check, measured, passed, exit_code, timed_out))
    return results


def _passes(
    kind: str, comparator: str, expected: Any, measured: Any, exit_code: int | None,
) -> bool:
    if comparator == "any_of":
        return any(_passes(kind, c, value, measured, exit_code) for c, value in expected)
    if kind == "command" and comparator in _NEEDS_SUCCESS and exit_code != 0:
        return False
    if kind == "gpu_model" and comparator == "contains":
        return measured is not None and _has_words(str(expected), str(measured))
    try:
        return compare(comparator, expected, measured)
    except ComparisonError:
        return False


def _has_words(wanted: str, text: str) -> bool:
    """Find whole words, so that A100 is not in "GA100GL [A30 PCIe]"."""
    pattern = rf"(?<![a-z0-9]){re.escape(wanted.strip().lower())}(?![a-z0-9])"
    return re.search(pattern, text.lower()) is not None


def compare(comparator: str, expected: Any, actual: Any) -> bool:
    if actual is None:
        return False
    if comparator in ("exit", "gpus", "set"):
        return bool(actual == expected)
    if comparator == "kind":
        if expected == "any":
            return bool(actual != "missing")
        return bool(actual == expected or (expected == "dir" and actual == "mount"))
    if comparator == "eq":
        if isinstance(expected, int | float) and isinstance(actual, int | float):
            return expected == actual
        return str(expected).strip().lower() == str(actual).strip().lower()
    if comparator == "gte":
        return _number(actual) >= float(expected)
    if comparator == "lte":
        return _number(actual) <= float(expected)
    if comparator == "prefix":
        return str(actual).strip().lower().startswith(str(expected).strip().lower())
    if comparator == "contains":
        return str(expected).strip().lower() in str(actual).strip().lower()
    if comparator == "version_eq":
        wanted = _version(expected)
        return _version(actual)[: len(wanted)] == wanted
    if comparator == "version_lt":
        return not compare("version_gte", expected, actual)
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


def _fact_name(check: Check) -> str:
    return check.kind if check.kind in DEFAULT_KINDS else check.id


def _measured(check: Check, facts: dict[str, str]) -> str | int | bool | None:
    if check.kind == "command" and check.comparator != "exit":
        return facts.get(f"{check.id}.output")
    raw = facts.get(_fact_name(check))
    if raw is None:
        return None
    value = KINDS[check.kind].value
    if check.kind == "command" or value == "int":
        return _int(raw)
    if value == "bool" or check.comparator == "set":
        return raw == "true"
    return raw


def find_version(text: str) -> tuple[str, str] | None:
    """The version in the text, and the line it is on."""
    lines = [_COLOR.sub("", line) for line in text.splitlines()]
    lines = [line for line in lines if not _SHELL_ERROR.search(line)]
    for pattern in _VERSIONS:
        for line in lines:
            match = pattern.search(line)
            if match:
                return match.group(1), line
    return None


def _version(value: Any) -> tuple[int, ...]:
    found = find_version(str(value))
    if found is None:
        raise ComparisonError(f"{value!r} is not a version")
    return tuple(int(part) for part in found[0].split("."))


def _number(value: Any) -> float:
    if not _NUMBER.fullmatch(str(value).strip()):
        raise ComparisonError(f"{value!r} is not a number")
    return float(value)


def _int(raw: str | None) -> int | None:
    try:
        return int(raw) if raw is not None else None
    except ValueError:
        return None
