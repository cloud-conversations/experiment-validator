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
        f"timeout_s={rubric.timeout_s}",
        "{",
        _SCRIPT.read_text().strip(),
    ]
    for kind in DEFAULT_KINDS:
        if kind != "ssh_reachable":
            host = f" {shlex.quote(rubric.dns_host)}" if kind == "dns_resolves" else ""
            lines.append(f"run default_{kind} {kind}{host}")
    for check in rubric.checks:
        if check.kind in DEFAULT_KINDS:
            continue
        args = [shlex.quote(check.id)]
        if check.kind in ("python_version", "pip_package"):
            args.append(_shell_path(rubric.python))
        if check.target is not None:
            args.append(shlex.quote(check.target))
        if check.run is not None:
            args.append(shlex.quote(check.run))
        if check.path is not None:
            args.append(_shell_path(check.path))
        function = f"check_{check.kind}"
        if check.comparator == "set":
            function = "check_env_set"
        # These run in the login shell. check_command sets its own time limit.
        elif check.kind not in ("command", "env_var"):
            function = f"run {function}"
        lines.append(f"{function} {' '.join(args)}")
    lines += ["finish", "}"]
    return "\n".join(lines) + "\n"


def parse_probe_output(stdout: str) -> dict[str, str]:
    facts: dict[str, str] = {}
    for line in stdout.splitlines():
        key, sep, value = line.partition("=")
        if not sep:
            continue
        if key.endswith(".output"):
            try:
                value = base64.b64decode(value, validate=True).decode(errors="replace").rstrip("\n")
            except binascii.Error:
                continue
        else:
            value = value.strip()
        facts[key.strip()] = value
    return facts


def _shell_path(path: str) -> str:
    """Quote a path for the shell, keeping a leading ~ or $HOME as the home folder."""
    if path in ("~", "$HOME"):
        return '"$HOME"'
    for home in ("~/", "$HOME/"):
        if path.startswith(home):
            return '"$HOME"/' + shlex.quote(path.removeprefix(home))
    return shlex.quote(path)
