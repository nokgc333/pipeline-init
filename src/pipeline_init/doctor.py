import warnings
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Literal

from pipeline_init.config.baseline import load_baseline
from pipeline_init.config.exceptions import EXCEPTIONS_FILENAME, load_exceptions
from pipeline_init.config.project import (
    CONFIG_FILENAME,
    DCC_NAMES,
    ConfigError,
    ConfigWarning,
    ProjectConfig,
    find_config,
    load_config,
)
from pipeline_init.config.rulesets import (
    Ruleset,
    RulesetError,
    resolve_project_ruleset,
    resolve_ruleset,
)
from pipeline_init.errors import PipelineInitError
from pipeline_init.output import CommandResult, safe_text
from pipeline_init.registry import AdapterContext, adapter_names, load_adapter, plan_outputs

_CHECKS = ("project", "ruleset", "layout", "exceptions", "baseline", "adapters")
_INPUT_ERRORS = (PipelineInitError, OSError, ValueError, RecursionError, RuntimeError)


@dataclass(frozen=True)
class Problem:
    check: str
    severity: Literal["error", "warning"]
    location: str
    message: str


def _failure(check: str, error: Exception, path: Path | str) -> Problem:
    if isinstance(error, PipelineInitError):
        return Problem(check, "error", error.location, error.reason)
    return Problem(check, "error", str(path), str(error))


def _resolve(
    value: str | None, config: ProjectConfig, path: Path
) -> tuple[Ruleset, Problem | None]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", ConfigWarning)
        try:
            return resolve_project_ruleset(value, config, str(path)), None
        except RulesetError as error:
            if error.location != "project.ruleset_version":
                raise
            problem = _failure("ruleset", error, path)
    selected = value
    if selected is None and config.ruleset_file is not None:
        selected = str(path.parent / config.ruleset_file)
    if selected is None:
        selected = config.ruleset
    return resolve_ruleset(selected), problem


def _layout(root: Path, resolved: Ruleset) -> list[Problem]:
    problems = []
    for folder in resolved.folders:
        path = root / folder
        try:
            if not path.exists():
                problems.append(
                    Problem(
                        "layout",
                        "warning",
                        folder,
                        "missing folder; run pipeline-init init --add-missing",
                    )
                )
            elif not path.is_dir():
                problems.append(Problem("layout", "error", folder, "exists but is not a directory"))
        except _INPUT_ERRORS as error:
            problems.append(Problem("layout", "error", folder, str(error)))
    return problems


def _exceptions(root: Path) -> list[Problem]:
    problems = []
    for item in load_exceptions(root / EXCEPTIONS_FILENAME):
        location = f"exception[{item.index}]"
        if not item.reason.strip() or not item.approver.strip():
            problems.append(
                Problem(
                    "exceptions",
                    "error",
                    location,
                    f"Exception for {item.path!r} needs a non-empty reason and approver",
                )
            )
        if item.expires is not None and item.expires < date.today():
            problems.append(
                Problem(
                    "exceptions",
                    "warning",
                    location,
                    f"Exception for {item.path!r} expired on {item.expires}",
                )
            )
    return problems


def _baseline(root: Path) -> list[Problem]:
    problems = []
    for item in load_baseline(root):
        try:
            if not (root / item.path).exists():
                problems.append(
                    Problem(
                        "baseline",
                        "warning",
                        item.path,
                        f"path no longer exists (rule {item.rule_id})",
                    )
                )
        except _INPUT_ERRORS as error:
            problems.append(Problem("baseline", "error", item.path, str(error)))
    return problems


