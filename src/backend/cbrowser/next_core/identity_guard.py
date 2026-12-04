"""Identity anti-correlation guards, seed-locked hardware tiers, and proxy diagnostics.

Addresses boundary loopholes #01, #02, #03, #05, and #06 from the clean-slate
architecture specification.
"""

from __future__ import annotations

import datetime
import enum
import hashlib
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

FINGERPRINT_SEED_MIN = 100_000
FINGERPRINT_SEED_MAX = 999_999

CHINESE_SPEAKING_COUNTRIES = frozenset({"CN", "HK", "MO", "TW", "SG"})
CHINESE_TIMEZONES = frozenset(
    {
        "Asia/Shanghai",
        "Asia/Chongqing",
        "Asia/Urumqi",
        "Asia/Harbin",
        "Asia/Hong_Kong",
        "Asia/Macau",
        "Asia/Taipei",
        "Asia/Singapore",
    }
)

COUNTRY_DEFAULT_TIMEZONE: dict[str, str] = {
    "CN": "Asia/Shanghai",
    "HK": "Asia/Hong_Kong",
    "MO": "Asia/Macau",
    "TW": "Asia/Taipei",
    "SG": "Asia/Singapore",
    "JP": "Asia/Tokyo",
    "KR": "Asia/Seoul",
    "US": "America/New_York",
    "CA": "America/Toronto",
    "GB": "Europe/London",
    "UK": "Europe/London",
    "DE": "Europe/Berlin",
    "FR": "Europe/Paris",
    "NL": "Europe/Amsterdam",
    "CH": "Europe/Zurich",
    "SE": "Europe/Stockholm",
    "PL": "Europe/Warsaw",
    "IT": "Europe/Rome",
    "ES": "Europe/Madrid",
    "RU": "Europe/Moscow",
    "TR": "Europe/Istanbul",
    "IN": "Asia/Kolkata",
    "AE": "Asia/Dubai",
    "MY": "Asia/Kuala_Lumpur",
    "TH": "Asia/Bangkok",
    "VN": "Asia/Ho_Chi_Minh",
    "ID": "Asia/Jakarta",
    "PH": "Asia/Manila",
    "AU": "Australia/Sydney",
    "NZ": "Pacific/Auckland",
    "BR": "America/Sao_Paulo",
}

_UTC_ALIASES = frozenset({"UTC", "ETC/UTC", "ETC/GMT", "GMT", "UCT", "UNIVERSAL"})

_OFFSET_MINUTES_TO_TIMEZONE: dict[int, str] = {
    480: "Asia/Shanghai",
    540: "Asia/Tokyo",
    420: "Asia/Bangkok",
    330: "Asia/Kolkata",
    240: "Asia/Dubai",
    180: "Europe/Moscow",
    60: "Europe/Berlin",
    120: "Europe/Berlin",
    -240: "America/New_York",
    -300: "America/New_York",
    -360: "America/Chicago",
    -420: "America/Los_Angeles",
    -480: "America/Los_Angeles",
    600: "Australia/Sydney",
    660: "Australia/Sydney",
}


def _is_valid_iana_timezone(value: str) -> bool:
    candidate = value.strip()
    if not candidate:
        return False
    if candidate.upper() in _UTC_ALIASES:
        return True
    try:
        ZoneInfo(candidate)
        return True
    except (ZoneInfoNotFoundError, KeyError, ValueError):
        return False


def _extract_zoneinfo_suffix(raw_path: str) -> str | None:
    marker = "zoneinfo/"
    idx = raw_path.find(marker)
    if idx < 0:
        return None
    zone = raw_path[idx + len(marker) :].strip("/")
    for prefix in ("posix/", "right/"):
        if zone.startswith(prefix):
            zone = zone[len(prefix) :]
    return zone if _is_valid_iana_timezone(zone) else None


def _has_region_term(text: str, terms: tuple[str, ...]) -> bool:
    for term in terms:
        if re.fullmatch(r"[a-z0-9 ]+", term):
            escaped = re.escape(term).replace(r"\ ", r"\s+")
            if re.search(rf"(?:^|[^a-z]){escaped}(?:$|[^a-z])", text, flags=re.IGNORECASE):
                return True
        elif term in text:
            return True
    return False


