# Rubric reference

Write the rubric in TOML, usually as `rubric.toml`. Start from the [example](rubric.toml).

## Settings

| Setting | Default | Use |
|---|---|---|
| `python` | `python3` | Python interpreter for `python_version` and `pip_package` checks |
| `dns_host` | `pypi.org` | Hostname for the `dns_resolves` check |
| `timeout_s` | `60` | Time limit for each check, in seconds |

## Checks

Write each check as a `[[checks]]` table.

| Field | Value |
|---|---|
| `id` | Unique name shown in the table, such as `fastattn-cloned`. Letters, digits, `-` and `_`. |
| `stage` | `hardware`, `env_setup` or `artifact_build` |
| `description` | One sentence, such as `PyTorch 2.3 or later is installed` |
| `kind` | One of the kinds below |
| `expect` | One comparator and its value, such as `{ gte = 2 }` |
| `target`, `run` or `path` | What to check, for the kinds that take one |

Checks run in a login shell from the home folder. Set environment variables in `~/.profile`, not `~/.bashrc`.

A path can start with `~` or `$HOME`.

## Default checks

Every run includes these checks. To pass or fail one on a value, add a check of the same kind.

| Kind | Value | Without a rubric check |
|---|---|---|
| `ssh_reachable` | SSH login succeeds. Only with `--host`. | Pass or fail |
| `dns_resolves` | `dns_host` resolves | Pass or fail |
| `cpu_arch` | `uname -m`, such as `x86_64` | Reported |
| `cpu_count` | `nproc` | Reported |
| `mem_gb` | Online memory, in GiB | Reported |
| `disk_gb` | Size of the largest disk, in GB | Reported |
| `os_release` | Name and version from `/etc/os-release`, such as `Ubuntu 22.04` | Reported |
| `kernel` | `uname -r` | Reported |
| `gpu_model` | Model of the first NVIDIA or AMD GPU | Reported |
| `gpu_count` | Number of NVIDIA and AMD GPUs on the PCI bus, with or without a driver | Reported |

Reported checks fail if the value is missing.

## Kinds

| Kind | Field | Value | Expect |
|---|---|---|---|
| `command` | `run`: a shell command | Exit code, or output and errors | `exit`, or a text comparator on the output |
| `path` | `path`: a file or folder | `file`, `dir` or `missing` | `kind`: `file`, `dir` or `any` |
| `env_var` | `target`: a variable name | Value of the variable, or whether it has one | `set`, `eq`, `prefix`, `contains` |
| `nvidia_smi` | | Number of GPUs in `nvidia-smi -L` | `gpus` |
| `rocm_smi` | | Number of GPUs in `rocm-smi --showid` | `gpus` |
| `package_installed` | `target`: a dpkg or rpm package | Installed or not | `eq` true or false |
| `python_version` | | Version of `python` | Text comparators |
| `pip_package` | `target`: a Python package | Version installed for `python` | Text comparators |
| `node_version` | | `node --version` | Text comparators |
| `npm_package` | `target`: an npm package | Version installed globally | Text comparators |
| `docker_running` | | Docker service is active | `eq` true or false |
| `docker_gpu` | | Docker has the NVIDIA runtime | `eq` true or false |
| `container_running` | `target`: an image | A container of the image is running | `eq` true or false |
| `port_listening` | `target`: a port | A TCP socket listens on the port | `eq` true or false |
| `git_head` | `path`: a repository | Commit hash of `HEAD` | Text comparators |
| Any default kind | | As above | `eq` and `gte` for numbers, `eq` for true or false, text comparators for text |

The `docker_gpu` and `container_running` checks need passwordless `sudo` on the host.

### Secrets

Use `{ set = true }` to check a token or password. The value never leaves the host. It passes for any value, including a placeholder.

## Comparators

The text comparators are `eq`, `prefix`, `contains`, `version_eq` and `version_gte`.

| Comparator | Passes if the measured value |
|---|---|
| `eq` | Equals the expected value, ignoring case |
| `gte` | Is a number at least the expected value |
| `prefix` | Starts with the expected value, ignoring case |
| `contains` | Contains the expected value, ignoring case. On `gpu_model`, only as whole words: `A100` does not match `GA100GL [A30 PCIe]`. |
| `version_eq` | Has a version that starts with the expected parts. `2.3` matches `2.3.1`. |
| `version_gte` | Has a version at least the expected one. `24` passes `Docker version 24.0.7`. |
| `set` | `true`: has a value that is not empty. `false`: does not. |
| `exit` | Is the expected exit code |
| `kind` | Is the expected `file` or `dir`. `any` passes anything that exists. |
| `gpus` | Is the expected number of GPUs |

On a `command` check, the version comparators pass only if the command exits with 0.

The version is the first dotted number in the output, or the first whole number if there is none. Java 8 reports itself as `1.8`.
