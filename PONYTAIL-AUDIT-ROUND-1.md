# Ponytail audit, round 1: construction-daily-report

**What this repo does:** An agent skill that turns a construction project's daily log and RFI log
(CSV/TSV/XLSX exports from Procore, Buildertrend, Autodesk Build or a homemade sheet, or a JobPlanner API
pull) into a markdown owner update: crews, headcount, labor hours, weather, delays, inspections, deliveries,
and RFI aging (open, overdue, due soon, ball in court, changes since last run). All math is in
`scripts/dailykit.py`; the CLIs are thin wrappers.

**Load assumed:** one superintendent or PM running a CLI on their own files, a few hundred rows at most,
plus one JobPlanner API call set per run. No concurrency, so no scale findings.

Test suite: `python3 -m unittest` in `tests/` passes (35 tests). Every finding below was reproduced with a
small CSV/XLSX in a scratch folder unless it says otherwise.

---

## Must fix

### 1. Rows with a blank date are counted on every day (`scripts/dailykit.py:464-468`, `:695-697`)
- **What this is:** Each log row gets a date; `_on()` then keeps rows whose date matches the report day
  **or is None**.
- **Problem:** A row in a file that *has* a Date column but leaves the cell blank gets `date=None`, so it lands
  in every day's report. Grouped exports (date shown only on the first row of each day) do this a lot.
  Repro: rows `12/17 Framing 8`, `(blank) Electric 4`, `12/18 Framing 9` with `--date 2026-12-18` reports
  13 workers and 2 crews; the Electric crew was on site on the 17th.
- **Fix:** In `load_log_rows`, when the table has a date column, carry the last read date down to rows with a
  blank date cell (one variable, about three lines). `None` should only mean "the file has no date column".
- **If we skip it:** Wrong headcount and hours go to the owner, which is the one number this skill promises
  to get right.

### 2. Notes are silently dropped when the log also has a Weather or Delay column (`scripts/dailykit.py:494-500`)
- **What this is:** The branch that saves a row's Notes text as a field note.
- **Problem:** With no Type/Section column, a note is only kept if the file has **no** weather and no delay
  column. A typical one-row-per-day homemade log (`Date, Weather, Delay, Notes`) loses every note.
  Repro: `2026-12-18, Clear, No, Poured slab at grid C` gives a report with the weather and nothing else; the
  "poured slab" line is gone, with no warning.
- **Fix:** Merge the two `elif` branches into one: keep `notes` whenever the row is not a work row and the
  text wasn't already used as the delay/weather/delivery/inspection text of the same row. That deletes a branch
  instead of adding one.
- **If we skip it:** "Work performed" vanishes from the owner update for the most common homemade format.

### 3. "Under review" RFIs are counted as answered, so they never show as overdue (`scripts/dailykit.py:381-382`)
- **What this is:** `STATUS_WORDS` maps status text to open / answered / closed / draft / void.
- **Problem:** `"in review"` and `"under review"` map to **answered** ("responded, waiting to be closed"). In
  most logs "Under Review" means the architect is still reviewing: the ball is in their court and it is open.
  Repro: RFI 4, status `Under Review`, due 12/08, as of 12/18 prints `0 open, 1 answered`, no overdue line.
- **Fix:** Move `"in review"` and `"under review"` from the `answered` list to the `open` list. Add one case to
  `test_status_words`.
- **If we skip it:** The RFIs most likely to be late are hidden from the overdue table, the thing owners read first.

### 4. A passed inspection is reported as failed (`scripts/dailykit.py:879-880`)
- **What this is:** The one-line summary counts failed inspections with a regex over result + type + notes.
- **Problem:** The regex matches `correction` and `re-inspect` anywhere, even in "no corrections" or
  "reinspection of L3 scheduled". Repro: Result `Passed`, Notes `No corrections required` gives
  "1 failed inspection" in the summary the owner reads.
- **Fix:** If the result field says pass/passed/approved, it is not failed; only fall back to the regex
  when the result is empty. Or drop `correction`/`re-?inspect` from the pattern. Add one test.
