"""Put the result of a fresh build into an existing store, as revisions of what changed.

A build script makes every record again from its sources, each as revision 1. ``plan_rebuild``
compares such a build with a store and lists what would be written: new records, and the next
revision of each record that changed, with pins moved to the stored revisions. ``apply_rebuild``
checks every record of the plan before it writes the first one.

Pins inside an artifact's own bytes are not rewritten. Nothing is removed from the store:
stored records that the build does not contain are listed as ``absent``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from . import reasons
from ._records import valid_records
from .builders import StalePin
from .history import latest_revisions
from .identity import _REFERENCE_KEYS, _references, canonicalize, content_digest, record_digest, reference_to
from .issues import Issue, RefusalError, pointer_join
from .store import RecordStore, StoreEntry
from .validation import as_integer, instant

_NAMES = frozenset({"schema", "record_type", "id"})
_POSITION = frozenset({"revision", "predecessor"})


@dataclass(frozen=True)
class RebuildStep:
    """What a plan does with one built record.

    ``reference`` pins the revision that stands for the record after the plan: a stored one when
    the action is ``unchanged``, otherwise one in ``RebuildPlan.records``.
    """

    action: str  # "new" | "revised" | "unchanged"
    reference: dict
    changed: tuple[str, ...] = ()  # top-level members that differ from the latest stored revision
    pins_only: bool = False  # they differ only because pinned records have other revisions

    def as_dict(self) -> dict:
        return {"action": self.action, "reference": dict(self.reference), "changed": list(self.changed),
                "pins_only": self.pins_only}


@dataclass(frozen=True)
class RebuildPlan:
    """The outcome of ``plan_rebuild``. Nothing has been written."""

    steps: tuple[RebuildStep, ...]
    records: tuple[dict, ...]  # the records to append, in order
    absent: tuple[dict, ...]  # pins of stored records that the build does not contain
    unresolved: tuple[StalePin, ...]  # pins in extensions of ``records`` that lead to no record
    base: str  # digest of the store's contents that the plan rests on

    def as_dict(self) -> dict:
        """Counts, steps, absent records and unresolved pins as JSON values, to read before writing."""
        actions = [step.action for step in self.steps]
        return {
            "counts": {**{name: actions.count(name) for name in ("new", "revised", "unchanged")},
                       "absent": len(self.absent), "unresolved": len(self.unresolved)},
            "steps": [step.as_dict() for step in self.steps],
            "absent": [dict(pin) for pin in self.absent],
            "unresolved": [pin.as_dict() for pin in self.unresolved],
            "base": self.base,
        }


def _is_pin(value) -> bool:
    return (
        isinstance(value, Mapping) and set(value) == _REFERENCE_KEYS
        and all(isinstance(value[name], str) for name in ("record_type", "id", "digest"))
        and as_integer(value["revision"]) is not None
    )


def _pins(value, pointer: str = ""):
    """Every pin in ``value`` with its JSON Pointer, core fields and extensions alike."""
    if _is_pin(value):
        yield pointer, value
    elif isinstance(value, (Mapping, list, tuple)):  # a tuple is stored as a JSON array
        for name, item in value.items() if isinstance(value, Mapping) else enumerate(value):
            yield from _pins(item, pointer_join(pointer, name))


def _pin_key(pin: Mapping) -> tuple:
    return (pin["record_type"], pin["id"], as_integer(pin["revision"]), pin["digest"])


def _body_key(body: Mapping) -> tuple:
    return (body["record_type"], body["id"], as_integer(body["revision"]))


def _state(digests: Mapping[tuple, str]) -> str:
    """One digest for the revisions a store holds, whatever their order."""
    return content_digest(canonicalize([[*key, digest] for key, digest in sorted(digests.items())]))


def _map_pins(value, replace):
    """A copy of ``value`` with ``replace(pin)`` in place of every pin."""
    if _is_pin(value):
        return replace(value)
    if isinstance(value, Mapping):
        return {key: _map_pins(item, replace) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_map_pins(item, replace) for item in value]
    return value


def _name_only(pin: Mapping) -> dict:
    return {"record_type": pin["record_type"], "id": pin["id"]}


def _ignored(ignore) -> frozenset[str]:
    if isinstance(ignore, (str, bytes)) or not isinstance(ignore, Iterable):
        raise RefusalError([Issue("/ignore", reasons.INVALID_TYPE, "ignore must be a list of top-level member names")])
    names = list(ignore)
    issues = []
    for position, name in enumerate(names):
        if not isinstance(name, str):
            issues.append(Issue(f"/ignore/{position}", reasons.INVALID_TYPE, "a member name is text"))
        elif name in _NAMES:
            issues.append(Issue(f"/ignore/{position}", reasons.INVALID_VALUE, f"{name} says which record it is"))
    if issues:
        raise RefusalError(issues)
    return frozenset(names)


def _read_stored(stored) -> list[Mapping]:
    if not isinstance(stored, RecordStore):
        try:
            return valid_records(stored)
        except RefusalError as error:
            raise RefusalError([Issue("/stored" + i.pointer, i.code, i.message) for i in error.issues]) from None
    damaged = stored._read_index()[2]
    if damaged:
        raise RefusalError(damaged)
    bodies = stored.records()
    if len(bodies) != len(stored.entries()):
        raise RefusalError([Issue("", reasons.MISSING_BODY, "a stored record has no body; run the store's verify")])
    return bodies


def _writing_order(bodies: Mapping[tuple, Mapping], stored: Mapping[tuple, str]) -> list[tuple]:
    """The keys of ``bodies``, each after the bodies it pins; otherwise in the order given.

    A pin to a revision that is neither built nor stored can only be one that the plan writes,
    so it counts as a pin to the built record of that type and id.
    """
    named = {}
    for key in bodies:
        named.setdefault(key[:2], key)

    def pinned(key: tuple) -> list[tuple]:
        found = []
        for _, pin in _pins(bodies[key]):
            target = _pin_key(pin)
            if target in bodies:
                found.append(target)
            elif target[:3] not in stored and target[:2] in named:
                found.append(named[target[:2]])
        return found

    order: list[tuple] = []
    seen: set[tuple] = set()
    for first in bodies:
        waiting = [(first, False)]
        while waiting:
            key, pinned_are_done = waiting.pop()
            if pinned_are_done:
                order.append(key)
            elif key not in seen:
                seen.add(key)
                waiting.append((key, True))
                waiting.extend((target, False) for target in reversed(pinned(key)))
    return order


def plan_rebuild(
    stored: RecordStore | Iterable[Mapping],
    built: Iterable[Mapping],
    *,
    ignore: Iterable[str] = ("recorded_by", "recorded_at"),
) -> RebuildPlan:
    """Compare a fresh build with stored records. Writes nothing.

    ``stored`` is a store, or all of its records: ``apply_rebuild`` refuses a plan made from some.
    ``built`` holds first revisions only. Each is compared with the latest stored revision of
    the same type and id, after its pins to other built records were moved to the revisions
    that stand for them. ``revision``, ``predecessor`` and the top-level members in ``ignore``
    do not count as a change; a record that is written takes them from the build.

    Raises ``RefusalError`` when an input is invalid, or when the plan could not be stored.
    """
    skipped = _ignored(ignore) | _POSITION
    history = _read_stored(stored)
    fresh = valid_records(built)
    not_first = [
        Issue(f"/{position}/revision", reasons.NOT_A_FIRST_REVISION, "a build holds first revisions only")
        for position, body in enumerate(fresh) if as_integer(body["revision"]) != 1
    ]
    if not_first:
        raise RefusalError(not_first)

    latest = latest_revisions(history)
    digests = {_body_key(body): record_digest(body) for body in history}
    base = _state(digests)
    positions: dict[tuple, int] = {}
    bodies: dict[tuple, Mapping] = {}
    for position, body in enumerate(fresh):
        key = _pin_key(reference_to(body))
        positions.setdefault(key, position)
        bodies.setdefault(key, body)

    revisions_built = {key[:3] for key in bodies}
    newest = {name: as_integer(body["revision"]) for name, body in latest.items()}

    stored = dict(digests)
    stands_for: dict[tuple, dict] = {}
    steps: list[tuple] = []  # action, reference, changed, pins_only so far, the stored revision
    records: list[tuple[str, dict]] = []  # pointer prefix, body
    issues: list[Issue] = []
    for key in _writing_order(bodies, stored):
        at = f"/{positions[key]}"
        body = _map_pins(bodies[key], lambda pin: dict(stands_for.get(_pin_key(pin), pin)))
        previous = latest.get(key[:2])
        changed: tuple[str, ...] = ()
        pins_only = False
        if previous is not None:
            changed = tuple(sorted(
                name for name in (body.keys() | previous.keys()) - skipped
                if name not in body or name not in previous or canonicalize(body[name]) != canonicalize(previous[name])
            ))
            if not changed:
                stands_for[key] = reference_to(previous)
                steps.append(("unchanged", stands_for[key], (), False, None))
                continue
            pins_only = all(
                name in body and name in previous
                and canonicalize(_map_pins(body[name], _name_only)) == canonicalize(_map_pins(previous[name], _name_only))
                for name in changed
            )
            body["revision"] = as_integer(previous["revision"]) + 1
            body["predecessor"] = reference_to(previous)
            before, after = instant(previous["recorded_at"]), instant(body["recorded_at"])
            if before is not None and after is not None and after < before:
                issues.append(Issue(f"{at}/recorded_at", reasons.RECORDED_BEFORE_PREDECESSOR,
                                    "recorded_at is earlier than the stored revision it succeeds"))
        stands_for[key] = reference_to(body)
        digests[_body_key(body)] = stands_for[key]["digest"]
        records.append((at, body))
        newest[key[:2]] = as_integer(body["revision"])
        steps.append(("revised" if previous is not None else "new", stands_for[key], changed, pins_only, previous))

    # Pins are judged once every revision of the plan is known, so the order of ``built`` does not matter.
    for at, body in records:
        for pointer, pin in _references(body):
            target = _pin_key(pin)[:3]
            if target not in digests and target not in revisions_built:
                issues.append(Issue(at + pointer, reasons.UNRESOLVED_REFERENCE,
                                    "the referenced record is neither in the store nor in the build"))
            elif digests.get(target) != pin["digest"]:
                issues.append(Issue(at + pointer, reasons.REFERENCE_DIGEST_MISMATCH,
                                    "the referenced record has another digest"))
    if issues:
        raise RefusalError(sorted(issues, key=lambda issue: (_position(issue.pointer), issue.pointer, issue.code)))

    def lost(body: Mapping) -> set[tuple[str, bytes]]:
        """The pins in the extensions of ``body`` that lead to no stored or planned record."""
        return {(pointer, canonicalize(pin)) for pointer, pin in _pins(body.get("extensions", {}), "/extensions")
                if digests.get(_pin_key(pin)[:3]) != pin["digest"]}

    bodies_written = {(body["record_type"], body["id"]): body for _, body in records}
    final = []
    for action, reference, changed, pins_only, previous in steps:
        if pins_only and lost(bodies_written[(reference["record_type"], reference["id"])]) - lost(previous):
            pins_only = False  # a pin that the change brought leads nowhere
        final.append(RebuildStep(action, reference, changed, pins_only))

    named = {key[:2] for key in bodies}
    absent = tuple(reference_to(body) for name, body in sorted(latest.items()) if name not in named)
    unresolved = tuple(
        StalePin(*_body_key(body), pointer, "mismatch" if _pin_key(pin)[:3] in digests else "missing", dict(pin),
                 newest.get(_pin_key(pin)[:2]))
        for _, body in records for pointer, pin in _pins(body.get("extensions", {}), "/extensions")
        if digests.get(_pin_key(pin)[:3]) != pin["digest"]
    )
    return RebuildPlan(tuple(final), tuple(body for _, body in records), absent, unresolved, base)


def _position(pointer: str) -> int:
    first = pointer.split("/")[1] if pointer.count("/") else ""
    return int(first) if first.isdigit() else -1


def apply_rebuild(store: RecordStore, plan: RebuildPlan, *, check_profiles: bool = False) -> tuple[StoreEntry, ...]:
    """Append the records of ``plan``. Every record is checked before the first one is written.

    Refused as ``store_changed`` when the store no longer holds what the plan rests on. Records
    of this plan that are already stored are not such a change, so applying the same plan again
    finishes an interrupted run. A damaged index line is refused, as in ``plan_rebuild``.
    """
    damaged = store._read_index()[2]
    if damaged:
        raise RefusalError(damaged)
    held = {(entry.record_type, entry.id, entry.revision): entry.digest for entry in store.entries()}
    for body in plan.records:
        if held.get(_body_key(body)) == record_digest(body):
            del held[_body_key(body)]
    if _state(held) != plan.base:
        raise RefusalError([Issue("", reasons.STORE_CHANGED, "the store changed after the plan was made; plan again")])
    lines = b"".join(canonicalize(body) + b"\n" for body in plan.records)
    return store.import_jsonl(lines, check_profiles=check_profiles)
