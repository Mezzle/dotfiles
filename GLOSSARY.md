# dotfiles

Shared language for how these dotfiles set up a machine's agent harnesses.

## Harnesses

**Harness**:
A program that runs an agent loop and owns that agent's config on the machine, such as Claude Code, Codex, OpenCode, pi or Antigravity.
_Avoid_: agent, provider, client

**Front end**:
A program that drives one or more **Harnesses** without owning their config, such as T3 Code.
_Avoid_: harness, UI

**Uniform**:
The instructions, subagents, MCP servers and skills every **Harness** presents to the user the same way, however different the harnesses are underneath. A harness whose toolkit lacks a piece, such as pi with subagents, simply doesn't carry it.
_Avoid_: gangline, harness parity, harness sync, agent sync, agent portability

**Out of uniform**:
A **Harness** that has drifted from the **Uniform**, such as one with an MCP server added by hand.
_Avoid_: drift, out of sync
