# /// script
# requires-python = ">=3.11"
# dependencies = ["markdown-it-py>=3"]
# ///
"""Verify the artifacts produced by the release build from the repository root."""

import re
import sys
import tarfile
import tomllib
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import BadZipFile, ZipFile

from markdown_it import MarkdownIt  # type: ignore[import-not-found]


class ReadmeLinks(HTMLParser):
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for attribute, value in attrs:
            if (
                attribute in {"href", "src"}
                and value is not None
                and not value.startswith("#")
                and not urlsplit(value).scheme
            ):
                raise ValueError(f"README contains a relative URL: {value!r}")


def verify_metadata(data: bytes, name: str, version: str) -> None:
    metadata = BytesParser(policy=policy.default).parsebytes(data)
    for header, expected in (("Name", name), ("Version", version)):
        if metadata.get_all(header) != [expected]:
            raise ValueError(f"expected metadata {header}: {expected}")
    if metadata.get("Description-Content-Type") != "text/markdown":
        raise ValueError("expected a Markdown README in the package metadata")
    payload = metadata.get_payload(decode=True)
    if not isinstance(payload, bytes) or not payload.strip():
        raise ValueError("package metadata has no README")
    rendered = MarkdownIt().render(payload.decode("utf-8"))
    links = ReadmeLinks()
    links.feed(rendered)
    links.close()


def verify(dist: Path, name: str, version: str) -> None:
    wheel_name = re.sub(r"[-_.]+", "_", name).lower()
    stem = f"{wheel_name}-{version}"
    wheels = sorted(dist.glob("*.whl"))
    sdists = sorted(dist.glob("*.tar.gz"))
    if len(wheels) != 1 or len(sdists) != 1:
        raise ValueError(f"expected one wheel and one source distribution in {dist}")

    wheel, sdist = wheels[0], sdists[0]
    wheel_suffix = r"(?:[0-9][^-]*-)?[^-]+-[^-]+-[^-]+\.whl"
    if not re.fullmatch(rf"{re.escape(stem)}-{wheel_suffix}", wheel.name):
        raise ValueError(f"{wheel.name}: expected a wheel named for {stem}")
    if sdist.name != f"{stem}.tar.gz":
        raise ValueError(f"{sdist.name}: expected {stem}.tar.gz")

    for artifact in (wheel, sdist):
        try:
            if artifact == wheel:
                with ZipFile(wheel) as archive:
                    data = archive.read(f"{stem}.dist-info/METADATA")
            else:
                with tarfile.open(sdist, "r:gz") as archive:
                    member = archive.getmember(f"{stem}/PKG-INFO")
                    if not member.isfile():
                        raise ValueError("PKG-INFO is not a regular file")
                    package_info = archive.extractfile(member)
                    assert package_info is not None
                    with package_info:
                        data = package_info.read()
            verify_metadata(data, name, version)
        except (BadZipFile, KeyError, OSError, tarfile.TarError, ValueError) as error:
            raise ValueError(f"{artifact.name}: {error}") from error
        print(f"Verified {artifact.name}")


if __name__ == "__main__":
    try:
        with Path("pyproject.toml").open("rb") as source:
            project = tomllib.load(source)["project"]
        verify(Path("dist"), project["name"], project["version"])
    except ValueError as error:
        sys.exit(str(error))
