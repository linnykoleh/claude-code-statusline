// The five rows of the status line, built from a snapshot of the session as segments (text, colour, link), fitted to
// the width, then drawn with the surface's Box, Text and Link. Numbers are as dim as their labels; colour is for
// state and identity, in Claude Code's own theme colours so the line follows the person's theme.

import type { Color } from 'claude-code'

import {
  BAR_CELLS, SPINNER, barQuarters, clip, clockOf, fmtDuration, fmtTokens, fmtUsd, printable, toolName, widthOf,
} from './format'
import type { Totals } from './totals'
import type { RunningTool, Todo, Turn, TurnNow } from './transcript'

export type Seg = { text: string; color?: Color; bg?: Color; dim?: boolean; bold?: boolean; href?: string }
export type Part = Seg[]
export type Row = { left: Part[]; right?: Part[]; sep?: Seg; keepLast?: boolean } // keepLast: the parts before the last go first

export type Activity = 'working' | 'needs you' | 'waiting' | ''
export type Limit = { label: string; percent: number; resetsAt: number | null } // ms
export type Pr = { number: number; url: string; state: string; kind: 'pr' | 'mr' }
export type AgentsSummary = { running: number; runningTypes: [string, number][]; done: number; cost: number | null }
export type Snapshot = {
  now: number
  frame: number
  model: string
  effort: string
  fast: boolean
  thinking: boolean
  light: boolean // the person's theme is a light one: the pills' tints follow it
  turnEffort: string
  project: string
  branch: string
  dirty: boolean
  issueUrl: string
  title: string
  elapsedMs: number | null
  cost: number | null
  context: number | null
  limits: Limit[]
  activity: Activity
  turn: Turn | null
  promptCost: number | null
  speed: number | null
  cache: { warm: boolean; expiresAt?: number; recache?: number } | null
  running: RunningTool[]
  counts: Record<string, number>
  errors: Record<string, number>
  happened: TurnNow | null
  agents: AgentsSummary | null
  skills: string[] // the skills the session loaded, in the order it loaded them
  todos: Todo[]
  added: number
  removed: number
  files: number
  commitsToday: number | null
  pr: Pr | null
  totals: Totals | null
}

const SEP: Seg = { text: ' │ ', dim: true }
const DOT: Seg = { text: ' · ', dim: true }
const GAP = 2 // columns kept between the left and the right of row 1
const TITLE_LEN = 42 // the session's name at most; less when row 1 has less room
const TITLE_MIN = 16 // below this the name is cut no further: the row's fitting drops it whole
const RUNNING_TOOL_MS = 15 * 60_000 // a tool that started earlier and never got its result is not shown
const ISSUE_KEY = /([A-Z][A-Z0-9]+-\d+)/
const DENIALS: Record<string, string> = {
  'automode-blocked': 'auto-blocked',
  'user-rejected': 'rejected',
  'permission-rule': 'blocked by rule',
}
const REVIEW: Record<string, Color> = { approved: 'success', changes_requested: 'error' }

const dim = (text: string): Seg => ({ text, dim: true })
const paint = (color: Color, text: string, more: Partial<Seg> = {}): Seg => ({ text, color, ...more })
const plainOf = (part: Part) => part.map(s => s.text).join('')
export const widthOfPart = (part: Part) => widthOf(plainOf(part))

function join(parts: Part[], sep: Seg): Part {
  return parts.flatMap((p, i) => (i ? [sep, ...p] : p))
}

/** The columns a row's right side takes, with the gap kept before it. */
const rightWidth = (right: Part[]) => (right.length ? widthOfPart(join(right, { text: '  ' })) + GAP : 0)

/** The parts, less as many from the end as do not fit: the terminal would cut a row in the middle of one. */
export function fitParts(parts: Part[], width: number, sep: Seg = SEP, keepLast = false): Part[] {
  const kept = parts.filter(p => p.length)
  while (kept.length > 1 && widthOfPart(join(kept, sep)) > width) kept.splice(keepLast ? kept.length - 2 : kept.length - 1, 1)

  return kept
}

// --- row 1: identity ---

