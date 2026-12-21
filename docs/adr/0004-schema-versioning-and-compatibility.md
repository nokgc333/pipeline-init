# 0004: Schema versioning and compatibility

## Status

Accepted

## Context and Problem Statement

Downstream tools consume project configuration and machine-readable command output.
They need to distinguish incompatible formats from compatible additions.
The Python distribution also has a release version, separate from those formats.
Changing the package release does not by itself change a schema version.

## Decision Drivers

- Give IF-001 configuration and IF-002 JSON output explicit format versions.
- Reject incompatible configuration before using it.
- Accept newer minor formats while making partial understanding visible.
- Keep package releases, schema versions, and ruleset versions distinct.

## Considered Options

- Use major/minor compatibility checks and ignore unknown project fields.
- Require an exact schema-version match before loading configuration.

## Decision Outcome

Use `schema_version = "1.0"` for the current project configuration format.
The value is a `MAJOR.MINOR` string, not a Python package version.
A major mismatch stops loading with `ConfigError`.
A newer minor is accepted with `ConfigWarning`; unknown project fields are ignored.
Known fields still undergo their normal validation.
Tool-table contents are preserved for their owning tools rather than discarded.

IF-002 JSON output declares `schema_version` as `"1.0"` and follows the same
major/minor compatibility rule. Consumers must reject a different major, accept a
newer minor with a warning, and ignore unknown fields.
The implementation emits this versioned envelope; it is not a JSON result reader.
Raw `schema NAME` output without `--output` is the documented envelope exception.

Version the Python package using SemVer (`MAJOR.MINOR.PATCH`).
Before 1.0, minor releases may introduce breaking changes; a package `0.Y.Z`
release can still read and emit schema `1.0`.
The release process keeps package metadata, the exposed version, and release tags
aligned; see [Releasing](../releasing.md).
Rulesets carry their own versions, checked separately during resolution.

## Consequences

### Good

- Compatible project additions do not require an exact-version reader upgrade.
- Major mismatches fail explicitly instead of silently changing interpretation.
- Package releases can evolve independently of the public data-format versions.

### Bad

- A newer minor may contain fields the current reader cannot use.
- JSON consumers must implement the compatibility rule themselves.
- Pre-1.0 package consumers must account for potentially breaking minor releases.

## Links

- [IF-001 and IF-002 contracts](../design.md).
- [Configuration version checks](../../src/pipeline_init/config/project.py).
- [Project JSON Schema](../../src/pipeline_init/schemas/project.schema.json).
- [Configuration compatibility tests](../../tests/config/test_project.py).
- [Schema and parser agreement tests](../../tests/test_schemas.py).
- [JSON envelope implementation](../../src/pipeline_init/output.py) and [tests](../../tests/test_output.py).
- [Package metadata](../../pyproject.toml) and [version consistency tests](../../tests/test_package.py).
