import json

from pipeline_init.output import (
    INTERNAL_ERROR_DETAILS,
    CommandResult,
    error_details,
    render_json,
)

from pipeline_init.cli import ExitCode
from pipeline_init.config.project import ConfigError


def test_render_json_success() -> None:
    text = render_json("demo", 0, {"path": "assets/木.blend"}, None)
    parsed = json.loads(text)
    assert parsed == {
        "schema_version": "1.0",
        "command": "demo",
        "exit_code": 0,
        "result": {"path": "assets/木.blend"},
        "error": None,
    }
    assert list(parsed) == ["schema_version", "command", "exit_code", "result", "error"]
    assert "木" in text
    assert not text.endswith("\n")


def test_render_json_exit_code() -> None:
    text = render_json("demo", ExitCode.VIOLATIONS, None, None)
    assert json.loads(text)["exit_code"] == 1
    assert '"exit_code": 1' in text


def test_error_details() -> None:
    assert error_details(ConfigError("p.toml", "project.name", "expected non-empty string")) == {
        "source": "p.toml",
        "location": "project.name",
        "reason": "expected non-empty string",
    }


def test_internal_error_details() -> None:
    assert INTERNAL_ERROR_DETAILS == {
        "source": None,
        "location": None,
        "reason": "unexpected internal error",
    }


def test_command_result_defaults() -> None:
    result = CommandResult(0)
    assert result.text == ""
    assert result.data is None
