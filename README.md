# experiment-validator

Check an experiment environment against a `rubric.toml` file.

## Install

Install [uv](https://docs.astral.sh/uv/).

## Use

The host must run Linux with bash. Log in to it with an SSH key (passwords not supported).

Run the default checks on a host over SSH:

```bash
uvx experiment-validator --host cc@192.0.2.10
```

Check this host against a rubric:

```bash
uvx experiment-validator --rubric rubric.toml
```

Check a host over SSH against a rubric:

```bash
uvx experiment-validator --rubric rubric.toml --host cc@192.0.2.10
```

Print JSON instead of a table:

```bash
uvx experiment-validator --rubric rubric.toml --host cc@192.0.2.10 --json
```

Example output:

```
STAGE           CHECK           RESULT  EXPECTED       MEASURED
env_setup       ssh_reachable   pass    reachable      reachable
env_setup       dns_resolves    pass    resolves       resolves
env_setup       cpu_arch        -                      x86_64
env_setup       cpu_count       -                      64
env_setup       mem_gb          -                      251
env_setup       disk_gb         -                      480
env_setup       ubuntu          pass    Ubuntu 22.04*  Ubuntu 22.04
env_setup       kernel          -                      5.15.0-91-generic
env_setup       gpu_model       -                      NVIDIA Corporation GA100 [A100 PCIe 40GB]
env_setup       gpus            pass    >= 2           2
env_setup       nvidia-driver   pass    2 GPUs         2 GPUs
env_setup       torch           pass    >= 2.3         2.4.1
artifact_build  torch-sees-gpu  pass    exit 0         exit 0
artifact_build  kernels-built   fail    file           missing
7 passed, 1 failed
```

| Exit code | Meaning |
|---|---|
| 0 | Every check passed |
| 1 | A check failed |
| 2 | The rubric has an error, or the probe did not finish. The results it reached are still printed. |

Start a rubric from [docs/rubric.toml](docs/rubric.toml). Every setting, kind and comparator is in [docs/rubric.md](docs/rubric.md).

To run the probe over your own SSH connection, use the library. See [docs/library.md](docs/library.md).

## Test

```bash
uv sync
```

```bash
uv run ruff check
```

```bash
uv run mypy
```

```bash
uv run pytest
```
