"""Labelled facts, basis and evidence roles: ``org.comuvia.claim-support/v1``.

An optional extension for checks of statements against sources. A statement and an evidence
quote (both ``source_assertion`` records) may label the dates, amounts and numbers they
state; a check (``assessment``) may say what role each evidence item plays.
``check_claim_support`` compares the facts that share a label and reports roles that do not
fit the verdict.

Labels, values and roles are written by a person or a model. This module checks that a
fact's words occur in the quote. It does not read a value out of the words, scan for
unlabelled numbers or change a verdict.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from .. import reasons
from .._records import in_use, key_of, valid_records
from .._words import occurrences
from ..identity import record_digest
from ..issues import Issue, RefusalError
from . import dependencies as _deps

NAMESPACE = "org.comuvia.claim-support/v1"
BASES = ("document", "testimony", "law", "calculation", "inference", "assumption", "argument", "request")
FACT_KINDS = ("date", "amount", "number")
ROLES = ("supports", "contradicts", "context", "none_found")
MAX_FACTS = 64
LIMITATIONS = (
    "A fact's label and value are its author's reading; only the words are checked, against the quote.",
    "A number or date that nobody labelled is not compared.",
    "A role or a difference never changes a verdict.",
)

_PROFILE_KEY = re.compile(r"org\.comuvia\.claim-support/v\d+\Z", re.ASCII)
_POINTER = "/extensions/" + NAMESPACE.replace("/", "~1")
_CODE = re.compile(r"[a-z][a-z0-9_]{0,63}\Z")
_DATE = re.compile(r"\d{4}(?:-\d{2}(?:-\d{2})?)?\Z", re.ASCII)
_DECIMAL = re.compile(r"-?(?:0|[1-9]\d{0,39})(?:\.\d{1,40})?\Z", re.ASCII)
_MEMBERS = {
    "source_assertion": frozenset({"basis", "true_as_of", "valid_until", "facts"}),
    "assessment": frozenset({"evidence_roles"}),
}
_FACT_KEYS = frozenset({"label", "kind", "value", "unit", "text"})
_INSIDE = {"facts": _FACT_KEYS, "evidence_roles": frozenset({"pin", "role"})}
#: What a member must be, for the message of ``invalid_claim_support``.
_RULES = {
    "basis": "one of " + ", ".join(BASES),
    "true_as_of": "a date, YYYY-MM-DD",
    "valid_until": "a date, YYYY-MM-DD, not before true_as_of",
    "facts": f"a list of 1 to {MAX_FACTS} facts",
    "label": "a code such as term_start of up to 64 characters, used once in the record",
    "kind": "one of " + ", ".join(FACT_KINDS),
    "value": "for a date YYYY, YYYY-MM or YYYY-MM-DD; otherwise a decimal string such as 900.00, without separators, "
             "with up to 40 digits before and after the point",
    "unit": "a text of 1 to 64 characters such as USD, with no white space at either end: "
            "required for an amount, not allowed for a date",
    "text": "the words that state the value",
    "evidence_roles": "one pin and role per evidence item, in the same order",
    "pin": "the pin of the evidence item in the same place",
}
#: What a role must be, by what the item is.
_ROLE_RULES = {
    1: "none_found: the statement itself can have no other role",
    3: "one of supports, contradicts, context; none_found is only for the statement itself or a whole page or file",
    4: "one of supports, contradicts, context, none_found",
}


@dataclass(frozen=True, order=True)
class SupportIssue:
    """One finding: the record (``type/id/rN``), a JSON Pointer within it, a code and a severity.

    ``label`` is the fact's label, or ``""`` when the finding is not about one fact.
    """

    record: str
    pointer: str
    code: str
    severity: str
    label: str = ""
    message: str = ""


def _calendar_date(value) -> bool:
    """A ``YYYY``, ``YYYY-MM`` or ``YYYY-MM-DD`` string that names a real date."""
    if not isinstance(value, str) or _DATE.match(value) is None:
        return False
    try:
        date.fromisoformat(value + "-01-01"[len(value) - 4:])
    except ValueError:
        return False
    return True


def _full_date(value) -> bool:
    return _calendar_date(value) and len(value) == 10


def _unit(value) -> bool:
    return isinstance(value, str) and 0 < len(value) <= 64 and value == value.strip()


def _fact_problems(fact, at: str) -> list[str]:
    """Pointers of what is wrong with one fact's shape."""
    if not isinstance(fact, Mapping):
        return [at]
    problems = [f"{at}/{str(k).replace('~', '~0').replace('/', '~1')}" for k in fact if k not in _FACT_KEYS]
    kind = fact.get("kind")
    if not (isinstance(fact.get("label"), str) and _CODE.match(fact["label"])):
        problems.append(f"{at}/label")
    if kind not in FACT_KINDS:
        problems.append(f"{at}/kind")
    value = fact.get("value")
    if not (_calendar_date(value) if kind == "date" else isinstance(value, str) and _DECIMAL.match(value)):
        problems.append(f"{at}/value")
    if (kind == "date" and "unit" in fact) or (kind == "amount" and "unit" not in fact) or (
        "unit" in fact and not _unit(fact["unit"])
    ):
        problems.append(f"{at}/unit")
    if not (isinstance(fact.get("text"), str) and fact["text"] != ""):
        problems.append(f"{at}/text")
    return problems


