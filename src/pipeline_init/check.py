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

    Raise ValueError for malformed paths and RulesetError for a missing file template.
    """
    rule = ruleset.templates.get("file")
    if rule is None:
        raise RulesetError(ruleset.name, "templates.file", "missing file template")

    findings: list[Finding] = []
    for path in set(paths):
        parts = path.split("/")
        if "\\" in path or any(part in {"", ".", ".."} for part in parts):
            raise ValueError(f"Invalid project-relative POSIX file path: '{path}'")
        if path == "pipeline.toml" or any(part.startswith(".") for part in parts):
            continue
        if any(ruleset.is_excluded("/".join(parts[:end])) for end in range(1, len(parts) + 1)):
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
