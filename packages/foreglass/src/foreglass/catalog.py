"""Typed, read-only view of the published ForeGlass lanes and readings.

Every lane field keeps the meaning the provider's artifact declares (see
``FIELD_MEANINGS``); nothing is upgraded into a stronger claim. In particular:
``lo``/``hi`` carry no declared coverage level; ``due`` is a grading date, not a target
period; ``sealed_at`` is a registration date without a time of day; ``built`` is a build
date, not a publication time; readings are index readings, never forecasts or
probabilities.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from types import MappingProxyType

from comuvia import Issue, RefusalError, parse_json

from . import reasons
from .client import Artifact

_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
_HELD_READING_STATUSES = frozenset({"held", "paused", "archived", "expired"})


def _parse_iso_date(value: object) -> date | None:
    if not isinstance(value, str) or not _ISO_DATE.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None

KNOWN_TOP_LEVEL_FIELDS = frozenset({"_schema", "tier", "built", "registry_schema", "seal", "counts", "counts_basis", "lanes", "commitments"})
KNOWN_COMMITMENT_FIELDS = frozenset({"id", "core_sha256", "held_commitment", "sealed_at"})
KNOWN_LANE_FIELDS = frozenset({
    "id", "metric", "due", "predShort", "predFull", "kind", "arm", "status", "naive_value", "scope", "sha",
    "statement", "source", "criteria", "qid", "sealed_at", "prompt_version", "val", "lo", "hi", "model", "unit",
    "gkey", "obsKey", "marker", "arm_label", "validation_status", "core_sha256", "validation_card_url", "caveat",
    "caveat_id", "withheld_fields", "held_commitment", "seal_reveal",
})
# Keys expected once grading begins; recognized, but normalizing outcomes is unsupported in 0.1.
OUTCOME_FIELD_NAMES = frozenset({
    "outcome", "outcomes", "observed", "actual", "resolved", "resolved_value", "resolution", "graded", "graded_at",
    "grade", "score", "brier", "hit", "result",
})
STATEMENT_LIMIT, CRITERIA_LIMIT = 320, 220

FIELD_MEANINGS = MappingProxyType({
    "val": "binary lanes: the declared probability of the lane's event; interval lanes: the centre; point lanes: the value",
    "lo": "interval lower bound with no declared coverage level; on a binary lane, a CI on the probability",
    "hi": "interval upper bound with no declared coverage level; engine intervals can be scenario spans (val == hi)",
    "due": "the provider's grading date, not a target period",
    "sealed_at": "the registration date, with no time of day",
    "built": "a build date of the ledger, not a publication time",
    "scope": "a provider label, not a verified geography code",
    "unit": "a shortened display unit; the full unit is the third gkey segment",
    "qid": "q:<metric>@<due>; may be blank",
    "gkey": "<qid>||<kind>||<full unit>; provider variants (arms) of one question share it",
    "statement": "provider text, cut without an ellipsis at 320 characters",
    "criteria": "provider text, cut without an ellipsis at 220 characters",
    "caveat_id": "provider caveat code, e.g. crisis-hazard-model-conditional or outcome-published-before-seal",
    "withheld_fields": "fields the provider withheld from the public lane",
    "naive_value": "a provider baseline value; never a probability",
    "counts_basis": "how counts.included relates to the lanes published in full",
    "held_commitment": "salted SHA-256 commitment under recipe comuvia.held-lane-commitment/v2 published while a lane is held",
    "seal_reveal": "released salt and canonical core JSON string for recomputing a lane's held_commitment",
})


def _optional(lane: Mapping, key: str):
    return lane.get(key)


@dataclass(frozen=True)
class Lane:
    """One published lane. ``raw`` holds every field as published, including unknown ones."""

    id: str
    kind: str
    metric: str
    due: str
    qid: str
    gkey: str
    arm: str
    status: str
    validation_status: str
    scope: str
    unit: str
    val: float
    lo: float | None
    hi: float | None
    sealed_at: str
    statement: str | None
    criteria: str | None
    source: str | None
    model: str | None
    caveat: str | None
    caveat_id: str | None
    withheld_fields: tuple[str, ...]
    raw: Mapping = field(repr=False)

    @classmethod
    def from_json(cls, lane: Mapping) -> Lane:
        return cls(
            id=lane["id"], kind=lane["kind"], metric=lane["metric"], due=lane["due"], qid=lane["qid"],
            gkey=lane["gkey"], arm=lane["arm"], status=lane["status"], validation_status=lane["validation_status"],
            scope=lane["scope"], unit=lane["unit"], val=lane["val"], lo=lane["lo"], hi=lane["hi"],
            sealed_at=lane["sealed_at"], statement=_optional(lane, "statement"), criteria=_optional(lane, "criteria"),
            source=_optional(lane, "source"), model=_optional(lane, "model"), caveat=_optional(lane, "caveat"),
            caveat_id=_optional(lane, "caveat_id"), withheld_fields=tuple(lane.get("withheld_fields") or ()),
            raw=MappingProxyType(dict(lane)),
        )

    @property
    def unknown_fields(self) -> Mapping:
        return MappingProxyType({k: v for k, v in self.raw.items() if k not in KNOWN_LANE_FIELDS})

    @property
    def coverage_level(self) -> dict:
        """Always unknown: the published file declares no interval coverage level."""
        return {"unknown": "provider_declares_no_coverage_level"}

    @property
    def full_unit(self) -> str | None:
        """The third ``gkey`` segment, where the full unit appears."""
        parts = self.gkey.split("||")
        return parts[2] if len(parts) >= 3 and parts[2] else None

    @property
    def possibly_truncated(self) -> dict[str, bool]:
        """Length heuristic, labelled as such: text exactly at the provider's cut length may be truncated."""
        return {
            "statement": self.statement is not None and len(self.statement) == STATEMENT_LIMIT,
            "criteria": self.criteria is not None and len(self.criteria) == CRITERIA_LIMIT,
        }

    @property
    def declared_probability(self) -> float | None:
        """``val`` of a binary lane; ``None`` for every other kind. ``lo``/``hi`` are never probabilities."""
        return self.val if self.kind == "binary" else None


