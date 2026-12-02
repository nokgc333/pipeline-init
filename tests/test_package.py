import re

from pipeline_init import __version__


def test_version_is_semver_core() -> None:
    assert isinstance(__version__, str)
    assert re.fullmatch(r"^\d+\.\d+\.\d+$", __version__) is not None
