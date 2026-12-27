# Release 0.1.6: `comuvia`

This directory identifies the `comuvia` 0.1.6 build recipe and shows how to rebuild and verify the distributions. `foreglass` is published on its own release line ([`release/0.3.0`](../0.3.0/README.md); `comuvia>=0.1.0,<0.2`).

| File | Content |
|---|---|
| `SHA256SUMS` | Added upon owner approval; lists the approved SHA-256 digests of the two `comuvia` 0.1.6 distributions, and nothing else |
| [`BUILD.md`](BUILD.md) | The build recipe, unchanged from 0.1.0 to 0.1.5, and the pre-upload check |
| [`build-constraints.txt`](build-constraints.txt) | The build backend, `flit_core` 3.12.0, pinned by version and wheel hash (byte-identical to 0.1.0–0.1.5's) |

## What changed

`comuvia` 0.1.6 is a strictly additive `0.1` release: all `comuvia/0.1` JSON Schemas, record digests, the `comuvia-store/1` storage layout, `binary-brier-v1` scoring, `org.comuvia.dependencies/v1`–`v3`, `edition-review/1`, `org.comuvia.citation-hygiene/v1`, `org.comuvia.amendment/v1`, and every existing issue code are unchanged.

- **Checks after a correction (`comuvia.affected_checks`, `comuvia.checks`):** Read-only `affected_checks(records, changed, *, contents=None)` traces `assessment` pins from a corrected record and reports `affected`, `unaffected`, or `unknown` with quote-level status (`changed`, `ambiguous`, `unscoped`, `context_changed`, or `unchanged`), without needing extra dependency tracking records.
- **Claim support (`comuvia.profiles.claim_support`, `org.comuvia.claim-support/v1`):** Compares labelled dates, amounts, and numbers between statements and evidence quotes (`fact_differs`, `fact_not_in_evidence`, `fact_not_comparable`), records statement `basis` and `true_as_of` / `valid_until` expiry, and checks `evidence_roles` (`supports`, `contradicts`, `context`, `none_found`) for verdict conflicts without altering verdicts.
- **Text cleaning and page evidence (`comuvia.clean_text`, `comuvia.TEXT_CLEANING`, `comuvia.profiles.page_evidence`, `org.comuvia.page-evidence/v1`):** Fixed cross-platform whitespace rule (`comuvia.text-cleaning/1`) for quotes spanning line breaks, plus page labels, file/image/raw-text digests, `0..10000` integer bounding rectangles on page images, reader notes, filing state, and `redacted_copy_of` links.
- **Incremental store rebuilds (`comuvia.plan_rebuild`, `comuvia.apply_rebuild`):** Compares freshly built first revisions against a `RecordStore`, plans `new`, `revised`, and `unchanged` steps with cascaded pins, validates every planned record before writing, and appends zero bytes on an unchanged rebuild.
- **Public traversal helpers and CLI parity (`comuvia.identity`, `comuvia.cli`):** Promotes `iter_references` and strict RFC 6901 `resolve_pointer` to the public API and exposes `affected-checks`, `store rebuild [--apply]`, `clean-text`, `schema list` / `schema show`, `bundle report`, and `bundle export` on the `comuvia` CLI.
- **Verification Reports and ecosystem exports (`comuvia.report`, `comuvia.export`):** `verification_report()` and `render_markdown()` produce structured Procedures & Findings reports (JSON or Markdown; explicitly not a certification or legal opinion); `export_prov_json()` and `export_in_toto()` export validated `comuvia/0.1` bundles losslessly to W3C PROV-JSON and in-toto Statement v1.
- **Offline `.ots` caller-header verification and commitments (`comuvia.ots`, `comuvia.commitments`):** `ots.verify_against_headers` (`comuvia verify --ots ... --block-headers ...`) checks computed Merkle roots offline against caller-supplied block headers (`caller_header_verified` / `proof_header_mismatch`); `comuvia.commitments` adds constant-time salted SHA-256 commitments (`salted-sha256-v1`/`v2`), RFC 6962 Merkle roots and inclusion proofs, tiered `withheld` record projection (`project_records`), and egress token scanning (`scan_egress`).

See the [`comuvia` changelog](../../packages/comuvia/CHANGELOG.md) and Tutorials [M](../../documentation/tutorials/M-following-a-correction-to-its-checks.md), [N](../../documentation/tutorials/N-comparing-labelled-facts.md), [O](../../documentation/tutorials/O-scanned-pages-and-wrapped-lines.md), and [P](../../documentation/tutorials/P-rebuilding-into-the-same-store.md).

## What it is built from

| Package | Source directory | Git tree id of that directory at `v0.1.6` | Files |
|---|---|---|---|
| `comuvia` | `packages/comuvia` | `9b2d8e1df5f21a3804c9e938dc929655205a81cb` | `comuvia-0.1.6-py3-none-any.whl`, `comuvia-0.1.6.tar.gz` |

To check the release source after approval, compare `git rev-parse v0.1.6:packages/comuvia` with the table, rebuild from tag `v0.1.6` as in [`BUILD.md`](BUILD.md), and compare the files with `SHA256SUMS`.

## Verify a download before installing it

After release, do not let an installer fetch and build a package before its bytes are checked. Instead:

```sh
python -I tools/verify_download.py --index pypi --package comuvia --version 0.1.6 --out verified
```

Then install only from the verified file:

```sh
python -m pip install --no-index --no-deps verified/comuvia-0.1.6-py3-none-any.whl
```

Build a downloaded sdist only in an isolated step, with the same recipe, from a checkout of tag `v0.1.6`:

```sh
python -I tools/build_release.py wheel-from-sdist verified/comuvia-0.1.6.tar.gz --out rebuilt
```

## Tested platforms

Before release, the 0.1.6 files are installed from local files into fresh environments (`tools/package_smoke.py check`) with `comuvia` package tests (324 tests), `foreglass` 0.3.0's tests against `comuvia` 0.1.6 (122 tests), and tutorials A to H and J to P passing under the network-blocking audit hook. See [Python compatibility](../../documentation/architecture/python-compatibility.md).

## Dependencies and rights

As for [0.1.0](../0.1.0/README.md#dependencies-and-rights): no runtime dependencies, `flit_core` 3.12.0 to build, Apache License 2.0, and original synthetic test data.
