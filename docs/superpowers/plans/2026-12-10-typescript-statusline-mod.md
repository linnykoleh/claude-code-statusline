# Status line mod in TypeScript — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the Python status line command with the `statusline` mod: five rows drawn by `ui.render` on
`StatusLine`, plus the agent rows and a `/stats` command.

**Architecture:** Pure functions (format, transcript state, totals, rows) in their own files, tested with
`claude plugin test`; one I/O file reaching disk, git and network through `$`; `register.tsx` wires timers and hooks.

**Tech Stack:** TypeScript hooks module for Claude Code 2.1.341, `claude-code` types, `claude-code/testing`.

**Spec:** `docs/superpowers/specs/2026-12-10-typescript-statusline-mod-design.md`

## Global Constraints

- Five rows at most; cut further at `e.props.maxRows`, dropping rows from the bottom.
- Bars: 14 whole cells, `█` coloured then dim `░`; any use > 0 lights one cell.
- Numbers dim; only row 1's time and cost in plain text colour; colours are theme keys.
- `+N −M` always present (`+0 −0`); counts only files inside the project's repo that git does not ignore.
- Text from transcripts, folders, branches passes `printable()` before drawing.
- git runs with `-c core.fsmonitor= -c log.showSignature=false -c safe.bareRepository=explicit` and
  `GIT_NO_LAZY_FETCH=1`.

## Review Focus

- A session with no transcript yet (new session): rows 1–2 still draw, no crash.
- Narrow terminal (80 columns): each row fits, parts dropped from the end, never wrapped.
- Short window (`maxRows` 2): only rows 1–2.
- First run with no cache: totals row absent until the scan finishes, no blocking of the render.
- Not a git repo: no branch, `+0 −0`, no commits.

---

### Task 1: Format helpers — `mod/hooks/format.ts`
Port `fmt_tokens`, `fmt_usd`, `fmt_duration(seconds, {seconds, days})`, `printable`, `clip`, `widthOf`,
`barCells(fraction) -> {full, empty}`. Test: `mod/tests/format.test.ts` with the Python test values.

### Task 2: Transcript state — `mod/hooks/transcript.ts`
Port `session.py`: `newState()`, `applyRecord(state, rec, sessionId)`, `speed(state)`, `editLines`, `patchLines`,
plus `title` from `custom-title` else `ai-title`. Test: `mod/tests/transcript.test.ts` (prompt start/end, tool
counts and errors, todos via TodoWrite and TaskCreate/TaskUpdate, files from structuredPatch, title).

### Task 3: Totals — `mod/hooks/totals.ts`
Port `usage.py` + `stats.py` pure parts: `parseFile(lines, sessionId, now)`, `summarize(files, prices, now,
limitResets)` → today, avg day, 30 days, 6 months, week, burn, per-project totals; `priceFor`, `costOf`. Test:
`mod/tests/totals.test.ts` (dedupe of repeated responses, burn on the 5h window, avg excludes today).

### Task 4: Rows — `mod/hooks/rows.tsx`
`buildRows(snapshot, columns) -> Row[]` (segments with theme colours), `fitParts`, and `drawRows(Box, Text, Link,
rows, maxRows)`. Test: `mod/tests/rows.test.ts` (80 and 200 columns, maxRows 2, `+0 −0`, plain text of each row).

### Task 5: Sources and wiring — `mod/hooks/sources.ts`, `mod/hooks/register.tsx`
Incremental transcript reads through `$.fs`, the all-transcripts scan with its cache file, prices, git
branch/dirty/commits/check-ignore, `gh pr view`; a 1 s `$.clock.every` that invalidates `ui.render`; `/stats`;
AgentRow code moved into `mod/hooks/agent-row.ts`. Manifest renamed `statusline`, version 1.0.0. Test:
`claude plugin validate mod`, `claude plugin test mod`, and a real session in tmux (`claude --plugin-dir mod`).

### Task 6: Switch over
Settings: drop the `statusLine` command, enable `statusline@cc-statusline` instead of `agent-rows@cc-statusline`.
Remove the Python package, its tests and installer; README and demo rewritten for the mod; version 1.0.0, tag,
push.
