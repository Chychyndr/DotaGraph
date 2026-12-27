from __future__ import annotations

import argparse
import hashlib
from datetime import datetime, timezone
import json
import logging
import os
import sqlite3
from pathlib import Path
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .config import (
    PATCH_REGISTRY_URL, PatchScope, generation_end_epoch,
    VALVE_PATCH_LIST_URL, resolve_release_scope, scope_from_snapshot,
)
from .interval_cache import DAY, settled_rows
from .layout import (
    WeightedEdge,
    compute_layout,
    layout_metrics,
    spread_layout_positions,
)
from .logging_utils import configure_logging, log_event
from .ranking import PairObservation, RankedRelationship, hero_totals, rank_relationships

from .stratz_budget import verified_counts
from .stratz_preview import IncompleteMatch, PairCount, verified_immortal_pairs, fetch_matches, game_version_id, retry_after_seconds


OPENDOTA_BASE_URL = "https://api.opendota.com/api"
USER_AGENT = "DotaGraph/0.1 (+https://github.com/Chychyndr/DotaGraph)"
MIN_QUERY_SECONDS = 60 * 60
QUERY_CHUNK_SECONDS = 24 * 60 * 60
MAX_RETRY_DELAY_SECONDS = 120
MAX_LAYOUT_NEAREST_DISTANCE = 96.0


def _retry_after_seconds(body: str, headers: Any) -> float | None:
    candidates: list[float] = []

    if headers is not None:
        delay = retry_after_seconds(headers.get("Retry-After"))
        if delay > 0:
            candidates.append(delay)

    try:
        payload = json.loads(body)
    except (json.JSONDecodeError, TypeError):
        payload = None

    if isinstance(payload, dict):
        raw_body = payload.get("retry_after")
        try:
            value = float(raw_body)
        except (TypeError, ValueError):
            pass
        else:
            if value > 0:
                candidates.append(value)

    return max(candidates) if candidates else None


def _request_json(
    url: str,
    *,
    logger: logging.Logger,
    attempts: int = 6,
) -> Any:
    last_error: Exception | None = None

    for attempt in range(1, attempts + 1):
        started = time.monotonic()
        suggested_retry_seconds: float | None = None
        log_event(logger, "http_request_start", attempt=attempt, url=url.split("?")[0])
        request = Request(
            url,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )
        try:
            with urlopen(request, timeout=120) as response:
                payload = json.loads(response.read().decode("utf-8"))
                log_event(
                    logger,
                    "http_request_success",
                    attempt=attempt,
                    status=response.status,
                    elapsedSeconds=round(time.monotonic() - started, 3),
                )
                return payload
        except HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            suggested_retry_seconds = _retry_after_seconds(body, exc.headers)
            explorer_busy = (exc.code == 400 and url.startswith(OPENDOTA_BASE_URL + "/explorer")
                             and "too many clients already" in body.lower())
            if exc.code == 429 or explorer_busy:
                # A minute-level limit or exhausted database pool needs a cooldown.
                suggested_retry_seconds = max(60.0, suggested_retry_seconds or 0.0)
            reason = "timeout" if _is_timeout(body) else "request failed"
            if explorer_busy:
                reason = "database busy"
            elif "invalid sql" in body.lower():
                reason = "invalid SQL"
            last_error = RuntimeError(f"Provider HTTP {exc.code}: {reason}")
            log_event(
                logger,
                "http_request_error",
                level=logging.WARNING,
                attempt=attempt,
                status=exc.code,
                reason=reason,
                retryAfterSeconds=suggested_retry_seconds,
                elapsedSeconds=round(time.monotonic() - started, 3),
            )
            if suggested_retry_seconds is not None and suggested_retry_seconds > MAX_RETRY_DELAY_SECONDS:
                raise RuntimeError("Provider requested a later retry; refresh left unchanged") from None
            if exc.code != 429 and not explorer_busy and not 500 <= exc.code < 600:
                raise last_error from None
        except ValueError:
            last_error = RuntimeError("Provider returned invalid JSON")
            log_event(logger, "http_invalid_json", level=logging.WARNING, attempt=attempt)
        except (URLError, TimeoutError, ConnectionError) as exc:
            last_error = RuntimeError("timeout" if isinstance(exc, TimeoutError) or _is_timeout(str(exc)) else type(exc).__name__)
            log_event(
                logger,
                "http_request_error",
                level=logging.WARNING,
                attempt=attempt,
                error=type(exc).__name__,
                elapsedSeconds=round(time.monotonic() - started, 3),
            )

        if attempt < attempts:
            delay = min(MAX_RETRY_DELAY_SECONDS, 2**attempt)
            if suggested_retry_seconds is not None:
                delay = max(
                    delay,
                    min(MAX_RETRY_DELAY_SECONDS, suggested_retry_seconds),
                )
            log_event(logger, "http_retry_wait", attempt=attempt, seconds=delay)
            time.sleep(delay)

    raise RuntimeError(
        f"OpenDota request failed after {attempts} attempts: {last_error}"
    ) from last_error


def _api_url(path: str, params: dict[str, str] | None = None) -> str:
    values = dict(params or {})
    api_key = os.getenv("OPENDOTA_API_KEY")
    if api_key:
        values["api_key"] = api_key
    query = urlencode(values)
    return f"{OPENDOTA_BASE_URL}{path}" + (f"?{query}" if query else "")


def _load_catalog(repo_root: Path) -> set[str]:
    raw = json.loads(
        (repo_root / "src" / "data" / "heroCatalog.json").read_text(
            encoding="utf-8"
        )
    )
    return {str(hero["slug"]) for hero in raw}


def _load_opendota_hero_map(
    repo_root: Path,
    catalog_slugs: set[str],
) -> dict[int, str]:
    payload = json.loads(
        (repo_root / "pipeline" / "data" / "opendota_hero_ids.json").read_text(
            encoding="utf-8"
        )
    )
    raw_heroes = payload.get("heroes")
    if not isinstance(raw_heroes, dict):
        raise RuntimeError("Vendored OpenDota hero-id mapping is malformed")

    result = {
        int(raw_id): str(slug)
        for raw_id, slug in raw_heroes.items()
        if str(slug) in catalog_slugs
    }
    missing = sorted(catalog_slugs - set(result.values()))
    if missing:
        raise RuntimeError(
            "Vendored OpenDota hero-id mapping is missing: " + ", ".join(missing)
        )
    return result


