"""Users settings screen — user management and sign-in options."""
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QPushButton, QLabel, QLineEdit, QMessageBox,
    QGroupBox, QSizePolicy, QScrollArea,
    QTableWidget, QTableWidgetItem, QHeaderView,
    QDialog, QComboBox, QDialogButtonBox, QCheckBox, QDateEdit
)
from PyQt6.QtCore import Qt, QDate
from PyQt6.QtGui import QKeySequence, QShortcut, QColor
from datetime import date, timedelta
import config.constants as constants
import config.styles as styles
import config.app_config as app_config
import config.settings as app_settings
import controllers.user_controller as user_ctrl
from utils.error_dialog import show_error

ROLES = ["ADMIN", "MANAGER", "STAFF"]


# ── User dialog ────────────────────────────────────────────────────────────────

class _UserDialog(QDialog):
    """Add or edit a user. Pass user=None for add mode."""

    def __init__(self, user=None, parent=None):
        super().__init__(parent)
        self._user = user
        self.setModal(True)
        self.setMinimumWidth(400)
        self.setWindowTitle("Edit User" if user else "Add User")
        self._build()

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(20, 20, 20, 20)

        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self._full_name = QLineEdit(self._user['full_name'] if self._user else '')
        self._full_name.setPlaceholderText("e.g. Jane Smith")
        form.addRow("Full Name *", self._full_name)

        self._username = QLineEdit(self._user['username'] if self._user else '')
        self._username.setPlaceholderText("e.g. jsmith  (used at login)")
        form.addRow("Username *", self._username)

        self._role = QComboBox()
        if not self._user:
            # New user: force an active choice — no default role, especially
            # not the first item in the list (ADMIN), which would otherwise
            # silently grant full access to an account no one meant to.
            self._role.addItem("— Select a role —")
        self._role.addItems(ROLES)
        if self._user:
            idx = self._role.findText(self._user['role'])
            if idx >= 0:
                self._role.setCurrentIndex(idx)
        form.addRow("Role *", self._role)

        # PIN fields — required for new users, optional for edit
        pin_label = "PIN (4–8 digits) *" if not self._user else "New PIN  (leave blank to keep)"
        self._pin = QLineEdit()
        self._pin.setPlaceholderText("4–8 digits")
        self._pin.setEchoMode(QLineEdit.EchoMode.Password)
        self._pin.setMaxLength(8)
        form.addRow(pin_label, self._pin)

        self._pin2 = QLineEdit()
        self._pin2.setPlaceholderText("Repeat PIN")
        self._pin2.setEchoMode(QLineEdit.EchoMode.Password)
        self._pin2.setMaxLength(8)
        form.addRow("Confirm PIN *" if not self._user else "Confirm PIN", self._pin2)

        layout.addLayout(form)

        # RSA certification — optional, not every staff member serves alcohol
        rsa_group = QGroupBox("RSA Certification")
        rsa_group.setStyleSheet("QGroupBox { font-weight: bold; }")
        rsa_form = QFormLayout(rsa_group)
        rsa_form.setSpacing(10)
        rsa_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        has_rsa = bool(self._user and self._user.get('rsa_expiry_date'))
        self._has_rsa = QCheckBox("Has RSA certificate")
        self._has_rsa.setChecked(has_rsa)
        rsa_form.addRow(self._has_rsa)

        self._rsa_cert_number = QLineEdit(
            self._user.get('rsa_cert_number') or '' if self._user else '')
        self._rsa_cert_number.setPlaceholderText("Certificate number")
        rsa_form.addRow("Cert #", self._rsa_cert_number)

        self._rsa_expiry = QDateEdit()
        self._rsa_expiry.setCalendarPopup(True)
        self._rsa_expiry.setDisplayFormat("dd/MM/yyyy")
        if has_rsa:
            self._rsa_expiry.setDate(
                QDate.fromString(self._user['rsa_expiry_date'], "yyyy-MM-dd"))
        else:
            self._rsa_expiry.setDate(QDate.currentDate().addYears(3))
        rsa_form.addRow("Expiry", self._rsa_expiry)

        self._rsa_cert_number.setEnabled(has_rsa)
        self._rsa_expiry.setEnabled(has_rsa)
        self._has_rsa.toggled.connect(self._rsa_cert_number.setEnabled)
        self._has_rsa.toggled.connect(self._rsa_expiry.setEnabled)

        layout.addWidget(rsa_group)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._validate)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._full_name.setFocus()

    def _validate(self):
        full_name = self._full_name.text().strip()
        username  = self._username.text().strip().lower()
        role      = self._role.currentText()
        pin       = self._pin.text().strip()
        pin2      = self._pin2.text().strip()

        if not full_name:
            QMessageBox.warning(self, "Validation", "Full Name is required.")
            self._full_name.setFocus()
            return
        if not username:
            QMessageBox.warning(self, "Validation", "Username is required.")
            self._username.setFocus()
            return
        if role not in ROLES:
            QMessageBox.warning(self, "Validation", "Please select a role.")
            self._role.setFocus()
            return

        if not self._user:
            # Add mode — PIN required
            if not pin:
                QMessageBox.warning(self, "Validation", "PIN is required for new users.")
                self._pin.setFocus()
                return

        if pin:
            if not pin.isdigit() or not (4 <= len(pin) <= 8):
                QMessageBox.warning(self, "Validation", "PIN must be 4–8 digits.")
                self._pin.setFocus()
                return
            if pin != pin2:
                QMessageBox.warning(self, "Validation", "PINs do not match.")
                self._pin2.setFocus()
                return

        rsa_cert_number = None
        rsa_expiry_date = None
        if self._has_rsa.isChecked():
            rsa_cert_number = self._rsa_cert_number.text().strip()
            if not rsa_cert_number:
                QMessageBox.warning(self, "Validation", "RSA certificate number is required.")
                self._rsa_cert_number.setFocus()
                return
            rsa_expiry_date = self._rsa_expiry.date().toString("yyyy-MM-dd")

        self.result_data = {
            'full_name': full_name,
            'username':  username,
            'role':      role,
            'pin':       pin or None,
            'rsa_cert_number': rsa_cert_number,
            'rsa_expiry_date': rsa_expiry_date,
        }
        self.accept()


