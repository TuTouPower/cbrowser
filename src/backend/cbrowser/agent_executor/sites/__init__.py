"""``cbrowser-agent site`` adapter framework (t0380)."""

from .errors import RiskBlockedError, SiteError, SiteLoadError
from .registry import (
    ActionDef,
    SiteAdapter,
    SiteRegistry,
    load_registry,
    validate_params,
)
from .runtime import (
    Credential,
    ProfileLock,
    SiteConfigStore,
    SiteContext,
    assert_confirmed,
    assert_network_policy,
    build_same_origin_fetch_js,
    check_network_policy,
    detect_risk_signal,
    parse_fetch_payload,
    scrub_secrets,
    stringify_big_int_ids,
)

__all__ = [
    "ActionDef",
    "Credential",
    "ProfileLock",
    "RiskBlockedError",
    "SiteAdapter",
    "SiteConfigStore",
    "SiteContext",
    "SiteError",
    "SiteLoadError",
    "SiteRegistry",
    "assert_confirmed",
    "assert_network_policy",
    "build_same_origin_fetch_js",
    "check_network_policy",
    "detect_risk_signal",
    "load_registry",
    "parse_fetch_payload",
    "scrub_secrets",
    "stringify_big_int_ids",
    "validate_params",
]
