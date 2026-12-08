"""Leads, follow-ups and the follow-up queue."""
import io
from datetime import date

from flask import Blueprint, render_template, request, redirect, url_for, flash, g, abort, jsonify, send_file

from . import db
from .db import STAGES, CLOSED_STAGES, TEMPERATURES, FU_CHANNELS
from .utils import (login_required, roles_required, normalize_phone, valid_phone, parse_date, plus_days,
                    is_manager, fmt_date)

bp = Blueprint("leads", __name__)
PAGE_SIZE = 50

LEAD_FIELDS = ["inquiry_date", "customer_type", "customer_name", "phone1", "phone2", "email", "city",
               "nature_of_work", "profession", "dob", "existing_vehicle", "competitor_vehicle", "vehicle",
               "sources", "campaign", "payment_mode", "purchase_plan", "temperature", "stage", "status_remarks",
               "remarks", "lost_reason", "assigned_to", "next_followup", "test_drive", "test_drive_date",
               "dms_inquiry_no"]


def agents():
    return db.query("SELECT id, full_name, role FROM users WHERE active=1 ORDER BY full_name")


def form_options():
    return {c: db.options(c) for c in ("vehicle", "source", "city", "customer_type", "payment_mode",
                                        "profession", "nature_of_work", "campaign", "lost_reason")}


def get_lead(lead_id):
    lead = db.query("SELECT l.*, u.full_name AS agent FROM leads l LEFT JOIN users u ON u.id=l.assigned_to "
                    "WHERE l.id=?", (lead_id,), one=True)
    if lead is None:
        abort(404)
    if not is_manager() and lead["assigned_to"] != g.user["id"]:
        abort(403)
    return lead


def lead_filters(args, alias="l"):
    """Build WHERE clauses from query-string filters. Agents only ever see their own leads."""
    w, p = ["1=1"], []
    a = alias + "."
    if not is_manager():
        w.append(a + "assigned_to=?"); p.append(g.user["id"])
    elif args.get("agent"):
        if args["agent"] == "none":
            w.append(a + "assigned_to IS NULL")
        else:
            w.append(a + "assigned_to=?"); p.append(args["agent"])
    q = (args.get("q") or "").strip()
    if q:
        ph = normalize_phone(q) if any(ch.isdigit() for ch in q) else None
        cond = [a + "customer_name LIKE ?", a + "lead_no LIKE ?", a + "dms_inquiry_no LIKE ?"]
        p += [f"%{q}%"] * 3
        if ph and len(ph) >= 5:
            cond += [a + "phone1 LIKE ?", a + "phone2 LIKE ?"]; p += [f"%{ph[1:]}%"] * 2
        w.append("(" + " OR ".join(cond) + ")")
    for key in ("stage", "temperature", "vehicle", "city"):
        if args.get(key):
            w.append(f"{a}{key}=?"); p.append(args[key])
    if args.get("open") == "1":
        w.append(f"{a}stage NOT IN ({','.join('?' * len(CLOSED_STAGES))})"); p += CLOSED_STAGES
    if args.get("source"):
        w.append(a + "sources LIKE ?"); p.append(f"%{args['source']}%")
    if args.get("from"):
        w.append(a + "inquiry_date>=?"); p.append(args["from"])
    if args.get("to"):
        w.append(a + "inquiry_date<=?"); p.append(args["to"])
    fu = args.get("fu")
    t = date.today().isoformat()
    if fu in ("overdue", "today", "upcoming"):
        w.append(f"{a}stage NOT IN ({','.join('?' * len(CLOSED_STAGES))})"); p += CLOSED_STAGES
        op = {"overdue": "<", "today": "=", "upcoming": ">"}[fu]
        w.append(f"{a}next_followup {op} ?"); p.append(t)
    return " AND ".join(w), p


def read_form(f):
    data = {k: (f.get(k) or "").strip() or None for k in LEAD_FIELDS}
    data["sources"] = ", ".join(f.getlist("sources")) or None
    data["phone1"] = normalize_phone(data["phone1"]) or None
    data["phone2"] = normalize_phone(data["phone2"]) or None
    for k in ("inquiry_date", "dob", "next_followup", "test_drive_date"):
        data[k] = parse_date(data[k])
    data["test_drive"] = 1 if f.get("test_drive") else 0
    data["inquiry_date"] = data["inquiry_date"] or date.today().isoformat()
    data["stage"] = data["stage"] or "Open"
    if data["customer_name"]:
        data["customer_name"] = data["customer_name"].upper()
    if not is_manager():
        data["assigned_to"] = g.user["id"]
    elif data["assigned_to"]:
        data["assigned_to"] = int(data["assigned_to"])
    return data


