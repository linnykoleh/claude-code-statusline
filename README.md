# cc-statusline

A status line for [Claude Code](https://docs.anthropic.com/en/docs/claude-code) that shows how much you use it: tokens and cost for today, the last 30 days and 6 months, the burn rate of the current 5-hour window, the session's subagents, the lines Claude changed and your commits.

```
PAY-512 │ +97 −37 │ 3 commits today
Agents: 1 running · 4 done │ Explore ×3, Plan ×2 │ 1.8M tok · $4.20
Today 42M tok · $21 (1.3× avg)  │  Last 30 days 610M tok · $340  │  Last 6 months 2.4B tok · $1.3k
This week: 9 commits · 3 repos · $58
Burn $6/h → ~$27 by 17:00
```

It adds these lines under the status line you already have, so it works on its own or together with another status line such as [claude-hud](https://github.com/jarrodwatts/claude-hud).

## Install

One command, on macOS or Linux:

```bash
curl -fsSL https://raw.githubusercontent.com/linnykoleh/cc-statusline/main/install.sh | bash
```

The script:

1. installs [uv](https://docs.astral.sh/uv/) if it is missing (`mise use -g uv`, else Homebrew);
2. installs `cc-statusline` with `uv tool install` (Python 3.9+, no other packages);
3. runs `cc-statusline install`, which backs up `~/.claude/settings.json`, sets `cc-statusline` as the status line command and keeps your previous status line on top.

The new lines appear on Claude Code's next status line update: send a message or restart Claude Code. Run the same command again to upgrade.

Already have uv? Same result in two steps:

```bash
uv tool install git+https://github.com/linnykoleh/cc-statusline
cc-statusline install
```

## The lines

| Line | Shows |
|---|---|
| work | the issue key from the git branch (`PAY-512-refund-retries` → `PAY-512`, a link if `issue_url` is set) · lines Claude added and removed in this session · your commits today |
| agents | the session's subagents: running and done, their types, tokens and cost. Shown once the session has used one |
| usage | tokens and cost today, compared with your average day over the last 30 days, then the last 30 days and the last 6 months |
| week | your commits since Monday, in how many repos, and the cost since Monday |
| burn | cost per hour in the current 5-hour usage window and where it will end up when the window closes |

**Cost** is what the tokens would cost at Anthropic API list prices. On a Pro or Max subscription you do not pay this; read it as a measure of how much work Claude did. Prices come from [LiteLLM's public price table](https://github.com/BerriAI/litellm/blob/main/model_prices_and_context_window.json), the source [ccusage](https://github.com/ryoppippi/ccusage) uses, and the numbers match `ccusage daily` and `ccusage blocks --active`.

**Commits** are counted in every git repo where you ran Claude Code in the last 30 days, with each repo's `user.email` as the author. Add folders with `repo_dirs` to count other repos too.

## Settings

Optional, in `~/.config/cc-statusline/config.json`:

```json
{
  "issue_url": "https://tracker.example.com/browse/{key}",
  "repo_dirs": ["~/code", "~/work"],
  "lines": { "work": true, "agents": true, "usage": true, "week": true, "burn": false },
  "base_command": "the status line shown above ours; set by cc-statusline install"
}
```

| Key | Meaning |
|---|---|
| `issue_url` | link for the issue key; `{key}` is replaced with it. Without it the key is plain text |
| `repo_dirs` | also count commits in every repo under these folders (up to 3 levels deep) |
| `lines` | turn single lines off |
| `base_command` | the command whose output goes above ours. `cc-statusline install` saves your previous status line here; remove it to show only our lines |

Environment variables: `CLAUDE_CONFIG_DIR` (default `~/.claude`), `XDG_CACHE_HOME` (cache, default `~/.cache`), `CC_STATUSLINE_CONFIG` (settings file), `CC_STATUSLINE_OFFLINE=1` (never download prices).

## How it works

- Claude Code runs `cc-statusline` on every status line update and passes the session as JSON on stdin.
- Usage comes from the transcripts in `~/.claude/projects/` (sessions and their subagents). They are read in the background at most every 5 minutes, and only files that changed are read again. The agents line refreshes every 5 seconds. Rendering itself only reads the cached numbers, so it stays fast.
- Everything stays on your machine. The only network request downloads the public price table, once a week.

## Uninstall

```bash
curl -fsSL https://raw.githubusercontent.com/linnykoleh/cc-statusline/main/install.sh | bash -s -- --uninstall
# or: cc-statusline uninstall && uv tool uninstall cc-statusline
```

This puts your previous status line back in `~/.claude/settings.json` and removes the cache. Settings in `~/.config/cc-statusline` are kept.

## Troubleshooting

- **The lines do not appear.** Claude Code reloads the status line on its next update; send a message or restart it. Check that `~/.claude/settings.json` has `"statusLine": {"type": "command", "command": ".../cc-statusline"}`.
- **Usage lines are missing right after installing.** The first scan of your transcripts runs in the background and takes a few seconds per GB of history.
- **Old days are missing.** Claude Code deletes transcripts older than 30 days by default. Keep a year with `"cleanupPeriodDays": 365` in `~/.claude/settings.json`.
- **Cost shows `$?`.** No price is known for a model yet, or the price table could not be downloaded.

## Development

```bash
mise install          # uv
mise run test         # or: uv run --group dev pytest -q
echo '{}' | uv run cc-statusline
```

Code in `src/cc_statusline/`: `usage.py` reads transcripts, `stats.py` sums them up, `agents.py` the agents line, `render.py` the text, `cli.py` rendering, background refresh and install.
