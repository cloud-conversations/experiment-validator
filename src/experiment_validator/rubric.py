"""Load and validate a rubric."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

STAGES = ("hardware", "env_setup", "artifact_build")

# Default checks, in table order.
DEFAULT_KINDS = (
    "ssh_reachable",
    "dns_resolves",
    "cpu_arch",
    "cpu_count",
    "mem_gb",
    "disk_gb",
    "os_release",
    "kernel",
    "gpu_model",
    "gpu_count",
)

_INT = frozenset({"eq", "gte"})
_BOOL = frozenset({"eq"})
_TEXT = frozenset({"eq", "prefix", "contains", "version_eq", "version_gte"})

_PACKAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+_-]*")
_PIP_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_NPM_NAME = re.compile(r"(@[a-z0-9][a-z0-9._~-]*/)?[a-z0-9][a-z0-9._~-]*")
_IMAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/:@-]*")
_PORT = re.compile(r"[1-9][0-9]{0,4}")
_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_PATH = re.compile(r"[^\n\0]+")
_COMMAND = re.compile(r"(?s).*\S.*")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
_VERSION = re.compile(r"v?[0-9]+(\.[0-9]+)*")


@dataclass(frozen=True)
class Kind:
    # The type of value measured: "int", "bool", "text" or "path".
    value: str
    expect: frozenset[str]
    # The extra field, such as target or run, with its pattern and error wording.
    field: str | None = None
    pattern: re.Pattern[str] | None = None
    what: str = ""


KINDS: dict[str, Kind] = {
    "ssh_reachable": Kind("bool", _BOOL),
    "dns_resolves": Kind("bool", _BOOL),
    "cpu_arch": Kind("text", _TEXT),
    "cpu_count": Kind("int", _INT),
    "mem_gb": Kind("int", _INT),
    "disk_gb": Kind("int", _INT),
    "os_release": Kind("text", _TEXT),
    "kernel": Kind("text", _TEXT),
    "gpu_model": Kind("text", _TEXT),
    "gpu_count": Kind("int", _INT),
    "package_installed": Kind("bool", _BOOL, "target", _PACKAGE, "a system package name"),
    "python_version": Kind("text", _TEXT),
    "pip_package": Kind("text", _TEXT, "target", _PIP_NAME, "a Python package name"),
    "node_version": Kind("text", _TEXT),
    "npm_package": Kind("text", _TEXT, "target", _NPM_NAME, "an npm package name"),
    "docker_running": Kind("bool", _BOOL),
    "docker_gpu": Kind("bool", _BOOL),
    "container_running": Kind("bool", _BOOL, "target", _IMAGE, "a container image"),
    "port_listening": Kind("bool", _BOOL, "target", _PORT, "a port number"),
    "git_head": Kind("text", _TEXT, "path", _PATH, "a folder"),
    "command": Kind("text", _TEXT | {"exit"}, "run", _COMMAND, "a shell command"),
    "path": Kind("path", frozenset({"kind"}), "path", _PATH, "a file or folder"),
    "env_var": Kind(
        "text", frozenset({"eq", "prefix", "contains", "set"}), "target", _ENV_NAME,
        "an environment variable name",
    ),
    "nvidia_smi": Kind("int", frozenset({"gpus"})),
    "rocm_smi": Kind("int", frozenset({"gpus"})),
}

PATH_KINDS = ("file", "dir", "any")

_SETTINGS = frozenset({"python", "dns_host", "timeout_s", "checks"})
_CHECK_FIELDS = frozenset({"id", "stage", "description", "kind", "expect"})


class RubricError(ValueError):
    """An invalid rubric."""


@dataclass(frozen=True)
class Check:
    id: str
    stage: str
    description: str
    kind: str
    # None for a reported check.
    comparator: str | None
    expected: Any = None
    target: str | None = None
    run: str | None = None
    path: str | None = None


@dataclass(frozen=True)
class Rubric:
    checks: tuple[Check, ...] = ()
    # Python interpreter for python_version and pip_package checks.
    python: str = "python3"
    # Hostname for the dns_resolves check.
    dns_host: str = "pypi.org"
    # Time limit for each check, in seconds.
    timeout_s: int = 60


def parse_rubric(data: Mapping[str, Any]) -> Rubric:
    """Build a rubric from a parsed TOML file. Raises RubricError."""
    unknown = sorted(set(data) - _SETTINGS)
    if unknown:
        raise RubricError(
            f"unknown setting {unknown[0]!r}. Use one of "
            f"{', '.join(sorted(_SETTINGS))}."
        )
    python = _text_setting(data, "python", Rubric.python)
    dns_host = _text_setting(data, "dns_host", Rubric.dns_host)
    timeout_s = data.get("timeout_s", Rubric.timeout_s)
    if not isinstance(timeout_s, int) or isinstance(timeout_s, bool) or timeout_s < 1:
        raise RubricError("set timeout_s to a whole number of seconds, 1 or more")

    entries = data.get("checks", [])
    if not isinstance(entries, list):
        raise RubricError("write each check as a [[checks]] table")
    checks: list[Check] = []
    seen: set[str] = set()
    for index, entry in enumerate(entries):
        check = _check(index, entry)
        if check.id in seen:
            raise RubricError(f"check {check.id!r}: two checks have this id. Rename one.")
        seen.add(check.id)
        checks.append(check)
    return Rubric(tuple(checks), python, dns_host, timeout_s)


def _text_setting(data: Mapping[str, Any], name: str, default: str) -> str:
    value = data.get(name, default)
    if not isinstance(value, str) or not value.strip():
        raise RubricError(f"set {name} to a non-empty string")
    return value


def _check(index: int, entry: Any) -> Check:
    if not isinstance(entry, dict):
        raise RubricError(f"checks[{index}]: write the check as a [[checks]] table")
    raw_id = entry.get("id")
    if not isinstance(raw_id, str) or not _ID.fullmatch(raw_id):
        raise RubricError(
            f"checks[{index}]: set id to letters, digits, '-' and '_', starting with a "
            "letter or digit"
        )
    name = f"check {raw_id!r}"

    kind_name = entry.get("kind")
    if kind_name not in KINDS:
        raise RubricError(f"{name}: set kind to one of {', '.join(KINDS)}")
    kind = KINDS[kind_name]
    if raw_id in DEFAULT_KINDS and raw_id != kind_name:
        raise RubricError(
            f"{name}: {raw_id} is a default check. Set kind to {raw_id}, or rename this check."
        )

    allowed = _CHECK_FIELDS | ({kind.field} if kind.field else set())
    unknown = sorted(set(entry) - allowed)
    if unknown:
        raise RubricError(
            f"{name}: unknown field {unknown[0]!r}. Use one of "
            f"{', '.join(sorted(allowed))}."
        )

    stage = entry.get("stage")
    if stage not in STAGES:
        raise RubricError(f"{name}: set stage to {', '.join(STAGES[:-1])} or {STAGES[-1]}")
    description = entry.get("description")
    if not isinstance(description, str) or not description.strip():
        raise RubricError(f"{name}: set description to a short sentence")

    fields: dict[str, str] = {}
    if kind.field and kind.pattern:
        value = entry.get(kind.field)
        if kind_name == "port_listening" and isinstance(value, int) and not isinstance(value, bool):
            value = str(value)
        if not isinstance(value, str) or not kind.pattern.fullmatch(value):
            raise RubricError(f"{name}: set {kind.field} to {kind.what}")
        fields[kind.field] = value

    comparator, expected = _expect(name, kind_name, kind, entry.get("expect"))
    return Check(raw_id, stage, description, kind_name, comparator, expected, **fields)


def _expect(name: str, kind_name: str, kind: Kind, expect: Any) -> tuple[str, Any]:
    keys = ", ".join(sorted(kind.expect))
    if not isinstance(expect, dict) or len(expect) != 1:
        raise RubricError(f"{name}: set expect to a table with one of {keys}")
    ((comparator, expected),) = expect.items()
    if comparator not in kind.expect:
        raise RubricError(
            f"{name}: {kind_name} has no {comparator} comparator. Use one of {keys}."
        )

    if comparator in ("version_eq", "version_gte"):
        ok, want = isinstance(expected, str) and bool(_VERSION.fullmatch(expected)), "a version"
    elif comparator == "gte":
        ok, want = _is_number(expected), "a number"
    elif comparator == "exit":
        ok = _is_int(expected) and 0 <= expected <= 255
        want = "an exit code from 0 to 255"
    elif comparator == "gpus":
        ok, want = _is_int(expected) and expected >= 0, "a number of GPUs"
    elif comparator == "kind":
        ok, want = expected in PATH_KINDS, " or ".join(repr(k) for k in PATH_KINDS)
    elif comparator == "set" or (comparator == "eq" and kind.value == "bool"):
        ok, want = isinstance(expected, bool), "true or false"
    elif comparator == "eq" and kind.value == "int":
        ok, want = _is_int(expected), "a whole number"
    else:
        ok, want = isinstance(expected, str), "a string"
    if not ok:
        raise RubricError(f"{name}: set expect {comparator} to {want}")
    return comparator, expected


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)
