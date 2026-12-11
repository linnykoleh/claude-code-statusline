// The panels in the band above the prompt, each opened by its button: Project, this project over all its sessions;
// Totals, a column for each period: the session, today, this week, the last 30 days, the last 6 months; Agents, a line
// for each agent of the session. A column is a dim label, the value in bold, and a dim line of detail, as the band's
// other panels read.

import type { Color } from 'claude-code'

import { fmtElapsed, spark } from './agent-row'
import { SPINNER, clip, fmtDuration, fmtTokens, fmtUsd, printable, widthOf } from './format'
import type { Row, Seg } from './rows'
import type { ProjectTotals, Totals } from './totals'

export type Column = { label: string; value: string; detail: string }

export function totalsColumns(
  t: Totals | null,
  session: { cost: number | null; tokens: readonly number[] },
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
    { label: 'this week', value: fmtUsd(t.week.cost), detail: `${fmtTokens(t.week.tokens)} tok` },
    { label: 'last 30 days', value: fmtUsd(t.last30.cost), detail: `${fmtTokens(t.last30.tokens)} tok` },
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

/** An agent of the session as the panel shows it; one that ended stays, with the time it ended at. */
export type AgentEntry = {
  id: string
  type: string
  label: string
  running: boolean
  startTime: number
  endedAt: number | null
  tokens: number
  window: number
  cost: number | null
  samples: readonly number[]
}

const dim = (text: string): Seg => ({ text, dim: true })
const AGENT_TYPE = 20 // the type column, at most

/**
 * The Agents panel: a line of how many there are, how many run and what they cost, then a line an agent, those that
 * run first, then the newest: the mark while it runs, its type and what it does, and at the right how its tokens grew,
 * how full its context is, its cost, time and tokens.
 */
export function agentRows(list: readonly AgentEntry[], now: number, frame: number, width: number, max: number): Row[] {
  if (!list.length) return [{ left: [[dim('No agents in this session yet.')]] }]
  const running = list.filter(a => a.running).length
  const costs = list.map(a => a.cost).filter((c): c is number => c !== null)
  const head: Seg[] = [dim('agents '), { text: `${list.length}`, bold: true }]
  if (running) head.push(dim(' · '), { text: `${running} running`, color: 'warning' })
  if (costs.length) head.push(dim(` · ${fmtUsd(costs.reduce((a, b) => a + b, 0))}`))
  const shown = [...list].sort((a, b) => Number(b.running) - Number(a.running) || b.startTime - a.startTime).slice(0, max)
  const typeWidth = Math.min(AGENT_TYPE, Math.max(...shown.map(a => widthOf(printable(a.type)))))
  const rows: Row[] = [{ left: [head] }, ...shown.map(a => agentRow(a, now, frame, width, typeWidth))]
  if (list.length > shown.length) rows.push({ left: [[dim(`+${list.length - shown.length} more`)]] })

  return rows.map(r => ({ ...r, sep: { text: '' } }))
}

function agentRow(a: AgentEntry, now: number, frame: number, width: number, typeWidth: number): Row {
  const mark: Seg = a.running ? { text: `${SPINNER[frame % SPINNER.length]} `, color: 'warning' } : { text: '  ' }
  const type = clip(a.type, typeWidth).padEnd(typeWidth)
  const right = (withSpark: boolean): Seg[] => {
    const items: Seg[][] = []
    const growth = spark(a.samples)
    if (withSpark && growth) items.push([dim(growth)])
    if (a.window > 0) {
      const p = (a.tokens / a.window) * 100
      const color: Color | undefined = p >= 80 ? 'error' : p >= 50 ? 'warning' : undefined
      items.push([dim('ctx '), color ? { text: `${Math.round(p)}%`, color } : dim(`${Math.round(p)}%`)])
    }
    if (a.cost !== null) items.push([dim(fmtUsd(a.cost))])
    items.push([dim(fmtElapsed((a.endedAt ?? now) - a.startTime))], [dim(`↓ ${fmtTokens(a.tokens)}`)])

    return items.flatMap((item, i) => (i ? [dim(' · '), ...item] : item))
  }
  const fixed = widthOf(mark.text) + widthOf(type) + 2 + 2 // the gap before the label and before the right side
  let rightSegs = right(true)
  if (width - fixed - widthOf(rightSegs.map(x => x.text).join('')) < 12) rightSegs = right(false)
  const room = Math.max(8, width - fixed - widthOf(rightSegs.map(x => x.text).join('')))

  return {
    left: [[mark, { text: type, color: 'permission' }, { text: '  ' }, { text: clip(a.label, room) }]],
    right: [rightSegs],
  }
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
