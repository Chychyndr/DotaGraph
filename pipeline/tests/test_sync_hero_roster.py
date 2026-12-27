import unittest
from unittest.mock import Mock, patch

from dotagraph_pipeline.sync_hero_roster import live_registry, synchronize


def hero(hero_id, slug, display):
    return {"id": hero_id, "name": "npc_dota_hero_" + slug, "localized_name": display}


class HeroRosterTests(unittest.TestCase):
    def setUp(self):
        self.catalog = [{"slug": "axe", "name": "Axe"}]
        self.mapping = {"heroes": {"2": "axe"}, "capturedAt": "2026-09-19"}
        self.registry = {"2": hero(2, "axe", "Axe")}

    def test_hosted_roster_fills_registry_lag_and_preserves_metadata(self):
        axe = self.registry["2"]
        new = hero(188, "new_hero", "New Hero")
        with patch("dotagraph_pipeline.sync_hero_roster._request_json",
                   side_effect=[{"2": dict(axe, aliases=["Mogul"])}, [axe, new]]):
            catalog, mapping = synchronize(self.catalog, self.mapping, live_registry(Mock()))
        self.assertEqual(catalog[0]["aliases"], ["Mogul"])
        self.assertEqual(mapping["heroes"]["188"], "new_hero")

    def test_each_roster_can_survive_a_transport_failure(self):
        for responses in ([RuntimeError(), list(self.registry.values())],
                          [self.registry, RuntimeError()]):
            with patch("dotagraph_pipeline.sync_hero_roster._request_json", side_effect=responses):
                self.assertEqual(live_registry(Mock()), self.registry)

    def test_conflicting_registries_cannot_reassign_ids(self):
        for rows in ([hero(2, "other", "Other")], [self.registry["2"]] * 2):
            with patch("dotagraph_pipeline.sync_hero_roster._request_json", side_effect=[self.registry, rows]):
                with self.assertRaises(ValueError):
                    live_registry(Mock())

    def test_append_and_preserve_existing_identity(self):
        registry = {**self.registry, "150": hero(150, "bex", "Bex")}
        catalog, mapping = synchronize(self.catalog, self.mapping, registry)
        self.assertEqual(catalog, self.catalog + [{"slug": "bex", "name": "Bex & Bogg"}])
        self.assertEqual(mapping["heroes"], {"2": "axe", "150": "bex"})
        self.assertEqual(synchronize(catalog, mapping, registry), (catalog, mapping))

    def test_multiple_additions_and_renames_keep_url_identity_and_order(self):
        rows = {"2": dict(hero(2, "axe", "New Axe"), aliases=["Mogul"],
                          img="/apps/dota2/images/dota_react/heroes/axe_new.png?"),
                "12": hero(12, "second", "Second"), "4": hero(4, "first", "First")}
        catalog, mapping = synchronize(self.catalog, self.mapping, rows)
        self.assertEqual([h["slug"] for h in catalog], ["axe", "first", "second"])
        self.assertEqual(catalog[0], {"slug": "axe", "name": "New Axe",
            "previousNames": ["Axe"], "aliases": ["Mogul"], "portrait": "axe_new"})
        self.assertEqual(synchronize(catalog, mapping, rows), (catalog, mapping))
        rows["2"]["localized_name"] = "Another Axe"
        self.assertEqual(synchronize(catalog, mapping, rows)[0][0]["previousNames"], ["Axe", "New Axe"])

    def test_malformed_metadata_and_ambiguous_names_fail_closed(self):
        for row in [dict(hero(4, "new", "New"), img="https://invalid.example/name.png"),
                    dict(hero(4, "new", "New"), aliases=[None]), hero(4, "new", "AXE")]:
            with self.assertRaises(ValueError):
                synchronize(self.catalog, self.mapping, {**self.registry, "4": row})

    def test_no_change_preserves_metadata(self):
        self.assertEqual(synchronize(self.catalog, self.mapping, self.registry),
                         (self.catalog, self.mapping))

    def test_rejects_removal_identity_change_and_duplicate(self):
        for registry in ({}, {"3": hero(3, "bane", "Bane")},
                         {"2": hero(2, "bane", "Bane")},
                         {**self.registry, "3": hero(3, "axe", "Axe")},
                         {**self.registry, "3": hero(4, "bane", "Bane")}):
            with self.subTest(registry=registry), self.assertRaises(ValueError):
                synchronize(self.catalog, self.mapping, registry)


if __name__ == "__main__":
    unittest.main()
