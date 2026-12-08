# Release 0.1.5: `comuvia`

This directory identifies the `comuvia` 0.1.5 build recipe and shows how to rebuild and verify the distributions. `foreglass` was not re-released by this line: 0.1.0 remains compatible without re-upload (`comuvia>=0.1.0,<0.2`).

| File | Content |
|---|---|
| [`SHA256SUMS`](SHA256SUMS) | The approved SHA-256 digests of the two `comuvia` 0.1.5 distributions |
| [`BUILD.md`](BUILD.md) | The build recipe, unchanged from 0.1.0 to 0.1.4, and the pre-upload check |
| [`build-constraints.txt`](build-constraints.txt) | The build backend, `flit_core` 3.12.0, pinned by version and wheel hash (byte-identical to 0.1.0–0.1.4's) |

## What changed

`comuvia` 0.1.5 is a strictly additive `0.1` release: all `comuvia/0.1` JSON Schemas, record digests, the `comuvia-store/1` storage layout, `binary-brier-v1` scoring, `org.comuvia.dependencies/v1`–`v3`, `edition-review/1`, `org.comuvia.citation-hygiene/v1`, and every existing issue code are unchanged.

- **Post-release amendments and remediation (`comuvia.profiles.amendment`, `org.comuvia.amendment/v1`):**
  - **Boundary with `edition-review/1`:** `edition-review/1` governs pre-release approval (both for published editions and for the text of each post-release amendment itself); `org.comuvia.amendment/v1` governs post-release span targeting, typed kind/disposition lifecycle, and append-only multi-destination observation receipts.
  - **Target shapes (`dependencies/v3` stays closed):** `edition-amendment/1` targets either a pinned `source_assertion` (checked via `check_selector(..., media_duration=..., timed_segments=...)`, covering audiovisual `media_time` spans) or a pinned deliverable plus an existing `org.comuvia.dependencies/v3` structured selector (`json_pointer`, `text_quote`, `byte_range`, `line_range`, `table_cell`, `document_span`).
  - **Typed kinds, dispositions, and field rules:** `VALID_KIND_DISPOSITIONS` enforces `clarification` (`addendum_only`, `scope_boundary` forbidden), `scope_note` (`addendum_only`, non-empty `scope_boundary` required), `erratum` (`addendum_only` or `supersede_required`), and `retraction` (`supersede_required` only). Optional fields must be omitted rather than `null`; `required_destinations` must be a non-empty sorted unique subset of target `edition-review/1` destinations.
  - **Pre-receipt review & observation receipts:** Active amendments require an approved, current `edition-review/1` pinning them for all `required_destinations` with `decided_at <= observed_at` of every `"recorded"` receipt (`unreviewed_amendment` otherwise). Receipts record `observed_at` and `observed_by` (never `verified_at` or `"verified"`), pin an `observation_snapshot` (retained bytes or explicit unretained marker) for `"recorded"` and `"missing"`, chain updates via `predecessor` or `supersedes`, re-open `remediation_pending` on `"missing"`, and support withdrawal (`status: "withdrawn"`), waivers (`waiver_reason`, `waived_by`), and clearing `supersede_required` into `"superseded"`.
- **Whole-bundle verification and CLI:** `verify_bundle(..., check_profiles=True)` validates amendment and remediation shapes, pins, review approval, and selectors when present; `comuvia bundle amendments <target> [--review-id <id>] [--content-map <map>] [--require-remediated]` reports deterministic status.

See the [`comuvia` changelog](../../packages/comuvia/CHANGELOG.md) and [Tutorial L](../../documentation/tutorials/L-post-release-amendments.md).

## What it is built from

| Package | Source directory | Git tree id of that directory at `v0.1.5` | Files |
|---|---|---|---|
| `comuvia` | `packages/comuvia` | `45797a9349ecfc26dad3b93ab0a097ede975caa8` | `comuvia-0.1.5-py3-none-any.whl`, `comuvia-0.1.5.tar.gz` |

To check the release source, compare `git rev-parse v0.1.5:packages/comuvia` with the table. Later commits on `main` may change files that the source distribution includes, so check out tag `v0.1.5`, rebuild as in [`BUILD.md`](BUILD.md) and compare the files with `SHA256SUMS`.

| File | SHA-256 | Bytes |
|---|---|---|
| `comuvia-0.1.5-py3-none-any.whl` | `f94258b9e3b2eed6ea0416b694fb4167ca8fa83611c9b7cdf95523176e440c7e` | 121,592 |
| `comuvia-0.1.5.tar.gz` | `78f74df185353033ef996b501015e1817d735443284ba7a2c5b43e4a5a774087` | 189,738 |

## Verify a download before installing it

Do not let an installer fetch and build a package before its bytes are checked. Instead:

```sh
python -I tools/verify_download.py --index pypi --package comuvia --version 0.1.5 --out verified
```

This reads `https://pypi.org/pypi/comuvia/0.1.5/json` and downloads the listed wheel and sdist as raw bytes. It writes them to `verified/` only if each file's SHA-256 equals both the digest the index declares and the digest in `SHA256SUMS`. It installs and builds nothing. Use `--index testpypi` for TestPyPI.

Then install only from the verified file:

```sh
python -m pip install --no-index --no-deps verified/comuvia-0.1.5-py3-none-any.whl
```

To use `foreglass` with it, verify `foreglass` 0.1.0 as described in [release 0.1.0](../0.1.0/README.md#verify-a-download-before-installing-it), into the same directory, and install both wheels from it with `--no-index`.

Build a downloaded sdist only in an isolated step, with the same recipe, from a checkout of tag `v0.1.5`:

```sh
python -I tools/build_release.py wheel-from-sdist verified/comuvia-0.1.5.tar.gz --out rebuilt
```

This fails unless the wheel built from the sdist equals the approved wheel.

## Tested platforms

Before release, the 0.1.5 files are installed from local files into fresh environments (`tools/package_smoke.py check`) across CPython 3.11, 3.12, and 3.13 with `comuvia` package tests (170 tests), `foreglass` 0.1.0's tests against `comuvia` 0.1.5 (39 tests), and tutorials A to H, J, K, and L passing under the network-blocking audit hook. See [Python compatibility](../../documentation/architecture/python-compatibility.md).

## Dependencies and rights

As for [0.1.0](../0.1.0/README.md#dependencies-and-rights): no runtime dependencies, `flit_core` 3.12.0 to build, Apache License 2.0, and original synthetic test data.
