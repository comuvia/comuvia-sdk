"""Offline SHA-256 verification and read-only typed helpers for ForeGlass Open Data (Catalog v2 and Pack #17 Fed SLOOS).

Open-data series and survey observations are historical/point-in-time observations, never scored
binary forecasts or declared probabilities: ``FedSloosPanel`` always carries ``is_forecast=False``
and ``probability=None``. Missing values and stripped ``-9999`` survey sentinels stay ``None``;
nothing is imputed, and importing, parsing or verifying makes no network request.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from types import MappingProxyType

from comuvia import Issue, RefusalError, parse_json

from . import reasons
from .catalog import _freeze_value
from .client import Artifact

OPEN_DATA_CATALOG_SCHEMA = "foreglass.open-data-catalog/v2"
FED_SLOOS_SCHEMA = "foreglass.open-data-fed-sloos/v1"
FED_SLOOS_DATASET_ID = "us-fed-sloos-bank-lending-standards-pit"
KNOWN_FED_SLOOS_TOP_LEVEL_FIELDS = frozenset({
    "schema",
    "dataset_id",
    "published_date",
    "publisher",
    "license",
    "license_tier",
    "originators",
    "notes",
    "summary",
    "rows",
    "sloos_full_tidy",
})
FED_SLOOS_ROW_META_FIELDS = frozenset({
    "quarter",
    "obs_date",
    "survey_conduct_date",
    "approximate_release_date",
    "quarter_end_date",
    "is_partial_quarter",
    "nber_recession_flag",
})
SENTINEL_VALUE = -9999
_LOWER_HEX64 = re.compile(r"[0-9a-f]{64}\Z")
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
_FORMAT_FIELDS = {
    "json": ("sha256", "bytes"),
    "csv": ("csv_sha256", "csv_bytes"),
    "parquet": ("parquet_sha256", "parquet_bytes"),
}


def _raw_bytes(data: bytes | Artifact) -> bytes:
    if isinstance(data, Artifact):
        return data.data
    if isinstance(data, (bytes, bytearray, memoryview)):
        return bytes(data)
    raise TypeError("data must be bytes or foreglass.Artifact")


def _normalize_hex64(digest: object) -> str | None:
    if not isinstance(digest, str):
        return None
    stripped = digest.removeprefix("sha256:")
    return stripped if _LOWER_HEX64.match(stripped) else None


def _valid_iso_date(value: object) -> bool:
    if not isinstance(value, str) or not _ISO_DATE.match(value):
        return False
    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


def _is_sentinel(val: object) -> bool:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return False
    return val == SENTINEL_VALUE or abs(float(val) - float(SENTINEL_VALUE)) < 1e-9


def _opt_str(mapping: Mapping, key: str) -> str | None:
    val = mapping.get(key)
    return val if isinstance(val, str) else None


def _opt_int(mapping: Mapping, key: str) -> int | None:
    val = mapping.get(key)
    if isinstance(val, int) and not isinstance(val, bool):
        return val
    return None


def _opt_num(mapping: Mapping, key: str) -> float | int | None:
    val = mapping.get(key)
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return val
    return None


@dataclass(frozen=True)
class OpenDataDigestCheck:
    """Result of offline byte-length and SHA-256 verification against ``/open-data/catalog.json``."""

    ok: bool
    format: str
    raw_sha256: str
    byte_length: int
    expected_sha256: str | None
    expected_bytes: int | None
    dataset_id: str | None
    table_id: str | None = None
    issues: tuple[Issue, ...] = ()


def find_catalog_dataset(catalog_data: bytes | Artifact | Mapping, dataset_id: str) -> Mapping | None:
    """Locate ``dataset_id`` inside ``/open-data/catalog.json`` (``foreglass.open-data-catalog/v2``)."""
    if not isinstance(dataset_id, str) or not dataset_id:
        raise ValueError("dataset_id must be a non-empty string")
    if isinstance(catalog_data, Mapping):
        doc = catalog_data
    else:
        doc = parse_json(_raw_bytes(catalog_data))
    if not isinstance(doc, Mapping) or doc.get("schema") != OPEN_DATA_CATALOG_SCHEMA:
        found = doc.get("schema") if isinstance(doc, Mapping) else None
        raise RefusalError([Issue("/schema", reasons.SCHEMA_MISMATCH, f"expected {OPEN_DATA_CATALOG_SCHEMA!r}, found {found!r}")])
    datasets = doc.get("datasets")
    if not isinstance(datasets, list):
        raise RefusalError([Issue("/datasets", reasons.SCHEMA_MISMATCH, "catalog.datasets must be a JSON array")])
    for entry in datasets:
        if not isinstance(entry, Mapping):
            continue
        entry_id = entry.get("dataset_id") if isinstance(entry.get("dataset_id"), str) else entry.get("id")
        if entry_id == dataset_id:
            return _freeze_value(dict(entry))
    return None


def verify_open_data_bytes(
    data: bytes | Artifact,
    *,
    expected_sha256: str | None = None,
    expected_bytes: int | None = None,
    catalog_entry: Mapping | None = None,
    format: str = "json",
    table_id: str | None = None,
) -> OpenDataDigestCheck:
    """Verify exact raw byte length and SHA-256 of a JSON, CSV or Parquet open-data file offline."""
    raw_bytes = _raw_bytes(data)
    raw_hex = hashlib.sha256(raw_bytes).hexdigest()
    raw_sha256 = "sha256:" + raw_hex
    byte_length = len(raw_bytes)
    issues: list[Issue] = []

    if format not in _FORMAT_FIELDS:
        issues.append(Issue("", reasons.SCHEMA_MISMATCH, f"format must be one of {sorted(_FORMAT_FIELDS)}, got {format!r}"))
        return OpenDataDigestCheck(False, format, raw_sha256, byte_length, None, None, None, table_id, tuple(issues))

    sha_field, bytes_field = _FORMAT_FIELDS[format]
    dataset_id: str | None = None
    cat_sha_norm: str | None = None
    cat_bytes: int | None = None

    if catalog_entry is not None:
        if not isinstance(catalog_entry, Mapping):
            issues.append(Issue("", reasons.SCHEMA_MISMATCH, "catalog_entry must be a mapping"))
        else:
            raw_id = catalog_entry.get("dataset_id") if isinstance(catalog_entry.get("dataset_id"), str) else catalog_entry.get("id")
            dataset_id = raw_id if isinstance(raw_id, str) else None
            target: Mapping | None = catalog_entry
            if table_id is not None:
                if format == "json":
                    issues.append(Issue("", reasons.SCHEMA_MISMATCH, "companion tables publish csv and parquet only, not json"))
                    target = None
                else:
                    companions = catalog_entry.get("companion_tables")
                    matched = (
                        next((t for t in companions if isinstance(t, Mapping) and t.get("table_id") == table_id), None)
                        if isinstance(companions, (list, tuple))
                        else None
                    )
                    if matched is None:
                        issues.append(Issue("/companion_tables", reasons.DIGEST_MISMATCH, f"companion table {table_id!r} not found in catalog_entry"))
                    target = matched
            if target is not None:
                cat_sha_norm = _normalize_hex64(target.get(sha_field))
                if cat_sha_norm is None:
                    issues.append(Issue(f"/{sha_field}", reasons.DIGEST_MISMATCH, f"catalog entry lacks a valid 64-hex {sha_field}"))
                raw_cat_bytes = target.get(bytes_field)
                if isinstance(raw_cat_bytes, int) and not isinstance(raw_cat_bytes, bool) and raw_cat_bytes >= 0:
                    cat_bytes = raw_cat_bytes
                else:
                    issues.append(Issue(f"/{bytes_field}", reasons.DIGEST_MISMATCH, f"catalog entry lacks a valid integer {bytes_field}"))

    exp_sha_norm: str | None = None
    if expected_sha256 is not None:
        exp_sha_norm = _normalize_hex64(expected_sha256)
        if exp_sha_norm is None:
            issues.append(Issue("", reasons.DIGEST_MISMATCH, "expected_sha256 is not a valid 64-hex SHA-256 digest"))

    if expected_bytes is not None and (not isinstance(expected_bytes, int) or isinstance(expected_bytes, bool) or expected_bytes < 0):
        issues.append(Issue("", reasons.DIGEST_MISMATCH, "expected_bytes must be a non-negative integer"))

    if expected_sha256 is None and expected_bytes is None and catalog_entry is None:
        issues.append(Issue("", reasons.DIGEST_MISMATCH, "supply expected_sha256, expected_bytes, or catalog_entry"))

    if exp_sha_norm is not None and cat_sha_norm is not None and exp_sha_norm != cat_sha_norm:
        issues.append(Issue("", reasons.DIGEST_MISMATCH, f"expected_sha256 sha256:{exp_sha_norm} disagrees with catalog {sha_field} sha256:{cat_sha_norm}"))

    if (
        expected_bytes is not None
        and isinstance(expected_bytes, int)
        and not isinstance(expected_bytes, bool)
        and cat_bytes is not None
        and expected_bytes != cat_bytes
    ):
        issues.append(Issue("", reasons.DIGEST_MISMATCH, f"expected_bytes {expected_bytes} disagrees with catalog {bytes_field} {cat_bytes}"))

    resolved_sha = exp_sha_norm or cat_sha_norm
    resolved_bytes = (
        expected_bytes
        if isinstance(expected_bytes, int) and not isinstance(expected_bytes, bool) and expected_bytes >= 0
        else cat_bytes
    )

    if resolved_sha is not None and resolved_sha != raw_hex:
        issues.append(Issue("", reasons.DIGEST_MISMATCH, f"bytes hash to {raw_sha256}, expected sha256:{resolved_sha}"))
    if resolved_bytes is not None and resolved_bytes != byte_length:
        issues.append(Issue("", reasons.DIGEST_MISMATCH, f"byte length is {byte_length}, expected {resolved_bytes}"))

    return OpenDataDigestCheck(
        ok=not issues,
        format=format,
        raw_sha256=raw_sha256,
        byte_length=byte_length,
        expected_sha256=("sha256:" + resolved_sha) if resolved_sha is not None else None,
        expected_bytes=resolved_bytes,
        dataset_id=dataset_id,
        table_id=table_id,
        issues=tuple(issues),
    )


@dataclass(frozen=True)
class FedSloosOriginator:
    agency: str | None
    series: str | None
    source_sha256: str
    raw: Mapping = field(repr=False)

    @classmethod
    def from_json(cls, row: Mapping) -> FedSloosOriginator:
        norm = _normalize_hex64(row.get("source_sha256"))
        if norm is None:
            raise ValueError("originator source_sha256 must be a valid 64-hex SHA-256 digest")
        return cls(
            agency=_opt_str(row, "agency"),
            series=_opt_str(row, "series"),
            source_sha256="sha256:" + norm,
            raw=_freeze_value(dict(row)),
        )


@dataclass(frozen=True)
class FedSloosRow:
    quarter: str
    obs_date: str | None
    survey_conduct_date: str | None
    approximate_release_date: str | None
    quarter_end_date: str | None
    is_partial_quarter: int | None
    nber_recession_flag: int | None
    values: Mapping[str, float | int | None]
    raw: Mapping = field(repr=False)

    @classmethod
    def from_json(cls, row: Mapping) -> FedSloosRow:
        series_values: dict[str, float | int | None] = {}
        for key, val in row.items():
            if key in FED_SLOOS_ROW_META_FIELDS:
                continue
            if val is None or (isinstance(val, (int, float)) and not isinstance(val, bool)):
                series_values[key] = val
        return cls(
            quarter=str(row["quarter"]),
            obs_date=_opt_str(row, "obs_date"),
            survey_conduct_date=_opt_str(row, "survey_conduct_date"),
            approximate_release_date=_opt_str(row, "approximate_release_date"),
            quarter_end_date=_opt_str(row, "quarter_end_date"),
            is_partial_quarter=_opt_int(row, "is_partial_quarter"),
            nber_recession_flag=_opt_int(row, "nber_recession_flag"),
            values=MappingProxyType(series_values),
            raw=_freeze_value(dict(row)),
        )


@dataclass(frozen=True)
class FedSloosTidyRow:
    quarter: str
    survey_conduct_date: str | None
    approximate_release_date: str | None
    quarter_end_date: str | None
    is_partial_quarter: int | None
    series_name: str
    bank_size: str | None
    value_net_pct: float | int | None
    description: str | None
    raw: Mapping = field(repr=False)

    @classmethod
    def from_json(cls, row: Mapping) -> FedSloosTidyRow:
        return cls(
            quarter=str(row["quarter"]),
            survey_conduct_date=_opt_str(row, "survey_conduct_date"),
            approximate_release_date=_opt_str(row, "approximate_release_date"),
            quarter_end_date=_opt_str(row, "quarter_end_date"),
            is_partial_quarter=_opt_int(row, "is_partial_quarter"),
            series_name=str(row["series_name"]),
            bank_size=_opt_str(row, "bank_size"),
            value_net_pct=_opt_num(row, "value_net_pct"),
            description=_opt_str(row, "description"),
            raw=_freeze_value(dict(row)),
        )


@dataclass(frozen=True)
class FedSloosVerification:
    ok: bool
    raw_sha256: str
    byte_length: int
    catalog_match: bool | None
    counts_match: bool
    originator_digests_valid: bool
    pit_clean: bool
    schema: str | None
    dataset_id: str | None
    issues: tuple[Issue, ...] = ()


@dataclass(frozen=True)
class FedSloosPanel:
    """Typed, read-only view of Open-Data Pack #17 (``foreglass.open-data-fed-sloos/v1``). Never a forecast."""

    schema: str
    dataset_id: str
    published_date: str | None
    publisher: str | None
    license: str | None
    license_tier: str | None
    originators: tuple[FedSloosOriginator, ...]
    notes: tuple[str, ...]
    summary: Mapping
    rows: tuple[FedSloosRow, ...]
    tidy_rows: tuple[FedSloosTidyRow, ...]
    raw_sha256: str
    raw: Mapping = field(repr=False)
    is_forecast: bool = False
    probability: None = None

    @property
    def unknown_top_level_fields(self) -> Mapping:
        return MappingProxyType({k: v for k, v in self.raw.items() if k not in KNOWN_FED_SLOOS_TOP_LEVEL_FIELDS})

    def row(self, quarter: str) -> FedSloosRow | None:
        for item in self.rows:
            if item.quarter == quarter:
                return item
        return None

    def tidy_series(self, series_name: str, *, bank_size: str | None = None) -> tuple[FedSloosTidyRow, ...]:
        return tuple(
            item
            for item in self.tidy_rows
            if item.series_name == series_name and (bank_size is None or item.bank_size == bank_size)
        )


