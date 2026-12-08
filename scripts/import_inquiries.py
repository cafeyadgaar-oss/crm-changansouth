"""Clean and import the CS inquiries master sheet (sheet "RUBAB - 2026") into the CRM.

Usage (from the repo root):
    python -m scripts.import_inquiries "CS-INQUIRIES - RUBAB - MASTER SHEET.xlsx" [--replace] [--dry-run]

What it does
  * merges spelling variants of sales people, vehicles, sources, cities and payment modes
  * turns the 4 follow-up columns into a follow-up history, fixing day/month-swapped dates
  * creates a CRM login for each sales person (random temporary password, written to a CSV)
  * writes import_report.txt listing everything it changed or could not understand
"""
import argparse
import csv
import os
import re
import secrets
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

import openpyxl
from werkzeug.security import generate_password_hash

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from crm.app import create_app  # noqa: E402
from crm.utils import normalize_phone, valid_phone  # noqa: E402

SHEET = "RUBAB - 2026"
COL = dict(dms=1, lead_status=2, date=3, source=4, vehicle=5, payment=6, plan=7, name=8, phone1=9, phone2=10,
           email=11, city=12, caller=13, agent=14, temp=15, comments=16, fu=[(17, 18), (19, 20), (21, 22), (23, 24)],
           remarks=25)

# ---------------- normalisers ----------------
AGENTS = {  # raw (lower) -> (canonical full name, username, role)
    "safia": ("Safia", "safia", "agent"), "safiya shabana": ("Safia", "safia", "agent"),
    "farah ikram": ("Farah Ikram", "farah", "agent"), "farah": ("Farah Ikram", "farah", "agent"),
    "nageen": ("Nageen", "nageen", "agent"),
    "amrah": ("Amrah", "amrah", "agent"), "amra": ("Amrah", "amrah", "agent"), "amraza": ("Amrah", "amrah", "agent"),
    "zeeshan farrukh": ("Zeeshan Farrukh", "zeeshan", "agent"), "zeeshan farukh": ("Zeeshan Farrukh", "zeeshan", "agent"),
    "fatima": ("Fatima", "fatima", "agent"), "ftima": ("Fatima", "fatima", "agent"),
    "muhammad kashif - cuc": ("Muhammad Kashif", "kashif", "agent"),
    "muhammad kashif": ("Muhammad Kashif", "kashif", "agent"),
    "sadaf naz": ("Sadaf Naz", "sadaf", "agent"), "sadaf": ("Sadaf Naz", "sadaf", "agent"),
    "abbas": ("Abbas", "abbas", "agent"), "gohar - corporate": ("Gohar", "gohar", "agent"),
    "shehbaz": ("Shehbaz", "shehbaz", "agent"), "rubab shah": ("Rubab Shah", "rubab", "manager"),
    "amjad ali": ("Amjad Ali", "amjad", "agent"),
}

VEHICLE_RULES = [  # checked in order against one lower-case vehicle token
    (r"black", "Changan Oshan X7 Black Edition"),
    (r"e07", "Deepal E07"),
    (r"s0?5|so5|e05", "Deepal S05"), (r"s0?7|so7", "Deepal S07"), (r"lo7|l07", "Deepal L07"),
    (r"deepal", "Deepal - Not Specified"),
    (r"oshan", "Changan Oshan X7"), (r"kar(v|w)aa?n", "Changan Karvaan"), (r"alsvin", "Changan Alsvin"),
    (r"hunter|k ?50", "Changan Hunter K50"), (r"sherpa|m9", "Changan M9 Sherpa"), (r"avatr", "Avatr"),
]

SOURCE_RULES = [(r"board", "Board Call"), (r"whats", "WhatsApp - Chatbot"), (r"h[o]?und", "Black Hound"),
                (r"pak ?wheel", "PakWheels"), (r"mcml", "MCML"), (r"facebook", "Facebook"),
                (r"website|booking form", "Website - Online Booking Form"), (r"internal", "Internal Marketing"),
                (r"walk", "Walk-In"), (r"insta", "Instagram"), (r"email", "Email"), (r"other", "Other")]

