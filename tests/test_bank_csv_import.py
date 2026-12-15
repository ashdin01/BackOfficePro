"""Bank statement import: the row parser and the column-mapping dialog."""
import pytest
from unittest.mock import MagicMock
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox

import controllers.ar_controller as ar_ctrl
import views.ar.recon_csv_mapper as mapper
from views.ar.recon_csv_mapper import _parse_row

YES, NO = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No


class TestParseRow:
    SIGNED = {"Date": 0, "Amount": 1, "Description": 2, "Reference": 3, "Balance": 4}
    SPLIT = {"Date": 0, "Debit": 1, "Credit": 2, "Description": 3}

    def test_a_signed_row(self):
        row = ["30/04/2026", "$1,250.50", "EFT Fords Dairy", "REF9", "$8,000.00"]
        assert _parse_row(row, self.SIGNED, "%d/%m/%Y", "signed") == {
            "txn_date": "2026-04-30", "amount": 1250.5, "description": "EFT Fords Dairy",
            "reference": "REF9", "balance": 8000.0}

    @pytest.mark.parametrize("text, expected", [
        ("-12.30", -12.3), ("−12.30", -12.3), ("$-5", -5.0), ("1,000", 1000.0), ("0.1", 0.1)])
    def test_amount_notations(self, text, expected):
        assert _parse_row(["01/05/2026", text, ""], self.SIGNED, "%d/%m/%Y", "signed")["amount"] == expected

    def test_split_columns_give_credit_minus_debit(self):
        assert _parse_row(["01/05/2026", "20.00", "", "Fee"], self.SPLIT, "%d/%m/%Y", "split")["amount"] == -20.0
        assert _parse_row(["01/05/2026", "", "75.25", "Sale"], self.SPLIT, "%d/%m/%Y", "split")["amount"] == 75.25
        assert _parse_row(["01/05/2026", "5", "7.5", "Both"], self.SPLIT, "%d/%m/%Y", "split")["amount"] == 2.5

    @pytest.mark.parametrize("fmt, text", [
        ("%d/%m/%Y", "30/04/2026"), ("%d/%m/%y", "30/04/26"), ("%d %b %Y", "30 Apr 2026"),
        ("%d %b %y", "30 Apr 26"), ("%Y-%m-%d", "2026-04-30"), ("%m/%d/%Y", "04/30/2026")])
    def test_date_formats(self, fmt, text):
        assert _parse_row([text, "1", ""], self.SIGNED, fmt, "signed")["txn_date"] == "2026-04-30"

    def test_other_common_formats_are_tried_when_the_chosen_one_fails(self):
        assert _parse_row(["30 Apr 2026", "1", ""], self.SIGNED, "%d/%m/%Y", "signed")["txn_date"] == "2026-04-30"

    def test_an_unreadable_date_is_an_error(self):
        with pytest.raises(ValueError, match="Cannot parse date"):
            _parse_row(["someday", "1", ""], self.SIGNED, "%d/%m/%Y", "signed")

    def test_blank_date_or_amount_rows_are_skipped(self):
        assert _parse_row(["", "1", "x"], self.SIGNED, "%d/%m/%Y", "signed") is None
        assert _parse_row(["01/05/2026", "", "x"], self.SIGNED, "%d/%m/%Y", "signed") is None

    def test_a_bad_amount_is_an_error(self):
        with pytest.raises(ValueError):
            _parse_row(["01/05/2026", "twelve", ""], self.SIGNED, "%d/%m/%Y", "signed")

    def test_short_rows_leave_the_missing_fields_blank(self):
        txn = _parse_row(["01/05/2026", "3.00"], self.SIGNED, "%d/%m/%Y", "signed")
        assert (txn["description"], txn["reference"], txn["balance"]) == ("", "", None)


@pytest.fixture()
def boxes(monkeypatch):
    box = MagicMock(spec=QMessageBox)
    box.StandardButton = QMessageBox.StandardButton
    box.question.return_value = YES
    box.warning.return_value = YES
    monkeypatch.setattr(mapper, "QMessageBox", box)
    errors = []
    monkeypatch.setattr(mapper, "show_error", lambda parent, text, exc=None, **k: errors.append(text))
    box.errors = errors
    return box


@pytest.fixture()
def dialog(qtbot, test_db, boxes):
    dlg = mapper.ReconImportDialog()
    qtbot.addWidget(dlg)
    dlg.show()
    QApplication.processEvents()
    return dlg


def _load(dialog, tmp_path, monkeypatch, text, name="bank.csv"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(path), ""))
    dialog._pick_file()
    return path


def _assign(dialog, **columns):
    """_assign(dialog, Date=0, Amount=1) picks each column's role in the preview."""
    for role, index in columns.items():
        dialog._col_combos[index].setCurrentText(role)


