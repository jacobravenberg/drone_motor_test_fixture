"""Display wall-clock dates in fixed Mountain Standard Time; storage stays UTC."""
from datetime import datetime, timedelta, timezone

MST = timezone(timedelta(hours=-7), "MST")


def format_mst(value, pattern="%Y-%m-%d %H:%M %Z"):
    """Convert an aware ISO timestamp/datetime without using the host timezone."""
    try:
        stamp = value if isinstance(value, datetime) else datetime.fromisoformat(value.replace("Z", "+00:00"))
        if stamp.utcoffset() is None:
            return "Time unavailable"
        return stamp.astimezone(MST).strftime(pattern)
    except (ValueError, TypeError, AttributeError, OverflowError):
        return "Time unavailable"
