"""Exercise composed message retention and presentation failure paths."""

import copy
import pickle
from pathlib import Path

import pytest

from pipeline_init.bump import _source_path
from pipeline_init.cli import _Parser, main
from pipeline_init.errors import BumpInputError
from pipeline_init.init import init_project
from pipeline_init.messages import msg, render


def test_composed_message_copy() -> None:
    """Retain nested localization through copying and Python serialization."""
    text = msg("doctor.refuse", reason=msg("doctor.symlink"))
    for copied in (copy.copy(text), copy.deepcopy(text), pickle.loads(pickle.dumps(text))):
        assert copied == "is a symlink; init --add-missing would refuse"
        assert render(copied, "ja") == "シンボリックリンク。init --add-missing は拒否"
        assert dict(copied.params) == dict(text.params)


def test_source_os_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Preserve external filesystem reasons as English fallback input errors."""

    def broken(self: Path, strict: bool = False) -> Path:
        raise OSError("filesystem unavailable")

    monkeypatch.setattr(Path, "resolve", broken)
    with pytest.raises(BumpInputError, match="filesystem unavailable"):
        _source_path(tmp_path, "source.blend")


def test_parser_reuses_selected_language(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep the chosen language for repeated usage errors on the same parser."""
    parser = _Parser(prog="pipeline-init")
    parser.language = "ja"
    monkeypatch.setenv("PIPELINE_INIT_LANG", "en")
    for _ in range(2):
        with pytest.raises(SystemExit) as raised:
            parser.error(msg("cli.one_path"))
        assert raised.value.code == 2
        assert "PATH は 1 つだけ指定が必要" in capsys.readouterr().err


def test_check_usage_resolves_once(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Share run's language with application-written path usage diagnostics."""
    init_project(tmp_path, "sample", "generic", [])
    monkeypatch.chdir(tmp_path)
    calls: list[object] = []

    def resolve(environ: object) -> str:
        calls.append(environ)
        return "ja"

    monkeypatch.setattr("pipeline_init.cli.resolve_language", resolve)
    with pytest.raises(SystemExit):
        main(["check", "assets"])
    assert len(calls) == 1
    assert "ファイルを指定" in capsys.readouterr().err


@pytest.mark.parametrize("command", [["check"], ["bump", "one", "two"]])
def test_json_usage_stays_english(
    command: list[str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Keep application usage diagnostics English when JSON format is requested."""
    monkeypatch.setenv("PIPELINE_INIT_LANG", "ja")
    with pytest.raises(SystemExit) as raised:
        main(["--format", "json", *command])
    assert raised.value.code == 2
    assert "exactly one" in capsys.readouterr().err
