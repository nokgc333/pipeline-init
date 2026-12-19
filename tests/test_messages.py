"""Specify the bilingual catalog, English string contract, and locale selection."""

import ast
import json
import sys
from importlib import import_module
from pathlib import Path
from string import Formatter
from types import ModuleType, SimpleNamespace
from typing import cast

import pytest


def _messages() -> ModuleType:
    return import_module("pipeline_init.messages")


def _fields(template: str) -> set[str]:
    return {name for _, name, _, _ in Formatter().parse(template) if name is not None}


def test_catalog_integrity() -> None:
    """Require complete Japanese translations with matching named placeholders."""
    catalog = _messages().CATALOG
    assert catalog
    for key, templates in catalog.items():
        assert set(templates) == {"en", "ja"}, key
        assert _fields(templates["en"]) == _fields(templates["ja"]), key
        assert all(field.isidentifier() for field in _fields(templates["en"])), key
        assert any(ord(char) > 127 for char in templates["ja"]), key


def test_messages_are_english_strings() -> None:
    """Preserve equality, hashing, formatting, and JSON for every catalog entry."""
    messages = _messages()
    for key, templates in messages.CATALOG.items():
        params = {field: "{filename}\n日本\ud800" for field in _fields(templates["en"])}
        text = messages.msg(key, **params)
        expected = templates["en"].format(**params)
        assert isinstance(text, messages.Msg)
        assert issubclass(type(text), str)
        assert text.key == key and dict(text.params) == params
        assert text == expected and hash(text) == hash(expected)
        assert {text: 1}[expected] == 1
        assert str(text) == expected and f"{text}" == expected
        wrapper = "value: {}"
        assert wrapper.format(text) == "value: " + expected
        assert json.dumps({"text": text}) == json.dumps({"text": expected})
        assert messages.render(text, "en") == expected
        assert messages.render(text, "ja") == templates["ja"].format(**params)


def test_parameters_are_converted_to_strings() -> None:
    """Convert values once without interpreting braces in parameter values."""
    messages = _messages()
    key = next(key for key, item in messages.CATALOG.items() if _fields(item["en"]))
    params = dict.fromkeys(_fields(messages.CATALOG[key]["en"]), 3)
    text = messages.msg(key, **params)
    assert dict(text.params) == dict.fromkeys(params, "3")
    assert str(text) == messages.CATALOG[key]["en"].format(**dict(text.params))


def test_render_fallbacks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Leave plain text, English requests, and unknown message keys untouched."""
    messages = _messages()
    assert messages.render("English {unbound}", "ja") == "English {unbound}"
    assert messages.render("", "ja") == ""
    text = messages.msg("doctor.no_problems")
    monkeypatch.delitem(messages.CATALOG, text.key)
    assert messages.render(text, "ja") == str(text)
    assert messages.render(text, "en") == str(text)


@pytest.mark.parametrize(
    ("environ", "expected"),
    [
        ({}, "en"),
        ({"PIPELINE_INIT_LANG": "ja"}, "ja"),
        ({"PIPELINE_INIT_LANG": "JA"}, "ja"),
        ({"PIPELINE_INIT_LANG": "ja_JP"}, "ja"),
        ({"PIPELINE_INIT_LANG": "ja-JP"}, "ja"),
        ({"PIPELINE_INIT_LANG": "ja_JP.UTF-8"}, "ja"),
        ({"PIPELINE_INIT_LANG": "en_US.UTF-8", "LANG": "ja_JP.UTF-8"}, "en"),
        ({"PIPELINE_INIT_LANG": "EN", "LC_ALL": "ja_JP"}, "en"),
        ({"PIPELINE_INIT_LANG": "ja", "LC_ALL": "C"}, "ja"),
        ({"PIPELINE_INIT_LANG": "fr", "LANG": "ja_JP"}, "en"),
        ({"PIPELINE_INIT_LANG": "jja", "LANG": "ja_JP"}, "en"),
        ({"PIPELINE_INIT_LANG": " ", "LANG": "ja_JP"}, "en"),
        ({"PIPELINE_INIT_LANG": "", "LANG": "ja_JP.UTF-8"}, "ja"),
        ({"LC_ALL": "en_US", "LC_MESSAGES": "ja_JP", "LANG": "ja_JP"}, "en"),
        ({"LC_ALL": "", "LC_MESSAGES": "ja_JP", "LANG": "en_US"}, "ja"),
        ({"LC_ALL": "", "LC_MESSAGES": "", "LANG": "ja_JP.eucJP"}, "ja"),
        ({"LC_MESSAGES": "C", "LANG": "ja_JP"}, "en"),
        ({"LANG": "C.UTF-8"}, "en"),
        ({"LANG": "POSIX"}, "en"),
        ({"LANG": "fr_FR.UTF-8"}, "en"),
        ({"LANG": ""}, "en"),
    ],
)
def test_resolve_language(environ: dict[str, str], expected: str) -> None:
    """Honor explicit selection and the first nonempty POSIX locale variable."""
    messages = _messages()
    before = environ.copy()
    assert messages.resolve_language(environ, platform="linux") == expected
    assert environ == before


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_non_windows_does_not_query_windows(platform: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Default to English without querying a Windows locale on other systems."""
    messages = _messages()

    def forbidden() -> None:
        pytest.fail("Windows locale queried on a non-Windows platform")

    monkeypatch.setattr(messages, "_windows_locale", forbidden)
    assert messages.resolve_language({}, platform=platform) == "en"


