from datetime import date

from PyQt6.QtWidgets import (
    QVBoxLayout, QHBoxLayout, QPushButton, QTableWidget, QTableWidgetItem,
    QLabel, QHeaderView,
)
from PyQt6.QtCore import Qt

import controllers.special_controller as special_ctrl
import config.styles as styles
from utils.keyboard_mixin import KeyboardMixin
from utils.text_search import matches_all_words
from views.base_view import BaseView
from views.widgets.search_bar import SearchBar


def _day(iso):
    return f"{date.fromisoformat(iso):%a %d %b %Y}"


class SpecialList(KeyboardMixin, BaseView):
    def __init__(self):
        super().__init__()
        self._open_wins = []
        self._build_ui()
        self.load()

    def showEvent(self, event):
        super().showEvent(event)
        self.load()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        title = QLabel("Specials")
        title.setStyleSheet(f"font-size: 18px; font-weight: bold; color: {styles.CLR_TEXT};")
        top.addWidget(title)
        top.addStretch()
        add = QPushButton("+ Add Special")
        add.setFixedHeight(32)
        add.clicked.connect(self._add)
        top.addWidget(add)
        layout.addLayout(top)

        note = QLabel(
            "Sale prices from a start date to an end date. Normal prices are not changed. "
            "Change ATRIA by hand: the home screen reminds you when each special starts and ends.")
        note.setStyleSheet(styles.STYLE_LABEL_MUTED)
        note.setWordWrap(True)
        layout.addWidget(note)

        self.search = SearchBar("Search specials\u2026", interval=300)
        self.search.search_changed.connect(lambda _: self.load())
        layout.addWidget(self.search)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Name", "Starts", "Ends", "Products", "Status"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in ((1, 150), (2, 150), (3, 90), (4, 110)):
            self.table.setColumnWidth(column, width)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.doubleClicked.connect(self._edit)
        layout.addWidget(self.table)

        self.status = QLabel("")
        self.status.setStyleSheet(styles.STYLE_LABEL_MUTED)
        layout.addWidget(self.status)
        self.setup_keyboard(table=self.table)

    def _load(self):
        term = self.search.text()
        self.table.setRowCount(0)
        for row in special_ctrl.get_all():
            if term and not matches_all_words(term, row["name"], row["status"]):
                continue
            r = self.table.rowCount()
            self.table.insertRow(r)
            values = (row["name"], _day(row["start_date"]), _day(row["end_date"]),
                      str(row["item_count"]), row["status"])
            for column, value in enumerate(values):
                self.table.setItem(r, column, QTableWidgetItem(value))
            self.table.item(r, 0).setData(Qt.ItemDataRole.UserRole, row["id"])
        self.status.setText(f"{self.table.rowCount()} special(s)")

    def _open(self, special_id=None):
        from views.specials.special_edit import SpecialEdit
        win = SpecialEdit(special_id=special_id, on_save=self.load)
        win.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        win.destroyed.connect(lambda _=None, w=win: self._open_wins.remove(w)
                              if w in self._open_wins else None)
        self._open_wins.append(win)
        win.show()

    def _add(self):
        self._open()

    def _edit(self):
        row = self.table.currentRow()
        if row >= 0:
            self._open(self.table.item(row, 0).data(Qt.ItemDataRole.UserRole))
