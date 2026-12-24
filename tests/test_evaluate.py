from typing import Any

import pytest

from experiment_validator.evaluate import evaluate, find_version
from experiment_validator.rubric import DEFAULT_KINDS, Check, Rubric

CASES: list[tuple[str, dict[str, Any], dict[str, Any], dict[str, str], bool]] = [
    ("cpu_arch", {}, {"eq": "x86_64"}, {"cpu_arch": "X86_64"}, True),
    ("package_installed", {"target": "jq"}, {"eq": True}, {"x": "false"}, False),
    ("disk_gb", {}, {"gte": 20}, {"disk_gb": "9"}, False),
    ("os_release", {}, {"prefix": "Ubuntu 22.04"}, {"os_release": "Ubuntu 24.04"}, False),
    ("kernel", {}, {"version_gte": "5.15"}, {"kernel": "5.4.0-42-generic"}, False),
    ("python_version", {}, {"version_eq": "3.12"}, {"x": "3.1.2"}, False),
    (
        "command", {"run": "docker -v"}, {"version_gte": "24"},
        {"x": "0", "x.output": "Docker 24.0.7"}, True,
    ),
    ("path", {"path": "~/build"}, {"kind": "any"}, {"x": "dir"}, True),
    ("pip_package", {"target": "torch"}, {"version_gte": "0"}, {}, False),
]


@pytest.mark.parametrize(
    ("kind", "fields", "expect", "facts", "passed"), CASES,
    ids=[
        "eq ignores case", "false is not true", "gte is a minimum", "prefix",
        "versions compare as numbers", "version_eq matches whole parts",
        "version inside text", "any path kind", "missing value fails",
    ],
)
def test_check_passes_or_fails(
    kind: str, fields: dict[str, Any], expect: dict[str, Any], facts: dict[str, str],
    passed: bool,
) -> None:
    ((comparator, expected),) = expect.items()
    check_id = kind if kind in DEFAULT_KINDS else "x"
    check = Check(check_id, "env_setup", "description", kind, comparator, expected, **fields)
    results = evaluate(Rubric((check,)), facts, ssh_reachable=True)
    (result,) = [r for r in results if r.check is check]
    assert result.passed is passed


def test_default_check_fails_without_a_value() -> None:
    results = evaluate(Rubric(), {"cpu_count": "4"}, ssh_reachable=None)
    passed = {r.check.id: r.passed for r in results}
    assert (passed["cpu_count"], passed["disk_gb"]) == (None, False)


NVCC = """nvcc: NVIDIA (R) Cuda compiler driver
Copyright (c) 2005-2022 NVIDIA Corporation
Cuda compilation tools, release 11.8, V11.8.89"""


@pytest.mark.parametrize(
    ("text", "version"),
    [
        (NVCC, "11.8"),
        ('openjdk version "1.8.0_392"', "1.8.0"),
        ("openjdk 17 2021-09-14\nOpenJDK Runtime (build 17+35-Ubuntu-120.04)", "17"),
        ("\x1b[1mApache Maven 3.6.3\x1b[m", "3.6.3"),
        ("p4c 1.2.4 (SHA: 0)", "1.2.4"),
        ("2023-10-09 06:37:01.034129: I tensorflow\n2.13.0", "2.13.0"),
        ("CentOS Stream 9", "9"),
        ("bash: line 1: /opt/cuda-11.8/bin/nvcc: No such file or directory", None),
    ],
)
def test_finds_the_version_in_tool_output(text: str, version: str | None) -> None:
    found = find_version(text)
    assert (found[0] if found else None) == version


@pytest.mark.parametrize(
    ("wanted", "model", "passed"),
    [
        ("A100", "NVIDIA Corporation GA100 [A100 PCIe 40GB]", True),
        ("A100", "NVIDIA Corporation GA100GL [A30 PCIe]", False),
        ("H100", "NVIDIA Corporation GH100 [GH200 120GB / 480GB]", False),
        ("A10", "NVIDIA Corporation GA100 [A100 PCIe 40GB]", False),
        ("rtx 6000", "NVIDIA Corporation TU102GL [Quadro RTX 6000/8000]", True),
        ("A100", "NVIDIA A100-SXM4-40GB", True),
    ],
)
def test_gpu_model_matches_whole_words(wanted: str, model: str, passed: bool) -> None:
    assert run_check("gpu_model", {"contains": wanted}, {"gpu_model": model}) is passed


@pytest.mark.parametrize(
    ("kind", "expect", "facts", "passed"),
    [
        ("command", {"version_gte": "99"}, {"x": "0", "x.output": NVCC}, False),
        ("command", {"version_gte": "1"}, {"x": "1", "x.output": "tool 2.0: failed"}, False),
        ("command", {"gte": 60}, {"x": "0", "x.output": " 107\n"}, True),
        ("command", {"lte": 60}, {"x": "0", "x.output": "107"}, False),
        ("command", {"gte": 60}, {"x": "0", "x.output": "107G"}, False),
        ("command", {"gte": 60}, {"x": "1", "x.output": "107"}, False),
        ("command", {"eq": "inactive"}, {"x": "3", "x.output": "inactive"}, True),
        ("python_version", {"version_lt": "3.13"}, {"x": "3.12.3"}, True),
        ("python_version", {"version_lt": "3.13"}, {"x": "3.13.0"}, False),
        ("python_version", {"version_lt": "3.13"}, {"x": ""}, False),
        ("path", {"kind": "mount"}, {"x": "dir"}, False),
        ("path", {"kind": "dir"}, {"x": "mount"}, True),
        ("gpu_mem_gb", {"gte": 40}, {}, False),
        ("env_var", {"set": True}, {"x": "true"}, True),
        ("env_var", {"set": True}, {"x": "false"}, False),
    ],
)
def test_compares_measured_values(
    kind: str, expect: dict[str, Any], facts: dict[str, str], passed: bool,
) -> None:
    assert run_check(kind, expect, facts) is passed


@pytest.mark.parametrize(
    ("model", "passed"), [("[Tesla P100 PCIe 16GB]", True), ("[Tesla K80]", False)],
)
def test_any_of_passes_if_one_value_matches(model: str, passed: bool) -> None:
    expect = {"any_of": (("contains", "P100"), ("contains", "V100"))}
    assert run_check("gpu_model", expect, {"gpu_model": model}) is passed


@pytest.mark.parametrize(
    ("kind", "comparator", "expected", "facts"),
    [
        ("command", "contains", "a", {"own-id": "124", "own-id.output": "a"}),
        ("gpu_count", "gte", 1, {}),
    ],
)
def test_a_check_that_times_out_fails(
    kind: str, comparator: str, expected: Any, facts: dict[str, str],
) -> None:
    check = Check("own-id", "env_setup", "description", kind, comparator, expected)
    name = kind if kind in DEFAULT_KINDS else "own-id"
    results = evaluate(Rubric((check,)), {**facts, f"{name}.timed_out": "true"}, None)
    (result,) = [r for r in results if r.check is check]
    assert (result.timed_out, result.passed) == (True, False)


def run_check(kind: str, expect: dict[str, Any], facts: dict[str, str]) -> bool | None:
    ((comparator, expected),) = expect.items()
    check_id = kind if kind in DEFAULT_KINDS else "x"
    check = Check(check_id, "env_setup", "description", kind, comparator, expected)
    (result,) = [r for r in evaluate(Rubric((check,)), facts, None) if r.check is check]
    return result.passed
