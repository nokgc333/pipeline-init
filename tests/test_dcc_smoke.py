"""Exercise DCC acceptance reporting in independent Python processes."""

import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "dcc_smoke.py"
CHECKS = {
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
}


@pytest.mark.parametrize("console", [False, True], ids=["script", "console"])
def test_dcc_smoke(console: bool, tmp_path: Path) -> None:
    """A checkout produces exactly one successful JSON line with all checks passing."""
    checkout = tmp_path / "checkout"
    shutil.copytree(
        ROOT / "src" / "pipeline_init",
        checkout / "src" / "pipeline_init",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    command = [sys.executable, "-B", str(SCRIPT)]
    if console:
        code = (
            "try:\n"
            f"    exec(open({str(SCRIPT)!r}, encoding='utf-8').read(), "
            "{'__name__': 'dcc_smoke'})\n"
            "    import sys\n"
            "    assert not {'hou', 'bpy', 'unreal', 'maya'} & set(sys.modules)\n"
            "except SystemExit as error:\n"
            "    raise RuntimeError('Smoke script attempted to exit the DCC') from error\n"
        )
        command = [sys.executable, "-B", "-c", code]
    result = subprocess.run(
        command,
        env={**os.environ, "PIPELINE_INIT_SRC": str(checkout)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stderr == ""
    assert len(result.stdout.splitlines()) == 1
    report = json.loads(result.stdout)
    assert report["ok"] is True
    assert report["error"] is None
    assert set(report["checks"]) == CHECKS
    assert all(value is True for value in report["checks"].values())
    assert 0 <= report["load_ms"] < 50
    assert report["python"]
    assert report["executable"] == sys.executable
    assert report["platform"]
    assert report["pipeline_init"]
    assert report["source"] == str(checkout)
    assert Path(report["module_file"]).is_relative_to(checkout / "src" / "pipeline_init")
    assert not list(checkout.rglob("__pycache__"))


def test_dcc_smoke_import_failure() -> None:
    """An unavailable package is reported as JSON rather than an uncaught traceback."""
    code = (
        "import importlib.abc, runpy, sys\n"
        "class Finder(importlib.abc.MetaPathFinder):\n"
        "    def find_spec(self, fullname, path=None, target=None):\n"
        "        if fullname == 'pipeline_init':\n"
        "            raise ModuleNotFoundError('pipeline_init unavailable')\n"
        "sys.meta_path.insert(0, Finder())\n"
        f"runpy.run_path({str(SCRIPT)!r}, run_name='__main__')"
    )
    result = subprocess.run(
        [sys.executable, "-B", "-c", code],
        env={key: value for key, value in os.environ.items() if key != "PIPELINE_INIT_SRC"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert result.stderr == ""
    assert len(result.stdout.splitlines()) == 1
    report = json.loads(result.stdout)
    assert report["ok"] is False
    assert "ModuleNotFoundError" in report["error"]
    assert "pipeline_init" in report["error"]
    assert set(report["checks"]) == CHECKS
    assert all(value is False for value in report["checks"].values())


@pytest.mark.parametrize("suffix", [".whl", ".WHL"])
def test_dcc_smoke_wheel(tmp_path: Path, suffix: str) -> None:
    wheel = tmp_path / f"package{suffix}"
    with zipfile.ZipFile(wheel, "w") as archive:
        for path in (ROOT / "src" / "pipeline_init").rglob("*"):
            if path.is_file() and "__pycache__" not in path.parts:
                archive.write(path, path.relative_to(ROOT / "src"))
    result = subprocess.run(
        [sys.executable, "-B", str(SCRIPT)],
        env={**os.environ, "PIPELINE_INIT_SRC": str(wheel)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stderr == ""
    assert len(result.stdout.splitlines()) == 1
    report = json.loads(result.stdout)
    assert report["ok"] is True
    assert report["error"] is None
    assert report["source"] == str(wheel)
    assert report["module_file"].startswith(str(wheel) + os.sep)
    assert set(report["checks"]) == CHECKS
    assert all(report["checks"].values())


@pytest.mark.parametrize("exists", [False, True], ids=["missing", "empty-directory"])
def test_dcc_smoke_invalid_source(tmp_path: Path, exists: bool) -> None:
    source = tmp_path / "checkout"
    if exists:
        source.mkdir()
    result = subprocess.run(
        [sys.executable, "-B", str(SCRIPT)],
        env={**os.environ, "PIPELINE_INIT_SRC": str(source)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert result.stderr == ""
    assert len(result.stdout.splitlines()) == 1
    report = json.loads(result.stdout)
    assert report["ok"] is False
    assert str(source) in report["error"]
    assert ("src/pipeline_init" if exists else "does not exist") in report["error"]
    assert report["source"] == str(source)
    assert report["module_file"] is None
    assert all(value is False for value in report["checks"].values())


def test_dcc_smoke_rejects_old_python() -> None:
    code = (
        "import sys; sys.version_info = (3, 9, 7, 'final', 0); "
        f"exec(open({str(SCRIPT)!r}, encoding='utf-8').read(), "
        "{'__name__': 'dcc_smoke'})"
    )
    result = subprocess.run(
        [sys.executable, "-B", "-c", code],
        env={**os.environ, "PIPELINE_INIT_SRC": str(ROOT)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert report["ok"] is False
    assert "Python 3.11 or newer is required" in report["error"]
    assert "3.9.7" in report["error"]
    assert report["pipeline_init"] is None
    assert all(value is False for value in report["checks"].values())


def test_dcc_smoke_already_imported() -> None:
    code = (
        "import pipeline_init; "
        f"exec(open({str(SCRIPT)!r}, encoding='utf-8').read(), "
        "{'__name__': 'dcc_smoke'})"
    )
    result = subprocess.run(
        [sys.executable, "-B", "-c", code],
        env={**os.environ, "PIPELINE_INIT_SRC": str(ROOT)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stderr == ""
    assert len(result.stdout.splitlines()) == 1
    report = json.loads(result.stdout)
    assert report["ok"] is False
    assert "already imported from" in report["error"]
    assert str(ROOT / "src" / "pipeline_init" / "__init__.py") in report["error"]
    assert "fresh" in report["error"]
    assert all(value is False for value in report["checks"].values())


def test_dcc_smoke_wrong_import_source(tmp_path: Path) -> None:
    checkout = tmp_path / "checkout"
    shutil.copytree(
        ROOT / "src" / "pipeline_init",
        checkout / "src" / "pipeline_init",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    code = (
        "import importlib.abc, importlib.util, sys\n"
        "class Finder(importlib.abc.MetaPathFinder):\n"
        "    def find_spec(self, fullname, path=None, target=None):\n"
        "        if fullname == 'pipeline_init':\n"
        "            return importlib.util.spec_from_file_location(fullname, "
        f"{str(ROOT / 'src' / 'pipeline_init' / '__init__.py')!r})\n"
        "sys.meta_path.insert(0, Finder())\n"
        f"exec(open({str(SCRIPT)!r}, encoding='utf-8').read(), "
        "{'__name__': '__main__'})"
    )
    result = subprocess.run(
        [sys.executable, "-B", "-c", code],
        env={**os.environ, "PIPELINE_INIT_SRC": str(checkout)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert result.stderr == ""
    assert len(result.stdout.splitlines()) == 1
    report = json.loads(result.stdout)
    assert report["ok"] is False
    assert str(checkout / "src" / "pipeline_init") in report["error"]
    assert str(ROOT / "src" / "pipeline_init" / "__init__.py") in report["error"]
    assert report["module_file"] == str(ROOT / "src" / "pipeline_init" / "__init__.py")
    assert all(value is False for value in report["checks"].values())


@pytest.mark.parametrize("change", ["different-json", "missing"])
def test_dcc_smoke_rejects_written_adapter_mismatch(tmp_path: Path, change: str) -> None:
    checkout = tmp_path / "checkout"
    package = checkout / "src" / "pipeline_init"
    shutil.copytree(
        ROOT / "src" / "pipeline_init",
        package,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    module = package / "init.py"
    mutation = (
        '            path.write_text("{}\\n", encoding="utf-8")\n'
        if change == "different-json"
        else "            path.unlink()\n"
    )
    module.write_text(
        module.read_text(encoding="utf-8").replace(
            "                stream.write(file.content)\n",
            "                stream.write(file.content)\n" + mutation,
        ),
        encoding="utf-8",
    )
    result = subprocess.run(
        [sys.executable, "-B", str(SCRIPT)],
        env={**os.environ, "PIPELINE_INIT_SRC": str(checkout)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stderr == ""
    report = json.loads(result.stdout)
    assert report["ok"] is False
    assert report["checks"]["init_project"] is True
    assert report["checks"]["adapters"] is False
    assert report["error"]
    assert not list(checkout.rglob("__pycache__"))
