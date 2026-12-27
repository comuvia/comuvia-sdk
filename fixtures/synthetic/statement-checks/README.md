# Statement checks: a letter, the lease it describes and a corrected page

Status: valid `comuvia/0.1` records. References carry computed record digests, and `expected.json` records them. `tools/check_fixtures.py` recomputes every result, and [Tutorial M](../../../documentation/tutorials/M-following-a-correction-to-its-checks.md) walks through them.

## Provenance

Original synthetic content written for the Comuvia SDK. The people, the flat, the town and both documents are fictional. Locators use the reserved `example.org` domain and must never be dereferenced. Nothing is derived from a private or third-party source. Every record carries `data_origin: "synthetic"`.

## Files

| Path | Role |
|---|---|
| `source/letter.txt` | The letter. Four of its sentences are checked |
| `source/lease-page-1.txt`, `source/lease-page-1.r2.txt` | The lease page as first read, and as corrected: the rent is $950, not $900. Nothing else differs |
| `records/snap-…json` | Resource snapshots of the letter and of both readings of the lease page |
| `records/stmt-…json` | The four sentences of the letter, quoted word for word |
| `records/lease-…json` | The three lease sentences that three of them rest on |
| `records/check-…json` | One check (`assessment`) per sentence. `check-no-notice` records that nothing was found: its evidence list pins the sentence itself |
| `expected.json` | Content and record identity, and what `affected_checks` must report for the corrected page |

## What the correction does

| Check | Result | Why |
|---|---|---|
| `check-rent` | `changed` | The quoted sentence is no longer on the page |
| `check-start`, `check-deposit` | `unchanged` | Their sentences are still there, word for word |
| `check-no-notice` | `unaffected` | It does not rest on the lease |

Without the corrected bytes the three checks that rest on the lease are `unscoped`: the records alone cannot say which words changed.