def _assertion_problems(value: Mapping) -> list[str]:
    at = _POINTER
    problems = []
    if "basis" in value and value["basis"] not in BASES:
        problems.append(f"{at}/basis")
    dates = [name for name in ("true_as_of", "valid_until") if name in value]
    bad = [f"{at}/{name}" for name in dates if not _full_date(value[name])]
    if not bad and len(dates) == 2 and value["valid_until"] < value["true_as_of"]:
        bad = [f"{at}/valid_until"]
    problems += bad
    if "facts" in value:
        facts = value["facts"]
        if not isinstance(facts, list) or not 1 <= len(facts) <= MAX_FACTS:
            return [*problems, f"{at}/facts"]
        labels: set[str] = set()
        for n, fact in enumerate(facts):
            found = _fact_problems(fact, f"{at}/facts/{n}")
            if not found and fact["label"] in labels:
                found = [f"{at}/facts/{n}/label"]
            elif not found:
                labels.add(fact["label"])
            problems += found
    return problems


def _own(pin: Mapping, statement: Mapping) -> bool:
    """Whether an evidence item is the statement itself, in any revision."""
    return (pin["record_type"], pin["id"]) == (statement["record_type"], statement["id"])


def _roles_allowed(pin: Mapping, statement: Mapping) -> tuple[str, ...]:
    if _own(pin, statement):
        return ("none_found",)
    return ROLES if pin["record_type"] in ("resource_snapshot", "artifact_descriptor") else ROLES[:3]


def _role_problems(body: Mapping, value: Mapping) -> list[str]:
    at = f"{_POINTER}/evidence_roles"
    roles = value["evidence_roles"]
    if not isinstance(roles, list) or len(roles) != len(body["evidence"]):
        return [at]
    problems = []
    for n, (entry, pin) in enumerate(zip(roles, body["evidence"])):
        if not isinstance(entry, Mapping) or set(entry) != {"pin", "role"}:
            problems.append(f"{at}/{n}")
        elif not _deps._is_reference(entry["pin"]) or entry["pin"] != pin:
            problems.append(f"{at}/{n}/pin")
        elif entry["role"] not in _roles_allowed(pin, body["assertion"]):
            problems.append(f"{at}/{n}/role")
    return problems


def _message(body: Mapping, pointer: str) -> str:
    """What is wrong at a pointer that ``_shape_problems`` returned."""
    if pointer == _POINTER:
        return "only a source_assertion or an assessment can carry this extension, as an object with at least one member"
    member, *inside = pointer.removeprefix(_POINTER + "/").split("/")
    if len(inside) == 1:
        return "a label, a kind, a value and a text" if member == "facts" else "exactly a pin and a role"
    name, known = (inside[-1], _INSIDE[member]) if inside else (member, _MEMBERS[body["record_type"]])
    if member == "evidence_roles" and name == "role":
        return _ROLE_RULES[len(_roles_allowed(body["evidence"][int(inside[0])], body["assertion"]))]
    return _RULES[name] if name in known else "not a member that belongs here"


