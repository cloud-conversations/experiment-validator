import os
import platform
import shutil
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import pytest

from experiment_validator.probe import build_probe_script, parse_probe_output
from experiment_validator.rubric import Check, Rubric, parse_rubric

# Fake commands for a GPU host.
FAKES = {
    "uname": 'case "$1" in -m) echo x86_64 ;; -r) echo 5.15.0-91-generic ;; esac',
    "nproc": "echo 64",
    "lsmem": "echo 'Total online memory:      268435456000'",
    "lsblk": "printf '480103981056 disk\\n1073741824 rom\\n'",
    "getent": '[ "$2" = pypi.org ]',
    "lspci": """if [ "$1" = -n ]; then
  printf '3b:00.0 0302: 10de:20f1 (rev a1)\\n5e:00.0 0302: 10de:20f1 (rev a1)\\n'
  printf '00:02.0 0300: 1a03:2000\\n'
else
  echo '3b:00.0 3D controller: NVIDIA Corporation GA100 [A100 PCIe 40GB] (rev a1)'
fi""",
    "nvidia-smi": """case "$1" in
  -L) printf 'GPU 0: NVIDIA A100 (UUID: GPU-1)\\nGPU 1: NVIDIA A100 (UUID: GPU-2)\\n' ;;
  --query-gpu=memory.total) printf '40536\\n81559\\n' ;;
  --query-gpu=name) echo 'NVIDIA H100 80GB HBM3' ;;
esac""",
    "dpkg-query": """if [ "$3" = jq ]; then echo 'install ok installed'
else echo 'unknown ok not-installed'; fi""",
    "venv-python": """case "$2" in
  *platform*) echo 3.12.3 ;;
  *importlib*) [ "$3" = torch ] && echo 2.4.1 || exit 1 ;;
esac""",
    "node": 'if [ "$1" = --version ]; then echo v20.11.1; else [ "$4" = cowsay ] && echo 1.6.0; fi',
    "npm": "echo /usr/lib/node_modules",
    "systemctl": "exit 0",
    "sudo": 'shift; "$@"',
    "docker": """case "$1" in
  info) echo '{"nvidia":{},"runc":{}}' ;;
  ps) echo 4f2a9c1b ;;
esac""",
    "ss": 'case "$2" in *:8888) echo "LISTEN 0 4096 0.0.0.0:8888 0.0.0.0:*" ;; esac',
    "git": "echo 1a2b3c4d5e6f",
    "timeout": 'shift 3; exec "$@"',
    "mountpoint": '[ "$2" = "$HOME/mnt" ]',
    "df": "printf 'Avail\\n107999999999\\n'",
}


LONG = "x" * 100
MI100 = "Advanced Micro Devices, Inc. [AMD/ATI] Arcturus GL-XL [Instinct MI100]"


def check(check_id: str, kind: str, **fields: str) -> Check:
    return Check(check_id, "env_setup", "description", kind, "eq", None, **fields)


def fake_bin(tmp_path: Path, fakes: dict[str, str]) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in fakes.items():
        fake = bin_dir / name
        fake.write_text(f"#!/bin/bash\n{body}\n")
        fake.chmod(0o755)
    return bin_dir


def probe(rubric: Rubric, env: dict[str, str]) -> dict[str, str]:
    done = subprocess.run(
        ["bash", "-s"], input=build_probe_script(rubric), capture_output=True, text=True,
        env=env, timeout=30, check=True,
    )
    return parse_probe_output(done.stdout)