function modelTag(s: Snapshot): Part {
  const out: Part = [paint('claude', printable(s.model), { bold: true })]
  // the turn's own effort, in yellow, only where it is known to differ from the session's: a skill or ultrathink
  // raised it for this turn (max·turn)
  if (s.turnEffort && s.effort && s.turnEffort !== s.effort) out.push(paint('warning', ` ${printable(s.turnEffort)}·turn`))
  else if (s.effort || s.turnEffort) out.push(paint('claude', ` ${printable(s.effort || s.turnEffort)}`))
  if (s.fast) out.push(paint('warning', ' fast'))
  if (!s.thinking) out.push(dim(' no think'))

  return out
}

function branchPart(branch: string, dirty: boolean, issueUrl: string): Part {
  const name = clip(branch, 40)
  const m = ISSUE_KEY.exec(name)
  const out: Part = [dim('⎇ ')]
  if (m) {
    const key = m[1]!
    out.push(paint('permission', name.slice(0, m.index)))
    out.push(paint('permission', key, { bold: true, ...(issueUrl ? { href: issueUrl.replace('{key}', key) } : {}) }))
    out.push(paint('permission', name.slice(m.index + key.length)))
  } else {
    out.push(paint('permission', name))
  }
  if (dirty) out.push(paint('warning', '*'))

  return out.filter(seg => seg.text)
}

export function identityRow(s: Snapshot, columns = Infinity): Row {
  const left: Part[] = []
  if (s.model) left.push(modelTag(s))
  if (s.project) left.push([{ text: printable(s.project), bold: true }])
  if (s.branch) left.push(branchPart(s.branch, s.dirty, s.issueUrl))
  const right: Part[] = []
  if (s.elapsedMs !== null) right.push([dim('⏱ '), { text: fmtDuration(s.elapsedMs / 1000, { days: false }) }])
  if (s.cost !== null) right.push([{ text: `$${s.cost.toFixed(2)}` }]) // with cents: a session costs dollars
  if (s.title) {
    // the name takes the room the row has left, so a narrow screen cuts it before it drops it
    const used = (left.length ? widthOfPart(join(left, SEP)) + widthOf(SEP.text) : 0) + rightWidth(right)
    left.push([{ text: clip(s.title, Math.max(TITLE_MIN, Math.min(TITLE_LEN, columns - used))) }])
  }

  return { left, right }
}

// --- pills: row 2's gauges; row 4's prompt cache and agents; row 5's skills ---

// Rounded ends and icons from a Nerd Font (Powerline Extra and Font Awesome 4, in every Nerd Font since v2).
const CAP_L = '\ue0b6'
const CAP_R = '\ue0b4'
const ICON = { sun: '\uf185', cloud: '\uf0c2', storm: '\uf0e7', cache: '\uf254', skills: '\uf02d' }
const ROBOT = '🤖' // the agents' pill: an emoji, which every terminal can draw
// after an icon two spaces: a Nerd Font that is not Mono draws its icons wider than a cell, over the next one
const AFTER_ICON = '  '
const SHADES = ['', '░', '▒', '▓'] // a quarter, a half, three quarters of a cell, in the bar's colour
type Tint = 'neutral' | 'green' | 'blue' | 'amber' | 'red' | 'purple' | 'pink' | 'teal'
const TINTS: Record<'dark' | 'light', Record<Tint, string>> = {
  dark: {
    neutral: '#2a2d36', green: '#1d3325', blue: '#1c2c42', amber: '#3d3218',
    red: '#45222a', purple: '#2e2545', pink: '#43243a', teal: '#1b3437',
  },
  light: {
    neutral: '#e8eaf0', green: '#dff3e4', blue: '#dde9fb', amber: '#fbefd2',
    red: '#fbdde0', purple: '#ebe3fb', pink: '#fbe1ef', teal: '#dcf2f3',
  },
}

/** A pill: its content on a tinted background between two rounded ends of that tint. */
export function pill(bg: string, inner: Part): Part {
  return [{ text: CAP_L, color: bg }, ...inner.map(seg => ({ ...seg, bg })), { text: CAP_R, color: bg }]
}

/** Full cells, then one shaded by quarters in the same colour, then the dim track: every cell is drawn whole, so
 * nothing is left blank between the fill and the track. */
function bar(fraction: number, color: Color, cells = BAR_CELLS): Part {
  const quarters = barQuarters(fraction, cells)
  const fill = '█'.repeat(Math.floor(quarters / 4)) + SHADES[quarters % 4]
  const out: Part = []
  if (fill) out.push(paint(color, fill))
  if (fill.length < cells) out.push(dim('░'.repeat(cells - fill.length)))

  return out
}

