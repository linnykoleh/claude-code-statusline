// The five rows of the status line, built from a snapshot of the session as segments (text, colour, link), fitted to
// the width, then drawn with the surface's Box, Text and Link. Numbers are as dim as their labels; colour is for
// state and identity, in Claude Code's own theme colours so the line follows the person's theme.

import type { Color } from 'claude-code'

import {
  BAR_CELLS, SPINNER, barQuarters, clip, clockOf, fmtDuration, fmtTokens, fmtUsd, printable, toolName, widthOf,
} from './format'
import type { Totals } from './totals'
import type { RunningTool, SessionState, Turn, TurnNow } from './transcript'

export type Seg = { text: string; color?: Color; bg?: Color; dim?: boolean; bold?: boolean; href?: string }
export type Part = Seg[]
export type Row = { left: Part[]; right?: Part[]; sep?: Seg; keepLast?: number } // keepLast: so many parts at the end stay while those before them go

export type Activity = 'working' | 'needs you' | 'waiting' | ''
export type Limit = { label: string; percent: number; resetsAt: number | null } // ms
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
  tokens: SessionState['tokens']
  running: RunningTool[]
  happened: TurnNow | null
  agents: AgentsSummary
  skills: { count: number; cost: number | null } // the skills the session used; the Session panel names them
  added: number
  removed: number
  files: number
  commitsToday: number | null
  totals: Totals | null
}

export const SEP: Seg = { text: '    ' } // between the parts of a row: air, not a line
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

const dim = (text: string): Seg => ({ text, dim: true })
const paint = (color: Color, text: string, more: Partial<Seg> = {}): Seg => ({ text, color, ...more })
const plainOf = (part: Part) => part.map(s => s.text).join('')
export const widthOfPart = (part: Part) => widthOf(plainOf(part))

function join(parts: Part[], sep: Seg): Part {
  return parts.flatMap((p, i) => (i ? [sep, ...p] : p))
}

/** The columns a row's right side takes, with the gap kept before it. */
const rightWidth = (right: Part[]) => (right.length ? widthOfPart(join(right, { text: '  ' })) + GAP : 0)

/** The parts, less as many as do not fit, from the end or from before the last `keepLast`: the terminal would cut a
 * row in the middle of one. When the last `keepLast` do not fit together either, the first of them goes too. */
export function fitParts(parts: Part[], width: number, sep: Seg = SEP, keepLast = 0): Part[] {
  const kept = parts.filter(p => p.length)
  while (kept.length > Math.max(1, keepLast) && widthOfPart(join(kept, sep)) > width) kept.splice(kept.length - 1 - keepLast, 1)
  if (keepLast > 1 && widthOfPart(join(kept, sep)) > width) return fitParts(kept, width, sep, keepLast - 1)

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
  // how long the session has run and what it cost, in one quiet pill
  const spent: Part[] = []
  if (s.elapsedMs !== null) spent.push([dim('⏱ '), { text: fmtDuration(s.elapsedMs / 1000, { days: false }) }])
  if (s.cost !== null) spent.push([{ text: `$${s.cost.toFixed(2)}` }]) // with cents: a session costs dollars
  const right = spent.length ? [pill(tintOf('neutral', s.light), join(spent, dim(' · ')))] : []
  if (s.title) {
    // the name takes the room the row has left, so a narrow screen cuts it before it drops it
    const used = (left.length ? widthOfPart(join(left, SEP)) + widthOf(SEP.text) : 0) + rightWidth(right)
    left.push([{ text: clip(s.title, Math.max(TITLE_MIN, Math.min(TITLE_LEN, columns - used))) }])
  }

  return { left, right }
}

// --- pills: row 1's time and cost; row 2's gauges; row 4's agents and skills; row 5's prompt cache ---

// Rounded ends and icons from a Nerd Font (Powerline Extra and Font Awesome 4, in every Nerd Font since v2).
const CAP_L = '\ue0b6'
const CAP_R = '\ue0b4'
const ICON = { sun: '\uf185', cloud: '\uf0c2', storm: '\uf0e7', cache: '\uf254', skills: '\uf02d' }
const ROBOT = '🤖' // the agents' pill: an emoji, which every terminal can draw
// after an icon two spaces: a Nerd Font that is not Mono draws its icons wider than a cell, over the next one
const AFTER_ICON = '  '
const SHADES = ['', '░', '▒', '▓'] // a quarter, a half, three quarters of a cell, in the bar's colour
export type Tint = 'neutral' | 'green' | 'blue' | 'amber' | 'red' | 'purple' | 'pink' | 'teal'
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

