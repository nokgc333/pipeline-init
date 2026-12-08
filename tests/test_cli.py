import runpy
import sys

import pytest
from pipeline_init.cli import ExitCode, main, run
from pipeline_init.errors import PipelineInitError

from pipeline_init import __version__
from pipeline_init.config.project import ConfigError
from pipeline_init.config.rulesets import RulesetError


def raise_runtime_error() -> int:
    raise RuntimeError("boom")


def raise_keyboard_interrupt() -> int:
    raise KeyboardInterrupt


def test_exit_codes() -> None:
    assert {name: member.value for name, member in ExitCode.__members__.items()} == {
        "OK": 0,
        "VIOLATIONS": 1,
        "USAGE": 2,
        "INVALID_CONFIG": 3,
        "CONFLICT": 4,
        "INTERNAL": 5,
    }


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as error:
        main(["--version"])
    assert error.value.code == 0
    assert capsys.readouterr().out == f"pipeline-init {__version__}\n"


def test_unknown_option(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as error:
        main(["--no-such-option"])
    assert error.value.code == ExitCode.USAGE
    assert "usage:" in capsys.readouterr().err


def test_no_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == ExitCode.USAGE
    captured: pytest.CaptureResult[str] = capsys.readouterr()
    assert "usage:" in captured.err
    assert captured.out == ""


def test_run_success() -> None:
    assert run(lambda: 0) == ExitCode.OK
    assert run(lambda: ExitCode.VIOLATIONS) == ExitCode.VIOLATIONS


@pytest.mark.parametrize(
    "error",
    [
        ConfigError("p.toml", "project.name", "expected non-empty string"),
        RulesetError("r.toml", "tokens", "expected table"),
    ],
)
def test_run_invalid_config(error: PipelineInitError, capsys: pytest.CaptureFixture[str]) -> None:
    def raise_config_error() -> int:
        raise error

    assert run(raise_config_error) == ExitCode.INVALID_CONFIG
    captured: pytest.CaptureResult[str] = capsys.readouterr()
    assert captured.err == f"error: {error}\n"
    assert captured.out == ""


@pytest.mark.parametrize("debug", [False, True])
def test_run_internal_error(debug: bool, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(raise_runtime_error, debug=debug) == ExitCode.INTERNAL
    captured: pytest.CaptureResult[str] = capsys.readouterr()
    assert captured.out == ""
    if debug:
        assert "Traceback" in captured.err
        assert "RuntimeError: boom" in captured.err
    else:
        assert "--debug" in captured.err
        assert "Traceback" not in captured.err
        assert "boom" not in captured.err


def test_run_keyboard_interrupt() -> None:
    with pytest.raises(KeyboardInterrupt):
        run(raise_keyboard_interrupt)


def test_module_version(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["pipeline-init", "--version"])
    with pytest.raises(SystemExit) as error:
        runpy.run_module("pipeline_init", run_name="__main__")
    assert error.value.code == 0
