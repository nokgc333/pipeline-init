import errno
import json
from pathlib import Path

from pipeline_init.errors import BumpInputError, ConflictError
from pipeline_init.output import CommandResult
from pipeline_init.rollback import CreatedPaths
from pipeline_init.schemas import load_schema


def export_schema(name: str, *, output: Path | None = None) -> CommandResult:
    text = json.dumps(load_schema(name), indent=2, ensure_ascii=False) + "\n"
    if output is None:
        return CommandResult(0, text)
    try:
        with CreatedPaths() as created, created.create_file(output) as stream:
            stream.write(text)
    except FileExistsError as error:
        raise ConflictError(str(output), "file", "already exists; nothing was written") from error
    except OSError as error:
        if (
            isinstance(
                error, (NotADirectoryError, PermissionError, IsADirectoryError, FileNotFoundError)
            )
            or error.errno == errno.ENAMETOOLONG
        ):
            raise BumpInputError(str(output), "file", str(error)) from error
        raise
    return CommandResult(0, f"Wrote {output}", {"name": name, "path": str(output)})
