"""Provisional Booking Orders (PBO), invoices and deliveries."""
from datetime import date

from flask import Blueprint, render_template, request, redirect, url_for, flash, g, abort

from . import db
from .db import BOOKING_STATUSES
from .utils import login_required, normalize_phone, parse_date, is_manager

bp = Blueprint("bookings", __name__)

FIELDS = ["customer_name", "phone", "cnic", "booking_date", "vehicle", "variant", "color", "payment_mode",
          "bank_name", "price", "amount_received", "status", "released_date", "invoice_no", "invoice_date",
          "chassis_no", "engine_no", "delivery_date", "remarks", "salesperson_id"]
DATE_FIELDS = ("booking_date", "released_date", "invoice_date", "delivery_date")


def get_booking(bid):
    b = db.query("SELECT b.*, u.full_name AS salesperson, l.lead_no FROM bookings b "
                 "LEFT JOIN users u ON u.id=b.salesperson_id LEFT JOIN leads l ON l.id=b.lead_id WHERE b.id=?",
                 (bid,), one=True)
    if b is None:
        abort(404)
    if not is_manager() and b["salesperson_id"] != g.user["id"]:
        abort(403)
    return b


def ctx():
    return dict(vehicles=db.options("vehicle"), colors=db.options("color"), banks=db.options("bank"),
                pay_types=db.options("booking_payment"), statuses=BOOKING_STATUSES,
                users=db.query("SELECT id, full_name FROM users WHERE active=1 ORDER BY full_name"))


def read(f):
    d = {k: (f.get(k) or "").strip() or None for k in FIELDS}
    for k in DATE_FIELDS:
        d[k] = parse_date(d[k])
    for k in ("price", "amount_received"):
        try:
            d[k] = float(d[k].replace(",", "")) if d[k] else None
        except ValueError:
            d[k] = None
    d["phone"] = normalize_phone(d["phone"]) or None
    d["customer_name"] = (d["customer_name"] or "").upper() or None
    d["status"] = d["status"] or "Unreleased"
    d["delivered"] = 1 if d["delivery_date"] else 0
    if d["status"] == "Released" and not d["released_date"]:
        d["released_date"] = date.today().isoformat()
    if not is_manager():
        d["salesperson_id"] = g.user["id"]
    elif d["salesperson_id"]:
        d["salesperson_id"] = int(d["salesperson_id"])
    return d


def errors(d):
    e = []
    if not d["customer_name"]:
        e.append("Customer name is required.")
    if not d["booking_date"]:
        e.append("Booking date is required.")
    if not d["vehicle"]:
        e.append("Vehicle is required.")
    if d["delivery_date"] and d["status"] != "Released":
        e.append("Only a Released PBO can be delivered.")
    if d["status"] == "Cancelled" and d["delivery_date"]:
        e.append("A cancelled PBO can't have a delivery date.")
    return e


@bp.route("/bookings")
@login_required
def list_bookings():
    a = request.args
    w, p = ["1=1"], []
    if not is_manager():
        w.append("b.salesperson_id=?"); p.append(g.user["id"])
    if a.get("status"):
        w.append("b.status=?"); p.append(a["status"])
    if a.get("vehicle"):
        w.append("b.vehicle=?"); p.append(a["vehicle"])
    if a.get("month"):
        w.append("substr(b.booking_date,1,7)=?"); p.append(a["month"])
    if a.get("q"):
        w.append("(b.customer_name LIKE ? OR b.pbo_no LIKE ? OR b.invoice_no LIKE ? OR b.phone LIKE ?)")
        p += [f"%{a['q']}%"] * 4
    if a.get("view") == "invoiced":
        w.append("b.invoice_no IS NOT NULL")
    rows = db.query("SELECT b.*, u.full_name AS salesperson FROM bookings b LEFT JOIN users u "
                    f"ON u.id=b.salesperson_id WHERE {' AND '.join(w)} ORDER BY b.booking_date DESC, b.id DESC "
                    "LIMIT 500", p)
    return render_template("bookings/list.html", rows=rows, args=a, **ctx())


