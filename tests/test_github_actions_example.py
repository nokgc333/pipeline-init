"""Specify the inactive workflow example and its NUL-delimited Git input contract."""

import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from pipeline_init.init import init_project

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / "examples" / "github-actions" / "pipeline-init.yml"
INSTALL = "uvx --from git+https://github.com/nokgc333/pipeline-init pipeline-init"


def _workflow() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def _job(text: str, name: str) -> str:
    match = re.search(rf"(?ms)^  {name}:\n(.*?)(?=^  \w[^\n]*:\n|\Z)", text)
    assert match is not None, f"Missing {name} job"
    return match[1]


def test_workflow_events_permissions_and_jobs() -> None:
    """Run changed-file checks on PRs and full checks on weekly or manual events."""
    text = _workflow()
    assert re.search(r"(?m)^on:\s*$", text)
    for event in ("pull_request", "schedule", "workflow_dispatch"):
        assert re.search(rf"(?m)^  {event}:", text)
    cron = re.search(r"cron:\s*['\"]([^'\"]+)['\"]", text)
    assert cron is not None
    minute, hour, day, month, weekday = cron[1].split()
    assert minute.isdigit() and 0 <= int(minute) < 60
    assert hour.isdigit() and 0 <= int(hour) < 24
    assert (day, month) == ("*", "*") and weekday in set("0123456")
    assert re.search(r"(?m)^permissions:\s*\n  contents: read\s*$", text)
    assert re.search(r"if:.*github.event_name\s*==\s*'pull_request'", _job(text, "naming"))
    full = _job(text, "full")
    assert "if:" in full and "schedule" in full and "workflow_dispatch" in full
    assert "pull_request" not in full
    assert "fetch-depth: 0" in _job(text, "naming")


@pytest.mark.parametrize("action", ["actions/checkout", "astral-sh/setup-uv"])
def test_workflow_reuses_pinned_actions(action: str) -> None:
    """Copy the CI action SHA and version comment into both example jobs."""
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    pattern = rf"{re.escape(action)}@([0-9a-f]{{40}})\s+(#\s*v[^\n]+)"
    expected = re.findall(pattern, ci)
    assert expected and len(set(expected)) == 1
    text = _workflow()
    for job in ("naming", "full"):
        assert re.findall(pattern, _job(text, job)) == [expected[0]]
    assert re.search(r"(?im)^\s*#.*\bpin(?:ned)?\b", text)


def test_workflow_commands_and_safe_base_ref() -> None:
    """Pass the untrusted base ref through env and use the documented uvx commands."""
    text = _workflow()
    naming = _job(text, "naming")
    env = re.search(r"(?m)^\s+([A-Z_]+):\s*\$\{\{ github.base_ref \}\}\s*$", naming)
    assert env is not None
    assert re.search(r"(?m)^        shell: bash$", naming)
    assert "env:" in naming
    script = naming.replace(env[0], "")
    assert "${{ github.base_ref }}" not in script
    base = rf"origin/\$(?:{env[1]}|\{{{env[1]}\}})\.\.\.HEAD"
    command = re.sub(r"\\\s*\n\s*", "", script)
    pattern = rf'git diff --name-only -z --diff-filter=d "{base}"\s*\|\s*'
    assert re.search(pattern + re.escape(INSTALL + " check --stdin -z"), command)
    assert INSTALL + " check --all" in _job(text, "full")
    assert re.search(r"(?im)^\s*#.*PyPI.*", text)
    assert "uvx pipeline-init" in text
    for readme in ("README.md", "README.ja.md"):
        assert INSTALL in (ROOT / readme).read_text(encoding="utf-8")


@pytest.mark.parametrize("readme", ["README.md", "README.ja.md"])
def test_documented_workflow_commands(readme: str) -> None:
    """Keep both full and changed-file shell commands identical to the README examples."""
    documented = (ROOT / readme).read_text(encoding="utf-8")
    assert re.search(r"(?m)^set -o pipefail$", documented)
    workflow = _workflow()
    for text in (documented, workflow):
        normalized = re.sub(r"\s+", " ", re.sub(r"\\\s*\n\s*", "", text))
        assert (
            'git diff --name-only -z --diff-filter=d "origin/${BASE_REF}...HEAD" | '
            + INSTALL
            + " check --stdin -z"
        ) in normalized
        assert INSTALL + " check --all" in normalized


@pytest.mark.parametrize(("path", "expected"), [("assets/tree_v001.png", 0), ("assets/bad.txt", 1)])
def test_changed_files_pipeline(tmp_path: Path, path: str, expected: int) -> None:
    """Pipe a real temporary Git diff into check, excluding a deleted invalid name."""
    assert WORKFLOW.is_file(), f"Missing workflow example: {WORKFLOW}"
    root = tmp_path / "project"
    init_project(root, "vcs-test", "generic", [])
    env = {
        **os.environ,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_AUTHOR_NAME": "Example tester",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "Example tester",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
        "PYTHONPATH": str(ROOT / "src"),
    }

    def git(*args: str) -> bytes:
        result = subprocess.run(["git", *args], cwd=root, env=env, capture_output=True, check=False)
        assert result.returncode == 0, result.stderr.decode(errors="replace")
        return result.stdout

    git("init")
    deleted = root / "assets" / "deleted-bad.txt"
    deleted.write_bytes(b"old")
    git("add", "pipeline.toml", "assets/deleted-bad.txt")
    git("-c", "commit.gpgsign=false", "commit", "-m", "initial")
    base = git("rev-parse", "HEAD").decode("ascii").strip()
    deleted.unlink()
    (root / path).write_bytes(b"new")
    git("add", "--all", "assets")
    git("-c", "commit.gpgsign=false", "commit", "-m", "change")
    with subprocess.Popen(
        ["git", "diff", "--name-only", "-z", "--diff-filter=d", f"{base}...HEAD"],
        cwd=root,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as diff:
        assert diff.stdout is not None
        result = subprocess.run(
            [sys.executable, "-B", "-m", "pipeline_init", "check", "--stdin", "-z"],
            cwd=root,
            env=env,
            stdin=diff.stdout,
            capture_output=True,
            check=False,
        )
        diff.stdout.close()
        _, error = diff.communicate()
        assert diff.returncode == 0, error
    assert result.returncode == expected, result.stdout + result.stderr
    assert b"deleted-bad.txt" not in result.stdout + result.stderr
    assert (b"No problems found" if expected == 0 else path.encode()) in result.stdout


@pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None,
    reason="needs a POSIX bash; Windows bash mangles the interpreter path",
)
def test_bad_base_ref_pipeline_fails_closed(tmp_path: Path) -> None:
    """A bad Git base must block; without pipefail the empty checker input exits zero."""
    root = tmp_path / "project"
    init_project(root, "vcs-test", "generic", [])
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    initialized = subprocess.run(
        ["git", "init"], cwd=root, env=env, capture_output=True, check=False
    )
    assert initialized.returncode == 0, initialized.stderr
    checker = shlex.join([sys.executable, "-B", "-m", "pipeline_init", "check", "--stdin", "-z"])
    script = f"git diff --name-only -z --diff-filter=d missing-base...HEAD | {checker}"
    for flags, fails in [(["-e"], False), (["-e", "-o", "pipefail"], True)]:
        result = subprocess.run(
            ["bash", *flags, "-c", script], cwd=root, env=env, capture_output=True, check=False
        )
        assert b"missing-base" in result.stderr
        assert (result.returncode != 0) is fails, result.stdout + result.stderr
