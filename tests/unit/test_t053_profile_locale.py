"""t053 AC-001/AC-002/AC-004/AC-005: Profile defaults and locale/timezone rules.

- New profiles default humanize/portable_cookies to True; every other
  advanced option keeps its previous default (pinned by test).
- locale converges to the zh-CN/en-US enum; timezone must be a valid IANA
  name or null.  The API rejects anything else with a field-level error.
- Timezone -> locale rule: Chinese-region timezones map to zh-CN, all
  others to en-US, empty timezone keeps the current value (None).
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from cbrowser.domain.models import (
    ProfileConfig,
    ProfileCreateRequest,
    ProfileUpdateRequest,
)
from cbrowser.domain.profile_locale import (
    DEFAULT_LOCALE,
    SUPPORTED_LOCALES,
    is_valid_timezone,
    validate_timezone,
)


# Retired in t131: removed `test_chinese_region_timezones_map_to_zh_cn`,
# `test_other_timezones_map_to_en_us`, and `test_empty_timezone_keeps_current_value`
# because `locale_for_timezone` cross-field auto-mutation was abolished (`locale`
# is strictly an explicit user choice decoupled from timezone and proxy region).


def test_supported_locales_are_exactly_zh_cn_and_en_us() -> None:
    assert SUPPORTED_LOCALES == ("zh-CN", "en-US")
    assert DEFAULT_LOCALE == "en-US"


@pytest.mark.parametrize(
    "tz",
    [
        "Asia/Shanghai",
        "America/New_York",
        "Europe/London",
        "UTC",
        "Etc/UTC",
        "Australia/Sydney",
    ],
)
def test_valid_timezones_accepted(tz: str) -> None:
    assert is_valid_timezone(tz) is True


@pytest.mark.parametrize(
    "tz",
    ["Mars/Olympus", "Not/AZone", "Asia/NotACity", "", " ", "GMT+25"],
)
def test_invalid_timezones_rejected(tz: str) -> None:
    assert is_valid_timezone(tz) is False


# t103 retired humanize/human_preset/auto_launch/allow_3p_cookies/transparent_proxy/portable_cookies
# (removed obsolete t053 default-flip tests test_new_profile_defaults, test_create_request_defaults,
# test_existing_profile_values_unchanged_by_upgrade, test_new_profile_stored_with_new_defaults).


def test_create_request_rejects_other_locales() -> None:
    for bad in ("en-GB", "en", "zh", "fr-FR", "ja-JP", "zh-Hans"):
        with pytest.raises(ValidationError) as excinfo:
            ProfileCreateRequest(name="Bad", locale=bad)
        assert "locale" in str(excinfo.value)


def test_create_request_accepts_both_supported_locales() -> None:
    assert ProfileCreateRequest(name="Zh", locale="zh-CN").locale == "zh-CN"
    assert ProfileCreateRequest(name="En", locale="en-US").locale == "en-US"


def test_create_request_rejects_invalid_timezone() -> None:
    with pytest.raises(ValidationError) as excinfo:
        ProfileCreateRequest(name="Bad", timezone="Mars/Olympus")
    assert "timezone" in str(excinfo.value)


def test_create_request_accepts_valid_timezone() -> None:
    req = ProfileCreateRequest(name="Ok", timezone="Asia/Shanghai")
    assert req.timezone == "Asia/Shanghai"


def test_update_request_rejects_invalid_locale_and_timezone() -> None:
    with pytest.raises(ValidationError):
        ProfileUpdateRequest(locale="en-GB")
    with pytest.raises(ValidationError):
        ProfileUpdateRequest(timezone="Not/AZone")
    assert ProfileUpdateRequest(locale="zh-CN").locale == "zh-CN"
    assert ProfileUpdateRequest(timezone="Europe/London").timezone == "Europe/London"
    assert ProfileUpdateRequest(locale=None).locale is None
    assert ProfileUpdateRequest(timezone=None).timezone is None


def test_domain_config_rejects_invalid_locale_and_timezone() -> None:
    with pytest.raises(ValidationError):
        ProfileConfig(name="Bad", locale="en-GB")
    with pytest.raises(ValidationError):
        ProfileConfig(name="Bad", timezone="Mars/Olympus")
    assert ProfileConfig(name="Ok", locale="zh-CN").locale == "zh-CN"
    assert ProfileConfig(name="Ok", timezone="Asia/Taipei").timezone == "Asia/Taipei"
    # Legacy nulls still load: existing stored values are unchanged.
    assert ProfileConfig(name="Legacy", locale=None).locale is None
    assert ProfileConfig(name="Legacy", timezone=None).timezone is None


# Retired in t131: removed `test_empty_timezone_means_unset_everywhere` (which
# asserted `locale_for_timezone("") is None`), replaced by
# `test_t131_empty_timezone_normalizes_to_none_without_locale_coupling`.
def test_t131_empty_timezone_normalizes_to_none_without_locale_coupling() -> None:
    assert validate_timezone("") is None
    assert validate_timezone(None) is None
    assert validate_timezone("Asia/Shanghai") == "Asia/Shanghai"
    assert ProfileCreateRequest(name="Empty", timezone="").timezone is None
    assert ProfileUpdateRequest(timezone="").timezone is None
    assert ProfileConfig(name="Empty", timezone="").timezone is None
# Removed test_stored_empty_timezone_row_loads_as_unset: legacy SQLAlchemy
# cbrowser.adapters.database ORM was retired in single-core cutover (1508ba8).
