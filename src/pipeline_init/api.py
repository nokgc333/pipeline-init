"""Expose project configuration and rulesets through a small public API."""

import os
from dataclasses import dataclass
from pathlib import Path, PurePath

from pipeline_init.config.names import NameMismatchError as NameMismatchError
from pipeline_init.config.names import NameRule
from pipeline_init.config.project import (
    CONFIG_FILENAME,
    DCC_NAMES,
    ConfigError,
    DccConfig,
    ProjectConfig,
    find_config,
    load_config,
)
from pipeline_init.config.rulesets import Ruleset, RulesetError, resolve_project_ruleset
from pipeline_init.messages import msg


@dataclass(frozen=True)
class Project:
    """Hold a project's resolved root, configuration, and naming ruleset."""

    root: Path
    config: ProjectConfig
    ruleset: Ruleset

    def _rule(self, template: str) -> NameRule:
        if template not in self.ruleset.templates:
            names = ", ".join(self.ruleset.templates)
            raise RulesetError(
                self.ruleset.name,
                f"templates.{template}",
                msg("api.undefined_template", names=names),
            )
        return self.ruleset.templates[template]

    def parse(self, path: str | os.PathLike[str], template: str = "file") -> dict[str, str]:
        """Parse token values from the final path component using the named template."""
        return self._rule(template).parse(PurePath(path).name)

    def format(self, template: str = "file", /, **tokens: str) -> str:
        """Build a file name from token values using the named template."""
        return self._rule(template).format(tokens)

    def dcc(self, name: str) -> DccConfig:
        """Return a configured DCC or a disabled default for a known DCC."""
        if name in self.config.dcc:
            return self.config.dcc[name]
        if name in DCC_NAMES:
            return DccConfig(name, False, {})
        known = ", ".join(dict.fromkeys((*DCC_NAMES, *self.config.dcc)))
        raise ConfigError(
            str(self.root / CONFIG_FILENAME), f"dcc.{name}", msg("api.unknown_dcc", known=known)
        )


def load(start: str | os.PathLike[str] = ".", ruleset: str | None = None) -> Project:
    """Find a project from the starting path and load its configuration and ruleset."""
    path = find_config(Path(start))
    config = load_config(path)
    return Project(path.parent, config, resolve_project_ruleset(ruleset, config, str(path)))