CITIES = {"karachi": "Karachi", "lahore": "Lahore", "multan": "Multan", "sukkur": "Sukkur", "quetta": "Quetta",
          "islamabad": "Islamabad", "rawalpindi": "Rawalpindi", "sialkot": "Sialkot", "faisal abad": "Faisalabad",
          "faisalabad": "Faisalabad", "hayderabad": "Hyderabad", "haydrabad": "Hyderabad", "hyderabad": "Hyderabad",
          "bhawal pur": "Bahawalpur", "nawabshah": "Nawabshah", "mirpur khas": "Mirpur Khas", "thata": "Thatta",
          "swat": "Swat", "punjab": "Punjab", "uthal city": "Uthal", "tarparkar": "Tharparkar",
          "nushero feroz": "Naushahro Feroze", "other": "Other", "out of city": "Other"}

STAGES = {"lost": "Lost", "in process": "In Process", "matured": "Matured", "not responding": "Not Responding",
          "not interested": "Not Interested", "payment ready to pick": "Payment Ready"}


def clean(v):
    if v is None:
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = re.sub(r"[‎‏‪-‮ ]", " ", str(v))
    s = re.sub(r"\s+", " ", s).strip()
    return s or None


def norm_vehicle(raw):
    s = clean(raw)
    if not s or s.lower() in ("none", "not sure"):
        return None, []
    tokens = [t.strip() for t in re.split(r"[/,&]", s.lower()) if t.strip()]
    found = []
    for t in tokens:
        for pat, name in VEHICLE_RULES:
            if re.search(pat, t):
                if name not in found:
                    found.append(name)
                break
    if not found:
        return "Other", []
    return found[0], found[1:]


def norm_sources(raw):
    s = clean(raw)
    if not s:
        return None
    out = []
    for t in re.split(r"[,/]", s.lower()):
        for pat, name in SOURCE_RULES:
            if re.search(pat, t) and name not in out:
                out.append(name)
    return ", ".join(out) or "Other"


def norm_payment(raw):
    s = (clean(raw) or "").lower()
    if not s:
        return None, None
    if "budget" in s:
        return None, "Budget Issue"
    if "cash" in s:
        return "Cash", None
    if "bank" in s or "financ" in s or "lease" in s:
        return "Bank Lease / Financing", None
    if "corporate" in s:
        return "Corporate", None
    if "used" in s:
        return "Used Car Exchange", None
    if "not sure" in s:
        return "Not Sure", None
    return None, None


def norm_city(raw):
    s = clean(raw)
    if not s or s in ("-",) or s.lower() == "none":
        return None
    return CITIES.get(s.lower(), s.title() if s.lower() != "required used" else None)


def phones(raw1, raw2):
    out = []
    for raw in (raw1, raw2):
        s = clean(raw)
        if not s:
            continue
        for part in re.split(r"[/,]| or ", s):
            part = part.strip()
            if not re.search(r"\d", part):
                continue
            p = normalize_phone(part)
            if not valid_phone(p):
                digits = re.sub(r"\D", "", part)
                p = ("+" + digits) if len(digits) > 11 else digits
            if p and p not in out:
                out.append(p)
    return (out + [None, None])[:2], out[2:]


def to_date(v):
    """Return a list of candidate dates for a messy cell (handles swapped day/month)."""
    if v is None or v == "":
        return []
    if isinstance(v, datetime):
        d = v.date()
    elif isinstance(v, (int, float)):
        if not 30000 < v < 60000:
            return []
        d = date(1899, 12, 30) + timedelta(days=int(v))
    else:
        s = (clean(v) or "").lower()
        months = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
        m = re.search(r"(\d{1,2})\s*(?:st|nd|rd|th)?[\s\-/]*(" + "|".join(months) + r")[a-z]*", s)
        if m:
            try:
                return [date(2026, months.index(m.group(2)) + 1, int(m.group(1)))]
            except ValueError:
                return []
        m = re.fullmatch(r"(\d{1,3})\s*[/\-.,\\]\s*(\d{1,2})\s*[/\-.,\\]?\s*(\d{0,4})", s)
        if not m:
            return []
        a, b = int(m.group(1)[-2:]), int(m.group(2))
        years = [2026]
        if len(m.group(3)) == 4 and 2025 <= int(m.group(3)) <= 2027 and int(m.group(3)) != 2026:
            years.insert(0, int(m.group(3)))
        cands = []
        for y in years:
            for dd, mm in ((a, b), (b, a)):
                try:
                    cands.append(date(y, mm, dd))
                except ValueError:
                    pass
        return cands
    cands = [d]
    if d.day <= 12:
        try:
            cands.append(date(d.year, d.day, d.month))
        except ValueError:
            pass
    return cands


