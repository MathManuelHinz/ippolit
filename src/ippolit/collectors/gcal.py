"""
Google Calendar, read-only, through the calendar's secret iCal address.

The address is in ~/.config/ippolit/gcal.json as {"address": "https://calendar.google.com/..."}
(Google Calendar > Settings > the calendar > Integrate calendar > Secret address in iCal format).
Anyone who has the address can read the calendar, so it is never logged, printed or returned by
the API; errors name only what went wrong. If it leaks, reset it in the same place in Google
Calendar and put the new one in gcal.json.

Every 15 minutes the calendar is fetched and the copy is kept in ./calendar.ics, so the API
still answers (from the last copy) while Google cannot be reached. Repeating events are expanded
for the range asked for; cancelled events and cancelled repetitions are left out.

  python -m ippolit.collectors.gcal          # fetch once and list the next 7 days
"""

import json
import logging
import os
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import icalendar
import recurring_ical_events
import requests

from ..config import settings

logger = logging.getLogger(__name__)

MIN_REFRESH_GAP_S = 30          # a refresh asked for by hand is skipped if the last try is this recent
DESCRIPTION_MAX = 1000          # characters of an event's description that are returned

state: Dict[str, Any] = {"configured": False, "last_try": None, "last_ok": None, "error": None}
_lock = threading.Lock()
_parsed: Dict[str, Any] = {"mtime": None, "calendar": None}


class CalendarError(Exception):
    """A problem that can be shown as it is (it never contains the address)."""


def load_address() -> Optional[str]:
    """The secret address from gcal.json; None if the file does not exist."""
    path = settings.calendar.config_file
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        raise CalendarError(f"{path.name} is not valid JSON")
    if isinstance(data, dict):
        for key in ("address", "adress", "url"):  # "adress": the spelling the file was first written with
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    raise CalendarError(f'{path.name} has no "address"')


def _set_error(text: str) -> bool:
    if state.get("error") != text:
        logger.warning("Calendar: %s", text)
    state["error"] = text
    return False


def fetch() -> bool:
    """Fetch the calendar and keep the copy; True if it worked. The problem is in state["error"]."""
    state["last_try"] = datetime.now(timezone.utc)
    try:
        address = load_address()
    except CalendarError as e:
        state["configured"] = True
        return _set_error(str(e))
    if address is None:
        state.update(configured=False, error=None)
        return False
    state["configured"] = True
    if not address.startswith("https://"):
        return _set_error("the address in gcal.json must start with https://")
    try:
        response = requests.get(address, timeout=30)
    except requests.RequestException as e:
        # The exception's text contains the address: only its kind is shown
        return _set_error(f"Google could not be reached ({type(e).__name__})")
    if response.status_code != 200:
        hint = (": the secret address was probably reset in Google Calendar, put the new one in gcal.json"
                if response.status_code in (401, 403, 404) else "")
        return _set_error(f"Google answered {response.status_code}{hint}")
    body = response.content
    if not body.lstrip().startswith(b"BEGIN:VCALENDAR"):
        return _set_error("the address did not return a calendar (is it the 'Secret address in iCal format'?)")
    try:
        icalendar.Calendar.from_ical(body)
    except Exception:  # noqa: BLE001
        return _set_error("Google's calendar file could not be read")
    cache = settings.calendar.cache_file
    tmp = cache.with_name(cache.name + ".tmp")
    tmp.write_bytes(body)
    tmp.chmod(0o600)
    os.replace(tmp, cache)
    if state.get("error"):
        logger.info("Calendar: fetched again")
    state.update(last_ok=state["last_try"], error=None)
    return True


def refresh() -> bool:
    """Fetch now, unless the last try was less than MIN_REFRESH_GAP_S ago."""
    last = state.get("last_try")
    if last and (datetime.now(timezone.utc) - last).total_seconds() < MIN_REFRESH_GAP_S:
        return state.get("error") is None
    return fetch()


def last_fetch() -> Optional[datetime]:
    """When the copy was fetched (after a restart: the copy's file time)."""
    if state.get("last_ok"):
        return state["last_ok"]
    cache = settings.calendar.cache_file
    if cache.exists():
        return datetime.fromtimestamp(cache.stat().st_mtime, timezone.utc)
    return None


def _calendar() -> Optional[icalendar.Calendar]:
    cache = settings.calendar.cache_file
    if not cache.exists():
        return None
    mtime = cache.stat().st_mtime
    with _lock:
        if _parsed["mtime"] != mtime:
            _parsed.update(mtime=mtime, calendar=icalendar.Calendar.from_ical(cache.read_bytes()))
        return _parsed["calendar"]


