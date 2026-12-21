"""JobPlanner API (developers.jobplanner.com, v2) client and normalizers. Standard library only.

The API key is typed at a hidden prompt (or read from the JOBPLANNER_API_KEY environment variable) for one run.
It is never written to disk, printed, put in a URL, or sent on a redirect. Only GET requests are made. One side
effect comes from JobPlanner itself: reading a day that has no daily report yet makes JobPlanner create an empty,
unsubmitted report for that day (its API does this on every read of a day). Nothing else is created or changed.
"""
import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

from dailykit import ReportError, clean, parse_date

BASE_URL = "https://api-v2.jobplanner.com"
USER_AGENT = "construction-daily-report/1.0 (+https://lorchlabs.com)"

RFI_STATUS = {0: "draft", 1: "open", 2: "closed", 3: "answered"}
REPORT_STATUS = {0: "not submitted", 1: "submitted", 2: "day off", 3: "missed"}
INSPECTION_RESULT = {0: "rejected", 1: "approved"}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect: the ApiKey header would go along to the new host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _local_day(value):
    """For timestamps (createdOn, closedOn): UTC '2026-12-19T02:30:00Z' is Dec 18 in the US, so use the local day.
    Not for reportDate or dueDate: those are plain days stored as midnight UTC, and converting them would move
    them back a day in every US time zone."""
    s = str(value or "").strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", s) and re.search(r"(Z|[+-]\d{2}:?\d{2})$", s):
        try:
            t = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
            return t.astimezone().date()
        except ValueError:
            pass
    return parse_date(value)


def get_credentials(prompt=True):
    """Return headers for one run. Key from env, or a hidden prompt when interactive."""
    token = os.environ.get("JOBPLANNER_TOKEN", "").strip()
    if token:
        return {"Authorization": "Bearer " + token}
    key = os.environ.get("JOBPLANNER_API_KEY", "").strip()
    if not key and prompt and sys.stdin.isatty():
        import getpass
        key = getpass.getpass("JobPlanner API key (hidden, not saved): ").strip()
    if not key:
        raise ReportError("No JobPlanner API key. Run fetch_jobplanner.py yourself in a terminal: it asks for "
                          "the key at a hidden prompt and saves only the report data. Or, before starting, run "
                          "`read -rs JOBPLANNER_API_KEY && export JOBPLANNER_API_KEY` so the key isn't typed on a "
                          "command line or kept in shell history. Keys come from support@jobplanner.com. "
                          "Or use an exported CSV/Excel file instead.")
    return {"ApiKey": key}


def api_get(path, headers, params=None, base=BASE_URL, opener=None):
    url = base.rstrip("/") + path
    if params:
        url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    req = urllib.request.Request(url, headers=dict(headers, **{"Accept": "application/json",
                                                               "User-Agent": USER_AGENT}))
    try:
        with (opener or _OPENER.open)(req, timeout=60) as resp:
            body = resp.read()
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read(300).decode("utf-8", "replace").strip()
        except Exception:
            pass
        if 300 <= e.code < 400:
            raise ReportError(f"JobPlanner redirected {path} to {e.headers.get('Location') or 'another address'}. "
                              "Not following it, so the API key isn't sent anywhere else. Check --base-url.")
        if e.code == 401:
            raise ReportError("JobPlanner said 401: the API key isn't valid (or the token expired).")
        if e.code == 403:
            raise ReportError(f"JobPlanner said 403 for {path}: the key's user can't see this. Ask a JobPlanner admin "
                              "for view permission on the project's daily reports and RFIs.")
        if e.code == 404:
            raise ReportError(f"JobPlanner said 404 for {path}: check the project id (run with --list-projects).")
        if e.code == 429:
            raise ReportError("JobPlanner rate limit hit (429). Wait a minute and try again.")
        raise ReportError(f"JobPlanner error {e.code} for {path}: {detail[:200]}")
    except urllib.error.URLError as e:
        raise ReportError(f"Couldn't reach JobPlanner ({e.reason}). Check the network, or use an export file.")
    try:
        return json.loads(body.decode("utf-8")) if body else None
    except ValueError:
        raise ReportError(f"JobPlanner sent something that isn't JSON for {path}.")