def _pair_query(start_epoch: int, end_epoch: int, scope: PatchScope) -> str:
    return f"""
WITH scoped_matches AS (
  SELECT radiant_win, radiant_team, dire_team, avg_rank_tier
  FROM public_matches
  WHERE start_time >= {start_epoch}
    AND start_time < {end_epoch}
    AND radiant_win IS NOT NULL
    AND avg_rank_tier >= {scope.avg_rank_tier_min}
    AND game_mode = {scope.game_mode}
    AND lobby_type = {scope.lobby_type}
    AND array_length(radiant_team, 1) = 5
    AND array_length(dire_team, 1) = 5
)
SELECT
  radiant_hero.hero_id AS radiant_hero_id,
  dire_hero.hero_id AS dire_hero_id,
  COUNT(*)::bigint AS matches,
  SUM(CASE WHEN radiant_win THEN 1 ELSE 0 END)::bigint AS radiant_wins,
  COUNT(*) FILTER (
    WHERE avg_rank_tier < {scope.divine_avg_rank_tier_min}
  )::bigint AS ancient_matches,
  SUM(CASE WHEN avg_rank_tier < {scope.divine_avg_rank_tier_min} AND radiant_win
      THEN 1 ELSE 0 END)::bigint AS ancient_radiant_wins,
  COUNT(*) FILTER (
    WHERE avg_rank_tier >= {scope.immortal_avg_rank_tier_min}
  )::bigint AS immortal_matches,
  SUM(
    CASE
      WHEN avg_rank_tier >= {scope.immortal_avg_rank_tier_min} AND radiant_win
      THEN 1
      ELSE 0
    END
  )::bigint AS immortal_radiant_wins
FROM scoped_matches
CROSS JOIN LATERAL unnest(radiant_team) AS radiant_hero(hero_id)
CROSS JOIN LATERAL unnest(dire_team) AS dire_hero(hero_id)
GROUP BY radiant_hero.hero_id, dire_hero.hero_id
""".strip()


def _is_timeout(message: str) -> bool:
    return "timeout" in message.lower() or "timed out" in message.lower()


def _fetch_range(
    start_epoch: int,
    end_epoch: int,
    *,
    logger: logging.Logger,
    scope: PatchScope,
) -> list[dict[str, Any]]:
    duration = end_epoch - start_epoch
    log_event(
        logger,
        "opendota_chunk_start",
        startEpoch=start_epoch,
        endEpoch=end_epoch,
        durationSeconds=duration,
    )

    try:
        payload = _request_json(
            _api_url("/explorer", {"sql": _pair_query(start_epoch, end_epoch, scope)}),
            logger=logger,
        )
    except RuntimeError as exc:
        if not _is_timeout(str(exc)) or duration <= MIN_QUERY_SECONDS:
            raise
        midpoint = start_epoch + duration // 2
        log_event(
            logger,
            "opendota_chunk_split",
            level=logging.WARNING,
            startEpoch=start_epoch,
            endEpoch=end_epoch,
            midpointEpoch=midpoint,
            reason="request_timeout",
        )
        return _fetch_range(
            start_epoch, midpoint, logger=logger, scope=scope
        ) + _fetch_range(midpoint, end_epoch, logger=logger, scope=scope)

    if not isinstance(payload, dict):
        raise RuntimeError("OpenDota Explorer returned a non-object response")

    if payload.get("err"):
        message = str(payload["err"])
        if _is_timeout(message) and duration > MIN_QUERY_SECONDS:
            midpoint = start_epoch + duration // 2
            log_event(
                logger,
                "opendota_chunk_split",
                level=logging.WARNING,
                startEpoch=start_epoch,
                endEpoch=end_epoch,
                midpointEpoch=midpoint,
                reason="query_timeout",
            )
            return _fetch_range(
                start_epoch, midpoint, logger=logger, scope=scope
            ) + _fetch_range(midpoint, end_epoch, logger=logger, scope=scope)
        raise RuntimeError("OpenDota Explorer returned a query error")

    rows = payload.get("rows")
    if not isinstance(rows, list):
        raise RuntimeError("OpenDota Explorer response did not contain rows")

    if (not rows or any(not isinstance(row, dict) for row in rows)
            or payload.get("rowCount", len(rows)) != len(rows)):
        raise RuntimeError("Incomplete or malformed OpenDota interval; retry without publishing")
    result = rows
    log_event(
        logger,
        "opendota_chunk_success",
        startEpoch=start_epoch,
        endEpoch=end_epoch,
        rowCount=len(result),
    )
    return result


