"""Specify adapter discovery, contracts, and portable output planning."""

import importlib
import importlib.metadata
import sys
import tempfile
from collections.abc import Iterator, Mapping
from dataclasses import FrozenInstanceError
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from pipeline_init.config.tokens import unsafe_path_reason

DUMMY_SOURCE = """from pipeline_init.registry import OutputFile

class DummyAdapter:
    name = "dummy"

    def default_folders(self):
        return ("work", "work/scenes")

    def output_files(self, context):
        content = (
            f"{context.project_name}|{context.ruleset_name}|{context.ruleset_version}\\n"
            "portable café\\n"
        )
        return (OutputFile("settings/dummy.txt", content),)

    def rule_defaults(self):
        return {"prefixes": {"mesh": "SM_"}}


def factory():
    return DummyAdapter()
"""


class AdapterDistribution:
    """Install real metadata and a module under an isolated import directory."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def install(
        self, source: str = DUMMY_SOURCE, entries: str = "dummy = dummy_adapter:factory\n"
    ) -> None:
        """Replace this distribution's module and entry-point declarations."""
        self.root.mkdir(exist_ok=True)
        (self.root / "dummy_adapter.py").write_text(source, encoding="utf-8")
        metadata = self.root / "dummy_adapter-1.0.dist-info"
        metadata.mkdir(exist_ok=True)
        (metadata / "METADATA").write_text(
            "Metadata-Version: 2.1\nName: dummy-adapter\nVersion: 1.0\n", encoding="utf-8"
        )
        (metadata / "entry_points.txt").write_text(
            "[pipeline_init.adapters]\n" + entries, encoding="utf-8"
        )
        importlib.invalidate_caches()


def registry_module() -> ModuleType:
    """Import the feature at execution time so missing code does not stop collection."""
    return importlib.import_module("pipeline_init.registry")


def adapter_error() -> type[Exception]:
    """Return the specified application error without a collection-time import."""
    error: type[Exception] = importlib.import_module("pipeline_init.errors").AdapterError
    return error


@pytest.fixture
def installed_adapter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[AdapterDistribution]:
    """Expose installed-looking entry points and restore all import state afterward."""
    original_modules = dict(sys.modules)
    distribution = AdapterDistribution(tmp_path / "distribution")
    distribution.install()
    with monkeypatch.context() as patch:
        patch.syspath_prepend(str(distribution.root))
        patch.setattr(sys, "dont_write_bytecode", True)
        patch.delitem(sys.modules, "dummy_adapter", raising=False)
        try:
            yield distribution
        finally:
            for name, module in tuple(sys.modules.items()):
                filename = getattr(module, "__file__", None)
                if name == "dummy_adapter" or (
                    filename is not None and Path(filename).is_relative_to(distribution.root)
                ):
                    if name in original_modules:
                        sys.modules[name] = original_modules[name]
                    else:
                        sys.modules.pop(name, None)
    importlib.invalidate_caches()


@pytest.fixture
def builtin_adapter(
    installed_adapter: AdapterDistribution, monkeypatch: pytest.MonkeyPatch
) -> AdapterDistribution:
    """Resolve the same dummy from a string without any entry-point registration."""
    installed_adapter.install(entries="")
    monkeypatch.setattr(registry_module(), "BUILTIN_ADAPTERS", {"dummy": "dummy_adapter:factory"})
    return installed_adapter


class PlannedAdapter:
    """Supply deliberately configurable values to exercise runtime validation."""

    name = "dummy"

    def __init__(
        self,
        folders: tuple[object, ...] = (),
        files: tuple[object, ...] = (),
        defaults: object = None,
    ) -> None:
        self.folders = folders
        self.files = files
        self.defaults = {} if defaults is None else defaults

    def default_folders(self) -> tuple[object, ...]:
        """Return the folders supplied by the test."""
        return self.folders

    def output_files(self, context: object) -> tuple[object, ...]:
        """Return the files supplied by the test."""
        return self.files

    def rule_defaults(self) -> object:
        """Return a mapping or an intentionally malformed default value."""
        return self.defaults


