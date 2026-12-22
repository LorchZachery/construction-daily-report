#!/usr/bin/env python3
"""Draft today's owner update for one construction project from daily log and RFI exports.

Reads Procore, Buildertrend, JobPlanner or homemade exports (CSV, TSV, XLSX), JobPlanner API snapshots from
fetch_jobplanner.py, or a saved snapshot. Computes manpower and hours by company, weather, delays,
inspections, deliveries, and RFIs (open, overdue, due soon, ball in court, what changed since the last update),
and prints a ready-to-edit owner update in markdown (or --json).

Examples:
  python3 owner_update.py daily-log.csv rfi-log.xlsx --project "Elm St Clinic" --date 2026-12-18
  python3 owner_update.py jobplanner-2026-12-18.json --previous last-update.json --save-snapshot today.json
"""
import argparse
import datetime as dt
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dailykit import (ReportError, compute, empty_snapshot, load_file, load_previous, parse_date,  # noqa: E402
                      pick_date, render_markdown, to_jsonable)


def build_snapshot(files, args):
    snap = empty_snapshot(project=args.project)
    opts = {"day_first": args.day_first, "hours_mode": "total" if args.hours_are_total else "auto"}
    for f in files:
        load_file(snap, f, opts)
    for f in args.rfis or []:
        load_file(snap, f, opts, force_kind="rfi")
    for f in args.log or []:
        load_file(snap, f, opts, force_kind="log")
    if args.project:
        snap["project"]["name"] = args.project
    return snap


def add_notes(snap, path, day):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            lines = [ln.strip() for ln in fh]
    except OSError as e:
        raise ReportError(f"Can't read the notes file {path}: {e.strerror or e}")
    first = True
    for line in lines:
        if not line:
            continue
        if first and re.match(r"(?i)^(superintendent'?s? )?(daily )?notes?\b", line) and len(line) < 70 \
                and not line.startswith(("-", "*", "•")):
            first = False
            continue  # a title line such as "Notes 12/18 - Elm St"
        first = False
        line = re.sub(r"^([-*•]|\d+[.)])\s+", "", line)
        snap["notes"].append({"date": day.isoformat(), "category": "", "text": line, "from": os.path.basename(path)})


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="*", help="daily log / RFI log exports (CSV, TSV, XLSX) or JSON snapshots; "
                                             "the kind of each table is detected from its headers")
    ap.add_argument("--rfis", action="append", help="a file that is definitely an RFI log")
    ap.add_argument("--log", action="append", help="a file that is definitely a daily log")
    ap.add_argument("--notes", help="a text file of the superintendent's notes, one item per line")
    ap.add_argument("--project", help="project name for the heading")
    ap.add_argument("--date", help="report day (YYYY-MM-DD or M/D/YYYY); default: the snapshot's day or the "
                                   "latest day in the log")
    ap.add_argument("--previous", help="snapshot saved by the last run (--save-snapshot), to list what changed")
    ap.add_argument("--save-snapshot", help="write today's normalized data here for tomorrow's --previous")
    ap.add_argument("--soon-days", type=int, default=3, help="'due soon' window for RFIs (default 3 days)")
    ap.add_argument("--lookahead", help="one line for the look-ahead section")
    ap.add_argument("--hours-are-total", action="store_true",
                    help="the Hours column is already the crew total (don't multiply by workers)")
    ap.add_argument("--day-first", action="store_true", help="dates are day/month/year")
    ap.add_argument("--no-sources", action="store_true", help="leave out the 'where these numbers came from' box")
    ap.add_argument("--json", action="store_true", help="print the computed facts as JSON")
    args = ap.parse_args(argv)
    if not args.files and not args.rfis and not args.log:
        ap.error("give at least one export file (or a JobPlanner snapshot from fetch_jobplanner.py)")
    try:
        day = None
        if args.date:
            day = parse_date(args.date, args.day_first)
            if not day:
                raise ReportError(f"Can't read --date '{args.date}'. Use YYYY-MM-DD.")
        snap = build_snapshot(args.files, args)
        day = pick_date(snap, day)
        snap["date"] = day.isoformat()
        if args.notes:
            add_notes(snap, args.notes, day)
        previous = None
        if args.previous:
            previous = load_previous(args.previous, {"day_first": args.day_first})
            snap["warnings"].extend(w for w in previous["warnings"] if w.endswith("no RFI changes are listed."))
        facts = compute(snap, day, previous=previous, soon_days=args.soon_days)
        if args.save_snapshot:
            try:
                with open(args.save_snapshot, "w", encoding="utf-8") as fh:
                    json.dump(to_jsonable(snap), fh, indent=1)
            except OSError as e:
                raise ReportError(f"Can't write {args.save_snapshot}: {e.strerror or e}")
        if args.json:
            print(json.dumps(to_jsonable(facts), indent=1))
        else:
            sys.stdout.write(render_markdown(facts, include_sources=not args.no_sources, lookahead=args.lookahead))
    except ReportError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):  # Windows pipes default to cp1252, which can't print emoji
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
