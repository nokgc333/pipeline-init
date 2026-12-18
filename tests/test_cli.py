import json
import os
import runpy
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from pipeline_init import __version__
from pipeline_init.cli import ExitCode, main, run
from pipeline_init.config.project import ConfigError
from pipeline_init.config.rulesets import RulesetError, load_ruleset
from pipeline_init.errors import PipelineInitError
from pipeline_init.init import render_config
from pipeline_init.output import INTERNAL_ERROR_DETAILS, CommandResult, OutputFormat, error_details


def raise_runtime_error() -> CommandResult:
    raise RuntimeError("boom")


def raise_keyboard_interrupt() -> CommandResult:
    raise KeyboardInterrupt


def raise_config_error() -> CommandResult:
    raise ConfigError("p.toml", "project.name", "expected non-empty string")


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


@pytest.mark.parametrize("argv", [[], ["--format", "json"]])
def test_no_command(argv: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    assert main(argv) == ExitCode.USAGE
    captured = capsys.readouterr()
    assert "usage:" in captured.err
    assert captured.out == ""


def test_run_success(capsys: pytest.CaptureFixture[str]) -> None:
    assert run("demo", lambda: CommandResult(0)) == ExitCode.OK
    assert capsys.readouterr().out == ""
    assert run("demo", lambda: CommandResult(ExitCode.VIOLATIONS)) == ExitCode.VIOLATIONS


@pytest.mark.parametrize("text, expected", [("hello", "hello\n"), ("", "")])
def test_run_human_output(text: str, expected: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert run("demo", lambda: CommandResult(0, text)) == ExitCode.OK
    captured = capsys.readouterr()
    assert captured.out == expected
    assert captured.err == ""


@pytest.mark.parametrize(
    "error",
    [
        ConfigError("p.toml", "project.name", "expected non-empty string"),
        RulesetError("r.toml", "tokens", "expected table"),
    ],
)
def test_run_invalid_config(error: PipelineInitError, capsys: pytest.CaptureFixture[str]) -> None:
    def command() -> CommandResult:
        raise error

    assert run("demo", command) == ExitCode.INVALID_CONFIG
    captured = capsys.readouterr()
    assert captured.err == f"error: {error}\n"
    assert captured.out == ""


@pytest.mark.parametrize("debug", [False, True])
def test_run_internal_error(debug: bool, capsys: pytest.CaptureFixture[str]) -> None:
    assert run("demo", raise_runtime_error, debug=debug) == ExitCode.INTERNAL
    captured = capsys.readouterr()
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
        run("demo", raise_keyboard_interrupt)


@pytest.mark.parametrize(
    "command, expected_code, expected_result, expected_error",
    [
        (lambda: CommandResult(0, data={"n": 1}), 0, {"n": 1}, None),
        (lambda: CommandResult(ExitCode.VIOLATIONS), 1, None, None),
        (
            raise_config_error,
            3,
            None,
            error_details(ConfigError("p.toml", "project.name", "expected non-empty string")),
        ),
        (raise_runtime_error, 5, None, INTERNAL_ERROR_DETAILS),
    ],
)
def test_run_json(
    command: Callable[[], CommandResult],
    expected_code: int,
    expected_result: dict[str, object] | None,
    expected_error: dict[str, str | None] | None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = run("demo", command, output_format="json")
    captured = capsys.readouterr()
    parsed = json.loads(captured.out)
    assert code == expected_code
    assert parsed["exit_code"] == code
    assert parsed["command"] == "demo"
    assert parsed["result"] == expected_result
    assert parsed["error"] == expected_error
    if expected_error is not None:
        assert captured.err.startswith("error: ")
    else:
        assert captured.err == ""


def test_run_json_unserializable_data(capsys: pytest.CaptureFixture[str]) -> None:
    code = run("demo", lambda: CommandResult(0, data={"bad": object()}), output_format="json")
    captured = capsys.readouterr()
    parsed = json.loads(captured.out)
    assert code == ExitCode.INTERNAL
    assert parsed["exit_code"] == code
    assert parsed["command"] == "demo"
    assert parsed["result"] is None
    assert parsed["error"] == INTERNAL_ERROR_DETAILS
    assert captured.err.startswith("error: ")


def test_invalid_format() -> None:
    with pytest.raises(SystemExit) as error:
        main(["--format", "xml"])
    assert error.value.code == 2


def test_module_version(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["pipeline-init", "--version"])
    with pytest.raises(SystemExit) as error:
        runpy.run_module("pipeline_init", run_name="__main__")
    assert error.value.code == 0


@pytest.fixture
def ruleset_path(tmp_path: Path) -> Path:
    path: Path = tmp_path / "ruleset.toml"
    path.write_text(
        '[ruleset]\nname = "game-ue"\nversion = "1.0.0"\n'
        '[tokens.asset]\nkind = "name"\n[templates]\nfile = "{asset}"\n',
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize("output_format", ["human", "json"])
def test_init(
    tmp_path: Path, ruleset_path: Path, output_format: str, capsys: pytest.CaptureFixture[str]
) -> None:
    target: Path = tmp_path / "project"
    argv: list[str] = ["init", str(target), "--name", "x", "--ruleset", str(ruleset_path)]
    argv.extend(["--dcc", "unreal"])
    if output_format == "json":
        argv = ["--format", "json", *argv]
    assert main(argv) == 0
    captured = capsys.readouterr()
    created: list[str] = [
        str(target),
        *(
            str(target / path)
            for path in (
                "Config",
                "Content",
                "Content/Blueprints",
                "Content/Characters",
                "Content/Environments",
                "Content/Materials",
                "Content/Props",
                "Content/Textures",
                "Config/pipeline-init-unreal.json",
            )
        ),
        str(target / "pipeline.toml"),
    ]
    assert (target / "pipeline.toml").is_file()
    assert captured.err == ""
    if output_format == "json":
        parsed = json.loads(captured.out)
        assert parsed["command"] == "init"
        assert parsed["exit_code"] == 0
        assert parsed["result"]["created"] == created
    else:
        assert captured.out.splitlines() == [f"created {path}" for path in created]
    assert main(argv) == ExitCode.CONFLICT
    captured = capsys.readouterr()
    assert captured.err.startswith("error: ")
    if output_format == "json":
        parsed = json.loads(captured.out)
        assert parsed["exit_code"] == 4
        assert parsed["error"]["location"] == "pipeline.toml"
    else:
        assert captured.out == ""


@pytest.mark.parametrize("options", [[], ["--name", "x", "--dcc", "maya"]])
def test_init_invalid_arguments(tmp_path: Path, ruleset_path: Path, options: list[str]) -> None:
    argv: list[str] = ["init", str(tmp_path / "project")]
    if options:
        argv.extend(["--ruleset", str(ruleset_path), *options])
    with pytest.raises(SystemExit) as error:
        main(argv)
    assert error.value.code == 2


def test_init_bundled_ruleset(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    dccs: list[str] = ["--dcc", "houdini", "--dcc", "unreal", "--dcc", "blender"]
    durations = []
    for index in range(5 if sys.platform == "win32" else 3):
        capsys.readouterr()
        target = tmp_path / f"project-{index}"
        argv = [
            "--format",
            "json",
            "init",
            str(target),
            "--name",
            "x",
            "--ruleset",
            "game-ue",
            *dccs,
        ]
        started = time.perf_counter()
        assert main(argv) == 0
        durations.append(time.perf_counter() - started)
    assert min(durations) < 1, durations
    config: str = (target / "pipeline.toml").read_text(encoding="utf-8")
    assert 'ruleset = "game-ue"' in config
    captured = capsys.readouterr()
    parsed = json.loads(captured.out)
    folders: tuple[str, ...] = (
        "assets",
        "assets/characters",
        "assets/props",
        "assets/environments",
        "source",
        "exports",
        "renders",
        "docs",
        "houdini",
        "houdini/packages",
        "Config",
        "Content",
        "Content/Blueprints",
        "Content/Characters",
        "Content/Environments",
        "Content/Materials",
        "Content/Props",
        "Content/Textures",
        "blender",
        "blender/libraries",
        "blender/textures",
        "houdini/packages/pipeline_init.json",
        "Config/pipeline-init-unreal.json",
        "blender/pipeline-init.json",
    )
    assert parsed["result"]["created"] == [
        str(target),
        *(str(target / folder) for folder in folders),
        str(target / "pipeline.toml"),
    ]
    assert 'ruleset_version = "0.4.0"' in config


def test_init_unknown_ruleset(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    argv: list[str] = [
        "--format",
        "json",
        "init",
        str(tmp_path / "project"),
        "--name",
        "x",
        "--ruleset",
        "game",
    ]
    assert main(argv) == 3
    captured = capsys.readouterr()
    parsed = json.loads(captured.out)
    assert parsed["error"]["location"] == "ruleset"


@pytest.mark.parametrize(
    "output_format", [pytest.param("human", id="human"), pytest.param("json", id="json")]
)
def test_init_add_missing(
    tmp_path: Path, output_format: str, capsys: pytest.CaptureFixture[str]
) -> None:
    target: Path = tmp_path / "project"
    assert main(["init", str(target), "--name", "x", "--ruleset", "game-ue"]) == 0
    capsys.readouterr()
    argv: list[str] = ["init", str(target), "--add-missing"]
    if output_format == "json":
        argv = ["--format", "json", *argv]
    assert main(argv) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    if output_format == "json":
        parsed = json.loads(captured.out)
        assert parsed["result"]["created"] == []
    else:
        assert captured.out == "nothing to add\n"


@pytest.mark.parametrize(
    "options, message",
    [
        pytest.param(
            ["--add-missing", "--name", "x"],
            "--name and --dcc cannot be used with --add-missing",
            id="add-name",
        ),
        pytest.param(
            ["--add-missing", "--dcc", "unreal"],
            "--name and --dcc cannot be used with --add-missing",
            id="add-dcc",
        ),
        pytest.param(
            ["--name", "x"], "the following arguments are required: --ruleset", id="missing-ruleset"
        ),
    ],
)
def test_init_argument_combinations(
    tmp_path: Path, options: list[str], message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as error:
        main(["init", str(tmp_path / "project"), *options])
    assert error.value.code == 2
    assert message in capsys.readouterr().err


def test_init_add_missing_custom_ruleset_without_file(
    tmp_path: Path, ruleset_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target: Path = tmp_path / "project"
    ruleset_path.write_text(
        ruleset_path.read_text(encoding="utf-8").replace('"game-ue"', '"custom"'),
        encoding="utf-8",
    )
    assert main(["init", str(target), "--name", "x", "--ruleset", str(ruleset_path)]) == 0
    (target / "pipeline.toml").write_text(
        render_config("x", load_ruleset(ruleset_path), []), encoding="utf-8"
    )
    capsys.readouterr()
    assert main(["init", str(target), "--add-missing"]) == 3
    stderr: str = capsys.readouterr().err
    assert "project.ruleset" in stderr
    assert "--ruleset" in stderr


def test_init_escaping_folder(tmp_path: Path, ruleset_path: Path) -> None:
    target: Path = tmp_path / "project"
    outside: Path = tmp_path / "outside"
    target.mkdir()
    outside.mkdir()
    try:
        (target / "assets").symlink_to(outside, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"directory symlinks unavailable: {error}")
    ruleset_path.write_text(
        ruleset_path.read_text(encoding="utf-8") + '[layout]\nfolders = ["assets/characters"]\n',
        encoding="utf-8",
    )
    assert main(["init", str(target), "--name", "x", "--ruleset", str(ruleset_path)]) == 4
    assert list(outside.iterdir()) == []
    assert not (target / "pipeline.toml").exists()


@pytest.mark.parametrize("output_format", ["human", "json"])
@pytest.mark.parametrize("failure", ["write", "flush"])
@pytest.mark.parametrize("code", [0, 1, 3, 5])
def test_broken_stdout_preserves_exit_code(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    output_format: OutputFormat,
    failure: str,
    code: int,
) -> None:
    class ClosedPipe:
        def write(self, text: str) -> int:
            if failure == "write":
                raise BrokenPipeError
            return len(text)

        def flush(self) -> None:
            raise BrokenPipeError

        def fileno(self) -> int:
            return stream.fileno()

    def command() -> CommandResult:
        if code == 3:
            return raise_config_error()
        if code == 5:
            return raise_runtime_error()
        return CommandResult(code, "output")

    path = tmp_path / "output"
    with path.open("w") as stream, monkeypatch.context() as patch:
        patch.setattr(sys, "stdout", ClosedPipe())
        assert run("check", command, output_format=output_format, debug=True) == code
        if code in {0, 1} or output_format == "json":
            os.write(stream.fileno(), b"discarded")
    assert path.read_bytes() == b""
    captured = capsys.readouterr()
    assert "BrokenPipeError" not in captured.err


@pytest.mark.parametrize("command", ["parser", "check", "bump"])
def test_other_commands_do_not_scan_adapter_entry_points(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    command: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Keep parser construction and non-init commands independent of plugin scanning."""
    import importlib.metadata

    from pipeline_init.cli import build_parser
    from pipeline_init.init import init_project

    init_project(tmp_path, "sample", "generic", [])
    source = tmp_path / "assets/tree_v001.png"
    source.write_bytes(b"original")
    monkeypatch.chdir(tmp_path)

    def forbidden_scan(*args: object, **kwargs: object) -> object:
        raise AssertionError("entry points must not be scanned")

    monkeypatch.setattr(importlib.metadata, "entry_points", forbidden_scan)
    if command == "parser":
        assert build_parser().parse_args(["check", "assets/tree_v001.png"]).command == "check"
    else:
        assert main([command, "assets/tree_v001.png"]) == 0
    assert capsys.readouterr().err == ""
    assert source.read_bytes() == b"original"
    assert not (tmp_path / "assets/tree_v002.png").exists()


@pytest.mark.parametrize("dcc", ["houdini", "unreal", "blender"])
def test_original_dcc_without_adapter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dcc: str
) -> None:
    """Continue recording the original three DCCs when no adapter is registered."""
    import importlib.metadata
    import tomllib

    import pipeline_init.registry

    monkeypatch.setattr(importlib.metadata, "entry_points", lambda **kwargs: ())
    monkeypatch.setattr(pipeline_init.registry, "BUILTIN_ADAPTERS", {})
    argv = ["init", str(tmp_path), "--name", "sample", "--ruleset", "generic", "--dcc", dcc]
    assert main(argv) == 0
    config = tomllib.loads((tmp_path / "pipeline.toml").read_text(encoding="utf-8"))
    assert config["dcc"] == {dcc: {"enabled": True}}
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "assets",
        "docs",
        "exports",
        "pipeline.toml",
    ]


def test_unknown_dcc_lists_dynamic_choices(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Reject unknown init DCCs with both original and discovered accepted names."""
    import importlib.metadata

    entry = importlib.metadata.EntryPoint("dummy", "not_imported:factory", "pipeline_init.adapters")
    monkeypatch.setattr(importlib.metadata, "entry_points", lambda **kwargs: (entry,))
    with pytest.raises(SystemExit) as error:
        main(
            [
                "init",
                str(tmp_path),
                "--name",
                "sample",
                "--ruleset",
                "generic",
                "--dcc",
                "absent",
            ]
        )
    assert error.value.code == 2
    message = capsys.readouterr().err
    assert "invalid choice" in message
    for name in ("houdini", "unreal", "blender", "dummy"):
        assert name in message
    assert list(tmp_path.iterdir()) == []


def test_check_subprocess_never_imports_adapter_package(tmp_path: Path) -> None:
    """Inspect a fresh interpreter after CLI import and a successful check command."""
    import subprocess

    from pipeline_init.init import init_project

    init_project(tmp_path, "sample", "generic", [])
    source = (
        "import sys\n"
        "from pipeline_init.cli import main\n"
        "assert not any(n == 'pipeline_init.adapters' or n.startswith('pipeline_init.adapters.') "
        "for n in sys.modules)\n"
        "assert main(['check', 'assets/tree_v001.png']) == 0\n"
        "assert not any(n == 'pipeline_init.adapters' or n.startswith('pipeline_init.adapters.') "
        "for n in sys.modules)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", source],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "No problems found\n"
    assert result.stderr == ""