def test_distribution_fixture_uses_real_metadata(installed_adapter: AdapterDistribution) -> None:
    """Ensure discovery exercises importlib metadata rather than a mocked entry point."""
    entries = importlib.metadata.entry_points(group="pipeline_init.adapters")
    entry = next(entry for entry in entries if entry.name == "dummy")
    assert entry.value == "dummy_adapter:factory"
    assert entry.dist is not None
    assert entry.dist.metadata["Name"] == "dummy-adapter"
    assert "dummy_adapter" not in sys.modules


def test_names_sorted_unique_valid_and_lazy(
    installed_adapter: AdapterDistribution, monkeypatch: pytest.MonkeyPatch
) -> None:
    """List both sources without importing even a module with an import side effect."""
    registry = registry_module()
    marker = installed_adapter.root / "imported"
    source = f"from pathlib import Path\nPath({str(marker)!r}).write_text('loaded')\n"
    installed_adapter.install(
        source,
        "zulu = dummy_adapter:factory\n"
        "dummy = dummy_adapter:factory\n"
        "dummy = dummy_adapter:factory\n"
        "Upper = dummy_adapter:factory\n"
        "1bad = dummy_adapter:factory\n"
        "bad.name = dummy_adapter:factory\n" + "a" * 33 + " = dummy_adapter:factory\n",
    )
    monkeypatch.setattr(
        registry,
        "BUILTIN_ADAPTERS",
        {"alpha": "missing:factory", "dummy": "missing:factory", "BAD": "missing:factory"},
    )
    assert registry.ADAPTER_GROUP == "pipeline_init.adapters"
    assert registry.adapter_names() == ("alpha", "dummy", "zulu")
    assert not marker.exists()
    assert "dummy_adapter" not in sys.modules


@pytest.mark.parametrize("factory", ["factory", "DummyAdapter"])
def test_load_entry_point(installed_adapter: AdapterDistribution, factory: str) -> None:
    """Load both function and class factories through actual installed metadata."""
    installed_adapter.install(entries=f"dummy = dummy_adapter:{factory}\n")
    registry = registry_module()
    adapter = registry.load_adapter("dummy")
    assert adapter.name == "dummy"
    assert adapter.default_folders() == ("work", "work/scenes")
    assert isinstance(adapter.rule_defaults(), Mapping)
    context = registry.AdapterContext("sample", "generic", "1.0.0")
    plan = registry.plan_outputs(adapter, context)
    assert plan.folders == ("work", "work/scenes")
    assert plan.files == (
        registry.OutputFile("settings/dummy.txt", "sample|generic|1.0.0\nportable café\n"),
    )


def test_load_builtin(builtin_adapter: AdapterDistribution) -> None:
    """Load a built-in without requiring an installed entry point."""
    registry = registry_module()
    assert registry.adapter_names() == ("dummy",)
    assert registry.load_adapter("dummy").name == "dummy"


def test_name_validation_boundaries(monkeypatch: pytest.MonkeyPatch) -> None:
    """Accept the full name grammar and silently discard invalid built-in names."""
    registry = registry_module()
    valid = ("a", "a-b", "a_b", "a0", "a" * 32)
    invalid = ("", "_a", "-a", "a/b", "a b", "a\n", "a" * 33)
    monkeypatch.setattr(
        registry, "BUILTIN_ADAPTERS", dict.fromkeys((*valid, *invalid), "missing:factory")
    )
    monkeypatch.setattr(importlib.metadata, "entry_points", lambda **kwargs: ())
    assert registry.adapter_names() == tuple(sorted(valid))


def test_unknown_name_lists_available(installed_adapter: AdapterDistribution) -> None:
    """Explain an unavailable requested adapter and list discoverable names."""
    registry = registry_module()
    with pytest.raises(adapter_error()) as error:
        registry.load_adapter("absent")
    assert "absent" in str(error.value)
    assert "dummy" in str(error.value)


