// The panels in the band above the prompt, each opened by its button: Project, this project over all its sessions;
// Totals, a column for each period: the session, today, this week, the last 30 days, the last 6 months; Agents, a line
// for each agent of the session; Session, its todo list and the tools and skills it used. A column is a dim label, the value in
// bold, and a dim line of detail, as the band's other panels read.

import type { Color } from 'claude-code'

import { fmtElapsed, spark } from './agent-row'
import type { WorkflowRun } from './agents'
import { SPINNER, clip, fmtDuration, fmtTokens, fmtUsd, printable, toolName, widthOf } from './format'
import { pill, tintOf } from './rows'
import type { Row, Seg } from './rows'
import type { ProjectTotals, SkillCost, Totals } from './totals'
import type { Alarms, RunningTool, Todo } from './transcript'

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
  run?: string // the workflow run it belongs to
}

const dim = (text: string): Seg => ({ text, dim: true })
const AGENT_TYPE = 20 // the type column, at most
const RUN_AGENT = 28 // and of a workflow's agents, whose names are the script's

/**
 * The Agents panel: a line of how many there are, how many run and what they cost, then a line an agent, those that
 * run first, then the newest: the mark while it runs, its type and what it does, and at the right how its tokens grew,
 * how full its context is, its cost, time and tokens. A workflow is a line too, with its agents under it while it runs.
 * At most `max` lines after the first, then how many more there are.
 */
export function agentRows(
  list: readonly AgentEntry[], runs: Record<string, WorkflowRun>, now: number, frame: number, width: number, max: number,
): Row[] {
  if (!list.length) return [{ left: [[dim('No agents in this session yet.')]] }]
  const running = list.filter(a => a.running).length
  const costs = list.map(a => a.cost).filter((c): c is number => c !== null)
  const head: Seg[] = [dim('agents '), { text: `${list.length}`, bold: true }]
  if (running) head.push(dim(' · '), { text: `${running} running`, color: 'warning' })
  if (costs.length) head.push(dim(` · ${fmtUsd(costs.reduce((a, b) => a + b, 0))}`))
  const alone = list.filter(a => !a.run || !runs[a.run])
  const typeWidth = typeColumn(alone, AGENT_TYPE)
  const blocks = alone.map(a => ({ running: a.running, startTime: a.startTime, rows: [agentRow(a, now, frame, width, typeWidth)] }))
  for (const run of Object.values(runs)) {
    const agents = list.filter(a => a.run === run.id).sort((a, b) => Number(b.running) - Number(a.running) || a.startTime - b.startTime)
    if (agents.length) blocks.push(runBlock(run, agents, now, frame, width))
  }
  const lines = blocks.sort(runningThenNewest).flatMap(b => b.rows)
  const rows: Row[] = [{ left: [head] }, ...lines.slice(0, max)]
  if (lines.length > max) rows.push({ left: [[dim(`+${lines.length - max} more`)]] })

  return rows.map(r => ({ ...r, sep: { text: '' } }))
}

const runningThenNewest = (a: { running: boolean; startTime: number }, b: { running: boolean; startTime: number }) =>
  Number(b.running) - Number(a.running) || b.startTime - a.startTime
const typeColumn = (list: readonly AgentEntry[], most: number) => Math.min(most, Math.max(0, ...list.map(a => widthOf(printable(a.type)))))
const turning = (runs: boolean, frame: number): Seg => (runs ? { text: `${SPINNER[frame % SPINNER.length]} `, color: 'warning' } : { text: '  ' })

/** A workflow: its name and the phase it is in, how many of the agents it started so far are done, and what they all
 * cost, took and hold; then its agents, while any runs. */
