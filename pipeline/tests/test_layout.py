from __future__ import annotations

import math
import unittest

from dotagraph_pipeline.layout import (
    WeightedEdge,
    compute_layout,
    layout_metrics,
    focus_edges,
    refine_positions,
    spread_layout_positions,
)


class LayoutTests(unittest.TestCase):
    def setUp(self) -> None:
        self.nodes = ["axe", "viper", "huskar", "spectre", "lich", "pugna"]
        self.edges = [
            WeightedEdge("axe", "viper", 1.0),
            WeightedEdge("viper", "huskar", 0.9),
            WeightedEdge("lich", "pugna", 0.8),
            WeightedEdge("spectre", "viper", 0.7),
        ]

    def test_focus_refinement_preserves_slots_and_new_heroes(self) -> None:
        edges = focus_edges([("a", "b"), ("a", "c"), ("d", "b")], 1)
        self.assertEqual([edge.weight for edge in edges], [1, 0.5, 0.5])
        seed = {key: (i * 80 + 40, 100.) for i, key in enumerate("acdbx")}
        spread = refine_positions(seed, [])
        refined = refine_positions(seed, edges)
        self.assertEqual(refined, refine_positions(dict(reversed(seed.items())), edges))
        self.assertEqual(refined["x"], seed["x"])
        self.assertEqual(set(refined.values()), set(spread.values()))
        self.assertLess(layout_metrics(refined, edges)["weightedMeanDistance"],
                        layout_metrics(spread, edges)["weightedMeanDistance"])

    def test_layout_is_deterministic(self) -> None:
        first = compute_layout(self.nodes, self.edges, iterations=180)
        second = compute_layout(self.nodes, self.edges, iterations=180)
        self.assertEqual(first, second)

    def test_layout_stays_inside_canvas(self) -> None:
        positions = compute_layout(self.nodes, self.edges, iterations=180)

        for x, y in positions.values():
            self.assertGreaterEqual(x, 52)
            self.assertLessEqual(x, 1148)
            self.assertGreaterEqual(y, 52)
            self.assertLessEqual(y, 708)

    def test_portraits_do_not_overlap(self) -> None:
        positions = compute_layout(
            self.nodes,
            self.edges,
            min_distance=46,
            iterations=180,
        )

        values = list(positions.values())
        for index, first in enumerate(values):
            for second in values[index + 1 :]:
                self.assertGreaterEqual(
                    math.hypot(second[0] - first[0], second[1] - first[1]),
                    45.8,
                )

    def test_default_spacing_keeps_portraits_separated(self) -> None:
        positions = compute_layout(self.nodes, self.edges, iterations=180)
        values = list(positions.values())

        for index, first in enumerate(values):
            for second in values[index + 1 :]:
                self.assertGreaterEqual(
                    math.hypot(second[0] - first[0], second[1] - first[1]),
                    57.8,
                )

    def test_low_degree_hero_stays_near_real_affinity_neighbors(self) -> None:
        nodes = ["chen", "axe", "viper", "huskar", "lich", "pugna", "spectre"]
        edges = [
            WeightedEdge("chen", "axe", 0.7),
            WeightedEdge("chen", "viper", 0.65),
            WeightedEdge("axe", "viper", 0.9),
            WeightedEdge("axe", "huskar", 0.8),
            WeightedEdge("viper", "lich", 0.75),
            WeightedEdge("huskar", "pugna", 0.7),
            WeightedEdge("lich", "spectre", 0.7),
            WeightedEdge("pugna", "spectre", 0.65),
        ]

        positions = compute_layout(nodes, edges, iterations=240)
        chen = positions["chen"]
        axe = positions["axe"]
        viper = positions["viper"]
        neighbor_centroid = ((axe[0] + viper[0]) / 2, (axe[1] + viper[1]) / 2)

        self.assertLessEqual(
            math.hypot(
                chen[0] - neighbor_centroid[0],
                chen[1] - neighbor_centroid[1],
            ),
            180.0,
        )

    def test_sparse_gap_compaction_caps_detached_nodes(self) -> None:
        positions = compute_layout(
            ["alpha", "beta", "gamma", "delta"],
            [],
            width=600,
            height=400,
            min_distance=40,
            max_nearest_distance=70,
            iterations=1,
        )
        metrics = layout_metrics(positions, [])

        self.assertGreaterEqual(metrics["minimumNodeDistance"], 39.8)
        self.assertLessEqual(metrics["maxNearestNodeDistance"], 70.1)

    def test_spread_layout_uses_more_canvas_without_changing_topology(self) -> None:
        positions = {
            "left": (100.0, 200.0),
            "center": (600.0, 380.0),
            "right": (1100.0, 560.0),
        }

        spread = spread_layout_positions(positions)
        before = math.hypot(
            positions["right"][0] - positions["left"][0],
            positions["right"][1] - positions["left"][1],
        )
        after = math.hypot(
            spread["right"][0] - spread["left"][0],
            spread["right"][1] - spread["left"][1],
        )

        self.assertGreater(after, before)
        self.assertAlmostEqual(spread["center"][0], 600.0, places=2)
        self.assertAlmostEqual(spread["center"][1], 380.0, places=2)
        self.assertGreaterEqual(min(x for x, _ in spread.values()), 24.0)
        self.assertLessEqual(max(x for x, _ in spread.values()), 1176.0)
        self.assertGreaterEqual(min(y for _, y in spread.values()), 24.0)
        self.assertLessEqual(max(y for _, y in spread.values()), 736.0)

    def test_spread_layout_caps_gaps_after_scaling(self) -> None:
        positions = {
            "axe": (0.0, 0.0),
            "viper": (58.0, 0.0),
            "chen": (146.0, 0.0),
        }
        uncapped = layout_metrics(spread_layout_positions(positions), [])
        capped = layout_metrics(
            spread_layout_positions(positions, max_nearest_distance=96.0), []
        )

        self.assertGreater(uncapped["maxNearestNodeDistance"], 96.0)
        self.assertLessEqual(capped["maxNearestNodeDistance"], 96.0)
        self.assertEqual(capped["minimumNodeDistance"], uncapped["minimumNodeDistance"])

    def test_spread_layout_preserves_relative_angles(self) -> None:
        positions = {
            "origin": (400.0, 300.0),
            "a": (500.0, 340.0),
            "b": (360.0, 420.0),
        }
        spread = spread_layout_positions(positions)

        before_a = math.atan2(
            positions["a"][1] - positions["origin"][1],
            positions["a"][0] - positions["origin"][0],
        )
        after_a = math.atan2(
            spread["a"][1] - spread["origin"][1],
            spread["a"][0] - spread["origin"][0],
        )
        before_b = math.atan2(
            positions["b"][1] - positions["origin"][1],
            positions["b"][0] - positions["origin"][0],
        )
        after_b = math.atan2(
            spread["b"][1] - spread["origin"][1],
            spread["b"][0] - spread["origin"][0],
        )

        self.assertAlmostEqual(before_a, after_a, places=3)
        self.assertAlmostEqual(before_b, after_b, places=3)

    def test_metrics_cover_layout_edges(self) -> None:
        positions = compute_layout(self.nodes, self.edges, iterations=180)
        metrics = layout_metrics(positions, self.edges)

        self.assertEqual(metrics["edgeCount"], len(self.edges))
        self.assertGreater(metrics["medianDistance"], 0)
        self.assertGreaterEqual(metrics["p95Distance"], metrics["medianDistance"])
        self.assertGreaterEqual(metrics["minimumNodeDistance"], 57.8)
        self.assertEqual(metrics["isolatedNodeCount"], 0)
        self.assertEqual(metrics["coveredNodeCount"], len(self.nodes))


if __name__ == "__main__":
    unittest.main()
