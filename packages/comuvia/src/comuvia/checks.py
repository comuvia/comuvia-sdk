"""Which checks does a correction touch? Read-only, over ``comuvia/0.1`` records as they are.

An ``assessment`` (a check) pins the statement it judged and the evidence it used. Quotes are
``source_assertion`` records that pin a page. ``affected_checks`` follows those pins, and any
declared ``org.comuvia.dependencies`` edges behind a page, from a corrected record back to the
checks, and says for each quote whether its words are still in the corrected bytes.

It does not decide whether a verdict is still right, and it changes no record.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping

from ._records import resolver, valid_records
from ._words import occurrences
from .identity import DIGEST_PATTERN, _references, record_digest, verify
from .profiles import dependencies as _deps

REPORT = "affected-checks/1"
#: Link results, most serious first.
RESULTS = ("changed", "ambiguous", "unscoped", "context_changed", "unchanged")
#: Why a link is ``unscoped``.
UNSCOPED_REASONS = (
    "no_text_quote",
    "no_bytes",
    "content_digest_mismatch",
    "not_text",
    "whole_record",
    "indirect",
)
#: Why a check is ``unknown`` (or affected with a link that could not be followed).
UNKNOWN_REASONS = ("missing_pin", "pin_mismatch", "invalid_profile", "incomplete_coverage")
LIMITATIONS = (
    "'unchanged' means the quoted words are still there; it does not mean the verdict is still right.",
    "A short quote can match the same words in another place; quote whole sentences.",
    "A corrected quote or statement with the same words is 'unchanged', whatever else changed in its record.",
    "A page without a dependency profile is treated as a source: an input nobody declared is not reported.",
    "Pins inside other extensions and inside payload bytes are not followed.",
)


def _pins(body: Mapping) -> list[tuple[str, Mapping]]:
    """The record's core references, without ``predecessor``."""
    return [(pointer, pin) for pointer, pin in _references(body) if pointer != "/predecessor"]


def _pin_key(pin: Mapping) -> tuple:
    return (pin["record_type"], pin["id"], pin["revision"])


def _content_digest(body: Mapping) -> str | None:
    content = body.get("content")
    digest = content.get("digest") if isinstance(content, Mapping) else None
    return digest if isinstance(digest, str) and DIGEST_PATTERN.match(digest) else None


class _Graph:
    """Every link of the bundle once: what each record rests on, and what stops us following it."""

    def __init__(self, index: Mapping[tuple, Mapping]):
        self.index = index
        self.digests: dict[tuple, str] = {}
        self.targets: dict[tuple, list[tuple]] = {}
        self.problems: dict[tuple, set[str]] = {}
        for key in index:
            self._add(key)

    def state(self, pin: Mapping) -> str:
        key = _pin_key(pin)
        if key not in self.index:
            return "missing_pin"
        if key not in self.digests:
            self.digests[key] = record_digest(self.index[key])
        return "match" if self.digests[key] == pin["digest"] else "pin_mismatch"

    def _add(self, key: tuple) -> None:
        body = self.index[key]
        targets: set[tuple] = set()
        problems: set[str] = set()
        pins = [pin for _, pin in _pins(body)]
        extensions = body.get("extensions")
        if isinstance(extensions, Mapping) and any(_deps._PROFILE_KEY.match(str(name)) for name in extensions):
            if not _deps._valid_profile(body):
                problems.add("invalid_profile")
            else:
                profile = _deps.profile_of(body)
                if profile["coverage"] != "complete":
                    problems.add("incomplete_coverage")
                for edge in profile["depends_on"]:
                    if _deps.is_marker(edge["pin"]):
                        problems.add("missing_pin")
                    else:
                        pins.append(edge["pin"])
        for pin in pins:
            state = self.state(pin)
            if state == "match":
                targets.add(_pin_key(pin))
            else:
                problems.add(state)
        self.targets[key] = sorted(targets)
        if problems:
            self.problems[key] = problems

    def reaching(self, starts: set[tuple]) -> dict[tuple, tuple | None]:
        """Each record that rests on one of ``starts``, with the next record on a shortest way there."""
        sources: dict[tuple, list[tuple]] = {}
        for key, targets in self.targets.items():
            for target in targets:
                sources.setdefault(target, []).append(key)
        following: dict[tuple, tuple | None] = {key: None for key in sorted(starts)}
        frontier = sorted(starts)
        while frontier:
            found: dict[tuple, tuple] = {}
            for target in frontier:
                for key in sources.get(target, ()):
                    if key not in following and key not in found:
                        found[key] = target
            following.update(found)
            frontier = sorted(found)
        return following

    def blocked(self) -> dict[tuple, set[str]]:
        """For each record, the problems on any way from it to its sources."""
        reasons: dict[tuple, set[str]] = {}
        for reason in UNKNOWN_REASONS:
            starts = {key for key, problems in self.problems.items() if reason in problems}
            for key in self.reaching(starts) if starts else ():
                reasons.setdefault(key, set()).add(reason)
        return reasons


def _quote_result(quote: Mapping, text: str) -> str:
    if occurrences(text, quote["prefix"], quote["exact"], quote["suffix"]) == 1:
        return "unchanged"
    was = (quote["prefix"], quote["suffix"])
    return ("changed", "context_changed", "ambiguous")[occurrences(text, "", quote["exact"], "", was)]


