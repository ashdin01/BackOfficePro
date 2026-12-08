from config.constants import CASH_SUPPLIER_CODE
from PyQt6.QtWidgets import (
    QWidget, QFormLayout, QLineEdit, QPushButton,
    QHBoxLayout, QVBoxLayout, QMessageBox, QCheckBox,
    QTextEdit, QDoubleSpinBox, QGroupBox, QLabel, QDateEdit
)
from PyQt6.QtCore import Qt, QDate
from utils.keyboard_mixin import KeyboardMixin
from utils.validators import validate_abn, validate_email, validate_phone, validate_bsb
from utils.error_dialog import show_error
from utils.money_field import money_field
import controllers.supplier_controller as supplier_ctrl
import config.styles as styles


class SupplierEdit(KeyboardMixin, QWidget):
    def __init__(self, supplier_id=None, on_save=None, current_user=None):
        super().__init__()
        self.supplier_id = supplier_id
        self.on_save = on_save
        self._role = (current_user or {}).get("role", "STAFF")
        self._saved_bank_account_name   = ''
        self._saved_bank_bsb            = ''
        self._saved_bank_account_number = ''
        self.setWindowTitle("Edit Supplier" if supplier_id else "Add Supplier")
        self.setMinimumWidth(880)
        self._build_ui()
        self._apply_role_permissions()
        self.setup_keyboard()
        if supplier_id:
            self._populate()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        # ── Two-column body ───────────────────────────────────────────
        columns = QHBoxLayout()
        columns.setSpacing(16)
        columns.setAlignment(Qt.AlignmentFlag.AlignTop)

        left  = QVBoxLayout()
        left.setSpacing(12)
        right = QVBoxLayout()
        right.setSpacing(12)

        # ── LEFT: Supplier Details ────────────────────────────────────
        details_group = QGroupBox("Supplier Details")
        details_form = QFormLayout(details_group)
        details_form.setSpacing(8)

        self.code    = QLineEdit()
        self.name    = QLineEdit()
        self.abn     = QLineEdit()
        self.contact = QLineEdit()
        self.phone   = QLineEdit()
        self.order_minimum = QDoubleSpinBox()
        self.order_minimum.setMaximum(999999)
        self.order_minimum.setDecimals(2)
        self.account = QLineEdit()
        self.terms   = QLineEdit()
        self.address = QTextEdit()
        self.address.setMaximumHeight(80)
        self.notes   = QTextEdit()
        self.notes.setMaximumHeight(80)
        self.active  = QCheckBox("Active")
        self.active.setChecked(True)
        self.trades_at_market = QCheckBox("Sells at the wholesale market")
        self.market_placeholder = QCheckBox("Placeholder only — never send it orders")

        details_form.addRow("Code *",         self.code)
        details_form.addRow("Market",         self.trades_at_market)
        details_form.addRow("",               self.market_placeholder)
        details_form.addRow("Company Name *", self.name)
        details_form.addRow("ABN",            self.abn)
        details_form.addRow("Contact Name",   self.contact)
        details_form.addRow("Phone",          self.phone)
        details_form.addRow("Order Minimum",  money_field(self.order_minimum))
        details_form.addRow("Account No.",    self.account)
        details_form.addRow("Payment Terms",  self.terms)
        details_form.addRow("Address",        self.address)
        details_form.addRow("Notes",          self.notes)
        details_form.addRow("",               self.active)
        left.addWidget(details_group)
        left.addStretch()

        # ── RIGHT: Sales Rep ──────────────────────────────────────────
        rep_group = QGroupBox("Sales Representative")
        rep_form = QFormLayout(rep_group)
        rep_form.setSpacing(8)

        self.rep_name  = QLineEdit()
        self.rep_phone = QLineEdit()
        self.email_rep = QLineEdit()
        self.email_rep.setPlaceholderText("e.g. diana@supplier.com.au")

        rep_form.addRow("Rep Name",  self.rep_name)
        rep_form.addRow("Rep Phone", self.rep_phone)
        rep_form.addRow("Rep Email", self.email_rep)
        right.addWidget(rep_group)

        # ── RIGHT: Email Addresses ────────────────────────────────────
        email_group = QGroupBox("Email Addresses")
        email_form = QFormLayout(email_group)
        email_form.setSpacing(8)

        self.email_orders   = QLineEdit()
        self.email_admin    = QLineEdit()
        self.email_accounts = QLineEdit()

        self.email_orders.setPlaceholderText("e.g. orders@supplier.com.au")
        self.email_admin.setPlaceholderText("e.g. admin@supplier.com.au")
        self.email_accounts.setPlaceholderText("e.g. accounts@supplier.com.au")

        email_form.addRow("Orders",   self.email_orders)
        email_form.addRow("Admin",    self.email_admin)
        email_form.addRow("Accounts", self.email_accounts)
        right.addWidget(email_group)

        # ── RIGHT: Order Days ─────────────────────────────────────────
        order_group = QGroupBox("Order Days")
        order_form = QFormLayout(order_group)
        order_form.setSpacing(8)

        days_row = QHBoxLayout()
        days_row.setSpacing(12)
        self._day_checks = {}
        for code, label in [('MON','Mon'), ('TUE','Tue'), ('WED','Wed'),
                             ('THU','Thu'), ('FRI','Fri'), ('SAT','Sat'), ('SUN','Sun')]:
            cb = QCheckBox(label)
            self._day_checks[code] = cb
            days_row.addWidget(cb)
        days_row.addStretch()

        order_hint = QLabel("Days an order should be placed with this supplier")
        order_hint.setStyleSheet(styles.STYLE_LABEL_MUTED)
        order_form.addRow("", order_hint)
        order_form.addRow("Order Days", days_row)

        # First Monday of the month
        self.order_first_monday = QCheckBox("First Monday of the month")
        order_form.addRow("", self.order_first_monday)

        # Fortnightly from a fixed start date
        fortnightly_row = QHBoxLayout()
        fortnightly_row.setSpacing(8)
        self.order_fortnightly = QCheckBox("Fortnightly from:")
        self.order_fortnightly_start = QDateEdit()
        self.order_fortnightly_start.setCalendarPopup(True)
        self.order_fortnightly_start.setDisplayFormat("dd/MM/yyyy")
        self.order_fortnightly_start.setDate(QDate.currentDate())
        self.order_fortnightly_start.setEnabled(False)
        self.order_fortnightly.toggled.connect(self.order_fortnightly_start.setEnabled)
        fortnightly_row.addWidget(self.order_fortnightly)
        fortnightly_row.addWidget(self.order_fortnightly_start)
        fortnightly_row.addStretch()
        order_form.addRow("", fortnightly_row)

        # Delivery days
        delivery_days_row = QHBoxLayout()
        delivery_days_row.setSpacing(12)
        self._delivery_day_checks = {}
        for code, label in [('MON','Mon'), ('TUE','Tue'), ('WED','Wed'),
                             ('THU','Thu'), ('FRI','Fri'), ('SAT','Sat'), ('SUN','Sun')]:
            cb = QCheckBox(label)
            self._delivery_day_checks[code] = cb
            delivery_days_row.addWidget(cb)
        delivery_days_row.addStretch()
        delivery_hint = QLabel("Days this supplier delivers (used for milk demand forecasting)")
        delivery_hint.setStyleSheet(styles.STYLE_LABEL_MUTED)
        order_form.addRow("", delivery_hint)
        order_form.addRow("Delivery Days", delivery_days_row)

        right.addWidget(order_group)

        # ── RIGHT: Online Ordering ────────────────────────────────────
        online_group = QGroupBox("Online Ordering")
        online_form = QFormLayout(online_group)
        online_form.setSpacing(8)

        self.online_order = QCheckBox("This supplier requires ordering via an online portal")
        self.online_order_note = QTextEdit()
        self.online_order_note.setMaximumHeight(70)
        self.online_order_note.setPlaceholderText(
            "e.g. Log in at https://portal.supplier.com.au and place order manually. Do NOT email this PO."
        )
        self.online_order_note.setEnabled(False)
        self.online_order.toggled.connect(self.online_order_note.setEnabled)

        online_form.addRow("", self.online_order)
        online_form.addRow("Instructions", self.online_order_note)
        right.addWidget(online_group)

        # ── RIGHT: Bank Details ───────────────────────────────────────
        self._bank_group = bank_group = QGroupBox("Bank Details")
        bank_form = QFormLayout(bank_group)
        bank_form.setSpacing(8)

        self.bank_account_name   = QLineEdit()
        self.bank_account_number = QLineEdit()

        self.bank_bsb = QLineEdit()
        self.bank_bsb.setPlaceholderText("e.g. 063-000")
        self.bank_bsb.setMaxLength(7)

        bsb_row = QHBoxLayout()
        bsb_row.setSpacing(6)
        bsb_row.addWidget(self.bank_bsb)
        self._bsb_indicator = QLabel("")
        self._bsb_indicator.setMinimumWidth(180)
        bsb_row.addWidget(self._bsb_indicator)
        bsb_row.addStretch()

        self.bank_bsb.textChanged.connect(self._on_bsb_changed)

        bank_form.addRow("Account Name",   self.bank_account_name)
        bank_form.addRow("BSB",            bsb_row)
        bank_form.addRow("Account Number", self.bank_account_number)
        right.addWidget(bank_group)
        right.addStretch()

        columns.addLayout(left,  stretch=1)
        columns.addLayout(right, stretch=1)
        root.addLayout(columns)

        # ── Buttons ───────────────────────────────────────────────────
        btns = QHBoxLayout()
        self._save_btn = save_btn = QPushButton("Save  [Ctrl+S]")
        save_btn.setFixedHeight(35)
        save_btn.setStyleSheet(
            f"QPushButton{{background:{styles.CLR_ACCENT};color:white;border:none;"
            "border-radius:4px;padding:0 18px;font-weight:bold;}"
            f"QPushButton:hover{{background:{styles.CLR_ACCENT_HOVER};}}"
        )
        save_btn.clicked.connect(self._save)
        cancel_btn = QPushButton("Cancel  [Esc]")
        cancel_btn.setFixedHeight(35)
        cancel_btn.clicked.connect(self.close)
        btns.addWidget(save_btn)
        btns.addWidget(cancel_btn)
        btns.addStretch()
        root.addLayout(btns)

    def _apply_role_permissions(self):
        """
        ADMIN    — full access (all fields editable, bank details editable).
        MANAGER  — can edit supplier details; bank details group is read-only.
        STAFF    — entire form is read-only; Save button hidden.
        """
        all_editable = [
            self.code, self.name, self.abn, self.contact, self.phone,
            self.order_minimum, self.account, self.terms, self.address, self.notes,
            self.active, self.rep_name, self.rep_phone,
            self.email_orders, self.email_admin, self.email_accounts, self.email_rep,
            self.online_order, self.online_order_note, self.trades_at_market,
            self.market_placeholder,
            self.order_fortnightly, self.order_fortnightly_start,
            self.order_first_monday,
        ]
        all_editable += list(self._day_checks.values())
        all_editable += list(self._delivery_day_checks.values())

        bank_fields = [self.bank_account_name, self.bank_bsb, self.bank_account_number]

        if self._role == "ADMIN":
            pass  # everything already enabled by default

        elif self._role == "MANAGER":
            for w in bank_fields:
                w.setReadOnly(True)
                w.setStyleSheet("background: #1a1a2e; color: #666;")
            self._bsb_indicator.setVisible(False)
            self._bank_group.setTitle("Bank Details  (Admin only)")

        else:  # STAFF or unknown
            for w in all_editable + bank_fields:
                if hasattr(w, 'setReadOnly'):
                    w.setReadOnly(True)
                    w.setStyleSheet("background: #1a1a2e; color: #666;")
                elif hasattr(w, 'setEnabled'):
                    w.setEnabled(False)
            self._save_btn.hide()
            self.setWindowTitle(
                ("View Supplier" if self.supplier_id else "Supplier") + "  [read-only]"
            )

    def _on_bsb_changed(self, text):
        """Auto-format BSB and show live bank identification."""
        from utils.validators import validate_bsb
        digits = ''.join(c for c in text if c.isdigit())

        # Auto-insert hyphen after 3 digits
        if len(digits) > 3:
            formatted = f"{digits[:3]}-{digits[3:6]}"
        else:
            formatted = digits

        if formatted != text:
            self.bank_bsb.blockSignals(True)
            self.bank_bsb.setText(formatted)
            self.bank_bsb.blockSignals(False)

        # Live indicator
        raw = self.bank_bsb.text().strip()
        if not raw:
            self._bsb_indicator.setText("")
            self._bsb_indicator.setStyleSheet("")
            return
        try:
            _, bank_name = validate_bsb(raw)
            if bank_name:
                self._bsb_indicator.setText(f"✓  {bank_name}")
                self._bsb_indicator.setStyleSheet(f"color: {styles.CLR_SUCCESS_ALT}; font-weight: bold;")
            else:
                self._bsb_indicator.setText("✓  Valid format")
                self._bsb_indicator.setStyleSheet(f"color: {styles.CLR_SUCCESS_ALT};")
        except ValueError:
            if len(digits) == 6:
                self._bsb_indicator.setText("✗  Invalid BSB")
                self._bsb_indicator.setStyleSheet("color: #ef5350;")
            else:
                self._bsb_indicator.setText("")
                self._bsb_indicator.setStyleSheet("")

    def _populate(self):
        s = supplier_ctrl.get_by_id(self.supplier_id)
        if not s:
            return
        keys = s.keys()
        self.code.setText(s['code'] or '')
        self.name.setText(s['name'] or '')
        self.abn.setText(s['abn'] if 'abn' in keys else '')
        self.contact.setText(s['contact_name'] or '')
        self.phone.setText(s['phone'] or '')
        self.account.setText(s['account_number'] or '')
        self.terms.setText(s['payment_terms'] or '')
        self.address.setText(s['address'] if 'address' in keys else '')
        self.notes.setText(s['notes'] or '')
        self.rep_name.setText(s['rep_name'] if 'rep_name' in keys else '')
        self.rep_phone.setText(s['rep_phone'] if 'rep_phone' in keys else '')
        self.order_minimum.setValue(
            float(s['order_minimum']) if 'order_minimum' in keys and s['order_minimum'] else 0
        )
        self.active.setChecked(bool(s['active']))

        # Email fields — fall back to legacy 'email' for orders if not yet migrated
        self.email_orders.setText(
            s['email_orders'] if 'email_orders' in keys and s['email_orders']
            else (s['email'] or '') if 'email' in keys else ''
        )
        self.email_admin.setText(s['email_admin'] if 'email_admin' in keys else '')
        self.email_accounts.setText(s['email_accounts'] if 'email_accounts' in keys else '')
        self.email_rep.setText(s['email_rep'] if 'email_rep' in keys else '')

        self.trades_at_market.setChecked(bool(s['trades_at_market']) if 'trades_at_market' in keys else False)
        self.market_placeholder.setChecked(
            bool(s['market_placeholder']) if 'market_placeholder' in keys else False)
        # Orders recognise the cash supplier by its code, so it stays fixed.
        if s['code'] == CASH_SUPPLIER_CODE:
            self.code.setReadOnly(True)

        is_online = bool(s['online_order']) if 'online_order' in keys else False
        self.online_order.setChecked(is_online)
        self.online_order_note.setEnabled(is_online)
        self.online_order_note.setText(s['online_order_note'] if 'online_order_note' in keys else '')

        saved_days = (s['order_days'] if 'order_days' in keys and s['order_days'] else '').upper()
        for code, cb in self._day_checks.items():
            cb.setChecked(code in saved_days.split(','))

        saved_delivery = (s['delivery_days'] if 'delivery_days' in keys and s['delivery_days'] else '').upper()
        for code, cb in self._delivery_day_checks.items():
            cb.setChecked(code in saved_delivery.split(','))

        self.order_first_monday.setChecked(
            bool(s['order_first_monday']) if 'order_first_monday' in keys else False
        )

        fn_start = s['order_fortnightly_start'] if 'order_fortnightly_start' in keys else ''
        if fn_start:
            d = QDate.fromString(fn_start, "yyyy-MM-dd")
            if d.isValid():
                self.order_fortnightly_start.setDate(d)
            self.order_fortnightly.setChecked(True)
        else:
            self.order_fortnightly.setChecked(False)

        self._saved_bank_account_name   = s['bank_account_name']   if 'bank_account_name'   in keys else ''
        self._saved_bank_bsb            = s['bank_bsb']            if 'bank_bsb'            in keys else ''
        self._saved_bank_account_number = s['bank_account_number'] if 'bank_account_number' in keys else ''
        self.bank_account_name.setText(self._saved_bank_account_name)
        self.bank_bsb.setText(self._saved_bank_bsb)
        self.bank_account_number.setText(self._saved_bank_account_number)

    def _save(self):
        code = self.code.text().strip()
        name = self.name.text().strip()

        errors = []
        if not code:
            errors.append("Code is required.")
        if not name:
            errors.append("Company Name is required.")

        bsb = bsb_bank = ""
        if self._role == "ADMIN":
            try:
                bsb, bsb_bank = validate_bsb(self.bank_bsb.text())
            except ValueError as e:
                errors.append(f"BSB: {e}")

        # Validate optional fields — collect all errors before blocking save
        abn = phone = rep_phone = ""
        email_orders = email_admin = email_accounts = email_rep = ""
        try:
            abn = validate_abn(self.abn.text())
        except ValueError as e:
            errors.append(f"ABN: {e}")
        try:
            phone = validate_phone(self.phone.text())
        except ValueError as e:
            errors.append(f"Phone: {e}")
        try:
            rep_phone = validate_phone(self.rep_phone.text())
        except ValueError as e:
            errors.append(f"Rep Phone: {e}")
        try:
            email_orders = validate_email(self.email_orders.text())
        except ValueError as e:
            errors.append(f"Orders Email: {e}")
        try:
            email_admin = validate_email(self.email_admin.text())
        except ValueError as e:
            errors.append(f"Admin Email: {e}")
        try:
            email_accounts = validate_email(self.email_accounts.text())
        except ValueError as e:
            errors.append(f"Accounts Email: {e}")
        try:
            email_rep = validate_email(self.email_rep.text())
        except ValueError as e:
            errors.append(f"Rep Email: {e}")

        if errors:
            QMessageBox.warning(self, "Validation", "\n".join(errors))
            return

        # Normalise ABN display (formatted value written back to widget)
        if abn:
            self.abn.setText(abn)

        order_days = ','.join(c for c, cb in self._day_checks.items() if cb.isChecked())
        delivery_days = ','.join(c for c, cb in self._delivery_day_checks.items() if cb.isChecked())
        order_first_monday = int(self.order_first_monday.isChecked())
        order_fortnightly_start = (
            self.order_fortnightly_start.date().toString("yyyy-MM-dd")
            if self.order_fortnightly.isChecked() else ''
        )

        try:
            if self.supplier_id:
                supplier_ctrl.update(
                    self.supplier_id, code, name,
                    self.contact.text().strip(),
                    phone,
                    self.account.text().strip(),
                    self.terms.text().strip(),
                    self.address.toPlainText().strip(),
                    self.notes.toPlainText().strip(),
                    int(self.active.isChecked()),
                    abn=abn,
                    rep_name=self.rep_name.text().strip(),
                    rep_phone=rep_phone,
                    order_minimum=self.order_minimum.value(),
                    email_orders=email_orders,
                    email_admin=email_admin,
                    email_accounts=email_accounts,
                    email_rep=email_rep,
                    trades_at_market=int(self.trades_at_market.isChecked()),
                    market_placeholder=int(self.market_placeholder.isChecked()),
                    online_order=int(self.online_order.isChecked()),
                    online_order_note=self.online_order_note.toPlainText().strip(),
                    order_days=order_days,
                    order_first_monday=order_first_monday,
                    order_fortnightly_start=order_fortnightly_start,
                    delivery_days=delivery_days,
                    bank_account_name=self.bank_account_name.text().strip() if self._role == "ADMIN" else self._saved_bank_account_name,
                    bank_bsb=bsb if self._role == "ADMIN" else self._saved_bank_bsb,
                    bank_account_number=self.bank_account_number.text().strip() if self._role == "ADMIN" else self._saved_bank_account_number,
                )
            else:
                supplier_ctrl.create(
                    code, name,
                    contact_name=self.contact.text().strip(),
                    phone=phone,
                    account_number=self.account.text().strip(),
                    payment_terms=self.terms.text().strip(),
                    address=self.address.toPlainText().strip(),
                    notes=self.notes.toPlainText().strip(),
                    abn=abn,
                    rep_name=self.rep_name.text().strip(),
                    rep_phone=rep_phone,
                    order_minimum=self.order_minimum.value(),
                    email_orders=email_orders,
                    email_admin=email_admin,
                    email_accounts=email_accounts,
                    email_rep=email_rep,
                    trades_at_market=int(self.trades_at_market.isChecked()),
                    market_placeholder=int(self.market_placeholder.isChecked()),
                    online_order=int(self.online_order.isChecked()),
                    online_order_note=self.online_order_note.toPlainText().strip(),
                    order_days=order_days,
                    order_first_monday=order_first_monday,
                    order_fortnightly_start=order_fortnightly_start,
                    delivery_days=delivery_days,
                    bank_account_name=self.bank_account_name.text().strip(),
                    bank_bsb=bsb,
                    bank_account_number=self.bank_account_number.text().strip(),
                )
            if self.on_save:
                self.on_save()
            self.close()
        except Exception as e:
            show_error(self, "Could not save supplier.", e)