function runBlock(run: WorkflowRun, agents: readonly AgentEntry[], now: number, frame: number, width: number) {
  const running = agents.some(a => a.running)
  const startTime = Math.min(...agents.map(a => a.startTime))
  const ended = running ? now : Math.max(...agents.map(a => a.endedAt ?? now))
  const mine = Object.values(run.agents)
  const done = mine.filter(a => a.state === 'done').length
  const failed = mine.filter(a => a.state === 'failed').length
  const costs = agents.map(a => a.cost).filter((c): c is number => c !== null)
  const right: Seg[] = [dim(`${done} of ${mine.length} done`)]
  if (failed) right.push(dim(' · '), { text: `${failed} failed`, color: 'error' })
  if (costs.length) right.push(dim(` · ${fmtUsd(costs.reduce((a, b) => a + b, 0))}`))
  right.push(dim(` · ${fmtElapsed(ended - startTime)} · ↓ ${fmtTokens(agents.reduce((n, a) => n + a.tokens, 0))}`))
  const phase = mine.filter(a => a.state === 'open').pop()?.phase
  const at = phase ? run.phases.indexOf(phase) + 1 : 0
  const phaseSegs: Seg[] = running && phase ? [dim(at ? `  phase ${at} of ${run.phases.length} ` : '  phase '), { text: printable(phase) }] : []
  const free = width - 2 - 'workflow  '.length - 2 - textWidth(right)
  const kept = free - textWidth(phaseSegs) >= 12 ? phaseSegs : []
  const name = clip(run.name, Math.max(8, free - textWidth(kept)))
  const typeWidth = typeColumn(agents, RUN_AGENT)

  return {
    running, startTime,
    rows: [
      { left: [[turning(running, frame), { text: 'workflow', color: 'permission' }, { text: `  ${name}` }, ...kept]], right: [right] },
      ...(running ? agents.map(a => indented(agentRow(a, now, frame, width - 2, typeWidth))) : []),
    ] as Row[],
  }
}

const textWidth = (segs: readonly Seg[]) => widthOf(segs.map(x => x.text).join(''))
const indented = (r: Row): Row => ({ ...r, left: [[{ text: '  ' }, ...r.left[0]!]] })

function agentRow(a: AgentEntry, now: number, frame: number, width: number, typeWidth: number): Row {
  const mark = turning(a.running, frame)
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
  if (width - fixed - textWidth(rightSegs) < 12) rightSegs = right(false)
  const room = Math.max(8, width - fixed - textWidth(rightSegs))

  return {
    left: [[mark, { text: type, color: 'permission' }, { text: '  ' }, a.run ? dim(clip(a.label, room)) : { text: clip(a.label, room) }]],
    right: [rightSegs],
  }
}

const LABEL = 8 // the Session panel's column of labels

/** What the Session panel lists: the session's todo list, the tools at work, what went wrong, the tools it called and how many failed, its
 * skills. */
export type SessionUse = {
  todos: readonly Todo[]
  running: readonly RunningTool[]
  alarms: Alarms
  counts: Record<string, number>
  errors: Record<string, number>
  skills: readonly SkillCost[]
}

const TODO_MARKS: Record<string, Seg> = { completed: { text: '✓ ', color: 'success' }, in_progress: { text: '▸ ', color: 'warning' } }

/**
 * The Session panel: what Claude means to do, its todo list, a line each; what it does now, the tools at work, on a line
 * that stays while none is, so the panel keeps its height; what went wrong in the session: API errors,
 * failing hooks, MCP servers that dropped; every tool it used, from the most used, with
 * how many of its calls failed; the skills it used by their full names, with what the work under each cost, each a pill
 * in the tint of the skills pill under the prompt. The Skill tool is not counted among the tools while the skills line names what it loaded, unless
 * one of its calls failed. The tools and skills are wrapped under their label; at most `max` lines, the last saying
 * how many more there are.
 */
