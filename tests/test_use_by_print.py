from datetime import date, datetime, timedelta

import pytest

import controllers.tasks_controller as tasks_ctrl
import models.product_batches as batches


def _add(barcode, days):
    batches.add_batch(barcode, (date.today() + timedelta(days=days)).isoformat(), 6)


def test_prints_only_what_the_home_screen_lists(test_db, product_barcode, tmp_path, monkeypatch):
    import utils.use_by_pdf as pdf
    for days in (30, 3, -2, 0):
        _add(product_barcode, days)
    printed = []
    real = pdf.build_use_by_pdf
    monkeypatch.setattr(pdf, "build_use_by_pdf",
                        lambda path, rows, *a, **k: (printed.extend(rows), real(path, rows, *a, **k)))
    path = tasks_ctrl.write_use_by_pdf(tasks_ctrl.get_upcoming_tasks(), out_dir=str(tmp_path))
    assert [r["severity"] for r in printed] == ["overdue", "today", "soon"]
    with open(path, "rb") as f:
        assert f.read(4) == b"%PDF"
    again = tasks_ctrl.write_use_by_pdf(printed, datetime.now(), str(tmp_path))
    assert again != path


def test_nothing_to_print_is_refused(test_db, tmp_path):
    with pytest.raises(ValueError):
        tasks_ctrl.write_use_by_pdf([], out_dir=str(tmp_path))


def test_button_is_enabled_only_with_use_by_items(test_db, product_barcode, qtbot, monkeypatch):
    import views.home_screen as home
    screen = home.HomeScreen()
    qtbot.addWidget(screen)
    assert not screen._print_use_by_btn.isEnabled()
    _add(product_barcode, 1)
    screen._refresh_upcoming_tasks()
    assert screen._print_use_by_btn.isEnabled()

    opened = []
    monkeypatch.setattr(home.tasks_ctrl, "write_use_by_pdf", lambda tasks: "list.pdf")
    monkeypatch.setattr(home, "open_with_default_app", opened.append)
    screen._print_use_by_btn.click()
    assert opened == ["list.pdf"]
