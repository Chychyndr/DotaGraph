"""Compare the pinned production seed, spacing alone and Focus slot refinement."""
import json
from pathlib import Path
import sys
from itertools import combinations

from dotagraph_pipeline.layout import focus_edges, layout_metrics, refine_positions

snapshot = json.loads(Path(sys.argv[1]).read_text())
seed = {key: (v["x"], v["y"]) for key, v in snapshot["positions"].items()}
edges = focus_edges(
    ((r["sourceSlug"], r["targetSlug"]) for r in snapshot["relationships"]),
    snapshot["scope"]["maxVisiblePerDirection"],
)


def crosses(a, b, c, d):
    def side(p, q, r):
        return (q[0]-p[0])*(r[1]-p[1]) - (q[1]-p[1])*(r[0]-p[0])
    return side(a, b, c)*side(a, b, d) < 0 and side(c, d, a)*side(c, d, b) < 0


for name, positions in (("seed", seed), ("spacing", refine_positions(seed, [])),
                        ("focus", refine_positions(seed, edges))):
    metrics = layout_metrics(positions, edges)
    crossings = sum(crosses(positions[a.source], positions[a.target],
                            positions[b.source], positions[b.target])
                    for a, b in combinations(edges, 2))
    print(name, crossings, metrics)
    if name == "spacing":
        Path("artifacts/spacing.json").write_text(json.dumps(positions))
if len(sys.argv) > 2:
    for key in ("coveredNodeCount", "isolatedNodeCount", "heroesWithoutLayoutEvidence"):
        metrics[key] = snapshot["layoutMetrics"][key]
    snapshot["layoutMetrics"] = metrics
    snapshot["positions"] = {k: {"x": x, "y": y} for k, (x, y) in positions.items()}
    Path(sys.argv[2]).write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n")
