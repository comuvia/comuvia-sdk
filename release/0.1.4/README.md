# Release 0.1.4: `comuvia`

This directory identifies the `comuvia` 0.1.4 build recipe and shows how to rebuild and verify the distributions. `foreglass` was not re-released by this line: 0.1.0 remains compatible without re-upload (`comuvia>=0.1.0,<0.2`).

| File | Content |
|---|---|
| `SHA256SUMS` | The approved SHA-256 digests of the two `comuvia` 0.1.4 distributions (written at release approval; until present, `build_release.py check`, `verify_download.py` and the release workflow refuse 0.1.4) |
| [`BUILD.md`](BUILD.md) | The build recipe, unchanged from 0.1.0 to 0.1.3, and the pre-upload check |
| [`build-constraints.txt`](build-constraints.txt) | The build backend, `flit_core` 3.12.0, pinned by version and wheel hash (byte-identical to 0.1.0's, 0.1.1's, 0.1.2's and 0.1.3's) |

## What changed

`comuvia` 0.1.4 is a strictly additive `0.1` release: all `comuvia/0.1` JSON Schemas, record digests, the `comuvia-store/1` storage layout, `binary-brier-v1` scoring, `org.comuvia.dependencies/v1` and `v2`, and every existing issue code are unchanged.

- **Deliverable selectors (`org.comuvia.dependencies/v3`):** two more structured `selection` kinds, `table_cell` (an A1 range in tabular JSON or CSV, with an optional `formula_sha256` pin) and `document_span` (a block of a JSON block map, or an anchored quote), built by `table_cell_selector()` and `document_span_selector()`, with `parse_a1_range()`. `impact(..., contents=...)` resolves them to `selection_status`.
- **Citation hygiene (`comuvia.profiles.citation_hygiene`, `org.comuvia.citation-hygiene/v1`):** `inspect_url()` finds AI-assistant referral parameters (with a referral-free `canonical_url`), chat-share links, bare homepages and an authority tier, offline. `check_citation_hygiene()` checks the profile's shape, locators, authority-tier and retention rules on claims, verbatim quotes against digest-verified bytes, and cited upstream sources that were not analysed (`cites`, `excerpt_of_upstream`, `upstream_disclosed`). The built-in tier table holds only public-sector suffixes; every other tier comes from the caller.
- **Whole-bundle verification:** `verify_bundle()` runs the hygiene check when a record carries the profile, or with `check_hygiene=True` (`comuvia bundle verify --citation-hygiene`), and reports error-severity findings as issues.

See the [`comuvia` changelog](../../packages/comuvia/CHANGELOG.md) and [Tutorial K](../../documentation/tutorials/K-citation-hygiene-and-deliverable-selectors.md).

## What it is built from

| Package | Source directory | Git tree id of that directory at `v0.1.4` | Files |
|---|---|---|---|
| `comuvia` | `packages/comuvia` | `29e8079604990a0afb97e25334bcdb90deeae28f` | `comuvia-0.1.4-py3-none-any.whl`, `comuvia-0.1.4.tar.gz` |

To check the release source, compare `git rev-parse v0.1.4:packages/comuvia` with the table. Later commits on `main` may change files that the source distribution includes, so check out tag `v0.1.4`, rebuild as in [`BUILD.md`](BUILD.md) and compare the files with `SHA256SUMS`.

| File | SHA-256 | Bytes |
|---|---|---|
| `comuvia-0.1.4-py3-none-any.whl` | `f941cd66872b803143536260ead6692c96fdf99fec565d2427e74c435600d51c` | 108,695 |
| `comuvia-0.1.4.tar.gz` | `bdc241f1bf0c5c7c5ff96c17b5b6f73fb25db14420864dadc45a0af99ea0aa66` | 166,891 |

## Verify a download before installing it

Do not let an installer fetch and build a package before its bytes are checked. Instead:

```sh
python -I tools/verify_download.py --index pypi --package comuvia --version 0.1.4 --out verified
```

This reads `https://pypi.org/pypi/comuvia/0.1.4/json` and downloads the listed wheel and sdist as raw bytes. It writes them to `verified/` only if each file's SHA-256 equals both the digest the index declares and the digest in `SHA256SUMS`. It installs and builds nothing. Use `--index testpypi` for TestPyPI. Before approval, the command refuses with `"release/0.1.4/SHA256SUMS is absent"`.

Then install only from the verified file:

```sh
python -m pip install --no-index --no-deps verified/comuvia-0.1.4-py3-none-any.whl
```

To use `foreglass` with it, verify `foreglass` 0.1.0 as described in [release 0.1.0](../0.1.0/README.md#verify-a-download-before-installing-it), into the same directory, and install both wheels from it with `--no-index`.

Build a downloaded sdist only in an isolated step, with the same recipe, from a checkout of tag `v0.1.4`:

```sh
python -I tools/build_release.py wheel-from-sdist verified/comuvia-0.1.4.tar.gz --out rebuilt
```

This fails unless the wheel built from the sdist equals the approved wheel.

## Tested platforms

Before release, the 0.1.4 files are installed from local files into fresh environments (`tools/package_smoke.py check`) with `comuvia` package tests, `foreglass` 0.1.0's tests against `comuvia` 0.1.4, and tutorials A to H, J and K passing under the network-blocking audit hook. See [Python compatibility](../../documentation/architecture/python-compatibility.md).

## Dependencies and rights

As for [0.1.0](../0.1.0/README.md#dependencies-and-rights): no runtime dependencies, `flit_core` 3.12.0 to build, Apache License 2.0, and original synthetic test data.
