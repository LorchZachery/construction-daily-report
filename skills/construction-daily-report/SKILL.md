---
name: construction-daily-report
description: "Draft a construction project's daily report and owner update, and answer RFI log questions, from real data. Reads daily log and RFI log exports from Procore, Buildertrend, Autodesk Build, JobPlanner or any spreadsheet (CSV, Excel), or pulls a project's day from the JobPlanner API with the user's own key, and computes manpower and labor hours by company, weather, delays, inspections, deliveries, and RFI status (open, overdue, days open, due soon, ball in court, what changed). Use when a superintendent, project manager or contractor asks to write a construction daily report (with AI, free, from an Excel format), daily log summary, site report or owner update, or summarize today's manpower. Also use for any RFI log or RFI tracker file, even with no daily log: which RFIs are overdue or open, how many days open, who has the ball in court, who is holding things up. Works offline on exports; the API key is never saved."
license: MIT
compatibility: Python 3.9+ standard library only. Exports work offline; the JobPlanner API needs network access and the user's own API key.
metadata:
  author: Lorch Labs LLC
  version: "1.1.0"
---

# Construction Daily Report

Turns a project's daily log and RFI log into the day's owner update. The numbers (headcount, hours, days overdue,
who has each RFI) come from the scripts, never from your head: run them and report what they print.

## Ground rules

- **Facts come from the data.** Never invent crews, counts, weather, delays or RFI answers. If something isn't in
  the export or the user's notes, leave a `[bracket]` and say what's missing.
- **The draft is for the user to send.** You write it; they review and send it. Don't email anyone.
- **API keys:** JobPlanner keys act as a real user and never expire. Never write a key into a file, a command, the
  report, or memory, and never ask for it in the chat. Best: the user runs `fetch_jobplanner.py` in their own
  terminal; it asks for the key at a hidden prompt and saves only the report data, which they hand to you. Or,
  before starting, they run `read -rs JOBPLANNER_API_KEY && export JOBPLANNER_API_KEY` (hidden, not kept in shell
  history); an access token works the same way as `JOBPLANNER_TOKEN`. Don't type a key inline as
  `JOBPLANNER_API_KEY=... python3 ...`: that lands in shell history. If they paste a key into the chat anyway, use
  it once and tell them to rotate it through support@jobplanner.com.
- **Reads only.** The scripts only send GET requests and never submit or edit anything. One JobPlanner quirk to
  tell the user: reading a day that has no daily report yet makes JobPlanner itself create an empty, unsubmitted
  report for that day (its API creates an empty report on every read of a day). The script warns when that happens.
- Owner updates go to people outside the company: keep costs, back-charges and blame between subs out unless the
  user asks for them.

## Workflow

Scripts are in `scripts/`. Each takes `--help`; markdown output by default, `--json` for data. On Windows, use `py` (or `python`) if `python3` isn't found.

**The user didn't say where the file is?** Don't ask for a path. Run `inspect_export.py` with no file (or `find_files.py`, with a folder to look in another place): it lists the likely files in Downloads, Desktop and Documents, newest first, with the next command. Name the one you are about to use, so the user can say if it's the wrong one. It reads only file names and the names inside zips.

1. **Get the data.** Ask which system they use, then:
   - **Exports (any system):** the daily log (manpower, notes, weather, delays) and the RFI log as CSV or Excel.
     Where to click in Procore, Buildertrend, Autodesk Build and JobPlanner: `references/exports.md`. A PDF daily
     report can't be read as data: ask for CSV/Excel, or paste its text into a notes file.
   - **JobPlanner API:** with the key at the hidden prompt or exported (see API keys above):
     `python3 scripts/fetch_jobplanner.py --list-projects`, then
     `python3 scripts/fetch_jobplanner.py --project "<name or id>" --date YYYY-MM-DD --out jp-YYYY-MM-DD.json`.
     The saved JSON holds no key, signatures or attachment links. Errors (401, 403, 404) say what to fix, and
     redirects are refused so the key never goes to another host. JobPlanner's report day and due dates are read as
     plain days; created and closed times (UTC) are converted to the computer's local day.
   - **Only notes?** Put each item on its own line in a text file and pass `--notes`; the scripts still do the
     RFI math if there's an RFI log.
