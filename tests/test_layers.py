"""Check source imports statically, including imports inside functions."""

import ast
import sys
from importlib.util import resolve_name
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "src"
CORE = {"config", "frozen", "errors", "rollback", "schemas", "output", "messages"}
APPLICATION = {
    "init",
    "api",
    "check",
    "report",
    "scan",
    "exceptions",
    "baseline",
    "bump",
    "registry",
    "doctor",
    "schema_export",
}
ENTRY = {"cli", "__main__"}
FORBIDDEN = {"hou", "bpy", "unreal", "maya", "pymel", "pxr", "git", "pygit2", "P4"}
# Reserved for the beta adapters; it has its own rule below.
RESERVED = {"adapters"}
SUBMODULES = {
    path.stem if path.is_file() else path.name
    for path in (ROOT / "pipeline_init").iterdir()
    if (path.suffix == ".py" and path.stem != "__init__") or (path / "__init__.py").is_file()
}


def _layer(module: str) -> str:
    if module == "pipeline_init.__version__":
        return "core"
    parts = module.split(".")
    name = parts[1] if len(parts) > 1 else ""
    if name in CORE:
        return "core"
    if name in APPLICATION:
        return "application"
    # A name that is not a submodule, as in "from pipeline_init import Project",
    # is an attribute of the package __init__, which belongs to the entry layer.
    if name in ENTRY or module == "pipeline_init" or name not in SUBMODULES | RESERVED:
        return "entry"
    return "other"


def _violations(source: str, path: Path) -> list[str]:
    parts = path.with_suffix("").parts
    package_init = parts[-1] == "__init__"
    module = ".".join(parts[:-1] if package_init else parts)
    package = module if package_init else module.rpartition(".")[0]
    violations: list[str] = []
    for node in ast.walk(ast.parse(source)):
        targets: list[str] = []
        if isinstance(node, ast.Import):
            targets = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                base = resolve_name("." * node.level + base, package)
            targets = [
                base if alias.name == "*" else f"{base}.{alias.name}" for alias in node.names
            ]
        else:
            continue
        rules: set[str] = set()
        for target in targets:
            if target.split(".")[0] in FORBIDDEN:
                rules.add("DCC/version-control import forbidden")
            if (
                (target == "pipeline_init.adapters" or target.startswith("pipeline_init.adapters."))
                and module != "pipeline_init.adapters"
                and not module.startswith("pipeline_init.adapters.")
            ):
                rules.add("adapters import forbidden outside adapters")
            if target != "pipeline_init" and not target.startswith("pipeline_init."):
                continue
            if module.startswith("pipeline_init.adapters.") and not (
                target == "pipeline_init.registry"
                or target.startswith("pipeline_init.registry.")
                or target == "pipeline_init.adapters._json"
                or target.startswith("pipeline_init.adapters._json.")
            ):
                rules.add("adapters import only registry and shared JSON helper")
            if _layer(module) == "core" and _layer(target) in {"application", "entry"}:
                rules.add("core imports application/entry")
            if _layer(module) == "application" and _layer(target) == "entry":
                rules.add("application imports entry")
            if (
                module == "pipeline_init"
                and target != "pipeline_init.api"
                and not target.startswith("pipeline_init.api.")
            ):
                rules.add("package __init__ imports only api")
        violations.extend(f"{path}:{node.lineno}: {rule}" for rule in sorted(rules))
    return violations


def test_source_layers() -> None:
    """Report every violation across all source modules without executing imports."""
    violations = [
        violation
        for path in sorted((ROOT / "pipeline_init").rglob("*.py"))
        for violation in _violations(path.read_text(encoding="utf-8"), path.relative_to(ROOT))
    ]
    assert not violations, "\n".join(violations)


