"""Sales Report > Hourly tab: day view (chart + table), weekday x hour heatmap,
and a date-by-date comparison with CSV / PDF export.
Figures come from the ATRIA Customer Movement import; sales are GST-inclusive."""
import csv
import logging

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QDateEdit, QTabWidget,
    QTableWidget, QTableWidgetItem, QComboBox, QPushButton, QCheckBox,
    QListWidget, QListWidgetItem, QFileDialog, QMessageBox,
)
from PyQt6.QtCore import Qt, QDate, QRectF
from PyQt6.QtGui import QColor, QPainter, QPen

import config.styles as styles
import controllers.hourly_sales_controller as ctrl
from utils.error_dialog import show_error
from utils.open_file import open_with_default_app

HOUR_MIN, HOUR_MAX = 6, 21   # display range; widened if data falls outside


class HourBarChart(QWidget):
    """Customers by hour as bars, with sales $ as a line on a second scale."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(200)
        self._rows = {}

    def set_rows(self, rows: list):
        self._rows = {r["hour"]: r for r in rows}
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        if not self._rows:
            p.setPen(QColor(styles.CLR_MUTED))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No hourly data for this day")
            return
        lo = min(HOUR_MIN, min(self._rows)); hi = max(HOUR_MAX, max(self._rows))
        hours = list(range(lo, hi + 1))
        left, bottom, top = 36, 22, 8
        pw, ph = w - left - 8, h - bottom - top
        max_c = max(r["customers"] for r in self._rows.values()) or 1
        max_s = max(r["sales_dollars"] for r in self._rows.values()) or 1
        slot = pw / len(hours)
        p.setPen(QColor(styles.CLR_MUTED))
        p.drawText(2, top + 10, str(max_c))
        pts = []
        for i, hr in enumerate(hours):
            x = left + i * slot
            p.drawText(QRectF(x, h - bottom + 4, slot, 16), Qt.AlignmentFlag.AlignCenter, ctrl.hour_label(hr))
            r = self._rows.get(hr)
            if not r:
                continue
            bh = ph * r["customers"] / max_c
            p.fillRect(QRectF(x + slot * 0.15, top + ph - bh, slot * 0.7, bh), QColor(styles.CLR_ACCENT))
            pts.append((x + slot / 2, top + ph - ph * r["sales_dollars"] / max_s))
        p.setPen(QPen(QColor(styles.CLR_ORANGE), 2))
        for a, b in zip(pts, pts[1:]):
            p.drawLine(int(a[0]), int(a[1]), int(b[0]), int(b[1]))
        for x, y in pts:
            p.drawEllipse(int(x) - 3, int(y) - 3, 6, 6)


class HourlySalesTab(QWidget):
    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        src_row = QHBoxLayout(); src_row.addWidget(QLabel("Source:"))
        self.source = QComboBox()
        self.source.addItem("ATRIA (hourly import)", ctrl.SOURCE_ATRIA)
        self.source.addItem("RetailPOS", ctrl.SOURCE_POS)
        self.source.currentIndexChanged.connect(lambda *_: self.refresh())
        src_row.addWidget(self.source); src_row.addStretch(); lay.addLayout(src_row)
        self.status = QLabel("")
        self.status.setStyleSheet(f"color:{styles.CLR_MUTED};font-size:11px;")
        lay.addWidget(self.status)
        self.sub = QTabWidget()
        lay.addWidget(self.sub)
        self._build_day()
        self._build_range()
        self._build_compare()
        self.refresh()

    # ── Day view ──
    def _build_day(self):
        w = QWidget(); l = QVBoxLayout(w)
        row = QHBoxLayout(); row.addWidget(QLabel("Date:"))
        self.day_edit = QDateEdit(QDate.currentDate().addDays(-1))
        self.day_edit.setCalendarPopup(True); self.day_edit.setDisplayFormat("dd/MM/yyyy")
        self.day_edit.dateChanged.connect(self.load_day)
        row.addWidget(self.day_edit); row.addStretch(); l.addLayout(row)
        self.chart = HourBarChart(); l.addWidget(self.chart)
        self.day_table = QTableWidget(0, 5)
        self.day_table.setHorizontalHeaderLabels(
            ["Hour", "Customers", "Sales $ (inc GST)", "Items / Cust", "$ / Cust"])
        self.day_table.horizontalHeader().setStretchLastSection(True)
        self.day_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        l.addWidget(self.day_table)
        self.sub.addTab(w, "Day")

    def load_day(self, *_):
        day = self.day_edit.date().toString("yyyy-MM-dd")
        rows = ctrl.day_hours(day, self.source.currentData())
        self.chart.set_rows(rows)
        self.day_table.setRowCount(len(rows) + 1)
        def put(r, c, text, bold=False):
            it = QTableWidgetItem(text)
            it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if bold:
                f = it.font(); f.setBold(True); it.setFont(f)
            self.day_table.setItem(r, c, it)
        for i, r in enumerate(rows):
            put(i, 0, f"{ctrl.hour_label(r['hour'])} - {ctrl.hour_label((r['hour'] + 1) % 24)}")
            put(i, 1, str(r["customers"]))
            put(i, 2, f"${r['sales_dollars']:,.2f}")
            put(i, 3, f"{r['items_per_customer'] or 0:.2f}")
            put(i, 4, f"${r['sales_per_customer'] or 0:,.2f}")
        tc = sum(r["customers"] for r in rows); ts = sum(r["sales_dollars"] for r in rows)
        n = len(rows)
        put(n, 0, "Total", True); put(n, 1, str(tc), True); put(n, 2, f"${ts:,.2f}", True)
        put(n, 3, "", True); put(n, 4, f"${ts / tc:,.2f}" if tc else "", True)

    # ── Range view ──
    def _build_range(self):
        w = QWidget(); l = QVBoxLayout(w)
        row = QHBoxLayout()
        row.addWidget(QLabel("From:"))
        self.r_from = QDateEdit(QDate.currentDate().addDays(-90))
        self.r_to = QDateEdit(QDate.currentDate())
        for d in (self.r_from, self.r_to):
            d.setCalendarPopup(True); d.setDisplayFormat("dd/MM/yyyy"); row.addWidget(d)
            if d is self.r_from:
                row.addWidget(QLabel("To:"))
        self.metric = QComboBox(); self.metric.addItems(["Average customers", "Average sales $ (inc GST)"])
        row.addWidget(self.metric)
        self.wd_boxes = []
        for i, name in enumerate(ctrl.WEEKDAYS):
            cb = QCheckBox(name); cb.setChecked(True); self.wd_boxes.append(cb); row.addWidget(cb)
        go = QPushButton("Apply"); go.clicked.connect(self.load_range); row.addWidget(go)
        row.addStretch(); l.addLayout(row)
        self.heat = QTableWidget(0, 0)
        self.heat.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        l.addWidget(self.heat)
        self.heat_note = QLabel("")
        self.heat_note.setStyleSheet(f"color:{styles.CLR_MUTED};font-size:11px;")
        l.addWidget(self.heat_note)
        self.sub.addTab(w, "Weekday × Hour")

    def load_range(self, *_):
        wds = [i for i, cb in enumerate(self.wd_boxes) if cb.isChecked()]
        data = ctrl.weekday_hour_averages(
            self.r_from.date().toString("yyyy-MM-dd"),
            self.r_to.date().toString("yyyy-MM-dd"), wds, self.source.currentData())
        use_sales = self.metric.currentIndex() == 1
        cells = data["cells"]
        hours_used = sorted({h for (_, h) in cells}) or []
        lo = min([HOUR_MIN] + hours_used); hi = max([HOUR_MAX] + hours_used)
        hours = list(range(lo, hi + 1))
        self.heat.setRowCount(len(wds)); self.heat.setColumnCount(len(hours))
        self.heat.setHorizontalHeaderLabels([ctrl.hour_label(h) for h in hours])
        self.heat.setVerticalHeaderLabels([ctrl.WEEKDAYS[i] for i in wds])
        vals = {k: v[1 if use_sales else 0] for k, v in cells.items()}
        peak = max(vals.values(), default=0) or 1
        for r, wd in enumerate(wds):
            for c, h in enumerate(hours):
                v = vals.get((wd, h))
                text = "" if v is None else (f"${v:,.0f}" if use_sales else f"{v:.1f}")
                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                frac = (v or 0) / peak
                it.setBackground(QColor(21, 101, 192, int(30 + 200 * frac)) if v else QColor(0, 0, 0, 0))
                self.heat.setItem(r, c, it)
        self.heat_note.setText(
            "Averages over days traded: " + ", ".join(
                f"{ctrl.WEEKDAYS[i]} {data['days'].get(i, 0)}" for i in wds))

    # ── Compare dates view ──
    def _build_compare(self):
        w = QWidget(); l = QVBoxLayout(w)
        row = QHBoxLayout()
        row.addWidget(QLabel("From:"))
        self.c_from = QDateEdit(QDate.currentDate().addDays(-90))
        self.c_to = QDateEdit(QDate.currentDate())
        for d in (self.c_from, self.c_to):
            d.setCalendarPopup(True); d.setDisplayFormat("dd/MM/yyyy"); row.addWidget(d)
            if d is self.c_from:
                row.addWidget(QLabel("To:"))
        self.c_weekday = QComboBox()
        for i, name in enumerate(["Mondays", "Tuesdays", "Wednesdays", "Thursdays",
                                  "Fridays", "Saturdays", "Sundays"]):
            self.c_weekday.addItem(name, i)
        self.c_weekday.addItem("All days", None)
        self.c_weekday.setCurrentIndex(1)
        self.c_metric = QComboBox()
        for key, label in ctrl.METRICS.items():
            self.c_metric.addItem(label, key)
        row.addWidget(QLabel("Show:")); row.addWidget(self.c_weekday); row.addWidget(self.c_metric)
        row.addStretch()
        for label, slot in (("Export CSV", self.export_csv), ("Export PDF", self.export_pdf)):
            b = QPushButton(label); b.clicked.connect(slot); row.addWidget(b)
        l.addLayout(row)

        body = QHBoxLayout(); side = QVBoxLayout()
        pick = QHBoxLayout()
        for label, state in (("All", Qt.CheckState.Checked), ("None", Qt.CheckState.Unchecked)):
            b = QPushButton(label)
            b.clicked.connect(lambda *_, s=state: self._check_all(s))
            pick.addWidget(b)
        side.addLayout(pick)
        self.c_dates = QListWidget(); self.c_dates.setFixedWidth(170)
        self.c_dates.itemChanged.connect(lambda *_: self.load_compare())
        side.addWidget(self.c_dates); body.addLayout(side)
        self.c_table = QTableWidget(0, 0)
        self.c_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        body.addWidget(self.c_table); l.addLayout(body)

        self.c_from.dateChanged.connect(lambda *_: self.load_compare_dates())
        self.c_to.dateChanged.connect(lambda *_: self.load_compare_dates())
        self.c_weekday.currentIndexChanged.connect(lambda *_: self.load_compare_dates())
        self.c_metric.currentIndexChanged.connect(lambda *_: self.load_compare())
        self.sub.addTab(w, "Compare Dates")

    def load_compare_dates(self):
        """Rebuild the tick list (everything ticked) for the range and weekday."""
        wd = self.c_weekday.currentData()
        dates = ctrl.traded_dates(
            self.c_from.date().toString("yyyy-MM-dd"), self.c_to.date().toString("yyyy-MM-dd"),
            None if wd is None else [wd], self.source.currentData())
        self.c_dates.blockSignals(True)
        self.c_dates.clear()
        for d in dates:
            it = QListWidgetItem(QDate.fromString(d, "yyyy-MM-dd").toString("ddd dd/MM/yyyy"))
            it.setData(Qt.ItemDataRole.UserRole, d)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked)
            self.c_dates.addItem(it)
        self.c_dates.blockSignals(False)
        self.load_compare()

    def _check_all(self, state):
        self.c_dates.blockSignals(True)
        for i in range(self.c_dates.count()):
            self.c_dates.item(i).setCheckState(state)
        self.c_dates.blockSignals(False)
        self.load_compare()

    def _selected_dates(self) -> list:
        items = (self.c_dates.item(i) for i in range(self.c_dates.count()))
        return [it.data(Qt.ItemDataRole.UserRole) for it in items
                if it.checkState() == Qt.CheckState.Checked]

    def _compare_grid(self):
        return ctrl.comparison_grid(
            self._selected_dates(), self.c_metric.currentData(), self.source.currentData())

    def load_compare(self):
        """Hours down the side (fixed while scrolling), dates across."""
        headers, rows = self._compare_grid()
        self.c_table.setColumnCount(len(headers) - 1 if rows else 0)
        self.c_table.setRowCount(len(rows))
        if not rows:
            return
        self.c_table.setHorizontalHeaderLabels(headers[1:])
        self.c_table.setVerticalHeaderLabels([r[0] for r in rows])
        for r, values in enumerate(rows):
            for c, text in enumerate(values[1:]):
                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if r == len(rows) - 2:
                    f = it.font(); f.setBold(True); it.setFont(f)
                if r == len(rows) - 1 and text[:1] in ("+", "-") and len(text) > 1:
                    it.setForeground(QColor(styles.CLR_DANGER if text.startswith("-")
                                            else styles.CLR_SUCCESS_ALT))
                self.c_table.setItem(r, c, it)
        self.c_table.resizeColumnsToContents()

    def _export_path(self, kind: str):
        """Chosen file path for an export, or None if nothing to do."""
        dates = self._selected_dates()
        if not dates:
            QMessageBox.information(self, "Nothing to export", "Tick at least one date first.")
            return None
        name = f"hourly_{self.c_weekday.currentText()}_{dates[0]}_to_{dates[-1]}".replace(" ", "_")
        path, _ = QFileDialog.getSaveFileName(
            self, f"Export {kind.upper()}", f"{name}.{kind}", f"{kind.upper()} (*.{kind})")
        return path or None

    def _compare_subtitle(self) -> str:
        n = len(self._selected_dates())
        metric = self.c_metric.currentData()
        parts = [f"{self.c_weekday.currentText()}, {n} date{'s' if n != 1 else ''}",
                 f"Source: {self.source.currentText().split(' (')[0]}"]
        if metric != ctrl.METRIC_COMBINED:
            parts.append(self.c_metric.currentText())
        if metric != ctrl.METRIC_CUSTOMERS:
            parts.append("Sales inc GST")
        return "  |  ".join(parts)

    def _format_line(self) -> str:
        if self.c_metric.currentData() != ctrl.METRIC_COMBINED:
            return ""
        return "Format: Cust (% of daily customer) / Sales (% of daily sales)"

    def export_csv(self):
        path = self._export_path("csv")
        if not path:
            return
        headers, rows = ctrl.comparison_csv(
            self._selected_dates(), self.c_metric.currentData(), self.source.currentData())
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                w.writerow([self._compare_subtitle()])
                w.writerow(headers)
                w.writerows(rows)
        except OSError as e:
            logging.exception("Hourly CSV export failed")
            show_error(self, "Could not export the CSV.", e)
            return
        QMessageBox.information(self, "Exported", f"Saved to:\n{path}")

    def export_pdf(self):
        path = self._export_path("pdf")
        if not path:
            return
        try:
            from utils.hourly_compare_pdf import build_hourly_compare_pdf
            dates = self._selected_dates()
            headers, rows = self._compare_grid()
            store_name, store_details = ctrl.store_header()
            combined = self.c_metric.currentData() == ctrl.METRIC_COMBINED
            build_hourly_compare_pdf(
                path, headers, rows,
                ref=f"HR-{dates[0].replace('-', '')}-{dates[-1].replace('-', '')}",
                subtitle=self._compare_subtitle(), format_line=self._format_line(),
                store_name=store_name, store_details=store_details,
                dates_per_page=4 if combined else 8)
            open_with_default_app(path)
        except Exception as e:
            logging.exception("Hourly PDF export failed")
            show_error(self, "Could not export the PDF.", e)

    def refresh(self):
        pos = self.source.currentData() == ctrl.SOURCE_POS
        st = ctrl.last_import_status(self.source.currentData())
        self.status.setText(
            ("No RetailPOS sales yet." if pos else "No hourly imports yet.") if not st else
            f"Last RetailPOS sale received: {st['received_at']}" if pos else
            f"Last hourly import: {st['sale_date']} — {st['status']}"
            + (f" ({st['error_message']})" if st["status"] != "OK" and st["error_message"] else ""))
        self.load_day()
        self.load_range()
        self.load_compare_dates()
