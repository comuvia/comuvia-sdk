"""Offline verification of a published sealed forecast record set.

    python -m foreglass.verify <folder> [--record-digest HEX] [--stated-stamp-time RFC3339] [options]

The folder holds what a publisher released beside a sealed forecast record: ``.sha256``
sidecars, an append-only ledger (``<record>.ledger.jsonl``), a frozen copy of that ledger
(``<record>.ledger.scored.jsonl``), a corrections log (``<record>.corrections.jsonl``),
OpenTimestamps proofs (``<file>.ots``) and, optionally, the output files the ledger names by
digest. The sealed record file itself may be absent: then its digest comes from its ``.sha256`` or
``.ots.sha256`` sidecar or from ``--record-digest``, and every check runs against what *is* published.

Checks, each reported on one line and as one ``comuvia`` ``assessment`` record:

1. **sidecar**: a ``<file>.sha256`` holds the SHA-256 of ``<file>``'s bytes. A ``<file>.ots.sha256``
   is the stamping tool's sidecar and holds the SHA-256 of the stamped ``<file>``, not of the
   proof's bytes: it must equal that digest (for a withheld sealed record, the record digest its
   other sources declare) and the digest the proof ``<file>.ots`` commits to. The report line
   states the convention it applied.
2. **chain**: the first ledger entry's ``previous_sha256`` equals the declared record digest and
   every later entry's equals the SHA-256 of the previous line's bytes; the corrections log
   chains the same way from the record. Any break is named by line.
3. **frozen_copy**: ``<record>.ledger.scored.jsonl`` is a byte prefix of the ledger through the
   ``back_test_scored`` entry and no further.
4. **proof_digest** and **proof_attestations**: each ``.ots`` commits to the SHA-256 of its target.
   The header (magic, digest type, digest) and the attestations (tags; Bitcoin block heights;
   calendar URIs) are read from the bytes. Attestations are **never verified against Bitcoin**:
   the report prints the two commands a reader runs to do so.
5. **named_output**: the closing entries (``back_test_scored``, the variant's closing entry, and
   ``agreement``) name output files by digest in their ``files`` block; where those files are
   present, their SHA-256 must match, and absent ones are listed as unverified. A closing entry's
   ``primary_cases_sha256`` must be a file that the back-test's closing entry names. Nothing else
   is read as an output: not the ``ran_on`` block (interpreter and library paths), pins or
   implementation ids.
6. **order**: the pre-registered grammar: declarations, the first check, the single back-test
   (opened, then ``back_test_scored``), the single first variant (opened, then closed), then later
   entries (including at most one ``agreement_started`` / ``agreement`` pair, with no entry
   interleaved while it is open). A check pair may recur after the variant at an
   ``implementation_id`` other than the back-test's (the pre-registration allows one logged check
   per implementation); timestamps are non-decreasing. And **stated_order**: that the frozen copy's
   proof preceded the variant's opening entry rests on the calendars' receipt as the record states
   it (a member whose name contains ``stamp``, ``calendar`` or ``submitted``, never an entry's own
   timestamp member, or ``--stated-stamp-time``), which bytes alone cannot prove, so it is reported
   as *stated by the record*.

For the public Verification Explorer ledger, ``compute_held_commitment_v2`` and
``verify_held_commitment_v2`` also recompute a released lane's salted recipe-v2 commitment
(``comuvia.held-lane-commitment/v2``) offline from its published ``seal_reveal``.

No network, no signatures, no judgement about the forecast's quality: integrity and order only.
The outputs, written beside the inputs, are ``foreglass-verify.records.jsonl`` (``comuvia/0.1``
``resource_snapshot``, ``source_assertion`` and ``assessment`` records, one per line, canonical
bytes) and ``foreglass-verify.report.txt`` (one line per check and a verdict). Nothing else is
written, and no input is modified.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import comuvia

from . import __version__
from .catalog import CRITERIA_LIMIT

RECORDS_NAME = "foreglass-verify.records.jsonl"
REPORT_NAME = "foreglass-verify.report.txt"
RUBRIC = {"id": "foreglass-sealed-record-verify", "version": "1"}
EXTENSION = "ai.foreglass.verify/v1"
DEFAULT_RECORDED_BY = f"verifier:foreglass.verify/{__version__}"

PREVIOUS_FIELD = "previous_sha256"
DEFAULT_KIND_FIELD = "kind"
CLOSING_KIND = "back_test_scored"
AGREEMENT_OPENING_KIND = "agreement_started"
AGREEMENT_CLOSING_KIND = "agreement"
AGREEMENT_KINDS = (AGREEMENT_OPENING_KIND, AGREEMENT_CLOSING_KIND)
IMPLEMENTATION_FIELD = "implementation_id"
FILES_FIELD = "files"
PRIMARY_CASES_FIELD = "primary_cases_sha256"
# A kind that opens a run (its closing entry carries the results) contains one of these.
OPENING_MARKERS = ("start", "open", "began", "begin")
# Timestamp members tried, in order, when no --time-field is given.
TIME_FIELDS = ("at", "recorded_at", "timestamp", "time", "started_at", "finished_at", "completed_at",
               "scored_at", "sealed_at", "when")
# The pre-registered order. A kind is classified by exact agreement kinds or the first family whose marker it contains.
STAGES = (
    ("declaration", ("declar",)),
    ("check", ("check",)),
    ("back_test", ("back_test", "backtest", "back-test")),
    ("variant", ("variant",)),
    ("later", ("issue", "judg", "resol", "correct", "live", "outcome")),
)
LOCATOR_KEYS = ("path", "file", "filename", "name", "output")
DIGEST_KEYS = ("sha256", "digest", "raw_sha256", "content_sha256")
STAMP_KEY_MARKERS = ("stamp", "calendar", "submitted")

VERDICTS = ("supported", "contradicted", "insufficient_evidence", "not_checkable")
LABELS = {"supported": "PASS", "contradicted": "FAIL", "insufficient_evidence": "SKIP", "not_checkable": "INFO"}

_HEX64 = re.compile(r"(?:sha256:)?([0-9a-fA-F]{64})\Z")
_SIDECAR = re.compile(r"\s*(?:sha256:)?([0-9a-fA-F]{64})(?:\s+\*?(\S.*?))?\s*\Z")
_TIMESTAMP = re.compile(r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(\.\d{1,9})?(Z|[+-]\d{2}:\d{2})\Z")
_LOCATOR = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:(?!//[^/]*@)[!-~]+\Z")
_ID_CHARS = re.compile(r"[^A-Za-z0-9._:-]")
_MEDIA_TYPES = {".jsonl": "application/x-ndjson", ".json": "application/json", ".sha256": "text/plain",
                ".ots": "application/octet-stream", ".txt": "text/plain", ".md": "text/markdown", ".csv": "text/csv"}

# ------------------------------------------------------------------ OpenTimestamps proofs

OTS_MAGIC = b"\x00OpenTimestamps\x00\x00Proof\x00\xbf\x89\xe2\xe8\x84\xe8\x92\x94"
OTS_VERSION = 1
# Op tags of the serialization: unary ops carry no argument; append and prepend carry one.
_CRYPT_OPS = {0x02: ("sha1", 20), 0x03: ("ripemd160", 20), 0x08: ("sha256", 32), 0x67: ("keccak256", 32)}
_BINARY_OPS = {0xF0: "append", 0xF1: "prepend"}
_UNARY_OPS = {0xF2: "reverse", 0xF3: "hexlify"}
ATTESTATION_TAGS = {
    bytes.fromhex("0588960d73d71901"): "bitcoin",
    bytes.fromhex("83dfe30d2ef90c8e"): "pending",
    bytes.fromhex("06869a0d73d71b45"): "litecoin",
    bytes.fromhex("30fe8087b5c7ead7"): "ethereum",
}
_MAX_MESSAGE = 4096
_MAX_PAYLOAD = 8192
_MAX_URI = 1000
_MAX_DEPTH = 256
_MAX_ATTESTATIONS = 1024


class ProofError(ValueError):
    """The bytes are not a well-formed OpenTimestamps detached proof."""


@dataclass(frozen=True)
class Attestation:
    kind: str                 # bitcoin | litecoin | ethereum | pending | unknown
    tag: str                  # the 8-byte tag, hex
    height: int | None        # block height for block-header attestations
    uri: str | None           # the calendar URI of a pending attestation
    payload: str              # the raw payload, hex (unknown tags)
    result: bytes | None      # the message at the attestation (None if an op was not computable)

    def describe(self) -> str:
        if self.kind in ("bitcoin", "litecoin", "ethereum"):
            text = f"{self.kind} block {self.height}"
            if self.result is not None and len(self.result) == 32:
                text += f" (merkle root {self.result[::-1].hex()}, in the byte order block explorers display)"
            elif self.result is None:
                text += " (commitment not computed: an operation is unavailable here)"
            else:
                text += f" (commitment is {len(self.result)} bytes, not a 32-byte merkle root)"
            return text
        if self.kind == "pending":
            return f"pending at calendar {self.uri}"
        return f"unknown attestation tag {self.tag} ({len(self.payload) // 2} payload bytes)"


@dataclass(frozen=True)
class Proof:
    digest_type: str          # sha256 | sha1 | ripemd160 | keccak256
    digest: str               # hex, the digest the proof commits to
    attestations: tuple[Attestation, ...]
    operations: int


class _Reader:
    def __init__(self, data: bytes):
        self.data, self.pos = bytes(data), 0

    def take(self, n: int) -> bytes:
        if self.pos + n > len(self.data):
            raise ProofError("truncated")
        chunk = self.data[self.pos:self.pos + n]
        self.pos += n
        return chunk

    def byte(self) -> int:
        return self.take(1)[0]

    def varuint(self) -> int:
        value, shift = 0, 0
        for _ in range(10):
            b = self.byte()
            value |= (b & 0x7F) << shift
            if not b & 0x80:
                return value
            shift += 7
        raise ProofError("varuint longer than 10 bytes")

    def varbytes(self, limit: int) -> bytes:
        length = self.varuint()
        if length > limit:
            raise ProofError(f"length {length} exceeds {limit}")
        return self.take(length)

    @property
    def done(self) -> bool:
        return self.pos == len(self.data)


def _digest_function(name: str):
    if name in ("sha1", "sha256"):
        return lambda data: hashlib.new(name, data).digest()
    if name == "ripemd160":
        try:
            hashlib.new("ripemd160", b"")
        except ValueError:
            return None
        return lambda data: hashlib.new("ripemd160", data).digest()
    return None  # keccak256 is not in hashlib


def _apply(tag: int, reader: _Reader, message: bytes | None) -> bytes | None:
    """Read an op's argument (if any) and apply it to ``message``; None once an op is unavailable."""
    if tag in _BINARY_OPS:
        argument = reader.varbytes(_MAX_MESSAGE)
        if message is None:
            return None
        result = message + argument if _BINARY_OPS[tag] == "append" else argument + message
    elif tag in _UNARY_OPS:
        if message is None:
            return None
        if _UNARY_OPS[tag] == "reverse":
            if not message:
                raise ProofError("reverse of an empty message")
            result = message[::-1]
        else:
            result = message.hex().encode("ascii")
    elif tag in _CRYPT_OPS:
        if message is None:
            return None
        function = _digest_function(_CRYPT_OPS[tag][0])
        return None if function is None else function(message)
    else:
        raise ProofError(f"unknown op tag 0x{tag:02x}")
    if len(result) > _MAX_MESSAGE:
        raise ProofError("message longer than 4096 bytes")
    return result


