#!/usr/bin/env python3
"""Show how an export file will be read: which sheet is a daily log or an RFI log, the header row, and which
column became which field. Use it when owner_update.py says it can't tell the columns apart.

Example: python3 inspect_export.py "Daily Log Export.xlsx"
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dailykit import LOG_FIELDS, RFI_FIELDS, ReportError, classify_table, clean, read_tables  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="*", help="CSV or Excel exports (none: list the likely ones in Downloads and Desktop)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if not args.files:
        import find_files
        return find_files.main(["--json"] if args.json else [])
    report = []
    try:
        for path in args.files:
            for label, rows in read_tables(path):
                kind, hdr, cmap = classify_table(rows) if rows else (None, None, {})
                header = rows[hdr] if hdr is not None else (rows[0] if rows else [])
                mapped = {f: clean(header[i]) for f, i in cmap.items()}
                ignored = [clean(h) for i, h in enumerate(header) if clean(h) and i not in cmap.values()]
                report.append({"table": label, "kind": kind or "unknown", "rows": len(rows),
                               "header_row": hdr + 1 if hdr is not None else None, "mapped": mapped,
                               "ignored_columns": ignored,
                               "sample": [[clean(c) for c in r][:10] for r in rows[(hdr or 0) + 1:(hdr or 0) + 4]]})
    except OSError as e:
        why = "is a folder; pass the export files in it" if os.path.isdir(e.filename or "") else e.strerror
        print(f"Error: {e.filename}: {why}", file=sys.stderr)
        return 2
    except ReportError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=1))
        return 0
    for t in report:
        print(f"## {t['table']}\n\nLooks like: **{t['kind']}** ({t['rows']} rows, header on row {t['header_row']})\n")
        if t["mapped"]:
            print("| Field | Column |\n|---|---|")
            for f, c in t["mapped"].items():
                print(f"| {f} | {c} |")
            print()
        if t["sample"]:
            print("First rows: " + " / ".join(", ".join(c for c in r if c) for r in t["sample"] if any(r)) + "\n")
        if t["ignored_columns"]:
            print("Not used: " + ", ".join(t["ignored_columns"]) + "\n")
        if t["kind"] == "unknown" and t["table"].lower().endswith((".txt", ".md")):
            print("This looks like plain notes: pass it to owner_update.py with --notes instead.\n")
        elif t["kind"] == "unknown":
            print("Rename headers to any of these, then rerun:\n")
            print("- Daily log: " + ", ".join(sorted({v[0] for v in LOG_FIELDS.values()})))
            print("- RFI log: " + ", ".join(sorted({v[0] for v in RFI_FIELDS.values()})) + "\n")
    return 0


if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):  # Windows pipes default to cp1252, which can't print emoji
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