def _shape_problems(body: Mapping, value) -> list[str]:
    """Pointers of everything that breaks the profile's shape on a valid ``comuvia/0.1`` record."""
    allowed = _MEMBERS.get(body["record_type"])
    if allowed is None or not isinstance(value, Mapping) or not value:
        return [_POINTER]
    problems = [f"{_POINTER}/{str(k).replace('~', '~0').replace('/', '~1')}" for k in value if k not in allowed]
    if body["record_type"] == "source_assertion":
        return problems + _assertion_problems(value)
    return problems if "evidence_roles" not in value else problems + _role_problems(body, value)


def _compare(a: Mapping, b: Mapping) -> str:
    """``same``, ``differs`` or ``not_comparable`` for two valid facts with one label."""
    if a["kind"] != b["kind"] or a.get("unit") != b.get("unit"):
        return "not_comparable"
    if a["kind"] != "date":
        return "same" if Decimal(a["value"]) == Decimal(b["value"]) else "differs"
    shared = min(len(a["value"]), len(b["value"]))
    if a["value"][:shared] != b["value"][:shared]:
        return "differs"
    return "same" if len(a["value"]) == len(b["value"]) else "not_comparable"


def _worded(fact: Mapping) -> str:
    return f"{fact['value']} {fact['unit']}" if "unit" in fact else fact["value"]


def _latest(index: Mapping[tuple, Mapping], record_type: str) -> list[tuple]:
    newest: dict[str, int] = {}
    for kind, name, revision in index:
        if kind == record_type:
            newest[name] = max(revision, newest.get(name, revision))
    return [(record_type, name, newest[name]) for name in sorted(newest)]


def carries_profile(records: Iterable[Mapping]) -> bool:
    """Whether any record carries this extension, in any version."""
    return any(
        isinstance(body.get("extensions"), Mapping) and any(_PROFILE_KEY.match(str(k)) for k in body["extensions"])
        for body in records
        if isinstance(body, Mapping)
    )


