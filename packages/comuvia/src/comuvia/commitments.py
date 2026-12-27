"""Neutral salted commitments, RFC 6962 Merkle inclusion proofs, and tiered egress projection.

Standard library only; zero network access. Keeps raw private material, salted commitments,
public projections and egress checks distinct.
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import re
from collections.abc import Iterable, Mapping, Sequence

from . import reasons
from .identity import DIGEST_PATTERN, canonicalize, parse_json
from .issues import Issue, RefusalError

SALTED_COMMITMENT_SCHEME = "salted-sha256-v1"
SALTED_DIGEST_SCHEME = "salted-sha256-v2"
MERKLE_SCHEME = "rfc6962-sha256"

_SALT_HEX64 = re.compile(r"[0-9a-f]{64}\Z")
_DOMAIN_SAFE = re.compile(r"[A-Za-z0-9._:-]{1,64}\Z")


def _check_salt_and_domain(salt_hex: str, domain: str) -> tuple[bytes, bytes]:
    if not isinstance(salt_hex, str) or not _SALT_HEX64.fullmatch(salt_hex):
        raise RefusalError([Issue("/salt_hex", reasons.INVALID_VALUE, "salt_hex must be 64 lowercase hex digits (32 bytes)")])
    if not isinstance(domain, str) or not _DOMAIN_SAFE.fullmatch(domain):
        raise RefusalError([Issue("/domain", reasons.INVALID_VALUE, "domain must be 1..64 ASCII [A-Za-z0-9._:-] characters")])
    return domain.encode("ascii"), salt_hex.encode("ascii")


def salted_commitment(data: bytes, salt_hex: str, *, domain: str = "comuvia-commit-v1") -> str:
    """Compute a domain-separated salted SHA-256 commitment over exact bytes ``data``.

    Encoding: ``SHA-256(ASCII(domain) || 0x00 || ASCII_LOWER_HEX_64(salt) || 0x00 || data)``.
    """
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise RefusalError([Issue("/data", reasons.INVALID_TYPE, "data must be bytes")])
    dom_b, salt_b = _check_salt_and_domain(salt_hex, domain)
    h = hashlib.sha256()
    h.update(dom_b)
    h.update(b"\x00")
    h.update(salt_b)
    h.update(b"\x00")
    h.update(bytes(data))
    return "sha256:" + h.hexdigest()


def verify_salted_commitment(
    commitment: str,
    data: bytes,
    salt_hex: str,
    *,
    domain: str = "comuvia-commit-v1",
) -> bool:
    """Constant-time opening check for ``salted_commitment``."""
    if not isinstance(commitment, str) or not DIGEST_PATTERN.fullmatch(commitment):
        return False
    try:
        actual = salted_commitment(data, salt_hex, domain=domain)
    except RefusalError:
        return False
    return hmac.compare_digest(actual, commitment)


def salted_digest_commitment(target_digest: str, salt_hex: str, *, domain: str = "comuvia-sep-v2") -> str:
    """Compute canonical ``salted-sha256-v2`` commitment over a ``sha256:<64hex>`` digest.

    Encoding: ``SHA-256(ASCII(domain) || 0x00 || ASCII_LOWER_HEX_64(salt) || 0x00 || ASCII_LOWER_HEX_64(raw_hex))``.
    Prevents dictionary/guess confirmation against private manifest or input digests.
    """
    if not isinstance(target_digest, str) or not DIGEST_PATTERN.fullmatch(target_digest):
        raise RefusalError([Issue("/target_digest", reasons.MALFORMED_DIGEST, "expected 'sha256:' and 64 lowercase hex digits")])
    raw_hex = target_digest.split(":", 1)[1].encode("ascii")
    return salted_commitment(raw_hex, salt_hex, domain=domain)


def verify_salted_digest_commitment(
    commitment: str,
    target_digest: str,
    salt_hex: str,
    *,
    domain: str = "comuvia-sep-v2",
) -> bool:
    """Constant-time opening check for ``salted_digest_commitment``."""
    if not isinstance(commitment, str) or not DIGEST_PATTERN.fullmatch(commitment):
        return False
    try:
        actual = salted_digest_commitment(target_digest, salt_hex, domain=domain)
    except RefusalError:
        return False
    return hmac.compare_digest(actual, commitment)


# ------------------------------------------------------------------ RFC 6962 Merkle trees


def _leaf_bytes(data: bytes) -> bytes:
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise RefusalError([Issue("/leaf", reasons.INVALID_TYPE, "Merkle leaf must be bytes")])
    return hashlib.sha256(b"\x00" + bytes(data)).digest()


def _node_bytes(left: bytes, right: bytes) -> bytes:
    return hashlib.sha256(b"\x01" + left + right).digest()


def _largest_power_of_two_less_than(n: int) -> int:
    k = 1
    while (k << 1) < n:
        k <<= 1
    return k


def _mth(leaf_hashes: Sequence[bytes]) -> bytes:
    n = len(leaf_hashes)
    if n == 0:
        return hashlib.sha256(b"").digest()
    if n == 1:
        return leaf_hashes[0]
    k = _largest_power_of_two_less_than(n)
    return _node_bytes(_mth(leaf_hashes[:k]), _mth(leaf_hashes[k:]))


def _audit_path(index: int, leaf_hashes: Sequence[bytes]) -> list[bytes]:
    n = len(leaf_hashes)
    if n <= 1:
        return []
    k = _largest_power_of_two_less_than(n)
    if index < k:
        return _audit_path(index, leaf_hashes[:k]) + [_mth(leaf_hashes[k:])]
    return _audit_path(index - k, leaf_hashes[k:]) + [_mth(leaf_hashes[:k])]


def merkle_leaf_hash(data: bytes) -> str:
    """RFC 6962 domain-separated leaf hash ``SHA-256(0x00 || data)``."""
    return "sha256:" + _leaf_bytes(data).hex()


def merkle_root(leaves: Iterable[bytes]) -> str:
    """RFC 6962 Merkle Tree Hash (MTH) over an ordered sequence of byte leaves."""
    hashes = [_leaf_bytes(item) for item in leaves]
    return "sha256:" + _mth(hashes).hex()


def merkle_inclusion_proof(leaves: Sequence[bytes], index: int) -> dict:
    """Build an RFC 6962 inclusion proof for ``leaves[index]``."""
    items = list(leaves)
    n = len(items)
    if not isinstance(index, int) or isinstance(index, bool) or index < 0 or index >= n:
        raise RefusalError([Issue("/index", reasons.OUT_OF_RANGE, f"index {index!r} out of range for {n} leaves")])
    hashes = [_leaf_bytes(item) for item in items]
    path = _audit_path(index, hashes)
    return {
        "scheme": MERKLE_SCHEME,
        "tree_size": n,
        "leaf_index": index,
        "leaf_hash": "sha256:" + hashes[index].hex(),
        "root": "sha256:" + _mth(hashes).hex(),
        "audit_path": ["sha256:" + h.hex() for h in path],
    }


def verify_merkle_inclusion_proof(leaf_data: bytes, proof: Mapping) -> bool:
    """Verify an RFC 6962 inclusion proof offline against ``leaf_data`` and ``proof['root']``."""
    if not isinstance(proof, Mapping) or proof.get("scheme") != MERKLE_SCHEME:
        return False
    tree_size = proof.get("tree_size")
    leaf_index = proof.get("leaf_index")
    root_str = proof.get("root")
    audit_path = proof.get("audit_path")
    if (
        not isinstance(tree_size, int) or isinstance(tree_size, bool) or tree_size < 1
        or not isinstance(leaf_index, int) or isinstance(leaf_index, bool) or not (0 <= leaf_index < tree_size)
        or not isinstance(root_str, str) or not DIGEST_PATTERN.fullmatch(root_str)
        or not isinstance(audit_path, list)
    ):
        return False
    try:
        node = _leaf_bytes(leaf_data)
    except RefusalError:
        return False
    expected_leaf = proof.get("leaf_hash")
    if expected_leaf is not None:
        if not isinstance(expected_leaf, str) or not hmac.compare_digest("sha256:" + node.hex(), expected_leaf):
            return False

    sibling_bytes: list[bytes] = []
    for entry in audit_path:
        if not isinstance(entry, str) or not DIGEST_PATTERN.fullmatch(entry):
            return False
        sibling_bytes.append(bytes.fromhex(entry.split(":", 1)[1]))

    # Reconstruct split directions top-down, then fold bottom-up.
    directions: list[str] = []  # "right" means sibling is on the right; "left" means sibling is on the left
    lo, size = leaf_index, tree_size
    while size > 1:
        k = _largest_power_of_two_less_than(size)
        if lo < k:
            directions.append("right")
            size = k
        else:
            directions.append("left")
            lo -= k
            size -= k
    if len(directions) != len(sibling_bytes):
        return False

    for direction, sibling in zip(reversed(directions), sibling_bytes):
        node = _node_bytes(node, sibling) if direction == "right" else _node_bytes(sibling, node)
    return hmac.compare_digest("sha256:" + node.hex(), root_str)


# ------------------------------------------------------------------ Tiered projection & egress scan


def scan_egress(
    payload: bytes | str | Mapping | Iterable,
    forbidden_tokens: Iterable[str],
    *,
    case_sensitive: bool = False,
    redact_matches: bool = False,
) -> list[dict]:
    """Scan bytes, text, or JSON data for caller-supplied forbidden tokens before export."""
    if isinstance(payload, (bytes, bytearray, memoryview)):
        raw_text = bytes(payload).decode("utf-8", errors="replace")
    elif isinstance(payload, str):
        raw_text = payload
    else:
        raw_text = canonicalize(payload).decode("utf-8")

    haystack = raw_text if case_sensitive else raw_text.lower()
    findings: list[dict] = []
    for idx, token in enumerate(forbidden_tokens):
        if not isinstance(token, str) or not token:
            continue
        needle = token if case_sensitive else token.lower()
        count = haystack.count(needle)
        if count > 0:
            findings.append({
                "token_index": idx,
                "token": "<redacted>" if redact_matches else token,
                "count": count,
            })
    return findings


def project_records(
    records: Iterable[Mapping],
    *,
    omit_ids: Iterable[str] = (),
    redact_fields: Mapping[str, Iterable[str]] | None = None,
    withheld_reason: str = "tier_withheld",
    forbidden_tokens: Iterable[str] = (),
    case_sensitive: bool = False,
) -> dict:
    """Derive a filtered projection from a private record set and run an egress token scan.

    Records whose ``id`` is in ``omit_ids`` are excluded from the projection. For remaining
    records, any top-level fields named under ``redact_fields[record_id]`` or
    ``redact_fields["*"]`` are replaced with ``{"withheld": withheld_reason}``.
    Finally runs ``scan_egress`` over the projected canonical bytes; ``ok`` is ``False`` if
    any forbidden token survives.
    """
    omit_set = set(omit_ids)
    redactions = {k: tuple(v) for k, v in (redact_fields or {}).items()}
    projected: list[dict] = []
    omitted: list[str] = []

    for body in records:
        rid = str(body.get("id", ""))
        if rid in omit_set:
            omitted.append(rid)
            continue
        item = copy.deepcopy(dict(body))
        targets = set(redactions.get("*", ())) | set(redactions.get(rid, ()))
        for field in sorted(targets):
            if field in item:
                item[field] = {"withheld": withheld_reason}
        projected.append(item)

    egress_findings = scan_egress(projected, forbidden_tokens, case_sensitive=case_sensitive)
    return {
        "ok": len(egress_findings) == 0,
        "projected_count": len(projected),
        "omitted_ids": sorted(set(omitted)),
        "records": projected,
        "egress_findings": egress_findings,
    }


__all__ = [
    "MERKLE_SCHEME",
    "SALTED_COMMITMENT_SCHEME",
    "SALTED_DIGEST_SCHEME",
    "merkle_inclusion_proof",
    "merkle_leaf_hash",
    "merkle_root",
    "project_records",
    "salted_commitment",
    "salted_digest_commitment",
    "scan_egress",
    "verify_merkle_inclusion_proof",
    "verify_salted_commitment",
    "verify_salted_digest_commitment",
]