const contextColor = (p: number): Color => (p < 50 ? 'success' : p < 80 ? 'warning' : 'error')
const contextTint = (p: number): Tint => (p < 50 ? 'green' : p < 80 ? 'amber' : 'red')
const limitColor = (p: number): Color => (p < 70 ? 'suggestion' : p < 90 ? 'warning' : 'error')
const limitTint = (p: number): Tint => (p < 70 ? 'blue' : p < 90 ? 'amber' : 'red')

/** The prompt cache: how long it stays warm, or what the next prompt writes again once it went cold. */
function cachePill(s: Snapshot): Part {
  const tint = TINTS[s.light ? 'light' : 'dark']
  const cache = s.cache
  if (!cache) return []
  const left = cache.expiresAt !== undefined ? cache.expiresAt - s.now : null
  if (cache.warm && left !== null && left > 0) {
    const soon = left < 60_000
    const text = `${ICON.cache}${AFTER_ICON}cache ${fmtDuration(left / 1000)} left`

    return pill(tint[soon ? 'amber' : 'teal'], [soon ? paint('warning', text) : dim(text)])
  }
  const cold: Part = [paint('warning', `${ICON.cache}${AFTER_ICON}cache cold`)]
  if (cache.recache && cache.recache > 0) cold.push(dim(` · +${fmtTokens(cache.recache)} tok`))

  return pill(tint.amber, cold)
}

/** The subagents: how many there are and what they cost; the tint says whether any runs, the rows under the prompt
 * name them. */
function agentsPill(s: Snapshot): Part {
  const a = s.agents
  if (!a || a.running + a.done === 0) return []
  const inner: Part = [{ text: `${ROBOT} ` }, dim(`${a.running + a.done}`)]
  if (a.cost !== null) inner.push(dim(` · ${fmtUsd(a.cost)}`))

  return pill(TINTS[s.light ? 'light' : 'dark'][a.running ? 'purple' : 'neutral'], inner)
}

const SKILLS_LEN = 32 // the columns the skills' names take; the ones that do not fit are counted as "+N"

/** The skills the session loaded, by name without their plugin: as many as fit, then how many more. */
function skillsPill(s: Snapshot): Part {
  if (!s.skills.length) return []
  const names = s.skills.map(skill => printable(skill.slice(skill.lastIndexOf(':') + 1)))
  let shown = 1
  while (shown < names.length && widthOf(names.slice(0, shown + 1).join(', ')) <= SKILLS_LEN) shown++
  const more = names.length - shown
  const text = `${ICON.skills}${AFTER_ICON}skill${names.length === 1 ? '' : 's'} ${clip(names.slice(0, shown).join(', '), SKILLS_LEN)}${more ? ` +${more}` : ''}`

  return pill(TINTS[s.light ? 'light' : 'dark'].pink, [dim(text)])
}

export function gaugesRow(s: Snapshot): Row {
  const tint = TINTS[s.light ? 'light' : 'dark']
  const pills: Part[] = []
  if (s.context !== null) {
    const p = s.context
    const icon = p < 50 ? ICON.sun : p < 80 ? ICON.cloud : ICON.storm
    pills.push(pill(tint[contextTint(p)], [paint(contextColor(p), `${icon}${AFTER_ICON}`), ...bar(p / 100, contextColor(p)), paint(contextColor(p), ` ${Math.round(p)}%`)]))
  }
  for (const limit of s.limits) {
    const p = limit.percent
    const inner: Part = [dim(`${limit.label === 'Week' ? '7d' : limit.label} `), ...bar(p / 100, limitColor(p)), paint(limitColor(p), ` ${Math.round(p)}%`)]
    if (limit.resetsAt !== null) inner.push(dim(` · ${fmtDuration((limit.resetsAt - s.now) / 1000)}`))
    pills.push(pill(tint[limitTint(p)], inner))
  }
  return { left: pills, sep: { text: ' ' } }
}

// --- row 3: what the session does now ---