@pytest.mark.parametrize("builtin", [False, True])
def test_duplicate_registration(
    installed_adapter: AdapterDistribution, monkeypatch: pytest.MonkeyPatch, builtin: bool
) -> None:
    """Refuse duplicate factories even when the values would load the same class."""
    registry = registry_module()
    if builtin:
        monkeypatch.setattr(registry, "BUILTIN_ADAPTERS", {"dummy": "dummy_adapter:factory"})
    else:
        installed_adapter.install(entries="dummy = missing:a\ndummy = missing:b\n")
    with pytest.raises(adapter_error(), match="registered more than once"):
        registry.load_adapter("dummy")


@pytest.mark.parametrize(
    ("source", "entry", "reason"),
    [
        (DUMMY_SOURCE, "dummy = missing_adapter_module:factory\n", "ModuleNotFoundError"),
        (
            "raise ImportError('import failed')\n",
            "dummy = dummy_adapter:factory\n",
            "ImportError: import failed",
        ),
        (
            "def factory():\n    raise RuntimeError('factory failed')\n",
            "dummy = dummy_adapter:factory\n",
            "RuntimeError: factory failed",
        ),
        (DUMMY_SOURCE, "dummy = dummy_adapter:absent\n", "AttributeError"),
    ],
)
def test_loading_errors_have_safe_reasons(
    installed_adapter: AdapterDistribution, source: str, entry: str, reason: str
) -> None:
    """Wrap import and construction errors with their type and message."""
    installed_adapter.install(source, entry)
    registry = registry_module()
    with pytest.raises(adapter_error()) as error:
        registry.load_adapter("dummy")
    assert reason in str(error.value)
    assert "dummy" in str(error.value)
    assert "Traceback" not in str(error.value)


@pytest.mark.parametrize("exception", ["KeyboardInterrupt"])
def test_loading_does_not_wrap_process_control(
    installed_adapter: AdapterDistribution, exception: str
) -> None:
    """Allow process-control exceptions to propagate from adapter factories."""
    installed_adapter.install(f"def factory():\n    raise {exception}\n")
    registry = registry_module()
    expected = KeyboardInterrupt if exception == "KeyboardInterrupt" else SystemExit
    with pytest.raises(expected):
        registry.load_adapter("dummy")


@pytest.mark.parametrize(
    "change",
    [
        'DummyAdapter.name = "other"',
        "DummyAdapter.name = 123",
        "del DummyAdapter.name",
        "del DummyAdapter.default_folders",
        "DummyAdapter.output_files = None",
        "del DummyAdapter.rule_defaults",
    ],
)
def test_load_rejects_invalid_contract(installed_adapter: AdapterDistribution, change: str) -> None:
    """Reject wrong names and missing or noncallable contract methods."""
    installed_adapter.install(DUMMY_SOURCE + "\n" + change + "\n")
    registry = registry_module()
    with pytest.raises(adapter_error(), match="dummy"):
        registry.load_adapter("dummy")


INVALID_PATHS: tuple[object, ...] = (
    "CON",
    "nested/aux.txt",
    "trailing.",
    "trailing ",
    *(f"bad{char}name" for char in '<>"|?*'),
    "é" * 128,
    "😀" * 64,
    "/absolute",
    "../outside",
    "nested/../outside",
    "nested\\file",
    "C:/file",
    "",
    ".",
    "nested/./file",
    "nested//file",
    "nested/",
    "nul\0file",
    "line\nfile",
    "tab\tfile",
    "delete\x7ffile",
    "a" * 201,
    "a" * 10_000,
    123,
)


