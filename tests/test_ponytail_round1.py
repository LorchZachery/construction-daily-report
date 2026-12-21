"""Regression tests for the round-1 ponytail review and audit findings (2026-12-21)."""
import datetime as dt
import http.server
import json
import os
import shutil
import tempfile
import threading
import unittest

from helpers import FIX, run
import dailykit as dk
import jobplanner as jp

D = dt.date(2026, 12, 18)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def write(self, name, text):
        p = os.path.join(self.tmp, name)
        with open(p, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        return p

    def facts(self, *paths, day=D, **opts):
        snap = dk.empty_snapshot()
        for p in paths:
            dk.load_file(snap, p, opts)
        return snap, dk.compute(snap, day)


class MustFix(Base):
    def test_01_grouped_export_blank_dates_belong_to_the_row_above(self):
        p = self.write("g.csv", "Date,Company,Workers,Total Hours\n12/17/2026,A,4,32\n,B,3,24\n"
                                "12/18/2026,A,5,40\n,C,2,16\n")
        _, f = self.facts(p)
        self.assertEqual(f["total_workers"], 7)
        self.assertEqual(sorted(c["company"] for c in f["crews"]), ["A", "C"])

    def test_02_notes_rows_kept_when_sheet_has_weather_and_delay_columns(self):
        p = self.write("n.csv", "Date,Company,Workers,Weather,Delay,Notes\n"
                                "12/18/2026,A,4,Sunny,No,Framing L2\n"
                                "12/18/2026,,,,,Owner walked site at 2pm\n")
        _, f = self.facts(p)
        self.assertIn("Owner walked site at 2pm", [n["text"] for n in f["notes"]])

    def test_03_no_delay_words_are_not_delays(self):
        for word in ("No delays", "None reported", "N/A", "no delay today", "-", "None.", "Nothing to report"):
            p = self.write("d.csv", f"Date,Company,Workers,Delay\n12/18/2026,A,4,{word}\n")
            _, f = self.facts(p)
            self.assertEqual(f["delays"], [], word)
        p = self.write("d2.csv", "Date,Company,Workers,Delay\n12/18/2026,A,4,Rain stopped pour\n")
        _, f = self.facts(p)
        self.assertEqual(len(f["delays"]), 1)

    def test_04_under_review_is_still_open(self):
        for st in ("Under Review", "In Review", "Open - In Review"):
            self.assertEqual(dk.norm_status(st), "open", st)
        self.assertEqual(dk.norm_status("Responded"), "answered")

    def test_05_passed_inspection_with_reassuring_notes_is_not_failed(self):
        ok = [{"type": "Framing", "result": "Passed", "notes": "No corrections needed"},
              {"type": "Electrical rough", "result": "", "notes": "Approved, no reinspection required"},
              {"type": "Insulation", "result": "approved", "notes": "reinspection from last week passed"}]
        bad = [{"type": "Plumbing", "result": "Failed", "notes": ""},
               {"type": "Fire", "result": "", "notes": "Corrections required at stair 2"},
               {"type": "Footing", "result": "Partial", "notes": ""}]
        for i in ok:
            self.assertFalse(dk.inspection_failed(i), i)
        for i in bad:
            self.assertTrue(dk.inspection_failed(i), i)

    def test_06_docs_say_jobplanner_creates_an_empty_report(self):
        skill = os.path.join(os.path.dirname(jp.__file__), "..", "SKILL.md")
        with open(skill, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("creates an empty", text)
        self.assertNotIn("never changes data", jp.__doc__)
        snap = dk.empty_snapshot()
        jp.normalize_daily_report(snap, {"reportDate": "2026-12-18T00:00:00", "status": 0, "workLogs": []})
        self.assertTrue(any("empty and not submitted" in w for w in snap["warnings"]))


class ShouldFix(Base):
    def test_quantity_column_is_not_headcount(self):
        p = self.write("q.csv", "Date,Company,Quantity,Total Hours,Notes\n12/18/2026,A,450 CY,32,Poured\n")
        _, f = self.facts(p)
        self.assertIsNone(f["total_workers"])
        self.assertEqual(f["total_hours"], 32)

    def test_jobplanner_utc_times_use_the_local_day(self):
        import time
        old = os.environ.get("TZ")
        os.environ["TZ"] = "America/Denver"
        time.tzset()
        try:
            self.assertEqual(jp._local_day("2026-12-19T02:30:00Z"), dt.date(2026, 12, 18))
            self.assertEqual(jp._local_day("2026-12-19"), dt.date(2026, 12, 19))
            snap = dk.empty_snapshot()
            jp.normalize_daily_report(snap, {"reportDate": "2026-12-18T00:00:00Z", "status": 1})
            jp.normalize_rfis(snap, [{"number": "1", "status": 1, "dueDate": "2026-12-21T00:00:00Z",
                                      "createdOn": "2026-12-19T02:30:00Z"}])
            self.assertEqual(snap["date"], "2026-12-18")          # plain day: not moved back
            self.assertEqual(snap["rfis"][0]["due"], "2026-12-21")  # plain day: not moved back
            self.assertEqual(snap["rfis"][0]["created"], "2026-12-18")  # a UTC time: local day
        finally:
            if old is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = old
            time.tzset()

    def test_jobplanner_file_as_previous_gives_real_changes(self):
        with open(os.path.join(FIX, "jobplanner-day.json"), encoding="utf-8") as f:
            bundle = json.load(f)
        prev = self.write("prev.json", json.dumps(bundle))
        code, out, err = run("owner_update.py", os.path.join(FIX, "jobplanner-day.json"), "--previous", prev,
                             "--json")
        self.assertEqual(code, 0, err)
        ch = json.loads(out)["rfis"]["changes"]
        self.assertEqual([ch[k] for k in ("added", "closed", "ball_moved", "status_changed")], [[], [], [], []])

    def test_bad_previous_notes_and_bracket_title_give_clean_errors(self):
        log = self.write("l.csv", "[Elm St] Daily Log\nDate,Company,Workers,Total Hours\n12/18/2026,A,4,32\n")
        code, out, err = run("owner_update.py", log)
        self.assertEqual(code, 0, err)
        self.assertIn("| A |", out)
        bad = self.write("bad.json", "{not json")
        code, _, err = run("owner_update.py", log, "--previous", bad)
        self.assertEqual(code, 2)
        self.assertIn("isn't valid JSON", err)
        self.assertNotIn("Traceback", err)
        code, _, err = run("owner_update.py", log, "--notes", os.path.join(self.tmp, "missing.txt"))
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)

    def test_log_with_only_inspections_uses_their_date(self):
        p = self.write("i.csv", "Date,Log Type,Inspection,Result\n12/16/2026,Inspection,Framing,Passed\n")
        snap, _ = self.facts(p)
        self.assertEqual(dk.pick_date(snap, None), dt.date(2026, 12, 16))
        empty = dk.empty_snapshot()
        dk.pick_date(empty, None)
        self.assertTrue(any("No dates found" in w for w in empty["warnings"]))

    def test_rfi_status_ignores_daily_log_sheets_in_a_workbook(self):
        from helpers import write_xlsx
        p = os.path.join(self.tmp, "both.xlsx")
        write_xlsx(p, [("Manpower", [["Date", "Company", "Workers", "Hours"], ["12/18/2026", "A", 4, 40]]),
                       ("RFIs", [["#", "Subject", "Status", "Ball In Court", "Due Date"],
                                 [1, "Beam", "Open", "Architect", "12/10/2026"]])])
        code, out, err = run("rfi_status.py", p, "--as-of", "2026-12-18")
        self.assertEqual(code, 0, err)
        self.assertNotIn("--hours-are-total", out)
        self.assertNotIn("hours per worker", out)


class Round2(Base):
    def test_jobplanner_sample_in_us_time_zones(self):
        for tz in ("America/Denver", "America/New_York", "America/Los_Angeles", "UTC"):
            code, out, err = run("owner_update.py", os.path.join(FIX, "jobplanner-day.json"), "--json",
                                 env={"TZ": tz})
            self.assertEqual(code, 0, err)
            f = json.loads(out)
            self.assertEqual(f["date"], "2026-12-18", tz)
            self.assertEqual([x["number"] for x in f["rfis"]["overdue"]], ["14"], tz)
            self.assertEqual([x["number"] for x in f["rfis"]["closed_today"]], ["12"], tz)
            self.assertTrue(f["crews"], tz)

    def test_fetch_refuses_future_date_and_help_has_no_inline_key(self):
        future = (dt.date.today() + dt.timedelta(days=3)).isoformat()
        code, out, _ = run("fetch_jobplanner.py", "--help")
        self.assertNotIn("JOBPLANNER_API_KEY=...", out)
        self.assertNotIn("Read-only", out)
        self.assertIn("empty", out)
        import fetch_jobplanner as fj
        orig = (jp.get_credentials, jp.list_projects, jp.fetch)
        called = []
        jp.get_credentials = lambda *a, **k: {"ApiKey": "x"}
        jp.list_projects = lambda *a, **k: [{"id": 1, "name": "Elm", "city": "", "state": "", "status": ""}]
        jp.fetch = lambda *a, **k: called.append(a) or {}
        try:
            rc = fj.main(["--project", "1", "--date", future, "--out", os.path.join(self.tmp, "o.json")])
        finally:
            jp.get_credentials, jp.list_projects, jp.fetch = orig
        self.assertEqual(rc, 2)
        self.assertEqual(called, [])

    def test_passed_column_no_is_failed_and_reinspection_scheduled_is_not(self):
        self.assertTrue(dk.inspection_failed({"type": "Framing", "result": "No"}))
        self.assertTrue(dk.inspection_failed({"type": "Framing", "result": "Not passed"}))
        self.assertFalse(dk.inspection_failed({"type": "Framing", "result": "Yes"}))
        self.assertFalse(dk.inspection_failed({"type": "Fire", "result": "", "notes": "Reinspection scheduled Mon"}))
        self.assertTrue(dk.inspection_failed({"type": "Fire", "result": "", "notes": "Failed, reinspection Mon"}))
        p = self.write("p.csv", "Date,Log Type,Inspection,Passed\n12/18/2026,Inspection,Framing,No\n")
        _, f = self.facts(p)
        self.assertEqual(len([i for i in f["inspections"] if dk.inspection_failed(i)]), 1)

    def test_numeric_lost_time(self):
        p = self.write("l.csv", "Date,Company,Workers,Lost Time\n12/18/2026,A,4,0.0\n12/18/2026,B,2,0\n")
        _, f = self.facts(p)
        self.assertEqual(f["delays"], [])
        p = self.write("l2.csv", "Date,Company,Workers,Lost Time,Notes\n12/18/2026,A,4,2.5,Rain\n")
        _, f = self.facts(p)
        self.assertEqual(f["delays"][0]["text"], "2.5 hours lost (Lost Time): Rain")

    def test_undated_rows_above_first_date_are_skipped_with_warning(self):
        p = self.write("u.csv", "Date,Company,Workers,Total Hours\n,Electric,4,32\n12/18/2026,Framing,1,8\n"
                                ",Framing B,1,8\n")
        snap, f = self.facts(p)
        self.assertEqual(f["total_workers"], 2)
        self.assertTrue(any("above the first dated row" in w for w in snap["warnings"]))
        p = self.write("nd.csv", "Date,Company,Workers,Total Hours\n,A,3,24\n")
        _, f = self.facts(p)
        self.assertEqual(f["total_workers"], 3)  # no dates at all: a one-day file


class Round3(Base):
    def test_inspection_failures_in_notes_and_results(self):
        failed = [{"result": "", "notes": "Corrections: re-nail shear wall"},
                  {"result": "", "notes": "Correction notice issued"},
                  {"result": "", "notes": "Reinspection required"},
                  {"result": "Did not pass", "notes": ""},
                  {"result": "didn't pass"}]
        passed = [{"result": "X"}, {"result": "\u2713"}, {"result": "", "notes": "Reinspection scheduled Mon"},
                  {"result": "", "notes": "Corrections complete, approved"}, {"result": "Passed"}]
        for i in failed:
            self.assertTrue(dk.inspection_failed(i), i)
        for i in passed:
            self.assertFalse(dk.inspection_failed(i), i)

    def test_lost_time_zero_clock(self):
        self.assertTrue(dk.is_no_delay("0:00"))
        self.assertFalse(dk.is_no_delay("1:30"))

    def test_future_date_refused_before_key_prompt(self):
        future = (dt.date.today() + dt.timedelta(days=2)).isoformat()
        code, _, err = run("fetch_jobplanner.py", "--project", "1", "--date", future)
        self.assertEqual(code, 2)
        self.assertIn("in the future", err)
        self.assertNotIn("No JobPlanner API key", err)


class Redirect(http.server.BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        Redirect.seen.append((self.path, self.headers.get("ApiKey")))
        self.send_response(302)
        self.send_header("Location", "/elsewhere")
        self.end_headers()


class NoKeyOnRedirect(unittest.TestCase):
    def test_redirect_not_followed(self):
        srv = http.server.HTTPServer(("127.0.0.1", 0), Redirect)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            code, _, err = run("fetch_jobplanner.py", "--list-projects", "--base-url",
                               f"http://127.0.0.1:{srv.server_port}", env={"JOBPLANNER_API_KEY": "k-123"})
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertEqual(code, 2)
        self.assertIn("Not following it", err)
        self.assertEqual([p for p, _ in Redirect.seen], ["/projects?isSimple=true"])


if __name__ == "__main__":
    unittest.main()
