# Tutorial N: comparing labelled facts

A letter says "My lease started on 4 March 2030". The check says `supported` and quotes the lease: "The term starts on 1 March 2030". Both quotes are word for word, so every quote check passes. The date is wrong, and nobody noticed.

`comuvia.profiles.claim_support` (`org.comuvia.claim-support/v1`) lets you label the facts in both quotes, so that they can be compared. It also records what a statement rests on, and what each evidence item is for.

Everything runs offline against the installed `comuvia` wheel (0.1.6 or later), using `fixtures/synthetic/claim-support/`. The letter, the lease and the people are fictional. The script checks every value this page states:

```sh
python documentation/tutorials/tutorial_n_claim_support.py \
    --fixtures fixtures/synthetic --work ./tutorial-n
```

## 1. Label the facts

Both sides are `source_assertion` records. Each carries the extension:

```json
{"basis": "document",
 "facts": [{"label": "term_start", "kind": "date", "value": "2030-03-04", "text": "4 March 2030"}]}
```

```json
{"facts": [{"label": "term_start", "kind": "date", "value": "2030-03-01", "text": "1 March 2030"}]}
```

- **`label`** is yours. Use the same label for the same fact on both sides.
- **`kind`** is `date`, `amount` or `number`.
- **`value`** is a date (`2030`, `2030-03` or `2030-03-01`) or a decimal **string** such as `"900.00"`. An amount needs a `unit`, for example `"USD"`.
- **`text`** is the words that state the value. They must occur in the quote as whole words and numbers: `4 March 2030` is not in "14 March 2030". A figure in a run such as `rent,900,12` reads as part of a longer number, so give the whole run or quote the cell alone.

## 2. Run the check

```python
from comuvia.profiles import claim_support

for issue in claim_support.check_claim_support(records):
    print(issue.severity, issue.record, issue.code, issue.label, issue.message)
```

| Check | Finding |
|---|---|
| `check-start` | `fact_differs`, an error: 4 March against 1 March |
| `check-deposit` | `fact_not_in_evidence`, a warning: the lease gives the amount, not the date of payment |
| `check-rent` | none: `900` and `900.00` are equal |
| `check-no-notice` | none: nothing was found, and the check says so |

The lease page also prints 4 March 2030, as the day the keys were handed over. A search for the date would find it and stay silent. Here it has the label `keys_handed_over`, so it is not compared with `term_start`.

`verify_bundle` runs the same check when a record carries the extension, and reports **errors** only. Call `check_claim_support` to see the warnings.

## 3. Say what each evidence item is for

A check may give one role per evidence item, with the same pins in the same order:

| Role | Use it when the item |
|---|---|
| `supports` | speaks for the statement |
| `contradicts` | speaks against it |
| `context` | is background. Its facts are not compared |
| `none_found` | is the statement itself, or a whole page that was searched without result |

Roles that do not fit the verdict give `evidence_role_conflict`, a warning: for example `supported` with an item that contradicts. The verdict is never changed.

## 4. State the basis and the dates of a statement

`basis` says what a statement rests on: `document`, `testimony`, `law`, `calculation`, `inference`, `assumption`, `argument` or `request`. "I have never received a notice" is testimony: no page can prove it.

`true_as_of` and `valid_until` are full dates. `check_claim_support(records, as_of="2032-03-01")` reports `statement_expired` for the rent, which is valid until 29 February 2032. Without `as_of` nothing expires, because the library does not read the clock.

## 5. Correct the letter

Record the corrected page, quote it again, and revise the check so that it pins the new statement. Only current records are judged: the latest revisions, and what they rest on. So the error is gone and the history stays.

Correct a quote with `revise`, under the same id. A new quote under a new id leaves the mistaken one as the latest revision of its own id, and it is still judged.

## Limits

- **The label and the value are your reading.** The library checks that the words are in the quote. It does not check that "4 March 2030" means `2030-03-04`.
- **A fact without a label is not compared.** There is no scan for numbers: it would report many harmless differences, and it would miss this one.
- **Amounts in different units, and a month against a full date, are `fact_not_comparable`,** unless the two dates plainly conflict. Nothing is converted.
- **Labelling takes time.** Label the facts that matter: the dates, the amounts and the counts that a reader would act on.
