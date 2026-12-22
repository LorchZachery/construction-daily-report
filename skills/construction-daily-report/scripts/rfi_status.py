#!/usr/bin/env python3
"""RFI log status: open, overdue, due soon, answered but not closed, and who has the ball, as of a day.

Reads an RFI log export (Procore, Autodesk Build, JobPlanner, Buildertrend or any spreadsheet with number,
subject, status, ball in court, due, initiated and closed columns), or JobPlanner RFIs from fetch_jobplanner.py.

Examples:
  python3 rfi_status.py rfi-log.csv
  python3 rfi_status.py rfi-log.xlsx --as-of 2026-12-18 --previous last-week.json --save-snapshot this-week.json
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import datetime as dt  # noqa: E402
from dailykit import (ReportError, compute_rfis, empty_snapshot, fmt_num, load_file, load_previous, parse_date,  # noqa: E402
                      render_rfi_section, rfi_changes, to_jsonable)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", help="RFI log exports (CSV, TSV, XLSX) or JobPlanner JSON")
    ap.add_argument("--as-of", help="the day to measure from (default today)")
    ap.add_argument("--soon-days", type=int, default=3)
    ap.add_argument("--project", help="project name for the heading")
    ap.add_argument("--previous", help="snapshot from an earlier run, to list what changed")
    ap.add_argument("--save-snapshot", help="save this run's RFIs for the next --previous")
    ap.add_argument("--all", action="store_true", help="also list every open RFI")
    ap.add_argument("--day-first", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        day = parse_date(args.as_of, args.day_first) if args.as_of else dt.date.today()
        if not day:
            raise ReportError(f"Can't read --as-of '{args.as_of}'.")
        snap = empty_snapshot(day, args.project)
        opts = {"day_first": args.day_first, "rfi_only": True}
        for f in args.files:
            multi = f.lower().endswith((".json", ".xlsx", ".xlsm"))
            load_file(snap, f, opts, force_kind=None if multi else "rfi")
        if not snap["rfis"]:
            raise ReportError("No RFIs found in the file(s). Run inspect_export.py to see how the columns were read.")
        r = compute_rfis(snap["rfis"], day, args.soon_days)
        if args.previous:
            prev = load_previous(args.previous, opts)
            r["changes"] = rfi_changes(prev["rfis"], snap["rfis"])
            snap["warnings"].extend(prev["warnings"])
        if args.save_snapshot:
            try:
                with open(args.save_snapshot, "w", encoding="utf-8") as fh:
                    json.dump(to_jsonable(snap), fh, indent=1)
            except OSError as e:
                raise ReportError(f"Can't write {args.save_snapshot}: {e.strerror or e}")
        if args.json:
            print(json.dumps(to_jsonable({"as_of": day.isoformat(), **r, "warnings": snap["warnings"],
                                          "inputs": snap["inputs"]}), indent=1))
            return 0
        title = f"# RFI status{': ' + args.project if args.project else ''}, as of {day.isoformat()}"
        out = [title, ""] + render_rfi_section(r, heading="## Summary")
        if args.all and r["open"]:
            out += ["## Every open RFI", "", "| RFI | Subject | Ball in court | Initiated | Due | Days open |",
                    "|---|---|---|---|---|---:|"]
            for x in r["open"]:
                out.append(f"| {x.get('number') or ''} | {(x.get('subject') or '').replace('|', '/')} | "
                           f"{x.get('ball_in_court') or ''} | {x.get('created') or ''} | {x.get('due') or ''} | "
                           f"{x['days_open'] if x['days_open'] is not None else ''} |")
            out.append("")
        if snap["warnings"]:
            out += ["## Check", ""] + [f"- {w}" for w in snap["warnings"]] + [""]
        print("\n".join(out).rstrip())
    except ReportError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):  # Windows pipes default to cp1252, which can't print emoji
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
