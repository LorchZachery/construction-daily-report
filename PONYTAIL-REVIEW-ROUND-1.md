# Ponytail review, round 1: construction-daily-report

Scope: the whole skill as new on `claude/construction-daily-report` vs `main` (SKILL.md, references/, scripts/*.py, tests/, manifests, README).
Load assumed: one superintendent or PM running the scripts on their own exports, a few files a day, a few hundred rows. No concurrency.
Tests: `python3 -m unittest` in `tests/` passes (37 tests). The findings below were reproduced with small hand-made inputs, not just read off the code.

**What this change does:** It adds an agent skill that reads a construction project's daily log and RFI log (CSV, TSV, XLSX, or JSON pulled from the JobPlanner API) and prints a ready-to-edit owner update in markdown. It does the counting (workers and labor hours per company) and the RFI date math (open, overdue, due soon, ball in court, what changed since the last snapshot) in plain Python, and lists anything it could not read under "Check before sending".

---

## Must fix

### 1. Rows with a blank date are counted on every report day (`scripts/dailykit.py:464-468`, `scripts/dailykit.py:695-697`)
- **What this is:** Each daily log row gets a date. `_on()` then keeps rows whose date is the report day **or is empty**.
- **Problem:** Many exports (grouped Procore reports, Buildertrend grids, homemade sheets) print the date only on the first row of each day. The rows under it have a blank date, so they get `date: None` and land in whatever day you report. Repro: `12/17 Framing 8x8`, `(blank) Electric 4x8`, `12/18 Framing 2x8`, then `--date 2026-12-18`: the update shows Electric's 4 workers and 32 hours on Dec 18. No warning is printed.
- **Fix:** In `load_log_rows`, when the table has a date column and a row's date cell is blank, use the last date seen above it (fill down). If there is no date above it either, skip the row and add one warning. About 4 lines. Keep `_on`'s "None matches every day" only for tables with no date column at all (already warned about).
- **If we skip it:** The headcount and labor hours sent to the owner are wrong on most days for these exports, with nothing in "Check before sending" to catch it.

### 2. Note-only rows are silently dropped when the log has a Weather or Delay column (`scripts/dailykit.py:494-500`)
- **What this is:** A row with no workers or hours but with text in the Notes column should become a field note.
- **Problem:** The first `elif` only keeps the note if the table has **no** weather or delay column, and the second `elif` only runs when there is a Type/Section column. So in a simple sheet like `Date, Company, Workers, Total Hours, Notes, Weather, Delay`, rows such as "Owner walk-through Monday 9am" or "Safety stand-down after near miss" vanish: not in the update, not in the warnings. They also never reach the "a note may describe a delay" check in `compute()`. This is exactly the README's recommended Excel layout.
- **Fix:** Keep the note when the row did not become weather, delay, delivery or inspection, instead of checking whether those columns exist in the table. Simplest: move the notes branch after the weather/delay/delivery/inspection blocks and add the note when `notes` is set and none of those blocks used it (track a `used` flag). Net zero lines.
- **If we skip it:** Safety incidents, visitor and owner notes from the superintendent's log disappear from the owner update, which the skill says is built from the log.

### 3. "No delays" in the Delay column is reported as a delay (`scripts/dailykit.py:501-509`)
- **What this is:** Any text in the Delay column becomes a delay, except an exact match of `no, none, n, false, 0, n/a`.
- **Problem:** People type "No delays", "No delay", "None today", "-". Repro: a row with Delay = `No delays` gives "1 delay logged" in the one-line summary and "- No delays (Framing)" under Delays. The owner reads that the job had a delay.
- **Fix:** Treat the cell as "no delay" when it matches `^(no|none|n/?a|nil|-+|0|false)\b` (case-insensitive) instead of the exact-word set. One line.
- **If we skip it:** The first line of the owner update says there was a delay on a day there wasn't one.

### 4. The JobPlanner fetch creates records, but the skill promises it never changes anything (`scripts/jobplanner.py:106-108`, `scripts/fetch_jobplanner.py:48`, `SKILL.md:26`, `README.md:41`, `scripts/fetch_jobplanner.py:6`)
- **What this is:** `fetch()` calls `GET /projects/{id}/dailyreports/{date}`. The code's own comment (and `references/exports.md`) says JobPlanner **creates an empty daily report** if none exists for that day.
- **Problem:** SKILL.md says "Nothing is ever submitted or changed in JobPlanner", the README says "the script only reads", and the docstring says "never changes data". A typo in `--date` (a future day, the wrong year) or a run on a day off creates an empty report in the user's real project, visible to the whole team and possibly counted as "not submitted"/"missed".
- **Fix:** In `fetch_jobplanner.py`, refuse a `--date` after today (two lines). Change the three "read-only / never changes" claims to say the one side effect plainly ("reading a day that has no report makes JobPlanner create an empty one").
- **If we skip it:** The tool does a write the user was told it never does, in a shared production system.

## Should fix

### 5. Passing a raw JobPlanner file as `--previous` produces a made-up change list (`scripts/owner_update.py:88-92`, `scripts/rfi_status.py:48-50`, `scripts/dailykit.py:828-841`)
- **What this is:** `--previous` is meant to be a snapshot from `--save-snapshot`. It is read with `json.load` and its `rfis` compared as-is.
- **Problem:** SKILL.md has the agent save `jp-YYYY-MM-DD.json` every day, so yesterday's `jp-*.json` is the natural thing to pass as `--previous`. Its RFIs have integer statuses and no normalized ball in court. Repro: the fixture as both input and `--previous` prints "RFI 14 went from 1 to open", "RFI 12 closed", "moved from (none) to ..." for every RFI, though nothing changed. A non-string `number` would crash on `.lower()`.
- **Fix:** Load `--previous` the same way as the inputs: `prev = empty_snapshot(); load_file(prev, args.previous, opts)` and pass `prev`. This accepts snapshots, JobPlanner files and even yesterday's CSV, and removes the special case. About 2 lines changed in each script.
- **If we skip it:** "Since the last update" tells the owner that RFIs moved and closed when they did not.

### 6. The API key is sent to whatever host a redirect points to (`scripts/jobplanner.py:41-48`)
- **What this is:** Requests go through `urllib.request.urlopen` with the key in an `ApiKey` (or `Authorization`) header.
- **Problem:** Python's redirect handler copies every header except Content-Length/Type to the new URL (checked in this Python's `HTTPRedirectHandler.redirect_request`), including to another host or to plain `http://`. If JobPlanner ever answers with a redirect (to a CDN, storage, or a login page), the non-expiring key goes with it.
- **Fix:** Build the opener once with a redirect handler whose `redirect_request` returns `None` (or raises `ReportError`) when the new URL's host differs from `api-v2.jobplanner.com` or is not https. About 6 lines.
- **If we skip it:** One unexpected redirect leaks a key that acts as a real user and never expires.

### 7. UTC timestamps are cut to a date without converting to local time (`scripts/jobplanner.py:196`, `scripts/jobplanner.py:206-208`, `scripts/dailykit.py:177-179`)
- **What this is:** JobPlanner's `createdOn` and `closedOn` come as `2026-12-18T20:00:00Z`. `parse_date` keeps only the first 10 characters.
- **Problem:** An RFI closed at 6 pm in Denver is `2026-12-19T01:00:00Z`, so on the Dec 18 report it counts as still open and is missing from "Closed today". One created at 7 pm counts as "didn't exist yet" and drops out of that day. This hits every US project for anything done after about 4-7 pm.
- **Fix:** For strings with a time and `Z`/offset, use `dt.datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone().date()`. Apply it only to `createdOn`/`closedOn`. `reportDate` and `dueDate` look like midnight-UTC "date only" values and must not shift. Not checked against the real API.
- **If we skip it:** Evening RFI activity shows on the wrong day; days open and "closed today" are off by one.

### 8. SKILL.md tells the agent to put the key on a command line (`SKILL.md:22`, `SKILL.md:38`, `scripts/fetch_jobplanner.py:9-10`, `scripts/jobplanner.py:36`)
- **What this is:** The docs show `JOBPLANNER_API_KEY=... python3 scripts/fetch_jobplanner.py ...` and `export JOBPLANNER_API_KEY=...`.
- **Problem:** Typed in a terminal, that line goes into `~/.zsh_history`. Run by the agent through its shell tool, it goes into the saved session transcript. Both break the skill's own rule "never write a key into ... a command saved to disk". The script already has a hidden `getpass` prompt that avoids this.
- **Fix:** Tell the user to run `python3 scripts/fetch_jobplanner.py --project ... --date ...` in their own terminal and type the key at the hidden prompt. Keep the env var as the fallback for non-interactive use. Docs only.
- **If we skip it:** The non-expiring key ends up in shell history or agent logs on disk.

### 9. No tests for findings 1-3 (`tests/test_owner_update.py`, `tests/test_real_input_round1.py`)
- **What this is:** The row parser in `load_log_rows` is the riskiest code here: it decides what becomes work, notes, delays and weather.
- **Problem:** No test covers a blank date under a dated row, a note-only row in a sheet with a Weather column, or "No delays" text. All three bugs pass the current suite.
- **Fix:** One small CSV test per case, asserting the Dec 18 totals, that the note appears, and that the summary says "no delays logged".
- **If we skip it:** The fixes can regress unnoticed.

## Nits

### 10. Unused imports (`scripts/owner_update.py:14`, `scripts/rfi_status.py:18`)
`datetime as dt` is unused in `owner_update.py`; `fmt_num` is unused in `rfi_status.py`. Delete both (-2 lines).

### 11. `received_from` is mapped but never read (`scripts/dailykit.py:290`)
`load_rfi_rows` never uses it. It only adds a point to the RFI score in `classify_table`. Delete it, or say in a comment that it exists to help detection (-1 line).

### 12. Missing `--previous` / `--notes` file gives a Python traceback (`scripts/owner_update.py:40`, `scripts/owner_update.py:90`, `scripts/rfi_status.py:49`)
Every other bad input gets a plain "Error: ..." message. With finding 5's fix (`load_file`), `--previous` gets the friendly "File not found" for free; `--notes` needs a one-line existence check.

---

Verdict: fix 1, 2, 3 and 4 first.
Lean: -4 lines possible.
Not checked: JobPlanner's real API behavior (hours units, time zones of `createdOn`/`closedOn`, whether it redirects); I relied on the code comments and the fixture.
