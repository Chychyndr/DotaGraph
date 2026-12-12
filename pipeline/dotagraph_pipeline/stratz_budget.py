"""Private rolling request ledger. No credentials or raw response payloads."""
from contextlib import closing
from pathlib import Path
import hashlib
import json
import sqlite3
import time

LEDGER = Path("artifacts/stratz/requests.sqlite")
LIMITS = ((1, 3), (60, 180), (3600, 1800), (86400, 9000))


def reserve(*, cooldown: float = 0) -> None:
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(LEDGER)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS calls (stamp REAL)")
        db.execute("CREATE TABLE IF NOT EXISTS pause (until REAL)")
        now = time.time()
        if cooldown:
            db.execute("INSERT INTO pause VALUES (?)", (now + cooldown,))
            return
        db.execute("DELETE FROM calls WHERE stamp <= ?", (now - 86400,))
        db.execute("DELETE FROM pause WHERE until <= ?", (now,))
        if db.execute("SELECT 1 FROM pause").fetchone():
            raise RuntimeError("STRATZ cooldown active. Resume on a later run.")
        for seconds, maximum in LIMITS:
            if db.execute("SELECT count(*) FROM calls WHERE stamp > ?", (now - seconds,)).fetchone()[0] >= maximum:
                raise RuntimeError(f"STRATZ {seconds}s request budget reached. Resume on a later run.")
        db.execute("INSERT INTO calls VALUES (?)", (now,))


def verified_counts(ids, version, lookup):
    """Reuse only finished classifications. Store derived pairs without match IDs."""
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    totals = {}
    with closing(sqlite3.connect(LEDGER)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS verified (key TEXT PRIMARY KEY, pairs TEXT, stamp REAL)")
        with db:
            db.execute("DELETE FROM verified WHERE stamp < ?", (time.time() - 7 * 86400,))
        for match_id in ids:
            key = hashlib.sha256(f"{version}/{match_id}".encode()).hexdigest()
            cached = db.execute("SELECT pairs FROM verified WHERE key=?", (key,)).fetchone()
            if cached:
                rows = json.loads(cached[0])
            else:
                counts = lookup([match_id])
                rows = [[first, second, pair.first_wins] for (_, first, second), pair in counts.items()]
                with db:
                    db.execute("INSERT OR REPLACE INTO verified VALUES (?, ?, ?)", (key, json.dumps(rows), time.time()))
            if len(rows) not in (0, 25) or len({(a, b) for a, b, _ in rows}) != len(rows):
                raise RuntimeError("Invalid cached STRATZ pair counts.")
            for a, b, won in rows:
                if not 0 < a < b or won not in (0, 1):
                    raise RuntimeError("Invalid cached STRATZ result.")
                pair = totals.setdefault((version, a, b), [0, 0])
                pair[0] += 1
                pair[1] += won
    return totals
