import re
from collections import Counter
from pathlib import Path

import pytest

DOCUMENT = Path(__file__).resolve().parents[1] / "docs/traceability.md"
EXPECTED_IDS = {
    f"{prefix}-{number:03}"
    for prefix, count in (("FR", 16), ("NFR", 11), ("IF", 5), ("SEC", 7))
    for number in range(1, count + 1)
}
ALLOWED_STATUSES = {
    "Implemented",
    "Implemented (real-machine check pending)",
    "Out of scope (v1.0)",
    "Not implemented (post-1.0)",
}


def requirement_rows() -> list[list[str]]:
    return [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in DOCUMENT.read_text(encoding="utf-8").splitlines()
        if re.match(r"^\|\s*(?:FR|NFR|IF|SEC)-\d+\s*\|", line)
    ]


def test_relative_links_resolve() -> None:
    targets = re.findall(r"\[[^\]]+\]\(([^)]+)\)", DOCUMENT.read_text(encoding="utf-8"))
    assert targets
    for target in targets:
        if target.startswith(("http://", "https://", "#")):
            continue
        assert (DOCUMENT.parent / target.split("#", 1)[0]).is_file(), target


def test_requirement_ids_appear_once() -> None:
    counts = Counter(row[0] for row in requirement_rows())
    assert counts == Counter(dict.fromkeys(EXPECTED_IDS, 1))


@pytest.mark.parametrize("prefix", ["FR", "NFR", "IF", "SEC"])
def test_statuses(prefix: str) -> None:
    rows = [row for row in requirement_rows() if row[0].startswith(f"{prefix}-")]
    assert rows
    for row in rows:
        assert len(row) == 5
        assert row[2] in ALLOWED_STATUSES, row[0]
