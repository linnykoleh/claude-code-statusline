// The panels in the band above the prompt, each opened by its button: Project, this project over all its sessions;
// Totals, a column for each period: the session, today, this week, the last 30 days with a bar of each day's cost,
// the last 6 months. Each column is a dim label, the value in bold, and a dim line of detail, as the band's other
// panels read.

import { fmtDuration, fmtTokens, fmtUsd, printable } from './format'
import type { ProjectTotals, Totals } from './totals'

export type Column = { label: string; value: string; detail: string }

const LEVELS = '▁▂▃▄▅▆▇█'

/** One cell a value, scaled to the largest; a day with no cost is the lowest bar. */
export function dailyBars(values: readonly number[], cells: number): string {
  const shown = values.slice(-Math.max(0, cells))
  const top = Math.max(0, ...shown)

  return shown.map(v => LEVELS.charAt(top > 0 && v > 0 ? Math.max(1, Math.round((v / top) * 7)) : 0)).join('')
}

export function totalsColumns(
  t: Totals | null,
  session: { cost: number | null; tokens: readonly number[] },
  weekCommits: { commits: number; repos: number } | null,
  width: number,
): Column[] {
  const [given = 0, out = 0, written = 0, read = 0] = session.tokens
  const columns: Column[] = [
    {
      label: 'session',
      value: session.cost === null ? '$?' : `$${session.cost.toFixed(2)}`,
      detail: `${fmtTokens(given + out + written + read)} tok · out ${fmtTokens(out)}`,
    },
  ]
  if (!t) return [...columns, { label: 'all projects', value: '…', detail: 'still counting' }]
  const ratio = t.today.cost !== null && t.avgDayCost ? ` · ${Math.trunc((t.today.cost / t.avgDayCost) * 10) / 10}× avg` : ''
  columns.push(
    { label: 'today', value: fmtUsd(t.today.cost), detail: `${fmtTokens(t.today.tokens)} tok${ratio}` },
    {
      label: 'this week',
      value: fmtUsd(t.week.cost),
      detail: weekCommits ? `${weekCommits.commits} commits · ${weekCommits.repos} repos` : `${fmtTokens(t.week.tokens)} tok`,
    },
    { label: 'last 30 days', value: fmtUsd(t.last30.cost), detail: dailyBars(t.daily, Math.min(30, width - 2)) },
    { label: 'last 6 months', value: fmtUsd(t.last6m.cost), detail: `${fmtTokens(t.last6m.tokens)} tok` },
  )

  return columns
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** This project over all its sessions; its transcripts go back to `since`, as Claude Code deletes older ones. */
export function projectColumns(name: string, p: ProjectTotals | null, commits: number | null, commitsToday: number | null): Column[] {
  if (!p) return [{ label: 'project', value: printable(name) || '…', detail: 'still counting' }]
  const [, month, day] = p.since.split('-').map(Number)
  const columns: Column[] = [
    { label: 'project', value: printable(name), detail: `since ${day} ${MONTHS[(month ?? 1) - 1]}` },
    { label: 'cost', value: fmtUsd(p.cost), detail: `${fmtTokens(p.tokens)} tok` },
    {
      label: 'sessions',
      value: `${p.sessions}`,
      detail: p.cost !== null && p.sessions ? `${fmtUsd(p.cost / p.sessions)} a session` : '',
    },
    {
      label: 'with Claude',
      value: fmtDuration(p.worked, { days: false }),
      detail: p.sessions ? `${fmtDuration(p.worked / p.sessions, { days: false })} a session` : '',
    },
  ]
  if (commits !== null) {
    columns.push({ label: 'commits', value: `${commits}`, detail: commitsToday !== null ? `${commitsToday} today` : '' })
  }

  return columns
}

type Els = { Box: any; Text: any }

/** Each column as wide as the panel's width shared among the five a panel has at most. */
export const columnWidth = (bodyColumns: number) => Math.max(12, Math.floor(bodyColumns / 5))

export function drawPanel(els: Els, columns: Column[], width: number) {
  const { Box, Text } = els

  return (
    <Box flexDirection="row">
      {columns.map(c => (
        <Box key={c.label} flexDirection="column" width={width}>
          <Text dimColor wrap="truncate-end">{c.label}</Text>
          <Text bold wrap="truncate-end">{c.value}</Text>
          <Text dimColor wrap="truncate-end">{c.detail}</Text>
        </Box>
      ))}
    </Box>
  )
}
