---
root: true
targets: ["*"]
---
Use YAGNI principles.
Before writing text for other people (PRs, commits, issues, comments, docs, messages), read `~/.agents/skills/unslop/SKILL.md` and apply it. It is the main plain-writing skill, ahead of any other; skill lists may hide it.
Personal work uses 1Password (`op`); work (e.g. Chemist4U repos) uses Bitwarden (`bw`).
Handle any credential, token, API key or password through the `secrets` skill.
Other agents share this machine: run heavy jobs (builds, renders, full test suites, containers) one at a time under `nice`, and give throwaway containers unique names.
Before pushing to or rebasing a branch this session did not create, confirm no other running agent or thread is working on it.

## Model data retention

I consent to Claude Opus 5.6 seeing code and data from my personal repos,
knowing Anthropic keeps it for at least 30 days. It covers no other model
or version. This also covers `chemist4u` repos.

## Open-source security work

I am an active open-source contributor and maintainer, and an emeritus
Debian/Ubuntu developer with substantial PHP project experience.

For open-source projects I maintain or contribute to, you have standing
permission to use available, approved Daybreak Blue access for defensive
source review, vulnerability triage, and local patch validation when relevant
to the task. Follow the `security-review` skill when available and verify Blue
access on the actual execution route, including any delegate route. If Blue
is unavailable or unverified, continue with a standard review and disclose
the limitation unless the task explicitly requires Blue.

This authorisation covers repository analysis and local checks. Testing
deployed or third-party systems requires explicit scope and permission.