def test_probe_reports_each_fact(tmp_path: Path) -> None:
    bin_dir = fake_bin(tmp_path, FAKES)
    home = tmp_path / "home"
    (home / "fastattn" / "build").mkdir(parents=True)
    (home / "fastattn" / "build" / "libfastattn.so").touch()
    (home / "mnt").mkdir()
    (home / "dangling").symlink_to("/nowhere/data")
    # A clone in the home folder that is not installed.
    (home / "cloned").mkdir()
    (home / "cloned" / "__init__.py").touch()

    rubric = Rubric(
        (
            check("jq", "package_installed", target="jq"),
            check("htop", "package_installed", target="htop"),
            check("py", "python_version"),
            check("torch", "pip_package", target="torch"),
            check("numpy", "pip_package", target="numpy"),
            check("node", "node_version"),
            check("cowsay", "npm_package", target="cowsay"),
            check("docker", "docker_running"),
            check("docker-gpu", "docker_gpu"),
            check("nginx", "container_running", target="nginx:1.27"),
            check("jupyter", "port_listening", target="8888"),
            check("repo", "git_head", path="fastattn"),
            check("kernels", "path", path="~/fastattn/build/libfastattn.so"),
            check("build-dir", "path", path="~/fastattn/build"),
            check("data", "path", path="~/data"),
            check("cuda-home", "env_var", target="CUDA_HOME"),
            check("unset", "env_var", target="NOT_SET"),
            Check("token", "env_setup", "d", "env_var", "set", True, target="HF_TOKEN"),
            Check("no-token", "env_setup", "d", "env_var", "set", True, target="NOT_SET"),
            check("driver", "nvidia_smi"),
            check("gpu-mem", "gpu_mem_gb"),
            check("mounted", "path", path="$HOME/mnt"),
            check("home", "path", path="~"),
            check("home-variable", "path", path="$HOME"),
            check("space", "free_disk_gb", path="~/not/there/yet"),
            check("space-link", "free_disk_gb", path="~/dangling"),
            check("space-file", "free_disk_gb", path="~/fastattn/build/libfastattn.so/x"),
            check("imports", "python_import", target="json.decoder", python=sys.executable),
            check("clone", "python_import", target="cloned", python=sys.executable),
            check("other-python", "python_version", python=sys.executable),
            check("no-torch", "framework_gpu", target="torch", python="/no/python"),
            check("reads-stdin", "command", run="cat"),
            check("multiline", "command", run=f"echo 'a b'\necho {LONG}; exit 3"),
        ),
        python=str(bin_dir / "venv-python"),
    )
    env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(home), "CUDA_HOME": "/cuda"}
    env["HF_TOKEN"] = "hf_12345"
    facts = probe(rubric, env)
    assert facts.pop("os_release")
    assert facts == {
        "cpu_arch": "x86_64",
        "cpu_count": "64",
        "mem_gb": "250",
        "disk_gb": "480",
        "kernel": "5.15.0-91-generic",
        "dns_resolves": "true",
        "gpu_model": "NVIDIA Corporation GA100 [A100 PCIe 40GB]",
        "gpu_count": "2",
        "jq": "true",
        "htop": "false",
        "py": "3.12.3",
        "torch": "2.4.1",
        "numpy": "",
        "node": "20.11.1",
        "cowsay": "1.6.0",
        "docker": "true",
        "docker-gpu": "true",
        "nginx": "true",
        "jupyter": "true",
        "repo": "1a2b3c4d5e6f",
        "kernels": "file",
        "build-dir": "dir",
        "data": "missing",
        "cuda-home": "/cuda",
        "driver": "2",
        "token": "true",
        "no-token": "false",
        "gpu-mem": "40",
        "mounted": "mount",
        "home": "dir",
        "home-variable": "dir",
        "space": "107",
        "imports": "true",
        "clone": "false",
        "other-python": platform.python_version(),
        "no-torch": "",
        "probe.started": "true",
        "probe.finished": "true",
        "multiline": "3",
        "multiline.output": f"a b\n{LONG}",
        "reads-stdin": "0",
        "reads-stdin.output": "",
    }