# ── Simple PIN input dialog ────────────────────────────────────────────────────

class _PinInputDialog(QDialog):
    def __init__(self, prompt, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Reset PIN")
        self.setModal(True)
        self.setMinimumWidth(300)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.addWidget(QLabel(prompt))

        self._pin = QLineEdit()
        self._pin.setPlaceholderText("4–8 digits")
        self._pin.setEchoMode(QLineEdit.EchoMode.Password)
        self._pin.setMaxLength(8)
        layout.addWidget(self._pin)

        self._pin2 = QLineEdit()
        self._pin2.setPlaceholderText("Confirm PIN")
        self._pin2.setEchoMode(QLineEdit.EchoMode.Password)
        self._pin2.setMaxLength(8)
        layout.addWidget(self._pin2)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._validate)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _validate(self):
        pin  = self._pin.text().strip()
        pin2 = self._pin2.text().strip()
        if not pin.isdigit() or not (4 <= len(pin) <= 8):
            QMessageBox.warning(self, "Validation", "PIN must be 4–8 digits.")
            return
        if pin != pin2:
            QMessageBox.warning(self, "Validation", "PINs do not match.")
            return
        self._result = pin
        self.accept()

    @staticmethod
    def get_pin(prompt, parent=None):
        dlg = _PinInputDialog(prompt, parent)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return dlg._result, True
        return None, False


# ── Main users screen ───────────────────────────────────────────────────────