def infer_proxy_timezone(
    *,
    country_code: str | None = None,
    city: str | None = None,
    region_label: str | None = None,
    name: str | None = None,
) -> str | None:
    """Infer representative IANA timezone from proxy observation or region/name hints."""
    cc = (country_code or "").strip().upper()
    text = f"{city or ''} {region_label or ''} {name or ''}".lower()

    if _has_region_term(text, ("new york", "ny", "纽约", "美东")):
        return "America/New_York"
    if _has_region_term(text, ("chicago", "芝加哥", "美中")):
        return "America/Chicago"
    if _has_region_term(text, ("denver", "丹佛")):
        return "America/Denver"
    if _has_region_term(text, ("los angeles", "california", "la", "seattle", "san jose", "洛杉矶", "美西")):
        return "America/Los_Angeles"
    if _has_region_term(text, ("london", "united kingdom", "uk", "伦敦", "英国")) or cc in {"GB", "UK"}:
        return "Europe/London"
    if _has_region_term(text, ("frankfurt", "berlin", "germany", "法兰克福", "德国")) or cc == "DE":
        return "Europe/Berlin"
    if _has_region_term(text, ("paris", "france", "巴黎", "法国")) or cc == "FR":
        return "Europe/Paris"
    if _has_region_term(text, ("singapore", "新加坡")) or cc == "SG":
        return "Asia/Singapore"
    if _has_region_term(text, ("hong kong", "香港")) or cc == "HK":
        return "Asia/Hong_Kong"
    if _has_region_term(text, ("taipei", "taiwan", "台北", "台湾")) or cc == "TW":
        return "Asia/Taipei"
    if _has_region_term(text, ("macau", "澳门")) or cc == "MO":
        return "Asia/Macau"
    if _has_region_term(text, ("shanghai", "beijing", "china", "shenzhen", "guangzhou", "上海", "北京", "中国")) or cc == "CN":
        return "Asia/Shanghai"
    if _has_region_term(text, ("tokyo", "osaka", "japan", "东京", "大阪", "日本")) or cc == "JP":
        return "Asia/Tokyo"
    if _has_region_term(text, ("seoul", "korea", "首尔", "韩国")) or cc == "KR":
        return "Asia/Seoul"
    if _has_region_term(text, ("sydney", "australia", "悉尼", "澳大利亚")) or cc == "AU":
        return "Australia/Sydney"
    if cc == "US":
        return "America/Los_Angeles"
    return COUNTRY_DEFAULT_TIMEZONE.get(cc)


