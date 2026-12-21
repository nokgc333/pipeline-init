# Architecture Decision Records

These English Markdown Architecture Decision Records (MADR) document accepted
decisions already implemented in the repository. Each record describes the
problem, drivers, the obvious alternatives to the chosen option (not a record of past discussion), outcome, consequences,
and links to implementation and tests. They complement the [design](../design.md)
without reconstructing undocumented discussions or decision dates.

| Number | Title | Status |
| --- | --- | --- |
| 0001 | [Zero runtime dependencies](0001-zero-runtime-dependencies.md) | Accepted |
| 0002 | [Layers and adapter entry points](0002-layers-and-adapter-entry-points.md) | Accepted |
| 0003 | [TOML configuration and shared reader](0003-toml-configuration-and-shared-reader.md) | Accepted |
| 0004 | [Schema versioning and compatibility](0004-schema-versioning-and-compatibility.md) | Accepted |

## How to add a record

Use the next unused four-digit number (currently `0005`) and a descriptive
hyphenated filename. Copy the format of an existing record, document the decision
with repository evidence, and link the new record from this index.
