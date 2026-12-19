"""Block Perforce submits whose surviving depot file names fail project checks."""

import argparse
import io
import marshal
import shlex
import subprocess
from collections.abc import Sequence

IGNORED_ACTIONS = frozenset({"delete", "move/delete", "purge", "archive"})


def _command(value: str) -> list[str]:
    command = shlex.split(value, posix=True)
    if not command:
        raise ValueError("empty command")
    return command


def _paths(data: bytes, root: str) -> list[str]:
    stream = io.BytesIO(data)
    paths = []
    prefix = root.rstrip("/") + "/"
    if not data:
        raise ValueError("empty describe output")
    while stream.tell() < len(data):
        record = marshal.load(stream)
        if not isinstance(record, dict):
            raise ValueError("describe record is not a mapping")
        fields = {}
        for key, value in record.items():
            if not isinstance(key, (str, bytes)) or not isinstance(value, (str, bytes)):
                raise ValueError("describe fields must be text")
            name = key.decode("utf-8") if isinstance(key, bytes) else key
            fields[name] = value.decode("utf-8") if isinstance(value, bytes) else value
        if fields.get("code") == "error":
            raise ValueError("describe returned an error record")
        for key, path in fields.items():
            if key.startswith("depotFile") and key[len("depotFile") :].isdigit():
                action = fields.get("action" + key[len("depotFile") :])
                if not action:
                    raise ValueError("describe file is missing its action")
                if action not in IGNORED_ACTIONS and path.startswith(prefix):
                    paths.append(path[len(prefix) :])
    return paths


def _failure(command: str, error: object) -> int:
    detail = " ".join(str(error).splitlines())
    print(f"pipeline-init trigger: {command}: {detail}")
    return 1


def main(argv: Sequence[str] | None = None) -> int:
    """Check a submitted changelist and return one on findings or operational failures."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--changelist", required=True)
    parser.add_argument("--depot-root", required=True)
    parser.add_argument("--project-dir", required=True)
    parser.add_argument("--p4", default="p4")
    parser.add_argument("--pipeline-init", default="pipeline-init")
    args = parser.parse_args(argv)
    try:
        p4 = _command(args.p4)
        result = subprocess.run(
            [*p4, "-G", "describe", "-s", args.changelist], capture_output=True, check=False
        )
        if result.returncode:
            return _failure("p4", f"exited {result.returncode}")
        paths = _paths(result.stdout, args.depot_root)
    except (OSError, ValueError, EOFError, TypeError) as error:
        return _failure("p4", error)
    if not paths:
        return 0
    try:
        checker = _command(args.pipeline_init)
        result = subprocess.run(
            [*checker, "check", "--stdin", "-z"],
            input=("\0".join(paths) + "\0").encode("utf-8"),
            cwd=args.project_dir,
            capture_output=True,
            check=False,
        )
    except (OSError, ValueError) as error:
        return _failure("pipeline-init", error)
    if result.returncode == 1:
        print((result.stdout + result.stderr).decode("utf-8", errors="replace"), end="")
        return 1
    if result.returncode != 0:
        return _failure("pipeline-init", f"exited {result.returncode}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
