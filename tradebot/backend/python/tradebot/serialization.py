"""Decimal-preserving storage and JSON compatible with the existing Angular API."""

from datetime import UTC, datetime
from enum import Enum

import simplejson
from pydantic import BaseModel


def utc_now() -> datetime:
    """Return an aware UTC timestamp."""
    return datetime.now(UTC)


def as_utc(value: datetime) -> datetime:
    """Restore UTC on SQLite test timestamps and normalize aware production timestamps."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def json_default(value: object) -> object:
    """Serialize public models without changing Decimal numbers into JSON strings."""
    if isinstance(value, BaseModel):
        return value.model_dump(mode="python", by_alias=True)
    if isinstance(value, datetime):
        return as_utc(value).isoformat().replace("+00:00", "Z")
    if isinstance(value, Enum):
        return value.value
    if hasattr(value, "isoformat"):
        return value.isoformat()
    raise TypeError("Unsupported JSON value")


def dumps(value: object) -> str:
    """Preserve exact decimal digits in persisted manifests and API reports."""
    return simplejson.dumps(value, default=json_default, use_decimal=True, allow_nan=False,
                            separators=(",", ":"), ensure_ascii=False)


def loads(value: str | bytes) -> object:
    """Parse broker/dataset decimals without binary floating-point conversion."""
    return simplejson.loads(value, use_decimal=True, allow_nan=False)
