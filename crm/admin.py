"""Admin: users, dropdown lists, activity log."""
from flask import Blueprint, render_template, request, redirect, url_for, flash, g
from werkzeug.security import generate_password_hash

from . import db
from .db import ROLES, OPTION_LABELS
from .utils import roles_required

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.route("/users", methods=["GET", "POST"])
@roles_required("admin")
def users():
    if request.method == "POST":
        f = request.form
        uid = f.get("id", type=int)
        name, username, role = f.get("full_name", "").strip(), f.get("username", "").strip(), f.get("role")
        active = 1 if f.get("active") else 0
        pw = f.get("password", "").strip()
        if not name or not username or role not in ROLES:
            flash("Name, username and role are required.", "danger")
        elif uid:
            if uid == g.user["id"] and (role != "admin" or not active):
                flash("You can't remove your own admin access.", "danger")
            else:
                dupe = db.query("SELECT id FROM users WHERE username=? AND id<>?", (username, uid), one=True)
                if dupe:
                    flash("That username is taken.", "danger")
                else:
                    db.execute("UPDATE users SET full_name=?, username=?, role=?, active=? WHERE id=?",
                               (name, username, role, active, uid))
                    if pw:
                        db.execute("UPDATE users SET password_hash=?, must_change_pw=1 WHERE id=?",
                                   (generate_password_hash(pw), uid))
                    db.log(g.user["id"], "user", uid, "edit")
                    flash("User updated." + (" They must change the new password at next login." if pw else ""),
                          "success")
        else:
            if len(pw) < 6:
                flash("Give the new user a temporary password of at least 6 characters.", "danger")
            elif db.query("SELECT id FROM users WHERE username=?", (username,), one=True):
                flash("That username is taken.", "danger")
            else:
                nid = db.execute("INSERT INTO users (username, full_name, password_hash, role, active, must_change_pw) "
                                 "VALUES (?,?,?,?,?,1)", (username, name, generate_password_hash(pw), role, active))
                db.log(g.user["id"], "user", nid, "create")
                flash(f"User {username} created. They'll set their own password at first login.", "success")
        return redirect(url_for("admin.users"))
    rows = db.query("SELECT u.*, (SELECT COUNT(*) FROM leads l WHERE l.assigned_to=u.id AND "
                    "l.stage NOT IN ('Matured','Lost','Not Interested')) open_leads FROM users u "
                    "ORDER BY u.active DESC, u.role, u.full_name")
    return render_template("admin/users.html", rows=rows, roles=ROLES)


@bp.route("/lists", methods=["GET", "POST"])
@roles_required("admin")
def lists():
    cat = request.values.get("cat", "vehicle")
    if cat not in OPTION_LABELS:
        cat = "vehicle"
    if request.method == "POST":
        action = request.form.get("action")
        if action == "add":
            val = request.form.get("value", "").strip()
            if val:
                db.execute("INSERT OR IGNORE INTO options (category, value, sort) VALUES (?,?,?)", (cat, val, 500))
                flash(f"Added '{val}'.", "success")
        elif action == "toggle":
            db.execute("UPDATE options SET active=1-active WHERE id=? AND category=?",
                       (request.form.get("id", type=int), cat))
        elif action == "sort":
            for k, v in request.form.items():
                if k.startswith("sort_") and v.strip().lstrip("-").isdigit():
                    db.execute("UPDATE options SET sort=? WHERE id=?", (int(v), int(k[5:])))
            flash("Order saved.", "success")
        return redirect(url_for("admin.lists", cat=cat))
    rows = db.query("SELECT * FROM options WHERE category=? ORDER BY active DESC, sort, value", (cat,))
    return render_template("admin/lists.html", rows=rows, cat=cat, labels=OPTION_LABELS)


@bp.route("/activity")
@roles_required("admin")
def activity():
    rows = db.query("SELECT a.*, u.full_name FROM activity a LEFT JOIN users u ON u.id=a.user_id "
                    "ORDER BY a.id DESC LIMIT 300")
    return render_template("admin/activity.html", rows=rows)
