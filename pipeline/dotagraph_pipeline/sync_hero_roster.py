"""Synchronize append-only hero identities from the approved OpenDota registry."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from urllib.request import Request, urlopen

REGISTRY_URL = "https://raw.githubusercontent.com/odota/dotaconstants/master/build/heroes.json"
# The upstream localized name for ID 150 is Bex; Valve's public hero name is Bex & Bogg.
DISPLAY_NAMES = {150: "Bex & Bogg"}


def synchronize(catalog: list, mapping: dict, registry: object) -> tuple[list, dict]:
    if not isinstance(registry, dict) or not registry:
        raise ValueError("Invalid OpenDota hero registry")
    old = mapping["heroes"]
    if len(catalog) != len(old) or set(old.values()) != {hero["slug"] for hero in catalog}:
        raise ValueError("Local catalog and hero mapping disagree")
    fresh = {}
    names = {}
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
        names[slug] = DISPLAY_NAMES.get(hero_id, display.strip())
    for key, slug in old.items():
        if fresh.get(key) != slug:
            raise ValueError(f"OpenDota removed or changed existing hero identity: {key} {slug}")
    additions = [key for key in sorted(fresh, key=int) if key not in old]
    if not additions:
        return catalog, mapping
    updated_catalog = catalog + [{"slug": fresh[key], "name": names[fresh[key]]} for key in additions]
    updated_map = {**mapping, "capturedAt": datetime.now(timezone.utc).date().isoformat(),
                   "heroes": {**old, **{key: fresh[key] for key in additions}}}
    return updated_catalog, updated_map


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail if the roster changed")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    catalog_path = root / "src/data/heroCatalog.json"
    mapping_path = root / "pipeline/data/opendota_hero_ids.json"
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    mapping = json.loads(mapping_path.read_text(encoding="utf-8"))
    request = Request(REGISTRY_URL, headers={"User-Agent": "DotaGraph roster updater"})
    with urlopen(request, timeout=30) as response:
        registry = json.load(response)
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
