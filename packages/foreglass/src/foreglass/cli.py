"""The ``foreglass`` command-line interface (offline verification & inspection, stdlib only).

Exit codes: 0 success; 1 verification failure or refusal; 2 usage error.
No network request is made by any subcommand here.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
from pathlib import Path

from comuvia import RefusalError, parse_json

from . import __version__
from .capabilities import capabilities
from .catalog import check_reading_freshness
from .open_data import find_catalog_dataset, verify_fed_sloos, verify_open_data_bytes
from .radar import verify_radar_state

OK, FAILED, USAGE = 0, 1, 2


class _Output:
    def __init__(self, as_json: bool):
        self.as_json = as_json

    def emit(self, data: dict, lines: list[str]) -> None:
        if self.as_json:
            print(json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True))
        else:
            for line in lines:
                print(line)


def _issues(issues) -> list[dict]:
    return [{"pointer": i.pointer, "code": i.code, "message": i.message} for i in issues]


def _issue_lines(issues) -> list[str]:
    return [f"  {i.code} at '{i.pointer}': {i.message}" for i in issues]


def _today_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d")


def _cmd_capabilities(args, out: _Output) -> int:
    caps = capabilities()
    lines = [f"{k}: {v}" for k, v in sorted(caps.items())]
    out.emit(caps, lines)
    return OK


def _cmd_check_freshness(args, out: _Output) -> int:
    raw = Path(args.file).read_bytes()
    as_of = args.as_of or _today_iso()
    res = check_reading_freshness(
        raw,
        as_of_date=as_of,
        max_reading_age_days=args.max_reading_age_days,
        max_oldest_leg_age_days=args.max_oldest_leg_age_days,
    )
    data = {
        "ok": res.ok,
        "as_of_date": res.as_of_date,
        "reading_date": res.reading_date,
        "reading_age_days": res.reading_age_days,
        "oldest_leg_through": res.oldest_leg_through,
        "oldest_leg_age_days": res.oldest_leg_age_days,
        "is_held": res.is_held,
        "status": res.status,
        "issues": _issues(res.issues),
    }
    lines = [
        f"{'OK' if res.ok else 'FAIL'} reading_date={res.reading_date} (age={res.reading_age_days}d) "
        f"oldest_leg={res.oldest_leg_through} (age={res.oldest_leg_age_days}d) "
        f"held={res.is_held} status={res.status}"
    ] + _issue_lines(res.issues)
    out.emit(data, lines)
    return OK if res.ok else FAILED


def _cmd_verify_radar(args, out: _Output) -> int:
    raw = Path(args.file).read_bytes()
    res = verify_radar_state(raw, expected_raw_sha256=args.expected_sha256)
    data = {
        "ok": res.ok,
        "raw_sha256": res.raw_sha256,
        "declared_sha256": res.declared_sha256,
        "computed_sha256": res.computed_sha256,
        "digest_match": res.digest_match,
        "schema_version": res.schema_version,
        "issues": _issues(res.issues),
    }
    lines = [
        f"{'OK' if res.ok else 'FAIL'} radar_state schema={res.schema_version} "
        f"digest_match={res.digest_match} raw={res.raw_sha256}"
    ] + _issue_lines(res.issues)
    out.emit(data, lines)
    return OK if res.ok else FAILED


def _cmd_verify_open_data(args, out: _Output) -> int:
    raw = Path(args.file).read_bytes()
    cat_entry = None
    if args.catalog:
        if not args.dataset_id:
            print("foreglass: error: --catalog requires --dataset-id", file=sys.stderr)
            return USAGE
        cat_bytes = Path(args.catalog).read_bytes()
        cat_entry = find_catalog_dataset(cat_bytes, args.dataset_id)
        if cat_entry is None:
            data = {"ok": False, "error": f"dataset {args.dataset_id!r} not found in {args.catalog}"}
            out.emit(data, [f"FAIL: {data['error']}"])
            return FAILED
    res = verify_open_data_bytes(
        raw,
        expected_sha256=args.expected_sha256,
        expected_bytes=args.expected_bytes,
        catalog_entry=cat_entry,
        format=args.format,
        table_id=args.table_id,
    )
    data = {
        "ok": res.ok,
        "format": res.format,
        "raw_sha256": res.raw_sha256,
        "byte_length": res.byte_length,
        "expected_sha256": res.expected_sha256,
        "expected_bytes": res.expected_bytes,
        "dataset_id": res.dataset_id,
        "table_id": res.table_id,
        "issues": _issues(res.issues),
    }
    lines = [
        f"{'OK' if res.ok else 'FAIL'} open-data format={res.format} bytes={res.byte_length} sha256={res.raw_sha256}"
    ] + _issue_lines(res.issues)
    out.emit(data, lines)
    return OK if res.ok else FAILED


def _cmd_verify_sloos(args, out: _Output) -> int:
    raw = Path(args.file).read_bytes()
    cat_entry = None
    if args.catalog:
        cat_bytes = Path(args.catalog).read_bytes()
        cat_entry = find_catalog_dataset(cat_bytes, args.dataset_id)
        if cat_entry is None:
            data = {"ok": False, "error": f"dataset {args.dataset_id!r} not found in {args.catalog}"}
            out.emit(data, [f"FAIL: {data['error']}"])
            return FAILED
    res = verify_fed_sloos(
        raw,
        expected_sha256=args.expected_sha256,
        catalog_entry=cat_entry,
        as_of_date=args.as_of,
    )
    data = {
        "ok": res.ok,
        "dataset_id": res.dataset_id,
        "schema": res.schema,
        "raw_sha256": res.raw_sha256,
        "byte_length": res.byte_length,
        "catalog_match": res.catalog_match,
        "counts_match": res.counts_match,
        "originator_digests_valid": res.originator_digests_valid,
        "pit_clean": res.pit_clean,
        "issues": _issues(res.issues),
    }
    lines = [
        f"{'OK' if res.ok else 'FAIL'} sloos dataset={res.dataset_id} counts={res.counts_match} "
        f"originators={res.originator_digests_valid} pit_clean={res.pit_clean}"
    ] + _issue_lines(res.issues)
    out.emit(data, lines)
    return OK if res.ok else FAILED


def _cmd_verify_commitment(args, out: _Output) -> int:
    from . import verify as _verify

    doc = parse_json(Path(args.ledger).read_bytes())
    if not isinstance(doc, dict) or not isinstance(doc.get("lanes"), list):
        data = {"ok": False, "error": "ledger JSON must be an object with a 'lanes' array"}
        out.emit(data, [f"FAIL: {data['error']}"])
        return FAILED
    lanes = doc["lanes"]
    if args.lane_id:
        selected = [lane for lane in lanes if isinstance(lane, dict) and lane.get("id") == args.lane_id]
        if not selected:
            data = {"ok": False, "error": f"lane {args.lane_id!r} not found"}
            out.emit(data, [f"FAIL: {data['error']}"])
            return FAILED
    else:
        selected = [lane for lane in lanes if isinstance(lane, dict) and lane.get("seal_reveal") is not None]

    checks = []
    for lane in selected:
        chk = _verify.verify_held_commitment_v2(lane)
        checks.append({
            "lane_id": lane.get("id"),
            "code": chk.code,
            "subject": chk.subject,
            "verdict": chk.verdict,
            "label": chk.label,
            "detail": chk.detail,
        })
    passed = sum(1 for c in checks if c["verdict"] == "supported")
    failed = sum(1 for c in checks if c["verdict"] == "contradicted")
    ok = bool(checks) and failed == 0 and passed == len(checks)
    data = {"ok": ok, "checked": len(checks), "passed": passed, "failed": failed, "results": checks}
    lines = [f"{'OK' if ok else 'FAIL'} commitments checked={len(checks)} passed={passed} failed={failed}"]
    for c in checks:
        lines.append(f"  {c['label']:<4} {c['lane_id']}: {c['detail']}")
    out.emit(data, lines)
    return OK if ok else FAILED


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="machine-readable JSON output")
    parser = argparse.ArgumentParser(
        prog="foreglass",
        description="Offline verification and inspection CLI for public ForeGlass artifacts.",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable JSON output")
    parser.add_argument("--version", action="version", version=f"foreglass {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("capabilities", parents=[common], help="print foreglass package capabilities")
    p.set_defaults(handler=_cmd_capabilities)

    p = sub.add_parser("check-freshness", parents=[common], help="check latest.json freshness, oldest-leg age, and freeze-hold state")
    p.add_argument("file", help="path to latest.json reading artifact")
    p.add_argument("--as-of", help="ISO YYYY-MM-DD reference date (default: today UTC)")
    p.add_argument("--max-reading-age-days", type=int, help="maximum allowed reading age in days")
    p.add_argument("--max-oldest-leg-age-days", type=int, help="maximum allowed oldest-leg age in days")
    p.set_defaults(handler=_cmd_check_freshness)

    p = sub.add_parser("verify-radar", parents=[common], help="verify radar_state.json schema and self-hash offline")
    p.add_argument("file", help="path to radar_state.json")
    p.add_argument("--expected-sha256", help="optional expected 64-hex raw SHA-256")
    p.set_defaults(handler=_cmd_verify_radar)

    p = sub.add_parser("verify-open-data", parents=[common], help="verify exact bytes and SHA-256 of an Open-Data file")
    p.add_argument("file", help="path to open-data JSON, CSV, or Parquet file")
    p.add_argument("--catalog", help="path to Open-Data catalog.json")
    p.add_argument("--dataset-id", help="dataset id inside catalog.json")
    p.add_argument("--format", choices=("json", "csv", "parquet"), default="json")
    p.add_argument("--table-id", help="companion table id (for csv/parquet companion tables)")
    p.add_argument("--expected-sha256", help="expected 64-hex SHA-256 digest")
    p.add_argument("--expected-bytes", type=int, help="expected exact byte length")
    p.set_defaults(handler=_cmd_verify_open_data)

    p = sub.add_parser("verify-sloos", parents=[common], help="verify Pack #17 Fed SLOOS dataset offline")
    p.add_argument("file", help="path to fed-sloos JSON file")
    p.add_argument("--catalog", help="optional path to Open-Data catalog.json")
    p.add_argument("--dataset-id", default="us-fed-sloos-bank-lending", help="dataset id in catalog.json")
    p.add_argument("--as-of", help="optional ISO YYYY-MM-DD PIT cutoff date")
    p.add_argument("--expected-sha256", help="optional expected 64-hex raw SHA-256")
    p.set_defaults(handler=_cmd_verify_sloos)

    p = sub.add_parser("verify-commitment", parents=[common], help="verify recipe-v2 held_commitment openings in a ledger JSON")
    p.add_argument("ledger", help="path to Verification Explorer ledger.json")
    p.add_argument("--lane-id", help="verify one specific lane id (default: every lane with seal_reveal)")
    p.set_defaults(handler=_cmd_verify_commitment)

    return parser


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if raw_argv and raw_argv[0] == "verify":
        from . import verify as _verify

        return _verify.main(raw_argv[1:])
    parser = build_parser()
    args = parser.parse_args(raw_argv)
    out = _Output(bool(getattr(args, "json", False)))
    try:
        return args.handler(args, out)
    except (FileNotFoundError, ValueError, RefusalError) as error:
        out.emit({"ok": False, "error": str(error)}, [f"FAIL: {error}"])
        return FAILED


if __name__ == "__main__":
    sys.exit(main())