def list_projects(headers, **kw):
    data = api_get("/projects", headers, {"isSimple": "true"}, **kw) or []
    out = []
    for p in data:
        out.append({"id": p.get("projectId") or p.get("id"), "name": p.get("projectName") or "",
                    "city": p.get("city") or "", "state": p.get("state") or "", "status": p.get("status") or ""})
    return out


def find_project(projects, wanted):
    """Match --project by id or by (part of) the name. Raises with choices when unclear."""
    w = str(wanted).strip()
    if w.isdigit():
        for p in projects:
            if str(p["id"]) == w:
                return p
    hits = [p for p in projects if w.lower() == p["name"].lower()] or \
           [p for p in projects if w.lower() in p["name"].lower()]
    if len(hits) == 1:
        return hits[0]
    names = "; ".join(f"{p['id']}: {p['name']}" for p in (hits or projects)[:15])
    raise ReportError(("Several projects match" if hits else "No project matches") + f" '{w}'. Pick an id: {names}")


def fetch(project_id, day, headers, include_rfis=True, **kw):
    """Fetch one day's report and the project's RFIs. Returns the raw bundle (no credentials in it)."""
    bundle = {"fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
              "source": "JobPlanner API v2", "project": None, "dailyReport": None, "rfis": None}
    try:
        bundle["project"] = api_get(f"/projects/{int(project_id)}", headers, **kw)
    except ReportError:
        bundle["project"] = {"projectId": project_id}
    # GET /projects/{id}/dailyreports/{MM-dd-yyyy} returns every section. JobPlanner creates an empty, unsubmitted
    # report when the day has none; every read path in its API does this (the list endpoint too).
    bundle["dailyReport"] = api_get(f"/projects/{int(project_id)}/dailyreports/{day.strftime('%m-%d-%Y')}",
                                    headers, **kw)
    if include_rfis:
        bundle["rfis"] = api_get(f"/projects/{int(project_id)}/rfi", headers, **kw) or []
    return bundle


def _who(c):
    if not c:
        return ""
    if isinstance(c, list):
        return ", ".join(x for x in (_who(i) for i in c) if x)
    name = clean(c.get("contactName"))
    company = clean(c.get("companyName"))
    if name and company and company.lower() != name.lower():
        return f"{name} ({company})"
    return name or company


def report_is_blank(rep):
    """An unsubmitted report with nothing in it (JobPlanner may have just created it by being read)."""
    return bool(rep) and rep.get("status") in (0, None) and not any(
        rep.get(k) for k in ("workLogs", "notes", "communicationLogs", "deliveries", "inspectionLogs", "wasDelayed"))


