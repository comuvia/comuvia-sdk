# Comuvia evidence records and the ForeGlass reader

This repository holds two independently versioned Python distributions, maintained by Comuvia LLC:

| Package | Status | What it is |
|---|---|---|
| [`comuvia`](packages/comuvia/) | **0.1.6** on [PyPI](https://pypi.org/project/comuvia/0.1.6/), alpha · Apache-2.0 | Offline, provider-neutral evidence and prediction records: strict validation, RFC 8785 identity, public `iter_references`/`resolve_pointer` helpers, an append-only single-writer store with JSONL export, checkpoints and incremental rebuilds (`plan_rebuild`, `apply_rebuild`), packaged dependency/review/amendment/claim-support/page-evidence profiles, `affected_checks` correction walks, deterministic `clean_text` normalization, selection-aware impact with spreadsheet-cell and document-span selectors, citation hygiene, whole-bundle verification, Procedures & Findings verification reports (`verification_report`, `render_markdown`), lossless W3C PROV-JSON & in-toto v1 exports (`export_prov_json`, `export_in_toto`), detached OpenTimestamps proof parsing + offline caller-header verification (`verify_against_headers`), neutral salted commitments / RFC 6962 Merkle proofs / tiered egress projection (`comuvia.commitments`), full CLI parity, and binary evaluation with named exclusions and reproducible results. No runtime dependencies |
| [`foreglass`](packages/foreglass/) | **0.3.0** on [PyPI](https://pypi.org/project/foreglass/0.3.0/), alpha · Apache-2.0 | An optional reader, offline sealed-record/commitment/artifact verifier, and console CLI (`foreglass`) for the existing public ForeGlass global economy data research, macroeconomic analysis and simulation artifacts. It reads them explicitly and within bounds, retains exact bytes and normalizes only their declared semantics. For the current public ledger shape that honestly yields 0 eligible forecasts. Depends only on `comuvia>=0.1.0,<0.2` |

`comuvia` keeps free-form statements separate from their interpretations, and scores only explicitly eligible structured forecasts. It does not claim a truth score, independent timestamp assurance, predictive skill or an industry standard.

## Install

```sh
pip install comuvia      # the core library and the comuvia command
pip install foreglass    # the optional ForeGlass reader; also installs comuvia
```

Each package README has a short first example: [`comuvia`](packages/comuvia/README.md), [`foreglass`](packages/foreglass/README.md).

To check the files against the approved digests before installing anything, see [verify a download before installing it (`comuvia` 0.1.6)](release/0.1.6/README.md#verify-a-download-before-installing-it) and [`foreglass` 0.3.0](release/0.3.0/README.md#verify-a-download-before-installing-it) (for earlier releases, [release 0.1.5](release/0.1.5/README.md#verify-a-download-before-installing-it), [release 0.1.4](release/0.1.4/README.md#verify-a-download-before-installing-it), [release 0.1.3](release/0.1.3/README.md#verify-a-download-before-installing-it), [release 0.1.2](release/0.1.2/README.md#verify-a-download-before-installing-it), [release 0.1.1](release/0.1.1/README.md#verify-a-download-before-installing-it) and [release 0.1.0](release/0.1.0/README.md#verify-a-download-before-installing-it)).

## Documentation

- [Tutorial A: a source-linked statement, honestly excluded](documentation/tutorials/A-source-linked-statement.md)
- [Tutorial B: a declared-probability forecast, its outcome and a correction](documentation/tutorials/B-declared-probability-forecast.md)
- [Tutorial C: reading ForeGlass honestly](documentation/tutorials/C-reading-foreglass-honestly.md)
- [Tutorial D: declared dependencies and the impact of a correction](documentation/tutorials/D-dependencies-and-corrections.md)
- [Tutorial E: authoring and revising records](documentation/tutorials/E-authoring-and-revising-records.md)
- [Tutorial F: point-forecast error evidence](documentation/tutorials/F-point-forecast-error.md)
- [Tutorial G: reviewing an exact edition](documentation/tutorials/G-reviewing-an-exact-edition.md)
- [Tutorial H: checking a consumer's own pinned evaluation](documentation/tutorials/H-pinned-consumer-evaluation.md)
- [Tutorial J: packaged profiles, selection-aware impact and whole-bundle verification](documentation/tutorials/J-bundle-and-selection-impact.md)
- [Tutorial K: citation hygiene and deliverable selectors](documentation/tutorials/K-citation-hygiene-and-deliverable-selectors.md)
- [Tutorial L: post-release amendments and multi-destination remediation](documentation/tutorials/L-post-release-amendments.md)
- [Tutorial M: following a correction to the checks it touches](documentation/tutorials/M-following-a-correction-to-its-checks.md)
- [Tutorial N: comparing labelled facts](documentation/tutorials/N-comparing-labelled-facts.md)
- [Tutorial O: scanned pages and wrapped lines](documentation/tutorials/O-scanned-pages-and-wrapped-lines.md)
- [Tutorial P: rebuilding into the same store](documentation/tutorials/P-rebuilding-into-the-same-store.md)
- [Working with 0.1 records: details that surprise new users, and checking statements against sources](documentation/guides/working-with-0.1-records.md)
- [Record store: layout, lock, crash safety and limits](documentation/architecture/record-store.md)
- [Python compatibility and build tooling](documentation/architecture/python-compatibility.md)
- [Release 0.3.0 (`foreglass`): digests, build recipe and download verification](release/0.3.0/)
- [Release 0.1.6 (`comuvia`): digests, build recipe and download verification](release/0.1.6/)
- [Release 0.1.5: digests, build recipe and download verification](release/0.1.5/)
- [Release 0.1.4: digests, build recipe and download verification](release/0.1.4/)
- [Release 0.1.3: digests, build recipe and download verification](release/0.1.3/)
- [Release 0.1.2: digests, build recipe and download verification](release/0.1.2/)
- [Release 0.1.1: digests, build recipe and download verification](release/0.1.1/)
- [Release 0.1.0: digests, build recipe and download verification](release/0.1.0/)

## Releases

Dates are US Eastern. For example, 0.1.3 reached PyPI at 22:22 US Eastern on 2026-11-20, which is 03:22 UTC on 2026-11-21.

| Version | Published (US Eastern) | Packages | Source |
|---|---|---|---|
| 0.3.0 | 2026-12-27 | [`foreglass` 0.3.0](https://pypi.org/project/foreglass/0.3.0/) (succeeds `foreglass` 0.1.0; incorporates the unreleased `0.2.0` milestone) | Tag `foreglass-v0.3.0` |
| 0.1.6 | 2026-12-27 | [`comuvia` 0.1.6](https://pypi.org/project/comuvia/0.1.6/) | Tag `v0.1.6` |
| 0.1.5 | 2026-12-07 | [`comuvia` 0.1.5](https://pypi.org/project/comuvia/0.1.5/); `foreglass` unchanged at 0.1.0 | Tag `v0.1.5` |
| 0.1.4 | 2026-11-30 | [`comuvia` 0.1.4](https://pypi.org/project/comuvia/0.1.4/); `foreglass` unchanged at 0.1.0 | Tag `v0.1.4` |
| 0.1.3 | 2026-11-20 | [`comuvia` 0.1.3](https://pypi.org/project/comuvia/0.1.3/); `foreglass` unchanged at 0.1.0 | Tag `v0.1.3` |
| 0.1.2 | 2026-11-18 | [`comuvia` 0.1.2](https://pypi.org/project/comuvia/0.1.2/); `foreglass` unchanged at 0.1.0 | Tag `v0.1.2` |
| 0.1.1 | 2026-10-14 | [`comuvia` 0.1.1](https://pypi.org/project/comuvia/0.1.1/); `foreglass` unchanged at 0.1.0 | Tag `v0.1.1` |
| 0.1.0 | 2026-10-01 | [`comuvia` 0.1.0](https://pypi.org/project/comuvia/0.1.0/) and [`foreglass` 0.1.0](https://pypi.org/project/foreglass/0.1.0/) | Tag `v0.1.0` |

**Why the first commit looks older than the release.** The first public commit carries a fixed date, 2026-01-01T00:00:00Z, so that anyone can re-create it byte for byte from the same inputs. GitHub therefore shows it as months old, and in time zones west of UTC as 31 December 2025. The publication date is the PyPI upload date above. Later commits carry the real time at which they were made.

## Building and checking

The tools in `tools/` use the Python standard library only.

```sh
python -I tools/package_smoke.py build --out <new empty directory outside the checkout>
python -I tools/package_smoke.py check --dist <out>/dist --work <another empty directory> \
    --tutorials documentation/tutorials --fixtures fixtures/synthetic
```

`build` produces byte-reproducible wheels and sdists with the pinned release recipe and inspects their contents. `check` installs them from local files only, with no index, into fresh virtual environments, and runs the package tests, the tutorials and a CLI scenario with an audit hook that refuses network events.

Each release's exact files are rebuilt from its tag with its recipe: 0.1.0 from tag `v0.1.0` with [`release/0.1.0/BUILD.md`](release/0.1.0/BUILD.md), 0.1.1 from tag `v0.1.1` with [`release/0.1.1/BUILD.md`](release/0.1.1/BUILD.md), 0.1.2 from tag `v0.1.2` with [`release/0.1.2/BUILD.md`](release/0.1.2/BUILD.md), 0.1.3 from tag `v0.1.3` with [`release/0.1.3/BUILD.md`](release/0.1.3/BUILD.md), 0.1.4 from tag `v0.1.4` with [`release/0.1.4/BUILD.md`](release/0.1.4/BUILD.md), 0.1.5 from tag `v0.1.5` with [`release/0.1.5/BUILD.md`](release/0.1.5/BUILD.md), 0.1.6 from tag `v0.1.6` with [`release/0.1.6/BUILD.md`](release/0.1.6/BUILD.md), and `foreglass` 0.3.0 from tag `foreglass-v0.3.0` with [`release/0.3.0/BUILD.md`](release/0.3.0/BUILD.md). Later commits update the package changelogs, which the source distributions include, so only the tag reproduces a release's files. Releases are published only by the manually approved [release workflow](.github/workflows/release.yml), which uploads only files listed in that release's approved `SHA256SUMS` ([`release/0.1.0/SHA256SUMS`](release/0.1.0/SHA256SUMS), [`release/0.1.1/SHA256SUMS`](release/0.1.1/SHA256SUMS), [`release/0.1.2/SHA256SUMS`](release/0.1.2/SHA256SUMS), [`release/0.1.3/SHA256SUMS`](release/0.1.3/SHA256SUMS), [`release/0.1.4/SHA256SUMS`](release/0.1.4/SHA256SUMS), [`release/0.1.5/SHA256SUMS`](release/0.1.5/SHA256SUMS), and each subsequent release's [`release/0.1.6/`](release/0.1.6/) / [`release/0.3.0/`](release/0.3.0/) `SHA256SUMS`) and refuses any file whose digest differs.

## Contributing and security

Issues and small pull requests are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md). Report vulnerabilities privately, as described in [SECURITY.md](SECURITY.md).

## License

This repository is licensed under the [Apache License 2.0](LICENSE). Both distributions declare it in their package metadata (`License-Expression: Apache-2.0`). The fixtures are original synthetic data.