- **If we skip it:** The owner sees a failed inspection that didn't happen.

### 5. The docs promise "read-only", but the JobPlanner fetch creates a report (`SKILL.md:26`, `README.md:41`, `scripts/fetch_jobplanner.py:6`, `scripts/jobplanner.py:106-108`)
- **What this is:** `fetch()` does a GET on `/dailyreports/{date}`. The code comment and `references/exports.md:36`
  both say JobPlanner creates an empty report if none exists.
- **Problem:** SKILL.md says "Nothing is ever submitted or changed in JobPlanner", and the README says
  "the script only reads". Running the fetch for a day with no report (the default is today, and any typo'd
  future date works too) creates a record in the customer's JobPlanner account, which their team can then see
  as "not submitted" or "missed". (Not run against the real API; based on the code comment and exports.md.)
- **Fix:** Make the three claims true. Say "only GET requests; note that JobPlanner creates an empty report
  for a day that has none" in SKILL.md, README and the fetch docstring, and refuse a `--date` after today in
  `fetch_jobplanner.py` (two lines).
- **If we skip it:** A user who trusted "read-only" finds stray reports in their system: a trust problem for
  a skill that holds a non-expiring key.

## Should fix

### 6. Quantity / Count columns are read as headcount (`scripts/dailykit.py:255-256`)
- **What this is:** The `workers` field also accepts `qty`, `quantity` and `count`.
- **Problem:** Procore's Quantities log (Date, Cost Code, Quantity, Units, Comments) is a daily log export the
  docs tell users to pass alongside the others. Repro: `2026-12-18, 03-300, 450, CY, Slab pour` gives
  "450 workers on site from 1 crew".
- **Fix:** Delete `"qty"`, `"quantity"` and `"count"` from the `workers` list. Headcount exports use
  Workers / Headcount / Manpower.
- **If we skip it:** One extra file turns cubic yards into workers in the headline number.

