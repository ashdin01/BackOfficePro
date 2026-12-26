from datetime import date, timedelta

import pytest

import controllers.note_controller as note_ctrl
import controllers.tasks_controller as tasks_ctrl

TODAY = date.today()
DAY = timedelta(days=1)


def _note_tasks():
    return [t for t in tasks_ctrl.get_upcoming_tasks() if t["kind"] == "note"]


def test_appears_five_days_before_it_is_due(test_db):
    note_ctrl.save(None, "Easter hours", date(2027, 3, 20))
    assert note_ctrl.get_reminders(date(2027, 3, 14)) == []
    assert len(note_ctrl.get_reminders(date(2027, 3, 15))) == 1


def test_stays_overdue_until_done(test_db):
    note_id = note_ctrl.save(None, "Easter hours", TODAY - 30 * DAY)
    task, = _note_tasks()
    assert (task["title"], task["severity"]) == ("Easter hours", "overdue")
    note_ctrl.set_done(note_id)
    assert _note_tasks() == []
    assert note_ctrl.get_all() == []
    assert len(note_ctrl.get_all(include_done=True)) == 1


def test_blank_note_is_refused(test_db):
    with pytest.raises(ValueError):
        note_ctrl.save(None, "   ", TODAY)


def test_screen_and_dialog(qtbot, test_db):
    from views.notes.note_list import NoteDialog, NoteList
    dialog = NoteDialog()
    qtbot.addWidget(dialog)
    dialog.text.setPlainText("Ring the <accountant>")
    dialog._save()
    listing = NoteList()
    qtbot.addWidget(listing)
    assert listing.table.item(0, 1).text() == "Ring the <accountant>"
    listing.table.selectRow(0)
    listing._toggle_done()
    assert listing.table.rowCount() == 0


def test_notes_are_left_off_the_use_by_pdf(test_db, tmp_path):
    note_ctrl.save(None, "Easter hours", TODAY)
    with pytest.raises(ValueError, match="no use-by items"):
        tasks_ctrl.write_use_by_pdf(_note_tasks(), out_dir=str(tmp_path))
