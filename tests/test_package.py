import re
import tomllib
from pathlib import Path

from pipeline_init import __version__


def test_version_is_semver_core() -> None:
    assert isinstance(__version__, str)
    assert re.fullmatch(r"^\d+\.\d+\.\d+$", __version__) is not None


def test_version_matches_the_project_metadata() -> None:
    # The release workflow compares the tag with pyproject.toml, so both must agree.
    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    with pyproject.open("rb") as handle:
        assert tomllib.load(handle)["project"]["version"] == __version__