def verify_fed_sloos(
    data: bytes | Artifact,
    *,
    expected_sha256: str | None = None,
    expected_bytes: int | None = None,
    catalog_entry: Mapping | None = None,
    as_of_date: str | None = None,
) -> FedSloosVerification:
    """Verify Pack #17 Fed SLOOS schema, optional catalog SHA-256, counts, originator pins, -9999 cleaning and PIT dates."""
    raw_bytes = _raw_bytes(data)
    raw_sha256 = "sha256:" + hashlib.sha256(raw_bytes).hexdigest()
    byte_length = len(raw_bytes)
    issues: list[Issue] = []

    if as_of_date is not None and not _valid_iso_date(as_of_date):
        raise ValueError("as_of_date must be a valid YYYY-MM-DD calendar date when supplied")

    catalog_match: bool | None = None
    if expected_sha256 is not None or expected_bytes is not None or catalog_entry is not None:
        digest_chk = verify_open_data_bytes(
            raw_bytes,
            expected_sha256=expected_sha256,
            expected_bytes=expected_bytes,
            catalog_entry=catalog_entry,
            format="json",
        )
        catalog_match = digest_chk.ok
        issues.extend(digest_chk.issues)

    try:
        doc = parse_json(raw_bytes)
    except RefusalError as error:
        codes = ", ".join(sorted(error.codes))
        issues.append(Issue("", reasons.PARSE_REFUSED, f"strict parser refused Fed SLOOS pack ({codes})"))
        return FedSloosVerification(
            False, raw_sha256, byte_length, catalog_match, False, False, False, None, None, tuple(issues)
        )

    if not isinstance(doc, dict):
        issues.append(Issue("", reasons.SCHEMA_MISMATCH, "Fed SLOOS root must be a JSON object"))
        return FedSloosVerification(
            False, raw_sha256, byte_length, catalog_match, False, False, False, None, None, tuple(issues)
        )

    schema = _opt_str(doc, "schema")
    dataset_id = _opt_str(doc, "dataset_id")
    if schema != FED_SLOOS_SCHEMA:
        issues.append(Issue("/schema", reasons.SCHEMA_MISMATCH, f"expected {FED_SLOOS_SCHEMA!r}, found {doc.get('schema')!r}"))
    if dataset_id != FED_SLOOS_DATASET_ID:
        issues.append(
            Issue("/dataset_id", reasons.SCHEMA_MISMATCH, f"expected {FED_SLOOS_DATASET_ID!r}, found {doc.get('dataset_id')!r}")
        )

    rows = doc.get("rows")
    tidy = doc.get("sloos_full_tidy")
    summary = doc.get("summary")
    counts_match = True
    if not isinstance(rows, list) or not isinstance(tidy, list) or not isinstance(summary, Mapping):
        counts_match = False
        issues.append(Issue("/summary", reasons.SCHEMA_MISMATCH, "rows, sloos_full_tidy and summary are required"))
    else:
        q_count = summary.get("quarters_count")
        t_count = summary.get("tidy_rows_count")
        if not isinstance(q_count, int) or isinstance(q_count, bool) or len(rows) != q_count:
            counts_match = False
            issues.append(
                Issue("/summary/quarters_count", reasons.COUNTS_MISMATCH, f"summary.quarters_count is {q_count!r}, found {len(rows)} rows")
            )
        if not isinstance(t_count, int) or isinstance(t_count, bool) or len(tidy) != t_count:
            counts_match = False
            issues.append(
                Issue("/summary/tidy_rows_count", reasons.COUNTS_MISMATCH, f"summary.tidy_rows_count is {t_count!r}, found {len(tidy)} tidy rows")
            )

    originators = doc.get("originators")
    originator_digests_valid = True
    if not isinstance(originators, list) or not originators:
        originator_digests_valid = False
        issues.append(Issue("/originators", reasons.DIGEST_MISMATCH, "originators must be a non-empty JSON array"))
    else:
        for idx, orig in enumerate(originators):
            if not isinstance(orig, Mapping) or _normalize_hex64(orig.get("source_sha256")) is None:
                originator_digests_valid = False
                issues.append(
                    Issue(
                        f"/originators/{idx}/source_sha256",
                        reasons.DIGEST_MISMATCH,
                        "originator source_sha256 must be a valid 64-hex SHA-256 digest",
                    )
                )

    pit_clean = True
    check_pit = as_of_date is not None

    if isinstance(rows, list):
        for idx, row in enumerate(rows):
            if not isinstance(row, Mapping) or not isinstance(row.get("quarter"), str) or not row.get("quarter"):
                issues.append(Issue(f"/rows/{idx}", reasons.SCHEMA_MISMATCH, "each wide row must be an object with a string quarter"))
                continue
            for key, val in row.items():
                if _is_sentinel(val):
                    issues.append(
                        Issue(f"/rows/{idx}/{key}", reasons.SCHEMA_MISMATCH, f"uncleaned {SENTINEL_VALUE} sentinel in wide row")
                    )
                if key not in FED_SLOOS_ROW_META_FIELDS and val is not None and (not isinstance(val, (int, float)) or isinstance(val, bool)):
                    issues.append(
                        Issue(f"/rows/{idx}/{key}", reasons.SCHEMA_MISMATCH, f"series value must be number or null, got {type(val).__name__}")
                    )
            if check_pit:
                pit_keys = (
                    ("obs_date", "survey_conduct_date", "approximate_release_date", "quarter_end_date")
                    if row.get("is_partial_quarter") == 1
                    else ("obs_date", "survey_conduct_date", "approximate_release_date")
                )
                for dkey in pit_keys:
                    dval = row.get(dkey)
                    if isinstance(dval, str) and _valid_iso_date(dval) and dval > as_of_date:  # type: ignore[operator]
                        pit_clean = False
                        issues.append(
                            Issue(
                                f"/rows/{idx}/{dkey}",
                                reasons.SCHEMA_MISMATCH,
                                f"future PIT date {dval} exceeds as_of_date {as_of_date}",
                            )
                        )

    if isinstance(tidy, list):
        for idx, trow in enumerate(tidy):
            if (
                not isinstance(trow, Mapping)
                or not isinstance(trow.get("quarter"), str)
                or not isinstance(trow.get("series_name"), str)
            ):
                issues.append(
                    Issue(f"/sloos_full_tidy/{idx}", reasons.SCHEMA_MISMATCH, "each tidy row requires string quarter and series_name")
                )
                continue
            if _is_sentinel(trow.get("value_net_pct")):
                issues.append(
                    Issue(
                        f"/sloos_full_tidy/{idx}/value_net_pct",
                        reasons.SCHEMA_MISMATCH,
                        f"uncleaned {SENTINEL_VALUE} sentinel in tidy row",
                    )
                )
            if check_pit:
                pit_tkeys = (
                    ("survey_conduct_date", "approximate_release_date", "quarter_end_date")
                    if trow.get("is_partial_quarter") == 1
                    else ("survey_conduct_date", "approximate_release_date")
                )
                for dkey in pit_tkeys:
                    dval = trow.get(dkey)
                    if isinstance(dval, str) and _valid_iso_date(dval) and dval > as_of_date:  # type: ignore[operator]
                        pit_clean = False
                        issues.append(
                            Issue(
                                f"/sloos_full_tidy/{idx}/{dkey}",
                                reasons.SCHEMA_MISMATCH,
                                f"future PIT date {dval} exceeds as_of_date {as_of_date}",
                            )
                        )

    return FedSloosVerification(
        ok=not issues,
        raw_sha256=raw_sha256,
        byte_length=byte_length,
        catalog_match=catalog_match,
        counts_match=counts_match,
        originator_digests_valid=originator_digests_valid,
        pit_clean=pit_clean,
        schema=schema,
        dataset_id=dataset_id,
        issues=tuple(issues),
    )