function turnPart(s: Snapshot): Part {
  let mark: Seg
  if (s.activity === 'working') mark = paint('success', SPINNER[s.frame % SPINNER.length]!)
  else if (s.activity === 'needs you') mark = paint('permission', '◉')
  else if (s.activity === 'waiting' && s.turn) mark = paint('suggestion', '○')
  else return []
  const turn = s.turn
  if (!turn) return [mark]
  const took = s.activity === 'waiting' ? turn.took : s.now - turn.start
  let text = `#${turn.n}`
  if (took !== null) text += ` ${fmtDuration(took / 1000, { seconds: true })}`
  if (s.promptCost !== null) text += ` · ${fmtUsd(s.promptCost)}`
  if (s.speed) text += ` · ${Math.round(s.speed)} tok/s`

  return [mark, dim(` ${text}`)]
}

function waitingPart(s: Snapshot): Part {
  return s.turn?.end ? [dim(`idle ${fmtDuration((s.now - s.turn.end) / 1000)}`)] : []
}

export function nowRow(s: Snapshot): Row {
  const busy = s.activity === 'working' || s.activity === 'needs you'
  const happened = s.happened
  const before: Part[] = [turnPart(s)]
  if (s.activity === 'needs you') before.push([paint('permission', 'needs you', { bold: true })])
  if (s.activity === 'waiting') before.push(waitingPart(s))
  if (busy && happened?.skill) {
    before.push([dim('skill '), paint('suggestion', clip(happened.skill.split(':').pop(), 30))])
  }
  const doing = s.running
    .filter(t => t.start !== null && s.now - t.start < RUNNING_TOOL_MS)
    .sort((a, b) => (a.start ?? 0) - (b.start ?? 0))
    .slice(-2)
    .map(t => [paint('warning', '◐ '), paint('suggestion', toolName(t.name)), ...(t.target ? [dim(` ${printable(t.target)}`)] : [])])
  const after: Part[] = []
  if (happened?.failed) {
    const f = happened.failed
    after.push([paint('error', '✗ '), paint('suggestion', toolName(f.name)), ...(f.target ? [dim(` ${printable(f.target)}`)] : [])])
  }
  const denied = Object.entries(happened?.denied ?? {}).sort()
  if (denied.length) {
    after.push([paint('warning', '⊘ '), dim(denied.map(([kind, n]) => `${n} ${DENIALS[kind] ?? printable(kind)}`).join(' · '))])
  }
  const burn = burnPart(s)

  // the burn rate last, and kept while the parts before it go; the alarms start row 5
  return { left: [...before, ...doing, ...after, burn], keepLast: burn.length > 0 }
}

/** How fast the 5-hour window spends, and where it ends up when the window resets. */
function burnPart(s: Snapshot): Part {
  const burn = s.totals?.burn
  if (!burn || burn.ends <= s.now) return []

  return [{ text: 'Burn ' }, dim(`${fmtUsd(burn.perHour)}/h → ~${fmtUsd(burn.projected)} by ${clockOf(burn.ends)}`)]
}

/** What else went wrong in the prompt: API errors, failing hooks, MCP servers that dropped. */
function alarmsPart(s: Snapshot): Part {
  const happened = s.happened
  const alarms: string[] = []
  if (happened?.api) alarms.push(`API ${printable(happened.api.status)}${happened.api.n > 1 ? ` ×${happened.api.n}` : ''}`)
  if (happened?.hooks.length) alarms.push(`hook ✗ ${happened.hooks.map(printable).join(', ')}`)
  if (happened?.mcp.length) alarms.push(`MCP ✗ ${happened.mcp.map(printable).join(', ')}`)

  return alarms.length ? [paint('warning', '⚠ '), dim(alarms.join(' · '))] : []
}

/** The four tools the session used most, with how many of their calls failed: the start of row 5. */
function doneTools(s: Snapshot): Part[] {
  return Object.entries(s.counts)
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .slice(0, 4)
    .map(([name, n]) => {
      const part: Part = [paint('success', '✓ '), paint('suggestion', toolName(name)), dim(` ×${n}`)]
      const failed = s.errors[name]
      if (failed) part.push(dim(` (${failed}`), paint('error', '✗'), dim(')'))

      return part
    })
}

// --- row 4: the work ---

function prPart(pr: Pr | null): Part {
  if (!pr) return []
  const label = pr.kind === 'mr' ? `MR !${pr.number}` : `PR #${pr.number}`
  const href = /^https?:\/\//.test(pr.url) ? { href: printable(pr.url) } : {}
  const out: Part = [paint('suggestion', label, href)]
  if (pr.state) out.push(paint(REVIEW[pr.state] ?? 'inactive', ` ${printable(pr.state.replace(/_/g, ' '))}`, REVIEW[pr.state] ? {} : { dim: true }))

  return out
}

