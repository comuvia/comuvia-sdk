"""Check and build source-assertion quote, position and media-time selectors.

The caller supplies retained bytes and optional timeline metadata; nothing is fetched and
no locator is dereferenced. Positions are Unicode code points over UTF-8-decoded text,
end-exclusive.

Also builds the two structured deliverable selectors of ``org.comuvia.dependencies/v3``:
``table_cell`` (a worksheet or grid name and an A1 cell or rectangular range) and
``document_span`` (a page, slide, section, footnote, table or paragraph block with an
optional verbatim quote anchor). No spreadsheet, slide or PDF reader is involved: adapters
outside ``comuvia`` produce the canonical JSON, CSV or UTF-8 text that the selectors address.
"""

from __future__ import annotations

import copy
import math
import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from . import reasons
from .builders import _MARKER_CODE, _has_surrogate, _plain_copy, not_applicable_marker
from .identity import DIGEST_PATTERN, MAX_SAFE_INTEGER, content_digest, is_marker
from .issues import Issue, RefusalError
from .validation import as_integer

DOCUMENT_LOCATOR_KINDS = ("page", "slide", "section", "footnote", "table", "paragraph")
MAX_NAME_CHARS = 255
_A1_RANGE = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,6})(?::([A-Z]{1,3})([1-9][0-9]{0,6}))?\Z")
_A1_CELL = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,6})\Z")
_TABLE_CELL_REQUIRED = frozenset({"kind", "sheet", "range"})
_TABLE_CELL_OPTIONAL = frozenset({"header", "formula_sha256"})
_DOCUMENT_SPAN_REQUIRED = frozenset({"kind", "locator_kind", "block_id"})
_DOCUMENT_SPAN_OPTIONAL = frozenset({"index", "quote"})
_QUOTE_KEYS = frozenset({"exact", "prefix", "suffix"})


@dataclass(frozen=True)
class SelectorCheck:
    result: str  # "match" | "mismatch" | "unavailable"
    checked: tuple[str, ...]
    issues: tuple[Issue, ...]


def _is_finite_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _norm_ws(text: str) -> str:
    return " ".join(text.split())


def _validate_media_time(media_time) -> dict:
    if not isinstance(media_time, Mapping):
        raise RefusalError([Issue("/selector/media_time", reasons.INVALID_SELECTOR, "media_time must be a mapping or None")])
    keys = set(media_time)
    for marker_key in ("unknown", "withheld"):
        if marker_key in keys and keys <= {marker_key, "note"}:
            code = media_time.get(marker_key)
            if not isinstance(code, str) or _MARKER_CODE.match(code) is None:
                raise RefusalError([Issue(f"/selector/media_time/{marker_key}", reasons.INVALID_MARKER, "invalid marker code")])
            if "note" in keys:
                note = media_time["note"]
                if not isinstance(note, str) or note == "":
                    raise RefusalError([Issue("/selector/media_time/note", reasons.INVALID_MARKER, "marker note must be a non-empty string")])
                if _has_surrogate(note):
                    raise RefusalError([Issue("/selector/media_time/note", reasons.LONE_SURROGATE, "marker note contains an unpaired surrogate")])
            return _plain_copy(media_time)
    if keys != {"start_seconds", "end_seconds"}:
        raise RefusalError([
            Issue("/selector/media_time", reasons.INVALID_SELECTOR,
                  "media_time must be a valid marker or {'start_seconds', 'end_seconds'}")
        ])
    s0, s1 = media_time["start_seconds"], media_time["end_seconds"]
    if not (_is_finite_number(s0) and _is_finite_number(s1) and 0 <= s0 <= s1):
        raise RefusalError([
            Issue("/selector/media_time", reasons.INVALID_SELECTOR,
                  "media_time requires finite numbers with 0 <= start_seconds <= end_seconds")
        ])
    return _plain_copy(media_time)


