# 0002: Layers and adapter entry points

## Status

Accepted

## Context and Problem Statement

The CLI, project operations, configuration reader, and DCC adapters share one
distribution, but the core must remain independent of DCCs and version control.
Built-in and installed third-party adapters need a common discovery mechanism.
The reader must also work when used directly from source inside a DCC.

## Decision Drivers

- Keep dependencies directed from entry to application to core.
- Keep configuration parsing usable independently of CLI and adapter behavior.
- Support installed adapter extensions without static imports of implementations.
- Preserve built-in adapter discovery without installed package metadata.
- Enforce architectural boundaries with static import tests.

## Considered Options

- Keep layers and built-in adapters in one distribution with an application registry.
- Distribute each adapter as a separate package using the entry-point mechanism.
- Import adapter implementations directly from CLI or application modules.

## Decision Outcome

Keep one distribution with entry, application, core, adapter, and configuration
responsibilities. Configuration modules belong to core for import enforcement.
Entry modules are `cli`, `__main__`, and the package initializer.
The initializer imports only the public `api` module.
Application modules include `api`, `init`, and `registry`.
Core cannot import application or entry modules; application cannot import entry.

Place adapter contracts and discovery in the application-layer `registry`.
Discover installed adapters through the `pipeline_init.adapters` entry-point group.
Resolve built-ins through a name-to-`module:attribute` table and import by string.
Load the selected factory and reject duplicate registrations and invalid contracts.

Forbid static adapter imports outside the adapter package.
Built-in adapters depend only on registry contracts, their shared JSON helper,
and the standard library. DCC SDK and version-control imports are forbidden.
`tests/test_layers.py` checks imports, including those nested inside functions.

## Consequences

### Good

- Core and configuration code remain independent of CLI and DCC implementations.
- Third-party adapters can use the same contracts as the built-in adapters.
- Built-ins remain available when entry-point metadata is absent.

### Bad

- Dynamic factory loading requires runtime contract and error checks.
- New top-level modules must be assigned to an enforced layer.
- Adapter code must stay within the restricted dependency boundary.

## Links

- [Architecture and adapter interface](../design.md).
- [Registry contracts and discovery](../../src/pipeline_init/registry.py).
- [Built-in adapter package](../../src/pipeline_init/adapters/__init__.py).
- [Layer enforcement and checker tests](../../tests/test_layers.py).
- [Entry-point discovery and contract tests](../../tests/test_registry.py).
- [Built-in discovery and dependency tests](../../tests/test_adapters_builtin.py).
