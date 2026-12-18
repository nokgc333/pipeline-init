"""Provide shared errors with source locations."""


class PipelineInitError(ValueError):
    """Invalid configuration or ruleset."""

    def __init__(self, source: str, location: str, reason: str) -> None:
        self.source = source
        self.location = location
        self.reason = reason
        super().__init__(f"{source}: {location}: {reason}")


class ConflictError(PipelineInitError):
    """Refused because the operation would overwrite something."""


class BumpInputError(PipelineInitError):
    """The input cannot be bumped safely."""


class AdapterError(PipelineInitError):
    """Invalid adapter registration, contract, or output."""
