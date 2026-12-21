"""Shared code for the construction daily report scripts. Python standard library only.

Reads daily log and RFI log exports (CSV, TSV, XLSX, JSON) from Procore, Buildertrend, JobPlanner or any
spreadsheet, plus JobPlanner API snapshots, into one normalized "snapshot", then computes the day's facts
(manpower, hours, weather, delays, deliveries, inspections, RFI aging and ball in court) and renders them.
"""
import csv
import datetime as dt
import io
import json
import os
import re
import xml.etree.ElementTree as ET
import zipfile

SNAPSHOT_VERSION = 1


class ReportError(Exception):
    """A problem the user has to fix (bad file, unknown columns). The message says how."""


# --------------------------------------------------------------------------- reading files


def decode_bytes(data, warnings, label="file"):
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", "replace")
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    if data[:200].count(b"\x00") > 20:
        return data.decode("utf-16-le" if data[1:2] == b"\x00" else "utf-16-be", "replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        warnings.append(f"{label} is not UTF-8; read it as Windows-1252. Check accented letters.")
        return data.decode("cp1252", "replace")


def read_csv_rows(text):
    sample = text[:20000]
    try:
        delim = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        first = sample.split("\n", 1)[0]
        counts = {d: first.count(d) for d in ",;\t|"}
        delim = max(counts, key=counts.get) if max(counts.values()) else ","
    return list(csv.reader(io.StringIO(text), delimiter=delim))


class Num(str):
    """A numeric .xlsx cell kept as text; .num holds the float (dates are serial numbers). date1904 marks
    workbooks that count dates from 1904 (old Mac Excel); only parse_date uses it."""
    num = None
    date1904 = False


_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
       "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
       "pr": "http://schemas.openxmlformats.org/package/2006/relationships"}


def _col_index(ref):
    letters = re.match(r"[A-Z]+", ref).group(0)
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def read_xlsx_sheets(path):
    """Return [(sheet name, rows)] for every worksheet."""
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise ReportError(f"{path} is not a valid .xlsx file. Old .xls files aren't supported: open it in Excel, "
                          "Numbers or Google Sheets and save it as .xlsx or .csv.")
    with z:
        names = set(z.namelist())
        if "xl/workbook.xml" not in names:
            raise ReportError(f"{path} is a zip but not an Excel workbook. Export it as .xlsx or .csv.")
        shared = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall("m:si", _NS):
                shared.append("".join(t.text or "" for t in si.findall("m:t", _NS) + si.findall("m:r/m:t", _NS)))
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        pr = wb.find("m:workbookPr", _NS)
        date1904 = pr is not None and pr.get("date1904") in ("1", "true")
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        targets = {r.get("Id"): r.get("Target") for r in rels.findall("pr:Relationship", _NS)}
        out = []
        for sh in wb.findall("m:sheets/m:sheet", _NS):
            target = targets.get(sh.get("{%s}id" % _NS["r"]))
            if not target:
                continue
            target = target.lstrip("/")
            if not target.startswith("xl/"):
                target = "xl/" + target
            if target not in names:
                continue
            root = ET.fromstring(z.read(target))
            rows = []
            for row in root.iter("{%s}row" % _NS["m"]):
                rnum = row.get("r")
                if rnum and rnum.isdigit():
                    while len(rows) < int(rnum) - 1:
                        rows.append([])
                cur = {}
                for cell in row.findall("m:c", _NS):
                    ref = cell.get("r")
                    idx = _col_index(ref) if ref else len(cur)
                    t = cell.get("t")
                    v = cell.find("m:v", _NS)
                    if t == "s":
                        val = shared[int(v.text)] if v is not None and v.text else ""
                    elif t == "inlineStr":
                        val = "".join(x.text or "" for x in cell.iter("{%s}t" % _NS["m"]))
                    elif t == "b":
                        val = "TRUE" if v is not None and v.text == "1" else "FALSE"
                    elif t in ("str", "e", "d"):
                        val = v.text if v is not None and v.text else ""
                    else:
                        raw = v.text if v is not None and v.text else ""
                        val = Num(raw)
                        try:
                            val.num = float(raw)
                            val.date1904 = date1904
                        except ValueError:
                            val = raw
                    cur[idx] = val
                rows.append([cur.get(i, "") for i in range(max(cur) + 1)] if cur else [])
            out.append((sh.get("name"), rows))
        return out


def read_tables(path, warnings=None):
    """Return [(label, rows)] for a CSV/TSV/TXT or every sheet of an XLSX. JSON is handled elsewhere."""
    with open(path, "rb") as f:
        data = f.read()
    ext = os.path.splitext(path)[1].lower()
    if data[:2] == b"PK":
        return [(f"{os.path.basename(path)} [{name}]", rows) for name, rows in read_xlsx_sheets(path)]
    if ext == ".xls" or data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise ReportError(f"{path}: old .xls files aren't supported. Save it as .xlsx or .csv first.")
    if data[:5] == b"%PDF-":
        raise ReportError(f"{path} is a PDF. Export the log as CSV or Excel instead (in Procore: the Daily Log "
                          "or RFIs tool > Export > CSV; in Buildertrend: Daily Logs > Export to Excel). "
                          "Or paste the PDF's text and use --notes.")
    text = decode_bytes(data, warnings if warnings is not None else [], os.path.basename(path))
    return [(os.path.basename(path), read_csv_rows(text))]


# --------------------------------------------------------------------------- values


_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def parse_date(value, day_first=False):
    """Parse a date from an export cell. Returns datetime.date or None."""
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    num = getattr(value, "num", None)
    if num is not None:
        num += 1462 if getattr(value, "date1904", False) else 0
        if 20000 < num < 80000:  # Excel serial (1954..2119)
            return dt.date(1899, 12, 30) + dt.timedelta(days=int(num))
    s = str(value).strip()
    if not s:
        return None
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        return _mk(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.match(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})\b", s)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 100:
            y += 2000
        mo, d = (b, a) if day_first else (a, b)
        if mo > 12 and d <= 12:
            mo, d = d, mo
        return _mk(y, mo, d)
    m = re.match(r"^(?:[A-Za-z]+,?\s+)?([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2}),?\s+(\d{4})", s)
    if m and m.group(1).lower() in _MONTHS:
        return _mk(int(m.group(3)), _MONTHS[m.group(1).lower()], int(m.group(2)))
    m = re.match(r"^(\d{1,2})[\s-]([A-Za-z]{3})[a-z]*[\s-](\d{2,4})", s)
    if m and m.group(2).lower() in _MONTHS:
        y = int(m.group(3))
        return _mk(y + 2000 if y < 100 else y, _MONTHS[m.group(2).lower()], int(m.group(1)))
    if re.fullmatch(r"\d{5}(\.\d+)?", s):
        n = float(s)
        if 20000 < n < 80000:
            return dt.date(1899, 12, 30) + dt.timedelta(days=int(n))
    return None