def locate_quote(
    exact: str,
    content: bytes | bytearray | memoryview | str,
    *,
    context_chars: int = 32,
    max_context_chars: int = 256,
    occurrence: int | None = None,
    media_time: Mapping | None = None,
) -> dict:
    """Locate ``exact`` in ``content`` and return a schema-valid ``selector`` object.

    Refuses ``quote_mismatch`` when ``exact`` is absent and ``ambiguous_quote`` when
    ``exact`` occurs multiple times (unless ``occurrence`` explicitly selects one and
    widened prefix/suffix context up to ``max_context_chars`` disambiguates it uniquely).
    """
    if not isinstance(exact, str) or exact == "":
        raise RefusalError([Issue("/quote/exact", reasons.INVALID_SELECTOR, "exact quote must be a non-empty string")])
    if _has_surrogate(exact):
        raise RefusalError([Issue("/quote/exact", reasons.LONE_SURROGATE, "exact quote contains an unpaired surrogate")])
    if isinstance(context_chars, bool) or not isinstance(context_chars, int) or context_chars < 0:
        raise RefusalError([Issue("/context_chars", reasons.INVALID_SELECTOR, "context_chars must be a non-negative integer")])
    if isinstance(max_context_chars, bool) or not isinstance(max_context_chars, int) or max_context_chars < context_chars:
        raise RefusalError([Issue("/max_context_chars", reasons.INVALID_SELECTOR, "max_context_chars must be >= context_chars")])

    if isinstance(content, (bytes, bytearray, memoryview)):
        try:
            text = bytes(content).decode("utf-8")
        except UnicodeDecodeError as error:
            raise RefusalError([Issue("/content", reasons.INVALID_UTF8, str(error))]) from None
    elif isinstance(content, str):
        if _has_surrogate(content):
            raise RefusalError([Issue("/content", reasons.LONE_SURROGATE, "content string contains an unpaired surrogate")])
        text = content
    else:
        raise RefusalError([Issue("/content", reasons.INVALID_CONTENT_INPUT, "content must be UTF-8 bytes or str")])

    mt = _validate_media_time(media_time) if media_time is not None else not_applicable_marker(
        note="text resource: it has no timeline"
    )

    starts: list[int] = []
    pos = text.find(exact, 0)
    while pos != -1:
        starts.append(pos)
        pos = text.find(exact, pos + 1)

    if not starts:
        raise RefusalError([Issue("/quote/exact", reasons.QUOTE_MISMATCH, "verbatim quote does not occur in the bytes")])

    if occurrence is None:
        if len(starts) > 1:
            raise RefusalError([
                Issue("/quote/exact", reasons.AMBIGUOUS_QUOTE,
                      f"quote occurs {len(starts)} times; pass occurrence= to select one")
            ])
        start = starts[0]
    else:
        if isinstance(occurrence, bool) or not isinstance(occurrence, int) or occurrence < 0 or occurrence >= len(starts):
            raise RefusalError([
                Issue("/occurrence", reasons.OUT_OF_RANGE,
                      f"occurrence {occurrence!r} is out of range for {len(starts)} match(es)")
            ])
        start = starts[occurrence]

    end = start + len(exact)
    widths = [context_chars]
    probe = max(context_chars * 2, context_chars + 16)
    while probe < max_context_chars:
        widths.append(probe)
        probe *= 2
    if max_context_chars not in widths:
        widths.append(max_context_chars)

    chosen_prefix: str | None = None
    chosen_suffix: str | None = None
    for width in widths:
        prefix = text[max(0, start - width):start]
        suffix = text[end:min(len(text), end + width)]
        anchored = prefix + exact + suffix
        first = text.find(anchored)
        if first != -1 and text.find(anchored, first + 1) == -1 and text.count(anchored) == 1:
            chosen_prefix, chosen_suffix = prefix, suffix
            break

    if chosen_prefix is None or chosen_suffix is None:
        raise RefusalError([
            Issue("/selector/text_quote", reasons.AMBIGUOUS_QUOTE,
                  "prefix + exact + suffix does not uniquely identify the occurrence within max_context_chars")
        ])

    return {
        "text_quote": {
            "exact": exact,
            "prefix": chosen_prefix,
            "suffix": chosen_suffix,
        },
        "text_position": {
            "start": start,
            "end": end,
        },
        "media_time": mt,
    }