def detect_host_timezone(
    *,
    env: Mapping[str, str] | None = None,
    localtime_path: Path = Path("/etc/localtime"),
    timezone_file: Path = Path("/etc/timezone"),
    fallback_locale: str | None = None,
) -> str:
    """Resolve host machine IANA timezone deterministically with zero network I/O."""
    active_env = os.environ if env is None else env
    explicit_host = (active_env.get("CBROWSER_HOST_TIMEZONE") or "").strip()
    if _is_valid_iana_timezone(explicit_host):
        return "UTC" if explicit_host.upper() in _UTC_ALIASES else explicit_host

    tz_env = (active_env.get("TZ") or "").strip()
    if _is_valid_iana_timezone(tz_env) and tz_env.upper() not in _UTC_ALIASES:
        return tz_env

    saw_utc = tz_env.upper() in _UTC_ALIASES and bool(tz_env)
    for candidate_path in (localtime_path,):
        try:
            if candidate_path.is_symlink():
                target = os.readlink(candidate_path)
                zone = _extract_zoneinfo_suffix(target)
                if zone:
                    if zone.upper() not in _UTC_ALIASES:
                        return zone
                    saw_utc = True
            if candidate_path.exists():
                resolved = str(candidate_path.resolve())
                zone = _extract_zoneinfo_suffix(resolved)
                if zone:
                    if zone.upper() not in _UTC_ALIASES:
                        return zone
                    saw_utc = True
        except OSError:
            pass

    try:
        if timezone_file.is_file():
            raw_tz = timezone_file.read_text(encoding="utf-8").strip()
            if _is_valid_iana_timezone(raw_tz):
                if raw_tz.upper() not in _UTC_ALIASES:
                    return raw_tz
                saw_utc = True
    except OSError:
        pass

    if env is None:
        now_local = datetime.datetime.now().astimezone()
        tz_key = getattr(now_local.tzinfo, "key", None)
        if isinstance(tz_key, str) and _is_valid_iana_timezone(tz_key) and tz_key.upper() not in _UTC_ALIASES:
            return tz_key
        offset = now_local.utcoffset()
        if offset is not None:
            mins = int(offset.total_seconds() // 60)
            if mins in _OFFSET_MINUTES_TO_TIMEZONE:
                return _OFFSET_MINUTES_TO_TIMEZONE[mins]

    if fallback_locale in {"zh-CN", "zh"}:
        return "Asia/Shanghai"
    if saw_utc:
        return "UTC"
    return "Asia/Shanghai" if fallback_locale else "UTC"


def resolve_effective_timezone(
    *,
    timezone: str | None,
    proxy_id: str | None,
    country_code: str | None = None,
    city: str | None = None,
    region_label: str | None = None,
    proxy_name: str | None = None,
    locale: str = "en-US",
    host_timezone: str | None = None,
) -> tuple[str, str]:
    """Resolve `(effective_timezone, timezone_source)` where source is `manual | proxy | host`."""
    if timezone is not None and timezone.strip():
        return timezone.strip(), "manual"
    if proxy_id:
        inferred = infer_proxy_timezone(
            country_code=country_code,
            city=city,
            region_label=region_label,
            name=proxy_name,
        )
        if inferred:
            return inferred, "proxy"
    resolved_host = (
        host_timezone
        if (host_timezone and _is_valid_iana_timezone(host_timezone))
        else detect_host_timezone(fallback_locale=locale)
    )
    return resolved_host, "host"

_MACOS_HARDWARE_TIERS: tuple[tuple[int, int, int, int], ...] = (
    (8, 8, 1440, 900),
    (8, 16, 1512, 982),
    (10, 16, 1680, 1050),
    (10, 32, 1728, 1117),
    (12, 36, 1920, 1080),
    (14, 36, 1920, 1080),
)

_WINDOWS_HARDWARE_TIERS: tuple[tuple[int, int, int, int], ...] = (
    (4, 8, 1366, 768),
    (6, 16, 1536, 864),
    (8, 16, 1920, 1080),
    (12, 16, 1920, 1080),
    (12, 32, 2560, 1440),
    (16, 32, 2560, 1440),
)


class CloneMode(str, enum.Enum):
    """Explicit dual-mode profile cloning semantics (Loophole #01)."""

    TEMPLATE_NEW_IDENTITY = "template_new_identity"
    STATEFUL_MIGRATION = "stateful_migration"


class ProxyFailureKind(str, enum.Enum):
    """Four-way deterministic proxy diagnostic taxonomy (Loophole #06)."""

    OK = "ok"
    LOCAL_GEOIP_MISSING = "local_geoip_missing"
    PROXY_AUTH_REJECTED = "proxy_auth_rejected"
    PROXY_UNREACHABLE = "proxy_unreachable"
    EGRESS_TARGET_BLOCKED = "egress_target_blocked"


@dataclass(frozen=True)
class HardwareProfile:
    """Seed-locked realistic consumer hardware tier (Loopholes #03 & #05)."""

    platform: str
    cpu_cores: int
    device_memory_gb: int
    screen_width: int
    screen_height: int
    device_pixel_ratio: int = 1


@dataclass(frozen=True)
class IdentityConsistencyIssue:
    code: str
    message_zh: str
    message_en: str


@dataclass(frozen=True)
class IdentityConsistencyReport:
    consistent: bool
    issues: tuple[IdentityConsistencyIssue, ...]
    suggested_locale: str
    suggested_timezone: str | None
    suggested_include_cjk_fonts: bool


@dataclass(frozen=True)
class ProxyDiagnostic:
    kind: ProxyFailureKind
    error_code: str | None
    retryable: bool
    summary_zh: str
    summary_en: str


def derive_seed_from_key(idempotency_key: str) -> int:
    digest = hashlib.sha256(f"cbrowser-seed-v1:{idempotency_key}".encode("utf-8")).digest()
    span = FINGERPRINT_SEED_MAX - FINGERPRINT_SEED_MIN + 1
    return FINGERPRINT_SEED_MIN + (int.from_bytes(digest[:8], "big") % span)


def derive_hardware_profile(
    seed: int,
    platform: str,
    *,
    screen_width: int | None = None,
    screen_height: int | None = None,
) -> HardwareProfile:
    """Deterministically map (seed, platform) to a natural consumer hardware tier.

    Avoids dynamic per-session canvas/audio noise while eliminating cross-profile
    hardware homogeneity on the same host machine (Loophole #03). Honors explicit
    profile screen dimensions when configured so Xvfb, Chromium, and the canvas
    always share a single authoritative resolution (p195).
    """
    if platform not in ("windows", "macos"):
        raise ValueError(f"unsupported fingerprint_platform: {platform!r}")
    if not (FINGERPRINT_SEED_MIN <= seed <= FINGERPRINT_SEED_MAX):
        raise ValueError(f"fingerprint seed out of range: {seed}")
    digest = hashlib.sha256(f"hw-tier-v1:{platform}:{seed}".encode("utf-8")).digest()
    tiers = _MACOS_HARDWARE_TIERS if platform == "macos" else _WINDOWS_HARDWARE_TIERS
    cores, mem_gb, tier_width, tier_height = tiers[int.from_bytes(digest[:4], "big") % len(tiers)]
    resolved_w = screen_width if (screen_width is not None and screen_width > 0) else tier_width
    resolved_h = screen_height if (screen_height is not None and screen_height > 0) else tier_height
    return HardwareProfile(
        platform=platform,
        cpu_cores=cores,
        device_memory_gb=mem_gb,
        screen_width=resolved_w,
        screen_height=resolved_h,
        device_pixel_ratio=1,
    )


def align_identity_to_egress(
    egress_country_code: str | None,
    current_locale: str = "en-US",
    current_timezone: str | None = None,
) -> tuple[str, str | None, bool]:
    """Compute harmonious (locale, timezone, include_cjk_fonts) for an egress region."""
    if not egress_country_code:
        inferred_cjk = current_locale == "zh-CN" or (
            current_timezone in CHINESE_TIMEZONES if current_timezone else False
        )
        return current_locale, current_timezone, inferred_cjk

    cc = egress_country_code.upper()
    if cc in CHINESE_SPEAKING_COUNTRIES:
        tz = COUNTRY_DEFAULT_TIMEZONE.get(cc, "Asia/Shanghai")
        return "zh-CN", None if current_timezone is None else tz, True

    tz = COUNTRY_DEFAULT_TIMEZONE.get(cc, current_timezone)
    return "en-US", None if current_timezone is None else tz, False


def check_identity_consistency(
    *,
    egress_country_code: str | None,
    timezone: str | None,
    locale: str,
    include_cjk_fonts: bool,
) -> IdentityConsistencyReport:
    """Verify quadruple coherence across egress region, timezone, locale, and CJK fonts."""
    issues: list[IdentityConsistencyIssue] = []
    suggested_locale, suggested_tz, suggested_cjk = align_identity_to_egress(
        egress_country_code,
        current_locale=locale,
        current_timezone=timezone,
    )
    cc = egress_country_code.upper() if egress_country_code else None
    effective_chinese_tz = timezone in CHINESE_TIMEZONES if timezone else (cc in CHINESE_SPEAKING_COUNTRIES)

    if cc and cc not in CHINESE_SPEAKING_COUNTRIES and cc not in {"JP", "KR"}:
        if include_cjk_fonts:
            issues.append(
                IdentityConsistencyIssue(
                    code="western_egress_exposes_cjk_fonts",
                    message_zh=f"当前代理出口位于 {cc}，但开启了中文字体暴露，易形成跨区缝合指纹。",
                    message_en=f"Proxy egress is in {cc} while CJK fonts are exposed, creating a cross-region fingerprint mismatch.",
                )
            )
        if locale == "zh-CN":
            issues.append(
                IdentityConsistencyIssue(
                    code="western_egress_with_zh_locale",
                    message_zh=f"当前代理出口位于 {cc}，但浏览器语言为 zh-CN，建议对齐为 en-US。",
                    message_en=f"Proxy egress is in {cc} while browser locale is zh-CN; consider aligning to en-US.",
                )
            )
        if timezone and timezone in CHINESE_TIMEZONES:
            issues.append(
                IdentityConsistencyIssue(
                    code="western_egress_with_chinese_timezone",
                    message_zh=f"当前代理出口位于 {cc}，但显式时区设为 {timezone}，存在明显时区穿帮风险。",
                    message_en=f"Proxy egress is in {cc} while explicit timezone is {timezone}.",
                )
            )

    if (cc in CHINESE_SPEAKING_COUNTRIES or effective_chinese_tz) and locale == "zh-CN" and not include_cjk_fonts:
        issues.append(
            IdentityConsistencyIssue(
                code="zh_locale_missing_cjk_fonts",
                message_zh="浏览器语言为中文（zh-CN）但裁剪隐藏了全部中文字体，会导致网页汉字方块乱码与检测异常。",
                message_en="Locale is zh-CN while CJK fonts are disabled, causing tofu rendering and detection anomalies.",
            )
        )

    return IdentityConsistencyReport(
        consistent=len(issues) == 0,
        issues=tuple(issues),
        suggested_locale=suggested_locale,
        suggested_timezone=suggested_tz,
        suggested_include_cjk_fonts=suggested_cjk,
    )


def classify_proxy_failure(raw_error_code: str | None, *, http_status: int | None = None) -> ProxyDiagnostic:
    """Classify probe or runtime proxy errors into 4 crisp human-actionable buckets."""
    if raw_error_code is None and (http_status is None or 200 <= http_status < 300):
        return ProxyDiagnostic(
            kind=ProxyFailureKind.OK,
            error_code=None,
            retryable=False,
            summary_zh="代理连接正常",
            summary_en="Proxy healthy",
        )

    code = (raw_error_code or "").lower()
    if code in {"geoip_db_missing", "geoip2_missing", "geoip_lookup_failed"}:
        return ProxyDiagnostic(
            kind=ProxyFailureKind.LOCAL_GEOIP_MISSING,
            error_code=code,
            retryable=False,
            summary_zh="本机地理库资源未就绪，请检查离线地理库文件",
            summary_en="Local GeoIP database resource is missing or unreadable",
        )
    if http_status == 407 or code in {"proxy_auth_failed", "auth_rejected", "proxy_credentials_changed"}:
        return ProxyDiagnostic(
            kind=ProxyFailureKind.PROXY_AUTH_REJECTED,
            error_code=code or "proxy_auth_failed",
            retryable=False,
            summary_zh="代理账号或密码认证被拒绝",
            summary_en="Proxy username or password authentication rejected",
        )
    if code in {"proxy_connect_timeout", "proxy_connection_refused", "proxy_dns_failed", "proxy_unreachable"}:
        return ProxyDiagnostic(
            kind=ProxyFailureKind.PROXY_UNREACHABLE,
            error_code=code,
            retryable=True,
            summary_zh="无法连接到代理服务器，请检查地址端口与节点状态",
            summary_en="Cannot reach proxy server host or port",
        )
    return ProxyDiagnostic(
        kind=ProxyFailureKind.EGRESS_TARGET_BLOCKED,
        error_code=code or "echo_unreachable",
        retryable=True,
        summary_zh="代理节点已连通，但无法经其访问外部网络",
        summary_en="Connected to proxy, but outbound internet echo failed",
    )
