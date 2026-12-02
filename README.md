# pipeline-init
English | [日本語](README.ja.md)

![CI](https://github.com/nokgc333/pipeline-init/actions/workflows/ci.yml/badge.svg)

Project scaffolding, naming-convention checks and safe version bumps for game pipelines (Unreal Engine, Houdini, Blender).

## Status

Pre-alpha: repository foundation only; nothing usable yet.
The package currently exposes only `__version__`, with no CLI entry point.
v1.0 is targeted for late December 2026.

## Planned features

- `init`: create a project structure and configuration from a ruleset.
- `check`: report naming and location violations with suggested fixes.
- `bump`: preview the next version and copy files when explicitly applied.
- Shared `pipeline.toml` project configuration read by downstream pipeline tools.
- DCC adapters for Houdini, Unreal Engine, and Blender; Maya can be added later.

## Design

See [the design document](docs/design.md) for scope, architecture, and planned interfaces.

## Development

Prerequisite: [uv](https://docs.astral.sh/uv/) and Python 3.11 or newer.

```sh
uv sync
uv run pytest
uv run ruff check
uv run mypy
```

## License

[MIT](LICENSE) © 2026 Naoki Kaneko.
