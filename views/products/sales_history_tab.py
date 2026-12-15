"""'Sales over time' tab of a product's history dialog: chart, totals and table."""
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QTableWidget,
    QTableWidgetItem, QHeaderView, QToolTip,
)
from PyQt6.QtCore import Qt, QRectF
from PyQt6.QtGui import QColor, QPainter

import config.styles as styles
import controllers.sales_history_controller as ctrl
from utils.quantity import as_qty, fmt_qty

_LABEL_FORMAT = {"day": "%d %b", "week": "%d %b", "month": "%b %y"}
_LEFT, _BOTTOM, _TOP = 48, 22, 14


def _fmt(qty, unit):
    return f"{qty:,.2f}" if unit == "kg" else fmt_qty(qty, commas=True)


def _note(period):
    parts = []
    if period["current"]:
        parts.append("so far")
    if period["missing_days"]:
        days = period["missing_days"]
        parts.append(f"{days} day{'s' if days > 1 else ''} with no import")
    return ", ".join(parts)


class SalesBarChart(QWidget):
    """One bar per period; unfinished or gappy periods are drawn faded."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(220)
        self.setMouseTracking(True)
        self._periods, self._unit, self._group = [], "units", "week"

    def set_data(self, periods, unit, group):
        self._periods, self._unit, self._group = periods, unit, group
        self.update()

    def _slot(self):
        return (self.width() - _LEFT - 8) / max(len(self._periods), 1)

    def _label(self, period):
        return period["start"].strftime(_LABEL_FORMAT[self._group])

    def paintEvent(self, _):
        p = QPainter(self)
        if not any(per["qty"] for per in self._periods):
            p.setPen(QColor(styles.CLR_MUTED))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No sales in this range")
            return
        height = self.height() - _TOP - _BOTTOM
        peak = max(max(per["qty"] for per in self._periods), 1e-9)
        slot = self._slot()
        p.setPen(QColor(styles.CLR_MUTED))
        p.drawText(2, _TOP + 4, _fmt(peak, self._unit))
        p.drawText(2, _TOP + height, "0")
        p.drawLine(_LEFT, _TOP + height, self.width() - 8, _TOP + height)
        every = max(1, int(60 / slot) + 1)
        for i, per in enumerate(self._periods):
            x = _LEFT + i * slot
            bar = height * max(per["qty"], 0) / peak
            colour = QColor(styles.CLR_ACCENT)
            if per["current"] or per["missing_days"]:
                colour.setAlpha(100)
            p.fillRect(QRectF(x + slot * 0.1, _TOP + height - bar,
                              max(slot * 0.8, 1), bar), colour)
            if i % every == 0:
                p.drawText(QRectF(x, _TOP + height + 4, 60, 16),
                           Qt.AlignmentFlag.AlignLeft, self._label(per))

    def mouseMoveEvent(self, event):
        i = int((event.position().x() - _LEFT) // self._slot())
        if 0 <= i < len(self._periods):
            per = self._periods[i]
            note = _note(per)
            QToolTip.showText(
                event.globalPosition().toPoint(),
                f"{self._label(per)}: {_fmt(per['qty'], self._unit)} {self._unit}"
                + (f" ({note})" if note else ""), self)


class SalesHistoryTab(QWidget):
    def __init__(self, barcode):
        super().__init__()
        self.barcode = barcode
        layout = QVBoxLayout(self)

        row = QHBoxLayout()
        row.addWidget(QLabel("Range:"))
        self.range_cb = QComboBox()
        for days, label in ctrl.RANGES:
            self.range_cb.addItem(label, days)
        self.range_cb.setCurrentIndex(1)
        row.addWidget(self.range_cb)
        row.addWidget(QLabel("Group by:"))
        self.group_cb = QComboBox()
        for key, label in ctrl.GROUPS:
            self.group_cb.addItem(label, key)
        row.addWidget(self.group_cb)
        row.addStretch()
        layout.addLayout(row)

        self.chart = SalesBarChart()
        layout.addWidget(self.chart)
        self.summary = QLabel()
        layout.addWidget(self.summary)

        self.table = QTableWidget()
        self.table.setColumnCount(5)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 140)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        layout.addWidget(self.table)

        self.range_cb.currentIndexChanged.connect(self.load)
        self.group_cb.currentIndexChanged.connect(self.load)
        self.load()

    def load(self):
        group = self.group_cb.currentData()
        data = ctrl.get_history(self.barcode, group, self.range_cb.currentData())
        unit, periods = data["unit"], data["periods"]
        self.chart.set_data(periods, unit, group)

        if not data["has_key"]:
            self.summary.setText("No PLU is mapped to this product, so there are no sales to show.")
        elif not periods:
            self.summary.setText("No sales have been imported yet.")
        else:
            best = max(per["qty"] for per in periods)
            self.summary.setText(
                f"Total {_fmt(data['total'], unit)} {unit}   ·   "
                f"Average {data['weekly_average']:,.1f} a week   ·   "
                f"Best {group} {_fmt(best, unit)}   ·   ${data['dollars']:,.2f}")

        heading = {"day": "Date", "week": "Week starting", "month": "Month"}[group]
        self.table.setHorizontalHeaderLabels(
            [heading, f"Sold ({unit})", "Sales $", f"Average per {unit.rstrip('s')}", "Note"])
        self.table.setRowCount(0)
        for per in reversed(periods):
            r = self.table.rowCount()
            self.table.insertRow(r)
            start = per["start"].strftime("%b %Y" if group == "month" else "%d %b %Y")
            average = f"${per['dollars'] / per['qty']:,.2f}" if per["qty"] > 0 else "—"
            for col, text in enumerate(
                    [start, _fmt(per["qty"], unit), f"${per['dollars']:,.2f}", average, _note(per)]):
                item = QTableWidgetItem(text)
                if col in (3,):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(r, col, item)
