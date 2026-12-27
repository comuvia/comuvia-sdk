"""A made-up sealed forecast record set for the verifier tests. Every name, digest, time and value is fictional.

The shape follows a published sealed record: a registration record (published or not) with a ``.sha256``
sidecar and an OpenTimestamps proof, beside which the stamping tool writes ``<file>.ots.sha256`` holding
the SHA-256 of the stamped file (not of the proof); an append-only ledger whose entries chain by
``previous_sha256`` from the record (a declaration, the first check, the back-test, the first variant,
then a check at a new ``implementation_id`` after a correction); a frozen copy of the ledger through the
``back_test_scored`` entry with its own proof; a corrections log chaining from the record; and output
files that the closing entries name by digest in their ``files`` block. Entries also carry members that
hold digests but name no output (``ran_on`` with a library path, data pins, implementation ids). The
``.ots`` bytes are synthetic proofs in the OpenTimestamps serialization, with pending and Bitcoin
attestation tags; no calendar or block chain is involved.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

RECORD = "harbor-tide-forecast-v1.0-stage-2.json"
LEDGER = RECORD + ".ledger.jsonl"
FROZEN = RECORD + ".ledger.scored.jsonl"
CORRECTIONS = RECORD + ".corrections.jsonl"
BACKTEST_SUMMARY = "outputs/stage2-backtest-20270301/summary.json"
BACKTEST_CASES = "outputs/stage2-backtest-20270301/cases.csv"  # named by digest, deliberately not published
VARIANT_SUMMARY = "outputs/stage2-variant-20270301/summary.json"
VARIANT_FITS = "outputs/stage2-variant-20270301/fits.json"  # named by digest, deliberately not published
LIBRARY = "libpython3.13.so"
LIBRARY_PATH = "/opt/example-python/lib/" + LIBRARY  # in the ran_on block: it holds a digest but is never an output
CALENDAR_RECEIPT = "2027-03-01T19:04:43Z"
RECORD_HEIGHTS = [100200]
FROZEN_HEIGHTS = [100267, 100271, 100278]
CALENDARS = ["https://calendar-a.example.org", "https://calendar-b.example.org"]
IMPLEMENTATION = "sha256:" + hashlib.sha256(b"fictional implementation, as sealed").hexdigest()
CORRECTED_IMPLEMENTATION = "sha256:" + hashlib.sha256(b"fictional implementation, after a correction").hexdigest()

MAGIC = b"\x00OpenTimestamps\x00\x00Proof\x00\xbf\x89\xe2\xe8\x84\xe8\x92\x94"
BITCOIN_TAG = bytes.fromhex("0588960d73d71901")
PENDING_TAG = bytes.fromhex("83dfe30d2ef90c8e")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def varuint(value: int) -> bytes:
    out = bytearray()
    while True:
        byte, value = value & 0x7F, value >> 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def varbytes(data: bytes) -> bytes:
    return varuint(len(data)) + data


def bitcoin_attestation(height: int) -> bytes:
    return b"\x00" + BITCOIN_TAG + varbytes(varuint(height))


def pending_attestation(uri: str) -> bytes:
    return b"\x00" + PENDING_TAG + varbytes(varbytes(uri.encode("utf-8")))


def make_proof(digest_hex: str, *, nonce: bytes, heights: list[int], calendars: list[str], salt: bytes = b"") -> tuple[bytes, list[str]]:
    """A synthetic proof: append ``nonce``, sha256, then one pending branch per calendar and one
    Bitcoin branch per height (prepend a per-height byte string, sha256, attest).

    Returns the bytes and, per height, the merkle root the branch commits to, in block-explorer display
    order (the 32-byte result reversed), computed here independently of the verifier.
    """
    digest = bytes.fromhex(digest_hex)
    inner = hashlib.sha256(digest + nonce).digest()
    body = b""
    for uri in calendars:
        body += b"\xff" + pending_attestation(uri)
    roots = []
    for index, height in enumerate(heights):
        prefix = salt + bytes([index]) * 4
        branch = b"\xf1" + varbytes(prefix) + b"\x08" + bitcoin_attestation(height)
        roots.append(hashlib.sha256(prefix + inner).digest()[::-1].hex())
        body += (b"\xff" if index < len(heights) - 1 else b"") + branch
    return MAGIC + varuint(1) + b"\x08" + digest + b"\xf0" + varbytes(nonce) + b"\x08" + body, roots


def line_bytes(entry: dict) -> bytes:
    return json.dumps(entry, separators=(", ", ": "), sort_keys=False).encode("utf-8")


def build(folder: Path, *, publish_record: bool = False, newline_convention: bool = False, break_at: int | None = None,
          frozen_lines: int = 5, kind_field: str = "kind", disorder: bool = False, unknown_kind: bool = False,
          later_check_at: str | None = CORRECTED_IMPLEMENTATION, primary_cases: str | None = None, receipt: bool = True,
          before_variant: tuple = (), after: tuple = ()) -> dict:
    """Write the set into ``folder`` and return what the tests expect of it.

    ``break_at`` gives entry n a wrong ``previous_sha256`` while later entries still chain from the bytes
    as written, so exactly one link breaks. ``newline_convention`` hashes each line with its newline.
    ``frozen_lines`` is how many ledger lines the frozen copy holds (5 is the ``back_test_scored`` entry).
    ``disorder`` dates the variant's opening entry before the back-test's closing entry. ``unknown_kind``
    gives entry 3 a kind outside the pre-registered vocabulary. ``later_check_at`` is the
    ``implementation_id`` of the check pair after the variant (entries 8 and 9; None omits the member).
    ``primary_cases`` replaces the variant's ``primary_cases_sha256``; ``receipt`` False drops the
    stated calendar receipt. ``before_variant`` and ``after`` are further entries (kind, timestamp and
    members), inserted after entry 5 or appended after entry 9.
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "outputs/stage2-backtest-20270301").mkdir(parents=True, exist_ok=True)
    (folder / "outputs/stage2-variant-20270301").mkdir(parents=True, exist_ok=True)

    record = {"registration": "harbor-tide-forecast", "version": "1.0", "stage": 2, "sealed_at": "2027-03-01T06:23:00Z",
              "model_text_sha256": sha256(b"fictional model text"), "note": "every value here is made up"}
    record_bytes = (json.dumps(record, indent=2) + "\n").encode("utf-8")
    record_hex = sha256(record_bytes)
    if publish_record:
        (folder / RECORD).write_bytes(record_bytes)
    write_sidecar(folder, RECORD, record_hex)

    backtest_summary = (json.dumps({"labels": {"headline_12m": "experimental"}, "skill_vs_b0": 0.029, "n_eff": 48.4}, indent=2) + "\n").encode("utf-8")
    variant_summary = (json.dumps({"variant": "no-pillars", "skill_vs_b0": 0.020, "pbo": 0.171}, indent=2) + "\n").encode("utf-8")
    cases_hex = sha256(b"fictional cases table, not published")
    fits_hex = sha256(b"fictional variant fits, not published")
    (folder / BACKTEST_SUMMARY).write_bytes(backtest_summary)
    (folder / VARIANT_SUMMARY).write_bytes(variant_summary)

    ran_on = {"implementation": "CPython", "python_version": "3.13.0", "executable": "/opt/example-python/bin/python3.13",
              "libraries": {LIBRARY: {"path": LIBRARY_PATH, "sha256": sha256(b"fictional library bytes")}}}
    pins = {"tide_gauge": sha256(b"fictional tide gauge table"), "harbor_panel": sha256(b"fictional harbor panel")}

    def entry(kind: str, at: str, implementation: str | None = IMPLEMENTATION, **fields) -> dict:
        body = {kind_field: kind, "timestamp": at, "previous_sha256": None}
        if implementation is not None:
            body["implementation_id"] = implementation
        body.update(fields)
        return body

    entries = [
        entry("variant_declared", "2027-03-01T06:40:00Z", variant={"id": "no-pillars", "decided_before": "back_test"},
              specification_sha256=sha256(b"fictional specification")),
        entry("check_started", "2027-03-01T08:23:00Z", ran_on=ran_on, data_snapshots=pins),
        entry("mystery_step" if unknown_kind else "check", "2027-03-01T08:24:00Z", ran_on=ran_on, data_snapshots=pins,
              counts={"cases": 120, "fallbacks": 7}),
        entry("back_test_started", "2027-03-01T16:25:00Z", ran_on=ran_on, origins="2000-01 to 2026-06"),
        entry("back_test_scored", "2027-03-01T16:31:00Z", ran_on=ran_on,
              files={BACKTEST_SUMMARY: sha256(backtest_summary), BACKTEST_CASES: cases_hex}, labels=["experimental"] * 12),
    ]
    for number, body in enumerate(entries, 1):
        body["sequence"] = number
    first = chain_lines(entries, record_hex, newline_convention, break_at)
    frozen_full_hex = sha256(b"".join(line + b"\n" for line in first[:5]))  # the frozen copy as stamped
    stated = {"file": FROZEN, "sha256": frozen_full_hex}
    if receipt:
        stated["calendar_submitted_at"] = CALENDAR_RECEIPT
    entries += [entry(e.pop("kind"), e.pop("timestamp"), e.pop("implementation_id", IMPLEMENTATION), **e) for e in map(dict, before_variant)]
    entries += [
        entry("variant_started", "2027-03-01T16:30:00Z" if disorder else "2027-03-01T19:08:50Z", ran_on=ran_on, frozen_copy=stated),
        entry("variant_scored", "2027-03-01T19:16:09Z", ran_on=ran_on,
              files=[{"path": VARIANT_SUMMARY, "sha256": sha256(variant_summary)}, {"path": VARIANT_FITS, "sha256": fits_hex}],
              primary_cases_sha256=primary_cases or cases_hex, skill_vs_b0=0.020),
        entry("check_started", "2027-03-02T09:30:00Z", implementation=later_check_at, ran_on=ran_on, data_snapshots=pins),
        entry("check", "2027-03-02T09:31:00Z", implementation=later_check_at, ran_on=ran_on, data_snapshots=pins,
              counts={"cases": 120, "fallbacks": 7}),
    ]
    entries += [entry(e.pop("kind"), e.pop("timestamp"), e.pop("implementation_id", IMPLEMENTATION), **e) for e in map(dict, after)]
    for number, body in enumerate(entries, 1):
        body["sequence"] = number
    lines = chain_lines(entries, record_hex, newline_convention, break_at)
    ledger = b"".join(line + b"\n" for line in lines)
    (folder / LEDGER).write_bytes(ledger)
    write_sidecar(folder, LEDGER, sha256(ledger))
    frozen = b"".join(line + b"\n" for line in lines[:frozen_lines])
    (folder / FROZEN).write_bytes(frozen)
    write_sidecar(folder, FROZEN, sha256(frozen))

    corrections = chain_lines([
        {"sequence": 1, "logged_at": "2027-03-02T09:00:00Z", "previous_sha256": None, "from_implementation_id": IMPLEMENTATION,
         "to_implementation_id": CORRECTED_IMPLEMENTATION, "reason": "a fictional correction; the back-test's path is unchanged"},
    ], record_hex, newline_convention, None)
    (folder / CORRECTIONS).write_bytes(b"".join(line + b"\n" for line in corrections))

    record_proof, record_roots = make_proof(record_hex, nonce=b"\x01\x02\x03\x04", heights=RECORD_HEIGHTS, calendars=CALENDARS, salt=b"r")
    (folder / (RECORD + ".ots")).write_bytes(record_proof)
    write_stamping_sidecar(folder, RECORD, record_hex)
    frozen_proof, frozen_roots = make_proof(frozen_full_hex, nonce=b"\x09\x08\x07\x06\x05", heights=FROZEN_HEIGHTS, calendars=CALENDARS[:1], salt=b"f")
    (folder / (FROZEN + ".ots")).write_bytes(frozen_proof)
    write_stamping_sidecar(folder, FROZEN, frozen_full_hex)

    return {
        "record_hex": record_hex, "record_bytes": record_bytes, "frozen_hex": sha256(frozen), "frozen_full_hex": frozen_full_hex,
        "ledger_lines": lines, "record_roots": record_roots, "frozen_roots": frozen_roots,
        "backtest_summary_hex": sha256(backtest_summary), "variant_summary_hex": sha256(variant_summary), "cases_hex": cases_hex,
        "fits_hex": fits_hex, "record_proof": record_proof, "frozen_proof": frozen_proof,
    }


def chain_lines(entries: list[dict], record_hex: str, newline_convention: bool, break_at: int | None) -> list[bytes]:
    lines: list[bytes] = []
    previous = record_hex
    for number, body in enumerate(entries, 1):
        body = dict(body)
        body["previous_sha256"] = sha256(b"deliberate break") if break_at == number else previous
        line = line_bytes(body)
        lines.append(line)
        previous = sha256(line + b"\n") if newline_convention else sha256(line)
    return lines


def write_sidecar(folder: Path, name: str, digest_hex: str) -> None:
    """``<name>.sha256``: the SHA-256 of ``<name>`` and its file name, as ``sha256sum`` writes it."""
    (folder / (name + ".sha256")).write_bytes(f"{digest_hex}  {Path(name).name}\n".encode("utf-8"))


def write_stamping_sidecar(folder: Path, name: str, digest_hex: str) -> None:
    """``<name>.ots.sha256``, as the stamping tool writes it: the stamped file's SHA-256, CRLF, no file name."""
    (folder / (name + ".ots.sha256")).write_bytes(f"{digest_hex}\r\n".encode("ascii"))
