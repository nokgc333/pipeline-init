"""Specify project scanning, pruning and directory error reporting."""

import errno
import os
import sys
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from typing import cast

import pytest

from pipeline_init.config.rulesets import Ruleset, load_bundled_ruleset
from pipeline_init.errors import PipelineInitError


@pytest.fixture
def scan() -> Callable[[Path, Ruleset], list[str]]:
    """Import the scanner at test time so missing implementation does not block collection."""
    return cast(
        Callable[[Path, Ruleset], list[str]], import_module("pipeline_init.scan").scan_project
    )


def test_scan_sorted_relative_files(
    tmp_path: Path, scan: Callable[[Path, Ruleset], list[str]]
) -> None:
    """Return POSIX names including config and hidden files, leaving file filtering to check."""
    names = ["z.txt", "pipeline.toml", "assets/nested/a.png", "assets/.hidden", "a.blend1"]
    for name in names:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    assert scan(tmp_path, load_bundled_ruleset("generic")) == sorted(names)


def test_scan_prunes_before_listing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scan: Callable[[Path, Ruleset], list[str]]
) -> None:
    """Never enter hidden directories or trees excluded by any supported pattern."""
    blocked = [".hidden", "assets/.cache", "assets/backup", "exports/cache", "ignored"]
    for name in [*blocked, "assets/keep"]:
        directory = tmp_path / name
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "bad.txt").touch()
    original = os.scandir

    def scandir(path: str) -> AbstractContextManager[Iterator[os.DirEntry[str]]]:
        assert Path(path).relative_to(tmp_path).as_posix() not in blocked
        return original(path)

    monkeypatch.setattr(os, "scandir", scandir)
    ruleset = replace(
        load_bundled_ruleset("generic"), exclude=("**/backup/**", "exports/*", "ignored")
    )
    assert scan(tmp_path, ruleset) == ["assets/keep/bad.txt"]


@pytest.mark.parametrize("nested", [False, True])
def test_scan_directory_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scan: Callable[[Path, Ruleset], list[str]],
    nested: bool,
) -> None:
    """Raise a located application error for unreadable roots and child directories."""
    blocked = tmp_path / "assets" if nested else tmp_path
    blocked.mkdir(exist_ok=True)
    original = os.scandir

    def scandir(path: str) -> AbstractContextManager[Iterator[os.DirEntry[str]]]:
        if Path(path) == blocked:
            raise PermissionError(errno.EACCES, "permission denied", str(blocked))
        return original(path)

    monkeypatch.setattr(os, "scandir", scandir)
    with pytest.raises(PipelineInitError) as error:
        scan(tmp_path, load_bundled_ruleset("generic"))
    assert error.value.source == str(blocked)
    assert error.value.location == "directory"
    assert "permission denied" in error.value.reason.lower()


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_scan_symlinks(tmp_path: Path, scan: Callable[[Path, Ruleset], list[str]]) -> None:
    """Skip directory links and cycles while retaining file links and dangling file names."""
    root = tmp_path / "project"
    root.mkdir()
    target = tmp_path / "outside.txt"
    target.write_bytes(b"untouched")
    (root / "file.png").symlink_to(target)
    (root / "dangling.png").symlink_to(tmp_path / "missing")
    (root / "loop").symlink_to(root, target_is_directory=True)
    (root / "outside").symlink_to(tmp_path, target_is_directory=True)
    assert scan(root, load_bundled_ruleset("generic")) == ["dangling.png", "file.png"]
    assert target.read_bytes() == b"untouched"


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_links_unknown_to_is_symlink_are_not_entered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Windows junctions answer False to is_symlink(), so the real path decides.
    from pipeline_init.scan import scan_project

    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.png").write_bytes(b"")
    root = tmp_path / "project"
    (root / "assets").mkdir(parents=True)
    (root / "assets" / "junction").symlink_to(outside, target_is_directory=True)
    monkeypatch.setattr(Path, "is_symlink", lambda self: False)
    assert scan_project(root, load_bundled_ruleset("generic")) == []


def test_uninspectable_folder_is_an_error_not_a_skip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pipeline_init.errors import PipelineInitError
    from pipeline_init.scan import scan_project

    (tmp_path / "assets" / "locked").mkdir(parents=True)

    def denied(self: Path) -> bool:
        raise PermissionError(13, "denied")

    monkeypatch.setattr(Path, "is_symlink", denied)
    with pytest.raises(PipelineInitError, match="denied"):
        scan_project(tmp_path, load_bundled_ruleset("generic"))
