# dotfiles

My dotfiles repository, managed with [chezmoi](https://chezmoi.io/).

## Optional settings

`tldrawOffline` in chezmoi's local `data` controls the tldraw agent definitions
and Claude's context hook. It defaults to whether `tldraw offline.app` exists
in `/Applications` or `~/Applications` when generating the local config.
Enable it only after installing the app and its companion skill/helper files.
The app owns those helpers; this repo does not install the app.

Neovim uses the [NvChad starter](https://github.com/NvChad/starter) configuration,
tracked here without its Git
checkout. Lazy installs NvChad and its plugins on first launch. Use Space-ch
for the mapping cheatsheet and `:Lazy` for plugin management.

## Update check

Interactive shells check once a day, in the background, whether this repo has
new commits. If it has, the next new shell prints one line suggesting
`brewup`, and starship shows 󰚰 in the prompt until an apply brings
those commits in. The check uses anonymous HTTPS, so it never prompts for SSH
keys. When it fails it prints nothing and waits a day before trying again. To
check sooner, delete `~/.cache/dotfiles-update/checked`.

The same check can count outdated Homebrew packages and mise tools, adding a
line for each to that notice. It never upgrades anything; `brewup` does.
Switch them in the local chezmoi config's `data` mapping:

```yaml
brewUpdateCheck: false # default: on for macOS, off on work machines
miseUpdateCheck: true  # default: on for development machines
```

The brew check runs `brew update`, the same refresh brew does before its own
commands, so leave it off where Homebrew needs admin rights. Machines set up
before these keys existed have both checks off until `chezmoi init` writes the
defaults.

## Updating

`brewup` updates the whole machine in order. It updates the global agent
skills (`npx skills update -g -y`), then runs `chezmoi update`, whose hook 04
restores the editable Mezzle skill links the skills update replaced. The
dotfiles go before the packages because applying them can add or remove
packages and change the mise config. Then it re-runs itself from the freshly applied copy and upgrades
Homebrew (`update`, `upgrade`, `bundle --global`, `cleanup`), App Store apps
through `mas`, and mise and its global tools. On Linux it also runs
`apt-get upgrade`. It skips tools that are not installed. It lists pending
macOS updates but doesn't install them, since they can restart the machine.

A failed step doesn't stop the others. The summary names what failed, and the
exit code is 1. `mas` and `apt-get` ask for sudo, and so may some casks.

## Disk space

On the work development Mac, launchd runs `disk-reclaim --apply` daily at 12:30.
It clears old build output, caches, unused Docker data and databases left by
removed checkouts, then warns when free space falls below 75 GB and 50 GB. The
log is `~/Library/Logs/disk-reclaim.log`. Run it without `--apply` to preview.

`worktree-reap` lists idle linked worktrees. `worktree-reap --apply PATH...`
commits their work locally, without pushing, and removes them. Nothing runs it
automatically from here.

`~/.orbstack/config/docker.json` caps Docker's build cache at 5 GB; OrbStack
reads it when it starts. Test both scripts with `/usr/bin/python3 -I
tests/disk-reclaim.py` and `/usr/bin/python3 -I tests/worktree-reap.py`.

## Home repo

On development machines, chezmoi writes `~/.config/home/config.json` for the
[home repo](https://github.com/Mezzle/home). Its `runner` flag marks the one
machine that runs the home's scheduled tasks. Set it in that machine's local
chezmoi config's `data` mapping:

```yaml
homeRunner: true # default: false
```

## Session archive

[hansard](https://github.com/Mezzle/hansard) records Claude Code sessions on
personal development Macs. Work machines get none of it. Everything is off until
it is turned on in the machine's local chezmoi config's `data` mapping, one flag
at a time, with a `chezmoi apply` after each:

```yaml
hansardProxy: true   # installs hansard and betterleaks, runs `hansard proxy`
hansardRoute: true   # sends Claude Code through the proxy
hansardCollect: true # runs `hansard collect` at login and every 15 minutes
hansardCollectOnlyDirs: ["~/some/dir"] # extra config directories to read, never configured
```

- **Proxy:** harmless by itself. `Mezzle/hansard` is private, so hook 02 lends
  mise the `gh` login of `Mezzle`. `brewup` can warn that it could not check
  hansard for updates; the version is pinned in `.chezmoidata/hansard.json`.
- **Route:** every Claude Code session fails while it is routed and the proxy is
  down. So chezmoi asks the proxy for an answer each time it writes the settings,
  and leaves the route out, with a warning, if there is none. With both flags
  turned on at once, the first apply starts the proxy and the second routes.
  Claude Code turns Remote Control off while it is routed.
- **Collect:** ships sessions to `pancake`. Before turning it on, do
  [hansard#24](https://github.com/Mezzle/hansard/issues/24), and check that
  `~/dev/home/scripts/archive-policy.ts` prints a policy.

To turn one off, set it to `false` and apply. Turn `hansardRoute` off before
`hansardProxy`, and restart the Claude Code sessions that were open in between:
they may keep the old address until then. If the proxy is broken,
`chezmoi apply ~/.claude` alone takes the route out; name `~/.claude_clean` and
`~/.claude_personal` too where they exist. Captures and
the ledger stay. The logs are `~/Library/Logs/hansard-*.log`.

A new Claude config directory needs its own `settings.json` here, using
`hansard-env.json`, and a place in `otherConfigDirs` in `.chezmoidata/hansard.json`.
Allow false positives from betterleaks in `dot_config/hansard/betterleaks.toml`.
Test with `python3 tests/hansard.py`.

## 1Password

1Password and its CLI are installed through the Brewfile. Enable desktop app
integration for the CLI.

`~/.npmrc` holds no token. On every development machine it points
`@chemist4u` at GitHub Packages and reads `${NODE_AUTH_TOKEN}`, which
`~/.zshenv` takes from the `gh` keychain login. That login needs the
`read:packages` scope: `gh auth refresh -h github.com -s read:packages`, then
delete `~/.cache/gh-node-auth-token`.

The `jira` CLI reads its API token from the login keychain itself, so it works
in every shell, agents included, with no environment variable. Store the token
under service `jira-cli` and the `login` from `~/.config/.jira/.config.yml`:
`security add-generic-password -s jira-cli -a LOGIN -w`, which prompts for it.
Leave `project.key` empty in that file, so a search without `-p` fails instead
of quietly searching one project.

A GitHub token lifts the anonymous API rate limit (60 requests an hour) that
mise and chezmoi hit. Add its reference the same way:

```yaml
githubTokenRef: op://YOUR-VAULT/YOUR-GITHUB-ITEM/YOUR-TOKEN-FIELD
```

mise reads it from `~/.config/mise/github_tokens.toml` (development machines
only), and chezmoi from `CHEZMOI_GITHUB_ACCESS_TOKEN`, exported by
`~/.zshrc.d/99-github-token.zsh`. Neither sets `GITHUB_TOKEN`, which gh would
prefer over its keyring accounts. Public repositories need no token scopes.

Use individual secret references for other CLI configuration when needed.
Raycast's session tokens and agent OAuth state remain owned by their apps.

For the Environments MCP server, turn on Settings > Developer > Integrate with
MCP clients in the 1Password app, then run `chezmoi apply`. On development
machines this adds `1password-mcp` to every harness (see
[Agent configuration](#agent-configuration)), and hook 05 installs 1Password's
`1password-environments` skill alongside it.

## Post-quantum audit

`pq-audit` checks SSH and GPG for post-quantum readiness without changing
anything. It lists SSH keys from `~/.ssh`, `authorized_keys` and the configured
agent, and probes each concrete `Host` in the ssh config for its key exchange.
It also checks GPG secret keys and the git signing key for a Kyber (ML-KEM)
encryption subkey, close expiry, and a stale copy on GitHub. Pass host names to
probe only those. It exits 1 only for hard failures (an expired key, weak RSA
or DSA, or a host without post-quantum key exchange); the rest are warnings.

OpenSSH has no post-quantum signature keys yet; the audit says when one becomes
available. Post-quantum GPG encryption needs GnuPG 2.5 or later.

`gpg-key-update` is a step-by-step wizard for renewing the GPG key. It imports the
armored secret key from 1Password into a temporary keyring and extends the
expiry. It then publishes the key to keyservers and the Debian keyring, and
replaces GitHub's copy. If the key has no Kyber encryption subkey, it adds one.
It saves the result to 1Password as new Secure Notes and keeps the temporary
keyring if that save fails. YubiKeys can't hold the Kyber subkey, so it gets its
own note for importing on the machines that decrypt. Run it once a year, before
the key expires.

## Agent configuration

Every harness (Claude Code, Codex, OpenCode, pi and Antigravity) wears the same
uniform (see [GLOSSARY.md](GLOSSARY.md)), and each piece reaches every harness
by the same route. Model, effort, permissions and status line stay each
harness's own.

| Piece | Source | Written by |
|---|---|---|
| Instruction rules | `dot_config/uniform/dot_rulesync/exact_rules/` | hook 06 ([rulesync](https://github.com/dyoshikawa/rulesync)) |
| Subagents | `dot_config/uniform/dot_rulesync/exact_subagents/` | hook 06 |
| MCP servers | `.uniform.mcp` in `.chezmoidata/uniform.json` | hook 06 |
| Skills | `.uniform.skills` in `.chezmoidata/uniform.json` | hook 05 (skills.sh) |

Edit those sources, never the generated files (`~/.claude/CLAUDE.md`,
`~/.claude.json`, `~/.codex/AGENTS.md`, `~/.codex/config.toml` and so on).
`uniform` (in `~/.local/bin`) does the day-to-day work:

```sh
uniform status                    # what each harness has; flags any out of uniform
uniform mcp add NAME --url URL    # or: uniform mcp add NAME -- CMD ARGS...
uniform mcp remove NAME
uniform skill add SOURCE [SKILL...]     # no SKILL: the whole source
uniform skill remove SOURCE [SKILL...]
uniform apply [--force]           # put this machine back in uniform
```

The add and remove commands only edit the source and print the diff; commit it
and run `uniform apply`. Hooks 04 and 05 link Mezzle/skills from `~/dev/skills`
whatever the manifest says, so removing that source doesn't remove its skills. To add or remove an instruction rule or a subagent,
add or delete its file in the source directories above. A plain `chezmoi apply`
reruns hooks 05 and 06 only when a source changes, so a hand-added server
survives it; `uniform apply` reruns them every time.

- rulesync replaces each harness's whole MCP server list, so a server added by
  hand, or by an app such as ChatGPT's `node_repl` in Codex, is removed on the
  next run. Add it with `uniform mcp add` instead.
- A server with a `command` is listed only on machines where that command
  exists (`deja`, `1password-mcp` and Pencil today). A server with
  `harnessArgs` goes only to those harnesses: Pencil takes a different
  `--agent` value per harness and has none known for pi or Antigravity.
  PostHog's remote server needs one OAuth sign-in per harness.
- pi has no subagents, so it doesn't get `tldraw-offline`.
- PostHog's skills, commands and write-confirmation hook ship only in its Claude
  plugin, so Claude keeps that plugin. `deniedMcpServers` blocks the plugin's
  own copy of the server, so Claude uses the synced `posthog` like everyone else.
- On work machines Claude also enables the `c4u-brain` and `c4u-devkit` plugins
  from Chemist4U's private `chemist4u/skills` marketplace, which ships them with
  hooks and agents as Claude plugins. The marketplace is registered with
  `autoUpdate`, because Claude doesn't update third-party marketplaces by default.
  `c4u-devkit` fails to load unless its dependencies (`sentry`, `atlassian` and
  `modern-web-guidance` from the same marketplace) are enabled too, so those are
  on as well, even though `modern-web-guidance` duplicates the skills.sh copy.
- Not ported: claude.ai connectors and app-bundled plugins (ChatGPT's Codex
  plugins), which their apps manage.
- Hook 05 uninstalls any skills.sh-tracked skill the manifest no longer lists.
  Skills installed outside skills.sh show in `uniform status`; remove them by hand.
- A skill source can be a local directory (`~/skills/tldraw-offline`, which the
  tldraw app writes). It's installed only where that directory exists, and
  skills.sh copies it, so run `uniform apply` after the app updates it.
- Validate without touching the real HOME: `python3 tests/uniform.py` and
  `python3 tests/uniform-script.py`.

Claude's settings and status line are tracked as ordinary files. Deja hooks and
commands are deliberately excluded. Project-derived Claude auto-mode
environment assumptions are excluded from global settings.
`cleanupPeriodDays` is 3650 so Claude Code keeps transcripts until the session
archive (`Mezzle/hansard`) collects them; the default sweep deletes them after 30 days.
Skills are installed by the manifest in `.chezmoidata/uniform.json`. Writing for
other people uses `unslop`. pstack ships it with model invocation turned off, which
hides it from agents, so the global instructions name the path of its `SKILL.md`.

### Skill sources and updates

Mezzle/skills owns Wayfinder and file-pr. Matt Pocock's selected complementary
skills include setup-matt-pocock-skills and triage; Wayfinder is excluded from
that selection so its update record stays with Mezzle. Hook 04 runs on every
apply. It fast-forwards `MEZZLE_SKILLS_SOURCE` (default `~/dev/skills`) when that
checkout is clean and on its default branch, and leaves it alone otherwise. When
the checkout's revision differs from the last one installed, it reinstalls
Mezzle/skills from GitHub for the other harnesses. It then links promoted Mezzle
skills from the checkout into Codex and Claude, so merged skills, including new
ones, arrive with `chezmoi apply` or `chezmoi update`. Hook 05 installs the global
manifest for the five harnesses, then restores those editable links using the same template.

`brewup` refreshes third-party skills: it runs `npx skills update -g -y`, then
`chezmoi update`, whose hook 04 restores the editable links.
Updates follow the
global installer lock record; the next manifest install migrates an older
Matt-owned Wayfinder record to Mezzle. Refreshes can replace Codex/Claude links,
so restoring the editable links is part of the refresh procedure. Do not
re-add Matt's Wayfinder independently. Validate configuration without touching
live skills with `python3 tests/skill-installation.py --skills-source PATH`.
