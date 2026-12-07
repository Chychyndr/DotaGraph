# Project agent skills

Shared playbooks are installed by [Manifest](https://github.com/Chychyndr/manifest) and discovered under `manifest-*/SKILL.md`. See [the Manifest index](../../.manifest/AGENTS.md) and [root project instructions](../../AGENTS.md). Use only skills relevant to the task.

Additional upstream skills: Interface Kit and Grill Me. Anti-AI Design is temporarily a project-local skill from a pinned post-release Manifest commit; replace it with the managed skill when a release includes it. See THIRD_PARTY_NOTICES.md for their license.

Manifest-managed files must be updated using its pinned installer. The project-owned skill documentation and retained upstream skills are outside the managed inventory. Impeccable's locked CLI is available through `npm run design:detect`; no extra runtime is vendored.