@bp.route("/bookings/new", methods=["GET", "POST"])
@login_required
def new_booking():
    lead = None
    lead_id = request.values.get("lead_id", type=int)
    if lead_id:
        lead = db.query("SELECT * FROM leads WHERE id=?", (lead_id,), one=True)
        if lead is None or (not is_manager() and lead["assigned_to"] != g.user["id"]):
            abort(403)
    if request.method == "POST":
        d = read(request.form)
        e = errors(d)
        if not e:
            d["lead_id"], d["created_by"] = lead_id, g.user["id"]
            cols = list(d)
            bid = db.execute(f"INSERT INTO bookings ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                             [d[c] for c in cols])
            db.execute("UPDATE bookings SET pbo_no=? WHERE id=?", (f"PBO-{d['booking_date'][:4]}-{bid:04d}", bid))
            if lead_id:
                db.execute("UPDATE leads SET stage='Matured', next_followup=NULL, updated_at=datetime('now') "
                           "WHERE id=?", (lead_id,))
                db.execute("INSERT INTO followups (lead_id, fu_date, channel, note, user_id) VALUES (?,?,?,?,?)",
                           (lead_id, d["booking_date"], "Showroom Visit", f"PBO booked for {d['vehicle']}",
                            g.user["id"]))
            db.log(g.user["id"], "booking", bid, "create")
            flash("PBO saved.", "success")
            return redirect(url_for("bookings.edit_booking", bid=bid))
        for x in e:
            flash(x, "danger")
        return render_template("bookings/form.html", b=d, lead=lead, editing=False, **ctx())
    b = {k: None for k in FIELDS}
    b.update(booking_date=date.today().isoformat(), status="Unreleased", salesperson_id=g.user["id"])
    if lead:
        b.update(customer_name=lead["customer_name"], phone=lead["phone1"], vehicle=lead["vehicle"],
                 salesperson_id=lead["assigned_to"] or g.user["id"])
    return render_template("bookings/form.html", b=b, lead=lead, editing=False, **ctx())


@bp.route("/bookings/<int:bid>", methods=["GET", "POST"])
@login_required
def edit_booking(bid):
    b = get_booking(bid)
    if request.method == "POST":
        d = read(request.form)
        if not is_manager():
            d["salesperson_id"] = b["salesperson_id"]
        e = errors(d)
        if not e:
            sets = ", ".join(f"{c}=?" for c in d)
            db.execute(f"UPDATE bookings SET {sets}, updated_at=datetime('now') WHERE id=?",
                       [d[c] for c in d] + [bid])
            if d["status"] != b["status"]:
                db.log(g.user["id"], "booking", bid, "status", f"{b['status']} -> {d['status']}")
            flash("PBO updated.", "success")
            return redirect(url_for("bookings.edit_booking", bid=bid))
        for x in e:
            flash(x, "danger")
        d.update(id=bid, pbo_no=b["pbo_no"], lead_id=b["lead_id"], lead_no=b["lead_no"])
        return render_template("bookings/form.html", b=d, lead=None, editing=True, **ctx())
    return render_template("bookings/form.html", b=dict(b), lead=None, editing=True, **ctx())


@bp.route("/deliveries")
@login_required
def deliveries():
    own = "" if is_manager() else " AND b.salesperson_id=?"
    p = [] if is_manager() else [g.user["id"]]
    base = "SELECT b.*, u.full_name AS salesperson FROM bookings b LEFT JOIN users u ON u.id=b.salesperson_id "
    pending = db.query(base + "WHERE b.status='Released' AND b.delivered=0" + own + " ORDER BY b.released_date", p)
    unreleased = db.query(base + "WHERE b.status='Unreleased'" + own + " ORDER BY b.booking_date", p)
    month = request.args.get("month") or date.today().strftime("%Y-%m")
    done = db.query(base + "WHERE b.delivered=1 AND substr(b.delivery_date,1,7)=?" + own +
                    " ORDER BY b.delivery_date DESC", [month] + p)
    return render_template("bookings/deliveries.html", pending=pending, unreleased=unreleased, done=done,
                           month=month)