def _attestation(reader: _Reader, message: bytes | None) -> Attestation:
    tag = reader.take(8)
    payload = reader.varbytes(_MAX_PAYLOAD)
    kind = ATTESTATION_TAGS.get(tag, "unknown")
    height = uri = None
    if kind in ("bitcoin", "litecoin", "ethereum"):
        inner = _Reader(payload)
        height = inner.varuint()
        if not inner.done:
            raise ProofError(f"{kind} attestation payload has trailing bytes")
    elif kind == "pending":
        inner = _Reader(payload)
        raw = inner.varbytes(_MAX_URI)
        if not inner.done:
            raise ProofError("pending attestation payload has trailing bytes")
        try:
            uri = raw.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ProofError("pending attestation URI is not UTF-8") from error
    return Attestation(kind, tag.hex(), height, uri, payload.hex(), message)


def _timestamp(reader: _Reader, message: bytes | None, out: list, counter: list, depth: int) -> None:
    if depth > _MAX_DEPTH:
        raise ProofError(f"nesting deeper than {_MAX_DEPTH}")

    def tag_or_attestation(tag: int) -> None:
        if tag == 0x00:
            if len(out) >= _MAX_ATTESTATIONS:
                raise ProofError(f"more than {_MAX_ATTESTATIONS} attestations")
            out.append(_attestation(reader, message))
            return
        counter[0] += 1
        _timestamp(reader, _apply(tag, reader, message), out, counter, depth + 1)

    tag = reader.byte()
    while tag == 0xFF:
        tag_or_attestation(reader.byte())
        tag = reader.byte()
    tag_or_attestation(tag)


def parse_proof(data: bytes) -> Proof:
    """Parse an OpenTimestamps detached proof: header, digest, operations and attestations.

    Every operation is applied to the digest, so each attestation carries the message it
    commits to (for a Bitcoin attestation, the block's merkle root). Nothing is verified
    against any block chain or calendar. ``ProofError`` names any malformation.
    """
    reader = _Reader(data)
    if reader.take(len(OTS_MAGIC)) != OTS_MAGIC:
        raise ProofError("magic bytes are not an OpenTimestamps proof header")
    version = reader.varuint()
    if version != OTS_VERSION:
        raise ProofError(f"unsupported proof version {version}")
    tag = reader.byte()
    if tag not in _CRYPT_OPS:
        raise ProofError(f"unknown digest type 0x{tag:02x}")
    name, length = _CRYPT_OPS[tag]
    digest = reader.take(length)
    attestations: list[Attestation] = []
    counter = [0]
    _timestamp(reader, digest, attestations, counter, 0)
    if not reader.done:
        raise ProofError(f"{len(reader.data) - reader.pos} trailing bytes after the proof")
    return Proof(name, digest.hex(), tuple(attestations), counter[0])


# ------------------------------------------------------------------ small helpers


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _hex(value) -> str | None:
    match = _HEX64.match(value.strip()) if isinstance(value, str) else None
    return match.group(1).lower() if match else None


def _instant(text) -> tuple[int, str] | None:
    """(UTC seconds, 9-digit fraction) of an RFC 3339 timestamp, or None."""
    match = _TIMESTAMP.match(text) if isinstance(text, str) else None
    if match is None:
        return None
    year, month, day, hour, minute, second = (int(match.group(i)) for i in range(1, 7))
    offset = match.group(8)
    try:
        moment = _dt.datetime(year, month, day, hour, minute, second, tzinfo=_dt.timezone.utc)
    except ValueError:
        return None
    if offset != "Z":
        sign = 1 if offset[0] == "+" else -1
        moment -= sign * _dt.timedelta(hours=int(offset[1:3]), minutes=int(offset[4:6]))
    return int(moment.timestamp()), (match.group(7) or ".")[1:].ljust(9, "0")


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _identifier(prefix: str, text: str) -> str:
    ident = f"{prefix}-{_ID_CHARS.sub('-', text)}"
    return ident if len(ident) <= 200 else f"{prefix}-{_sha256(text.encode('utf-8'))}"


def _media_type(name: str) -> str:
    return _MEDIA_TYPES.get(Path(name).suffix.lower(), "application/octet-stream")


def _short(digest: str | None) -> str:
    return f"{digest[:8]}..." if digest else "none"


def _stated_times(value, found: list, where: str = "", skip: frozenset = frozenset()) -> None:
    """Every RFC 3339 value under a member whose name suggests a calendar receipt (stamp, calendar, submitted).

    ``skip`` names an entry's own time members (``timestamp`` among them): at the top level they are
    the entry's time, never a calendar receipt.
    """
    if isinstance(value, Mapping):
        for key, item in value.items():
            pointer = f"{where}/{key}"
            if not where and key in skip:
                continue
            if isinstance(key, str) and any(marker in key.lower() for marker in STAMP_KEY_MARKERS) and _instant(item):
                found.append((item, pointer))
            else:
                _stated_times(item, found, pointer)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _stated_times(item, found, f"{where}/{index}")


def _stage(kind) -> str | None:
    if not isinstance(kind, str):
        return None
    if kind in AGREEMENT_KINDS:
        return "later"
    lowered = kind.lower()
    for stage, markers in STAGES:
        if any(marker in lowered for marker in markers):
            return stage
    return None


def _opening(kind) -> bool:
    return isinstance(kind, str) and any(marker in kind.lower() for marker in OPENING_MARKERS)


def _short_id(text: str | None) -> str:
    if not text:
        return "none"
    body = text.split(":", 1)[1] if text.startswith("sha256:") else text
    return f"{body[:8]}..." if len(body) > 11 else body


def _normalize(locator: str) -> str:
    normalized = locator.replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized


def _file_digests(value, found: list, name: str | None = None) -> None:
    """Every (file name, digest) a ``files`` block names, in order: ``{name: digest}``,
    ``{name: {"sha256": digest}}`` or ``[{"path": name, "sha256": digest}]``, at any depth."""
    if isinstance(value, Mapping):
        locator = next((value[k] for k in LOCATOR_KEYS if isinstance(value.get(k), str) and value[k].strip()), name)
        digest = next((_hex(value[k]) for k in DIGEST_KEYS if _hex(value.get(k))), None)
        if locator and digest:
            found.append((locator, digest))
            return
        for key, item in value.items():
            if _hex(item):
                found.append((key, _hex(item)))
            else:
                _file_digests(item, found, key)
    elif isinstance(value, list):
        for item in value:
            _file_digests(item, found)


def _sidecar_label(rel: str) -> str:
    return f"the stamping tool's sidecar {rel}" if rel.endswith(".ots.sha256") else f"the sidecar {rel}"


# ------------------------------------------------------------------ results


@dataclass(frozen=True)
class Check:
    """One check: a claim quoted or paraphrased from a published file, and the verdict on it."""

    code: str                       # sidecar | chain | frozen_copy | proof_digest | ... | overall
    subject: str                    # the file, and the line where one applies
    verdict: str                    # supported | contradicted | insufficient_evidence | not_checkable
    label: str                      # PASS | FAIL | SKIP | UNVERIFIED | STATED | INFO
    detail: str
    resource: str                   # relative path of the file the claim comes from
    claim: str                      # quote.exact
    position: tuple[int, int] | None  # code-point offsets of a verbatim claim, if located
    evidence: tuple[str, ...]       # relative paths of the files the verdict rests on
    data: dict                      # structured detail, stored under the extension
    required: bool = True           # counts towards the overall verdict


@dataclass(frozen=True)
class SealedRecordVerification:
    folder: str
    files: tuple[str, ...]
    checks: tuple[Check, ...]
    verdict: str                    # the overall verdict: supported | contradicted | insufficient_evidence
    records: tuple[dict, ...]       # comuvia/0.1 records: snapshots, assertions and assessments
    report: str
    recorded_at: str

    @property
    def ok(self) -> bool:
        return self.verdict == "supported"


# ------------------------------------------------------------------ the verifier