def _mk(y, m, d):
    try:
        return dt.date(y, m, d)
    except ValueError:
        return None


def parse_number(value):
    """Numbers like '8', '8.5', '1,240', '8 hrs', '$1,200.00'. Returns float or None."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    num = getattr(value, "num", None)
    if num is not None:
        return num
    s = str(value).strip().replace("$", "")
    if re.fullmatch(r"-?\d+,\d{1,2}", s):
        s = s.replace(",", ".")  # decimal comma (7,5 hours); 1,240 stays a thousands separator
    s = s.replace(",", "")
    m = re.match(r"^-?\d+(\.\d+)?", s)
    if not m:
        return None
    try:
        return float(m.group(0))
    except ValueError:
        return None


def clean(value):
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def fmt_num(x):
    if x is None:
        return ""
    if abs(x - round(x)) < 1e-9:
        return f"{int(round(x)):,}"
    return f"{x:,.1f}"


# --------------------------------------------------------------------------- column mapping

# Each field: header names seen in Procore, Buildertrend, JobPlanner and homemade logs (lowercase, no punctuation).
LOG_FIELDS = {
    "date": ["date", "log date", "report date", "day", "date of log", "work date", "entry date", "daily log date"],
    "section": ["log type", "type", "section", "category", "entry type", "log"],
    "company": ["company", "contractor", "subcontractor", "sub", "vendor", "responsible contractor", "firm",
                "company name", "contractor name", "subcontractor name"],
    "trade": ["trade", "trades", "crew", "craft", "division", "group", "groups"],
    "workers": ["workers", "headcount", "head count", "manpower", "number of workers", "no of workers",
                "num workers", "workers on site", "crew size", "people", "men", "worker count", "crew count",
                "number of men", "no of men"],
    "hours": ["hours", "hours per worker", "hrs", "hours worked", "shift hours", "hours each"],
    "total_hours": ["total hours", "man hours", "manhours", "man-hours", "labor hours", "total man hours",
                    "person hours", "worker hours"],
    "notes": ["notes", "comments", "comment", "description", "work performed", "work completed", "activity",
              "activities", "work description", "details", "note", "remarks", "work done", "todays work"],
    "location": ["location", "area", "level", "zone"],
    "weather": ["weather", "conditions", "sky", "weather conditions", "sky conditions"],
    "temperature": ["temperature", "temp", "temp f", "high low", "temperature f", "high", "max temp"],
    "precip": ["precipitation", "precip", "rain", "rainfall"],
    "wind": ["wind", "wind speed"],
    "delay": ["delay", "delays", "delay reason", "delay notes", "lost time", "delayed", "weather delay",
              "delay description"],
    "delivery": ["delivery", "deliveries", "delivered", "material delivered", "contents", "delivery from"],
    "inspection": ["inspection", "inspections", "inspection type", "inspector"],
    "result": ["result", "inspection result", "passed", "pass fail", "outcome"],
    "progress": ["progress", "percent complete", "complete", "pct complete"],
}

RFI_FIELDS = {
    "number": ["number", "rfi", "rfi number", "rfi no", "no", "id", "rfi id", "num", "ref", "reference"],
    "subject": ["subject", "title", "question", "description", "rfi subject", "rfi title", "summary"],
    "status": ["status", "rfi status", "state"],
    "ball_in_court": ["ball in court", "bic", "ball in court name", "waiting on", "assigned to", "assignee",
                      "assignees", "action by", "with"],
    "due": ["due date", "due", "date required", "response due", "required by", "date due", "response required by",
            "needed by", "answer by"],
    "created": ["date initiated", "initiated", "created", "created on", "date created", "date sent", "sent",
                "date submitted", "submitted", "opened", "date opened", "issued", "date issued", "date"],
    "closed": ["closed date", "date closed", "closed", "closed on", "date answered", "answered", "response date",
               "date responded", "responded", "returned", "date returned"],
    "manager": ["rfi manager", "manager"],
    "cost_impact": ["cost impact"],
    "schedule_impact": ["schedule impact"],
    "received_from": ["received from", "requested by", "from"],
}


def norm_header(h):
    h = clean(h).lower().replace("#", " number ").replace("%", " percent ")
    h = re.sub(r"[^a-z0-9]+", " ", h).strip()
    h = re.sub(r"\b(hrs?)\b", "hours", h) if h not in ("hr", "hrs") else "hours"
    return h


def map_columns(header, fields):
    """Map field -> column index. Names earlier in a field's list win; exact names before partial ones."""
    normed = [norm_header(h) for h in header]
    out = {}
    used = set()
    for exact in (True, False):
        for field, names in fields.items():
            if field in out:
                continue
            for n in names:
                if not exact and len(n) <= 3:
                    continue
                for i, h in enumerate(normed):
                    if i in used or not h:
                        continue
                    if (h == n) if exact else (h.startswith(n + " ") or h.endswith(" " + n)):
                        out[field] = i
                        used.add(i)
                        break
                if field in out:
                    break
    return out


def find_header(rows, fields, need=2, scan=15):
    """Find the header row in the first rows (exports often start with a title block)."""
    best = (0, None, {})
    for i, row in enumerate(rows[:scan]):
        if not any(clean(c) for c in row):
            continue
        m = map_columns(row, fields)
        if len(m) > best[0]:
            best = (len(m), i, m)
    if best[0] >= need:
        return best[1], best[2]
    return None, {}


def classify_table(rows):
    """'rfi', 'log' or None, with header row index and column map."""
    ri, rmap = find_header(rows, RFI_FIELDS)
    li, lmap = find_header(rows, LOG_FIELDS)
    rfi_score = len(rmap) + (2 if "status" in rmap and ("due" in rmap or "ball_in_court" in rmap) else 0)
    rfi_score += 2 if ri is not None and any("rfi" in norm_header(c) for c in rows[ri]) else 0
    log_score = len(lmap) + (2 if ("workers" in lmap or "total_hours" in lmap or "weather" in lmap) else 0)
    if rfi_score >= 4 and rfi_score >= log_score:
        return "rfi", ri, rmap
    core = {"date", "workers", "hours", "total_hours", "weather", "delay", "section", "temperature"}
    if lmap and len(lmap) >= 2 and core & set(lmap):
        return "log", li, lmap
    if rmap and len(rmap) >= 3:
        return "rfi", ri, rmap
    return None, None, {}


