# Library

Use the library to run the probe over your own SSH connection.

```python
import tomllib

from experiment_validator import build_probe_script, evaluate, parse_probe_output, parse_rubric

with open("rubric.toml", "rb") as file:
    rubric = parse_rubric(tomllib.load(file))
script = build_probe_script(rubric)
stdout = ...  # Run `bash -l -s` on the host, with the script on stdin.
results = evaluate(rubric, parse_probe_output(stdout), ssh_reachable=True)
```

| Name | Does |
|---|---|
| `parse_rubric(data)` | Builds a `Rubric` from a parsed TOML file. Raises `RubricError` with the check and what to fix. |
| `build_probe_script(rubric)` | Returns the bash script that measures the host |
| `parse_probe_output(stdout)` | Returns each fact the script printed, by name |
| `evaluate(rubric, facts, ssh_reachable)` | Returns a `Result` for each check, default checks first. Pass `ssh_reachable=None` for the local host. |

A `Result` has `check`, `measured`, `passed`, `exit_code` and `timed_out`. `passed` is `None` for a reported value. `exit_code` is only for `command` checks.

To refuse commands, reject any rubric with a `command` check.
