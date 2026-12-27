"""Synchronize append-only hero identities from the approved OpenDota registry."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from .generate_current_bundle import _request_json
from .logging_utils import configure_logging

REGISTRY_URL = "https://raw.githubusercontent.com/odota/dotaconstants/master/build/heroes.json"
# The upstream localized name for ID 150 is Bex; Valve's public hero name is Bex & Bogg.
DISPLAY_NAMES = {("bex", "Bex"): "Bex & Bogg", ("ringmaster", "Ring Master"): "Ringmaster"}


def synchronize(catalog: list, mapping: dict, registry: object) -> tuple[list, dict]:
    if not isinstance(registry, dict) or not registry:
        raise ValueError("Invalid OpenDota hero registry")
    old = mapping["heroes"]
    if len(catalog) != len(old) or set(old.values()) != {hero["slug"] for hero in catalog}:
        raise ValueError("Local catalog and hero mapping disagree")
    fresh = {}
    names = {}
    aliases = {}
    portraits = {}
    for key, row in registry.items():
        if not isinstance(row, dict) or not isinstance(key, str) or not key.isdecimal():
            raise ValueError("Malformed OpenDota hero identity")
        hero_id = row.get("id")
        raw_name = row.get("name")
        display = row.get("localized_name")
        if (type(hero_id) is not int or hero_id <= 0 or str(hero_id) != key
                or not isinstance(raw_name, str)
                or not re.fullmatch(r"npc_dota_hero_[a-z0-9_]+", raw_name)
                or not isinstance(display, str) or not display.strip()):
            raise ValueError(f"Malformed OpenDota hero identity: {key}")
        slug = raw_name.removeprefix("npc_dota_hero_")
        if slug in names:
            raise ValueError(f"Duplicate OpenDota hero slug: {slug}")
        fresh[key] = slug
        names[slug] = DISPLAY_NAMES.get((slug, display.strip()), display.strip())
        values = row.get("aliases", [])
        if not isinstance(values, list) or not all(isinstance(v, str) and v.strip() for v in values):
            raise ValueError(f"Malformed search aliases for {slug}")
        if "aliases" in row:
            aliases[slug] = list(dict.fromkeys(v.strip() for v in values))
        if "img" in row:
            image = row["img"]
            match = re.fullmatch(r"/apps/dota2/images/dota_react/heroes/([a-z0-9_]+)\.png(?:\?.*)?", image) if isinstance(image, str) else None
            if not match:
                raise ValueError(f"Unexpected portrait path for {slug}")
            portraits[slug] = match[1]
    if len(set(name.casefold() for name in names.values())) != len(names):
        raise ValueError("Duplicate OpenDota hero display name")
    for key, slug in old.items():
        if fresh.get(key) != slug:
            raise ValueError(f"OpenDota removed or changed existing hero identity: {key} {slug}")
    additions = [key for key in sorted(fresh, key=int) if key not in old]
    updated_catalog = []
    for hero in catalog + [{"slug": fresh[key], "name": names[fresh[key]]} for key in additions]:
        slug = hero["slug"]
        updated = dict(hero, name=names[slug])
        if hero["name"] != updated["name"]:
            # The first display name determines the stable public URL.
            updated["previousNames"] = list(dict.fromkeys([*hero.get("previousNames", []), hero["name"]]))
        if aliases.get(slug):
            updated["aliases"] = aliases[slug]
        elif slug in aliases:
            updated.pop("aliases", None)
        if slug in portraits:
            if portraits[slug] != slug:
                updated["portrait"] = portraits[slug]
            else:
                updated.pop("portrait", None)
        updated_catalog.append(updated)
    if updated_catalog == catalog:
        return catalog, mapping
    updated_map = {**mapping, "capturedAt": datetime.now(timezone.utc).date().isoformat(),
                   "heroes": {**old, **{key: fresh[key] for key in additions}}}
    return updated_catalog, updated_map


def live_registry(logger) -> dict:
    """Combine the two OpenDota releases without replacing richer constants."""
    try:
        constants = _request_json(REGISTRY_URL, logger=logger, attempts=3)
    except RuntimeError:
        logger.warning("Hero constants unavailable, checking the hosted roster")
        constants = {}
    if not isinstance(constants, dict):
        raise ValueError("Invalid OpenDota hero constants")
    try:
        hosted = _request_json("https://api.opendota.com/api/heroes", logger=logger, attempts=2)
    except RuntimeError:
        if not constants:
            raise
        logger.warning("Hosted roster unavailable, using hero constants")
        return constants
    if not isinstance(hosted, list) or not hosted:
        raise ValueError("Invalid hosted OpenDota roster")
    result = dict(constants)
    seen = set()
    for hero in hosted:
        if not isinstance(hero, dict) or type(hero.get("id")) is not int:
            raise ValueError("Malformed hosted OpenDota identity")
        key = str(hero["id"])
        if key in seen or (key in result and (
            not isinstance(result[key], dict) or result[key].get("name") != hero.get("name")
        )):
            raise ValueError(f"Conflicting hosted hero identity: {key}")
        seen.add(key)
        result.setdefault(key, hero)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail if the roster changed")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    catalog_path = root / "src/data/heroCatalog.json"
    mapping_path = root / "pipeline/data/opendota_hero_ids.json"
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    mapping = json.loads(mapping_path.read_text(encoding="utf-8"))
    registry = live_registry(configure_logging())
    updated_catalog, updated_map = synchronize(catalog, mapping, registry)
    if updated_catalog == catalog:
        print(f"Hero roster is current ({len(catalog)} heroes)")
        return
    if args.check:
        raise RuntimeError("Hero roster changed during generation; retry the refresh")
    for path, data in ((catalog_path, updated_catalog), (mapping_path, updated_map)):
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Hero roster synchronized: {len(catalog)} -> {len(updated_catalog)}")


if __name__ == "__main__":
    main()
