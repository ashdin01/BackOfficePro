"""Choose several products at once, filtered by group and search words."""
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLineEdit, QComboBox, QTableWidget,
    QTableWidgetItem, QHeaderView, QPushButton, QLabel, QAbstractItemView,
)
from PyQt6.QtCore import Qt

import controllers.product_controller as product_ctrl
import config.styles as styles
from utils.text_search import matches_all_words


class ProductMultiPicker(QDialog):
    """After exec() returns Accepted, .barcodes lists the chosen products."""

    def __init__(self, title="Add products", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumSize(720, 520)
        self.barcodes = []
        self._chosen = set()
        self._products = [dict(p) for p in product_ctrl.get_all_products(active_only=True)]

        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search by description, PLU or barcode\u2026")
        top.addWidget(self.search, 1)
        self.group = QComboBox()
        self.group.addItem("All groups", None)
        for name in sorted({p["group_name"] for p in self._products if p["group_name"]}):
            self.group.addItem(name, name)
        top.addWidget(self.group)
        layout.addLayout(top)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["PLU", "Description", "Group", "Price"])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.itemChanged.connect(self._ticked)
        layout.addWidget(self.table)

        row = QHBoxLayout()
        all_btn = QPushButton("Tick all shown")
        all_btn.clicked.connect(self._tick_shown)
        row.addWidget(all_btn)
        self.count = QLabel("")
        self.count.setStyleSheet(styles.STYLE_LABEL_MUTED)
        row.addWidget(self.count)
        row.addStretch()
        add_btn = QPushButton("Add ticked")
        add_btn.clicked.connect(self._done)
        row.addWidget(add_btn)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        for button in (all_btn, add_btn, cancel):
            button.setAutoDefault(False)
        layout.addLayout(row)

        self.search.textChanged.connect(self._fill)
        self.group.currentIndexChanged.connect(self._fill)
        self._fill()
        self.search.setFocus()

    def _fill(self):
        term, group = self.search.text(), self.group.currentData()
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for p in self._products:
            if group and p["group_name"] != group:
                continue
            if term and not matches_all_words(term, p["description"], p["plu"], p["barcode"]):
                continue
            r = self.table.rowCount()
            self.table.insertRow(r)
            first = QTableWidgetItem(p["plu"] or "")
            first.setData(Qt.ItemDataRole.UserRole, p["barcode"])
            first.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            first.setCheckState(Qt.CheckState.Checked if p["barcode"] in self._chosen
                                else Qt.CheckState.Unchecked)
            self.table.setItem(r, 0, first)
            self.table.setItem(r, 1, QTableWidgetItem(p["description"] or ""))
            self.table.setItem(r, 2, QTableWidgetItem(p["group_name"] or ""))
            self.table.setItem(r, 3, QTableWidgetItem(f"${p['sell_price'] or 0:.2f}"))
        self.table.blockSignals(False)
        self._update_count()

    def _ticked(self, item):
        barcode = item.data(Qt.ItemDataRole.UserRole)
        if not barcode:
            return
        if item.checkState() == Qt.CheckState.Checked:
            self._chosen.add(barcode)
        else:
            self._chosen.discard(barcode)
        self._update_count()

    def _tick_shown(self):
        for r in range(self.table.rowCount()):
            self.table.item(r, 0).setCheckState(Qt.CheckState.Checked)

    def _update_count(self):
        self.count.setText(f"{len(self._chosen)} ticked")

    def _done(self):
        self.barcodes = [p["barcode"] for p in self._products if p["barcode"] in self._chosen]
        self.accept()
