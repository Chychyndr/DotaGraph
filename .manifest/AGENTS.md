# Shared development rules

Read once per task. Keep scope, permissions, security and actual test evidence intact. Follow project-specific instructions; never merge, deploy or publish without approval. Use the communication/editorial pass for authored text.

Start with rules/workflow.md and rules/context.md. For other rules and skills, select by task; do not load the entire directory:

Code/review: quality.md, ub-mode, ponytail. UI: quality.md, impeccable, modern-web-guidance. Security: security.md, security-review. Releases: releases.md, ci.md, last-20-percent. Docs: documentation.md, humanizer. Migration/performance: quality.md plus relevant skill. Parallel work/handoff: workflow/context and relevant skill. Dependency changes: dependencies.md. Agent setup: agents.md.

Rules are in .manifest/rules/. Skills are in .agents/skills/manifest-*/SKILL.md; use paths directly if the client lacks skill discovery. Prefer the lightweight playbook; if a selected original is needed, use it instead of its overlapping playbook. Originals are inert reference files under .manifest/originals/.

Selected profiles: frontend, python, research, static-web. Read only applicable profiles under .manifest/profiles/. Existing project commands take precedence.

Optional: python .manifest/scripts/manifest.py context . --task code lists paths, not their contents. No provider-specific tools are required.
