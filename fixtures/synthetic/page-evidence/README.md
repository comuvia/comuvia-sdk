# Page evidence: a notice with a stamp, and its redacted copy

Status: valid `comuvia/0.1` records with the `org.comuvia.page-evidence/v1` extension. References carry computed record digests, and `expected.json` records them. `tools/check_fixtures.py` recomputes every finding and every probe, and [Tutorial O](../../../documentation/tutorials/O-scanned-pages-and-wrapped-lines.md) walks through them.

## Provenance

Original synthetic content written for the Comuvia SDK. The people, the flat, the town, the telephone number and the notice are fictional. The PDF and the image were drawn by a script for this fixture. Locators use the reserved `example.org` domain and must never be dereferenced. Nothing is derived from a private or third-party source. Every record carries `data_origin: "synthetic"`.

## Files

| Path | Role |
|---|---|
| `artifacts/notice.pdf` | The original file: one page of text, with a stamp drawn as shapes, so its words are not in the text |
| `artifacts/notice-page-1.png` | The image of that page. The text is drawn as grey bars; the stamp reads RECEIVED 2 JUN 2031 |
| `artifacts/notice-page-1.raw.txt` | The text as it came out of the file, with its line breaks |
| `source/notice-page-1.txt` | The same text after `clean_text`. This is the page record's content |
| `source/notice-page-1.redacted.txt` | The redacted copy, without the contact person |
| `source/letter.txt` | A letter that refers to the notice |
| `records/…json` | Descriptors of the three files, three page records, two statements, three quotes and two checks |
| `expected.json` | Content and record identity, the finding, and the probes |

## What must be found

One warning: `check-received` rests on the stamp, and the page that carries the stamp was not filed (`evidence_not_filed`). `check-keys` rests on the filed, redacted copy, so it is not named.

Each probe changes one value, repins the records that cite it, and must give exactly the codes it names. A page whose extension is invalid counts as not described, so a quote on it is named too.
