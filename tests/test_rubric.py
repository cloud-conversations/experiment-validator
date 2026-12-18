import tomllib
from pathlib import Path

import pytest

from experiment_validator.rubric import RubricError, parse_rubric

DOCS = Path(__file__).parent.parent / "docs"

CHECK = "[[checks]]\n"
GOOD = """
id = "torch"
stage = "env_setup"
description = "PyTorch is installed"
kind = "pip_package"
target = "torch"
expect = { version_gte = "2.3" }
"""


def test_example_rubric_loads() -> None:
    rubric = parse_rubric(tomllib.loads((DOCS / "rubric.toml").read_text()))
    assert [c.id for c in rubric.checks] == [
        "ubuntu", "gpus", "nvidia-driver", "torch", "torch-sees-gpu", "kernels-built",
    ]


@pytest.mark.parametrize(
    ("text", "error"),
    [
        (
            CHECK + GOOD + "version = '2.3'",
            "check 'torch': unknown field 'version'. Use one of "
            "description, expect, id, kind, stage, target.",
        ),
        (
            CHECK + GOOD + CHECK + GOOD,
            "check 'torch': two checks have this id. Rename one.",
        ),
        (
            CHECK + GOOD.replace("2.3", "latest"),
            "check 'torch': set expect version_gte to a version",
        ),
        (
            CHECK + GOOD.replace("env_setup", "build"),
            "check 'torch': set stage to hardware, env_setup or artifact_build",
        ),
    ],
    ids=["unknown field", "duplicate id", "not a version", "unknown stage"],
)
def test_rejects_bad_rubric(text: str, error: str) -> None:
    with pytest.raises(RubricError) as raised:
        parse_rubric(tomllib.loads(text))
    assert str(raised.value) == error


def test_accepts_hardware_stage() -> None:
    rubric = parse_rubric(tomllib.loads(CHECK + GOOD.replace("env_setup", "hardware")))
    assert rubric.checks[0].stage == "hardware"
