"""Provide shared errors with source locations."""


class PipelineInitError(ValueError):
    """Invalid configuration or ruleset."""

    def __init__(self, source: str, location: str, reason: str) -> None:
        self.source = source
        self.location = location
        super().__init__(f"{source}: {location}: {reason}")
