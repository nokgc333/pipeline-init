"""Specify baseline JSON validation and project-root filesystem boundaries."""

import json
from importlib import import_module
from pathlib import Path
from typing import Any, cast

import pytest

from pipeline_init.config.project import ConfigError

RULES = ("PI-N001", "PI-P001", "PI-C001", "PI-L001", "PI-K001")
ENTRY = {"path": "assets/a.blend", "rule_id": "PI-N001"}
VALID = {"format": "pipeline-baseline", "version": "1.0", "findings": [ENTRY]}
BAD_VALUES: tuple[object, ...] = (None, 1, True, [], {})
BAD_LISTS: tuple[object, ...] = (None, {}, "x", 1, [1], [[]])


def _file(root: Path, data: object = VALID) -> Path:
    path = root / ".pipeline" / "baseline.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8", newline="\n")
    return path


@pytest.mark.parametrize("version", ["1.0", "1.12"])
@pytest.mark.parametrize("rule", RULES)
def test_valid_baseline(tmp_path: Path, version: str, rule: str) -> None:
    """Accept every baselinable rule and compatible minor versions as path/rule records."""
    module = import_module("pipeline_init.config.baseline")
    _file(tmp_path, dict(VALID, version=version, findings=[dict(ENTRY, rule_id=rule)]))
    entries = module.load_baseline(tmp_path)
    assert [(item.path, item.rule_id) for item in entries] == [(ENTRY["path"], rule)]


@pytest.mark.parametrize("present", [False, True])
def test_empty_baseline(tmp_path: Path, present: bool) -> None:
    """A missing file and an explicitly empty list both mean no baseline entries."""
    module = import_module("pipeline_init.config.baseline")
    if present:
        _file(tmp_path, dict(VALID, findings=[]))
    assert not module.load_baseline(tmp_path)


@pytest.mark.parametrize(
    ("data", "key"),
    [
        *[(value, "") for value in (*BAD_VALUES, "baseline")],
        (dict(VALID, unexpected=True), "unexpected"),
        *[(dict(VALID, format=value), "format") for value in (None, 1, "other")],
        *[
            (dict(VALID, version=value), "version")
            for value in (None, 1, True, "1", "1.0.0", "2.0", "0.9", "1.a", "1.0\n", "-1.0")
        ],
        *[(dict(VALID, findings=value), "findings") for value in BAD_LISTS],
        *[
            ({key: value for key, value in VALID.items() if key != field}, field)
            for field in ("format", "version", "findings")
        ],
        (dict(VALID, findings=[dict(ENTRY, extra="x")]), "extra"),
        (dict(VALID, findings=[{"path": "a"}]), "rule_id"),
        (dict(VALID, findings=[{"rule_id": "PI-N001"}]), "path"),
        *[
            (dict(VALID, findings=[dict(ENTRY, **{field: value})]), field)
            for field in ("path", "rule_id")
            for value in BAD_VALUES
        ],
        *[
            (dict(VALID, findings=[dict(ENTRY, rule_id=rule)]), "rule_id")
            for rule in ("", "PI-X001", "PI-X002", "PI-B001", "PI-N002", "pi-n001")
        ],
        *[
            (dict(VALID, findings=[dict(ENTRY, path=path)]), "path")
            for path in (
                "",
                "/a",
                "C:/a",
                "//server/share/a",
                "a//b",
                "a/",
                "./a",
                "a/./b",
                "a/../b",
                "..",
                ".",
                "a\x00b",
            )
        ],
        (dict(VALID, findings=[ENTRY, ENTRY]), "findings"),
    ],
)
def test_invalid_baseline(tmp_path: Path, data: object, key: str) -> None:
    """Reject malformed structure, unsupported rules, unsafe paths and duplicate pairs."""
    module = import_module("pipeline_init.config.baseline")
    path = _file(tmp_path, data)
    with pytest.raises(ConfigError) as caught:
        module.load_baseline(tmp_path)
    assert caught.value.source == str(path)
    assert caught.value.location and key in caught.value.location
    assert caught.value.reason


@pytest.mark.parametrize("raw", [b"{", b"", b"\xff", b"{}\x00"])
def test_invalid_document(tmp_path: Path, raw: bytes) -> None:
    """Normalize invalid JSON, invalid UTF-8 and literal NUL into source-aware errors."""
    module = import_module("pipeline_init.config.baseline")
    path = _file(tmp_path)
    path.write_bytes(raw)
    with pytest.raises(ConfigError) as caught:
        module.load_baseline(tmp_path)
    assert caught.value.source == str(path)
    assert caught.value.location and caught.value.reason


