# Design

This document describes planned behavior, not an implemented API.
The current foundation exposes only `__version__` and has no CLI entry point.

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

One Python distribution contains CLI, core, adapter, and configuration layers.
The CLI will use standard-library `argparse` and coordinate filesystem operations.
The core accepts paths and rulesets and returns findings; it knows nothing about DCCs
or version control.
Adapters provide DCC-specific defaults and generated configuration files.
They are discovered through the `pipeline_init.adapters` entry-point group.
The shared configuration reader loads and validates the public configuration contract.
The core and adapters depend on this reader, as do downstream tools.

Runtime dependencies remain empty because the reader must run inside Python bundled
with Unreal Engine, Houdini, and Blender without installing external packages.
TOML is read using standard-library `tomllib`; paths use `pathlib`.
Tests will enforce dependency direction to keep DCC and version-control concerns out of the core.

```mermaid
flowchart TD
  CLI[CLI] --> CORE[Core]
  CLI --> ADAPTERS[DCC adapters]
  CORE --> CONFIG[Configuration reader]
  ADAPTERS --> CONFIG
  TOOLS[Six downstream tools] --> CONFIG
  CONFIG --> FILE[pipeline.toml]
```

## Interfaces

### IF-001: Project configuration

`init` will create `pipeline.toml` at the project root.

```toml
[pipeline]
schema_version = "1.0"

[project]
name = "sample-game"
ruleset = "game-ue"
ruleset_version = "1.0.0"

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

### IF-002: Machine output and exit codes

Every command will support `--format json` on standard output.
Diagnostics go to standard error.
Output compatibility follows the same major/minor rules as IF-001.

| Code | Meaning |
| --- | --- |
| 0 | Success; no violations |
| 1 | Violations found by `check` |
| 2 | Invalid command usage or arguments |
| 3 | Invalid configuration or ruleset |
| 4 | Conflict; operation stopped to prevent overwrite |
| 5 | Unexpected internal error |

### IF-003: Shared report format

Checking tools will share this report structure; `asset-tracker` will consume it
to identify versions that passed validation.

```json
{
  "format": "pipeline-report",
  "version": "1.0",
  "tool": "pipeline-init",
  "tool_version": "1.0.0",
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
The shared adapter contract covers name, default folders, emitted files, and rule defaults.
A future Maya adapter can register from another package without changes to the core.

### IF-005: Standard-input path lists

`check --stdin` will accept one path per line.
Adding `-z` selects NUL delimiters for unambiguous path lists, including paths with spaces.
Git pre-commit hooks and Perforce triggers convert their inputs to this contract.

## Safety principles

- Never overwrite existing files; stop on conflicts and explain the affected paths.
- `bump` previews by default; `bump --apply` copies to the next version so older versions remain.
- Resolve and validate paths so they cannot escape the project root.
- Treat configuration as data; never execute code from it.
- Suggest corrections for violations instead of automatically renaming files.

## Testing strategy

Write core and reader tests before implementation: red, green, then refactor.
Target approximately 70% unit tests, 10% property-based tests, and 20% CLI integration tests.
Unit tests cover parsing, templates, versions, exceptions, baselines, and configuration validation.
Future property-based tests check template round trips and versions exceeding existing maxima.
CLI and adapter integration tests use temporary directories and verify output, exit codes,
and preservation of existing files.
Quality targets are at least 90% line coverage and 80% branch coverage, strict mypy, ruff,
and enforced layer boundaries.
CI targets Windows and Linux across Python 3.11, 3.12, and 3.13, and macOS with Python 3.11 only, because hosted macOS runners are often unavailable.
Manually exercise the reader in each DCC's bundled Python at alpha and v1.0.
An optional mutation-testing pass is planned before v1.0.

## Milestones

- Alpha, 2026-12-14 (0.1.0): ruleset format, configuration reader, JSON output and exit codes,
  then `init` and bundled `game-ue` and `generic` rulesets, in that order.
  Exit requires the alpha scope, passing CI on three OSes, and DCC reader checks.
- Beta, 2026-12-21 (0.2.0): `check`, exclusions and reasoned exceptions, baselines, `bump`,
  three DCC adapters, then `doctor` and `schema` diagnostics.
  Exit requires the beta scope, quality targets, and a reproducible bundled-ruleset workflow.
- v1.0, 2026-12-28: version-control integration examples, English and Japanese messages,
  documentation, and demos, following the beta scope.
  Exit requires bilingual READMEs, design records, security guidance, demos, and frozen IF-001–IF-005.

## Architecture decisions

Future English MADR records will live in `docs/adr/` and cover:

- Zero runtime dependencies and compatibility with bundled DCC Python.
- Layer boundaries and adapter discovery through entry points.
- TOML configuration and the shared reader contract.
- Configuration schema versioning and compatibility policy.
