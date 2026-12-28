"""Times, which are always in UTC and always say so."""

from datetime import UTC, datetime


def utc_now() -> datetime:
    return datetime.now(UTC)


def aware(when: datetime) -> datetime:
    """SQLite gives times back without their zone, which is always UTC."""
    return when if when.tzinfo else when.replace(tzinfo=UTC)
