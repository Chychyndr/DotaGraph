import unittest

from dotagraph_pipeline.sync_hero_roster import synchronize


def hero(hero_id, slug, display):
    return {"id": hero_id, "name": "npc_dota_hero_" + slug, "localized_name": display}


class HeroRosterTests(unittest.TestCase):
    def setUp(self):
        self.catalog = [{"slug": "axe", "name": "Axe"}]
        self.mapping = {"heroes": {"2": "axe"}, "capturedAt": "2026-09-19"}
        self.registry = {"2": hero(2, "axe", "Renamed upstream")}

    def test_append_and_preserve_existing_identity(self):
        registry = {**self.registry, "150": hero(150, "bex", "Bex")}
        catalog, mapping = synchronize(self.catalog, self.mapping, registry)
        self.assertEqual(catalog, self.catalog + [{"slug": "bex", "name": "Bex & Bogg"}])
        self.assertEqual(mapping["heroes"], {"2": "axe", "150": "bex"})
        self.assertEqual(synchronize(catalog, mapping, registry), (catalog, mapping))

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
