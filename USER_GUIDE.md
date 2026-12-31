# BackOfficePro — User Guide

## Contents

1. [Overview](#overview)
2. [Getting Started](#getting-started)
3. [Navigating the App](#navigating-the-app)
4. [Home Screen](#home-screen)
5. [Sales Import and Sales Screens](#sales-import-and-sales-screens)
6. [Products](#products)
7. [Suppliers](#suppliers)
8. [Departments and Groups](#departments-and-groups)
9. [Purchase Orders](#purchase-orders)
10. [Accounts Receivable](#accounts-receivable)
11. [Reports](#reports)
12. [Specials, Bundles and Kits](#specials-bundles-and-kits)
13. [Notes](#notes)
14. [Seasons](#seasons)
15. [Stocktake](#stocktake)
16. [Stock Adjust](#stock-adjust)
17. [Phone App and Tills](#phone-app-and-tills)
18. [Settings](#settings)
19. [Backup & Restore](#backup--restore)
20. [User Roles & Permissions](#user-roles--permissions)
21. [Keyboard Reference](#keyboard-reference)

---

## Overview

BackOfficePro is the back-office program for the shop. It holds products, suppliers, purchase orders, stock, stocktakes, sales, customer accounts and reports. The data is stored on the computer it runs on, not on a website.

It works with:

- **ATRIA**, the point of sale system, for daily and hourly sales.
- **RetailPOSPro** tills, which send sales and pick up specials and bundles.
- **The phone app**, for receiving counts, stocktakes, ordering and market buying.
- **Microsoft 365**, for emailing purchase orders and the daily sales report.

---

## Getting Started

### First Launch

The first time it runs, BackOfficePro asks you to create a 4-digit PIN for the **Admin** account. Choose one you will remember.

### Choosing a Store

BackOfficePro keeps each store's data separate. At start-up, pick the store under **Select Store**, then sign in.

An Admin can instead turn on **Sign in directly by username** (Settings → Users). The login screen then lists everyone across all stores and opens the right store once they enter their PIN. Every username must be unique across the stores.

### Logging In

1. Click your name.
2. Type your PIN and press **Enter** or click **Login**.

After 5 wrong PINs the account is locked for 30 seconds.

---

## Navigating the App

The sidebar lists the screens. Click one, or press its key when you are not typing in a box.

| Menu | Key |
|------|-----|
| Home | `H` |
| Products | `P` |
| Suppliers | `S` |
| Departments | `D` |
| Purchase Orders | `O` |
| A/Receivable | `V` |
| Total Sales | `T` |
| Reports | `R` |
| Stocktake | `K` |
| Stock Adjust | `A` |
| Sales | `L` |
| Specials | `C` |
| Bundles | `B` |
| Kits | `I` |
| Notes | `N` |
| Seasons | `E` |

`Esc` returns to Home. On the Products screen, `N` adds a new product.

Lower in the sidebar:

- **Settings** (Admin only), and a blue **Update available** button when there is a new version.
- **Backup Data** and **Restore Backup**, with the time of the last backup. It turns red when the last backup is more than 24 hours old.
- **POS API**, showing whether tills and the phone app can connect.
- **Music**, if switched on in Settings.
- Your name and role, and **Lock**.

**Automatic lock:** after 30 minutes with no mouse or keyboard use, BackOfficePro locks. If the same person signs back in, their windows come back as they left them. If someone else signs in, those windows are closed. Anything typed into an unsaved dialog is lost.

---

## Home Screen

### Stat Cards

| Card | What it shows |
|------|---------------|
| **Today's Sales** | Sales dollars recorded for today |
| **Open Purchase Orders** | Orders in Draft or Sent |
| **Low Stock Items** | Active products whose stock is below their reorder point |
| **Active Products** | Number of active products |

### System Health

One green line means everything is working. Otherwise it lists what needs attention, worst first. **Show all** shows every check.

| Check | Goes amber or red when |
|-------|------------------------|
| Backup on this PC | no backup for over a day, or over three days |
| USB backup | not copied for 3 or 7 days, or the last copy failed (only if a USB folder is set) |
| Offsite backup (OneDrive) | not set up, not copied for 2 or 7 days, or the last copy failed |
| Sales import | yesterday's sales aren't in by 9am, are two or more days behind, or the import failed |
| Tills | no sale received from a till for 3 days |
| Daily sales email | none sent for 3 days (only if switched on) |
| Disk space | under 5 GB, or under 1 GB free |
| Till and mobile connection | the connection service isn't running |

### Weather

The next nine days' forecast. Set it up under **Settings → Weather**.

### Upcoming Tasks

| Reminder | When it shows | Button |
|----------|---------------|--------|
| RSA certificate expiring | 30 days before (always listed first) | **Renew →** |
| Supplier order due today | On the supplier's order days, unless a Draft or Sent order was touched in the last 2 days | **New PO →** |
| Delivery due | Open orders with a delivery date within 30 days, or past it | **View PO →** |
| Use-by / best-before | 5 days before the date | **Handled ✓** |
| Special starting or ending | From the day before it starts, and at its end | **Print & tick off** |
| Note | 5 days before its action date | **Done ✓** |

When you press **Handled ✓**, say what happened (Sold through, Marked down, Written off or Other) and how many units were left.

**Print use-by list** makes a PDF of the use-by items listed, saved to Downloads and opened for printing.

### Quick Navigation and Import

Buttons at the bottom open Products, Suppliers, Purchase Orders and Reports. **Import Sales** is there too.

---

## Sales Import and Sales Screens

### How sales get in

- **Automatically:** each time BackOfficePro opens, it fetches any missing daily and hourly sales from ATRIA for the last week. This needs the login under **Settings → ATRIA Login**.
- **Daily scheduled task:** see [Daily Report](#daily-report).
- **By hand:** click **Import Sales** and choose the daily PLU sales CSV files.
- **From tills:** RetailPOSPro sales arrive as they happen.

Importing sales takes the items sold off stock on hand.

### Unmatched PLUs

If a PLU can't be matched to a product, the sale is recorded but **stock is not adjusted**. To fix it, open **Sales**, find the red barcode in **By Product**, double-click it (or right-click → **Match Item**) and link it to a product or add a new one.

### Sales screen (`L`)

Choose the dates and group. Tabs: **By Product**, **By Day**, **By Sub Group** and **Hourly**. **Export CSV** saves the figures.

The **Hourly** tab shows customers and sales by hour, from ATRIA or RetailPOSPro. You can view one day, averages by weekday, or compare chosen dates, and export to CSV or PDF.

### Total Sales screen (`T`)

POS sales, account invoices and the combined total for a date range.

---

## Products

The list shows barcode, PLU, description, brand, department, group, supplier, unit, sell price, cost (inc. tax), GP %, tax, stock on hand, stock on order, status, whether it is online, and whether it is on the phone's Order Prep list.

Staff can view products but not change them.

### Finding products

Type in the search box to search by barcode, PLU, description, brand, supplier or department. `/` jumps to the box, **Enter** moves to the list and **Esc** clears it. Click a column heading to sort.

- **Show Inactive** includes inactive products. Inactive products that still have stock are always shown, in orange.
- **Negative Only** lists just the products with stock below zero.
- **Export CSV** saves what is on screen.

**On Order** is what is still outstanding on Draft, Sent and Part Received orders. An order that has arrived but has not been received in the app, for example while waiting for the invoice, still shows here.

| Colour | Meaning |
|--------|---------|
| Orange row | Inactive product with stock |
| Green barcode | Temporary barcode (`TEMP-`), to be replaced with the real one |
| Green stock | 4 or more |
| Orange stock | 0 to under 4 |
| Red stock | Negative |

Right-click a product to add or remove it from the **Online Shop** or **Order Prep**.

### Adding a product

Click **Add Product** or press `N`. Barcode, description and department are required. Set the cost and sell prices, tax rate and supplier details. The reorder point (min) and reorder max drive order suggestions. Tick **Variable Weight** for items sold by weight.

### Product Detail

Double-click a product to open it. From here you can:

- Edit prices, supplier details, reorder levels and flags (**In Stocktake**, **On Reorder**, **Online Shop**, **Order Prep App**, **Warehouse Order**).
- See **Stock on Hand** and **Stock on Order**, with a breakdown by order.
- Manage **suppliers** for the product. The **Default** supplier decides which orders it appears on. Each has its own supplier SKU, pack size and unit type.
- Add **alternate barcodes**.
- Upload a **product image** and write an online shop description.
- Fill in **labelling**: shelf life, date type, label size, country of origin, allergens and ingredients.
- **Print Label**, **Print Large Label** or **Print Edikio Card**.
- **View Movement History**.

### Selling units (packs, halves and quarters)

A selling unit is another way of selling the same stock, such as a case or 6-pack. Open the main product, choose **Add Selling Unit**, and enter **Units per pack**, the price and any packaging cost. Each sale takes that many off the main product's stock.

For a half or quarter, set **Units per pack** to 0.5 or 0.25. If the part is already a product, enter its barcode or PLU and its details are filled in. Sales of parts and packs count towards the main product in ordering and reports, and margin is worked out from the main product's cost plus packaging.

### Unit Type

**Unit** is what is inside (ea, kg). **Unit Type** is what the pack is called: Carton, Box, Tray, Punnet, Bag, Bin, Bunch, Half-Dec (5) or Dec (10). Set it per supplier, with the pack size.

### Movement and sales history

**View Movement History** has two tabs. **Movements** lists every receipt, sale and adjustment with the balance; double-click a sale or return to see the receipt. **Sales over time** charts sales by day, week or month. Faded bars are unfinished periods or ones with days not imported.

### Merging duplicates

In the duplicate product, choose **Merge into…** and pick the product to keep. Stock and history move across and the old barcode becomes an alternate barcode. A backup is taken first. **A merge cannot be undone.**

### PLU Manager

**Reports → PLU Manager** lists PLUs, duplicates and mismatches between a product's PLU and the one used for imported sales. Saving a PLU on a product updates the sales link for you.

---

## Suppliers

**Admin and Manager only.**

**Add Supplier**, or double-click one to edit. A supplier has:

- Code, company name, ABN, account number, payment terms and order minimum.
- Email addresses for orders, admin and accounts, and a sales rep.
- **Order days**, including first Monday of the month or fortnightly. These create the order reminders on Home.
- **Delivery days**, used for milk forecasting.
- **Online Ordering** instructions, for suppliers who don't accept emailed orders.
- **Sells at the wholesale market** and **Placeholder only** (never sent orders).
- Bank details (Admin only).

---

## Departments and Groups

**Admin and Manager only.**

The screen has two tabs.

**Departments** have a code and a name. **Don't allow negative stock on hand** holds that department's stock at zero instead of letting it go negative. Ticking it **zeroes any existing negatives straight away**, and unticking does not bring them back. If stock is often sold before the invoice is entered, leave it unticked, or stock will be overstated after receiving.

**Groups** sit inside a department. **Track use-by / best-before dates on receipt** asks for a date when receiving that group's products, which feeds the Home reminders.

---

## Purchase Orders

**Admin and Manager only.**

### Order types

| Type | Use |
|------|-----|
| **PO** | Normal purchase order |
| **RO** | Credit or return to a supplier |
| **IO** | Invoice only |

### Statuses

| Status | Meaning |
|--------|---------|
| Draft | Not yet sent |
| Sent | Waiting for delivery |
| Partial | Some received, some outstanding |
| Received | All received, not yet closed |
| Closed | Finished and archived |
| Cancelled | Cancelled. Removed for good after 24 hours |
| Reversed | An older reversed order, kept in the Archive |

### Creating an order

1. Click **New PO** (`Ctrl+N`) and choose the type and supplier. For a cash purchase, enter the seller's name.
2. Choose **Recommended PO** or **Blank Order**.
3. Add lines with **Add Line** (`A`). Scan or type a barcode, or press `F2` to look one up. The product must be linked to that supplier.
4. **Add Note** (`N`) adds a note line.

**Recommended PO** includes products below their reorder point (counting what is already on order, and treating negative stock as zero) and products flagged **On Reorder**. For suppliers with delivery days set, Dairy department products in the Milk group are forecast from the last 28 days of sales plus staff use, with a 2-day buffer.

The order screen shows sales for each line over the period you choose.

### Sending

- **Email PO** sends the PDF and marks the order Sent.
- **Mark as Sent** (`M`) is for orders placed another way.
- **Export PDF** or **Export CSV** saves a copy.

You are warned if the total is under the supplier's order minimum, or the supplier orders online. On the PDF, unweighed items and everything in **Fresh** show **TBC** and are left out of the totals.

### Receiving stock

1. Select a Sent or Partial order and click **Receive PO** (`Ctrl+R`).
2. Enter the **supplier invoice number** (required).
3. Enter **Receiving Now** and cost for each line, or click **Receive All** first. For weighed items, enter the total weight.
4. Tick **Promo** to receive at a special cost without changing the product's cost price.
5. Where asked, enter a use-by date.
6. Add freight, fuel levy, rounding or surcharges with **Add Charge**.
7. **Confirm Receipt**.

Stock is added for whatever you receive, including part deliveries. If a cost has changed you can update the cost price or mark it as a promo price. Counts made on the phone are filled in for you to check.

### Closing

A Received or Partial order stays on **Active Orders** until you close it: **Update PO** (`Ctrl+U`) or right-click → **Close PO**. If lines will never arrive, you are asked for a reason.

### Cancelling and reversing

**Cancel PO** works only if nothing has been received. To undo a receipt, close the order, open it in the **Archive** and choose **Reverse PO**. This removes the received stock and returns the order to Sent. It does not undo cost price changes.

### Credits and returns

Create an **RO** order, mark it Sent, then choose **Close Credit Return** and confirm the quantities. Stock is reduced and this cannot be undone.

### Archive

Closed, cancelled and reversed orders. Filter or search by supplier, and double-click to view. You can export the order as CSV or PDF.

---

## Accounts Receivable

**Admin and Manager only.** Menu: **A/Receivable**.

- **Customers:** code, name, contact details, payment terms and credit limit.
- **New Invoice:** choose the customer and add lines, with discount and GST. Invoices can be saved as PDF.
- **Record Payment:** EFT, cash, cheque or other, with a reference.
- **Credit Note:** against an invoice, with a reason.
- **Aged Debtors:** amounts owing by age, and customer statements.
- **Reconcile:** import your bank's CSV file, set which column is which (the setup can be saved), then match transactions to invoices.

Invoice statuses are Draft, Sent, Partial, Paid, Overdue and Void.

---

## Reports

Choose a report to open it in its own window. Most can be exported to CSV.

| Report | Shows |
|--------|-------|
| Sales (POS) | Daily sales by product and date |
| GST / BAS | GST collected and paid, with a BAS summary |
| Gross Profit | GP by product or department, with low-margin filters |
| Stock Valuation | Stock value at cost and sell price, by department |
| Reorder | Products below their reorder point, with estimated cost |
| Movement History | Every stock movement |
| Top Sellers | Best sellers by sales, units or weight |
| Supplier Sales | Sales by supplier and product |
| Write-Offs | Stock written off, by item and type |
| Weight Variance | Weight received against weight sold. Use a month or more |
| Liquor Tracking | Opening stock, in, out and closing stock |
| Aged Debtors | Customer balances by age |
| PLU Manager | PLU links and conflicts |

---

## Specials, Bundles and Kits

**Admin and Manager only.**

### Specials

A sale price on chosen products from a first day to a last day, both included. Normal prices are not changed.

1. **Specials → Add Special**, then enter a name and the dates.
2. Add products by barcode or with **Add products…**.
3. Type each special price, or enter a **% off** and **Apply to all**. Check the warnings for products below cost.
4. **Start sheet** lists prices to enter in ATRIA, **Sale tickets** prints tickets and **End sheet** lists prices to change back.

BackOfficePro does not change ATRIA; change it by hand when Home reminds you. RetailPOSPro tills pick specials up at their next sync and start and stop them by date. A product cannot be in two specials with overlapping dates.

### Bundles (multi-buys)

For "any 3 for $10", set **Required Qty** 3 and **Bundle Price** 10, then add the eligible products. Tick **Only between these dates** to limit the offer.

### Kits

A kit, such as a hamper, is a normal product made from other products.

1. Choose **New Kit**, pick the kit product and **Add Component** for each item.
2. **Build** moves stock from the components into the kit.
3. **Break down** returns unsold kits to component stock.

---

## Notes

Reminders with a description and an action date. A note appears under Upcoming Tasks 5 days before its date and stays until you press **Done ✓**. Tick **Show done** to see finished ones.

---

## Seasons

**Admin and Manager only.**

Seasonal Min/Max levels for products that sell more at certain times of the year. Between a season's two dates (both included) its levels replace a product's normal Min/Max. It repeats every year and may run over New Year. Normal levels are not changed.

1. **Seasons → Add Season**, then enter a name and the **From** and **To** days.
2. Add products with **Add supplier's products**, **Add group's products**, or by typing a barcode or PLU.
3. Type each Season Min and Season Max, or choose a number and **Apply to all rows** to set both to the normal Max plus that number.
4. **Save**.

While a season is on, purchase orders, the reorder report, low-stock counts and the phone order list use its levels, and Product Detail shows them under **In season now**. Stock already on order still counts, so an order may be smaller than Max less stock on hand.

The season must still be running on the day you create the last order for it. Where two seasons cover the same product on the same day, the higher levels are used. To pause a season, untick **Season is switched on**.

---

## Stocktake

**Admin and Manager only.**

### Start a session

**New Session**, give it a label, and count all departments, one department or group, or one supplier's products.

### Count

- Scan or type a barcode and press **Enter**. Set **Qty** for more than one. Scans add up.
- **Import CSV:** columns `barcode` (or `ean`, `code`, `upc`) and `qty` (or `quantity`, `count`, `counted`).
- **Import SQLite:** a `.db` or `.sqlite` file with barcode and quantity columns.
- Count on the phone app.

Use **Edit Count** or **Remove Line** to fix mistakes.

### Check and apply

Open **Variance Report** to see shortages, surpluses and items not counted. **Apply & Close Session** sets stock to the counted figures. Products not counted keep their current stock. **This cannot be undone.**

---

## Stock Adjust

**Admin and Manager only.** For one-off corrections.

1. Search for the product and select it.
2. Enter the quantity: positive to add, negative to remove.
3. Choose a reason code (`F2` to browse).
4. Add a reference or note if useful, then **Apply Adjustment**.

| Code | Reason |
|------|--------|
| IS | Incorrectly Sold |
| NS | Not on Shelf |
| OD | Out of Date |
| IE | Invoice Error |
| SE | Stocktake Error |
| DG | Damaged Goods |
| CI | Consumed Instore (staff feeding and meals) |
| SA | Stock Adjust Error |
| MV | Manufacturing variances |

---

## Phone App and Tills

The phone app and tills connect to BackOfficePro using the key under **Settings → Stocktake / API**.

**Receiving:** count a delivery on the phone. The counts fill in the Receive screen on the PC, where you check and confirm them. Nothing changes stock until then.

**Stocktake:** count into a session from the phone.

**Order Prep:** tick products for Order Prep, then prepare an order on the phone. It becomes a draft order to review on the PC.

### Warehouse Order

A warehouse-to-shop transfer list. It is not a purchase order and nothing is stored in BackOfficePro.

1. In Product Detail, set **Warehouse Order** for each product that can be transferred.
2. On the phone, open **Warehouse Order**, scan items and tap a row to correct a total.
3. **Confirm order & send**. A CSV and PDF are saved to the Downloads folder of the PC.

### Market Buying

Enter wholesale market invoices on the phone. Stock, cost and sell price update as each invoice arrives.

**Before the first trip:** tick **Sells at the wholesale market** on each regular seller (others are entered as Cash Purchase), check weighed items have the unit **kg**, and open Market Buying on the phone at the shop so it has the lists offline.

**Shopping list:** on the phone, **Make shopping list** and set cartons for each item. It shows what each sold in the last 7 days. Mark unavailable items **Not buying**. **Confirm & send** names anything unbought and clears the list.

**Send orders:** splits items by default supplier into draft purchase orders to review and send on the PC. Items with no supplier, or a placeholder supplier, stay as "buy at market".

**At the market:**

1. **New invoice**: seller, invoice number and total. An open order for that seller fills in the lines.
2. Add each item with cartons, carton size and carton price (ex GST), and adjust the sell price if needed.
3. Add deposits, delivery or rounding as charges.
4. **Finish invoice** when the total matches, or give a reason.
5. After the last invoice, **Confirm & send**. A PDF of changed prices is saved on the PC.

Invoices wait on the phone until it can reach the PC. They appear as **Received** orders to check and close. Items that are not yet products are listed as notes, with no stock or price added.

---

## Settings

**Admin only.** Click **Settings** in the sidebar.

| Screen | What it sets |
|--------|--------------|
| Store Details | Name, manager, address, phone, ABN and accounts, purchasing and contact emails |
| Users | Add, edit and deactivate users, reset PINs (4–8 digits), RSA certificates and expiry |
| Purchase Orders | Microsoft 365 email and the PO PDF folder |
| Backup | USB and offsite folders |
| Daily Report | The daily sales email and scheduled import |
| Stocktake / API | Key for the phone app and tills |
| Tax Rates | Default GST rate |
| Label Printing | Label sizes and printers |
| Scale Labels | How weigh-and-label barcodes are read |
| ATRIA Login | Login used to fetch sales |
| Updates | Install a new version, or go back |
| Weather | Location for the forecast |
| Music | Music by time of day |

### Email (Purchase Orders)

Enter the **Client ID**, **Tenant ID**, **Client Secret** and **From Address** from your Microsoft 365 app registration (it needs `Mail.Send`), then **Test Connection**. PDFs are saved to `Documents/BackOfficePro/PurchaseOrders` unless you choose another folder.

### Daily Report

A PDF of yesterday's sales, GST, margin, customers, departments and top products.

1. Enter the address, tick **Email yesterday's sales report automatically** and **Save**.
2. **Preview PDF** or **Send test now** to check it.
3. On the shop PC, set the time and click **Schedule on this PC** once. The PC must be on and signed in. BackOfficePro does not need to be open.

The task also imports ATRIA sales if they haven't come in. Each day's report is sent once.

### ATRIA Login

The username and password are stored in Windows Credential Manager, not the database, so **they are not in your backups**. Keep a copy somewhere safe. Use **Test Login** to check them. Leave the password blank to keep the saved one.

### Scale Labels

Set the barcode's leading digits, where the PLU and value sit, and whether the value is weight or price. Test with a real label. Enter the same layout in RetailPOSPro.

### Weather

Enter latitude, longitude and a contact (a website or email, which MET Norway requires and receives). Clear all three to switch it off.

### Music

Assign a music folder to each time of day and choose the audio output. Only play music the shop is licensed for.

### Updates

Install BackOfficePro with `BackOfficePro-Setup-x.y.z.exe` from the releases page. It needs no administrator password, and your data is kept separately. If Windows says "Windows protected your PC", click **More info**, then **Run anyway**.

When **Update available** appears, open it and click **Update Now**. Data is backed up, then the app closes, installs and reopens. Tills and phones lose connection for about a minute. Nothing updates without you clicking.

**Go back to** the previous version from the same screen. If the update changed the database, going back restores the data from just before the update, so **anything entered since is lost**. A copy of the current data is kept first.

---

## Backup & Restore

### Automatic backups

A backup is made when you close the app, and while it stays open whenever the newest is more than 24 hours old. It goes to `BackOfficeBackups` in your home folder, with a subfolder for the second store. Older copies are thinned to daily, weekly and monthly ones.

Add two more copies under **Settings → Backup**, for each store:

- **Also back up to:** a USB or external drive. It is also updated after sales imports.
- **Offsite folder:** a folder inside OneDrive, which uploads it. Don't share this folder.

Both include product images.

### Back up now

Click **Backup Data** and choose where to save.

### Restore

1. Click **Restore Backup** and pick a `supermarket_….db` file.
2. Confirm. **This replaces all current data.** A safety copy (`supermarket_PRE_RESTORE_…`) is saved first.
3. Restart the app.

Missing product images are restored from the `images` folder beside the file. A backup from the other store is refused.

---

## User Roles & Permissions

| Screen | Admin | Manager | Staff |
|--------|:-----:|:-------:|:-----:|
| Home, Products (view), Sales, Reports | Yes | Yes | Yes |
| Changing products | Yes | Yes | No |
| Suppliers, Departments, Purchase Orders | Yes | Yes | No |
| A/Receivable, Total Sales | Yes | Yes | No |
| Stocktake, Stock Adjust | Yes | Yes | No |
| Specials, Bundles, Kits, Notes, Seasons | Yes | Yes | No |
| Backup and Restore | Yes | Yes | Yes |
| Settings and Updates | Yes | No | No |

---

## Keyboard Reference

Menu keys are listed under [Navigating the App](#navigating-the-app).

### Products

| Key | Action |
|-----|--------|
| `/` | Search box |
| `N` | New product |
| `Enter` or double-click | Open product |
| `Esc` (in search) | Clear and go Home |

### Purchase Orders list

| Key | Action |
|-----|--------|
| `Ctrl+N` | New order |
| `Ctrl+O` or `Enter` | Open |
| `Ctrl+R` | Receive |
| `Ctrl+U` | Close and archive |

### Order screen

| Key | Action |
|-----|--------|
| `A` | Add line |
| `N` | Add note |
| `M` | Mark as sent |
| `R` | Reload recommendations |
| `E` | Export CSV |
| `C` | Cancel order |
| `Delete` | Remove line |
| `Esc` | Close |

### Most dialogs

`Ctrl+S` saves and `Esc` cancels.