def _findings(bodies: Iterable[Mapping], as_of: str | None) -> list[SupportIssue]:
    """The findings for valid records. With a duplicate key the last record wins."""
    index = {key_of(body): body for body in bodies}
    found: set[SupportIssue] = set()
    profiles: dict[tuple, Mapping] = {}
    facts: dict[tuple, dict[str, Mapping]] = {}

    for key in in_use(index):
        body = index[key]
        extensions = body.get("extensions") or {}
        for name in extensions:
            if _PROFILE_KEY.match(name) and name != NAMESPACE:
                pointer = "/extensions/" + name.replace("/", "~1")
                found.add(SupportIssue(_deps.label(key), pointer, reasons.UNSUPPORTED_PROFILE_VERSION, "error"))
        if NAMESPACE not in extensions:
            continue
        problems = _shape_problems(body, extensions[NAMESPACE])
        for pointer in problems:
            found.add(SupportIssue(
                _deps.label(key), pointer, reasons.INVALID_CLAIM_SUPPORT, "error", "", _message(body, pointer)))
        if problems:
            continue
        profiles[key] = extensions[NAMESPACE]
        for n, fact in enumerate(profiles[key].get("facts", ())):
            if occurrences(body["quote"]["exact"], "", fact["text"], ""):
                facts.setdefault(key, {})[fact["label"]] = fact
            else:
                found.add(SupportIssue(
                    _deps.label(key), f"{_POINTER}/facts/{n}/text", reasons.FACT_TEXT_MISMATCH, "error", fact["label"],
                    "the fact's words are not in the quote, or are only part of a longer word or number"))

    digests: dict[tuple, str] = {}

    def follow(pin: Mapping) -> tuple[tuple | None, str]:
        key = (pin["record_type"], pin["id"], pin["revision"])
        if key not in index:
            return None, reasons.UNRESOLVED_REFERENCE
        if key not in digests:
            digests[key] = record_digest(index[key])
        return (key, "") if digests[key] == pin["digest"] else (None, reasons.REFERENCE_DIGEST_MISMATCH)

    for key in _latest(index, "assessment"):
        body, name = index[key], _deps.label(key)

        def add(pointer: str, code: str, severity: str, label: str = "", message: str = "") -> None:
            found.add(SupportIssue(name, pointer, code, severity, label, message))

        roles = [entry["role"] for entry in profiles.get(key, {}).get("evidence_roles", ())]
        _judge_roles(body["verdict"], roles, [_own(pin, body["assertion"]) for pin in body["evidence"]], add)
        statement, problem = follow(body["assertion"])
        if statement is None:
            add("/assertion", problem, "error")
        stated = facts.get(statement, {})
        compared: set[str] = set()
        others = body["verdict"] in ("supported", "contradicted", "mixed")  # it claims to have found something
        for n, pin in enumerate(body["evidence"]):
            if _own(pin, body["assertion"]):
                continue
            role = roles[n] if roles else None
            others = others or role != "none_found"
            item, problem = follow(pin)
            if item is None:
                add(f"/evidence/{n}", problem, "error")
            if role in ("context", "none_found"):
                continue
            shown = facts.get(item, {})
            for label in sorted(stated.keys() & shown.keys()):
                compared.add(label)
                result = _compare(stated[label], shown[label])
                message = f"the statement says {_worded(stated[label])}, the evidence says {_worded(shown[label])}"
                if result == "differs":
                    claimed = body["verdict"] == "supported" and role in (None, "supports")
                    add(f"/evidence/{n}", reasons.FACT_DIFFERS, "error" if claimed else "warning", label, message)
                elif result == "not_comparable":
                    add(f"/evidence/{n}", reasons.FACT_NOT_COMPARABLE, "warning", label, message)
        for label in sorted(stated.keys() - compared) if others else ():
            add("/assertion", reasons.FACT_NOT_IN_EVIDENCE, "warning", label, "no evidence item that counts has this label")

    if as_of is not None:
        for key in _latest(index, "source_assertion"):
            until = profiles.get(key, {}).get("valid_until")
            if until is not None and until < as_of:
                found.add(SupportIssue(
                    _deps.label(key), f"{_POINTER}/valid_until", reasons.STATEMENT_EXPIRED, "warning", "",
                    f"valid until {until}, checked as of {as_of}"))
    return sorted(found)


def _judge_roles(verdict: str, roles: list[str], own: list[bool], add) -> None:
    """Report roles that do not fit the verdict. ``own`` marks the items that pin the statement itself."""
    if not roles:
        return
    at, code = f"{_POINTER}/evidence_roles", reasons.EVIDENCE_ROLE_CONFLICT
    for n, role in enumerate(roles):
        if verdict == "supported" and role == "contradicts":
            add(f"{at}/{n}/role", code, "warning", "", "the verdict is supported, but this item contradicts the statement")
        if own[n] and {"supports", "contradicts"} & set(roles):
            add(f"{at}/{n}/role", code, "warning", "", "nothing was found, but another item speaks for or against the statement")
    if verdict == "supported" and "supports" not in roles:
        add(at, code, "warning", "", "the verdict is supported, but no item supports the statement")
    if verdict == "contradicted" and "contradicts" not in roles:
        add(at, code, "warning", "", "the verdict is contradicted, but no item contradicts the statement")


def check_claim_support(records: Iterable[Mapping], *, as_of: str | None = None) -> list[SupportIssue]:
    """Every claim-support finding in a bundle, sorted.

    Only current records count: the latest revision of each record and what it rests on. A
    corrected record therefore clears its findings, and the history stays. Facts are compared when a statement and an evidence item use the same
    label. ``as_of`` is the caller's date (``YYYY-MM-DD``) for ``statement_expired``; the
    clock is never read.

    Raises ``RefusalError`` when a record is invalid, two records conflict or ``as_of`` is
    not a date.
    """
    if as_of is not None and not _full_date(as_of):
        raise RefusalError([Issue("/as_of", reasons.INVALID_DATE, "as_of must be a YYYY-MM-DD date")])
    return _findings(valid_records(records), as_of)
