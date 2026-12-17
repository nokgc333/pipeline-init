"""Undo the paths a write operation created when it fails partway (NFR-008)."""

from pathlib import Path
from types import TracebackType
from typing import BinaryIO, TextIO


class CreatedPaths:
    """Record the folders and files one run creates, and remove them if it fails.

    Only paths created by this run are removed, newest first. Folders are removed
    only when empty, so anything another process put there is kept.
    """

    def __init__(self) -> None:
        self._files: list[Path] = []
        self._directories: list[Path] = []

    def mkdir(self, path: Path) -> None:
        try:
            path.mkdir()
        except FileNotFoundError:
            # A missing root or drive has itself as its parent; stop instead of recursing.
            if path.parent == path:
                raise
            self.mkdir(path.parent)
            self.mkdir(path)
        except FileExistsError:
            if not path.is_dir():
                raise
        else:
            self._directories.append(path)

    def create_file(self, path: Path) -> TextIO:
        stream = path.open("x", encoding="utf-8", newline="\n")
        self._files.append(path)
        return stream

    def create_binary_file(self, path: Path) -> BinaryIO:
        """Exclusively create and track a binary file for rollback."""
        stream = path.open("xb")
        self._files.append(path)
        return stream

    def rollback(self) -> list[Path]:
        remaining: list[Path] = []
        for paths, remove in ((self._files, Path.unlink), (self._directories, Path.rmdir)):
            for path in reversed(paths):
                try:
                    remove(path)
                except FileNotFoundError:
                    pass
                except OSError:
                    remaining.append(path)
            paths.clear()
        return remaining

    def __enter__(self) -> "CreatedPaths":
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if exc is not None:
            remaining = self.rollback()
            if remaining:
                paths = ", ".join(str(path) for path in remaining)
                exc.add_note(f"Rollback could not remove: {paths}")