class _Change:
    """The corrected record, its superseded revisions, and its new text when the bytes prove to be it."""

    def __init__(self, changed: Mapping, superseded: set[tuple], index: Mapping[tuple, Mapping], contents):
        self.record = changed
        self.superseded = superseded
        self.index = index
        self.text: str | None = None
        self.text_reason = "no_bytes"
        data = resolver(contents)(_deps.key_of(changed)) if _content_digest(changed) else None
        if data is not None:
            identity = verify(changed, content=data).content_identity
            if identity == "mismatch":
                self.text_reason = "content_digest_mismatch"
            elif identity == "match":
                try:
                    self.text = bytes(data).decode("utf-8")
                except UnicodeDecodeError:
                    self.text_reason = "not_text"

    def same_bytes(self, key: tuple) -> bool:
        """The correction did not touch the bytes. A page that is no longer retained was withdrawn, not kept."""
        old, new = self.index[key], self.record
        if _content_digest(old) is None or _content_digest(old) != _content_digest(new):
            return False
        return new["content"].get("retained", True) or not old["content"].get("retained", True)

    def whole_record(self, key: tuple) -> dict:
        """A link that pins a superseded revision of the corrected record itself."""
        if self.same_bytes(key):
            return {"result": "unchanged"}
        old = self.index[key]
        if self.record.get("record_type") != "source_assertion":
            return {"result": "unscoped", "reason": "whole_record"}
        source = ("record_type", "id")
        same = old["quote"]["exact"] == self.record["quote"]["exact"] and all(
            old["resource"][name] == self.record["resource"][name] for name in source
        )
        return {"result": "unchanged" if same else "changed"}

    def quote(self, assertion: Mapping) -> dict:
        """A link that pins a quote taken from a superseded revision of the corrected page."""
        if self.same_bytes(_pin_key(assertion["resource"])):
            return {"result": "unchanged"}
        quote = assertion["selector"].get("text_quote")
        if not isinstance(quote, Mapping) or "exact" not in quote:
            return {"result": "unscoped", "reason": "no_text_quote"}
        if self.text is None:
            return {"result": "unscoped", "reason": self.text_reason}
        return {"result": _quote_result(quote, self.text)}


def _path(key: tuple, following: Mapping[tuple, tuple | None]) -> list[dict]:
    path = []
    while key is not None:
        path.append(_deps._ref(key))
        key = following[key]
    return path


def _link(key: tuple, graph: _Graph, change: _Change, following: Mapping) -> dict | None:
    """What the correction did to one pinned record, or ``None`` when it does not rest on it."""
    if key in change.superseded:
        return change.whole_record(key)
    if key not in following:
        return None
    body = graph.index[key]
    if body["record_type"] == "source_assertion" and _pin_key(body["resource"]) in change.superseded:
        return change.quote(body)
    return {"result": "unscoped", "reason": "indirect", "path": _path(key, following)}


def _check(key: tuple, graph: _Graph, change: _Change, following: Mapping, blocked: Mapping) -> dict:
    body = graph.index[key]
    pins = [("/assertion", "statement", body["assertion"])]
    pins += [(f"/evidence/{n}", "evidence", pin) for n, pin in enumerate(body["evidence"])]
    links = []
    for pointer, side, pin in pins:
        target = _pin_key(pin)
        found = _link(target, graph, change, following) if graph.state(pin) == "match" else None
        if found is not None:
            links.append({"pointer": pointer, "side": side, "record": _deps._ref(target), **found})
    why = sorted(blocked.get(key, ()))
    entry = {
        "record": _deps._ref(key),
        "digest": record_digest(body),
        "verdict": body["verdict"],
        "status": "affected" if links else "unknown" if why else "unaffected",
    }
    if links:
        entry["result"] = min((link["result"] for link in links), key=RESULTS.index)
        entry["links"] = links
    if why:
        entry["reasons"] = why
    return entry


def affected_checks(
    records: Iterable[Mapping],
    changed: Mapping,
    *,
    contents: Mapping | Callable[[tuple], bytes | None] | None = None,
) -> dict:
    """Report, for the latest revision of every ``assessment``, what the correction ``changed`` did to it.

    ``changed`` is a record of the bundle with revision 2 or later; every earlier revision of it
    counts as superseded. ``contents`` supplies the corrected record's bytes, as in
    ``verify_bundle``; they count only when their digest matches the record. Words cut out of a
    longer word or number (``$900`` in ``$9000``) do not count as there.

    Each check is ``affected``, ``unaffected`` or ``unknown``. An affected check carries a
    ``result``, the most serious of its links: ``changed`` (the quoted words are gone),
    ``ambiguous`` (they now occur more than once), ``unscoped`` (cannot tell; ``reason`` says
    why), ``context_changed`` (the words are there, the text around them is not) or
    ``unchanged``.

    Raises ``RefusalError`` when a record is invalid or two records conflict, and
    ``ChangeNotSuccessor`` when ``changed`` is not a correction in the bundle.
    """
    index = _deps._index(valid_records(records))[1]
    changed_key, _, superseded = _deps._correction(index, changed)
    graph = _Graph(index)
    change = _Change(index[changed_key], superseded, index, contents)
    following = graph.reaching(superseded)
    blocked = graph.blocked()

    latest: dict[str, tuple] = {}
    for key in index:
        if key[0] == "assessment" and key[2] >= latest.get(key[1], key)[2]:
            latest[key[1]] = key
    checks = [_check(key, graph, change, following, blocked) for key in sorted(latest.values())]
    summary = {name: 0 for name in (*RESULTS, "unaffected", "unknown")}
    for entry in checks:
        summary[entry.get("result", entry["status"])] += 1
    return {
        "report": REPORT,
        "changed": {**_deps._ref(changed_key), "digest": record_digest(changed)},
        "superseded": [_deps._ref(key) for key in sorted(superseded)],
        "checks": checks,
        "summary": summary,
        "limitations": list(LIMITATIONS),
    }
