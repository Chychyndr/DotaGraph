"""Short-lived, query-bound cache of settled OpenDota aggregate counts."""
from __future__ import annotations

import gzip
import hashlib
import json
import logging
from pathlib import Path
import zlib

DAY = 86400
FIELDS = (
    "radiant_hero_id", "dire_hero_id", "matches", "radiant_wins",
    "ancient_matches", "ancient_radiant_wins", "immortal_matches", "immortal_radiant_wins",
)


def compact(rows: list[dict]) -> list[list[int]]:
    counts = []
    for row in rows:
        values = [row.get(key) for key in FIELDS]
        if any(type(n) is not int for n in values):
            raise ValueError("Invalid interval count")
        first, second, games, wins, ancient, aw, immortal, iw = values
        if not (first > 0 and second > 0 and first != second and games > 0
                and 0 <= aw <= ancient and 0 <= iw <= immortal
                and 0 <= wins - aw - iw <= games - ancient - immortal):
            raise ValueError("Inconsistent interval rank totals")
        counts.append(values)
    # Each complete match contributes exactly 25 opposing pairs.
    if not counts or any(sum(row[i] for row in counts) % 25 for i in range(2, 8)):
        raise ValueError("Incomplete interval totals")
    return counts


def settled_rows(directory: Path, *, patch: str, query: str, now: int, fetch, logger: logging.Logger):
    key = hashlib.sha256(f"{patch}\n{query}".encode()).hexdigest()
    path = directory / f"{key}.json.gz"
    try:
        with gzip.open(path, "rt", encoding="utf-8") as source:
            data = json.load(source)
        if (isinstance(data, dict) and data.get("key") == key and type(data.get("at")) is int
                and 0 <= now - data["at"] < 7 * DAY):
            rows = [dict(zip(FIELDS, values, strict=True)) for values in data["counts"]]
            compact(rows)
            logger.info("Using settled OpenDota interval %s", key[:12])
            return rows
    except FileNotFoundError:
        pass
    except (OSError, EOFError, zlib.error, KeyError, ValueError, TypeError):
        logger.warning("Discarding invalid OpenDota interval %s", key[:12])

    rows = fetch()
    counts = compact(rows)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        with gzip.open(temporary, "wt", encoding="utf-8", compresslevel=3) as target:
            json.dump({"key": key, "at": now, "counts": counts}, target, separators=(",", ":"))
        temporary.replace(path)
    except OSError:
        logger.warning("Unable to save settled OpenDota interval %s", key[:12])
    return rows
