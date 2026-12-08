"""Management reports with Excel export."""
import calendar
import io
from collections import defaultdict, OrderedDict
from datetime import date

from flask import Blueprint, render_template, request, send_file, g

from . import db
from .utils import login_required, is_manager

bp = Blueprint("reports", __name__)


def period(args):
    t = date.today()
    start = args.get("from") or t.replace(day=1).isoformat()
    end = args.get("to") or t.isoformat()
    return start, end


def scope():
    if is_manager():
        return "", []
    return " AND l.assigned_to=?", [g.user["id"]]


def pct(a, b):
    return round(100 * a / b, 1) if b else 0


def build(args):
    start, end = period(args)
    sc, sp = scope()
    leads = db.query("SELECT l.id, l.sources, l.vehicle, l.stage, l.temperature, l.lost_reason, l.assigned_to, "
                     "l.inquiry_date, COALESCE(u.full_name,'Unassigned') AS agent FROM leads l "
                     "LEFT JOIN users u ON u.id=l.assigned_to WHERE l.inquiry_date BETWEEN ? AND ?" + sc,
                     [start, end] + sp)
    t = date.today().isoformat()

    def blank():
        return {"leads": 0, "open": 0, "matured": 0, "lost": 0, "hot": 0}

    src, veh, ag = defaultdict(blank), defaultdict(blank), defaultdict(blank)
    lost = defaultdict(int)
    for r in leads:
        stage = r["stage"]
        sources = [s.strip() for s in (r["sources"] or "Unknown").split(",") if s.strip()] or ["Unknown"]
        for bucket in [src[s] for s in sources] + [veh[r["vehicle"] or "Not set"], ag[r["agent"]]]:
            bucket["leads"] += 1
            bucket["matured"] += stage == "Matured"
            bucket["lost"] += stage in ("Lost", "Not Interested")
            bucket["open"] += stage not in ("Matured", "Lost", "Not Interested")
            bucket["hot"] += r["temperature"] == "Hot"
        if stage in ("Lost", "Not Interested"):
            lost[r["lost_reason"] or "Not given"] += 1

    # extra salesperson columns: follow-ups logged, overdue now, PBOs, deliveries
    uw = "" if is_manager() else " AND u.id=?"
    up = [] if is_manager() else [g.user["id"]]
    for r in db.query("SELECT u.full_name AS agent, COUNT(f.id) n FROM followups f JOIN users u ON u.id=f.user_id "
                      "WHERE f.fu_date BETWEEN ? AND ?" + uw + " GROUP BY u.id", [start, end] + up):
        ag[r["agent"]]["followups"] = r["n"]
    for r in db.query("SELECT COALESCE(u.full_name,'Unassigned') agent, COUNT(*) n FROM leads l LEFT JOIN users u "
                      "ON u.id=l.assigned_to WHERE l.stage NOT IN ('Matured','Lost','Not Interested') "
                      "AND l.next_followup < ?" + sc + " GROUP BY agent", [t] + sp):
        ag[r["agent"]]["overdue"] = r["n"]
    for r in db.query("SELECT COALESCE(u.full_name,'Unassigned') agent, "
                      "SUM(b.booking_date BETWEEN ? AND ? AND b.status<>'Cancelled') pbo, "
                      "SUM(b.delivery_date BETWEEN ? AND ?) deliv FROM bookings b LEFT JOIN users u "
                      "ON u.id=b.salesperson_id WHERE 1=1" + uw.replace("u.id", "b.salesperson_id") +
                      " GROUP BY agent", [start, end, start, end] + up):
        ag[r["agent"]]["pbo"] = r["pbo"] or 0
        ag[r["agent"]]["deliv"] = r["deliv"] or 0

    def table(d):
        rows = []
        for k, v in sorted(d.items(), key=lambda kv: -kv[1]["leads"]):
            v = dict(v, name=k, conv=pct(v["matured"], v["leads"]))
            rows.append(v)
        return rows

    # monthly source matrix for the year of the start date (like the BREAKUP sheet)
    year = int(start[:4])
    matrix = OrderedDict()
    for r in db.query("SELECT l.sources, substr(l.inquiry_date,6,2) m FROM leads l "
                      "WHERE substr(l.inquiry_date,1,4)=?" + sc, [str(year)] + sp):
        for s in [x.strip() for x in (r["sources"] or "Unknown").split(",") if x.strip()] or ["Unknown"]:
            matrix.setdefault(s, [0] * 12)[int(r["m"]) - 1] += 1
    matrix = OrderedDict(sorted(matrix.items(), key=lambda kv: -sum(kv[1])))

    return {"start": start, "end": end, "total": len(leads), "sources": table(src), "vehicles": table(veh),
            "agents": table(ag), "lost": sorted(lost.items(), key=lambda kv: -kv[1]), "matrix": matrix,
            "year": year, "months": list(calendar.month_abbr)[1:]}


@bp.route("/reports")
@login_required
def reports():
    return render_template("reports.html", r=build(request.args), tab=request.args.get("tab", "source"))


@bp.route("/reports/export")
@login_required
def export():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    r = build(request.args)
    wb = Workbook()
    wb.remove(wb.active)

    def sheet(title, head, rows):
        ws = wb.create_sheet(title)
        ws.append([f"{title}  ({r['start']} to {r['end']})"])
        ws.append(head)
        for c in ws[2]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="0B3D91")
        for row in rows:
            ws.append(row)
        for col in ws.columns:
            ws.column_dimensions[col[1].column_letter].width = 18
        ws.column_dimensions["A"].width = 30

    std = ["Leads", "Open", "Hot", "Matured", "Lost", "Conversion %"]
    for title, key in (("By Source", "sources"), ("By Vehicle", "vehicles")):
        sheet(title, ["Name"] + std,
              [[x["name"], x["leads"], x["open"], x["hot"], x["matured"], x["lost"], x["conv"]] for x in r[key]])
    sheet("By Salesperson", ["Name"] + std + ["Follow-ups logged", "Overdue now", "PBOs", "Deliveries"],
          [[x["name"], x["leads"], x["open"], x["hot"], x["matured"], x["lost"], x["conv"], x.get("followups", 0),
            x.get("overdue", 0), x.get("pbo", 0), x.get("deliv", 0)] for x in r["agents"]])
    sheet("Lost Reasons", ["Reason", "Leads"], [list(x) for x in r["lost"]])
    sheet(f"Sources by Month {r['year']}", ["Source"] + r["months"] + ["Total"],
          [[k] + v + [sum(v)] for k, v in r["matrix"].items()])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name=f"crm-report-{r['start']}-to-{r['end']}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
