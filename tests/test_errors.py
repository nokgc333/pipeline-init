import pytest

from pipeline_init.config.project import ConfigError
from pipeline_init.config.rulesets import RulesetError
from pipeline_init.errors import PipelineInitError


@pytest.mark.parametrize("error_type", [ConfigError, RulesetError])
def test_error_inheritance(error_type: type[ValueError]) -> None:
    assert issubclass(error_type, PipelineInitError)
    assert issubclass(error_type, ValueError)


def test_error_details() -> None:
    error: PipelineInitError = PipelineInitError("a.toml", "x.y", "bad")
    assert error.source == "a.toml"
    assert error.location == "x.y"
    assert error.reason == "bad"
    assert str(error) == "a.toml: x.y: bad"
