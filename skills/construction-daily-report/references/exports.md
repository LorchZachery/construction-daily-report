# Getting the data out (checked 2026-12-21)

The scripts read CSV, TSV and XLSX. Menus move between releases, so if a button isn't where this says, look for
**Export** on the list or report screen. A PDF daily report is a picture of the data: ask for CSV/Excel instead.

## Procore

- **RFI log:** project's **RFIs** tool > **Export** > **CSV** (exports the list with its current filters).
  Procore help: "Export RFIs to CSV or PDF" (v2.support.procore.com/product-manuals/rfi-project/tutorials/export-rfis).
  Columns used: #, Subject, Status, Ball In Court, Date Initiated, Due Date, Closed Date.
- **Daily log:** the Daily Log tool's own export is a PDF. For data, use the **Reports** tool: a Daily Log
  (Manpower) report filtered to the date range, exported to **CSV** or **Excel**. Manpower rows have Workers and
  Hours *per worker*; the script multiplies them (say `--hours-are-total` if the report already totals hours).
  Weather, Notes and Delay logs export the same way; pass each file.

## Buildertrend

- Daily Logs and other lists ("grids") export with **Export** (top right) > **Excel**. Pass the .xlsx as is;
  the script finds the header row under any title rows and reads every sheet.
- Buildertrend logs are mostly free text. If crews and headcounts are only in the notes, the update will list the
  notes but can't total workers; ask the user for counts or a manpower sheet.

## Autodesk Build / BIM 360

- **RFIs:** RFIs log > **Export** (Excel/CSV). "Submitted for review on" works as the initiated date if there's
  no Date Initiated column; rename it to "Date Initiated" in a copy if the script misses it.
- **Daily logs:** if the only export is a PDF, ask for the labor/manpower table as Excel, or put the log's text in a
  notes file.

## JobPlanner

- **API (best):** `fetch_jobplanner.py` reads the day's report (work logs, notes, weather, delays, deliveries,
  inspections, calls) and every RFI the key's user can see. Keys come from support@jobplanner.com, act as that user,
  and don't expire: treat one like a password. Reference: developers.jobplanner.com (API v2, launched Dec 14 2026).
  JobPlanner has said its own MCP endpoint is planned for Q1 2027.
- Rights needed: view permission on the project's daily reports and RFIs. Getting a day's report creates an empty
  one if none exists (JobPlanner's own behavior); the script reports its status (submitted, not submitted, missed).

## Any spreadsheet

Header names the scripts understand (case and punctuation don't matter; title rows above the header are fine):

| Data | Headers |
|---|---|
| Daily log | Date, Company / Contractor / Subcontractor, Trade / Crew, Workers / Headcount / Manpower, Hours (per worker), Total Hours / Man Hours, Notes / Comments / Work Performed, Location, Weather, Temperature, Delay / Delay Reason, Delivery, Inspection, Result, Type / Log Type (Manpower, Weather, Delay, Note, Delivery, Inspection) |
| RFI log | Number / # / RFI No, Subject / Title, Status, Ball In Court / Assigned To / Waiting On, Due Date, Date Initiated / Created / Date Sent, Closed Date / Date Answered, RFI Manager, Cost Impact, Schedule Impact |

Run `inspect_export.py FILE` to see exactly how a file was read.