def _fetch_pair_rows(
    end_epoch: int,
    *,
    logger: logging.Logger,
    scope: PatchScope,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    start_epoch = scope.start_epoch
    chunk_index = 0
    cache = os.getenv("DOTAGRAPH_INTERVAL_CACHE")
    requested = False

    def fetch():
        nonlocal requested
        if requested:
            time.sleep(10)
        requested = True
        return _fetch_range(start_epoch, chunk_end, logger=logger, scope=scope)

    while start_epoch < end_epoch:
        chunk_index += 1
        chunk_end = min(start_epoch + QUERY_CHUNK_SECONDS, end_epoch)
        if cache and chunk_end <= end_epoch - 2 * DAY:
            chunk_rows = settled_rows(
                Path(cache) / scope.patch, patch=scope.patch,
                query=_pair_query(start_epoch, chunk_end, scope),
                now=end_epoch, fetch=fetch, logger=logger,
            )
        else:
            chunk_rows = fetch()
        rows.extend(chunk_rows)
        log_event(
            logger,
            "opendota_chunk_accumulated",
            chunkIndex=chunk_index,
            chunkRows=len(chunk_rows),
            totalRows=len(rows),
        )
        start_epoch = chunk_end

    return rows


def _normalize_pairs(
    rows: list[dict[str, Any]],
    hero_map: dict[int, str],
) -> list[PairObservation]:
    aggregated: dict[tuple[str, str], list[int]] = {}

    for row in rows:
        radiant_slug = hero_map.get(int(row["radiant_hero_id"]))
        dire_slug = hero_map.get(int(row["dire_hero_id"]))
        if radiant_slug is None or dire_slug is None or radiant_slug == dire_slug:
            continue

        matches = int(row["matches"])
        radiant_wins = int(row["radiant_wins"])
        first_slug, second_slug = sorted((radiant_slug, dire_slug))
        key = (first_slug, second_slug)
        totals = aggregated.setdefault(key, [0, 0])
        totals[0] += matches
        totals[1] += (
            radiant_wins
            if radiant_slug == first_slug
            else matches - radiant_wins
        )

    return [
        PairObservation(
            first_slug=first_slug,
            second_slug=second_slug,
            matches=values[0],
            first_wins=values[1],
        )
        for (first_slug, second_slug), values in sorted(aggregated.items())
    ]


def _normalize_rank_pairs(
    rows: list[dict[str, Any]], hero_map: dict[int, str],
) -> dict[str, dict[tuple[str, str], PairObservation]]:
    groups: dict[str, list[dict[str, Any]]] = {"ancient": [], "divinePlus": []}
    for row in rows:
        values = [row.get(key) for key in ("matches", "radiant_wins", "ancient_matches", "ancient_radiant_wins")]
        if any(type(value) is not int for value in values):
            raise RuntimeError("OpenDota rank split requires integer counts.")
        total, wins, ancient, ancient_wins = values
        if not (0 <= ancient <= total and 0 <= ancient_wins <= ancient
                and 0 <= wins - ancient_wins <= total - ancient):
            raise RuntimeError("OpenDota rank split does not partition the headline matches.")
        for key, count, won in (
            ("ancient", ancient, ancient_wins),
            ("divinePlus", total - ancient, wins - ancient_wins),
        ):
            if count:
                groups[key].append(dict(row, matches=count, radiant_wins=won))
    return {
        key: {(pair.first_slug, pair.second_slug): pair for pair in _normalize_pairs(values, hero_map)}
        for key, values in groups.items()
    }


def _rank_win_rates(
    relationship: RankedRelationship,
    groups: dict[str, dict[tuple[str, str], PairObservation]],
) -> dict[str, Any]:
    result = {}
    key = tuple(sorted((relationship.source, relationship.target)))
    for scope, pairs in groups.items():
        pair = pairs.get(key)
        if pair is None:
            result[scope] = None
            continue
        wins = pair.first_wins if relationship.source == pair.first_slug else pair.matches - pair.first_wins
        result[scope] = {"sourceWinRate": wins / pair.matches, "sampleSize": pair.matches}
    return result


def _normalize_immortal_pairs(
    rows: list[dict[str, Any]],
    hero_map: dict[int, str],
) -> list[PairObservation]:
    aggregated: dict[tuple[str, str], list[int]] = {}

    for row in rows:
        radiant_slug = hero_map.get(int(row["radiant_hero_id"]))
        dire_slug = hero_map.get(int(row["dire_hero_id"]))
        if radiant_slug is None or dire_slug is None or radiant_slug == dire_slug:
            continue

        matches = int(row.get("immortal_matches", 0))
        radiant_wins = int(row.get("immortal_radiant_wins", 0))
        if matches <= 0:
            continue
        if radiant_wins < 0 or radiant_wins > matches:
            raise RuntimeError("OpenDota Immortal aggregate has invalid win counts")

        first_slug, second_slug = sorted((radiant_slug, dire_slug))
        key = (first_slug, second_slug)
        totals = aggregated.setdefault(key, [0, 0])
        totals[0] += matches
        totals[1] += (
            radiant_wins
            if radiant_slug == first_slug
            else matches - radiant_wins
        )

    return [
        PairObservation(
            first_slug=first_slug,
            second_slug=second_slug,
            matches=values[0],
            first_wins=values[1],
        )
        for (first_slug, second_slug), values in sorted(aggregated.items())
    ]


def _select_layout_relationships(
    ranked: list[RankedRelationship],
    *,
    neighbors_per_hero: int = 5,
) -> list[RankedRelationship]:
    incident: dict[str, list[RankedRelationship]] = {}

    for relationship in ranked:
        incident.setdefault(relationship.source, []).append(relationship)
        incident.setdefault(relationship.target, []).append(relationship)

    selected: dict[tuple[str, str], RankedRelationship] = {}
    limit = max(1, neighbors_per_hero)

    for hero_slug in sorted(incident):
        relationships = sorted(
            incident[hero_slug],
            key=lambda item: (
                -item.baseline_adjusted_delta,
                -item.sample_size,
                item.source,
                item.target,
            ),
        )
        for relationship in relationships[:limit]:
            pair_key = tuple(sorted((relationship.source, relationship.target)))
            selected[pair_key] = relationship

    return sorted(
        selected.values(),
        key=lambda item: (
            -item.baseline_adjusted_delta,
            -item.sample_size,
            item.source,
            item.target,
        ),
    )


def _ensure_layout_neighbors(
    selected: list[RankedRelationship],
    fallback_candidates: list[RankedRelationship],
    hero_slugs: set[str],
    *,
    minimum_neighbors: int = 2,
) -> list[RankedRelationship]:
    selected_by_pair = {
        tuple(sorted((relationship.source, relationship.target))): relationship
        for relationship in selected
    }
    degrees = {slug: 0 for slug in hero_slugs}

    for relationship in selected_by_pair.values():
        degrees[relationship.source] = degrees.get(relationship.source, 0) + 1
        degrees[relationship.target] = degrees.get(relationship.target, 0) + 1

    incident: dict[str, list[RankedRelationship]] = {}
    for relationship in fallback_candidates:
        incident.setdefault(relationship.source, []).append(relationship)
        incident.setdefault(relationship.target, []).append(relationship)

    for hero_slug in sorted(hero_slugs):
        if degrees.get(hero_slug, 0) >= minimum_neighbors:
            continue

        candidates = sorted(
            incident.get(hero_slug, []),
            key=lambda item: (
                -item.baseline_adjusted_delta,
                -item.sample_size,
                item.source,
                item.target,
            ),
        )

        for relationship in candidates:
            pair_key = tuple(sorted((relationship.source, relationship.target)))
            if pair_key in selected_by_pair:
                continue

            selected_by_pair[pair_key] = relationship
            degrees[relationship.source] = degrees.get(relationship.source, 0) + 1
            degrees[relationship.target] = degrees.get(relationship.target, 0) + 1

            if degrees.get(hero_slug, 0) >= minimum_neighbors:
                break

    return sorted(
        selected_by_pair.values(),
        key=lambda item: (
            -item.baseline_adjusted_delta,
            -item.sample_size,
            item.source,
            item.target,
        ),
    )


def _layout_edges(
    relationships: list[RankedRelationship],
) -> list[WeightedEdge]:
    if not relationships:
        return []

    scores = [relationship.ranking_score for relationship in relationships]
    low = min(scores)
    high = max(scores)
    span = high - low

    return [
        WeightedEdge(
            relationship.source,
            relationship.target,
            1.0
            if span <= 1e-12
            else 0.25 + (relationship.ranking_score - low) / span * 0.75,
        )
        for relationship in relationships
    ]


def _iso_from_epoch(epoch: int) -> str:
    return (
        datetime.fromtimestamp(epoch, tz=timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


STRATZ_SETTLEMENT_SECONDS = 2 * 60 * 60
STRATZ_CANDIDATE_LIMIT = 600
STRATZ_COLLECTION_MODE = "complete-intervals-bulk"
STRATZ_HISTORY_KEY = "stratzImmortalHistory"


def _stratz_candidates(
    predicate: str, limit: int, *, scope: PatchScope, logger: logging.Logger,
) -> list[tuple[int, int]]:
    sql = f"""
SELECT match_id, start_time FROM public_matches
WHERE avg_rank_tier = 75
  AND {predicate}
  AND game_mode = {scope.game_mode} AND lobby_type = {scope.lobby_type}
  AND array_length(radiant_team, 1) = 5 AND array_length(dire_team, 1) = 5
ORDER BY start_time, match_id
LIMIT {limit + 1}
""".strip()
    data = _request_json(_api_url("/explorer", {"sql": sql}), logger=logger, attempts=3)
    rows = data.get("rows") if isinstance(data, dict) else None
    if not isinstance(rows, list) or data.get("err") or data.get("rowCount", len(rows)) != len(rows):
        raise RuntimeError("OpenDota did not return STRATZ candidate rows.")
    candidates: dict[int, int] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise RuntimeError("OpenDota returned invalid STRATZ candidate rows.")
        match_id, started = row.get("match_id"), row.get("start_time")
        if type(match_id) is not int or type(started) is not int or match_id <= 0:
            raise RuntimeError("OpenDota returned invalid STRATZ candidate rows.")
        if match_id in candidates:
            raise RuntimeError("OpenDota returned duplicate STRATZ candidates.")
        candidates[match_id] = started
    return sorted(candidates.items(), key=lambda row: (row[1], row[0]))


def _stratz_cohort_digest(ids: list[int]) -> str:
    # Store only a cohort fingerprint, never individual match IDs in the bundle.
    return hashlib.sha256(json.dumps(sorted(ids), separators=(",", ":")).encode()).hexdigest()


def collect_stratz_history(
    previous: dict[str, Any] | None,
    *,
    end_epoch: int,
    collected_at: str,
    token: str,
    logger: logging.Logger,
    scope: PatchScope,
    recent: bool = False,
    cache_verified: bool = False,
) -> dict[str, Any] | None:
    if previous and previous.get("collectionMode") != STRATZ_COLLECTION_MODE:
        previous = None
    start_epoch = previous["endExclusive"] if previous else scope.start_epoch
    limit = STRATZ_CANDIDATE_LIMIT
    if recent:
        if previous is not None:
            raise ValueError("A recent interval cannot advance a historical checkpoint.")
        # Indexing can take hours. Sample a settled three-hour interval,
        # clipped to the current patch and still inside the 36-hour freshness rule.
        start_epoch = max(start_epoch, end_epoch // 10800 * 10800 - 18 * 3600)
    # The scan frontier can advance over explicitly recorded unresolved cohorts.
    # No unresolved historical cohort is ever described as a complete sample.
    queued = [list(row) for row in (previous.get("pendingSeconds", []) if previous else [])]
    if start_epoch >= end_epoch and not queued:
        return previous

    requested_end = end_epoch
    end_epoch = max(start_epoch, min(end_epoch, start_epoch + 10800))
    version = game_version_id(scope.patch, token)
    if previous and previous["gameVersionId"] != version:
        raise RuntimeError("STRATZ game version changed without a patch change.")

    totals = {
        (first, second): (games, wins)
        for first, second, games, wins in (previous["pairs"] if previous else [])
    }
    accepted = classified = processed = pending = 0
    deferred = False
    deadline = time.monotonic() + 15 * 60

    def lookup(ids: list[int]) -> dict:
        def fetch(batch):
            matches = fetch_matches(batch, token)
            returned_ids = [match.get("id") for match in matches]
            if len(returned_ids) != len(batch) or set(returned_ids) != set(batch):
                raise RuntimeError("STRATZ did not return the complete candidate interval.")
            return verified_immortal_pairs(matches, version)

        if cache_verified:
            return {key: PairCount(*values) for key, values in verified_counts(ids, version, fetch).items()}
        return fetch(ids)

    def merge(counts: dict, size: int) -> None:
        nonlocal accepted, classified
        accepted += sum(pair.matches for pair in counts.values()) // 25
        classified += size
        for (_, first, second), pair in counts.items():
            games, wins = totals.get((first, second), (0, 0))
            totals[(first, second)] = (games + pair.matches, wins + pair.first_wins)

    # Retry a bounded, rotating set of pending whole seconds first. Rediscover
    # their exact cohort and fail closed if OpenDota changed it. Counts are added
    # only when the entire cohort is verified, so retries cannot double count.
    if queued:
        retry = []
        retry_size = 0
        for cohort in queued[:16]:
            if retry_size + cohort[1] > STRATZ_CANDIDATE_LIMIT:
                break
            retry.append(cohort)
            retry_size += cohort[1]
        seconds = ", ".join(str(row[0]) for row in retry)
        rows = _stratz_candidates(
            f"start_time IN ({seconds})", retry_size,
            scope=scope, logger=logger,
        )
        log_event(logger, "stratz_pending_retry_start", cohorts=len(retry), queuedCohorts=len(queued))
        for cohort in retry:
            if time.monotonic() >= deadline:
                deferred = True
                break
            second, size, digest = cohort
            ids = [match_id for match_id, started in rows if started == second]
            if len(ids) != size or _stratz_cohort_digest(ids) != digest:
                log_event(logger, "stratz_pending_cohort_changed", level=logging.WARNING, second=second)
            else:
                try:
                    counts = lookup(ids)
                except IncompleteMatch:
                    pass
                except (RuntimeError, OSError, sqlite3.Error, ValueError, TypeError) as exc:
                    deferred = True
                    log_event(logger, "stratz_interval_deferred", level=logging.WARNING, detail=str(exc))
                    break
                else:
                    merge(counts, size)
                    queued.remove(cohort)
                    continue
            queued.remove(cohort)
            queued.append(cohort)

    ordered = []
    if not deferred and start_epoch < end_epoch and time.monotonic() < deadline:
        try:
            ordered = [
                (match_id, started) for match_id, started in _stratz_candidates(
                    f"start_time >= {start_epoch} AND start_time < {end_epoch}", limit,
                    scope=scope, logger=logger,
                ) if start_epoch <= started < end_epoch
            ]
        except (RuntimeError, OSError, ValueError, TypeError) as exc:
            if not classified:
                raise
            # Retain cohorts resolved earlier in this run if the next
            # discovery request fails, without advancing the scan frontier.
            end_epoch = start_epoch
            deferred = True
            log_event(logger, "stratz_interval_deferred", level=logging.WARNING, detail=str(exc))
        if len(ordered) > limit:
            end_epoch = ordered[limit][1]
            if end_epoch <= start_epoch:
                raise RuntimeError("Too many candidates in one second; checkpoint unchanged.")
            ordered = [(match_id, started) for match_id, started in ordered if started < end_epoch]
    elif start_epoch < end_epoch:
        end_epoch = start_epoch
        deferred = True

    if not ordered and not deferred:
        log_event(logger, "stratz_no_candidates", level=logging.WARNING)
        if recent:
            return None

    log_event(logger, "stratz_collection_start", recent=recent, candidateCount=len(ordered),
              queuedCohorts=len(queued))
    next_progress = 25
    retried_classifications = classified
    while processed < len(ordered):
        if processed and time.monotonic() >= deadline:
            if recent:
                raise RuntimeError("Recent STRATZ sample timed out. Resume from cache.")
            end_epoch = ordered[processed][1]
            break
        stop = processed + 1
        while not recent and stop < len(ordered) and ordered[stop - 1][1] == ordered[stop][1]:
            stop += 1
        ids = [match_id for match_id, _ in ordered[processed:stop]]
        try:
            counts = lookup(ids)
        except IncompleteMatch:
            if recent:
                pending += len(ids)
            else:
                queued.append([ordered[processed][1], len(ids), _stratz_cohort_digest(ids)])
        except (RuntimeError, OSError, sqlite3.Error, ValueError, TypeError) as exc:
            if recent or (not processed and not classified):
                raise
            end_epoch = ordered[processed][1]
            deferred = True
            log_event(logger, "stratz_interval_deferred", level=logging.WARNING, detail=str(exc))
            break
        else:
            merge(counts, len(ids))
        processed = stop
        if processed >= next_progress or processed == len(ordered):
            log_event(logger, "stratz_collection_progress", recent=recent,
                      processed=processed, total=len(ordered), verified=classified - retried_classifications,
                      retriedClassifications=retried_classifications, immortalMatches=accepted, pending=pending if recent else sum(row[1] for row in queued))
            next_progress = (processed // 25 + 1) * 25

    total_matches = (previous["matchCount"] if previous else 0) + accepted
    pending_count = pending if recent else sum(row[1] for row in queued)
    # Report completeness separately from the forward scan frontier.
    complete_through = min([end_epoch] + [row[0] for row in queued])
    backlog = max(0, requested_end - complete_through)
    log_event(
        logger, "stratz_sample_checked" if recent else "stratz_history_updated",
        candidateCount=processed if recent else classified,
        returnedMatchCount=classified, pendingCount=pending_count,
        newImmortalMatches=accepted, totalImmortalMatches=total_matches,
        processedThrough=_iso_from_epoch(end_epoch), completeThrough=_iso_from_epoch(complete_through),
        scanBacklogSeconds=max(0, requested_end - end_epoch), backlogSeconds=backlog,
    )
    return {
        "patch": scope.patch,
        "gameVersionId": version,
        "collectionMode": "recent-interval" if recent else STRATZ_COLLECTION_MODE,
        "pendingCount": pending_count,
        "pendingSeconds": queued,
        "deferred": deferred,
        "indexing": bool(queued),
        "candidateCount": (previous.get("candidateCount", 0) if previous else 0) + (processed if recent else classified),
        "backlogSeconds": backlog,
        "scanBacklogSeconds": max(0, requested_end - end_epoch),
        "start": previous["start"] if previous else start_epoch,
        "endExclusive": end_epoch,
        "collectedAt": collected_at,
        "matchCount": total_matches,
        "pairs": [
            [first, second, games, wins]
            for (first, second), (games, wins) in sorted(totals.items())
        ],
    }


def project_stratz_history(
    payload: dict[str, Any], hero_map: dict[int, str], history: dict[str, Any],
) -> int:
    ids_by_slug = {slug: hero_id for hero_id, slug in hero_map.items()}
    totals = {
        (first, second): (games, wins)
        for first, second, games, wins in history["pairs"]
    }
    evidence = []
    scope = {
        "patch": history["patch"],
        "rankScope": "immortal",
        "matchPopulation": "ranked_all_draft_5v5",
        "observationWindowStart": _iso_from_epoch(history["start"]),
        "observationWindowEndExclusive": _iso_from_epoch(history["endExclusive"]),
    }
    provenance = {
        "sourceUrl": "https://stratz.com/api",
        "queryScope": (
            (f"recent OpenDota medal-75 sample; pending={history.get('pendingCount', 0)}; " if history.get("collectionMode") == "recent-interval"
             else "cumulative OpenDota medal-75 candidates; " if history.get("collectionMode") == STRATZ_COLLECTION_MODE
             else "legacy OpenDota medal-75 hash sample; ") +
            "STRATZ ranked All Draft;"
            f" rank=80; bracket=8; gameVersionId={history['gameVersionId']}"
        ),
        "collectedAt": history["collectedAt"],
    }
    for row in payload["relationships"]:
        source, target = row["sourceSlug"], row["targetSlug"]
        source_id, target_id = ids_by_slug[source], ids_by_slug[target]
        first, second = sorted((source_id, target_id))
        pair = totals.get((first, second))
        if pair is None:
            continue
        games, first_wins = pair
        wins = first_wins if source_id == first else games - first_wins
        evidence.append({
            "id": f"stratz-immortal-{source}--{target}",
            "provider": "STRATZ",
            "sourceSlug": source,
            "targetSlug": target,
            "sourceWinRate": wins / games,
            "sampleSize": games,
            "scope": scope,
            "provenance": provenance,
        })
    if history.get("collectionMode") == "recent-interval":
        payload["stratzRecentInterval"] = history
    else:
        payload[STRATZ_HISTORY_KEY] = history
    # Keep a resumable aggregate, but never display an obsolete window.
    headline_end = payload.get("scope", {}).get("observationWindowEndExclusive")
    if (
        (history.get("collectionMode") == STRATZ_COLLECTION_MODE and history.get("pendingCount", 0))
        or (headline_end and datetime.fromisoformat(headline_end).timestamp() - history["endExclusive"] > 36 * 3600)
    ):
        evidence = []
    replace_stratz_evidence(payload, evidence)
    return len(evidence)


def read_stratz_history(
    payload: dict[str, Any], end_epoch: int, *, scope: PatchScope,
) -> dict[str, Any] | None:
    history = payload.get(STRATZ_HISTORY_KEY)
    if (
        isinstance(history, dict)
        and history.get("patch") == scope.patch
        and type(history.get("start")) is int
        and history["start"] >= scope.start_epoch
        and type(history.get("endExclusive")) is int
        and history["start"] < history["endExclusive"] <= end_epoch
        and type(history.get("gameVersionId")) is int and history["gameVersionId"] > 0
        and type(history.get("matchCount")) is int and history["matchCount"] >= 0
        and isinstance(history.get("pairs"), list)
        and isinstance(history.get("collectedAt"), str)
    ):
        seen = set()
        total = 0
        for row in history["pairs"]:
            if not isinstance(row, list) or len(row) != 4 or any(type(v) is not int for v in row):
                return None
            first, second, games, wins = row
            if (not 0 < first < second or (first, second) in seen or
                    not 0 <= wins <= games or not 0 < games <= history["matchCount"]):
                return None
            seen.add((first, second))
            total += games
        if total != 25 * history["matchCount"]:
            return None
        if history.get("collectionMode") == STRATZ_COLLECTION_MODE and (
            history["start"] != scope.start_epoch or type(history.get("candidateCount")) is not int
            or history["candidateCount"] < history["matchCount"]
        ):
            return None
        pending_seconds = history.get("pendingSeconds", [])
        if not isinstance(pending_seconds, list):
            return None
        pending_total = 0
        seen_seconds = set()
        for row in pending_seconds:
            if (
                not isinstance(row, list) or len(row) != 3
                or type(row[0]) is not int or not history["start"] <= row[0] < history["endExclusive"]
                or row[0] in seen_seconds or type(row[1]) is not int or not 0 < row[1] <= STRATZ_CANDIDATE_LIMIT
                or not isinstance(row[2], str) or len(row[2]) != 64
                or any(c not in "0123456789abcdef" for c in row[2])
            ):
                return None
            seen_seconds.add(row[0])
            pending_total += row[1]
        if history.get("pendingCount", 0) != pending_total:
            return None
        try:
            if datetime.fromisoformat(history["collectedAt"]).tzinfo is None:
                return None
        except ValueError:
            return None
        return history
    return None


def add_stratz_evidence(
    payload: dict[str, Any],
    hero_map: dict[int, str],
    *,
    end_epoch: int,
    collected_at: str,
    token: str,
    logger: logging.Logger,
    scope: PatchScope,
) -> int:
    try:
        history = collect_stratz_history(
            read_stratz_history(payload, end_epoch, scope=scope),
            end_epoch=end_epoch - STRATZ_SETTLEMENT_SECONDS,
            collected_at=collected_at, token=token, logger=logger, scope=scope, cache_verified=True,
        )
    except IncompleteMatch:
        history = None
    else:
        if not history:
            return 0
        count = project_stratz_history(payload, hero_map, history)
        if not history.get("pendingCount", 0) and end_epoch - history["endExclusive"] <= 36 * 3600:
            payload.pop("stratzRecentInterval", None)
            return count
        if history.get("deferred"):
            return count
    # The contiguous backfill may be weeks behind. Show only a separate,
    # precisely dated settled interval, never add its counts to the backfill.
    recent = collect_stratz_history(
        None, end_epoch=end_epoch - STRATZ_SETTLEMENT_SECONDS, recent=True,
        collected_at=collected_at, token=token, logger=logger, scope=scope, cache_verified=True,
    )
    if recent and (not history or recent["gameVersionId"] == history["gameVersionId"]):
        log_event(logger, "stratz_recent_interval", candidateCount=recent["candidateCount"],
                  matchCount=recent["matchCount"], start=recent["start"], end=recent["endExclusive"])
        return project_stratz_history(payload, hero_map, recent)
    return 0


def replace_stratz_evidence(
    payload: dict[str, Any], evidence: list[dict[str, Any]]
) -> None:
    observations = [
        row for row in payload.get("evidenceObservations", [])
        if row["provider"] != "STRATZ"
    ]
    observations.extend(evidence)
    payload["evidenceObservations"] = observations
    payload["coverage"]["immortalEvidenceCount"] = len(observations)


def read_previous_bundle(repo_root: Path) -> dict[str, Any]:
    try:
        previous = json.loads(
            (repo_root / "public" / "data" / "current-matchups.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return {}
    return previous if isinstance(previous, dict) else {}


def previous_stratz_evidence(
    repo_root: Path, payload: dict[str, Any], end_epoch: int, *, scope: PatchScope,
) -> list[dict[str, Any]]:
    previous = read_previous_bundle(repo_root)
    if previous.get("patch") != payload["patch"]:
        return []
    observations = previous.get("evidenceObservations", [])
    if not isinstance(observations, list):
        return []
    directions = {
        (row["sourceSlug"], row["targetSlug"]) for row in payload["relationships"]
    }
    retained = []
    cutoff = max(scope.start_epoch, end_epoch - 36 * 60 * 60)
    for row in observations:
        if not isinstance(row, dict) or row.get("provider") != "STRATZ":
            continue
        if (row.get("sourceSlug"), row.get("targetSlug")) not in directions:
            continue
        try:
            scope = row["scope"]
            observed_end = datetime.fromisoformat(scope["observationWindowEndExclusive"])
            observed_epoch = observed_end.timestamp() if observed_end.tzinfo else 0
            if scope["patch"] == payload["patch"] and scope["rankScope"] == "immortal" and cutoff <= observed_epoch <= end_epoch:
                retained.append(row)
        except (KeyError, TypeError, ValueError):
            continue
    return retained


def generate(
    repo_root: Path,
    *,
    now: datetime | None = None,
    logger: logging.Logger,
    stratz_token: str = "",
    scope: PatchScope,
) -> dict[str, Any]:
    generated_at = now or datetime.now(timezone.utc)
    end_epoch = generation_end_epoch(generated_at)
    if end_epoch <= scope.start_epoch:
        raise RuntimeError("Current-patch observation window is empty")

    log_event(
        logger,
        "generation_start",
        patch=scope.patch,
        windowStart=scope.start_iso,
        windowEnd=_iso_from_epoch(end_epoch),
        rankScope=scope.rank_scope,
        minimumSample=scope.minimum_sample,
        layoutFallbackMinimumSample=scope.layout_fallback_minimum_sample,
    )

    catalog_slugs = _load_catalog(repo_root)
    hero_map = _load_opendota_hero_map(repo_root, catalog_slugs)
    rows = _fetch_pair_rows(end_epoch, logger=logger, scope=scope)
    if not rows:
        raise RuntimeError("OpenDota returned no primary observations")
    for row in rows:
        if (any(type(row.get(key)) is not int or row[key] <= 0
                for key in ("radiant_hero_id", "dire_hero_id", "matches"))
                or row["radiant_hero_id"] == row["dire_hero_id"]):
            raise RuntimeError("Malformed OpenDota matchup identity or sample size")
        games, wins = row.get("immortal_matches"), row.get("immortal_radiant_wins")
        if (type(games) is not int or type(wins) is not int or not 0 <= wins <= games <= row["matches"]
                or type(row.get("radiant_wins")) is not int
                or not 0 <= row["radiant_wins"] - wins <= row["matches"] - games):
            raise RuntimeError("Invalid OpenDota Immortal subset")
    unknown = sorted({row[key] for row in rows
                      for key in ("radiant_hero_id", "dire_hero_id")} - hero_map.keys())
    if unknown:
        raise RuntimeError(f"OpenDota returned unregistered hero IDs: {unknown}; synchronize roster before publishing")
    pairs = _normalize_pairs(rows, hero_map)
    rank_pairs = _normalize_rank_pairs(rows, hero_map)
    immortal_pairs = _normalize_immortal_pairs(rows, hero_map)
    totals = hero_totals(pairs)
    ranked = rank_relationships(
        pairs,
        minimum_sample=scope.minimum_sample,
    )
    layout_candidates = rank_relationships(
        pairs,
        minimum_sample=scope.minimum_sample,
        confidence_z=0.0,
    )
    layout_relationships = _select_layout_relationships(layout_candidates)
    layout_fallback_candidates = rank_relationships(
        pairs,
        minimum_sample=scope.layout_fallback_minimum_sample,
        confidence_z=0.0,
    )
    layout_relationships = _ensure_layout_neighbors(
        layout_relationships,
        layout_fallback_candidates,
        catalog_slugs,
    )
    weighted_edges = _layout_edges(layout_relationships)
    positions = compute_layout(catalog_slugs, weighted_edges)
    positions = spread_layout_positions(
        positions, max_nearest_distance=MAX_LAYOUT_NEAREST_DISTANCE
    )
    metrics = layout_metrics(positions, weighted_edges)
    # Layout-only edges may use 100+ observations. Never create an edge for an
    # unobserved hero just to meet a coverage target.
    eligible = {slug for edge in layout_fallback_candidates for slug in (edge.source, edge.target)}
    covered = {slug for edge in layout_relationships for slug in (edge.source, edge.target)}
    if eligible != covered:
        raise RuntimeError("Layout omitted heroes with eligible matchup evidence")
    metrics["heroesWithoutLayoutEvidence"] = sorted(catalog_slugs - eligible)

    qualifying_pair_count = sum(
        1 for pair in pairs if pair.matches >= scope.minimum_sample
    )

    log_event(
        logger,
        "ranking_complete",
        rawPairCount=len(pairs),
        qualifyingPairCount=qualifying_pair_count,
        rankedRelationshipCount=len(ranked),
        layoutRelationshipCount=len(layout_relationships),
    )
    log_event(logger, "layout_complete", **metrics)

    hero_stats = {}
    for slug in sorted(catalog_slugs):
        total = totals.get(slug)
        if total is None or total.games <= 0:
            hero_stats[slug] = None
            continue
        if total.games % 5 != 0:
            raise RuntimeError(
                f"Hero {slug} pair-observation count is not divisible by five: "
                f"{total.games}"
            )
        hero_stats[slug] = {
            "overallWinRate": total.wins / total.games,
            "pairObservationGames": total.games,
            "matchCount": total.games // 5,
        }

    relationships = [
        {
            "sourceSlug": item.source,
            "targetSlug": item.target,
            "sourceWinRate": item.source_win_rate,
            "sampleSize": item.sample_size,
            "sourceBaseline": item.source_baseline,
            "targetBaseline": item.target_baseline,
            "expectedWinRate": item.expected_win_rate,
            "baselineAdjustedDelta": item.baseline_adjusted_delta,
            "standardError": item.standard_error,
            "rankingScore": item.ranking_score,
            "source": "OpenDota",
            "rankWinRates": _rank_win_rates(item, rank_pairs),
        }
        for item in ranked
    ]

    generated_at_iso = (
        generated_at.astimezone(timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )
    observation_end_iso = _iso_from_epoch(end_epoch)
    immortal_by_pair = {
        (pair.first_slug, pair.second_slug): pair for pair in immortal_pairs
    }
    evidence_observations: list[dict[str, Any]] = []

    for item in ranked:
        first_slug, second_slug = sorted((item.source, item.target))
        pair = immortal_by_pair.get((first_slug, second_slug))
        if pair is None or pair.matches <= 0:
            continue

        source_wins = (
            pair.first_wins
            if item.source == pair.first_slug
            else pair.matches - pair.first_wins
        )
        evidence_observations.append(
            {
                "id": f"opendota-immortal-{item.source}--{item.target}",
                "provider": "OpenDota",
                "sourceSlug": item.source,
                "targetSlug": item.target,
                "sourceWinRate": source_wins / pair.matches,
                "sampleSize": pair.matches,
                "scope": {
                    "patch": scope.patch,
                    "rankScope": "immortal",
                    "matchPopulation": "ranked_all_draft_5v5",
                    "observationWindowStart": scope.start_iso,
                    "observationWindowEndExclusive": observation_end_iso,
                },
                "provenance": {
                    "sourceUrl": "https://www.opendota.com/",
                    "queryScope": (
                        "public_matches:"
                        f"avg_rank_tier>={scope.immortal_avg_rank_tier_min}:"
                        f"game_mode={scope.game_mode}:"
                        f"lobby_type={scope.lobby_type}"
                    ),
                    "collectedAt": generated_at_iso,
                },
            }
        )

    payload = {
        "schemaVersion": 2,
        "kind": "current-production-matchups",
        "patch": scope.patch,
        "generatedAt": generated_at_iso,
        "scope": {
            "rankScope": scope.rank_scope,
            "rankLabel": "Ancient+",
            "minimumSample": scope.minimum_sample,
            "maxVisiblePerDirection": scope.max_visible_per_direction,
            "openDotaAvgRankTierMin": scope.avg_rank_tier_min,
            "gameMode": scope.game_mode,
            "lobbyType": scope.lobby_type,
            "observationWindowStart": scope.start_iso,
            "observationWindowEndExclusive": observation_end_iso,
        },
        "provenance": {
            "headlineSource": "OpenDota",
            "endpoint": "/api/explorer",
            "sourceUrl": "https://www.opendota.com/",
            "queryMode": "public_matches",
            "secondarySources": [
                "STRATZ",
                "DOTABUFF",
                "Dota2ProTracker",
            ],
        },
        "method": {
            "ranking": "baseline-adjusted one-sided 95% lower confidence bound",
            "confidenceZ": 1.645,
            "expectedWinRate": "0.5 + (sourceBaseline - targetBaseline) / 2",
            "displayedStatistic": "raw source-hero matchup win rate",
        },
        "coverage": {
            "catalogHeroCount": len(catalog_slugs),
            "mappedHeroCount": len(hero_map),
            "rawPairCount": len(pairs),
            "qualifyingPairCount": qualifying_pair_count,
            "rankedRelationshipCount": len(ranked),
            "layoutRelationshipCount": len(layout_relationships),
            "immortalEvidenceCount": len(evidence_observations),
        },
        "layoutMetrics": metrics,
        "heroStats": hero_stats,
        "relationships": relationships,
        "evidenceObservations": evidence_observations,
        "positions": {
            slug: {"x": x, "y": y}
            for slug, (x, y) in sorted(positions.items())
        },
    }

    prior = read_previous_bundle(repo_root)
    history = read_stratz_history(prior, end_epoch, scope=scope)
    if prior.get(STRATZ_HISTORY_KEY) and not history and prior.get("patch") == scope.patch:
        log_event(logger, "stratz_invalid_checkpoint_rebuild", level=logging.WARNING)
    if history:
        project_stratz_history(payload, hero_map, history)
    if stratz_token:
        try:
            add_stratz_evidence(
                payload, hero_map, end_epoch=end_epoch,
                collected_at=generated_at_iso, token=stratz_token, logger=logger, scope=scope,
            )
        except (RuntimeError, OSError, sqlite3.Error, ValueError, TypeError) as exc:
            if prior.get("patch") == scope.patch and not any(
                row["provider"] == "STRATZ" for row in payload["evidenceObservations"]
            ):
                retained = previous_stratz_evidence(repo_root, payload, end_epoch, scope=scope)
                replace_stratz_evidence(payload, retained)
            log_event(
                logger, "stratz_evidence_unavailable", level=logging.WARNING,
                detail=str(exc),
                retainedEvidenceCount=sum(
                    row["provider"] == "STRATZ" for row in payload["evidenceObservations"]
                ),
            )

    if prior.get("patch") == scope.patch and not any(
        row["provider"] == "STRATZ" for row in payload["evidenceObservations"]
    ):
        replace_stratz_evidence(payload, previous_stratz_evidence(repo_root, payload, end_epoch, scope=scope))

    if not payload["evidenceObservations"]:
        log_event(
            logger,
            "immortal_evidence_empty",
            level=logging.WARNING,
            reason=(
                "no_ranked_pair_overlap" if immortal_pairs else "no_immortal_pairs"
            ),
            immortalPairCount=len(immortal_pairs),
            rankedRelationshipCount=len(ranked),
            avgRankTierMin=scope.immortal_avg_rank_tier_min,
            windowStart=scope.start_iso,
            windowEnd=observation_end_iso,
        )

    log_event(
        logger,
        "generation_complete",
        patch=scope.patch,
        relationshipCount=len(relationships),
        generatedAt=payload["generatedAt"],
    )
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate the current DotaGraph production matchup bundle"
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("public/data/current-matchups.json"),
    )
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--check-scope", action="store_true", help="Verify the generated patch before merging")
    args = parser.parse_args()

    logger = configure_logging(verbose=args.verbose)
    repo_root = Path(__file__).resolve().parents[2]
    output_path = args.output
    if not output_path.is_absolute():
        output_path = repo_root / output_path

    try:
        previous = scope_from_snapshot(read_previous_bundle(repo_root))
        now = datetime.now(timezone.utc)
        scope = resolve_release_scope(
            _request_json(PATCH_REGISTRY_URL, logger=logger, attempts=3),
            _request_json(VALVE_PATCH_LIST_URL, logger=logger, attempts=3),
            previous=previous, now=now,
        )
        log_event(logger, "patch_resolved", patch=scope.patch, windowStart=scope.start_iso)
        if args.check_scope:
            if scope != previous:
                raise RuntimeError("Patch changed during validation; regenerate before merging.")
            return
        payload = generate(
            repo_root, now=now, logger=logger,
            stratz_token=os.getenv("STRATZ_API_TOKEN", "").strip(), scope=scope,
        )
        confirmed = resolve_release_scope(
            _request_json(PATCH_REGISTRY_URL, logger=logger, attempts=3),
            _request_json(VALVE_PATCH_LIST_URL, logger=logger, attempts=3),
            previous=scope, now=datetime.now(timezone.utc),
        )
        if confirmed != scope:
            raise RuntimeError("Patch changed during generation; discard mixed snapshot and retry.")
        if not payload.get("relationships"):
            raise RuntimeError("No reliable matchups yet. Retain the previous snapshot and retry.")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = output_path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary.replace(output_path)
        log_event(
            logger,
            "output_written",
            path=str(output_path),
            bytes=output_path.stat().st_size,
        )
    except Exception:
        logger.exception("generation_failed")
        raise


if __name__ == "__main__":
    main()
