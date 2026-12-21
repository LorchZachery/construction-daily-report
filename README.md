# Construction Daily Report AI: Free Daily Reports, Owner Updates and RFI Log Status from Your Daily Log

Construction Daily Report is a free agent skill for Claude, ChatGPT, Codex and other AI agents that writes a construction project's daily report and owner update from your real data. Give it your daily log and RFI log exports from Procore, Buildertrend, Autodesk Build or any spreadsheet, or let it pull the day from the JobPlanner API with your own key. It totals manpower and labor hours by company, lists weather, delays, inspections and deliveries, and works out which RFIs are overdue, how many days each has been open, what's due this week and who has the ball in court.

**[Guide and FAQ on lorchlabs.com](https://lorchlabs.com/skills/construction-daily-report)**

A chatbot asked for a daily report writes a nice template and makes up the numbers. This skill reads the files, does the counting and the date math in tested Python, and hands the AI the facts to write from, with a "Check before sending" list of anything it couldn't read.

Works with **Claude Code, Claude.ai, ChatGPT, OpenAI Codex, Cursor, GitHub Copilot, Gemini CLI** and any agent that supports the open [Agent Skills](https://agentskills.io) format. The scripts are plain Python 3.9+ with no dependencies, never edit your data, and work offline on exports.

## Questions it answers

### What is a construction daily report?
The superintendent's record of one day on site: who worked and for how many hours, what got done, weather, delays, inspections, deliveries, visitors and problems. It's the project's legal diary and the source for the owner update. This skill writes it from your daily log instead of from memory.

### How do I write a construction daily report?
Export the day's daily log (manpower, notes, weather, delays) as CSV or Excel and ask your AI assistant to write the daily report. `owner_update.py` totals workers and hours by company, pulls in weather, delays, inspections and deliveries, adds the RFI status, and prints a ready-to-edit report. You add the look-ahead and send it.

### What should a construction daily report include?
The date, weather, manpower by company with hours, work performed, delays and their cause, inspections and results, deliveries, visitors and calls, safety notes, and open issues such as overdue RFIs. The skill fills each section from your log and leaves out the ones with nothing to report.

### How do I write an owner update from a daily log?
Lead with one line (crews, hours, weather, delays, RFIs open and overdue), then what needs the owner's decision, then work on site. The skill's draft follows that order and keeps costs and subcontractor disputes out unless you ask.

### How do I track RFIs and see which are overdue?
Export your RFI log (Procore: RFIs > Export > CSV) and run `rfi_status.py`. It lists open, overdue (with days late), due in the next three days, answered but not closed, and a count by ball in court. Save a snapshot each day and it also tells you what changed: new RFIs, closed RFIs and the ball moving.

### Who has the ball in court on an RFI?
The person or company who must act next, usually the architect or engineer while an RFI is open. The skill reads your log's Ball In Court column (or Assigned To, Waiting On) and groups open RFIs by it, so you can see who is holding things up.

### Construction daily report format in Excel: will my spreadsheet work?
Yes. Keep one row per crew per day with columns like Date, Company, Workers, Hours (or Total Hours), Notes, Weather and Delay, and a second sheet for RFIs (Number, Subject, Status, Ball In Court, Date Initiated, Due Date, Closed Date). Title rows above the header are fine. The skill reads .xlsx and .csv; `inspect_export.py` shows how it read each column.

### Is there a free AI tool for construction daily reports?
Yes: this skill is free and open source, and runs in the AI assistant you already use (Claude, ChatGPT, Codex, Copilot, Cursor, Gemini). Unlike a daily report app, it doesn't replace your log; it reads the log you keep in Procore, Buildertrend, JobPlanner or Excel and writes the report and owner update from it.

### What is an RFI log in construction?
The list of a project's requests for information: each RFI's number, subject, status, who has the ball in court, when it was sent, when the answer is due and when it closed. `rfi_status.py` reads an RFI log export (in Procore: RFIs > Export > CSV) and tells you what's overdue.

### Can it read the JobPlanner API?
Yes. JobPlanner opened its API on December 14, 2026. `fetch_jobplanner.py` reads one project's daily report and RFIs with a key from support@jobplanner.com. Run it in your own terminal and type the key at its hidden prompt (or export it with `read -rs JOBPLANNER_API_KEY && export JOBPLANNER_API_KEY`). The key is never saved, printed, put in a URL or sent on a redirect, and the script only sends read requests. One JobPlanner quirk: reading a day that has no report yet makes JobPlanner create an empty, unsubmitted report for that day; the script tells you when that happens.

### Does it work with Procore or Buildertrend?
Yes, through their exports: Procore's RFI log CSV and Daily Log reports, Buildertrend's Excel exports, Autodesk Build's RFI log, or any homemade spreadsheet. It finds the header row under title rows, reads every sheet of a workbook, and `inspect_export.py` shows how each column was read.

## How it compares

Construction apps have their own daily report screens, and Procore, Buildertrend and JobPlanner each print a PDF of the day's log. Other AI skills turn typed notes into a report but don't read the log or count anything. This skill reads the exports from any of them, computes the totals and RFI aging, tracks what changed since yesterday, and writes an update an owner can read in a minute. It is free and open source.

## Install

```bash
npx skills add LorchZachery/construction-daily-report
```

Claude Code: `/plugin install construction-daily-report --marketplace LorchZachery/construction-daily-report` (older versions: `/plugin marketplace add LorchZachery/construction-daily-report`, then `/plugin install construction-daily-report`).

## Construction daily report example

```text
$ python3 scripts/owner_update.py manpower.csv rfis.csv --date 2026-12-18
# Daily update: Elm Street Clinic, Friday December 18, 2026

**Today in one line:** 18 workers on site from 3 crews; 131.5 labor hours; no delays logged; 4 open RFIs, 2 overdue.

| RFI | Subject                            | Ball in court          | Due        | Days late | Days open |
| 004 | Exam room casework blocking height | Arch Studio (Project Architect) | 2026-12-08 | 10        | 17        |
| 007 | RTU curb dimensions vs structural opening | Structural Eng Co | 2026-12-17 | 1         | 8         |
```

## Scripts

| Script | What it does |
|---|---|
| `owner_update.py` | The day's owner update from daily log and RFI exports or a JobPlanner snapshot; `--previous` lists what changed. |
| `rfi_status.py` | RFI log status as of a day: open, overdue, due soon, answered, ball in court. |
| `fetch_jobplanner.py` | Reads one project's day and RFIs from the JobPlanner API with your key (read requests only, key never saved). |
| `inspect_export.py` | Shows which column of an export became which field. |

## License

[MIT](LICENSE)

<sub>Made by Lorch Labs LLC · [lorchlabs.com](https://lorchlabs.com) · [admin@lorchlabs.com](mailto:admin@lorchlabs.com)</sub>
