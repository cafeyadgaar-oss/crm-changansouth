"""SQLite helpers, constants and first-run seeding."""
import os
import sqlite3
from flask import g, current_app
from werkzeug.security import generate_password_hash

STAGES = ["Open", "In Process", "Payment Ready", "Matured", "Lost", "Not Responding", "Not Interested"]
CLOSED_STAGES = ["Matured", "Lost", "Not Interested"]
TEMPERATURES = ["Hot", "Warm", "Cold"]
BOOKING_STATUSES = ["Unreleased", "Released", "Cancelled"]
FU_CHANNELS = ["Call", "WhatsApp", "Showroom Visit", "SMS", "Email"]
ROLES = ["admin", "manager", "agent"]

DEFAULT_OPTIONS = {
    "vehicle": ["Deepal S05", "Deepal S07", "Deepal L07", "Changan Karvaan", "Changan Oshan X7",
                "Changan Oshan X7 Black Edition", "Changan Alsvin", "Changan Hunter K50",
                "Changan M9 Sherpa", "Changan Oshan FS", "Avatr", "Other"],
    "source": ["Board Call", "WhatsApp - Chatbot", "Black Hound", "Walk-In", "Website - Online Booking Form",
               "Facebook", "Instagram", "PakWheels", "MCML", "Email", "Internal Marketing", "Referral", "Other"],
    "city": ["Karachi", "Hyderabad", "Lahore", "Islamabad", "Rawalpindi", "Multan", "Faisalabad",
             "Sukkur", "Quetta", "Other"],
    "customer_type": ["Individual", "Corporate", "Government", "Dealer Customer"],
    "payment_mode": ["Cash", "Bank Lease / Financing", "Corporate", "Used Car Exchange", "Not Sure"],
    "booking_payment": ["Individual - Cash", "Bank Financing", "Corporate", "Government"],
    "profession": ["Business", "Salaried", "Professional", "Self Employed", "Student", "Retired", "Other"],
    "nature_of_work": ["Private Sector", "Government Sector", "Own Business", "Overseas", "Other"],
    "campaign": ["None"],
    "lost_reason": ["Budget Issue", "Bought Competitor", "Bought Used Car", "Not Responding",
                    "Delivery Time", "Price Too High", "Just Inquiry", "Duplicate", "Other"],
    "color": ["White", "Black", "Grey", "Silver", "Blue", "Red", "Green"],
    "bank": ["Meezan Bank", "Bank Alfalah", "HBL", "MCB", "UBL", "Faysal Bank", "Bank Al Habib", "Other"],
}

OPTION_LABELS = {
    "vehicle": "Vehicles", "source": "Lead sources", "city": "Cities", "customer_type": "Customer types",
    "payment_mode": "Mode of payment (leads)", "booking_payment": "Payment type (PBO)",
    "profession": "Professions", "nature_of_work": "Nature of work", "campaign": "Campaigns",
    "lost_reason": "Lost reasons", "color": "Colours", "bank": "Banks",
}


def db_path():
    return current_app.config["DATABASE"]


def get_db():
    if "db" not in g:
        conn = sqlite3.connect(db_path(), detect_types=0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        g.db = conn
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def query(sql, args=(), one=False):
    cur = get_db().execute(sql, args)
    rows = cur.fetchall()
    return (rows[0] if rows else None) if one else rows


def execute(sql, args=()):
    conn = get_db()
    cur = conn.execute(sql, args)
    conn.commit()
    return cur.lastrowid


def options(category, include_inactive=False):
    sql = "SELECT value FROM options WHERE category=?"
    if not include_inactive:
        sql += " AND active=1"
    sql += " ORDER BY sort, value"
    return [r["value"] for r in query(sql, (category,))]


def log(user_id, entity, entity_id, action, detail=""):
    execute("INSERT INTO activity (user_id, entity, entity_id, action, detail) VALUES (?,?,?,?,?)",
            (user_id, entity, entity_id, action, detail))


def init_db(app):
    """Create tables and seed defaults + a first admin account if the DB is new."""
    path = app.config["DATABASE"]
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path)
    with open(os.path.join(os.path.dirname(__file__), "schema.sql"), encoding="utf-8") as f:
        conn.executescript(f.read())
    if conn.execute("SELECT COUNT(*) FROM options").fetchone()[0] == 0:
        for cat, values in DEFAULT_OPTIONS.items():
            for i, v in enumerate(values):
                conn.execute("INSERT OR IGNORE INTO options (category, value, sort) VALUES (?,?,?)", (cat, v, i))
    if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        pw = os.environ.get("CRM_ADMIN_PASSWORD", "admin123")
        conn.execute("INSERT INTO users (username, full_name, password_hash, role, must_change_pw) "
                     "VALUES (?,?,?,?,1)", ("admin", "Administrator", generate_password_hash(pw), "admin"))
    conn.commit()
    conn.close()
