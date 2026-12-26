"""Specify Japanese CLI presentation while preserving English machine interfaces."""

import io
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from importlib import import_module
from pathlib import Path
from string import Formatter
from typing import Literal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from pipeline_init.check import Finding
from pipeline_init.cli import main, run
from pipeline_init.errors import PipelineInitError
from pipeline_init.init import init_project
from pipeline_init.output import CommandResult, OutputFormat
from pipeline_init.report import build_report

SOURCE = "assets/props/tree_model_v003.blend"
TARGET = "assets/props/tree_model_v004.blend"
CASES = (
    "check_clean",
    "check_finding",
    "check_baselined",
    "check_stale_baseline",
    "check_write_baseline",
    "check_exception_warning",
    "doctor_clean",
    "doctor_layout_warning",
    "doctor_layout_error",
    "doctor_missing_project",
    "doctor_baseline_warning",
    "doctor_adapter_warning",
    "doctor_adapter_conflict",
    "doctor_exception_incomplete",
    "doctor_exception_expired",
    "doctor_version_warning",
    "init_create",
    "init_dry_run",
    "init_add_missing",
    "init_add_missing_dry_run",
    "init_nothing_missing",
    "init_conflict",
    "init_missing_config",
    "bump_preview",
    "bump_apply",
    "bump_input_error",
    "schema_write",
    "schema_conflict",
)


def _japanese(text: str) -> bool:
    return any("\u3040" <= char <= "\u30ff" or "\u4e00" <= char <= "\u9fff" for char in text)


def _baseline(root: Path, path: str) -> None:
    folder = root / ".pipeline"
    folder.mkdir(exist_ok=True)
    (folder / "baseline.json").write_text(
        json.dumps(
            {
                "format": "pipeline-baseline",
                "version": "1.0",
                "findings": [{"path": path, "rule_id": "PI-N001"}],
            }
        ),
        encoding="utf-8",
    )


