# BackOfficePro — User Guide

## Contents

1. [Overview](#overview)
2. [Getting Started](#getting-started)
3. [Navigating the App](#navigating-the-app)
4. [Home Dashboard](#home-dashboard)
5. [Products](#products)
6. [Suppliers](#suppliers)
7. [Departments](#departments)
8. [Purchase Orders](#purchase-orders)
9. [Reports](#reports)
10. [Stocktake](#stocktake)
11. [Stock Adjust](#stock-adjust)
12. [Settings](#settings)
13. [Backup & Restore](#backup--restore)
14. [User Roles & Permissions](#user-roles--permissions)
15. [Keyboard Reference](#keyboard-reference)

---

## Overview

BackOfficePro is a desktop back-office management system for supermarkets and grocery stores. It manages products, suppliers, departments, purchase orders, stock levels, stocktakes, sales data, and reporting — all stored in a local SQLite database.

---

## Getting Started

### First Launch

On first launch, the app will prompt you to create a 4-digit PIN for the **Admin** account before it opens. Choose a PIN you will remember — this is required every time you log in as Admin.

### Logging In

1. The login screen shows all active user accounts.
2. Click your name to select it (it will highlight blue).
3. Type your 4-digit PIN and press **Enter** or click **Login**.

**Lockout:** After 5 incorrect PIN attempts, the account is locked for 30 seconds. Wait for the countdown to expire before trying again.

---

## Navigating the App

The left sidebar lists all main sections. Click a button or use the keyboard shortcuts below (these work whenever focus is **not** inside a text field):

| Key | Section |
|-----|---------|
| `H` | Home |
| `P` | Products |
| `S` | Suppliers |
| `D` | Departments |
| `O` | Purchase Orders |
| `R` | Reports |
| `K` | Stocktake |
| `A` | Stock Adjust |
| `Esc` | Home |

The sidebar also shows your logged-in name and role, a **Lock** button to return to the login screen, backup controls, and a Settings button (Admin/Manager only).

**Automatic lock:** after 30 minutes with no mouse or keyboard use, BackOfficePro locks itself and returns to the login screen, the same as pressing **Lock**. Any open dialog is dismissed and other open windows (a purchase order, a product) are hidden. If the same person signs back in they come back exactly as left; if someone else signs in those windows are closed. Anything typed into a dialog that was open and not saved is lost.

---

## Home Dashboard

The Home screen gives a live snapshot of the store at a glance.

### System Health

Under the stat cards, **System health** says whether the things that protect and feed the shop are still working. When all is well it's one green line. When something needs attention it lists what, in plain words, worst first. Click **Show all** to see every check.

| Check | Goes amber / red when |
|-------|-----------------------|
| **Backup on this PC** | no backup for over a day / over three days |
| **USB backup** | not copied for 3 days / 7 days, or the last copy failed (only if you've set a USB folder) |
| **Offsite backup (OneDrive)** | not set up, or not copied for 2 days / 7 days, or the last copy failed |
| **Sales import** | yesterday's sales aren't in by 9am / are two or more days behind, or the import failed |
| **Tills** | no sale received from a till for 3 days |
| **Daily sales email** | none sent for 3 days (only if switched on) |
| **Disk space** | under 5 GB / under 1 GB free |
| **Till and mobile connection** | the API isn't running, so tills and the mobile app can't connect |

The daily sales email also carries a short line at the top: "everything is working", or what needs attention. That way a problem reaches you even if nobody looks at the Home screen.

### Stat Cards

| Card | What it shows |
|------|--------------|
| **Today's Sales** | Total sales dollars imported for today |
| **Open Purchase Orders** | Count of POs with DRAFT or SENT status |
| **Low Stock Items** | Products at or below their reorder point |
| **Active Products** | Total active products in the database |

Cards refresh automatically every 60 seconds.

### Weather

The next nine days' forecast sits beside **System health**. Switch it on under **Settings > Weather** with the shop's latitude and longitude and a contact (MET Norway, the free source, requires one with each request). Each day's forecast is saved in the database.

### Import Sales

The **Upcoming Tasks** list has a **Print use-by list** button: a PDF of the use-by items listed there, saved to Downloads and opened ready to print.

The **Import Sales** button, at the bottom of the Home screen, lets you load daily PLU sales files (CSV or PDF) exported from your POS system.

- Click **⬆ Import Sales** and select one or more files.
- A flashing amber asterisk (✱) appears next to the label when today's sales have not yet been imported.
- The status line shows the date of the last import and warns (in orange) if it is more than one day old.

### Quick Navigation

Buttons at the bottom of the Home screen jump directly to Products, Suppliers, Purchase Orders, and Reports. The keyboard shortcut for each section is shown in the button label (e.g. `[P]`, `[S]`).

---

## Products

**Access:** All roles.

The Products screen lists every product in the database with its barcode, PLU, description, brand, department, supplier, unit, sell price, cost price, stock on hand, and status.

### Searching

The search bar at the top filters by barcode, PLU, description, brand, supplier, or department as you type (500 ms debounce). Press `/` to jump back to the search bar at any time. Press **Enter** in the search bar to move focus to the table.

Press **Esc** in the search bar to clear the search and return to the Home screen.

### Show Inactive

Tick **Show Inactive** to include inactive products in the list. Inactive products that still have non-zero stock are always shown (highlighted orange) regardless of this setting.

### Colour Coding

| Colour | Meaning |
|--------|---------|
| Orange row | Inactive product with stock on hand — needs attention |
| Green barcode text | Temporary barcode (starts with `TEMP-`) — update when the real barcode is available |
| Green stock number | 4 or more units on hand |
| Orange stock number | 0–3 units on hand |
| Red stock number | Negative stock |

### Adding a Product

Click **Add Product** or press `N`. Fill in at minimum: barcode (or use the auto-generated TEMP barcode), description, department, sell price, and cost price. Save to add the product to the database.

### Editing a Product

Double-click any row (or select and press **Enter**) to open the edit form. All fields can be updated. Deactivating a product sets its status to INACTIVE; it will still appear if it has stock on hand.

### Exporting

Click **⬇ Export CSV** to save the currently visible product list to a CSV file.

---

## Suppliers

**Access:** Admin / Manager only.

Manage the suppliers your store orders stock from.

- **Add Supplier** — opens a form for name, contact details, and email address.
- **Edit Supplier** — double-click a row to edit.
- Suppliers are referenced in Products and Purchase Orders.

---

## Departments

**Access:** Admin / Manager only.

Departments group products for reporting and organisation. Each department can belong to a **Group** (a higher-level category).

- **Add / Edit Department** — name and assign to a group.
- **Add / Edit Group** — top-level category name.

---

## Purchase Orders

**Access:** Admin / Manager only.

### PO Statuses

| Status | Meaning |
|--------|---------|
| **DRAFT** | Created but not yet sent to supplier |
| **SENT** | Order sent to supplier, awaiting delivery |
| **PARTIAL** | Some items received, others still outstanding |
| **RECEIVED** | All items received (or PO closed) |
| **CANCELLED** | Order cancelled |

### Active Orders Tab

Shows all DRAFT, SENT, PARTIAL and RECEIVED purchase orders: everything not yet closed or cancelled.

An order moves through DRAFT → SENT → PARTIAL or RECEIVED → CLOSED.

**Actions:**

| Button | Shortcut | What it does |
|--------|----------|-------------|
| ＋ New PO | `Ctrl+N` | Create a new purchase order |
| 📋 Open PO | `Ctrl+O` | Open/edit the selected PO |
| 📦 Receive PO | `Ctrl+R` | Record stock received against a SENT or PARTIAL PO |
| ✕ Cancel PO | — | Cancel a PO that has had nothing received |
| ✔ Update PO | `Ctrl+U` | Close a received or partly received PO and move it to the Archive (also on the right-click menu) |

Right-click any row for a context menu with the same options.

### Creating a Purchase Order

1. Click **＋ New PO**.
2. Select the supplier and set an expected delivery date.
3. Add product lines: search by barcode, PLU, or description; set the ordered quantity and cost price.
4. Save as **DRAFT**, or save and mark as **SENT** (which will email the PO to the supplier if email is configured).

### Receiving Stock

1. Select a SENT or PARTIAL PO and click **📦 Receive PO**.
2. For each line, enter the quantity actually received.
3. If all lines are fully received, the PO moves to RECEIVED and stock on hand is updated automatically.
4. If some lines are short-supplied, the PO moves to PARTIAL.

### Closing a PO

A received or partly received PO stays on the **Active Orders** tab until you close it: right-click it and choose **Close PO**, or press **✔ Update PO** (`Ctrl+U`). Its status becomes CLOSED and it moves to the Archive. If some lines will never arrive, close the PARTIAL PO: you will be shown the outstanding lines and asked for a reason (e.g. "Out of stock", "Discontinued"), which is noted on those lines.

### Archive Tab

Shows all CLOSED and CANCELLED POs. Use the filter dropdown to narrow by status. Double-click to view the PO history (read-only).

---

## Part Units (Halves and Quarters)

To have a half or quarter sell down a whole product, open the **whole** product, add a selling unit, and set **Units per pack** to the fraction (0.5 for a half, 0.25 for a quarter). If the part is already a product, type its barcode or PLU and its name and price are filled in. Each sale of it then takes that fraction off the whole product's stock and counts that fraction in its sales history.

---

Sales of a part or pack count towards the whole product on the order screen, in the milk order suggestions and in the supplier sales report. The product list, GP report and Product Detail work out the part's margin from its share of the whole product's cost plus packaging, using the selling unit's price.

---

## Daily Sales Report

BackOfficePro can email a one-page PDF of yesterday's trading: sales inc. and ex. GST, GST collected, average margin, customers, average spend, sales by department and the top products.

1. Open **Settings → Daily Report**.
2. Enter the address to send it to, tick **Email yesterday's sales report automatically** and click **Save**. It uses the Microsoft 365 email already set up under Purchase Orders.
3. Use **Send test now** to check it arrives.
4. On the shop PC, click **Schedule on this PC** once. That adds a Windows scheduled task for 6:30am, after the 6am ATRIA import. The PC must be on and signed in.

The 6:30am task also imports the ATRIA sales if the 6am import didn't run, even with the email switched off. After installing a new version of BackOfficePro, open it and log in once: the task is moved to the new version automatically.

Each day's report is sent once. If there are no sales imported by the time the task runs, a short email says so instead. Margin is worked out only on products that have a cost price, at today's cost.

---

## Product Sales History

In Product Detail, click **📋 View Movement History** and open the **Sales over time** tab. It charts what the product sold by day, week or month over 3, 6, 12 months or all time. Pack sizes count as their single units and weighed products are shown in kg. Faded bars are periods that are unfinished or have days with no sales imported.

On the **Movements** tab, imported sales are listed under the date they sold.

---

## Reports

**Access:** All roles.

The Reports screen is divided into tabs:

| Tab | Contents |
|-----|---------|
| **📈 Sales** | Daily/weekly/monthly sales totals from imported PLU data |
| **🧾 GST / BAS** | GST collected, suitable for BAS reporting |
| **⚠ Reorder** | Products at or below their reorder point |
| **💰 Stock Valuation** | Total stock value at cost and sell price |
| **📊 Gross Profit** | GP% by product or department |
| **📋 Movement History** | Stock movements (receipts, adjustments, write-offs) |
| **🏪 Supplier Sales** | Sales by supplier |
| **🗑 Write-Offs** | Stock written off (expired, damaged, etc.) |

Most reports have date-range filters and can be exported to CSV.

---

## Notes

**Notes** in the menu (hotkey **N**) holds reminders, each with a description and an action date, such as "add Easter trading hours to Google Maps". A note appears under **Upcoming Tasks** on the Home screen 5 days before its action date, and stays there, marked overdue after that date, until you press **Done ✓**. Notes are not included on the printed use-by list.

## Specials, Bundles and Kits

These three sit together in the menu (hotkeys **C**, **B**, **I**).

### Specials

A special is a sale price on chosen products from a first day to a last day, both included. The normal price is not changed.

1. **Specials → + Add Special**, then enter a name and the two dates.
2. Add products by barcode or with **+ Add products…** (filter by group, **Tick all shown**).
3. Type each special price, or enter a **% off** and **Apply to all**. The margin column turns red below cost.
4. **Start sheet** lists the prices to enter in ATRIA, **Sale tickets** prints the tickets, **End sheet** lists the prices to change back.

RetailPOSPro tills pick specials up at their next sync and start and stop them by date, even while offline.

A product cannot be in two specials with overlapping dates. BackOfficePro does not change ATRIA itself: the Home screen reminds you from the day before a special starts, and on its last day, until you tick it off.

### Bundles (multi-buys)

For "any 3 for $10": set **Required Qty** 3, **Bundle Price** 10, and add the products. Tick **Only between these dates** to limit the offer. An out-of-date bundle stops being sent to the tills at their next sync.

### Kits

See **Kits** in the menu to define a hamper's components and build or break down batches.

## Stocktake

**Access:** Admin / Manager only.

Stocktakes compare counted quantities against the system's stock on hand and produce a variance report.

### Creating a Session

1. Go to **Stocktake** and click **New Stocktake**.
2. Give the session a name (e.g. "Full stocktake April 2026") and save.
3. Open the session to start counting.

### Counting Stock

Within a session you can add counted quantities in three ways:

**Manual scan / entry**
- Type or scan a barcode into the scan bar and press **Enter**.
- Adjust the **Qty** spinner if counting more than 1 at a time.
- Each scan adds to the running total for that barcode.

**Import CSV**
- Click **📂 Import CSV** and select a file.
- Required columns: `barcode` (also accepts `ean`, `code`, or `upc`) and `qty` (also accepts `quantity`, `count`, or `counted`).
- Quantities are added to any counts already entered.

**Import SQLite**
- Click **🗄 Import SQLite** and select a `.db` or `.sqlite` file.
- The import will auto-detect tables containing barcode and quantity columns.

### Finalising a Stocktake

Once all counting is complete, click **Finalise**. The app will:
1. Compare counted quantities to the current stock on hand.
2. Show a **Variance Report** listing over/under counts for each product.
3. Give you the option to **Apply** the variances — this updates stock on hand to match the counted quantities.

---

## Stock Adjust

**Access:** Admin / Manager only. Staff cannot access this section.

Use Stock Adjust to manually correct individual product stock levels outside of a full stocktake. This is useful for one-off adjustments such as damaged goods or invoice corrections.

### Making an Adjustment

1. Search for a product by barcode, PLU, or description.
2. Select it from the results table.
3. Enter the adjustment quantity (positive to add stock, negative to remove).
4. Select a **reason code**:

| Code | Reason |
|------|--------|
| IS | Incorrectly Sold |
| NS | Not on Shelf |
| OD | Out of Date |
| IE | Invoice Error |
| SE | Stocktake Error |
| DG | Damaged Goods |
| CI | Consumed Instore (Staff feeding/meals) |
| SA | Stock Adjust Error |
| MV | Manufacturing variances |

5. Confirm the adjustment. The change is recorded in the movement history.

---

## Unit Type (carton, tray, bin, bag, dec)

What a pack is called, separate from what is inside it (**Unit**). Choose **-** (none), **Carton**, **Box**, **Tray**, **Punnet**, **Bag**, **Bin**, **Bunch**, **Half-Dec (5)** or **Dec (10)** per supplier under Product Detail → Supplier details, with the pack size (e.g. Tray × 12 ea, Bin × 300 kg). Dec and Half-Dec fill in the size.

- **New order lines** take the supplier's setting. In **Add Line** you can change it for that order, and type either the price per pack or the unit cost.
- **On the order screen and PDF** the columns read Pack Qty, Unit, Unit Type (e.g. 20, kg, Bag). Order Qty is the number of packs and Price is per pack. On the screen a variable weight line shows no price or line total until it is weighed. On the **PDF sent to the supplier**, every item in the **Fresh** department, and any unweighed item, has a blank price and **TBC** as its line total; such lines are left out of the totals.
- **Receiving** a kg item asks for the actual weight once. The cost box starts at the product's current cost: check it against the order.

---

## Warehouse Order (mobile)

A warehouse-to-shop transfer order prepared on the phone. It is **not** a purchase order and nothing is stored in BackOfficePro.

1. In **Product Detail**, set **Warehouse Order** to *Yes* for each product that can be transferred.
2. On the phone, open **Warehouse Order**, tap **Scan**, and scan items. Rescanning an item (e.g. from the second shop location) adds to its quantity; tap a row to correct the total.
3. Tap **Confirm order & send**. A CSV and a print-friendly PDF (Barcode, Product Description, Order Qty) are saved to the **Downloads** folder of the PC running the API.

To save them somewhere else, set the `warehouse_order_output_dir` setting.

---

## Market Buying (mobile)

Enter wholesale market invoices on the phone. Stock, cost price and sell price update in BackOfficePro as each invoice arrives.

**Before the first trip**

1. Tick **Sells at the wholesale market** on each regular seller (Suppliers). Anyone else is entered as **Cash Purchase** with their name.
2. Check that items bought by weight have the unit **kg**; everything else is counted in units.
3. Open **Market Buying** on the phone at the shop, so it can save the product and seller list for use without signal.

**In the shop: the shopping list**

On the **Shopping list** tab, tap **Make shopping list** and set the number of cartons for each item. Every product ticked for Order Prep is offered; search finds any other. As invoices are finished, items move from *Still to buy* to *Bought*. Mark anything unavailable **Not buying**. **Confirm & send** names whatever is still unbought, then clears the list: nothing carries over.

**The afternoon before: send orders**

On the Shopping list tab tap **Send orders**. Items are split by their default supplier; you can move one for the day. Each supplier gets a **draft** purchase order to review and send on the PC. Items with no supplier, or a supplier ticked **Placeholder only**, stay as "buy at market". Sending again updates the drafts; anything already marked Sent is not ordered twice.

Items are listed by product group (A–Z) and then by name; anything without a group comes last.

The list shows what each item sold in the 7 days before today (kg for weighed items, otherwise a count), with the date range. Figures are as of the last time the phone reached the PC.

When you pick a seller with an open order on an invoice, its lines are filled in. Remove what was not supplied and add anything else. **Finish invoice** receives that order and treats it as finished.

**At the market**

1. **New invoice**: choose the seller, enter the invoice number and total.
2. **Add item** for each line (your list is offered first): cartons, carton size, carton price (ex GST). The cost, current price and mark-up are shown; change **New sell** or **Mark-up %** if needed.
3. Add crate deposits, delivery or rounding with **Add charge**.
4. **Finish invoice** once the entered total matches. A mismatch needs a reason.
5. After the last invoice, tap **Confirm & send**. A PDF of changed sell prices is saved to the **Downloads** folder of the PC running the API.

Invoices wait on the phone until it can reach the PC, then send by themselves. Each appears as a purchase order under the seller, with status **Received**, on the **Active Orders** tab. Check it there, then close it (right-click, or `Ctrl+U`) to move it to the Archive. An item that is not yet a product is listed as a note on the order; its stock and price are not added.

---

## Settings

**Access:** Admin / Manager only.

Open Settings from the **⚙ Settings** button in the sidebar.

### Store Details

| Field | Description |
|-------|-------------|
| Store Name | Displayed on the Home dashboard and on purchase orders |
| Store Manager | Name of the store manager |
| Address | Store street address |
| Phone | Contact phone number |
| ABN | Australian Business Number |

### Email Addresses

| Field | Description |
|-------|-------------|
| Accounts | Receives invoices from suppliers |
| Purchasing | Sends purchase orders to suppliers |
| Contact | General enquiries |

### PO PDF Folder

Override the default save location for purchase order PDFs. Leave blank to use `Documents/BackOfficePro/PurchaseOrders`.

### Microsoft Graph (Email)

BackOfficePro can send purchase orders and backup files by email via Microsoft 365. To enable this, enter the credentials from an Azure App Registration:

| Field | Description |
|-------|-------------|
| Client ID | Azure App Registration Client ID |
| Tenant ID | Azure Directory (Tenant) ID |
| Client Secret | Azure App Client Secret value |
| From Address | The Microsoft 365 address emails are sent from |

Contact your IT administrator or Microsoft 365 admin to obtain these values.

### ATRIA Login

**Settings → ATRIA Login** holds the username and password BackOfficePro uses to fetch your daily sales from ATRIA. They are stored in Windows Credential Manager, not in your database, so they are **not in your backups** and a replacement computer needs them entered again. Keep a copy somewhere safe.

Type the username and password and click **Save**. Click **Test Login** to try them against ATRIA for real before relying on them. To change only the username, leave the password blank and the saved one is kept. If Windows can't store the login, nothing is saved and the screen says so.

### Updates

BackOfficePro installs from a normal setup program (`BackOfficePro-Setup-x.y.z.exe`, from the GitHub releases page). It installs just for you, with no administrator password, and your data is kept somewhere else, so installing, updating or uninstalling never touches it.

When a new version is out, a blue **Update available** button appears in the sidebar (admins only). Click it, or open **Settings → Updates**, read what's new and click **Update Now**. BackOfficePro backs up every store's data, downloads the update, checks it hasn't been damaged, closes, installs and reopens by itself. It takes about a minute, and the tills and mobile app lose their connection for that time. Nothing ever updates without you clicking.

**Go back:** after an update, **Settings → Updates** offers **Go back to** the previous version. If the update changed your database, going back puts the data back as it was just before the update, so anything entered since is lost. The screen says so, and a copy of the current data is kept first. If the update did not change your data, nothing is lost.

The first time Windows runs the setup program it may say "Windows protected your PC". Click **More info**, then **Run anyway**.

### Backup folders

Every time you close the app, a backup is saved to `BackOfficeBackups` in your home folder (the second store saves to its own folder inside it). Daily, weekly and monthly copies are kept and older ones are removed automatically.

You can add two more copies in **Settings → Backup**, set separately for each store:

- **Also back up to** — a USB stick or external drive. Protects against the computer failing.
- **Offsite folder** — a folder inside OneDrive. OneDrive uploads it by itself, which protects against theft or fire. Don't share this folder.

Both include product images.

The USB copy is also written after each sales import, automatic or manual, so the drive holds yesterday's sales without the app having to be closed. The drive must be plugged in. If it isn't, the copy is made the next time an import check runs with it in (when the app opens, or the 6:30am task).

To restore, click **Restore Backup** and pick a `supermarket_….db` file from any of these folders. Product images missing from the computer are put back from the `images` folder beside it. A backup from the other store is refused.

## Backup & Restore

Protecting your data is critical. BackOfficePro provides three layers of backup.

### Automatic Backup on Close

Every time you close the app, a backup is silently saved. See **Backup folders** for where it goes and how to restore it.

### Manual Backup

Click **💾 Backup Data** in the sidebar at any time. A file-save dialog opens, defaulting to `~/BackOfficeBackups/` with a timestamped filename. Click Save to create the backup immediately.

The sidebar shows the date and time of the most recent backup.

### Restoring a Backup

Click **⟳ Restore Backup** in the sidebar.

1. Select the `.db` backup file to restore.
2. The app validates that the file is a valid BackOfficePro database.
3. You will be asked to confirm — the restore will **replace all current data**.
4. Before replacing, the current database is automatically backed up as a safety copy (named `supermarket_PRE_RESTORE_<timestamp>.db`).
5. After the restore completes, **restart the app** for changes to take effect.

> **Warning:** Restoring a backup overwrites all current data. Only restore if you are certain the backup file is correct.

---

## User Roles & Permissions

| Section | ADMIN / MANAGER | STAFF |
|---------|:--------------:|:-----:|
| Home | Yes | Yes |
| Products | Yes | Yes |
| Suppliers | Yes | No |
| Departments | Yes | No |
| Purchase Orders | Yes | No |
| Reports | Yes | Yes |
| Stocktake | Yes | No |
| Stock Adjust | Yes | No |
| Settings | Yes (Admin only) | No |
| Backup / Restore | Yes | Yes |

Disabled sections appear greyed out in the sidebar with the tooltip "Admin access required".

---

## Keyboard Reference

### Global (when not typing in a field)

| Key | Action |
|-----|--------|
| `H` | Go to Home |
| `P` | Go to Products |
| `S` | Go to Suppliers |
| `D` | Go to Departments |
| `O` | Go to Purchase Orders |
| `R` | Go to Reports |
| `K` | Go to Stocktake |
| `A` | Go to Stock Adjust |
| `Esc` | Go to Home |

### Products Screen

| Key | Action |
|-----|--------|
| `/` | Focus search bar |
| `N` | Add new product |
| `Esc` (in search) | Clear search, go to Home |
| Double-click row | Edit product |

### Purchase Orders Screen

| Key | Action |
|-----|--------|
| `Ctrl+N` | New purchase order |
| `Ctrl+O` | Open selected PO |
| `Ctrl+R` | Receive selected PO |
| `Ctrl+U` | Update PARTIAL PO to Received |
| `Enter` | Open selected PO |
