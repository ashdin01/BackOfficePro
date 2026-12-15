"""Date and time display helpers."""
from datetime import datetime, timezone


def local_timestamp(value) -> str:
    """A database UTC timestamp as local 'YYYY-MM-DD HH:MM:SS'.

    For columns filled by CURRENT_TIMESTAMP or datetime('now'); columns that
    already default to 'localtime' must not be passed through this. Date-only,
    empty and unrecognised values come back unchanged.
    """
    text = str(value or "")
    try:
        utc = datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return text
    return utc.replace(tzinfo=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
