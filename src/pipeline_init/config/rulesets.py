"""Load naming rulesets from TOML with source locations for validation errors."""

import re
import tomllib
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path

from pipeline_init.config.names import NameRule, NameRuleError
from pipeline_init.config.templates import TemplateError, parse_template
from pipeline_init.config.tokens import Token, TokenKind
from pipeline_init.errors import PipelineInitError

BUNDLED_RULESETS: tuple[str, ...] = ("game-ue", "generic")


class RulesetError(PipelineInitError):
    """Invalid naming ruleset."""


@dataclass(frozen=True)
class Ruleset:
    name: str
    version: str
    tokens: tuple[Token, ...]
    templates: dict[str, NameRule]


def _read_ruleset(data: object, source: str) -> tuple[str, str]:
    if not isinstance(data, dict):
        raise RulesetError(source, "ruleset", "expected table")
    name = data.get("name")
    if not isinstance(name, str):
        raise RulesetError(source, "ruleset.name", "expected string")
    version = data.get("version")
    if not isinstance(version, str) or re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version) is None:
        raise RulesetError(source, "ruleset.version", "expected semantic version")
    return name, version


def _build_token(name: str, data: object, source: str) -> Token:
    location = f"tokens.{name}"
    if not isinstance(data, dict):
        raise RulesetError(source, location, "expected table")
    for key in data:
        if key not in {"kind", "pattern", "values", "width"}:
            raise RulesetError(source, f"{location}.{key}", "unknown key")
    value = data.get("kind")
    try:
        kind = TokenKind(value)
    except ValueError as error:
        raise RulesetError(source, f"{location}.kind", f"invalid kind: {value!r}") from error
    pattern = data.get("pattern")
    if pattern is not None and not isinstance(pattern, str):
        raise RulesetError(source, f"{location}.pattern", "expected string")
    values = data.get("values", [])
    if not isinstance(values, list) or not all(isinstance(item, str) for item in values):
        raise RulesetError(source, f"{location}.values", "expected array of strings")
    width = data.get("width")
    if width is not None and (isinstance(width, bool) or not isinstance(width, int)):
        raise RulesetError(source, f"{location}.width", "expected integer")
    try:
        return Token(name, kind, pattern=pattern, values=tuple(values), width=width)
    except ValueError as error:
        raise RulesetError(source, location, str(error)) from error


def _build_templates(data: object, tokens: tuple[Token, ...], source: str) -> dict[str, NameRule]:
    if not isinstance(data, dict):
        raise RulesetError(source, "templates", "expected table")
    templates: dict[str, NameRule] = {}
    for name, value in data.items():
        location = f"templates.{name}"
        if not isinstance(value, str):
            raise RulesetError(source, location, "expected string")
        try:
            templates[name] = NameRule.build(parse_template(value), tokens)
        except (TemplateError, NameRuleError) as error:
            raise RulesetError(source, location, str(error)) from error
    return templates


def parse_ruleset(text: str, source: str = "<string>") -> Ruleset:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise RulesetError(source, "syntax", str(error)) from error
    name, version = _read_ruleset(data.get("ruleset"), source)
    token_data = data.get("tokens")
    if not isinstance(token_data, dict):
        raise RulesetError(source, "tokens", "expected table")
    tokens = tuple(_build_token(key, value, source) for key, value in token_data.items())
    return Ruleset(name, version, tokens, _build_templates(data.get("templates"), tokens, source))


def load_ruleset(path: Path) -> Ruleset:
    return parse_ruleset(path.read_text(encoding="utf-8"), str(path))


def load_bundled_ruleset(name: str) -> Ruleset:
    """Load a ruleset bundled with the package."""
    if name not in BUNDLED_RULESETS:
        available = ", ".join(BUNDLED_RULESETS)
        raise RulesetError(name, "ruleset", f"unknown bundled ruleset; available: {available}")
    text = (files("pipeline_init") / "rulesets" / f"{name}.toml").read_text(encoding="utf-8")
    return parse_ruleset(text, f"bundled:{name}")


def is_ruleset_path(value: str) -> bool:
    """Identify file paths rather than bundled names."""
    return value.endswith(".toml") or "/" in value or "\\" in value


def resolve_ruleset(value: str) -> Ruleset:
    """Load a ruleset by bundled name or file path."""
    if is_ruleset_path(value):
        try:
            return load_ruleset(Path(value))
        except OSError as error:
            raise RulesetError(value, "file", error.strerror or str(error)) from error
    return load_bundled_ruleset(value)