@pytest.mark.parametrize(
    "path", INVALID_PATHS, ids=[f"invalid-path-{index}" for index in range(len(INVALID_PATHS))]
)
@pytest.mark.parametrize("kind", ["folder", "file"])
def test_plan_rejects_invalid_paths(path: object, kind: str) -> None:
    """Reject unsafe paths in both folder and file outputs before writing."""
    registry = registry_module()
    adapter = PlannedAdapter(
        folders=(path,) if kind == "folder" else (),
        files=(registry.OutputFile(path, "text"),) if kind == "file" else (),
    )
    with pytest.raises(adapter_error()) as error:
        registry.plan_outputs(adapter, registry.AdapterContext("sample", "generic", "1.0.0"))
    message = str(error.value)
    assert "dummy" in message
    assert (repr(path) if len(repr(path)) < 40 else repr(path)[:8]) in message
    assert len(message) < 600


@pytest.mark.parametrize("kind", ["folder", "file"])
def test_plan_rejects_duplicates(kind: str) -> None:
    """Reject duplicate folder paths and duplicate file paths within one adapter."""
    registry = registry_module()
    output = registry.OutputFile("same", "text")
    adapter = PlannedAdapter(
        folders=("same", "same") if kind == "folder" else (),
        files=(output, output) if kind == "file" else (),
    )
    with pytest.raises(adapter_error(), match="dummy"):
        registry.plan_outputs(adapter, registry.AdapterContext("sample", "generic", "1.0.0"))


@pytest.mark.parametrize("defaults", [[], "invalid", 123])
def test_plan_rejects_non_mapping_defaults(defaults: object) -> None:
    """Validate rule defaults even though init does not yet apply them."""
    registry = registry_module()
    with pytest.raises(adapter_error(), match="dummy"):
        registry.plan_outputs(
            PlannedAdapter(defaults=defaults), registry.AdapterContext("sample", "generic", "1.0.0")
        )


@pytest.mark.parametrize("content", [None, b"bytes", 123])
def test_plan_rejects_non_string_content(content: object) -> None:
    """Refuse file payloads that are not text."""
    registry = registry_module()
    with pytest.raises(adapter_error(), match="dummy"):
        registry.plan_outputs(
            PlannedAdapter(files=(registry.OutputFile("file.txt", content),)),
            registry.AdapterContext("sample", "generic", "1.0.0"),
        )


