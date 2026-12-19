"""Specify fail-closed submit triggers using Python fakes with real marshal output."""

import importlib.util
import json
import marshal
import os
import runpy
import shlex
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from types import ModuleType
from typing import cast

import pytest

from pipeline_init.init import init_project

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "examples" / "perforce" / "submit_trigger.py"


def _module() -> ModuleType:
    assert SCRIPT.is_file(), f"Missing Perforce trigger example: {SCRIPT}"
    spec = importlib.util.spec_from_file_location("submit_trigger", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _main(argv: Sequence[str] | None = None) -> int:
    main = cast(Callable[[Sequence[str] | None], int], _module().main)
    return main(argv)


def _command(path: Path) -> str:
    return shlex.join([sys.executable, "-B", str(path)])


def _record(*files: tuple[str, str], binary: bool = True) -> dict[str | bytes, str | bytes]:
    values: dict[str | bytes, str | bytes] = {}
    for index, (path, action) in enumerate(files):
        for key, value in ((f"depotFile{index}", path), (f"action{index}", action)):
            values[key.encode() if binary else key] = value.encode() if binary else value
    return values


class TriggerCase:
    """Build isolated command fakes and expose their recorded process inputs."""

    def __init__(self, root: Path) -> None:
        """Keep fake executable paths containing spaces to exercise POSIX quoting."""
        self.root = root
        self.project = root / "project with spaces"
        init_project(self.project, "trigger-test", "generic", [])
        self.p4 = root / "fake p4.py"
        self.checker = root / "fake checker.py"
        self.p4_log = root / "p4.json"
        self.checker_log = root / "checker.json"
        self.configure_p4(_record(("//depot/game/assets/tree_v001.png", "add")))
        self.configure_checker()

    def configure_p4(
        self,
        *records: dict[str | bytes, str | bytes],
        raw: bytes | None = None,
        code: int = 0,
        error: str = "p4 diagnostic\n",
    ) -> None:
        """Write actual marshal records and record p4 arguments independently."""
        payload = raw if raw is not None else b"".join(marshal.dumps(item) for item in records)
        self.p4.write_text(
            "import json, pathlib, sys\n"
            f"pathlib.Path({str(self.p4_log)!r}).write_text(\n"
            "    json.dumps(sys.argv[1:]), encoding='utf-8')\n"
            f"sys.stdout.buffer.write({payload!r})\n"
            f"sys.stderr.write({error!r})\n"
            f"raise SystemExit({code})\n",
            encoding="utf-8",
        )

    def configure_checker(self, code: int = 0, output: str = "", error: str = "") -> None:
        """Record stdin and cwd before emitting configurable process output."""
        self.checker.write_text(
            "import json, os, pathlib, sys\n"
            "record = {'args': sys.argv[1:], 'cwd': os.getcwd(),\n"
            "          'input': sys.stdin.buffer.read().decode('utf-8'),\n"
            "          'env': {key: os.environ.get(key) for key in\n"
            "                  ('PYTHONUTF8', 'PIPELINE_TRIGGER_TEST')}}\n"
            f"pathlib.Path({str(self.checker_log)!r}).write_text(\n"
            "    json.dumps(record), encoding='utf-8')\n"
            f"sys.stdout.write({output!r})\n"
            f"sys.stderr.write({error!r})\n"
            f"raise SystemExit({code})\n",
            encoding="utf-8",
        )

    def argv(self, depot_root: str = "//depot/game/") -> list[str]:
        """Supply only public options with independently quoted command strings."""
        return [
            "--changelist",
            "42",
            "--depot-root",
            depot_root,
            "--project-dir",
            str(self.project),
            "--p4",
            _command(self.p4),
            "--pipeline-init",
            _command(self.checker),
        ]

    def checked(self) -> dict[str, object]:
        """Read the fake checker's process observations."""
        return cast(dict[str, object], json.loads(self.checker_log.read_text(encoding="utf-8")))


@pytest.fixture
def case(tmp_path: Path) -> TriggerCase:
    """Create fakes without requiring the future example to exist during collection."""
    return TriggerCase(tmp_path)


def _diagnostic(capsys: pytest.CaptureFixture[str], *words: str) -> None:
    captured = capsys.readouterr()
    lines = (captured.out + captured.err).splitlines()
    assert len(lines) == 1, lines
    assert lines[0].startswith("pipeline-init trigger:")
    assert len(lines[0]) > len("pipeline-init trigger:")
    for word in words:
        assert word.lower() in lines[0].lower()
    assert "Traceback" not in lines[0]


def test_trigger_import_has_no_side_effects(monkeypatch: pytest.MonkeyPatch) -> None:
    """Import the script without starting commands or parsing the host's arguments."""

    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("Import attempted to run a command")

    monkeypatch.setattr(subprocess, "run", forbidden)
    assert callable(_module().main)


@pytest.mark.parametrize("binary", [True, False], ids=["bytes", "text"])
def test_good_names_and_command_arguments(case: TriggerCase, binary: bool) -> None:
    """Split both command strings, strip the depot root and pass NUL-delimited paths."""
    case.configure_p4(
        _record(
            ("//depot/game/assets/tree_v001.png", "add"),
            ("//depot/game/assets/rock_v002.png", "edit"),
            ("//depot/game/assets/moss_v003.png", "move/add"),
            binary=binary,
        )
    )
    assert _main(case.argv()) == 0
    assert json.loads(case.p4_log.read_text(encoding="utf-8")) == ["-G", "describe", "-s", "42"]
    checked = case.checked()
    assert checked["args"] == ["check", "--stdin", "-z"]
    assert Path(str(checked["cwd"])) == case.project.resolve()
    assert str(checked["input"]).split("\0")[:-1] == [
        "assets/tree_v001.png",
        "assets/rock_v002.png",
        "assets/moss_v003.png",
    ]
    assert not (case.project / "assets" / "tree_v001.png").exists()


@pytest.mark.parametrize("action", ["delete", "move/delete", "purge", "archive"])
def test_deleted_actions_are_not_checked(case: TriggerCase, action: str) -> None:
    """Deleted, moved-away, purged and archived files cannot block submission."""
    case.configure_p4(_record(("//depot/game/assets/bad.txt", action)))
    assert _main(case.argv()) == 0
    assert not case.checker_log.exists()


@pytest.mark.parametrize("path", [None, "//depot/game2/assets/bad.txt", "//other/game/bad.txt"])
def test_nothing_under_depot_root(
    case: TriggerCase, path: str | None, capsys: pytest.CaptureFixture[str]
) -> None:
    """Allow empty changes but block surviving files outside a misconfigured root."""
    case.configure_p4(_record() if path is None else _record((path, "add")))
    case.checker.unlink()
    assert _main(case.argv()) == (0 if path is None else 1)
    if path is not None:
        _diagnostic(capsys, "depot root", "matches none of the submitted files")
    assert not case.checker_log.exists()


def test_mixed_actions_and_prefix_boundary(case: TriggerCase) -> None:
    """Filter paths and actions independently rather than dropping an entire change."""
    case.configure_p4(
        _record(
            ("//depot/game2/assets/bad.txt", "add"),
            ("//depot/game/assets/deleted.txt", "delete"),
            ("//depot/game/assets/tree_v001.png", "edit"),
        )
    )
    assert _main(case.argv()) == 0
    assert case.checked()["input"] == "assets/tree_v001.png\0"


@pytest.mark.parametrize(
    "root", ["//depot/game", "//depot/game/", "//depot/game/...", "//depot/game..."]
)
def test_depot_root_normalization(case: TriggerCase, root: str) -> None:
    """Accept an optional trailing slash and the trigger-table ellipsis."""
    assert _main(case.argv(root)) == 0
    assert case.checked()["input"] == "assets/tree_v001.png\0"


@pytest.mark.parametrize("name", ["tree with space_v001.png", "tree\npart_v001.png", "木_v001.png"])
def test_names_are_preserved_without_a_shell(case: TriggerCase, name: str) -> None:
    """Keep spaces, Unicode and embedded newlines inside one NUL-delimited path."""
    case.configure_p4(_record((f"//depot/game/assets/{name}", "add")))
    assert _main(case.argv()) == 0
    assert case.checked()["input"] == f"assets/{name}\0"


@pytest.mark.parametrize("code", [0, 1])
def test_real_checker_with_fake_p4(
    case: TriggerCase, code: int, capsys: pytest.CaptureFixture[str]
) -> None:
    """Use the actual CLI without a workspace or a real Perforce server."""
    path = "assets/tree_v001.png" if code == 0 else "assets/bad.txt"
    case.configure_p4(_record((f"//depot/game/{path}", "add")))
    args = case.argv()
    args[-1] = shlex.join([sys.executable, "-B", "-m", "pipeline_init"])
    assert _main(args) == code
    if code:
        output = capsys.readouterr().out
        assert path in output and "PI-" in output


def test_findings_are_shown_on_stdout(
    case: TriggerCase, capsys: pytest.CaptureFixture[str]
) -> None:
    """Perforce submitters receive the checker report when it returns findings."""
    case.configure_checker(1, "assets/bad.txt: PI-N001 invalid name\n1 errors\n")
    assert _main(case.argv()) == 1
    assert capsys.readouterr().out.splitlines() == [
        "assets/bad.txt: PI-N001 invalid name",
        "1 errors",
    ]


@pytest.mark.parametrize("code", [2, 3, 5])
def test_checker_operational_failures_block(
    case: TriggerCase, code: int, capsys: pytest.CaptureFixture[str]
) -> None:
    """Map usage, configuration and internal errors to a blocking trigger result."""
    case.configure_checker(code, "first line\nsecond line\n", "diagnostic\nmore\n")
    assert _main(case.argv()) == 1
    _diagnostic(capsys, str(code))


@pytest.mark.parametrize("command", ["p4", "pipeline-init"])
def test_missing_executable_blocks(
    case: TriggerCase, command: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Name a missing command and fail closed rather than allowing the submit."""
    args = case.argv()
    args[args.index(f"--{command}") + 1] = shlex.quote(str(case.root / f"missing-{command}"))
    assert _main(args) == 1
    _diagnostic(capsys, command)


def test_failing_p4_blocks(case: TriggerCase, capsys: pytest.CaptureFixture[str]) -> None:
    """Reject failed p4 even if its stdout contains a usable describe record."""
    case.configure_p4(_record(("//depot/game/assets/tree_v001.png", "add")), code=1)
    assert _main(case.argv()) == 1
    assert not case.checker_log.exists()
    _diagnostic(capsys, "p4", "p4 diagnostic")


@pytest.mark.parametrize(
    "payload",
    [b"not marshal", b"", marshal.dumps({})[:-1], marshal.dumps(["not a record"])],
    ids=["garbage", "empty", "truncated", "non-mapping"],
)
def test_unparsable_describe_blocks(
    case: TriggerCase, payload: bytes, capsys: pytest.CaptureFixture[str]
) -> None:
    """Malformed or absent marshal output cannot silently become an empty change."""
    case.configure_p4(raw=payload)
    assert _main(case.argv()) == 1
    assert not case.checker_log.exists()
    _diagnostic(capsys, "p4")


def test_p4_error_record_blocks(case: TriggerCase, capsys: pytest.CaptureFixture[str]) -> None:
    """Handle p4's marshalled error record even when its process exits successfully."""
    case.configure_p4({b"code": b"error", b"data": b"unknown change\nmore details\n"})
    assert _main(case.argv()) == 1
    assert not case.checker_log.exists()
    _diagnostic(capsys, "p4", "unknown change more details")


@pytest.mark.parametrize("command", ["p4", "pipeline-init"])
@pytest.mark.parametrize("value", ["", "'unclosed"])
def test_invalid_command_strings_block(
    case: TriggerCase, command: str, value: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Reject empty argv and unmatched POSIX quotes with a single-line diagnostic."""
    args = case.argv()
    args[args.index(f"--{command}") + 1] = value
    assert _main(args) == 1
    _diagnostic(capsys, command)


def test_main_reads_sys_argv(case: TriggerCase, monkeypatch: pytest.MonkeyPatch) -> None:
    """Support the standard main(None) entry point without changing return semantics."""
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), *case.argv()])
    assert _main() == 0
    assert case.checked()["args"] == ["check", "--stdin", "-z"]


@pytest.mark.parametrize(
    ("args", "code"),
    [
        (["--help"], 0),
        ([], 2),
        (["--changelist", "42"], 2),
        (["--changelist", "42", "--depot-root", "//depot/game/"], 2),
        (["--depot-root", "//depot/game/", "--project-dir", "."], 2),
    ],
)
def test_argument_parser(args: list[str], code: int) -> None:
    """Use argparse help exit zero and usage exit two for missing required options."""
    module = _module()
    with pytest.raises(SystemExit) as error:
        module.main(args)
    assert error.value.code == code


@pytest.mark.parametrize("args", [["--help"], []])
def test_script_entrypoint(args: list[str]) -> None:
    """The executable script exposes argparse without requiring installed Perforce."""
    assert SCRIPT.is_file(), f"Missing Perforce trigger example: {SCRIPT}"
    result = subprocess.run(
        [sys.executable, "-B", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == (0 if args else 2)
    assert "usage:" in result.stdout + result.stderr


def test_multiple_marshal_records_and_multidigit_indices(case: TriggerCase) -> None:
    """Read all describe records and numeric indices beyond a single digit."""
    paths = [f"assets/tree{index}_v001.png" for index in range(12)]
    case.configure_p4(
        {b"code": b"stat", b"change": b"42"},
        _record(*[(f"//depot/game/{path}", "edit") for path in paths]),
    )
    assert _main(case.argv()) == 0
    assert sorted(str(case.checked()["input"]).split("\0")[:-1]) == sorted(paths)


def test_corrupt_trailing_record_blocks(
    case: TriggerCase, capsys: pytest.CaptureFixture[str]
) -> None:
    """Do not accept a valid first record followed by a broken marshal stream."""
    record = _record(("//depot/game/assets/tree_v001.png", "add"))
    case.configure_p4(raw=marshal.dumps(record) + b"broken")
    assert _main(case.argv()) == 1
    assert not case.checker_log.exists()
    _diagnostic(capsys, "p4")


def test_default_command_names(case: TriggerCase, monkeypatch: pytest.MonkeyPatch) -> None:
    """Default to p4 and pipeline-init with argv lists and no shell."""
    calls: list[list[str]] = []

    def run(
        command: list[str], *args: object, **kwargs: object
    ) -> subprocess.CompletedProcess[bytes]:
        assert isinstance(command, list)
        assert not kwargs.get("shell", False)
        calls.append(command)
        output = (
            marshal.dumps(_record(("//depot/game/assets/tree_v001.png", "add")))
            if command[0] == "p4"
            else b""
        )
        return subprocess.CompletedProcess(command, 0, stdout=output, stderr=b"")

    monkeypatch.setattr(subprocess, "run", run)
    assert _main(case.argv()[:6]) == 0
    assert calls == [
        ["p4", "-G", "describe", "-s", "42"],
        ["pipeline-init", "check", "--stdin", "-z"],
    ]


@pytest.mark.parametrize("command", ["p4", "pipeline-init"])
def test_command_oserrors_block(
    case: TriggerCase,
    command: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Convert OS launch failures, including multiline errors, into one safe message."""

    def run(argv: list[str], *args: object, **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        failed_script = str(case.p4 if command == "p4" else case.checker)
        if failed_script in argv:
            raise PermissionError("permission denied\nextra detail")
        output = marshal.dumps(_record(("//depot/game/assets/tree_v001.png", "add")))
        return subprocess.CompletedProcess(argv, 0, stdout=output, stderr=b"")

    monkeypatch.setattr(subprocess, "run", run)
    assert _main(case.argv()) == 1
    _diagnostic(capsys, command)


def test_missing_project_directory_blocks(
    case: TriggerCase, capsys: pytest.CaptureFixture[str]
) -> None:
    """A missing server-side project directory cannot allow a submit."""
    args = case.argv()
    args[args.index("--project-dir") + 1] = str(case.root / "missing-project")
    assert _main(args) == 1
    _diagnostic(capsys)


@pytest.mark.parametrize("record", [{1: "value"}, {"code": 1}, {"depotFile0": "//depot/game/x"}])
def test_invalid_describe_fields_block(
    case: TriggerCase, record: dict[object, object], capsys: pytest.CaptureFixture[str]
) -> None:
    """Reject malformed field types and missing actions without allowing the submit."""
    case.configure_p4(raw=marshal.dumps(record))
    assert _main(case.argv()) == 1
    assert not case.checker_log.exists()
    _diagnostic(capsys, "p4")


def test_script_success_entrypoint(case: TriggerCase, monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise the script guard with a fully configured fake submit."""
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), *case.argv()])
    with pytest.raises(SystemExit) as error:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert error.value.code == 0


@pytest.mark.parametrize("root", ["depot/game", "/depot/game", "", "game"])
def test_invalid_depot_root(
    case: TriggerCase, root: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Reject roots without the depot prefix before invoking commands."""
    with pytest.raises(SystemExit) as error:
        _main(case.argv(root))
    assert error.value.code == 2
    assert "--depot-root" in capsys.readouterr().err
    assert not case.p4_log.exists()


def test_case_sensitive_depot_root(case: TriggerCase, capsys: pytest.CaptureFixture[str]) -> None:
    """Require the configured root to use the server's stored case."""
    assert _main(case.argv("//depot/Game/")) == 1
    _diagnostic(capsys, "depot root", "matches none of the submitted files")


@pytest.mark.parametrize("action", ["delete", "move/delete", "purge", "archive"])
def test_ignored_files_outside_root(case: TriggerCase, action: str) -> None:
    """Ignored files outside the root do not imply a misconfigured root."""
    case.configure_p4(_record(("//other/game/bad.txt", action)))
    assert _main(case.argv()) == 0
    assert not case.checker_log.exists()


@pytest.mark.parametrize(
    ("encoded", "decoded"),
    [
        ("%40", "@"),
        ("%23", "#"),
        ("%2A", "*"),
        ("%2a", "*"),
        ("%25", "%"),
        ("%2540", "%40"),
        ("%", "%"),
        ("%41", "%41"),
    ],
)
def test_depot_path_escapes(case: TriggerCase, encoded: str, decoded: str) -> None:
    """Decode only the four Perforce escapes once and preserve other percent text."""
    case.configure_p4(_record((f"//depot/game/assets/tree{encoded}_v001.png", "add")))
    assert _main(case.argv()) == 0
    assert case.checked()["input"] == f"assets/tree{decoded}_v001.png\0"


def test_encoded_root_component(case: TriggerCase) -> None:
    """Decode depot paths before comparing the configured literal root."""
    case.configure_p4(_record(("//depot/ga%40me/assets/tree_v001.png", "add")))
    assert _main(case.argv("//depot/ga@me/")) == 0
    assert case.checked()["input"] == "assets/tree_v001.png\0"


def test_error_record_detail_is_bounded(
    case: TriggerCase, capsys: pytest.CaptureFixture[str]
) -> None:
    """Flatten and truncate p4 error data to 200 characters."""
    detail = "unknown change\n" + "x" * 220
    case.configure_p4({"code": "error", "data": detail})
    assert _main(case.argv()) == 1
    output = capsys.readouterr().out
    assert " ".join(detail.splitlines())[:200] in output
    assert "x" * 201 not in output
    assert len(output.splitlines()) == 1


@pytest.mark.parametrize("stderr", ["connection refused\nprivate second line\n", ""])
def test_p4_stderr_first_line(
    case: TriggerCase, stderr: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Include the first stderr line on a failed p4 call without extra lines."""
    case.configure_p4(code=1, error=stderr)
    assert _main(case.argv()) == 1
    output = capsys.readouterr().out
    assert "exited 1" in output
    assert "private second line" not in output
    if stderr:
        assert "connection refused" in output
    assert len(output.splitlines()) == 1


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "invalid"])
def test_invalid_timeout(case: TriggerCase, value: str, capsys: pytest.CaptureFixture[str]) -> None:
    """A timeout must be a finite positive number and fail as an argparse error."""
    with pytest.raises(SystemExit) as error:
        _main([*case.argv(), "--timeout", value])
    assert error.value.code == 2
    assert "--timeout" in capsys.readouterr().err
    assert not case.p4_log.exists()


@pytest.mark.parametrize("timeout", [None, 0.25])
def test_timeout_applies_to_both_commands(
    case: TriggerCase, timeout: float | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Forward the default or configured timeout to both subprocess calls."""
    calls: list[object] = []

    def run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        calls.append(kwargs.get("timeout"))
        return subprocess.CompletedProcess(
            argv,
            0,
            stdout=marshal.dumps(_record(("//depot/game/assets/tree_v001.png", "add"))),
            stderr=b"",
        )

    monkeypatch.setattr(subprocess, "run", run)
    args = case.argv() if timeout is None else [*case.argv(), "--timeout", str(timeout)]
    assert _main(args) == 0
    assert calls == [60.0 if timeout is None else timeout] * 2


@pytest.mark.parametrize("command", ["p4", "pipeline-init"])
def test_timeout_blocks(
    case: TriggerCase,
    command: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Timeouts from either subprocess block with one prefixed diagnostic."""

    def run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        if str(case.p4 if command == "p4" else case.checker) in argv:
            raise subprocess.TimeoutExpired(argv, 0.25)
        return subprocess.CompletedProcess(
            argv,
            0,
            stdout=marshal.dumps(_record(("//depot/game/assets/tree_v001.png", "add"))),
            stderr=b"",
        )

    monkeypatch.setattr(subprocess, "run", run)
    assert _main([*case.argv(), "--timeout", "0.25"]) == 1
    _diagnostic(capsys, command, "timed out")


def test_checker_utf8_environment(case: TriggerCase, monkeypatch: pytest.MonkeyPatch) -> None:
    """Override UTF-8 mode while retaining the inherited subprocess environment."""
    monkeypatch.setenv("PYTHONUTF8", "0")
    monkeypatch.setenv("PIPELINE_TRIGGER_TEST", "inherited")
    case.configure_p4(_record(("//depot/game/assets/木_v001.png", "add")))
    assert _main(case.argv()) == 0
    env = case.checked()["env"]
    assert isinstance(env, dict)
    assert env["PYTHONUTF8"] == "1"
    assert env["PIPELINE_TRIGGER_TEST"] == os.environ["PIPELINE_TRIGGER_TEST"]
    assert case.checked()["input"] == "assets/木_v001.png\0"
