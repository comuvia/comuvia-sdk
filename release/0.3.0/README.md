# Release 0.3.0: `foreglass`

This directory identifies the `foreglass` 0.3.0 build recipe and shows how to rebuild and verify it. `foreglass` 0.3.0 succeeds `foreglass` 0.1.0 directly on PyPI, incorporating the unreleased `0.2.0` milestone alongside the `0.3.0` additions. `comuvia` is published on its own release line ([`release/0.1.6`](../0.1.6/README.md)); `foreglass` 0.3.0 requires `comuvia>=0.1.0,<0.2`, which `0.1.0` to `0.1.6` all satisfy.

| File | Content |
|---|---|
| `SHA256SUMS` | Added upon owner approval; lists the approved SHA-256 digests of the two `foreglass` 0.3.0 distributions, and nothing else |
| [`BUILD.md`](BUILD.md) | The build recipe, unchanged from 0.1.0, with `--release 0.3.0` named explicitly |
| [`build-constraints.txt`](build-constraints.txt) | The build backend, `flit_core` 3.12.0, pinned by version and wheel hash |

## What changed

`foreglass` 0.3.0 succeeds `0.1.0` directly and delivers:

- **Offline sealed-record and recipe-v2 commitment verification (unreleased `0.2.0` milestone folded in):** `foreglass.verify` (`verify_sealed_record`, `SealedRecordVerification`, `parse_proof`, `python -m foreglass.verify <folder>`) checks published sealed-record sets offline (sidecars, ledger and corrections hash chains, frozen `back_test_scored` prefix copy, `.ots` committed digests, named outputs, and pre-registered order) and emits `comuvia/0.1` records plus a plain-text report; `compute_held_commitment_v2` / `verify_held_commitment_v2` recompute released recipe-v2 salted held-lane commitments offline; catalog and reading helpers recognize `counts_basis`, `held_commitment`, `seal_reveal`, and `Reading.levels`; ships PEP 561 `foreglass/py.typed`.
- **Radar, Open-Data Catalog v2 / Fed SLOOS, reading freshness, and expanded `PublicClient` roles:** `radar_state.json` self-hash verification (`foreglass.radar`: `verify_radar_state`, `read_radar_state`, `RadarState`, `RadarIssuer`, `RadarTreasuryPoint`), Open-Data Catalog v2 JSON/CSV/Parquet and companion-table digest verification (`foreglass.open_data`: `find_catalog_dataset`, `verify_open_data_bytes`), Pack #17 Fed SLOOS sentinel-cleaned PIT observation panels (`verify_fed_sloos`, `read_fed_sloos`, `FedSloosPanel`, `is_forecast=False`, `probability=None`), offline reading staleness / oldest-leg carry / freeze-hold checks (`ReadingFreshness`, `check_reading_freshness`), and expanded `PublicClient.ARTIFACTS` roles plus `PublicClient.fetch_record(month, kind=...)`.
- **First-class offline `foreglass` console CLI (`foreglass.cli`, `[project.scripts] foreglass`):** Exposes `foreglass capabilities`, `verify`, `check-freshness`, `verify-radar`, `verify-open-data`, `verify-sloos`, and `verify-commitment` (all supporting `--json`, zero network calls).

Normalization is unchanged. See the [`foreglass` changelog](../../packages/foreglass/CHANGELOG.md).

## What it is built from

| Package | Source directory | Git tree id of that directory at `foreglass-v0.3.0` | Files |
|---|---|---|---|
| `foreglass` | `packages/foreglass` | `18dafaa8b4792f99fd482de1d6055f1b43312ae0` | `foreglass-0.3.0-py3-none-any.whl`, `foreglass-0.3.0.tar.gz` |

## Verify a download before installing it

```sh
python -I tools/verify_download.py --index pypi --package foreglass --version 0.3.0 --out verified
python -I tools/verify_download.py --index pypi --package comuvia --version 0.1.6 --out verified
python -m pip install --no-index --no-deps verified/comuvia-0.1.6-py3-none-any.whl verified/foreglass-0.3.0-py3-none-any.whl
```

## Tested platforms

Before release, the 0.3.0 files are installed from local files into fresh environments (`tools/package_smoke.py check`) with `foreglass` package tests (122 tests), `comuvia` 0.1.6 tests (324 tests), and tutorials A to H and J to P passing under the network-blocking audit hook. See [Python compatibility](../../documentation/architecture/python-compatibility.md).

## Dependencies and rights

As for [0.1.0](../0.1.0/README.md#dependencies-and-rights): `foreglass` depends only on `comuvia`; `flit_core` 3.12.0 builds it; Apache License 2.0; original synthetic test data.
