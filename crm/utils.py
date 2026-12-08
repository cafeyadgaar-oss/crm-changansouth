"""Small shared helpers: phone/date normalisation, auth decorators, CSRF."""
import re
import secrets
from datetime import date, datetime, timedelta
from functools import wraps

from flask import session, g, request, redirect, url_for, flash, abort


# ---------- phones ----------
def normalize_phone(raw):
    """Return Pakistani numbers as 03XXXXXXXXX (mobile) or 0XXXXXXXXXX (landline).
    Accepts 923001234567, +92 300 1234567, 3001234567, 03001234567, 3.00123e9 etc."""
    if raw is None:
        return ""
    s = str(raw).strip()
    if re.fullmatch(r"\d+\.0", s):
        s = s[:-2]
    digits = re.sub(r"\D", "", s)
    if not digits:
        return ""
    if digits.startswith("0092"):
        digits = digits[4:]
    elif digits.startswith("92") and len(digits) >= 11:
        digits = digits[2:]
    if not digits.startswith("0"):
        digits = "0" + digits
    return digits


def valid_phone(p):
    return bool(re.fullmatch(r"0\d{9,10}", p or ""))


# ---------- dates ----------
def today():
    return date.today()


def iso(d):
    return d.isoformat() if d else None


def parse_date(s):
    """Parse a form date (YYYY-MM-DD) or dd/mm/yyyy. Returns ISO string or None."""
    if not s:
        return None
    s = str(s).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    return None


def plus_days(n):
    return (date.today() + timedelta(days=n)).isoformat()


def fmt_date(s):
    if not s:
        return ""
    try:
        return datetime.strptime(str(s)[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return s


# ---------- auth ----------
def login_required(view):
    @wraps(view)
    def wrapped(*a, **kw):
        if g.get("user") is None:
            return redirect(url_for("auth.login", next=request.path))
        if g.user["must_change_pw"] and request.endpoint not in ("auth.change_password", "auth.logout", "static"):
            flash("Please set a new password before continuing.", "warning")
            return redirect(url_for("auth.change_password"))
        return view(*a, **kw)
    return wrapped


def roles_required(*roles):
    def deco(view):
        @wraps(view)
        @login_required
        def wrapped(*a, **kw):
            if g.user["role"] not in roles:
                abort(403)
            return view(*a, **kw)
        return wrapped
    return deco


def is_manager():
    return g.get("user") is not None and g.user["role"] in ("admin", "manager")


# ---------- CSRF ----------
def csrf_token():
    tok = session.get("_csrf")
    if not tok:
        tok = secrets.token_urlsafe(32)
        session["_csrf"] = tok
    return tok


def check_csrf():
    if request.method == "POST":
        sent = request.form.get("_csrf") or request.headers.get("X-CSRF-Token")
        if not sent or not secrets.compare_digest(sent, session.get("_csrf", "")):
            abort(400, "Form expired - please go back, refresh the page and try again.")
