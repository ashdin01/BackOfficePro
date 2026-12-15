# Purchase order statuses
PO_STATUS_DRAFT     = 'DRAFT'
PO_STATUS_SENT      = 'SENT'
PO_STATUS_PARTIAL   = 'PARTIAL'
PO_STATUS_RECEIVED  = 'RECEIVED'
PO_STATUS_CANCELLED = 'CANCELLED'
PO_STATUS_REVERSED  = 'REVERSED'
PO_STATUS_CLOSED    = 'CLOSED'   # Final status: order closed and archived

PO_STATUSES = [
    PO_STATUS_DRAFT,
    PO_STATUS_SENT,
    PO_STATUS_PARTIAL,
    PO_STATUS_RECEIVED,
    PO_STATUS_CANCELLED,
    PO_STATUS_REVERSED,
    PO_STATUS_CLOSED,
]

# Purchase order types
PO_TYPE_PO = 'PO'   # Normal purchase order
PO_TYPE_RO = 'RO'   # Credit / Return order
PO_TYPE_IO = 'IO'   # Invoice Only

PO_TYPES = {
    PO_TYPE_PO: 'Purchase Order',
    PO_TYPE_RO: 'Credit / Return',
    PO_TYPE_IO: 'Invoice Only',
}

PO_DOC_TITLES = {
    PO_TYPE_PO: 'PURCHASE ORDER',
    PO_TYPE_RO: 'CREDIT REQUEST',
    PO_TYPE_IO: 'INVOICE ONLY',
}

# PO receiving — additional charge types (freight, fuel levy, rounding, etc.)
PO_CHARGE_TYPE_FREIGHT   = 'FREIGHT'
PO_CHARGE_TYPE_FUEL_LEVY = 'FUEL_LEVY'
PO_CHARGE_TYPE_ROUNDING  = 'ROUNDING'   # only charge type allowed a negative amount
PO_CHARGE_TYPE_OTHER     = 'OTHER'

PO_CHARGE_TYPES = {
    PO_CHARGE_TYPE_FREIGHT:   'Freight',
    PO_CHARGE_TYPE_FUEL_LEVY: 'Fuel Levy',
    PO_CHARGE_TYPE_ROUNDING:  'Rounding',
    PO_CHARGE_TYPE_OTHER:     'Other',
}

# Stocktake statuses
STOCKTAKE_OPEN      = 'OPEN'
STOCKTAKE_CLOSED    = 'CLOSED'
STOCKTAKE_CANCELLED = 'CANCELLED'

# User roles
ROLE_ADMIN   = 'ADMIN'
ROLE_MANAGER = 'MANAGER'
ROLE_STAFF   = 'STAFF'

# Stock movement types — user-selectable (shown in dropdowns)
MOVE_RECEIPT        = 'RECEIPT'
MOVE_ADJUSTMENT_IN  = 'ADJUSTMENT_IN'
MOVE_RETURN         = 'RETURN'
MOVE_SALE           = 'SALE'
MOVE_WASTAGE        = 'WASTAGE'
MOVE_ADJUSTMENT_OUT = 'ADJUSTMENT_OUT'
MOVE_SHRINKAGE      = 'SHRINKAGE'

# Stock movement types — system-generated (not shown in dropdowns)
MOVE_REVERSAL  = 'REVERSAL'
MOVE_STOCKTAKE = 'STOCKTAKE'
MOVE_REVALUE   = 'REVALUE'
MOVE_ASSEMBLY_IN  = 'ASSEMBLY_IN'    # kit built (or component returned by a break-down)
MOVE_ASSEMBLY_OUT = 'ASSEMBLY_OUT'   # components consumed by a build (or kit broken down)

# Dropdown list for stock adjustment screens — must stay in sync with MOVE_* constants above
MOVE_TYPES = [
    MOVE_RECEIPT,
    MOVE_ADJUSTMENT_IN,
    MOVE_RETURN,
    MOVE_SALE,
    MOVE_WASTAGE,
    MOVE_ADJUSTMENT_OUT,
    MOVE_SHRINKAGE,
]

# Units
UNITS = ['ea', 'kg', 'l', 'pk', 'ctn', 'g', 'ml', 'Bunch']          # product unit of measure
PACK_UNITS = UNITS                                                  # what is inside a pack
NO_BUY_UNIT = '-'                                                 # no unit type
BUY_UNITS = [NO_BUY_UNIT, 'Carton', 'Each', 'Box', 'Crate', 'Pack', 'Tray', 'Punnet', 'Bag', 'Bin',   # unit type
             'Bunch', 'Half-Dec', 'Dec']
BUY_UNIT_FIXED_SIZE = {'Half-Dec': 5, 'Dec': 10}
BUY_UNIT_PLURALS = {'Box': 'Boxes', 'Bunch': 'Bunches', 'Each': 'Each'}
DEFAULT_BUY_UNIT = 'Carton'
SINGLE_ITEM_BUY_UNITS = (NO_BUY_UNIT, DEFAULT_BUY_UNIT, 'Each')   # a pack of 1 of these is just one item

# Gross profit thresholds (percentage)
# Lock the app and return to the login screen after this long with no activity.
# 0 turns the automatic lock off.
IDLE_LOCK_MINUTES = 30

GP_WARN_THRESHOLD = 30.0   # at or above → good (green)
GP_BAD_THRESHOLD  = 15.0   # below this  → bad  (red); between → warning (orange)

# How far ahead the home-screen "Upcoming Tasks" panel looks — shared by RSA
# cert expiry (1 month notice) and approaching PO deliveries, so both stay in sync.
UPCOMING_TASKS_WINDOW_DAYS = 30

# Separate, much shorter window for use-by/best-before batch alerts — fresh
# lines (produce, dairy, deli) turn over in days, not weeks, so a 30-day
# heads-up would flag half the fresh department constantly and bury the
# genuinely urgent ones.
BATCH_EXPIRY_WARNING_DAYS = 5


# What happened to a use-by batch when it was handled (product_batches.outcome).
# REVERSED is set automatically when the receipt it came from is undone.
BATCH_OUTCOMES = [
    ("SOLD_THROUGH", "Sold through"),
    ("MARKED_DOWN",  "Marked down"),
    ("WRITTEN_OFF",  "Written off"),
    ("OTHER",        "Other"),
]
BATCH_OUTCOME_REVERSED = "REVERSED"
# Set automatically once enough later orders have replaced a batch (never by hand).
BATCH_OUTCOME_AUTO_CLEARED = "AUTO_CLEARED"
BATCH_AUTO_CLEAR_LATER_POS = 2

# The single supplier used for one-off cash sellers; the seller's name is typed
# per order into purchase_orders.vendor_name.
CASH_SUPPLIER_CODE = 'CASH'
