# pipeline-init
English | [日本語](https://github.com/nokgc333/pipeline-init/blob/main/README.ja.md)

![CI](https://github.com/nokgc333/pipeline-init/actions/workflows/ci.yml/badge.svg)

Project scaffolding, naming-convention checks and safe version bumps for game pipelines (Unreal Engine, Houdini, Blender).

## Status

1.0.0 is the first stable release. All planned v1.0 features are implemented:
`init`, `check`, `bump`, `doctor`, `schema`, exclusions, exceptions, baselines,
the Houdini, Unreal Engine, and Blender adapters, the shared configuration reader, JSON output,
version-control integration examples, and English and Japanese command messages and configuration error reasons.
IF-001 through IF-005 and the public Python API are frozen for 1.x within the scope defined in
[Interface stability (1.x)](https://github.com/nokgc333/pipeline-init/blob/main/docs/design.md#interface-stability-1x).

The smoke script passed headlessly in Blender 4.5.3 and Houdini 22.0.508.
Blender adapter output was checked using the published 1.0.0 wheel from PyPI; downstream tools remain unverified.
Perforce was checked once on a local Helix Core 2026.2 server; other setups remain unverified.
Unreal Engine 5.5.4 smoke and adapter output were checked headlessly on 2026-12-26 with a release-branch 1.0.1 wheel on one macOS machine; 5.4, a GUI session, and downstream JSON consumption remain unverified.
Houdini 20.5 and a Houdini GUI session remain pending.
Automated Perforce tests use a fake `p4`.
Unreal Engine 5.1 ships Python 3.9.7, below the supported range.
See the [DCC acceptance records](https://github.com/nokgc333/pipeline-init/blob/main/docs/dcc-check.md) for the tested checkouts, wheels, and scope,
and [Known gaps](https://github.com/nokgc333/pipeline-init/blob/main/docs/traceability.md#known-gaps) for remaining verification limits.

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

Install [uv](https://docs.astral.sh/uv/).
Run these commands from a scratch directory where `sample-game` does not exist.

```sh
uvx pipeline-init init sample-game --name sample-game --ruleset game-ue --dcc unreal
cd sample-game
uvx pipeline-init check assets/props/Tree_Model_v3.blend
```

The `init` output is trimmed here:

```text
created sample-game
created sample-game/assets
...
created sample-game/pipeline.toml
```

The `check` command finds the badly named file, prints a suggestion, and exits with code `1`.
Only file names are checked, so the file does not need to exist:

```text
assets/props/Tree_Model_v3.blend: PI-N001 File name does not match the template {asset}_{task}_v{version}.{ext}
  suggestion: assets/props/tree_model_v003.blend
1 errors
```

![Terminal output of the quickstart: init, a failing check with a suggestion, then a passing check](https://raw.githubusercontent.com/nokgc333/pipeline-init/main/docs/images/quickstart.svg)

Use the suggested name and the same command prints `No problems found` with exit code `0`.
The configuration that `init` created is `sample-game/pipeline.toml`:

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

## Language

Human command output supports English and Japanese. Examples outside this section show English.

- A nonempty `PIPELINE_INIT_LANG` takes precedence over OS settings. Otherwise the first
  nonempty `LC_ALL`, `LC_MESSAGES`, or `LANG` decides. `LANGUAGE` is not read.
- All four variables use the same rule: lowercase the value, remove `.encoding` and
  `@modifier`, then take the language before `_` or `-`. Only `ja` or `japanese` selects
  Japanese; every other language selects English. Thus `ja`, `ja_JP`, `ja_JP.UTF-8`,
  `ja_JP.eucJP`, `ja-JP`, `ja@x`, and `japanese` select Japanese; `jav_ID`, `jam_JM`,
  `jaa`, `en_US`, `C`, and `POSIX` select English.
- On Windows, when all four variables are unset or empty, the Windows display language
  decides via `GetUserDefaultUILanguage`, independently of the regional format.
  If language detection fails, the default is English.
- For each human output (stdout text, stderr error line, or argparse error), Japanese is
  used only if that entire rendering can be strictly encoded by the destination stream.
  Otherwise that output is rendered in English. UTF-8, cp932, and euc-jp retain Japanese;
  ASCII, Latin-1, and cp1252 fall back to English. An unspecified encoding uses UTF-8.
  Unencodable path characters are still escaped.
- JSON output, reports (IF-002/IF-003), raw schemas, Python API values, and exception strings
  stay English. Paths, rule IDs, options, and command names are unchanged.
- Argparse help, usage, and its own argument diagnostics stay English. Argparse error text
  is unchanged except that control characters are escaped. Application-written
  argument reasons are translated.
- Configuration, ruleset, token, naming, template, baseline, and exception errors are
  translated, as are adapter and operation errors. Third-party details such as TOML/JSON
  parser messages, OS error strings, and adapter messages stay as supplied.
  Python warnings stay English. `doctor` translates schema-minor warnings it captures.

After the quickstart, inside `sample-game`, this command exits `0`:

```sh
PIPELINE_INIT_LANG=ja pipeline-init check assets/tree_model_v001.blend
```

```text
問題は見つかりませんでした
```

An unknown ruleset produces a Japanese error and exits `3`:

```sh
PIPELINE_INIT_LANG=ja pipeline-init check assets/tree_model_v001.blend --ruleset missing
```

```text
error: missing: ruleset: 不明な同梱ルールセット。使用可能: game-ue, generic
```

## Check files

After the quickstart, run from inside `sample-game`. Global options precede `check`.
The sections below write `pipeline-init`; with `uvx`, prefix each command with `uvx`, or install once
with `uv tool install pipeline-init`.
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

As the quickstart showed, with `game-ue` this command exits with code `1` and includes the suggestion below.
Suggestions pass the same checks and do not match another input path. Files are not renamed.

```sh
pipeline-init check assets/props/Tree_Model_v3.blend
```

```text
  suggestion: assets/props/tree_model_v003.blend
```

For a pre-commit check, run in Bash from the Git repository root inside the project:

```sh
set -o pipefail
git diff --cached --name-only --diff-filter=d -z | pipeline-init check --stdin -z
```

## Version control integration

### pre-commit

Install pre-commit 3.2.0 or newer separately and add this `.pre-commit-config.yaml` to your Git repository.
The hook environment requires Python 3.11+; set `language_version: python3.11` on each hook
in your configuration if needed.
`v1.0.1` is the latest release at the time of writing; use the release tag you want to pin.

```yaml
repos:
  - repo: https://github.com/nokgc333/pipeline-init
    rev: v1.0.1 # Use a released tag
    hooks:
      - id: pipeline-init-check
      - id: pipeline-init-check-all
```

```sh
pre-commit install
pre-commit run --hook-stage manual
```

The staged hook receives existing staged files and symlinks as arguments, relative to the Git root;
it does not read stdin. The manual hook scans the whole project without filename arguments.
Both run with the Git root as cwd. `pipeline.toml` must be at that root or reachable upward
from it, with any custom ruleset available there. A project nested below the Git root
is not discovered. Filenames beginning with `-` are rejected by the argument parser
(exit `2`), so the staged hook fails closed.

In an emergency, `SKIP=pipeline-init-check git commit` skips just the staged hook.
Whether to allow `git commit --no-verify` is the team's decision; it bypasses Git hooks.
For a broken CLI, NFR-001 recovery is to remove the hook entry from the configuration
or run `pre-commit uninstall`. Restore it after fixing the CLI.

### GitHub Actions

Copy [the workflow example](https://github.com/nokgc333/pipeline-init/blob/main/examples/github-actions/pipeline-init.yml) into your project's
`.github/workflows/`. It is inactive here and does not change this repository's CI.
Run it from a Git root where the project configuration is discoverable upward.
Checkout and setup-uv use the same pinned SHAs and version comments as our CI;
keep the actions pinned when updating them.
The PR job fetches full history and passes `github.base_ref` through `BASE_REF` in `env`,
never through script interpolation. The weekly and manual jobs scan all files.
The equivalent Bash commands below require `BASE_REF` to name the PR's base branch.
`pipefail` makes a failed diff block the check:

```sh
set -o pipefail
git diff --name-only -z --diff-filter=d "origin/${BASE_REF}...HEAD" | \
  uvx pipeline-init check --stdin -z
uvx pipeline-init check --all
```

Unpinned installs track the latest release. For reproducibility, pin the version with
`uvx pipeline-init@1.0.1`.
The changed-files test uses a temporary Git repository and pipes the diff into
`python -B -m pipeline_init check --stdin -z`: valid names exit `0`, invalid names exit `1`,
and deleted invalid names are excluded. Remote installation and hosted Actions require
network access; the local equivalent tests do not verify those services.

### Perforce

Copy [submit_trigger.py](https://github.com/nokgc333/pipeline-init/blob/main/examples/perforce/submit_trigger.py) to the server.
Install Python 3.11+ and the CLI there. Join the wrapped lines with spaces to make
one triggers-table entry:

```text
pipeline-init change-submit //depot/game/...
  "python3 /opt/triggers/submit_trigger.py --changelist %changelist%
  --depot-root //depot/game/ --project-dir /opt/pipeline-project"
```

The first field, `pipeline-init`, names the trigger; the second is the `change-submit` type.
The server has no workspace: `/opt/pipeline-project` holds a copy of `pipeline.toml`
and any custom ruleset. Only names are checked; depot files need not exist locally.
The trigger runs `p4 -G describe -s <changelist>` and reads all marshal records.
It ignores `delete`, `move/delete`, `purge`, and `archive`, and accepts only paths
under the `//depot/game/` component prefix, excluding `//depot/game2/`.
The root must start with `//`; a trailing `/` and a trailing `...` are optional.
Matching is case-sensitive: on case-insensitive servers, spell the root as the server stores it.
It decodes only `%40`, `%23`, `%2A`, and `%25` in depot paths, once, before matching
and building relative paths (`%2540` becomes `%40`).
It strips that prefix and sends `/`-separated relative paths with NUL delimiters to
`pipeline-init check --stdin -z` with the project directory as cwd.
Embedded newlines remain part of one name; NUL cannot occur in depot filenames.

`--p4` defaults to `p4`; `--pipeline-init` defaults to `pipeline-init`.
Both accept command strings split using POSIX `shlex` quoting, including on Windows,
and run as argument lists without a shell. When invoked by hand or from a wrapper, they accept
command strings such as `--p4 "p4 -p <port> -u svc_pipeline"` or `--pipeline-init "uvx pipeline-init@1.0.1"`.
A trigger-table entry could not carry an argument value containing spaces with the two quoting
forms tried on the tested server (single quotes and backslash-escaped double quotes);
Perforce's `%quote%` trigger variable was not tried. As a workaround, point `--p4` and
`--pipeline-init` at executable wrapper paths without spaces (a shebang line, the executable bit,
and absolute paths to `p4` or `uvx` are needed). A wrapper can run `p4 -p <port> -u svc_pipeline "$@"`.
A wrapper running `uvx pipeline-init@1.0.1 "$@"` was **not tested** under a server, and a cold `uvx`
start that exceeds `--timeout` blocks every submission; prefer an installed `pipeline-init` by
absolute path. `%serverport%` expansion was not separately verified; the tested wrapper hard-coded the port.
Authentication: the test server required a login (security level 1) and the trigger's `p4` found the
ticket through `P4TICKETS` inherited from the `p4d` environment. Use a dedicated service user whose
ticket stays valid (for example, a group with an unlimited Timeout); the expiry behavior and this
advice were not tested. The trigger fails closed: if the ticket expires or becomes invalid, every
submission under the trigger path is blocked until it is renewed or the trigger line is removed.
`--timeout SECONDS` accepts a positive finite number (default `60`) for each subprocess.
Timeouts block submission. The checker inherits the environment with `PYTHONUTF8=1`.
An empty change, only ignored actions, or checker exit `0` allows submission.
If surviving files exist but none matches the depot root, submission is blocked as a
misconfigured root. Checker exit `1` shows its output
on stdout and blocks submission. Other checker exits, missing commands, failed p4 calls,
and invalid marshal output block with one `pipeline-init trigger:` diagnostic line.
Describe error records include their data flattened and truncated to 200 characters;
a nonzero p4 exit includes its first stderr line when present.
For NFR-001 emergency recovery, admins remove the trigger line until the CLI is repaired.

Tests invoke a fake p4 through `python -B`, producing real `marshal.dumps` output,
and run the actual CLI against a temporary project with no depot files.
On 2026-12-22, the published 1.0.0 wheel and trigger from `main` d674da8 were checked once
against a throwaway local Helix Core 2026.2 server on macOS arm64. Valid submissions, naming
rejections, mixed changes, delete-only changes, trigger-path exclusion, missing-command rejection,
and recovery by removing the trigger were checked; see [Perforce check](https://github.com/nokgc333/pipeline-init/blob/main/docs/dcc-check.md#perforce-check).
Production, LDAP/SSO, other server versions, Windows, case-insensitive servers, non-ASCII names,
and very large changes remain unverified.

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

The Houdini package was checked with Houdini 22.0.508's `hython`: `JOB` and `PIPELINE_INIT_PROJECT` resolve to
the project root, also after the project is moved and `HOUDINI_PACKAGE_DIR` is updated.
The variable must be in the real process environment; setting it in `houdini.env` does not load the package.
The Steam edition GUI remains pending because terminal exports did not reach it and the tested Steam launch option failed.
Blender 4.5.3 LTS background mode was checked with the published 1.0.0 wheel from PyPI:
generated files, relative folder paths, no startup script, and unchanged `use_relative_paths`.
No real add-on or tool consuming the Blender JSON was verified; none is shipped, and the JSON alone does not configure Blender.
Unreal Engine 5.5.4 smoke and adapter output were checked headlessly on 2026-12-26 with a release-branch 1.0.1 wheel on one macOS machine; 5.4, a GUI session, and downstream JSON consumption remain unverified.
Houdini 20.5 and a Houdini GUI session remain pending.
See [the manual adapter output check](https://github.com/nokgc333/pipeline-init/blob/main/docs/dcc-check.md#adapter-output-check).

`init` refuses existing output paths. `--dry-run` previews the same ordered writes.
`--add-missing` uses enabled DCCs in `pipeline.toml`, adds missing folders and adapter files,
and preserves existing regular files, including user edits. Output symlinks and directories are conflicts.

## Python API

Run this after the quickstart, from the directory that contains `sample-game` (`cd ..` first).
`load()` finds the nearest `pipeline.toml` in the starting directory or its parents.
`parse()` reads the final path component. Token values, including versions, are strings.

```sh
uv run --no-project --with pipeline-init python - <<'PYTHON'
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
- `--format {human,json}`: Global option; default is `human`. Only human output is localized.
- `PIPELINE_INIT_LANG=en|ja`: Environment variable for human output; see [Language](#language).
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
- Rulesets are limited to 64 KiB of UTF-8 text, 64 tokens, 64 templates, 256 exclude patterns, 512 layout folders and 512 placement entries, with 256 values per enum token. Token regex timing remains best-effort.
- Loaded configuration and rulesets are immutable, including nested DCC and tool settings.
- To report a vulnerability, follow [SECURITY.md](https://github.com/nokgc333/pipeline-init/blob/main/SECURITY.md) (private reporting, not a public issue).

## Design

See [the design document](https://github.com/nokgc333/pipeline-init/blob/main/docs/design.md) for scope, architecture, and implemented contracts.

## Development

See [DCC acceptance checks](https://github.com/nokgc333/pipeline-init/blob/main/docs/dcc-check.md) for manual bundled-Python verification.

Prerequisite: uv and Python 3.11 or newer. Run from the repository root.

```sh
uv sync
uv run pytest -q
uv run pytest --cov --cov-report=term-missing --cov-report=json
uv run python scripts/coverage_gate.py coverage.json --lines 90 --branches 80
uv run ruff check .
uv run ruff format --check
uv run mypy
```

## License

[MIT](https://github.com/nokgc333/pipeline-init/blob/main/LICENSE) © 2026 Naoki Kaneko.
