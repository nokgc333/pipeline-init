import importlib
from pathlib import Path
from typing import Any

import pytest


@pytest.fixture
def created_paths() -> Any:
    return importlib.import_module("pipeline_init.rollback").CreatedPaths()


def test_rollback_removes_files_before_nested_directories(
    tmp_path: Path, created_paths: Any
) -> None:
    target = tmp_path / "parent" / "project"
    created_paths.mkdir(target / "assets" / "characters")
    created_paths.mkdir(target / "docs")
    with created_paths.create_file(target / "pipeline.toml") as stream:
        stream.write("partial")
    assert (target / "pipeline.toml").read_text(encoding="utf-8") == "partial"
    assert created_paths.rollback() == []
    assert not (tmp_path / "parent").exists()
    assert created_paths.rollback() == []


def test_rollback_preserves_existing_paths(tmp_path: Path, created_paths: Any) -> None:
    existing = tmp_path / "assets"
    existing.mkdir()
    original = existing / "original.txt"
    original.write_bytes(b"original")
    created_paths.mkdir(existing)
    created_paths.mkdir(existing / "characters")
    with pytest.raises(FileExistsError):
        created_paths.create_file(original)
    assert created_paths.rollback() == []
    assert existing.is_dir()
    assert original.read_bytes() == b"original"
    assert not (existing / "characters").exists()


def test_rollback_records_parents_before_mkdir_failure(
    tmp_path: Path, created_paths: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    parent = tmp_path / "parent"
    child = parent / "child"
    mkdir = Path.mkdir
    failure = OSError("cannot create child")

    def fail_child(self: Path, *args: Any, **kwargs: Any) -> None:
        if self == child and parent.exists():
            raise failure
        mkdir(self, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", fail_child)
    with pytest.raises(OSError, match=r"^cannot create child$") as error:
        created_paths.mkdir(child)
    assert error.value is failure
    assert parent.is_dir()
    assert created_paths.rollback() == []
    assert not parent.exists()


def test_rollback_keeps_and_reports_foreign_content(tmp_path: Path, created_paths: Any) -> None:
    target = tmp_path / "project"
    created_paths.mkdir(target / "assets")
    created_paths.mkdir(target / "docs")
    foreign = target / "assets" / "foreign.txt"
    foreign.write_bytes(b"foreign")
    with created_paths.create_file(target / "pipeline.toml") as stream:
        stream.write("partial")
    assert set(created_paths.rollback()) == {target / "assets", target}
    assert foreign.read_bytes() == b"foreign"
    assert not (target / "docs").exists()
    assert not (target / "pipeline.toml").exists()


@pytest.mark.parametrize("blocked_kind", ["file", "directory"])
def test_rollback_reports_errors_and_continues(
    tmp_path: Path, created_paths: Any, monkeypatch: pytest.MonkeyPatch, blocked_kind: str
) -> None:
    blocked = tmp_path / "blocked"
    if blocked_kind == "file":
        with created_paths.create_file(blocked) as stream:
            stream.write("partial")
    else:
        created_paths.mkdir(blocked)
    created_paths.mkdir(tmp_path / "removable")
    method = "unlink" if blocked_kind == "file" else "rmdir"
    remove = getattr(Path, method)

    def fail_removal(self: Path, *args: Any, **kwargs: Any) -> None:
        if self == blocked:
            raise PermissionError("removal denied")
        remove(self, *args, **kwargs)

    monkeypatch.setattr(Path, method, fail_removal)
    assert created_paths.rollback() == [blocked]
    assert blocked.exists()
    assert not (tmp_path / "removable").exists()


def test_rollback_accepts_already_removed_paths(tmp_path: Path, created_paths: Any) -> None:
    directory = tmp_path / "directory"
    file = directory / "file.txt"
    created_paths.mkdir(directory)
    with created_paths.create_file(file) as stream:
        stream.write("temporary")
    file.unlink()
    directory.rmdir()
    assert created_paths.rollback() == []


def test_mkdir_stops_at_a_missing_root(
    tmp_path: Path, created_paths: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing(self: Path, *args: Any, **kwargs: Any) -> None:
        raise FileNotFoundError(self)

    monkeypatch.setattr(Path, "mkdir", missing)
    with pytest.raises(FileNotFoundError):
        created_paths.mkdir(tmp_path / "a" / "b")
    assert created_paths.rollback() == []
