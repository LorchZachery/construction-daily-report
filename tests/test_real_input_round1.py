"""Regression tests for the round-1 real-input findings (fresh agent on messy exports, 2026-12-21)."""
import datetime as dt
import json
import os
import shutil
import tempfile
import unittest

from helpers import FIX, run, write_xlsx
import dailykit as dk

D = dt.date(2026, 12, 18)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def write(self, name, text, encoding="utf-8"):
        p = os.path.join(self.tmp, name)
        with open(p, "w", encoding=encoding, newline="") as f:
            f.write(text)
        return p

    def facts(self, *paths, day=D, **opts):
        snap = dk.empty_snapshot()
        for p in paths:
            dk.load_file(snap, p, opts)
        return snap, dk.compute(snap, day)


class Findings(Base):
    def test_01_closed_revised_and_closed_date_count_as_closed(self):
        p = self.write("r.csv", "#,Subject,Status,Ball In Court,Date Initiated,Due Date,Closed Date\n"
                                "10,Old,Closed-Revised,,10/01/2026,10/08/2026,11/12/2026\n"
                                "11,Odd,Weird Word,Arch,12/01/2026,12/08/2026,12/10/2026\n"
                                "12,Live,Open (Overdue),Arch,12/01/2026,12/08/2026,\n")
        _, f = self.facts(p)
        self.assertEqual([x["number"] for x in f["rfis"]["open"]], ["12"])
        self.assertEqual(f["rfis"]["closed_count"], 2)

    def test_02_subtotal_rows_skipped(self):
        p = self.write("m.csv", "Date,Company,Workers,Total Hours\n12/18/2026,A,12,96\n12/18/2026,B,8,64\n"
                                "12/18/2026,Subtotal,20,160\n,Grand Total,20,160\n")
        _, f = self.facts(p)
        self.assertEqual(f["total_workers"], 20)
        self.assertEqual([c["company"] for c in f["crews"]], ["A", "B"])

    def test_03_decimal_comma_and_big_hours_warning(self):
        self.assertEqual(dk.parse_number("7,5"), 7.5)
        self.assertEqual(dk.parse_number("1,240"), 1240)
        p = self.write("h.csv", "Date;Company;Workers;Hours\n18/12/2026;Northside;6;7,5\n18/12/2026;Typo;2;75\n")
        _, f = self.facts(p, day_first=True)
        self.assertEqual({c["company"]: c["hours"] for c in f["crews"]}, {"Northside": 45, "Typo": 150})
        self.assertTrue(any("over 16" in w for w in f["warnings"]))

    def test_04_day_first_is_per_file(self):
        log = self.write("l.csv", "Date;Company;Workers;Total Hours\n18/12/2026;A;3;24\n")
        rfi = self.write("r.csv", "#,Subject,Status,Ball In Court,Date Initiated,Due Date\n"
                                  "20,Mix,Open,Arch,11/30/2026,12/7/2026\n21,Amb,Open,Arch,12/1/2026,12/8/2026\n")
        _, f = self.facts(log, rfi, day_first=True)
        late = {x["number"]: x["days_overdue"] for x in f["rfis"]["overdue"]}
        self.assertEqual(late, {"20": 11, "21": 10})
        self.assertTrue(any("month/day" in w for w in f["warnings"]))
        self.assertEqual(f["total_workers"], 3)

    def test_05_unrelated_sheet_skipped(self):
        p = os.path.join(self.tmp, "w.xlsx")
        write_xlsx(p, [("Log", [["Date", "Company", "Workers", "Total Hours"], [46374.0, "A", 4, 32]]),
                       ("Contacts", [["Name", "Company", "Trade", "Phone", "Notes"],
                                     ["Site office", "GC", "Admin", "555", "Gate code 4471"]])])
        _, f = self.facts(p)
        self.assertEqual(f["notes"], [])
        self.assertTrue(any("Skipped" in w and "Contacts" in w for w in f["warnings"]))

    def test_06_1904_offset_only_on_dates(self):
        p = os.path.join(self.tmp, "mac.xlsx")
        write_xlsx(p, [("Log", [["Date", "Company", "Workers", "Total Hours"], [46374.0 - 1462, "A", 7, 56]])])
        with __import__("zipfile").ZipFile(p) as z:
            parts = {n: z.read(n) for n in z.namelist()}
        parts["xl/workbook.xml"] = parts["xl/workbook.xml"].replace(
            b"<sheets>", b'<workbookPr date1904="1"/><sheets>')
        with __import__("zipfile").ZipFile(p, "w") as z:
            for n, b in parts.items():
                z.writestr(n, b)
        _, f = self.facts(p)
        self.assertEqual(f["date"], "2026-12-18")
        self.assertEqual((f["total_workers"], f["total_hours"]), (7, 56))

    def test_07_jobplanner_zero_quantity(self):
        with open(os.path.join(FIX, "jobplanner-day.json")) as fh:
            data = json.load(fh)
        data["dailyReport"]["workLogs"].append({"name": "No-show Masonry", "hours": 0, "quantity": 0,
                                                "description": "", "groups": []})
        p = self.write("jp.json", json.dumps(data))
        _, f = self.facts(p, day=D)
        self.assertEqual(f["total_workers"], 11)
        self.assertNotIn("No-show Masonry", [c["company"] for c in f["crews"]])

    def test_08_responsible_contractor_is_not_ball_in_court(self):
        p = self.write("r.csv", "#,Subject,Status,Responsible Contractor,Date Initiated,Due Date\n"
                                "1,X,Open,Rock Concrete,12/01/2026,12/08/2026\n")
        snap, f = self.facts(p)
        self.assertEqual(f["rfis"]["open"][0]["ball_in_court"], "")
        self.assertTrue(any("Responsible Contractor is who asked" in w for w in f["warnings"]))

    def test_09_status_changes_and_sent_from_draft(self):
        hdr = "#,Subject,Status,Ball In Court,Date Initiated,Due Date\n"
        prev = self.write("p.csv", hdr + "16,A,Open,Peak,12/10/2026,12/20/2026\n21,B,Draft,,12/16/2026,\n")
        cur = self.write("c.csv", hdr + "16,A,Responded,GC,12/10/2026,12/20/2026\n21,B,Open,Smith,12/16/2026,12/23/2026\n")
        snapf = os.path.join(self.tmp, "s.json")
        run("owner_update.py", "--rfis", prev, "--date", "2026-12-17", "--save-snapshot", snapf)
        code, out, err = run("owner_update.py", "--rfis", cur, "--date", "2026-12-18", "--previous", snapf)
        self.assertEqual(code, 0, err)
        self.assertIn("sent (was draft): RFI 21: B", out)
        self.assertIn("RFI 16: A went from open to answered", out)

    def test_10_11_missing_manpower_and_delay_in_notes(self):
        log = self.write("m.csv", "Date,Company,Workers,Total Hours\n12/18/2026,A,3,24\n")
        notes = self.write("n.txt", "Notes 12/21 - Elm St\n- Rain started 1:30pm, crew sent home at 2\n"
                                    "-3 degrees forecast Tuesday night\n")
        code, out, err = run("owner_update.py", log, "--notes", notes, "--date", "2026-12-21")
        self.assertEqual(code, 0, err)
        self.assertIn("No manpower rows for 2026-12-21", out)
        self.assertIn("may describe a delay", out)
        self.assertIn("- -3 degrees forecast", out)        # minus sign kept
        self.assertNotIn("Notes 12/21", out)               # title line dropped

    def test_12_rfi_status_on_workbook_has_no_log_warnings(self):
        code, out, err = run("rfi_status.py", os.path.join(FIX, "buildertrend-style.xlsx"), "--as-of", "2026-12-18")
        self.assertEqual(code, 0, err)
        self.assertNotIn("no due date column", out)

    def test_16_project_from_title(self):
        self.assertEqual(dk.project_from_title([["Harbor View Apartments - Daily Log"]]), "Harbor View Apartments")

    def test_17_cp1252_warning_shown(self):
        p = os.path.join(self.tmp, "w.csv")
        with open(p, "wb") as f:
            f.write("Date,Company,Workers,Total Hours,Notes\n12/18/2026,Peña Drywall,2,16,caf\xe9\n".encode("cp1252"))
        _, f = self.facts(p)
        self.assertEqual(f["crews"][0]["company"], "Peña Drywall")
        self.assertTrue(any("Windows-1252" in w for w in f["warnings"]))

    def test_20_failed_inspection_in_summary(self):
        p = self.write("l.csv", "Date,Type,Company,Notes\n12/18/2026,Inspection,City,Framing inspection - failed, "
                                "re-inspect Monday\n12/18/2026,Manpower,A,\n")
        code, out, _ = run("owner_update.py", p)
        self.assertIn("1 failed inspection", out)


if __name__ == "__main__":
    unittest.main()
