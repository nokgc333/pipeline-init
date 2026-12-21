# 0003: TOML configuration and shared reader

## Status

Accepted

## Context and Problem Statement

Project structure and naming rules form a shared configuration contract for six
downstream tools: `scene-checker`, `asset-tracker`, `usd-bridge`, `farm-dispatcher`,
`ue-import-validator`, and `ue-project-auditor`.
Consumers need consistent project discovery, ruleset resolution, and validation.
Each tool also needs settings whose meaning belongs to that tool.

## Decision Drivers

- Share the IF-001 project contract and reader across all six consumers.
- Parse configuration with the standard library.
- Keep tool-specific validation with the owning tool.
- Validate rulesets before their naming rules are used.
- Treat configuration as data and expose immutable loaded values.

## Considered Options

- Use TOML files and the shared `pipeline_init.load` reader API.
- Have consumers parse the shared TOML files independently.
- Validate configuration at runtime through a third-party JSON Schema engine.

## Decision Outcome

Store project configuration in root-level `pipeline.toml` and rulesets in TOML.
Expose `pipeline_init.load(start=".", ruleset=None)` as the shared reader.
It discovers the nearest project configuration upward from the starting path and
returns a `Project` with the root, immutable configuration, and resolved ruleset.

Resolve an explicit ruleset argument first, then `project.ruleset_file`, then the
recorded bundled name. Check the loaded ruleset name and version against the project.
Require each `[tool.<name>]` value to be a table, preserve its contents, and leave
validation of those contents to the owning tool.

Use `tomllib` and runtime parsers for structural and semantic checks.
Bundled JSON Schemas describe the data models for tooling; loading does not use a
JSON Schema engine. Ruleset safety checks, including token-pattern restrictions,
glob limits, and folder-path validation, belong at load time.
See [SECURITY.md](../../SECURITY.md) for limits and their scope; matching also
enforces path limits, and accepted patterns do not guarantee bounded total work.

## Consequences

### Good

- Consumers share discovery and validation behavior through one public API.
- Tools can extend their own tables without adding tool-specific reader logic.
- Immutable configuration prevents accidental changes after loading.

### Bad

- Each tool must validate its own settings before using them.
- Runtime semantic checks go beyond what the bundled JSON Schemas express.
- Safety checks have limitations documented in the security policy.

## Links

- [Shared API implementation](../../src/pipeline_init/api.py).
- [Project parser and tool tables](../../src/pipeline_init/config/project.py).
- [Ruleset parser and resolution](../../src/pipeline_init/config/rulesets.py).
- [Reader API tests](../../tests/test_api.py) and [project tests](../../tests/config/test_project.py).
- [Ruleset tests](../../tests/config/test_rulesets.py) and [schema tests](../../tests/test_schemas.py).
- [Token-pattern safety tests](../../tests/test_token_pattern_safety.py).
- [Glob limit tests](../../tests/test_glob_limits.py).
