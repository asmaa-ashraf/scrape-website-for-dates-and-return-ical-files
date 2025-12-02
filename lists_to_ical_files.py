# ...existing code...
# iCal export functions
import uuid
from datetime import datetime, date, timezone, timedelta

def _escape_ical_text(s: str) -> str:
    return s.replace("\\", "\\\\").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;")

def _format_ical_dt(value):
    # Accepts date/datetime or ISO strings "YYYY-MM-DD" or "YYYY-MM-DDTHH:MM:SS" (optionally ending 'Z')
    if isinstance(value, date) and not isinstance(value, datetime):
        return ("DATE", value.strftime("%Y%m%d"))
    if isinstance(value, datetime):
        dt = value
        if dt.tzinfo is None:
            return ("DATETIME", dt.strftime("%Y%m%dT%H%M%S"))
        # convert to UTC
        utc = dt.astimezone(timezone.utc)
        return ("DATETIME", utc.strftime("%Y%m%dT%H%M%SZ"))
    if isinstance(value, str):
        if "T" in value:
            if value.endswith("Z"):
                parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                return ("DATETIME", parsed.strftime("%Y%m%dT%H%M%SZ"))
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is not None:
                return ("DATETIME", parsed.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
            return ("DATETIME", parsed.strftime("%Y%m%dT%H%M%S"))
        else:
            parsed = datetime.strptime(value, "%Y-%m-%d").date()
            return ("DATE", parsed.strftime("%Y%m%d"))
    raise ValueError("Unsupported date/time value: " + repr(value))

def dict_to_ical_event(ev: dict) -> str:
    uid = ev.get("uid") or str(uuid.uuid4())
    summary = ev.get("summary") or ev.get("title") or "Event"
    description = ev.get("description", "")
    location = ev.get("location", "")
    url = ev.get("url", "")
    dtstamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")

    # DTSTART / DTEND
    start = ev.get("start")
    end = ev.get("end")
    if not start:
        raise ValueError("event dict must include 'start'")

    s_type, s_val = _format_ical_dt(start)
    if end:
        e_type, e_val = _format_ical_dt(end)
    else:
        # for date-only events without end, set DTEND to next day (exclusive)
        if s_type == "DATE":
            end_date = datetime.strptime(s_val, "%Y%m%d").date() + timedelta(days=1)
            e_type, e_val = ("DATE", end_date.strftime("%Y%m%d"))
        else:
            # default 1 hour event
            dt = datetime.strptime(s_val, "%Y%m%dT%H%M%S")
            e_val = (dt + timedelta(hours=1)).strftime("%Y%m%dT%H%M%S")
            e_type = "DATETIME"

    lines = [
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{dtstamp}",
    ]

    if s_type == "DATE":
        lines.append(f"DTSTART;VALUE=DATE:{s_val}")
        # DTEND for whole-day events should be exclusive
        lines.append(f"DTEND;VALUE=DATE:{e_val}")
    else:
        # Use UTC suffix if present in value; otherwise local / naive time format
        if s_val.endswith("Z"):
            lines.append(f"DTSTART:{s_val}")
            lines.append(f"DTEND:{e_val}")
        else:
            lines.append(f"DTSTART:{s_val}")
            lines.append(f"DTEND:{e_val}")

    if summary:
        lines.append(f"SUMMARY:{_escape_ical_text(summary)}")
    if description:
        lines.append(f"DESCRIPTION:{_escape_ical_text(description)}")
    if location:
        lines.append(f"LOCATION:{_escape_ical_text(location)}")
    if url:
        lines.append(f"URL:{_escape_ical_text(url)}")

    lines.append("END:VEVENT")
    return "\r\n".join(lines)

def write_ical(events, path="events.ics", prod_id="-//fuerth-scraper//EN"):
    """
    events: dict or list of dicts (each event should include at least 'start' and 'summary/title')
    path: output .ics filepath
    """
    if isinstance(events, dict):
        events = [events]

    header = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{prod_id}",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
    ]
    body_lines = []
    for ev in events:
        body_lines.append(dict_to_ical_event(ev))

    footer = ["END:VCALENDAR"]

    content = "\r\n".join(header + body_lines + footer) + "\r\n"
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(content)
    return path

def _parse_weekday_date(s: str) -> str:
    """Normalize strings like 'Di 09.06.26' -> 'YYYY-MM-DD' (date-only)."""
    if not s:
        raise ValueError("empty date")
    s = s.strip()
    # remove weekday prefix e.g. "Di ", "Mo", "Mi"
    s = re.sub(r'^[A-Za-zÄÖÜäöü]{1,4}\s+', '', s)
    m = re.match(r'^(\d{1,2})\.(\d{1,2})\.(\d{2,4})$', s)
    if not m:
        raise ValueError("unsupported date format: " + s)
    day, mon, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if year < 100:
        year += 2000 if year < 70 else 1900
    return f"{year:04d}-{mon:02d}-{day:02d}"

def lists_to_ical(date_lists, out_path="dates.ics", summary="Abfuhr"):
    """
    date_lists: list of items like ['Di 09.06.26'] or 'Di 09.06.26'
    Creates a date-only event for each and writes an .ics via write_ical().
    """
    events = []
    for item in date_lists:
        raw = item[0] if isinstance(item, (list, tuple)) and item else item
        raw = str(raw).strip()
        iso = _parse_weekday_date(raw)
        events.append({"start": iso, "summary": summary, "description": raw})
    return write_ical(events, path=out_path)

# Example use:
dates = [['Di 09.06.26'], ['Di 23.06.26'], ['Di 07.07.26'], ...]
lists_to_ical(dates, out_path="fuerth_dates.ics", summary="Biomüll / Restmüll")
# ...existing code...
