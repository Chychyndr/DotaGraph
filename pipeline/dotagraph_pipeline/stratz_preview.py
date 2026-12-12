"""Fetch a bounded STRATZ sample and count opposing hero pairs by patch."""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
import json
import os
import re
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener


ENDPOINT = "https://api.stratz.com/graphql"
MAX_MATCH_IDS = 20
MATCH_BATCH_SIZE = 100
IMMORTAL_RANK = 80
IMMORTAL_BRACKET = 8
RANK_FIELDS = "actualRank averageRank rank bracket"
MATCH_FIELDS = f"""
    id gameVersionId gameMode lobbyType didRadiantWin {RANK_FIELDS}
    players {{ heroId isRadiant }}
"""


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class StratzNetworkDenied(RuntimeError):
    """STRATZ refused the request based on its originating network."""


def forbidden_hint(error: HTTPError) -> str:
    if error.headers.get("cf-mitigated") == "challenge":
        return "Cloudflare challenge."
    # The repository logs are public. Report known error words only, never
    # the response text, authorization header, or reflected request values.
    safe_words = set(
        "access account address api authentication authorization blocked "
        "cloudflare denied disabled expired forbidden host invalid ip key "
        "limit missing network permission policy proxy rate restricted "
        "secret token unauthorized user agent required request origin "
        "not allowed plan subscription whitelisted allowlisted".split()
    )
    body = error.read(2048).decode("utf-8", errors="replace").lower() if error.fp else ""
    words = re.findall(r"[a-z]+", body)
    hint = " ".join(word for word in words if word in safe_words)[:160]
    return f"Provider hint: {hint}." if hint else "No recognized reason in the response."


def retry_after_seconds(header: str | None) -> float:
    """Parse both forms of HTTP Retry-After. Defer on unusable hints."""
    if not header:
        return 0
    value = header.strip()
    if value.isascii() and value.isdecimal():
        return float(value)
    try:
        retry_at = parsedate_to_datetime(value)
        if retry_at.tzinfo is not None:
            return max(0, retry_at.timestamp() - time.time())
    except (ValueError, TypeError, OverflowError):
        pass
    raise RuntimeError("Invalid Retry-After header; defer until the next run.")


def query_stratz(selection: str, token: str) -> dict:
    if not token:
        raise ValueError("STRATZ_API_TOKEN is missing.")
    request = Request(
        ENDPOINT,
        data=json.dumps({"query": "{ " + selection + " }"}).encode(),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "STRATZ_API",
        },
    )
    opener = build_opener(NoRedirects())
    for attempt in range(3):
        try:
            with opener.open(request, timeout=20) as response:
                payload = json.load(response)
            break
        except HTTPError as exc:
            message = f"STRATZ returned HTTP {exc.code}."
            if exc.code == 403:
                hint = forbidden_hint(exc)
                message += " " + hint
                if hint == "Cloudflare challenge." or re.search(r"\bip\b", hint):
                    raise StratzNetworkDenied(message) from None
            if attempt == 2 or (exc.code != 429 and not 500 <= exc.code < 600):
                raise RuntimeError(message) from None
            delay = retry_after_seconds(exc.headers.get("Retry-After"))
            if exc.code == 429:
                delay = max(delay, 60)
            if delay > 60:
                raise RuntimeError("STRATZ requested a later retry; checkpoint unchanged.") from None
            time.sleep(max(delay, 2 ** (attempt + 1)))
        except (URLError, TimeoutError, ConnectionError):
            if attempt == 2:
                raise RuntimeError("STRATZ request timed out or failed to connect.") from None
            time.sleep(2 ** (attempt + 1))
        except ValueError:
            raise RuntimeError("STRATZ returned invalid JSON.") from None
    if not isinstance(payload, dict):
        raise RuntimeError("STRATZ returned a malformed GraphQL response.")
    if payload.get("errors"):
        stage = "version lookup" if selection.startswith("constants") else "match lookup"
        # Provider messages can contain request values. Emit fixed categories only.
        errors = str(payload["errors"]).lower()
        reason = "unclassified provider error"
        for pattern, category in (
            (r"rate limit|quota|too many requests", "rate limit"),
            (r"complexity|query cost|too many ids", "query limit"),
            (r"cannot query|unknown field|validation|does not exist", "schema mismatch"),
            (r"authoriz|forbidden|token|authentication", "access denied"),
            (r"timeout|timed out|internal server", "temporary server failure"),
        ):
            if re.search(pattern, errors):
                reason = category
                break
        raise RuntimeError(f"STRATZ rejected {stage} ({reason}); checkpoint unchanged.")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise RuntimeError("STRATZ response has no data object.")
    return data


