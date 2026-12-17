"""Specify the check command's paths, output, exit codes and read-only behavior."""

import errno
import io
import json
import os
import sys
from pathlib import Path
from time import perf_counter

import pytest

from pipeline_init import __version__, load
from pipeline_init.check import check_paths
from pipeline_init.cli import main
from pipeline_init.config.rulesets import load_bundled_ruleset
from pipeline_init.init import init_project, render_config


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Create an isolated project and run commands from its root."""
    root = tmp_path / "project"
    init_project(root, "sample", "generic", [])
    monkeypatch.chdir(root)
    return root


def _usage(argv: list[str]) -> None:
    code: int | str | None
    try:
        code = main(argv)
    except SystemExit as error:
        code = error.code
    assert code == 2


@pytest.mark.parametrize("options", [[], ["--ruleset", "generic"]])
def test_check_requires_paths(options: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    """Require at least one positional PATH through argparse."""
    with pytest.raises(SystemExit) as error_code:
        main(["check", *options])
    assert error_code.value.code == 2
    error = capsys.readouterr().err
    assert "required" in error and "path" in error.lower()


@pytest.mark.parametrize("output_format", ["human", "json"])
@pytest.mark.parametrize("paths", [["assets/tree_v001.png"], ["assets/z.txt", "assets/a.txt"]])
def test_check_output(
    project: Path, paths: list[str], output_format: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Report sorted findings, preserve the envelope and count individual errors."""
    findings = check_paths(load(project).ruleset, paths)
    expected_code = int(bool(findings))
    assert main(["--debug", "--format", output_format, "check", *paths, *paths]) == expected_code
    captured = capsys.readouterr()
    assert captured.err == ""
    if output_format == "human":
        lines = [f"{item.path}: {item.rule_id} {item.message}" for item in findings]
        lines.append(f"{len(findings)} errors" if findings else "No problems found")
        assert captured.out.splitlines() == lines
    else:
        data = json.loads(captured.out)
        assert data.keys() == {"schema_version", "command", "exit_code", "result", "error"}
        assert (data["schema_version"], data["command"], data["error"]) == ("1.0", "check", None)
        assert data["exit_code"] == expected_code
        report = data["result"]
        assert report["project"] == "sample" and report["tool_version"] == __version__
        assert report["summary"] == {"error": len(findings), "warning": 0, "baselined": 0}
        assert report["findings"] == [
            dict(vars(item), suggestion=None, baselined=False) for item in findings
        ]


@pytest.mark.parametrize("absolute", [False, True])
def test_paths_are_relative_to_cwd(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    absolute: bool,
) -> None:
    """Discover the root upwards and normalize dot segments to project-relative POSIX paths."""
    monkeypatch.chdir(project / "docs")
    path = project / "assets" / "unused" / ".." / "bad.txt"
    argument = str(path) if absolute else os.path.join("..", "assets", "unused", "..", "bad.txt")
    assert main(["--format", "json", "check", argument]) == 1
    report = json.loads(capsys.readouterr().out)["result"]
    assert {item["path"] for item in report["findings"]} == {"assets/bad.txt"}
    assert not (project / "assets" / "bad.txt").exists()


