# Design

## Source of truth

1. Owner-approved Figma.
2. This document.
3. Approved UX screenshots/decisions.
4. AGENTS.md.
5. Generic UI skills.

Figma:
https://www.figma.com/design/rydgq1wV8C0hlVb5n7Ohws/DotaGraph-Design?node-id=1-2&t=4TqWKwISZRk837Bf-0

## Visual language

- plain dark canvas with no decorative glow or gradient;
- keep the static `darkreader-lock` meta tag in the document head to preserve the native palette in Dark Reader's dynamic theme mode;
- graph-first composition;
- Mona Sans as the primary interface typeface, with the existing system sans-serif stack as fallback;
- solid panels with restrained borders and small radii;
- near-white primary text and muted gray secondary text;
- red incoming counter edges;
- blue outgoing counter edges;
- restrained amber selected-hero ring;
- Dota portrait art carries most of the color.

Approximate portrait sizes:
- default: 28 px;
- active relationship: 28–42 CSS px in settled Focus;
- selected: 52–76 CSS px with a gold ring in settled Focus;
- hover may grow to about 36 px.

Scale portraits independently while keeping their centers at the same world coordinates.

Overview fits the full hero field. In Focus, preserve readable portraits and text even if distant links must continue off screen.

## Interaction

Overview keeps the whole graph as a weak spiderweb.

Hover reveals only local context and never relayouts the graph.

Focus keeps every hero at its committed position and dims unrelated heroes. Frame the selected hero and as many neighbors as fit in the measured space around the card and notices. A narrow portrait screen starts with the summary collapsed. The full list remains available through Show matchups.

Selecting or leaving a hero moves the camera with a short eased transition. Manual drag or wheel input immediately takes control and cancels that camera animation.

The graph canvas supports drag-to-pan and pointer-centered mouse-wheel zoom. A simple click on empty canvas clears the current hero selection; a drag never does.

Matchup keeps the graph visible, emphasizes one pair, and changes the compact card from HeroCard to MatchupCard.

## Win-rate placement

The percentage belongs to the source hero of the arrow.

Prefer a source-side slot on the visible route. Keep percentages at 12 CSS px. When the gap is too short, a line connects the badge to the actual route clear of portraits. Place names outside active paths with the existing opaque canvas backing.

## Product chrome decisions

- Use the owner-approved geometric three-pillar DotaGraph emblem (concept 07) throughout the site. All logo variants share the same symmetric SVG geometry; black and white are the only logo colors.
- Use `public/logo.svg` (white, transparent background) in the dark header, `public/logo-black.svg` on light surfaces, and `public/favicon.svg` with system-color-scheme-aware monochrome fill for the browser tab.
- Keep internal/debug labels such as “Fixture data”, “Hero counters”, and direction-debug copy out of the normal product UI.
- Keep HeroCard compact but comfortably readable; do not repeat the global rank/patch line inside the selected-hero card.
- Do not show “x/5” counters beside the Countered by / Counters section headings.

## Avoid

No generic SaaS gradients, glassmorphism, card soup, decorative blobs, giant headings, excessive glow, bounce animation, permanent drifting graph, or control-heavy sidebar.

## Motion

Camera transitions should feel direct and calm: roughly 400–500 ms with an ease-out curve.

Honor reduced motion. Do not run a continuous simulation after the graph settles.
