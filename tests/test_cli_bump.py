"""Specify bump arguments, project resolution, output envelopes, and error codes."""

import json
from pathlib import Path

import pytest

from pipeline_init import load
from pipeline_init.cli import main
from pipeline_init.init import init_project

SOURCE = "assets/props/tree_model_v003.blend"
TARGET = "assets/props/tree_model_v004.blend"


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Create a discovered game project containing one versioned file."""
    root = tmp_path / "project"
    init_project(root, "sample", "game-ue", [])
    (root / SOURCE).write_bytes(b"source")
    monkeypatch.chdir(root)
    return root


@pytest.mark.parametrize("apply", [False, True])
def test_json_shape(project: Path, capsys: pytest.CaptureFixture[str], apply: bool) -> None:
    """Wrap exact project-relative result fields in the IF-002 envelope."""
    assert main(["--format", "json", "bump", SOURCE, *(["--apply"] if apply else [])]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert json.loads(captured.out) == {
        "schema_version": "1.0",
        "command": "bump",
        "exit_code": 0,
        "result": {"source": SOURCE, "next": TARGET, "version": 4, "applied": apply},
        "error": None,
    }
    assert (project / TARGET).exists() == apply


@pytest.mark.parametrize("absolute", [False, True])
def test_paths_resolve_from_subdirectory(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    absolute: bool,
) -> None:
    """Discover upwards and return POSIX paths relative to the project root."""
    monkeypatch.chdir(project / "assets")
    argument = str(project / SOURCE) if absolute else "props/./tree_model_v003.blend"
    assert main(["--format", "json", "bump", argument]) == 0
    result = json.loads(capsys.readouterr().out)["result"]
    assert result == {"source": SOURCE, "next": TARGET, "version": 4, "applied": False}


@pytest.mark.parametrize("options", [[], ["--apply"]])
def test_requires_exactly_one_path(
    project: Path, capsys: pytest.CaptureFixture[str], options: list[str]
) -> None:
    """Reject zero or multiple paths with a bump-specific usage error."""
    for paths in ([], [SOURCE, SOURCE]):
        with pytest.raises(SystemExit) as raised:
            main(["bump", *paths, *options])
        assert raised.value.code == 2
        captured = capsys.readouterr()
        assert "usage: pipeline-init bump" in captured.err
        assert "invalid choice: 'bump'" not in captured.err
        assert captured.out == ""
    assert not (project / TARGET).exists()


def test_help_shows_single_path_usage(capsys: pytest.CaptureFixture[str]) -> None:
    """Show one PATH in bump --help while still rejecting multiple paths."""
    with pytest.raises(SystemExit) as raised:
        main(["bump", "--help"])
    assert raised.value.code == 0
    out = capsys.readouterr().out
    assert "usage: pipeline-init bump [-h] [--apply] [--ruleset RULESET] PATH" in out
    assert "PATH [PATH ...]" not in out


@pytest.mark.parametrize("problem", ["missing-config", "invalid-config", "unknown", "invalid"])
def test_config_errors_exit_three(
    project: Path, capsys: pytest.CaptureFixture[str], problem: str
) -> None:
    """Map project and ruleset loading failures to configuration errors without a target."""
    options: list[str] = []
    if problem == "missing-config":
        (project / "pipeline.toml").unlink()
    elif problem == "invalid-config":
        (project / "pipeline.toml").write_text("[broken", encoding="utf-8")
    elif problem == "unknown":
        options = ["--ruleset", "unknown"]
    else:
        ruleset = project / "bad.toml"
        ruleset.write_text("[broken", encoding="utf-8")
        options = ["--ruleset", str(ruleset)]
    assert main(["--format", "json", "bump", SOURCE, "--apply", *options]) == 3
    captured = capsys.readouterr()
    document = json.loads(captured.out)
    assert document["command"] == "bump" and document["exit_code"] == 3
    assert document["result"] is None and document["error"]["reason"]
    assert captured.err.startswith("error: ")
    assert not (project / TARGET).exists()


@pytest.mark.parametrize("declared_version", [False, True])
def test_file_template_without_version_is_a_ruleset_problem(
    project: Path, capsys: pytest.CaptureFixture[str], declared_version: bool
) -> None:
    """A version token elsewhere in the ruleset does not make this template bumpable."""
    ruleset = project / "custom.toml"
    version = '[tokens.revision]\nkind = "version"\nwidth = 3\n' if declared_version else ""
    ruleset.write_text(
        '[ruleset]\nname = "game-ue"\nversion = "0.4.0"\n'
        '[tokens.asset]\nkind = "name"\n' + version + '[templates]\nfile = "{asset}.blend"\n',
        encoding="utf-8",
    )
    source = project / "assets/props/tree.blend"
    source.touch()
    assert load(project, ruleset=str(ruleset)).parse(source) == {"asset": "tree"}
    assert main(["bump", str(source), "--ruleset", str(ruleset), "--apply"]) == 3
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "version" in captured.err.lower()
    assert "ruleset" in captured.err.lower() or "template" in captured.err.lower()
    assert sorted(path.name for path in source.parent.iterdir()) == [
        "tree.blend",
        "tree_model_v003.blend",
    ]


@pytest.mark.parametrize("name", ["not-matching.blend", "tree_model.blend", "tree_model_v3.blend"])
def test_mismatched_or_missing_version_is_input_error(
    project: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    """Explain a name mismatch with its file template, keeping every input untouched."""
    source = project / "assets/props" / name
    source.write_bytes(b"keep")
    before = sorted(path.name for path in source.parent.iterdir())
    assert main(["bump", str(source), "--apply"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert name in captured.err
    assert "{asset}_{task}_v{version}.{ext}" in captured.err
    assert source.read_bytes() == b"keep"
    assert sorted(path.name for path in source.parent.iterdir()) == before


def test_ruleset_override_uses_token_kind_not_token_name(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Resolve an explicit custom ruleset and find VERSION even when called revision."""
    ruleset = project / "custom.toml"
    ruleset.write_text(
        '[ruleset]\nname = "game-ue"\nversion = "0.4.0"\n'
        '[tokens.asset]\nkind = "name"\n'
        '[tokens.revision]\nkind = "version"\nwidth = 4\n'
        '[templates]\nfile = "{asset}_r{revision}.blend"\n',
        encoding="utf-8",
    )
    source = "assets/props/tree_r0009.blend"
    (project / source).write_bytes(b"custom")
    assert load(project, ruleset=str(ruleset)).parse(source) == {
        "asset": "tree",
        "revision": "0009",
    }
    assert main(["--format", "json", "bump", source, "--ruleset", str(ruleset)]) == 0
    assert json.loads(capsys.readouterr().out)["result"] == {
        "source": source,
        "next": "assets/props/tree_r0010.blend",
        "version": 10,
        "applied": False,
    }


