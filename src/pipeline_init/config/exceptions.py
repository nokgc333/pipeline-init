"""Load reviewed, rule-scoped path exceptions from TOML."""

import tomllib
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from pipeline_init.config.project import ConfigError
from pipeline_init.config.rulesets import glob_validation_reason
from pipeline_init.messages import msg

EXCEPTIONS_FILENAME = "pipeline-exceptions.toml"
_RULE_IDS = {"PI-N001", "PI-P001", "PI-C001", "PI-L001", "PI-K001"}
_FIELDS = {"path", "rule", "reason", "approver", "expires"}


@dataclass(frozen=True)
class PathException:
    """Record an exception's scope, review metadata, expiry and one-based index."""

    path: str
    rule: str
    reason: str
    approver: str
    expires: date | None
    index: int


def parse_exceptions(text: str, source: str = "<string>") -> tuple[PathException, ...]:
    """Parse exceptions, raising ConfigError with the source and invalid key."""
    try:
        data = tomllib.loads(text)
    # Deeply nested arrays exhaust the parser's recursion limit.
    except (tomllib.TOMLDecodeError, RecursionError) as error:
        raise ConfigError(source, "syntax", str(error)) from error
    for key in data:
        if key != "exception":
            raise ConfigError(source, key, msg("exceptions_config.unknown_key"))
    entries = data.get("exception", [])
    if not isinstance(entries, list) or not all(isinstance(item, dict) for item in entries):
        raise ConfigError(source, "exception", msg("exceptions_config.array_tables"))
    result = []
    for index, entry in enumerate(entries, start=1):
        location = f"exception[{index}]"
        for key in entry:
            if key not in _FIELDS:
                raise ConfigError(source, f"{location}.{key}", msg("exceptions_config.unknown_key"))
        strings: dict[str, str] = {}
        for key in ("path", "rule", "reason", "approver"):
            value = entry.get(key, "" if key in {"reason", "approver"} else None)
            if not isinstance(value, str):
                raise ConfigError(
                    source, f"{location}.{key}", msg("exceptions_config.expected_string")
                )
            strings[key] = value
        reason = glob_validation_reason(strings["path"])
        if reason is not None:
            raise ConfigError(
                source, f"{location}.path", msg("exceptions_config.invalid_reason", reason=reason)
            )
        if strings["rule"] not in _RULE_IDS:
            raise ConfigError(source, f"{location}.rule", msg("exceptions_config.unknown_rule"))
        expires = entry.get("expires")
        if "expires" in entry and type(expires) is not date:
            raise ConfigError(source, f"{location}.expires", msg("exceptions_config.local_date"))
        result.append(
            PathException(
                strings["path"],
                strings["rule"],
                strings["reason"],
                strings["approver"],
                expires,
                index,
            )
        )
    return tuple(result)


def load_exceptions(path: Path) -> tuple[PathException, ...]:
    """Load an optional exception file, normalizing read failures to ConfigError."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ()
    except (OSError, ValueError) as error:
        raise ConfigError(str(path), "file", str(error)) from error
    return parse_exceptions(text, str(path))
