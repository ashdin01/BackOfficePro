# Seasonal Min/Max, shared with migrate_v96.
SEASON_TABLES = ("""
CREATE TABLE IF NOT EXISTS seasons (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    name     TEXT NOT NULL,
    start_md TEXT NOT NULL,
    end_md   TEXT NOT NULL,
    active   INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1))
)""", """
CREATE TABLE IF NOT EXISTS season_levels (
    season_id INTEGER NOT NULL REFERENCES seasons(id) ON DELETE CASCADE,
    barcode   TEXT    NOT NULL REFERENCES products(barcode) ON DELETE CASCADE,
    min_qty   REAL    NOT NULL DEFAULT 0 CHECK (min_qty >= 0),
    max_qty   REAL    NOT NULL DEFAULT 0 CHECK (max_qty >= 0),
    UNIQUE (season_id, barcode)
)""")

# Today's seasonal Min/Max per product. Dates repeat every year as 'MM-DD', and a
# season may run over New Year. Where seasons overlap, the higher levels win.
# {today} is an SQL expression so that tests can fix the date.
SEASON_NOW_VIEW = """
CREATE VIEW IF NOT EXISTS season_now AS
SELECT l.barcode,
       MAX(l.min_qty) AS min_qty,
       MAX(l.max_qty) AS max_qty,
       GROUP_CONCAT(s.name, ', ') AS season_name
FROM season_levels l
JOIN seasons s ON s.id = l.season_id
WHERE s.active = 1
  AND CASE WHEN s.start_md <= s.end_md
           THEN {today} BETWEEN s.start_md AND s.end_md
           ELSE {today} >= s.start_md OR {today} <= s.end_md END
GROUP BY l.barcode
"""

SCHEMA = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS departments (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    code            TEXT    NOT NULL UNIQUE,
    name            TEXT    NOT NULL,
    active          INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
    no_negative_soh INTEGER NOT NULL DEFAULT 0 CHECK (no_negative_soh IN (0,1))
);

-- Seed must not reference no_negative_soh: this script runs against existing
-- databases BEFORE migrations, where the column does not exist yet (CREATE
-- TABLE IF NOT EXISTS above is a no-op there). migrate_v55 sets the FRESH
-- default instead.
INSERT OR IGNORE INTO departments (code, name) VALUES
    ('FRESH',   'Fresh'),
    ('MEAT',    'Meat'),
    ('SEAFOOD', 'Seafood'),
    ('DELI',    'Deli'),
    ('DAIRY',   'Dairy'),
    ('BAKERY',  'Bakery'),
    ('FROZEN',  'Frozen'),
    ('GROC',    'Grocery'),
    ('LIQ',     'Liquor'),
    ('GM',      'General Merchandise');

CREATE TABLE IF NOT EXISTS suppliers (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    code            TEXT    NOT NULL UNIQUE,
    name            TEXT    NOT NULL,
    contact_name    TEXT,
    phone           TEXT,
    email           TEXT,
    address         TEXT,
    account_number  TEXT,
    payment_terms   TEXT,
    notes           TEXT,
    active          INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
    created_at      DATETIME DEFAULT CURRENT_TIMESTAMP,
    abn             TEXT    DEFAULT '',
    rep_name        TEXT    DEFAULT '',
    rep_phone       TEXT    DEFAULT '',
    order_minimum   REAL    DEFAULT 0   CHECK (order_minimum >= 0),
    email_orders        TEXT    DEFAULT '',
    email_admin         TEXT    DEFAULT '',
    email_accounts      TEXT    DEFAULT '',
    email_rep           TEXT    DEFAULT '',
    online_order        INTEGER NOT NULL DEFAULT 0 CHECK (online_order        IN (0,1)),
    online_order_note   TEXT    DEFAULT '',
    order_days              TEXT    DEFAULT '',
    order_first_monday      INTEGER NOT NULL DEFAULT 0 CHECK (order_first_monday IN (0,1)),
    order_fortnightly_start TEXT    DEFAULT '',
    delivery_days           TEXT    DEFAULT '',
    bank_account_name       TEXT    DEFAULT '',
    bank_bsb                TEXT    DEFAULT '',
    bank_account_number     TEXT    DEFAULT '',
    trades_at_market        INTEGER NOT NULL DEFAULT 0,
    market_placeholder      INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS product_suppliers (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    barcode      TEXT    NOT NULL REFERENCES products(barcode) ON DELETE CASCADE,
    supplier_id  INTEGER NOT NULL REFERENCES suppliers(id)     ON DELETE CASCADE,
    is_default   INTEGER NOT NULL DEFAULT 0,
    supplier_sku TEXT    DEFAULT '',
    pack_qty     INTEGER DEFAULT 1,
    pack_unit    TEXT    DEFAULT 'EA',
    buy_unit     TEXT    NOT NULL DEFAULT 'Carton',
    UNIQUE(barcode, supplier_id)
);

CREATE INDEX IF NOT EXISTS idx_product_suppliers_barcode   ON product_suppliers(barcode);
CREATE INDEX IF NOT EXISTS idx_product_suppliers_supplier  ON product_suppliers(supplier_id);

CREATE TABLE IF NOT EXISTS product_groups (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    department_id INTEGER NOT NULL,
    code          TEXT    NOT NULL,
    name          TEXT    NOT NULL,
    active        INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
    track_use_by  INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (department_id) REFERENCES departments(id) ON DELETE RESTRICT,
    UNIQUE(department_id, code)
);

CREATE TABLE IF NOT EXISTS label_formats (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    name      TEXT    NOT NULL UNIQUE,
    width_mm  INTEGER NOT NULL CHECK (width_mm  > 0),
    height_mm INTEGER NOT NULL CHECK (height_mm > 0),
    active    INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1))
);