### 7. JobPlanner UTC timestamps shift RFI dates by a day (`scripts/dailykit.py:177-179`, used by `scripts/jobplanner.py:206-208`)
- **What this is:** `parse_date` takes the first 10 characters of an ISO timestamp.
- **Problem:** JobPlanner sends `createdOn` / `closedOn` in UTC (`...Z`). An RFI created at 7 pm in Denver on
  12/18 is `2026-12-19T02:00:00Z`, which reads as 12/19. On the 12/18 report it is skipped ("didn't exist
  yet"), and a same-evening close counts as closed a day late. (Verified the parse; the API's time zone is
  taken from the fixture's `Z` suffix.)
- **Fix:** In `normalize_rfis`, convert full timestamps with `datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone().date()`
  (local machine time) before `_iso`. Leave `reportDate` alone; it's a calendar date. Add one test.
- **If we skip it:** Evening RFIs drop out of "sent today" / "closed today" and day counts are off by one.

### 8. Default report day ignores inspection and delivery rows (`scripts/dailykit.py:689`, `:733-736`)
- **What this is:** `pick_date` takes the latest date from work, notes, delays and weather only.
- **Problem:** A log with only inspection or delivery rows (for example a separate Procore Inspections export)
  defaults to today, so the report comes out empty with no warning. Repro: a single `2026-12-18, Inspection,
  City, ...` row gives "Monday December 21" and no inspections section.
- **Fix:** Add `"deliveries", "inspections"` to the tuple on line 689 and to the `days_in_log` / `has_day`
  checks on lines 733-736.
- **If we skip it:** Silent empty sections when inspection or delivery logs are passed alone.

### 9. A CSV whose first character is `[` or `{` crashes as "JSON" (`scripts/dailykit.py:608-613`)
- **What this is:** `load_file` sniffs JSON by the first byte.
- **Problem:** A title row like `[Elm St] Daily Log` sends the CSV to `json.loads`, which raises a raw
  `JSONDecodeError` traceback. The same happens for a corrupt `.json` file, and for a missing or bad
  `--previous` / `--notes` file in `owner_update.py:86-91` (traceback instead of the usual "Error: ..." line).
- **Fix:** Only treat the file as JSON when the extension is `.json`, or when `json.loads` succeeds. Wrap
  JSON and file-open errors as `ReportError` with a plain message.
- **If we skip it:** The agent sees a Python stack trace instead of an instruction it can act on.

### 10. `rfi_status.py` shows daily-log warnings for workbooks (`scripts/rfi_status.py:42-44`)
- **What this is:** It filters the warnings to RFI-related ones after loading every sheet of an .xlsx.
- **Problem:** The filter only drops the "no date column" warning. A workbook with a Manpower sheet still
  prints "read 'Hours' as hours per worker ... rerun with --hours-are-total" under an RFI status report,
  and `rfi_status.py` doesn't even have that flag. Repro: two-sheet workbook (Manpower + RFIs).
- **Fix:** Keep only warnings that start with an RFI file label:
  `snap["warnings"] = [w for w in snap["warnings"] if w.startswith(tuple(rfi_files))]`. That is shorter than the
  current filter.
- **If we skip it:** Confusing advice the user can't follow.

### 11. Missing tests for the risky paths above
- **What this is:** The suite is good on Procore/Buildertrend fixtures, but none of findings 1-4, 6 or 7 has a test.
- **Problem:** These are the parsers and status rules that decide the headline numbers.
- **Fix:** One small CSV-string test each, added to `tests/test_real_input_round1.py` (or a round-2 file)
  in the same style as the existing `Findings` class.
- **If we skip it:** The same bugs come back on the next refactor.

## Nits

### 12. Identity map in `render_rfi_section` (`scripts/dailykit.py:976-982`), delete
`names` maps every status to itself. Use `x['from']` / `x['to']` directly. -3 lines.

### 13. Duplicate `_iso` (`scripts/jobplanner.py:219-220`), reuse
Same as `dailykit._iso` (line 587). Import it next to `clean, parse_date`. -3 lines.

### 14. Merge the notes branches (`scripts/dailykit.py:494-500`)
The two `elif`s write the same dict. Handled by the fix for finding 2. -3 lines.

### 15. Duplicated `get` lambda and "columns used" string (`scripts/dailykit.py:452/546`, `:530/572`)
Near-copies in `load_log_rows` and `load_rfi_rows`. They are small; merge only if one of them changes.

### 16. `rfi_status.py --all` table escapes only the subject (`scripts/rfi_status.py:64-66`)
A `|` in Ball in court or Number breaks the table. Use `dailykit._md` as `render_markdown` does.

### 17. `fetch()` crashes on non-numeric project ids (`scripts/jobplanner.py:103,107,110`)
`int(project_id)` raises an uncaught `ValueError`. Low risk if JobPlanner ids are always numeric; otherwise use `str`.

### 18. `--save-snapshot` / `--out` overwrite any file silently (`scripts/owner_update.py:93-95`, `scripts/fetch_jobplanner.py:54`)
A typo like `--save-snapshot daily-log.csv` overwrites the export. Optional: refuse to overwrite a non-`.json` path.

### 19. Communication logs and checklist items are not counted in `rows_used` (`scripts/jobplanner.py:157-169`)
The "where these numbers came from" box understates how many JobPlanner items were used. Add `n += 1`.

---

**Verdict:** Fix 1-4 first (wrong headcount, lost notes, hidden overdue RFIs, false failed inspection), then
correct the read-only claim (5).

**Lean:** about -12 lines possible, -0 dependencies (already stdlib-only).

**Not checked:** No calls to the real JobPlanner API (hundredths-of-hours units, UTC timestamps and "GET
creates a report" are taken from the code comments, fixture and docs). Not checked against real Procore,
Buildertrend or Autodesk exports beyond the committed fixtures. `.claude-plugin/*.json` only checked for the
version match that the test covers.