def validate(d):
    errs = []
    for k, label in (("customer_type", "Customer type"), ("customer_name", "Customer name"),
                     ("phone1", "Mobile number"), ("city", "City"), ("vehicle", "Interested vehicle"),
                     ("stage", "Status")):
        if not d[k]:
            errs.append(f"{label} is required.")
    if d["phone1"] and not valid_phone(d["phone1"]):
        errs.append("Mobile number should look like 03001234567 or 923001234567.")
    if d["phone2"] and not valid_phone(d["phone2"]):
        errs.append("Second phone number is not valid.")
    if d["stage"] == "Lost" and not d["lost_reason"]:
        errs.append("Please choose a lost reason.")
    if d["stage"] not in CLOSED_STAGES and not d["next_followup"]:
        d["next_followup"] = plus_days(3)
    if d["stage"] in CLOSED_STAGES:
        d["next_followup"] = None
    return errs


def duplicates(phone, exclude_id=None):
    if not phone:
        return []
    sql = ("SELECT l.id, l.lead_no, l.customer_name, l.inquiry_date, l.vehicle, l.stage, u.full_name AS agent "
           "FROM leads l LEFT JOIN users u ON u.id=l.assigned_to WHERE (l.phone1=? OR l.phone2=?)")
    p = [phone, phone]
    if exclude_id:
        sql += " AND l.id<>?"; p.append(exclude_id)
    return db.query(sql + " ORDER BY l.inquiry_date DESC LIMIT 10", p)