class _Verifier:
    def __init__(self, folder: Path, *, record_digest, stated_stamp_time, kind_field, time_field,
                 recorded_by, recorded_at, data_origin, base_url):
        self.folder = folder
        self.files = self._scan(folder)
        self.texts: dict[str, str | None] = {}
        self.split: dict[str, list[bytes]] = {}
        self.cli_digest = _hex(record_digest) if record_digest else None
        if record_digest and not self.cli_digest:
            raise ValueError("--record-digest must be 64 hex digits (an optional sha256: prefix is allowed)")
        self.stated_stamp_time = stated_stamp_time
        self.kind_field = kind_field
        self.time_field = time_field
        self.recorded_by = recorded_by
        self.recorded_at = recorded_at
        self.data_origin = data_origin
        self.base_url = base_url
        self.checks: list[Check] = []
        self.notes: list[str] = []
        # stem -> {label: (digest, evidence files)}: where each sealed record's declared digest came from
        self.digest_sources: dict[str, dict[str, tuple[str, tuple[str, ...]]]] = {}

    @staticmethod
    def _scan(folder: Path) -> dict[str, bytes]:
        files = {}
        for path in sorted(folder.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(folder).as_posix()
            if rel in (RECORDS_NAME, REPORT_NAME) or any(part.startswith(".") for part in rel.split("/")):
                continue
            files[rel] = path.read_bytes()
        return files

    def text(self, rel: str) -> str | None:
        if rel not in self.texts:
            try:
                self.texts[rel] = self.files[rel].decode("utf-8")
            except UnicodeDecodeError:
                self.texts[rel] = None
        return self.texts[rel]

    def add(self, code, subject, verdict, detail, *, resource, claim, position=None, evidence=(), data=None,
            required=True, label=None) -> Check:
        check = Check(code, subject, verdict, label or LABELS[verdict], detail, resource, claim, position,
                      tuple(dict.fromkeys((resource, *evidence))), dict(data or {}), required)
        self.checks.append(check)
        return check

    # -------------------------------------------------------------- roles

    def run(self) -> None:
        ledgers = sorted(rel for rel in self.files if rel.endswith(".ledger.jsonl"))
        stems = [rel[: -len(".ledger.jsonl")] for rel in ledgers]
        sidecars = sorted(rel for rel in self.files if rel.endswith(".sha256"))
        proofs = sorted(rel for rel in self.files if rel.endswith(".ots"))
        if not ledgers and not sidecars and not proofs:
            raise ValueError("nothing to verify: no *.ledger.jsonl, *.sha256 or *.ots file in the folder")
        if self.cli_digest and len(stems) > 1:
            self.notes.append("--record-digest was ignored: the folder holds more than one ledger; use the records' sidecars")
            self.cli_digest = None

        declared = {stem: self.record_digest(stem) for stem in stems}
        if not stems and self.cli_digest:
            declared[None] = self.cli_digest
        for rel in sidecars:
            self.sidecar(rel, stems)
        for stem in stems:
            entries = self.chain(f"{stem}.ledger.jsonl", declared[stem])
            corrections = f"{stem}.corrections.jsonl"
            if corrections in self.files:
                self.chain(corrections, declared[stem])
            frozen = f"{stem}.ledger.scored.jsonl"
            closing = self.frozen_copy(f"{stem}.ledger.jsonl", frozen, entries) if frozen in self.files else None
            self.named_outputs(f"{stem}.ledger.jsonl", entries)
            self.order(f"{stem}.ledger.jsonl", entries)
            if frozen in self.files and f"{frozen}.ots" in self.files:
                self.stated_order(f"{stem}.ledger.jsonl", entries, closing, f"{frozen}.ots")
        for rel in proofs:
            self.proof(rel, declared)

    # -------------------------------------------------------------- 0. the declared record digest

    def record_digest(self, stem: str) -> str | None:
        """The sealed record's digest: computed from its bytes if present, else declared by its sidecars or the command line."""
        sources: dict[str, tuple[str, tuple[str, ...]]] = {}  # label -> (digest, evidence files)
        if stem in self.files:
            sources["the record file's bytes"] = (_sha256(self.files[stem]), (stem,))
        for rel in (f"{stem}.sha256", f"{stem}.ots.sha256"):
            parsed = self.parse_sidecar(rel) if rel in self.files else None
            if parsed:
                sources[_sidecar_label(rel)] = (parsed[0], (rel,))
        if self.cli_digest:
            sources["--record-digest"] = (self.cli_digest, ())
        self.digest_sources[stem] = sources
        resource = f"{stem}.ledger.jsonl"
        evidence = tuple(rel for _, files in sources.values() for rel in files)
        if not sources:
            self.add("record_digest", stem, "insufficient_evidence",
                     "no record digest: the record file is absent, it has no .sha256 or .ots.sha256 sidecar, and --record-digest was not given",
                     resource=resource, claim=f"the ledger {resource} chains from the sealed record {stem}")
            return None
        values = {digest for digest, _ in sources.values()}
        if len(values) > 1:
            self.add("record_digest", stem, "contradicted",
                     "the declared record digests disagree: " + "; ".join(f"{k} {_short(v)}" for k, (v, _) in sources.items()),
                     resource=resource, claim=f"the sealed record {stem} has one digest", evidence=evidence,
                     data={"sources": {k: v for k, (v, _) in sources.items()}})
            return None
        digest = values.pop()
        published = "the record file is present" if stem in self.files else "the record file is not published"
        self.add("record_digest", stem, "supported",
                 f"record digest {digest} from {' and '.join(sources)} ({published})",
                 resource=resource, claim=digest, evidence=evidence, data={"digest": digest, "sources": sorted(sources)})
        return digest

    # -------------------------------------------------------------- 1. sidecars

    def parse_sidecar(self, rel: str) -> tuple[str, str | None, str] | None:
        """(digest in lowercase hex, the file name it carries or None, the digest as written), or None."""
        text = self.text(rel)
        if text is None:
            return None
        lines = [line for line in text.splitlines() if line.strip()]
        match = _SIDECAR.match(lines[0]) if len(lines) == 1 else None
        return (match.group(1).lower(), match.group(2), match.group(1)) if match else None

    def sidecar(self, rel: str, stems: list[str]) -> None:
        """A ``<file>.sha256`` holds sha256(<file>); a ``<file>.ots.sha256`` holds the SHA-256 of the stamped <file>."""
        stamping = rel.endswith(".ots.sha256")
        target = rel[: -len(".ots.sha256")] if stamping else rel[: -len(".sha256")]
        proof_rel = f"{target}.ots" if stamping else None
        parsed = self.parse_sidecar(rel)
        if parsed is None:
            self.add("sidecar", rel, "contradicted", "not a SHA-256 sidecar: expected one line, 64 hex digits and an optional file name",
                     resource=rel, claim=self.text(rel) or rel)
            return
        value, named, written = parsed
        position = self.locate(rel, written, 0)
        if named and Path(named).name not in {Path(target).name, Path(proof_rel or target).name}:
            self.add("sidecar", rel, "contradicted", f"the sidecar names {named!r}, not {Path(target).name!r}",
                     resource=rel, claim=written, position=position, data={"declared": value, "names": named})
            return
        convention = (f"; the .ots.sha256 convention: the SHA-256 of the stamped file {Path(target).name}, not of the proof's bytes"
                      if stamping else "")
        comparisons: list = []  # (what the value must equal, that digest, evidence files)
        notes: list = []
        if target in self.files:
            comparisons.append((f"sha256({target})", _sha256(self.files[target]), (target,)))
        elif target in stems:
            notes.append(f"{target} is not published")
            others = {label: source for label, source in self.digest_sources.get(target, {}).items() if label != _sidecar_label(rel)}
            for label, (digest, files) in others.items():
                comparisons.append((f"the record digest from {label}", digest, files))
            if not others:
                notes.append("this sidecar is the record digest's only source")
        else:
            notes.append(f"{target} is not present")
        if stamping and proof_rel in self.files:
            try:
                comparisons.append((f"the digest {proof_rel} commits to", parse_proof(self.files[proof_rel]).digest, (proof_rel,)))
            except ProofError:
                notes.append(f"{proof_rel} is not a well-formed proof (see its own line)")
        evidence = tuple(dict.fromkeys(f for _, _, files in comparisons for f in files))
        data = {"declared": value, "target": target, "target_present": target in self.files,
                "convention": "stamped_file" if stamping else "file", "compared_with": [label for label, _, _ in comparisons]}
        if target in self.files:
            data["actual"] = comparisons[0][1]
        noted = f" ({'; '.join(notes)})" if notes else ""
        if not comparisons:
            if target in stems:
                self.add("sidecar", rel, "supported",
                         f"declares the record digest {value}{noted}; the chain's first link and the record's proof are compared with it{convention}",
                         resource=rel, claim=written, position=position, data=data)
            else:
                self.add("sidecar", rel, "insufficient_evidence", f"declares {value}{noted}: nothing to compare it with{convention}",
                         resource=rel, claim=written, position=position, required=False, data=data)
            return
        mismatches = [(label, digest) for label, digest, _ in comparisons if digest != value]
        if mismatches:
            detail = f"declares {value}, but " + " and ".join(f"{label} is {digest}" for label, digest in mismatches)
            self.add("sidecar", rel, "contradicted", detail + noted + convention,
                     resource=rel, claim=written, position=position, evidence=evidence, data=data)
        else:
            detail = f"{value} = " + " = ".join(label for label, _, _ in comparisons)
            self.add("sidecar", rel, "supported", detail + noted + convention,
                     resource=rel, claim=written, position=position, evidence=evidence, data=data)

    # -------------------------------------------------------------- 2. the chain

    def lines(self, rel: str) -> list[bytes]:
        if rel not in self.split:
            raw = self.files[rel].split(b"\n")
            if raw and raw[-1] == b"":
                raw.pop()
            elif raw:
                self.notes.append(f"{rel}: the last line has no terminating newline")
            self.split[rel] = raw
        return self.split[rel]

    def line_start(self, rel: str, index: int) -> int | None:
        """Code-point offset of line ``index`` (0-based) in the decoded text, or None."""
        text = self.text(rel)
        if text is None:
            return None
        return sum(len(line) + 1 for line in text.split("\n")[:index])

    def locate(self, rel: str, exact: str, start: int, pattern: str | None = None) -> tuple[int, int] | None:
        """Position of ``exact`` in the decoded text at or after code point ``start`` (``pattern`` narrows the search)."""
        text = self.text(rel)
        if text is None or not exact:
            return None
        if pattern:
            match = re.compile(pattern).search(text, start)
            return (match.start(1), match.end(1)) if match and match.group(1) == exact else None
        found = text.find(exact, start)
        return (found, found + len(exact)) if found >= 0 else None

    def chain(self, rel: str, record_digest: str | None) -> list[dict]:
        """Check every link; return the parsed entries (None where a line did not parse)."""
        entries: list = []
        raw = self.lines(rel)
        if not raw:
            self.add("chain", rel, "contradicted", "the file is empty", resource=rel, claim=rel)
            return entries
        for index, line in enumerate(raw):
            number = index + 1
            subject = f"{rel} line {number}"
            start = self.line_start(rel, index)
            try:
                entry = comuvia.parse_json(line)
            except comuvia.RefusalError as error:
                entry = None
                self.add("ledger_entry", subject, "contradicted", f"the line is not strict JSON: {error}", resource=rel, claim=line.decode("utf-8", "replace") or "(empty line)")
            if not isinstance(entry, dict):
                if entry is not None:
                    self.add("ledger_entry", subject, "contradicted", "the line is not a JSON object", resource=rel, claim=line.decode("utf-8", "replace"))
                entries.append(None)
                continue
            entries.append(entry)
            stated = _hex(entry.get(PREVIOUS_FIELD))
            pattern = rf'"{PREVIOUS_FIELD}"\s*:\s*"((?:sha256:)?[0-9a-fA-F]{{64}})"'
            match = re.compile(pattern).search(self.text(rel) or "", start or 0) if start is not None else None
            position = (match.start(1), match.end(1)) if match and _hex(match.group(1)) == stated else None
            claim = match.group(1) if position else (entry.get(PREVIOUS_FIELD) if isinstance(entry.get(PREVIOUS_FIELD), str) else "")
            if stated is None:
                self.add("chain", subject, "contradicted", f"{PREVIOUS_FIELD} is absent or not a SHA-256 digest",
                         resource=rel, claim=claim or f"line {number} has no {PREVIOUS_FIELD}", position=position)
                continue
            if number == 1:
                if record_digest is None:
                    self.add("chain", subject, "insufficient_evidence",
                             f"{PREVIOUS_FIELD} {_short(stated)} cannot be compared: no declared record digest",
                             resource=rel, claim=claim, position=position, data={"stated": stated})
                elif stated == record_digest:
                    self.add("chain", subject, "supported", f"{PREVIOUS_FIELD} = the record digest {_short(record_digest)}",
                             resource=rel, claim=claim, position=position, data={"stated": stated, "expected": record_digest})
                else:
                    self.add("chain", subject, "contradicted",
                             f"{PREVIOUS_FIELD} {stated} is not the record digest {record_digest}",
                             resource=rel, claim=claim, position=position, data={"stated": stated, "expected": record_digest})
                continue
            previous = raw[index - 1]
            candidates = {"the previous line's bytes": _sha256(previous), "the previous line's bytes with its newline": _sha256(previous + b"\n")}
            if previous.endswith(b"\r"):
                candidates["the previous line's bytes without CR"] = _sha256(previous[:-1])
            matched = [name for name, digest in candidates.items() if digest == stated]
            if matched:
                self.add("chain", subject, "supported", f"{PREVIOUS_FIELD} = sha256 of {matched[0]} (line {number - 1})",
                         resource=rel, claim=claim, position=position,
                         data={"stated": stated, "convention": matched[0], "previous_line": number - 1})
            else:
                without, with_newline = _sha256(previous), _sha256(previous + b"\n")
                self.add("chain", subject, "contradicted",
                         f"{PREVIOUS_FIELD} {stated} is not sha256 of line {number - 1} ({without} without, {with_newline} with its newline): the chain breaks here",
                         resource=rel, claim=claim, position=position,
                         data={"stated": stated, "candidates": candidates, "previous_line": number - 1})
        return entries

    # -------------------------------------------------------------- 3. the frozen copy

    def frozen_copy(self, ledger: str, frozen: str, entries: list) -> int | None:
        """Return the 1-based line of the ``back_test_scored`` entry, if the ledger has exactly one."""
        ledger_bytes, frozen_bytes = self.files[ledger], self.files[frozen]
        closings = [i + 1 for i, e in enumerate(entries) if isinstance(e, dict) and e.get(self.kind_field) == CLOSING_KIND]
        claim = f"{frozen} is {ledger} through its {CLOSING_KIND} entry and no further"
        if len(closings) != 1:
            detail = (f"the ledger has no {CLOSING_KIND} entry (field {self.kind_field!r})" if not closings
                      else f"the ledger has {len(closings)} {CLOSING_KIND} entries, at lines {closings}")
            self.add("frozen_copy", frozen, "contradicted" if not closings else "insufficient_evidence", detail,
                     resource=frozen, claim=claim, evidence=(ledger,), data={"closing_lines": closings})
            return None
        closing = closings[0]
        raw = self.lines(ledger)
        expected = b"\n".join(raw[:closing]) + (b"\n" if ledger_bytes.count(b"\n") >= closing else b"")
        problems = []
        if not ledger_bytes.startswith(frozen_bytes):
            common = next((i for i, (a, b) in enumerate(zip(frozen_bytes, ledger_bytes)) if a != b), min(len(frozen_bytes), len(ledger_bytes)))
            problems.append(f"not a byte prefix of the ledger (first difference at byte {common})")
        if len(frozen_bytes) < len(expected):
            problems.append(f"shorter than the ledger through line {closing} ({len(frozen_bytes)} of {len(expected)} bytes)")
        elif len(frozen_bytes) > len(expected):
            extra = frozen_bytes[len(expected):]
            further = extra.count(b"\n")
            problems.append(f"longer than the ledger through line {closing}: {len(extra)} further byte(s), {further} further line(s)")
        data = {"closing_line": closing, "frozen_bytes": len(frozen_bytes), "expected_bytes": len(expected),
                "frozen_sha256": _sha256(frozen_bytes)}
        if problems:
            self.add("frozen_copy", frozen, "contradicted", "; ".join(problems), resource=frozen, claim=claim, evidence=(ledger,), data=data)
        else:
            self.add("frozen_copy", frozen, "supported",
                     f"byte prefix of {ledger} through line {closing} ({CLOSING_KIND}) and no further; sha256 {_short(data['frozen_sha256'])}",
                     resource=frozen, claim=claim, evidence=(ledger,), data=data)
        return closing

    # -------------------------------------------------------------- 4. proofs

    def proof(self, rel: str, declared: dict) -> None:
        target = rel[: -len(".ots")]
        try:
            proof = parse_proof(self.files[rel])
        except ProofError as error:
            self.add("proof_digest", rel, "contradicted", f"not a well-formed OpenTimestamps proof: {error}",
                     resource=rel, claim=f"{rel} is an OpenTimestamps proof of {target}", data={"error": str(error)})
            return
        if proof.digest_type != "sha256":
            self.add("proof_digest", rel, "not_checkable", f"the proof commits to a {proof.digest_type} digest {proof.digest}; only sha256 targets are compared",
                     resource=rel, claim=proof.digest, data={"digest_type": proof.digest_type, "digest": proof.digest})
        else:
            sidecar, stamping = f"{target}.sha256", f"{rel}.sha256"
            note = ""
            if target in self.files:
                actual, basis, evidence = _sha256(self.files[target]), f"sha256 of {target}", (target,)
            elif declared.get(target):
                sources = self.digest_sources.get(target, {})
                actual, basis = declared[target], "the declared record digest"
                evidence = tuple(f for _, files in sources.values() for f in files)
                note = f" (from {' and '.join(sources)}; {target} itself is not published)"
            elif sidecar in self.files and self.parse_sidecar(sidecar):
                actual, basis, evidence = self.parse_sidecar(sidecar)[0], f"the sidecar {sidecar}", (sidecar,)
                note = f" ({target} itself is not present)"
            elif stamping in self.files and self.parse_sidecar(stamping):
                actual, basis, evidence = self.parse_sidecar(stamping)[0], f"the stamping tool's sidecar {stamping}", (stamping,)
                note = f" ({target} itself is not present)"
            else:
                actual = basis = None
                evidence = ()
            if actual is None:
                self.add("proof_digest", rel, "insufficient_evidence",
                         f"commits to sha256 {proof.digest}; {target} is not present and no digest for it is declared",
                         resource=rel, claim=proof.digest, data={"digest": proof.digest, "target": target})
            elif actual == proof.digest:
                self.add("proof_digest", rel, "supported", f"commits to sha256 {proof.digest} = {basis}{note}",
                         resource=rel, claim=proof.digest, evidence=evidence, data={"digest": proof.digest, "target": target, "basis": basis})
            else:
                self.add("proof_digest", rel, "contradicted", f"commits to sha256 {proof.digest}, but {basis} is {actual}{note}",
                         resource=rel, claim=proof.digest, evidence=evidence, data={"digest": proof.digest, "target": target, "basis": basis, "actual": actual})
        listed = "; ".join(a.describe() for a in proof.attestations) or "no attestation"
        heights = sorted({a.height for a in proof.attestations if a.kind == "bitcoin" and a.height is not None})
        commands = self.bitcoin_commands(rel, heights)
        self.add("proof_attestations", rel, "not_checkable",
                 f"{len(proof.attestations)} attestation(s) after {proof.operations} operation(s): {listed}. Not verified against Bitcoin here; to do so: {commands}",
                 resource=rel, claim=f"{rel} is attested at Bitcoin block(s) {heights}" if heights else f"{rel} carries {len(proof.attestations)} attestation(s)",
                 label="UNVERIFIED", required=False,
                 data={"digest": proof.digest, "operations": proof.operations, "bitcoin_heights": heights,
                       "attestations": [{"kind": a.kind, "tag": a.tag, "height": a.height, "uri": a.uri,
                                         "merkle_root_display": a.result[::-1].hex() if a.kind == "bitcoin" and a.result and len(a.result) == 32 else None}
                                        for a in proof.attestations],
                       "commands": commands})

    @staticmethod
    def bitcoin_commands(rel: str, heights: list[int]) -> str:
        height = heights[0] if heights else "<height>"
        return (f"(1) an OpenTimestamps client, which checks the proof against a Bitcoin node or block explorer it trusts: "
                f"`ots verify {Path(rel).name}` with the target file beside it; "
                f"(2) a block explorer: look up block {height}, for example "
                f"`curl -s https://blockstream.info/api/block-height/{height}` for its hash and then "
                f"`curl -s https://blockstream.info/api/block/<hash>`, and compare its merkle_root with the value above")

    # -------------------------------------------------------------- 5. named outputs

    def closing_entries(self, entries: list) -> list[int]:
        """0-based indexes of the entries that close a run: back-test or variant closings, and ``agreement``."""
        return [index for index, entry in enumerate(entries) if isinstance(entry, dict)
                and ((_stage(entry.get(self.kind_field)) in ("back_test", "variant") and not _opening(entry.get(self.kind_field)))
                     or entry.get(self.kind_field) == AGREEMENT_CLOSING_KIND)]

    def member_start(self, rel: str, index: int, member: str) -> int:
        """Code-point offset just after ``"member":`` in line ``index`` (0-based), or the line's start."""
        text, start = self.text(rel) or "", self.line_start(rel, index) or 0
        end = text.find("\n", start)
        match = re.compile(rf'"{re.escape(member)}"\s*:').search(text, start, end if end >= 0 else len(text))
        return match.end() if match else start

    def named_outputs(self, ledger: str, entries: list) -> None:
        """The ``files`` block of each closing entry, then ``primary_cases_sha256``. No other member names an output."""
        named: dict[int, list] = {}  # 0-based index -> [(locator, digest)]
        for index in self.closing_entries(entries):
            if FILES_FIELD in entries[index]:
                found: list = []
                _file_digests(entries[index][FILES_FIELD], found)
                named[index] = list(dict.fromkeys(found))
        # A file is matched by its bare name only when that name is unambiguous: named once and present once.
        base_counts: dict[str, int] = {}
        for pairs in named.values():
            for locator, _ in pairs:
                base = _normalize(locator).rsplit("/", 1)[-1]
                base_counts[base] = base_counts.get(base, 0) + 1
        for index, pairs in named.items():
            line, start = index + 1, self.member_start(ledger, index, FILES_FIELD)
            block = f"line {line} of {ledger} names {len(pairs)} output file(s) by digest in its {FILES_FIELD} block"
            if not pairs:
                self.add("named_output", f"{ledger} line {line}", "insufficient_evidence", f"its {FILES_FIELD} block names no file by digest",
                         resource=ledger, claim=block, required=False, data={"named": 0})
                continue
            absent = []
            for locator, digest in pairs:
                rel, how = self.resolve(locator, base_counts)
                if rel is None:
                    absent.append((locator, digest, how))
                    continue
                position = self.locate(ledger, digest, start) or self.locate(ledger, digest.upper(), start)
                claim = self.text(ledger)[position[0]:position[1]] if position else digest
                actual = _sha256(self.files[rel])
                verdict = "supported" if actual == digest else "contradicted"
                detail = (f"{rel} is present{how}; sha256 matches {_short(digest)}" if verdict == "supported"
                          else f"{rel} is present{how}; sha256 is {actual}, the entry names {digest}")
                self.add("named_output", f"{ledger} line {line} names {locator}", verdict, detail, resource=ledger, claim=claim,
                         position=position, evidence=(rel,),
                         data={"locator": locator, "digest": digest, "actual": actual, "file": rel, "present": True})
            if absent:
                listed = ", ".join(f"{locator} ({_short(digest)}){how}" for locator, digest, how in absent)
                self.add("named_output", f"{ledger} line {line}", "insufficient_evidence",
                         f"{len(absent)} of the {len(pairs)} file(s) its {FILES_FIELD} block names are not present beside the record, "
                         f"so their digests stay unverified: {listed}",
                         resource=ledger, claim=block, label="UNVERIFIED", required=False,
                         data={"absent": [{"locator": locator, "digest": digest} for locator, digest, _ in absent],
                               "named": len(pairs), "present": False})
        self.primary_cases(ledger, entries, named)

    def primary_cases(self, ledger: str, entries: list, named: dict) -> None:
        """A closing entry's ``primary_cases_sha256`` must be a file that the back-test's closing entry names."""
        closings = self.closing_entries(entries)
        back_test = next((i for i in closings if entries[i].get(self.kind_field) == CLOSING_KIND), None)
        for index in closings:
            if PRIMARY_CASES_FIELD not in entries[index]:
                continue
            line, stated = index + 1, entries[index][PRIMARY_CASES_FIELD]
            digest = _hex(stated)
            pattern = rf'"{PRIMARY_CASES_FIELD}"\s*:\s*"((?:sha256:)?[0-9a-fA-F]{{64}})"'
            match = re.compile(pattern).search(self.text(ledger) or "", self.line_start(ledger, index) or 0)
            position = (match.start(1), match.end(1)) if match and digest and _hex(match.group(1)) == digest else None
            claim = match.group(1) if position else (stated if isinstance(stated, str) and stated
                                                     else f"line {line} of {ledger} names the primary run's cases file by digest")
            subject = f"{ledger} line {line} {PRIMARY_CASES_FIELD}"
            data = {"digest": digest, "back_test_line": None if back_test is None else back_test + 1}
            if digest is None:
                self.add("named_output", subject, "contradicted", f"{PRIMARY_CASES_FIELD} is not a SHA-256 digest",
                         resource=ledger, claim=claim, position=position, data=data)
                continue
            files = named.get(back_test, []) if back_test is not None else []
            if not files:
                why = (f"no {CLOSING_KIND} entry" if back_test is None
                       else f"the {CLOSING_KIND} entry (line {back_test + 1}) names no file by digest")
                self.add("named_output", subject, "insufficient_evidence", f"{_short(digest)}: {why} to compare it with",
                         resource=ledger, claim=claim, position=position, required=False, data=data)
                continue
            matches = [locator for locator, named_digest in files if named_digest == digest]
            if matches:
                self.add("named_output", subject, "supported",
                         f"{_short(digest)} = the back-test's {matches[0]} (line {back_test + 1}, its {FILES_FIELD} block)",
                         resource=ledger, claim=claim, position=position, data={**data, "file": matches[0]})
            else:
                self.add("named_output", subject, "contradicted",
                         f"{digest} is none of the files the back-test's closing entry (line {back_test + 1}) names",
                         resource=ledger, claim=claim, position=position, data=data)

    def resolve(self, locator: str, base_counts: dict[str, int]) -> tuple[str | None, str]:
        """The folder file a named output is: its exact relative path, or its unambiguous bare name."""
        normalized = _normalize(locator)
        if normalized in self.files:
            return normalized, ""
        base = normalized.rsplit("/", 1)[-1]
        candidates = [rel for rel in self.files if rel.rsplit("/", 1)[-1] == base]
        if len(candidates) == 1 and base_counts.get(base) == 1:
            return candidates[0], " (matched by file name)"
        if candidates:
            return None, f"; {len(candidates)} other file(s) named {base!r} are not taken for it"
        return None, ""

    # -------------------------------------------------------------- 6. order

    def entry_time(self, entry: dict) -> tuple[str | None, str | None]:
        fields = (self.time_field,) if self.time_field else TIME_FIELDS
        for name in fields:
            if isinstance(entry.get(name), str):
                return name, entry[name]
        return None, None

    def order(self, ledger: str, entries: list) -> None:
        """The pre-registered grammar (check 6 of the module docstring) and non-decreasing timestamps."""
        rows, unknown, missing = [], [], []
        for index, entry in enumerate(entries):
            if not isinstance(entry, dict):
                continue
            line = index + 1
            kind = entry.get(self.kind_field)
            field, time = self.entry_time(entry)
            stage = _stage(kind)
            if kind is None or time is None or _instant(time) is None:
                missing.append(line)
            if kind is not None and stage is None:
                unknown.append(f"line {line}: {kind!r}")
            implementation = entry.get(IMPLEMENTATION_FIELD)
            rows.append({"line": line, "kind": kind, "stage": stage, "opening": _opening(kind), "time": time, "time_field": field,
                         IMPLEMENTATION_FIELD: implementation if isinstance(implementation, str) else None})
        problems, notes = [], []
        times = [(row["line"], _instant(row["time"])) for row in rows if _instant(row["time"])]
        for (line_a, a), (line_b, b) in zip(times, times[1:]):
            if b < a:
                problems.append(f"line {line_b}'s timestamp is earlier than line {line_a}'s")
        phases = ("declaration", "first check", "back-test", "variant", "later")
        groups: dict[str, list] = {name: [] for name in phases}
        runs = {"back_test": ("the back-test", 2, [], []), "variant": ("the first variant", 3, [], [])}  # name, phase, opened, closed
        agreement_opened: list[int] = []
        agreement_closed: list[int] = []
        agreement_open: int | None = None
        phase, back_test_id = 0, None
        checks: dict = {}        # implementation id -> lines of its logged (closing) check entries
        later_checks: list = []  # (line, implementation id) of the check entries after the variant closed
        for row in rows:
            stage, line = row["stage"], row["line"]
            here = f"line {line} ({row['kind']!r})"
            if agreement_open is not None and row["kind"] != AGREEMENT_CLOSING_KIND:
                problems.append(f"{here}: a later entry while the agreement run is open")
            if stage is None:
                continue
            if stage == "declaration":
                if phase > 0:
                    problems.append(f"{here}: a declaration after the first check")
                groups["declaration"].append(line)
            elif stage == "check":
                if phase <= 1:
                    phase = 1
                    groups["first check"].append(line)
                elif runs["variant"][3]:
                    phase = 4
                    groups["later"].append(line)
                    later_checks.append((line, row[IMPLEMENTATION_FIELD]))
                else:
                    problems.append(f"{here}: a check after the back-test opened and before the variant closed")
                    groups[phases[phase]].append(line)
                if not row["opening"]:
                    checks.setdefault(row[IMPLEMENTATION_FIELD], []).append(line)
            elif stage in runs:
                name, position, opened, closed = runs[stage]
                if phase > position:
                    problems.append(f"{here}: an entry of {name} after the {phases[phase]} entries")
                elif stage == "variant" and not runs["back_test"][3]:
                    problems.append(f"{here}: an entry of {name} before {CLOSING_KIND}")
                if row["opening"]:
                    if closed:
                        problems.append(f"{here}: {name} opens again after it closed")
                    opened.append(line)
                else:
                    if not opened:
                        problems.append(f"{here}: {name} closes without an opening entry")
                    closed.append(line)
                if stage == "back_test" and back_test_id is None:
                    back_test_id = row[IMPLEMENTATION_FIELD]
                phase = max(phase, position)
                groups[phases[position]].append(line)
            else:
                if not runs["variant"][3]:
                    problems.append(f"{here}: a later entry before the variant closed")
                if row["kind"] == AGREEMENT_OPENING_KIND:
                    if agreement_closed:
                        problems.append(f"{here}: the agreement run opens again after it closed")
                    agreement_open = line
                    agreement_opened.append(line)
                elif row["kind"] == AGREEMENT_CLOSING_KIND:
                    if not agreement_opened:
                        problems.append(f"{here}: the agreement run closes without an opening entry")
                    agreement_open = None
                    agreement_closed.append(line)
                phase = 4
                groups["later"].append(line)
        last = next((row["stage"] for row in reversed(rows) if row["stage"]), None)
        for stage, (name, _, opened, closed) in runs.items():
            if len(opened) > 1 or len(closed) > 1:
                problems.append(f"{name} is logged {max(len(opened), len(closed))} times (lines {sorted(opened + closed)}): "
                                "the registration allows one")
            if opened and not closed and last != stage:
                problems.append(f"{name} opened at line {opened[0]} but never closed")
        if len(agreement_opened) > 1 or len(agreement_closed) > 1:
            problems.append(f"the agreement run is logged {max(len(agreement_opened), len(agreement_closed))} times "
                            f"(lines {sorted(agreement_opened + agreement_closed)}): the registration allows one")
        last_classified_row = next((row for row in reversed(rows) if row["stage"]), None)
        last_is_agreement_open = bool(last_classified_row and last_classified_row["kind"] == AGREEMENT_OPENING_KIND)
        if agreement_open is not None and not last_is_agreement_open:
            problems.append(f"the agreement run opened at line {agreement_opened[0]} but never closed")
        for implementation, lines in checks.items():
            if implementation is not None and len(lines) > 1:
                problems.append(f"{len(lines)} logged checks at {IMPLEMENTATION_FIELD} {_short_id(implementation)} (lines {lines}): "
                                "the registration allows one per implementation")
        for line, implementation in later_checks:
            if back_test_id is None or implementation is None:
                notes.append(f"line {line}: the later check's {IMPLEMENTATION_FIELD} cannot be compared with the back-test's (member absent)")
            elif implementation == back_test_id:
                problems.append(f"line {line}: a later check at the back-test's {IMPLEMENTATION_FIELD} {_short_id(implementation)}; "
                                "a check recurs only at another implementation")
        summary = ", ".join(f"{name}({','.join(str(line) for line in lines)})" for name, lines in groups.items() if lines)
        later_ids = sorted({implementation for _, implementation in later_checks if implementation})
        if later_ids and back_test_id and back_test_id not in later_ids:
            summary += (f"; the later check at {IMPLEMENTATION_FIELD} {', '.join(_short_id(i) for i in later_ids)}, "
                        f"the back-test's is {_short_id(back_test_id)}")
        claim = (f"the {len(rows)} entries of {ledger} follow the pre-registered order: declaration, first check, one back-test "
                 f"(opened, then {CLOSING_KIND}), one first variant (opened, then closed), later entries; a check recurs only "
                 f"at an {IMPLEMENTATION_FIELD} other than the back-test's")
        data = {"entries": rows, "phases": {name: lines for name, lines in groups.items() if lines}, "problems": problems,
                "notes": notes, "unclassified": unknown, "missing_kind_or_time": missing, "back_test_implementation": back_test_id}
        if not rows:
            self.add("order", ledger, "insufficient_evidence", "no entry parsed", resource=ledger, claim=claim, data=data)
        elif problems:
            self.add("order", ledger, "contradicted", "; ".join(problems) + f" (entries by phase: {summary})",
                     resource=ledger, claim=claim, data=data)
        elif missing or unknown or notes:
            detail = "; ".join(filter(None, [
                f"entries without a {self.kind_field!r} value or a timestamp: lines {missing}" if missing else "",
                f"kinds outside the pre-registered vocabulary: {', '.join(unknown)}" if unknown else "",
                "; ".join(notes)]))
            self.add("order", ledger, "insufficient_evidence", f"{detail}; the rest is in order ({summary or 'no classified entry'})",
                     resource=ledger, claim=claim, data=data)
        else:
            self.add("order", ledger, "supported",
                     f"entries by phase: {summary}; timestamps non-decreasing ({rows[0]['time']} to {rows[-1]['time']})",
                     resource=ledger, claim=claim, data=data)

    def stated_order(self, ledger: str, entries: list, closing: int | None, proof_rel: str) -> None:
        opening = next(((i + 1, e) for i, e in enumerate(entries) if isinstance(e, dict) and closing and i + 1 > closing and _stage(e.get(self.kind_field)) == "variant"), None)
        if opening is None:
            return
        line, entry = opening
        _, opened_at = self.entry_time(entry)
        stated, source = self.stated_stamp_time, "--stated-stamp-time"
        if stated is None:
            skip = frozenset(TIME_FIELDS) | ({self.time_field} if self.time_field else frozenset())
            for index, candidate in enumerate(entries):
                found: list = []
                _stated_times(candidate, found, skip=skip)
                if found:
                    stated, source = found[0][0], f"line {index + 1} member {found[0][1]}"
                    break
        try:
            proof = parse_proof(self.files[proof_rel])
            heights = sorted({a.height for a in proof.attestations if a.kind == "bitcoin" and a.height is not None})
            pending = sum(1 for a in proof.attestations if a.kind == "pending")
        except ProofError:
            heights, pending = [], 0
        comparison = ""
        if stated and opened_at and _instant(stated) and _instant(opened_at):
            comparison = (f"; as stated, {stated} is before the variant's opening entry at {opened_at}"
                          if _instant(stated) < _instant(opened_at)
                          else f"; as stated, {stated} is NOT before the variant's opening entry at {opened_at}")
        detail = (f"the frozen copy's proof {proof_rel} carries Bitcoin attestation(s) at block(s) {heights} and {pending} pending calendar attestation(s); "
                  f"the proof bytes carry no submission time. The variant's opening entry is line {line} ({entry.get(self.kind_field)!r}, {opened_at}). "
                  + (f"The record states the calendars' receipt at {stated} ({source}){comparison}." if stated
                     else "No receipt time is stated (give --stated-stamp-time to record the time the record states).")
                  + " That the copy preceded the variant is stated by the record; the bytes alone cannot prove it, and the first Bitcoin block may post-date the variant.")
        self.add("stated_order", f"{proof_rel} before {ledger} line {line}", "not_checkable", detail,
                 resource=ledger, claim=f"the frozen copy's proof {proof_rel} was received by the calendars before the variant's opening entry (line {line})",
                 evidence=(proof_rel,), label="STATED", required=False,
                 data={"stated_receipt": stated, "stated_source": source if stated else None, "variant_opening_line": line,
                       "variant_opened_at": opened_at, "bitcoin_heights": heights, "pending_attestations": pending})

    # -------------------------------------------------------------- the verdict, records and report

    def overall(self) -> str:
        verdicts = [c.verdict for c in self.checks if c.required]
        if any(v == "contradicted" for v in verdicts):
            return "contradicted"
        if any(v != "supported" for v in verdicts) or not verdicts:
            return "insufficient_evidence"
        return "supported"

    def snapshot(self, rel: str) -> dict:
        stems = [r[: -len(".ledger.jsonl")] for r in self.files if r.endswith(".ledger.jsonl")]
        if rel in stems:
            resource_type = "sealed_record"
        elif rel.endswith(".ledger.scored.jsonl"):
            resource_type = "frozen_ledger_copy"
        elif rel.endswith(".ledger.jsonl"):
            resource_type = "ledger"
        elif rel.endswith(".corrections.jsonl"):
            resource_type = "corrections_log"
        elif rel.endswith(".ots"):
            resource_type = "opentimestamps_proof"
        elif rel.endswith(".sha256"):
            resource_type = "digest_sidecar"
        else:
            resource_type = "published_file"
        data = self.files[rel]
        if self.base_url:
            locator = self.base_url.rstrip("/") + "/" + rel
            if not _LOCATOR.match(locator):
                raise ValueError(f"--base-url gives an invalid locator for {rel}")
        else:
            locator = {"unknown": "locator_not_given", "note": "verified from local bytes; the publisher's URL was not given"}
        return {
            "schema": comuvia.SCHEMA_VERSION, "record_type": "resource_snapshot", "id": _identifier("file", rel),
            "revision": 1, "predecessor": None, "data_origin": self.data_origin,
            "resource_type": resource_type, "locator": locator,
            "language": {"unknown": "not_applicable", "note": "digests, JSON lines or binary proof bytes"},
            "source_version": {"unknown": "source_declares_no_version"},
            "source_published_at": {"unknown": "not_stated_in_bytes"},
            "captured_at": self.recorded_at, "captured_assets": ["file_bytes"], "not_captured": [],
            "content": {"media_type": _media_type(rel), "retained": True, "byte_length": len(data), "digest": comuvia.content_digest(data)},
            "recorded_by": self.recorded_by, "recorded_at": self.recorded_at,
        }

    def records(self) -> list[dict]:
        snapshots = {rel: self.snapshot(rel) for rel in sorted({r for c in self.checks for r in c.evidence})}
        records = list(snapshots.values())
        for number, check in enumerate(self.checks, 1):
            resource = snapshots[check.resource]
            verbatim = check.position is not None and self.text(check.resource) is not None
            selector = {"text_quote": {"unknown": "position_selector_used" if verbatim else "paraphrased_claim"},
                        "text_position": {"start": check.position[0], "end": check.position[1]} if verbatim else {"unknown": "paraphrased_claim" if self.text(check.resource) is not None else "binary_content"},
                        "media_time": {"unknown": "not_applicable"}}
            assertion = {
                "schema": comuvia.SCHEMA_VERSION, "record_type": "source_assertion",
                "id": _identifier(f"claim-{number}", f"{check.code}-{check.subject}"), "revision": 1, "predecessor": None,
                "data_origin": self.data_origin, "resource": comuvia.reference_to(resource),
                "quote": {"exact": check.claim, "verbatim": verbatim, "language": {"unknown": "not_natural_language"}, "translation": None},
                "selector": selector,
                "attributed_to": {"unknown": "publisher_not_named_in_bytes"},
                "assertion_kind": "factual_claim", "stated_probability": None,
                "recorded_by": self.recorded_by, "recorded_at": self.recorded_at,
            }
            selected = comuvia.check_selector(assertion, self.files[check.resource])
            if selected.result == "mismatch":
                raise RuntimeError(f"internal error: the claim of {check.code} {check.subject} does not select its bytes: {selected.issues}")
            assessment = {
                "schema": comuvia.SCHEMA_VERSION, "record_type": "assessment",
                "id": _identifier(f"check-{number}", f"{check.code}-{check.subject}"), "revision": 1, "predecessor": None,
                "data_origin": self.data_origin, "assertion": comuvia.reference_to(assertion), "checker": self.recorded_by,
                "evidence": [comuvia.reference_to(snapshots[rel]) for rel in check.evidence],
                "rubric": dict(RUBRIC), "verdict": check.verdict,
                "checker_confidence": 1 if check.verdict in ("supported", "contradicted") else {"unknown": "not_determined_by_bytes"},
                "coverage": {"scope": "full", "items_checked": 1, "items_total": 1},
                "assessed_at": self.recorded_at, "recorded_by": self.recorded_by, "recorded_at": self.recorded_at,
                "extensions": {EXTENSION: {"check": check.code, "subject": check.subject, "label": check.label,
                                           "required": check.required, "detail": check.detail, **check.data}},
            }
            records.extend([assertion, assessment])
        for record in records:
            issues = comuvia.validate(record)
            if issues:
                raise RuntimeError(f"internal error: the verifier produced an invalid {record['record_type']} record: {issues}")
        return records

    def report_text(self, verdict: str, records: list[dict]) -> str:
        width = max((len(c.label) for c in self.checks), default=4)
        lines = [f"foreglass.verify {__version__}: offline verification of a published sealed forecast record set",
                 f"folder: {self.folder}", f"files: {len(self.files)} ({', '.join(self.files)})", f"recorded_at: {self.recorded_at}", ""]
        for check in self.checks:
            lines.append(f"{check.label.ljust(width)}  {check.code.ljust(18)} {check.subject}: {check.detail}")
        counts = {v: sum(1 for c in self.checks if c.verdict == v) for v in VERDICTS}
        lines.append("")
        lines.append(f"VERDICT: {'PASS' if verdict == 'supported' else 'FAIL' if verdict == 'contradicted' else 'NOT VERIFIED'} ({verdict}): "
                     f"{counts['supported']} supported, {counts['contradicted']} contradicted, {counts['insufficient_evidence']} without enough evidence, "
                     f"{counts['not_checkable']} not checkable from the bytes (Bitcoin attestations are listed, never verified here; "
                     f"'stated by the record' marks what the bytes alone cannot prove)")
        lines.append("This verifies the record's integrity and order, not its claims or the forecast's quality. No network request was made.")
        for note in self.notes:
            lines.append(f"note: {note}")
        kinds = {t: sum(1 for r in records if r["record_type"] == t) for t in ("resource_snapshot", "source_assertion", "assessment")}
        lines.append(f"records: {RECORDS_NAME} holds {len(records)} comuvia/0.1 records ({kinds['resource_snapshot']} snapshots, {kinds['source_assertion']} assertions, {kinds['assessment']} assessments)")
        return "\n".join(lines) + "\n"


def verify_sealed_record(folder, *, record_digest: str | None = None, stated_stamp_time: str | None = None,
                         kind_field: str = DEFAULT_KIND_FIELD, time_field: str | None = None,
                         recorded_by: str = DEFAULT_RECORDED_BY, recorded_at: str | None = None,
                         data_origin: str = "observed", base_url: str | None = None) -> SealedRecordVerification:
    """Verify the published files in ``folder`` offline (see the module docstring). Writes nothing.

    ``record_digest`` is the sealed record's SHA-256 when the record file is not published and has
    no sidecar beside the ledger. ``stated_stamp_time`` is the calendars' receipt time of the frozen
    copy's proof as the record states it (reported, never proven). ``recorded_at`` defaults to now
    (UTC, seconds); pass it for reproducible records. ``data_origin`` is ``synthetic`` for made-up
    inputs. ``base_url`` records each file's public locator; nothing is fetched.
    """
    folder = Path(folder)
    if not folder.is_dir():
        raise ValueError(f"{folder} is not a directory")
    if recorded_at is not None and _instant(recorded_at) is None:
        raise ValueError("recorded_at must be an RFC 3339 timestamp")
    if stated_stamp_time is not None and _instant(stated_stamp_time) is None:
        raise ValueError("stated_stamp_time must be an RFC 3339 timestamp")
    if data_origin not in ("observed", "synthetic"):
        raise ValueError("data_origin is observed or synthetic")
    verifier = _Verifier(folder, record_digest=record_digest, stated_stamp_time=stated_stamp_time, kind_field=kind_field,
                         time_field=time_field, recorded_by=recorded_by, recorded_at=recorded_at or _now(),
                         data_origin=data_origin, base_url=base_url)
    verifier.run()
    verdict = verifier.overall()
    overall_resource = next((r for r in verifier.files if r.endswith(".ledger.jsonl")), None) or verifier.checks[0].resource
    verifier.add("overall", str(folder.name or folder), verdict,
                 {"supported": "every byte check holds", "contradicted": "at least one byte check fails",
                  "insufficient_evidence": "no byte check fails, but at least one required check could not be completed"}[verdict],
                 resource=overall_resource, claim="the published files are a consistent sealed forecast record set",
                 label={"supported": "PASS", "contradicted": "FAIL", "insufficient_evidence": "SKIP"}[verdict],
                 data={"checks": len(verifier.checks) - 1, "verdicts": {v: sum(1 for c in verifier.checks if c.verdict == v) for v in VERDICTS}})
    records = verifier.records()
    report = verifier.report_text(verdict, records)
    return SealedRecordVerification(str(folder), tuple(verifier.files), tuple(verifier.checks), verdict, tuple(records),
                                    report, verifier.recorded_at)


HELD_COMMITMENT_V2_RECIPE = "comuvia.held-lane-commitment/v2"
HELD_SALT_BYTES = 32
_LOWER_HEX64 = re.compile(r"[0-9a-f]{64}\Z")
_REQUIRED_CORE_KEYS = ("id", "runtime_id", "run_id", "metric", "kind", "predicted", "due", "criteria")
_WITHHELD_CRITERIA_PREFIX = "[sealed rule withheld - editorial restatement] "


def _expected_public_models(lane: Mapping, parsed_core: Mapping) -> set[str]:
    """Allowed public ``lane['model']`` display strings for ``parsed_core`` under Explorer projection."""
    allowed: set[str] = set()
    core_model = parsed_core.get("model")
    if isinstance(core_model, str) and core_model:
        allowed.add(core_model)
    rt = str(parsed_core.get("runtime_id") or "")
    arm = lane.get("arm")
    if rt.startswith("llm-panel:"):
        allowed.add(rt.split(":")[-1])
        if isinstance(core_model, str) and ":" in core_model:
            allowed.add(core_model.split(":")[-1])
    elif arm == "ensemble" or rt.startswith("ensemble:"):
        for raw_tail in (rt.split(":")[-1] if rt else "", str(core_model or "")):
            if raw_tail:
                allowed.add(
                    "ens\u00b7"
                    + raw_tail.replace("inverse_variance", "inv-var").replace("trimmed_mean", "trimmed")
                )
    else:
        if "llm_elicited_prior" in rt and arm == "llm":
            allowed.add("llm-prior")
        if arm not in ("llm", "ensemble"):
            allowed.add("ForeGlass")
    return allowed


def compute_held_commitment_v2(salt_hex: str, core_json: str) -> str:
    """Compute a lane's salted recipe-v2 commitment SHA-256 hex digest offline.

    Hashes ``b"comuvia.held-lane-commitment/v2\\x00" + bytes.fromhex(salt_hex) + core_json.encode("utf-8")``.
    """
    if not isinstance(salt_hex, str) or not _LOWER_HEX64.match(salt_hex):
        raise ValueError("salt_hex must be 64 lowercase hex characters (32 bytes)")
    if not isinstance(core_json, str) or not core_json:
        raise ValueError("core_json must be a non-empty JSON string")
    payload = HELD_COMMITMENT_V2_RECIPE.encode("ascii") + b"\x00" + bytes.fromhex(salt_hex) + core_json.encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def verify_held_commitment_v2(lane: Mapping, *, held_row: Mapping | None = None) -> Check:
    """Verify a released lane's salted ``held_commitment`` (v2) against its ``seal_reveal`` offline."""
    if not isinstance(lane, Mapping):
        raise TypeError("lane must be a mapping")
    lane_id = str(lane.get("id") or "<unknown>")
    claim = "held_commitment.sha256 matches the salted recipe-v2 commitment recomputed from seal_reveal"

    def _result(verdict: str, label: str, detail: str, data: dict | None = None, *, required: bool = True) -> Check:
        return Check(
            code="held_commitment_v2",
            subject=lane_id,
            verdict=verdict,
            label=label,
            detail=detail,
            resource=lane_id,
            claim=claim,
            position=None,
            evidence=(lane_id,),
            data=dict(data or {}),
            required=required,
        )

    if held_row is not None:
        if not isinstance(held_row, Mapping):
            return _result("contradicted", "FAIL", "held_row must be a mapping when supplied")
        if str(held_row.get("id") or "") != lane_id:
            return _result(
                "contradicted",
                "FAIL",
                f"held_row id {held_row.get('id')!r} disagrees with lane id {lane_id!r}",
            )
        if "core_sha256" in held_row:
            return _result(
                "contradicted",
                "FAIL",
                "held commitment row must not publish unsalted core_sha256",
            )
        if not isinstance(held_row.get("held_commitment"), Mapping):
            return _result(
                "contradicted",
                "FAIL",
                "held_row must carry a held_commitment mapping",
            )

    lane_hc = lane.get("held_commitment")
    held_hc = held_row.get("held_commitment") if isinstance(held_row, Mapping) else None
    if lane_hc is not None and not isinstance(lane_hc, Mapping):
        return _result("contradicted", "FAIL", "lane.held_commitment must be a mapping")
    if isinstance(lane_hc, Mapping) and isinstance(held_hc, Mapping) and dict(lane_hc) != dict(held_hc):
        return _result("contradicted", "FAIL", "lane.held_commitment disagrees with archived held_row.held_commitment")

    hc = lane_hc if isinstance(lane_hc, Mapping) else held_hc
    reveal = lane.get("seal_reveal")
    if reveal is not None and not isinstance(reveal, Mapping):
        return _result("contradicted", "FAIL", "lane.seal_reveal must be a mapping")

    if hc is None and reveal is None:
        return _result(
            "insufficient_evidence",
            "SKIP",
            "lane does not carry recipe-v2 held_commitment or seal_reveal",
            required=False,
        )
    if hc is None and reveal is not None:
        return _result("contradicted", "FAIL", "lane carries seal_reveal without held_commitment")

    assert isinstance(hc, Mapping)
    if hc.get("recipe") != HELD_COMMITMENT_V2_RECIPE:
        return _result("contradicted", "FAIL", f"unexpected held_commitment recipe: {hc.get('recipe')!r}")
    declared = hc.get("sha256")
    if not isinstance(declared, str) or not _LOWER_HEX64.match(declared):
        return _result("contradicted", "FAIL", "held_commitment.sha256 is not 64 lowercase hex characters")

    if reveal is None:
        return _result(
            "insufficient_evidence",
            "SKIP",
            "lane carries a well-formed held_commitment without seal_reveal (not yet released)",
            {"recipe": HELD_COMMITMENT_V2_RECIPE, "declared_sha256": declared},
            required=False,
        )

    if reveal.get("recipe") != HELD_COMMITMENT_V2_RECIPE:
        return _result("contradicted", "FAIL", f"unexpected seal_reveal recipe: {reveal.get('recipe')!r}")
    salt = reveal.get("salt")
    core = reveal.get("core")
    if not isinstance(salt, str) or not _LOWER_HEX64.match(salt):
        return _result("contradicted", "FAIL", "seal_reveal.salt is not 64 lowercase hex characters")
    if not isinstance(core, str) or not core:
        return _result("contradicted", "FAIL", "seal_reveal.core must be a non-empty canonical JSON string")

    try:
        core_bytes = core.encode("ascii")
        parsed_core = comuvia.parse_json(core_bytes)
    except (UnicodeEncodeError, comuvia.RefusalError) as exc:
        return _result("contradicted", "FAIL", f"invalid seal_reveal.core JSON: {exc}")
    if not isinstance(parsed_core, dict):
        return _result("contradicted", "FAIL", "seal_reveal.core must decode to a JSON object")
    if json.dumps(parsed_core, sort_keys=True) != core:
        return _result("contradicted", "FAIL", "seal_reveal.core is not sorted-key canonical ASCII JSON")
    missing_core = [k for k in _REQUIRED_CORE_KEYS if k not in parsed_core]
    if missing_core:
        return _result("contradicted", "FAIL", f"seal_reveal.core missing required keys: {missing_core}")

    recomputed = compute_held_commitment_v2(salt, core)
    if recomputed != declared:
        return _result(
            "contradicted",
            "FAIL",
            f"salted recipe-v2 commitment mismatch: declared {declared[:12]}..., recomputed {recomputed[:12]}...",
            {"declared_sha256": declared, "recomputed_sha256": recomputed},
        )

    core_digest = hashlib.sha256(core_bytes).hexdigest()
    if "core_sha256" in lane and lane["core_sha256"] is not None:
        lane_core_sha = lane["core_sha256"]
        if not isinstance(lane_core_sha, str) or lane_core_sha.removeprefix("sha256:") != core_digest:
            return _result(
                "contradicted",
                "FAIL",
                "seal_reveal.core bytes do not match lane.core_sha256",
                {"declared_core_sha256": lane_core_sha, "recomputed_core_sha256": core_digest},
            )

    if str(parsed_core["id"]) != lane_id:
        return _result("contradicted", "FAIL", f"seal_reveal.core id {parsed_core['id']!r} disagrees with lane id {lane_id!r}")
    for key in ("metric", "due"):
        if key in lane and lane[key] is not None and parsed_core[key] != lane[key]:
            return _result("contradicted", "FAIL", f"seal_reveal.core {key} {parsed_core[key]!r} disagrees with lane {key} {lane[key]!r}")
    if "model" in lane and lane["model"] is not None:
        lane_model = lane["model"]
        if not isinstance(lane_model, str) or lane_model not in _expected_public_models(lane, parsed_core):
            return _result(
                "contradicted",
                "FAIL",
                f"lane model {lane_model!r} is incompatible with seal_reveal.core model/runtime_id",
            )
    withheld_raw = lane.get("withheld_fields")
    withheld = set(withheld_raw) if isinstance(withheld_raw, (list, tuple, set, frozenset)) else set()
    if "criteria" in lane and lane["criteria"] is not None:
        lane_criteria, core_criteria = lane["criteria"], parsed_core["criteria"]
        if not isinstance(lane_criteria, str) or not isinstance(core_criteria, str):
            return _result("contradicted", "FAIL", "criteria must be a string in both lane and seal_reveal.core")
        if "criteria" in withheld:
            matches_criteria = lane_criteria.startswith(_WITHHELD_CRITERIA_PREFIX)
        else:
            matches_criteria = (
                core_criteria.startswith(lane_criteria)
                if len(lane_criteria) == CRITERIA_LIMIT
                else core_criteria == lane_criteria
            )
        if not matches_criteria:
            return _result("contradicted", "FAIL", "seal_reveal.core criteria disagrees with lane criteria")
    if "kind" in lane and lane["kind"] is not None:
        lane_kind, core_kind = lane["kind"], parsed_core["kind"]
        if not (core_kind == lane_kind or (core_kind == "distribution" and lane_kind == "interval")):
            return _result("contradicted", "FAIL", f"seal_reveal.core kind {core_kind!r} disagrees with lane kind {lane_kind!r}")

    return _result(
        "supported",
        "PASS",
        f"salted recipe-v2 commitment verified ({recomputed[:12]}...)",
        {"recipe": HELD_COMMITMENT_V2_RECIPE, "sha256": recomputed, "core_sha256": core_digest},
    )


def write_outputs(result: SealedRecordVerification, out_dir=None) -> tuple[Path, Path]:
    """Write the records (canonical JSON lines) and the report beside the inputs, or into ``out_dir``."""
    out = Path(out_dir) if out_dir is not None else Path(result.folder)
    out.mkdir(parents=True, exist_ok=True)
    records_path, report_path = out / RECORDS_NAME, out / REPORT_NAME
    records_path.write_bytes(b"".join(comuvia.canonicalize(record) + b"\n" for record in result.records))
    report_path.write_bytes(result.report.encode("utf-8"))
    return records_path, report_path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m foreglass.verify", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", help="the folder holding the published files")
    parser.add_argument("--record-digest", help="SHA-256 of the sealed record when the record file is not published and has no sidecar")
    parser.add_argument("--stated-stamp-time", help="the calendars' receipt time of the frozen copy's proof, as the record states it (RFC 3339)")
    parser.add_argument("--kind-field", default=DEFAULT_KIND_FIELD, help=f"the ledger member holding an entry's kind (default {DEFAULT_KIND_FIELD})")
    parser.add_argument("--time-field", help="the ledger member holding an entry's timestamp (default: the first of " + ", ".join(TIME_FIELDS) + ")")
    parser.add_argument("--recorded-by", default=DEFAULT_RECORDED_BY, help="the agent named in the records, as role:name")
    parser.add_argument("--recorded-at", help="RFC 3339 time written into the records (default: now, UTC)")
    parser.add_argument("--synthetic", action="store_true", help="the inputs are made up: records carry data_origin synthetic")
    parser.add_argument("--base-url", help="the public URL the files were downloaded from; recorded as each file's locator, never fetched")
    parser.add_argument("--out", help="write the records and the report here instead of beside the inputs")
    parser.add_argument("--quiet", action="store_true", help="print only the verdict line")
    args = parser.parse_args(argv)
    try:
        result = verify_sealed_record(args.folder, record_digest=args.record_digest, stated_stamp_time=args.stated_stamp_time,
                                      kind_field=args.kind_field, time_field=args.time_field, recorded_by=args.recorded_by,
                                      recorded_at=args.recorded_at, data_origin="synthetic" if args.synthetic else "observed",
                                      base_url=args.base_url)
        records_path, report_path = write_outputs(result, args.out)
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    if args.quiet:
        print(next(line for line in result.report.splitlines() if line.startswith("VERDICT:")))
    else:
        print(result.report, end="")
        print(f"written: {records_path} ({_sha256(records_path.read_bytes())}) and {report_path}")
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
