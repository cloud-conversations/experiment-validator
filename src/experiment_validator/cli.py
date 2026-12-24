"""The experiment-validator command."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

from experiment_validator.evaluate import Result, evaluate, find_version
from experiment_validator.probe import build_probe_script, parse_probe_output
from experiment_validator.rubric import KINDS, Rubric, RubricError, parse_rubric

# Words for a true or false value, by kind.
_BOOL_WORDS = {
    "ssh_reachable": ("reachable", "unreachable"),
    "dns_resolves": ("resolves", "does not resolve"),
    "env_var": ("set", "not set"),
}

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="experiment-validator",
        description="Check a host against a rubric. The default checks always run.",
    )
    parser.add_argument("--rubric", type=Path, help="rubric file to check against")
    parser.add_argument("--host", help="user@host to check over SSH (default: this host)")
    parser.add_argument("--json", action="store_true", help="print JSON instead of a table")
    parser.add_argument(
        "--timeout", type=float, default=600,
        help="time limit for the probe, in seconds (default: %(default)s)",
    )
    args = parser.parse_args(argv)

    try:
        rubric = _load(args.rubric) if args.rubric else Rubric()
    except RubricError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    stdout, reachable, error = run_probe(build_probe_script(rubric), args.host, args.timeout)

    results = evaluate(rubric, parse_probe_output(stdout), reachable)
    print(_json(results) if args.json else _table(results))
    if error:
        print(f"error: {error} Checks it did not reach show as missing.", file=sys.stderr)
        return 2
    return 1 if any(r.passed is False for r in results) else 0


def run_probe(
    script: str, host: str | None, timeout_s: float,
) -> tuple[str, bool | None, str | None]:
    """Return the probe's output, whether SSH reached the host, and why the probe did not finish.

    Reachability is None for this host.
    """
    if host is None:
        command = ["bash", "-l", "-s"]
    else:
        command = [
            "ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new",
            "-o", "ConnectTimeout=30", "-o", "ServerAliveInterval=15",
            "--", host, "bash -l -s",
        ]
    try:
        done = subprocess.run(
            command, input=script, capture_output=True, text=True, errors="replace",
            timeout=timeout_s,
        )
    except subprocess.TimeoutExpired as exc:
        # The partial output is bytes, even with text=True.
        partial = exc.stdout or b""
        stdout = partial if isinstance(partial, str) else partial.decode(errors="replace")
        reached = None if host is None else "probe.started=true" in stdout
        return stdout, reached, f"the probe ran longer than {timeout_s:g} seconds. Raise --timeout."
    error = None
    if "probe.finished=true" not in done.stdout:
        error = "the probe stopped before it finished."
    if host is None:
        return done.stdout, None, error
    # A command on the host can also exit 255. Then the probe has started.
    if done.returncode == 255 and "probe.started=true" not in done.stdout:
        sys.stderr.write(done.stderr)
        if "REMOTE HOST IDENTIFICATION HAS CHANGED" in done.stderr:
            name = host.rpartition("@")[2]
            print(
                f"error: the host key for {name} has changed. "
                f"If the host is new, run: ssh-keygen -R {name}",
                file=sys.stderr,
            )
        return "", False, None
    if error:
        sys.stderr.write(done.stderr)
    return done.stdout, True, error


def _load(path: Path) -> Rubric:
    try:
        with path.open("rb") as file:
            data = tomllib.load(file)
    except OSError as exc:
        raise RubricError(f"{path}: {exc.strerror}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise RubricError(f"{path}: {exc}") from exc
    try:
        return parse_rubric(data)
    except RubricError as exc:
        raise RubricError(f"{path}: {exc}") from exc


def _table(results: list[Result]) -> str:
    rows = [("STAGE", "CHECK", "RESULT", "EXPECTED", "MEASURED")]
    rows += [
        (r.check.stage, r.check.id, _status(r), _expected(r), _measured(r)) for r in results
    ]
    widths = [max(len(row[i]) for row in rows) + 2 for i in range(4)]
    lines = [
        ("".join(cell.ljust(width) for cell, width in zip(row, widths)) + row[4]).rstrip()
        for row in rows
    ]
    lines.append(_summary(results))
    return "\n".join(lines)


def _json(results: list[Result]) -> str:
    checks = []
    for r in results:
        check = r.check
        entry: dict[str, Any] = {
            "id": check.id, "stage": check.stage, "description": check.description,
            "kind": check.kind,
        }
        field = KINDS[check.kind].field
        if field:
            entry[field] = getattr(check, field)
        if check.python is not None:
            entry["python"] = check.python
        entry["expect"] = _expect(check.comparator, check.expected)
        entry["measured"] = r.measured
        if r.exit_code is not None:
            entry["exit_code"] = r.exit_code
        if r.timed_out:
            entry["timed_out"] = True
        entry["result"] = {True: "pass", False: "fail", None: "reported"}[r.passed]
        checks.append(entry)
    passed, failed = _counts(results)
    return json.dumps({"results": checks, "passed": passed, "failed": failed}, indent=2)


def _expect(comparator: str | None, expected: Any) -> dict[str, Any] | None:
    if comparator is None:
        return None
    if comparator == "any_of":
        expected = [_expect(*option) for option in expected]
    return {comparator: expected}


def _summary(results: list[Result]) -> str:
    passed, failed = _counts(results)
    return f"{passed} passed, {failed} failed"


def _counts(results: list[Result]) -> tuple[int, int]:
    return sum(r.passed is True for r in results), sum(r.passed is False for r in results)


def _status(result: Result) -> str:
    return {True: "pass", False: "fail", None: "-"}[result.passed]


def _expected(result: Result) -> str:
    check = result.check
    if check.comparator is None:
        return ""
    return _expected_value(check.kind, check.comparator, check.expected)


def _expected_value(kind: str, comparator: str, value: Any) -> str:
    if comparator == "any_of":
        return " or ".join(_expected_value(kind, *option) for option in value)
    if isinstance(value, bool):
        return _bool_word(kind, value)
    return {
        "gte": f">= {value}",
        "lte": f"<= {value}",
        "version_lt": f"< {value}",
        "version_gte": f">= {value}",
        "version_eq": f"= {value}",
        "prefix": f"{value}*",
        "contains": f"*{value}*",
        "exit": f"exit {value}",
        "gpus": f"{value} GPUs",
        "kind": "exists" if value == "any" else str(value),
    }.get(comparator, str(value))


def _measured(result: Result) -> str:
    value = result.measured
    kind = result.check.kind
    if result.timed_out:
        return "timed out"
    if value is None:
        return "missing"
    if isinstance(value, bool):
        return _bool_word(kind, value)
    if kind == "command":
        if result.check.comparator == "exit":
            return f"exit {value}"
        # The exit code can be why the check failed.
        failed = not result.passed and result.exit_code
        return f"exit {result.exit_code}: {_line(result)}" if failed else _line(result)
    if kind in ("nvidia_smi", "rocm_smi"):
        return f"{value} GPUs"
    return str(value) or "none"


def _line(result: Result) -> str:
    """The output line to show for a command check."""
    lines = str(result.measured).split("\n")
    if result.check.comparator == "contains":
        wanted = str(result.check.expected).strip().lower()
        lines = [line for line in lines if wanted in line.lower()] or lines
    if (result.check.comparator or "").startswith("version_"):
        found = find_version(str(result.measured))
        lines = [found[1]] if found else lines
    return lines[0].strip()


def _bool_word(kind: str, value: bool) -> str:
    yes, no = _BOOL_WORDS.get(kind, ("true", "false"))
    return yes if value else no