@bp.route("/leads")
@login_required
def list_leads():
    where, params = lead_filters(request.args)
    page = max(1, request.args.get("page", 1, type=int))
    total = db.query(f"SELECT COUNT(*) c FROM leads l WHERE {where}", params, one=True)["c"]
    rows = db.query(f"SELECT l.*, u.full_name AS agent FROM leads l LEFT JOIN users u ON u.id=l.assigned_to "
                    f"WHERE {where} ORDER BY l.inquiry_date DESC, l.id DESC LIMIT ? OFFSET ?",
                    params + [PAGE_SIZE, (page - 1) * PAGE_SIZE])
    args = request.args.to_dict()
    args.pop("page", None)
    return render_template("leads/list.html", rows=rows, total=total, page=page,
                           pages=max(1, -(-total // PAGE_SIZE)), args=args, opts=form_options(),
                           stages=STAGES, temps=TEMPERATURES, agents=agents(), today=date.today().isoformat())


@bp.route("/leads/new", methods=["GET", "POST"])
@login_required
def new_lead():
    if request.method == "POST":
        d = read_form(request.form)
        errs = validate(d)
        dups = duplicates(d["phone1"])
        if dups and not request.form.get("confirm_dup"):
            errs.append("This mobile number already exists in the CRM. Check the leads below, then tick "
                        "'Save anyway' if this is really a new inquiry.")
        if not errs:
            d["created_by"] = g.user["id"]
            cols = list(d.keys())
            lid = db.execute(f"INSERT INTO leads ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                             [d[c] for c in cols])
            db.execute("UPDATE leads SET lead_no=? WHERE id=?", (f"CS-{d['inquiry_date'][:4]}-{lid:05d}", lid))
            if request.form.get("first_note"):
                db.execute("INSERT INTO followups (lead_id, fu_date, channel, note, user_id) VALUES (?,?,?,?,?)",
                           (lid, d["inquiry_date"], "Call", request.form["first_note"].strip(), g.user["id"]))
            db.log(g.user["id"], "lead", lid, "create")
            flash("Lead saved.", "success")
            return redirect(url_for("leads.view_lead", lead_id=lid))
        for e in errs:
            flash(e, "danger")
        return render_template("leads/form.html", lead=d, dups=dups, opts=form_options(), stages=STAGES,
                               temps=TEMPERATURES, agents=agents(), editing=False)
    blank = {k: None for k in LEAD_FIELDS}
    blank.update(inquiry_date=date.today().isoformat(), next_followup=plus_days(3), stage="Open",
                 email="no_email@dealershipname.com", assigned_to=g.user["id"], customer_type="Individual")
    return render_template("leads/form.html", lead=blank, dups=[], opts=form_options(), stages=STAGES,
                           temps=TEMPERATURES, agents=agents(), editing=False)


@bp.route("/leads/<int:lead_id>/edit", methods=["GET", "POST"])
@login_required
def edit_lead(lead_id):
    lead = get_lead(lead_id)
    if request.method == "POST":
        d = read_form(request.form)
        if not is_manager():
            d["assigned_to"] = lead["assigned_to"]
        errs = validate(d)
        if not errs:
            sets = ", ".join(f"{c}=?" for c in d)
            db.execute(f"UPDATE leads SET {sets}, updated_at=datetime('now') WHERE id=?",
                       [d[c] for c in d] + [lead_id])
            db.log(g.user["id"], "lead", lead_id, "edit")
            flash("Lead updated.", "success")
            return redirect(url_for("leads.view_lead", lead_id=lead_id))
        for e in errs:
            flash(e, "danger")
        d["id"], d["lead_no"] = lead_id, lead["lead_no"]
        return render_template("leads/form.html", lead=d, dups=[], opts=form_options(), stages=STAGES,
                               temps=TEMPERATURES, agents=agents(), editing=True)
    return render_template("leads/form.html", lead=dict(lead), dups=duplicates(lead["phone1"], lead_id),
                           opts=form_options(), stages=STAGES, temps=TEMPERATURES, agents=agents(), editing=True)


@bp.route("/leads/<int:lead_id>")
@login_required
def view_lead(lead_id):
    lead = get_lead(lead_id)
    fus = db.query("SELECT f.*, u.full_name AS by_name FROM followups f LEFT JOIN users u ON u.id=f.user_id "
                   "WHERE f.lead_id=? ORDER BY COALESCE(f.fu_date, f.created_at) DESC, f.id DESC", (lead_id,))
    bookings = db.query("SELECT * FROM bookings WHERE lead_id=? ORDER BY booking_date DESC", (lead_id,))
    return render_template("leads/view.html", lead=lead, fus=fus, bookings=bookings,
                           dups=duplicates(lead["phone1"], lead_id), stages=STAGES, temps=TEMPERATURES,
                           channels=FU_CHANNELS, lost_reasons=db.options("lost_reason"),
                           today=date.today().isoformat(), next3=plus_days(3))


@bp.route("/leads/<int:lead_id>/followup", methods=["POST"])
@login_required
def add_followup(lead_id):
    lead = get_lead(lead_id)
    f = request.form
    note = (f.get("note") or "").strip()
    stage = f.get("stage") or lead["stage"]
    temp = f.get("temperature") or lead["temperature"]
    lost_reason = f.get("lost_reason") or lead["lost_reason"]
    nxt = parse_date(f.get("next_followup"))
    if not note:
        flash("Write what the customer said.", "danger")
        return redirect(url_for("leads.view_lead", lead_id=lead_id))
    if stage == "Lost" and not lost_reason:
        flash("Please choose a lost reason.", "danger")
        return redirect(url_for("leads.view_lead", lead_id=lead_id))
    if stage in CLOSED_STAGES:
        nxt = None
    elif not nxt:
        nxt = plus_days(3)
    db.execute("INSERT INTO followups (lead_id, fu_date, channel, note, user_id) VALUES (?,?,?,?,?)",
               (lead_id, parse_date(f.get("fu_date")) or date.today().isoformat(), f.get("channel"), note,
                g.user["id"]))
    db.execute("UPDATE leads SET stage=?, temperature=?, lost_reason=?, next_followup=?, "
               "updated_at=datetime('now') WHERE id=?", (stage, temp, lost_reason, nxt, lead_id))
    if stage != lead["stage"]:
        db.log(g.user["id"], "lead", lead_id, "stage", f"{lead['stage']} -> {stage}")
    flash("Follow-up saved." + (f" Next follow-up {fmt_date(nxt)}." if nxt else ""), "success")
    return redirect(request.form.get("back") or url_for("leads.view_lead", lead_id=lead_id))


@bp.route("/leads/<int:lead_id>/delete", methods=["POST"])
@roles_required("admin")
def delete_lead(lead_id):
    get_lead(lead_id)
    if db.query("SELECT 1 FROM bookings WHERE lead_id=?", (lead_id,), one=True):
        flash("This lead has a booking, so it can't be deleted. Mark it Lost instead.", "danger")
        return redirect(url_for("leads.view_lead", lead_id=lead_id))
    db.execute("DELETE FROM leads WHERE id=?", (lead_id,))
    db.log(g.user["id"], "lead", lead_id, "delete")
    flash("Lead deleted.", "success")
    return redirect(url_for("leads.list_leads"))


@bp.route("/leads/assign", methods=["POST"])
@roles_required("admin", "manager")
def bulk_assign():
    ids = [int(i) for i in request.form.getlist("ids") if i.isdigit()]
    if request.form.get("all_matching"):
        from urllib.parse import parse_qsl
        fargs = dict(parse_qsl(request.form.get("filter_qs", "")))
        where, params = lead_filters(fargs)
        ids = [r["id"] for r in db.query(f"SELECT l.id FROM leads l WHERE {where}", params)]
    to = request.form.get("assign_to")
    stage = request.form.get("set_stage")
    marks = ",".join("?" * len(ids))
    if ids and (to or stage in STAGES):
        if to:
            db.execute(f"UPDATE leads SET assigned_to=?, updated_at=datetime('now') WHERE id IN ({marks})",
                       [int(to)] + ids)
        if stage in STAGES:
            if stage in CLOSED_STAGES:
                reason = "Not Responding" if stage == "Lost" else None
                db.execute(f"UPDATE leads SET stage=?, next_followup=NULL, lost_reason=COALESCE(lost_reason, ?), "
                           f"updated_at=datetime('now') WHERE id IN ({marks})", [stage, reason] + ids)
            else:
                db.execute(f"UPDATE leads SET stage=?, updated_at=datetime('now') WHERE id IN ({marks})",
                           [stage] + ids)
        db.log(g.user["id"], "lead", None, "bulk_update", f"{len(ids)} leads: assign={to} stage={stage}")
        flash(f"{len(ids)} lead(s) updated.", "success")
    else:
        flash("Tick some leads, then choose a sales person and/or a status.", "warning")
    return redirect(request.form.get("back") or url_for("leads.list_leads"))


@bp.route("/leads/check-phone")
@login_required
def check_phone():
    ph = normalize_phone(request.args.get("phone"))
    rows = duplicates(ph, request.args.get("exclude", type=int)) if valid_phone(ph) else []
    return jsonify([{"id": r["id"], "lead_no": r["lead_no"], "name": r["customer_name"],
                     "date": fmt_date(r["inquiry_date"]), "vehicle": r["vehicle"], "stage": r["stage"],
                     "agent": r["agent"]} for r in rows])


@bp.route("/followups")
@login_required
def queue():
    t = date.today().isoformat()
    base = "SELECT l.*, u.full_name AS agent, " \
           "(SELECT note FROM followups f WHERE f.lead_id=l.id ORDER BY f.id DESC LIMIT 1) AS last_note " \
           "FROM leads l LEFT JOIN users u ON u.id=l.assigned_to WHERE "
    args = request.args.to_dict()
    groups = {}
    for key in ("overdue", "today", "upcoming"):
        a = dict(args, fu=key)
        where, params = lead_filters(a)
        order = "l.next_followup DESC" if key == "overdue" else "l.next_followup"
        groups[key] = db.query(base + where + f" ORDER BY {order}, l.temperature='Hot' DESC LIMIT 300", params)
    return render_template("leads/queue.html", groups=groups, agents=agents(), args=args, today=t,
                           stages=STAGES, temps=TEMPERATURES, channels=FU_CHANNELS)


@bp.route("/leads/export")
@login_required
def export():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    where, params = lead_filters(request.args)
    rows = db.query(f"SELECT l.*, u.full_name AS agent, "
                    f"(SELECT COUNT(*) FROM followups f WHERE f.lead_id=l.id) AS fu_count, "
                    f"(SELECT note FROM followups f WHERE f.lead_id=l.id ORDER BY f.id DESC LIMIT 1) AS last_note "
                    f"FROM leads l LEFT JOIN users u ON u.id=l.assigned_to WHERE {where} "
                    f"ORDER BY l.inquiry_date DESC", params)
    cols = [("Lead #", "lead_no"), ("DMS Inquiry #", "dms_inquiry_no"), ("Date", "inquiry_date"),
            ("Stage", "stage"), ("Hot/Warm/Cold", "temperature"), ("Source", "sources"), ("Vehicle", "vehicle"),
            ("Mode of Payment", "payment_mode"), ("Customer Type", "customer_type"), ("Name", "customer_name"),
            ("Phone 1", "phone1"), ("Phone 2", "phone2"), ("Email", "email"), ("City", "city"),
            ("Sales Person", "agent"), ("Next Follow-up", "next_followup"), ("Follow-ups", "fu_count"),
            ("Last Note", "last_note"), ("Lost Reason", "lost_reason"), ("Remarks", "remarks")]
    wb = Workbook()
    ws = wb.active
    ws.title = "Leads"
    ws.append([c[0] for c in cols])
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="0B3D91")
    for r in rows:
        ws.append([fmt_date(r[k]) if k in ("inquiry_date", "next_followup") else r[k] for _, k in cols])
    for i, (h, _) in enumerate(cols, 1):
        ws.column_dimensions[ws.cell(1, i).column_letter].width = max(12, min(40, len(h) + 6))
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name=f"leads-{date.today().isoformat()}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
