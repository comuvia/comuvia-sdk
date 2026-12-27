# Working with `comuvia` 0.1 records

This page has two parts. Sections 1 to 5 cover details of the `comuvia/0.1` records that often surprise people the first time they build records by hand. None of them is a bug. They follow from the frozen 0.1 contract, in which every field is required and "not known" is always stated rather than left out. Sections 6 to 10 answer questions that come up when you check statements against sources.

The Python blocks run in order, in one session, with synthetic values only. Sections 1 to 5 work from `comuvia` 0.1.2, and sections 6 to 10 from 0.1.6.

## 1. Two kinds of `content`

`resource_snapshot` and `artifact_descriptor` both have a `content` object. The rules differ, because the two record types say different things.

| | `resource_snapshot.content` | `artifact_descriptor.content` |
|---|---|---|
| What it describes | The bytes of a resource you read, which you may or may not have kept | A file you hold, such as a dataset, article or chart |
| `retained` | Required: `true` or `false` | Not allowed |
| `byte_length`, `digest` | Real values when `retained` is `true`. Otherwise each may be an `unknown` or `withheld` marker | Always real values |
| `media_type` | A media type or a marker | Always a media type |

A descriptor always identifies bytes that exist, so it has neither a `retained` flag nor markers. If you reuse a snapshot's `content` object in a descriptor, validation refuses it:

```python
import comuvia

csv_bytes = b"month,container_teu,release\n2027-01,385120,first\n"
descriptor = {
    "schema": comuvia.SCHEMA_VERSION,
    "record_type": "artifact_descriptor",
    "id": "art-example-bulletin-2027-01",
    "revision": 1,
    "predecessor": None,
    "data_origin": "synthetic",
    "content": {
        "media_type": "text/csv; charset=utf-8",
        "byte_length": len(csv_bytes),
        "digest": comuvia.content_digest(csv_bytes),
    },
    "content_schema": "month,container_teu,release",
    "origin": {"name": "Example statistical bulletin (fictional)", "locator": "https://example.org/bulletins/"},
    "published_at": {"date": "2027-02-15", "precision": "day"},
    "retrieved_at": "2027-02-16T09:30:00Z",
    "units": ["TEU"],
    "rights_reference": {"unknown": "rights_not_reviewed"},
    "access": "public",
    "locator": "https://example.org/bulletins/2027-01.csv",
    "recorded_by": "recorder:example",
    "recorded_at": "2027-02-16T09:50:00Z",
}
assert comuvia.validate(descriptor) == []

snapshot_style = dict(descriptor, content=dict(descriptor["content"], retained=True))
assert [(i.pointer, i.code) for i in comuvia.validate(snapshot_style)] == [("/content/retained", "unrecognized_member")]
```

A marker in a descriptor's `digest` gives `malformed_digest`.

## 2. `schema_dir()` and the deprecated `schema_files()` alias

`comuvia.schema_dir()` (added in 0.1.2) returns the packaged schema **directory**, an `importlib.resources` traversable that is often a `pathlib.Path`. The earlier `comuvia.schema_files()` name is kept as a deprecated alias returning the same directory; call `.iterdir()` to iterate over the schema files:

```python
folder = comuvia.schema_dir()
names = sorted(path.name for path in folder.iterdir())
assert len(names) == 10  # one schema per record type, plus common.json
assert "common.json" in names and "source_assertion.json" in names
```

## 3. Text resources and `media_time`

A `source_assertion` selector must give all three of `text_quote`, `text_position` and `media_time`, even when the source is plain text.

0.1 has two markers for a value you cannot give:
- `{"unknown": "<code>"}`: the value exists, but you do not know it;
- `{"withheld": "<code>"}`: you know the value but do not disclose it.

Neither says "this does not apply", and 0.1 has no third marker. A plain-text resource has no timeline, so its `media_time` does not exist. The closest 0.1 can say is an `unknown` marker whose code and note state that the field does not apply:

```json
"media_time": {"unknown": "not_applicable", "note": "text resource: it has no timeline"}
```

Read this value as "does not apply", not as a missing time. A consumer that treats every `unknown` as missing data should check for the `not_applicable` code.