@pytest.mark.parametrize("apply", [False, True])
def test_collision_uses_unicode_casefold(
    project: Path, capsys: pytest.CaptureFixture[str], apply: bool
) -> None:
    """Treat sharp-s and ss as equal rather than comparing lowercase strings only."""
    ruleset = project / "custom.toml"
    ruleset.write_text(
        '[ruleset]\nname = "game-ue"\nversion = "0.4.0"\n'
        '[tokens.asset]\nkind = "name"\npattern = "[a-zß]+"\n'
        '[tokens.version]\nkind = "version"\nwidth = 3\n'
        '[templates]\nfile = "{asset}_v{version}.blend"\n',
        encoding="utf-8",
    )
    source = "assets/props/strasse_v003.blend"
    collision = project / "assets/props/straße_v004.blend"
    (project / source).write_bytes(b"source")
    collision.write_bytes(b"existing")
    assert load(project, ruleset=str(ruleset)).parse(source)["version"] == "003"
    options = ["--apply"] if apply else []
    assert main(["bump", source, "--ruleset", str(ruleset), *options]) == 4
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err
    assert collision.read_bytes() == b"existing"
    assert (project / source).read_bytes() == b"source"
    assert sorted(path.name for path in collision.parent.iterdir()) == [
        "strasse_v003.blend",
        "straße_v004.blend",
        "tree_model_v003.blend",
    ]
