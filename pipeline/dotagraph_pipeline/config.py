from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from math import ceil
import re


@dataclass(frozen=True)
class PatchScope:
    patch: str
    start_iso: str
    start_epoch: int
    rank_scope: str = "ancient_plus"
    avg_rank_tier_min: int = 60
    immortal_avg_rank_tier_min: int = 80
    divine_avg_rank_tier_min: int = 70
    game_mode: int = 22
    lobby_type: int = 7
    minimum_sample: int = 500
    layout_fallback_minimum_sample: int = 100
    max_visible_per_direction: int = 5


# OpenDota dotaconstants patch 61: 2026-11-18T21:28:07.019Z.
# Match start_time is integer seconds; round up to exclude pre-patch matches.
# https://github.com/odota/dotaconstants/blob/master/build/patch.json
CURRENT_SCOPE = PatchScope(
    patch="7.42",
    start_iso="2026-11-18T21:28:08Z",
    start_epoch=1795037288,
)


def generation_end_epoch(now: datetime | None = None) -> int:
    current = now or datetime.now(timezone.utc)
    return int(current.timestamp())


def generation_end_iso(now: datetime | None = None) -> str:
    current = now or datetime.now(timezone.utc)
    return current.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

PATCH_REGISTRY_URL = "https://raw.githubusercontent.com/odota/dotaconstants/master/build/patch.json"


def _patch_number(name: object) -> tuple[int, int]:
    if not isinstance(name, str) or not re.fullmatch(r"[0-9]+\.[0-9]+", name):
        raise ValueError("Invalid numbered patch name")
    major, minor = name.split(".")
    return int(major), int(minor)


def _scope_for_boundary(name: str, epoch: int) -> PatchScope:
    return replace(CURRENT_SCOPE, patch=name, start_epoch=epoch,
                   start_iso=datetime.fromtimestamp(epoch, timezone.utc).isoformat().replace("+00:00", "Z"))


def scope_from_snapshot(snapshot: dict) -> PatchScope:
    name = snapshot["patch"]
    _patch_number(name)
    boundary = datetime.fromisoformat(snapshot["scope"]["observationWindowStart"])
    if boundary.tzinfo is None or boundary.utcoffset() is None or boundary.microsecond:
        raise ValueError("Invalid snapshot patch boundary")
    return _scope_for_boundary(name, int(boundary.timestamp()))


def resolve_patch_scope(rows: object, *, previous: PatchScope, now: datetime) -> PatchScope:
    """Resolve the latest numbered OpenDota patch, failing closed on rollback or bad metadata."""
    if not isinstance(rows, list) or not rows or now.tzinfo is None:
        raise ValueError("Invalid patch registry")
    releases = []
    ids = set()
    names = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid patch registry row")
        name, raw_date, patch_id = row.get("name"), row.get("date"), row.get("id")
        version = _patch_number(name)
        if type(patch_id) is not int or patch_id < 0 or patch_id in ids or version in names:
            raise ValueError("Invalid or duplicate patch registry identity")
        if not isinstance(raw_date, str):
            raise ValueError("Invalid patch registry date")
        date = datetime.fromisoformat(raw_date)
        if date.tzinfo is None or date > now:
            raise ValueError("Unreleased or timezone-less patch registry date")
        ids.add(patch_id)
        names.add(version)
        releases.append((patch_id, version, name, date))
    releases.sort()
    for first, second in zip(releases, releases[1:]):
        if first[1] >= second[1] or first[3] >= second[3]:
            raise ValueError("Inconsistent patch registry ordering")
    _, version, name, date = releases[-1]
    result = _scope_for_boundary(name, ceil(date.timestamp()))
    previous_version = _patch_number(previous.patch)
    if (version < previous_version or result.start_epoch < previous.start_epoch
            or (version == previous_version and result.start_epoch != previous.start_epoch)
            or (version > previous_version and result.start_epoch <= previous.start_epoch)):
        raise ValueError("Patch registry conflicts with the published patch boundary")
    return result
