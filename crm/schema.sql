-- Changan South CRM database schema (SQLite)
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    username        TEXT NOT NULL UNIQUE COLLATE NOCASE,
    full_name       TEXT NOT NULL,
    password_hash   TEXT NOT NULL,
    role            TEXT NOT NULL CHECK (role IN ('admin', 'manager', 'agent')),
    active          INTEGER NOT NULL DEFAULT 1,
    must_change_pw  INTEGER NOT NULL DEFAULT 1,
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Dropdown values that admins can edit: vehicle, source, city, customer_type,
-- payment_mode, profession, nature_of_work, campaign, lost_reason, color, bank
CREATE TABLE IF NOT EXISTS options (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    category  TEXT NOT NULL,
    value     TEXT NOT NULL,
    sort      INTEGER NOT NULL DEFAULT 100,
    active    INTEGER NOT NULL DEFAULT 1,
    UNIQUE (category, value)
);

CREATE TABLE IF NOT EXISTS leads (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_no             TEXT UNIQUE,
    inquiry_date        TEXT NOT NULL,              -- YYYY-MM-DD
    customer_type       TEXT,
    customer_name       TEXT NOT NULL,
    phone1              TEXT NOT NULL,
    phone2              TEXT,
    email               TEXT,
    city                TEXT,
    nature_of_work      TEXT,
    profession          TEXT,
    dob                 TEXT,
    existing_vehicle    TEXT,
    competitor_vehicle  TEXT,
    vehicle             TEXT,
    sources             TEXT,                       -- comma separated, e.g. "Board Call, WhatsApp - Chatbot"
    campaign            TEXT,
    payment_mode        TEXT,
    purchase_plan       TEXT,
    temperature         TEXT,                       -- Hot / Warm / Cold
    stage               TEXT NOT NULL DEFAULT 'Open',
    status_remarks      TEXT,
    remarks             TEXT,
    lost_reason         TEXT,
    assigned_to         INTEGER REFERENCES users(id),
    next_followup       TEXT,                       -- YYYY-MM-DD
    test_drive          INTEGER NOT NULL DEFAULT 0,
    test_drive_date     TEXT,
    dms_inquiry_no      TEXT,
    imported            INTEGER NOT NULL DEFAULT 0,
    created_by          INTEGER REFERENCES users(id),
    created_at          TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at          TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_leads_phone1   ON leads(phone1);
CREATE INDEX IF NOT EXISTS idx_leads_assigned ON leads(assigned_to);
CREATE INDEX IF NOT EXISTS idx_leads_stage    ON leads(stage);
CREATE INDEX IF NOT EXISTS idx_leads_date     ON leads(inquiry_date);
CREATE INDEX IF NOT EXISTS idx_leads_next     ON leads(next_followup);

CREATE TABLE IF NOT EXISTS followups (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id     INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    fu_date     TEXT,                               -- YYYY-MM-DD the contact happened
    channel     TEXT,                               -- Call / WhatsApp / Visit / SMS / Email
    note        TEXT,
    user_id     INTEGER REFERENCES users(id),
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_fu_lead ON followups(lead_id);

-- Provisional Booking Order -> invoice -> delivery
CREATE TABLE IF NOT EXISTS bookings (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    pbo_no           TEXT UNIQUE,
    lead_id          INTEGER REFERENCES leads(id),
    customer_name    TEXT NOT NULL,
    phone            TEXT,
    cnic             TEXT,
    booking_date     TEXT NOT NULL,
    vehicle          TEXT NOT NULL,
    variant          TEXT,
    color            TEXT,
    payment_mode     TEXT,                          -- Individual / Corporate / Bank / Government ...
    bank_name        TEXT,
    price            REAL,
    amount_received  REAL,
    status           TEXT NOT NULL DEFAULT 'Unreleased',   -- Unreleased / Released / Cancelled
    released_date    TEXT,
    invoice_no       TEXT,
    invoice_date     TEXT,
    chassis_no       TEXT,
    engine_no        TEXT,
    delivery_date    TEXT,
    delivered        INTEGER NOT NULL DEFAULT 0,
    remarks          TEXT,
    salesperson_id   INTEGER REFERENCES users(id),
    created_by       INTEGER REFERENCES users(id),
    created_at       TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at       TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_bk_date ON bookings(booking_date);

CREATE TABLE IF NOT EXISTS targets (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    year     INTEGER NOT NULL,
    month    INTEGER NOT NULL,
    vehicle  TEXT NOT NULL,
    target   INTEGER NOT NULL DEFAULT 0,
    UNIQUE (year, month, vehicle)
);

CREATE TABLE IF NOT EXISTS activity (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER REFERENCES users(id),
    entity     TEXT,
    entity_id  INTEGER,
    action     TEXT,
    detail     TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
