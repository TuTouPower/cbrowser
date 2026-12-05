"""Profile locale and IANA timezone validation rules.

The Profile language is strictly an explicit user choice (``zh-CN`` or
``en-US``) and never auto-mutates from timezone or proxy region (t131).
An empty timezone (``None``) means dynamically following the bound proxy
(or host timezone in direct mode).
"""

from __future__ import annotations

from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

SUPPORTED_LOCALES: tuple[str, ...] = ("zh-CN", "en-US")
DEFAULT_LOCALE = "en-US"


@lru_cache(maxsize=1)
def _available_timezones() -> frozenset[str]:
    return frozenset(available_timezones())


def is_valid_timezone(value: object) -> bool:
    """Return whether ``value`` is a usable IANA timezone name.

    This answers the narrow "is this a name" question: ``""`` is not a
    name and returns ``False``. Callers that accept "unset" must use
    :func:`validate_timezone`, which normalizes ``""`` to ``None``.
    """
    if not isinstance(value, str) or not value:
        return False
    if value in _available_timezones():
        return True
    # ``available_timezones`` omits a few legacy aliases that ZoneInfo
    # still resolves; accept anything ZoneInfo can load.
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        return False
    return True


def validate_timezone(value: str | None) -> str | None:
    """Pydantic validator: a legal IANA timezone, or ``None`` for auto.

    ``""`` means the same as ``None`` (follow proxy/host timezone) and
    normalizes to ``None`` instead of failing validation.
    """
    if value is None or value == "":
        return None
    if not is_valid_timezone(value):
        raise ValueError(f"Invalid IANA timezone: {value!r}")
    return value


def validate_locale(value: str | None) -> str | None:
    """Pydantic validator: ``zh-CN`` / ``en-US``, or ``None`` for auto."""
    if value is None:
        return None
    if value not in SUPPORTED_LOCALES:
        raise ValueError(
            "Unsupported locale: "
            f"{value!r}; expected one of {', '.join(SUPPORTED_LOCALES)}"
        )
    return value