STATEMENT = ("Date,Amount,Description\n"
             "30/04/2026,120.00,EFT Test Customer\n"
             "01/05/2026,-15.50,Bank fee\n")


class TestFileAndPreview:
    def test_choosing_a_file_shows_its_columns(self, dialog, tmp_path, monkeypatch):
        _load(dialog, tmp_path, monkeypatch, STATEMENT)
        assert dialog.lbl_file.text() == "bank.csv"
        assert dialog._headers == ["Date", "Amount", "Description"]
        assert dialog.preview_table.rowCount() == 3 and len(dialog._col_combos) == 3

    def test_cancelling_the_file_dialog(self, dialog, monkeypatch):
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: ("", ""))
        dialog._pick_file()
        assert dialog._csv_path is None

    def test_no_header_row_names_the_columns(self, dialog, tmp_path, monkeypatch):
        _load(dialog, tmp_path, monkeypatch, "30/04/2026,1.00,x\n")
        dialog.chk_header.setChecked(False)
        assert dialog._headers == ["Col 0", "Col 1", "Col 2"]

    def test_skip_rows_and_delimiter(self, dialog, tmp_path, monkeypatch):
        _load(dialog, tmp_path, monkeypatch, "Account 1234\nDate;Amount;Description\n30/04/2026;1.00;x\n")
        dialog.skip_spin.setValue(1)
        dialog.delim_combo.setCurrentIndex(2)             # semicolon
        assert dialog._headers == ["Date", "Amount", "Description"]

    def test_assignments_survive_a_reparse(self, dialog, tmp_path, monkeypatch):
        _load(dialog, tmp_path, monkeypatch, STATEMENT)
        _assign(dialog, Date=0)
        dialog.chk_header.setChecked(False)
        dialog.chk_header.setChecked(True)
        assert dialog._get_assignments() == {"Date": 0}

    def test_an_unreadable_file_is_reported(self, dialog, boxes):
        dialog._csv_path = "/no/such/file.csv"
        dialog._reparse()
        assert boxes.errors == ["Could not read the CSV file."]

    def test_custom_date_format_field(self, dialog):
        dialog.show()
        assert not dialog.date_custom.isVisible()
        dialog.date_preset.setCurrentIndex(dialog.date_preset.count() - 1)
        assert dialog.date_custom.isVisible()
        dialog.date_custom.setText("%d-%m-%Y")
        assert dialog._date_format() == "%d-%m-%Y"
        dialog.date_custom.setText("")
        assert dialog._date_format() == "%d/%m/%Y"