@pytest.mark.parametrize(
    "kind", ["outside", "missing-parent", "prefix-sibling", "directory", "root"]
)
def test_reject_nonfile_or_outside_paths(
    project: Path, kind: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Name the invalid input and tell directory callers to pass files."""
    paths = {
        "outside": project.parent / "outside.txt",
        "missing-parent": project.parent / "missing" / "outside.txt",
        "prefix-sibling": project.parent / "project-extra" / "bad.txt",
        "directory": project / "assets",
        "root": project,
    }
    argument = str(paths[kind])
    _usage(["check", argument])
    captured = capsys.readouterr()
    assert argument in captured.err
    assert captured.out == ""
    if kind in {"directory", "root"}:
        assert "file" in captured.err.lower()


@pytest.mark.parametrize(
    "problem", ["missing", "invalid-config", "unknown-ruleset", "invalid-ruleset"]
)
def test_configuration_errors(
    project: Path, problem: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Keep configuration and ruleset failures at exit three with JSON error details."""
    options: list[str] = []
    config = project / "pipeline.toml"
    if problem == "missing":
        config.unlink()
    elif problem == "invalid-config":
        config.write_text("[broken", encoding="utf-8")
    elif problem == "unknown-ruleset":
        options = ["--ruleset", "unknown"]
    else:
        ruleset = project / "invalid.toml"
        ruleset.write_text("[broken", encoding="utf-8")
        options = ["--ruleset", str(ruleset)]
    assert main(["--format", "json", "check", *options, "assets/tree_v001.png"]) == 3
    captured = capsys.readouterr()
    data = json.loads(captured.out)
    assert data["exit_code"] == 3 and data["command"] == "check"
    assert data["result"] is None and data["error"]["reason"]
    assert captured.err.startswith("error: ")


def test_explicit_custom_ruleset(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Use the supplied ruleset file when the config cannot resolve its custom ruleset."""
    ruleset = project / "custom.toml"
    ruleset.write_text(
        '[ruleset]\nname = "custom"\nversion = "1.0.0"\n'
        '[tokens.asset]\nkind = "name"\n[templates]\nfile = "{asset}.png"\n'
        '[placement]\nassets = ["png"]\n',
        encoding="utf-8",
    )
    config = render_config("sample", load_bundled_ruleset("generic"), [])
    config = config.replace('"generic"', '"custom"').replace('"0.4.0"', '"1.0.0"')
    (project / "pipeline.toml").write_text(config, encoding="utf-8")
    assert main(["check", "--ruleset", str(ruleset), "assets/tree.png"]) == 0
    assert capsys.readouterr().out == "No problems found\n"


@pytest.mark.parametrize("kind", ["root-alias", "file-link", "outside-link"])
def test_symlink_paths(project: Path, kind: str, capsys: pytest.CaptureFixture[str]) -> None:
    """Resolve parent aliases as a fallback while keeping a file symlink's lexical name."""
    link = project.parent / "alias"
    target = project if kind == "root-alias" else project.parent / "outside.txt"
    if kind != "root-alias":
        target.write_bytes(b"external file")
    if kind == "file-link":
        link = project / "assets" / "tree_v001.png"
    try:
        link.symlink_to(target, target_is_directory=kind == "root-alias")
    except OSError as error:
        pytest.skip(f"symlinks unavailable: {error}")
    path = link / "assets" / "bad.txt" if kind == "root-alias" else link
    if kind == "outside-link":
        _usage(["check", str(path)])
        assert str(path) in capsys.readouterr().err
    else:
        assert main(["--format", "json", "check", str(path)]) == int(kind == "root-alias")
        findings = json.loads(capsys.readouterr().out)["result"]["findings"]
        assert {item["path"] for item in findings} == (
            {"assets/bad.txt"} if kind == "root-alias" else set()
        )


@pytest.mark.parametrize("output_format", ["human", "json"])
@pytest.mark.parametrize("character", ["\n", "\r", "\t", "\x1b", "\x7f", "\ud800", "é"])
def test_output_handles_unencodable_paths_and_messages(
    project: Path, monkeypatch: pytest.MonkeyPatch, output_format: str, character: str
) -> None:
    """Escape controls and unencodable text even when extension messages include raw input."""
    path = f"assets/bad.{character}"
    buffer = io.BytesIO()
    stream = io.TextIOWrapper(buffer, encoding="ascii", errors="strict")
    monkeypatch.setattr(sys, "stdout", stream)
    assert main(["--format", output_format, "check", path]) == 1
    stream.flush()
    output = buffer.getvalue().decode("ascii")
    if output_format == "json":
        findings = json.loads(output)["result"]["findings"]
        assert all(item["path"] == path for item in findings)
        assert any(character in item["message"] for item in findings)
    else:
        assert len(output.splitlines()) == 3
        assert output.splitlines()[-1] == "2 errors"
        # Windows ends lines with "\r\n"; only the line ending may contain "\r".
        assert character not in output.replace("\r\n", "\n").replace("\n", "")
        assert ascii(character)[1:-1] in output


def test_check_does_not_write(project: Path) -> None:
    """Leave config, existing file bytes and directory contents unchanged on violations."""
    (project / "assets" / "bad.txt").write_bytes(b"unchanged\x00\xff")

    def snapshot() -> dict[str, tuple[bytes | None, int]]:
        return {
            path.relative_to(project).as_posix(): (
                path.read_bytes() if path.is_file() else None,
                path.stat().st_mtime_ns,
            )
            for path in project.rglob("*")
        }

    before = snapshot()
    assert main(["check", "assets/bad.txt", "assets/missing.txt"]) == 1
    assert snapshot() == before


def test_non_ascii_stays_readable_in_json_output() -> None:
    from pipeline_init.output import render_json

    assert "日本語" in render_json("init", 0, {"path": "日本語"}, None)
    assert "\\u65e5" in render_json("init", 0, {"path": "日本語"}, None, encoding="ascii")
    assert "\\udce9" in render_json("check", 1, {"path": "a\udce9"}, None)


def test_over_long_name_is_reported_not_crashed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pipeline_init.cli import main
    from pipeline_init.init import init_project

    init_project(tmp_path, "sample", "generic", [])
    monkeypatch.chdir(tmp_path)
    assert main(["check", "assets/" + "a" * 300 + "_v001.png"]) == 1


@pytest.mark.skipif(sys.platform == "win32", reason="backslash is a Windows separator")
def test_backslash_path_is_usage_error(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    argument = r"assets/a\b.png"
    _usage(["check", argument])
    assert argument in capsys.readouterr().err


@pytest.mark.parametrize("inner_target", ["source", "outside", "assets/nested"])
def test_root_alias_preserves_inner_symlinks(
    project: Path, inner_target: str, capsys: pytest.CaptureFixture[str]
) -> None:
    alias = project.parent / "alias"
    target = project.parent / "outside" if inner_target == "outside" else project / inner_target
    target.mkdir(exist_ok=True)
    try:
        alias.symlink_to(project, target_is_directory=True)
        (project / "assets" / "linked").symlink_to(target, target_is_directory=True)
        (target / "back").symlink_to(project, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"symlinks unavailable: {error}")
    relative = "assets/linked/back/assets/bad.txt"
    reports = []
    for root in (project, alias):
        assert main(["--format", "json", "check", str(root / relative)]) == 1
        reports.append(json.loads(capsys.readouterr().out)["result"]["findings"])
    assert reports[0] == reports[1]
    assert {item["path"] for item in reports[1]} == {relative}


@pytest.mark.parametrize("command", ["check", "init"])
@pytest.mark.parametrize("source", ["config", "ruleset", "ruleset_file"])
@pytest.mark.parametrize("problem", ["utf8", "permission", "directory"])
def test_unreadable_toml_is_configuration_error(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: str,
    source: str,
    problem: str,
) -> None:
    config = project / "pipeline.toml"
    path = config if source == "config" else project / "bad.toml"
    if source == "ruleset_file":
        config.write_text(
            render_config("sample", load_bundled_ruleset("generic"), [], "bad.toml"),
            encoding="utf-8",
        )
    path.write_bytes(b"\xff")
    original = Path.read_text

    def read_text(self: Path, *args: object, **kwargs: object) -> str:
        if self == path and problem != "utf8":
            if problem == "permission":
                raise PermissionError("permission denied")
            raise IsADirectoryError("is a directory")
        return original(self, encoding="utf-8")

    monkeypatch.setattr(Path, "read_text", read_text)
    options = ["--ruleset", str(path)] if source == "ruleset" else []
    arguments = ["check", *options, "assets/tree_v001.png"]
    if command == "init":
        arguments = ["init", str(project), "--add-missing", *options]
    assert main(["--format", "json", *arguments]) == 3
    captured = capsys.readouterr()
    error = json.loads(captured.out)["error"]
    assert error["source"] == str(config if source == "ruleset_file" else path)
    assert error["location"] == ("project.ruleset_file" if source == "ruleset_file" else "file")
    assert error["reason"]
    assert "Traceback" not in captured.err


@pytest.mark.parametrize("problem", ["utf8", "directory"])
def test_init_rejects_unreadable_ruleset(
    tmp_path: Path, problem: str, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "bad.toml"
    if problem == "utf8":
        path.write_bytes(b"\xff")
    else:
        path.mkdir()
    assert (
        main(["--format", "json", "init", str(tmp_path), "--name", "x", "--ruleset", str(path)])
        == 3
    )
    error = json.loads(capsys.readouterr().out)["error"]
    assert error["source"] == str(path)
    assert error["location"] == "file"
    assert error["reason"]


@pytest.mark.parametrize("output_format", ["human", "json"])
@pytest.mark.parametrize("command", ["check", "init"])
def test_missing_stdout(
    project: Path, monkeypatch: pytest.MonkeyPatch, output_format: str, command: str
) -> None:
    monkeypatch.setattr(sys, "stdout", None)
    args = (
        ["check", "assets/bad.txt"]
        if command == "check"
        else ["init", str(project / "new"), "--name", "sample", "--ruleset", "generic"]
    )
    assert main(["--format", output_format, *args]) == int(command == "check")


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_link_into_a_subfolder_is_inside_the_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from pipeline_init.cli import main
    from pipeline_init.init import init_project

    root = tmp_path / "proj"
    init_project(root, "sample", "generic", [])
    (tmp_path / "toassets").symlink_to(root / "assets", target_is_directory=True)
    monkeypatch.chdir(root)
    assert main(["check", str(tmp_path / "toassets" / "bad.txt")]) == 1
    assert "assets/bad.txt: PI-" in capsys.readouterr().out


def test_nul_byte_in_ruleset_path_is_a_config_error(tmp_path: Path) -> None:
    from pipeline_init.config.rulesets import RulesetError, load_ruleset

    with pytest.raises(RulesetError):
        load_ruleset(tmp_path / "a\x00b.toml")


@pytest.mark.parametrize("code", [errno.EPIPE, errno.EINVAL])
def test_closed_pipe_errors_are_swallowed(code: int, monkeypatch: pytest.MonkeyPatch) -> None:
    from pipeline_init import cli

    def closed(*_: object) -> None:
        raise OSError(code, "closed")

    stream = io.StringIO()
    stream.fileno = lambda: 1  # type: ignore[method-assign]
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr("builtins.print", closed)
    monkeypatch.setattr(os, "dup2", lambda source, target: None)
    cli._print_output("text")


def test_other_output_errors_are_not_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    from pipeline_init import cli

    def full(*_: object) -> None:
        raise OSError(errno.ENOSPC, "disk full")

    monkeypatch.setattr("builtins.print", full)
    with pytest.raises(OSError, match="disk full"):
        cli._print_output("text")


@pytest.mark.parametrize(
    "options",
    [
        ["--stdin", "assets/a.png"],
        ["--all", "assets/a.png"],
        ["--stdin", "--all"],
        ["--stdin", "--all", "assets/a.png"],
        ["-z", "assets/a.png"],
        ["--all", "-z"],
        ["-z"],
    ],
)
def test_check_input_sources_are_exclusive(project: Path, options: list[str]) -> None:
    """Require exactly one input source and restrict NUL mode to standard input."""
    _usage(["check", *options])


@pytest.mark.parametrize("nul", [False, True])
@pytest.mark.parametrize("text_only", [False, True])
def test_stdin_matches_paths(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    nul: bool,
    text_only: bool,
) -> None:
    """Decode bytes or text, skip empties, preserve spaces and deduplicate like PATH input."""
    paths = ["assets/z.txt", "assets/a bad.png", "assets/tree_v001.png", "assets/z.txt"]
    assert main(["--format", "json", "check", *paths]) == 1
    expected = json.loads(capsys.readouterr().out)
    separator = "\x00" if nul else "\r\n"
    data = separator + separator.join(paths) + separator * 2
    stream = (
        io.StringIO(data)
        if text_only
        else io.TextIOWrapper(io.BytesIO(os.fsencode(data)), encoding="ascii")
    )
    monkeypatch.setattr(sys, "stdin", stream)
    assert main(["--format", "json", "check", "--stdin", *(["-z"] if nul else [])]) == 1
    captured = capsys.readouterr()
    assert captured.err == ""
    actual = json.loads(captured.out)
    # The two reports may be created in different seconds.
    for report in (actual, expected):
        del report["result"]["created_at"]
    assert actual == expected


@pytest.mark.parametrize("data", [b"", b"\n\r\n\n"])
def test_stdin_empty_items(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], data: bytes
) -> None:
    """Accept an empty stream as an explicitly selected input source."""
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(data)))
    assert main(["check", "--stdin"]) == 0
    assert capsys.readouterr().out == "No problems found\n"


@pytest.mark.parametrize("nul", [False, True])
def test_stdin_odd_names(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], nul: bool
) -> None:
    """Use filesystem surrogateescape and strip exactly one CR only in newline mode."""
    data = b"assets/bad\xff.png\r\n" if nul else b"assets/bad\xff.png\r\r\n"
    if nul:
        data += b"\x00\x00"
    name = data.split(b"\x00" if nul else b"\n")[0]
    expected = name if nul else name.removesuffix(b"\r")
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(data), encoding="ascii"))
    assert main(["--format", "json", "check", "--stdin", *(["-z"] if nul else [])]) == 1
    captured = capsys.readouterr()
    findings = json.loads(captured.out)["result"]["findings"]
    # os.fsdecode uses "surrogatepass" on Windows and cannot decode this byte.
    decoded = expected.decode(sys.getfilesystemencoding(), "surrogateescape")
    assert {item["path"] for item in findings} == {decoded}
    assert any(item["rule_id"] == "PI-C001" for item in findings)
    assert captured.err == ""


