import importlib
import importlib.metadata
import re
from collections.abc import Mapping
from dataclasses import dataclass
from reprlib import repr as short_repr
from typing import Protocol, cast

from pipeline_init.config.tokens import unsafe_path_reason
from pipeline_init.errors import AdapterError
from pipeline_init.messages import msg

ADAPTER_GROUP = "pipeline_init.adapters"
BUILTIN_ADAPTERS: Mapping[str, str] = {
    "blender": "pipeline_init.adapters.blender:factory",
    "houdini": "pipeline_init.adapters.houdini:factory",
    "unreal": "pipeline_init.adapters.unreal:factory",
}
_NAME = re.compile(r"[a-z][a-z0-9_-]{0,31}")


@dataclass(frozen=True)
class OutputFile:
    path: str
    content: str


@dataclass(frozen=True)
class AdapterContext:
    project_name: str
    ruleset_name: str
    ruleset_version: str


@dataclass(frozen=True)
class AdapterPlan:
    folders: tuple[str, ...]
    files: tuple[OutputFile, ...]


class Adapter(Protocol):
    name: str

    def default_folders(self) -> tuple[str, ...]: ...

    def output_files(self, context: AdapterContext) -> tuple[OutputFile, ...]: ...

    def rule_defaults(self) -> Mapping[str, object]: ...


def adapter_names() -> tuple[str, ...]:
    names = [*BUILTIN_ADAPTERS]
    names.extend(entry.name for entry in importlib.metadata.entry_points(group=ADAPTER_GROUP))
    return tuple(sorted({name for name in names if _NAME.fullmatch(name)}))


def load_adapter(name: str) -> Adapter:
    entries = [
        entry
        for entry in importlib.metadata.entry_points(group=ADAPTER_GROUP)
        if entry.name == name
    ]
    count = len(entries) + (name in BUILTIN_ADAPTERS)
    if not _NAME.fullmatch(name) or count == 0:
        raise AdapterError(
            name, "adapter", msg("registry.unknown_adapter", value=", ".join(adapter_names()))
        )
    if count > 1:
        raise AdapterError(name, "adapter", msg("registry.registered_twice"))
    try:
        if entries:
            factory = entries[0].load()
        else:
            module, attribute = BUILTIN_ADAPTERS[name].split(":")
            factory = getattr(importlib.import_module(module), attribute)
        adapter = factory()
        if (
            not isinstance(getattr(adapter, "name", None), str)
            or adapter.name != name
            or not all(
                callable(getattr(adapter, method, None))
                for method in ("default_folders", "output_files", "rule_defaults")
            )
        ):
            raise AdapterError(name, "adapter", msg("registry.adapter_contract"))
        return cast(Adapter, adapter)
    except AdapterError:
        raise
    except KeyboardInterrupt:
        raise
    except BaseException as error:
        raise AdapterError(
            name,
            "adapter",
            msg("registry.adapter_exception", exception_type=type(error).__name__, detail=error),
        ) from error


def _validate_path(name: str, value: object, seen: set[str]) -> None:
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 200
        or any(char in value for char in "\\:")
        or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in value)
        or any(part in {"", ".", ".."} for part in value.split("/"))
        or unsafe_path_reason(value) is not None
        or value in seen
    ):
        raise AdapterError(name, "path", msg("registry.invalid_path", value=short_repr(value)))
    seen.add(value)


def plan_outputs(adapter: Adapter, context: AdapterContext) -> AdapterPlan:
    try:
        folders = adapter.default_folders()
        files = adapter.output_files(context)
        defaults = adapter.rule_defaults()
        if not isinstance(folders, tuple) or not isinstance(files, tuple):
            raise AdapterError(adapter.name, "outputs", msg("registry.output_tuples"))
        if not isinstance(defaults, Mapping):
            raise AdapterError(
                adapter.name, "rule_defaults", msg("registry.mapping", value=short_repr(defaults))
            )
        seen: set[str] = set()
        for folder in folders:
            _validate_path(adapter.name, folder, seen)
        seen = set()
        for file in files:
            if not isinstance(file, OutputFile):
                raise AdapterError(
                    adapter.name,
                    "output_files",
                    msg("registry.output_file", value=short_repr(file)),
                )
            _validate_path(adapter.name, file.path, seen)
            if not isinstance(file.content, str):
                raise AdapterError(
                    adapter.name,
                    file.path,
                    msg("registry.str_content", value=short_repr(file.content)),
                )
            file.content.encode("utf-8")
        return AdapterPlan(folders, files)
    except AdapterError:
        raise
    except KeyboardInterrupt:
        raise
    except BaseException as error:
        raise AdapterError(
            adapter.name,
            "outputs",
            msg("registry.adapter_exception", exception_type=type(error).__name__, detail=error),
        ) from error
