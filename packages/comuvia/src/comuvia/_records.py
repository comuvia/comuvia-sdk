"""Shared input handling for the functions that read a whole bundle."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping

from .identity import _references, revision_conflicts
from .issues import Issue, RefusalError
from .validation import as_integer, validate


def valid_records(records: Iterable[Mapping]) -> list[Mapping]:
    """``records`` as a list. Raises ``RefusalError`` when one is invalid or two conflict.

    The pointer of an invalid record's issue starts with its position in ``records``.
    """
    bodies = list(records)
    issues = [
        Issue(f"/{position}{issue.pointer}", issue.code, issue.message)
        for position, body in enumerate(bodies)
        for issue in validate(body)
    ]
    issues = issues or revision_conflicts(bodies)
    if issues:
        raise RefusalError(issues)
    return bodies


def key_of(body: Mapping) -> tuple:
    """A valid record's key ``(type, id, revision)``. A revision given as ``1.0`` is ``1``."""
    return (body["record_type"], body["id"], as_integer(body["revision"]))


def in_use(index: Mapping[tuple, Mapping]) -> set[tuple]:
    """The latest revision of every record, and every record those rest on through core references.

    What is left out was superseded and nothing current rests on it: it is history.
    """
    newest: dict[tuple, int] = {}
    for kind, name, revision in index:
        newest[(kind, name)] = max(revision, newest.get((kind, name), revision))
    waiting = [(*key, revision) for key, revision in newest.items()]
    used = set(waiting)
    while waiting:
        for pointer, pin in _references(index[waiting.pop()]):
            key = (pin["record_type"], pin["id"], pin["revision"])
            if pointer != "/predecessor" and key in index and key not in used:
                used.add(key)
                waiting.append(key)
    return used


def resolver(contents) -> Callable[[tuple], bytes | None]:
    """A lookup of bytes by record key ``(type, id, revision)``; a mapping may also use the label ``type/id/rN``."""
    if contents is None:
        return lambda _key: None
    if callable(contents):
        return contents
    if isinstance(contents, Mapping):
        return lambda key: contents.get(key, contents.get(f"{key[0]}/{key[1]}/r{key[2]}"))
    raise TypeError("contents must be a Mapping, a callable, or None")