class LaneCatalog:
    """Read-only catalog of the lanes of one ledger."""

    def __init__(self, ledger: Mapping):
        self.ledger = MappingProxyType(dict(ledger))
        self.lanes: tuple[Lane, ...] = tuple(Lane.from_json(lane) for lane in ledger["lanes"])

    @classmethod
    def from_bytes(cls, data: bytes) -> LaneCatalog:
        return cls(parse_json(data))

    @property
    def built(self) -> str | None:
        """The ledger build date. It is not a publication time."""
        return self.ledger.get("built")

    def select(
        self,
        *,
        kind: str | None = None,
        metric: str | None = None,
        due_from: str | None = None,
        due_to: str | None = None,
        status: str | None = None,
        validation_status: str | None = None,
        caveat_id: str | None = None,
        arm: str | None = None,
        scope: str | None = None,
    ) -> tuple[Lane, ...]:
        """Lanes matching every given filter (``due`` range inclusive, ISO dates)."""
        def keep(lane: Lane) -> bool:
            return all((
                kind is None or lane.kind == kind,
                metric is None or lane.metric == metric,
                due_from is None or lane.due >= due_from,
                due_to is None or lane.due <= due_to,
                status is None or lane.status == status,
                validation_status is None or lane.validation_status == validation_status,
                caveat_id is None or lane.caveat_id == caveat_id,
                arm is None or lane.arm == arm,
                scope is None or lane.scope == scope,
            ))
        return tuple(lane for lane in self.lanes if keep(lane))

    def counts_by_kind(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for lane in self.lanes:
            counts[lane.kind] = counts.get(lane.kind, 0) + 1
        return dict(sorted(counts.items()))


@dataclass(frozen=True)
class Reading:
    """A macroeconomic / market-conditions index reading (e.g. ``latest.json``). Never a forecast or a probability."""

    kind: str
    date: str | None
    reading: float | None
    caveats: tuple[str, ...]
    raw: Mapping = field(repr=False)
    is_forecast: bool = False
    probability: None = None
    levels: Mapping | None = None
    regime: str | None = None
    provisional: bool | None = None
    oldest_leg_through: str | None = None
    leg_freshness: tuple[Mapping, ...] = ()
    staleness: Mapping | None = None
    status: str | None = None


@dataclass(frozen=True)
class ReadingFreshness:
    """Offline freshness, oldest-leg carry, and freeze-hold check for a ``Reading`` artifact."""

    ok: bool
    as_of_date: str
    reading_date: str | None
    reading_age_days: int | None
    oldest_leg_through: str | None
    oldest_leg_age_days: int | None
    is_held: bool
    status: str | None
    issues: tuple[Issue, ...] = ()


def _freeze_value(value):
    if isinstance(value, Mapping):
        return MappingProxyType({k: _freeze_value(v) for k, v in value.items()})
    if isinstance(value, list):
        return tuple(_freeze_value(v) for v in value)
    return value


def _caveats(value, found: list[str]) -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            if key == "caveat" and isinstance(item, str):
                if item not in found:
                    found.append(item)
            else:
                _caveats(item, found)
    elif isinstance(value, list):
        for item in value:
            _caveats(item, found)


def read_reading(data: bytes | Artifact, *, kind: str = "fragility_index_reading") -> Reading:
    """Type a reading artifact, keeping caveats, ``levels``, ``leg_freshness``, ``staleness`` and ``status`` verbatim."""
    raw_bytes = data.data if isinstance(data, Artifact) else bytes(data)
    document = parse_json(raw_bytes)
    caveats: list[str] = []
    _caveats(document, caveats)
    if not isinstance(document, Mapping):
        return Reading(kind=kind, date=None, reading=None, caveats=tuple(caveats), raw=MappingProxyType({}))
    reading = document.get("reading")
    raw_levels = document.get("levels")
    raw_staleness = document.get("staleness")
    raw_legs = document.get("leg_freshness")
    legs = (
        tuple(_freeze_value(dict(item)) for item in raw_legs if isinstance(item, Mapping))
        if isinstance(raw_legs, list)
        else ()
    )
    leg_dates = [
        item["through"]
        for item in legs
        if isinstance(item.get("through"), str) and _parse_iso_date(item["through"]) is not None
    ]
    declared_oldest = (
        raw_staleness.get("oldest_leg_through")
        if isinstance(raw_staleness, Mapping) and isinstance(raw_staleness.get("oldest_leg_through"), str)
        else None
    )
    candidate_oldest = [d for d in ([declared_oldest] if declared_oldest is not None else []) + leg_dates if d]
    oldest_leg = min(candidate_oldest) if candidate_oldest else declared_oldest
    raw_status = document.get("status")
    status = raw_status if isinstance(raw_status, str) else ("held" if document.get("held") is True else None)
    provisional = document.get("provisional")
    regime = document.get("regime")
    return Reading(
        kind=kind,
        date=document.get("date") if isinstance(document.get("date"), str) else None,
        reading=reading if isinstance(reading, (int, float)) and not isinstance(reading, bool) else None,
        caveats=tuple(caveats),
        raw=_freeze_value(dict(document)),
        levels=_freeze_value(raw_levels) if isinstance(raw_levels, Mapping) else None,
        regime=regime if isinstance(regime, str) else None,
        provisional=provisional if isinstance(provisional, bool) else None,
        oldest_leg_through=oldest_leg,
        leg_freshness=legs,
        staleness=_freeze_value(raw_staleness) if isinstance(raw_staleness, Mapping) else None,
        status=status,
    )


def check_reading_freshness(
    data_or_reading: bytes | Artifact | Reading,
    *,
    as_of_date: str,
    max_reading_age_days: int | None = None,
    max_oldest_leg_age_days: int | None = None,
) -> ReadingFreshness:
    """Verify offline that a reading is not held/paused, future-dated, or older than ``as_of_date`` bounds.

    Detects when an HTTP 200 response serves a stale blob, baked fallback, held archive notice,
    or carried oldest leg (e.g. lagged quarterly valuation) exceeding the caller's age threshold.
    """
    as_of = _parse_iso_date(as_of_date)
    if as_of is None:
        raise ValueError("as_of_date must be a valid YYYY-MM-DD calendar date")
    for label, bound in (("max_reading_age_days", max_reading_age_days), ("max_oldest_leg_age_days", max_oldest_leg_age_days)):
        if bound is not None and (not isinstance(bound, int) or isinstance(bound, bool) or bound < 0):
            raise ValueError(f"{label} must be a non-negative integer when supplied")

    if isinstance(data_or_reading, Reading):
        reading = data_or_reading
    else:
        try:
            reading = read_reading(data_or_reading)
        except RefusalError as error:
            codes = ", ".join(sorted(error.codes))
            return ReadingFreshness(
                ok=False,
                as_of_date=as_of_date,
                reading_date=None,
                reading_age_days=None,
                oldest_leg_through=None,
                oldest_leg_age_days=None,
                is_held=False,
                status=None,
                issues=(Issue("", reasons.PARSE_REFUSED, f"strict parser refused reading ({codes})"),),
            )

    issues: list[Issue] = []
    status_norm = reading.status.lower() if isinstance(reading.status, str) else None
    is_held = bool(reading.raw.get("held") is True or (status_norm in _HELD_READING_STATUSES))
    if is_held:
        issues.append(
            Issue("/status", reasons.READING_HELD, f"reading is marked {reading.status or 'held'!r} and is not an active current reading")
        )

    r_date = _parse_iso_date(reading.date)
    reading_age_days: int | None = None
    if r_date is None:
        issues.append(Issue("/date", reasons.SCHEMA_MISMATCH, f"reading requires a valid YYYY-MM-DD date, found {reading.date!r}"))
    else:
        reading_age_days = (as_of - r_date).days
        if reading_age_days < 0:
            issues.append(Issue("/date", reasons.SCHEMA_MISMATCH, f"future reading date {reading.date} exceeds as_of_date {as_of_date}"))
        elif max_reading_age_days is not None and reading_age_days > max_reading_age_days:
            issues.append(
                Issue(
                    "/date",
                    reasons.READING_STALE,
                    f"reading date {reading.date} is {reading_age_days} days old as of {as_of_date} (limit {max_reading_age_days})",
                )
            )

    oldest_leg = reading.oldest_leg_through
    oldest_leg_age_days: int | None = None
    if oldest_leg is not None:
        leg_date = _parse_iso_date(oldest_leg)
        if leg_date is None:
            issues.append(
                Issue("/staleness/oldest_leg_through", reasons.SCHEMA_MISMATCH, f"malformed oldest_leg_through {oldest_leg!r}")
            )
        else:
            oldest_leg_age_days = (as_of - leg_date).days
            if oldest_leg_age_days < 0:
                issues.append(
                    Issue(
                        "/staleness/oldest_leg_through",
                        reasons.SCHEMA_MISMATCH,
                        f"future oldest_leg_through {oldest_leg} exceeds as_of_date {as_of_date}",
                    )
                )
            elif max_oldest_leg_age_days is not None and oldest_leg_age_days > max_oldest_leg_age_days:
                issues.append(
                    Issue(
                        "/staleness/oldest_leg_through",
                        reasons.OLDEST_LEG_STALE,
                        f"oldest leg {oldest_leg} is {oldest_leg_age_days} days old as of {as_of_date} (limit {max_oldest_leg_age_days})",
                    )
                )
    elif max_oldest_leg_age_days is not None:
        issues.append(
            Issue(
                "/staleness/oldest_leg_through",
                reasons.OLDEST_LEG_STALE,
                "max_oldest_leg_age_days specified, but reading declares neither staleness.oldest_leg_through nor leg_freshness",
            )
        )

    return ReadingFreshness(
        ok=not issues,
        as_of_date=as_of_date,
        reading_date=reading.date,
        reading_age_days=reading_age_days,
        oldest_leg_through=oldest_leg,
        oldest_leg_age_days=oldest_leg_age_days,
        is_held=is_held,
        status=reading.status,
        issues=tuple(issues),
    )
