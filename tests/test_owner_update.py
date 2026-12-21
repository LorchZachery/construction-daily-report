import datetime as dt
import http.server
import json
import os
import shutil
import tempfile
import threading
import unittest

from helpers import FIX, run, write_xlsx
import dailykit as dk
import jobplanner as jp

D = dt.date(2026, 12, 18)


def facts(*files, day=D, **opts):
    snap = dk.empty_snapshot()
    for f in files:
        dk.load_file(snap, os.path.join(FIX, f), opts)
    return snap, dk.compute(snap, dk.pick_date(snap, day))


class Procore(unittest.TestCase):
    def test_manpower_hours_per_worker_and_totals_row(self):
        snap, f = facts("procore-manpower.csv")
        crews = {c["company"]: c for c in f["crews"]}
        self.assertEqual(crews["Rocky Mountain Framing"]["workers"], 10)
        self.assertEqual(crews["Rocky Mountain Framing"]["hours"], 8 * 8 + 2 * 4)
        self.assertEqual(crews["Summit Mechanical"]["hours"], 19.5)
        self.assertEqual(f["total_workers"], 18)
        self.assertEqual(snap["project"]["name"], "Elm Street Clinic")
        self.assertTrue(any("--hours-are-total" in w for w in f["warnings"]))

    def test_hours_are_total(self):
        _, f = facts("procore-manpower.csv", hours_mode="total")
        self.assertEqual(f["total_hours"], 8 + 8 + 6.5 + 4)

    def test_ball_in_court_column_beats_responsible_contractor(self):
        _, f = facts("procore-rfis.csv")
        o = {x["number"]: x for x in f["rfis"]["overdue"]}
        self.assertEqual(o["004"]["ball_in_court"], "Arch Studio (Project Architect)")
        self.assertEqual(o["004"]["days_overdue"], 10)
        self.assertEqual(o["004"]["days_open"], 17)

    def test_rfis_as_of_the_report_day(self):
        _, f = facts("procore-rfis.csv")
        r = f["rfis"]
        nums = [x["number"] for x in r["open"]]
        self.assertNotIn("013", nums)          # created after the report day
        self.assertNotIn("012", nums)          # draft
        self.assertEqual([x["number"] for x in r["closed_today"]], ["008"])
        self.assertEqual([x["number"] for x in r["new_today"]], ["011"])
        self.assertEqual([x["number"] for x in r["answered"]], ["010"])
        self.assertEqual([x["number"] for x in r["due_soon"]], ["009"])

    def test_closed_later_counts_as_open_earlier(self):
        _, f = facts("procore-rfis.csv", day=dt.date(2026, 12, 15))
        self.assertIn("008", [x["number"] for x in f["rfis"]["open"]])


