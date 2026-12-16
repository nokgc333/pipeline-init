"""Check project-relative file paths against placement and naming rules."""

from collections.abc import Iterable
from dataclasses import dataclass

from pipeline_init.config.names import NameMismatchError
from pipeline_init.config.rulesets import Ruleset, RulesetError


@dataclass(frozen=True)
class Finding:
    """Describe one rule violation for a project-relative file path."""

    rule_id: str
    severity: str
    path: str
    message: str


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
    for path in set(paths):
        parts = path.split("/")
        if "\\" in path or any(part in {"", ".", ".."} for part in parts):
            raise ValueError(f"Invalid project-relative POSIX file path: '{path}'")
        if path == "pipeline.toml" or any(part.startswith(".") for part in parts):
            continue
        folder, _, name = path.rpartition("/")
        if folder not in excluded_folders:
            excluded_folders[folder] = ruleset.is_excluded_tree(folder)
        if excluded_folders[folder]:
            continue
        if folder not in allowed_folders:
            allowed_folders[folder] = ruleset.allowed_extensions(folder)
        allowed = allowed_folders[folder]
        # Files outside placement rules are skipped before the per-file exclusion match.
        if allowed is None or ruleset.is_excluded(path):
            continue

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

    return sorted(findings, key=lambda finding: (finding.path, finding.rule_id))