def _adapters(root: Path, config: ProjectConfig, resolved: Ruleset | None) -> list[Problem]:
    problems = []
    available = adapter_names()
    for name, dcc in config.dcc.items():
        if not dcc.enabled:
            continue
        location = f"dcc.{name}"
        if name not in available and name not in DCC_NAMES:
            problems.append(Problem("adapters", "warning", location, "no registered adapter"))
            continue
        try:
            adapter = load_adapter(name)
            if resolved is None:
                continue
            context = AdapterContext(config.name, resolved.name, resolved.version)
            plan = plan_outputs(adapter, context)
        except _INPUT_ERRORS as error:
            problems.append(_failure("adapters", error, location))
            continue
        folders = dict.fromkeys(
            parent.as_posix()
            for output in (*plan.folders, *(file.path for file in plan.files))
            for parent in reversed(Path(output).parents[:-1])
        )
        folders.update(dict.fromkeys(plan.folders))
        outputs = [(folder, True) for folder in folders]
        outputs.extend((file.path, False) for file in plan.files)
        for output, directory in outputs:
            path = root / output
            try:
                reason = None
                if path.is_symlink():
                    reason = "is a symlink"
                elif not path.resolve().is_relative_to(root.resolve()):
                    reason = "resolves outside the project root"
                elif not path.exists():
                    if output in plan.folders or not directory:
                        problems.append(
                            Problem(
                                "adapters",
                                "warning",
                                output,
                                "missing adapter output; run pipeline-init init --add-missing",
                            )
                        )
                    continue
                elif directory and not path.is_dir():
                    reason = "exists but is not a directory"
                elif not directory and not path.is_file():
                    reason = "exists but is not a regular file"
                if reason is not None:
                    problems.append(
                        Problem(
                            "adapters",
                            "error",
                            output,
                            f"{reason}; init --add-missing would refuse",
                        )
                    )
            except _INPUT_ERRORS as error:
                problems.append(_failure("adapters", error, output))
    return problems


def doctor(path: Path = Path("."), *, ruleset: str | None = None) -> CommandResult:
    problems: list[Problem] = []
    config = None
    config_path = None
    resolved = None
    root = None
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ConfigWarning)
        try:
            config_path = find_config(path)
            root = config_path.parent
            config = load_config(config_path)
        except _INPUT_ERRORS as error:
            problem = _failure("project", error, config_path or path)
            if isinstance(error, ConfigError) and error.location == CONFIG_FILENAME:
                problem = Problem(
                    "project",
                    "error",
                    CONFIG_FILENAME,
                    f"no pipeline.toml found from {path} upward",
                )
            problems.append(problem)
        problems.extend(
            Problem("project", "warning", "pipeline.schema_version", str(item.message))
            for item in caught
        )
    try:
        if config is not None and config_path is not None:
            resolved, version_error = _resolve(ruleset, config, config_path)
            if version_error is not None:
                problems.append(version_error)
            elif config.ruleset_version != resolved.version:
                problems.append(
                    Problem(
                        "ruleset",
                        "warning",
                        "project.ruleset_version",
                        f"recorded version {config.ruleset_version} "
                        f"differs from loaded version {resolved.version}",
                    )
                )
        elif ruleset is not None:
            resolved = resolve_ruleset(ruleset)
    except _INPUT_ERRORS as error:
        problems.append(_failure("ruleset", error, config_path or ruleset or path))
    if root is not None:
        if resolved is not None:
            problems.extend(_layout(root, resolved))
        for check, inspect in (("exceptions", _exceptions), ("baseline", _baseline)):
            try:
                problems.extend(inspect(root))
            except _INPUT_ERRORS as error:
                problems.append(
                    _failure(
                        check,
                        error,
                        root
                        / (
                            EXCEPTIONS_FILENAME
                            if check == "exceptions"
                            else ".pipeline/baseline.json"
                        ),
                    )
                )
        if config is not None:
            problems.extend(_adapters(root, config, resolved))
    problems.sort(key=lambda item: (_CHECKS.index(item.check), item.location, item.message))
    errors = sum(item.severity == "error" for item in problems)
    warning_count = sum(item.severity == "warning" for item in problems)
    lines = [
        safe_text(f"{item.severity}: {item.check}: {item.location}: {item.message}")
        for item in problems
    ]
    lines.append(f"{errors} errors, {warning_count} warnings" if problems else "No problems found")
    return CommandResult(
        3 if errors else 0,
        "\n".join(lines),
        {
            "problems": [asdict(item) for item in problems],
            "summary": {"error": errors, "warning": warning_count},
        },
    )