def calendar_name() -> Optional[str]:
    cal = _calendar()
    name = cal.get("X-WR-CALNAME") if cal is not None else None
    return str(name) if name else None


def _local(value: datetime) -> datetime:
    """Aware local time; a time without a zone ("floating") is local already."""
    return value.astimezone() if value.tzinfo else value.replace(tzinfo=datetime.now().astimezone().tzinfo)


_MEET_BLOCK = re.compile(r"-::~[:~]+-.*?-::~[:~]+-", re.S)  # the video call block Google appends
_TAG = re.compile(r"<br\s*/?>|</p>", re.I)


def _clean(text: str) -> str:
    text = _MEET_BLOCK.sub("", text)
    text = _TAG.sub("\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:DESCRIPTION_MAX] + ("…" if len(text) > DESCRIPTION_MAX else "")


def events(start: date, end: date, query: Optional[str] = None) -> List[Dict[str, Any]]:
    """Events overlapping the local days start..end (both included), sorted by start."""
    cal = _calendar()
    if cal is None:
        return []
    tz = datetime.now().astimezone().tzinfo
    t0 = datetime.combine(start, datetime.min.time()).replace(tzinfo=tz).astimezone()
    t1 = datetime.combine(end + timedelta(days=1), datetime.min.time()).replace(tzinfo=tz).astimezone()
    # The expanded copies all carry a RECURRENCE-ID, so "repeating" is told by the original's UID
    repeating = {str(e.get("UID")) for e in cal.walk("VEVENT") if e.get("RRULE") or e.get("RDATE")}
    found = []
    for ev in recurring_ical_events.of(cal).between(t0, t1):
        if str(ev.get("STATUS", "")).upper() == "CANCELLED":
            continue
        begin = ev.get("DTSTART").dt
        finish = ev.get("DTEND").dt if ev.get("DTEND") else None
        all_day = not isinstance(begin, datetime)
        if all_day:
            finish = finish if isinstance(finish, date) and not isinstance(finish, datetime) and finish > begin \
                else begin + timedelta(days=1)
            last_day = finish - timedelta(days=1)
            sort_key = datetime.combine(begin, datetime.min.time()).replace(tzinfo=tz)
        else:
            begin = _local(begin)
            finish = _local(finish) if isinstance(finish, datetime) else begin
            last_day = (finish - timedelta(microseconds=1)).date() if finish > begin else begin.date()
            sort_key = begin
        title = str(ev.get("SUMMARY", "")).strip() or "(no title)"
        location = str(ev.get("LOCATION", "")).strip() or None
        description = _clean(str(ev.get("DESCRIPTION", ""))) or None
        if query and not any(query.casefold() in (x or "").casefold() for x in (title, location, description)):
            continue
        found.append({
            "_sort": (sort_key, not all_day),
            "title": title,
            "all_day": all_day,
            "start": begin.isoformat(),
            "end": finish.isoformat(),
            "first_day": (begin if all_day else begin.date()).isoformat(),
            "last_day": last_day.isoformat(),
            "location": location,
            "description": description,
            "recurring": str(ev.get("UID")) in repeating,
            "tentative": str(ev.get("STATUS", "")).upper() == "TENTATIVE",
            "free": str(ev.get("TRANSP", "")).upper() == "TRANSPARENT",
        })
    found.sort(key=lambda e: e.pop("_sort"))
    return found


def run_forever() -> None:
    """Fetch at start and every interval_min minutes; adding gcal.json later is picked up."""
    while True:
        try:
            fetch()
        except Exception as e:  # noqa: BLE001  (never the message: it could contain the address)
            _set_error(f"fetch failed ({type(e).__name__})")
        time.sleep(max(1, settings.calendar.interval_min) * 60)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s [calendar] %(message)s")
    ok = fetch()
    if not state["configured"]:
        raise SystemExit(f"No {settings.calendar.config_file} (see the top of this file)")
    if not ok:
        raise SystemExit(f"Not fetched: {state['error']}")
    today = date.today()
    print(f"Fetched '{calendar_name() or 'calendar'}'. Next 7 days:")
    for e in events(today, today + timedelta(days=6)):
        when = (e["first_day"] + " all day" if e["all_day"]
                else datetime.fromisoformat(e["start"]).strftime("%Y-%m-%d %H:%M")
                + "-" + datetime.fromisoformat(e["end"]).strftime("%H:%M"))
        print(f"  {when}  {e['title']}")


if __name__ == "__main__":
    main()
