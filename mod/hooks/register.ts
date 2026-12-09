import type { EngineInterface, Register, RenderPropsOf, Timer } from 'claude-code'

// Each row of the agent list under the prompt, drawn as one line fitted to its columns: while the agent runs, a
// yellow mark that turns; the agent's type and what it does; and on the right how its tokens grew, how full its
// context is, what it cost, how long it has run and its tokens. Numbers are as dim as their labels; colour is for
// state alone. A row that does not run has two spaces where the mark turns, so the types stay in one column.
//
// ◓ general-purpose  Running compare.py        ▂▄▆█▇ · ctx 53% · $0.84 · 6m 33s · ↓ 106k

type Row = RenderPropsOf['AgentRow']
type Part = { text: string; styled: string }
type Item = Part & { keep: number } // the higher, the longer it stays when the row is narrow

const TURNING = ['◐', '◓', '◑', '◒']
const LEVELS = '▁▂▃▄▅▆▇█'
const FRAME_MS = 1000 // a quarter turn a second, as fast as the status line's mark, which turns at each update
const SPARK_CELLS = 8
const LABEL_MIN = 16 // the label is clipped down to this before anything on the right goes
const GAP = 2
const LIVE = new Set(['pending', 'running', 'waiting']) // the time runs on; other rows keep the time they ended at

// ESC sequences (CSI, OSC to BEL or ST, DCS/SOS/PM/APC, two-byte ones) and C1's CSI, then any other control
// character or bidi override: a label is a model's text, and only our own SGR may reach the row.
const ESCAPE = /\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|[PX^_][^\x1b]*(?:\x1b\\)?|[ -~]?)|\x9b[0-?]*[ -/]*[@-~]/g
const CONTROL = /[\x00-\x1f\x7f-\x9f؜‎‏‪-‮⁦-⁩]/g
const WIDE = /[ᄀ-ᅟ⺀-〾ぁ-㏿㐀-䶿一-鿿ꀀ-꓏가-힣豈-﫿︰-﹏＀-｠￠-￦\u{1f300}-\u{1f64f}\u{1f900}-\u{1f9ff}\u{20000}-\u{3fffd}]/u
const ZERO = /[\p{Mn}\p{Me}​-‍︀-️]/u

const dim = (text: string) => `\x1b[2m${text}\x1b[22m`
const paint = (code: number, text: string) => `\x1b[${code}m${text}\x1b[39m`
const YELLOW = 33
const RED = 31
const BLUE = 34

// What the module keeps between drawings; a reload starts them over.
const endedAt = new Map<string, number>() // when a row was first seen ended, so its time stands still
const parents = new Map<string, string | undefined>() // a nested row's connector takes two columns a level
let timer: Timer | undefined

export const register: Register = on => {
  on('ui.render', { component: 'AgentRow' }, async ($, e, next) => {
    let body: string | undefined
    try {
      body = await drawRow($, e.surface, e.props)
    } catch {
      body = undefined
    }

    return body === undefined ? next(e) : next({ ...e, props: { ...e.props, body } })
  })
}

async function drawRow($: EngineInterface, surface: string, row: Row): Promise<string | undefined> {
  const { id, columns, startTime } = row
  const isOurs = surface === 'terminal' && row.body === undefined // a body already set is the person's settings'
  if (!isOurs || typeof id !== 'string' || typeof columns !== 'number' || columns < 1 || !Number.isFinite(startTime)) {
    return undefined
  }
  const now = await $.clock.now()
  const status = String(row.status)
  forget(Array.isArray(row.rowIds) ? row.rowIds : [id])
  parents.set(id, row.parentId)
  if (LIVE.has(status)) {
    endedAt.delete(id)
  } else if (!endedAt.has(id)) {
    endedAt.set(id, now)
  }
  const isRunning = status === 'running'
  if (isRunning) {
    turnWhileRunning($)
  }

  const type = printable(row.type)
  const mark = isRunning ? paint(YELLOW, TURNING[Math.floor(now / FRAME_MS) % TURNING.length]!) : ' '
  const head = { text: `${TURNING[0]} ${type}  `, styled: `${mark} ${paint(BLUE, type)}  ` }

  return fit(head, firstLine(row.label), rightItems(row, now), columns - 2 * depthOf(id))
}

function rightItems(row: Row, now: number): Item[] {
  const items: Item[] = []
  const growth = spark(Array.isArray(row.tokenSamples) ? row.tokenSamples : [])
  if (growth) {
    items.push({ text: growth, styled: dim(growth), keep: 0 })
  }
  const tokens = Number(row.tokenCount) || 0
  const window = Number(row.contextWindowSize) || 0
  if (window > 0) {
    const percent = (tokens / window) * 100
    const shown = `${Math.round(percent)}%`
    const styled = percent >= 80 ? paint(RED, shown) : percent >= 50 ? paint(YELLOW, shown) : dim(shown)
    items.push({ text: `ctx ${shown}`, styled: `${dim('ctx')} ${styled}`, keep: 2 })
  }
  const usd = row.cost?.usd
  if (typeof usd === 'number' && Number.isFinite(usd)) {
    const cost = fmtUsd(usd)
    items.push({ text: cost, styled: dim(cost), keep: 3 })
  }
  const elapsed = fmtElapsed((endedAt.get(row.id) ?? now) - row.startTime)
  items.push({ text: elapsed, styled: dim(elapsed), keep: 4 })
  const count = `↓ ${fmtTokens(tokens)}`
  items.push({ text: count, styled: dim(count), keep: 1 })

  return items
}