@pytest.mark.parametrize(
    ("module", "source", "rule"),
    [
        ("config/check.py", "import pipeline_init.cli", "core imports application/entry"),
        *[
            ("adapters/houdini.py", source, "adapters import only registry and shared JSON helper")
            for source in (
                "from pipeline_init.config.project import load_config",
                "from ..api import load",
                "from pipeline_init import Project",
                "from .unreal import factory",
            )
        ],
        ("config/check.py", "from .. import cli", "core imports application/entry"),
        ("config/check.py", "from pipeline_init import Project", "core imports application/entry"),
        ("init.py", "from . import load", "application imports entry"),
        ("config/__init__.py", "from ..api import load", "core imports application/entry"),
        ("api.py", "from .cli import main", "application imports entry"),
        (
            "config/exceptions.py",
            "from ..exceptions import apply_exceptions",
            "core imports application/entry",
        ),
        ("exceptions.py", "from .cli import main", "application imports entry"),
        ("baseline.py", "from .cli import main", "application imports entry"),
        ("bump.py", "from .cli import main", "application imports entry"),
        ("doctor.py", "from .cli import main", "application imports entry"),
        ("schema_export.py", "from .cli import main", "application imports entry"),
        ("config/check.py", "from ..doctor import doctor", "core imports application/entry"),
        (
            "schemas/__init__.py",
            "from ..schema_export import export_schema",
            "core imports application/entry",
        ),
        ("registry.py", "from .cli import main", "application imports entry"),
        ("config/check.py", "from ..registry import Adapter", "core imports application/entry"),
        ("init.py", "from .adapters import dummy", "adapters import forbidden outside adapters"),
        (
            "registry.py",
            "from .adapters import dummy",
            "adapters import forbidden outside adapters",
        ),
        ("config/check.py", "from ..bump import bump", "core imports application/entry"),
        (
            "config/baseline.py",
            "from ..baseline import apply_baseline",
            "core imports application/entry",
        ),
        ("api.py", "from . import __main__", "application imports entry"),
        ("cli.py", "from .adapters import dcc", "adapters import forbidden outside adapters"),
        ("__init__.py", "from .config.names import NameRule", "package __init__ imports only api"),
        *[
            ("adapters/dcc.py", f"import {name}.child", "DCC/version-control import forbidden")
            for name in sorted(FORBIDDEN)
        ],
    ],
)
def test_checker_rejects(module: str, source: str, rule: str) -> None:
    """Synthetic violations prove that absolute and relative imports are checked."""
    path = Path("pipeline_init") / module
    assert f"{path}:1: {rule}" in _violations(source, path)


def test_checker_collects_all_violations() -> None:
    """Keep violations from nested scopes and subsequent imports in the report."""
    path = Path("pipeline_init/config/check.py")
    found = _violations("import hou\ndef check():\n    from ..cli import main\n", path)
    assert found == [
        f"{path}:1: DCC/version-control import forbidden",
        f"{path}:3: core imports application/entry",
    ]


@pytest.mark.parametrize(
    ("module", "source"),
    [
        ("__init__.py", "from .api import Project, load"),
        ("api.py", "from .config.project import load"),
        ("exceptions.py", "from .config.exceptions import PathException"),
        ("baseline.py", "from .config.baseline import load_baseline"),
        ("bump.py", "from .api import Project"),
        ("bump.py", "from .rollback import CreatedPaths"),
        ("init.py", "from .registry import load_adapter"),
        ("registry.py", "from .errors import AdapterError"),
        ("adapters/dcc.py", "from ..registry import OutputFile"),
        ("config/baseline.py", "from ..rollback import CreatedPaths"),
        ("config/exceptions.py", "from .rulesets import Ruleset"),
        ("report.py", "from pipeline_init import __version__"),
        ("cli.py", "from .api import load"),
        ("config/check.py", "from ..errors import PipelineInitError"),
        ("adapters/dcc.py", "from . import _json"),
        ("adapters/dcc.py", "from ._json import render_json"),
        ("output.py", "import pathlib\ntext = 'import hou'"),
    ],
)
def test_checker_allows(module: str, source: str) -> None:
    """Allow dependencies in the intended direction and adapter-internal imports."""
    assert _violations(source, Path("pipeline_init") / module) == []


def test_every_module_has_a_layer() -> None:
    """A new top-level module must be placed in a layer, or it would never be checked."""
    assert SUBMODULES - RESERVED <= CORE | APPLICATION | ENTRY


@pytest.mark.parametrize("name", ["blender", "houdini", "unreal"])
def test_builtin_adapter_dependencies(name: str) -> None:
    """Require each implementation to depend only on registry, its helper, and stdlib."""
    path = Path("pipeline_init/adapters") / f"{name}.py"
    source_path = ROOT / path
    assert source_path.is_file(), f"missing built-in adapter: {path}"
    source = source_path.read_text(encoding="utf-8")
    assert _violations(source, path) == []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and not node.level:
            modules = [node.module or ""]
        else:
            continue
        assert all(
            module.split(".")[0] in sys.stdlib_module_names | {"pipeline_init"}
            for module in modules
        ), modules


def test_adapter_package_initializer_is_docstring_only() -> None:
    """Keep package initialization free of eager imports and executable behavior."""
    path = ROOT / "pipeline_init/adapters/__init__.py"
    assert path.is_file(), "missing adapters package"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    assert ast.get_docstring(tree)
    assert len(tree.body) == 1
