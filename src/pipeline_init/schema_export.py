import errno
import json
import os
from pathlib import Path

from pipeline_init.errors import BumpInputError, ConflictError
from pipeline_init.messages import msg
from pipeline_init.output import CommandResult
from pipeline_init.rollback import CreatedPaths
from pipeline_init.schemas import load_schema


def export_schema(name: str, *, output: Path | None = None) -> CommandResult:
    text = json.dumps(load_schema(name), indent=2, ensure_ascii=False) + "\n"
    if output is None:
        return CommandResult(0, text)
    conflict = ConflictError(str(output), "file", msg("init.exists"))
    # Windows reports a directory as PermissionError and may follow a dangling link, so look first.
    if os.path.lexists(output):
        raise conflict
    try:
        with CreatedPaths() as created, created.create_file(output) as stream:
            stream.write(text)
    except FileExistsError as error:
        raise conflict from error
    except OSError as error:
        if (
            isinstance(
                error, (NotADirectoryError, PermissionError, IsADirectoryError, FileNotFoundError)
            )
            or error.errno == errno.ENAMETOOLONG
        ):
            raise BumpInputError(str(output), "file", str(error)) from error
        raise
    return CommandResult(0, msg("schema.wrote", path=output), {"name": name, "path": str(output)})