def fetch_matches(ids: list[int], token: str, *, rank_only: bool = False) -> list[dict]:
    if not ids or any(type(match_id) is not int or match_id <= 0 for match_id in ids):
        raise ValueError("Provide positive match IDs.")
    unique_ids = list(dict.fromkeys(ids))
    if rank_only:
        # Keep the small diagnostic query independent of bulk collection.
        matches = []
        for match_id in unique_ids:
            data = query_stratz(f"match(id: {match_id}) {{ {RANK_FIELDS} }}", token)
            row = data.get("match")
            if not isinstance(row, dict):
                raise RuntimeError("STRATZ returned an invalid rank probe.")
            matches.append(row)
        return matches

    matches = []
    for offset in range(0, len(unique_ids), MATCH_BATCH_SIZE):
        if offset:
            time.sleep(1)
        batch = unique_ids[offset:offset + MATCH_BATCH_SIZE]
        data = query_stratz(
            f"matches(ids: {json.dumps(batch)}) {{ {MATCH_FIELDS} }}", token,
        )
        rows = data.get("matches")
        if not isinstance(rows, list):
            raise RuntimeError("STRATZ returned an invalid match batch.")
        expected = set(batch)
        seen: set[int] = set()
        for row in rows:
            if not isinstance(row, dict):
                raise RuntimeError("STRATZ omitted a requested match; checkpoint unchanged.")
            match_id = row.get("id")
            if type(match_id) is not int or match_id not in expected or match_id in seen:
                raise RuntimeError("STRATZ returned duplicate or unrequested match IDs.")
            seen.add(match_id)
        if seen != expected:
            raise RuntimeError("STRATZ omitted requested matches; checkpoint unchanged.")
        matches.extend(rows)
    return matches


def game_version_id(patch: str, token: str) -> int:
    data = query_stratz("constants { gameVersions { id name } }", token)
    constants = data.get("constants")
    versions = constants.get("gameVersions") if isinstance(constants, dict) else None
    if isinstance(versions, list):
        exact = [row.get("id") for row in versions if isinstance(row, dict) and row.get("name") == patch]
        if exact:
            if (len(exact) != 1 or type(exact[0]) is not int or exact[0] <= 0
                    or any(isinstance(row, dict) and row.get("id") == exact[0] and row.get("name") != patch
                           for row in versions)):
                raise RuntimeError("Ambiguous STRATZ game version; checkpoint unchanged.")
            return exact[0]
    # Report only validated public patch identifiers, never the API response or token.
    available = []
    if isinstance(versions, list):
        for row in versions:
            name = row.get("name") if isinstance(row, dict) else None
            if isinstance(name, str) and re.fullmatch(r"[0-9]+\.[0-9]+[a-z]?", name):
                available.append(name)
    recent = sorted(set(available), key=lambda name: (
        int(name.split(".")[0]), int(re.match(r"[0-9]+", name.split(".")[1]).group()), name
    ))[-8:]
    raise RuntimeError(
        f"STRATZ did not resolve game version {patch}. "
        f"Recent recognized versions: {', '.join(recent) or 'none'}."
    )


@dataclass
class PairCount:
    matches: int = 0
    first_wins: int = 0


