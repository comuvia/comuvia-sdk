"""Scanned pages, page labels and readings: ``org.comuvia.page-evidence/v1``.

An optional extension for evidence that comes from the pages of a document. A page record
(``resource_snapshot``) says which page it is, which file and image it came from, how its
text was obtained, whether it was filed, and which page it is a redacted copy of. A quote
(``source_assertion``) says which page it is on and, when it was read from the image, where
on the page it stands and who read it.

``check_page_evidence`` checks that the records agree with each other and with any bytes
supplied. It does not open an image or a file, and a reading is its author's statement, not
proof.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field

from .. import reasons
from .._records import in_use, key_of, resolver, valid_records
from ..cleaning import _SPACES, TEXT_CLEANING, clean_text
from ..identity import DIGEST_PATTERN, _references, content_digest, record_digest
from ..issues import RefusalError
from ..validation import as_integer
from . import dependencies as _deps

NAMESPACE = "org.comuvia.page-evidence/v1"
TEXT_METHODS = ("text_layer", "recognition", "transcription")
READING_METHODS = ("person", "recognition", "model")
FILING_STATES = ("filed", "not_filed", "withdrawn")
#: A box is given in whole numbers from 0 to this, whatever the size of the image.
BOX_SCALE = 10_000
LIMITATIONS = (
    "No image or file is opened: only digests, labels and boxes are checked.",
    "A reading says who read the words and how. It is a statement, not proof.",
    "Pages nobody described are not reported; a quote that names one is.",
)

_PROFILE_KEY = re.compile(r"org\.comuvia\.page-evidence/v\d+\Z", re.ASCII)
_POINTER = "/extensions/" + NAMESPACE.replace("/", "~1")
_AGENT = re.compile(r"[a-z][a-z0-9_-]*:[A-Za-z0-9._~:/@+-]+\Z")


@dataclass(frozen=True, order=True)
class PageIssue:
    """One finding: the record (``type/id/rN``), a JSON Pointer within it, a code and a severity."""

    record: str
    pointer: str
    code: str
    severity: str
    message: str = ""


def _name(value) -> bool:
    """A label or a tool's name or version: 1 to 255 characters, with no white space at its ends.

    White space is the fixed list of ``clean_text``, so the answer is the same on every Python version.
    """
    return isinstance(value, str) and 0 < len(value) <= 255 and not (_SPACES.match(value) or _SPACES.match(value[-1]))


def _digest(value) -> bool:
    return isinstance(value, str) and DIGEST_PATTERN.match(value) is not None


def _agent(value) -> bool:
    return isinstance(value, str) and _AGENT.match(value) is not None


def _whole(value) -> bool:
    return as_integer(value) is not None


def _pin_key(pin: Mapping) -> tuple:
    return (pin["record_type"], pin["id"], as_integer(pin["revision"]))


def _pin(value) -> bool:
    """A pin as the core writes it. A revision given as ``1.0`` is ``1``, as in a core pin."""
    return isinstance(value, Mapping) and _deps._is_reference({**value, "revision": as_integer(value.get("revision"))})


def _code(*allowed: str) -> Callable:
    return lambda value: isinstance(value, str) and value in allowed


def _box(value) -> bool:
    if not (isinstance(value, list) and len(value) == 4 and all(_whole(n) and 0 <= n <= BOX_SCALE for n in value)):
        return False
    left, top, right, bottom = value
    return left < right and top < bottom


@dataclass(frozen=True)
class _Object:
    """An object of the extension: what it must be, its required members, then its optional ones.

    A member is another ``_Object``, or a test and the text that says what the value must be.
    """

    must_be: str
    required: Mapping
    optional: Mapping = field(default_factory=dict)


_LENGTH = "1 to 255 characters, with no white space at either end"
_DIGEST = (_digest, "a sha256 digest")
_LABEL = (_name, f"the page's label, a text of {_LENGTH}")
_READER = (_agent, "a reader as <role>:<name>")
_SHAPES = {
    "resource_snapshot": _Object("an object that says which page this is", {"page": _LABEL}, {
        "file": _Object("the digest of the original file and the page's place in it", {
            "digest": _DIGEST, "page": (lambda value: _whole(value) and value >= 1, "a whole number from 1")}),
        "image_digest": _DIGEST,
        "text": _Object("a method and a tool, and optionally 'cleaning' with 'raw_digest'", {
            "method": (_code(*TEXT_METHODS), "one of " + ", ".join(TEXT_METHODS)),
            "tool": _Object("a name and a version", {name: (_name, f"a text of {_LENGTH}") for name in ("name", "version")}),
        }, {"cleaning": (_code(TEXT_CLEANING), TEXT_CLEANING), "raw_digest": _DIGEST}),
        "filing_state": (_code(*FILING_STATES), "one of " + ", ".join(FILING_STATES)),
        "redacted_copy_of": (_pin, "a pin to another page record"),
    }),
    "source_assertion": _Object("an object that says which page the quote is on", {"page": _LABEL}, {
        "region": _Object("an image digest and a box, with a reading", {
            "image_digest": _DIGEST,
            "box": (_box, f"left, top, right, bottom in whole numbers from 0 to {BOX_SCALE}, with left < right and top < bottom"),
        }),
        "reading": _Object("who read the words, and how", {
            "read_by": _READER, "method": (_code(*READING_METHODS), "one of " + ", ".join(READING_METHODS)),
        }, {"second_reader": _Object("who read the words again, and whether they agreed", {
            "read_by": _READER, "agreed": (lambda value: isinstance(value, bool), "true or false")})}),
    }),
}


def _object_problems(value, shape: _Object, at: str) -> list[tuple[str, str]]:
    """A pointer and a message for what is missing, unknown or wrong in one object."""
    if not isinstance(value, Mapping):
        return [(at, shape.must_be)]
    members = {**shape.required, **shape.optional}
    problems = [
        (f"{at}/{name}", "missing: " + (rule.must_be if isinstance(rule, _Object) else rule[1]))
        for name, rule in shape.required.items() if name not in value
    ]
    for name, item in value.items():
        pointer = f"{at}/{str(name).replace('~', '~0').replace('/', '~1')}"
        rule = members.get(name)
        if rule is None:
            problems.append((pointer, "not a member that belongs here"))
        elif isinstance(rule, _Object):
            problems += _object_problems(item, rule, pointer)
        elif not rule[0](item):
            problems.append((pointer, rule[1]))
    return problems


def _shape_problems(body: Mapping, value) -> list[tuple[str, str]]:
    """Everything that breaks the profile's shape on a valid ``comuvia/0.1`` record."""
    shape = _SHAPES.get(body["record_type"])
    if shape is None:
        return [(_POINTER, "only a page (resource_snapshot) or a quote (source_assertion) can carry this extension")]
    problems = _object_problems(value, shape, _POINTER)
    if problems:
        return problems
    text = value.get("text", {})
    if ("cleaning" in text) != ("raw_digest" in text):
        missing = "raw_digest" if "cleaning" in text else "cleaning"
        problems.append((f"{_POINTER}/text/{missing}", "missing: 'cleaning' and 'raw_digest' belong together"))
    if "region" in value and "reading" not in value:
        problems.append((f"{_POINTER}/reading", "missing: a region needs a reading"))
    copied = value.get("redacted_copy_of")
    if copied is not None and (copied["record_type"] != "resource_snapshot" or copied["id"] == body["id"]):
        problems.append((f"{_POINTER}/redacted_copy_of", "a pin to another page record"))
    return problems


