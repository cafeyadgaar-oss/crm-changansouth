"""Dashboard (KPI cards + Actual vs Target) and monthly targets."""
import calendar
from datetime import date

from flask import Blueprint, render_template, request, redirect, url_for, flash, g

from . import db
from .db import CLOSED_STAGES, STAGES
from .utils import login_required, roles_required, is_manager

bp = Blueprint("dash", __name__)


def prev_months(year, month, n=3):
    out = []
    for _ in range(n):
        out.append((year, month))
        month -= 1
        if month == 0:
            month, year = 12, year - 1
    return out


def pay_bucket(mode):
    m = (mode or "").lower()
    if "corp" in m:
        return "corp"
    if "gov" in m:
        return "gov"
    if "bank" in m or "financ" in m or "lease" in m:
        return "bank"
    return "ind"


@bp.route("/")
@login_required
def dashboard():
    t = date.today()
    year = request.args.get("year", t.year, type=int)
    month = request.args.get("month", t.month, type=int)
    agent = request.args.get("agent", "") if is_manager() else str(g.user["id"])
    ym = f"{year}-{month:02d}"

    lw, lp = ["1=1"], []
    bw, bp_ = ["1=1"], []
    if agent:
        lw.append("assigned_to=?"); lp.append(int(agent))
        bw.append("salesperson_id=?"); bp_.append(int(agent))
    L, B = " AND ".join(lw), " AND ".join(bw)
    closed = ",".join("?" * len(CLOSED_STAGES))
    today = t.isoformat()

    def one(sql, p):
        return db.query(sql, p, one=True)[0] or 0

    cards = {
        "open": one(f"SELECT COUNT(*) FROM leads WHERE {L} AND stage NOT IN ({closed})", lp + CLOSED_STAGES),
        "new": one(f"SELECT COUNT(*) FROM leads WHERE {L} AND substr(inquiry_date,1,7)=?", lp + [ym]),
        "due": one(f"SELECT COUNT(*) FROM leads WHERE {L} AND stage NOT IN ({closed}) AND next_followup<=?",
                   lp + CLOSED_STAGES + [today]),
        "hot": one(f"SELECT COUNT(*) FROM leads WHERE {L} AND stage NOT IN ({closed}) AND temperature='Hot'",
                   lp + CLOSED_STAGES),
        "pbo": one(f"SELECT COUNT(*) FROM bookings WHERE {B} AND substr(booking_date,1,7)=?", bp_ + [ym]),
        "released": one(f"SELECT COUNT(*) FROM bookings WHERE {B} AND substr(booking_date,1,7)=? "
                        "AND status='Released'", bp_ + [ym]),
        "unreleased": one(f"SELECT COUNT(*) FROM bookings WHERE {B} AND substr(booking_date,1,7)=? "
                          "AND status='Unreleased'", bp_ + [ym]),
        "cancelled": one(f"SELECT COUNT(*) FROM bookings WHERE {B} AND substr(booking_date,1,7)=? "
                         "AND status='Cancelled'", bp_ + [ym]),
        "invoices": one(f"SELECT COUNT(*) FROM bookings WHERE {B} AND substr(invoice_date,1,7)=?", bp_ + [ym]),
        "delivered": one(f"SELECT COUNT(*) FROM bookings WHERE {B} AND substr(delivery_date,1,7)=?", bp_ + [ym]),
        "matured": one(f"SELECT COUNT(*) FROM leads WHERE {L} AND substr(inquiry_date,1,7)=? AND stage='Matured'",
                       lp + [ym]),
    }

    # Actual vs Target table (like the OEM "NEW ORDER" grid) for this month and the two before it
    months = prev_months(year, month)
    vehicles = db.options("vehicle")
    grid = {v: {} for v in vehicles}
    for (y, m) in months:
        key = f"{y}-{m:02d}"
        for v in vehicles:
            grid[v][key] = {"act": 0, "tgt": 0, "ind": 0, "corp": 0, "bank": 0, "gov": 0}
        for r in db.query(f"SELECT vehicle, payment_mode FROM bookings WHERE {B} AND status<>'Cancelled' "
                          "AND substr(booking_date,1,7)=?", bp_ + [key]):
            row = grid.setdefault(r["vehicle"], {}).setdefault(
                key, {"act": 0, "tgt": 0, "ind": 0, "corp": 0, "bank": 0, "gov": 0})
            row["act"] += 1
            row[pay_bucket(r["payment_mode"])] += 1
        if not agent:
            for r in db.query("SELECT vehicle, target FROM targets WHERE year=? AND month=?", (y, m)):
                grid.setdefault(r["vehicle"], {}).setdefault(
                    key, {"act": 0, "tgt": 0, "ind": 0, "corp": 0, "bank": 0, "gov": 0})["tgt"] = r["target"]
    month_keys = [(f"{y}-{m:02d}", calendar.month_abbr[m]) for (y, m) in months]
    totals = {k: {"act": sum(grid[v].get(k, {}).get("act", 0) for v in grid),
                  "tgt": sum(grid[v].get(k, {}).get("tgt", 0) for v in grid)} for k, _ in month_keys}

    by_source = db.query(f"SELECT COALESCE(NULLIF(TRIM(CASE WHEN instr(sources, ',')>0 "
                         f"THEN substr(sources,1,instr(sources,',')-1) ELSE sources END),''),'Unknown') AS src, "
                         f"COUNT(*) AS n FROM leads WHERE {L} AND substr(inquiry_date,1,7)=? "
                         f"GROUP BY src ORDER BY n DESC LIMIT 10", lp + [ym])
    by_stage = {r["stage"]: r["n"] for r in db.query(
        f"SELECT stage, COUNT(*) n FROM leads WHERE {L} AND substr(inquiry_date,1,7)=? GROUP BY stage", lp + [ym])}
    by_vehicle = db.query(f"SELECT COALESCE(vehicle,'Not set') v, COUNT(*) n FROM leads WHERE {L} "
                          f"AND substr(inquiry_date,1,7)=? GROUP BY v ORDER BY n DESC LIMIT 10", lp + [ym])

    users = db.query("SELECT id, full_name FROM users WHERE active=1 ORDER BY full_name") if is_manager() else []
    return render_template("dashboard.html", cards=cards, grid=grid, month_keys=month_keys, totals=totals,
                           by_source=by_source, by_stage=by_stage, stages=STAGES, by_vehicle=by_vehicle,
                           year=year, month=month, ym=ym, agent=agent, users=users,
                           month_names=list(calendar.month_name)[1:], today=today,
                           month_first=f"{ym}-01",
                           month_last=f"{ym}-{calendar.monthrange(year, month)[1]:02d}")


@bp.route("/targets", methods=["GET", "POST"])
@roles_required("admin", "manager")
def targets():
    t = date.today()
    year = request.values.get("year", t.year, type=int)
    month = request.values.get("month", t.month, type=int)
    vehicles = db.options("vehicle")
    if request.method == "POST":
        for v in vehicles:
            raw = (request.form.get(f"t_{v}") or "0").strip()
            n = int(raw) if raw.isdigit() else 0
            db.execute("INSERT INTO targets (year, month, vehicle, target) VALUES (?,?,?,?) "
                       "ON CONFLICT(year, month, vehicle) DO UPDATE SET target=excluded.target",
                       (year, month, v, n))
        db.log(g.user["id"], "targets", None, "save", f"{year}-{month:02d}")
        flash(f"Targets saved for {calendar.month_name[month]} {year}.", "success")
        return redirect(url_for("dash.targets", year=year, month=month))
    cur = {r["vehicle"]: r["target"] for r in db.query("SELECT vehicle, target FROM targets WHERE year=? AND month=?",
                                                        (year, month))}
    return render_template("targets.html", vehicles=vehicles, cur=cur, year=year, month=month,
                           month_names=list(calendar.month_name)[1:])
