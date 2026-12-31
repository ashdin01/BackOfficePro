from PyQt6.QtWidgets import (
    QVBoxLayout, QHBoxLayout, QPushButton, QTableWidget, QTableWidgetItem, QLabel, QHeaderView,
)
from PyQt6.QtCore import Qt

import controllers.season_controller as season_ctrl
import config.styles as styles
from utils.keyboard_mixin import KeyboardMixin
from views.base_view import BaseView
from views.seasons.season_edit import SeasonEdit, md_text


class SeasonList(KeyboardMixin, BaseView):
    def __init__(self):
        super().__init__()
        self._build_ui()
        self.load()

    def showEvent(self, event):
        super().showEvent(event)
        self.load()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        title = QLabel("Seasons")
        title.setStyleSheet(f"font-size: 18px; font-weight: bold; color: {styles.CLR_TEXT};")
        top.addWidget(title)
        top.addStretch()
        add = QPushButton("+ Add Season")
        add.setFixedHeight(32)
        add.clicked.connect(lambda: self._open(None))
        top.addWidget(add)
        layout.addLayout(top)

        note = QLabel("Seasonal Min/Max levels, repeating every year. Between the two dates they "
                      "replace a product's normal levels; normal levels are not changed.")
        note.setStyleSheet(styles.STYLE_LABEL_MUTED)
        note.setWordWrap(True)
        layout.addWidget(note)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Name", "From", "To", "Products", "Status"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in ((1, 100), (2, 100), (3, 90), (4, 120)):
            self.table.setColumnWidth(column, width)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.doubleClicked.connect(self._edit)
        layout.addWidget(self.table)
        self.setup_keyboard(table=self.table)

    def _load(self):
        self.table.setRowCount(0)
        for row in season_ctrl.get_all():
            r = self.table.rowCount()
            self.table.insertRow(r)
            values = (row["name"], md_text(row["start_md"]), md_text(row["end_md"]),
                      str(row["item_count"]), row["status"])
            for column, value in enumerate(values):
                self.table.setItem(r, column, QTableWidgetItem(value))
            self.table.item(r, 0).setData(Qt.ItemDataRole.UserRole, row["id"])

    def _open(self, season_id):
        SeasonEdit(season_id, parent=self).exec()
        self.load()

    def _edit(self):
        row = self.table.currentRow()
        if row >= 0:
            self._open(self.table.item(row, 0).data(Qt.ItemDataRole.UserRole))
