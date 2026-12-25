#!/usr/bin/env python3
"""Desktop pop-up when the washer or dryer finishes a program.

Runs on the desktop computer, not in the container: it asks the ippolit API for the
recorded laundry runs (GET /laundry/runs) every 30 seconds and calls `notify-send`
once for each run that newly ended. Only the standard library is used, so the system
Python is enough.

- Which runs were announced is kept by run id in a small state file
  (default `~/.local/state/ippolit/laundry-notify.json`), so a restart announces
  nothing twice.
- On the very first start (no state file) nothing that ended before the start is
  announced. Runs that ended while the watcher was not running are announced when it
  comes back, unless they ended more than `--max-age` minutes ago.
- Runs under 5 minutes (a program started by mistake, as in the collector) and runs
  recorded by hand are never announced.
- If the API cannot be reached, that is logged once, and the watcher tries again
  quietly.

Usage:
    python3 scripts/laundry_notify.py                 # watch (see the systemd unit in README)
    python3 scripts/laundry_notify.py --once          # one check, then exit
    python3 scripts/laundry_notify.py --test          # one labelled test pop-up
"""

import argparse
import json
import logging
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Set

log = logging.getLogger("laundry-notify")

DEFAULT_API = "http://127.0.0.1:8008/api/v1"
MIN_RUN_MINUTES = 5  # as MIN_RUN in collectors/miele.py
NORMAL_END = {"finished", "end programmed"}  # end_status of a program that ran to its end
DAYS = 2  # runs of the last days asked for; a program never takes that long

Notifier = Callable[[str, str, str], None]  # title, body, icon


def default_state_file() -> Path:
    state_home = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(state_home) / "ippolit" / "laundry-notify.json"


def parse_utc(text: str) -> datetime:
    """A time from the API (UTC, without zone) as an aware datetime."""
    moment = datetime.fromisoformat(text)
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def duration_text(minutes: Optional[float]) -> Optional[str]:
    if minutes is None:
        return None
    minutes = int(round(minutes))
    return f"{minutes} min" if minutes < 60 else f"{minutes // 60}:{minutes % 60:02d} h"


def message(run: Dict[str, Any]) -> tuple:
    """Title, body and icon of the pop-up for an ended run."""
    device = (run.get("device") or "laundry").capitalize()
    status = run.get("end_status")
    normal = status is None or status.strip().lower() in NORMAL_END
    title = f"{device} finished" if normal else f"{device} stopped"
    parts = [run.get("program") or "Program"]
    if duration_text(run.get("duration_minutes")):
        parts.append(duration_text(run.get("duration_minutes")))
    body = ", ".join(parts)
    ended = parse_utc(run["ended_at"]).astimezone().strftime("%H:%M")
    body += f"\nended {ended}"
    if not normal:
        body += f" ({status})"
    return title, body, "emblem-default" if normal else "dialog-warning"


def notify_send(title: str, body: str, icon: str) -> None:
    """Show a pop-up that stays until it is clicked away (expire time 0)."""
    subprocess.run(["notify-send", "--app-name=Laundry", "--urgency=normal", "--expire-time=0",
                    "--category=device", f"--icon={icon}", title, body],
                   check=True, timeout=15, capture_output=True)


def fetch_runs(api: str) -> List[Dict[str, Any]]:
    with urllib.request.urlopen(f"{api.rstrip('/')}/laundry/runs?days={DAYS}", timeout=15) as response:
        return json.load(response)["runs"]


class Watcher:
    """Decides which runs to announce; fetching and showing are handed in (for the tests)."""

    def __init__(self, fetch: Callable[[], List[Dict[str, Any]]], notify: Notifier, state_file: Path,
                 max_age: timedelta = timedelta(hours=3),
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.fetch, self.notify, self.state_file = fetch, notify, state_file
        self.max_age, self.now = max_age, now
        self.started = now()
        self.first_start = not state_file.exists()
        self.announced: Set[int] = set() if self.first_start else self._load()
        self.api_down = False

    def _load(self) -> Set[int]:
        try:
            return {int(i) for i in json.loads(self.state_file.read_text()).get("announced", [])}
        except (OSError, ValueError, TypeError) as e:
            log.warning("state file %s unreadable (%s); starting as on the first start", self.state_file, e)
            self.first_start = True
            return set()

    def _save(self, keep: Iterable[int]) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps({"announced": sorted(keep)}))
        tmp.replace(self.state_file)

    def _skip_reason(self, run: Dict[str, Any], ended: datetime) -> Optional[str]:
        if run.get("manual"):
            return "recorded by hand"
        if (run.get("duration_minutes") or 0) < MIN_RUN_MINUTES:
            return "shorter than 5 minutes"
        if self.first_start and ended < self.started:
            return "ended before the first start"
        if self.now() - ended > self.max_age:
            return "ended too long ago"
        return None

    def check(self) -> int:
        """One poll; returns the number of pop-ups shown."""
        try:
            runs = self.fetch()
        except (OSError, ValueError, KeyError) as e:  # URLError is an OSError
            if not self.api_down:
                log.warning("ippolit API not reachable (%s); trying again quietly", e)
                self.api_down = True
            return 0
        if self.api_down:
            log.info("ippolit API reachable again")
            self.api_down = False
        shown, changed = 0, False
        for run in sorted(runs, key=lambda r: r.get("ended_at") or ""):
            if not run.get("ended_at") or run["id"] in self.announced:
                continue
            ended = parse_utc(run["ended_at"])
            reason = self._skip_reason(run, ended)
            if reason is None:
                title, body, icon = message(run)
                try:
                    self.notify(title, body, icon)
                except (OSError, subprocess.SubprocessError) as e:
                    log.warning("pop-up for run %s failed (%s); trying again next time", run["id"], e)
                    continue
                log.info("announced run %s: %s, %s", run["id"], title, body.replace("\n", ", "))
                shown += 1
            else:
                log.debug("run %s not announced: %s", run["id"], reason)
            self.announced.add(run["id"])
            changed = True
        if changed or self.first_start:
            # only ids the API still lists are kept, so the file stays small
            listed = {run["id"] for run in runs}
            self.announced &= listed
            self._save(self.announced)
            self.first_start = False
        return shown

    def run_forever(self, interval: float) -> None:
        log.info("watching the laundry runs every %s s", interval)
        while True:
            self.check()
            time.sleep(interval)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--api", default=os.environ.get("IPPOLIT_API", DEFAULT_API),
                        help=f"ippolit API base URL (default {DEFAULT_API}, or $IPPOLIT_API)")
    parser.add_argument("--interval", type=float, default=30, help="seconds between checks (default 30)")
    parser.add_argument("--max-age", type=float, default=180,
                        help="minutes after its end a run is still announced (default 180)")
    parser.add_argument("--state-file", type=Path, default=default_state_file())
    parser.add_argument("--once", action="store_true", help="check once and exit")
    parser.add_argument("--test", action="store_true", help="show one labelled test pop-up and exit")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s %(message)s", stream=sys.stderr)
    if args.test:
        notify_send("Test: laundry notifications work",
                    "This is how it looks when a run ends, e.g.\n"
                    "\"Dryer finished — Minimum iron, 0:48 h\". Click to close.", "emblem-default")
        return 0
    watcher = Watcher(lambda: fetch_runs(args.api), notify_send, args.state_file,
                      max_age=timedelta(minutes=args.max_age))
    if args.once:
        watcher.check()
        return 0
    watcher.run_forever(args.interval)
    return 0


if __name__ == "__main__":
    sys.exit(main())
