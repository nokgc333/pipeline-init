"""Plan and create project configuration without overwriting existing files."""

import json
import os
from collections.abc import Sequence
from pathlib import Path

from pipeline_init.config.project import (
    CONFIG_FILENAME,
    SCHEMA_VERSION,
    ConfigError,
    load_config,
    parse_config,
)
from pipeline_init.config.rulesets import (
    Ruleset,
    is_ruleset_path,
    resolve_project_ruleset,
    resolve_ruleset,
)
from pipeline_init.errors import ConflictError
from pipeline_init.output import CommandResult
from pipeline_init.rollback import CreatedPaths

_FOLDER_CONFLICT = "exists and is not a directory; nothing was written"
_FOLDER_ESCAPE = "resolves outside the project; nothing was written"


def _plan_folders(target: Path, folders: tuple[str, ...]) -> list[Path]:
    base = target.resolve()
    planned: dict[Path, None] = {}
    for folder in map(Path, folders):
        for relative in (*reversed(folder.parents[:-1]), folder):
            path = target / relative
            if path.exists() and not path.is_dir():
                raise ConflictError(str(path), relative.as_posix(), _FOLDER_CONFLICT)
            if not path.is_dir():
                if not path.resolve().is_relative_to(base):
                    raise ConflictError(str(path), relative.as_posix(), _FOLDER_ESCAPE)
                planned[path] = None
    return list(planned)


def render_config(
    name: str, ruleset: Ruleset, dccs: Sequence[str], ruleset_file: str | None = None
) -> str:
    """Render project TOML with each requested DCC enabled once in order."""
    fields = {
        "name": name,
        "ruleset": ruleset.name,
        "ruleset_version": ruleset.version,
    }
    if ruleset_file is not None:
        fields["ruleset_file"] = ruleset_file
    version = ".".join(map(str, SCHEMA_VERSION))
    text = f'[pipeline]\nschema_version = "{version}"\n\n[project]\n'
    text += "".join(
        f"{key} = {json.dumps(value, ensure_ascii=False)}\n" for key, value in fields.items()
    )
    return text + "".join(f"\n[dcc.{dcc}]\nenabled = true\n" for dcc in dict.fromkeys(dccs))


def _create_folders(target: Path, folders: list[Path], paths: CreatedPaths) -> None:
    for folder in folders:
        try:
            paths.mkdir(folder)
        except FileExistsError as error:
            raise ConflictError(
                str(folder), folder.relative_to(target).as_posix(), _FOLDER_CONFLICT
            ) from error


def add_missing_folders(
    target: Path, ruleset: str | None, *, dry_run: bool = False
) -> CommandResult:
    """Create the ruleset folders an existing project lacks, leaving pipeline.toml untouched."""
    config = target / CONFIG_FILENAME
    if not config.is_file():
        raise ConfigError(str(config), CONFIG_FILENAME, "not found; run init without --add-missing")
    project = load_config(config)
    resolved = resolve_project_ruleset(ruleset, project, str(config))
    folders = _plan_folders(target, resolved.folders)
    if not dry_run:
        with CreatedPaths() as paths:
            _create_folders(target, folders, paths)
    created = list(map(str, folders))
    action = "would create" if dry_run else "created"
    return CommandResult(
        0,
        "\n".join(f"{action} {path}" for path in created) or "nothing to add",
        {"dry_run": dry_run, "created": created},
    )


def init_project(
    target: Path,
    name: str,
    ruleset: str,
    dccs: Sequence[str],
    *,
    dry_run: bool = False,
) -> CommandResult:
    """Validate and plan project configuration, then create it unless dry running."""
    resolved = resolve_ruleset(ruleset)
    ruleset_file = None
    if is_ruleset_path(ruleset):
        file = Path(ruleset).resolve()
        try:
            ruleset_file = Path(os.path.relpath(file, target.resolve())).as_posix()
        except ValueError:
            ruleset_file = file.as_posix()
    text = render_config(name, resolved, dccs, ruleset_file)
    parse_config(text, "--name")
    config = target / CONFIG_FILENAME
    if target.exists() and not target.is_dir():
        raise ConflictError(str(target), "target", "not a directory")
    conflict = ConflictError(str(config), CONFIG_FILENAME, "already exists; nothing was written")
    if config.exists() or config.is_symlink():
        raise conflict
    folders = _plan_folders(target, resolved.folders)
    created = [] if target.exists() else [str(target)]
    created.extend(map(str, folders))
    created.append(str(config))
    if not dry_run:
        with CreatedPaths() as paths:
            paths.mkdir(target)
            _create_folders(target, folders, paths)
            try:
                with paths.create_file(config) as stream:
                    stream.write(text)
            except FileExistsError as error:
                raise conflict from error
    action = "would create" if dry_run else "created"
    return CommandResult(
        0,
        "\n".join(f"{action} {path}" for path in created),
        {"dry_run": dry_run, "created": created},
    )
