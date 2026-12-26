from database.connection import db_conn


def get_all(include_done=False):
    """Open notes by due date; with include_done, finished ones follow them."""
    with db_conn() as conn:
        where = "" if include_done else "WHERE done_at IS NULL"
        return [dict(r) for r in conn.execute(
            f"SELECT * FROM notes {where} ORDER BY done_at IS NOT NULL, due_date, id"
        ).fetchall()]


def get_by_id(note_id):
    with db_conn() as conn:
        row = conn.execute("SELECT * FROM notes WHERE id=?", (note_id,)).fetchone()
        return dict(row) if row else None


def get_due_by(latest_due_date):
    """Open notes due on or before this date, including overdue ones."""
    with db_conn() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM notes WHERE done_at IS NULL AND due_date <= ? ORDER BY due_date, id",
            (latest_due_date,)).fetchall()]


def create(note, due_date):
    with db_conn() as conn:
        note_id = conn.execute(
            "INSERT INTO notes (note, due_date) VALUES (?,?)", (note, due_date)).lastrowid
        conn.commit()
        return note_id


def update(note_id, note, due_date):
    with db_conn() as conn:
        conn.execute("UPDATE notes SET note=?, due_date=? WHERE id=?", (note, due_date, note_id))
        conn.commit()


def set_done(note_id, done):
    with db_conn() as conn:
        conn.execute(
            "UPDATE notes SET done_at=CASE WHEN ? THEN datetime('now','localtime') END WHERE id=?",
            (int(done), note_id))
        conn.commit()


def delete(note_id):
    with db_conn() as conn:
        conn.execute("DELETE FROM notes WHERE id=?", (note_id,))
        conn.commit()