@pytest.mark.parametrize("problem", ["directory", "permission"])
def test_unreadable_baseline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, problem: str) -> None:
    """Reject directories and read failures without relying on OS permission bits."""
    module = import_module("pipeline_init.config.baseline")
    path = _file(tmp_path)
    if problem == "directory":
        path.unlink()
        path.mkdir()
    else:
        original = Path.open

        def denied(self: Path, *args: object, **kwargs: object) -> object:
            if self == path:
                raise PermissionError("baseline read denied")
            return cast(Any, original)(self, *args, **kwargs)

        monkeypatch.setattr(Path, "open", denied)
    with pytest.raises(ConfigError) as caught:
        module.load_baseline(tmp_path)
    assert caught.value.source == str(path)
    assert caught.value.location and caught.value.reason


@pytest.mark.parametrize("component", ["folder", "file"])
@pytest.mark.parametrize("outside", [False, True])
@pytest.mark.parametrize("dangling", [False, True])
def test_refuse_symlinks(tmp_path: Path, component: str, outside: bool, dangling: bool) -> None:
    """Reject even internal or dangling links before treating a missing target as empty."""
    module = import_module("pipeline_init.config.baseline")
    root = tmp_path / "project"
    root.mkdir()
    target_root = tmp_path / "outside" if outside else root / "storage"
    target_root.mkdir()
    target = target_root / "data"
    if not dangling:
        if component == "folder":
            target.mkdir()
            (target / "baseline.json").write_text(json.dumps(VALID), encoding="utf-8", newline="\n")
        else:
            target.write_text(json.dumps(VALID), encoding="utf-8", newline="\n")
    link = root / ".pipeline"
    if component == "file":
        link.mkdir()
        link /= "baseline.json"
    try:
        link.symlink_to(target, target_is_directory=component == "folder")
    except (OSError, NotImplementedError) as error:
        pytest.skip(f"symlinks unavailable: {error}")
    with pytest.raises(ConfigError) as caught:
        module.load_baseline(root)
    assert caught.value.source and caught.value.location and caught.value.reason


def test_refuse_realpath_escape(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Detect an escaping real path even when is_symlink misses a junction-like link."""
    module = import_module("pipeline_init.config.baseline")
    root = tmp_path / "project"
    root.mkdir()
    target = tmp_path / "outside"
    target.mkdir()
    _file(target)
    try:
        (root / ".pipeline").symlink_to(target / ".pipeline", target_is_directory=True)
    except (OSError, NotImplementedError) as error:
        pytest.skip(f"symlinks unavailable: {error}")
    monkeypatch.setattr(Path, "is_symlink", lambda self: False)
    with pytest.raises(ConfigError) as caught:
        module.load_baseline(root)
    assert caught.value.source and caught.value.location and caught.value.reason


def test_pipeline_component_is_a_file(tmp_path: Path) -> None:
    """An unusable parent is a configuration error rather than a missing baseline."""
    module = import_module("pipeline_init.config.baseline")
    (tmp_path / ".pipeline").write_bytes(b"not a directory")
    with pytest.raises(ConfigError) as caught:
        module.load_baseline(tmp_path)
    assert caught.value.source and caught.value.location and caught.value.reason


def test_a_backslash_name_can_be_baselined() -> None:
    from pipeline_init.config.baseline import BaselineEntry, parse_baseline

    text = '{"format": "pipeline-baseline", "version": "1.0", "findings": ' + (
        '[{"path": "source/a\\\\b.blend", "rule_id": "PI-C001"}]}'
    )
    assert parse_baseline(text) == (BaselineEntry("source/a\\b.blend", "PI-C001"),)


@pytest.mark.parametrize(
    "text",
    [
        '{"format": "pipeline-baseline", "version": "' + "9" * 5000 + '.0", "findings": []}',
        "[" * 100_000,
    ],
)
def test_malformed_files_raise_a_config_error_not_an_internal_error(text: str) -> None:
    from pipeline_init.config.baseline import parse_baseline
    from pipeline_init.config.project import ConfigError

    with pytest.raises(ConfigError):
        parse_baseline(text)


def test_a_file_in_place_of_the_folder_is_an_error_even_if_the_read_says_not_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows reports this case as "not found"; simulate it on every OS."""
    module = import_module("pipeline_init.config.baseline")
    (tmp_path / ".pipeline").write_bytes(b"not a directory")

    def not_found(*_args: object, **_kwargs: object) -> str:
        raise FileNotFoundError("missing")

    monkeypatch.setattr(Path, "read_text", not_found)
    with pytest.raises(ConfigError):
        module.load_baseline(tmp_path)