def carries_profile(records: Iterable[Mapping]) -> bool:
    """Whether any record carries this extension, in any version."""
    return any(
        isinstance(body.get("extensions"), Mapping) and any(_PROFILE_KEY.match(str(k)) for k in body["extensions"])
        for body in records
        if isinstance(body, Mapping)
    )


def _findings(bodies: Iterable[Mapping], contents=None, images=None, files=None, raw_texts=None) -> list[PageIssue]:
    """The findings for valid records. With a duplicate key the last record wins."""
    index = {key_of(body): body for body in bodies}
    found: set[PageIssue] = set()
    profiles: dict[tuple, Mapping] = {}

    def add(key: tuple, pointer: str, code: str, severity: str = "error", message: str = "") -> None:
        found.add(PageIssue(_deps.label(key), pointer, code, severity, message))

    current = in_use(index)
    waiting = list(current)
    while waiting:
        key = waiting.pop()
        body = index[key]
        extensions = body.get("extensions") or {}
        for name in extensions:
            if _PROFILE_KEY.match(name) and name != NAMESPACE:
                add(key, "/extensions/" + name.replace("/", "~1"), reasons.UNSUPPORTED_PROFILE_VERSION)
        if NAMESPACE in extensions:
            problems = _shape_problems(body, extensions[NAMESPACE])
            for pointer, message in problems:
                add(key, pointer, reasons.INVALID_PAGE_EVIDENCE, message=message)
            if problems:
                continue
            profiles[key] = extensions[NAMESPACE]
            pin = profiles[key].get("redacted_copy_of")
            original = _pin_key(pin) if pin is not None else None
            if original in index and original not in current:  # a current copy rests on its original
                current.add(original)
                waiting.append(original)

    of_content, of_image, of_file, of_raw = (resolver(source) for source in (contents, images, files, raw_texts))
    for key, profile in profiles.items():
        if key[0] == "resource_snapshot":
            _check_page(key, profile, index, (of_content, of_image, of_file, of_raw), add)
        else:
            _check_quote(key, profile, index, profiles, add)
    _check_filing(index, profiles, add)
    return sorted(found)


