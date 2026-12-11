# Changelog

Each version is a `vX.Y.Z` tag; the mod's version is `version` in `.claude-plugin/plugin.json`.

## 2.2.2 — 2026-12-11

The working version of the status line mod, released to share.

- **Row 3 ends with the burn rate**: what the current 5-hour window costs an hour and where it ends up. A narrow
  terminal drops the parts before it first.
- **Row 5 holds the alarms and the tools**: what else went wrong in the prompt (`⚠` API errors, failing hooks, MCP
  servers that dropped), then the four tools the session used most with their failures. Row 3 keeps the prompt, the
  tools running now, the last call that failed and the refused ones.
- The README is rewritten for people new to the mod: install, update, requirements, every row and panel, settings,
  commands, how it works, development; this changelog.

## 1.2.0 — 2026-12-11

- **Agents panel**: a third button above the prompt, beside Project and Totals, lists the session's agents, those
  that ended too: how many run and what they cost, then a line each with its type and task, token graph, context,
  cost, time and tokens.

## 1.1.0 — 2026-12-10

- The repository is the mod alone, installable from GitHub:
  `/plugin install statusline --marketplace linnykoleh/claude-code-statusline`.
- The Python command, its installer and tests are gone; the issue link is the mod's **Issue link** option.
- The demo is drawn from made-up data through the mod's own functions.

## 1.0.0 — 2026-12-10

- **The status line is a Claude Code mod in TypeScript**, drawn by Claude Code itself in five rows under the prompt:
  the session; the context and the usage limits as pills; the prompt and its tools; the work with the prompt cache,
  agents and skills pills; the burn rate. Colours follow your Claude Code theme.
- **Project and Totals panels** above the prompt: this project over all its sessions, and the session, today, this
  week, 30 days and 6 months.
- The agent rows under the prompt are part of the same mod.

## 0.x — until 2026-12-09

A Python command (`claude-code-statusline`) that Claude Code ran as its status line; tags `v0.3.0` to `v0.4.2`.
See [From the Python command (0.x)](README.md#from-the-python-command-0x) to move to the mod.
