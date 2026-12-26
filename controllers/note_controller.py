from datetime import date, timedelta

import models.note as note_model

REMINDER_DAYS = 5   # a note shows in Upcoming Tasks this many days before it is due


def get_all(include_done=False) -> list[dict]:
    return note_model.get_all(include_done)


def get_by_id(note_id) -> dict | None:
    return note_model.get_by_id(note_id)


def get_reminders(today=None) -> list[dict]:
    today = today or date.today()
    return note_model.get_due_by((today + timedelta(days=REMINDER_DAYS)).isoformat())


def save(note_id, note, due_date: date) -> int:
    """Create (note_id None) or change a note. Raises ValueError if it is blank."""
    note = (note or "").strip()
    if not note:
        raise ValueError("Type a description first.")
    if note_id is None:
        return note_model.create(note, due_date.isoformat())
    note_model.update(note_id, note, due_date.isoformat())
    return note_id


def set_done(note_id, done=True) -> None:
    note_model.set_done(note_id, done)


def delete(note_id) -> None:
    note_model.delete(note_id)
