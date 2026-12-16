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

    excluded_folders: dict[str, bool] = {}

    def is_excluded(parts: list[str]) -> bool:
        # Folders are shared by many files, so match each one only once.
        folder = ""
        for part in parts[:-1]:
            folder = f"{folder}/{part}" if folder else part
            if folder not in excluded_folders:
                excluded_folders[folder] = ruleset.is_excluded(folder)
            if excluded_folders[folder]:
                return True
        return ruleset.is_excluded("/".join(parts))

    findings: list[Finding] = []
    for path in set(paths):
        parts = path.split("/")
        if "\\" in path or any(part in {"", ".", ".."} for part in parts):
            raise ValueError(f"Invalid project-relative POSIX file path: '{path}'")
        if path == "pipeline.toml" or any(part.startswith(".") for part in parts):
            continue
        if is_excluded(parts):
            continue
        folder, _, name = path.rpartition("/")
        allowed = ruleset.allowed_extensions(folder)
        if allowed is None:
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