def _prepare(root: Path, case: str) -> tuple[list[str], int, Callable[[], None]]:
    init_project(root, "sample", "game-ue", ["blender"])
    (root / SOURCE).write_bytes(b"source")

    def cleanup() -> None:
        pass

    bad = "assets/props/Tree_Model_v3.blend"
    if case.startswith("check_"):
        if case in {"check_baselined", "check_stale_baseline"}:
            _baseline(root, bad)
        if case == "check_baselined":
            (root / bad).touch()
            return ["check", bad], 0, cleanup
        if case == "check_stale_baseline":
            return ["check", "--all"], 0, cleanup
        if case == "check_write_baseline":
            (root / bad).touch()
            return ["check", "--all", "--write-baseline"], 0, cleanup
        if case == "check_exception_warning":
            (root / "pipeline-exceptions.toml").write_text(
                '[[exception]]\npath = "old.blend"\nrule = "PI-N001"\n'
                'reason = "legacy"\napprover = "reviewer"\n',
                encoding="utf-8",
            )
            return ["check", "--all"], 0, cleanup
        return (
            ["check", SOURCE if case == "check_clean" else bad],
            int(case != "check_clean"),
            cleanup,
        )
    if case.startswith("doctor_"):
        code = 0
        if case in {"doctor_layout_warning", "doctor_layout_error"}:
            (root / "assets/characters").rmdir()
            if case == "doctor_layout_error":
                (root / "assets/characters").touch()
                code = 3
        elif case == "doctor_missing_project":
            (root / "pipeline.toml").unlink()
            code = 3
        elif case == "doctor_baseline_warning":
            _baseline(root, "old.blend")
        elif case in {"doctor_adapter_warning", "doctor_adapter_conflict"}:
            output = root / "blender/pipeline-init.json"
            output.unlink()
            if case == "doctor_adapter_conflict":
                output.mkdir()
                code = 3
        elif case in {"doctor_exception_incomplete", "doctor_exception_expired"}:
            review = (
                'reason = "legacy"\napprover = "reviewer"\nexpires = 2000-01-01\n'
                if case == "doctor_exception_expired"
                else ""
            )
            (root / "pipeline-exceptions.toml").write_text(
                '[[exception]]\npath = "old.blend"\nrule = "PI-N001"\n' + review,
                encoding="utf-8",
            )
            code = 3 if case == "doctor_exception_incomplete" else 0
        elif case == "doctor_version_warning":
            config = root / "pipeline.toml"
            content = config.read_text(encoding="utf-8")
            version_line = next(
                line for line in content.splitlines() if line.startswith("ruleset_version = ")
            )
            version = json.loads(version_line.split(" = ", 1)[1])
            major, minor, patch = map(int, version.split("."))
            recorded = f"{major}.{minor}.{patch + 1}"
            config.write_text(
                content.replace(version_line, f'ruleset_version = "{recorded}"'), encoding="utf-8"
            )
        return ["doctor"], code, cleanup
    if case.startswith("init_"):
        if case in {"init_create", "init_dry_run"}:
            target = root / "new{project}"
            if case == "init_create":

                def cleanup() -> None:
                    shutil.rmtree(target)

            return (
                [
                    "init",
                    str(target),
                    "--name",
                    "sample",
                    "--ruleset",
                    "generic",
                    *(["--dry-run"] if case == "init_dry_run" else []),
                ],
                0,
                cleanup,
            )
        if case == "init_conflict":
            return ["init", ".", "--name", "sample", "--ruleset", "game-ue"], 4, cleanup
        if case == "init_missing_config":
            (root / "pipeline.toml").unlink()
            return ["init", "--add-missing"], 3, cleanup
        if case != "init_nothing_missing":
            folder = root / "assets/characters"
            folder.rmdir()
            if case == "init_add_missing":
                cleanup = folder.rmdir
        return (
            [
                "init",
                "--add-missing",
                *(["--dry-run"] if case == "init_add_missing_dry_run" else []),
            ],
            0,
            cleanup,
        )
    if case.startswith("bump_"):
        if case == "bump_input_error":
            return ["bump", "missing.blend"], 2, cleanup
        if case == "bump_apply":
            cleanup = (root / TARGET).unlink
        return ["bump", SOURCE, *(["--apply"] if case == "bump_apply" else [])], 0, cleanup
    output = root / "schema{project}.json"
    if case == "schema_conflict":
        output.write_text("preserve", encoding="utf-8")
    else:
        cleanup = output.unlink
    return (
        ["schema", "project", "--output", str(output)],
        int(case == "schema_conflict") * 4,
        cleanup,
    )


@pytest.fixture
def stable_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Isolate locale variables and freeze IF-003 timestamps for byte comparisons."""
    for name in ("PIPELINE_INIT_LANG", "LC_ALL", "LC_MESSAGES", "LANG"):
        monkeypatch.delenv(name, raising=False)

    def report(project: str, findings: Sequence[Finding]) -> dict[str, object]:
        return build_report(project, findings, clock=lambda: datetime(2026, 1, 1, tzinfo=UTC))

    monkeypatch.setattr("pipeline_init.cli.build_report", report)


@pytest.mark.parametrize("case", CASES)
def test_commands_human_language(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    stable_environment: None,
    case: str,
) -> None:
    """Translate each command's own lines without changing exit codes or path tokens."""
    root = tmp_path / "project"
    arguments, code, cleanup = _prepare(root, case)
    monkeypatch.chdir(root)
    outputs: list[tuple[str, str]] = []
    for language in ("en", "ja"):
        monkeypatch.setenv("PIPELINE_INIT_LANG", language)
        assert main(arguments) == code
        captured = capsys.readouterr()
        outputs.append((captured.out, captured.err))
        cleanup()
    english = "".join(outputs[0])
    japanese = "".join(outputs[1])
    assert english and not _japanese(english)
    assert japanese != english
    assert all(_japanese(line) for line in japanese.splitlines() if line), japanese
    if code in {2, 3, 4} and not case.startswith("doctor_"):
        assert outputs[1][1].startswith("error: ")
    if case == "check_finding":
        assert "PI-N001" in japanese and "assets/props/Tree_Model_v3.blend" in japanese
        assert "assets/props/tree_model_v003.blend" in japanese
        assert "suggestion:" not in japanese
    if case == "check_baselined":
        assert "[baselined]" not in japanese
    if case == "check_stale_baseline":
        assert "PI-B001" in japanese and "--write-baseline" in japanese
    if case == "doctor_layout_warning":
        assert japanese.startswith("warning: layout: assets/characters: ")
        assert "pipeline-init init --add-missing" in japanese
    if case.startswith("bump_") and code == 0:
        assert TARGET in japanese
    if case in {"init_create", "init_dry_run", "schema_write", "schema_conflict"}:
        assert "{project}" in japanese


