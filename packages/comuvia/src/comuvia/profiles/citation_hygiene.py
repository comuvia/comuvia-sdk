"""Citation and URL hygiene: ``org.comuvia.citation-hygiene/v1``.

Uses only the ``comuvia/0.1`` schemas and the Python standard library; performs no I/O and
never dereferences a locator.

- ``inspect_url`` classifies one URL offline: AI-assistant referral parameters (with a
  ``canonical_url`` that drops only the matching ``name=value`` pairs, byte for byte),
  chat-share and AI-search wrapper links, bare homepages, and an authority tier.
- ``check_citation_hygiene`` checks a bundle: the extension's shape, URL rules on
  ``resource_snapshot`` locators, authority-tier and retention rules on claims, verbatim
  quotes against digest-verified bytes, and cited upstream sources that were not analysed
  (``cites``, ``excerpt_of_upstream``, ``upstream_disclosed``).

Hosts and paths are compared as written: a percent-encoded host or path, or a path in
another letter case, is not decoded or folded, so it does not match a wrapper or tier entry.

The built-in tier table holds only public-sector suffixes. Every other tier comes from the
caller's ``domain_tiers``: which outlet, platform or publisher belongs to which tier, and
which source falls under which ``not_analysed`` reason, is the caller's policy. A tier is a
declared classification, not a judgement of truth; a digest proves byte identity only.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from urllib.parse import unquote, urlsplit

from .. import reasons
from ..identity import DIGEST_PATTERN, is_marker, record_digest, verify
from ..issues import Issue, RefusalError
from ..selectors import _quote_issues
from ..validation import instant
from . import dependencies as _deps

NAMESPACE = "org.comuvia.citation-hygiene/v1"
AUTHORITY_TIERS = ("primary_official", "peer_reviewed", "institutional_press", "general_web", "unverified_ugc")
CLAIM_CRITICALITIES = ("institutional_factual", "quantitative", "contextual", "opinion_disclosed")
ISSUE_CODES = (
    reasons.LLM_REFERRAL_LEAK,
    reasons.CHAT_SHARE_WRAPPER_URL,
    reasons.AUTHORITY_TIER_MISMATCH,
    reasons.BARE_HOMEPAGE_CITATION,
    reasons.UNRETAINED_PRIMARY_CLAIM,
    reasons.VERBATIM_QUOTE_MISMATCH,
    reasons.INVALID_CITATION_PROFILE,
    reasons.UNVERIFIED_UPSTREAM,
    reasons.UPSTREAM_EXCERPT_AS_SUPPORT,
)
SEVERITIES = ("error", "warning")
SCOPES = ("bundle", "profiled")
REFERRAL_PARAMETERS = ("utm_source", "utm_medium", "utm_campaign", "ref", "source", "referrer")
REFERRAL_VALUES = (
    "chatgpt", "chatgpt.com", "openai", "perplexity", "perplexity.ai", "claude", "claude.ai",
    "anthropic", "copilot", "copilot.microsoft.com", "gemini", "gemini.google.com", "grok",
)
CHAT_SHARE_ENTRIES = (
    "chatgpt.com/share", "chat.openai.com/share", "perplexity.ai/search", "claude.ai/share",
    "g.co/gemini/share", "copilot.microsoft.com/shares",
)
BUILTIN_DOMAIN_TIERS = MappingProxyType({
    ".gov": "primary_official",
    ".mil": "primary_official",
    ".gov.uk": "primary_official",
    ".gc.ca": "primary_official",
    ".gov.au": "primary_official",
    ".europa.eu": "primary_official",
})
CLAIM_TYPES = ("source_assertion", "artifact_descriptor")
PROFILED_TYPES = ("resource_snapshot",) + CLAIM_TYPES
SUPPORTING_CRITICALITIES = ("institutional_factual", "quantitative")
MAX_CITATIONS = 64
MAX_CITES = 16
IDENTIFICATION_METHODS = ("link_in_source", "metadata_search", "manual")
IDENTIFICATION_CONFIDENCES = ("exact", "high", "medium", "low")
ANALYSIS_STATUSES = ("analysed", "not_analysed", "human_reviewed")
NOT_ANALYSED_REASONS = ("terms_restrict_automated_use", "paywall", "not_retrieved", "not_identified", "unavailable")
REVIEW_FINDINGS = ("consistent", "inconsistent", "not_found", "not_checkable")
LIMITATIONS = (
    "An authority tier is a declared classification, not a judgement of truth or quality.",
    "Locators are never dereferenced; a referral or wrapper finding is read from the URL text only.",
    "Quotes are checked only against bytes whose digest matches the cited record.",
    "A cited upstream source that was not analysed is recorded, not verified.",
)

_POINTER = "/extensions/" + NAMESPACE.replace("~", "~0").replace("/", "~1")
_ABSENT = object()
_CODE = re.compile(r"[a-z][a-z0-9_]*\Z")
_LABEL = re.compile(r"(?!-)[a-z0-9-]{1,63}(?<!-)\Z")
_LOCATOR = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:(?!//[^/]*@)[!-~]+\Z")
_SNAPSHOT_KEYS = frozenset({"authority_tier", "authority_override_reason"})
_CLAIM_KEYS = frozenset({"claim_criticality", "citations"})
_ASSERTION_KEYS = _CLAIM_KEYS | {"cites", "excerpt_of_upstream"}
_CITATION_KEYS = frozenset({"pin", "claim_criticality", "selector", "upstream_disclosed"})
_CITES_KEYS = frozenset({"selector", "source", "identification", "analysis"})
_IDENTIFICATION_KEYS = frozenset({"method", "confidence", "performed_at", "performed_by"})
_ANALYSIS_KEYS = {
    "analysed": frozenset({"status", "policy"}),
    "not_analysed": frozenset({"status", "reason", "terms", "policy"}),
    "human_reviewed": frozenset({"status", "review", "reason", "policy"}),
}
_TERMS_KEYS = frozenset({"locator", "read_at"})
_REVIEW_KEYS = frozenset({"reviewer_role", "reviewed_at", "finding"})
_POLICY_KEYS = frozenset({"id", "digest"})


@dataclass(frozen=True, order=True)
class HygieneIssue:
    """One hygiene finding: the record (``type/id/rN``), a JSON Pointer within it, a code and a severity.

    ``canonical_url`` is the referral-free URL on ``llm_referral_leak``; ``""`` means no URL.
    """

    record: str
    pointer: str
    code: str
    severity: str
    canonical_url: str = ""


def _escape(token) -> str:
    return str(token).replace("~", "~0").replace("/", "~1")


# ----------------------------------------------------------------------------- URL inspection


def _parse_entry(entry) -> tuple[str, str] | None:
    """``(host, path)`` of a tier or wrapper entry such as ``".gov"`` or ``"example.org/posts"``.

    The host part is one or more LDH labels (ASCII letters, digits and hyphens, no label
    starting or ending with a hyphen), with at most one leading and one trailing dot, compared
    in lower case. A path part has no whitespace, ``?`` or ``#``. Anything else (a scheme, a
    port, user info, a wildcard) could never match a URL, so it is ``None``.
    """
    if not isinstance(entry, str) or entry == "":
        return None
    host, sep, path = entry.partition("/")
    host = host.lower()
    if host.startswith("."):
        host = host[1:]
    if host.endswith("."):
        host = host[:-1]
    if not all(_LABEL.match(label) for label in host.split(".")):
        return None
    if any(ch.isspace() or ch in "?#" for ch in path):
        return None
    path = "/" + path.rstrip("/") if sep and path.strip("/") else ""
    return host, path


def _entry_matches(entry: tuple[str, str], host: str, path: str) -> bool:
    entry_host, entry_path = entry
    if host != entry_host and not host.endswith("." + entry_host):
        return False
    return entry_path == "" or path == entry_path or path.startswith(entry_path + "/")


def _best_entry(table: tuple, host: str, path: str) -> tuple[str, str] | None:
    """The matching ``(entry, tier)`` of a compiled table: the longest host, then the longest path."""
    best = None
    for parsed, entry, tier in table:
        if not _entry_matches(parsed, host, path):
            continue
        rank = (len(parsed[0]), len(parsed[1]))
        if best is None or rank > best[0]:
            best = (rank, entry, tier)
    return None if best is None else (best[1], best[2])


def _compile_tiers(domain_tiers) -> tuple:
    """The caller's ``domain_tiers`` parsed once, as ``((host, path), entry, tier)`` triples.

    Refuses (``invalid_citation_profile``) a table that is not a mapping, an entry that could
    never match, a tier outside ``AUTHORITY_TIERS``, and an entry that is the same as an
    earlier one after normalisation (letter case, a leading or trailing dot, a trailing slash).
    """
    if domain_tiers is None:
        return ()
    if not isinstance(domain_tiers, Mapping):
        raise RefusalError([Issue("/domain_tiers", reasons.INVALID_CITATION_PROFILE,
                                  "domain_tiers must be a mapping of entry to tier")])
    problems, compiled, seen = [], [], {}
    for entry, tier in domain_tiers.items():
        at = f"/domain_tiers/{_escape(entry)}"
        parsed = _parse_entry(entry)
        if parsed is None:
            problems.append(Issue(at, reasons.INVALID_CITATION_PROFILE,
                                  "entry must be a host of LDH labels, optionally followed by /path"))
        elif tier not in AUTHORITY_TIERS:
            problems.append(Issue(at, reasons.INVALID_CITATION_PROFILE, "tier must be one of AUTHORITY_TIERS"))
        elif parsed in seen:
            problems.append(Issue(at, reasons.INVALID_CITATION_PROFILE,
                                  f"entry is the same as {seen[parsed]!r} after normalisation"))
        else:
            seen[parsed] = entry
            compiled.append((parsed, entry, tier))
    if problems:
        raise RefusalError(problems)
    return tuple(compiled)


_BUILTIN_TABLE = tuple((_parse_entry(e), e, t) for e, t in BUILTIN_DOMAIN_TIERS.items())
_CHAT_SHARE_TABLE = tuple(_parse_entry(e) for e in CHAT_SHARE_ENTRIES)


def _split_raw(url: str) -> tuple[str, str | None, str]:
    """``(base, query or None, fragment-with-#)``, split as ``urlsplit`` does, keeping raw text."""
    main, hash_sign, fragment = url.partition("#")
    base, question, query = main.partition("?")
    return base, (query if question else None), hash_sign + fragment


def inspect_url(url: str, *, domain_tiers: Mapping[str, str] | None = None) -> dict[str, object]:
    """Classify ``url`` offline. Nothing is fetched.

    Returns ``url``, ``http`` (an ``http``/``https`` URL with a host), ``host``,
    ``llm_referral_leak`` with ``referral_parameters``, ``chat_share_wrapper``,
    ``bare_homepage``, ``canonical_url`` (``""`` unless a referral leak was stripped), and
    ``authority_tier`` with ``tier_source`` (``"caller"``, ``"builtin"`` or ``"default"``)
    and ``tier_entry``; the tier is ``None`` for a URL that is not ``http``/``https``.
    ``domain_tiers`` entries are searched first and override the built-in table.
    """
    if not isinstance(url, str):
        raise RefusalError([Issue("/url", reasons.INVALID_VALUE, "url must be a string")])
    return _inspect(url, _compile_tiers(domain_tiers))


def _inspect(url: str, caller: tuple) -> dict[str, object]:
    """``inspect_url`` with an already compiled caller table."""
    result: dict[str, object] = {
        "url": url,
        "http": False,
        "host": "",
        "llm_referral_leak": False,
        "referral_parameters": [],
        "chat_share_wrapper": False,
        "bare_homepage": False,
        "canonical_url": "",
        "authority_tier": None,
        "tier_source": "",
        "tier_entry": "",
    }
    try:
        parts = urlsplit(url)
        hostname = parts.hostname or ""
    except ValueError:
        return result
    if parts.scheme.lower() not in ("http", "https") or parts.netloc == "" or hostname == "":
        return result
    host = hostname[:-1] if hostname.endswith(".") else hostname
    result.update(http=True, host=host)

    base, query, fragment = _split_raw(url)
    if query is not None:
        kept, matched = [], []
        for piece in query.split("&"):
            name, eq, value = piece.partition("=")
            if eq and unquote(name) in REFERRAL_PARAMETERS and unquote(value).lower() in REFERRAL_VALUES:
                matched.append(unquote(name))
            else:
                kept.append(piece)
        if matched:
            rest = "&".join(kept)
            result["llm_referral_leak"] = True
            result["referral_parameters"] = matched
            result["canonical_url"] = base + ("?" + rest if rest else "") + fragment

    path = parts.path
    for entry in _CHAT_SHARE_TABLE:
        if _entry_matches(entry, host, path):
            result["chat_share_wrapper"] = True
            result["canonical_url"] = ""
            break
    result["bare_homepage"] = path in ("", "/") and parts.query == "" and parts.fragment == ""

    for source, table in (("caller", caller), ("builtin", _BUILTIN_TABLE)):
        best = _best_entry(table, host, path)
        if best is not None:
            result.update(authority_tier=best[1], tier_source=source, tier_entry=best[0])
            break
    else:
        result.update(authority_tier="general_web", tier_source="default")
    return result


# ----------------------------------------------------------------------------- profile shape


def _profile(body: Mapping):
    """The extension's value (which may be ``None``), or ``_ABSENT`` when the key is absent."""
    extensions = body.get("extensions")
    if isinstance(extensions, Mapping) and NAMESPACE in extensions:
        return extensions[NAMESPACE]
    return _ABSENT


def _resolve_pin(pin, index: Mapping) -> tuple | None:
    if not _deps._is_reference(pin):
        return None
    key = (pin["record_type"], pin["id"], pin["revision"])
    target = index.get(key)
    if target is None or record_digest(target) != pin["digest"]:
        return None
    return key


def _is_code(value) -> bool:
    return isinstance(value, str) and _CODE.match(value) is not None


def _is_timestamp(value) -> bool:
    return isinstance(value, str) and instant(value) is not None


def _policy_problems(policy, at: str) -> list[str]:
    if (
        isinstance(policy, Mapping)
        and set(policy) == _POLICY_KEYS
        and isinstance(policy["id"], str)
        and policy["id"] != ""
        and isinstance(policy["digest"], str)
        and DIGEST_PATTERN.match(policy["digest"]) is not None
    ):
        return []
    return [at]


def _cites_entry(entry, at: str, index: Mapping) -> tuple[list[str], dict | None]:
    """Problems (pointers) of one ``cites`` entry, and its parsed form when valid."""
    if not isinstance(entry, Mapping):
        return [at], None
    problems = [f"{at}/{_escape(k)}" for k in sorted(set(entry) - _CITES_KEYS)]
    problems += [f"{at}/{k}" for k in ("selector", "source", "analysis") if k not in entry]
    selector = entry.get("selector")
    selector_ok = "selector" in entry and not _quote_issues(selector, "")
    if "selector" in entry and not selector_ok:
        problems.append(f"{at}/selector")

    source = entry.get("source")
    source_key = None
    if "source" in entry:
        if is_marker(source) and source.get("unknown") == "not_identified":
            pass
        else:
            source_key = _resolve_pin(source, index)
            if source_key is None or source_key[0] != "resource_snapshot":
                problems.append(f"{at}/source")
                source_key = None
    snapshot = index.get(source_key) if source_key is not None else None

    identification = entry.get("identification")
    if "identification" in entry:
        if not isinstance(identification, Mapping) or set(identification) != _IDENTIFICATION_KEYS:
            problems.append(f"{at}/identification")
        else:
            if identification["method"] not in IDENTIFICATION_METHODS:
                problems.append(f"{at}/identification/method")
            if identification["confidence"] not in IDENTIFICATION_CONFIDENCES:
                problems.append(f"{at}/identification/confidence")
            elif identification["confidence"] == "exact":
                locator = snapshot.get("locator") if snapshot is not None else None
                if not (
                    identification["method"] == "link_in_source"
                    and isinstance(locator, str)
                    and selector_ok
                    and locator in selector["exact"]
                ):
                    problems.append(f"{at}/identification/confidence")
            if not _is_timestamp(identification["performed_at"]):
                problems.append(f"{at}/identification/performed_at")
            if not _is_code(identification["performed_by"]):
                problems.append(f"{at}/identification/performed_by")
    elif "source" in entry and _deps._is_reference(source):
        problems.append(f"{at}/identification")

    analysis = entry.get("analysis")
    status = finding = None
    if "analysis" in entry:
        status = analysis.get("status") if isinstance(analysis, Mapping) else None
        if status not in ANALYSIS_STATUSES:
            problems.append(f"{at}/analysis")
        else:
            problems += [f"{at}/analysis/{_escape(k)}" for k in sorted(set(analysis) - _ANALYSIS_KEYS[status])]
            if "policy" in analysis:
                problems += _policy_problems(analysis["policy"], f"{at}/analysis/policy")
            if status == "analysed":
                content = snapshot.get("content") if snapshot is not None else None
                if not (isinstance(content, Mapping) and content.get("retained") is True):
                    problems.append(f"{at}/analysis/status")
            if status == "not_analysed" or "reason" in analysis:
                if analysis.get("reason") not in NOT_ANALYSED_REASONS:
                    problems.append(f"{at}/analysis/reason")
            if status == "not_analysed":
                terms = analysis.get("terms")
                if "terms" in analysis:
                    if not (
                        isinstance(terms, Mapping)
                        and set(terms) == _TERMS_KEYS
                        and isinstance(terms["locator"], str)
                        and _LOCATOR.match(terms["locator"]) is not None
                        and _is_timestamp(terms["read_at"])
                    ):
                        problems.append(f"{at}/analysis/terms")
                elif analysis.get("reason") == "terms_restrict_automated_use":
                    problems.append(f"{at}/analysis/terms")
            if status == "human_reviewed":
                review = analysis.get("review")
                if not (
                    isinstance(review, Mapping)
                    and set(review) == _REVIEW_KEYS
                    and _is_code(review["reviewer_role"])
                    and _is_timestamp(review["reviewed_at"])
                    and review["finding"] in REVIEW_FINDINGS
                ):
                    problems.append(f"{at}/analysis/review")
                else:
                    finding = review["finding"]
    if problems:
        return problems, None
    return [], {
        "selector": selector,
        "verified": status == "analysed" or (status == "human_reviewed" and finding == "consistent"),
    }


def _citation_entry(entry, at: str, index: Mapping) -> tuple[list[str], dict | None]:
    if not isinstance(entry, Mapping):
        return [at], None
    problems = [f"{at}/{_escape(k)}" for k in sorted(set(entry) - _CITATION_KEYS)]
    key = _resolve_pin(entry.get("pin"), index)
    if key is None or key[0] not in PROFILED_TYPES:
        problems.append(f"{at}/pin")
    if "claim_criticality" in entry and entry["claim_criticality"] not in CLAIM_CRITICALITIES:
        problems.append(f"{at}/claim_criticality")
    if "selector" in entry and not _deps._is_structured_selection(entry["selector"]):
        problems.append(f"{at}/selector")
    if "upstream_disclosed" in entry and not isinstance(entry["upstream_disclosed"], bool):
        problems.append(f"{at}/upstream_disclosed")
    if problems:
        return problems, None
    return [], {
        "key": key,
        "criticality": entry.get("claim_criticality"),
        "selector": entry.get("selector"),
        "disclosed": entry.get("upstream_disclosed") is True,
    }


def _profile_problems(body: Mapping, value, index: Mapping, tiers: tuple) -> tuple[list[str], dict]:
    """Pointers of every shape problem in a record's profile, and the parsed valid parts."""
    rtype = body.get("record_type")
    parsed: dict = {"criticality": None, "citations": [], "cites": [], "excerpt": False, "tier": None}
    if rtype not in PROFILED_TYPES or not isinstance(value, Mapping):
        return [_POINTER], parsed
    if rtype == "resource_snapshot":
        allowed = _SNAPSHOT_KEYS
    elif rtype == "source_assertion":
        allowed = _ASSERTION_KEYS
    else:
        allowed = _CLAIM_KEYS
    problems = [f"{_POINTER}/{_escape(k)}" for k in sorted(set(value) - allowed)]

    if rtype == "resource_snapshot":
        reason = value.get("authority_override_reason")
        if "authority_override_reason" in value and (not isinstance(reason, str) or reason.strip() == ""):
            problems.append(f"{_POINTER}/authority_override_reason")
        if "authority_tier" in value:
            tier = value["authority_tier"]
            if tier not in AUTHORITY_TIERS:
                problems.append(f"{_POINTER}/authority_tier")
            else:
                locator = body.get("locator")
                found = _inspect(locator, tiers)["authority_tier"] if isinstance(locator, str) else None
                if found == "unverified_ugc" and tier != "unverified_ugc" and "authority_override_reason" not in value:
                    problems.append(f"{_POINTER}/authority_tier")
                else:
                    parsed["tier"] = tier
        return problems, parsed

    if "claim_criticality" in value:
        if value["claim_criticality"] in CLAIM_CRITICALITIES:
            parsed["criticality"] = value["claim_criticality"]
        else:
            problems.append(f"{_POINTER}/claim_criticality")
    if "citations" in value:
        citations = value["citations"]
        if not isinstance(citations, list) or len(citations) > MAX_CITATIONS:
            problems.append(f"{_POINTER}/citations")
        else:
            for position, entry in enumerate(citations):
                at = f"{_POINTER}/citations/{position}"
                found, item = _citation_entry(entry, at, index)
                problems += found
                if item is not None:
                    parsed["citations"].append({**item, "pointer": at})
    if "excerpt_of_upstream" in value:
        if isinstance(value["excerpt_of_upstream"], bool):
            parsed["excerpt"] = value["excerpt_of_upstream"]
        else:
            problems.append(f"{_POINTER}/excerpt_of_upstream")
    if "cites" in value:
        cites = value["cites"]
        if not isinstance(cites, list) or len(cites) > MAX_CITES:
            problems.append(f"{_POINTER}/cites")
        else:
            for position, entry in enumerate(cites):
                at = f"{_POINTER}/cites/{position}"
                found, item = _cites_entry(entry, at, index)
                problems += found
                if item is not None:
                    parsed["cites"].append({**item, "pointer": at})
    return problems, parsed


# ----------------------------------------------------------------------------- the bundle check


def _content_lookup(contents) -> Callable[[tuple], bytes | None]:
    if contents is None:
        return lambda _key: None
    if callable(contents) and not isinstance(contents, Mapping):
        return contents
    if not isinstance(contents, Mapping):
        raise RefusalError([Issue("/contents", reasons.INVALID_CONTENT_INPUT, "contents must be a mapping, a callable or None")])

    def lookup(key: tuple):
        if key in contents:
            return contents[key]
        return contents.get(_deps.label(key))

    return lookup


def check_citation_hygiene(
    records: Iterable[Mapping],
    *,
    contents: Mapping | None = None,
    domain_tiers: Mapping[str, str] | None = None,
    strict: bool = True,
    scope: str = "bundle",
) -> list[HygieneIssue]:
    """Every citation-hygiene finding in a bundle, sorted.

    ``scope="bundle"`` (the default, and ``verify_bundle(check_hygiene=True)``) applies the
    rules to every record with this profile's defaults: a ``source_assertion`` without a
    declared ``claim_criticality`` counts as ``institutional_factual``. ``scope="profiled"``
    (what ``verify_bundle`` runs when a record carries the extension) applies them only to
    the records that carry it and to the ``resource_snapshot`` records they cite. ``strict``
    changes severity only. Quote checks use only bytes whose digest matches the cited
    record; ``contents`` maps ``(record_type, id, revision)`` or ``"type/id/rN"`` to bytes.
    """
    if scope not in SCOPES:
        raise RefusalError([Issue("/scope", reasons.INVALID_VALUE, "scope must be 'bundle' or 'profiled'")])
    tiers = _compile_tiers(domain_tiers)
    lookup = _content_lookup(contents)
    severity = "error" if strict else "warning"
    found: set[HygieneIssue] = set()

    def add(key: tuple, pointer: str, code: str, level: str, url: str = "") -> None:
        found.add(HygieneIssue(_deps.label(key), pointer, code, level, url))

    # A record that cannot be indexed is reported by its position ("#<n>") and skipped.
    # With a duplicate key the last record wins, as in verify_bundle.
    index: dict[tuple, Mapping] = {}
    for position, body in enumerate(records):
        problem = _unindexable(body)
        if problem is not None:
            found.add(HygieneIssue(f"#{position}", problem, reasons.INVALID_CITATION_PROFILE, "error"))
            continue
        index[(body["record_type"], body["id"], body["revision"])] = body

    verified: dict[tuple, bytes | None] = {}

    def bytes_for(key: tuple) -> bytes | None:
        if key not in verified:
            body, data = index.get(key), lookup(key)
            ok = body is not None and data is not None and verify(body, content=bytes(data)).content_identity == "match"
            verified[key] = bytes(data) if ok else None
        return verified[key]

    def text_for(key: tuple) -> str | None:
        data = bytes_for(key)
        if data is None:
            return None
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            return None

    parsed: dict[tuple, dict] = {}
    for key, body in index.items():
        value = _profile(body)
        if value is _ABSENT:
            continue
        problems, parsed[key] = _profile_problems(body, value, index, tiers)
        for pointer in problems:
            add(key, pointer, reasons.INVALID_CITATION_PROFILE, "error")

    def criticality(key: tuple) -> str | None:
        declared = parsed.get(key, {}).get("criticality")
        if declared is not None:
            return declared
        return "institutional_factual" if key[0] == "source_assertion" else None

    def citations_of(key: tuple) -> list[dict]:
        """Every resolved citation of a claim: a ``source_assertion``'s resource, then its entries."""
        body = index[key]
        cited = []
        if key[0] == "source_assertion":
            resource = _resolve_pin(body.get("resource"), index)
            if resource is not None:
                cited.append({"key": resource, "criticality": None, "selector": None, "disclosed": False,
                              "pointer": "/resource", "entry": False})
        cited += [{**c, "entry": True} for c in parsed.get(key, {}).get("citations", [])]
        return cited

    if scope == "bundle":
        claims = sorted(k for k in index if k[0] in CLAIM_TYPES)
        in_scope = set(index)
    else:
        claims = sorted(k for k in parsed if k[0] in CLAIM_TYPES)
        in_scope = set(parsed)
        for key in claims:
            in_scope.update(c["key"] for c in citations_of(key) if c["key"][0] == "resource_snapshot")
            value = _profile(index[key])
            cites = value.get("cites") if isinstance(value, Mapping) else None
            for entry in cites if isinstance(cites, list) else []:
                source = _resolve_pin(entry.get("source"), index) if isinstance(entry, Mapping) else None
                if source is not None and source[0] == "resource_snapshot":
                    in_scope.add(source)

    # URL and locator rules on snapshots in scope.
    inspected: dict[tuple, dict] = {}
    for key in sorted(k for k in in_scope if k[0] == "resource_snapshot"):
        locator = index[key].get("locator")
        if not isinstance(locator, str):
            continue
        info = inspected[key] = _inspect(locator, tiers)
        if info["chat_share_wrapper"]:
            add(key, "/locator", reasons.CHAT_SHARE_WRAPPER_URL, "error")
        if info["llm_referral_leak"]:
            add(key, "/locator", reasons.LLM_REFERRAL_LEAK, "error", info["canonical_url"])

    def tier_of(key: tuple) -> str | None:
        declared = parsed.get(key, {}).get("tier")
        if declared is not None:
            return declared
        info = inspected.get(key)
        if info is None and isinstance(index[key].get("locator"), str):
            info = inspected[key] = _inspect(index[key]["locator"], tiers)
        return info["authority_tier"] if info is not None else None

    # Authority, retention, homepage and upstream rules on claims.
    for key in claims:
        claim_level = criticality(key)
        cited = citations_of(key)
        for c in cited:
            level = c["criticality"] or claim_level
            target_key = c["key"]
            if target_key[0] == "source_assertion" and c["entry"]:
                target_profile = parsed.get(target_key)
                if target_profile is not None and target_profile["excerpt"]:
                    add(key, c["pointer"] + "/pin", reasons.UPSTREAM_EXCERPT_AS_SUPPORT, "error")
            if target_key[0] != "resource_snapshot" or level not in SUPPORTING_CRITICALITIES:
                continue
            target = index[target_key]
            pointer = c["pointer"] + ("/pin" if c["entry"] else "")
            if tier_of(target_key) == "unverified_ugc":
                add(key, pointer, reasons.AUTHORITY_TIER_MISMATCH, severity)
            content = target.get("content")
            if isinstance(content, Mapping) and content.get("retained") is False:
                add(key, pointer, reasons.UNRETAINED_PRIMARY_CLAIM, severity)
            info = inspected.get(target_key)
            if info is None and isinstance(target.get("locator"), str):
                info = inspected[target_key] = _inspect(target["locator"], tiers)
            if info is not None and info["http"] and info["bare_homepage"]:
                add(target_key, "/locator", reasons.BARE_HOMEPAGE_CITATION, severity)

        assertion_citations = [c for c in cited if c["entry"] and c["key"][0] == "source_assertion"]
        if not assertion_citations:
            continue
        upstream = [parsed.get(c["key"], {}).get("cites", []) for c in assertion_citations]
        if not all(upstream) or any(entry["verified"] for entries in upstream for entry in entries):
            continue
        retained_support = any(
            c["key"][0] == "resource_snapshot"
            and isinstance(index[c["key"]].get("content"), Mapping)
            and index[c["key"]]["content"].get("retained") is True
            for c in cited
        )
        for c in assertion_citations:
            level = c["criticality"] or claim_level
            if level not in SUPPORTING_CRITICALITIES:
                continue
            blocking = strict and level == "quantitative" and not c["disclosed"] and not retained_support
            add(key, c["pointer"], reasons.UNVERIFIED_UPSTREAM, "error" if blocking else "warning")

    # Verbatim quotes against digest-verified bytes.
    for key in sorted(in_scope):
        body = index[key]
        if key[0] == "source_assertion" and (scope == "bundle" or key in parsed):
            resource = _resolve_pin(body.get("resource"), index)
            text = text_for(resource) if resource is not None else None
            if text is not None:
                quote = body.get("quote")
                if isinstance(quote, Mapping) and quote.get("verbatim") is True and isinstance(quote.get("exact"), str):
                    if quote["exact"] not in text:
                        add(key, "/quote/exact", reasons.VERBATIM_QUOTE_MISMATCH, "error")
                selector = body.get("selector")
                text_quote = selector.get("text_quote") if isinstance(selector, Mapping) else None
                if isinstance(text_quote, Mapping) and not is_marker(text_quote) and not _quote_issues(text_quote, ""):
                    # As check_selector: prefix + exact + suffix occurs exactly once.
                    if text.count(text_quote["prefix"] + text_quote["exact"] + text_quote["suffix"]) != 1:
                        add(key, "/selector/text_quote", reasons.VERBATIM_QUOTE_MISMATCH, "error")
                for entry in parsed.get(key, {}).get("cites", []):
                    if not _deps._unique_anchor(text, entry["selector"]):
                        add(key, entry["pointer"] + "/selector", reasons.VERBATIM_QUOTE_MISMATCH, "error")
        for c in parsed.get(key, {}).get("citations", []):
            if _quote_selector(c["selector"]):
                data = bytes_for(c["key"])
                if (
                    data is not None
                    and _quote_checkable(c["selector"], data)
                    and _deps._extract_slice_digest(c["selector"], index[c["key"]], data) is None
                ):
                    add(key, c["pointer"] + "/selector", reasons.VERBATIM_QUOTE_MISMATCH, "error")
        extensions = body.get("extensions")
        profile_v3 = extensions.get(_deps.NAMESPACE_V3) if isinstance(extensions, Mapping) else None
        if isinstance(profile_v3, Mapping) and isinstance(profile_v3.get("depends_on"), list):
            base = _deps._pointer_for(_deps.NAMESPACE_V3)
            for position, edge in enumerate(profile_v3["depends_on"]):
                if not isinstance(edge, Mapping) or not _quote_selector(edge.get("selection")):
                    continue
                target = _resolve_pin(edge.get("pin"), index)
                data = bytes_for(target) if target is not None else None
                if (
                    data is not None
                    and _quote_checkable(edge["selection"], data)
                    and _deps._extract_slice_digest(edge["selection"], index[target], data) is None
                ):
                    add(key, f"{base}/depends_on/{position}/selection", reasons.VERBATIM_QUOTE_MISMATCH, "error")
    return sorted(found)


def _unindexable(body) -> str | None:
    """The pointer of the first field that keeps ``body`` out of the index, or ``None`` if it indexes."""
    if not isinstance(body, Mapping):
        return ""
    if not isinstance(body.get("record_type"), str):
        return "/record_type"
    if not isinstance(body.get("id"), str):
        return "/id"
    revision = body.get("revision")
    if not isinstance(revision, int) or isinstance(revision, bool):
        return "/revision"
    return None


def _quote_checkable(selection: Mapping, data: bytes) -> bool:
    """Whether ``data`` can be read for this quote-carrying selection (A1 item 3).

    Bytes that are not UTF-8, a JSON object that is not a block map, or a cited block
    without ``text`` leave the quote unresolvable: it cannot be checked, which is not a
    mismatch. A block map without the cited block is checkable, and the quote is missing.
    """
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    if selection["kind"] == "document_span":
        doc = _deps._json_object(data)
        if doc is not None:
            blocks = doc.get("blocks")
            if not isinstance(blocks, Mapping):
                return False
            if selection["block_id"] in blocks:
                block = blocks[selection["block_id"]]
                return isinstance(block, Mapping) and isinstance(block.get("text"), str)
    return True


def _quote_selector(selection) -> bool:
    """A structured selection that carries a verbatim quote: ``text_quote`` or a quoted ``document_span``."""
    if not isinstance(selection, Mapping) or not _deps._is_structured_selection(selection):
        return False
    return selection["kind"] == "text_quote" or (selection["kind"] == "document_span" and "quote" in selection)


def carries_profile(records: Iterable[Mapping]) -> bool:
    """Whether any record carries ``org.comuvia.citation-hygiene/v1`` in its extensions."""
    return any(isinstance(b, Mapping) and _profile(b) is not _ABSENT for b in records)