@pytest.mark.parametrize("method", ["default_folders", "output_files", "rule_defaults"])
def test_plan_wraps_adapter_exceptions(method: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Convert errors raised while planning into the adapter error boundary."""
    registry = registry_module()
    adapter = PlannedAdapter()

    def fail(*args: object) -> object:
        raise RuntimeError("planning failed")

    monkeypatch.setattr(adapter, method, fail)
    with pytest.raises(adapter_error(), match="RuntimeError: planning failed"):
        registry.plan_outputs(adapter, registry.AdapterContext("sample", "generic", "1.0.0"))


def test_contract_values_are_frozen() -> None:
    """Keep portable context, emitted files, and plans immutable."""
    registry = registry_module()
    context = registry.AdapterContext("sample", "generic", "1.0.0")
    output = registry.OutputFile("file.txt", "text")
    plan = registry.AdapterPlan(("folder",), (output,))
    for value, field in ((context, "project_name"), (output, "path"), (plan, "folders")):
        with pytest.raises(FrozenInstanceError):
            setattr(value, field, "changed")


@given(st.text(max_size=220))
def test_accepted_paths_remain_under_project(path: str) -> None:
    """Any accepted relative path stays under an arbitrary absolute project root."""
    registry = registry_module()
    adapter = PlannedAdapter(folders=(path,), files=())
    try:
        plan = registry.plan_outputs(adapter, registry.AdapterContext("sample", "generic", "1.0.0"))
    except adapter_error():
        return
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory).resolve() / "project"
        for folder in plan.folders:
            assert (root / folder).resolve().is_relative_to(root)


@given(
    st.lists(
        st.from_regex(r"[a-z][a-z0-9_-]{0,8}", fullmatch=True).filter(
            lambda part: unsafe_path_reason(part) is None
        ),
        min_size=1,
        max_size=4,
    )
)
def test_valid_portable_paths_are_preserved(parts: list[str]) -> None:
    """Accept nested portable paths rather than satisfying safety by rejecting everything."""
    registry = registry_module()
    path = "/".join(parts)
    plan: Any = registry.plan_outputs(
        PlannedAdapter(files=(registry.OutputFile(path, "text"),)),
        registry.AdapterContext("sample", "generic", "1.0.0"),
    )
    assert plan.files == (registry.OutputFile(path, "text"),)


@pytest.mark.parametrize("method", ["default_folders", "output_files"])
def test_plan_rejects_non_tuple_outputs(method: str, monkeypatch: pytest.MonkeyPatch) -> None:
    registry = registry_module()
    adapter = PlannedAdapter()
    monkeypatch.setattr(adapter, method, lambda *args: [])
    with pytest.raises(adapter_error(), match="expected tuples"):
        registry.plan_outputs(adapter, registry.AdapterContext("sample", "generic", "1.0.0"))


def test_plan_rejects_non_output_file() -> None:
    registry = registry_module()
    with pytest.raises(adapter_error(), match="expected OutputFile"):
        registry.plan_outputs(
            PlannedAdapter(files=("file.txt",)),
            registry.AdapterContext("sample", "generic", "1.0.0"),
        )


def test_plan_accepts_maximum_path_length() -> None:
    registry = registry_module()
    path = "a" * 200
    plan = registry.plan_outputs(
        PlannedAdapter(folders=(path,)), registry.AdapterContext("sample", "generic", "1.0.0")
    )
    assert plan.folders == (path,)


@pytest.mark.parametrize("stage", ["import", "factory"])
@pytest.mark.parametrize("exception", ["SystemExit(0)", "GeneratorExit()", "BaseException('stop')"])
def test_load_wraps_base_exceptions(
    installed_adapter: AdapterDistribution, stage: str, exception: str
) -> None:
    source = (
        f"raise {exception}\n" if stage == "import" else f"def factory():\n    raise {exception}\n"
    )
    installed_adapter.install(source)
    with pytest.raises(adapter_error()) as error:
        registry_module().load_adapter("dummy")
    assert type(error.value.__cause__).__name__ == exception.split("(")[0]


@pytest.mark.parametrize("method", ["default_folders", "output_files", "rule_defaults"])
@pytest.mark.parametrize("exception", [SystemExit, GeneratorExit, BaseException, KeyboardInterrupt])
def test_plan_base_exception_boundary(
    monkeypatch: pytest.MonkeyPatch, method: str, exception: type[BaseException]
) -> None:
    adapter = PlannedAdapter()

    def fail(*args: object) -> object:
        raise exception("stop")

    monkeypatch.setattr(adapter, method, fail)
    registry = registry_module()
    expected = KeyboardInterrupt if exception is KeyboardInterrupt else adapter_error()
    with pytest.raises(expected):
        registry.plan_outputs(adapter, registry.AdapterContext("sample", "generic", "1.0.0"))


@pytest.mark.parametrize("kind", ["folder", "file", "content"])
def test_plan_rejects_non_utf8(kind: str) -> None:
    registry = registry_module()
    adapter = PlannedAdapter(
        folders=("bad\ud800",) if kind == "folder" else (),
        files=(registry.OutputFile("bad\ud800" if kind == "file" else "ok.txt", "\ud800"),)
        if kind != "folder"
        else (),
    )
    with pytest.raises(adapter_error(), match="UnicodeEncodeError"):
        registry.plan_outputs(adapter, registry.AdapterContext("sample", "generic", "1.0.0"))


@pytest.mark.parametrize("content", ["plain\ud800", '{"name": "bad\udcff"}'])
def test_plan_rejects_surrogates_in_text_and_json(content: str) -> None:
    registry = registry_module()
    adapter = PlannedAdapter(files=(registry.OutputFile("settings.json", content),))
    with pytest.raises(adapter_error(), match="UnicodeEncodeError"):
        registry.plan_outputs(adapter, registry.AdapterContext("sample", "generic", "1.0.0"))