export function sessionRows({ todos, running, alarms, counts, errors, skills }: SessionUse, width: number, max: number, light = false): Row[] {
  const tools = Object.entries(counts)
    .filter(([name]) => !(name === 'Skill' && skills.length && !errors[name])) // the skills line names them
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([name, n]) => {
      const item: Seg[] = [{ text: toolName(name), color: 'suggestion' }, dim(` ×${n}`)]
      if (errors[name]) item.push(dim(` (${errors[name]}`), { text: '✗', color: 'error' }, dim(')'))

      return item
    })
  const atWork = workItems(running)
  const rows = [
    ...todoRows(todos, width),
    ...section('now', atWork.length ? atWork : [[dim('nothing running')]], width),
    ...section('alarms', alarmItems(alarms), width),
    ...section('tools', tools, width),
    ...section('skills', skills.map(({ name, cost }) => pill(tintOf('pink', light), [{ text: printable(name) }, ...(cost === null ? [] : [dim(` · ${fmtUsd(cost)}`)])])), width, { text: ' ' }),
  ]
  if (rows.length === 1 && !atWork.length) return [{ left: [[dim('No tools in this session yet.')]], sep: { text: '' } }]
  if (rows.length <= max) return rows
  const kept = Math.max(1, max - 1)

  return [...rows.slice(0, kept), { left: [[dim(`+${rows.length - kept} more`)]], sep: { text: '' } }]
}

/** The tools at work, calls alike counted together: `◐ Edit refund.py`, `◐ Bash ×2`. */
function workItems(running: readonly RunningTool[]): Seg[][] {
  const alike = new Map<string, { tool: RunningTool; n: number }>()
  for (const tool of running) {
    const key = `${tool.name} ${tool.target}`
    alike.set(key, { tool, n: (alike.get(key)?.n ?? 0) + 1 })
  }

  return [...alike.values()].map(({ tool, n }) => [
    { text: '◐ ', color: 'warning' }, { text: toolName(tool.name), color: 'suggestion' },
    ...(tool.target ? [dim(` ${printable(tool.target)}`)] : []), ...(n > 1 ? [dim(` ×${n}`)] : []),
  ])
}

/** What went wrong, an item each: `API 529 ×2`, `hook ✗ Stop ×3`, `MCP ✗ jira`. */
function alarmItems({ api, hooks, mcp }: Alarms): Seg[][] {
  const times = (n: number) => (n > 1 ? [dim(` ×${n}`)] : [])
  const failed: Seg = { text: '✗', color: 'error' }

  return [
    ...Object.entries(api).map(([status, n]) => [dim('API '), { text: printable(status), color: 'warning' as const }, ...times(n)]),
    ...Object.entries(hooks).map(([event, n]) => [dim('hook '), failed, { text: ` ${printable(event)}` }, ...times(n)]),
    ...mcp.map(name => [dim('MCP '), failed, { text: ` ${printable(name)}` }]),
  ]
}

/** The todo list, a line each: `✓` done, `▸` at work, `·` waiting. */
function todoRows(todos: readonly Todo[], width: number): Row[] {
  return todos
    .filter(t => t.status !== 'deleted')
    .map((t, i) => {
      const text = clip(t.content, width - LABEL - 2)
      const item: Seg[] = [TODO_MARKS[t.status] ?? dim('· '), t.status === 'completed' ? dim(text) : { text }]

      return { left: [[dim((i ? '' : 'todo').padEnd(LABEL)), ...item]], sep: { text: '' } }
    })
}

/** A list under its label: the items joined by `sep` and wrapped to the width, the next lines set in under the label. */
function section(label: string, items: Seg[][], width: number, sep: Seg = dim(' · ')): Row[] {
  const room = width - LABEL
  const lines: Seg[][] = []
  let line: Seg[] = []
  let used = 0
  for (const item of items) {
    const itemWidth = widthOf(item.map(seg => seg.text).join(''))
    if (line.length && used + widthOf(sep.text) + itemWidth > room) {
      lines.push(line)
      line = []
      used = 0
    }
    if (line.length) {
      line.push(sep)
      used += widthOf(sep.text)
    }
    line.push(...item)
    used += itemWidth
  }
  if (line.length) lines.push(line)

  return lines.map((segs, i) => ({ left: [[dim((i ? '' : label).padEnd(LABEL)), ...segs]], sep: { text: '' } }))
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
