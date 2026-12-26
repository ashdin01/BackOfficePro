import logging
from datetime import date, timedelta

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QPushButton, QLabel,
    QLineEdit, QDoubleSpinBox, QDateEdit, QCheckBox, QTableWidget,
    QTableWidgetItem, QHeaderView, QMessageBox, QDialog, QAbstractItemView,
)
from PyQt6.QtCore import Qt, QDate
from PyQt6.QtGui import QShortcut, QKeySequence

import controllers.product_controller as product_ctrl
import controllers.special_controller as special_ctrl
import config.styles as styles
from utils.open_file import open_with_default_app
from views.widgets.product_picker import ProductMultiPicker


def _date_edit(value):
    edit = QDateEdit(QDate(value.year, value.month, value.day))
    edit.setCalendarPopup(True)
    edit.setDisplayFormat("ddd d MMM yyyy")
    return edit


class SpecialEdit(QWidget):
    def __init__(self, special_id=None, on_save=None):
        super().__init__()
        self.special_id = special_id
        self.on_save = on_save
        self._rows = []   # one pricing dict per table row
        self.setWindowTitle("Edit Special" if special_id else "Add Special")
        self.resize(920, 640)
        self._build_ui()
        if special_id:
            for item in special_ctrl.get_items(special_id):
                self._append(item, item["special_price"])

    def _build_ui(self):
        special = special_ctrl.get_by_id(self.special_id) if self.special_id else None
        layout = QVBoxLayout(self)

        form = QFormLayout()
        self.name = QLineEdit(special["name"] if special else "")
        self.name.setPlaceholderText("e.g. Easter cider week")
        form.addRow("Name *", self.name)
        tomorrow = date.today() + timedelta(days=1)
        self.start = _date_edit(date.fromisoformat(special["start_date"]) if special else tomorrow)
        self.end = _date_edit(date.fromisoformat(special["end_date"]) if special
                              else tomorrow + timedelta(days=6))
        form.addRow("First day", self.start)
        form.addRow("Last day", self.end)
        self.active = QCheckBox("Active (untick to cancel)")
        self.active.setChecked(bool(special["active"]) if special else True)
        form.addRow("", self.active)
        layout.addLayout(form)

        add_row = QHBoxLayout()
        self.barcode = QLineEdit()
        self.barcode.setPlaceholderText("Scan or type a barcode, then Enter")
        self.barcode.returnPressed.connect(self._add_typed)
        add_row.addWidget(self.barcode, 1)
        pick = QPushButton("+ Add products\u2026")
        pick.clicked.connect(self._pick)
        add_row.addWidget(pick)
        add_row.addWidget(QLabel("% off"))
        self.percent = QDoubleSpinBox()
        self.percent.setRange(0, 90)
        self.percent.setDecimals(0)
        add_row.addWidget(self.percent)
        apply_btn = QPushButton("Apply to all")
        apply_btn.clicked.connect(self._apply_percent)
        add_row.addWidget(apply_btn)
        layout.addLayout(add_row)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["PLU", "Description", "Normal", "Special $", "Saving", "Margin", ""])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for column, width in ((0, 70), (2, 90), (3, 100), (4, 80), (5, 80), (6, 40)):
            self.table.setColumnWidth(column, width)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table, 1)

        self.note = QLabel("")
        self.note.setStyleSheet(f"color: {styles.CLR_WARNING};")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)

        buttons = QHBoxLayout()
        for label, slot in (("Start sheet", lambda: self._print("start")),
                            ("End sheet", lambda: self._print("end")),
                            ("Sale tickets", lambda: self._print("tickets"))):
            button = QPushButton(label)
            button.clicked.connect(slot)
            buttons.addWidget(button)
        buttons.addStretch()
        if self.special_id:
            delete = QPushButton("Delete")
            delete.clicked.connect(self._delete)
            buttons.addWidget(delete)
        save = QPushButton("Save  [Ctrl+S]")
        save.clicked.connect(self._save_and_close)
        buttons.addWidget(save)
        cancel = QPushButton("Cancel  [Esc]")
        cancel.clicked.connect(self.close)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)
        QShortcut(QKeySequence("Ctrl+S"), self, self._save_and_close)
        QShortcut(QKeySequence("Escape"), self, self.close)

    # ── Products ──────────────────────────────────────────────────────────
    def _barcodes(self):
        return [row["barcode"] for row in self._rows]

    def add_products(self, barcodes):
        new = [b for b in dict.fromkeys(barcodes) if b not in self._barcodes()]
        pricing = special_ctrl.get_pricing(new)
        for barcode in new:
            if barcode in pricing:
                item = pricing[barcode]
                price = item["sell_price"] or 0
                if self.percent.value():
                    price = special_ctrl.percent_off(price, self.percent.value())
                self._append(item, price)

    def _add_typed(self):
        text = self.barcode.text().strip()
        if not text:
            return
        product = product_ctrl.get_product_by_barcode(text)
        if not product:
            QMessageBox.warning(self, "Not found", f"No product with barcode {text}.")
            return
        self.add_products([product["barcode"]])
        self.barcode.clear()

    def _pick(self):
        picker = ProductMultiPicker("Add products to the special", self)
        if picker.exec() == QDialog.DialogCode.Accepted:
            self.add_products(picker.barcodes)

    def _append(self, item, price):
        r = self.table.rowCount()
        self.table.insertRow(r)
        self._rows.append(item)
        self.table.setItem(r, 0, QTableWidgetItem(item["plu"] or ""))
        self.table.setItem(r, 1, QTableWidgetItem(item["description"]))
        self.table.setItem(r, 2, QTableWidgetItem(f"${item['sell_price'] or 0:.2f}"))
        spin = QDoubleSpinBox()
        spin.setRange(0, 99999)
        spin.setDecimals(2)
        spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        spin.setValue(price)
        spin.valueChanged.connect(lambda _, s=spin: self._recalc_spin(s))
        self.table.setCellWidget(r, 3, spin)
        for column in (4, 5):
            self.table.setItem(r, column, QTableWidgetItem(""))
        remove = QPushButton("\u2715")
        remove.clicked.connect(lambda _, b=item["barcode"]: self._remove(b))
        self.table.setCellWidget(r, 6, remove)
        self._recalc(r)

    def _remove(self, barcode):
        r = self._barcodes().index(barcode)
        self.table.removeRow(r)
        del self._rows[r]
        self._update_note()

    def _apply_percent(self):
        for r, item in enumerate(self._rows):
            self.table.cellWidget(r, 3).setValue(
                special_ctrl.percent_off(item["sell_price"] or 0, self.percent.value()))

    def _recalc_spin(self, spin):
        for r in range(self.table.rowCount()):
            if self.table.cellWidget(r, 3) is spin:
                self._recalc(r)

    def _recalc(self, r):
        item, price = self._rows[r], self.table.cellWidget(r, 3).value()
        normal = item["sell_price"] or 0
        margin = special_ctrl.margin_pct(price, item["cost_price"], item["tax_rate"])
        self.table.item(r, 4).setText(f"{(1 - price / normal) * 100:.0f}%" if normal else "\u2014")
        self.table.item(r, 5).setText("\u2014" if margin is None else f"{margin:.0f}%")
        self.table.item(r, 5).setForeground(
            Qt.GlobalColor.red if margin is not None and margin < 0 else Qt.GlobalColor.white)
        self._update_note()

    def _update_note(self):
        below_cost = not_cheaper = 0
        for r, item in enumerate(self._rows):
            spin = self.table.cellWidget(r, 3)
            if spin is None:
                continue
            margin = special_ctrl.margin_pct(spin.value(), item["cost_price"], item["tax_rate"])
            below_cost += margin is not None and margin < 0
            not_cheaper += spin.value() >= (item["sell_price"] or 0)
        parts = []
        if below_cost:
            parts.append(f"{below_cost} product(s) below cost.")
        if not_cheaper:
            parts.append(f"{not_cheaper} product(s) not cheaper than the normal price.")
        self.note.setText("  ".join(parts))

    # ── Saving ────────────────────────────────────────────────────────────
    def _save(self) -> bool:
        prices = {item["barcode"]: self.table.cellWidget(r, 3).value()
                  for r, item in enumerate(self._rows)}
        try:
            self.special_id = special_ctrl.save(
                self.special_id, self.name.text(), self.start.date().toPyDate(),
                self.end.date().toPyDate(), self.active.isChecked(), prices)
        except ValueError as e:
            QMessageBox.warning(self, "Cannot save", str(e))
            return False
        if self.on_save:
            self.on_save()
        return True

    def _save_and_close(self):
        # A product taken out of a running special still has its old till price.
        removed = []
        if self.special_id:
            old = special_ctrl.get_by_id(self.special_id)
            if old["start_done_at"] and not old["end_done_at"]:
                removed = [i["description"] for i in special_ctrl.get_items(self.special_id)
                           if i["barcode"] not in self._barcodes()]
        if self._save():
            if removed:
                QMessageBox.information(
                    self, "Change prices back",
                    "Put these back to normal price in ATRIA:\n" + "\n".join(removed))
            self.close()

    def _print(self, what):
        if not self._save():
            return
        try:
            if what == "tickets":
                path = special_ctrl.write_tickets_pdf(self.special_id)
            else:
                path = special_ctrl.write_sheet_pdf(self.special_id, what)
            open_with_default_app(path)
        except Exception as e:
            logging.exception("Could not print the special")
            QMessageBox.warning(self, "Print", str(e))

    def _delete(self):
        answer = QMessageBox.question(
            self, "Delete special",
            "Delete this special? If its prices are in ATRIA, change them back first "
            "(print the end sheet), as the reminder is deleted too.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes:
            special_ctrl.delete(self.special_id)
            if self.on_save:
                self.on_save()
            self.close()
