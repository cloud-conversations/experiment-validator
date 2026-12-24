import base64
import json
from pathlib import Path

import pytest

from experiment_validator.cli import main

RUBRIC = Path(__file__).parent.parent / "docs" / "rubric.toml"

HOST_FACTS = """probe.started=true
probe.finished=true
cpu_arch=x86_64
cpu_count=64
mem_gb=251
disk_gb=480
kernel=5.15.0-91-generic
os_release=Ubuntu 22.04
dns_resolves=true
gpu_model=NVIDIA Corporation GA100 [A100 PCIe 40GB]
gpu_count=2
"""


def fake_ssh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str) -> None:
    ssh = tmp_path / "ssh"
    ssh.write_text(f"#!/bin/sh\ncat >/dev/null\n{body}\n")
    ssh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")


def test_reports_example_rubric(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    output = HOST_FACTS + "nvidia-driver=2\ntorch=2.4.1\ntorch-sees-gpu=0\n"
    output += "torch-sees-gpu.output=\nkernels-built=missing\n"
    fake_ssh(tmp_path, monkeypatch, f"cat <<'EOF'\n{output}EOF")

    code = main(["--rubric", str(RUBRIC), "--host", "cc@192.0.2.10"])

    assert code == 1
    assert capsys.readouterr().out == (
        "STAGE           CHECK           RESULT  EXPECTED       MEASURED\n"
        "env_setup       ssh_reachable   pass    reachable      reachable\n"
        "env_setup       dns_resolves    pass    resolves       resolves\n"
        "env_setup       cpu_arch        -                      x86_64\n"
        "env_setup       cpu_count       -                      64\n"
        "env_setup       mem_gb          -                      251\n"
        "env_setup       disk_gb         -                      480\n"
        "env_setup       ubuntu          pass    Ubuntu 22.04*  Ubuntu 22.04\n"
        "env_setup       kernel          -                      5.15.0-91-generic\n"
        "env_setup       gpu_model       -                      "
        "NVIDIA Corporation GA100 [A100 PCIe 40GB]\n"
        "env_setup       gpus            pass    >= 2           2\n"
        "env_setup       nvidia-driver   pass    2 GPUs         2 GPUs\n"
        "env_setup       torch           pass    >= 2.3         2.4.1\n"
        "artifact_build  torch-sees-gpu  pass    exit 0         exit 0\n"
        "artifact_build  kernels-built   fail    file           missing\n"
        "7 passed, 1 failed\n"
    )


def test_accepts_a_new_host_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_ssh(tmp_path, monkeypatch, f"""case "$*" in
  *StrictHostKeyChecking=accept-new*) cat <<'EOF'
{HOST_FACTS}EOF
  ;;
  *) echo 'Host key verification failed.' >&2; exit 255 ;;
esac""")
    assert main(["--host", "cc@192.0.2.10"]) == 0


def test_fails_on_a_changed_host_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    fake_ssh(tmp_path, monkeypatch, """cat >&2 <<'EOF'
@    WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!     @
Host key verification failed.
EOF
exit 255""")

    assert main(["--host", "cc@192.0.2.10"]) == 1
    assert capsys.readouterr().err.splitlines()[-1] == (
        "error: the host key for 192.0.2.10 has changed. "
        "If the host is new, run: ssh-keygen -R 192.0.2.10"
    )


def test_shows_the_line_a_contains_check_matched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    rubric = tmp_path / "rubric.toml"
    rubric.write_text(
        '[[checks]]\nid = "nginx-serves"\nstage = "env_setup"\ndescription = "nginx serves"\n'
        'kind = "command"\nrun = "curl -s http://localhost/"\n'
        'expect = { contains = "welcome to nginx" }\n'
    )
    page = base64.b64encode(b"<!DOCTYPE html>\n<title>Welcome to nginx!</title>").decode()
    output = f"{HOST_FACTS}nginx-serves=0\nnginx-serves.output={page}\n"
    fake_ssh(tmp_path, monkeypatch, f"cat <<'EOF'\n{output}EOF")

    assert main(["--rubric", str(rubric), "--host", "cc@192.0.2.10"]) == 0
    assert capsys.readouterr().out.splitlines()[-2] == (
        "env_setup  nginx-serves   pass    *welcome to nginx*  <title>Welcome to nginx!</title>"
    )


def test_fails_when_ssh_cannot_connect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    fake_ssh(tmp_path, monkeypatch, "echo 'Connection timed out' >&2; exit 255")

    code = main(["--host", "cc@192.0.2.10"])

    assert code == 1
    lines = capsys.readouterr().out.splitlines()
    assert "env_setup  ssh_reachable  fail    reachable  unreachable" in lines


STARTED = HOST_FACTS.replace("probe.finished=true\n", "")


@pytest.mark.parametrize(
    ("then", "error"),
    [
        ("exit 255", "the probe stopped before it finished."),
        ("exec sleep 30", "the probe ran longer than 2 seconds. Raise --timeout."),
    ],
    ids=["connection drops", "probe hangs"],
)
def test_keeps_results_from_an_unfinished_probe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    then: str, error: str,
) -> None:
    facts = STARTED.replace("gpu_count=2\n", "")
    fake_ssh(tmp_path, monkeypatch, f"cat <<'EOF'\n{facts}EOF\n{then}")

    assert main(["--host", "cc@192.0.2.10", "--timeout", "2"]) == 2
    out, err = capsys.readouterr()
    assert "env_setup  ssh_reachable  pass    reachable  reachable" in out
    assert "env_setup  cpu_count      -                  64" in out
    assert "env_setup  gpu_count      fail               missing" in out
    assert err == f"error: {error} Checks it did not reach show as missing.\n"


def test_shows_new_comparators(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    rubric = tmp_path / "rubric.toml"
    head = 'stage = "hardware"\ndescription = "d"\n'
    rubric.write_text(
        f'[[checks]]\nid = "gpu"\n{head}kind = "gpu_model"\n'
        'expect = { any_of = [{ contains = "A100" }, { contains = "H100" }] }\n'
        f'[[checks]]\nid = "cuda"\n{head}kind = "command"\nrun = "nvcc --version"\n'
        'expect = { version_lt = "12" }\n'
        f'[[checks]]\nid = "slow"\n{head}kind = "framework_gpu"\ntarget = "torch"\n'
        'python = "~/venv/bin/python"\nexpect = { gte = 1 }\n'
    )
    nvcc = base64.b64encode(b"bash: line 1: nvcc: command not found").decode()
    output = f"{HOST_FACTS}cuda=127\ncuda.output={nvcc}\nslow.timed_out=true\n"
    fake_ssh(tmp_path, monkeypatch, f"cat <<'EOF'\n{output}EOF")

    args = ["--rubric", str(rubric), "--host", "cc@192.0.2.10"]
    assert main(args) == 1
    rows = [" ".join(line.split()) for line in capsys.readouterr().out.splitlines()]
    assert any(r.startswith("hardware gpu pass *A100* or *H100* NVIDIA") for r in rows)
    assert "hardware cuda fail < 12 exit 127: bash: line 1: nvcc: command not found" in rows
    assert "hardware slow fail >= 1 timed out" in rows

    main([*args, "--json"])
    results = {r["id"]: r for r in json.loads(capsys.readouterr().out)["results"]}
    assert results["gpu"]["expect"] == {"any_of": [{"contains": "A100"}, {"contains": "H100"}]}
    assert results["cuda"]["exit_code"] == 127
    assert (results["slow"]["timed_out"], results["slow"]["python"]) == (True, "~/venv/bin/python")
