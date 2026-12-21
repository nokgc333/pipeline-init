"""Keep the quickstart image consistent with the real CLI and README."""

import importlib.util
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from types import ModuleType
from typing import cast

import pytest

ROOT = Path(__file__).resolve().parents[1]
IMAGE = ROOT / "docs" / "images" / "quickstart.svg"
SVG = "{http://www.w3.org/2000/svg}"
IMAGE_URL = (
    "https://raw.githubusercontent.com/nokgc333/pipeline-init/main/docs/images/quickstart.svg"
)


@pytest.fixture
def demo() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "make_demo_svg", ROOT / "scripts/make_demo_svg.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_demo_regeneration(demo: ModuleType, tmp_path: Path) -> None:
    output = tmp_path / "images" / "demo.svg"
    assert demo.main(["--output", str(output)]) == 0
    assert output.read_bytes() == IMAGE.read_bytes()
    assert demo.generate_svg(tmp_path) == IMAGE.read_bytes()
    assert list(tmp_path.iterdir()) == [output.parent]


def test_demo_xml() -> None:
    content = IMAGE.read_text(encoding="utf-8")
    root = ET.fromstring(content)
    assert root.tag == f"{SVG}svg"
    assert root.find(f"{SVG}title") is not None
    assert root.find(f"{SVG}desc") is not None
    assert "<script" not in content.lower()
    assert "http" not in content.replace('xmlns="http://www.w3.org/2000/svg"', "").lower()
    text = root.find(f"{SVG}text")
    assert text is not None
    lines = ["".join(line.itertext()) for line in text]
    for name in ("README.md", "README.ja.md"):
        readme = (ROOT / name).read_text(encoding="utf-8")
        readme_lines = {line.rstrip() for line in readme.splitlines()}
        # Every real output line of the image also appears in the README text blocks.
        for line in lines:
            if not line.startswith("$ ") and line not in {"...", "No problems found"}:
                assert line in readme_lines, (name, line)
        assert "No problems found" in readme
        assert f"]({IMAGE_URL})" in readme
    assert lines[-1] == "No problems found"
    assert lines[1:4] == ["created sample-game", "...", "created sample-game/pipeline.toml"]


def test_demo_check(demo: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    original = IMAGE.read_bytes()
    assert demo.main(["--check"]) == 0
    assert IMAGE.read_bytes() == original
    output = tmp_path / "tampered.svg"
    output.write_bytes(original + b"tampered")
    assert demo.main(["--check", "--output", str(output)]) == 1
    assert output.read_bytes() == original + b"tampered"
    assert "differs" in capsys.readouterr().err
    missing = tmp_path / "missing.svg"
    assert demo.main(["--check", "--output", str(missing)]) == 1
    assert not missing.exists()


@pytest.mark.parametrize("step", [0, 1, 2], ids=["init", "failing-check", "passing-check"])
def test_demo_wrong_exit_code(
    demo: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, step: int
) -> None:
    calls = 0

    def run_step(args: list[str], cwd: Path, expected: int) -> list[str]:
        nonlocal calls
        calls += 1
        if calls == step + 1:
            result = subprocess.CompletedProcess(args, 9, stdout="unexpected", stderr="failure")
            monkeypatch.setattr(demo.subprocess, "run", lambda *args, **kwargs: result)
        return cast(list[str], original(args, cwd, expected))

    original = demo.run_step
    monkeypatch.setattr(demo, "run_step", run_step)
    with pytest.raises(SystemExit, match=r"expected exit code [01], got 9"):
        demo.generate_svg(tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_demo_escapes_xml(demo: ModuleType) -> None:
    line = "PI-N001 {asset} & < > ' \""
    content = demo.render_svg([line])
    root = ET.fromstring(content)
    text = root.find(f"{SVG}text")
    assert text is not None
    assert "".join(text.itertext()) == line
    for entity in (b"&amp;", b"&lt;", b"&gt;", b"&#x27;", b"&quot;"):
        assert entity in content