@pytest.mark.parametrize("absolute", [False, True])
def test_stdin_uses_cwd(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    absolute: bool,
) -> None:
    """Convert absolute and relative standard input just like positional paths."""
    monkeypatch.chdir(project / "docs")
    path = project / "assets" / "bad.txt" if absolute else Path("../assets/bad.txt")
    monkeypatch.setattr(sys, "stdin", io.StringIO(str(path)))
    assert main(["--format", "json", "check", "--stdin"]) == 1
    findings = json.loads(capsys.readouterr().out)["result"]["findings"]
    assert {item["path"] for item in findings} == {"assets/bad.txt"}


def test_stdin_rejects_paths_outside_the_root(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Report outside-root input with the existing usage diagnostics."""
    path = project.parent / "outside.txt"
    monkeypatch.setattr(sys, "stdin", io.StringIO(str(path)))
    _usage(["check", "--stdin"])
    captured = capsys.readouterr()
    assert str(path) in captured.err
    assert "outside the project root" in captured.err


def test_stdin_skips_directories_such_as_submodules(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Git lists submodules as directories; they must not abort the whole check."""
    monkeypatch.chdir(project)
    monkeypatch.setattr(sys, "stdin", io.StringIO("assets\ndocs\nassets/ok_v001.png\n"))
    assert main(["check", "--stdin"]) == 0
    assert "No problems found" in capsys.readouterr().out


def test_stdin_strips_a_byte_order_mark(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(project)
    monkeypatch.setattr(sys, "stdin", io.StringIO("\ufeffassets/bad.txt\n"))
    assert main(["check", "--stdin"]) == 1
    assert "assets/bad.txt: PI-" in capsys.readouterr().out


def test_stdin_rejects_nul_bytes_without_crashing(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(project)
    monkeypatch.setattr(sys, "stdin", io.StringIO("a\0b.png\n"))
    _usage(["check", "--stdin"])
    assert "NUL bytes are not allowed" in capsys.readouterr().err


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_stdin_checks_a_link_to_a_directory_by_name(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(project)
    (project / "assets" / "linked.txt").symlink_to(project / "docs", target_is_directory=True)
    monkeypatch.setattr(sys, "stdin", io.StringIO("assets/linked.txt\n"))
    assert main(["check", "--stdin"]) == 1
    assert "assets/linked.txt: PI-" in capsys.readouterr().out


def test_all_is_independent_of_cwd(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Scan from the loaded root and preserve check_paths filtering and report semantics."""
    paths = ["assets/z.txt", "exports/a.txt", "pipeline.toml", "assets/.hidden"]
    for name in [*paths, "assets/backup/bad.txt", ".cache/bad.txt"]:
        path = project / name
        path.parent.mkdir(exist_ok=True)
        if name != "pipeline.toml":
            path.write_bytes(b"unchanged")
    assert main(["--format", "json", "check", *paths]) == 1
    expected = json.loads(capsys.readouterr().out)
    del expected["result"]["created_at"]
    for cwd in (project, project / "docs"):
        monkeypatch.chdir(cwd)
        assert main(["--format", "json", "check", "--all"]) == 1
        actual = json.loads(capsys.readouterr().out)
        del actual["result"]["created_at"]
        assert actual == expected
    assert (project / "assets/z.txt").read_bytes() == b"unchanged"


def test_all_unreadable_directory(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Translate an os.walk listing error into exit three with directory details."""
    original = os.scandir
    blocked = project / "assets"

    def scandir(path: str) -> object:
        if Path(path) == blocked:
            raise PermissionError(errno.EACCES, "permission denied", str(blocked))
        return original(path)

    monkeypatch.setattr(os, "scandir", scandir)
    assert main(["--format", "json", "check", "--all"]) == 3
    captured = capsys.readouterr()
    data = json.loads(captured.out)
    assert data["exit_code"] == 3 and data["result"] is None
    assert data["error"]["source"] == str(blocked)
    assert data["error"]["location"] == "directory"
    assert "permission denied" in data["error"]["reason"].lower()
    assert "Traceback" not in captured.err


def test_all_ten_thousand_files_within_two_seconds(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Include discovery, loading and checks in the fastest of three timed CLI runs."""
    for index in range(10_000):
        (project / "assets" / f"tree{index}_v001.png").touch()
    durations = []
    for _ in range(3):
        started = perf_counter()
        assert main(["check", "--all"]) == 0
        durations.append(perf_counter() - started)
        assert capsys.readouterr().out == "No problems found\n"
    assert min(durations) < 2.0


@pytest.mark.skipif(sys.platform == "win32", reason="backslash is a separator on Windows")
def test_all_reports_a_backslash_name_instead_of_crashing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from pipeline_init.cli import main
    from pipeline_init.init import init_project

    init_project(tmp_path, "sample", "generic", [])
    (tmp_path / "assets" / "a\\b_v001.png").write_bytes(b"")
    monkeypatch.chdir(tmp_path)
    assert main(["check", "--all"]) == 1
    assert "PI-C001 Name contains a backslash" in capsys.readouterr().out


@pytest.mark.skipif(sys.platform == "win32", reason="backslash is a separator on Windows")
def test_hidden_and_excluded_backslash_names_are_not_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from pipeline_init.cli import main
    from pipeline_init.init import init_project

    init_project(tmp_path, "sample", "generic", [])
    (tmp_path / "assets" / ".h\\x").write_bytes(b"")
    (tmp_path / "assets" / "y\\z.blend1").write_bytes(b"")
    monkeypatch.chdir(tmp_path)
    assert main(["check", "--all"]) == 0
    assert "No problems found" in capsys.readouterr().out


@pytest.mark.parametrize("output_format", ["human", "json"])
def test_check_outputs_verified_suggestion(
    project: Path, capsys: pytest.CaptureFixture[str], output_format: str
) -> None:
    """Expose the verified game example in JSON and directly after its human finding."""
    path = "assets/props/Tree_Model_v3.blend"
    candidate = "assets/props/tree_model_v003.blend"
    (project / "pipeline.toml").write_text(
        render_config("sample", load_bundled_ruleset("game-ue"), []), encoding="utf-8"
    )
    assert main(["--format", output_format, "check", "--ruleset", "game-ue", path]) == 1
    captured = capsys.readouterr()
    assert captured.err == ""
    if output_format == "json":
        findings = json.loads(captured.out)["result"]["findings"]
        assert len(findings) == 1
        assert findings[0]["suggestion"] == candidate
    else:
        lines = captured.out.splitlines()
        assert lines[0].startswith(f"{path}: PI-N001 ")
        assert lines[1:] == [f"  suggestion: {candidate}", "1 errors"]
    assert not (project / path).exists()
    assert not (project / candidate).exists()


def test_human_suggestion_uses_safe_text(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Escape suggested paths for an ASCII terminal without writing unusual filenames."""
    from types import SimpleNamespace

    finding = SimpleNamespace(
        path="assets/Tree_v001.png",
        rule_id="PI-N001",
        severity="error",
        message="case",
        suggestion="assets/tree\n日本語\ud800_v001.png",
    )
    monkeypatch.setattr("pipeline_init.cli.check_paths", lambda *_: [finding])
    buffer = io.BytesIO()
    stream = io.TextIOWrapper(buffer, encoding="ascii")
    monkeypatch.setattr(sys, "stdout", stream)
    assert main(["check", finding.path]) == 1
    stream.flush()
    assert buffer.getvalue().decode("ascii").splitlines()[1:] == [
        r"  suggestion: assets/tree\n\u65e5\u672c\u8a9e\ud800_v001.png",
        "1 errors",
    ]


@pytest.mark.parametrize("output_format", ["human", "json"])
@pytest.mark.parametrize("mode", ["suppressed", "incomplete", "stale", "mixed", "stdin", "paths"])
def test_check_exceptions(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    output_format: str,
    mode: str,
) -> None:
    """Find exceptions at the root, preserve unreviewed errors and summarize warnings separately."""
    pattern = "assets/**" if mode in {"suppressed", "incomplete"} else "old/**"
    reason = "" if mode == "incomplete" else "Marketplace asset"
    (project / "pipeline-exceptions.toml").write_text(
        f'[[exception]]\npath = "{pattern}"\nrule = "PI-N001"\n'
        f'reason = "{reason}"\napprover = "TA name"\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(project / "docs")
    bad = "assets/Tree_v001.png"
    if mode in {"stale", "mixed"}:
        options = ["--all"]
        if mode == "mixed":
            (project / bad).touch()
    elif mode == "stdin":
        monkeypatch.setattr(sys, "stdin", io.StringIO("../assets/tree_v001.png\n"))
        options = ["--stdin"]
    else:
        options = ["../" + ("assets/tree_v001.png" if mode == "paths" else bad)]
    errors = {"incomplete": 2, "mixed": 1}.get(mode, 0)
    warnings = int(mode in {"stale", "mixed"})
    assert main(["--format", output_format, "check", *options]) == int(errors > 0)
    captured = capsys.readouterr()
    assert captured.err == ""
    expected_ids = {
        "incomplete": ["PI-N001", "PI-X001"],
        "mixed": ["PI-N001", "PI-X002"],
        "stale": ["PI-X002"],
    }.get(mode, [])
    if output_format == "json":
        report = json.loads(captured.out)["result"]
        assert report["summary"] == {"error": errors, "warning": warnings, "baselined": 0}
        assert [item["rule_id"] for item in report["findings"]] == expected_ids
        assert [item["severity"] for item in report["findings"]] == (
            ["error"] * errors + ["warning"] * warnings
        )
        assert all(
            item["suggestion"] is None
            for item in report["findings"]
            if item["rule_id"].startswith("PI-X")
        )
    else:
        lines = captured.out.splitlines()
        summary = (
            f"{errors} errors, {warnings} warnings"
            if warnings
            else (f"{errors} errors" if errors else "No problems found")
        )
        assert lines[-1] == summary
        finding_lines = [line for line in lines[:-1] if not line.startswith("  suggestion:")]
        assert len(finding_lines) == len(expected_ids)
        for line, rule in zip(finding_lines, expected_ids, strict=True):
            path = "pipeline-exceptions.toml" if rule.startswith("PI-X") else bad
            assert line.startswith(f"{path}: {rule} ")


@pytest.mark.parametrize("problem", ["syntax", "utf8", "directory", "rule"])
def test_check_invalid_exceptions(
    project: Path,
    capsys: pytest.CaptureFixture[str],
    problem: str,
) -> None:
    """Fail with configuration exit three and file/key diagnostics before checking files."""
    path = project / "pipeline-exceptions.toml"
    if problem == "directory":
        path.mkdir()
    else:
        data = {
            "syntax": b"[[exception]",
            "utf8": b"\xff",
            "rule": b'[[exception]]\npath = "assets/**"\nrule = "PI-X001"\n',
        }[problem]
        path.write_bytes(data)
    assert main(["--format", "json", "check", "assets/tree_v001.png"]) == 3
    error = json.loads(capsys.readouterr().out)["error"]
    assert error["source"] == str(path)
    assert (
        "rule" if problem == "rule" else ("syntax" if problem == "syntax" else "file")
    ) in error["location"]
    assert error["reason"]


def test_exceptions_apply_after_backslash_findings(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Apply exceptions to scanner backslash diagnostics on every operating system."""
    (project / "pipeline-exceptions.toml").write_text(
        '[[exception]]\npath = "assets/**"\nrule = "PI-C001"\n'
        'reason = "Vendor asset"\napprover = "TA"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr("pipeline_init.cli.scan_project", lambda *_: ["assets/a\\b.png"])
    assert main(["check", "--all"]) == 0
    assert capsys.readouterr().out == "No problems found\n"


@pytest.mark.parametrize(("day", "exit_code"), [(31, 0), (30, 1)])
def test_check_exception_expiry_uses_injected_today(
    project: Path, day: int, exit_code: int
) -> None:
    """Use a fixed check date to verify inclusive expiry through the CLI command handler."""
    from datetime import date

    from pipeline_init.cli import _check_command, build_parser

    (project / "pipeline-exceptions.toml").write_text(
        '[[exception]]\npath = "assets/**"\nrule = "PI-N001"\n'
        f'reason = "Vendor"\napprover = "TA"\nexpires = 2027-03-{day}\n',
        encoding="utf-8",
    )
    result = _check_command(["assets/Tree_v001.png"], None, build_parser(), today=date(2027, 3, 31))
    assert result.exit_code == exit_code