def normalize_daily_report(snap, rep, label="JobPlanner"):
    day = parse_date(rep.get("reportDate"))  # a plain day at midnight UTC
    ds = day.isoformat() if day else None
    if ds and not snap.get("date"):
        snap["date"] = ds
    st = rep.get("status")
    if st in REPORT_STATUS:
        snap["report_status"] = REPORT_STATUS[st]
    snap["source"] = "jobplanner"
    n = 0
    for w in rep.get("workLogs") or []:
        groups = [clean(g.get("groupName")) for g in (w.get("groups") or []) if g and g.get("groupName")]
        who = w.get("workBy") or {}
        company = clean(who.get("companyName")) or clean(w.get("name")) or clean(who.get("contactName"))
        qty = w.get("quantity")
        people = float(qty) if isinstance(qty, (int, float)) and qty >= 0 else 1.0  # missing = one person
        hrs = w.get("hours")
        ot = w.get("overtimeHours") or 0
        hours = None
        if isinstance(hrs, (int, float)):
            hours = (hrs + (ot if isinstance(ot, (int, float)) else 0)) / 100.0 * people  # hundredths, per person
        snap["work"].append({"date": ds, "company": company, "trade": ", ".join(groups), "workers": people,
                             "hours": hours, "notes": clean(w.get("description")),
                             "location": str(w.get("locationId") or "") if w.get("locationId") else "",
                             "progress": w.get("progress"), "from": label})
        n += 1
    for note in rep.get("notes") or []:
        if clean(note.get("noteText")):
            snap["notes"].append({"date": ds, "category": "", "text": clean(note.get("noteText")), "from": label})
            n += 1
    kinds = {0: "Call", 1: "Text", 2: "Email", 3: "In person", 4: "Conference"}
    for c in rep.get("communicationLogs") or []:
        text = clean(c.get("description"))
        who = _who(c.get("contact")) or clean(c.get("name"))
        if text or who:
            extra = " (needs follow-up)" if c.get("requiresFollowup") else ""
            snap["notes"].append({"date": ds, "category": kinds.get(c.get("type"), "Communication"),
                                  "text": (f"{who}: " if who else "") + text + extra, "from": label})
    for s in rep.get("surveyItems") or []:
        if clean(s.get("answer")) and clean(s.get("question")):
            snap["notes"].append({"date": ds, "category": "Checklist",
                                  "text": f"{clean(s['question'])} {clean(s['answer'])}"
                                          + (f" ({clean(s.get('answerNote'))})" if clean(s.get("answerNote")) else ""),
                                  "from": label})
    if rep.get("wasDelayed"):
        snap["delays"].append({"date": ds, "text": clean(rep.get("delayNotes")) or "Day marked delayed, no reason given",
                               "company": "", "from": label})
    w = rep.get("weather")
    if w:
        snap["weather"].append({"date": ds, "condition": clean(w.get("condition")),
                                "low_f": w.get("minTemperature"), "high_f": w.get("maxTemperature"),
                                "precip_in": w.get("totalPrecipitationInches"), "wind_mph": w.get("maxWindSpeed"),
                                "forecast": bool(w.get("isForecast")), "from": label})
    for d in rep.get("deliveries") or []:
        snap["deliveries"].append({"date": ds, "from_company": _who(d.get("deliveryFrom")) or
                                   clean(d.get("deliveryFromName")), "contents": clean(d.get("contents")),
                                   "notes": clean(d.get("notes")), "from": label})
    for i in rep.get("inspectionLogs") or []:
        snap["inspections"].append({"date": ds, "type": clean(i.get("type")) or "Inspection",
                                    "inspector": _who(i.get("contact")) or clean(i.get("name")),
                                    "result": INSPECTION_RESULT.get(i.get("status"), ""),
                                    "notes": clean(i.get("description")), "from": label})
    if report_is_blank(rep):
        snap["warnings"].append(f"The JobPlanner report for {ds or 'this day'} is empty and not submitted yet. If "
                                "the day had no report before, JobPlanner created this blank one when it was read.")
    snap["inputs"].append({"file": label, "kind": "JobPlanner daily report", "header_row": "-",
                           "columns": f"report {rep.get('id') or rep.get('dailyReportId')}, status "
                                      f"{REPORT_STATUS.get(st, st)}", "rows_used": n})


def normalize_rfis(snap, items, label="JobPlanner"):
    for r in items or []:
        st = r.get("status")
        closed = _local_day(r.get("closedOn"))
        ball = _who(r.get("ballInCourt"))
        if not ball and st == 1:
            ball = _who(r.get("assigneeList"))
        snap["rfis"].append({
            "number": clean(r.get("number")) or str(r.get("id") or r.get("rfiId") or ""),
            "subject": clean(r.get("title")) or clean(r.get("question"))[:80],
            "status_raw": {0: "Draft", 1: "Open", 2: "Closed", 3: "Responded"}.get(st, str(st)),
            "status": RFI_STATUS.get(st, "unknown"),
            "ball_in_court": ball,
            "due": _iso(parse_date(r.get("dueDate"))),
            "created": _iso(_local_day(r.get("createdOn"))),
            "closed": _iso(closed),
            "manager": _who(r.get("manager")),
            "cost_impact": "", "schedule_impact": "",
            "responses": len(r.get("responses") or []),
            "from": label,
        })
    snap["inputs"].append({"file": label, "kind": "JobPlanner RFIs", "header_row": "-",
                           "columns": "number, title, status, ballInCourt, dueDate, createdOn, closedOn",
                           "rows_used": len(items or [])})


def _iso(d):
    return d.isoformat() if d else None


def scrub(obj):
    """Drop signature images and attachment URLs (which can carry access tokens) before saving."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            lk = k.lower()
            if lk in ("signature", "attachments", "url", "downloadurl", "thumbnailurl", "access_token", "apikey"):
                continue
            out[k] = scrub(v)
        return out
    if isinstance(obj, list):
        return [scrub(v) for v in obj]
    if isinstance(obj, str) and re.search(r"access_token=|ApiKey", obj):
        return "[removed]"
    return obj
