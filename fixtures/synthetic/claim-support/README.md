# Claim support: a letter with a wrong date, and the lease that shows it

Status: valid `comuvia/0.1` records with the `org.comuvia.claim-support/v1` extension. References carry computed record digests, and `expected.json` records them. `tools/check_fixtures.py` recomputes every finding and every probe, and [Tutorial N](../../../documentation/tutorials/N-comparing-labelled-facts.md) walks through them.

## Provenance

Original synthetic content written for the Comuvia SDK. The people, the flat, the town and both documents are fictional. Locators use the reserved `example.org` domain and must never be dereferenced. Nothing is derived from a private or third-party source. Every record carries `data_origin: "synthetic"`.

## Files

| Path | Role |
|---|---|
| `source/letter.txt` | The letter. It says that the lease started on 4 March 2030 |
| `source/lease-page-1.txt` | The lease page. The term starts on 1 March 2030; the keys were handed over on 4 March 2030 |
| `records/stmt-…json` | Five sentences of the letter, with a basis and, on three of them, a labelled fact |
| `records/lease-…json` | Four sentences of the lease, with labelled facts |
| `records/check-…json` | Four checks, each with one role per evidence item |
| `expected.json` | Content and record identity, the findings, and the probes |

## What must be found

| Check | Finding | Why |
|---|---|---|
| `check-start` | `fact_differs` (error) | `term_start` is 4 March in the letter and 1 March in the lease. That 4 March is also on the lease page, as `keys_handed_over`, does not hide it |
| `check-rent` | none | `900` and `900.00` are the same amount |
| `check-deposit` | `fact_not_in_evidence` (warning) | The lease states the amount of the deposit, not the date it was paid |
| `check-no-notice` | none | Nothing was found. The items are the sentence itself and the page that was searched |

Each probe changes one value, repins the records that cite it, and must give exactly one new code.
