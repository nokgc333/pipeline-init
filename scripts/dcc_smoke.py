"""Report public loader acceptance checks without importing DCC modules."""

import json
import os
import platform
import sys
import tempfile
import time
from pathlib import Path


def main() -> int:
    """Print one JSON report and return a process status without exiting the host."""
    checks = dict.fromkeys(
        (
            "init_project",
            "load",
            "format",
            "parse",
            "dcc",
            "allowed_extensions",
            "is_excluded",
            "load_schema",
            "load_time",
            "adapters",
        ),
        False,
    )
    source = os.environ.get("PIPELINE_INIT_SRC")
    report: dict[str, object] = {
        "ok": False,
        "python": platform.python_version(),
        "executable": sys.executable,
        "platform": platform.platform(),
        "pipeline_init": None,
        "module_file": None,
        "source": source,
        "load_ms": 0.0,
        "checks": checks,
        "error": None,
    }
    original_path = sys.path[:]
    original_bytecode = sys.dont_write_bytecode
    try:
        sys.dont_write_bytecode = True
        # A DCC may bundle an older Python than the project's minimum, so keep this check.
        if sys.version_info < (3, 11):  # noqa: UP036
            found = ".".join(str(part) for part in sys.version_info[:3])
            raise RuntimeError(f"Python 3.11 or newer is required; this interpreter is {found}")
        if "pipeline_init" in sys.modules:
            imported_file = getattr(sys.modules["pipeline_init"], "__file__", None)
            if imported_file is not None:
                report["module_file"] = str(Path(imported_file).resolve())
            raise RuntimeError(
                f"A pipeline_init module was already imported from {imported_file}; "
                "the DCC session must be fresh"
            )
        selected_package = None
        if source is not None:
            path = Path(source).expanduser().resolve()
            if not path.exists():
                raise FileNotFoundError(f"Selected source does not exist: {path}")
            if path.suffix.lower() == ".whl" and path.is_file():
                selected_package = path
                import_path = path
            else:
                selected_package = path / "src" / "pipeline_init"
                if not selected_package.is_dir():
                    raise ValueError(f"Selected source lacks src/pipeline_init: {path}")
                import_path = path / "src"
            sys.path.insert(0, str(import_path))

        import pipeline_init

        module_file = Path(pipeline_init.__file__).resolve()
        report["module_file"] = str(module_file)
        if selected_package is not None and not module_file.is_relative_to(selected_package):
            raise RuntimeError(
                f"Imported pipeline_init from {module_file}; "
                f"expected a module inside selected source {selected_package}"
            )

        from pipeline_init.init import init_project
        from pipeline_init.registry import AdapterContext, load_adapter, plan_outputs
        from pipeline_init.schemas import load_schema

        report["pipeline_init"] = pipeline_init.__version__
        with tempfile.TemporaryDirectory(prefix="pipeline-init-smoke-") as directory:
            target = Path(directory) / "project"
            dccs = ("houdini", "unreal", "blender")
            result = init_project(target, "dcc-smoke", "game-ue", dccs)
            checks["init_project"] = result.exit_code == 0 and target.is_dir()
            project = pipeline_init.load(target)
            checks["load"] = project.root == target.resolve() and project.ruleset.name == "game-ue"
            context = AdapterContext(
                project.config.name, project.ruleset.name, project.ruleset.version
            )
            for dcc in dccs:
                plan = plan_outputs(load_adapter(dcc), context)
                for file in plan.files:
                    json.loads(file.content)
                    if (target / file.path).read_text(encoding="utf-8") != file.content:
                        raise ValueError(f"Adapter output differs from plan: {file.path}")
            checks["adapters"] = True
            tokens = {"asset": "crate", "task": "model", "version": "001", "ext": "blend"}
            name = project.format(**tokens)
            checks["format"] = name == "crate_model_v001.blend"
            checks["parse"] = project.parse(name) == tokens
            checks["dcc"] = all(project.dcc(dcc).enabled for dcc in dccs)
            checks["allowed_extensions"] = (
                project.ruleset.allowed_extensions("source") == ("blend", "hip")
                and project.ruleset.allowed_extensions("docs") is None
            )
            checks["is_excluded"] = project.ruleset.is_excluded("crate.blend1") and not (
                project.ruleset.is_excluded(name)
            )
            checks["load_schema"] = all(
                load_schema(schema).get("type") == "object" for schema in ("project", "ruleset")
            )
            durations = []
            for _ in range(5):
                start = time.perf_counter()
                pipeline_init.load(target)
                durations.append(time.perf_counter() - start)
            fastest = min(durations)
            report["load_ms"] = fastest * 1000
            checks["load_time"] = fastest < 0.050
        report["ok"] = all(checks.values())
        if not report["ok"]:
            report["error"] = "Failed checks: " + ", ".join(
                name for name, passed in checks.items() if not passed
            )
    except Exception as error:
        report["error"] = f"{type(error).__name__}: {error}"
    finally:
        sys.path[:] = original_path
        sys.dont_write_bytecode = original_bytecode
    print(json.dumps(report))
    return 0 if report["ok"] else 1


_status = main()
if __name__ == "__main__":
    raise SystemExit(_status)
