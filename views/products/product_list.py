from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
    QTableWidget, QTableWidgetItem, QLabel, QHeaderView,
    QFileDialog, QMessageBox, QCheckBox, QMenu
)
from PyQt6.QtCore import Qt, QObject, QEvent, QPoint
from PyQt6.QtGui import QKeySequence, QShortcut, QColor, QAction
from utils.keyboard_mixin import KeyboardMixin
from views.base_view import BaseView
from views.widgets.search_bar import SearchBar
from views.widgets.table_items import NumItem
from utils.error_dialog import show_error
from utils.calculations import amount_inc_from_ex
from config.constants import GP_WARN_THRESHOLD, GP_BAD_THRESHOLD
import controllers.product_controller as product_ctrl
import config.styles as styles
import csv
import os
from utils.quantity import as_qty


class _SearchEscapeFilter(QObject):
    """
    Installed on the search QLineEdit.
    Escape → clear search, call on_escape callback (returns to main nav).
    All other keys pass through normally.
    """
    def __init__(self, search_input, on_escape, parent=None):
        super().__init__(parent)
        self._search    = search_input
        self._on_escape = on_escape

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Escape:
                self._search.clear()   # triggers _search("") → full reload
                if self._on_escape:
                    self._on_escape()
                return True            # swallow Escape
        return False


