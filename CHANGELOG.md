# Changelog

Each version is a `vX.Y.Z` tag; the mod's version is `version` in `.claude-plugin/plugin.json`.

## 2.13.0 — 2026-12-16

- **The skills pill is back on row 4**, after the agents': how many skills the session used and what the work under them
  cost, `0 · $0.00` before the first. The Session panel names them, each with its cost. The skill at work stays off row 3.

## 2.12.0 — 2026-12-16

- **The lines changed count what shell commands change too**: `sed -i`, `cat > file`, a script. Only the edit tools
  counted before, so a session that wrote its code through Bash showed `+0 −0 in 0 files`. What git itself moves, such as
  a pull or a switch of branches, is left out. Claude Code logs the lines of only the first five files a command changes:
  after one that changes more, all its files are counted but not all the lines.
- **The agents of a workflow are in the Agents panel and in the robot pill**, with their cost: a line for the workflow
  with the phase it is in and how many of its agents are done, and while it runs a line for each of them with what it
  does now. Claude Code does not list these agents to a mod, so they are read from their transcripts. So are the agents
  from before the mod was loaded: a resumed session no longer starts at `🤖 0`.
- **The burn rate's projection has no `~`**: `Burn $11/h → $56 by 18:00`.
- **The skills are in the Session panel alone**: the book pill is gone from row 4 and the skill at work from row 3.

## 2.11.0 — 2026-12-16

- **The tools at work moved from row 3 into the Session panel**, on a `now` line after the todo list: `◐ Edit refund.py ·
  ◐ Bash ×2`, calls alike counted together, or `nothing running`. Row 3 no longer changes with every call.
- **The pill of the session's time and cost is a plain, lighter grey**: the old one was bluish and all but lost on a
  grey terminal background such as PyCharm's.
- **`idle 1m` is gone from row 3**: while Claude waits, the row keeps the prompt and the burn rate.

## 2.10.0 — 2026-12-16

- **More air under the prompt**: the parts of a row stand apart by wider gaps, without the `│` between them, and so do
  the pills of row 2. A row too long for the window gets gaps half as wide before it loses a part.

## 2.9.0 — 2026-12-16

- **The session's time and cost share a grey pill** at the right edge of row 1: `⏱ 2h 14m · $12.40`.
- **The cached tokens on row 5 are teal**, the colour of the prompt cache's pill beside them. Both follow the light
  theme.

## 2.8.0 — 2026-12-16

- **The skills show what they cost**: the book pill on row 4 reads `2 · $1.76`, and each skill in the Session panel has
  its own sum, `superpowers:brainstorming · $1.12`. It is the cost of the answers Claude Code marks as written under the
  skill, at API prices, part of the session's cost and not on top of it.
- **A skill you start yourself**, as `/insights`, is counted too, not only those Claude loads.

## 2.7.0 — 2026-12-16

- **The session's tokens are back under the prompt**, on a fifth row: `Tokens 1.9M (in 12k · out 210k · cache 1.7M)`,
  the input sent past the cache, the output, and the prompt cache, written and read. The prompt cache pill moved there
  from row 4, after them.
- **What has not happened yet shows as zero** instead of being left out: `+0 −0 in 0 files`, `🤖 0 · $0.00`, no skills,
  `Tokens 0`, and `no cache yet` before the session's first answer.
- **The pull request is gone** from row 4, and the mod no longer runs `gh`.
- **`/totals` no longer prints the session's tokens on a line of their own**: they are in the rows it prints.

## 2.6.0 — 2026-12-14

- **What went wrong moved into the Session panel**, on an `alarms` line after the todo list, and counts over the
  whole session instead of the prompt: `API 529 ×2 · hook ✗ Stop ×3 · MCP ✗ jira`. Row 3 no longer shows it.
- **A Stop hook no longer reads as failed after every prompt.** The summary Claude Code writes at the end of each
  prompt was taken for a failure even when its list of errors was empty; a failure now counts once, from its error.
- **The Session panel no longer counts the Skill tool** among the tools while the skills line names what it loaded;
  it stays when one of its calls failed.
- **The README shows a GIF**: a prompt sent, three agents at work under it, one ending, and the Project, Totals,
  Agents and Session panels opening in turn. `mise run demo` draws it; it needs ffmpeg as well as Chrome.

## 2.5.1 — 2026-12-14

- **The skills in the Session panel are pink pills**, in the tint of the book pill on row 4 that counts them, so the
  colour says which is which. They follow the light theme too.

## 2.5.0 — 2026-12-14

- **Claude's todo list moved into the Session panel**, at its top, a line each: `✓` done, `▸` at work (yellow), `·`
  waiting. Row 4 no longer shows the todo at work. The panel shows up to 15 lines; when it has more, its last line
  says how many (`+3 more`).

## 2.4.1 — 2026-12-14

- **The skills pill is back on row 4**, after the agents', with how many skills the session loaded; the Session panel
  names them, as the Agents panel names the agents the 🤖 pill counts.

## 2.4.0 — 2026-12-14

- **A Session button** above the prompt, beside Project, Totals and Agents, opens what Claude did in the session:
  every tool it used, from the most used, with how many of its calls failed, then the skills it loaded by their full
  names. The lists wrap instead of being cut.
- **Four rows under the prompt instead of five**: the tools used most and the skills pill moved into the Session
  panel. The alarms (`⚠ API 529 ×2 · hook ✗ Stop`) join row 3 before the burn rate, cut to 48 columns; on a narrow
  screen they stay with it while the parts before them go, and give way to it when the two do not fit together.

## 2.3.1 — 2026-12-14

- **The skills pill names the skills**: `skills brainstorming, writing-plans` instead of a book and a count, without
  the plugin's prefix; those that do not fit in 32 columns are counted as `+2`. It moved to the end of row 5, after
  the tools, so it no longer pushes the todo off row 4.

## 2.3.0 — 2026-12-14

- **Finer bars for the context and the limits**: 10 cells instead of 8, and the cell after the full ones is shaded by
  quarters in the bar's colour (`░ ▒ ▓`), so a step is 2.5 % and 1 % no longer looks like 10 %. Every cell is drawn
  whole: nothing is left blank between the fill and the track.
- **The session's name** takes up to 42 columns instead of 32, and a narrow row cuts it shorter before it drops it.
- **The prompt cache pill says what it is**: `cache 59m left`, and `cache cold · +180k tok` once it went cold.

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
