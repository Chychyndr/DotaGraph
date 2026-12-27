# Sources and licensing

Status: reviewed source/legal registry. OpenDota, STRATZ, DOTABUFF, and Dota2ProTracker are owner-approved direct DotaGraph data sources.

Last full review: 2026-09-18.
Owner direct-source approval: 2026-09-19.

This document records a conservative engineering decision from publicly available source terms and documentation. It is not legal advice. When terms are ambiguous, DotaGraph treats the capability as blocked until the provider publishes clearer terms or gives written permission.

## Decision vocabulary

- **Approved** — current public terms/documentation are sufficiently clear for the exact listed use.
- **Conditional** — API/access is permitted, but a specific unresolved right or technical scope prevents production use.
- **Research only** — manual comparison/reference is allowed; no automated ingestion into DotaGraph.
- **Blocked** — current terms prohibit the intended automation/use, or required permission is absent.

## Review summary

| Source | Programmatic access | Production statistical use | Decision |
| --- | --- | --- | --- |
| Valve / Steam Web API | Official API | Draft-time use needs clause-specific review; artwork rights separate | Conditional |
| OpenDota hosted API | Official public API / Explorer | Direct statistical source; exact patch/rank/query scope must be preserved | Owner-approved direct source |
| OpenDota dotaconstants | GitHub repository | Static identity/constants metadata under MIT | Approved |
| STRATZ GraphQL API | Official token-authenticated API | Direct statistical source; use documented API and preserve provenance | Owner-approved direct source |
| DOTABUFF | Public website; no approved public API found | Direct source for public statistics; automated scraping still requires a provider-compatible permission/access path | Owner-approved direct source |
| Dota2ProTracker | Public website | Direct pro/high-MMR source; automated scraping remains restricted by reviewed terms | Owner-approved direct source |
| Reddit/community | Not approved for automation | Qualitative hypotheses only | Research only |


Before automating any source, record and re-check:
- official URL;
- access method;
- API vs HTML;
- authentication;
- rate limits;
- automation permission;
- caching permission;
- redistribution/derived-data permission;
- attribution;
- terms/license;
- review date;
- project decision.

A public API, an open-source client/server implementation, and publicly visible website data are three different things. Permission for one does not automatically grant permission for the others.

## Valve / Steam

**Decision: Conditional for API data; Valve-owned artwork remains blocked pending clearer asset permission.**

Official references:
- Steam Web API documentation: https://steamcommunity.com/dev
- Steam Web API Terms of Use: https://steamcommunity.com/dev/apiterms
- Valve legal/trademark notice: https://store.steampowered.com/legal

Access:
- official Steam Web API;
- API key required for keyed endpoints;
- API keys are secrets and must never ship to the browser.

Documented limit:
- 100,000 Steam Web API calls per day under the current published API Terms of Use.

Automation:
- permitted through the documented Steam Web API subject to its Terms of Use;
- do not scrape Steam Community/Store pages as a substitute for an API endpoint.

Storage and redistribution:
- the API Terms permit implementing the API in an application and presenting Steam Data to end users, subject to the Terms;
- nonpublic end-user Steam Data has privacy/storage obligations and is outside DotaGraph's planned statistical pipeline;
- DotaGraph must not bulk republish raw Steam Data or imply Valve/Steam endorsement;
- any production adapter should retain only the minimum public facts needed to generate aggregate statistics.

Important product-specific restriction:
- the API Terms prohibit using the API/Steam Data to create technology or functionality that may give a user an unfair competitive advantage in multiplayer games;
- because DotaGraph is intended to be useful during a draft, direct Steam Web API use for draft-time recommendations is **not approved** until this clause is reviewed against the exact production behavior or Valve provides clarification.

Hero artwork:
- the current build downloads Valve/Steamstatic hero portraits and packages them into one local WebP atlas;
- Valve's legal page identifies Dota/Dota 2 marks and Valve-owned material as protected; no public page reviewed here grants a general right to repackage and redistribute hero portrait artwork;
- keep the existing asset provenance explicit, but do not treat Steam Web API permission as an artwork license;
- before a production/legal hardening pass, either obtain/identify an applicable Valve asset-use policy/permission or replace the portraits with assets whose redistribution terms are explicit.

Review date: 2026-09-18.

## OpenDota hosted API

