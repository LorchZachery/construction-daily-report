#!/usr/bin/env python3
"""Fetch one JobPlanner project's daily report for a day, plus its RFIs, through the JobPlanner API (v2).

The API key comes from JOBPLANNER_API_KEY in the environment for this one command (or a hidden prompt).
It is never saved, printed or put in a URL, and the saved JSON holds no credentials, signatures or attachment
links. Read-only: only GET requests. Get a key from support@jobplanner.com.

Examples:
  JOBPLANNER_API_KEY=... python3 fetch_jobplanner.py --list-projects
  JOBPLANNER_API_KEY=... python3 fetch_jobplanner.py --project "Elm St" --date 2026-12-18 --out jp-2026-12-18.json
  python3 owner_update.py jp-2026-12-18.json
"""
import argparse
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dailykit import ReportError, parse_date  # noqa: E402
import jobplanner as jp  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list-projects", action="store_true", help="list the projects the key can see")
    ap.add_argument("--project", help="project id or (part of) its name")
    ap.add_argument("--date", help="the day (default today)")
    ap.add_argument("--no-rfis", action="store_true", help="skip the RFI list")
    ap.add_argument("--out", help="where to save the JSON (default jobplanner-<project id>-<date>.json)")
    ap.add_argument("--base-url", default=jp.BASE_URL, help=argparse.SUPPRESS)
    ap.add_argument("--json", action="store_true", help="print JSON (project list) instead of markdown")
    args = ap.parse_args(argv)
    try:
        headers = jp.get_credentials()
        projects = jp.list_projects(headers, base=args.base_url)
        if args.list_projects or not args.project:
            if args.json:
                print(json.dumps(projects, indent=1))
            else:
                print("| Id | Project | City | Status |\n|---|---|---|---|")
                for p in projects:
                    print(f"| {p['id']} | {p['name']} | {', '.join(x for x in (p['city'], p['state']) if x)} | {p['status']} |")
                if not args.project:
                    print("\nPick one with --project ID.")
            return 0
        proj = jp.find_project(projects, args.project)
        day = parse_date(args.date) if args.date else dt.date.today()
        if not day:
            raise ReportError(f"Can't read --date '{args.date}'.")
        bundle = jp.fetch(proj["id"], day, headers, include_rfis=not args.no_rfis, base=args.base_url)
        bundle = jp.scrub(bundle)
        out = args.out or f"jobplanner-{proj['id']}-{day.isoformat()}.json"
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(bundle, fh, indent=1)
        rep = bundle.get("dailyReport") or {}
        status = jp.REPORT_STATUS.get(rep.get("status"), "unknown")
        print(f"Saved {out}: {proj['name']} on {day.isoformat()}, report {status}, "
              f"{len(rep.get('workLogs') or [])} work logs, {len(bundle.get('rfis') or [])} RFIs.\n"
              f"Next: python3 owner_update.py {out}")
    except ReportError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
