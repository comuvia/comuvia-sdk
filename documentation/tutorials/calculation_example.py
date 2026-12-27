"""Calculations that can be re-run: an example, not part of the ``comuvia`` package.

A check (an ``assessment``) of a calculated statement carries its calculation in the extension
``org.example.calculation/v1``::

    {"operation": "difference",
     "inputs": [{"pin": <reference>, "fact": "fee"}, {"pin": <reference>, "json_pointer": "/fees/0/amount"}],
     "rounding": null,
     "result": "12.50",
     "result_fact": "fee_rise"}

- ``operation``: ``sum``, ``difference`` (first minus second), ``product``, ``count`` (of the
  inputs) or ``days_between`` (from the first date to the second).
- An input is a labelled fact of a pinned quote (``org.comuvia.claim-support/v1``), or a value in
  the bytes of a pinned JSON page. Every pin must also be in the check's ``evidence``: the SDK's
  own functions follow corrections through ``evidence``, not through other extensions.
- ``rounding``: ``null`` (exact), or ``{"places": 2, "mode": "half_up"}``, applied once, to the
  result. Modes: ``half_up`` (a half goes away from zero), ``half_even`` and ``down`` (towards zero).
- ``result_fact`` is the label under which the statement itself gives the result.
- Units: the inputs and the result of a ``sum`` or ``difference`` have the same unit where they
  state one, and ``days_between`` gives ``day``. The units of ``product`` and ``count`` are not checked.

``rerun`` reads the inputs again and compares. Arithmetic is exact ``Decimal``. A JSON number with
a fraction is refused, because it may not be the number that was written: use text. Run
``comuvia.verify_bundle`` first; it checks the records, the quotes and the facts. Standard library
and the public ``comuvia`` API only. No I/O.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Callable, Iterable, Mapping
from decimal import ROUND_DOWN, ROUND_HALF_EVEN, ROUND_HALF_UP, Context, Decimal, Inexact, InvalidOperation, localcontext

import comuvia
from comuvia.profiles import claim_support

NAMESPACE = "org.example.calculation/v1"
OPERATIONS = ("sum", "difference", "product", "count", "days_between")
MODES = {"half_up": ROUND_HALF_UP, "half_even": ROUND_HALF_EVEN, "down": ROUND_DOWN}
MAX_INPUTS = 1000
_MEMBERS = {"operation", "inputs", "rounding", "result", "result_fact"}
_DECIMAL = re.compile(r"-?(?:0|[1-9][0-9]{0,39})(?:\.[0-9]{1,40})?\Z")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
_INDEX = re.compile(r"(?:0|[1-9][0-9]{0,8})\Z")


class _Problem(Exception):
    """One reason why a calculation cannot be re-run."""


def fact(record: Mapping, label: str) -> dict:
    """An input: the labelled fact of a quote."""
    return {"pin": comuvia.reference_to(record), "fact": label}


def value_at(record: Mapping, json_pointer: str) -> dict:
    """An input: a value in the JSON bytes of a page."""
    return {"pin": comuvia.reference_to(record), "json_pointer": json_pointer}


def _shape(value, evidence: list) -> None:
    if not isinstance(value, Mapping) or set(value) != _MEMBERS:
        raise _Problem(f"a calculation has exactly the members {', '.join(sorted(_MEMBERS))}")
    if value["operation"] not in OPERATIONS:
        raise _Problem(f"operation is one of {', '.join(OPERATIONS)}")
    inputs, rounding = value["inputs"], value["rounding"]
    if not isinstance(inputs, list) or not 1 <= len(inputs) <= MAX_INPUTS:
        raise _Problem(f"inputs is a list of 1 to {MAX_INPUTS} items")
    if value["operation"] in ("difference", "days_between") and len(inputs) != 2:
        raise _Problem(f"{value['operation']} takes two inputs")
    for number, item in enumerate(inputs):
        if not isinstance(item, Mapping) or set(item) not in ({"pin", "fact"}, {"pin", "json_pointer"}):
            raise _Problem(f"input {number} has a pin, and a fact or a json_pointer")
        if not all(isinstance(item[name], str) for name in item.keys() - {"pin"}):
            raise _Problem(f"input {number}: a fact or a json_pointer is text")
        if item["pin"] not in evidence:
            raise _Problem(f"input {number} is not in the check's evidence")
        if item in inputs[:number]:
            raise _Problem(f"input {number} is given twice")
    if rounding is not None and not (
        isinstance(rounding, Mapping) and set(rounding) == {"places", "mode"}
        and type(rounding["places"]) is int and 0 <= rounding["places"] <= 40
        and isinstance(rounding["mode"], str) and rounding["mode"] in MODES
    ):
        raise _Problem(f"rounding is null, or places from 0 to 40 and a mode: {', '.join(MODES)}")
    if not isinstance(value["result"], str) or not _DECIMAL.match(value["result"]):
        raise _Problem("result is a decimal number as text")


def _fact_of(body: Mapping, label: str) -> Mapping | None:
    extension = body.get("extensions", {}).get(claim_support.NAMESPACE, {})
    return next((f for f in extension.get("facts", ()) if f["label"] == label), None)


def _walk(document, pointer: str):
    if pointer != "" and not pointer.startswith("/"):
        raise _Problem(f"{pointer!r} is not a JSON Pointer")
    for token in pointer.split("/")[1:]:
        token = token.replace("~1", "/").replace("~0", "~")
        if isinstance(document, Mapping) and token in document:
            document = document[token]
        elif isinstance(document, list) and _INDEX.match(token) and int(token) < len(document):
            document = document[int(token)]
        else:
            raise _Problem(f"nothing at {pointer!r}")
    return document


def _read(item: Mapping, records: Mapping[tuple, Mapping], contents: Callable) -> tuple[str, str | None]:
    """The value an input names, as text, and its unit when it has one."""
    pin = item["pin"]
    key = (pin["record_type"], pin["id"], pin["revision"])
    body = records.get(key)
    if body is None or comuvia.record_digest(body) != pin["digest"]:
        raise _Problem(f"{pin['id']} r{pin['revision']} is not among the records")
    if "fact" in item:
        found = _fact_of(body, item["fact"])
        if found is None:
            raise _Problem(f"{pin['id']} has no fact {item['fact']!r}")
        return found["value"], found.get("unit")
    data = contents(key)
    if data is None or comuvia.content_digest(data) != body.get("content", {}).get("digest"):
        raise _Problem(f"the bytes of {pin['id']} r{pin['revision']} are missing or are other bytes")
    try:
        value = _walk(comuvia.parse_json(data), item["json_pointer"])
    except comuvia.RefusalError as error:
        raise _Problem(f"{pin['id']} is not JSON") from error
    if type(value) is int:
        return str(value), None
    if not isinstance(value, str):
        raise _Problem(f"{item['json_pointer']!r} is neither text nor a whole number")
    return value, None


def _number(text: str) -> Decimal:
    if not _DECIMAL.match(text):
        raise _Problem(f"{text!r} is not a decimal number")
    return Decimal(text)


def _day(text: str) -> dt.date:
    try:
        if _DATE.match(text):
            return dt.date.fromisoformat(text)
    except ValueError:
        pass
    raise _Problem(f"{text!r} is not a full date")


def _calculate(operation: str, values: list[str], rounding: Mapping | None) -> Decimal:
    if operation == "count":
        result = Decimal(len(values))
    elif operation == "days_between":
        first, second = map(_day, values)
        result = Decimal((second - first).days)
    else:
        numbers = [_number(v) for v in values]
        digits = sum(map(len, values)) + 50  # enough for an exact result and 40 places
        with localcontext(Context(prec=digits, traps=[InvalidOperation, Inexact])):
            result = numbers[0]
            for number in numbers[1:]:
                if operation == "sum":
                    result += number
                elif operation == "difference":
                    result -= number
                else:
                    result *= number
    if rounding is not None:
        wide = Context(prec=len(result.as_tuple().digits) + 50)
        result = result.quantize(Decimal(1).scaleb(-rounding["places"]), rounding=MODES[rounding["mode"]], context=wide)
    return result


def rerun(records: Iterable[Mapping], check: Mapping, contents: Mapping | Callable | None = None) -> dict:
    """Do the calculation of ``check`` again from its pinned inputs.

    ``contents`` gives the bytes of a page by ``(record_type, id, revision)``. The ``state`` is
    ``match``, ``mismatch`` (the value differs from the stated result, or the statement's own
    fact gives another value or unit) or ``unavailable`` (it could not be calculated). ``reasons`` says why.
    """
    value = check.get("extensions", {}).get(NAMESPACE)
    index = {(b["record_type"], b["id"], b["revision"]): b for b in records}
    find = contents if callable(contents) else (contents or {}).get
    report = {"check": check["id"], "state": "unavailable", "value": None, "stated": None, "reasons": []}
    try:
        _shape(value, check["evidence"])
        report["stated"] = value["result"]
        read = [_read(item, index, find) for item in value["inputs"]]
        units = {unit for _, unit in read if unit is not None}
        if value["operation"] in ("sum", "difference") and len(units) > 1:
            raise _Problem(f"different units: {', '.join(sorted(units))}")
        result = _calculate(value["operation"], [text for text, _ in read], value["rounding"])
        said, unit = _read({"pin": check["assertion"], "fact": value["result_fact"]}, index, find)
        said = _number(said)
    except _Problem as problem:
        report["reasons"].append(str(problem))
        return report
    report["value"] = format(result, "f")
    if result != Decimal(value["result"]):
        report["reasons"].append(f"the result is {report['value']}, not {value['result']}")
    if result != said:
        report["reasons"].append(f"the statement says {said}, not {report['value']}")
    expected = {"days_between": {"day"}, "sum": units, "difference": units}.get(value["operation"])
    if expected and unit is not None and unit not in expected:
        report["reasons"].append(f"the statement's unit is {unit}, not {min(expected)}")
    report["state"] = "mismatch" if report["reasons"] else "match"
    return report