def check_selector(
    assertion: Mapping,
    content: bytes | None,
    *,
    snapshot: Mapping | None = None,
    media_duration: float | int | None = None,
    timed_segments: Iterable[Mapping] | None = None,
    time_tolerance: float = 0.5,
) -> SelectorCheck:
    """Check ``assertion`` against ``content`` and optional timeline bounds/segments.

    If ``snapshot`` is given, ``content`` must match its content digest first.
    ``verbatim: true`` requires the quote to occur in the text (else ``quote_mismatch``);
    every selector given as a value must select the quote (else ``selector_mismatch``).
    When ``media_duration`` or ``timed_segments`` is given and ``selector.media_time`` is
    a ``{start, end}`` span (not a marker), ``media_time`` is also checked.
    """
    segments_list = list(timed_segments) if timed_segments is not None else None
    if content is None and media_duration is None and segments_list is None:
        return SelectorCheck("unavailable", (), ())

    checked: list[str] = []
    issues: list[Issue] = []
    quote = assertion["quote"]
    exact = quote["exact"]

    if content is not None:
        if snapshot is not None:
            expected = snapshot.get("content", {}).get("digest")
            if not isinstance(expected, str) or expected != content_digest(content):
                return SelectorCheck("mismatch", ("content",), (
                    Issue("/resource", reasons.CONTENT_DIGEST_MISMATCH, "bytes are not the snapshot's retained content"),
                ))
        try:
            text = bytes(content).decode("utf-8")
        except UnicodeDecodeError:
            return SelectorCheck("unavailable", (), ())

        if quote.get("verbatim") is True:
            checked.append("quote")
            if exact not in text:
                issues.append(Issue("/quote/exact", reasons.QUOTE_MISMATCH, "verbatim quote does not occur in the bytes"))

        selector = assertion.get("selector", {})
        text_quote = selector.get("text_quote")
        if isinstance(text_quote, Mapping) and not is_marker(text_quote):
            checked.append("text_quote")
            anchored = text_quote.get("prefix", "") + text_quote["exact"] + text_quote.get("suffix", "")
            if text.count(anchored) != 1:
                issues.append(Issue("/selector/text_quote", reasons.SELECTOR_MISMATCH,
                                    "prefix + exact + suffix does not occur exactly once"))
        position = selector.get("text_position")
        if isinstance(position, Mapping) and not is_marker(position):
            checked.append("text_position")
            start, end = as_integer(position.get("start")), as_integer(position.get("end"))
            if start is None or end is None or end > len(text) or text[start:end] != exact:
                issues.append(Issue("/selector/text_position", reasons.SELECTOR_MISMATCH,
                                    "code-point range does not select the quote"))

    selector = assertion.get("selector", {})
    media_time = selector.get("media_time")
    if (media_duration is not None or segments_list is not None) and isinstance(media_time, Mapping) and not is_marker(media_time):
        checked.append("media_time")
        mt_start, mt_end = media_time.get("start_seconds"), media_time.get("end_seconds")
        if not (_is_finite_number(mt_start) and _is_finite_number(mt_end) and 0 <= mt_start <= mt_end):
            issues.append(Issue("/selector/media_time", reasons.SELECTOR_MISMATCH, "media_time start_seconds/end_seconds range is invalid"))
        else:
            if media_duration is not None:
                if not _is_finite_number(media_duration) or media_duration < 0 or mt_end > media_duration + 1e-9:
                    issues.append(Issue("/selector/media_time", reasons.SELECTOR_MISMATCH,
                                        "media_time exceeds media_duration"))
            if segments_list is not None and quote.get("verbatim") is True:
                tol = float(time_tolerance) if _is_finite_number(time_tolerance) and time_tolerance >= 0 else 0.0
                overlapping: list[str] = []
                for seg in segments_list:
                    if not isinstance(seg, Mapping):
                        continue
                    s0 = seg.get("start_seconds", seg.get("start"))
                    s1 = seg.get("end_seconds", seg.get("end"))
                    seg_text = seg.get("text")
                    if _is_finite_number(s0) and _is_finite_number(s1) and 0 <= s0 <= s1 and isinstance(seg_text, str):
                        if s1 >= mt_start - tol and s0 <= mt_end + tol:
                            overlapping.append(seg_text)
                norm_exact = _norm_ws(exact)
                if norm_exact:
                    matched_window = bool(overlapping) and norm_exact in _norm_ws(" ".join(overlapping))
                else:
                    matched_window = any(exact in seg_text for seg_text in overlapping)
                if not matched_window:
                    issues.append(Issue("/selector/media_time", reasons.SELECTOR_MISMATCH,
                                        "verbatim quote does not occur within the selected media_time window"))

    if not checked:
        return SelectorCheck("unavailable", (), ())
    return SelectorCheck("mismatch" if issues else "match", tuple(checked), tuple(issues))