def test_probe_leaves_out_what_a_vm_lacks(tmp_path: Path) -> None:
    lspci = """if [ "$1" = -n ]; then echo '00:02.0 0300: 1af4:1050 (rev 01)'
else echo '00:02.0 VGA compatible controller: Red Hat, Inc. Virtio GPU (rev 01)'; fi"""
    fakes = {**FAKES, "lspci": lspci, "nproc": "exit 1", "lsblk": "echo '1073741824 rom'"}
    bin_dir = fake_bin(tmp_path, fakes)
    facts = probe(Rubric(), {"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path)})
    measured = [facts[k] for k in ("gpu_model", "gpu_count", "cpu_count", "disk_gb")]
    assert measured == ["", "0", "", ""]


def test_probe_counts_amd_instinct_gpus(tmp_path: Path) -> None:
    lspci = f"""if [ "$1" = -n ]; then
  printf '03:00.0 0380: 1002:738c (rev 01)\\n43:00.0 0380: 1002:738c (rev 01)\\n'
else
  echo '03:00.0 Display controller: {MI100} (rev 01)'
fi"""
    rocm_smi = f"""for i in 0 1; do
  printf 'GPU[%s]\\t\\t: Device Name: \\t\\t{MI100}\\n' $i
  printf 'GPU[%s]\\t\\t: Device ID: \\t\\t0x738c\\n' $i
done"""
    bin_dir = fake_bin(tmp_path, {**FAKES, "lspci": lspci, "rocm-smi": rocm_smi})
    rubric = parse_rubric(tomllib.loads(
        '[[checks]]\nid = "amd"\nstage = "env_setup"\ndescription = "Two AMD GPUs"\n'
        'kind = "rocm_smi"\nexpect = { gpus = 2 }\n'
    ))
    facts = probe(rubric, {"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path)})
    assert [facts[k] for k in ("gpu_model", "gpu_count", "amd")] == [MI100, "2", "2"]


def test_probe_asks_the_driver_for_an_unknown_gpu_name(tmp_path: Path) -> None:
    lspci = """if [ "$1" = -n ]; then echo '3b:00.0 0302: 10de:2330 (rev a1)'
else echo '3b:00.0 3D controller: NVIDIA Corporation Device 2330 (rev a1)'; fi"""
    bin_dir = fake_bin(tmp_path, {**FAKES, "lspci": lspci})
    facts = probe(Rubric(), {"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path)})
    assert facts["gpu_model"] == "NVIDIA H100 80GB HBM3"


def test_probe_counts_gpus_that_a_framework_can_use(tmp_path: Path) -> None:
    # Four GPUs, one of which the build does not support.
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "torch.py").write_text("""
print("noise")
class cuda:
    device_count = staticmethod(lambda: 4)
class Tensor:
    def __add__(self, other): return self
    def sum(self): return self
    def item(self): return 4.0
def ones(n, device):
    if device == "cuda:2":
        raise RuntimeError("no kernel image is available")
    return Tensor()
""")
    bin_dir = fake_bin(tmp_path, FAKES)
    env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path),
        "PYTHONPATH": str(tmp_path / "lib"),
    }
    rubric = Rubric((check("torch", "framework_gpu", target="torch", python=sys.executable),))
    assert probe(rubric, env)["torch"] == "3"


@pytest.mark.skipif(shutil.which("timeout") is None, reason="needs the timeout command")
def test_probe_survives_checks_that_hang(tmp_path: Path) -> None:
    fakes = {k: v for k, v in FAKES.items() if k != "timeout"} | {"nvidia-smi": "sleep 60"}
    bin_dir = fake_bin(tmp_path, fakes)
    rubric = Rubric(
        (
            check("hangs", "nvidia_smi"),
            check("slow", "command", run="echo a; sleep 60"),
            check("daemon", "command", run="sleep 60 & echo started"),
            check("exits-255", "command", run="exit 255"),
        ),
        timeout_s=1,
    )
    start = time.monotonic()
    facts = probe(rubric, {"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path)})
    assert time.monotonic() - start < 20
    assert (facts["hangs.timed_out"], "hangs" in facts) == ("true", False)
    assert (facts["slow.timed_out"], facts["slow.output"]) == ("true", "a")
    assert (facts["daemon"], facts["daemon.output"]) == ("0", "started")
    assert (facts["exits-255"], facts["probe.finished"]) == ("255", "true")
