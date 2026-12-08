"""Changan South CRM - Flask application factory."""
import os
import secrets
from datetime import timedelta

from flask import Flask, g, session, render_template, request, redirect, url_for, flash, Blueprint
from werkzeug.security import check_password_hash, generate_password_hash

from . import db
from .utils import csrf_token, check_csrf, fmt_date, login_required, is_manager

auth = Blueprint("auth", __name__)


@auth.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = db.query("SELECT * FROM users WHERE username=? AND active=1",
                        (request.form.get("username", "").strip(),), one=True)
        if user and check_password_hash(user["password_hash"], request.form.get("password", "")):
            session.clear()
            session["uid"] = user["id"]
            session.permanent = True
            db.log(user["id"], "user", user["id"], "login")
            nxt = request.args.get("next") or ""
            return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("dash.dashboard"))
        flash("Wrong username or password.", "danger")
    return render_template("login.html")


@auth.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("auth.login"))


@auth.route("/password", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        cur, new, new2 = (request.form.get(k, "") for k in ("current", "new", "new2"))
        if not check_password_hash(g.user["password_hash"], cur):
            flash("Current password is wrong.", "danger")
        elif len(new) < 6:
            flash("New password must be at least 6 characters.", "danger")
        elif new != new2:
            flash("The two new passwords don't match.", "danger")
        else:
            db.execute("UPDATE users SET password_hash=?, must_change_pw=0 WHERE id=?",
                       (generate_password_hash(new), g.user["id"]))
            flash("Password changed.", "success")
            return redirect(url_for("dash.dashboard"))
    return render_template("password.html")


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-only-change-me"),
        DATABASE=os.environ.get("CRM_DATABASE", os.path.join(app.root_path, "..", "instance", "crm.db")),
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
        DEALER_NAME=os.environ.get("DEALER_NAME", "Changan South"),
    )
    if test_config:
        app.config.update(test_config)
    if not os.environ.get("SECRET_KEY") and not (test_config or {}).get("SECRET_KEY"):
        # keep a random key next to the database so logins survive restarts
        key_file = os.path.join(os.path.dirname(os.path.abspath(app.config["DATABASE"])), "secret_key")
        os.makedirs(os.path.dirname(key_file), exist_ok=True)
        if not os.path.exists(key_file):
            with open(key_file, "w", encoding="utf-8") as f:
                f.write(secrets.token_hex(32))
        with open(key_file, encoding="utf-8") as f:
            app.config["SECRET_KEY"] = f.read().strip()

    db.init_db(app)
    app.teardown_appcontext(db.close_db)

    @app.before_request
    def load_user():
        g.user = None
        uid = session.get("uid")
        if uid:
            g.user = db.query("SELECT * FROM users WHERE id=? AND active=1", (uid,), one=True)
        check_csrf()

    @app.context_processor
    def inject():
        return {"csrf_token": csrf_token, "is_manager": is_manager, "dealer_name": app.config["DEALER_NAME"]}

    app.jinja_env.filters["d"] = fmt_date
    app.jinja_env.filters["money"] = lambda v: "" if v in (None, "") else f"{float(v):,.0f}"

    from .leads import bp as leads_bp
    from .bookings import bp as bookings_bp
    from .dashboard import bp as dash_bp
    from .reports import bp as reports_bp
    from .admin import bp as admin_bp
    for bp in (auth, leads_bp, bookings_bp, dash_bp, reports_bp, admin_bp):
        app.register_blueprint(bp)

    @app.errorhandler(403)
    def forbidden(_e):
        return render_template("error.html", code=403, msg="You don't have access to this page."), 403

    @app.errorhandler(404)
    def not_found(_e):
        return render_template("error.html", code=404, msg="Page not found."), 404

    @app.errorhandler(400)
    def bad(e):
        return render_template("error.html", code=400, msg=getattr(e, "description", "Bad request")), 400

    return app