def aggregate_immortal_pairs(matches: Iterable[dict]) -> dict[tuple[int, int, int], PairCount]:
    pairs: dict[tuple[int, int, int], PairCount] = {}
    seen: set[int] = set()
    for match in matches:
        # Require both rank fields observed in the STRATZ Immortal sample.
        if match.get("rank") != IMMORTAL_RANK or match.get("bracket") != IMMORTAL_BRACKET:
            continue
        if match.get("gameMode") not in (22, "ALL_PICK_RANKED") or match.get("lobbyType") not in (7, "RANKED"):
            continue
        match_id = match.get("id")
        patch_id = match.get("gameVersionId")
        radiant_won = match.get("didRadiantWin")
        players = match.get("players")
        if (
            type(match_id) is not int or match_id <= 0 or match_id in seen
            or type(patch_id) is not int or patch_id <= 0
            or type(radiant_won) is not bool or not isinstance(players, list)
        ):
            continue
        teams: dict[bool, list[int]] = {True: [], False: []}
        for player in players:
            if not isinstance(player, dict):
                continue
            hero_id = player.get("heroId")
            is_radiant = player.get("isRadiant")
            if type(hero_id) is int and hero_id > 0 and type(is_radiant) is bool:
                teams[is_radiant].append(hero_id)
        radiant, dire = teams[True], teams[False]
        if len(players) != 10 or len(radiant) != 5 or len(dire) != 5 or len(set(radiant + dire)) != 10:
            continue
        seen.add(match_id)
        for radiant_hero in radiant:
            for dire_hero in dire:
                first, second = sorted((radiant_hero, dire_hero))
                count = pairs.setdefault((patch_id, first, second), PairCount())
                count.matches += 1
                count.first_wins += int(radiant_won == (first == radiant_hero))
    return pairs


def verified_immortal_pairs(matches: Iterable[dict], version: int) -> dict[tuple[int, int, int], PairCount]:
    eligible = []
    for match in matches:
        patch_id = match.get("gameVersionId")
        if type(patch_id) is not int or patch_id <= 0:
            raise RuntimeError("STRATZ match version is not indexed; checkpoint unchanged.")
        if patch_id != version:
            continue
        rank, bracket = match.get("rank"), match.get("bracket")
        if type(rank) is not int or type(bracket) is not int:
            raise RuntimeError("STRATZ match rank is not indexed; checkpoint unchanged.")
        if rank != IMMORTAL_RANK or bracket != IMMORTAL_BRACKET:
            continue
        mode, lobby = match.get("gameMode"), match.get("lobbyType")
        if mode is None or lobby is None:
            raise RuntimeError("STRATZ match population is not indexed; checkpoint unchanged.")
        if mode not in (22, "ALL_PICK_RANKED") or lobby not in (7, "RANKED"):
            continue
        if not aggregate_immortal_pairs([match]):
            raise RuntimeError("STRATZ match result or teams are incomplete; checkpoint unchanged.")
        eligible.append(match)
    return aggregate_immortal_pairs(eligible)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("match_ids", metavar="MATCH_ID", type=int, nargs="+")
    args = parser.parse_args()
    token = os.environ.get("STRATZ_API_TOKEN", "").strip()
    ids = args.match_ids
    if len(ids) > MAX_MATCH_IDS:
        parser.error(f"Provide at most {MAX_MATCH_IDS} match IDs.")
    try:
        rank_sample = fetch_matches(ids[:1], token, rank_only=True)
        print("Single match rank fields:", json.dumps(rank_sample), flush=True)
        time.sleep(1)
        matches = fetch_matches(ids, token)
    except (ValueError, RuntimeError) as exc:
        raise SystemExit(str(exc)) from None

    pairs = aggregate_immortal_pairs(matches)
    print(json.dumps({
        "requestedMatches": len(set(ids)),
        "returnedMatches": len(matches),
        "brackets": dict(Counter(str(match.get("bracket")) for match in matches)),
        "eligibleMatchCount": sum(pair.matches for pair in pairs.values()) // 25,
        "immortalPairCount": len(pairs),
        "patchIds": sorted({patch_id for patch_id, _, _ in pairs}),
        "pairExamples": [
            {
                "patchId": patch_id,
                "firstHeroId": first,
                "secondHeroId": second,
                "matches": pairs[(patch_id, first, second)].matches,
                "firstWins": pairs[(patch_id, first, second)].first_wins,
            }
            for patch_id, first, second in sorted(pairs)[:5]
        ],
    }, indent=2))


if __name__ == "__main__":
    main()
