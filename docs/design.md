# Design

1.0.0 is the first stable release; all planned v1.0 features are implemented.
This includes IF-001 project configuration, including optional `project.ruleset_file`,
and IF-002 JSON results and exit codes for `init`, `check`, `bump`, `doctor`, and file schema exports.
Real-machine acceptance remains incomplete; see [DCC checks](dcc-check.md) and
[Known gaps](traceability.md#known-gaps) for the verified scope and pending checks.
IF-004 discovery, initialization, and the Houdini, Unreal Engine, and Blender adapters are implemented.
FR-012 version-control examples and IF-005 input are implemented; Perforce was checked once on a local Helix Core 2026.2 server. Other setups remain unverified.
IF-003 report output and IF-005 standard-input path lists are implemented.
FR-013 command messages and configuration error reasons support English and Japanese.
The public Python API and bundled rulesets are available; see the [README](../README.md).
Requirement-to-implementation mapping: [traceability](traceability.md).

## Purpose and scope

`pipeline-init` establishes consistent project structures, naming rules, and DCC settings.
A versioned project configuration becomes the shared contract for downstream tools.

- BR-001: create folders, rules, and DCC settings with one initialization command.
- BR-002: detect naming and location violations and suggest corrections.
- BR-003: advance file versions without overwriting or duplicating version numbers.
- BR-004: provide a stable, versioned configuration contract for six downstream tools.
- BR-005: separate the DCC-independent core from adapters so Maya can be added later.
- BR-006: keep changes understandable so the author can explain every design decision.

Non-goals include a GUI, in-DCC panels, asset status or ownership tracking,
scene-content validation, DCC data conversion, and automatic renaming of violations.
There is no server, database, or network service.
A Maya adapter is outside v1.0; its extension point is in scope.

## Context

Technical artists and pipeline engineers define rulesets, initialize projects,
and connect checks to submission workflows.
Artists use the system indirectly through pre-commit and CI feedback.
Downstream tools depend on public contracts rather than internal modules:

| Consumer | Shared configuration it reads |
| --- | --- |
| `scene-checker` | Naming rules, Houdini and Blender settings, its own tool table |
| `asset-tracker` | Project name, asset and shot folder templates, version rules |
| `usd-bridge` | Exchange folder templates and version rules |
| `farm-dispatcher` | Output locations, version rules, its own tool table |
| `ue-import-validator` | Unreal settings, prefixes, exclusions, exceptions |
| `ue-project-auditor` | Unreal settings, ruleset, exceptions, baseline |

Targets are Windows 11, macOS 14+, and Ubuntu 22.04+ with Python 3.11+.
Planned DCC targets are Unreal Engine 5.4+, Houdini 20.5+, and Blender 4.2 LTS+.
Bundled Python compatibility must be verified on actual DCC installations.
Windows coverage comes from CI; physical Windows testing is outside the current scope.

## Architecture

The architecture keeps CLI, core, adapter, and configuration layers in one Python distribution.
The adapter registry loads the three built-in DCC adapters and installed third-party adapters.
The CLI uses standard-library `argparse` and coordinates filesystem operations.
The core accepts paths and rulesets and returns findings; it knows nothing about DCCs
or version control.
Adapters provide DCC-specific defaults and generated configuration files.
The application registry discovers them through the `pipeline_init.adapters` entry-point group
and a built-in name-to-"module:attribute" table, using imports by string only.
The shared configuration reader loads and validates the public configuration contract.
The core and downstream tools depend on this reader. Built-in adapters depend only on the registry
contract, a shared JSON renderer, and the standard library.

Runtime dependencies remain empty because the reader must run inside Python bundled
with Unreal Engine, Houdini, and Blender without installing external packages.
TOML is read using standard-library `tomllib`; paths use `pathlib`.
[Layer tests](../tests/test_layers.py) enforce imports from entry to application to core.
Core modules are `config`, `frozen`, `errors`, `rollback`, `schemas`, `messages`, and `output`;
application modules include `init`, `registry`, `api`, `doctor`, and `schema_export`; entry modules are `cli`, `__main__`, and the package initializer.
The initializer imports only the public API. DCC SDK and version-control imports are forbidden.
Static adapter imports are forbidden outside the adapter package; `registry` loads selected factories by name.

```mermaid
flowchart TD
  CLI[CLI] --> CORE[Core]
  CLI --> INIT[Initialization]
  INIT --> REGISTRY[Adapter registry]
  REGISTRY --> ADAPTERS[DCC adapters]
  CORE --> CONFIG[Configuration reader]
  ADAPTERS --> REGISTRY
  TOOLS[Six downstream tools] --> CONFIG
  CONFIG --> FILE[pipeline.toml]
```

## Interfaces

### IF-001: Project configuration

`init` creates `pipeline.toml` at the project root.
This example includes optional settings a user can add after initialization.

```toml
[pipeline]
schema_version = "1.0"

[project]
name = "sample-game"
ruleset = "game-ue"
ruleset_version = "0.4.0"

[dcc.houdini]
enabled = true
[dcc.unreal]
enabled = true
content_root = "unreal/Content"
[dcc.blender]
enabled = true

[tool.scene-checker]
fail_on = "error"
```

A `schema_version` major mismatch stops loading with an explanation.
A newer minor version is accepted with a warning; unknown fields are ignored.
Each `[tool.<name>]` value must be a table, but its contents belong to that tool
and are not validated by `pipeline-init`.

An optional `project.ruleset_file` selects a custom ruleset file, relative to `pipeline.toml`
or absolute. `init` records a custom file path relative to the project when possible.
An explicit CLI `--ruleset` or Python `load(..., ruleset=...)` takes precedence,
then `ruleset_file`, then the recorded bundled name.
The loaded name must match the recorded name. A ruleset major-version mismatch is an error;
any other numeric version difference produces a warning.
See [project parsing](../src/pipeline_init/config/project.py) and
[ruleset resolution](../src/pipeline_init/config/rulesets.py).

Configuration uses frozen dataclasses and [FrozenDict](../src/pipeline_init/frozen.py).
Nested DCC and tool dictionaries become read-only mappings, and lists become tuples.
Ruleset templates and placement mappings are also immutable.

### Rulesets and schemas

The bundled [game-ue](../src/pipeline_init/rulesets/game-ue.toml) and
[generic](../src/pipeline_init/rulesets/generic.toml) rulesets define tokens, naming templates,
folder layouts, and exclusions. `game-ue` also defines placement rules.
`layout.folders` lists project-relative folders to create; it is optional for older rulesets.
Layout and placement folders reject duplicates or case-only collisions within each table.

`placement` maps folders to nonempty lists of unique lowercase extensions without dots.
`allowed_extensions(folder)` uses the deepest matching ancestor and applies to its subfolders;
it returns `None` when no rule applies.
`exclude` contains project-relative POSIX globs. `*` and `?` match within a segment;
a whole-segment `**` matches zero or more segments. Patterns without `/` match at any depth.
Matching is case-sensitive and covers the whole supplied path.
`is_excluded(path)` queries these rules; `is_excluded_tree(path)` also tests parent prefixes.
Matching has no exponential or high-degree backtracking: within a segment its cost is at most
the product of text and pattern lengths, and across segments it grows with path segments times
pattern segments. Exclusion and exception globs are limited to 1024 characters at load time.
Matching uses at most 4096 bytes per path and 255 bytes per segment (UTF-8 with surrogateescape,
falling back to surrogatepass for a name that holds other lone surrogates). Oversized paths never match
`is_excluded` or exception globs. Tree exclusions test the longest leading run within both limits,
stopping before the first oversized segment or total-length overflow, so excluded parents still apply.
These limits bound each single glob match, not total work. Measurements on one machine
(macOS, arm64, Python 3.11): about 1.9 ms for `"?*" + "a"*100 + "?b"` against
`"a"*254 + "b"`; about 225 ms for 2047 segments against `"**/" + "?/"*510 + "?"` (1024 characters).
Additional ruleset bounds and remaining traversal costs are:

- `check --all` carries immutable per-pattern states from parent to child in
  [scan.py](../src/pipeline_init/scan.py), consuming each directory name once. Exclusion work
  for a chain is linear in depth times pattern segments (and segment matching cost), rather
  than restarting at the root for every directory. An oversized segment or total-byte overflow
  ends the leading run; states with no possible matches also stop doing matching work.
  Measurements with `.venv/bin/python` on one machine (macOS, arm64, Python 3.11): a real
  depth-200 chain against `"**/" + "?/"*120 + "q"` took 0.531 s before and 0.237 s after;
  460 incremental `child("a")` calls took 0.013 s with that pattern and 0.029 s with
  `"**/" + "?/"*510 + "q"`. The walk itself is still about depth squared for a chain,
  because each directory's link check resolves every ancestor: with no patterns at all a real
  chain took about 0.03 s at depth 100, 0.13 s at 200 and 0.8 s at 400 on one machine.
- Rulesets are limited to 65,536 UTF-8 bytes (64 KiB), checked before parsing, counting the
  file bytes as stored (a CRLF file counts each CRLF as two bytes); file reads stop after
  65,537 bytes. Counts are limited to 64 tokens, 64 templates, 256 exclude patterns,
  512 layout folders and, separately, 512 placement entries, with 256 values per enum token.
  Counts are checked before per-item validation; enum limits also apply to Python-built tokens.
  These limits bound aggregate ruleset work, but do not guarantee bounded token regex time.
- Token `pattern` entries use Python `re`. TOML rulesets and Python-built tokens reject
  these shapes at load time:

  - nested ambiguous repetition at the start of a repeated body, seen through leading optional,
    empty-matching and zero-width elements and fixed-count repeats;
  - two or more consecutive optional elements at the start of a repeated body; each nullable
    element counts once, a fixed-count repeat of a nullable body counts its repetitions,
    zero-width items are transparent, and counting stops at the first non-nullable element;
  - overlapping or empty alternatives inside repetition, conservatively requiring distinct
    literal starts; when IGNORECASE appears globally or in any scope, starts overlap if Python
    `re` matches either escaped literal against the other with IGNORECASE (rather than Unicode
    casefold equality);
  - backreferences;
  - more than four unbounded non-possessive repeats (`max == unlimited`) in one pattern,
    including groups and branches;
  - patterns longer than 512 characters, checked before compilation (so a deeply nested pattern
    cannot overflow the parser first). A `RecursionError` during compilation or structural analysis
    is converted to a localized rejection for excessive nesting.

  An ambiguous inner repeat has a maximum greater than one and different minimum and maximum.
  Fixed-count inner repeats such as `(?:\d{2})+` and `(?:[A-Z]{2}_)+[a-z]+` are accepted,
  while `(a+){2}` is rejected. `(?:a?a?)+`, `(?:a?b?)+`, `(?:[a-z]?[0-9]?)+` and
  `(?:(?:a?){2})+` are rejected, while `(?:a?)*`, `(?:(?:ab)?)+` and `(?:a?b)+` are accepted.
  Atomic groups and possessive repeats are checked inside for nested repeats and first-position
  rules. A possessive repeat's own body-start checks are exempt, and an atomic group shields its
  inner repeat from being treated as a leading ambiguous repeat by an outside repeat.
  The overlapping-alternatives check for an enclosing repeat does **not** descend inside atomic
  groups or possessive repeats: `(?:(?>a|ab)c)+` and `(?:(?:a|ab)*+c)+` are accepted.
  Repeats nested inside those constructs are still analyzed individually: `(a+)++` and
  `(?>a+)+` are accepted, but `(?:(?:a+)+b)++`, `(?>(a+)+b)` and `(?>(a|ab)*)+` are rejected.

  This is a best-effort structural check, not a proof of bounded matching time. Known leaks include:

  - a repeated body whose first element overlaps a later optional or bounded repeat, or an
    alternative of the next iteration: `(?:[a-z][a-z0-9]*)+`, `(aa*)+`, `(?:a[ab]?)+`,
    `(?:ab?|b)+`, `(?:a\w{0,3})+` and `(?:[a-z][a-z0-9]{0,8})+`;
  - an optional element followed by an overlapping mandatory element in a repeated body, such as
    `(?:a?a)+` and `(?:\d?\d)+` (only two or more consecutive optional elements are rejected);
  - bounded optional repeats such as `(a?){25}a{25}` and a flat concatenation of 30 `a?` elements
    followed by `a{30}`;
  - polynomial growth through bounded repeats, such as five concatenated `a{0,254}` elements:
    the cap counts only unbounded repeats, and on a 255-byte name `{0,254}` behaves like `*`;
  - fixed outer counts multiplying inner repeats, such as `(?:.a*a*){3}b`.

  These accepted forms can still take seconds to effectively forever on names near the 255-byte
  limit. The name limit bounds input size, not elapsed time. Four unbounded repeats in
  `a*a*a*a*b` are accepted, while five in `a*a*a*a*a*b` exceed the cap.
  A review fuzzing run against an earlier version of this check (before the consecutive-optional
  rule and the length cap) reported 15,151 generated patterns, 12,631 accepted and 25 accepted
  patterns slower than one second (about 0.2% of accepted patterns). This is a reported sample, not
  a bound, and not reproduced by the regression tests. A linear-time matcher was evaluated and is not part of 1.x (see below).

  Token matcher evaluation (issue #79). `pattern` values are Python `re` patterns, and `Token.matches`
  uses `re.fullmatch`. A matcher with running time linear in the input would have to return the
  same result as `re` for every pattern that loads today, including character classes, flags,
  lazy and possessive repeats, atomic groups, lookarounds and conditional groups; that is a
  regular expression engine, not a small matcher. A matcher for only a subset would change which
  rulesets load, so rulesets that are valid today would stop loading, against the intent of 1.x
  stability, and a third-party engine would end the standard-library-only runtime. Glob exclusions already use a hand-written
  iterative matcher. For token patterns, the 255-byte name limit, the 512-character pattern limit,
  the cap of four non-possessive unbounded repeats, the structural checks above, and the ruleset
  size and count limits bound input size and rule shape, not elapsed time; the CI time limit in [SECURITY.md](../SECURITY.md) remains the
  recommended guard for untrusted rulesets. A possible later direction is an opt-in restricted
  token syntax (literals, character classes and bounded repeats) with its own linear matcher,
  added next to `pattern` with a ruleset data version change; it is not scheduled.

  Known false positives and accepted rewrites are:

  - `(?:[a-z]+_)*[a-z]+` → `[a-z]+(?:_[a-z]+)*`;
  - `(?:\d+\.)*\d+` → `\d+(?:\.\d+)*`;
  - `(?:a?b?c)+` is rejected (two consecutive optional elements) although it is linear; rewrite it
    so that no two optional elements are adjacent;
  - `(?:foo|bar|baz)+` → `(?:foo|ba[rz])+`;
  - `[a-z]+(?:_(?:v|ver)\d+)*` → `[a-z]+(?:_v(?:er)?\d+)*` (the parser factors the
    original shared prefix into an empty alternative);
  - `[a-z]+(?:_(?:lf|lt|rt))*` → `[a-z]+(?:_(?:l[ft]|rt))*`;
  - `[a-z]+(?:[A-Z][a-z]*|\d+)*` → `[a-z]+\d*+(?:[A-Z][a-z]*\d*+)*`;
  - `[a-z]+(?:_[a-z]+|\d+)*` → `[a-z]+\d*+(?:_[a-z]+\d*+)*`.

  Each rewrite was checked for acceptance and brute-force match equivalence on a small alphabet:
  respectively `ab_` through length 7, `01.` through length 7, `fobarz` through length 6,
  `aver_1` through length 7, `alftr_` through length 6, `abAB01` through length 6 and `ab_01`
  through length 6. These finite checks are not a proof for all inputs.
  Rulesets written for 0.1.0 containing a rejected shape must be rewritten before loading;
  acceptance does not guarantee bounded matching time.

The former per-segment regular expressions could trigger polynomial backtracking with
multiple `*` wildcards. An iterative wildcard matcher now remembers only the most recent star,
and consecutive stars within a segment collapse at compile time.
See [ruleset parsing and matching](../src/pipeline_init/config/rulesets.py).

Draft 2020-12 JSON Schemas describe the TOML data models:
[project](../src/pipeline_init/schemas/project.schema.json) and
[ruleset](../src/pipeline_init/schemas/ruleset.schema.json).
`pipeline_init.schemas.load_schema("project")` or `load_schema("ruleset")` returns a fresh document.
Runtime parsers perform additional semantic checks, including token references, regular expressions,
path safety, glob validity, and ruleset resolution. Loading uses those parsers, not a JSON Schema engine.

### IF-002: Machine output and exit codes

Commands support the global `--format json` option before the subcommand.
The exception is `schema NAME` without `--output`: both formats emit the raw schema document.
[Output rendering](../src/pipeline_init/output.py) emits one document with `schema_version` (`"1.0"`),
`command`, `exit_code`, `result`, and `error`.
Success has a result and null error; handled failures have a null result and error details
(`source`, `location`, `reason`). Diagnostics go to standard error.
Argument errors and help use argparse text rather than the JSON envelope.
See the [CLI boundary](../src/pipeline_init/cli.py).
Output compatibility follows the same major/minor rules as IF-001.

| Code | Meaning |
| --- | --- |
| 0 | Success; no unbaselined errors from check or errors from doctor (warnings allowed) |
| 1 | Error findings from `check` |
| 2 | Invalid usage, unusable bump input, or unusable schema output path |
| 3 | Invalid configuration, ruleset, or adapter |
| 4 | Filesystem conflict; stopped to prevent overwrite or unsafe folder creation |
| 5 | Unexpected internal error |

### FR-009: Doctor and schema export

`doctor [PATH] [--ruleset R]` is read-only and discovers the nearest ancestor project.
Its frozen `Problem` record contains `check`, `severity` (`error` or `warning`), `location`,
and `message`. Checks run in project, ruleset, layout, exceptions, baseline, adapters order;
problems sort by that order, then location and message. Failures disable only dependent checks.
An explicit ruleset is validated even without a usable project configuration.
Malformed input and filesystem read failures become problems rather than internal tracebacks.
Newer schema minor versions use captured `ConfigWarning` diagnostics without printing Python warnings.
Ruleset resolution and project discovery use the same paths as check: only regular configuration
files are selected. Major ruleset version differences are errors requiring a project update;
minor/patch differences are warnings.
Missing layout and adapter outputs warn with an add-missing hint; occupied layout folders error.
Incomplete exception reviews error using the PI-X001 completeness rule; expired entries warn.
Invalid baselines error and paths no longer present warn. Unknown enabled extension adapters warn;
registered adapter loading and output validation failures error. Disabled adapters are ignored.
Human output lists each problem and counts, or `No problems found`.
JSON result is `{"problems": [...], "summary": {"error": N, "warning": M}}` in IF-002,
with a null envelope error even for diagnosis errors. Any errors exit 3; otherwise exit 0.

Adapter output type conflicts, symlinks, and paths resolving outside the project are errors,
including conflicts in parent folders. A failed output check does not stop other output checks.
Human diagnostics escape non-printable characters; JSON preserves the original strings.

`schema {project,ruleset} [--output FILE]` delegates to application module `schema_export`;
the core `schemas` package remains unchanged. Documents serialize as
`json.dumps(doc, indent=2, ensure_ascii=False) + "\n"` in both output formats.
Without a file, stdout contains that document without IF-002 wrapping.
File export uses `CreatedPaths.create_file` for exclusive UTF-8 creation with LF newlines and rollback.
Existing paths of any kind, including dangling symlinks, conflict (exit 4).
Missing parents are usage errors (exit 2); parent folders are never created.
Human output is `Wrote <path>`; JSON uses IF-002 with `{"name": NAME, "path": FILE}`.
Unusable output paths, permission errors, and overlong names exit 2; other I/O failures exit 5.
Success exits 0 and unexpected internal failures exit 5.

### FR-013: Message language

The core `messages` module imports only the standard library. `CATALOG` maps keys such as
`check.summary` to English and Japanese `str.format` templates with identical named fields.
These keys are stable within the codebase, not a public compatibility contract.
`msg()` returns a `Msg`, a `str` subclass whose value is always the English text.
It keeps the key and stringified parameters; braces in parameter values are never parsed again.
Nested messages retain their keys separately, allowing truncated collision lists and composed
reasons to render in Japanese while `.params` remains a mapping of strings.
Equality, hashing, f-strings, exception strings, and JSON serialization retain English behavior.
Plain strings and unknown message keys render unchanged as an English fallback.

`CommandResult.from_lines()` retains each line's message fragments and lazily caches the compatible
English `.text` on first access; `render_human()` translates those fragments before joining and escaping them.
Only the CLI selects a language and applies it only to human output. Each `run` resolves it
once and shares it with its usage parser; errors before `run` resolve it separately in
`_Parser.error`, which caches its selection on that parser.
JSON results, errors, IF-003 reports, raw schemas, and Python API strings remain English.
The error frame keeps `error:`, source, and location, translating only a structured reason.
Doctor check IDs and severity tokens remain English. Each human stdout text, stderr error line,
or argparse error falls back to English when its Japanese rendering cannot be strictly encoded
by the destination stream. UTF-8, cp932, and euc-jp retain Japanese; ASCII, Latin-1, and cp1252
fall back to English. An unspecified encoding uses UTF-8. Unencodable path characters still
use `backslashreplace`; control characters are escaped.

A nonempty `PIPELINE_INIT_LANG` wins. Otherwise the first nonempty `LC_ALL`, `LC_MESSAGES`,
or `LANG` decides. All four use one helper: lowercase, remove `.encoding` and `@modifier`,
then take the language before `_` or `-`. Exactly `ja` or `japanese` selects Japanese;
all other values, including `jav_ID`, `jam_JM`, `jaa`, and `C`, select English.
`LANGUAGE` is not read. If none exists on Windows, `GetUserDefaultUILanguage` supplies the
Windows display language through ctypes: `(langid & 0x3FF) == 0x11` selects Japanese.
The regional format is not queried; any failure defaults to English.
Other systems default to English without environment settings.
Argparse help, usage, and its own diagnostics remain English. Argparse error text is unchanged
except that control characters are escaped; application-written usage reasons are translated.

The current release translates command-owned text in check, doctor, init, bump, schema,
and CLI diagnostics, including baseline and exception findings. Configuration, ruleset,
token, naming, template, exception, baseline, adapter, and operation error reasons use
module-prefixed catalog keys. Catalog-backed error reasons in the Python API are `str`
subclasses whose value is the English text. For these reasons, `type(e.reason) is str` is false;
equality, hashing, and JSON serialization are unchanged.
Template errors retain a nested message in their exception arguments; name mismatch reasons
remain nested in PI-N001 findings, so the entire human reason can render in Japanese.
The exception is a pure shape mismatch, whose reason would only repeat the template: such
findings carry no nested reason.
External TOML/JSON parser details, OS error strings, Python exception details, and adapter
messages stay as supplied. Fixed surrounding sentences are translated; reasons consisting
only of external text pass through unchanged. An explicit AST-test allowlist records those
pass-through sites and their justifications. Python warning texts remain English; doctor
renders captured schema-minor warnings in the selected human-output language.

Gettext was rejected because it requires a compile step and package data.
A regex phrase table was rejected because matching dynamic English sentences is fragile.
Catalog integrity, AST key usage, locale selection with fake Windows APIs, arbitrary parameter
text, cross-language JSON byte identity, and ASCII streams are covered by tests.

Template parsing builds a message object on the no-match path. The measured overhead is
about 1 microsecond per mismatching name, which is acceptable for this CLI.

For example, after initializing a project in a temporary directory,
`PIPELINE_INIT_LANG=ja pipeline-init check assets/tree_model_v001.blend --ruleset missing`
exits `3` with:

```text
error: missing: ruleset: 不明な同梱ルールセット。使用可能: game-ue, generic
```

### IF-003: Shared report format

Checking tools will share this report structure; `asset-tracker` will consume it
to identify versions that passed validation.

```json
{
  "format": "pipeline-report",
  "version": "1.0",
  "tool": "pipeline-init",
  "tool_version": "1.0.1",
  "project": "sample-game",
  "created_at": "2026-12-14T09:00:00Z",
  "summary": {"error": 1, "warning": 0, "baselined": 3},
  "findings": [
    {
      "rule_id": "PI-N001",
      "severity": "error",
      "path": "assets/prop/tree/model/Tree_Model_v3.blend",
      "message": "File name does not match the template {asset}_{task}_v{version}.{ext}",
      "suggestion": "tree_model_v003.blend",
      "baselined": false
    }
  ]
}
```

Report paths are project-relative with `/` separators on every OS.
Timestamps use UTC ISO 8601; rule IDs use tool-specific prefixes (`PI-` here).

### IF-004: Adapter entry points

Adapters register in the Python entry-point group `pipeline_init.adapters`.
The entry-point value is a zero-argument callable returning an `Adapter` instance.
The shared protocol and frozen `AdapterContext`, `OutputFile`, and `AdapterPlan` dataclasses
live in application-layer `registry.py`, outside `adapters`, so application code can use
the contract without violating the prohibition on static imports of adapter implementations.
`Adapter` supplies `name`, `default_folders()`, `output_files(context)`, and `rule_defaults()`.
Rule defaults must be a Mapping of JSON-compatible data; init does not apply them yet.
Context contains project/ruleset names and the ruleset version, never absolute paths.

`adapter_names()` lists sorted unique valid names without loading factories.
Discovery runs for initialization and diagnosis, leaving parser construction, `check`, and `bump` free of scans.
`load_adapter()` rejects duplicate registrations and validates the instance contract.
`BUILTIN_ADAPTERS` maps names to import strings, supporting plain source checkouts without
installed entry-point metadata, including the DCC smoke script. The table contains Blender,
Houdini, and Unreal factories. Third-party packages can add Maya without core changes.

Built-in factories are pure and deterministic: no I/O, environment reads, or DCC imports.
All generated JSON uses `json.dumps(data, indent=2, ensure_ascii=True) + "\n"` with fixed key order.
Unreal and Blender include `format` and `version = "1.0"`; Houdini uses its native package keys.

- Houdini creates `houdini/packages/pipeline_init.json` under `houdini/packages/`.
  Its `enable` flag is true; `env` sets `JOB` and `PIPELINE_INIT_PROJECT` to
  `$HOUDINI_PACKAGE_PATH/../..`.
  Point `HOUDINI_PACKAGE_DIR` at the package folder in the real process environment before launching Houdini;
  setting it in `houdini.env` does not load the package. The Steam GUI did not inherit terminal exports,
  and the tested Steam launch option failed; GUI acceptance remains pending.
  The design relies on Houdini setting `HOUDINI_PACKAGE_PATH` to the scanned package folder
  (observed with Houdini 22.0.508's `hython`).
  Rule defaults specify `project_variable = "JOB"`.
- Unreal creates `Config/` and `Content/{Blueprints,Characters,Environments,Materials,Props,Textures}/`.
  `Config/pipeline-init-unreal.json` has format `pipeline-init-unreal`, version, project,
  content_root, content_folders, and asset_prefixes, derived from contract folders and defaults.
  Prefixes are `SM_`, `SK_`, `T_`, `M_`, `MI_`, and `BP_` for static_mesh, skeletal_mesh,
  texture, material, material_instance, and blueprint. These are data for `ue-import-validator`;
  `check` does not enforce them and the ruleset format is unchanged.
- Blender creates `blender/libraries/`, `blender/textures/`, and `blender/pipeline-init.json`.
  The JSON has format `pipeline-init-blender`, version, project, relative_paths true, and
  folders mapping libraries/textures to project-relative paths. A tool or add-on reads these
  defaults; no startup script is generated and nothing executes in Blender.

The Houdini package was checked with Houdini 22.0.508's `hython` (`JOB` and `PIPELINE_INIT_PROJECT` resolve to the
project root, also after moving the project and updating `HOUDINI_PACKAGE_DIR`).
On 2026-12-22, Blender 4.5.3 LTS background mode with the published 1.0.0 wheel from PyPI
confirmed the generated files, relative folder paths, no startup script, and unchanged `use_relative_paths`;
no real add-on or tool consuming the JSON was verified or is shipped. The JSON alone does not configure Blender.
Unreal Engine 5.5.4 smoke and adapter output were checked headlessly on 2026-12-26 with a release-branch 1.0.1 wheel on one macOS machine; 5.4, a GUI session, and downstream JSON consumption remain unverified.
Houdini 20.5 and a Houdini GUI session remain pending.
See [recorded results](dcc-check.md).
The smoke report's `adapters` check plans all three via the public registry and parses JSON
in memory and compares each planned file with the file written by its `init_project` call
in the temporary project. That call writes the files; the temporary project is removed afterwards.
The script does not import DCC SDKs.

`plan_outputs()` validates relative POSIX paths of at most 200 characters, rejecting controls,
backslashes, colons, empty/dot/parent segments, and duplicates within each output collection.
Files contain text. Adapter failures become `AdapterError` (exit 3); process-control exceptions propagate.
Adapters only generate files and folders and never launch a DCC.

Initialization plans ruleset folders, adapter folders, output parents, adapter files, then
`pipeline.toml`. Shared folders are deduplicated in order. Conflicts, including overlapping
planned file/folder paths and outputs resolving outside the project, stop before writes (exit 4).
`CreatedPaths` creates files exclusively and rolls back this run's writes on failure.
Dry runs list the same entries. Add-missing uses enabled configured adapters and preserves
existing regular output files; output symlinks and directories remain conflicts.

### IF-005: Standard-input path lists

`check --stdin` accepts one path per line; `-z` selects NUL delimiters, preserving newlines.
GitHub Actions and Perforce convert their inputs to this common contract.

### FR-012: Version control integration

Integration stays outside `src/`: hook metadata, an inactive workflow example, and a
stdlib-only Perforce script reuse the existing CLI without changing its behavior.
The pre-commit staged hook uses argv for existing staged files and symlinks; the manual hook uses `--all`.
Both require pre-commit 3.2.0+ and a Python 3.11+ hook environment; users can set
`language_version` in their configuration.
Both discover configuration upward from the Git root cwd. Leading `-` arguments fail closed
with exit 2. GitHub Actions filters deletions from NUL-separated diffs, fetches full history,
passes the base ref through an environment variable, and pins actions to the CI SHAs.
The changed-files step uses `shell: bash` for `-eo pipefail`; equivalent README commands
start with `set -o pipefail` so failed diffs block the check.
Unpinned installs track the latest release; for reproducibility, pin the version with
`uvx pipeline-init@1.0.1`.
Schedule and dispatch events run `--all`.

The Perforce trigger reads all `p4 -G describe -s` marshal records, filters deleted actions
and depot roots by component boundary, and checks project-relative names without a workspace.
It preserves newline characters using NUL delimiters and sets cwd to the server configuration
copy. Both command options use POSIX shlex splitting and argv lists, never a shell.
Findings appear on stdout; operational failures block with one prefixed diagnostic line.
The depot root must start with `//` (usage exit 2); trailing `/` and `...` are optional.
Root matching is case-sensitive, including on case-insensitive servers: use the stored case.
Only `%40`, `%23`, `%2A`, and `%25` are decoded, case-insensitively in one pass, before
matching and building relative paths; `%2540` becomes `%40`.
Empty changes, only ignored actions, or a successful checker return 0. Surviving files
with no root match block as a misconfigured root. Other results block with 1.
Describe error data is flattened and truncated to 200 characters; failed p4 calls include
the first stderr line when present. `--timeout` is a finite positive float, default 60 seconds,
applied to both subprocess calls; timeouts block. The checker inherits `os.environ` with
`PYTHONUTF8=1` for UTF-8 stdin. POSIX shlex command strings such as
`--p4 "p4 -p <port> -u svc_pipeline"` and `--pipeline-init "uvx pipeline-init@1.0.1"`
work when invoked by hand or from a wrapper (unit-tested, not run on a server). A trigger-table entry could not carry an argument value
containing spaces with the two quoting forms tried on the tested server (single quotes and
backslash-escaped double quotes); `%quote%` was not tried. As a workaround, use executable wrapper
paths without spaces for `--p4` and `--pipeline-init` (shebang, executable bit, absolute paths);
a wrapper can run `p4 -p <port> -u svc_pipeline "$@"`. A `uvx pipeline-init@1.0.1 "$@"` wrapper was
not tested under a server, and a cold start beyond `--timeout` blocks every submission.
`%serverport%` expansion was not separately verified; the tested wrapper hard-coded the port.
The test server required a login (security level 1); the trigger's `p4` found the ticket through
`P4TICKETS` inherited from `p4d`. Use a dedicated service user whose ticket stays valid; expiry
behavior and that advice were not tested. The trigger fails closed when `p4` cannot authenticate.
Argparse retains its normal help and usage exits.
NFR-001 recovery removes the hook configuration/uninstalls pre-commit, or removes the
Perforce trigger line. Emergency bypass policy belongs to the team.
Tests use a temporary Git repository and Python fake commands emitting real marshal output.
On 2026-12-22, the published 1.0.0 wheel and trigger from `main` d674da8 were checked once on
a throwaway local Helix Core 2026.2 server on macOS arm64: valid/invalid and mixed submissions,
delete-only changes, trigger-path exclusion, missing-command rejection, and trigger-removal recovery.
`p4 -G describe -s` worked for a pending change in `change-submit`; see [Perforce check](dcc-check.md#perforce-check).
Production, LDAP/SSO, other versions, Windows, case-insensitive servers, non-ASCII names,
and very large changes remain unverified. Automated Perforce tests still use fake p4 commands.

### Interface stability (1.x)

Effective from package 1.0.0, IF-001 through IF-005 and the public Python reader API
are frozen for the entire 1.x line. NFR-006 also applies SemVer to the public API and CLI.
Releases in 0.x may still change these contracts.

| Contract | Frozen surface |
| --- | --- |
| IF-001 | Project TOML fields: `pipeline.schema_version` (currently `"1.0"`), `project.name`, `ruleset`, `ruleset_version`, optional `ruleset_file`, `dcc.<name>` and `tool.<name>` tables. Each DCC table requires boolean `enabled`; all other keys are opaque pass-through settings owned by the adapter/consumer, whose meanings are not frozen. The loader does not interpret `content_root`; the Unreal adapter generates its own content root. The schema accepts major 1 with any numeric minor (one to nine digits per component); the loader accepts a newer minor with a warning. |
| IF-002 | Envelope keys `schema_version`, `command`, `exit_code`, `result`, `error`; error keys `source`, `location`, `reason`; the per-command results below; and the handled exit-code table above. Existing codes and meanings stay fixed, with no new handled codes in 1.x. Interrupts (for example 130), interpreter-level failures, and import failures before the CLI boundary are outside that table; consumers must treat unknown codes as failure. |
| IF-003 | Report `format = "pipeline-report"`, `version = "1.0"`, top-level and finding fields shown above, summary keys `error`, `warning`, `baselined`, and severity values `error`, `warning`. Existing rule IDs are `PI-N001`, `PI-P001`, `PI-C001`, `PI-L001`, `PI-K001`, `PI-X001`, `PI-X002`, `PI-B001`. Only the first five are exception/baseline targets; `PI-X001` reports incomplete reason/approver metadata; `PI-X002` reports unused active exceptions on full scans only; `PI-B001` reports stale baseline entries on full scans only. Expired exceptions with complete review metadata are silently skipped by `check`; only `doctor` warns about expiry. Incomplete metadata still produces `PI-X001`, even after expiry. |
| IF-004 | Entry-point group `pipeline_init.adapters`, zero-argument factory, and `pipeline_init.registry.Adapter`, `AdapterContext`, `OutputFile`, `AdapterPlan`. The required `name: str` must equal the entry-point name and match `[a-z][a-z0-9_-]{0,31}`. Method signatures are `default_folders(self)`, `output_files(self, context)`, `rule_defaults(self)`; `default_folders()` and `output_files()` must return tuples, and `rule_defaults()` a `Mapping`, as enforced by `plan_outputs`. Dataclass field names, order, and required/default status are pinned by the stability tests. No required protocol members or required dataclass fields may be added in 1.x; added fields must have defaults and added protocol behavior must be optional for existing adapters. Frozen Unreal JSON keys, pinned by the golden tests, are `format` (`pipeline-init-unreal`), `version` (`"1.0"`), `project`, `content_root`, `content_folders`, `asset_prefixes` (with `static_mesh`, `skeletal_mesh`, `texture`, `material`, `material_instance`, `blueprint`); frozen Blender keys, also pinned by the golden tests, are `format` (`pipeline-init-blender`), `version` (`"1.0"`), `project`, `relative_paths`, `folders` (with `libraries`, `textures`). Houdini output uses native package keys, which are outside the frozen keys. |
| IF-005 | `check --stdin` accepts newline-delimited paths; `-z` selects NUL delimiters. |
| Python reader API | `pipeline_init.load(start=".", ruleset=None)`, `pipeline_init.Project(root, config, ruleset)`, `pipeline_init.__version__`, `pipeline_init.NameMismatchError`. Project members are `root`, `config`, `ruleset`, `dcc(name)`, `parse(path, template="file")`, `format(template="file", /, **tokens)` with the documented immutable values and return behavior. Reader attributes used by the README and DCC smoke check are `config.name`, `ruleset.name`, `ruleset.version`, `ruleset.allowed_extensions(folder)`, `ruleset.is_excluded(path)`, and `dcc(name).enabled`. `scripts/dcc_smoke.py` also uses unfrozen internals (`init_project`, `load_adapter`, `plan_outputs`, `schemas.load_schema`), so the script itself is not a contract. Other implementation attributes are not frozen by this row. |
| Reader exceptions | Names and import paths: `pipeline_init.config.project.ConfigError`, `pipeline_init.config.project.ConfigWarning`, `pipeline_init.config.rulesets.RulesetError`, `pipeline_init.errors.PipelineInitError`, and `pipeline_init.NameMismatchError`. Catch `ConfigError`/`RulesetError` for load/settings errors (both derive from `PipelineInitError`), `NameMismatchError` for naming errors; `ConfigWarning` is a warning category, not a load failure. Invalid argument types or NUL bytes passed to `load` can raise plain `TypeError`/`ValueError`; these are outside this catch advice. `PipelineInitError` and `NameMismatchError` derive from `ValueError`; `ConfigWarning` derives from `UserWarning`. Incidental re-exports are not covered. |
| CLI and hooks | Command and option names below, plus hook IDs `pipeline-init-check` and `pipeline-init-check-all` in `.pre-commit-hooks.yaml`. |
| User-authored files | Default project configuration: `pipeline.toml` (required keys: `pipeline.schema_version`, `project.name`, `project.ruleset`, `project.ruleset_version`; each present DCC table requires `enabled`). Baseline JSON at `.pipeline/baseline.json`: `format = "pipeline-baseline"`, `version = "1.0"`, `findings` entries requiring both `path` and `rule_id`. Exceptions TOML at `pipeline-exceptions.toml`: `[[exception]]` with required `path` and `rule`, `reason`/`approver` (default empty strings), optional `expires` (local date); no version field. Ruleset TOML top-level properties: `ruleset`, `tokens`, `templates`, `layout`, `placement`, `exclude`; `ruleset.version` is a three-component ruleset data version, not a format version. Existing documented keys retain their meanings. |

CLI names (global options precede the command; every parser has `-h`, `--help`):

- Global: `--version`, `--format {human,json}`, `--debug`.
- `init [path]`: `--name`, `--ruleset`, `--add-missing`, `--dcc`, `--dry-run`.
- `check [PATH...]`: `--ruleset`, `--stdin`, `-z`, `--all`, `--no-baseline`, `--write-baseline`.
- `bump PATH`: `--apply`, `--ruleset`.
- `doctor [PATH]`: `--ruleset`.
- `schema {project,ruleset}`: `--output`.

Argument combinations that are usage errors (exit 2) today remain usage errors in 1.x:
`check` takes exactly one of `PATH...`, `--stdin`, or `--all`; `--write-baseline` requires
`--all` and excludes `--no-baseline`; `-z` requires `--stdin`. `bump` takes exactly one path.
`init` requires `--name` and `--ruleset` unless `--add-missing`, which rejects `--name` and
`--dcc`. `--dcc` is repeatable and accepts built-in names plus installed adapter names.
A minor release may relax these constraints.

Per-command JSON `result` shapes are fixed:

- `init` (including add-missing and dry-run): `dry_run` (boolean), `created` (list of path strings).
- `check`: the IF-003 report above, including when writing a baseline.
- `bump`: `source`, `next` (project-relative paths), `version` (integer), `applied` (boolean).
- `doctor`: `problems` (entries with `check`, `severity`, `location`, `message`) and
  `summary` (`error`, `warning` counts), including diagnosis failures.
- `schema --output`: `name`, `path`. Without `--output`, raw schema output bypasses the envelope.

Minor releases may add optional fields, commands, options, rule IDs, and adapters.
An optional field added to a versioned document bumps that document's minor version;
new per-command `result` fields bump the envelope `schema_version` minor.
Adding a rule ID does not change report shape and does not bump the report version;
report consumers must tolerate unknown rule IDs.
Envelope/report consumers must reject a different major, accept a newer minor with a warning,
and ignore unknown fields; this package supplies no readers for those documents.
The project reader implements that rule. The baseline reader accepts any numeric 1.x minor
within its four-digit component limits silently, but rejects unknown document and entry keys.
The exceptions reader also rejects unknown keys; neither reader ignores unknown fields.
A minor release may add optional baseline/exception keys, but an older release rejects a file
using those keys. Exceptions have no document version to bump.
The ruleset parser and schema allow unknown top-level keys; some nested tables reject unknown
keys (for example layout). Optional additions to those closed tables have the same older-reader
limitation. Ruleset data versions reject a recorded/loaded major mismatch and warn on any other
version difference; this is not a newer-minor format acceptance rule.

Patch releases do not change a contract, except that a security fix may start rejecting input
that was accepted unsafely. Such a change is named in the release notes and SECURITY.md.
Removing or renaming a pinned item; changing its signature, type, or meaning; making an optional
field required; or changing the entry-point group needs a major release.
Additions allowed above require deliberate updates to the golden tests and the applicable
version bump, rather than a major release.

Human-readable English or Japanese text (including finding messages), diagnostic order on
standard error, suggestion heuristics, message catalog keys, performance numbers, and bundled
ruleset contents are outside the contract. Rulesets carry their own versions; see
[Rulesets and schemas](#rulesets-and-schemas).
Modules are internal except for the documented import paths and members explicitly listed here
and the interfaces documented in IF-001 through IF-005; an importable helper alone is not public.
Deprecated items keep working with a documented warning for at least one minor release before
a major release may remove them.

## Safety principles

- Never overwrite existing files; stop on conflicts and explain the affected paths.
- Planned `bump` previews by default; `bump --apply` copies to the next version so older versions remain.
- Validate relative naming and ruleset folder paths; planned new folders must resolve inside the project root.
- Reject Windows reserved names, forbidden characters, and trailing dots or spaces.
  Validated token values and path segments are limited to 255 UTF-8 bytes;
  assembled names and ruleset folder paths are limited to 4096 UTF-8 bytes.
  See [token safety checks](../src/pipeline_init/config/tokens.py) and
  [name validation](../src/pipeline_init/config/names.py).
- Use [CreatedPaths](../src/pipeline_init/rollback.py) for `init` and `--add-missing` writes.
  Create configuration with exclusive file access. On failure, remove this run's files and then
  directories in reverse order. Keep existing paths and nonempty directories.
  Attach cleanup failures to the original exception. See [initialization](../src/pipeline_init/init.py).
- Treat configuration as data; never execute code from it.
- Suggest corrections for violations instead of automatically renaming files.

## Testing strategy

Write core and reader tests before implementation: red, green, then refactor.
Target approximately 70% unit tests, 10% property-based tests, and 20% CLI integration tests.
Unit tests cover parsing, templates, versions, exceptions, baselines, and configuration validation.
[Property-based tests](../tests/config/test_names_properties.py) check naming round trips and rejection of ambiguous token values.
[Version-bump tests](../tests/test_bump.py) cover existing maxima, overflow policy,
and results greater than every existing version.
CLI and adapter integration tests use temporary directories and verify output, exit codes,
and preservation of existing files.
Quality targets are at least 90% line coverage and 80% branch coverage, strict mypy, ruff,
and enforced layer boundaries.
The [coverage gate](../scripts/coverage_gate.py) reads coverage JSON and enforces line and branch
thresholds independently (90% and 80%). CI generates that report with pytest-cov and runs the gate.
CI runs Windows, macOS, and Linux across Python 3.11, 3.12, and 3.13 (nine test jobs).
Of the macOS jobs only Python 3.11 is a required check: hosted macOS runners sometimes go
unassigned (13 of 120 macOS jobs were cancelled in one sample), which once blocked merges.
The macOS 3.12 and 3.13 jobs are informational, so an unassigned runner there is rerun
rather than blocking a merge.
Manually exercise the reader in each DCC's bundled Python at alpha and v1.0.
A one-off mutation-testing pass (mutmut 3.10.0 on `src/pipeline_init`, 6452 mutants, 2026-12-20) found
gaps that line and branch coverage cannot show. The first run killed 5760 mutants, left 483 survivors,
6 timeouts and 203 inconclusive results (a re-run of those killed 151). After adding the tests in #58,
#59 and #60, a second run on `main` at 7b7763e killed 6042 (93.6% of all mutants), left 403 survivors,
6 timeouts and 1 inconclusive result. About 290 of the survivors are harmless (help text and equivalent
rewrites); most of the rest are the `source`, `location` and `reason` details of errors, mainly in
`init`, `bump`, `doctor`, `baseline` and `registry`. Eleven tests (26 parametrized cases) cannot run
under mutmut's rewritten layout (caller-frame, source-text, timing and external-environment checks)
and were excluded. The run was macOS only: mutants that depend on the Windows default encoding were
not exercised, and mutmut still reports some of them as survivors even though a non-UTF-8-locale test
exists since #60. No path-safety bypass was found. This was a one-off run, not part of CI.

## Milestones

- Alpha (0.1.0, released 2026-12-19): delivered the ruleset format, configuration reader,
  JSON output and exit codes, then `init` and bundled `game-ue` and `generic` rulesets, in that order.
- Beta (0.2.0, released 2026-12-21): delivered `check`, exclusions and reasoned exceptions,
  baselines, `bump`, three DCC adapters, then `doctor` and `schema` diagnostics.
- v1.0 (1.0.0, released 2026-12-22): version-control integration examples and English and Japanese
  messages are implemented. Exit criteria are met except for the real-machine acceptance checks
  listed in [DCC checks](dcc-check.md) and [Known gaps](traceability.md#known-gaps). Perforce was checked
  once on a local Helix Core 2026.2 server; other setups remain unverified.
  Completed criteria: [bilingual](../README.md) [READMEs](../README.ja.md),
  [design records (ADRs)](adr/README.md), [security guidance](../SECURITY.md),
  demos in the READMEs and [quickstart image](images/quickstart.svg), and
  frozen IF-001–IF-005 as defined in Interface stability (1.x) above.
  Version 1.0.1 followed with documentation and packaging-metadata fixes.

## Architecture decisions

English MADR records document the accepted decisions:
[zero runtime dependencies](adr/0001-zero-runtime-dependencies.md),
[layers and adapter entry points](adr/0002-layers-and-adapter-entry-points.md),
[TOML configuration and shared reader](adr/0003-toml-configuration-and-shared-reader.md),
and [schema versioning and compatibility](adr/0004-schema-versioning-and-compatibility.md).
