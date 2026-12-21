# 0001: Zero runtime dependencies

## Status

Accepted

## Context and Problem Statement

The shared configuration reader must run inside the Python bundled with Houdini,
Blender, and Unreal Engine without installing external packages.
The CLI and reader ship in the same Python distribution.
Runtime libraries would therefore also become dependencies of embedded readers.
Actual compatibility with each DCC installation requires separate acceptance checks.

## Decision Drivers

- Run the reader without adding packages to DCC Python environments.
- Keep runtime dependencies empty across the distribution.
- Use Python 3.11 or newer, which includes `tomllib` in the standard library.
- Keep development and validation tools outside the runtime dependency set.

## Considered Options

- Use the standard library for runtime parsing, validation, and filesystem work.
- Depend on third-party TOML or validation libraries at runtime.

## Decision Outcome

Use only the Python standard library at runtime and require Python >=3.11.
Package metadata declares `dependencies = []`.
TOML parsing uses `tomllib`.
Runtime parsers perform semantic validation without a JSON Schema engine.

Keep pytest, hypothesis, ruff, and mypy in the development dependency group.
The JSON Schema validator used by tests is also development-only.
Mutmut was used for the one-off mutation-testing pass recorded in the design;
it is a development tool, not a runtime dependency or a declared dev-group entry.

## Consequences

### Good

- Loading the reader does not require installing third-party runtime libraries.
- Built-in adapters can load from source without installed distribution metadata.
- Development checks can use external tools without changing the runtime contract.

### Bad

- Python versions older than 3.11 are unsupported.
- Semantic validation must be maintained in the runtime parsers.
- Automated tests do not replace checks inside actual DCC installations.

## Links

- [Package metadata and development dependencies](../../pyproject.toml).
- [Project TOML parser](../../src/pipeline_init/config/project.py).
- [Ruleset TOML parser](../../src/pipeline_init/config/rulesets.py).
- [All runtime imports and empty project dependencies](../../tests/test_runtime_dependencies.py).
- [Adapter dependency checks](../../tests/test_layers.py):
  `test_builtin_adapter_dependencies` checks standard-library-only external imports.
- [Isolated source-loading tests](../../tests/test_adapters_builtin.py):
  `test_plain_source_discovery_and_imports` runs Python with `-I -S`.
- [Design and mutation-testing results](../design.md).