# --------------------------------------------------------------------------- snapshot


def empty_snapshot(date=None, project=None, source="files"):
    return {
        "snapshot_version": SNAPSHOT_VERSION,
        "source": source,
        "project": {"name": project or "", "id": None, "address": ""},
        "date": date.isoformat() if date else None,
        "report_status": None,
        "work": [],
        "notes": [],
        "weather": [],
        "delays": [],
        "deliveries": [],
        "inspections": [],
        "rfis": [],
        "inputs": [],
        "warnings": [],
    }


STATUS_WORDS = [
    ("void", ["void", "voided", "cancelled", "canceled", "withdrawn", "rejected", "deleted"]),
    ("closed", ["closed", "complete", "completed", "done", "resolved", "approved"]),
    ("answered", ["responded", "response received", "answered", "returned", "pending closeout"]),
    ("draft", ["draft", "not sent", "unsent", "pending submission"]),
    ("open", ["open", "sent", "submitted", "pending", "awaiting response", "in progress", "issued", "active",
              "awaiting", "overdue", "late", "new", "in review", "under review", "reviewing"]),
]


def norm_status(raw, closed_date=None):
    s = re.sub(r"[^a-z0-9]+", " ", clean(raw).lower()).strip()
    for state, words in STATUS_WORDS:
        for w in words:
            if s == w or s.startswith(w + " ") or s.endswith(" " + w) or f" {w} " in f" {s} ":
                return state
    if closed_date:
        return "closed"
    return "open" if not s else "unknown"


def _section_of(text):
    s = clean(text).lower()
    for key, words in (("work", ["manpower", "labor", "work log", "worklog", "crew", "timecard", "time card"]),
                       ("weather", ["weather"]), ("delay", ["delay"]), ("delivery", ["deliver"]),
                       ("inspection", ["inspection"]), ("notes", ["note", "observation", "general", "safety",
                                                                   "visitor", "call", "phone", "accident",
                                                                   "incident", "quantit", "equipment", "plan"])):
        if any(w in s for w in words):
            return key
    return None


NO_DELAY = re.compile(r"(no|none|nil|zero|0|n|na|n/?a|false|nothing|not delayed|-+)"
                      r"( delays?| issues?| delay today)?( today| reported| logged| noted| to report)?")


def is_no_delay(value):
    """True for a blank Delay cell or one that says there was no delay ("No delays", "None reported", "N/A")."""
    if re.fullmatch(r"0?0:00(:00)?", clean(value)):
        return True  # a Lost Time of 0:00
    n = parse_number(value)
    if n is not None and n == 0 and re.fullmatch(r"[\d.,\s]*(h|hr|hrs|hours?)?", clean(value).lower()):
        return True  # a Lost Time column of 0 or 0.0
    s = re.sub(r"[^a-z0-9/ -]+", " ", clean(value).lower())
    s = re.sub(r"\s+", " ", s).strip()
    return not s or bool(NO_DELAY.fullmatch(s))


_NOT_PASS = r"not approved|not passed|not pass|did not pass|didn'?t pass|disapproved"
_FAIL = re.compile(r"(?i)\b(fail|failed|failing|reject|rejected|" + _NOT_PASS + r"|corrections?|"
                   r"re-?inspect(ion)?s?|partial)\b")
# In notes, "reinspection scheduled" or "reinspection passed" isn't itself a failure, but corrections and a
# required reinspection are.
_FAIL_NOTES = re.compile(r"(?i)\b(fail|failed|failing|reject|rejected|" + _NOT_PASS + r"|"
                         r"corrections?\b(?!\s+(complete|completed|made|done|verified))|"
                         r"re-?inspections?\s+(required|needed)|partial)\b")
_PASS = re.compile(r"(?i)\b(pass|passed|approved|ok|accepted|complete|completed|signed off|green tag)\b")
_NEGATED = re.compile(r"(?i)\b(no|without|zero|0|none)\s+(corrections?|re-?inspect(ion)?s?|fail(ures?)?|"
                      r"issues?)(\s+(needed|required|noted|found))?")


def inspection_failed(i):
    """The result column decides when it says pass or fail; otherwise look at the type and notes."""
    res = clean(i.get("result"))
    if res:
        low = res.lower().strip(" .!")
        if low in ("no", "n", "false", "0"):
            return True  # a "Passed" column answered no
        if low in ("yes", "y", "true", "1", "x", "\u2713", "\u2714"):
            return False  # a "Passed" column answered yes, or a ticked box
        if _FAIL.search(_NEGATED.sub(" ", res)):
            return True
        if _PASS.search(res):
            return False
    text = _NEGATED.sub(" ", " ".join(clean(i.get(k)) for k in ("type", "notes")))
    if _PASS.search(text) and not re.search(r"(?i)\b(fail|failed|reject|rejected|" + _NOT_PASS + r")\b", text):
        return False
    return bool(_FAIL_NOTES.search(text))


def is_total_label(c):
    return bool(re.fullmatch(r"(sub ?)?totals?( for .*)?|grand total|total (workers|hours|manpower)|sum",
                             norm_header(c)))


def detect_day_first(values):
    """True / False from dates that can only be read one way (13/12 vs 12/13), None if all ambiguous."""
    dmy = mdy = 0
    for v in values:
        m = re.match(r"^\s*(\d{1,2})[/.-](\d{1,2})[/.-]\d{2,4}", str(v))
        if not m or getattr(v, "num", None) is not None:
            continue
        a, b = int(m.group(1)), int(m.group(2))
        if a > 12 >= b:
            dmy += 1
        elif b > 12 >= a:
            mdy += 1
    if dmy and not mdy:
        return True
    if mdy and not dmy:
        return False
    return None


def table_day_first(snap, label, rows, hdr, cmap, fields, opts):
    """Day/month order for one table: what its own dates prove, else --day-first, else month first."""
    vals = [r[cmap[f]] for r in rows[hdr + 1:] for f in fields if f in cmap and cmap[f] < len(r)]
    found = detect_day_first(vals)
    if found is None:
        return bool(opts.get("day_first"))
    if found != bool(opts.get("day_first")) and opts.get("day_first") is not None:
        snap["warnings"].append(f"{label}: its dates are {'day/month' if found else 'month/day'} "
                                f"(e.g. a day over 12 in the {'first' if found else 'second'} place), "
                                "so they were read that way for this file.")
    return found