def read_fed_sloos(
    data: bytes | Artifact,
    *,
    expected_sha256: str | None = None,
    expected_bytes: int | None = None,
    catalog_entry: Mapping | None = None,
    as_of_date: str | None = None,
) -> FedSloosPanel:
    """Verify and parse Pack #17 Fed SLOOS into a frozen ``FedSloosPanel`` (``is_forecast=False``)."""
    raw_bytes = _raw_bytes(data)
    verification = verify_fed_sloos(
        raw_bytes,
        expected_sha256=expected_sha256,
        expected_bytes=expected_bytes,
        catalog_entry=catalog_entry,
        as_of_date=as_of_date,
    )
    if not verification.ok:
        raise RefusalError(list(verification.issues))

    doc = parse_json(raw_bytes)
    assert isinstance(doc, dict)
    raw_notes = doc.get("notes")
    if isinstance(raw_notes, str):
        notes: tuple[str, ...] = (raw_notes,) if raw_notes else ()
    elif isinstance(raw_notes, list):
        notes = tuple(n for n in raw_notes if isinstance(n, str))
    else:
        notes = ()
    return FedSloosPanel(
        schema=doc["schema"],
        dataset_id=doc["dataset_id"],
        published_date=_opt_str(doc, "published_date"),
        publisher=_opt_str(doc, "publisher"),
        license=_opt_str(doc, "license"),
        license_tier=_opt_str(doc, "license_tier"),
        originators=tuple(FedSloosOriginator.from_json(o) for o in doc["originators"]),
        notes=notes,
        summary=_freeze_value(dict(doc["summary"])),
        rows=tuple(FedSloosRow.from_json(r) for r in doc["rows"]),
        tidy_rows=tuple(FedSloosTidyRow.from_json(t) for t in doc["sloos_full_tidy"]),
        raw_sha256=verification.raw_sha256,
        raw=_freeze_value(doc),
        is_forecast=False,
        probability=None,
    )