// The label is clipped first, down to LABEL_MIN; then the right side gives up its items, the least kept first,
// until only the time is left.
function fit(head: Part, label: string, items: Item[], columns: number): string {
  for (let level = 0; ; level++) {
    const kept = items.filter(item => item.keep >= level)
    const right = {
      text: kept.map(item => item.text).join(' · '),
      styled: kept.map(item => item.styled).join(dim(' · ')),
    }
    const room = columns - widthOf(head.text) - GAP - widthOf(right.text)
    if (room >= Math.min(widthOf(label), LABEL_MIN) || kept.length <= 1) {
      const shown = clip(label, room)
      const pad = Math.max(GAP, columns - widthOf(head.text) - widthOf(shown) - widthOf(right.text))

      return `${head.styled}${shown}${' '.repeat(pad)}${right.styled}`
    }
  }
}

// While a row runs, the rows are drawn again each frame so its mark turns and its seconds tick; the timer stops once
// no agent with a row runs.
function turnWhileRunning($: EngineInterface): void {
  if (timer === undefined) {
    timer = $.clock.every(FRAME_MS, () => void tick($))
  }
}

async function tick($: EngineInterface): Promise<void> {
  const agents = await $.agent.list().catch(() => [])
  if (agents.some(agent => agent.hasRow && agent.status === 'running')) {
    $.ui.invalidate('ui.render')

    return
  }
  timer?.cancel()
  timer = undefined
}

function forget(rowIds: readonly string[]): void {
  for (const map of [endedAt, parents]) {
    for (const id of map.keys()) {
      if (!rowIds.includes(id)) {
        map.delete(id)
      }
    }
  }
}

function depthOf(id: string): number {
  let depth = 0
  for (let at = parents.get(id); at !== undefined && depth < 8; at = parents.get(at)) {
    depth += 1
  }

  return depth
}

export function printable(text: unknown): string {
  return String(text ?? '')
    .replace(ESCAPE, '')
    .replace(CONTROL, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

function firstLine(label: unknown): string {
  return (
    String(label ?? '')
      .split(/[\r\n]/)
      .map(printable)
      .find(line => line !== '') ?? ''
  )
}

const cellsOf = (ch: string) => (ZERO.test(ch) ? 0 : WIDE.test(ch) ? 2 : 1)

export function widthOf(text: string): number {
  let width = 0
  for (const ch of text) {
    width += cellsOf(ch)
  }

  return width
}

function clip(text: string, room: number): string {
  if (widthOf(text) <= room) {
    return text
  }
  if (room < 2) {
    return ''
  }
  let out = ''
  let used = 0
  for (const ch of text) {
    if (used + cellsOf(ch) > room - 1) {
      break
    }
    out += ch
    used += cellsOf(ch)
  }

  return `${out.trimEnd()}…`
}

// The growth between readings about five seconds apart, the last few, each scaled to the largest: a flat line is
// an agent that has stopped moving. Readings start at 0, and the first one holds the whole prompt, so growth
// counts from there.
export function spark(samples: readonly number[]): string {
  const read = samples.filter(Number.isFinite)
  const first = read.findIndex(n => n > 0)
  const recent = (first < 0 ? [] : read.slice(first)).slice(-(SPARK_CELLS + 1))
  const growth = recent.slice(1).map((n, i) => Math.max(0, n - (recent[i] ?? n)))
  const top = Math.max(0, ...growth)

  return growth.map(d => LEVELS.charAt(d > 0 ? Math.max(1, Math.round((d / top) * 7)) : 0)).join('')
}

// As the status line's fmt_tokens, fmt_usd and fmt_duration with seconds.
export function fmtTokens(n: number): string {
  if (n >= 1e9) return `${Math.trunc(n / 1e8) / 10}B`
  if (n >= 1e7) return `${Math.trunc(n / 1e6)}M`
  if (n >= 1e6) return `${Math.trunc(n / 1e5) / 10}M`
  if (n >= 1e3) return `${Math.trunc(n / 1e3)}k`

  return `${Math.trunc(Math.max(0, n))}`
}

export function fmtUsd(x: number): string {
  if (x >= 1000) return `$${Math.trunc(x / 100) / 10}k`
  if (x >= 10) return `$${Math.trunc(x)}`

  return `$${x.toFixed(2)}`
}

export function fmtElapsed(ms: number): string {
  const s = Math.trunc(Math.max(0, ms) / 1000)
  const d = Math.trunc(s / 86400)
  const h = Math.trunc((s % 86400) / 3600)
  const m = Math.trunc((s % 3600) / 60)
  if (d) return `${d}d ${h}h`
  if (h) return `${h}h ${m}m`
  if (m) return `${m}m ${s % 60}s`

  return `${s}s`
}