/** A pill's background in the dark or the light theme: the panels above the prompt draw in the same tints. */
export const tintOf = (kind: Tint, light: boolean) => TINTS[light ? 'light' : 'dark'][kind]

const TEAL_INK = { dark: '#6fb7ba', light: '#2b7a7e' } // the cache pill's hue as text, bright enough without the tint behind it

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

/** The prompt cache: how long it stays warm, or what the next prompt writes again once it went cold. Claude Code knows
 * none before the session's first response. */
function cachePill(s: Snapshot): Part {
  const tint = TINTS[s.light ? 'light' : 'dark']
  const cache = s.cache
  if (!cache) return pill(tint.neutral, [dim(`${ICON.cache}${AFTER_ICON}no cache yet`)])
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

/** The subagents: how many there are and what they cost, zeros before the first; the tint says whether any runs, the
 * rows under the prompt name them. */
function agentsPill(s: Snapshot): Part {
  const a = s.agents
  const inner: Part = [{ text: `${ROBOT} ` }, dim(`${a.running + a.done}`)]
  if (a.cost !== null) inner.push(dim(` · ${fmtUsd(a.cost)}`))

  return pill(TINTS[s.light ? 'light' : 'dark'][a.running ? 'purple' : 'neutral'], inner)
}

/** The skills the session used: how many there are and what the work under them cost, zeros before the first, as the
 * agents' pill says of the agents; the Session panel names them. */
function skillsPill(s: Snapshot): Part {
  const { count, cost } = s.skills

  return pill(tintOf('pink', s.light), [dim(`${ICON.skills}${AFTER_ICON}${count}${cost === null ? '' : ` · ${fmtUsd(cost)}`}`)])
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
  return { left: pills, sep: { text: '  ' } }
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
  // the burn rate, last, and kept while the parts before it go; what else went wrong is in the Session panel
  const burn = burnPart(s)

  return { left: [...before, ...doing, ...after, burn], keepLast: Number(burn.length > 0) }
}

/** How fast the 5-hour window spends, and where it ends up when the window resets. */
function burnPart(s: Snapshot): Part {
  const burn = s.totals?.burn
  if (!burn || burn.ends <= s.now) return []

  return [{ text: 'Burn ' }, dim(`${fmtUsd(burn.perHour)}/h → ~${fmtUsd(burn.projected)} by ${clockOf(burn.ends)}`)]
}

// --- row 4: the work ---

export function workRow(s: Snapshot): Row {
  const work: Part = [paint('success', `+${s.added}`), { text: ' ' }, paint('error', `−${s.removed}`)]
  work.push(dim(` in ${s.files} file${s.files === 1 ? '' : 's'}`))
  if (s.commitsToday !== null) work.push(dim(` · ${s.commitsToday} commit${s.commitsToday === 1 ? '' : 's'} today`))

  return { left: [work, agentsPill(s), skillsPill(s)] }
}

// --- row 5: the tokens and the prompt cache ---

/** The tokens the session used: the input sent past the cache, the output, and the cache, written and read, in the hue
 * of the prompt cache's pill beside them. */
function tokensPart(s: Snapshot): Part {
  const [given, out, written, read] = s.tokens

  return [
    { text: 'Tokens ' },
    dim(`${fmtTokens(given + out + written + read)} (in ${fmtTokens(given)} · out ${fmtTokens(out)} · cache `),
    paint(TEAL_INK[s.light ? 'light' : 'dark'], fmtTokens(written + read)),
    dim(')'),
  ]
}

export function tokensRow(s: Snapshot): Row {
  return { left: [tokensPart(s), cachePill(s)] }
}

// --- all rows ---

/** The rows, most important first, each fitted to `columns`; empty rows left out, at most `maxRows`. A row too long for
 * its gaps gets them half as wide before it loses a part. */
export function buildRows(s: Snapshot, columns: number, maxRows: number): Row[] {
  const rows = [identityRow(s, columns), gaugesRow(s), nowRow(s), workRow(s), tokensRow(s)]
  const fitted: Row[] = []
  for (const row of rows) {
    const right = row.right?.filter(p => p.length) ?? []
    const wide = row.sep ?? SEP
    const tight = { ...wide, text: wide.text.slice(wide.text.length / 2) }
    let room = columns - rightWidth(right)
    let left = fitParts(row.left, room, tight, row.keepLast)
    let keptRight = right
    if (left.length && widthOfPart(join(left, tight)) > room) {
      keptRight = [] // the right side goes before the first part of the left does
      room = columns
      left = fitParts(row.left, room, tight, row.keepLast)
    }
    const sep = widthOfPart(join(left, wide)) <= room ? wide : tight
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
