# Tutorial O: scanned pages and wrapped lines

A housing notice arrives as a PDF with a stamp on it. Three things go wrong when you try to quote it:

1. The sentence you want crosses a line break, so a word-for-word search does not find it.
2. The stamp is drawn, not written as text. No text search can find it.
3. The page names a contact person, so a redacted copy is filed. Later nobody knows which page the copy was made from.

Everything runs offline against the installed `comuvia` wheel (0.1.6 or later), using `fixtures/synthetic/page-evidence/`. The notice, the stamp and the people are fictional. The script checks every value this page states:

```sh
python documentation/tutorials/tutorial_o_page_evidence.py \
    --fixtures fixtures/synthetic --work ./tutorial-o
```

`comuvia` does not read PDFs or images. Use your own tool to extract the text, and record which one it was.

## 1. Clean the text once

```python
raw = open("notice-page-1.raw.txt", "rb").read()
comuvia.locate_quote("The tenant must return both keys by noon on that day.", raw)      # refused: quote_mismatch

cleaned = comuvia.clean_text(raw)
comuvia.locate_quote("The tenant must return both keys by noon on that day.", cleaned)  # found
```

`clean_text` turns each run of white space, line breaks included, into one space. It changes nothing else. The list of characters is fixed, so the same input gives the same text on every Python version and operating system. `comuvia.TEXT_CLEANING` is the name of the rule: `comuvia.text-cleaning/1`.

Retain the **cleaned** text as the page record's content, and keep the digest of the **raw** text next to it (section 2). The first is for quoting. The second shows what came out of the file.

It does not join hyphenated words: `co-` at the end of a line and `operate` on the next become `co- operate`. Quote the words on one side of the hyphen.

## 2. Say which page it is

The page record (`resource_snapshot`) carries `org.comuvia.page-evidence/v1`:

```json
{"page": "1",
 "file": {"digest": "sha256:…", "page": 1},
 "image_digest": "sha256:…",
 "text": {"method": "text_layer", "tool": {"name": "example-pdf-reader", "version": "2.1"},
          "cleaning": "comuvia.text-cleaning/1", "raw_digest": "sha256:…"},
 "filing_state": "not_filed"}
```

`page` is the label printed on the page or the one you use for it, such as `"iv"` or `"B-2"`. `file.page` is its place in the file, counted from 1. Only `page` is required: 1 to 255 characters, with no white space at either end.

## 3. Quote a stamp

A quote read from the image has no text selector, and it is not `verbatim` text. The extension says where it stands and who read it:

```json
{"page": "1",
 "region": {"image_digest": "sha256:…", "box": [5490, 303, 9608, 1213]},
 "reading": {"read_by": "person:records-clerk", "method": "person",
             "second_reader": {"read_by": "person:records-reviewer", "agreed": true}}}
```

`box` is left, top, right and bottom on a scale from 0 to 10,000, whatever the size of the image. To draw it on an image of 306 by 396 pixels, multiply by the width or height, divide by 10,000 and round. The stamp's box runs from pixel 168, 12 to pixel 294, 48.

A region needs a reading. The reading is a statement by the people it names. It is not proof of what the stamp says.

## 4. Check it

```python
from comuvia.profiles import page_evidence

issues = page_evidence.check_page_evidence(records, contents=contents, images=images, files=files, raw_texts=raw_texts)
```

Each argument gives bytes for a page record that carries the extension. Bytes with another digest than the record states, such as another scan of the page, are `content_digest_mismatch`. The check also looks whether

- the quote and its page record give the same label and the same image;
- the retained text is what `clean_text` makes of the raw text;
- a redacted copy pins a page that is in the bundle.

`verify_bundle` runs the same check on the records and their retained text, and reports **errors** only. It takes no images, files or raw texts. Call `check_page_evidence` to compare those, and to see the warnings.

## 5. Redacted, unfiled and withdrawn pages

The redacted copy is a page record of its own. `redacted_copy_of` pins the page it was made from.

`filing_state` is `filed`, `not_filed` or `withdrawn`. A check that rests on a page that is not filed gets the warning `evidence_not_filed`. In the fixture that is `check-received`: it rests on the stamp, and only the redacted copy was filed. When you later withdraw a page, record a new revision of its page record. The checks that rest on it are then named, also when they reach it through an interpretation or another check. Only the latest revision of the page counts here, so state `filing_state` in every later revision too.

A whole set of exhibits is an edition: see the [guide, section 8](../guides/working-with-0.1-records.md#8-a-set-of-exhibits-is-an-edition).

## Limits

- No image or file is opened. A box may point at an empty corner, and a tool name may be wrong.
- A quote that carries this extension, on a page that does not, gets the warning `page_not_described`: its page label is not confirmed.
- A quote is compared with the page revision it pins. When a later revision has another label or image, the quote still agrees with the earlier one. `comuvia.stale_pins` lists such quotes.
- A second reader who did not agree (`"agreed": false`) is recorded, not reported.