def _check_page(key: tuple, profile: Mapping, index: Mapping, sources: tuple, add) -> None:
    of_content, of_image, of_file, of_raw = sources
    body, text = index[key], profile.get("text", {})
    pin = profile.get("redacted_copy_of")
    if pin is not None:
        original = index.get(_pin_key(pin))
        if original is None:
            add(key, f"{_POINTER}/redacted_copy_of", reasons.UNRESOLVED_REFERENCE)
        elif record_digest(original) != pin["digest"]:
            add(key, f"{_POINTER}/redacted_copy_of", reasons.REFERENCE_DIGEST_MISMATCH)

    raw = None
    for pointer, expected, resolve in (
        ("image_digest", profile.get("image_digest"), of_image),
        ("file/digest", profile.get("file", {}).get("digest"), of_file),
        ("text/raw_digest", text.get("raw_digest"), of_raw),
    ):
        data = resolve(key) if expected is not None else None
        if data is None:
            continue
        if content_digest(bytes(data)) != expected:
            add(key, f"{_POINTER}/{pointer}", reasons.CONTENT_DIGEST_MISMATCH, message="the supplied bytes have another digest")
        elif pointer == "text/raw_digest":
            raw = bytes(data)

    content, expected = of_content(key), body["content"]["digest"]
    if content is not None and isinstance(expected, str) and content_digest(bytes(content)) != expected:
        add(key, "/content/digest", reasons.CONTENT_DIGEST_MISMATCH, message="the supplied bytes have another digest")
        content = None
    if "cleaning" not in text:
        return
    at = f"{_POINTER}/text/cleaning"
    try:
        if content is not None and clean_text(content).encode("utf-8") != bytes(content):
            add(key, at, reasons.CLEANED_TEXT_MISMATCH, message="the retained text is not clean")
        elif raw is not None and isinstance(expected, str) and content_digest(clean_text(raw).encode("utf-8")) != expected:
            add(key, at, reasons.CLEANED_TEXT_MISMATCH, message="cleaning the raw text gives another text")
    except RefusalError as refusal:
        add(key, at, reasons.CLEANED_TEXT_MISMATCH, message=f"not text: {refusal}")