A recording or video does have a timeline. If you kept only its transcript, the timing exists but you do not know it, and that is a true `unknown`. The synthetic [narrative fixture](../../fixtures/synthetic/narrative-conditional/README.md) records `{"unknown": "caption_timing_not_retained"}` this way.

## 4. Result objects are frozen dataclasses

`SelectorCheck`, `Verification`, `ReferenceCheck`, `EvaluationReport`, `CandidateResult`, `Reproduction`, `StoreReport`, `StoreEntry`, `ScoringRule` and `Issue` are frozen dataclasses. A dataclass field can belong to each instance rather than to the class, so `dir()` of a class can miss fields. `dir(comuvia.SelectorCheck)`, for example, lists none of its three. Use `dataclasses.fields()`, `help()` or `dir()` of an instance:

```python
import dataclasses

assert [field.name for field in dataclasses.fields(comuvia.SelectorCheck)] == ["result", "checked", "issues"]
```

## 5. The record envelope

Every record starts with the same eight fields:
- `schema`, `record_type`, `id`, `revision` and `predecessor`;
- `data_origin`, `recorded_by` and `recorded_at`.

From `comuvia` 0.1.2, `comuvia.new_record` and `comuvia.revise` ship directly in the core library (requiring explicit `data_origin`, `recorded_by` and `recorded_at`, and validating via `comuvia.validate`). On 0.1.0 or 0.1.1, two small helpers follow the same pattern:

```python
def envelope(record_type, record_id, *, data_origin, recorded_by, recorded_at):
    """The envelope of a first revision."""
    return {"schema": comuvia.SCHEMA_VERSION, "record_type": record_type, "id": record_id,
            "revision": 1, "predecessor": None, "data_origin": data_origin,
            "recorded_by": recorded_by, "recorded_at": recorded_at}


def next_revision(record, *, recorded_by, recorded_at, **changes):
    """A corrected copy of ``record``: the next revision, pointing to the revision it replaces."""
    return {**record, **changes, "revision": record["revision"] + 1,
            "predecessor": comuvia.reference_to(record),
            "recorded_by": recorded_by, "recorded_at": recorded_at}


first = {**descriptor, **envelope("artifact_descriptor", descriptor["id"], data_origin="synthetic",
                                  recorded_by="recorder:example", recorded_at="2027-02-16T09:50:00Z")}
corrected = next_revision(first, recorded_by="recorder:example", recorded_at="2027-02-17T08:00:00Z",
                          units=["TEU (twenty-foot equivalent units)"])
assert comuvia.validate(first) == [] and comuvia.validate(corrected) == []
assert corrected["predecessor"]["digest"] == comuvia.record_digest(first)
```

A correction is a new revision, never an edit of the earlier record. [Tutorial B](../tutorials/B-declared-probability-forecast.md) corrects an outcome this way. [Tutorial E](../tutorials/E-authoring-and-revising-records.md) turns these two helpers into an example module that also refuses missing provenance and protected fields, and finds stale pins.

## 6. Recording that nothing was found

An `assessment` needs at least one evidence item. When you looked and found nothing, pin **the statement itself**, and say so in the verdict:

```python
WHO = {"data_origin": "synthetic", "recorded_by": "recorder:example", "recorded_at": "2030-04-02T09:00:00Z"}
NOT_STATED = {"unknown": "not_stated"}


def page(name, text):
    """A snapshot of one page of text."""
    return comuvia.new_record(
        "resource_snapshot", name, resource_type="document_page", locator=f"https://example.org/{name}", language="en",
        source_version=NOT_STATED, source_published_at=NOT_STATED, captured_at=WHO["recorded_at"],
        captured_assets=["text"], not_captured=["images"],
        content=comuvia.snapshot_content(text.encode("utf-8"), "text/plain; charset=utf-8"), **WHO)


def quote(name, source, text, exact, **options):
    """A sentence of ``source``, word for word."""
    return comuvia.new_record(
        "source_assertion", name, resource=comuvia.reference_to(source),
        attributed_to={"name": "Example writer (fictional)", "basis": "document_text"},
        quote={"exact": exact, "verbatim": True, "language": "en", "translation": None},
        selector=comuvia.locate_quote(exact, text, **options), assertion_kind="factual_claim", stated_probability=None, **WHO)


def check(name, statement, evidence, verdict):
    """One check of ``statement`` against ``evidence``."""
    return comuvia.new_record(
        "assessment", name, assertion=comuvia.reference_to(statement), evidence=[comuvia.reference_to(e) for e in evidence],
        checker="person:example-reviewer", rubric={"id": "statement-against-exhibit", "version": "1"}, verdict=verdict,
        checker_confidence=NOT_STATED, coverage={"scope": "full", "items_checked": 1, "items_total": 1},
        assessed_at=WHO["recorded_at"], **WHO)


letter_text = "I paid $900 in rent every month. I have never received a written notice.\n"
letter = page("letter", letter_text)
no_notice = quote("stmt-no-notice", letter, letter_text, "I have never received a written notice.")
nothing_found = check("check-no-notice", no_notice, [no_notice], "insufficient_evidence")
assert nothing_found["evidence"] == [nothing_found["assertion"]]
```

If the finding rests on having read a particular page, pin that page too. A correction of the page then reports the check as `unscoped`, which means: look again. Leave out pages that the finding does not rest on.

## 7. How much quote context to store

A `text_quote` stores the quoted words and the text on both sides of them. `locate_quote` takes 32 characters of context by default.

Context helps you find a short quote again. It also ties the quote to its neighbours: when a neighbouring sentence is corrected, the quote is `context_changed`. Its words are still on the page, but look again: a short quote may now match another place.

Context also records what stood next to the quote. A figure taken out of a longer run, such as the cell `900` in `rent,900,12`, reads like part of a number. With stored context it stays `context_changed` when another line changes. Without context it is `changed` after any edit of the page.

- **Quote a whole sentence that occurs once, with its full stop: use `context_chars=0`.** An edit elsewhere on the page then leaves it `unchanged`.
- **Quote a word or a number: keep the context.** Without it, `$500` may match another `$500` after the one you meant was corrected.

```python
lease_text = "The rent is $900 per month. The deposit is $500.\n"
lease = page("lease", lease_text)
deposit = "The deposit is $500."
with_context = quote("deposit-with-context", lease, lease_text, deposit)
alone = quote("deposit-alone", lease, lease_text, deposit, context_chars=0)

new_text = lease_text.replace("$900", "$950")
new_lease = comuvia.revise(lease, content=comuvia.snapshot_content(new_text.encode("utf-8"), "text/plain; charset=utf-8"), **WHO)
statement = quote("stmt-rent", letter, letter_text, "I paid $900 in rent every month.")
records = [letter, lease, new_lease, statement, with_context, alone, no_notice, nothing_found,
           check("check-a", statement, [with_context], "supported"), check("check-b", statement, [alone], "supported")]
report = comuvia.affected_checks(records, new_lease, contents={("resource_snapshot", "lease", 2): new_text.encode("utf-8")})
assert {c["record"]["id"]: c.get("result", c["status"]) for c in report["checks"]} == {
    "check-a": "context_changed", "check-b": "unchanged", "check-no-notice": "unaffected"}
```

[Tutorial M](../tutorials/M-following-a-correction-to-its-checks.md) explains the report.

## 8. A set of exhibits is an edition

To show that a whole set of exhibits was reviewed, and that nothing in it has changed since, use `edition-review/1` with **each page as a member**. No other record type is needed. A role is any text that is unique in the edition, so let it name the exhibit and the page. **Members must be sorted by role.** Sort them, or number the pages `01`, `02` and so on, because `page-10` sorts before `page-2`:

```python
from comuvia.profiles import edition_review


def artifact(name, schema, value):
    """A JSON artifact and its bytes."""
    data = comuvia.canonicalize(value)
    return comuvia.new_record(
        "artifact_descriptor", name, content=comuvia.descriptor_content(data, "application/json"), content_schema=schema,
        origin={"name": "Example desk (fictional)", "locator": "https://example.org/desk"}, published_at=NOT_STATED,
        retrieved_at=WHO["recorded_at"], units=["not_applicable"], rights_reference={"unknown": "rights_not_reviewed"},
        access="public", locator=f"https://example.org/{name}.json", **WHO), data


summary, summary_bytes = artifact("bundle-summary", edition_review.SUMMARY, {"text": "Exhibit A, one page, and the letter."})
review, review_bytes = artifact("bundle-review", edition_review.REVIEW, {
    "edition": "exhibits-2030-04-02",
    "members": sorted([{"role": "letter", "pin": comuvia.reference_to(letter)},
                       {"role": "exhibit-a-page-01", "pin": comuvia.reference_to(lease)}], key=lambda member: member["role"]),
    "summary": comuvia.reference_to(summary), "status": "approved", "destinations": ["housing-desk"],
    "decided_by": "fixture:example-reviewer", "decided_at": WHO["recorded_at"],
    "authentication": "none", "fixture": True, "note": "Fictional approval."})
held = {("resource_snapshot", "lease", 1): lease_text.encode("utf-8"), ("resource_snapshot", "letter", 1): letter_text.encode("utf-8"),
        ("artifact_descriptor", "bundle-summary", 1): summary_bytes, ("artifact_descriptor", "bundle-review", 1): review_bytes}
before = edition_review.review_status(review, [letter, lease, summary, review], held, destination="housing-desk")
assert (before["state"], before["covers"]) == ("current", True)

held[("resource_snapshot", "lease", 2)] = new_text.encode("utf-8")
after = edition_review.review_status(review, [letter, lease, new_lease, summary, review], held, destination="housing-desk")
assert (after["state"], after["reasons"]) == ("stale", ["member_superseded"])
```

[Tutorial G](../tutorials/G-reviewing-an-exact-edition.md) covers reviews and their limits.

## 9. Legal sources

The packaged citation table knows only public-sector suffixes such as `.gov`, so a court under `.gov` is `primary_official` already. Any other court or legal-information site is `general_web`, because whether a host counts as official is **your** policy. Pass your own table to `inspect_url`, `check_citation_hygiene` or `verify_bundle`:

```python
from comuvia.profiles.citation_hygiene import inspect_url

TIERS = {"courts.example.org": "primary_official", "opinions.example.net": "general_web"}
opinion = inspect_url("https://courts.example.org/opinions/2030/a-12.pdf", domain_tiers=TIERS)
assert (opinion["authority_tier"], opinion["tier_source"]) == ("primary_official", "caller")
```

Retain the text you read and quote it, as for any other page. A tier says who published a page. It does not say that the page is current law.

## 10. Checking an installed copy

`runtime_identity()` names the wheel only when Python imports `comuvia` straight from the wheel file. After an ordinary `pip install`, the package is a folder of files, so `archive_sha256` is `None`. Check the digest **when you install**. Put it in a requirements file:

```text
comuvia==<version> --hash=sha256:<digest of the wheel, from release/<version>/SHA256SUMS>
```

```sh
python -m pip install --require-hashes --no-deps --only-binary :all: -r requirements.txt
```

`pip` refuses a file with any other digest. Keep the requirements file with your records. It does not detect later edits to the installed files.

```python
identity = comuvia.runtime_identity()
assert (identity["archive_sha256"] is None) == (identity["source"] == "directory")
```

## 11. Running a build script again

A script that makes all records from their sources makes them as revision 1 every time. `plan_rebuild` compares such a build with what is stored, and gives only the real changes, as the next revisions with their pins moved. `apply_rebuild` checks every record of a plan before it writes the first one into the store:

```python
LATER = {**WHO, "recorded_at": "2030-04-09T09:00:00Z"}
stored = [letter, no_notice, nothing_found]
same_again = [{**record, **LATER} for record in stored]
assert comuvia.plan_rebuild(stored, same_again).records == ()

changed_letter = {**letter, **LATER, "language": "en-US"}
plan = comuvia.plan_rebuild(stored, [changed_letter])
assert [(step.action, step.changed) for step in plan.steps] == [("revised", ("language",))]
assert [pin["id"] for pin in plan.absent] == ["check-no-notice", "stmt-no-notice"]
```

[Tutorial P](../tutorials/P-rebuilding-into-the-same-store.md) runs one script four times against one store.
