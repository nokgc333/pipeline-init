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
        ),
        False,
    )
    report: dict[str, object] = {
        "ok": False,
        "python": platform.python_version(),
        "executable": sys.executable,
        "platform": platform.platform(),
        "pipeline_init": None,
        "load_ms": 0.0,
        "checks": checks,
        "error": None,
    }
    original_path = sys.path[:]
    original_bytecode = sys.dont_write_bytecode
    try:
        sys.dont_write_bytecode = True
        source = os.environ.get("PIPELINE_INIT_SRC")
        if source:
            path = Path(source).expanduser().resolve()
            sys.path.insert(0, str(path if path.suffix == ".whl" else path / "src"))

        import pipeline_init
        from pipeline_init.init import init_project
        from pipeline_init.schemas import load_schema

        report["pipeline_init"] = pipeline_init.__version__
        with tempfile.TemporaryDirectory(prefix="pipeline-init-smoke-") as directory:
            target = Path(directory) / "project"
            dccs = ("houdini", "unreal", "blender")
            result = init_project(target, "dcc-smoke", "game-ue", dccs)
            checks["init_project"] = result.exit_code == 0 and target.is_dir()
            project = pipeline_init.load(target)
            checks["load"] = project.root == target.resolve() and project.ruleset.name == "game-ue"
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