@pytest.mark.parametrize(
    ("mode", "locale_name", "expected"),
    [
        ("success", "ja-JP", "ja"),
        ("success", "en-US", "en"),
        ("success", "fr-FR", "en"),
        ("zero", "ja-JP", "en"),
        ("raise", "ja-JP", "en"),
        ("missing_api", "ja-JP", "en"),
        ("missing_kernel", "ja-JP", "en"),
        ("buffer_failure", "ja-JP", "en"),
        ("missing_windll", "ja-JP", "en"),
        ("missing_ctypes", "ja-JP", "en"),
    ],
)
def test_windows_locale(
    mode: str, locale_name: str, expected: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Use an injected Windows API on every host and survive each failure path."""
    import ctypes

    messages = _messages()

    def get_locale(buffer: object, size: int) -> int:
        if mode == "raise":
            raise OSError("locale unavailable")
        assert size > len(locale_name)
        cast(ctypes.Array[ctypes.c_wchar], buffer).value = locale_name
        return 0 if mode == "zero" else len(locale_name) + 1

    kernel = SimpleNamespace(GetUserDefaultLocaleName=get_locale)
    fake = SimpleNamespace(
        create_unicode_buffer=ctypes.create_unicode_buffer,
        windll=SimpleNamespace(kernel32=kernel),
    )

    def broken_buffer(size: int) -> None:
        raise OSError("buffer unavailable")

    if mode == "buffer_failure":
        fake.create_unicode_buffer = broken_buffer
    if mode == "missing_kernel":
        del fake.windll.kernel32
    if mode == "missing_api":
        del kernel.GetUserDefaultLocaleName
    if mode == "missing_windll":
        del fake.windll
    injected = None if mode == "missing_ctypes" else fake
    monkeypatch.setitem(sys.modules, "ctypes", injected)
    if hasattr(messages, "ctypes"):
        monkeypatch.setattr(messages, "ctypes", injected)
    assert messages.resolve_language({}, platform="win32") == expected
    locale = messages._windows_locale()
    assert locale == (locale_name if mode == "success" else None)


@pytest.mark.parametrize(
    ("environ", "expected"),
    [
        ({"PIPELINE_INIT_LANG": "fr"}, "en"),
        ({"PIPELINE_INIT_LANG": "en"}, "en"),
        ({"LANG": "C"}, "en"),
        ({"LC_MESSAGES": "ja_JP"}, "ja"),
    ],
)
def test_windows_environment_wins(
    environ: dict[str, str], expected: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Never consult Windows when a nonempty environment choice already decides."""
    messages = _messages()

    def forbidden() -> None:
        pytest.fail("Windows locale queried despite an environment choice")

    monkeypatch.setattr(messages, "_windows_locale", forbidden)
    assert messages.resolve_language(environ, platform="win32") == expected


def test_catalog_keys_match_source_calls() -> None:
    """Reject misspelled message calls and unused catalog entries using the source AST."""
    messages = _messages()
    root = Path(__file__).resolve().parents[1] / "src" / "pipeline_init"
    used: set[str] = set()
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            function = node.func
            if not (
                (isinstance(function, ast.Name) and function.id == "msg")
                or (isinstance(function, ast.Attribute) and function.attr == "msg")
            ):
                continue
            assert node.args and isinstance(node.args[0], ast.Constant), str(path)
            key = node.args[0].value
            assert isinstance(key, str) and key in messages.CATALOG, (path, node.lineno, key)
            used.add(key)
    assert used == set(messages.CATALOG)


def test_messages_imports_no_package_modules() -> None:
    """Keep the localization core independent of the rest of the package."""
    path = Path(__file__).resolve().parents[1] / "src" / "pipeline_init" / "messages.py"
    assert path.is_file(), "missing localization core: messages.py"
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            assert all(alias.name.split(".")[0] != "pipeline_init" for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0
            assert (node.module or "").split(".")[0] != "pipeline_init"


def test_empty_windows_environment_uses_user_locale(monkeypatch: pytest.MonkeyPatch) -> None:
    """Treat empty locale variables as absent before consulting the user locale."""
    messages = _messages()
    monkeypatch.setattr(messages, "_windows_locale", lambda: "ja-JP")
    environ = dict.fromkeys(("PIPELINE_INIT_LANG", "LC_ALL", "LC_MESSAGES", "LANG"), "")
    assert messages.resolve_language(environ, platform="win32") == "ja"
