// How numbers, times and outside text are written on the status line. Pure functions, no `$`.

export const SPINNER = ['◐', '◓', '◑', '◒'] // a mark that turns a quarter a second while something runs
export const BAR_CELLS = 10 // a pill's bar: 10 % a cell, the cell after the full ones shaded by quarters

// ESC sequences (CSI, OSC to BEL or ST, DCS/SOS/PM/APC, two-byte ones) and C1's CSI, then any other control
// character or bidi override: text from a transcript, a folder or a branch is shown, never run by the terminal.
const ESCAPE = /\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|[PX^_][^\x1b]*(?:\x1b\\)?|[ -~]?)|\x9b[0-?]*[ -/]*[@-~]/g
const CONTROL = /[\x00-\x1f\x7f-\x9f؜‎‏‪-‮⁦-⁩]/g
const WIDE = /[ᄀ-ᅟ⺀-〾ぁ-㏿㐀-䶿一-鿿ꀀ-꓏가-힣豈-﫿︰-﹏＀-｠￠-￦\u{1f300}-\u{1f64f}\u{1f900}-\u{1f9ff}\u{20000}-\u{3fffd}]/u
const ZERO = /[\p{Mn}\p{Me}​-‍︀-️]/u

export function fmtTokens(n: number): string {
  if (n >= 1e9) return `${Math.trunc(n / 1e8) / 10}B`
  if (n >= 1e7) return `${Math.trunc(n / 1e6)}M`
  if (n >= 1e6) return `${Math.trunc(n / 1e5) / 10}M`
  if (n >= 1e3) return `${Math.trunc(n / 1e3)}k`

  return `${Math.trunc(Math.max(0, n))}`
}

export function fmtUsd(x: number | null | undefined): string {
  if (x === null || x === undefined || !Number.isFinite(x)) return '$?'
  if (x >= 1000) return `$${Math.trunc(x / 100) / 10}k`
  if (x >= 10) return `$${Math.trunc(x)}`

  return `$${x.toFixed(2)}`
}

/** 45s, 14m (1m 12s with seconds), 2h 14m, 3d 4h (25h 27m without days). */
export function fmtDuration(totalSeconds: number, opts: { seconds?: boolean; days?: boolean } = {}): string {
  const s = Math.trunc(Math.max(0, totalSeconds))
  let d = Math.trunc(s / 86400)
  let h = Math.trunc((s % 86400) / 3600)
  const m = Math.trunc((s % 3600) / 60)
  if (opts.days === false) {
    d = 0
    h = Math.trunc(s / 3600)
  }
  if (d) return `${d}d ${h}h`
  if (h) return `${h}h ${m}m`
  if (m) return opts.seconds ? `${m}m ${s % 60}s` : `${m}m`

  return `${s}s`
}

/** Text on one line, without escape sequences or control characters. */
export function printable(text: unknown): string {
  return String(text ?? '')
    .replace(ESCAPE, '')
    .replace(CONTROL, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

const cellsOf = (ch: string) => (ZERO.test(ch) ? 0 : WIDE.test(ch) ? 2 : 1)

/** The columns a text takes in the terminal. */
export function widthOf(text: string): number {
  let width = 0
  for (const ch of text) width += cellsOf(ch)

  return width
}

/** Printable text at most `room` columns wide, cut with "…". */
export function clip(text: unknown, room: number): string {
  const clean = printable(text)
  if (widthOf(clean) <= room) return clean
  if (room < 2) return ''
  let out = ''
  let used = 0
  for (const ch of clean) {
    if (used + cellsOf(ch) > room - 1) break
    out += ch
    used += cellsOf(ch)
  }

  return `${out.trimEnd()}…`
}

/** A bar's fill in quarters of a cell, 2.5 % each with 10 cells; any use at all fills one quarter. */
export function barQuarters(fraction: number, cells = BAR_CELLS): number {
  const quarters = Math.max(0, Math.min(cells * 4, Math.round(fraction * cells * 4)))

  return fraction > 0 && quarters === 0 ? 1 : quarters
}

/** An MCP tool by its own name: mcp__claude_ai_Jira__jira_search is jira_search. */
export function toolName(name: string): string {
  return printable(name.startsWith('mcp__') ? name.slice(name.lastIndexOf('__') + 2) : name)
}

/** The first non-empty line of a label, printable. */
export function firstLine(label: unknown): string {
  return (
    String(label ?? '')
      .split(/[\r\n]/)
      .map(printable)
      .find(line => line !== '') ?? ''
  )
}

/** Local calendar day of a moment, YYYY-MM-DD. */
export function dayOf(ms: number): string {
  const d = new Date(ms)
  const pad = (n: number) => String(n).padStart(2, '0')

  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

/** HH:MM, local. */
export function clockOf(ms: number): string {
  const d = new Date(ms)

  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
}

export function parseTs(value: unknown): number | null {
  if (typeof value !== 'string' || !value) return null
  const ms = Date.parse(value)

  return Number.isFinite(ms) ? ms : null
}
