from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QPushButton, QTableWidget, QTableWidgetItem,
    QLabel, QHeaderView, QLineEdit, QDateEdit, QCheckBox, QComboBox, QSpinBox, QMessageBox,
)
from PyQt6.QtCore import Qt, QDate

import controllers.season_controller as season_ctrl
import controllers.supplier_controller as supplier_ctrl
import controllers.department_controller as department_ctrl
import config.styles as styles
from utils.error_dialog import show_error

_YEAR = 2000   # a leap year, so 29 Feb can be picked; the year itself is not stored
_NORMAL_MIN, _NORMAL_MAX, _MIN, _MAX = 2, 3, 4, 5


def md_text(md) -> str:
    return QDate(_YEAR, int(md[:2]), int(md[3:])).toString("d MMM")


class SeasonEdit(QDialog):
    def __init__(self, season_id=None, parent=None):
        super().__init__(parent)
        self.season_id = season_id
        self.setWindowTitle("Edit Season" if season_id else "Add Season")
        self.resize(900, 640)
        self._build_ui()
        if season_id:
            self._fill(season_ctrl.get_by_id(season_id))

    def _date_edit(self, month, day):
        edit = QDateEdit(QDate(_YEAR, month, day))
        edit.setDisplayFormat("d MMMM")
        edit.setDateRange(QDate(_YEAR, 1, 1), QDate(_YEAR, 12, 31))
        edit.setCalendarPopup(True)
        return edit

    def _build_ui(self):
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText("e.g. Christmas puddings")
        form.addRow("Name *", self.name)
        self.start = self._date_edit(11, 1)
        self.end = self._date_edit(12, 24)
        form.addRow("From (every year)", self.start)
        form.addRow("To (inclusive)", self.end)
        self.active = QCheckBox("Season is switched on")
        self.active.setChecked(True)
        form.addRow("", self.active)
        layout.addLayout(form)

        add = QHBoxLayout()
        self.supplier = QComboBox()
        for s in supplier_ctrl.get_all():
            self.supplier.addItem(s["name"], s["id"])
        add.addWidget(self.supplier, 1)
        add.addWidget(self._button("Add supplier's products", self._add_supplier))
        self.group = QComboBox()
        for g in department_ctrl.get_all_groups():
            self.group.addItem(f"{g['dept_name']} / {g['name']}", g["id"])
        add.addWidget(self.group, 1)
        add.addWidget(self._button("Add group's products", self._add_group))
        layout.addLayout(add)

        one = QHBoxLayout()
        self.code = QLineEdit()
        self.code.setPlaceholderText("Barcode or PLU, then Enter")
        self.code.returnPressed.connect(self._add_one)
        one.addWidget(self.code)
        one.addStretch()
        one.addWidget(QLabel("Season Min and Max = normal Max +"))
        self.extra = QSpinBox()
        self.extra.setRange(0, 9999)
        self.extra.setValue(2)
        one.addWidget(self.extra)
        one.addWidget(self._button("Apply to all rows", self._apply_extra))
        one.addWidget(self._button("Remove selected", self._remove))
        layout.addLayout(one)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Barcode", "Description", "Normal Min", "Normal Max", "Season Min", "Season Max"])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 140)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        layout.addWidget(self.table)

        bottom = QHBoxLayout()
        self.count = QLabel("0 product(s)")
        self.count.setStyleSheet(styles.STYLE_LABEL_MUTED)
        bottom.addWidget(self.count)
        bottom.addStretch()
        if self.season_id:
            bottom.addWidget(self._button("Delete season", self._delete))
        bottom.addWidget(self._button("Cancel", self.reject))
        bottom.addWidget(self._button("Save", self._save))
        layout.addLayout(bottom)

    def _button(self, text, slot):
        button = QPushButton(text)
        button.setAutoDefault(False)   # Enter in the barcode box must not press it
        button.clicked.connect(lambda _=False: slot())
        return button

    def _fill(self, season):
        self.name.setText(season["name"])
        for edit, md in ((self.start, season["start_md"]), (self.end, season["end_md"])):
            edit.setDate(QDate(_YEAR, int(md[:2]), int(md[3:])))
        self.active.setChecked(bool(season["active"]))
        self._add_rows(season_ctrl.get_items(self.season_id))

    def _barcodes(self):
        return [self.table.item(r, 0).text() for r in range(self.table.rowCount())]

    def _spin(self, value):
        spin = QSpinBox()
        spin.setRange(0, 99999)
        spin.setValue(round(value or 0))
        return spin

    def _add_rows(self, products):
        """Append products not already listed, starting at their normal levels."""
        have = set(self._barcodes())
        for p in products:
            if p["barcode"] in have:
                continue
            r = self.table.rowCount()
            self.table.insertRow(r)
            values = (p["barcode"], p["description"],
                      f"{p['normal_min']:g}", f"{p['normal_max']:g}")
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(r, column, item)
            self.table.setCellWidget(r, _MIN, self._spin(p.get("min_qty", p["normal_min"])))
            self.table.setCellWidget(r, _MAX, self._spin(p.get("max_qty", p["normal_max"])))
        self.count.setText(f"{self.table.rowCount()} product(s)")

    def _add_supplier(self):
        if self.supplier.currentData() is not None:
            self._add_rows(season_ctrl.get_supplier_products(self.supplier.currentData()))

    def _add_group(self):
        if self.group.currentData() is not None:
            self._add_rows(season_ctrl.get_group_products(self.group.currentData()))

    def _add_one(self):
        product = season_ctrl.find_product(self.code.text())
        if not product:
            QMessageBox.warning(self, "Season", "No active product has that barcode or PLU.")
            return
        self._add_rows([product])
        self.code.clear()

    def _apply_extra(self):
        for r in range(self.table.rowCount()):
            level = round(float(self.table.item(r, _NORMAL_MAX).text())) + self.extra.value()
            self.table.cellWidget(r, _MIN).setValue(level)
            self.table.cellWidget(r, _MAX).setValue(level)

    def _remove(self):
        for r in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(r)
        self.count.setText(f"{self.table.rowCount()} product(s)")

    def _save(self):
        levels = [(barcode, self.table.cellWidget(r, _MIN).value(),
                   self.table.cellWidget(r, _MAX).value())
                  for r, barcode in enumerate(self._barcodes())]
        try:
            self.season_id = season_ctrl.save(
                self.season_id, self.name.text(),
                start_md=self.start.date().toString("MM-dd"),
                end_md=self.end.date().toString("MM-dd"),
                active=self.active.isChecked(), levels=levels)
        except ValueError as e:
            QMessageBox.warning(self, "Season", str(e))
            return
        except Exception as e:
            show_error(self, "Could not save the season", e)
            return
        self.accept()

    def _delete(self):
        if QMessageBox.question(
                self, "Delete season",
                "Delete this season? Products keep their normal Min/Max."
        ) == QMessageBox.StandardButton.Yes:
            season_ctrl.delete(self.season_id)
            self.accept()