def load_log_rows(snap, label, rows, hdr, cmap, opts):
    """Append rows of a daily log table to the snapshot (all dates; filtered at compute time)."""
    header = rows[hdr]
    get = lambda r, f: r[cmap[f]] if f in cmap and cmap[f] < len(r) else ""
    hours_mode = opts.get("hours_mode", "auto")
    opts = dict(opts, day_first=table_day_first(snap, label, rows, hdr, cmap, ["date"], opts))
    kept = 0
    big = []
    sections_seen = set()
    last_ds = None
    undated_lead = 0
    any_dated = "date" in cmap and any(parse_date(get(r, "date"), opts.get("day_first")) for r in rows[hdr + 1:])
    for r in rows[hdr + 1:]:
        if not any(clean(c) for c in r):
            continue
        cells = [clean(c) for c in r]
        if any(is_total_label(c) for c in cells[:3]):
            continue  # a total or subtotal row
        d = parse_date(get(r, "date"), opts.get("day_first"))
        if "date" in cmap and d is None and clean(get(r, "date")):
            snap["warnings"].append(f"{label}: couldn't read the date '{clean(get(r, 'date'))}'; row skipped.")
            continue
        ds = d.isoformat() if d else None
        if "date" in cmap:
            if ds:
                last_ds = ds
            elif last_ds:
                ds = last_ds  # grouped exports put the date only on a day's first row
            elif any_dated:
                undated_lead += 1
                continue
        section = _section_of(get(r, "section")) if "section" in cmap else None
        if section:
            sections_seen.add(section)
        company = clean(get(r, "company"))
        trade = clean(get(r, "trade"))
        notes = clean(get(r, "notes"))
        workers = parse_number(get(r, "workers"))
        hours = parse_number(get(r, "hours"))
        total = parse_number(get(r, "total_hours"))
        location = clean(get(r, "location"))
        progress = parse_number(get(r, "progress"))
        is_work = section == "work" or (section is None and (workers is not None or total is not None or
                                                             (hours is not None and (company or trade))))
        if is_work:
            if hours is not None and hours > 16 and total is None and workers and hours_mode != "total":
                big.append(f"{company or trade} {fmt_num(hours)}")
            if total is None and hours is not None:
                if workers is not None and hours_mode != "total":
                    total = hours * workers
                elif hours_mode == "total" or workers is None:
                    total = hours
            snap["work"].append({"date": ds, "company": company, "trade": trade, "workers": workers,
                                 "hours": total, "notes": notes, "location": location, "progress": progress,
                                 "from": label})
            kept += 1
        notes_used = is_work
        if section == "delay" or ("delay" in cmap and not is_no_delay(get(r, "delay"))):
            text = clean(get(r, "delay"))
            if text.lower() in ("yes", "y", "true", "1", "x"):
                text = notes or "Delay marked, no reason given"
                notes_used = True
            elif section == "delay" and not text:
                text = notes or "Delay logged"
                notes_used = True
            elif section == "delay":
                notes_used = True
            elif re.fullmatch(r"[\d.,]+\s*(h|hr|hrs|hours?)?", text.lower()):
                text = f"{fmt_num(parse_number(text))} hours lost ({clean(header[cmap['delay']])})" + \
                    (f": {notes}" if notes else "")
                notes_used = bool(notes)
            snap["delays"].append({"date": ds, "text": text, "company": company, "from": label})
            kept += 1
        if section == "weather" or any(clean(get(r, f)) for f in ("weather", "temperature", "precip", "wind")):
            if section == "weather":
                notes_used = True
            w = {"date": ds, "condition": clean(get(r, "weather")) or (notes if section == "weather" else ""),
                 "temperature": clean(get(r, "temperature")), "precip": clean(get(r, "precip")),
                 "wind": clean(get(r, "wind")), "from": label}
            sig = (ds, w["condition"], w["temperature"], w["precip"], w["wind"])
            if any(w[k] for k in ("condition", "temperature", "precip", "wind")) and \
                    not any((x.get("date"), x.get("condition"), x.get("temperature"), x.get("precip"),
                             x.get("wind")) == sig for x in snap["weather"]):
                snap["weather"].append(w)
                kept += 1
        if section == "delivery" or ("delivery" in cmap and clean(get(r, "delivery"))):
            snap["deliveries"].append({"date": ds, "from_company": company,
                                       "contents": clean(get(r, "delivery")) or notes, "notes": notes,
                                       "from": label})
            notes_used = True
            kept += 1
        if section == "inspection" or ("inspection" in cmap and clean(get(r, "inspection"))):
            snap["inspections"].append({"date": ds, "type": clean(get(r, "inspection")) or notes,
                                        "inspector": company, "result": clean(get(r, "result")),
                                        "notes": notes, "from": label})
            notes_used = True
            kept += 1
        if notes and not notes_used and section in ("notes", None):
            cat = clean(get(r, "section")) if "section" in cmap else ""
            snap["notes"].append({"date": ds, "category": cat, "text": notes, "from": label})
            kept += 1
    used = ", ".join(f"{f}='{clean(header[i])}'" for f, i in sorted(cmap.items(), key=lambda x: x[1]))
    if undated_lead:
        snap["warnings"].append(f"{label}: {undated_lead} row{'s' if undated_lead != 1 else ''} above the first "
                                "dated row had no date and were skipped. Add the date to those rows if they count.")
    snap["inputs"].append({"file": label, "kind": "daily log", "header_row": hdr + 1, "columns": used,
                           "rows_used": kept})
    if "hours" in cmap and "total_hours" not in cmap and "workers" in cmap and hours_mode == "auto":
        snap["warnings"].append(f"{label}: read '{clean(header[cmap['hours']])}' as hours per worker and "
                                f"multiplied by '{clean(header[cmap['workers']])}' (how Procore's manpower log "
                                "works). If that column is already the crew's total, rerun with --hours-are-total.")
    if big:
        snap["warnings"].append(f"{label}: hours per worker over 16 ({'; '.join(big[:5])}). If those are crew "
                                "totals, rerun with --hours-are-total; if a decimal point was lost, fix the file.")
    if "date" not in cmap:
        snap["warnings"].append(f"{label}: no date column, so every row was treated as the report date.")


