"""Select the next sibling version and optionally copy the source into it."""

import os
import shutil
import unicodedata
from collections.abc import Iterable
from pathlib import Path

from pipeline_init.api import Project
from pipeline_init.config.names import NameMismatchError, NameRule
from pipeline_init.config.rulesets import RulesetError
from pipeline_init.config.tokens import Token, TokenKind, unsafe_path_reason
from pipeline_init.errors import BumpInputError, ConflictError
from pipeline_init.messages import msg
from pipeline_init.output import CommandResult
from pipeline_init.rollback import CreatedPaths

_COPY_CHUNK_SIZE = 1024 * 1024


def _source_path(root: Path, argument: str) -> Path:
    path = Path(argument).absolute()
    try:
        anchor = next(
            (parent for parent in reversed(path.parents) if parent.resolve() == root), None
        )
        if anchor is None:
            raise BumpInputError(argument, "path", msg("bump.outside"))
        relative = path.relative_to(anchor)
        current = root
        for part in relative.parts:
            current /= part
            if not current.resolve().is_relative_to(root):
                raise BumpInputError(argument, "path", msg("bump.escape"))
        if path.is_symlink() or not path.is_file():
            raise BumpInputError(argument, "path", msg("bump.source"))
        return path.resolve()
    except BumpInputError:
        raise
    except (OSError, ValueError, RuntimeError) as error:
        raise BumpInputError(argument, "path", str(error)) from error


def _next_name(
    rule: NameRule, token: Token, values: dict[str, str], siblings: Iterable[str]
) -> tuple[str, int]:
    maximum = int(values[token.name])
    # macOS stores "é" decomposed while a typed argument is usually composed, so compare
    # token values in one normalization form.
    identity = {
        name: unicodedata.normalize("NFC", value)
        for name, value in values.items()
        if name != token.name
    }
    for name in siblings:
        try:
            parsed = rule.parse(name)
        except NameMismatchError:
            continue
        if all(
            unicodedata.normalize("NFC", parsed[key]) == value for key, value in identity.items()
        ):
            maximum = max(maximum, int(parsed[token.name]))
    version = maximum + 1
    digits = str(version)
    width = token.width
    assert width is not None
    if len(digits) > width and token.overflow == "fail":
        raise NameMismatchError(msg("bump.overflow"))
    return rule.format({**values, token.name: digits.zfill(width)}), version


def _sibling_names(folder: Path) -> list[str]:
    with os.scandir(folder) as entries:
        return [entry.name for entry in entries if entry.is_file(follow_symlinks=False)]


def _check_target(target: Path) -> None:
    conflict = ConflictError(str(target), "target", msg("init.exists"))
    if target.exists() or target.is_symlink():
        raise conflict
    with os.scandir(target.parent) as entries:
        wanted = unicodedata.normalize("NFC", target.name).casefold()
        if any(unicodedata.normalize("NFC", entry.name).casefold() == wanted for entry in entries):
            raise conflict


def _copy(source: Path, target: Path) -> None:
    with CreatedPaths() as paths:
        with source.open("rb") as reader:
            try:
                writer = paths.create_binary_file(target)
            except FileExistsError as error:
                raise ConflictError(str(target), "target", msg("bump.exists")) from error
            with writer:
                shutil.copyfileobj(reader, writer, length=_COPY_CHUNK_SIZE)
        shutil.copymode(source, target)


def bump(project: Project, argument: str, *, apply: bool = False) -> CommandResult:
    """Plan a version above all matching siblings and copy only when apply is true."""
    source = _source_path(project.root, argument)
    rule = project.ruleset.templates.get("file")
    if rule is None:
        raise RulesetError(project.ruleset.name, "templates.file", msg("bump.no_template"))
    token = next((item for item in rule.tokens if item.kind is TokenKind.VERSION), None)
    if token is None:
        raise RulesetError(project.ruleset.name, "templates.file", msg("bump.no_version"))
    try:
        values = rule.parse(source.name)
        name, version = _next_name(rule, token, values, _sibling_names(source.parent))
        target = source.with_name(name)
        relative = target.relative_to(project.root).as_posix()
        reason = unsafe_path_reason(relative)
        if reason is not None:
            raise NameMismatchError(msg("bump.invalid_reason", reason=reason))
    except NameMismatchError as error:
        raise BumpInputError(
            argument, "templates.file", msg("bump.name_error", reason=error.args[0])
        ) from error
    _check_target(target)
    if apply:
        try:
            _copy(source, target)
        except PermissionError as error:
            # An unreadable source or a read-only folder is a known cause to explain; other
            # failures (disk full, I/O errors) stay internal. _copy removed any partial target.
            raise BumpInputError(argument, "copy", error.strerror or str(error)) from error
    return CommandResult(
        0,
        msg("bump.created", path=relative) if apply else msg("bump.next", path=relative),
        {
            "source": source.relative_to(project.root).as_posix(),
            "next": relative,
            "version": version,
            "applied": apply,
        },
    )
