"""Discover project files without entering hidden, excluded or linked directories."""

import os
from pathlib import Path

from pipeline_init.config.rulesets import Ruleset
from pipeline_init.errors import PipelineInitError


def _is_link(path: Path) -> bool:
    """Return True for symlinks and for Windows junctions, which is_symlink() misses."""
    parent = os.path.realpath(path.parent)
    return path.is_symlink() or os.path.realpath(path) != os.path.join(parent, path.name)


def scan_project(root: Path, ruleset: Ruleset) -> list[str]:
    """Return sorted project-relative POSIX file paths, raising on directory listing errors."""

    def onerror(error: OSError) -> None:
        raise PipelineInitError(str(error.filename), "directory", str(error)) from error

    root = Path(root)
    paths: list[str] = []
    states = {root: ruleset.tree_exclusion()}
    for directory, directories, files in os.walk(root, onerror=onerror, followlinks=False):
        current = Path(directory)
        state = states.pop(current)
        try:
            kept: list[str] = []
            for name in directories:
                if not name.startswith(".") and not _is_link(current / name):
                    excluded, child_state = state.child(name)
                    if not excluded:
                        kept.append(name)
                        states[current / name] = child_state
            directories[:] = kept
        except OSError as error:
            # A readable but not searchable folder cannot be inspected: fail, do not skip.
            raise PipelineInitError(str(current), "directory", str(error)) from error
        relative = current.relative_to(root)
        paths.extend((relative / name).as_posix() for name in files)
    return sorted(paths)
