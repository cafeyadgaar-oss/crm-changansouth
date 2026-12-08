# CS-CRM — Changan South

The dealership's own CRM for leads, follow-ups, PBO bookings, deliveries, targets and reports.
Its screens follow the layout of the MCML OEM DMS, so the team can find their way around.

## What's inside

| Module | What it does |
|---|---|
| **Dashboard** | KPI cards (Open Leads, Follow-ups Due, Hot Leads, New Leads, Total / Released / UnReleased / Cancelled PBO, Invoices, Deliveries) and the **NEW ORDER Actual vs Target** grid per vehicle for the last 3 months, with Ind% / Corp% / Bank% / Gov% columns. Filter by month, year and sales person. |
| **Lead Form** | The same fields as the OEM form. Required: customer type, mobile, name, city, vehicle and status. Next follow-up defaults to +3 days. Several sources can be ticked (e.g. *Board Call + Black Hound*). Duplicate mobile numbers are caught while typing. |
| **Leads** | Search by name, phone or lead #, and filter by status, Hot/Warm/Cold, vehicle, source, sales person, dates and follow-up due. Managers can reassign leads or change their status in bulk, either the ticked ones or every lead that matches the filter. Export to Excel. |
| **Lead page** | Log a follow-up (what the customer said, the new status, the next date), see the full history, and use one-click call / WhatsApp. **Create PBO** turns the lead into a booking. |
| **Follow-ups** | Each person's Overdue, Due today and Upcoming lists. |
| **PBO / Bookings** | Provisional booking → Released / Cancelled → invoice → chassis/engine → delivery. |
| **Deliveries** | Released but not yet delivered, Unreleased, and Delivered this month. |
| **Reports** | By source, by sales person (leads, follow-ups logged, overdue, conversion, PBOs, deliveries), by vehicle, lost reasons, and sources by month (like the old BREAKUP sheet). Everything exports to Excel. |
| **Admin** | Users and roles, every dropdown list (vehicles, sources, cities, banks, colours…), and an activity log. |

### Roles
* **Agent**: sees and works only their own leads and PBOs.
* **Manager**: sees everything, reassigns leads, sets monthly targets.
* **Admin**: everything, plus users and dropdown lists.

## Run it on your computer (to try it)

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows   (Mac/Linux: source .venv/bin/activate)
pip install -r requirements.txt
python wsgi.py
```
Open http://127.0.0.1:5000 and log in as **admin / admin123**. It will ask you to set a new password straight away.

## Import the old inquiries sheet

```bash
python -m scripts.import_inquiries "CS-INQUIRIES - RUBAB - MASTER SHEET.xlsx"
```
* The script reads the **RUBAB - 2026** sheet, cleans it, and imports every row with its follow-up history.
* It creates a login for each sales person, with a random temporary password. The passwords are listed in `instance/new_user_passwords.csv`. Hand them out, then **delete that file**.
* `instance/import_report.txt` lists every value it merged or fixed, and any dates it couldn't read. Those dates are kept in the follow-up note.
* To import again from an updated sheet, run `--replace`. Use `--dry-run` to see the report without changing anything.

Sales person mapping (edit `AGENTS` in the script if any of this is wrong): Safia, Farah Ikram, Nageen, Amrah (amra / amraza), Zeeshan Farrukh, Fatima, Muhammad Kashif, Sadaf Naz, Abbas, Gohar (Corporate), Shehbaz, Amjad Ali, and **Rubab Shah as manager**. Rows with the sales person *"Corporate"* stay unassigned.

## Put it online

The app is plain Flask with a single SQLite file, so any host that keeps files on disk will run it.

### Option A: PythonAnywhere (easiest, about USD 5/month "Hacker" plan)
1. Sign up at pythonanywhere.com. Open a **Bash console** and run:
   ```bash
   git clone https://github.com/cafeyadgaar-oss/crm-changansouth.git
   cd crm-changansouth && pip install --user -r requirements.txt
   ```
2. **Web** tab → *Add a new web app* → *Manual configuration* → Python 3.11 or newer.
3. Open the WSGI configuration file and replace its contents with:
   ```python
   import os, sys
   sys.path.insert(0, '/home/YOURNAME/crm-changansouth')
   os.environ['SECRET_KEY'] = 'paste-a-long-random-string-here'
   os.environ['SESSION_COOKIE_SECURE'] = '1'
   from wsgi import app as application
   ```
4. Under **Static files**, add URL `/static/` → directory `/home/YOURNAME/crm-changansouth/crm/static`.
5. Turn on **Force HTTPS**, then click **Reload**. Upload the Excel sheet (Files tab) and run the import command from step 1's console.

### Option B: any Linux VPS (DigitalOcean, Hostinger, a local Pakistani provider)
```bash
pip install -r requirements.txt
SECRET_KEY=... SESSION_COOKIE_SECURE=1 gunicorn -w 3 -b 127.0.0.1:8000 wsgi:app
```
Put nginx in front with a free Let's Encrypt certificate.

### Settings (environment variables)
| Variable | Default | Notes |
|---|---|---|
| `SECRET_KEY` | dev value | **Must** be set to a long random string online |
| `CRM_DATABASE` | `instance/crm.db` | Where the database file lives |
| `SESSION_COOKIE_SECURE` | `0` | Set `1` when served over https |
| `CRM_ADMIN_PASSWORD` | `admin123` | Password for the first admin, used only when the database is created |
| `DEALER_NAME` | `Changan South` | Shown in the header |

### Backups
Everything is in one file: `instance/crm.db`. Copy it every day, for example with a PythonAnywhere scheduled task:
`sqlite3 ~/crm-changansouth/instance/crm.db ".backup ~/backups/crm-$(date +%F).db"`

## Tests
```bash
python tests/test_smoke.py
```
