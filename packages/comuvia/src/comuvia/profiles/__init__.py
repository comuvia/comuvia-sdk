"""Validated application profiles built on ``comuvia/0.1`` records.

- ``comuvia.profiles.dependencies``: ``org.comuvia.dependencies/v1``, ``v2`` and ``v3``
  (declared input pins, origin/meaning/coverage checks, and correction impact with
  optional structured selection-slice resolution: ``v2`` JSON, text, byte and line
  selectors, plus ``v3`` ``table_cell`` and ``document_span``).
- ``comuvia.profiles.edition_review``: ``edition-review/1``, ``review-summary/1`` and
  ``contribution/1`` (binding a review decision to the exact bytes and revisions of an
  edition's members and summary).
- ``comuvia.profiles.citation_hygiene``: ``org.comuvia.citation-hygiene/v1`` (offline URL
  inspection, authority-tier and retention rules on claims, verbatim quotes against
  verified bytes, and cited upstream sources that were not analysed).
- ``comuvia.profiles.amendment``: ``org.comuvia.amendment/v1`` (post-release
  ``edition-amendment/1`` and ``amendment-remediation/1`` lifecycle: span-pinned
  clarifications, scope notes, errata and retractions, pre-receipt ``edition-review/1``
  approval, and multi-destination observation receipts).
"""

from . import amendment, citation_hygiene, dependencies, edition_review

__all__ = ["amendment", "citation_hygiene", "dependencies", "edition_review"]
