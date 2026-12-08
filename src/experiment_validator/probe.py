"""Build the probe script and parse its output."""

from __future__ import annotations

import base64
import binascii
import shlex
from importlib.resources import files

from experiment_validator.rubric import DEFAULT_KINDS, Rubric

_SCRIPT = files("experiment_validator").joinpath("probe.sh")


def build_probe_script(rubric: Rubric) -> str:
    lines = [
        f"python={_shell_path(rubric.python)}",
        f"dns_host={shlex.quote(rubric.dns_host)}",
        f"timeout_s={rubric.timeout_s}",
        "{",
        _SCRIPT.read_text().strip(),
    ]
    for check in rubric.checks:
        if check.kind in DEFAULT_KINDS:
            continue
        args = [shlex.quote(check.id)]
        if check.target is not None:
            args.append(shlex.quote(check.target))
        if check.run is not None:
            args.append(shlex.quote(check.run))
        if check.path is not None:
            args.append(_shell_path(check.path))
        lines.append(f"check_{check.kind} {' '.join(args)}")
    lines.append("}")
    return "\n".join(lines) + "\n"


def parse_probe_output(stdout: str) -> dict[str, str]:
    facts: dict[str, str] = {}
    for line in stdout.splitlines():
        key, sep, value = line.partition("=")
        if not sep:
            continue
        if key.endswith(".output"):
            try:
                value = base64.b64decode(value, validate=True).decode(errors="replace")
            except binascii.Error:
                continue
        else:
            value = value.strip()
        facts[key.strip()] = value
    return facts


def _shell_path(path: str) -> str:
    """Quote a path for the shell, keeping a leading ~/ as the home folder."""
    if path.startswith("~/"):
        return '"$HOME"/' + shlex.quote(path[2:])
    return shlex.quote(path)
