"""Read-only typed view and SHA-256 self-hash verification for ``foreglass.radar_state.v1``.

Neither ``radar_state.json`` nor any object in this module is a scored binary forecast or a
declared probability: ``RadarState`` always carries ``is_forecast=False`` and ``probability=None``.
Importing, parsing or verifying makes no network request.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from comuvia import Issue, RefusalError, parse_json

from . import reasons
from .catalog import _freeze_value
from .client import Artifact

RADAR_SCHEMA_VERSION = "foreglass.radar_state.v1"
KNOWN_RADAR_TOP_LEVEL_FIELDS = frozenset({
    "sha256",
    "schema_version",
    "generated_utc",
    "originators",
    "engine",
    "issuers",
    "treasury",
})
_LOWER_HEX64 = re.compile(r"[0-9a-f]{64}\Z")


def _raw_bytes(data: bytes | Artifact) -> bytes:
    if isinstance(data, Artifact):
        return data.data
    if isinstance(data, (bytes, bytearray, memoryview)):
        return bytes(data)
    raise TypeError("data must be bytes or foreglass.Artifact")


def _normalize_hex64(digest: str) -> str | None:
    if not isinstance(digest, str):
        return None
    stripped = digest.removeprefix("sha256:")
    return stripped if _LOWER_HEX64.match(stripped) else None


def _opt_str(mapping: Mapping, key: str) -> str | None:
    val = mapping.get(key)
    return val if isinstance(val, str) else None


def _opt_num(mapping: Mapping, key: str) -> float | int | None:
    val = mapping.get(key)
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return val
    return None


def _opt_int(mapping: Mapping, key: str) -> int | None:
    val = mapping.get(key)
    if isinstance(val, int) and not isinstance(val, bool):
        return val
    return None


def _opt_bool(mapping: Mapping, key: str) -> bool | None:
    val = mapping.get(key)
    return val if isinstance(val, bool) else None


@dataclass(frozen=True)
class RadarVerification:
    """Result of offline ``radar_state.json`` integrity and schema verification."""

    ok: bool
    raw_sha256: str
    declared_sha256: str | None
    computed_sha256: str | None
    digest_match: bool
    schema_version: str | None
    issues: tuple[Issue, ...] = ()


@dataclass(frozen=True)
class RadarIssuer:
    """One market-implied spread/PD issuer observation in ``radar_state.json`` (no agency ratings)."""

    ticker: str
    name: str | None
    entity_type: str | None
    tier: str | None
    sector: str | None
    hub: str | None
    bp: float | int | None
    pd: float | int | None
    tenor_yr: float | int | None
    spread_regime: str | None
    pos: int | None
    notional_m: float | int | None
    ai: bool | None
    raw: Mapping = field(repr=False)

    @classmethod
    def from_json(cls, row: Mapping) -> RadarIssuer:
        ticker = row.get("t") if isinstance(row.get("t"), str) else row.get("ticker")
        if not isinstance(ticker, str) or not ticker:
            raise ValueError("issuer row requires a non-empty string 't' or 'ticker'")
        return cls(
            ticker=ticker,
            name=_opt_str(row, "name"),
            entity_type=_opt_str(row, "entity_type"),
            tier=_opt_str(row, "tier"),
            sector=_opt_str(row, "sector"),
            hub=_opt_str(row, "hub"),
            bp=_opt_num(row, "bp"),
            pd=_opt_num(row, "pd"),
            tenor_yr=_opt_num(row, "tenor_yr"),
            spread_regime=_opt_str(row, "spread_regime"),
            pos=_opt_int(row, "pos"),
            notional_m=_opt_num(row, "notional_m"),
            ai=_opt_bool(row, "ai"),
            raw=_freeze_value(dict(row)),
        )


@dataclass(frozen=True)
class RadarTreasuryPoint:
    """One sovereign debt-service observation point in ``radar_state.json``."""

    month: str
    int_bn: float | int | None
    debt_tn: float | int | None
    rate: float | int | None
    raw: Mapping = field(repr=False)

    @classmethod
    def from_json(cls, row: Mapping) -> RadarTreasuryPoint:
        month = row.get("m") if isinstance(row.get("m"), str) else row.get("month")
        if not isinstance(month, str) or not month:
            raise ValueError("treasury row requires a non-empty string 'm' or 'month'")
        return cls(
            month=month,
            int_bn=_opt_num(row, "int_bn"),
            debt_tn=_opt_num(row, "debt_tn"),
            rate=_opt_num(row, "rate"),
            raw=_freeze_value(dict(row)),
        )


@dataclass(frozen=True)
class RadarState:
    """Typed, read-only view of ``foreglass.radar_state.v1``. Never a forecast or a probability."""

    schema_version: str
    generated_utc: str | None
    sha256: str | None
    raw_sha256: str
    originators: tuple[str | Mapping, ...]
    engine: Mapping
    issuers: tuple[RadarIssuer, ...]
    treasury: tuple[RadarTreasuryPoint, ...]
    raw: Mapping = field(repr=False)
    is_forecast: bool = False
    probability: None = None

    @property
    def unknown_top_level_fields(self) -> Mapping:
        return MappingProxyType({k: v for k, v in self.raw.items() if k not in KNOWN_RADAR_TOP_LEVEL_FIELDS})

    def issuer(self, ticker: str) -> RadarIssuer | None:
        for item in self.issuers:
            if item.ticker == ticker:
                return item
        return None

    def issuers_by_tier(self, tier: str) -> tuple[RadarIssuer, ...]:
        return tuple(item for item in self.issuers if item.tier == tier)


def verify_radar_state(
    data: bytes | Artifact,
    *,
    expected_raw_sha256: str | None = None,
) -> RadarVerification:
    """Verify ``radar_state.json`` strict JSON syntax, schema, canonical self-hash and optional raw SHA-256."""
    raw_bytes = _raw_bytes(data)
    raw_hex = hashlib.sha256(raw_bytes).hexdigest()
    raw_sha256 = "sha256:" + raw_hex
    issues: list[Issue] = []

    if expected_raw_sha256 is not None:
        norm_expected = _normalize_hex64(expected_raw_sha256)
        if norm_expected is None:
            issues.append(Issue("", reasons.DIGEST_MISMATCH, "expected_raw_sha256 is not a valid 64-hex SHA-256 digest"))
        elif norm_expected != raw_hex:
            issues.append(Issue("", reasons.DIGEST_MISMATCH, f"raw bytes hash to {raw_sha256}, expected sha256:{norm_expected}"))

    try:
        doc = parse_json(raw_bytes)
    except RefusalError as error:
        codes = ", ".join(sorted(error.codes))
        issues.append(Issue("", reasons.PARSE_REFUSED, f"strict parser refused radar_state ({codes})"))
        return RadarVerification(False, raw_sha256, None, None, False, None, tuple(issues))

    if not isinstance(doc, dict):
        issues.append(Issue("", reasons.SCHEMA_MISMATCH, "radar_state root must be a JSON object"))
        return RadarVerification(False, raw_sha256, None, None, False, None, tuple(issues))

    schema_version = doc.get("schema_version") if isinstance(doc.get("schema_version"), str) else None
    if schema_version != RADAR_SCHEMA_VERSION:
        issues.append(
            Issue(
                "/schema_version",
                reasons.SCHEMA_MISMATCH,
                f"expected {RADAR_SCHEMA_VERSION!r}, found {doc.get('schema_version')!r}",
            )
        )

    for list_key, ticker_keys in (("issuers", ("t", "ticker")), ("treasury", ("m", "month"))):
        seq = doc.get(list_key)
        if not isinstance(seq, list):
            issues.append(Issue(f"/{list_key}", reasons.SCHEMA_MISMATCH, f"{list_key} must be a JSON array"))
        else:
            for idx, item in enumerate(seq):
                if not isinstance(item, Mapping) or not any(isinstance(item.get(k), str) and item.get(k) for k in ticker_keys):
                    issues.append(
                        Issue(
                            f"/{list_key}/{idx}",
                            reasons.SCHEMA_MISMATCH,
                            f"{list_key}[{idx}] must be an object with key {ticker_keys[0]!r}",
                        )
                    )

    declared_raw = doc.get("sha256")
    declared = declared_raw if isinstance(declared_raw, str) else None
    if declared is None or not _LOWER_HEX64.match(declared):
        issues.append(Issue("/sha256", reasons.DIGEST_MISMATCH, "sha256 must be 64 lowercase hexadecimal characters"))
        return RadarVerification(False, raw_sha256, declared, None, False, schema_version, tuple(issues))

    payload = {k: v for k, v in doc.items() if k != "sha256"}
    computed = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    ).hexdigest()
    digest_match = computed == declared
    if not digest_match:
        issues.append(
            Issue(
                "/sha256",
                reasons.DIGEST_MISMATCH,
                f"declared self-hash {declared} does not match computed {computed}",
            )
        )

    return RadarVerification(
        ok=not issues,
        raw_sha256=raw_sha256,
        declared_sha256=declared,
        computed_sha256=computed,
        digest_match=digest_match,
        schema_version=schema_version,
        issues=tuple(issues),
    )


def read_radar_state(
    data: bytes | Artifact,
    *,
    verify_sha256: bool = True,
    expected_raw_sha256: str | None = None,
) -> RadarState:
    """Parse ``radar_state.json`` into a frozen ``RadarState``, enforcing self-hash verification by default."""
    raw_bytes = _raw_bytes(data)
    verification = verify_radar_state(raw_bytes, expected_raw_sha256=expected_raw_sha256)
    blocking = (
        verification.issues
        if verify_sha256
        else tuple(
            iss
            for iss in verification.issues
            if not (iss.code == reasons.DIGEST_MISMATCH and iss.pointer == "/sha256")
        )
    )
    if blocking:
        raise RefusalError(list(blocking))

    doc = parse_json(raw_bytes)
    assert isinstance(doc, dict)
    raw_originators = doc.get("originators")
    originators: tuple[str | Mapping, ...] = (
        tuple(
            o if isinstance(o, str) else _freeze_value(dict(o))
            for o in raw_originators
            if isinstance(o, (str, Mapping))
        )
        if isinstance(raw_originators, list)
        else ()
    )
    raw_engine = doc.get("engine")
    engine = _freeze_value(dict(raw_engine)) if isinstance(raw_engine, Mapping) else MappingProxyType({})
    issuers = tuple(RadarIssuer.from_json(item) for item in doc["issuers"])
    treasury = tuple(RadarTreasuryPoint.from_json(item) for item in doc["treasury"])
    return RadarState(
        schema_version=doc["schema_version"],
        generated_utc=_opt_str(doc, "generated_utc"),
        sha256=_opt_str(doc, "sha256"),
        raw_sha256=verification.raw_sha256,
        originators=originators,
        engine=engine,
        issuers=issuers,
        treasury=treasury,
        raw=_freeze_value(doc),
        is_forecast=False,
        probability=None,
    )