class ProductList(KeyboardMixin, BaseView):
    def __init__(self, on_escape=None, current_user=None):
        super().__init__()
        self._on_escape = on_escape
        role = (current_user or {}).get("role", "STAFF")
        self._read_only = role not in ("ADMIN", "MANAGER")
        self._build_ui()
        self.load()

    def showEvent(self, event):
        """Auto-focus search bar every time this screen becomes visible."""
        super().showEvent(event)
        self.search_input.setFocus()
        self.search_input.selectAll()

    def _build_ui(self):
        layout = QVBoxLayout(self)

        # ── Search row ────────────────────────────────────────────────
        search_row = QHBoxLayout()
        self.search_input = SearchBar(
            "Search by barcode, PLU, description, brand, supplier or department…",
            interval=500,
        )
        self.search_input.search_changed.connect(lambda: self._search(self.search_input.text()))
        self.search_input.returnPressed.connect(self._focus_table)

        # Escape key: clear search, return to main nav
        self._esc_filter = _SearchEscapeFilter(self.search_input, self._on_escape)
        self.search_input.installEventFilter(self._esc_filter)

        search_row.addWidget(self.search_input)

        # ── Show Inactive checkbox ────────────────────────────────────
        self.chk_inactive = QCheckBox("Show Inactive")
        self.chk_inactive.setToolTip(
            "Show inactive products.\n"
            "Note: inactive products with non-zero stock always appear."
        )
        self.chk_inactive.stateChanged.connect(self._on_inactive_toggled)
        search_row.addWidget(self.chk_inactive)

        self.chk_negative = QCheckBox("Negative Only")
        self.chk_negative.setToolTip("Show only products with stock on hand below zero.")
        self.chk_negative.stateChanged.connect(self._reload_with_search)
        search_row.addWidget(self.chk_negative)

        btn_add = QPushButton("&Add Product")
        btn_add.clicked.connect(self._add)
        if self._read_only:
            btn_add.setEnabled(False)
            btn_add.setToolTip("Adding products requires Manager or Admin access")
        search_row.addWidget(btn_add)

        btn_export = QPushButton("⬇ Export CSV")
        btn_export.clicked.connect(self._export_csv)
        search_row.addWidget(btn_export)

        layout.addLayout(search_row)

        # ── Legend ────────────────────────────────────────────────────
        self.legend = QLabel(
            "  ⚠ Orange = inactive with stock     🟢 Green = temporary barcode (TEMP-) — update when real barcode available"
        )
        self.legend.setStyleSheet("color: #aaa; font-size: 10px; padding: 2px 0;")
        self.legend.setVisible(True)
        layout.addWidget(self.legend)

        # ── Table ─────────────────────────────────────────────────────
        self.table = QTableWidget()
        self.table.setColumnCount(17)
        self.table.setHorizontalHeaderLabels([
            "Barcode", "PLU", "Description", "Brand", "Department", "Group", "Supplier",
            "Unit", "Sell Price", "Cost (inc. Tax)", "GP %", "Tax", "On Hand", "On Order", "Status", "Online",
            "Order Prep"
        ])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0,  140)
        self.table.setColumnWidth(1,   65)
        self.table.setColumnWidth(3,  100)
        self.table.setColumnWidth(4,   95)
        self.table.setColumnWidth(5,   95)  # Group
        self.table.setColumnWidth(6,  100)
        self.table.setColumnWidth(7,   45)
        self.table.setColumnWidth(8,   80)
        self.table.setColumnWidth(9,   95)  # Cost (inc. Tax)
        self.table.setColumnWidth(10,  60)  # GP %
        self.table.setColumnWidth(11,  45)  # Tax
        self.table.setColumnWidth(12,  65)
        self.table.setColumnWidth(13,  75)  # On Order
        self.table.setColumnWidth(14,  70)
        self.table.setColumnWidth(15,  60)
        self.table.setColumnWidth(16,  85)
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.horizontalHeader().setMinimumSectionSize(45)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSortingEnabled(True)
        self.table.horizontalHeader().setSortIndicatorShown(True)
        self.table.horizontalHeader().setSectionsClickable(True)
        self.table.doubleClicked.connect(self._edit)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        layout.addWidget(self.table)

        self.status = QLabel("")
        layout.addWidget(self.status)

        if not self._read_only:
            QShortcut(QKeySequence("N"), self, self._add)
        QShortcut(QKeySequence("/"), self, self._focus_search)
        self.setup_keyboard(table=self.table)

    def _focus_table(self):
        self.table.setFocus()
        if self.table.rowCount() > 0:
            self.table.selectRow(0)

    def _focus_search(self):
        self.search_input.setFocus()
        self.search_input.selectAll()

    def _show_inactive(self):
        return self.chk_inactive.isChecked()

    def _on_inactive_toggled(self):
        self.legend.setVisible(True)
        self._reload_with_search()

    def _load(self, rows=None):
        if rows is None:
            if self._show_inactive():
                rows = product_ctrl.get_all_products(active_only=False)
            else:
                rows = product_ctrl.get_all_products(
                    active_only=True,
                    include_nonzero_inactive=True
                )
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        inactive_with_stock = 0
        unit_costings = product_ctrl.get_selling_unit_costings()
        on_order = product_ctrl.get_stock_on_order_totals()
        negative_only = self.chk_negative.isChecked()
        for row in rows:
            soh         = product_ctrl.get_soh_by_barcode(row["barcode"])
            soh_qty     = as_qty(soh["quantity"]) if soh else 0
            if negative_only and soh_qty >= 0:
                continue
            r = self.table.rowCount()
            self.table.insertRow(r)
            is_active   = bool(row['active'])
            is_warning  = not is_active and soh_qty != 0
            is_temp     = str(row['barcode']).startswith('TEMP-')
            if is_warning:
                inactive_with_stock += 1
            row_color = None
            if is_temp:
                row_color = QColor('#1a2a1a')
            elif is_warning:
                row_color = QColor('#3a2800')
            elif not is_active:
                row_color = QColor('#1a1a1a')
            bc_item = QTableWidgetItem(row['barcode'])
            if is_temp:
                bc_item.setForeground(QColor('#69f0ae'))
                bc_item.setToolTip('Temporary barcode — update when real barcode is scanned')
            self.table.setItem(r, 0, bc_item)
            self.table.setItem(r, 1,  QTableWidgetItem(str(row['plu'] or '')))
            self.table.setItem(r, 2,  QTableWidgetItem(row['description']))
            self.table.setItem(r, 3,  QTableWidgetItem(row['brand'] or ''))
            self.table.setItem(r, 4,  QTableWidgetItem(row['dept_name'] or ''))
            self.table.setItem(r, 5,  QTableWidgetItem(row['group_name'] or ''))
            self.table.setItem(r, 6,  QTableWidgetItem(row['supplier_name'] or ''))
            self.table.setItem(r, 7,  QTableWidgetItem(row['unit'] or ''))
            sell, cost, tax_rate = row['sell_price'], row['cost_price'], row['tax_rate'] or 0
            unit = unit_costings.get(row['barcode'])
            if unit:     # a half, pack etc. is priced and costed as a selling unit
                sell = unit['sell_price'] or sell
                cost, tax_rate = unit['cost_price'], unit['tax_rate'] or 0
            self.table.setItem(r, 8,  NumItem(f"${sell:.2f}"))
            cost_inc_tax = amount_inc_from_ex(cost, tax_rate)
            self.table.setItem(r, 9,  NumItem(f"${cost_inc_tax:.2f}"))
            gp = product_ctrl.calculate_gross_profit(sell, cost, tax_rate)
            if gp is None:
                gp_item = NumItem("--")
                gp_item.setForeground(QColor(styles.CLR_GP_NONE))
            else:
                gp_item = NumItem(f"{gp:.1f}%")
                gp_color = (styles.CLR_GP_OK   if gp >= GP_WARN_THRESHOLD else
                            styles.CLR_GP_WARN if gp >= GP_BAD_THRESHOLD  else
                            styles.CLR_GP_BAD)
                gp_item.setForeground(QColor(gp_color))
            gp_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(r, 10, gp_item)
            tax_item = QTableWidgetItem("Y" if tax_rate > 0 else "N")
            tax_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            tax_item.setForeground(
                QColor(styles.CLR_SUCCESS_ALT) if tax_rate > 0 else QColor('#666666')
            )
            self.table.setItem(r, 11, tax_item)
            soh_item = NumItem(str(soh_qty))
            soh_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if is_warning:
                soh_item.setForeground(QColor(styles.CLR_ORANGE))
            elif soh_qty >= 4:
                soh_item.setForeground(QColor(styles.CLR_SUCCESS_ALT))
            elif soh_qty >= 0:
                soh_item.setForeground(QColor(styles.CLR_ORANGE))
            else:
                soh_item.setForeground(QColor(styles.CLR_DANGER_ALT))
            self.table.setItem(r, 12, soh_item)
            ordered = on_order.get(row['barcode'])
            order_item = NumItem(str(as_qty(ordered)) if ordered else "")
            order_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(r, 13, order_item)
            status_text = "Active" if is_active else "INACTIVE"
            status_item = QTableWidgetItem(status_text)
            status_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if is_warning:
                status_item.setForeground(QColor(styles.CLR_ORANGE))
            elif not is_active:
                status_item.setForeground(QColor('#666666'))
            else:
                status_item.setForeground(QColor(styles.CLR_SUCCESS_ALT))
            self.table.setItem(r, 14, status_item)
            is_online = bool(row['online_available'] if 'online_available' in row.keys() else 0)
            online_item = QTableWidgetItem("✓" if is_online else "—")
            online_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            online_item.setForeground(
                QColor(styles.CLR_BLUE) if is_online else QColor('#555555')
            )
            online_item.setToolTip(
                "Listed on shop.littleredapple.com.au" if is_online
                else "Not listed online — right-click to enable"
            )
            self.table.setItem(r, 15, online_item)
            is_order_prep = bool(row['order_prep_include'] if 'order_prep_include' in row.keys() else 0)
            order_prep_item = QTableWidgetItem("✓" if is_order_prep else "—")
            order_prep_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            order_prep_item.setForeground(
                QColor(styles.CLR_SUCCESS_ALT) if is_order_prep else QColor('#555555')
            )
            order_prep_item.setToolTip(
                "Shown on the mobile Order Prep list" if is_order_prep
                else "Not on the mobile Order Prep list — right-click to enable"
            )
            self.table.setItem(r, 16, order_prep_item)
            if row_color:
                for col in range(self.table.columnCount()):
                    item = self.table.item(r, col)
                    if item:
                        item.setBackground(row_color)
        self.table.setSortingEnabled(True)
        active_count   = sum(1 for r in range(self.table.rowCount())
                             if self.table.item(r, 14)
                             and self.table.item(r, 14).text() == "Active")
        inactive_count = self.table.rowCount() - active_count
        status_parts = [f"{self.table.rowCount()} products"]
        if inactive_with_stock > 0:
            status_parts.append(f"⚠ {inactive_with_stock} inactive with stock")
        if self._show_inactive() and inactive_count > 0:
            status_parts.append(f"{inactive_count} inactive shown")
        self.status.setText("  ·  ".join(status_parts))

    def _search(self, term):
        if term.strip():
            rows = product_ctrl.search_products(term, active_only=not self._show_inactive())
            self._load(rows)
        else:
            self.load()

    def _reload_with_search(self):
        term = self.search_input.text().strip()
        if term:
            rows = product_ctrl.search_products(term, active_only=not self._show_inactive())
            self._load(rows)
        else:
            self.load()

    def _add(self):
        from views.products.product_add import ProductAdd
        self.add_win = ProductAdd(on_save=self._reload_with_search)
        self.add_win.show()

    def _edit(self):
        row = self.table.currentRow()
        if row < 0:
            return
        barcode = self.table.item(row, 0).text()
        from views.products.product_edit import ProductEdit
        self.edit_win = ProductEdit(barcode=barcode, on_save=self._reload_with_search,
                                    read_only=self._read_only)
        self.edit_win.show()

    def _context_menu(self, pos: QPoint):
        row = self.table.rowAt(pos.y())
        if row < 0:
            return
        barcode = self.table.item(row, 0).text()
        online_item = self.table.item(row, 15)
        is_online = online_item and online_item.text() == "✓"
        order_prep_item = self.table.item(row, 16)
        is_order_prep = order_prep_item and order_prep_item.text() == "✓"

        menu = QMenu(self)
        if not self._read_only:
            act_edit = QAction("✎  Edit product", self)
            act_edit.triggered.connect(self._edit)
            menu.addAction(act_edit)
            menu.addSeparator()
        if is_online:
            act_toggle = QAction("🌐  Remove from Online Shop", self)
        else:
            act_toggle = QAction("🌐  Add to Online Shop", self)
        act_toggle.triggered.connect(lambda: self._toggle_online(barcode, not is_online))
        menu.addAction(act_toggle)
        if is_order_prep:
            act_prep = QAction("📱  Remove from Order Prep", self)
        else:
            act_prep = QAction("📱  Add to Order Prep", self)
        act_prep.triggered.connect(lambda: self._toggle_order_prep(barcode, not is_order_prep))
        menu.addAction(act_prep)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _toggle_online(self, barcode: str, enable: bool):
        import controllers.product_controller as pc
        try:
            pc.set_online_available(barcode, enable)
        except Exception as e:
            from utils.error_dialog import show_error
            show_error(self, "Could not update online status.", e)
            return
        self._reload_with_search()

    def _toggle_order_prep(self, barcode: str, enable: bool):
        import controllers.product_controller as pc
        try:
            pc.set_order_prep_include(barcode, enable)
        except Exception as e:
            from utils.error_dialog import show_error
            show_error(self, "Could not update Order Prep status.", e)
            return
        self._reload_with_search()

    def _export_csv(self):
        row_count = self.table.rowCount()
        if row_count == 0:
            QMessageBox.information(self, "Export", "No products to export.")
            return
        default_path = os.path.join(os.path.expanduser("~"), "products_export.csv")
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Products to CSV", default_path,
            "CSV Files (*.csv);;All Files (*)"
        )
        if not path:
            return
        col_count = self.table.columnCount()
        headers = [
            self.table.horizontalHeaderItem(c).text()
            for c in range(col_count)
        ]
        try:
            with open(path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(headers)
                for r in range(row_count):
                    vals = [self.table.item(r, c).text() if self.table.item(r, c) else "" for c in range(col_count)]
                    if vals and vals[0]:
                        vals[0] = f'="{vals[0]}"'
                    writer.writerow(vals)
            QMessageBox.information(self, "Export Complete",
                f"Exported {row_count} products to:\n{path}")
        except Exception as e:
            show_error(self, "Could not export product list.", e, title="Export Failed")
