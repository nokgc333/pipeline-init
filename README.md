# pipeline-init
English | [日本語](README.ja.md)

![CI](https://github.com/nokgc333/pipeline-init/actions/workflows/ci.yml/badge.svg)

Project scaffolding, naming-convention checks and safe version bumps for game pipelines (Unreal Engine, Houdini, Blender).

## Status

Beta features are complete except for verification inside real DCCs. Project initialization,
file checks, version bumps, diagnosis, schema export, and the shared configuration reader work today.
v1.0 is targeted for late December 2026.

Implemented:

- `doctor`: collect configuration and project health problems without writing.
- `schema`: print or exclusively create a bundled JSON Schema document.
- `bump`: preview the next version or copy it with `--apply`.
- `check`: check file naming, placement, case collisions, and portability without writing files.
- `init`: create folders and `pipeline.toml`, preview with `--dry-run`, or add missing folders with `--add-missing`.
- Bundled `game-ue` and `generic` rulesets, plus custom TOML rulesets. Rulesets support naming templates, folder layouts, placement rules, and exclusion globs.
- Optional `project.ruleset_file` for custom rulesets. Loading checks the recorded ruleset name and version. A major mismatch is an error; other version differences produce a warning.
- Public Python API to load projects, format and parse names, read DCC settings, and query placement and exclusions.
- Bundled JSON Schemas for project configuration and rulesets. Runtime validation also checks constraints that schemas cannot express.
- Safety checks, rollback on write failure, and immutable loaded configuration. No runtime dependencies; Python 3.11 or newer is required.

Houdini, Unreal Engine, and Blender adapters are built in; third-party adapters are also supported.

## Quickstart

Install [uv](https://docs.astral.sh/uv/). The package is not on PyPI yet, so uv installs it from this repository.
Run these commands from a scratch directory where `sample-game` does not exist.

```sh
uvx --from git+https://github.com/nokgc333/pipeline-init pipeline-init init sample-game --name sample-game --ruleset game-ue --dcc unreal
cat sample-game/pipeline.toml
```
The `init` output below is trimmed. The following block is the created configuration.

```text
created sample-game
created sample-game/assets
...
created sample-game/pipeline.toml
```

```toml
[pipeline]
schema_version = "1.0"

[project]
name = "sample-game"
ruleset = "game-ue"
ruleset_version = "0.4.0"

[dcc.unreal]
enabled = true
```

## Check files

After the quickstart, run from inside `sample-game`. Global options precede `check`.
Only file names are checked, so these files do not need to exist.

```sh
pipeline-init check assets/tree_model_v001.blend
pipeline-init --format json check assets/tree_model_v001.blend
```

The first command prints `No problems found` and exits with code `0`.
Choose exactly one input source: `PATH...`, `--stdin`, or `--all`.
`--stdin` reads newline-separated paths relative to the current directory or absolute paths;
add `-z` for NUL-separated paths, preserving embedded newlines. Empty items are skipped.
`--all` scans from the discovered project root, even when run from a subdirectory.
It skips hidden, excluded, and symlinked directories. File symlinks are checked by name.
An unreadable directory stops the scan with exit code `3`.

For example, with `game-ue`, this command exits with code `1` and includes the suggestion below.
Suggestions pass the same checks and do not match another input path. Files are not renamed.

```sh
pipeline-init check assets/props/Tree_Model_v3.blend
```

```text
  suggestion: assets/props/tree_model_v003.blend
```

For a pre-commit check, run from the Git repository root inside the project:

```sh
git diff --cached --name-only --diff-filter=d -z | pipeline-init check --stdin -z
```

## Exceptions

Create `pipeline-exceptions.toml` beside `pipeline.toml` in the project root:

```toml
[[exception]]
path = "source/vendor/**"
rule = "PI-N001"
reason = "Marketplace asset"
approver = "TA name"
# Optional inclusive expiry; omit it for an exception without an expiry.
# expires = 2027-03-31
```

```sh
pipeline-init check source/vendor/Tree_Model_v3.blend
```

With `game-ue`, the same command reports `PI-N001` without this file and prints
`No problems found` with it.
An absent file means no exceptions. Paths use the same POSIX glob syntax as ruleset
`exclude`; matching covers the full path from the project root, so `Bad.blend` matches only the root file;
use `dir/**` for descendants and `**/*.blend` for any depth.
Each entry can suppress only its selected rule: `PI-N001`, `PI-P001`, `PI-C001`,
`PI-L001`, or `PI-K001`. Other violations remain visible.
Both `reason` and `approver` must contain non-whitespace text; an unreviewed entry
keeps the original violation and adds error `PI-X001`.
The approver is a recorded name, not an authenticated identity.
An optional TOML local date `expires` is valid through that day; afterward, violations return.
Only `check --all` reports unused active exceptions as warning `PI-X002`.
Warnings appear in human and JSON output; warnings alone exit with code `0`.

## Baseline

Record existing violations so only new errors fail. In a fresh `game-ue` project,
run from the project root:

```sh
touch source/Tree_Model_v3.blend
pipeline-init check --all --write-baseline
pipeline-init check --all
touch source/Rock_Model_v3.blend
pipeline-init check --all
```

The write prints `Wrote baseline with 1 entries` and exits `0`.
The next check shows the legacy violation with `[baselined]`, prints
`0 errors, 1 baselined`, and exits `0`. After adding the new violation,
the final check prints `1 errors, 1 baselined` and exits `1`.
Use a folder with a placement rule: `assets/vendor` has none and reports nothing.

- Commit `.pipeline/baseline.json` to share the baseline with the team and CI.
- Exceptions apply first; the baseline matches exact project-relative path/rule pairs.
- `check --all --no-baseline` skips reading the baseline and reports all remaining errors.
- `--write-baseline` requires `--all` to avoid dropping entries for unchecked files;
  it cannot be combined with `--no-baseline`. It replaces the file safely, even when empty.
  Incomplete exceptions (`PI-X001`) prevent writing.
- Only `--all` reports resolved entries as `PI-B001` warnings. Run
  `check --all --write-baseline` again to remove them.

## Bump

This example was run in a fresh `game-ue` project. Start in a scratch directory,
then run:

```sh
pipeline-init init bump-demo --name bump-demo --ruleset game-ue
cd bump-demo
touch assets/props/tree_model_v001.blend \
  assets/props/tree_model_v002.blend assets/props/tree_model_v003.blend
pipeline-init bump assets/props/tree_model_v001.blend
pipeline-init bump assets/props/tree_model_v001.blend --apply
```

```text
Next: assets/props/tree_model_v004.blend
Created: assets/props/tree_model_v004.blend
```

The default is a dry run. `--apply` copies v001 into v004 and keeps all source versions,
so earlier work remains available. Only regular files in the same folder that match
all nonversion token values count; directories and symlinks do not count.
The next version is the largest integer version plus one, regardless of zero-padding.
Paths are relative to the current directory or absolute; project discovery and
`--ruleset R` resolution work as for `check`. Sources must be existing regular files,
with no source symlink or parent resolving outside the project.
Existing targets, including case-insensitive name collisions, are refused.
Copies stream in 1 MiB chunks, preserve permission bits, and get a new modification time.
A failed copy removes its partial target.

In custom rulesets, only tokens with `kind = "version"` accept `overflow = "grow"`
(the default) or `overflow = "fail"`. Names use the configured `width` as minimum
zero-padding: after v999, grow produces v1000; fail reports `version overflow`.
This setting affects bumping; `check` still accepts versions wider than `width`.

`pipeline-init --format json bump PATH` returns `source`, `next`, `version` (an integer),
and `applied` in the usual `result` envelope. Exit codes are `0` for success,
`2` for an unusable input or target (including overflow), `3` for configuration or
ruleset errors (including a file template without a version token), `4` for conflicts,
and `5` for internal errors. Dry runs and rejected operations write nothing.

## Doctor

After the quickstart, run from inside `sample-game`:

```sh
pipeline-init doctor
pipeline-init --format json doctor . --ruleset game-ue
```

`doctor [PATH]` searches for the nearest regular `pipeline.toml` file from PATH upward (default `.`).
It never writes. It collects problems in this order: project configuration, ruleset,
layout, exceptions, baseline, and enabled adapters. A failed check disables only dependent checks;
an explicit `--ruleset` is validated even if project loading fails.
Missing layout folders and adapter outputs suggest `pipeline-init init --add-missing`.
Conflicting adapter output types, symlinks, and paths resolving outside the project are errors;
`init --add-missing` would refuse them.
Incomplete exception reviews are errors; expired exceptions and missing baseline paths are warnings.
A newer schema minor version or a ruleset minor/patch difference is a warning.
A ruleset major difference is an error: the project must be updated, as required by `check`.
Unknown enabled adapter names are warnings; adapter loading or output validation failures are errors.

Human output escapes non-printable characters and lists one problem per line as
`severity: check: location: message`, followed by `N errors, M warnings`,
or `No problems found` for a clean project. JSON uses the normal envelope with
`result.problems` (`check`, `severity`, `location`, `message`) and `result.summary`
(`error`, `warning`). Ordering is stable by check, location, then message.
Errors exit `3`; warnings alone and clean projects exit `0`.

## Schema

Run in a scratch directory where `project.schema.json` does not exist:

```sh
pipeline-init schema project --output project.schema.json
pipeline-init schema ruleset
pipeline-init --format json schema project
```

`schema NAME` exports the bundled Draft 2020-12 document for `project` or `ruleset`.
Without `--output`, both formats print the schema itself, without an envelope.
`--output FILE` writes UTF-8 with LF newlines and prints `Wrote <path>`;
JSON mode uses the normal envelope with `result` containing `name` and `path`.
Relative paths start at the current directory. Parent folders must already exist (exit `2` otherwise).
Every existing destination, including directories and dangling symlinks, is refused (exit `4`).
Invalid output paths, permission failures, and overlong names exit `2`; other I/O failures exit `5`.
Failed writes remove the partial file. Success exits `0`.

## Adapters

Third-party packages register a zero-argument factory (a class or function) in their `pyproject.toml`:

```toml
[project.entry-points."pipeline_init.adapters"]
dummy = "dummy_adapter:factory"
```

The factory returns an adapter with `name = "dummy"` and these methods:

- `default_folders() -> tuple[str, ...]`: project-relative folders.
- `output_files(context: AdapterContext) -> tuple[OutputFile, ...]`: portable text files.
- `rule_defaults() -> Mapping[str, object]`: JSON-compatible naming defaults; not applied by `init` yet.

Import `AdapterContext` and `OutputFile(path, content)` from `pipeline_init.registry`.
Context contains only `project_name`, `ruleset_name`, and `ruleset_version`, without absolute paths.
Names match `[a-z][a-z0-9_-]{0,31}`. Paths use relative POSIX syntax, at most 200 characters,
without empty, `.` or `..` segments, backslashes, colons, or control characters.
Duplicate registrations and invalid outputs are rejected before writing.
After installing the package in the CLI's Python environment, select it with `--dcc dummy`.

Adapters are Python code from installed packages. When run inside an untrusted folder,
`python -m pipeline_init` can import adapters from distributions in the current directory
because of Python's `-m` behavior; the `pipeline-init` console script does not.

Adapters only generate folders and files; they never start a DCC.

### Built-in adapters

Select an adapter with `--dcc houdini`, `--dcc unreal`, or `--dcc blender`; repeat `--dcc` to combine them.
These outputs supplement the selected ruleset's folders.

- Houdini: creates `houdini/packages/` and `houdini/packages/pipeline_init.json`.
  Point `HOUDINI_PACKAGE_DIR` at `<project>/houdini/packages` before starting Houdini.
  The package sets `JOB` and `PIPELINE_INIT_PROJECT` to `$HOUDINI_PACKAGE_PATH/../..`,
  keeping the project relocatable.
- Unreal Engine: creates `Config/` and `Content/Blueprints/`, `Content/Characters/`,
  `Content/Environments/`, `Content/Materials/`, `Content/Props/`, `Content/Textures/`,
  plus `Config/pipeline-init-unreal.json` for `ue-import-validator`.
  The JSON contains content folders and asset prefixes; `check` does not enforce those prefixes.
- Blender: creates `blender/libraries/`, `blender/textures/`, and `blender/pipeline-init.json`.
  The JSON describes defaults that a tool or add-on reads, with paths relative to the project root.
  No startup script is generated and nothing executes in Blender.

`init` does not check generated files and folders against the ruleset when writing them.
If a custom ruleset's `[placement]` covers `houdini`, `Config`, `Content`, or `blender`,
`check --all` can report these outputs. For such rulesets, add top-level `exclude` globs:

```toml
exclude = ["Config/**", "houdini/**", "blender/**", "Content/**"]
```

Generated files are **not yet verified inside the real DCCs**; the author's checks are pending.
See [the manual adapter output check](docs/dcc-check.md#adapter-output-check).

`init` refuses existing output paths. `--dry-run` previews the same ordered writes.
`--add-missing` uses enabled DCCs in `pipeline.toml`, adds missing folders and adapter files,
and preserves existing regular files, including user edits. Output symlinks and directories are conflicts.

## Python API

Run this after the quickstart, from the same directory.
`load()` finds the nearest `pipeline.toml` in the starting directory or its parents.
`parse()` reads the final path component. Token values, including versions, are strings.

```sh
uv run --no-project --with git+https://github.com/nokgc333/pipeline-init python - <<'PYTHON'
import pipeline_init

project = pipeline_init.load("sample-game")
name = project.format(asset="tree", task="model", version="001", ext="blend")
print(name)
print(project.parse(name))
print(project.dcc("unreal").enabled)
print(project.ruleset.allowed_extensions("exports"))
print(project.ruleset.is_excluded("assets/backup/tree.blend"))
PYTHON
```

```text
tree_model_v001.blend
{'asset': 'tree', 'task': 'model', 'version': '001', 'ext': 'blend'}
True
('fbx', 'usd', 'abc')
True
```

## CLI reference

`init`, `check`, `bump`, `doctor`, and `schema` are available.
Global options go before the subcommand.

- `init [path]`: Create a project; path defaults to `.`. Requires `--name` and `--ruleset` unless using `--add-missing`.
- `check [--ruleset RULESET] PATH...`: Check one or more file paths without writing. Discover the project from the current directory upwards. Paths are relative to the current directory or absolute; files need not exist. Directories and paths outside the project are rejected.
- `doctor [PATH] [--ruleset R]`: Diagnose project health without writing; PATH defaults to `.`.
- `schema {project,ruleset} [--output FILE]`: Print a schema document or write a new file.
- `bump PATH [--apply] [--ruleset R]`: Preview the next version path; `--apply` copies it.
- `check --stdin`: Read file paths from standard input, separated by newlines. Strip one trailing CR per line and skip empty items. Cannot be combined with PATH or `--all`.
- `check --stdin -z`: Read NUL-separated paths instead of lines. `-z` requires `--stdin`.
- `check --all`: Check project files from the discovered root. Skip hidden, excluded, and symlinked directories; fail with exit code `3` if a directory cannot be listed. Cannot be combined with PATH or `--stdin`.
- `--name NAME`: Set the project name.
- `--ruleset RULESET`: Use `game-ue`, `generic`, or a TOML file path.
- `--dcc NAME`: Enable `houdini`, `unreal`, `blender`, or a discovered adapter in the configuration. Repeat for multiple DCCs.
- `--dry-run`: Show planned paths without writing.
- `--add-missing`: Add missing ruleset/adapter folders and adapter files to an existing project; preserve existing regular files. Leave `pipeline.toml` unchanged. An optional `--ruleset` overrides resolution, but its name must match `project.ruleset`; `--name` and `--dcc` are rejected.
- `--format {human,json}`: Global option; default is `human`.
- `--debug`: Global option; show tracebacks for unexpected errors.
- `--version`: Show the package version.
- `-h`, `--help`: Show help for the CLI or any subcommand.

`--format json` writes one JSON document to stdout for command results and handled errors.
It contains `schema_version`, `command`, `exit_code`, `result`, and `error`.
For `check`, `result` is an IF-003 `pipeline-report` with a UTC creation time, summary, and findings.
Human output lists findings followed by the error count, or `No problems found`.
`schema` without `--output` prints raw schema data even in JSON mode.
Diagnostics go to stderr. Argument errors and help use argparse text, even in JSON mode.

Exit codes:

- `0`: success; `doctor` has no errors (warnings are allowed).
- `1`: error findings from `check`.
- `2`: invalid command usage or arguments, an input that cannot be bumped, or an unusable schema output path.
- `3`: invalid configuration, ruleset, or adapter; `doctor` found errors.
- `4`: filesystem conflict; operation stopped to prevent overwrite or unsafe folder creation.
- `5`: unexpected internal error.

## Safety

- Initial configuration creation uses exclusive file access. Baseline updates use atomic replacement.
- Failed writes roll back paths created by that run. Existing paths and nonempty folders are kept; cleanup failures are attached to the error.
- Naming and ruleset folder checks reject unsafe paths and Windows names. Planned new folders must resolve inside the project root.
- Validated names and ruleset folder paths have UTF-8 limits of 255 bytes per segment and 4096 bytes per relative path.
- Loaded configuration and rulesets are immutable, including nested DCC and tool settings.

## Design

See [the design document](docs/design.md) for scope, architecture, implemented contracts, and planned interfaces.

## Development

See [DCC acceptance checks](docs/dcc-check.md) for manual bundled-Python verification.

Prerequisite: uv and Python 3.11 or newer. Run from the repository root.

```sh
uv sync
uv run pytest -q
uv run pytest --cov --cov-report=term-missing --cov-report=json
uv run python scripts/coverage_gate.py coverage.json --lines 90 --branches 80
uv run ruff check .
uv run mypy
```

## License

[MIT](LICENSE) © 2026 Naoki Kaneko.
