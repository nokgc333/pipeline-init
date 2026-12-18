"""Specify schema export serialization, exclusive creation, and rollback."""

import json
from collections.abc import Callable
from importlib import import_module
from pathlib import Path
from typing import TextIO, cast

import pytest

from pipeline_init.errors import ConflictError
from pipeline_init.output import CommandResult
from pipeline_init.rollback import CreatedPaths
from pipeline_init.schemas import load_schema
from test_doctor import link, snapshot


def export(name: str, output: Path | None = None) -> CommandResult:
    """Call the new application module at execution time for RED-phase collection."""
    function = cast(
        Callable[..., CommandResult], import_module("pipeline_init.schema_export").export_schema
    )
    return function(name, output=output)


@pytest.mark.parametrize("name", ["project", "ruleset"])
def test_document_text(name: str) -> None:
    """Serialize the bundled document with the exact public JSON representation."""
    result = export(name)
    assert result.exit_code == 0
    assert result.text == json.dumps(load_schema(name), indent=2, ensure_ascii=False) + "\n"


@pytest.mark.parametrize("name", ["project", "ruleset"])
def test_write_schema(tmp_path: Path, name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Use CreatedPaths and preserve UTF-8 bytes with exactly LF newlines."""
    path = tmp_path / "schema.json"
    calls: list[Path] = []
    original = CreatedPaths.create_file

    def tracked(self: CreatedPaths, destination: Path) -> TextIO:
        calls.append(destination)
        return original(self, destination)

    monkeypatch.setattr(CreatedPaths, "create_file", tracked)
    result = export(name, path)
    assert result.exit_code == 0
    assert result.text == f"Wrote {path}"
    assert result.data == {"name": name, "path": str(path)}
    assert calls == [path]
    assert path.read_bytes() == (
        json.dumps(load_schema(name), indent=2, ensure_ascii=False) + "\n"
    ).encode("utf-8")


@pytest.mark.parametrize("state", ["file", "directory", "symlink", "dangling"])
def test_existing_path_conflicts(tmp_path: Path, state: str) -> None:
    """Refuse every existing path kind without changing it or its destination."""
    path = tmp_path / "schema.json"
    if state == "file":
        path.write_bytes(b"original\r\n")
    elif state == "directory":
        path.mkdir()
    else:
        target = tmp_path / "destination"
        if state == "symlink":
            target.write_bytes(b"keep")
        link(path, target)
    before = snapshot(tmp_path)
    with pytest.raises(ConflictError):
        export("project", path)
    assert snapshot(tmp_path) == before


def test_write_failure_rolls_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove a partially written output via CreatedPaths when its stream fails."""
    path = tmp_path / "schema.json"
    (tmp_path / "keep").write_bytes(b"original")
    before = snapshot(tmp_path)
    original = CreatedPaths.create_file
    called: list[Path] = []

    def interrupted(self: CreatedPaths, destination: Path) -> TextIO:
        called.append(destination)
        with original(self, destination) as stream:
            stream.write("partial")
        raise OSError("simulated interrupted write")

    monkeypatch.setattr(CreatedPaths, "create_file", interrupted)
    with pytest.raises(OSError, match="simulated interrupted write"):
        export("project", path)
    assert called == [path]
    assert snapshot(tmp_path) == before


def test_creation_race_is_conflict(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Preserve a file created by another writer between checking and creation."""
    path = tmp_path / "schema.json"
    original = CreatedPaths.create_file

    def race(self: CreatedPaths, destination: Path) -> TextIO:
        destination.write_bytes(b"other writer")
        return original(self, destination)

    monkeypatch.setattr(CreatedPaths, "create_file", race)
    with pytest.raises(ConflictError):
        export("project", path)
    assert path.read_bytes() == b"other writer"
