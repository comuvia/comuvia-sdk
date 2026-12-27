"""One named way to clean extracted text: each run of white space becomes one space.

Text taken from a PDF or a scan breaks lines where the page does, so a sentence that crosses
a line is not found word for word. Clean the text once, retain the cleaned bytes as the
record's content, and keep the digest of the raw text next to them.
"""

from __future__ import annotations

import re

from . import reasons
from .builders import _has_surrogate
from .issues import Issue, RefusalError

#: The name of the rule. A changed rule gets a new name.
TEXT_CLEANING = "comuvia.text-cleaning/1"

# Written out, because str.isspace() and \s follow the Unicode tables of the running Python.
_SPACES = re.compile(
    "[\t\n\x0b\x0c\r \x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+")


def clean_text(text: str | bytes | bytearray | memoryview) -> str:
    """``text`` with each run of white space replaced by one space, and none at either end.

    The list of white-space characters is fixed (``TEXT_CLEANING`` names the rule), so the
    result is the same on every Python version and operating system. Nothing else changes:
    hyphenated words are not joined and characters are not normalised.

    Raises ``RefusalError`` for bytes that are not UTF-8 and for unpaired surrogates.
    """
    if isinstance(text, (bytes, bytearray, memoryview)):
        try:
            text = bytes(text).decode("utf-8")
        except UnicodeDecodeError as error:
            raise RefusalError([Issue("", reasons.INVALID_UTF8, str(error))]) from None
    elif not isinstance(text, str):
        raise RefusalError([Issue("", reasons.INVALID_CONTENT_INPUT, "text must be str or UTF-8 bytes")])
    elif _has_surrogate(text):
        raise RefusalError([Issue("", reasons.LONE_SURROGATE, "text contains an unpaired surrogate")])
    return _SPACES.sub(" ", text).strip(" ")
