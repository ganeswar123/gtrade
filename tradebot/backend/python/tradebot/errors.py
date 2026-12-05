"""Public-safe application errors shared by transport and domain boundaries."""


class DomainError(Exception):
    """An actionable error whose message is safe to return to the owner."""

    def __init__(self, detail: str, status: int = 400) -> None:
        super().__init__(detail)
        self.status = status


class Cancelled(Exception):
    """A deterministic research cancellation or exhausted wall-clock budget."""