def load_rfi_rows(snap, label, rows, hdr, cmap, opts):
    header = rows[hdr]
    get = lambda r, f: r[cmap[f]] if f in cmap and cmap[f] < len(r) else ""
    opts = dict(opts, day_first=table_day_first(snap, label, rows, hdr, cmap, ["due", "created", "closed"], opts))
    kept = 0
    for r in rows[hdr + 1:]:
        if not any(clean(c) for c in r):
            continue
        number = clean(get(r, "number"))
        subject = clean(get(r, "subject"))
        if not number and not subject:
            continue
        if is_total_label(number):
            continue
        closed = parse_date(get(r, "closed"), opts.get("day_first"))
        raw_status = clean(get(r, "status"))
        snap["rfis"].append({
            "number": number, "subject": subject, "status_raw": raw_status,
            "status": norm_status(raw_status, closed),
            "ball_in_court": clean(get(r, "ball_in_court")),
            "due": _iso(parse_date(get(r, "due"), opts.get("day_first"))),
            "created": _iso(parse_date(get(r, "created"), opts.get("day_first"))),
            "closed": _iso(closed),
            "manager": clean(get(r, "manager")),
            "cost_impact": clean(get(r, "cost_impact")), "schedule_impact": clean(get(r, "schedule_impact")),
            "responses": None, "from": label,
        })
        kept += 1
    used = ", ".join(f"{f}='{clean(header[i])}'" for f, i in sorted(cmap.items(), key=lambda x: x[1]))
    snap["inputs"].append({"file": label, "kind": "RFI log", "header_row": hdr + 1, "columns": used,
                           "rows_used": kept})
    unknown = sorted({x["status_raw"] for x in snap["rfis"] if x["status"] == "unknown" and x["from"] == label})
    if unknown:
        snap["warnings"].append(f"{label}: unknown RFI status words {unknown}; counted them as open.")
    if "created" not in cmap:
        snap["warnings"].append(f"{label}: no created/initiated date column, so days open can't be computed.")
    if "due" not in cmap:
        snap["warnings"].append(f"{label}: no due date column, so overdue RFIs can't be found.")
    if "ball_in_court" not in cmap:
        snap["warnings"].append(f"{label}: no Ball In Court (or Assigned To / Waiting On) column, so who holds each "
                                "RFI is unknown. Responsible Contractor is who asked, not who must answer.")


def _iso(d):
    return d.isoformat() if d else None


def project_from_title(rows):
    """'Project: Elm Street Clinic (Project #2214)' in an export's title block."""
    for row in rows[:8]:
        for c in row[:3]:
            m = re.match(r"^\s*project(?: name)?\s*[:\-]\s*(.+)$", clean(c), re.I)
            m2 = re.match(r"^(.{3,80}?)\s+[-–:|]\s+(daily (log|report)s?|rfi (log|list)|manpower.*)$", clean(c), re.I)
            if m2 and not m:
                return m2.group(1).strip()
            if m:
                return re.sub(r"\s*\((?:project\s*)?#?\s*[\w-]+\)\s*$", "", m.group(1), flags=re.I).strip()
    return ""


def load_file(snap, path, opts, force_kind=None):
    """Load one export file (CSV/TSV/XLSX, or a JSON snapshot / JobPlanner response) into the snapshot."""
    if not os.path.exists(path):
        raise ReportError(f"File not found: {path}")
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        raise ReportError(f"Can't read {path}: {e.strerror or e}")
    head = raw[:64].lstrip()
    is_json_name = path.lower().endswith(".json")
    if is_json_name or head[:1] in (b"{", b"["):
        try:
            data = json.loads(decode_bytes(raw, [], path))
        except ValueError as e:
            if is_json_name:
                raise ReportError(f"{os.path.basename(path)} isn't valid JSON ({e}). Give the file saved by "
                                  "--save-snapshot or fetch_jobplanner.py, or a CSV/Excel export.")
            data = None  # a CSV whose title row starts with [ or {
        if data is not None:
            merge_json(snap, data, os.path.basename(path), opts)
            return
    tables = read_tables(path, snap["warnings"])
    found = False
    for label, rows in tables:
        if not rows:
            continue
        if not snap["project"]["name"]:
            snap["project"]["name"] = project_from_title(rows)
        kind, hdr, cmap = classify_table(rows)
        if force_kind:
            fields = RFI_FIELDS if force_kind == "rfi" else LOG_FIELDS
            hdr, cmap = find_header(rows, fields, need=1)
            kind = force_kind if hdr is not None else None
        if kind == "rfi":
            load_rfi_rows(snap, label, rows, hdr, cmap, opts)
            found = True
        elif kind == "log" and opts.get("rfi_only"):
            found = True  # rfi_status.py: a daily-log sheet in the same workbook isn't needed
        elif kind == "log":
            load_log_rows(snap, label, rows, hdr, cmap, opts)
            found = True
        elif len(tables) > 1:
            snap["warnings"].append(f"Skipped {label}: it doesn't look like a daily log or an RFI log.")
        elif len(tables) == 1:
            first = [clean(c) for c in rows[0]][:12]
            raise ReportError(f"{label}: couldn't tell which columns are which (first row: {first}). Run "
                              "inspect_export.py on it, then rename the headers to ones it lists (Date, Company, "
                              "Workers, Hours, Notes, Weather, Delay; or Number, Subject, Status, Ball In Court, "
                              "Due Date, Date Initiated, Closed Date).")
    if not found:
        raise ReportError(f"{path}: no sheet looked like a daily log or an RFI log. Run inspect_export.py on it.")


