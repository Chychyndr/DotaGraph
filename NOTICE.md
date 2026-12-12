# Notices

DotaGraph source code is licensed under the repository MIT license.

The project may reference third-party assets and data whose rights are separate from the DotaGraph code license.

## Dota 2 assets

The build pipeline downloads hero portraits from Valve/Steam-hosted Steamstatic URLs and produces one optimized WebP atlas that is served locally with DotaGraph. Dota 2, hero artwork, names, and trademarks belong to their respective rights holders.

Before a public production asset strategy is finalized, review the applicable Valve/Steam terms and document provenance in `docs/SOURCES_AND_LICENSING.md`.

## Vendored agent skills

Manifest-managed development tooling retains the Manifest license and recorded upstream notices under `.manifest/`. The retained upstream development-agent skills keep their original license. See [skill notices](.agents/skills/THIRD_PARTY_NOTICES.md).


## OpenDota dotaconstants

Current hero identity metadata (hero names and internal asset slugs) is based on the OpenDota dotaconstants project.

Upstream: https://github.com/odota/dotaconstants

License: MIT License, Copyright (c) 2017 The OpenDota Project.

## Mona Sans

The bundled [Mona Sans variable font](https://github.com/github/mona-sans/tree/0f7dc66ddd766605eb0e75c3f47bf9d1dd38ceca) is distributed unchanged under the [SIL Open Font License 1.1](public/fonts/OFL.txt). Copyright © 2023 GitHub.
