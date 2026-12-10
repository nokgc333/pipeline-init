"""Expose project configuration and rulesets through a small public API."""

import os
from dataclasses import dataclass
from pathlib import Path

from pipeline_init.config.project import (
    CONFIG_FILENAME,
    DCC_NAMES,
    ConfigError,
    DccConfig,
    ProjectConfig,
    find_config,
    load_config,
)
from pipeline_init.config.rulesets import Ruleset, resolve_project_ruleset


@dataclass(frozen=True)
class Project:
    """Hold a project's resolved root, configuration, and naming ruleset."""

    root: Path
    config: ProjectConfig
    ruleset: Ruleset

    def dcc(self, name: str) -> DccConfig:
        """Return a configured DCC or a disabled default for a known DCC."""
        if name in self.config.dcc:
            return self.config.dcc[name]
        if name in DCC_NAMES:
            return DccConfig(name, False, {})
        known = ", ".join(dict.fromkeys((*DCC_NAMES, *self.config.dcc)))
        raise ConfigError(
            str(self.root / CONFIG_FILENAME), f"dcc.{name}", f"unknown DCC; known: {known}"
        )


def load(start: str | os.PathLike[str] = ".", ruleset: str | None = None) -> Project:
    """Find a project from the starting path and load its configuration and ruleset."""
    path = find_config(Path(start))
    config = load_config(path)
    return Project(path.parent, config, resolve_project_ruleset(ruleset, config.ruleset))