def merge_json(snap, data, label, opts):
    """A saved snapshot, or raw JobPlanner API JSON (a daily report, an RFI list, or both)."""
    if isinstance(data, dict) and data.get("snapshot_version"):
        if opts.get("rfi_only"):
            snap["rfis"].extend(data.get("rfis") or [])
            snap["inputs"].append({"file": label, "kind": "RFI snapshot", "header_row": "-", "columns": "-",
                                   "rows_used": len(data.get("rfis") or [])})
            return
        for k in ("work", "notes", "weather", "delays", "deliveries", "inspections", "rfis", "warnings", "inputs"):
            snap[k].extend(data.get(k) or [])
        for k in ("date", "report_status", "source"):
            if data.get(k) and not snap.get(k):
                snap[k] = data[k]
        if data.get("project", {}).get("name") and not snap["project"]["name"]:
            snap["project"] = data["project"]
        return
    from jobplanner import normalize_daily_report as _ndr, normalize_rfis  # local module

    def normalize_daily_report(*a):
        if not opts.get("rfi_only"):  # rfi_status.py reads RFIs only
            _ndr(*a)
    if isinstance(data, dict) and ("workLogs" in data or "reportDate" in data or "dailyReportId" in data):
        normalize_daily_report(snap, data, label)
    elif isinstance(data, list) and data and isinstance(data[0], dict) and ("rfiId" in data[0] or
                                                                            "ballInCourt" in data[0]):
        normalize_rfis(snap, data, label)
    elif isinstance(data, list) and data and isinstance(data[0], dict) and "reportDate" in data[0]:
        for rep in data:
            normalize_daily_report(snap, rep, label)
    elif isinstance(data, dict) and ("dailyReport" in data or "rfis" in data):
        if data.get("project"):
            p = data["project"]
            snap["project"] = {"name": p.get("projectName") or p.get("name") or "",
                               "id": p.get("projectId") or p.get("id"),
                               "address": ", ".join(x for x in (p.get("address1"), p.get("city"), p.get("state"))
                                                    if x)}
        if data.get("dailyReport"):
            normalize_daily_report(snap, data["dailyReport"], label)
        if data.get("rfis") is not None:
            normalize_rfis(snap, data["rfis"], label)
    else:
        raise ReportError(f"{label}: JSON isn't a snapshot or a JobPlanner daily report / RFI list.")


def load_previous(path, opts=None):
    """--previous: a saved snapshot, or an earlier export / JobPlanner file (normalized the same way)."""
    prev = empty_snapshot()
    load_file(prev, path, dict(opts or {}, rfi_only=True))
    if not prev["rfis"]:
        prev["warnings"].append(f"{os.path.basename(path)} has no RFIs, so no RFI changes are listed.")
    return prev


# --------------------------------------------------------------------------- computing


def pick_date(snap, wanted):
    """The report date: --date, the snapshot's date, or the latest date in the log."""
    if wanted:
        return wanted
    if snap.get("date"):
        return dt.date.fromisoformat(snap["date"])
    dates = sorted({x["date"] for k in ("work", "notes", "delays", "weather", "deliveries", "inspections")
                    for x in snap[k] if x.get("date")})
    if dates:
        return dt.date.fromisoformat(dates[-1])
    snap["warnings"].append("No dates found in the log, so the report is dated today. If that's wrong, rerun "
                            "with --date YYYY-MM-DD.")
    return dt.date.today()


def _on(items, day):
    d = day.isoformat()
    return [x for x in items if x.get("date") in (d, None)]


def compute(snap, day, previous=None, soon_days=3):
    """Everything the owner update says, computed. Returns a dict (also the --json output)."""
    work = [w for w in _on(snap["work"], day) if (w["workers"] or 0) > 0 or (w["hours"] or 0) > 0 or w["notes"]]
    by = {}
    for w in work:
        key = w["company"] or w["trade"] or "(no company given)"
        b = by.setdefault(key, {"company": key, "trades": set(), "workers": 0.0, "hours": 0.0,
                                "workers_known": False, "hours_known": False, "notes": [], "locations": set()})
        if w["trade"] and w["trade"] != key:
            b["trades"].add(w["trade"])
        if w["workers"] is not None:
            b["workers"] += w["workers"]
            b["workers_known"] = True
        if w["hours"] is not None:
            b["hours"] += w["hours"]
            b["hours_known"] = True
        if w["notes"] and w["notes"] not in b["notes"]:
            b["notes"].append(w["notes"])
        if w["location"]:
            b["locations"].add(w["location"])
    crews = []
    for b in sorted(by.values(), key=lambda x: (-x["workers"], x["company"].lower())):
        crews.append({"company": b["company"], "trades": sorted(b["trades"]),
                      "workers": b["workers"] if b["workers_known"] else None,
                      "hours": b["hours"] if b["hours_known"] else None,
                      "notes": b["notes"], "locations": sorted(b["locations"])})
    total_workers = sum(c["workers"] or 0 for c in crews)
    total_hours = sum(c["hours"] or 0 for c in crews)

    rfis = compute_rfis(snap["rfis"], day, soon_days)
    if previous:
        rfis["changes"] = rfi_changes(previous.get("rfis") or [], snap["rfis"])

    days_in_log = sorted({x["date"] for x in snap["work"] + snap["notes"] if x.get("date")})
    has_day = bool(work or _on(snap["notes"], day) or _on(snap["weather"], day) or _on(snap["delays"], day))
    warnings = list(snap["warnings"])
    if not has_day and (snap["work"] or snap["notes"]):
        near = [d for d in days_in_log if d <= day.isoformat()]
        last = near[-1] if near else (days_in_log[0] if days_in_log else None)
        warnings.append(f"Nothing in the daily log for {day.isoformat()}. Latest earlier entry: {last or 'none'}. "
                        "Pick the day with --date, or check the export's date range.")
    elif snap["work"] and not work:
        last = max((x["date"] for x in snap["work"] if x.get("date") and x["date"] <= day.isoformat()), default=None)
        warnings.append(f"No manpower rows for {day.isoformat()} (latest: {last or 'none'}), so headcount and "
                        "hours are missing from this update.")
    delay_words = re.compile(r"\b(delay(ed)?|sent home|shut ?down|stopped work|work stopped|rain(ed)? out|"
                             r"no work|stand ?by|standby|lost (time|day|hours)|cancel(l)?ed|postponed|pushed)\b", re.I)
    for n in _on(snap["notes"], day):
        if delay_words.search(n["text"]) and not any(n["text"] in d["text"] for d in _on(snap["delays"], day)):
            warnings.append(f"A note may describe a delay that isn't logged as one: \"{n['text'][:120]}\". "
                            "If it is, say so under Delays.")
    if snap.get("report_status") in ("not submitted", "missed"):
        warnings.append(f"JobPlanner says this day's report is {snap['report_status']}; the numbers may be "
                        "incomplete.")
    return {
        "project": snap["project"],
        "date": day.isoformat(),
        "weekday": day.strftime("%A"),
        "report_status": snap.get("report_status"),
        "crews": crews,
        "total_workers": total_workers if any(c["workers"] is not None for c in crews) else None,
        "total_hours": total_hours if any(c["hours"] is not None for c in crews) else None,
        "companies_on_site": len([c for c in crews if (c["workers"] or 0) > 0 or c["hours"]]),
        "weather": _on(snap["weather"], day),
        "delays": _on(snap["delays"], day),
        "deliveries": _on(snap["deliveries"], day),
        "inspections": _on(snap["inspections"], day),
        "notes": _on(snap["notes"], day),
        "rfis": rfis,
        "inputs": snap["inputs"],
        "warnings": warnings,
    }