class OtherExports(unittest.TestCase):
    def test_xlsx_two_sheets_serial_dates(self):
        _, f = facts("buildertrend-style.xlsx")
        self.assertEqual(f["date"], "2026-12-18")
        self.assertEqual(f["total_workers"], 10)
        self.assertEqual(f["total_hours"], 74)          # Man Hours is a total: not multiplied
        self.assertEqual(len(f["weather"]), 1)
        self.assertEqual(len(f["delays"]), 1)
        self.assertEqual([x["number"] for x in f["rfis"]["overdue"]], ["RFI-2"])
        self.assertEqual(f["rfis"]["total"], 3)
        self.assertNotIn("RFI-3", [x["number"] for x in f["rfis"]["open"]])  # void

    def test_section_column_log(self):
        _, f = facts("homemade-log.csv")
        self.assertEqual(f["total_hours"], 136)
        self.assertEqual(len(f["inspections"]), 1)
        self.assertEqual(len(f["deliveries"]), 1)
        self.assertIn("wind", f["delays"][0]["text"])
        self.assertIn("Clear", f["weather"][0]["condition"])

    def test_missing_day_warns(self):
        _, f = facts("homemade-log.csv", day=dt.date(2026, 12, 19))
        self.assertTrue(any("Nothing in the daily log for 2026-12-19" in w for w in f["warnings"]))

    def test_pdf_and_unknown_columns_errors(self):
        tmp = tempfile.mkdtemp()
        try:
            p = os.path.join(tmp, "log.pdf")
            open(p, "wb").write(b"%PDF-1.7\n...")
            code, out, err = run("owner_update.py", p)
            self.assertEqual(code, 2)
            self.assertIn("Export the log as CSV", err)
            q = os.path.join(tmp, "x.csv")
            open(q, "w").write("alpha,beta,gamma\n1,2,3\n")
            code, out, err = run("owner_update.py", q)
            self.assertEqual(code, 2)
            self.assertIn("inspect_export.py", err)
        finally:
            shutil.rmtree(tmp)

    def test_dates(self):
        self.assertEqual(dk.parse_date("12/18/2026"), D)
        self.assertEqual(dk.parse_date("18/12/2026"), D)  # impossible month: swapped
        self.assertEqual(dk.parse_date("03/04/2026", day_first=True), dt.date(2026, 4, 3))
        self.assertEqual(dk.parse_date("Dec 18, 2026"), D)
        self.assertEqual(dk.parse_date("Fri, Dec 18, 2026"), D)
        self.assertEqual(dk.parse_date("18-Dec-26"), D)
        self.assertEqual(dk.parse_date("2026-12-18T00:00:00Z"), D)
        self.assertEqual(dk.parse_date("46374"), D)
        self.assertIsNone(dk.parse_date("TBD"))

    def test_status_words(self):
        self.assertEqual(dk.norm_status("Closed - Revised"), "closed")
        self.assertEqual(dk.norm_status("Open (Overdue)"), "open")
        self.assertEqual(dk.norm_status("Responded"), "answered")
        self.assertEqual(dk.norm_status("Void"), "void")
        self.assertEqual(dk.norm_status("", "2026-12-01"), "closed")
        self.assertEqual(dk.norm_status("Weird"), "unknown")

    def test_pipe_in_cell_doesnt_break_table(self):
        tmp = tempfile.mkdtemp()
        try:
            p = os.path.join(tmp, "log.csv")
            open(p, "w").write("Date,Company,Workers,Total Hours,Notes\n2026-12-18,A|B Co,2,16,walls | doors\n")
            code, out, _ = run("owner_update.py", p)
            self.assertEqual(code, 0)
            self.assertIn("A\\|B Co", out)
        finally:
            shutil.rmtree(tmp)


class JobPlanner(unittest.TestCase):
    def test_normalize_bundle(self):
        snap, f = facts("jobplanner-day.json", day=None)
        self.assertEqual(f["date"], "2026-12-18")
        self.assertEqual(snap["project"]["name"], "Mesa Ridge Townhomes")
        crews = {c["company"]: c for c in f["crews"]}
        self.assertEqual(crews["Ortega Concrete"]["hours"], 48)           # 800/100 * 6
        self.assertEqual(crews["Peak Roofing crew"]["hours"], 34)         # (750+100)/100 * 4
        self.assertEqual(f["weather"][0]["high_f"], 47)
        self.assertIn("pump truck", f["delays"][0]["text"])
        self.assertEqual(f["inspections"][0]["result"], "approved")
        r = f["rfis"]
        self.assertEqual([x["number"] for x in r["overdue"]], ["14"])
        self.assertEqual([x["number"] for x in r["answered"]], ["15"])
        self.assertEqual([x["number"] for x in r["closed_today"]], ["12"])
        self.assertEqual([x["number"] for x in r["new_today"]], ["16"])    # 17 is a draft
        self.assertEqual(r["due_soon"][0]["ball_in_court"], "Project Architect (Lee Architects)")  # from assignees

    def test_scrub(self):
        data = json.load(open(os.path.join(FIX, "jobplanner-day.json")))
        s = json.dumps(jp.scrub(data))
        self.assertNotIn("access_token", s)
        self.assertNotIn("attachments", s)


