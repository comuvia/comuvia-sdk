# foreglass

An explicit, bounded reader for the **existing public ForeGlass global economy data research, macroeconomic analysis and simulation artifacts**. It retains their exact bytes and turns into `comuvia` records only what those artifacts declare (macroeconomic, sovereign-fiscal and public-domain statistical observations; never agency credit ratings, micro-prudential supervisory scores or investment advice). Its `verify` module checks a published **sealed forecast record** offline: sidecars, the ledger chain, the frozen copy, the digests the OpenTimestamps proofs commit to, named outputs and order.

Version 0.3.0 · Apache-2.0 · Python 3.11–3.13 · PEP 561 typed (`py.typed`) · depends only on `comuvia>=0.1.0,<0.2` · no network request on import, construction or verification.

There is no ForeGlass API server, MCP server or custom-forecast endpoint: the published files *are* the interface.

## Install

```sh
pip install foreglass
```

This also installs its only dependency, `comuvia`. Importing or constructing anything makes no network request.

## First steps, offline

Read a synthetic ForeGlass-format ledger from the [source repository](https://github.com/comuvia/comuvia-sdk), from its root:

```sh
git clone https://github.com/comuvia/comuvia-sdk
cd comuvia-sdk
```

```python
import pathlib
import foreglass

source = pathlib.Path("fixtures/synthetic/foreglass-ledger/source")
files = {
    "ledger": (source / "ledger.json").read_bytes(),
    "archive_index": (source / "ledger-archive-index.json").read_bytes(),
}
archive = foreglass.SnapshotArchive.create("./foreglass-snapshots")
result = archive.intake(foreglass.replay_bundle(files), declared_roles=list(files))
print(result.verified, result.accepted)     # True False: a replay is never accepted as live
report = foreglass.normalize(archive.load(result.snapshot_id), recorded_at="2026-09-25T00:00:00Z").report
print(report["mapped"]["questions"], report["mapped"]["forecasts"], report["evaluation"]["counts"]["eligible"])  # 7 8 0
```

[Tutorial C](https://github.com/comuvia/comuvia-sdk/blob/main/documentation/tutorials/C-reading-foreglass-honestly.md) walks through the same fixture and checks every value it states: `python documentation/tutorials/tutorial_c_foreglass.py --fixtures fixtures/synthetic --work ./tutorial-c`.

## Verify a published sealed record, offline

Save the published files of a sealed forecast record into one folder: the sidecars (`<file>.sha256`, and the `<file>.ots.sha256` that the stamping tool writes beside each proof), the ledger (`<record>.ledger.jsonl`), its frozen copy (`<record>.ledger.scored.jsonl`), the corrections log, the `.ots` proofs and any output files. Then:

```sh
python -m foreglass.verify ./record-files
```

Add `--record-digest <the sealed record's sha256>` when no sidecar of the record is among the files.

It checks every sidecar: a `<file>.sha256` against the SHA-256 of `<file>`, and a `<file>.ots.sha256`, which holds the digest of the stamped `<file>` (not of the proof), against that digest and the digest the proof commits to. It checks the ledger chain (`previous_sha256` from the record digest, then from each previous line's bytes), naming any break by line; the frozen copy as a byte prefix of the ledger through the `back_test_scored` entry and no further; the digest each `.ots` proof commits to; the files that the closing entries (`back_test_scored`, the variant's closing entry, and `agreement`) name by digest in their `files` block, where they are present (absent ones are listed as unverified, and no other member, such as a `ran_on` block, is read as an output); and the pre-registered order: declaration, first check, one back-test, one first variant, then later entries (including at most one un-interleaved `agreement_started` / `agreement` pair), where a check may recur only at another `implementation_id`. The sealed record file itself need not be published: its digest comes from its sidecars or `--record-digest`, and every check runs against what is published. In Python, `from foreglass.verify import verify_sealed_record`; `import foreglass` does not import the verifier.

OpenTimestamps attestations are parsed and listed with their Bitcoin block heights and merkle roots, **never verified against Bitcoin**: the report prints the two commands a reader runs for that (an OpenTimestamps client, and a block explorer's merkle root for the named block). Where the record's order rests on a calendar's receipt that bytes cannot prove, the line says *stated by the record*.

The outputs are written beside the inputs: `foreglass-verify.records.jsonl` (`comuvia/0.1` `resource_snapshot`, `source_assertion` and `assessment` records, one assessment per check) and `foreglass-verify.report.txt` (one line per check and a verdict). Exit code 0 means every byte check holds. It says nothing about the forecast's quality, and no network request is made.

## Capabilities

| Capability | What it does | API |
|---|---|---|
| Explicit reads | Fetches only the documented artifacts: the verification ledger and its `.ots` proof, the ledger archive index and archive files named in it, ForeGlass's daily Market conditions index (`readings/fragility/latest.json`) and approximate country indicators (`readings/fragility/countries.json`), `/radar/data/radar_state.json`, `/open-data/catalog.json` and documented Open-Data JSON packs (including Pack #17 Fed SLOOS), `/record/index.json` and monthly `/record/YYYY-MM/{record.json,issue.public.json}` via `fetch_record()`, education JSON artifacts, and `/feed.xml`. https only; host and port allow-lists; at most 3 re-checked redirects; a 4 MiB streamed cap; connect/read timeouts and a total per-artifact deadline; a body shorter than its declared length is an incomplete response; at most 2 retries on network errors, 429 or 5xx, with `Retry-After` capped; no cookies, credentials or telemetry | `PublicClient`, `ARTIFACTS` |
| Exact-byte intake | Retains each artifact's exact bytes with URLs, status, fetch time, length and SHA-256. The accepted snapshot moves atomically only after verification. Every failure is named and leaves the accepted snapshot untouched. Replays are `synthetic` and never accepted as live | `SnapshotArchive`, `replay_bundle` |
| Lane catalog & reading freshness | A typed, read-only view with declared field meanings: `lo`/`hi` have no coverage level, `due` is a grading date, `sealed_at` has no time of day, and `built` is not a publication time. Truncation is flagged by a labelled length heuristic. `read_reading` retains published `levels`, `regime`, `provisional`, `leg_freshness`, `staleness` (`oldest_leg_through`) and `status`; `check_reading_freshness` detects stale blobs, baked fallbacks, carried oldest legs or explicit freeze holds offline. Readings, the Market conditions index included, are never forecasts or probabilities | `LaneCatalog`, `Lane`, `FIELD_MEANINGS`, `Reading`, `ReadingFreshness`, `read_reading`, `check_reading_freshness` |
| Honest normalization | Binary lanes with a pinned `qid` become one `question` per `qid` and one `forecast` per lane. Provider text is used verbatim. The information cutoff, target period, deadlines, vintage, model version and any missing unit are explicit unknowns; `issued_at` has day precision; caveats and units are preserved. Interval, point and blank-`qid` lanes are not mapped, each with a named reason | `normalize` |
| Sealed record verification | Checks a folder of published sealed-record files offline: sidecars (a `.ots.sha256` holds the stamped file's digest), the ledger and corrections chains (any break named by line), the frozen copy as a byte prefix through `back_test_scored`, each `.ots` proof's committed digest against its target or the declared record digest, the files the closing entries name by digest, and the pre-registered order. Writes `comuvia` snapshot, assertion and assessment records and a plain-text report beside the inputs | `foreglass.verify.verify_sealed_record`, `foreglass.verify.SealedRecordVerification`, `python -m foreglass.verify` |
| Proof parsing | Reads an OpenTimestamps proof's header, operations and attestations: tags, Bitcoin block heights, calendar URIs and the merkle root each attestation commits to. Nothing is checked against Bitcoin or a calendar | `foreglass.verify.parse_proof` |
| Salted held-lane commitment verification | Recomputes a released lane's salted recipe-v2 commitment (`comuvia.held-lane-commitment/v2`) offline from its `seal_reveal`, checks canonical core JSON and public row fields, and refuses unsalted `core_sha256` leaks on held rows | `foreglass.verify.compute_held_commitment_v2`, `foreglass.verify.verify_held_commitment_v2` |
| Radar state & Open-Data verification | Offline canonical SHA-256 self-hash verification and frozen typed observations for `radar_state.json` (`foreglass.radar_state.v1`), plus `/open-data/catalog.json` v2 JSON/CSV/Parquet digest checks and Pack #17 Fed SLOOS (`foreglass.open-data-fed-sloos/v1`) sentinel-cleaned PIT panels (`is_forecast=False`, `probability=None`) | `verify_radar_state`, `read_radar_state`, `find_catalog_dataset`, `verify_open_data_bytes`, `verify_fed_sloos`, `read_fed_sloos` |
| Console CLI | First-class offline `foreglass` command-line entrypoint (`--json` supported on all verification subcommands; zero network calls) | `foreglass capabilities`, `foreglass verify`, `foreglass check-freshness`, `foreglass verify-radar`, `foreglass verify-open-data`, `foreglass verify-sloos`, `foreglass verify-commitment` |
| Statement of scope | What is implemented and what is not | `capabilities()` |

**Not supported**, with no method for any of them: custom execution, MCP, submission or upload, outcome normalization, interval or point lanes, verification of attestations against Bitcoin or a calendar (they are listed, never checked), and signatures.

## What to expect from the live artifacts

For the current public ledger shape, **0 forecasts are eligible** for scoring. The published file declares no information cutoff, target period or forecast deadline, so every mapped forecast is excluded by name (`missing_required_time`, `incomplete_question`, and others). This describes the published metadata, not forecast quality. A replay of the 2026-09-24 public ledger maps 78 forecasts in 11 questions: 299 interval and point lanes are not mapped, and 4 lanes have a blank `qid`.

```python
import datetime, foreglass

client = foreglass.PublicClient()                       # no request yet
bundle = client.fetch_bundle(["ledger", "archive_index"])   # explicit network reads
archive = foreglass.SnapshotArchive.create("./foreglass-snapshots")
result = archive.intake(bundle, declared_roles=["ledger", "archive_index"])
now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
report = foreglass.normalize(archive.accepted(), recorded_at=now).report
print(report["mapped"], report["not_mapped"].keys(), report["evaluation"]["counts"])
```

## Provider fields and outcome keys

The publisher has not documented outcome field names; they were checked on 2026-09-24. Until it does:

- 0.1.0 recognizes a **provisional** list of likely outcome key names (`outcome`, `graded_at`, `resolved_value` and similar). It reports them as `outcome_normalization_unsupported` and never interprets them.
- Every other unknown lane or top-level field is reported as `unrecognized_provider_field` and kept verbatim in the lane's raw mapping.

Neither kind of finding is fatal, and nothing is inferred from either.

On 2026-11-15 the public ledger (built 2026-11-10) carried an `outcome` object on 102 of its 525 lanes, and a top-level `counts_basis`. 0.3.0 (incorporating the unreleased 0.2.0 milestone) recognizes `counts_basis` as a top-level ledger field (zero top-level `unrecognized_provider_field` findings) and reports each lane `outcome` as `outcome_normalization_unsupported`. It keeps both verbatim and accepts the ledger. No forecast is scored from a published outcome.

## Limitations

- **What is not verified.** `.ots` proofs are parsed and their attestations listed, but never checked against Bitcoin or a calendar, so timestamp assurance stays `unavailable` in every `comuvia` record. A digest proves byte identity only, never a forecast's truth or quality. The sealed-record verifier checks integrity and order, not claims.
- **Question text.** It comes from the first lane of a `qid` that publishes both statement and criteria. If lanes differ, `text_varies_across_lanes` is recorded; nothing is merged.
- **Family ids** use a SHA-256 prefix of the provider's `gkey`. Question ids are an injective encoding of `qid`.
- **Timeout overshoot.** Reads are bounded by per-read timeouts and a total deadline. A single socket read can overshoot the deadline by at most the read timeout.

## Tests

The `tests/` directory in the source distribution runs offline against an installed pair of wheels, with `python -m unittest discover -s tests`. It uses a fake transport, a local TLS test server with a throwaway test CA (`tests/tls/`, test only), a synthetic ForeGlass-format fixture, and a made-up sealed record set with synthetic `.ots` bytes (`tests/sealed_record_fixture.py`); no byte of a real record is in the tests. `tests/test_verify_real_record.py` checks a copy of a real published record set only when `FOREGLASS_SEALED_RECORD_COPY` names a folder holding it, and skips otherwise.

## Source, issues and security

- Source, release checksums and build recipe: [github.com/comuvia/comuvia-sdk](https://github.com/comuvia/comuvia-sdk) ([`release/0.1.0`](https://github.com/comuvia/comuvia-sdk/tree/main/release/0.1.0), [`release/0.3.0`](https://github.com/comuvia/comuvia-sdk/tree/main/release/0.3.0))
- Issues: [github.com/comuvia/comuvia-sdk/issues](https://github.com/comuvia/comuvia-sdk/issues)
- Reporting a vulnerability: [SECURITY.md](https://github.com/comuvia/comuvia-sdk/blob/main/SECURITY.md)