def compute_rfis(items, day, soon_days=3):
    rows = []
    for r in items:
        created = dt.date.fromisoformat(r["created"]) if r.get("created") else None
        due = dt.date.fromisoformat(r["due"]) if r.get("due") else None
        closed = dt.date.fromisoformat(r["closed"]) if r.get("closed") else None
        status = r["status"]
        if status == "unknown":
            status = "open"
        # As of the report day: an RFI closed after that day was still open then.
        if status in ("closed", "void") and closed and closed > day:
            status = "open"
        if created and created > day:
            continue  # didn't exist yet on the report day
        x = dict(r)
        x["state"] = status
        end = closed if status in ("closed", "void") and closed else day
        x["days_open"] = (end - created).days if created else None
        x["days_overdue"] = (day - due).days if due and status == "open" and due < day else 0
        x["due_in"] = (due - day).days if due and status == "open" and due >= day else None
        rows.append(x)

    def key(x):
        return (_num_key(x.get("number")), x.get("subject") or "")

    open_ = sorted([x for x in rows if x["state"] == "open"], key=key)
    overdue = sorted([x for x in open_ if x["days_overdue"] > 0], key=lambda x: (-x["days_overdue"], key(x)))
    soon = sorted([x for x in open_ if x["due_in"] is not None and x["due_in"] <= soon_days],
                  key=lambda x: (x["due_in"], key(x)))
    answered = sorted([x for x in rows if x["state"] == "answered"], key=key)
    new_today = sorted([x for x in rows if x.get("created") == day.isoformat() and x["state"] != "draft"], key=key)
    closed_today = sorted([x for x in rows if x["state"] == "closed" and x.get("closed") == day.isoformat()], key=key)
    ball = {}
    for x in open_:
        ball.setdefault(x.get("ball_in_court") or "(not set)", []).append(x.get("number") or x.get("subject"))
    ages = [x["days_open"] for x in open_ if x["days_open"] is not None]
    return {
        "total": len(rows),
        "open": open_,
        "open_count": len(open_),
        "overdue": overdue,
        "due_soon": soon,
        "soon_days": soon_days,
        "answered": answered,
        "new_today": new_today,
        "closed_today": closed_today,
        "draft_count": len([x for x in rows if x["state"] == "draft"]),
        "closed_count": len([x for x in rows if x["state"] == "closed"]),
        "ball_in_court": dict(sorted(ball.items(), key=lambda kv: (-len(kv[1]), kv[0].lower()))),
        "avg_days_open": round(sum(ages) / len(ages), 1) if ages else None,
        "oldest_open": max(open_, key=lambda x: x["days_open"] or -1) if ages else None,
    }


def rfi_changes(prev, cur):
    def ident(x):
        return (x.get("number") or "").lower() or (x.get("subject") or "").lower()
    p = {ident(x): x for x in prev}
    c = {ident(x): x for x in cur}
    added = [c[k] for k in c if k not in p]
    newly_closed = [c[k] for k in c if k in p and c[k]["status"] == "closed" and p[k]["status"] != "closed"]
    moved = [{"number": c[k].get("number"), "subject": c[k].get("subject"),
              "from": p[k].get("ball_in_court"), "to": c[k].get("ball_in_court")}
             for k in c if k in p and (p[k].get("ball_in_court") or "") != (c[k].get("ball_in_court") or "")
             and c[k]["status"] not in ("closed", "void")]
    status = [{"number": c[k].get("number"), "subject": c[k].get("subject"), "from": p[k]["status"],
               "to": c[k]["status"]} for k in c if k in p and p[k]["status"] != c[k]["status"]]
    return {"added": added, "closed": newly_closed, "ball_moved": moved, "status_changed": status}


def _num_key(n):
    m = re.search(r"\d+", n or "")
    return (int(m.group(0)) if m else 10 ** 9, n or "")


# --------------------------------------------------------------------------- rendering


def _rfi_label(x):
    n = x.get("number") or ""
    s = x.get("subject") or ""
    tag = n if re.match(r"(?i)^rfi\b", n) else f"RFI {n}"
    return f"{tag}: {s}" if n and s else (tag if n else s)


def _md(s):
    return (s or "").replace("|", "\\|")