class FakeJP(http.server.BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        FakeJP.seen.append((self.path, self.headers.get("ApiKey")))
        if self.headers.get("ApiKey") != "k-123":
            self.send_response(401)
            self.end_headers()
            self.wfile.write(b"ApiKey is not valid")
            return
        bundle = json.load(open(os.path.join(FIX, "jobplanner-day.json")))
        if self.path.startswith("/projects?"):
            body = [{"projectId": 5521, "projectName": "Mesa Ridge Townhomes", "city": "Golden", "state": "CO",
                     "status": "READY"}, {"projectId": 6000, "projectName": "Mesa Verde Offices"}]
        elif self.path == "/projects/5521":
            body = bundle["project"]
        elif self.path == "/projects/5521/dailyreports/12-18-2026":
            body = bundle["dailyReport"]
        elif self.path == "/projects/5521/rfi":
            body = bundle["rfis"]
        else:
            self.send_response(404)
            self.end_headers()
            return
        out = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(out)


class Fetch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.HTTPServer(("127.0.0.1", 0), FakeJP)
        cls.base = f"http://127.0.0.1:{cls.srv.server_port}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def test_fetch_then_report_and_key_never_saved(self):
        tmp = tempfile.mkdtemp()
        try:
            out = os.path.join(tmp, "jp.json")
            code, so, err = run("fetch_jobplanner.py", "--project", "ridge town", "--date", "2026-12-18",
                                "--out", out, "--base-url", self.base, env={"JOBPLANNER_API_KEY": "k-123"})
            self.assertEqual(code, 0, err)
            text = open(out).read()
            self.assertNotIn("k-123", text + so + err)
            self.assertNotIn("access_token", text)
            self.assertTrue(all("k-123" not in p for p, _ in FakeJP.seen))  # never in a URL
            code, md, err = run("owner_update.py", out)
            self.assertEqual(code, 0, err)
            self.assertIn("Mesa Ridge Townhomes", md)
            self.assertIn("pump truck", md)
        finally:
            shutil.rmtree(tmp)

    def test_ambiguous_project_and_bad_key(self):
        code, _, err = run("fetch_jobplanner.py", "--project", "mesa", "--base-url", self.base,
                           env={"JOBPLANNER_API_KEY": "k-123"})
        self.assertEqual(code, 2)
        self.assertIn("Several projects match", err)
        code, _, err = run("fetch_jobplanner.py", "--list-projects", "--base-url", self.base,
                           env={"JOBPLANNER_API_KEY": "wrong"})
        self.assertEqual(code, 2)
        self.assertIn("401", err)

    def test_no_key(self):
        code, _, err = run("fetch_jobplanner.py", "--list-projects", "--base-url", self.base)
        self.assertEqual(code, 2)
        self.assertIn("JOBPLANNER_API_KEY", err)


class Cli(unittest.TestCase):
    def test_previous_snapshot_changes(self):
        tmp = tempfile.mkdtemp()
        try:
            snap = os.path.join(tmp, "prev.json")
            run("owner_update.py", os.path.join(FIX, "procore-rfis.csv"), "--date", "2026-12-17",
                "--save-snapshot", snap)
            prev = json.load(open(snap))
            for r in prev["rfis"]:
                if r["number"] == "008":
                    r["status"] = "open"
                if r["number"] == "007":
                    r["ball_in_court"] = "Summit Mechanical"
            prev["rfis"] = [r for r in prev["rfis"] if r["number"] != "011"]
            json.dump(prev, open(snap, "w"))
            code, out, err = run("owner_update.py", os.path.join(FIX, "procore-manpower.csv"),
                                 os.path.join(FIX, "procore-rfis.csv"), "--date", "2026-12-18", "--previous", snap)
            self.assertEqual(code, 0, err)
            self.assertIn("**Since the last update:**", out)
            self.assertIn("new: RFI 011", out)
            self.assertIn("closed: RFI 008", out)
            self.assertIn("moved from Summit Mechanical to Structural Eng Co", out)
        finally:
            shutil.rmtree(tmp)

    def test_json_and_notes(self):
        tmp = tempfile.mkdtemp()
        try:
            n = os.path.join(tmp, "notes.txt")
            open(n, "w").write("- Owner walk Monday 9am\n\n* Fence repaired\n")
            code, out, err = run("owner_update.py", os.path.join(FIX, "homemade-log.csv"), "--notes", n, "--json")
            self.assertEqual(code, 0, err)
            data = json.loads(out)
            self.assertEqual(data["total_workers"], 15)
            self.assertIn("Fence repaired", [x["text"] for x in data["notes"]])
        finally:
            shutil.rmtree(tmp)

    def test_rfi_status_and_inspect(self):
        code, out, err = run("rfi_status.py", os.path.join(FIX, "procore-rfis.csv"), "--as-of", "2026-12-21", "--all")
        self.assertEqual(code, 0, err)
        self.assertIn("5 open", out)
        self.assertIn("due today", out)
        code, out, err = run("inspect_export.py", os.path.join(FIX, "buildertrend-style.xlsx"))
        self.assertEqual(code, 0, err)
        self.assertIn("| total_hours | Man Hours |", out)

    def test_help_everywhere(self):
        for s in ("owner_update.py", "rfi_status.py", "inspect_export.py", "fetch_jobplanner.py"):
            code, out, _ = run(s, "--help")
            self.assertEqual(code, 0)
            self.assertIn("usage", out)


if __name__ == "__main__":
    unittest.main()
