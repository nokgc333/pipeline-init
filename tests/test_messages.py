"""Specify the bilingual catalog, English string contract, and locale selection."""

import ast
import json
import sys
from importlib import import_module
from pathlib import Path
from string import Formatter
from types import ModuleType, SimpleNamespace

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
        assert templates["ja"]
        if key != "check.join":
            assert any(ord(char) > 127 for char in templates["ja"]), key
        assert "ディレクトリ" not in templates["ja"], key
        assert "規則セット" not in templates["ja"], key
        assert "セマンティックバージョン" not in templates["ja"], key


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
    ("mode", "langid", "expected"),
    [
        ("success", 0x0411, "ja"),
        ("success", 0x0811, "ja"),
        ("success", 0x0409, "en"),
        ("success", 0x0410, "en"),
        ("zero", 0x0411, "en"),
        ("raise", 0x0411, "en"),
        ("missing_api", 0x0411, "en"),
        ("missing_kernel", 0x0411, "en"),
        ("missing_windll", 0x0411, "en"),
        ("missing_ctypes", 0x0411, "en"),
    ],
)
def test_windows_locale(
    mode: str, langid: int, expected: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Select the display language independently of regional formatting on every host."""
    messages = _messages()

    def get_language() -> int:
        if mode == "raise":
            raise OSError("language unavailable")
        return 0 if mode == "zero" else langid

    def forbidden(*args: object) -> None:
        pytest.fail("regional locale API must not be queried")

    kernel = SimpleNamespace(
        GetUserDefaultUILanguage=get_language, GetUserDefaultLocaleName=forbidden
    )
    fake = SimpleNamespace(windll=SimpleNamespace(kernel32=kernel))
    if mode == "missing_kernel":
        del fake.windll.kernel32
    if mode == "missing_api":
        del kernel.GetUserDefaultUILanguage
    if mode == "missing_windll":
        del fake.windll
    monkeypatch.setitem(sys.modules, "ctypes", None if mode == "missing_ctypes" else fake)
    assert messages.resolve_language({}, platform="win32") == expected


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
            provided = {keyword.arg for keyword in node.keywords}
            assert _fields(messages.CATALOG[key]["en"]) <= provided, (path, node.lineno, key)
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
    monkeypatch.setattr(messages, "_windows_locale", lambda: 0x0411)
    environ = dict.fromkeys(("PIPELINE_INIT_LANG", "LC_ALL", "LC_MESSAGES", "LANG"), "")
    assert messages.resolve_language(environ, platform="win32") == "ja"


@pytest.mark.parametrize("variable", ["PIPELINE_INIT_LANG", "LC_ALL", "LC_MESSAGES", "LANG"])
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (value, "ja")
        for value in (
            "ja",
            "ja_JP",
            "ja_JP.UTF-8",
            "ja_JP.eucJP",
            "ja-JP",
            "ja@x",
            "japanese",
            "JAPANESE.UTF-8@x",
            "JA-jp@x",
        )
    ]
    + [(value, "en") for value in ("jav_ID", "jam_JM", "jaa", "en_US", "C")],
)
def test_all_locale_variables_share_language_parsing(
    variable: str, value: str, expected: str
) -> None:
    assert _messages().resolve_language({variable: value}, platform="linux") == expected


def test_language_variable_is_ignored() -> None:
    assert _messages().resolve_language({"LANGUAGE": "ja"}, platform="linux") == "en"


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("check.join", "left; right"),
        ("cli.add_missing", "--add-missing では --name と --dcc を併用不可"),
        ("bump.exists", "同名のパスが既に存在"),
        ("init.exists", "同名のパスが既に存在。書き込みなし"),
        ("init.not_directory", "フォルダではない"),
        ("doctor.not_directory", "既存のパスがフォルダ以外"),
    ],
)
def test_japanese_wording(key: str, expected: str) -> None:
    messages = _messages()
    assert messages.render(messages.msg(key, left="left", right="right"), "ja") == expected
    assert messages.CATALOG["init.exists"]["ja"] != messages.CATALOG["init.file_conflict"]["ja"]