class TestImport:
    def _ready(self, dialog, tmp_path, monkeypatch, text=STATEMENT, **roles):
        _load(dialog, tmp_path, monkeypatch, text)
        _assign(dialog, **(roles or {"Date": 0, "Amount": 1, "Description": 2}))

    def test_imports_every_row_and_reports_the_batch(self, dialog, tmp_path, monkeypatch):
        self._ready(dialog, tmp_path, monkeypatch)
        dialog.profile_name.setText("Westpac")
        dialog._import()
        result = dialog.import_result()
        assert (result["count"], result["errors"]) == (2, 0)
        stored = ar_ctrl.get_recon_transactions(result["batch"])
        assert [(t["txn_date"], t["amount"]) for t in stored] == [("2026-04-30", 120.0), ("2026-05-01", -15.5)]
        assert [p["name"] for p in ar_ctrl.get_all_recon_profiles()] == ["Westpac"]

    def test_no_file_chosen(self, dialog, boxes):
        dialog._import()
        assert boxes.warning.call_args.args[1] == "No File" and dialog.import_result() is None

    def test_required_columns_must_be_assigned(self, dialog, tmp_path, monkeypatch, boxes):
        _load(dialog, tmp_path, monkeypatch, STATEMENT)
        _assign(dialog, Date=0)
        dialog._import()
        message = boxes.warning.call_args.args[2]
        assert "Description" in message and "Amount" in message and dialog.import_result() is None

    def test_split_columns_need_a_debit_or_credit(self, dialog, tmp_path, monkeypatch, boxes):
        _load(dialog, tmp_path, monkeypatch, "Date,Debit,Credit,Description\n30/04/2026,5,,Fee\n")
        _assign(dialog, Date=0, Description=3)
        dialog.rb_split.setChecked(True)
        dialog._import()
        assert "Credit or Debit" in boxes.warning.call_args.args[2]
        _assign(dialog, Debit=1, Credit=2)
        dialog._import()
        assert dialog.import_result()["count"] == 1

    def test_bad_rows_can_be_skipped(self, dialog, tmp_path, monkeypatch, boxes):
        self._ready(dialog, tmp_path, monkeypatch, STATEMENT + "never,9.00,Oops\n\n,,\n")
        dialog._import()
        assert "1 row(s) could not be parsed" in boxes.warning.call_args.args[2]
        assert "Row 4" in boxes.warning.call_args.args[2]
        assert dialog.import_result() == {"batch": dialog.import_result()["batch"], "count": 2, "errors": 1}

    def test_bad_rows_can_cancel_the_whole_import(self, dialog, tmp_path, monkeypatch, boxes):
        self._ready(dialog, tmp_path, monkeypatch, STATEMENT + "never,9.00,Oops\n")
        boxes.warning.return_value = NO
        dialog._import()
        assert dialog.import_result() is None and ar_ctrl.get_all_recon_profiles() == []

    def test_a_file_with_nothing_usable(self, dialog, tmp_path, monkeypatch, boxes):
        self._ready(dialog, tmp_path, monkeypatch, "Date,Amount,Description\n,,\n")
        dialog._import()
        assert boxes.warning.call_args.args[1] == "No Data"

    def test_a_missing_file_is_reported(self, dialog, tmp_path, monkeypatch, boxes):
        self._ready(dialog, tmp_path, monkeypatch)
        dialog._csv_path = str(tmp_path / "gone.csv")
        dialog._import()
        assert boxes.errors == ["Could not read the CSV file."]

    def test_a_headerless_file(self, dialog, tmp_path, monkeypatch):
        _load(dialog, tmp_path, monkeypatch, "30/04/2026,12.00,Cash\n")
        dialog.chk_header.setChecked(False)
        _assign(dialog, Date=0, Amount=1, Description=2)
        dialog._import()
        assert dialog.import_result()["count"] == 1

    def test_the_row_number_in_a_warning_counts_skipped_lines(self, dialog, tmp_path, monkeypatch, boxes):
        _load(dialog, tmp_path, monkeypatch, "Account 1\nDate,Amount,Description\nnever,1,x\n")
        dialog.skip_spin.setValue(1)
        _assign(dialog, Date=0, Amount=1, Description=2)
        dialog._import()
        assert "Row 3" in boxes.warning.call_args_list[0].args[2]     # line 3 of the file


class TestProfiles:
    def test_save_load_and_delete(self, dialog, tmp_path, monkeypatch, boxes):
        _load(dialog, tmp_path, monkeypatch, "Date;Amount;Description\n30/04/2026;1;x\n")
        dialog.delim_combo.setCurrentIndex(2)
        dialog.date_preset.setCurrentIndex(dialog.date_preset.count() - 1)
        dialog.date_custom.setText("%d-%m-%Y")
        _assign(dialog, Date=0, Amount=1, Description=2)
        dialog.profile_name.setText("Bank A")
        dialog._save_profile()
        assert dialog.profile_combo.currentText() == "Bank A"

        fresh = mapper.ReconImportDialog()
        fresh._csv_path = str(tmp_path / "bank.csv")
        fresh.profile_combo.setCurrentIndex(fresh.profile_combo.findText("Bank A"))
        assert fresh._delimiter() == ";" and fresh._date_format() == "%d-%m-%Y"
        assert fresh._get_assignments() == {"Date": 0, "Amount": 1, "Description": 2}

        dialog.profile_combo.setCurrentIndex(dialog.profile_combo.findText("Bank A"))
        dialog._delete_profile()
        assert ar_ctrl.get_all_recon_profiles() == []

    def test_a_profile_needs_a_name(self, dialog, boxes):
        dialog._save_profile()
        boxes.warning.assert_called_once()

    def test_declining_to_delete_keeps_it(self, dialog, tmp_path, monkeypatch, boxes):
        _load(dialog, tmp_path, monkeypatch, STATEMENT)
        _assign(dialog, Date=0, Amount=1, Description=2)
        dialog.profile_name.setText("Keep me")
        dialog._save_profile()
        boxes.question.return_value = NO
        dialog._delete_profile()
        assert len(ar_ctrl.get_all_recon_profiles()) == 1

    def test_split_profiles_come_back_as_split(self, dialog, tmp_path, monkeypatch):
        _load(dialog, tmp_path, monkeypatch, "Date,Debit,Credit,Description\n30/04/2026,5,,Fee\n")
        _assign(dialog, Date=0, Debit=1, Credit=2, Description=3)
        dialog.rb_split.setChecked(True)
        dialog.profile_name.setText("Split bank")
        dialog._save_profile()
        dialog.rb_signed.setChecked(True)
        dialog.profile_combo.setCurrentIndex(0)
        dialog.profile_combo.setCurrentIndex(dialog.profile_combo.findText("Split bank"))
        assert dialog.rb_split.isChecked()