def _column_number(letters: str) -> int:
    number = 0
    for ch in letters:
        number = number * 26 + (ord(ch) - ord("A") + 1)
    return number


def a1_cell(text) -> tuple[int, int] | None:
    """``(column, row)`` (1-based) of a single A1 cell such as ``"C14"``, or ``None``."""
    match = _A1_CELL.match(text) if isinstance(text, str) else None
    if match is None:
        return None
    return _column_number(match.group(1)), int(match.group(2))


def _a1_bounds(cell_range) -> tuple[tuple[int, int], tuple[int, int]] | None:
    match = _A1_RANGE.match(cell_range) if isinstance(cell_range, str) else None
    if match is None:
        return None
    start = (_column_number(match.group(1)), int(match.group(2)))
    end = (_column_number(match.group(3)), int(match.group(4))) if match.group(3) else start
    if end[0] < start[0] or end[1] < start[1]:
        return None
    return start, end


def parse_a1_range(cell_range: str) -> tuple[tuple[int, int], tuple[int, int]]:
    """Parse an A1 cell (``"C14"``) or rectangular range (``"C14:F18"``).

    Returns 1-based ``((start_col, start_row), (end_col, end_row))``. Columns are ``A`` to
    ``ZZZ`` and rows 1 to 9,999,999; a reversed range or row 0 is refused with
    ``invalid_selector``.
    """
    bounds = _a1_bounds(cell_range)
    if bounds is None:
        raise RefusalError([Issue("/range", reasons.INVALID_SELECTOR,
                                  "range must be an A1 cell or a rectangular A1 range with end >= start")])
    return bounds


def _name_ok(value) -> bool:
    """A sheet or block name: 1 to 255 characters, none a control (Cc), format (Cf) or surrogate (Cs) character."""
    return (
        isinstance(value, str)
        and value != ""
        and len(value) <= MAX_NAME_CHARS
        and not any(unicodedata.category(ch) in ("Cc", "Cf", "Cs") for ch in value)
    )


def _quote_issues(quote, pointer: str) -> list[Issue]:
    if not isinstance(quote, Mapping) or is_marker(quote) or set(quote) != _QUOTE_KEYS:
        return [Issue(pointer, reasons.INVALID_SELECTOR, "quote must hold exactly 'exact', 'prefix' and 'suffix'")]
    found = []
    if not isinstance(quote["exact"], str) or quote["exact"] == "":
        found.append(Issue(pointer + "/exact", reasons.INVALID_SELECTOR, "exact must be a non-empty string"))
    elif _has_surrogate(quote["exact"]):
        found.append(Issue(pointer + "/exact", reasons.INVALID_SELECTOR, "exact contains an unpaired surrogate"))
    for name in ("prefix", "suffix"):
        if not isinstance(quote[name], str):
            found.append(Issue(f"{pointer}/{name}", reasons.INVALID_SELECTOR, f"{name} must be a string"))
        elif _has_surrogate(quote[name]):
            found.append(Issue(f"{pointer}/{name}", reasons.INVALID_SELECTOR, f"{name} contains an unpaired surrogate"))
    return found