2. **If a file won't read** or numbers look wrong, run `python3 scripts/inspect_export.py FILE` to see which column
   became which field. Rename headers in a copy, or pass `--rfis FILE` / `--log FILE` to force the kind.
3. **Draft the update:**
   `python3 scripts/owner_update.py daily-log.csv rfi-log.xlsx --project "Name" --date YYYY-MM-DD`
   - Several files at once are fine (manpower + notes + RFIs; every sheet of a workbook is read).
   - `--notes notes.txt` adds the superintendent's own notes. `--lookahead "..."` fills the look-ahead line.
   - `--previous last.json --save-snapshot today.json` lists what changed since the last update (new and closed
     RFIs, ball moved). `--previous` also takes yesterday's export or JobPlanner file. Suggest a snapshot every day.
   - Procore's manpower log has hours **per worker**; the script multiplies by workers and says so. If the user's
     Hours column is already the crew total, rerun with `--hours-are-total`. `--day-first` for day/month dates.
4. **RFI-only questions** ("which RFIs are overdue?", "who has the ball in court?", "who's holding things up?"):
   `python3 scripts/rfi_status.py rfi-log.csv --as-of YYYY-MM-DD --all`. Use the script even for a quick
   question: it counts days open and overdue from the dates, which is easy to get wrong by hand.
5. **Read every line under "Check before sending"** and resolve or pass on each one (wrong day picked, missing
   columns, unknown status words, a report JobPlanner marks as not submitted).
6. **Hand over the draft.** Keep the script's tables and numbers. You may smooth the wording, merge the "Work on
   site" notes into a short paragraph, and drop empty sections. Lead with what the owner must act on: overdue RFIs
   in their court or the architect's, delays, inspections failed. If they want an email, put the one-line summary
   first, then the sections. `references/owner-update.md` has tone and structure.

## What the numbers mean

- **Workers / hours:** summed per company for the report day. Hours are labor hours (person-hours). Grouped
  exports that give the date only on a day's first row: the rows below count for that date. Quantity columns
  (cubic yards, pieces) are never read as headcount.
- **Delays:** a Delay cell saying "No", "None", "No delays" or "N/A" is not a delay.
- **Failed inspections:** the Result column decides ("Passed", "Approved" vs "Failed", "Partial"); without one, the
  notes are read, and "no corrections needed" doesn't count as a failure.
- **RFI states:** open, answered (responded, waiting to be closed), closed, draft, void. "Under review" and "In
  review" count as open (the design team still owes the answer). Unknown status words count as open, with a warning. Status is taken as of the report day: an RFI closed later counts as open that day, and
  one created later is left out.
- **Days open:** calendar days from initiated to the report day (or to closing). **Days late:** calendar days past
  the due date, open RFIs only. **Due soon:** due within `--soon-days` (default 3) days.
- **Ball in court:** the export's Ball In Court column (or Assigned To, Responsible, Waiting On). JobPlanner: the
  RFI's ball in court, or its assignees when none is set.

## Limits

- Exports only as CSV, TSV or XLSX (not .xls, PDF or photos). JobPlanner is the only live API (key required).
- It reports what the log says; a crew left off the log is missing from the update.
- An export holds each RFI's status today. For a past `--as-of` day, closed and created dates are respected, but an
  RFI answered since then still shows as answered. Use saved snapshots for exact history.
- Ball-in-court names are counted as written: "Smith Architects" and "Smith Architects (PM)" are two holders.
- Not a scheduling tool: the look-ahead line is the user's to fill.