@pytest.mark.parametrize("case", CASES)
def test_json_is_byte_identical_between_languages(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    stable_environment: None,
    case: str,
) -> None:
    """Preserve complete IF-002 and IF-003 serialized documents across languages."""
    root = tmp_path / "project"
    arguments, code, cleanup = _prepare(root, case)
    monkeypatch.chdir(root)
    outputs: list[bytes] = []
    for language in ("en", "ja"):
        monkeypatch.setenv("PIPELINE_INIT_LANG", language)
        assert main(["--format", "json", *arguments]) == code
        captured = capsys.readouterr()
        outputs.append(captured.out.encode("utf-8"))
        payload = json.loads(captured.out)
        assert payload["exit_code"] == code
        assert not _japanese(captured.out)
        cleanup()
    assert outputs[0] == outputs[1]


@pytest.mark.parametrize(
    ("variables", "expected"),
    [
        ({"LANG": "ja_JP.UTF-8"}, "問題は見つかりませんでした\n"),
        ({"PIPELINE_INIT_LANG": "en", "LANG": "ja_JP.UTF-8"}, "No problems found\n"),
        ({"PIPELINE_INIT_LANG": "", "LANG": "ja_JP.UTF-8"}, "問題は見つかりませんでした\n"),
        ({"PIPELINE_INIT_LANG": "fr", "LANG": "ja_JP.UTF-8"}, "No problems found\n"),
    ],
)
def test_cli_locale_precedence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    stable_environment: None,
    variables: dict[str, str],
    expected: str,
) -> None:
    """Select the OS language unless an explicit nonempty override takes precedence."""
    init_project(tmp_path, "sample", "generic", [])
    monkeypatch.chdir(tmp_path)
    for key, value in variables.items():
        monkeypatch.setenv(key, value)
    assert main(["check", "assets/tree_v001.png"]) == 0
    assert capsys.readouterr().out == expected


@pytest.mark.parametrize(
    "case",
    [
        "check_clean",
        "check_finding",
        "doctor_layout_error",
        "init_dry_run",
        "bump_preview",
        "schema_write",
    ],
)
def test_ascii_stdout_japanese(tmp_path: Path, case: str) -> None:
    """Use readable English on an ASCII stream and retain success and failure exits."""
    root = tmp_path / "project"
    arguments, code, _ = _prepare(root, case)
    result = subprocess.run(
        [sys.executable, "-B", "-m", "pipeline_init", *arguments],
        cwd=root,
        env={**os.environ, "PIPELINE_INIT_LANG": "ja", "PYTHONIOENCODING": "ascii"},
        capture_output=True,
        check=False,
    )
    assert result.returncode == code
    assert result.stderr == b""
    output = result.stdout.decode("ascii")
    assert "\\u" not in output
    assert not _japanese(output)
    assert "Traceback" not in output


@pytest.mark.parametrize("output_format", ["human", "json"])
def test_raw_schema_stays_english(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], output_format: str
) -> None:
    """Keep raw schemas identical even when human output requests Japanese."""
    outputs = []
    for language in ("en", "ja"):
        monkeypatch.setenv("PIPELINE_INIT_LANG", language)
        assert main(["--format", output_format, "schema", "project"]) == 0
        captured = capsys.readouterr()
        assert captured.err == ""
        outputs.append(captured.out.encode("utf-8"))
    assert outputs[0] == outputs[1]


