#!/usr/bin/env python3
"""Back up all ippolit SQLite databases (*.db next to this file) to the second disk.

    python3 backup_databases.py [--reason boot|morning|manual] [--dest DIR]

Run by the systemd user timer ippolit-backup.timer: 3 minutes after every PC start and
every morning. Uses SQLite's online backup API, so the copies are consistent even while
the ippolit container is writing (timeseries.db changes every 2 seconds).

Layout:  ~/datadisk/backups/ippolit/2026-12-18_0700-morning/{ippolit.db, ..., manifest.json}
  * a backup is written to a ".partial-..." folder and renamed only when every copy passed
    `PRAGMA integrity_check`, so a folder without the prefix is always complete;
  * manifest.json has size, sha256 and row counts per table; tables that shrank compared with
    the previous backup are reported (exit code 0, but a WARNING line in the journal);
  * retention: everything from the last 30 days, and before that the newest backup of each
    month (kept forever, ~30 MB each). Nothing else is ever deleted.

Restore one database (stop ippolit first so nothing writes meanwhile):
    systemctl --user stop ippolit
    cp ~/datadisk/backups/ippolit/<folder>/ippolit.db ~/Documents/repos/ippolit/ippolit.db
    rm -f ~/Documents/repos/ippolit/ippolit.db-wal ~/Documents/repos/ippolit/ippolit.db-shm
    systemctl --user start ippolit
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent
DISK = Path.home() / "datadisk"
DEST = DISK / "backups" / "ippolit"
KEEP_DAYS = 30
STAMP = "%Y-%m-%d_%H%M%S"


def log(msg: str) -> None:
    print(msg, flush=True)


def backup_one(src: Path, dst: Path) -> dict:
    """Consistent copy via the online backup API, then verify the copy."""
    s = sqlite3.connect(f"file:{src}?mode=ro", uri=True, timeout=60)
    d = sqlite3.connect(dst)
    try:
        s.backup(d)
    finally:
        s.close()
    try:
        d.execute("PRAGMA journal_mode=DELETE")   # self-contained file, no -wal next to it
        check = d.execute("PRAGMA integrity_check").fetchone()[0]
        tables = [r[0] for r in d.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        rows = {t: d.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
    finally:
        d.close()
    if check != "ok":
        raise RuntimeError(f"integrity_check of the copy of {src.name} failed: {check}")
    h = hashlib.sha256(dst.read_bytes()).hexdigest()
    return {"bytes": dst.stat().st_size, "sha256": h, "rows": rows}


def previous_manifest(dest: Path) -> dict | None:
    done = sorted(p for p in dest.iterdir() if p.is_dir() and not p.name.startswith("."))
    for p in reversed(done):
        m = p / "manifest.json"
        if m.exists():
            return json.loads(m.read_text())
    return None


def shrink_warnings(prev: dict | None, cur: dict) -> list[str]:
    if not prev:
        return []
    out = []
    for db, info in cur["databases"].items():
        old = prev.get("databases", {}).get(db, {}).get("rows", {})
        for table, n in info["rows"].items():
            if table in old and n < old[table]:
                out.append(f"{db}:{table} has {n} rows, previous backup {prev['created']} had {old[table]}")
    return out


def prune(dest: Path, now: datetime) -> list[str]:
    """Keep the last KEEP_DAYS days fully; older: only the newest backup of each month."""
    backups = []
    for p in dest.iterdir():
        if p.is_dir() and not p.name.startswith("."):
            try:
                backups.append((datetime.strptime(p.name[:17], STAMP), p))
            except ValueError:
                continue  # not ours, never touch
    newest_per_month = {}
    for t, p in sorted(backups):
        newest_per_month[(t.year, t.month)] = p
    keep_months = set(newest_per_month.values())
    removed = []
    for t, p in backups:
        if t < now - timedelta(days=KEEP_DAYS) and p not in keep_months:
            shutil.rmtree(p)
            removed.append(p.name)
    # leftovers of interrupted runs older than a day
    for p in dest.glob(".partial-*"):
        if datetime.fromtimestamp(p.stat().st_mtime) < now - timedelta(days=1):
            shutil.rmtree(p)
    return removed


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reason", default="manual")
    ap.add_argument("--dest", type=Path, default=None, help="backup root (default ~/datadisk/backups/ippolit)")
    a = ap.parse_args()

    dest = a.dest or DEST
    if a.dest is None and not os.path.ismount(DISK):
        log(f"ERROR: {DISK} is not mounted; refusing to write the backup onto the system disk.")
        return 1
    dest.mkdir(parents=True, exist_ok=True)
    dbs = sorted(p for p in SRC_DIR.glob("*.db") if p.is_file())
    if not dbs:
        log(f"ERROR: no *.db files in {SRC_DIR}")
        return 1

    now = datetime.now()
    name = f"{now.strftime(STAMP)}-{a.reason}"
    tmp = dest / f".partial-{name}"
    tmp.mkdir()
    manifest = {"created": now.isoformat(timespec="seconds"), "reason": a.reason,
                "source": str(SRC_DIR), "databases": {}}
    try:
        for db in dbs:
            manifest["databases"][db.name] = backup_one(db, tmp / db.name)
        (tmp / "manifest.json").write_text(json.dumps(manifest, indent=1))
        prev = previous_manifest(dest)
        tmp.rename(dest / name)
    except Exception as e:
        log(f"ERROR: backup failed, nothing published: {e}")
        shutil.rmtree(tmp, ignore_errors=True)
        return 1

    total = sum(d["bytes"] for d in manifest["databases"].values())
    log(f"backup {dest / name}: {len(dbs)} databases, {total / 1e6:.1f} MB, all integrity checks ok")
    for w in shrink_warnings(prev, manifest):
        log(f"WARNING: {w}")
    removed = prune(dest, now)
    if removed:
        log(f"removed {len(removed)} old backups: {', '.join(removed)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
