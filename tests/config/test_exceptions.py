"""Specify exception TOML validation and source-aware loading errors."""

import json
from dataclasses import FrozenInstanceError
from datetime import date
from importlib import import_module
from pathlib import Path

import pytest

from pipeline_init.config.project import ConfigError

VALID = """[[exception]]
path = "assets/vendor/**"
rule = "PI-N001"
reason = "Marketplace asset"
approver = "TA name"
"""


@pytest.mark.parametrize("rule", ["PI-N001", "PI-P001", "PI-C001", "PI-L001", "PI-K001"])
def test_valid_exception(rule: str, tmp_path: Path) -> None:
    """Load immutable records with local dates and stable, one-based entry indices."""
    module = import_module("pipeline_init.config.exceptions")
    text = VALID.replace("PI-N001", rule) + "expires = 2027-03-31\n"
    path = tmp_path / "pipeline-exceptions.toml"
    path.write_text(text + VALID, encoding="utf-8")
    first, second = module.load_exceptions(path)
    assert isinstance(first, module.PathException)
    assert (first.path, first.rule, first.reason, first.approver) == (
        "assets/vendor/**",
        rule,
        "Marketplace asset",
        "TA name",
    )
    assert (first.expires, first.index, second.expires, second.index) == (
        date(2027, 3, 31),
        1,
        None,
        2,
    )
    with pytest.raises(FrozenInstanceError):
        first.reason = "changed"


@pytest.mark.parametrize("text", [None, "", "exception = []"])
def test_no_exceptions(text: str | None, tmp_path: Path) -> None:
    """Treat a missing file and empty documents or arrays as no exceptions."""
    module = import_module("pipeline_init.config.exceptions")
    path = tmp_path / "pipeline-exceptions.toml"
    if text is not None:
        path.write_text(text, encoding="utf-8")
    assert not module.load_exceptions(path)


@pytest.mark.parametrize("field", ["reason", "approver"])
@pytest.mark.parametrize("value", [None, '""', '"   "'])
def test_incomplete_is_loadable(field: str, value: str | None) -> None:
    """Leave missing and blank review metadata to application-layer diagnostics."""
    module = import_module("pipeline_init.config.exceptions")
    original = f'{field} = "{"Marketplace asset" if field == "reason" else "TA name"}"'
    text = VALID.replace(original, "" if value is None else f"{field} = {value}")
    item = module.parse_exceptions(text)[0]
    assert not getattr(item, field).strip()


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("[[exception]", "syntax"),
        (VALID + "\x00", "syntax"),
        *[(f"exception = {value}", "exception") for value in ('"x"', "1", "{}", "[1]")],
        ("[exception]\npath = 'a'", "exception"),
        ("unknown = true\n" + VALID, "unknown"),
        (VALID + "unknown = true", "unknown"),
        (VALID.replace('path = "assets/vendor/**"', ""), "path"),
        (VALID.replace('rule = "PI-N001"', ""), "rule"),
        *[
            (VALID.replace('path = "assets/vendor/**"', f"path = {json.dumps(value)}"), "path")
            for value in ("", "/a", "a\\b", "a//b", "a/", "./a", "a/../b", "a**/b")
        ],
        *[
            (VALID.replace('rule = "PI-N001"', f"rule = {json.dumps(value)}"), "rule")
            for value in ("", "PI-X001", "PI-X002", "PI-N002", "pi-n001", "PI-N001,PI-P001")
        ],
        *[
            (VALID.replace(f'{field} = "{value}"', f"{field} = {bad}"), field)
            for field, value in (
                ("path", "assets/vendor/**"),
                ("rule", "PI-N001"),
                ("reason", "Marketplace asset"),
                ("approver", "TA name"),
            )
            for bad in ("1", "false", "[]", "{}")
        ],
        *[
            (VALID + f"expires = {value}", "expires")
            for value in (
                '"2027-03-31"',
                "2027-03-31T00:00:00",
                "2027-03-31T00:00:00Z",
                "00:00:00",
                "1",
                "false",
                "[]",
                "{}",
            )
        ],
    ],
)
def test_invalid_exception(text: str, key: str) -> None:
    """Reject malformed structure, unsafe globs, unsupported rules and invalid field types."""
    module = import_module("pipeline_init.config.exceptions")
    with pytest.raises(ConfigError) as caught:
        module.parse_exceptions(text, source="review.toml")
    assert caught.value.source == "review.toml"
    assert key in caught.value.location
    assert caught.value.reason


@pytest.mark.parametrize("problem", ["utf8", "directory", "permission", "nul-path"])
def test_unreadable_file(problem: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Normalize filesystem failures without relying on platform permission bits."""
    module = import_module("pipeline_init.config.exceptions")
    path = tmp_path / "pipeline-exceptions.toml"
    if problem == "directory":
        path.mkdir()
    elif problem == "nul-path":
        path = tmp_path / "bad\x00.toml"
    else:
        path.write_bytes(b"\xff" if problem == "utf8" else VALID.encode())
    if problem == "permission":

        def denied(*args: object, **kwargs: object) -> str:
            raise PermissionError("denied")

        monkeypatch.setattr(Path, "read_text", denied)
    with pytest.raises(ConfigError) as caught:
        module.load_exceptions(path)
    assert (caught.value.source, caught.value.location) == (str(path), "file")
    assert caught.value.reason


def test_deeply_nested_toml_raises_a_config_error() -> None:
    from pipeline_init.config.exceptions import parse_exceptions
    from pipeline_init.config.project import ConfigError

    with pytest.raises(ConfigError):
        parse_exceptions("a = " + "[" * 100_000)