function todoPart(todos: readonly Todo[]): Part {
  const list = todos.filter(t => t.status !== 'deleted')
  if (!list.length) return []
  const done = list.filter(t => t.status === 'completed').length
  const progress = dim(` (${done}/${list.length})`)
  if (done === list.length) return [paint('success', '✓ '), { text: 'All done' }, progress]
  const current = list.find(t => t.status === 'in_progress') ?? list.find(t => t.status !== 'completed')!

  return [paint('warning', '▸ '), { text: clip(current.content, 48) }, progress]
}

export function workRow(s: Snapshot): Row {
  const work: Part = [paint('success', `+${s.added}`), { text: ' ' }, paint('error', `−${s.removed}`)]
  if (s.files) work.push(dim(` in ${s.files} file${s.files === 1 ? '' : 's'}`))
  if (s.commitsToday !== null) work.push(dim(` · ${s.commitsToday} commit${s.commitsToday === 1 ? '' : 's'} today`))
  const pr = prPart(s.pr)
  if (pr.length) work.push(DOT, ...pr)

  return { left: [work, cachePill(s), agentsPill(s), todoPart(s.todos)] }
}

// --- row 5: what else went wrong in the prompt, the tools the session used most, and its skills ---

/** The alarms first, so a narrow row keeps them, then the tools used most, then the skills loaded. Today, the week and
 * the project are panels above the prompt; the burn rate ends row 3. */
export function totalsRow(s: Snapshot): Row {
  return { left: [alarmsPart(s), ...doneTools(s), skillsPill(s)] }
}

// --- all rows ---

/** The rows, most important first, each fitted to `columns`; empty rows left out, at most `maxRows`. */
export function buildRows(s: Snapshot, columns: number, maxRows: number): Row[] {
  const rows = [identityRow(s, columns), gaugesRow(s), nowRow(s), workRow(s), totalsRow(s)]
  const fitted: Row[] = []
  for (const row of rows) {
    const right = row.right?.filter(p => p.length) ?? []
    const room = columns - rightWidth(right)
    const sep = row.sep ?? SEP
    let left = fitParts(row.left, room, sep, row.keepLast)
    let keptRight = right
    if (left.length && widthOfPart(join(left, sep)) > room) {
      keptRight = [] // the right side goes before the first part of the left does
      left = fitParts(row.left, columns, sep, row.keepLast)
    }
    if (left.length || keptRight.length) fitted.push({ left, right: keptRight, sep })
  }

  return fitted.slice(0, Math.max(0, maxRows))
}

/** A row as plain text, for tests and `/totals`. */
export function plainRow(row: Row, columns: number): string {
  const left = plainOf(join(row.left, row.sep ?? SEP))
  const right = plainOf(join(row.right ?? [], { text: '  ' }))
  if (!right) return left

  return `${left}${' '.repeat(Math.max(GAP, columns - widthOf(left) - widthOf(right)))}${right}`
}

type Els = { Box: any; Text: any; Link: any }

function drawSeg(els: Els, seg: Seg, key: string) {
  const { Text, Link } = els
  const text = (
    <Text key={key} color={seg.color} backgroundColor={seg.bg} dimColor={seg.dim || undefined} bold={seg.bold || undefined} wrap="truncate-end">
      {seg.text}
    </Text>
  )

  return seg.href ? <Link key={`${key}l`} href={seg.href}>{text}</Link> : text
}

/** The rows drawn: each a line of segments, the right side of row 1 pushed to the edge. */
export function drawRows(els: Els, rows: Row[]) {
  const { Box, Text } = els

  return (
    <Box flexDirection="column">
      {rows.map((row, r) => (
        <Box key={`r${r}`} flexDirection="row">
          <Text wrap="truncate-end">{join(row.left, row.sep ?? SEP).map((seg, i) => drawSeg(els, seg, `l${i}`))}</Text>
          {row.right && row.right.length ? <Box flexGrow={1} minWidth={GAP} /> : null}
          {row.right && row.right.length ? (
            <Text wrap="truncate-end">{join(row.right, { text: '  ' }).map((seg, i) => drawSeg(els, seg, `r${i}`))}</Text>
          ) : null}
        </Box>
      ))}
    </Box>
  )
}
