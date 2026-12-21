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
INLINE_LINK = re.compile(r"\[[^\]]+\]\(([^)]+)\)")


def requirement_rows() -> list[list[str]]:
    return [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in DOCUMENT.read_text(encoding="utf-8").splitlines()
        if re.match(r"^\|\s*(?:FR|NFR|IF|SEC)-\d+\s*\|", line)
    ]


def test_relative_links_resolve() -> None:
    targets = INLINE_LINK.findall(DOCUMENT.read_text(encoding="utf-8"))
    assert targets
    for target in targets:
        if target.startswith(("http://", "https://", "#")):
            continue
        assert (DOCUMENT.parent / target.split("#", 1)[0]).is_file(), target


def test_no_reference_style_links() -> None:
    text = DOCUMENT.read_text(encoding="utf-8")
    assert not re.search(r"\[[^\]\n]+\]\[[^\]\n]*\]", text), "Use inline links only"
    assert not re.search(r"(?m)^\s*\[[^\]\n]+\]:", text), "Use inline links only"


def test_known_gaps_has_bullets() -> None:
    text = DOCUMENT.read_text(encoding="utf-8")
    section = re.search(r"(?m)^## Known gaps\s*\n", text)
    assert section is not None, "Missing ## Known gaps heading"
    body = re.split(r"(?m)^## ", text[section.end() :], maxsplit=1)[0]
    assert re.search(r"(?m)^-\s+\S", body), "Known gaps must contain at least one bullet"


@pytest.mark.parametrize("row", requirement_rows(), ids=lambda row: row[0])
def test_row_evidence(row: list[str]) -> None:
    assert len(row) == 5, row[0]
    assert row[3], f"{row[0]}: Implementation cell is empty"
    assert row[4], f"{row[0]}: Tests cell is empty"
    for segment in row[4].split(";"):
        for name in re.finditer(r"`(test_\w+)`", segment):
            links = list(INLINE_LINK.finditer(segment, 0, name.start()))
            assert links, f"{row[0]}: {name[1]} has no preceding file link in its segment"
            target = links[-1][1].split("#", 1)[0]
            path = DOCUMENT.parent / target
            assert path.suffix == ".py" and path.is_file(), (
                f"{row[0]}: {name[1]} must follow a Python test file link: {target}"
            )
            assert re.search(rf"\bdef {re.escape(name[1])}\(", path.read_text(encoding="utf-8")), (
                f"{row[0]}: {name[1]} not found in {target}"
            )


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
