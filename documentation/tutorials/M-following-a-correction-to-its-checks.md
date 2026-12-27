# Tutorial M: following a correction to the checks it touches

A housing desk receives a letter and checks each sentence against the lease. Later it turns out that the lease page was read from an old copy: the rent is $950, not $900. Which checks must be done again?

Everything runs offline against the installed `comuvia` wheel (0.1.6 or later), using `fixtures/synthetic/statement-checks/`. The letter, the lease and the people are fictional. The script checks every value this page states:

```sh
python documentation/tutorials/tutorial_m_affected_checks.py \
    --fixtures fixtures/synthetic --work ./tutorial-m
```

## The records

| Record | Type | Pins |
|---|---|---|
| The letter page and the lease page | `resource_snapshot` | — |
| Four sentences of the letter | `source_assertion` | the letter page |
| Three sentences of the lease | `source_assertion` | the lease page |
| Four checks | `assessment` | one sentence of the letter, and its evidence |

`check-no-notice` found no evidence, so it pins its own statement ([guide, section 6](../guides/working-with-0.1-records.md#6-recording-that-nothing-was-found)). The corrected lease page is revision 2 of its record.

## Why a new function

- `stale_pins(records)` lists all three lease quotes, because all three pin revision 1. It does not say which words changed.
- `dependencies.impact(records, changed)` follows declared dependency edges between sources, derived data and outputs. It does not name checks.

`affected_checks` needs no new records and no dependency profile. It follows the pins that checks already have.

```python
report = comuvia.affected_checks(records, corrected_lease, contents=contents)
```

| Check | Result |
|---|---|
| `check-rent` | `changed` |
| `check-start` | `unchanged` |
| `check-deposit` | `unchanged` |
| `check-no-notice` | `unaffected` |

One check must be done again, not three.

## Reading the report

Each entry of `report["checks"]` has a `status`:

| Status | Meaning |
|---|---|
| `affected` | The statement or an evidence item rests on an earlier revision of the corrected record |
| `unaffected` | Nothing it pins does |
| `unknown` | It cannot be decided: something on the way is missing, has another digest, or declares incomplete dependencies. `reasons` says which |

An affected check has a `result`, the most serious of its `links`, in this order:

| Result | Meaning |
|---|---|
| `changed` | The quoted words are not in the corrected text. Words cut out of a longer word or number do not count: `$900` is not in `$9000` |
| `ambiguous` | They now occur more than once |
| `unscoped` | It cannot be decided. `reason` says why |
| `context_changed` | The words are there once, but the stored text around them is not. Look again: a short quote may now match another place |
| `unchanged` | The words and their stored context are there once |

Each link has a `pointer` (`/assertion` or `/evidence/N`) and a `side` (`statement` or `evidence`).

## Nothing is guessed

- **Without the corrected bytes** the three lease checks are `unscoped` with reason `no_bytes`.
- **With other bytes** they are `unscoped` with reason `content_digest_mismatch`. Bytes count only when their digest matches the corrected record.
- **When the page is withdrawn**, record a revision whose content is not retained. All three checks are then `unscoped`, also when the revision keeps the old digest: their page can no longer be relied on.

## Doing a check again

Quote the corrected page, and revise the check so that it pins the new quote. Only the latest revision of each check is reported, so `check-rent` becomes `unaffected`, now with the verdict `contradicted`. The earlier revisions stay in the bundle as history.

## Editing the letter

The same call works for the other side. Changing the deposit in the letter from $500 to $450 gives `changed` for `check-deposit`, on the `statement` side, and `unchanged` for the other three.

## Limits

- **`unchanged` is about words.** It means the quoted words are still there. It does not mean that the verdict is still right: a new paragraph elsewhere on the page can change what they mean.
- **A page without a dependency profile counts as a source.** If it was derived from another page and nobody declared that, the report cannot know.
- Pins inside other extensions, and inside the bytes of an artifact, are not followed.

These limits are also in `report["limitations"]`.
