# Tutorial P: rebuilding into the same store

Most people don't write records by hand. A script reads the sources and builds all of them. When a source changes, the script runs again, and makes every record again as revision 1. The store refuses that, so the usual way out is a new store for every run, and the history between the runs is lost.

This tutorial runs one build script four times against one store. It also shows calculations that can be done again from their inputs. The garden club, its member and all amounts are fictional. Everything runs offline against the installed `comuvia` wheel (0.1.6 or later), and the script checks every value this page states:

```sh
python documentation/tutorials/tutorial_p_rebuild.py --work ./tutorial-p
```

## Plan, read, write

```python
with comuvia.RecordStore(folder, writer=True) as store:
    plan = comuvia.plan_rebuild(store, build(sources), ignore=("recorded_by", "recorded_at", "assessed_at"))
    print(plan.as_dict()["counts"])
    comuvia.apply_rebuild(store, plan)
```

- `plan_rebuild` writes nothing. It compares each built record with the latest stored revision.
- `apply_rebuild` checks every record before it writes the first one.

Give `plan_rebuild` the store, or all of its records.

| Run | What changed | New | Revised | Unchanged |
|---|---|---|---|---|
| 1 | The store was empty | 18 | 0 | 0 |
| 2 | Nothing, a day later | 0 | 0 | 18 |
| 3 | One line added to the agreement | 0 | 7 | 11 |
| 4 | One payment corrected | 0 | 3 | 15 |

The store then holds 28 records, and they verify as one bundle.

## Name the fields that say when the script ran

A build always has a new time. By default `recorded_by` and `recorded_at` don't count as a change. This script also writes the time of the run into `assessed_at`, so it names that field too. Without it, run 2 would revise all five checks.

`ignore` replaces the default, so list every field you need. An ignored field still takes its new value when the record changes for another reason.

## What moves when one page changes

In run 3 the agreement page gets another line. These records are revised:

- the page itself: `changed` is `("content",)`;
- the three quotes from that page, and the three checks that rest on them. Their `pins_only` is true: they are the same, except that they now pin the new revisions.

The order of writing and the pins to other records of the build are worked out for you, in core fields and in `extensions`. Everything else stays as it is.

A pin in an extension may name a record that the build left out. The helper cannot move it, so the plan lists it in `plan.unresolved`. Add the missing record to the build, or make the pin from the stored record. Otherwise the record is revised again on every run.

## Calculations that can be done again

"The fee rose by $12.50" is not written anywhere in the evidence. The claim-support profile says so: `fact_not_in_evidence`. What supports the sentence is a calculation, and [`calculation_example.py`](calculation_example.py) writes it into the check:

```json
{
  "operation": "difference",
  "inputs": [{"pin": {"…": "the 2031 fee"}, "fact": "fee"}, {"pin": {"…": "the 2030 fee"}, "fact": "fee"}],
  "rounding": null,
  "result": "12.50",
  "result_fact": "fee_rise"
}
```

| Statement | Operation | Inputs |
|---|---|---|
| The season lasted 92 days | `days_between` | Two dates from one quote |
| I made 3 payments | `count` | Three values in a JSON file |
| I paid $149.50 in total | `sum` | The same three values |
| The fee rose by $12.50 | `difference` | Two amounts from two quotes |
| That is 136.79 euros | `product`, rounded to 2 places, `half_up` | An amount and a rate |

`rerun(records, check, contents)` reads the inputs again through their pins. It also compares units: those of a sum or difference with the statement's, and days with `day`. It does not check the unit of a product or a count. After run 4 a payment is $45.90 instead of $49.50, and `check-total` is a `mismatch`: the result is 145.90, not 149.50. The other four still match.

This is an example, not part of the package. Copy it and change it.

## When something is refused

- **A record in the build is wrong,** for example a quote of a page that the build left out: `plan_rebuild` raises `RefusalError` with the position of the record in the build.
- **The store changed after you planned:** `apply_rebuild` refuses with `store_changed`. Plan again.
- **The run was interrupted,** by a crash or a full disk: some records may be stored. Apply the same plan again, or plan again. Records that are already there are not written twice. If you get `index_torn`, the last line of the store's index was cut off: run `comuvia store repair <store> --truncate-torn-tail --confirm` first, or `truncate_torn_tail()` on a store opened for writing.

In the first two cases not a byte of the store changes.

## Limits

- **A rebuilt check says that the check was done again.** In run 4 the script wrote `supported` for a total that no longer adds up. Only `rerun` noticed. Leave records of a person's judgement out of the build, unless that person looked again. They then keep their old pins, and [`affected_checks`](M-following-a-correction-to-its-checks.md) reports them.
- **Nothing is removed.** Stored records that the build no longer contains are listed in `plan.absent`. Whether to withdraw them is your decision.
- **The latest build wins.** A correction made by hand in the store is undone when the script doesn't know it. The plan shows it as `revised`, so read the plan first.
- **Make evaluations after applying,** from the stored records. `evaluation_records` puts revision numbers into its ids, and in a build these are always 1.
- **Bytes are not rewritten.** If an artifact's own bytes contain pins, first build and apply the records they name, then build the artifact from the stored records.