class UsersScreen(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Users")
        self.setMinimumWidth(580)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        self._build_ui()
        self._load()

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 20, 24, 20)
        outer.setSpacing(16)

        title = QLabel("Users")
        title.setStyleSheet("font-size: 18px; font-weight: bold;")
        outer.addWidget(title)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll_widget = QWidget()
        scroll_layout = QVBoxLayout(scroll_widget)
        scroll_layout.setSpacing(16)
        scroll_layout.setContentsMargins(0, 0, 0, 0)
        scroll.setWidget(scroll_widget)
        outer.addWidget(scroll, stretch=1)

        # ── Sign-In ────────────────────────────────────────────────────
        signin_group = QGroupBox("Sign-In")
        signin_group.setStyleSheet("QGroupBox { font-weight: bold; }")
        signin_layout = QVBoxLayout(signin_group)
        signin_layout.setContentsMargins(16, 16, 16, 16)
        signin_layout.setSpacing(8)

        self._merged_login_check = QCheckBox(
            "Sign in directly by username (skip \"Select Store\")"
        )
        self._merged_login_check.setEnabled(len(app_settings.STORES) > 1)
        signin_layout.addWidget(self._merged_login_check)

        signin_note = QLabel(
            "💡 When enabled, the sign-in screen lists everyone's name across all stores "
            "and opens the right store's database automatically once they enter their PIN. "
            "Requires every username to be unique across all stores."
        )
        signin_note.setStyleSheet("color: grey; font-size: 8pt;")
        signin_note.setWordWrap(True)
        signin_layout.addWidget(signin_note)

        self._signin_conflict_warn = QLabel("")
        self._signin_conflict_warn.setStyleSheet(
            f"color: {styles.CLR_WARNING}; font-size: 8pt; font-weight: bold;"
        )
        self._signin_conflict_warn.setWordWrap(True)
        self._signin_conflict_warn.setVisible(False)
        signin_layout.addWidget(self._signin_conflict_warn)

        scroll_layout.addWidget(signin_group)

        # ── Users ─────────────────────────────────────────────────────
        users_group = QGroupBox("Users")
        users_group.setStyleSheet("QGroupBox { font-weight: bold; }")
        users_layout = QVBoxLayout(users_group)
        users_layout.setContentsMargins(16, 16, 16, 16)
        users_layout.setSpacing(8)

        self._users_table = QTableWidget()
        self._users_table.setColumnCount(5)
        self._users_table.setHorizontalHeaderLabels(
            ["Full Name", "Username", "Role", "Status", "RSA Expiry"])
        self._users_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._users_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        self._users_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self._users_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self._users_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self._users_table.setColumnWidth(1, 130)
        self._users_table.setColumnWidth(2, 90)
        self._users_table.setColumnWidth(3, 80)
        self._users_table.setColumnWidth(4, 90)
        self._users_table.setFixedHeight(220)
        self._users_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._users_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._users_table.verticalHeader().setVisible(False)
        self._users_table.setAlternatingRowColors(True)
        self._users_table.doubleClicked.connect(self._edit_user)
        users_layout.addWidget(self._users_table)

        btn_bar = QHBoxLayout()
        btn_bar.setSpacing(6)

        btn_add = QPushButton("+ Add User")
        btn_add.setFixedHeight(30)
        btn_add.setStyleSheet(
            f"QPushButton{{background:{styles.CLR_ACCENT};color:white;border:none;"
            f"border-radius:4px;padding:0 12px;font-weight:bold;}}"
            f"QPushButton:hover{{background:{styles.CLR_ACCENT_HOVER};}}"
        )
        btn_add.clicked.connect(self._add_user)

        self._btn_edit = QPushButton("Edit")
        self._btn_edit.setFixedHeight(30)
        self._btn_edit.setEnabled(False)
        self._btn_edit.clicked.connect(self._edit_user)

        self._btn_reset_pin = QPushButton("Reset PIN")
        self._btn_reset_pin.setFixedHeight(30)
        self._btn_reset_pin.setEnabled(False)
        self._btn_reset_pin.clicked.connect(self._reset_pin)

        self._btn_toggle = QPushButton("Deactivate")
        self._btn_toggle.setFixedHeight(30)
        self._btn_toggle.setEnabled(False)
        self._btn_toggle.setStyleSheet(
            f"QPushButton{{color:{styles.CLR_DANGER_ALT};border:1px solid {styles.CLR_DANGER_ALT};"
            f"border-radius:4px;padding:0 12px;background:transparent;}}"
            f"QPushButton:hover{{background:#2d1010;}}"
            f"QPushButton:disabled{{color:#555;border-color:#333;}}"
        )
        self._btn_toggle.clicked.connect(self._toggle_active)

        btn_bar.addWidget(btn_add)
        btn_bar.addWidget(self._btn_edit)
        btn_bar.addWidget(self._btn_reset_pin)
        btn_bar.addStretch()
        btn_bar.addWidget(self._btn_toggle)
        users_layout.addLayout(btn_bar)

        self._users_table.selectionModel().selectionChanged.connect(self._on_user_selection)
        scroll_layout.addWidget(users_group)

        scroll_layout.addStretch()

        # ── Buttons ────────────────────────────────────────────────────
        btn_row = QHBoxLayout()
        btn_row.addStretch()

        btn_cancel = QPushButton("Cancel  [Esc]")
        btn_cancel.setFixedHeight(34)
        btn_cancel.clicked.connect(self.close)

        btn_save = QPushButton("Save  [Ctrl+S]")
        btn_save.setFixedHeight(34)
        btn_save.setStyleSheet(
            f"QPushButton {{ background: {styles.CLR_ACCENT}; color: white; border: none; "
            f"border-radius: 4px; padding: 0 18px; font-weight: bold; }}"
            f"QPushButton:hover {{ background: {styles.CLR_ACCENT_HOVER}; }}"
        )
        btn_save.clicked.connect(self._save)

        btn_row.addWidget(btn_cancel)
        btn_row.addSpacing(8)
        btn_row.addWidget(btn_save)
        outer.addLayout(btn_row)

        QShortcut(QKeySequence("Ctrl+S"), self, self._save)
        QShortcut(QKeySequence("Escape"), self, self.close)

    # ── Load / save ──────────────────────────────────────────────────────

    def _load(self):
        self._load_users()
        self._load_signin()

    def _load_signin(self):
        conflicts = user_ctrl.find_username_conflicts()
        if conflicts:
            self._signin_conflict_warn.setText(
                "⚠ These usernames exist in more than one store and must be made unique "
                "before cross-store sign-in can be enabled: " + ", ".join(conflicts)
            )
            self._signin_conflict_warn.setVisible(True)
            self._merged_login_check.setChecked(False)
            self._merged_login_check.setEnabled(False)
        else:
            self._signin_conflict_warn.setVisible(False)
            self._merged_login_check.setEnabled(len(app_settings.STORES) > 1)
            self._merged_login_check.setChecked(app_config.get_merged_login())

    def _save(self):
        if self._merged_login_check.isEnabled():
            app_config.set_merged_login(self._merged_login_check.isChecked())
        QMessageBox.information(self, "Saved", "Users settings saved successfully.")
        self.close()

    # ── User management ────────────────────────────────────────────────

    def _load_users(self):
        self._users_table.setRowCount(0)
        for u in user_ctrl.get_all():
            r = self._users_table.rowCount()
            self._users_table.insertRow(r)
            self._users_table.setRowHeight(r, 26)

            name_item = QTableWidgetItem(u['full_name'] or '')
            name_item.setData(Qt.ItemDataRole.UserRole, u['id'])
            self._users_table.setItem(r, 0, name_item)
            self._users_table.setItem(r, 1, QTableWidgetItem(u['username']))

            role_item = QTableWidgetItem(u['role'])
            role_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self._users_table.setItem(r, 2, role_item)

            active = bool(u['active'])
            status_item = QTableWidgetItem("Active" if active else "Inactive")
            status_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            status_item.setForeground(QColor(styles.CLR_SUCCESS_ALT if active else styles.CLR_DANGER_ALT))
            self._users_table.setItem(r, 3, status_item)

            rsa_expiry = u.get('rsa_expiry_date')
            rsa_item = QTableWidgetItem('')
            rsa_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if rsa_expiry:
                expiry = date.fromisoformat(rsa_expiry)
                rsa_item.setText(expiry.strftime('%d/%m/%Y'))
                if expiry < date.today():
                    rsa_color = styles.CLR_DANGER_ALT
                elif expiry <= date.today() + timedelta(days=constants.UPCOMING_TASKS_WINDOW_DAYS):
                    rsa_color = styles.CLR_WARNING
                else:
                    rsa_color = styles.CLR_MUTED
                rsa_item.setForeground(QColor(rsa_color))
            self._users_table.setItem(r, 4, rsa_item)

            if not active:
                for col in range(5):
                    item = self._users_table.item(r, col)
                    if item:
                        item.setForeground(QColor("#666"))

    def _selected_user_id(self):
        row = self._users_table.currentRow()
        if row < 0:
            return None
        item = self._users_table.item(row, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _on_user_selection(self):
        uid = self._selected_user_id()
        has_sel = uid is not None
        self._btn_edit.setEnabled(has_sel)
        self._btn_reset_pin.setEnabled(has_sel)
        self._btn_toggle.setEnabled(has_sel)
        if has_sel:
            row = self._users_table.currentRow()
            status = self._users_table.item(row, 3).text() if self._users_table.item(row, 3) else ""
            self._btn_toggle.setText("Reactivate" if status == "Inactive" else "Deactivate")

    def _add_user(self):
        dlg = _UserDialog(parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        d = dlg.result_data
        try:
            user_ctrl.create(d['username'], d['full_name'], d['role'], d['pin'],
                              rsa_cert_number=d['rsa_cert_number'],
                              rsa_expiry_date=d['rsa_expiry_date'])
        except Exception as e:
            show_error(self, "Could not create user.", e)
            return
        self._load_users()
        self._load_signin()

    def _edit_user(self):
        uid = self._selected_user_id()
        if uid is None:
            return
        all_users = user_ctrl.get_all()
        user = next((u for u in all_users if u['id'] == uid), None)
        if not user:
            return
        dlg = _UserDialog(user=user, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        d = dlg.result_data
        try:
            user_ctrl.update(uid, d['username'], d['full_name'], d['role'],
                              rsa_cert_number=d['rsa_cert_number'],
                              rsa_expiry_date=d['rsa_expiry_date'])
            if d['pin']:
                user_ctrl.set_pin_by_id(uid, d['pin'])
        except Exception as e:
            show_error(self, "Could not update user.", e)
            return
        self._load_users()
        self._load_signin()

    def _reset_pin(self):
        uid = self._selected_user_id()
        if uid is None:
            return
        row = self._users_table.currentRow()
        name = self._users_table.item(row, 0).text() if self._users_table.item(row, 0) else "user"

        pin, ok = _PinInputDialog.get_pin(f"New PIN for {name}", parent=self)
        if not ok or not pin:
            return
        try:
            user_ctrl.set_pin_by_id(uid, pin)
            QMessageBox.information(self, "Done", f"PIN updated for {name}.")
        except Exception as e:
            show_error(self, "Could not update PIN.", e)

    def _toggle_active(self):
        uid = self._selected_user_id()
        if uid is None:
            return
        row = self._users_table.currentRow()
        name   = self._users_table.item(row, 0).text() if self._users_table.item(row, 0) else "user"
        status = self._users_table.item(row, 3).text() if self._users_table.item(row, 3) else ""
        going_active = (status == "Inactive")

        if not going_active:
            reply = QMessageBox.question(
                self, "Deactivate User",
                f"Deactivate {name}?\nThey will no longer be able to log in.",
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        try:
            user_ctrl.set_active(uid, going_active)
        except ValueError as e:
            QMessageBox.warning(self, "Cannot Deactivate", str(e))
            return
        self._load_users()
        self._load_signin()