def render_markdown(f, include_sources=True, lookahead=None):
    p = f["project"]
    title = p.get("name") or "Project"
    day = dt.date.fromisoformat(f["date"])
    out = [f"# Daily update: {title}, {day.strftime('%A')} {day.strftime('%B')} {day.day}, {day.year}", ""]
    r = f["rfis"]
    bits = []
    if f["total_workers"] is not None:
        bits.append(f"{fmt_num(f['total_workers'])} workers on site from {f['companies_on_site']} "
                    f"crew{'' if f['companies_on_site'] == 1 else 's'}")
    if f["total_hours"] is not None:
        bits.append(f"{fmt_num(f['total_hours'])} labor hours")
    if f["weather"]:
        bits.append("weather: " + _weather_line(f["weather"][0]))
    bits.append(f"{len(f['delays'])} delay{'s' if len(f['delays']) != 1 else ''} logged" if f["delays"]
                else "no delays logged")
    failed = [i for i in f["inspections"] if inspection_failed(i)]
    if failed:
        bits.append(f"{len(failed)} failed inspection{'s' if len(failed) != 1 else ''}")
    if r["total"]:
        bits.append(f"{r['open_count']} open RFI{'s' if r['open_count'] != 1 else ''}"
                    + (f", {len(r['overdue'])} overdue" if r["overdue"] else ", none overdue"))
    out += ["**Today in one line:** " + "; ".join(bits) + ".", ""]

    if f["crews"]:
        out += ["## Work on site", "", "| Company | Trade | Workers | Hours | Work |", "|---|---|---:|---:|---|"]
        for c in f["crews"]:
            out.append(f"| {_md(c['company'])} | {_md(', '.join(c['trades']))} | {fmt_num(c['workers'])} | "
                       f"{fmt_num(c['hours'])} | {_md('; '.join(c['notes']))} |")
        if len(f["crews"]) > 1:
            out.append(f"| **Total** | | **{fmt_num(f['total_workers'])}** | **{fmt_num(f['total_hours'])}** | |")
        out.append("")
    if f["weather"]:
        out += ["## Weather", ""] + [f"- {_weather_line(w)}" for w in f["weather"]] + [""]
    out += ["## Delays and issues", ""]
    if f["delays"]:
        out += [f"- {_md(d['text'])}" + (f" ({_md(d['company'])})" if d.get("company") else "") for d in f["delays"]]
    else:
        out.append("- None logged.")
    out.append("")
    if f["inspections"]:
        out += ["## Inspections", ""]
        for i in f["inspections"]:
            out.append(f"- {_md(i['type'])}" + (f": {_md(i['result'])}" if i.get("result") else "")
                       + (f", by {_md(i['inspector'])}" if i.get("inspector") else ""))
        out.append("")
    if f["deliveries"]:
        out += ["## Deliveries", ""]
        for d in f["deliveries"]:
            out.append(f"- {_md(d['contents'])}" + (f" from {_md(d['from_company'])}" if d.get("from_company") else ""))
        out.append("")
    if f["notes"]:
        out += ["## Notes from the field", ""]
        for n in f["notes"]:
            cat = n.get("category") or ""
            if cat.lower() in ("note", "notes", "general", "general notes"):
                cat = ""
            out.append("- " + (f"**{_md(cat)}:** " if cat else "") + _md(n["text"]))
        out.append("")
    if r["total"]:
        out += render_rfi_section(r)
    out += ["## Look-ahead", "", f"- {lookahead}" if lookahead else "- [Add tomorrow's plan, or leave this out.]", ""]
    if f["warnings"]:
        out += ["## Check before sending", ""] + [f"- {w}" for w in f["warnings"]] + [""]
    if include_sources and f["inputs"]:
        out += ["<details><summary>Where these numbers came from</summary>", ""]
        for i in f["inputs"]:
            out.append(f"- {i['file']} ({i['kind']}, header row {i.get('header_row', '-')}, {i['rows_used']} rows): "
                       f"{i['columns']}")
        out += ["", "</details>", ""]
    return "\n".join(out).rstrip() + "\n"


def render_rfi_section(r, heading="## RFIs"):
    out = [heading, ""]
    line = f"{r['open_count']} open"
    if r["answered"]:
        line += f", {len(r['answered'])} answered and waiting to be closed"
    line += f", {r['closed_count']} closed"
    if r["avg_days_open"] is not None:
        line += f". Open RFIs average {fmt_num(r['avg_days_open'])} days old"
    out += [line + ".", ""]
    if r["overdue"]:
        out += ["**Overdue:**", "", "| RFI | Subject | Ball in court | Due | Days late | Days open |",
                "|---|---|---|---|---:|---:|"]
        for x in r["overdue"]:
            out.append(f"| {_md(x.get('number'))} | {_md(x.get('subject'))} | {_md(x.get('ball_in_court'))} | "
                       f"{x.get('due') or ''} | {x['days_overdue']} | {x['days_open'] if x['days_open'] is not None else ''} |")
        out.append("")
    if r["due_soon"]:
        out += [f"**Due in the next {r['soon_days']} days:**", ""]
        for x in r["due_soon"]:
            when = "today" if x["due_in"] == 0 else ("tomorrow" if x["due_in"] == 1 else f"in {x['due_in']} days")
            out.append(f"- {_md(_rfi_label(x))}, due {when} ({x['due']})"
                       + (f", ball in court: {_md(x['ball_in_court'])}" if x.get("ball_in_court") else ""))
        out.append("")
    if r["new_today"]:
        out += ["**Sent today:** " + "; ".join(_md(_rfi_label(x)) for x in r["new_today"]), ""]
    if r["closed_today"]:
        out += ["**Closed today:** " + "; ".join(_md(_rfi_label(x)) for x in r["closed_today"]), ""]
    if r["answered"]:
        out += ["**Answered, waiting to be closed:** " + "; ".join(_md(_rfi_label(x)) for x in r["answered"]), ""]
    ch = r.get("changes")
    if ch:
        parts = []
        if ch["added"]:
            parts.append("new: " + ", ".join(_md(_rfi_label(x)) for x in ch["added"]))
        if ch["closed"]:
            parts.append("closed: " + ", ".join(_md(_rfi_label(x)) for x in ch["closed"]))
        sent = [x for x in ch["status_changed"] if x["from"] == "draft" and x["to"] in ("open", "unknown")]
        if sent:
            parts.append("sent (was draft): " + ", ".join(_md(_rfi_label(x)) for x in sent))
        names = {"answered": "answered", "open": "open", "closed": "closed", "void": "void", "draft": "draft",
                 "unknown": "unknown"}
        for x in ch["status_changed"]:
            if x in sent or x["to"] == "closed":
                continue
            parts.append(f"{_md(_rfi_label(x))} went from {names.get(x['from'], x['from'])} to "
                         f"{names.get(x['to'], x['to'])}")
        for m in ch["ball_moved"]:
            parts.append(f"{_md(_rfi_label(m))} moved from {_md(m['from'] or '(none)')} to {_md(m['to'] or '(none)')}")
        out += ["**Since the last update:** " + ("; ".join(parts) if parts else "no RFI changes") + ".", ""]
    if r["ball_in_court"]:
        out += ["**Who has the open RFIs:** " + "; ".join(
            f"{_md(k)} {len(v)} ({', '.join(_md(str(n)) for n in v)})" for k, v in r["ball_in_court"].items()), ""]
    return out


def _weather_line(w):
    if "high_f" in w or "low_f" in w:
        bits = [w.get("condition") or ""]
        if w.get("low_f") is not None and w.get("high_f") is not None:
            bits.append(f"{fmt_num(w['low_f'])} to {fmt_num(w['high_f'])} °F")
        if w.get("precip_in"):
            bits.append(f"{w['precip_in']:.2f} in. precipitation")
        if w.get("wind_mph"):
            bits.append(f"wind up to {fmt_num(w['wind_mph'])} mph")
        if w.get("forecast"):
            bits.append("(still a forecast)")
        return ", ".join(b for b in bits if b)
    bits = [w.get("condition"), w.get("temperature"), w.get("precip"), w.get("wind")]
    return ", ".join(b for b in bits if b)


def to_jsonable(x):
    if isinstance(x, dict):
        return {k: to_jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set)):
        return [to_jsonable(v) for v in x]
    if isinstance(x, (dt.date, dt.datetime)):
        return x.isoformat()
    return x
