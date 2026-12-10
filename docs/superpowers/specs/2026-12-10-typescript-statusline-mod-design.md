# Status line as a TypeScript mod — design (2026-12-10)

## Intent

The user wants the status line visually better and written entirely in TypeScript as a Claude Code mod, instead of
the Python command that prints ANSI text. Picked approach: **option 1 — everything in five rows under the prompt**.

## Constraint that shaped it

A mod draws the status line through `ui.render` on `{ component: 'StatusLine' }`, and its tree is cut at
`e.props.maxRows`: **five rows at most**, fewer on a short window. The Python line had ~13 rows. Only a command's
output passed on unchanged escapes the cut, and that is not a mod UI.

## Approaches

1. **Everything in five rows (picked).** Four rows about the session, one dense row of totals. The 30-day and
   6-month totals and the session's token split move to a `/stats` command.
2. Session in five rows, totals in a pane beside the chat — rejected: the user turned down separate pages on
   2026-12-04.
3. A TypeScript command replacing the Python one — keeps 13 rows but stays ANSI text, no mod UI.

## The five rows (most important first; a short window drops rows from the bottom)

```
Opus 5.5 xhigh  payments-api  PAY-512-refund-retries*  Refund retries                     ⏱ 2h 14m  $12.40
Context ████████░░░░░░ 61%   5h ████░░░░░░░░░░ 28% ↻ 2h 45m   Week █████░░░░░░░░░ 38% ↻ 3d 4h
◐ #12 1m 13s · $0.42 · 42 tok/s │ ◐ Edit refund.py │ ◐ Bash │ ✗ Bash │ ✓ Read ×6 │ ✓ Bash ×5 (1✗)
+97 −37 in 2 files · 3 commits today · PR #128 approved │ ▸ Add the retry limit (2/5) │ Agents ◐ 3 running: Explore ×2, Plan · 2 done · $3.43
payments-api $1.3k · 60 sessions │ Today $36 (1.5× avg) │ Week $85 · 9 commits │ Burn $11/h → ~$56 by 18:00
```

1. **Identity:** model + effort, project, branch (issue key bold and a link), session title; time and cost pushed
   to the right edge.
2. **Gauges:** context, 5-hour and weekly limits as 14-cell bars with when they reset.
3. **Now:** the prompt's mark, number, time, cost and output speed (or idle time and the prompt cache while
   waiting); running tools, the skill, the last failure, refusals, alarms; the four most used tools.
4. **Work:** `+N −M` (always, `+0 −0` included) in the project's repo only, commits today in this project, the PR;
   the current todo; the agents summary.
5. **Totals:** this project over all its sessions, today with the ×avg ratio, this week with commits in all repos,
   the burn rate of the 5-hour window.

Each row drops parts from its end to fit `e.props.columns`, as the Python `fit()` did.

## Rules carried over (from the user's feedback)

- Calm palette: numbers dim like their labels; only row 1's time and cost in the normal text colour; colour for
  state and identity only. Colours are Claude Code **theme keys** (`success`, `error`, `warning`, `suggestion`,
  `claude`, …) so the line follows the user's theme.
- Bars: whole cells `█` then dim `░`, 14 cells, any use lights a cell.
- No churning text (no Bash command text); turning mark only on what runs, a quarter turn a second.
- `+0 −0` always shown; `+/−` and commits today count the project's repo only.
- No other-sessions row; no band or pages.

## Where the data comes from

- Engine: `$.session.model/cwd/root/repo/usage/info/id`, `$.agent.list()` (running agents, types, cost),
  `$.config.list()` (effort).
- Transcript of the session and of its subagents, read incrementally: prompt number and timing, tools, todos,
  title (`custom-title`, else `ai-title`), turn effort, skill, failures, files changed.
- All transcripts under `~/.claude/projects`, cached per file by mtime+size in a cache file, refreshed every
  5 minutes in the background (every minute while the burn rate lacks the current 5-hour window).
- git (with the repository's own programs turned off, as before), `gh` for the PR, LiteLLM's price table weekly.

## Left to the builder

File split, cache file location, how the timer drives redraws, `/stats` layout.
