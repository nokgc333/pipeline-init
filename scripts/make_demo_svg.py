"""Generate a deterministic terminal image from the real quickstart CLI output."""

import argparse
import math
import os
import subprocess
import sys
import tempfile
from html import escape
from pathlib import Path

DEFAULT_OUTPUT = Path(__file__).resolve().parents[1] / "docs" / "images" / "quickstart.svg"
FONT_SIZE = 14
LINE_HEIGHT = 22
CHAR_WIDTH = 8.4
PADDING = 24
TEXT_TOP = 62
OUTPUT_COLOR = "#ffffff"
COMMAND_COLOR = "#d1d5db"
PROMPT_COLOR = "#86a88a"
ERROR_COLOR = "#f09999"
SUGGESTION_COLOR = "#e9bd75"
SUCCESS_COLOR = "#9aca9c"


def run_step(args: list[str], cwd: Path, expected: int) -> list[str]:
    """Capture one real CLI step and reject unexpected exit codes."""
    result = subprocess.run(
        [sys.executable, "-m", "pipeline_init", *args],
        cwd=cwd,
        env={**os.environ, "PIPELINE_INIT_LANG": "en", "PYTHONHASHSEED": "0"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=60,
    )
    if result.returncode != expected:
        raise SystemExit(
            f"pipeline-init {' '.join(args)}: expected exit code {expected}, "
            f"got {result.returncode}\n{result.stdout}{result.stderr}"
        )
    return result.stdout.splitlines()


def render_svg(lines: list[str]) -> bytes:
    """Render escaped transcript lines in a self-contained terminal window."""
    width = math.ceil((max(map(len, lines)) * CHAR_WIDTH + 2 * PADDING) / 10) * 10
    height = TEXT_TOP + (len(lines) - 1) * LINE_HEIGHT + PADDING
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">',
        "<title>Quickstart terminal demo</title>",
        "<desc>Terminal output of the quickstart, captured by running the real CLI: project "
        "initialization (the middle of its output is elided with an ellipsis), a failing "
        "naming check with a suggestion, and a passing check using the suggested name.</desc>",
        f'<rect width="{width}" height="{height}" rx="12" fill="#161b22"/>',
        '<circle cx="24" cy="22" r="6" fill="#ff5f57"/>',
        '<circle cx="44" cy="22" r="6" fill="#febc2e"/>',
        '<circle cx="64" cy="22" r="6" fill="#28c840"/>',
    ]
    text = (
        f'<text xml:space="preserve" x="{PADDING}" y="{TEXT_TOP}" '
        'font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, '
        '&quot;Liberation Mono&quot;, monospace" '
        f'font-size="{FONT_SIZE}" fill="{OUTPUT_COLOR}">'
    )
    spans = []
    for index, line in enumerate(lines):
        color = OUTPUT_COLOR
        content = escape(line, quote=True)
        if line.startswith("$ "):
            color = COMMAND_COLOR
            content = f'<tspan fill="{PROMPT_COLOR}">$ </tspan>{escape(line[2:], quote=True)}'
        elif "PI-N001" in line:
            color = ERROR_COLOR
        elif line.lstrip().startswith("suggestion:"):
            color = SUGGESTION_COLOR
        elif line == "No problems found":
            color = SUCCESS_COLOR
        dy = 0 if index == 0 else LINE_HEIGHT
        spans.append(f'<tspan x="{PADDING}" dy="{dy}" fill="{color}">{content}</tspan>')
    parts.extend((text + "".join(spans) + "</text>", "</svg>", ""))
    return "\n".join(parts).encode("utf-8")


def generate_svg(temp_parent: Path | None = None) -> bytes:
    """Run the quickstart in an isolated project and return stable SVG bytes."""
    with tempfile.TemporaryDirectory(prefix="pipeline-init-demo-", dir=temp_parent) as directory:
        root = Path(directory).resolve()
        project = "sample-game"
        init_args = ["init", project, "--name", project, "--ruleset", "game-ue", "--dcc", "unreal"]
        init_output = run_step(init_args, root, 0)
        lines = [
            "$ pipeline-init " + " ".join(init_args),
            init_output[0],
            "...",
            init_output[-1],
            f"$ cd {project}",
        ]
        for name, expected in (("Tree_Model_v3.blend", 1), ("tree_model_v003.blend", 0)):
            args = ["check", f"assets/props/{name}"]
            lines.append("$ pipeline-init " + " ".join(args))
            lines.extend(run_step(args, root / project, expected))
        normalized = [
            line.replace(str(root / project), project)
            .replace(str(root) + os.sep, "")
            .replace(str(root), ".")
            # Windows prints native separators; the image always shows POSIX paths.
            .replace("\\", "/")
            for line in lines
        ]
    return render_svg(normalized)


def main(argv: list[str] | None = None) -> int:
    """Write the image or check that the existing image matches real output."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Check the image without writing")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="SVG output path")
    args = parser.parse_args(argv)
    output: Path = args.output
    content = generate_svg()
    if args.check:
        if not output.is_file() or output.read_bytes() != content:
            print(
                f"Quickstart image differs or is missing: {output}; "
                "regenerate with python scripts/make_demo_svg.py",
                file=sys.stderr,
            )
            return 1
        return 0
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(content)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