def table_cell_issues(selection) -> list[Issue]:
    """Every shape problem of a ``table_cell`` selection (pointers relative to the selection)."""
    if not isinstance(selection, Mapping) or is_marker(selection) or selection.get("kind") != "table_cell":
        return [Issue("", reasons.INVALID_SELECTOR, "selection must be a mapping with kind 'table_cell'")]
    keys = set(selection)
    found = [Issue(f"/{k}", reasons.INVALID_SELECTOR, "unrecognized member") for k in sorted(keys - _TABLE_CELL_REQUIRED - _TABLE_CELL_OPTIONAL)]
    found += [Issue(f"/{k}", reasons.INVALID_SELECTOR, "required member is absent") for k in sorted(_TABLE_CELL_REQUIRED - keys)]
    if "sheet" in keys and not _name_ok(selection["sheet"]):
        found.append(Issue("/sheet", reasons.INVALID_SELECTOR, "sheet must be a non-empty string of at most 255 characters without control, format or surrogate characters"))
    if "range" in keys and _a1_bounds(selection["range"]) is None:
        found.append(Issue("/range", reasons.INVALID_SELECTOR, "range must be an A1 cell or a rectangular A1 range with end >= start"))
    if "header" in keys and (
        not isinstance(selection["header"], str) or selection["header"] == "" or _has_surrogate(selection["header"])
    ):
        found.append(Issue("/header", reasons.INVALID_SELECTOR, "header must be a non-empty string without unpaired surrogates when present"))
    if "formula_sha256" in keys and (
        not isinstance(selection["formula_sha256"], str) or DIGEST_PATTERN.match(selection["formula_sha256"]) is None
    ):
        found.append(Issue("/formula_sha256", reasons.INVALID_SELECTOR, "formula_sha256 must be 'sha256:' and 64 lowercase hex digits"))
    return found


def document_span_issues(selection) -> list[Issue]:
    """Every shape problem of a ``document_span`` selection (pointers relative to the selection)."""
    if not isinstance(selection, Mapping) or is_marker(selection) or selection.get("kind") != "document_span":
        return [Issue("", reasons.INVALID_SELECTOR, "selection must be a mapping with kind 'document_span'")]
    keys = set(selection)
    found = [Issue(f"/{k}", reasons.INVALID_SELECTOR, "unrecognized member") for k in sorted(keys - _DOCUMENT_SPAN_REQUIRED - _DOCUMENT_SPAN_OPTIONAL)]
    found += [Issue(f"/{k}", reasons.INVALID_SELECTOR, "required member is absent") for k in sorted(_DOCUMENT_SPAN_REQUIRED - keys)]
    if "locator_kind" in keys and selection["locator_kind"] not in DOCUMENT_LOCATOR_KINDS:
        found.append(Issue("/locator_kind", reasons.INVALID_SELECTOR, f"locator_kind must be one of {', '.join(DOCUMENT_LOCATOR_KINDS)}"))
    if "block_id" in keys and not _name_ok(selection["block_id"]):
        found.append(Issue("/block_id", reasons.INVALID_SELECTOR, "block_id must be a non-empty string of at most 255 characters without control, format or surrogate characters"))
    if "index" in keys:
        index = selection["index"]
        if isinstance(index, bool) or not isinstance(index, int) or not 1 <= index <= MAX_SAFE_INTEGER:
            found.append(Issue("/index", reasons.INVALID_SELECTOR, "index must be an integer from 1 to 2**53 - 1 when present"))
    if "quote" in keys:
        found += _quote_issues(selection["quote"], "/quote")
    return found


def table_cell_selector(
    sheet: str,
    cell_range: str,
    *,
    header: str | None = None,
    formula_sha256: str | None = None,
) -> dict:
    """Build an ``org.comuvia.dependencies/v3`` ``table_cell`` selection.

    Optional members are omitted when ``None``. Refuses an invalid shape with
    ``RefusalError`` (``invalid_selector``) naming each problem.
    """
    selection: dict = {"kind": "table_cell", "sheet": sheet, "range": cell_range}
    if header is not None:
        selection["header"] = header
    if formula_sha256 is not None:
        selection["formula_sha256"] = formula_sha256
    issues = table_cell_issues(selection)
    if issues:
        raise RefusalError(issues)
    return selection


def document_span_selector(
    locator_kind: str,
    block_id: str,
    *,
    index: int | None = None,
    quote: Mapping[str, str] | None = None,
) -> dict:
    """Build an ``org.comuvia.dependencies/v3`` ``document_span`` selection.

    ``index`` (1-based page, slide, footnote or table number) is informational. ``quote``
    holds exactly ``exact``, ``prefix`` and ``suffix``. Optional members are omitted when
    ``None``. Refuses an invalid shape with ``RefusalError`` (``invalid_selector``).
    """
    selection: dict = {"kind": "document_span", "locator_kind": locator_kind, "block_id": block_id}
    if index is not None:
        selection["index"] = index
    if quote is not None:
        selection["quote"] = _plain_copy(quote) if isinstance(quote, Mapping) else quote
    issues = document_span_issues(selection)
    if issues:
        raise RefusalError(issues)
    return selection