On 2026-12-27 the public [hero list](https://api.opendota.com/api/heroes) and dotaconstants both returned 128 heroes. The updater uses the hosted list for missing identities and keeps the richer constants for shared IDs. Conflicting identities stop the update. A transport outage can use the other list if it passes the full local identity checks. The public endpoint needs no key and shares the hosted API access rules below. Settled Explorer intervals use a seven-day aggregate cache for the updater. No player or match identifiers enter it.

**Decision: Owner-approved direct statistical source. Use the official OpenDota API/Explorer and preserve exact query scope/provenance.**

Official references:
- API/OpenAPI document: https://api.opendota.com/api
- project/API implementation: https://github.com/odota/core
- project FAQ/background: https://blog.opendota.com/2014/08/01/faq/
- API usage-change background: https://blog.opendota.com/2018/04/17/changes-to-the-api/

Access:
- public HTTPS API;
- API key is optional for basic access and increases available limits;
- production keys, if used, belong in secrets and never in the frontend bundle.

Automation:
- OpenDota explicitly provides an API for developers and documents programmatic use;
- use the API only; do not scrape OpenDota HTML pages.

License boundary:
- `odota/core` is MIT-licensed software;
- that MIT license covers the API implementation code, not automatically the contents returned by the hosted OpenDota service;
- the reviewed public API/FAQ material clearly encourages developers to build applications with the API, but a separate explicit license for caching and redistributing the hosted statistical dataset/derived aggregates was not found.

DotaGraph decision:
- OpenDota may be used directly for DotaGraph matchup statistics and layout generation;
- publish only the aggregate observations needed by the product, with source, patch/rank/match-population scope, sample size, and generation timestamps;
- do not store or republish player-identifying data; DotaGraph only needs aggregate hero-vs-hero observations;
- API/Explorer use must continue to respect live service limits and current provider terms.

Scope limitation:
- the documented `GET /heroes/{hero_id}/matchups` endpoint returns games played and wins against other heroes, but its current OpenAPI definition exposes no rank-scope parameter;
- therefore that endpoint alone does not satisfy DotaGraph's Ancient+ headline scope;
- any future OpenDota adapter must prove how it obtains the approved rank population before it can be used for headline data.

Review date: 2026-09-18.

### Current-patch production pipeline

Issue #28 / PR #29 use the OpenDota hosted API as the reproducible headline numeric source.

Current query scope:
- OpenDota Explorer over `public_matches`;
- observation start: the validated patch boundary in the generated snapshot;
- observation end: generation time;
- `avg_rank_tier >= 60` for the Ancient+ headline;
- conditional `avg_rank_tier >= 80` aggregates for separate Immortal detail evidence;
- `game_mode_all_draft` (22);
- `lobby_type_ranked` (7);
- valid 5v5 hero arrays;
- minimum 500 pair observations before a relationship can qualify;
- same-query conditional aggregates partition the Ancient+ sample into Ancient (`avg_rank_tier < 70`) and Divine+ (`avg_rank_tier >= 70`, including Immortal) for the owner-requested card comparison. This is not a separate Immortal dataset.

Published output contains aggregate hero statistics, qualified hero-vs-hero headline observations, separate aggregate Immortal detail observations where available, provenance, and deterministic graph coordinates. The Immortal subset is computed inside the same Explorer query, so no additional provider access method or request is introduced. The output does not publish player identities or raw match IDs.

Patch boundary checked on 2026-11-20 against [OpenDota dotaconstants patch metadata](https://github.com/odota/dotaconstants/blob/master/build/patch.json): patch 7.42 (ID 61) starts at `2026-11-18T21:28:07.019Z`. The integer-second Explorer query starts at the next whole second, `2026-11-18T21:28:08Z`, to exclude pre-patch matches. Valve announced the update on [2026-11-18](https://www.dota2.com/newsentry/689773669992367212). Previous-patch STRATZ history and evidence are discarded by the existing patch checks. Production explanations are absent, so no old mechanical explanation is carried forward.

The six-hour workflow reads Valve's public patch-list metadata (`https://www.dota2.com/datafeed/patchnoteslist`) and the approved OpenDota dotaconstants `build/patch.json` registry before querying and confirms both again before writing the snapshot. Valve lists numbered and lettered updates; OpenDota supplies precise numbered-patch boundaries when available. Valve's timestamp is day-level metadata, not necessarily the actual rollout second (for 7.42 the two sources differ by hours). If no exact matching boundary is available, collection conservatively begins 24 hours after Valve's timestamp, excluding early matches rather than risking a mixed patch. Invalid, future, regressed or inconsistent metadata aborts generation; a patch change during collection also aborts publication. Prior-patch STRATZ aggregates are excluded. This public, read-only patch-metadata access is limited to release metadata; it uses no Steam Web API key, accounts, HTML scraping, or gameplay statistics. Verified Valve's 7.42a announcement and both live metadata endpoints on 2026-12-07 ([probe](https://github.com/Chychyndr/DotaGraph/actions/runs/47904829574)). The resolver returned 7.42a with conservative boundary `2026-11-25T08:00:00Z`; exact rollout time is not asserted. The workflow uses bounded retries, time-range splitting for expensive Explorer queries, structured logs, and a static generated JSON artifact. Provider availability never becomes a runtime dependency for the frontend.

STRATZ, DOTABUFF, and Dota2ProTracker remain owner-approved direct sources for compatible secondary/detail evidence. Their observations must retain their own scope/provenance and must not silently alter or inflate the OpenDota headline sample size.

## STRATZ GraphQL API

**Decision: Owner-approved direct statistical source. Use the official STRATZ GraphQL API with an authorized token and preserve source provenance.**

Official references:
- STRATZ API overview: https://stratz.com/
- GraphQL endpoint/explorer: https://api.stratz.com/graphql
- API token guidance: https://github.com/STRATZ-Esports/knowledge-base/issues/37
- published rate-limit guidance: https://github.com/STRATZ-Esports/knowledge-base/issues/15

Access:
- official GraphQL API;
- bearer token required;
- tokens are secrets and must remain in pipeline/server-side configuration, never in the static frontend.

Automation:
- STRATZ publicly offers the API for third-party/community applications;
- use GraphQL rather than scraping the STRATZ website.

Published limits:
- the STRATZ Knowledge Base documents separate limits for Default, Individual, and Multi-Tokens;
- the published Default/Individual guidance includes per-second, per-minute, per-hour, and per-day quotas;
- those Knowledge Base entries predate this review by several years, so an adapter must treat the live token dashboard/API responses as authoritative and must implement bounded retries/backoff.

Caching and redistribution:
- reviewed official pages establish that third-party API access is supported;
- no current public license/terms page was found that clearly grants DotaGraph the right to persist, aggregate, and redistribute STRATZ-hosted data as a separately published matchup dataset;
- STRATZ also exposes proprietary/custom metrics, which must never be assumed reusable merely because the API exposes them.

DotaGraph decision:
- STRATZ may be used directly for DotaGraph matchup statistics through its official GraphQL API;
- store only observations needed by DotaGraph methodology and retain STRATZ provenance;
- do not copy proprietary presentation text/custom metrics unless their reuse is separately permitted;
- tokens stay in secrets and live rate-limit responses are authoritative.

Review date: 2026-09-18.

The scheduled refresh uses the `STRATZ_API_TOKEN` repository secret to classify
up to 600 public match IDs from each chronological observation interval through OpenDota Explorer. The
discovery filter selects average medal 75, the tier where OpenDota folds
Immortal matches. STRATZ independently verifies the match rank and game version
before DotaGraph publishes pair-level aggregates. Each `match(id: ...)`
lookup verifies one candidate. A missing result stops that second for retry.
Match IDs and player data
stay out of the published dataset. The manual verification workflow exercises the
same enrichment step with live sources on the committed headline snapshot and
checks a rendered matchup card.


## DOTABUFF

**Decision: Owner-approved direct statistical source. Public DOTABUFF statistics may be used/cited directly; automated collection still requires a provider-compatible access path.**

Official references:
- about/data description: https://www.dotabuff.com/pages/about
- privacy policy: https://www.dotabuff.com/pages/privacy
- support/FAQ: https://www.dotabuff.com/pages/faq
- copyright/fair-use page: https://www.dotabuff.com/pages/copyright

Access:
- public website intended for human browsing;
- no public production API or data-export license suitable for DotaGraph was found during this review.

Automation:
- do not scrape DOTABUFF HTML;
- do not reverse-engineer private/internal endpoints;
- do not use browser automation to bypass the absence of an approved API.

Caching and redistribution:
- no reviewed public terms grant DotaGraph permission to copy and republish DOTABUFF's derived statistical dataset;
- visual availability of a statistic is not permission to ingest it.

DotaGraph decision:
- DOTABUFF is an allowed direct source for public matchup statistics and cross-source validation;
- record the exact page/statistical scope and observation date for any manually sourced value;
- do not reverse-engineer private endpoints or deploy automated HTML scraping unless an applicable provider permission/access path covers it.

Review date: 2026-09-18.

## Dota2ProTracker

**Decision: Owner-approved direct professional/high-MMR source. Public Dota2ProTracker statistics may be used/cited directly; automated extraction remains subject to the reviewed site restrictions.**

Official references:
- Terms of Service: https://dota2protracker.com/terms-of-service
- contact: https://dota2protracker.com/contact

Current terms explicitly restrict the site to personal, non-commercial browsing and prohibit:
- bots, scrapers, crawlers, and similar automated extraction;
- copying, reproducing, republishing, distributing, or creating derivative works from its data;
- using its data to build or improve a database, application, analytics system, or machine-learning model;
- using its data to support a competing service;
- bypassing technical restrictions or rate limits.

DotaGraph decision:
- Dota2ProTracker is an allowed direct source for professional/high-MMR matchup evidence;
- manually sourced public values may be recorded with exact page/scope/date provenance;
- do not scrape, browser-automate, reverse-engineer private endpoints, or bulk-copy the site while the reviewed terms prohibit those methods;
- an automated D2PT adapter requires provider permission or another access method that is compatible with current terms.

Review date: 2026-09-18.

## Reddit/community

**Decision: Qualitative-only research source; not a production statistics provider.**

Use:
- community discussion may suggest explanation hypotheses, edge cases, terminology, or counterplay to verify elsewhere;
- preserve links when a discussion materially informs a draft explanation.

Restrictions:
- community opinions never contribute directly to headline numerical win rates or ranking;
- no automated Reddit/community ingestion is approved under this review;
- if automated API collection is proposed later, perform a separate current API/terms/privacy review before implementation;
- do not treat user comments as authoritative facts about current mechanics.

Review date: 2026-09-18.

## OpenDota dotaconstants

**Decision: Approved for static identity/constants metadata under its MIT license.**

Official references:
- repository: https://github.com/odota/dotaconstants
- license: https://github.com/odota/dotaconstants/blob/master/LICENSE

Use:
- hero IDs, canonical/internal names, display names, and other static constants needed to interpret Dota data;
- current DotaGraph roster/identity generation may continue to use it.

License:
- repository is MIT licensed;
- preserve the upstream copyright/license notice when redistributing substantial portions or vendored/generated material derived from the repository.

Boundary:
- this approval applies only to the MIT-licensed repository contents;
- it does not grant rights to OpenDota hosted statistics, Valve artwork, or third-party data linked from constants.

Review date: 2026-09-18.

## Mona Sans

**Decision: Approved for interface typography under the SIL Open Font License 1.1.**

Official references:
- repository: https://github.com/github/mona-sans
- license: https://github.com/github/mona-sans/blob/main/OFL.txt

Use:
- DotaGraph loads the official Mona Sans variable webfont for the interface;
- the font URL is pinned to upstream revision `0f7dc66ddd766605eb0e75c3f47bf9d1dd38ceca` so deployed typography does not silently change;
- the existing system sans-serif stack remains the fallback if the font request fails.

License:
- Mona Sans is distributed under the SIL Open Font License 1.1;
- no font files are redistributed inside the DotaGraph repository by this integration.

## Production gate outcome

This review is complete for the currently listed providers, and the owner has approved four direct DotaGraph statistical sources: OpenDota, STRATZ, DOTABUFF, and Dota2ProTracker.

Current outcome:
- OpenDota may be used directly through its official API/Explorer;
- STRATZ may be used directly through its official authenticated GraphQL API;
- DOTABUFF may be used directly for public statistics, with automation limited to provider-compatible access methods;
- Dota2ProTracker may be used directly for professional/high-MMR evidence, with automation limited by its current site terms;
- static hero identity/constants metadata from OpenDota dotaconstants remains approved under MIT;
- Valve/Steam remains a separate conditional source because of product-specific API/artwork restrictions.

Before implementing or changing a statistical adapter:
1. verify the exact patch/rank/match-population scope;
2. record the endpoint/page/query, quotas, attribution, and provenance fields in this registry;
3. keep credentials server-side/pipeline-only;
4. obey provider terms for the chosen access method; direct-source approval is not permission to bypass restrictions;
5. update this document in the same PR that introduces a materially new adapter/access path.

Current OpenDota headline ingestion is active under the documented source and methodology rules. Sample-size, counter-ranking, and detail-view cross-source aggregation/disagreement semantics are approved. This approval does not expand any provider's permitted access method: STRATZ remains API-only, DOTABUFF automation still requires a provider-compatible path, and Dota2ProTracker automation remains restricted by the reviewed terms.

## Project licensing

DotaGraph code is MIT.

That license does not automatically cover Valve art/trademarks, third-party screenshots, third-party data, source text, or vendored agent skills.
