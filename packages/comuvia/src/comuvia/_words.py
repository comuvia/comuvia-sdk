"""When do quoted words count as being in a text? Shared by the checks that compare words."""

from __future__ import annotations

import unicodedata


def cuts(text: str, at: int) -> bool:
    """Whether position ``at`` falls inside a word or a number, as in ``$900|0`` or ``for|given``.

    Letters count only in scripts that have upper and lower case: others may have no spaces.
    """
    if not 0 < at < len(text):
        return False
    after = text[at]
    if unicodedata.category(after).startswith("M"):
        return True
    last = _letter_before(text, at)
    before = text[last]
    if all(c.isdigit() or c.lower() != c.upper() for c in (before, after)):
        return True
    if after in ".,":  # 900|.50
        return before.isdigit() and text[at + 1:at + 2].isdigit()
    return before in ".," and after.isdigit() and text[max(last - 1, 0):last].isdigit()  # 900.|50


def _letter_before(text: str, at: int) -> int:
    """The place of the character before ``at``, without the accents written after it."""
    last = at - 1
    while last > 0 and unicodedata.category(text[last]).startswith("M"):
        last -= 1
    return last


def occurrences(text: str, prefix: str, exact: str, suffix: str, was: tuple[str, str] = ("", "")) -> int:
    """How often the words occur, up to 2. A match cut out of a longer word or number does not count.

    ``was`` is the context stored with the quote, when it is not part of the search. An end
    whose neighbours are the stored ones is as it was when the quote was taken, and is not judged.
    """
    anchored = prefix + exact + suffix
    found, at = 0, text.find(anchored)
    while at != -1 and found < 2:
        end = at + len(anchored)
        # Stored context fixes its side of the quote, and may itself start or end inside a word.
        left = prefix == "" and cuts(text, at) and not _as_it_was(text, at, was[0], before=True)
        right = suffix == "" and cuts(text, end) and not _as_it_was(text, end, was[1], before=False)
        if not left and not right:
            found += 1
        at = text.find(anchored, at + 1)
    return found


def _as_it_was(text: str, at: int, stored: str, *, before: bool) -> bool:
    """Whether the characters that ``cuts`` reads on one side of ``at`` are the stored ones."""
    if before:
        start = max(_letter_before(text, at) - 1, 0)
        return stored != "" and text[start:at] == stored[start - at:]
    stop = min(at + 2, len(text))
    return stored != "" and text[at:stop] == stored[:stop - at]
