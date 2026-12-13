"""Load bundled JSON Schemas for project configuration and rulesets."""

import json
from importlib.resources import files
from typing import cast

_SCHEMA_NAMES = ("project", "ruleset")


def load_schema(name: str) -> dict[str, object]:
    """Return a fresh schema document, or raise ValueError for an unsupported name."""
    if name not in _SCHEMA_NAMES:
        raise ValueError(f"Unknown schema {name!r}; valid names: {', '.join(_SCHEMA_NAMES)}")
    resource = files(__package__).joinpath(f"{name}.schema.json")
    return cast(dict[str, object], json.loads(resource.read_text(encoding="utf-8")))
