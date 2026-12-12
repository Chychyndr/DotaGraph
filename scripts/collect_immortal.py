"""Collect verified current-patch Immortal aggregates without publishing raw matches."""
import argparse
from datetime import datetime, timezone
import json
import os
import tempfile
from pathlib import Path

from dotagraph_pipeline.generate_current_bundle import (
    _load_catalog, _load_opendota_hero_map, add_stratz_evidence,
)
from dotagraph_pipeline.logging_utils import configure_logging
from dotagraph_pipeline.config import scope_from_snapshot


def save_checkpoint(payload: dict, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent, delete=False) as checkpoint:
        json.dump(payload, checkpoint, ensure_ascii=False, indent=2)
        checkpoint.write("\n")
        checkpoint_path = checkpoint.name
    os.replace(checkpoint_path, target)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("public/data/current-matchups.json"))
    parser.add_argument("--output", type=Path, default=Path("artifacts/immortal/current-matchups.json"))
    parser.add_argument("--intervals", type=int, choices=range(1, 5), default=4)
    args = parser.parse_args()
    root = Path.cwd()
    source = args.input if args.input.is_absolute() else root / args.input
    target = args.output if args.output.is_absolute() else root / args.output
    payload = json.loads(source.read_text())
    scope = scope_from_snapshot(payload)
    published = scope_from_snapshot(json.loads((root / "public/data/current-matchups.json").read_text()))
    if scope != published:
        raise RuntimeError("Input snapshot does not match the published patch boundary.")
    end = int(datetime.fromisoformat(payload["scope"]["observationWindowEndExclusive"]).timestamp())
    hero_map = _load_opendota_hero_map(root, _load_catalog(root))
    logger = configure_logging()
    token = os.environ.get("STRATZ_API_TOKEN", "").strip()
    if not token:
        raise RuntimeError("STRATZ_API_TOKEN is missing.")
    for _ in range(args.intervals):
        prior_history = payload.get("stratzImmortalHistory")
        prior_recent = payload.get("stratzRecentInterval")
        completed = False
        try:
            count = add_stratz_evidence(
                payload, hero_map, end_epoch=end,
                collected_at=datetime.now(timezone.utc).isoformat(), token=token, logger=logger, scope=scope,
            )
            completed = True
        finally:
            # The historical phase may finish before an independent recent
            # sample fails. Save its new checkpoint even on interruption.
            history = payload.get("stratzImmortalHistory")
            recent = payload.get("stratzRecentInterval")
            if (history or recent) and (completed or history is not prior_history or recent is not prior_recent):
                save_checkpoint(payload, target)
        history = history or {}
        recent = recent or {}
        print(json.dumps({
            "recentMatches": recent.get("matchCount", 0), "pending": recent.get("pendingCount", 0),
            "patch": payload["patch"], "matchCount": history.get("matchCount", 0),
            "candidateCount": history.get("candidateCount", 0),
            "historicalPending": history.get("pendingCount", 0),
            "scanBacklogSeconds": history.get("scanBacklogSeconds", history.get("backlogSeconds", 0)),
            "evidenceCount": count, "backlogSeconds": history.get("backlogSeconds", 0),
        }), flush=True)
        if history.get("deferred") or history.get("backlogSeconds", 0) == 0:
            break
    if not any(payload.get(key, {}).get("matchCount") for key in ("stratzImmortalHistory", "stratzRecentInterval")):
        raise RuntimeError("No verified Immortal matches were collected.")


if __name__ == "__main__":
    main()