INSERT OR IGNORE INTO label_formats (name, width_mm, height_mm) VALUES ('60 x 55 mm', 60, 55);

CREATE TABLE IF NOT EXISTS products (
    barcode         TEXT    PRIMARY KEY,
    base_sku        TEXT,
    plu             TEXT,
    description     TEXT    NOT NULL,
    department_id   INTEGER NOT NULL,
    supplier_id     INTEGER,
    unit            TEXT    DEFAULT 'EA',
    sell_price      REAL    DEFAULT 0    CHECK (sell_price   >= 0),
    cost_price      REAL    DEFAULT 0    CHECK (cost_price   >= 0),
    tax_rate        REAL    DEFAULT 0    CHECK (tax_rate  BETWEEN 0 AND 100),
    reorder_point   REAL    DEFAULT 0    CHECK (reorder_point >= 0),
    reorder_qty     REAL    DEFAULT 0    CHECK (reorder_qty   >= 0),
    reorder_max     REAL    DEFAULT 0    CHECK (reorder_max   >= 0),
    pack_qty        INTEGER DEFAULT 1    CHECK (pack_qty > 0),
    pack_unit       TEXT    DEFAULT 'EA',
    variable_weight INTEGER NOT NULL DEFAULT 0 CHECK (variable_weight IN (0,1)),
    expected        INTEGER NOT NULL DEFAULT 1 CHECK (expected        IN (0,1)),
    active          INTEGER NOT NULL DEFAULT 1 CHECK (active          IN (0,1)),
    created_at      DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at      DATETIME DEFAULT CURRENT_TIMESTAMP,
    brand           TEXT    DEFAULT '',
    sku             TEXT    DEFAULT '',
    supplier_sku    TEXT    DEFAULT '',
    group_id        INTEGER,
    auto_reorder    INTEGER DEFAULT 0    CHECK (auto_reorder IN (0,1)),
    online_available INTEGER NOT NULL DEFAULT 0 CHECK (online_available IN (0,1)),
    online_notes    TEXT,
    order_prep_include INTEGER NOT NULL DEFAULT 0 CHECK (order_prep_include IN (0,1)),
    carton_sku      TEXT    DEFAULT '',
    warehouse_order_include INTEGER NOT NULL DEFAULT 0 CHECK (warehouse_order_include IN (0,1)),
    tare_g          INTEGER NOT NULL DEFAULT 0 CHECK (tare_g >= 0),
    shelf_life_days INTEGER NOT NULL DEFAULT 0 CHECK (shelf_life_days >= 0),
    date_type       TEXT    NOT NULL DEFAULT 'best_before' CHECK (date_type IN ('best_before','use_by','packed_on','baked_on')),
    label_format_id INTEGER REFERENCES label_formats(id) ON DELETE SET NULL,
    ingredients     TEXT    NOT NULL DEFAULT '',
    allergens       TEXT    NOT NULL DEFAULT '',
    country_of_origin TEXT  NOT NULL DEFAULT '',
    FOREIGN KEY (department_id) REFERENCES departments(id)    ON DELETE RESTRICT,
    FOREIGN KEY (supplier_id)   REFERENCES suppliers(id)      ON DELETE SET NULL,
    FOREIGN KEY (group_id)      REFERENCES product_groups(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_products_department ON products(department_id);
CREATE INDEX IF NOT EXISTS idx_products_supplier   ON products(supplier_id);
CREATE INDEX IF NOT EXISTS idx_products_base_sku   ON products(base_sku);

CREATE TABLE IF NOT EXISTS stock_on_hand (
    barcode         TEXT    PRIMARY KEY,
    quantity        REAL    NOT NULL DEFAULT 0,
    last_updated    DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (barcode) REFERENCES products(barcode) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS stock_movements (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    barcode         TEXT    NOT NULL,
    movement_type   TEXT    NOT NULL,
    quantity        REAL    NOT NULL,
    reference       TEXT,
    notes           TEXT,
    created_at      DATETIME DEFAULT CURRENT_TIMESTAMP,
    created_by      TEXT,
    source          TEXT    DEFAULT '',
    old_cost        REAL,
    new_cost        REAL,
    value_delta     REAL,
    unit_price      REAL,
    line_total      REAL,
    tax_rate        REAL,
    FOREIGN KEY (barcode) REFERENCES products(barcode) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_movements_barcode  ON stock_movements(barcode);
CREATE INDEX IF NOT EXISTS idx_movements_type     ON stock_movements(movement_type);
CREATE INDEX IF NOT EXISTS idx_movements_created  ON stock_movements(created_at DESC);

CREATE TABLE IF NOT EXISTS purchase_orders (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    po_number       TEXT    NOT NULL UNIQUE,
    supplier_id     INTEGER NOT NULL,
    status          TEXT    NOT NULL DEFAULT 'DRAFT'
                        CHECK (status IN ('DRAFT','SENT','PARTIAL',
                                          'RECEIVED','CANCELLED',
                                          'REVERSED','CLOSED')),
    po_type         TEXT    NOT NULL DEFAULT 'PO',
    delivery_date   DATE,
    notes           TEXT,
    created_at      DATETIME DEFAULT CURRENT_TIMESTAMP,
    sent_at         DATETIME,
    received_at     DATETIME,
    created_by      TEXT,
    updated_at      DATETIME,
    supplier_invoice_number TEXT DEFAULT '',
    vendor_name     TEXT    NOT NULL DEFAULT '',
    held_open       INTEGER NOT NULL DEFAULT 0,
    market_order    INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (supplier_id) REFERENCES suppliers(id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_po_supplier ON purchase_orders(supplier_id);
CREATE INDEX IF NOT EXISTS idx_po_status   ON purchase_orders(status);

CREATE TABLE IF NOT EXISTS po_lines (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    po_id           INTEGER NOT NULL,
    barcode         TEXT    DEFAULT NULL
                        CHECK (barcode IS NULL OR barcode != ''),
    description     TEXT    NOT NULL,
    ordered_qty     REAL    NOT NULL,
    received_qty    REAL    NOT NULL DEFAULT 0,
    received_weight REAL    NOT NULL DEFAULT 0,
    pack_qty        INTEGER NOT NULL DEFAULT 1,
    unit_cost       REAL    NOT NULL DEFAULT 0,
    notes           TEXT,
    actual_cost     REAL    DEFAULT 0,
    is_promo        INTEGER NOT NULL DEFAULT 0,
    is_note         INTEGER NOT NULL DEFAULT 0,
    sort_order      INTEGER,
    counted_units   INTEGER DEFAULT NULL,
    counted_use_by  DATE    DEFAULT NULL,
    received_units  INTEGER NOT NULL DEFAULT 0,
    buy_unit        TEXT    NOT NULL DEFAULT 'Carton',
    from_phone      INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (po_id)   REFERENCES purchase_orders(id) ON DELETE CASCADE,
    FOREIGN KEY (barcode) REFERENCES products(barcode)   ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_po_lines_po_id   ON po_lines(po_id);
CREATE INDEX IF NOT EXISTS idx_po_lines_barcode ON po_lines(barcode);

CREATE TABLE IF NOT EXISTS product_batches (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    barcode         TEXT    NOT NULL,
    po_line_id      INTEGER,
    received_date   DATE    NOT NULL,
    use_by_date     DATE    NOT NULL,
    qty_received    REAL    NOT NULL,
    resolved        INTEGER NOT NULL DEFAULT 0 CHECK (resolved IN (0,1)),
    created_at      DATETIME DEFAULT CURRENT_TIMESTAMP,
    resolved_at     DATETIME DEFAULT NULL,
    outcome         TEXT    DEFAULT NULL,
    qty_remaining   REAL    DEFAULT NULL,
    FOREIGN KEY (barcode)    REFERENCES products(barcode)  ON DELETE CASCADE,
    FOREIGN KEY (po_line_id) REFERENCES po_lines(id)       ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_batches_use_by  ON product_batches(use_by_date);
CREATE INDEX IF NOT EXISTS idx_batches_barcode ON product_batches(barcode);

CREATE TABLE IF NOT EXISTS barcode_aliases (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    alias_barcode  TEXT    NOT NULL UNIQUE,
    master_barcode TEXT    NOT NULL REFERENCES products(barcode) ON DELETE CASCADE,
    description    TEXT,
    created_at     TEXT    DEFAULT (datetime('now'))
);

-- Alternate selling configurations: case, 6-pack, etc. all drawing from the same
-- base-unit stock pool tracked on master_barcode.
CREATE TABLE IF NOT EXISTS product_selling_units (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    master_barcode TEXT    NOT NULL REFERENCES products(barcode) ON DELETE CASCADE,
    barcode        TEXT    UNIQUE,              -- scannable barcode (optional)
    plu            TEXT,                        -- PLU number (optional)
    label          TEXT    NOT NULL,            -- e.g. "Case (24×375ml)"
    unit_qty       REAL    NOT NULL DEFAULT 1 CHECK (unit_qty   > 0),  -- base units consumed per sale
    sell_price     REAL    NOT NULL DEFAULT 0 CHECK (sell_price >= 0),
    active         INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
    created_at     DATETIME DEFAULT CURRENT_TIMESTAMP,
    packaging_cost REAL    NOT NULL DEFAULT 0,         -- ex GST, per sale (tub, bag, label)
    cost_note      TEXT    NOT NULL DEFAULT ''         -- what the extra cost is for
);
CREATE INDEX IF NOT EXISTS idx_selling_units_master  ON product_selling_units(master_barcode);
CREATE INDEX IF NOT EXISTS idx_selling_units_barcode ON product_selling_units(barcode);

CREATE TABLE IF NOT EXISTS stocktake_sessions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    label           TEXT    NOT NULL,
    department_id   INTEGER,
    group_id        INTEGER,
    supplier_id     INTEGER,
    status          TEXT    NOT NULL DEFAULT 'OPEN'
                        CHECK (status IN ('OPEN','CLOSED')),
    started_at      DATETIME DEFAULT CURRENT_TIMESTAMP,
    closed_at       DATETIME,
    created_by      TEXT,
    notes           TEXT,
    FOREIGN KEY (department_id) REFERENCES departments(id) ON DELETE SET NULL,
    FOREIGN KEY (group_id)      REFERENCES product_groups(id) ON DELETE SET NULL,
    FOREIGN KEY (supplier_id)   REFERENCES suppliers(id)      ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS stocktake_counts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id      INTEGER NOT NULL,
    barcode         TEXT    NOT NULL,
    counted_qty     REAL    NOT NULL DEFAULT 0,
    scanned_at      DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (session_id) REFERENCES stocktake_sessions(id) ON DELETE CASCADE,
    FOREIGN KEY (barcode)    REFERENCES products(barcode) ON DELETE CASCADE,
    UNIQUE(session_id, barcode)
);

CREATE INDEX IF NOT EXISTS idx_stocktake_counts_session ON stocktake_counts(session_id);
CREATE INDEX IF NOT EXISTS idx_stocktake_counts_barcode ON stocktake_counts(barcode);

CREATE TABLE IF NOT EXISTS bundles (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT    NOT NULL,
    description  TEXT    DEFAULT '',
    required_qty INTEGER NOT NULL DEFAULT 4 CHECK (required_qty > 0),
    price        REAL    NOT NULL DEFAULT 0 CHECK (price >= 0),
    active       INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
    created_at   DATETIME DEFAULT CURRENT_TIMESTAMP,
    start_date   TEXT,   -- optional: offered only between these dates, inclusive
    end_date     TEXT
);

CREATE TABLE IF NOT EXISTS bundle_eligible (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    bundle_id   INTEGER NOT NULL,
    barcode     TEXT    NOT NULL,
    description TEXT    DEFAULT '',
    unit_qty    INTEGER DEFAULT 1,
    FOREIGN KEY (bundle_id) REFERENCES bundles(id)       ON DELETE CASCADE,
    FOREIGN KEY (barcode)   REFERENCES products(barcode) ON DELETE CASCADE,
    UNIQUE(bundle_id, barcode)
);

CREATE INDEX IF NOT EXISTS idx_bundle_eligible_bundle ON bundle_eligible(bundle_id);
CREATE INDEX IF NOT EXISTS idx_bundle_eligible_barcode ON bundle_eligible(barcode);

CREATE TABLE IF NOT EXISTS specials (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    start_date    TEXT NOT NULL,
    end_date      TEXT NOT NULL,
    active        INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
    start_done_at TEXT,   -- ticked off: prices changed at the till and on tickets
    end_done_at   TEXT,   -- ticked off: prices changed back
    created_at    DATETIME DEFAULT CURRENT_TIMESTAMP,
    CHECK (end_date >= start_date)
);

CREATE TABLE IF NOT EXISTS special_items (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    special_id    INTEGER NOT NULL,
    barcode       TEXT NOT NULL,
    special_price REAL NOT NULL CHECK (special_price > 0),
    normal_price  REAL,   -- normal sell price and cost (ex GST) when last saved
    cost_price    REAL,   -- before the start date, for later reporting
    FOREIGN KEY (special_id) REFERENCES specials(id) ON DELETE CASCADE,
    FOREIGN KEY (barcode)    REFERENCES products(barcode) ON DELETE CASCADE,
    UNIQUE (special_id, barcode)
);
CREATE INDEX IF NOT EXISTS idx_special_items_barcode ON special_items(barcode);

CREATE TABLE IF NOT EXISTS notes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    note       TEXT NOT NULL,
    due_date   TEXT NOT NULL,
    done_at    TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS plu_barcode_map (
    plu       INTEGER PRIMARY KEY,
    barcode   TEXT    NOT NULL,
    mapped_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS sales_daily (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_date     TEXT    NOT NULL,
    plu           TEXT,
    plu_name      TEXT,
    sub_group     TEXT,
    weight_kg     REAL    DEFAULT 0,
    quantity      REAL    DEFAULT 0,
    nominal_price REAL    DEFAULT 0,
    discount      REAL    DEFAULT 0,
    rounding      REAL    DEFAULT 0,
    sales_dollars REAL    DEFAULT 0,
    sales_pct     REAL    DEFAULT 0,
    imported_at   TEXT    DEFAULT (datetime('now','localtime')),
    UNIQUE(sale_date, plu)
);

CREATE INDEX IF NOT EXISTS idx_sales_daily_plu_date ON sales_daily(plu, sale_date);

CREATE TABLE IF NOT EXISTS users (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    username        TEXT    NOT NULL UNIQUE,
    full_name       TEXT,
    pin             TEXT,
    role            TEXT    NOT NULL DEFAULT 'STAFF'
                        CHECK (role IN ('ADMIN','MANAGER','STAFF')),
    active          INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
    created_at      DATETIME DEFAULT CURRENT_TIMESTAMP,
    rsa_cert_number TEXT,
    rsa_expiry_date DATE
);

INSERT OR IGNORE INTO users (username, full_name, role)
    VALUES ('admin', 'Administrator', 'ADMIN');

CREATE TABLE IF NOT EXISTS settings (
    key             TEXT PRIMARY KEY,
    value           TEXT,
    description     TEXT
);

CREATE TABLE IF NOT EXISTS customers (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    code                TEXT NOT NULL UNIQUE,
    name                TEXT NOT NULL,
    abn                 TEXT DEFAULT '',
    address_line1       TEXT DEFAULT '',
    address_line2       TEXT DEFAULT '',
    suburb              TEXT DEFAULT '',
    state               TEXT DEFAULT '',
    postcode            TEXT DEFAULT '',
    email               TEXT DEFAULT '',
    phone               TEXT DEFAULT '',
    contact_name        TEXT DEFAULT '',
    payment_terms_days  INTEGER NOT NULL DEFAULT 37 CHECK (payment_terms_days >= 0),
    credit_limit        REAL DEFAULT 0              CHECK (credit_limit       >= 0),
    active              INTEGER NOT NULL DEFAULT 1  CHECK (active IN (0,1)),
    notes               TEXT DEFAULT '',
    created_at          TEXT DEFAULT (datetime('now','localtime')),
    updated_at          TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS ar_invoices (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_number  TEXT NOT NULL UNIQUE,
    customer_id     INTEGER NOT NULL,
    invoice_date    TEXT NOT NULL,
    due_date        TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'DRAFT'
                        CHECK (status IN ('DRAFT','SENT','PARTIAL',
                                          'PAID','VOID','OVERDUE')),
    subtotal        REAL NOT NULL DEFAULT 0,
    gst_amount      REAL NOT NULL DEFAULT 0,
    total           REAL NOT NULL DEFAULT 0,
    amount_paid     REAL NOT NULL DEFAULT 0,
    notes           TEXT DEFAULT '',
    created_by      TEXT DEFAULT '',
    exported_to_myob INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT DEFAULT (datetime('now','localtime')),
    updated_at      TEXT DEFAULT (datetime('now','localtime')),
    FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS ar_invoice_lines (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id      INTEGER NOT NULL,
    barcode         TEXT DEFAULT NULL CHECK (barcode IS NULL OR barcode != ''),
    description     TEXT NOT NULL,
    quantity        REAL NOT NULL DEFAULT 1  CHECK (quantity    > 0),
    unit_price      REAL NOT NULL DEFAULT 0  CHECK (unit_price  >= 0),
    discount_pct    REAL NOT NULL DEFAULT 0  CHECK (discount_pct BETWEEN 0 AND 100),
    gst_rate        REAL NOT NULL DEFAULT 10 CHECK (gst_rate     BETWEEN 0 AND 100),
    line_subtotal   REAL NOT NULL DEFAULT 0,
    line_gst        REAL NOT NULL DEFAULT 0,
    line_total      REAL NOT NULL DEFAULT 0,
    FOREIGN KEY (invoice_id) REFERENCES ar_invoices(id) ON DELETE CASCADE,
    FOREIGN KEY (barcode)    REFERENCES products(barcode) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS ar_payments (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id      INTEGER NOT NULL,
    customer_id     INTEGER NOT NULL,
    payment_date    TEXT NOT NULL,
    amount          REAL NOT NULL,
    method          TEXT NOT NULL DEFAULT 'EFT',
    reference       TEXT DEFAULT '',
    notes           TEXT DEFAULT '',
    created_at      TEXT DEFAULT (datetime('now','localtime')),
    payment_ref     TEXT UNIQUE,
    FOREIGN KEY (invoice_id)  REFERENCES ar_invoices(id)  ON DELETE RESTRICT,
    FOREIGN KEY (customer_id) REFERENCES customers(id)    ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS ar_credit_notes (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    credit_note_number  TEXT NOT NULL UNIQUE,
    customer_id         INTEGER NOT NULL,
    invoice_id          INTEGER DEFAULT NULL,
    date                TEXT NOT NULL,
    status              TEXT NOT NULL DEFAULT 'DRAFT'
                            CHECK (status IN ('DRAFT','SENT','APPLIED','VOID')),
    subtotal            REAL NOT NULL DEFAULT 0,
    gst_amount          REAL NOT NULL DEFAULT 0,
    total               REAL NOT NULL DEFAULT 0,
    reason              TEXT DEFAULT '',
    created_at          TEXT DEFAULT (datetime('now','localtime')),
    FOREIGN KEY (customer_id) REFERENCES customers(id)   ON DELETE RESTRICT,
    FOREIGN KEY (invoice_id)  REFERENCES ar_invoices(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_ar_invoices_customer   ON ar_invoices(customer_id);
CREATE INDEX IF NOT EXISTS idx_ar_invoices_status     ON ar_invoices(status);
CREATE INDEX IF NOT EXISTS idx_ar_invoice_lines_inv   ON ar_invoice_lines(invoice_id);
CREATE INDEX IF NOT EXISTS idx_ar_payments_invoice    ON ar_payments(invoice_id);
CREATE INDEX IF NOT EXISTS idx_ar_payments_customer   ON ar_payments(customer_id);
CREATE INDEX IF NOT EXISTS idx_ar_credit_notes_cust   ON ar_credit_notes(customer_id);
CREATE INDEX IF NOT EXISTS idx_ar_credit_notes_invoice ON ar_credit_notes(invoice_id);

INSERT OR IGNORE INTO settings (key, value, description) VALUES
    ('store_name',          'My Supermarket', 'Store trading name'),
    ('store_address',       '',               'Store address'),
    ('store_phone',         '',               'Store phone number'),
    ('store_abn',           '',               'Australian Business Number'),
    ('gst_rate',            '10.0',           'Default GST rate percentage'),
    ('currency',            'AUD',            'Currency code'),
    ('po_prefix',           'PO',             'Purchase order number prefix'),
    ('po_next_number',      '1',              'Next PO sequence number'),
    ('hold_prefix',         'HLD',            'POS held-sale reference prefix'),
    ('hold_next_number',    '1',              'Next POS held-sale sequence number'),
    ('po_pdf_path',         '',               'Folder path for exported PO PDFs'),
    ('ar_next_invoice_number', '1',           'Next AR invoice sequence number'),
    ('ar_next_credit_number',  '1',           'Next AR credit note sequence number'),
    ('ar_invoice_pdf_path', '',               'Folder path for exported invoice PDFs')
ON CONFLICT(key) DO NOTHING;

-- Owned exclusively by the migration system.  Not in settings so that a bulk
-- DELETE FROM settings cannot destroy the version marker.
CREATE TABLE IF NOT EXISTS db_meta (
    version INTEGER NOT NULL DEFAULT 1
);
-- Seed only when the table is empty: db_meta has no unique constraint, so
-- INSERT OR IGNORE would append a duplicate row on every startup.
-- Seeded at 54 (not 55) so migrate_v55 also runs once on fresh installs:
-- this script cannot set departments.no_negative_soh defaults itself, since
-- it executes against pre-v55 databases where the column does not exist yet.
-- migrate_v55 is replay-safe (guarded ALTER, idempotent backfill).
INSERT INTO db_meta (version) SELECT 54 WHERE NOT EXISTS (SELECT 1 FROM db_meta);

CREATE TABLE IF NOT EXISTS bank_csv_profiles (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL UNIQUE,
    delimiter       TEXT NOT NULL DEFAULT ',',
    has_header      INTEGER NOT NULL DEFAULT 1,
    skip_rows       INTEGER NOT NULL DEFAULT 0,
    amount_type     TEXT NOT NULL DEFAULT 'signed',
    col_date        INTEGER,
    col_amount      INTEGER,
    col_debit       INTEGER,
    col_credit      INTEGER,
    col_description INTEGER,
    col_reference   INTEGER,
    col_balance     INTEGER,
    date_format     TEXT NOT NULL DEFAULT '%d/%m/%Y',
    created_at      TEXT DEFAULT (datetime('now','localtime')),
    updated_at      TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS bank_transactions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id      INTEGER NOT NULL,
    import_batch    TEXT NOT NULL,
    txn_date        TEXT NOT NULL,
    amount          REAL NOT NULL,
    description     TEXT NOT NULL DEFAULT '',
    reference       TEXT DEFAULT '',
    balance         REAL,
    status          TEXT NOT NULL DEFAULT 'UNMATCHED'
                        CHECK (status IN ('UNMATCHED','MATCHED','IGNORED')),
    invoice_id      INTEGER,
    payment_id      INTEGER,
    created_at      TEXT DEFAULT (datetime('now','localtime')),
    FOREIGN KEY (profile_id) REFERENCES bank_csv_profiles(id) ON DELETE RESTRICT,
    FOREIGN KEY (invoice_id) REFERENCES ar_invoices(id)       ON DELETE SET NULL,
    FOREIGN KEY (payment_id) REFERENCES ar_payments(id)       ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_bank_txn_batch   ON bank_transactions(import_batch);
CREATE INDEX IF NOT EXISTS idx_bank_txn_status  ON bank_transactions(status);
CREATE INDEX IF NOT EXISTS idx_bank_txn_profile ON bank_transactions(profile_id);

CREATE TABLE IF NOT EXISTS po_charges (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    po_id           INTEGER NOT NULL REFERENCES purchase_orders(id) ON DELETE CASCADE,
    charge_type     TEXT NOT NULL DEFAULT 'OTHER'
                        CHECK (charge_type IN ('FREIGHT','FUEL_LEVY','ROUNDING','OTHER')),
    description     TEXT NOT NULL DEFAULT '',
    tax_rate        REAL NOT NULL DEFAULT 0 CHECK (tax_rate BETWEEN 0 AND 100),
    amount_inc_tax  REAL NOT NULL DEFAULT 0
                        CHECK (amount_inc_tax >= 0 OR charge_type = 'ROUNDING')
);
CREATE INDEX IF NOT EXISTS idx_po_charges_po ON po_charges(po_id);

CREATE TABLE IF NOT EXISTS market_invoices (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    client_ref      TEXT    NOT NULL UNIQUE,   -- made on the phone; stops a resend booking twice
    po_id           INTEGER NOT NULL REFERENCES purchase_orders(id) ON DELETE CASCADE,
    supplier_id     INTEGER NOT NULL,
    vendor_name     TEXT    NOT NULL DEFAULT '',
    invoice_number  TEXT    NOT NULL DEFAULT '',
    invoice_total   REAL    NOT NULL,
    entered_total   REAL    NOT NULL,
    mismatch_reason TEXT    NOT NULL DEFAULT '',
    created_at      DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS market_invoice_lines (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id   INTEGER NOT NULL REFERENCES market_invoices(id) ON DELETE CASCADE,
    barcode      TEXT,                      -- NULL: not yet a product
    description  TEXT    NOT NULL,
    cartons      REAL    NOT NULL,
    carton_size  REAL    NOT NULL,
    basis        TEXT    NOT NULL CHECK (basis IN ('kg','ea')),
    carton_price REAL    NOT NULL,
    unit_cost    REAL    NOT NULL,
    old_cost     REAL,
    old_sell     REAL,
    new_sell     REAL,                      -- NULL: sell price left alone
    buy_unit     TEXT    NOT NULL DEFAULT 'Carton'
);

CREATE TABLE IF NOT EXISTS pos_sales (
    reference       TEXT    PRIMARY KEY,
    sale_date       TEXT    NOT NULL,
    operator        TEXT    NOT NULL DEFAULT '',
    received_at     TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    payment_method  TEXT,
    subtotal        REAL,
    gst_amount      REAL,
    total           REAL,
    sold_at         TEXT,
    item_count      INTEGER
);

-- POS cash refund ledger. Its own reference is the idempotency gate (a retry
-- of the same refund is a no-op, same pattern as pos_sales); original_reference
-- links back to the sale being refunded so a refund can never be validated
-- against anything but that sale's own recorded stock_movements.
CREATE TABLE IF NOT EXISTS pos_refunds (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    reference          TEXT NOT NULL UNIQUE,
    original_reference TEXT NOT NULL REFERENCES pos_sales(reference),
    refund_date        TEXT NOT NULL,
    operator           TEXT NOT NULL DEFAULT '',
    received_at        TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    subtotal           REAL,
    gst_amount         REAL,
    total              REAL
);
CREATE INDEX IF NOT EXISTS idx_pos_refunds_original ON pos_refunds(original_reference);

CREATE TABLE IF NOT EXISTS pos_refund_lines (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    refund_id  INTEGER NOT NULL REFERENCES pos_refunds(id),
    barcode    TEXT NOT NULL,
    qty        REAL NOT NULL,
    line_total REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pos_refund_lines_refund ON pos_refund_lines(refund_id);

-- POS refunds with no original sale to link to (customer has no receipt).
CREATE TABLE IF NOT EXISTS pos_open_refunds (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    reference      TEXT NOT NULL UNIQUE,
    refund_date    TEXT NOT NULL,
    operator       TEXT NOT NULL DEFAULT '',
    payment_method TEXT NOT NULL,
    reason         TEXT NOT NULL,
    restocked      INTEGER NOT NULL,
    received_at    TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    subtotal       REAL,
    gst_amount     REAL,
    total          REAL
);

-- POS suspend/resume ("hold sale"): RetailPOSPro terminals share no local
-- datastore, so BackOfficePro is the cross-terminal source of truth for
-- sales that have been parked mid-transaction and not yet completed.
CREATE TABLE IF NOT EXISTS held_sales (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    reference      TEXT    NOT NULL UNIQUE,
    terminal_id    TEXT    NOT NULL,
    operator       TEXT    NOT NULL DEFAULT '',
    status         TEXT    NOT NULL DEFAULT 'OPEN'
                       CHECK (status IN ('OPEN','RESUMED','VOIDED')),
    note           TEXT    NOT NULL DEFAULT '',
    subtotal       REAL    NOT NULL DEFAULT 0,
    gst_amount     REAL    NOT NULL DEFAULT 0,
    total          REAL    NOT NULL DEFAULT 0,
    item_count     INTEGER NOT NULL DEFAULT 0,
    created_at     TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    resumed_at     TEXT,
    resumed_by_terminal TEXT,
    voided_at      TEXT
);
CREATE INDEX IF NOT EXISTS idx_held_sales_status ON held_sales(status);

CREATE TABLE IF NOT EXISTS held_sale_lines (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    held_sale_id   INTEGER NOT NULL REFERENCES held_sales(id) ON DELETE CASCADE,
    barcode        TEXT    NOT NULL,
    description    TEXT    NOT NULL,
    qty            REAL    NOT NULL,
    unit_price     REAL    NOT NULL,
    tax_rate       REAL    NOT NULL DEFAULT 10.0,
    price_reason   TEXT    NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_held_sale_lines_parent ON held_sale_lines(held_sale_id);

-- Tracks every attempted daily ATRIA sales import (including zero-sale days,
-- e.g. store closed), so the startup catch-up sync knows which of the last
-- N days are genuinely already handled vs never attempted.
CREATE TABLE IF NOT EXISTS atria_import_log (
    sale_date       TEXT    PRIMARY KEY,
    imported_at     TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    row_count       INTEGER NOT NULL DEFAULT 0,
    status          TEXT    NOT NULL DEFAULT 'OK' CHECK (status IN ('OK', 'ERROR')),
    error_message   TEXT,
    unmatched_count INTEGER NOT NULL DEFAULT 0
);

-- Hourly customer/sales figures from the ATRIA Customer Movement report
-- (sales_dollars are GST-inclusive). Only hours with activity are stored.
CREATE TABLE IF NOT EXISTS sales_hourly (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_date          TEXT    NOT NULL,
    hour               INTEGER NOT NULL,
    customers          INTEGER NOT NULL,
    sales_dollars      REAL    NOT NULL,
    items_per_customer REAL,
    sales_per_customer REAL,
    imported_at        TEXT DEFAULT (datetime('now', 'localtime')),
    UNIQUE (sale_date, hour)
);
CREATE INDEX IF NOT EXISTS idx_sales_hourly_date ON sales_hourly(sale_date);

CREATE TABLE IF NOT EXISTS atria_hourly_import_log (
    sale_date     TEXT PRIMARY KEY,
    imported_at   TEXT DEFAULT (datetime('now', 'localtime')),
    row_count     INTEGER,
    customers     INTEGER,
    sales_dollars REAL,
    status        TEXT,
    error_message TEXT
);

-- Weather forecast as issued on each day, kept so it can later be compared with
-- what sold (and with what the weather turned out to be).
CREATE TABLE IF NOT EXISTS weather_forecasts (
    issued_date   TEXT NOT NULL,
    forecast_date TEXT NOT NULL,
    temp_max      REAL,
    temp_min      REAL,
    rain_mm       REAL,
    symbol        TEXT,
    fetched_at    TEXT NOT NULL,
    PRIMARY KEY (issued_date, forecast_date)
);

-- Kit / hamper recipes (parent = the finished hamper product) and the log of
-- assembly runs. A build consumes components and produces parent stock in one
-- transaction; sales then only ever touch the parent's own stock_on_hand.
CREATE TABLE IF NOT EXISTS kit_components (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    parent_barcode    TEXT NOT NULL,
    component_barcode TEXT NOT NULL,
    qty               REAL NOT NULL DEFAULT 1 CHECK (qty > 0),
    FOREIGN KEY (parent_barcode)    REFERENCES products(barcode) ON DELETE CASCADE,
    FOREIGN KEY (component_barcode) REFERENCES products(barcode) ON DELETE RESTRICT,
    UNIQUE (parent_barcode, component_barcode),
    CHECK (parent_barcode != component_barcode)
);
CREATE INDEX IF NOT EXISTS idx_kit_components_parent    ON kit_components(parent_barcode);
CREATE INDEX IF NOT EXISTS idx_kit_components_component ON kit_components(component_barcode);

CREATE TABLE IF NOT EXISTS kit_builds (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    parent_barcode TEXT NOT NULL,
    qty            REAL NOT NULL CHECK (qty != 0),
    unit_cost      REAL,
    notes          TEXT DEFAULT '',
    created_by     TEXT DEFAULT '',
    created_at     DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (parent_barcode) REFERENCES products(barcode) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS idx_kit_builds_parent ON kit_builds(parent_barcode);

CREATE TABLE IF NOT EXISTS migration_log (
    version     INTEGER PRIMARY KEY,
    applied_at  TEXT    NOT NULL,
    description TEXT    NOT NULL DEFAULT '',
    checksum    TEXT    NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS audit_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    entity      TEXT NOT NULL,
    entity_key  TEXT NOT NULL,
    field       TEXT NOT NULL,
    old_value   TEXT,
    new_value   TEXT,
    changed_by  TEXT NOT NULL DEFAULT '',
    changed_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_audit_entity     ON audit_log(entity, entity_key);
CREATE INDEX IF NOT EXISTS idx_audit_changed_at ON audit_log(changed_at DESC);
"""

SCHEMA += "".join(f"{statement};\n" for statement in SEASON_TABLES)
SCHEMA += SEASON_NOW_VIEW.format(today="strftime('%m-%d','now','localtime')") + ";\n"