def pick_date(v, inquiry, prev, limit_days=330):
    """Choose a candidate between the inquiry date and inquiry+limit, preferring one on/after the
    previous follow-up and closest to it (this un-swaps 07/01 vs 01/07 style mistakes)."""
    ok = [c for c in to_date(v) if inquiry - timedelta(days=1) <= c <= inquiry + timedelta(days=limit_days)]
    if not ok:
        return None
    after = [c for c in ok if c >= prev - timedelta(days=1)]
    pool = after or ok
    return min(pool, key=lambda c: abs((c - prev).days))


# ---------------- main ----------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("xlsx")
    ap.add_argument("--replace", action="store_true", help="delete previously imported leads first")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    app = create_app()
    dbpath = app.config["DATABASE"]
    conn = sqlite3.connect(dbpath)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")

    already = conn.execute("SELECT COUNT(*) FROM leads WHERE imported=1").fetchone()[0]
    if already and not a.replace:
        sys.exit(f"{already} imported leads already exist. Re-run with --replace to import again.")

    wb = openpyxl.load_workbook(a.xlsx, read_only=True, data_only=True)
    rows = [r for r in wb[SHEET].iter_rows(values_only=True)][1:]
    rows = [r for r in rows if any(c not in (None, "") for c in r)]

    report = defaultdict(Counter)
    notes = []
    users = {}
    leads, fus = [], []
    last_date = date(2026, 1, 1)

    for idx, r in enumerate(rows, start=2):
        g = lambda i: r[i] if i < len(r) else None  # noqa: E731
        # inquiry date
        d = g(COL["date"])
        if isinstance(d, datetime):
            inq = d.date()
        else:
            c = to_date(d)
            inq = min(c, key=lambda x: abs((x - last_date).days)) if c else last_date
            report["inquiry date fixed"][f"{d!r} -> {inq}"] += 1
        last_date = inq

        extra = []
        vehicle, more = norm_vehicle(g(COL["vehicle"]))
        rawv = clean(g(COL["vehicle"]))
        if rawv and (more or vehicle in ("Other", "Deepal - Not Specified") or
                     rawv.lower() not in (vehicle or "").lower()):
            extra.append(f"Vehicle as entered: {rawv}")
        report["vehicle"][f"{rawv} -> {vehicle}"] += 1

        sources = norm_sources(g(COL["source"]))
        report["source"][f"{clean(g(COL['source']))} -> {sources}"] += 1

        pay, lost_from_pay = norm_payment(g(COL["payment"]))
        if clean(g(COL["payment"])) and not pay:
            extra.append(f"Mode of payment as entered: {clean(g(COL['payment']))}")

        rawst = (clean(g(COL["lead_status"])) or "").lower()
        stage = STAGES.get(rawst, "Open")
        temp_raw = (clean(g(COL["temp"])) or "")
        temp = temp_raw.title() if temp_raw.lower() in ("hot", "warm", "cold") else None
        status_remarks = None if temp or not temp_raw else temp_raw
        lost_reason = lost_from_pay
        tl = temp_raw.lower()
        if stage == "Open" and tl in ("lost",):
            stage = "Lost"
        if stage == "Open" and "not interested" in tl:
            stage = "Not Interested"
        if any(k in tl for k in ("budget", "afford")):
            lost_reason = "Budget Issue"
        if stage in ("Lost", "Not Interested") and not lost_reason:
            lost_reason = "Not Responding" if "respond" in " ".join(str(x).lower() for x in r if x) else "Other"
        report["stage"][f"{rawst or '(blank)'} -> {stage}"] += 1

        rawag = (clean(g(COL["agent"])) or "").lower()
        agent = AGENTS.get(rawag)
        if rawag and not agent:
            extra.append(f"Sales person as entered: {clean(g(COL['agent']))}")
            report["sales person not matched"][rawag] += 1
        if agent:
            users[agent[1]] = agent
        report["sales person"][f"{rawag} -> {agent[0] if agent else 'Unassigned'}"] += 1

        (p1, p2), more_ph = phones(g(COL["phone1"]), g(COL["phone2"]))
        if more_ph:
            extra.append("Other numbers: " + ", ".join(more_ph))
        if not p1:
            report["missing phone"]["rows"] += 1
        name = (clean(g(COL["name"])) or "UNKNOWN").upper()
        email = clean(g(COL["email"]))
        if email and "@" not in email:
            extra.append(f"Email as entered: {email}"); email = None

        dms = clean(g(COL["dms"]))
        remarks = "\n".join(x for x in [clean(g(COL["remarks"]))] + extra if x)

        lead = dict(lead_no=f"CS-{inq.year}-I{idx - 1:05d}", inquiry_date=inq.isoformat(), customer_type="Individual",
                    customer_name=name, phone1=p1 or "", phone2=p2, email=email, city=norm_city(g(COL["city"])),
                    vehicle=vehicle, sources=sources, payment_mode=pay, purchase_plan=clean(g(COL["plan"])),
                    temperature=temp, stage=stage, status_remarks=status_remarks, remarks=remarks or None,
                    lost_reason=lost_reason, agent=agent[1] if agent else None, dms_inquiry_no=dms, next_followup=None)

        lfus = []
        first = " | ".join(x for x in [
            ("Caller: " + clean(g(COL["caller"]))) if clean(g(COL["caller"])) else None,
            ("Comments: " + clean(g(COL["comments"]))) if clean(g(COL["comments"])) else None] if x)
        if first:
            lfus.append((inq.isoformat(), "Call", first))
        prev = inq
        for n, (dc, nc) in enumerate(COL["fu"], start=1):
            note, rawd = clean(g(nc)), g(dc)
            if not note and rawd in (None, ""):
                continue
            fd = pick_date(rawd, inq, prev)
            if rawd not in (None, "") and fd is None:
                report["follow-up date not understood"][repr(rawd)] += 1
                note = f"{note or ''} (date entered: {clean(rawd)})".strip()
            elif fd and isinstance(rawd, (datetime, float, int)) and fd not in to_date(rawd)[:1]:
                report["follow-up date day/month swapped"]["fixed"] += 1
            fd = fd or prev
            prev = fd
            lfus.append((fd.isoformat(), "Call", f"Follow-up {n}: {note or '(no note)'}"))
        leads.append(lead)
        fus.append(lfus)

    # ---------- write ----------
    creds = []
    if not a.dry_run:
        if a.replace:
            conn.execute("DELETE FROM leads WHERE imported=1 AND id NOT IN (SELECT lead_id FROM bookings "
                         "WHERE lead_id IS NOT NULL)")
        uid = {}
        for uname, (full, _, role) in sorted(users.items()):
            row = conn.execute("SELECT id FROM users WHERE username=?", (uname,)).fetchone()
            if row:
                uid[uname] = row[0]
                continue
            pw = secrets.token_urlsafe(6)
            cur = conn.execute("INSERT INTO users (username, full_name, password_hash, role, must_change_pw) "
                               "VALUES (?,?,?,?,1)", (uname, full, generate_password_hash(pw), role))
            uid[uname] = cur.lastrowid
            creds.append((full, uname, role, pw))
        for cat, val in (("vehicle", "Deepal - Not Specified"), ("vehicle", "Deepal E07"), ("city", "Punjab")):
            conn.execute("INSERT OR IGNORE INTO options (category, value, sort) VALUES (?,?,900)", (cat, val))
        for lead, lfus in zip(leads, fus):
            ag = lead.pop("agent")
            lead["assigned_to"] = uid.get(ag)
            lead["imported"] = 1
            cols = list(lead)
            cur = conn.execute(f"INSERT INTO leads ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                               [lead[c] for c in cols])
            lid = cur.lastrowid
            for fd, ch, note in lfus:
                conn.execute("INSERT INTO followups (lead_id, fu_date, channel, note, user_id) VALUES (?,?,?,?,?)",
                             (lid, fd, ch, note, lead["assigned_to"]))
        conn.commit()

    out_dir = os.path.dirname(os.path.abspath(dbpath))
    rep = os.path.join(out_dir, "import_report.txt")
    with open(rep, "w", encoding="utf-8") as f:
        f.write(f"Imported {len(leads)} leads, {sum(len(x) for x in fus)} follow-ups"
                f"{' (DRY RUN - nothing written)' if a.dry_run else ''}\n\n")
        for section, c in report.items():
            f.write(f"== {section} ==\n")
            for k, n in c.most_common():
                f.write(f"  {n:5d}  {k}\n")
            f.write("\n")
    if creds:
        cp = os.path.join(out_dir, "new_user_passwords.csv")
        with open(cp, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["Full name", "Username", "Role", "Temporary password"])
            w.writerows(creds)
        print(f"Created {len(creds)} users. Temporary passwords: {cp}")
    print(f"Leads: {len(leads)}  Follow-ups: {sum(len(x) for x in fus)}  Report: {rep}")
    print("Stages:", Counter(l["stage"] for l in leads).most_common())


if __name__ == "__main__":
    main()
