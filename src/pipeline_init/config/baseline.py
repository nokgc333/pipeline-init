"""Load and atomically write project-local baseline records."""

import json
import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from pipeline_init.config.project import ConfigError
from pipeline_init.rollback import CreatedPaths

BASELINE_FILENAME = ".pipeline/baseline.json"
BASELINABLE_RULE_IDS = frozenset({"PI-N001", "PI-P001", "PI-C001", "PI-L001", "PI-K001"})
_FORMAT = "pipeline-baseline"
_VERSION = "1.0"
_FIELDS = {"path", "rule_id"}


@dataclass(frozen=True)
class BaselineEntry:
    """Identify a known violation by its literal project-relative path and rule."""

    path: str
    rule_id: str


def parse_baseline(text: str, source: str = "<string>") -> tuple[BaselineEntry, ...]:
    """Validate JSON records and report invalid keys with their source."""
    try:
        data = json.loads(text)
    # Deeply nested arrays exhaust the parser's recursion limit rather than raising ValueError.
    except (ValueError, RecursionError) as error:
        raise ConfigError(source, "syntax", str(error)) from error
    if not isinstance(data, dict):
        raise ConfigError(source, "document", "expected object")
    for key in data:
        if key not in {"format", "version", "findings"}:
            raise ConfigError(source, key, "unknown key")
    if data.get("format") != _FORMAT:
        raise ConfigError(source, "format", f"expected {_FORMAT!r}")
    version = data.get("version")
    if (
        not isinstance(version, str)
        or re.fullmatch(r"[0-9]{1,4}\.[0-9]{1,4}", version) is None
        or int(version.split(".")[0]) != 1
    ):
        raise ConfigError(source, "version", "expected a supported N.M version (major 1)")
    entries = data.get("findings")
    if not isinstance(entries, list) or not all(isinstance(item, dict) for item in entries):
        raise ConfigError(source, "findings", "expected list of objects")
    result = []
    seen = set()
    for index, entry in enumerate(entries, start=1):
        location = f"findings[{index}]"
        for key in entry:
            if key not in _FIELDS:
                raise ConfigError(source, f"{location}.{key}", "unknown key")
        for key in sorted(_FIELDS):
            if not isinstance(entry.get(key), str):
                raise ConfigError(source, f"{location}.{key}", "expected string")
        path, rule = entry["path"], entry["rule_id"]
        if (
            # A backslash is a legal POSIX name character; PI-C001 reports such names, so they
            # must be baselinable too.
            "\0" in path
            or path.startswith("/")
            or re.match(r"[A-Za-z]:/", path) is not None
            or any(part in {"", ".", ".."} for part in path.split("/"))
        ):
            raise ConfigError(source, f"{location}.path", "expected project-relative POSIX path")
        if rule not in BASELINABLE_RULE_IDS:
            raise ConfigError(source, f"{location}.rule_id", "rule cannot be baselined")
        pair = (path, rule)
        if pair in seen:
            raise ConfigError(source, "findings", "duplicate path/rule_id pair")
        seen.add(pair)
        result.append(BaselineEntry(path, rule))
    return tuple(result)


def _baseline_path(root: Path) -> Path:
    path = root / BASELINE_FILENAME
    try:
        real_root = Path(os.path.realpath(root))
        for component in (path.parent, path):
            resolved = Path(os.path.realpath(component))
            expected = real_root / component.relative_to(root)
            if component.is_symlink() or resolved != expected:
                raise ConfigError(str(path), "file", "links and paths outside root are forbidden")
    except (OSError, ValueError) as error:
        raise ConfigError(str(path), "file", str(error)) from error
    return path


def load_baseline(root: Path) -> tuple[BaselineEntry, ...]:
    """Load the optional baseline, refusing linked or unreadable paths."""
    path = _baseline_path(root)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        # Windows reports a file in place of the folder as "not found"; only a missing folder
        # or file means "no baseline".
        if path.parent.exists() and not path.parent.is_dir():
            raise ConfigError(str(path), "file", "the .pipeline entry is not a folder") from error
        return ()
    except (OSError, ValueError) as error:
        raise ConfigError(str(path), "file", str(error)) from error
    return parse_baseline(text, str(path))


def write_baseline(root: Path, entries: Sequence[BaselineEntry]) -> int:
    """Replace a baseline atomically, rolling back paths created by a failed write."""
    path = _baseline_path(root)
    pairs = sorted({(item.path, item.rule_id) for item in entries})
    text = (
        json.dumps(
            {
                "format": _FORMAT,
                "version": _VERSION,
                "findings": [{"path": name, "rule_id": rule} for name, rule in pairs],
            },
            ensure_ascii=True,
            indent=2,
            sort_keys=True,
        )
        + "\n"
    )
    parse_baseline(text, str(path))
    try:
        with CreatedPaths() as created:
            created.mkdir(path.parent)
            temporary = path.parent / f".baseline-{uuid4().hex}.tmp"
            with created.create_file(temporary) as stream:
                stream.write(text)
            _baseline_path(root)
            os.replace(temporary, path)
    except (OSError, ValueError) as error:
        raise ConfigError(str(path), "file", str(error)) from error
    return len(pairs)