def test_plain_error_falls_back_to_english(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Retain unmigrated configuration reasons without changing exception strings."""
    monkeypatch.setenv("PIPELINE_INIT_LANG", "ja")
    error = PipelineInitError("rules.toml", "tokens.asset", "expected table")

    def command() -> CommandResult:
        raise error

    assert run("check", command) == 3
    assert str(error) == "rules.toml: tokens.asset: expected table"
    assert capsys.readouterr().err == "error: rules.toml: tokens.asset: expected table\n"


def test_localized_error_keeps_python_and_json_english(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Render a structured reason only at the human CLI boundary."""
    messages = import_module("pipeline_init.messages")
    reason = messages.msg("doctor.no_problems")
    error = PipelineInitError("source{file}", "location", reason)

    def command() -> CommandResult:
        raise error

    monkeypatch.setenv("PIPELINE_INIT_LANG", "ja")
    assert run("check", command) == 3
    assert capsys.readouterr().err == (
        f"error: source{{file}}: location: {messages.render(reason, 'ja')}\n"
    )
    assert str(error) == "source{file}: location: No problems found"
    assert run("check", command, output_format="json") == 3
    payload = json.loads(capsys.readouterr().out)
    assert payload["error"]["reason"] == "No problems found"


@pytest.mark.parametrize("output_format", ["human", "json"])
def test_internal_error_language(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    output_format: OutputFormat,
) -> None:
    """Translate the internal failure and debug hint only in human mode."""
    monkeypatch.setenv("PIPELINE_INIT_LANG", "ja")

    def broken() -> CommandResult:
        raise RuntimeError("private detail")

    assert run("check", broken, output_format=output_format) == 5
    captured = capsys.readouterr()
    assert captured.err.startswith("error: ") and "--debug" in captured.err
    assert "private detail" not in captured.err and "Traceback" not in captured.err
    if output_format == "human":
        assert _japanese(captured.err)
        assert captured.out == ""
    else:
        assert not _japanese(captured.err)
        assert json.loads(captured.out)["error"]["reason"] == "unexpected internal error"


def test_argparse_help_and_unknown_options_stay_english(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Leave stdlib help, usage, and unknown-argument diagnostics in English."""
    monkeypatch.setenv("PIPELINE_INIT_LANG", "ja")
    for arguments, code in [(["--help"], 0), (["check", "--unknown"], 2)]:
        with pytest.raises(SystemExit) as raised:
            main(arguments)
        assert raised.value.code == code
        captured = capsys.readouterr()
        assert "usage:" in captured.out + captured.err
        assert not _japanese(captured.out + captured.err)


@pytest.mark.parametrize("language", ["en", "ja"])
@pytest.mark.parametrize(
    "command,description",
    [
        ("doctor", "diagnose project configuration without writing"),
        ("schema", "export a bundled JSON Schema"),
    ],
)
def test_doctor_and_schema_explain_their_purpose_in_help(
    language: str,
    command: str,
    description: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Use consistent argparse help text in both supported result languages."""
    monkeypatch.setenv("PIPELINE_INIT_LANG", language)
    for args in (["--help"], [command, "--help"]):
        with pytest.raises(SystemExit) as raised:
            main(args)
        assert raised.value.code == 0
        assert description in capsys.readouterr().out


def test_python_command_text_stays_english_in_japanese_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep CommandResult.text English independently of the CLI environment."""
    from pipeline_init import load
    from pipeline_init.bump import bump
    from pipeline_init.doctor import doctor

    monkeypatch.setenv("PIPELINE_INIT_LANG", "ja")
    created = init_project(tmp_path, "sample", "game-ue", [])
    assert created.text.startswith("created ")
    assert doctor(tmp_path).text == "No problems found"
    (tmp_path / SOURCE).write_bytes(b"source")
    assert bump(load(tmp_path), str(tmp_path / SOURCE)).text == f"Next: {TARGET}"


def test_run_resolves_language_once(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Resolve the language once for a run and again for the following run."""
    messages = import_module("pipeline_init.messages")
    cli = import_module("pipeline_init.cli")
    calls: list[object] = []

    def resolve(environ: object) -> str:
        calls.append(environ)
        return "ja" if len(calls) == 1 else "en"

    monkeypatch.setattr(cli, "resolve_language", resolve)
    text = messages.msg("doctor.no_problems")
    assert run("doctor", lambda: CommandResult(0, text)) == 0
    assert capsys.readouterr().out == "問題は見つかりませんでした\n"
    assert run("doctor", lambda: CommandResult(0, text)) == 0
    assert capsys.readouterr().out == "No problems found\n"
    assert calls == [os.environ, os.environ]


def test_ascii_stderr_localized_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """Preserve the error exit even when Japanese diagnostics cannot be encoded."""
    messages = import_module("pipeline_init.messages")
    buffer = io.BytesIO()
    stream = io.TextIOWrapper(buffer, encoding="ascii", newline="\n")

    def broken() -> CommandResult:
        raise PipelineInitError("source", "location", messages.msg("doctor.no_problems"))

    with monkeypatch.context() as patch:
        patch.setenv("PIPELINE_INIT_LANG", "ja")
        patch.setattr(sys, "stderr", stream)
        assert run("check", broken) == 3
        stream.flush()
    assert buffer.getvalue() == b"error: source: location: No problems found\n"
    stream.close()


@given(
    data=st.data(),
    value=st.one_of(st.text(), st.sampled_from(["{x}", "}\n{", "\ud800", "\udfff"])),
    language=st.sampled_from(["en", "ja"]),
)
def test_render_arbitrary_parameters(
    data: st.DataObject, value: str, language: Literal["en", "ja"]
) -> None:
    """Render catalog messages safely with arbitrary text, braces, and lone surrogates."""
    messages = import_module("pipeline_init.messages")
    key = data.draw(st.sampled_from(sorted(messages.CATALOG)))
    templates = messages.CATALOG[key]
    fields = {name for _, name, _, _ in Formatter().parse(templates["en"]) if name}
    params = dict.fromkeys(fields, value)
    assert messages.render(messages.msg(key, **params), language) == templates[language].format(
        **params
    )


@pytest.mark.parametrize(
    ("paths", "rule_id"),
    [
        (["assets/props/tree_model_v003.txt"], "PI-P001"),
        (["assets/props/tr ee_model_v003.blend"], "PI-C001"),
        (["assets/props/" + "a" * 201 + ".blend"], "PI-L001"),
        (["assets/props/tree_model_v003.blend", "assets/props/TREE_model_v003.blend"], "PI-K001"),
        (["assets/props/tree\\model_v003.blend"], "PI-C001"),
        (
            [
                f"assets/{folder}/tree_model_v003.blend"
                for folder in ("PROPS", "PROPs", "PROpS", "PROps", "PRoPS", "PRoPs")
            ],
            "PI-K001",
        ),
    ],
)
def test_each_check_finding_is_japanese(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    paths: list[str],
    rule_id: str,
) -> None:
    """Translate every finding kind, including backslashes and truncated collision lists."""
    init_project(tmp_path, "sample", "game-ue", [])
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PIPELINE_INIT_LANG", "ja")
    monkeypatch.setattr("pipeline_init.cli.scan_project", lambda *_: paths)
    assert main(["check", "--all"]) == 1
    output = capsys.readouterr().out
    assert rule_id in output
    assert all(_japanese(line) for line in output.splitlines())
    assert " and 1 more" not in output


@pytest.mark.parametrize(
    "arguments",
    [
        ["bump", "one", "two"],
        ["check"],
        ["check", SOURCE, "--write-baseline"],
        ["check", SOURCE, "-z"],
        ["init", "--add-missing", "--name", "sample"],
        ["init"],
        ["init", "--name", "sample", "--ruleset", "generic", "--dcc", "unknown"],
        ["check", "assets"],
        ["check", "bad\0path.blend"],
    ],
)
def test_cli_owned_usage_reasons_are_japanese(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    arguments: list[str],
) -> None:
    """Translate application-written usage reasons while retaining argparse usage syntax."""
    init_project(tmp_path, "sample", "game-ue", [])
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PIPELINE_INIT_LANG", "ja")
    with pytest.raises(SystemExit) as raised:
        main(arguments)
    assert raised.value.code == 2
    captured = capsys.readouterr()
    assert "usage:" in captured.err
    assert _japanese(captured.err.splitlines()[-1])


@pytest.mark.parametrize(
    "encoding", ["utf-8", "cp932", "euc-jp", "ascii", "latin-1", "cp1252", None]
)
@pytest.mark.parametrize("destination", ["stdout", "error", "internal", "parser"])
def test_human_language_matches_destination_encoding(
    encoding: str | None, destination: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pipeline_init.cli import _Parser
    from pipeline_init.messages import msg, render

    buffer = io.BytesIO()
    stream = io.TextIOWrapper(buffer, encoding=encoding) if encoding else io.StringIO()
    other = io.TextIOWrapper(io.BytesIO(), encoding="utf-8" if encoding == "ascii" else "ascii")
    reason = msg("doctor.no_problems")
    english = encoding in {"ascii", "latin-1", "cp1252"}
    expected = render(reason, "en" if english else "ja")

    def command() -> CommandResult:
        if destination == "error":
            raise PipelineInitError("source\nfile", "location", reason)
        if destination == "internal":
            raise RuntimeError("private")
        return CommandResult.from_lines(0, [[reason]], escape=True)

    with monkeypatch.context() as patch:
        patch.setenv("PIPELINE_INIT_LANG", "ja")
        patch.setattr(sys, "stdout", stream if destination == "stdout" else other)
        patch.setattr(sys, "stderr", other if destination == "stdout" else stream)
        if destination == "parser":
            parser = _Parser(prog="pipeline-init")
            with pytest.raises(SystemExit) as raised:
                parser.error(reason)
            assert raised.value.code == 2
        else:
            assert run("doctor", command) == {"error": 3, "internal": 5}.get(destination, 0)
        stream.flush()
    output = (
        stream.getvalue()
        if isinstance(stream, io.StringIO)
        else buffer.getvalue().decode(encoding or "utf-8")
    )
    if destination == "internal":
        expected = render(msg("cli.internal"), "en" if english else "ja")
    assert expected in output
    assert "\\u" not in output
    if destination == "error":
        assert "source\\nfile" in output
    stream.close()
    other.close()


def test_safe_text_uses_target_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    from pipeline_init.output import safe_text

    stdout = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
    stderr = io.TextIOWrapper(io.BytesIO(), encoding="ascii")
    with monkeypatch.context() as patch:
        patch.setattr(sys, "stdout", stdout)
        assert safe_text("日本\n") == "日本\\n"
        assert safe_text("日本\n", stderr) == "\\u65e5\\u672c\\n"
    stdout.close()
    stderr.close()


def test_json_does_not_render_human_text(monkeypatch: pytest.MonkeyPatch) -> None:
    from pipeline_init.messages import msg

    calls: list[str] = []
    original = CommandResult.render_human

    def tracked(self: CommandResult, language: Literal["en", "ja"]) -> str:
        calls.append(language)
        return original(self, language)

    monkeypatch.setattr(CommandResult, "render_human", tracked)
    result = CommandResult.from_lines(0, [[msg("doctor.no_problems")]], {"ok": True})
    assert calls == []
    assert run("doctor", lambda: result, output_format="json") == 0
    assert calls == []
    assert result.text == "No problems found"
    assert calls == ["en"]
    assert result.text == "No problems found"
    assert calls == ["en"]
