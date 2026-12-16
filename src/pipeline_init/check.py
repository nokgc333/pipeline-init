"""Check project-relative file paths against placement, naming and portability rules."""

import re
from collections.abc import Iterable
from dataclasses import dataclass

from pipeline_init.config.names import NameMismatchError
from pipeline_init.config.rulesets import Ruleset, RulesetError

_DISALLOWED_CHARACTER = re.compile(r"[^A-Za-z0-9_.-]")
_MAX_PATH_LENGTH = 200
_SHOWN_VARIANTS = 5


@dataclass(frozen=True)
class Finding:
    """Describe one rule violation for a project-relative file path."""

    rule_id: str
    severity: str
    path: str
    message: str


def _summarize(names: list[str]) -> str:
    """List the first few names, quoted, and count the rest."""
    shown = ", ".join(map(repr, names[:_SHOWN_VARIANTS]))
    hidden = len(names) - _SHOWN_VARIANTS
    return f"{shown} and {hidden} more" if hidden > 0 else shown


def _case_findings(paths: list[str]) -> list[Finding]:
    """Report every path that shares a folder position with a name differing only in case."""
    # Each distinct (parent, casefolded name) pair is a node, so folders are built once.
    nodes: dict[tuple[int, str], int] = {}
    variants: dict[int, set[str]] = {}
    folders: dict[str, tuple[int, ...]] = {"": ()}
    path_nodes: dict[str, tuple[int, ...]] = {}

    def add(parent: int, name: str) -> int:
        key = (parent, name.casefold())
        node = nodes.setdefault(key, len(nodes) + 1)
        variants.setdefault(node, set()).add(name)
        return node

    for path in paths:
        folder, _, name = path.rpartition("/")
        if folder not in folders:
            ancestors = []
            parent = 0
            for segment in folder.split("/"):
                parent = add(parent, segment)
                ancestors.append(parent)
            folders[folder] = tuple(ancestors)
        parents = folders[folder]
        parent = parents[-1] if parents else 0
        path_nodes[path] = (*parents, add(parent, name))

    # Summarised once per node: listing every variant in every message would be quadratic.
    collisions = {
        node: _summarize(sorted(names)) for node, names in variants.items() if len(names) > 1
    }
    findings = []
    for path, positions in path_nodes.items():
        summaries = [collisions[node] for node in positions if node in collisions]
        if summaries:
            message = f"Names differ only in case: {'; '.join(summaries)}"
            findings.append(Finding("PI-K001", "error", path, message))
    return findings


def check_paths(ruleset: Ruleset, paths: Iterable[str]) -> list[Finding]:
    """Return sorted, deduplicated findings without accessing the file system.

    Raise TypeError for a single string, ValueError for malformed paths and RulesetError for a
    missing file template.
    """
    rule = ruleset.templates.get("file")
    if rule is None:
        raise RulesetError(ruleset.name, "templates.file", "missing file template")

    # A lone string would be read character by character and report nothing.
    if isinstance(paths, str):
        raise TypeError("paths must be an iterable of paths, not a single string")

    # Folders are shared by many files, so each one is examined only once.
    excluded_folders: dict[str, bool] = {"": False}
    allowed_folders: dict[str, tuple[str, ...] | None] = {}

    findings: list[Finding] = []
    checked: list[str] = []
    for path in set(paths):
        parts = path.split("/")
        if "\\" in path or any(part in {"", ".", ".."} for part in parts):
            raise ValueError(f"Invalid project-relative POSIX file path: '{path}'")
        if path == "pipeline.toml" or any(part.startswith(".") for part in parts):
            continue
        folder, _, name = path.rpartition("/")
        if folder not in excluded_folders:
            excluded_folders[folder] = ruleset.is_excluded_tree(folder)
        if excluded_folders[folder] or ruleset.is_excluded(path):
            continue
        checked.append(path)
        if len(path) > _MAX_PATH_LENGTH:
            findings.append(
                Finding(
                    "PI-L001",
                    "error",
                    path,
                    f"Path length {len(path)} exceeds {_MAX_PATH_LENGTH} characters",
                )
            )
        if folder not in allowed_folders:
            allowed_folders[folder] = ruleset.allowed_extensions(folder)
        allowed = allowed_folders[folder]
        if allowed is None:
            continue

        for segment in parts:
            bad = _DISALLOWED_CHARACTER.search(segment)
            if bad is not None:
                findings.append(
                    Finding(
                        "PI-C001",
                        "error",
                        path,
                        f"Segment {segment!r} contains disallowed character {bad.group()!r}",
                    )
                )
                break

        extension = name.rpartition(".")[2] if "." in name else ""
        if extension not in allowed:
            findings.append(
                Finding(
                    "PI-P001",
                    "error",
                    path,
                    f"Extension '{extension}' is not allowed in {folder} "
                    f"(allowed: {', '.join(allowed)})",
                )
            )
        if _DISALLOWED_CHARACTER.search(name) is not None:
            continue
        try:
            rule.parse(name)
        except NameMismatchError as error:
            findings.append(
                Finding(
                    "PI-N001",
                    "error",
                    path,
                    f"File name does not match the template {rule.template.source}: {error}",
                )
            )

    findings.extend(_case_findings(checked))
    return sorted(findings, key=lambda finding: (finding.path, finding.rule_id))
