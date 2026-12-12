from dotagraph_pipeline.config import PatchScope

# OpenDota dotaconstants patch 61: 2026-11-18T21:28:07.019Z.
# Match start_time is integer seconds; round up to exclude pre-patch matches.
# https://github.com/odota/dotaconstants/blob/master/build/patch.json
FIXTURE_SCOPE = PatchScope(
    patch="7.42",
    start_iso="2026-11-18T21:28:08Z",
    start_epoch=1795037288,
)
