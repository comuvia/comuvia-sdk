"""What foreglass 0.3 implements, and what it deliberately does not."""

from __future__ import annotations


def capabilities() -> dict:
    """A truthful capability statement. Unsupported operations have no method at all."""
    return {
        "implemented": {
            "explicit_read": "PublicClient fetches only the documented public artifacts, bounded, https-only, on request",
            "exact_byte_intake": "SnapshotArchive retains exact bytes and moves the accepted snapshot only after verification",
            "lane_catalog": "LaneCatalog: typed, read-only view of published lane fields with their declared meanings",
            "readings": "read_reading and check_reading_freshness type macroeconomic / market-conditions index readings "
                        "with caveats, leg_freshness, oldest_leg_through and freeze-hold/staleness checks; never forecasts or probabilities",
            "normalization": "normalize maps binary lanes with a pinned qid to comuvia question and forecast records",
            "sealed_record_verification": "foreglass.verify (python -m foreglass.verify <folder>) checks a published sealed record set "
                                          "offline: .sha256 sidecars (a .ots.sha256 holds the stamped file's digest), the ledger and "
                                          "corrections chains, the frozen copy, the digest each .ots proof commits to, the files the "
                                          "closing entries name by digest and the pre-registered order; it writes comuvia assessment "
                                          "records and a plain-text report",
            "proof_parsing": "OpenTimestamps proofs are parsed from their bytes: header digest, operations, attestation tags, "
                             "Bitcoin block heights and the merkle root each attestation commits to",
            "held_commitment_v2_verification": "foreglass.verify.verify_held_commitment_v2 recomputes a released lane's salted "
                                               "comuvia.held-lane-commitment/v2 SHA-256 commitment from its seal_reveal offline",
            "radar_state": "foreglass.radar verifies radar_state.json canonical SHA-256 self-hashes offline and returns frozen "
                           "read-only observations (is_forecast=False, probability=None)",
            "open_data_fed_sloos": "foreglass.open_data verifies /open-data/catalog.json v2 digests (JSON, CSV, Parquet and "
                                   "companion tables) and types Pack #17 Fed SLOOS observations offline, rejecting uncleaned "
                                   "-9999 sentinels (is_forecast=False, probability=None)",
        },
        "unsupported": {
            "custom_execution": "there is no custom-forecast or model-execution endpoint; the published files are the interface",
            "mcp": "no MCP server exists or is offered",
            "submission": "nothing is uploaded or submitted",
            "outcome_normalization": "outcome fields are recognized but not normalized",
            "interval_and_point_lanes": "comuvia 0.1 has no record type for interval or point outputs",
            "bitcoin_verification": "attestations are listed, never checked against the Bitcoin block chain or a calendar; "
                                    "the report names the two commands a reader runs for that; timestamp assurance stays unavailable",
            "signatures": "no signature is made or checked",
        },
        "network": "no request on import or construction; each read is an explicit call; verification makes none",
    }