def _check_quote(key: tuple, profile: Mapping, index: Mapping, profiles: Mapping, add) -> None:
    pin = index[key]["resource"]
    source = _pin_key(pin)
    page, why = profiles.get(source), "the page record does not say which page it is"
    if source not in index:
        why = "the page record is not among the records"
    elif record_digest(index[source]) != pin["digest"]:
        page, why = None, "the page record has another digest than the quote's pin"
    elif page is None and NAMESPACE in (index[source].get("extensions") or {}):
        why = "the page record's own extension is not valid"
    if page is None:
        add(key, f"{_POINTER}/page", reasons.PAGE_NOT_DESCRIBED, "warning", why)
    elif page["page"] != profile["page"]:
        add(key, f"{_POINTER}/page", reasons.PAGE_LABEL_MISMATCH, message=f"the page record says {page['page']!r}")
    if "region" in profile:
        at, known = f"{_POINTER}/region/image_digest", (page or {}).get("image_digest")
        if known is None:
            add(key, at, reasons.PAGE_NOT_DESCRIBED, "warning", why if page is None else "the page record names no image")
        elif known != profile["region"]["image_digest"]:
            add(key, at, reasons.PAGE_IMAGE_MISMATCH, message="the region is on another image than the page record's")


def _check_filing(index: Mapping[tuple, Mapping], profiles: Mapping[tuple, Mapping], add) -> None:
    """Name each check that rests on a page which is not, or no longer, filed."""
    newest: dict[tuple, int] = {}
    for kind, name, revision in index:
        newest[(kind, name)] = max(revision, newest.get((kind, name), revision))
    unfiled = {}
    for (kind, name), revision in newest.items():
        state = profiles.get((kind, name, revision), {}).get("filing_state", "filed")
        if kind == "resource_snapshot" and state != "filed":
            unfiled[(kind, name)] = state
    if not unfiled:
        return
    resting = _resting_on(index, unfiled)
    for (kind, name), revision in newest.items():
        if kind != "assessment":
            continue
        for n, pin in enumerate(index[(kind, name, revision)]["evidence"]):
            for page in resting.get(_pin_key(pin), ()):
                add((kind, name, revision), f"/evidence/{n}", reasons.EVIDENCE_NOT_FILED, "warning",
                    f"the page {page[1]} is {unfiled[page]}")


def _resting_on(index: Mapping[tuple, Mapping], pages: Iterable[tuple]) -> dict[tuple, set[tuple]]:
    """For each record key, those of ``pages`` (as ``(type, id)``) that the record is or rests on.

    A record rests on what it pins through core references, in any revision of the page, but
    not on its ``predecessor``. The statement of a check is what the check is about, not what
    it rests on. Each page is walked back once, so a long chain of checks costs one pass.
    """
    pinned_by: dict[tuple, list[tuple]] = {}
    for key, body in index.items():
        aside = ("/predecessor", "/assertion") if key[0] == "assessment" else ("/predecessor",)
        for pointer, pin in _references(body):
            if pointer not in aside:
                pinned_by.setdefault(_pin_key(pin), []).append(key)
    revisions: dict[tuple, list[tuple]] = {}
    for key in {*index, *pinned_by}:  # a pin may name a revision that is not among the records
        revisions.setdefault(key[:2], []).append(key)
    found: dict[tuple, set[tuple]] = {}
    for page in pages:
        waiting = list(revisions.get(page, ()))
        seen = set(waiting)
        while waiting:
            key = waiting.pop()
            found.setdefault(key, set()).add(page)
            for other in pinned_by.get(key, ()):
                if other not in seen:
                    seen.add(other)
                    waiting.append(other)
    return found


def check_page_evidence(
    records: Iterable[Mapping],
    *,
    contents: Mapping | Callable[[tuple], bytes | None] | None = None,
    images: Mapping | Callable[[tuple], bytes | None] | None = None,
    files: Mapping | Callable[[tuple], bytes | None] | None = None,
    raw_texts: Mapping | Callable[[tuple], bytes | None] | None = None,
) -> list[PageIssue]:
    """Every page-evidence finding in a bundle, sorted.

    ``contents``, ``images``, ``files`` and ``raw_texts`` give the retained text, the page
    image, the original file and the text before cleaning for a page record, by its key
    ``(type, id, revision)`` or label, or through a callable. Bytes that are not supplied are
    not checked. An image or a file is never opened; only its digest is compared. Only
    current records count: the latest revision of each record and what it rests on, the
    originals of redacted copies included.

    Raises ``RefusalError`` when a record is invalid or two records conflict.
    """
    return _findings(valid_records(records), contents, images, files, raw_texts)
