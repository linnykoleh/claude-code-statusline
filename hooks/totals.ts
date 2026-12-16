// Token usage of all transcripts, bucketed by local day, and the totals the status line shows: today, the average
// day, 30 days, 6 months, this week, the burn rate of the 5-hour window, and each project over all its sessions.
// Pure: the caller reads the files and runs git.

import { dayOf, parseTs } from './format'
import { addTokens, tokensOf } from './transcript'
import type { Tokens } from './transcript'

export const KINDS = ['input', 'output', 'cache_write', 'cache_write_1h', 'cache_read'] as const
export type Price = Partial<Record<(typeof KINDS)[number], number>>
export type Prices = Record<string, Price>
export type FileUsage = {
  days: Record<string, Tokens>
  recent: [number, string, number[]][] // ms, model, counts: the last 24 hours, for the burn rate
  cwd: string
  lastTs: number | null
  worked: number // seconds Claude worked on its prompts
}
export type Period = { tokens: number; cost: number | null }
export type Burn = { perHour: number; projected: number; ends: number }
export type ProjectTotals = {
  tokens: number
  cost: number | null
  sessions: number
  worked: number
  since: string
  cwd: string
}
export type Totals = {
  generated: number
  today: Period
  avgDayCost: number | null
  last30: Period
  last6m: Period
  week: Period
  burn: Burn | null
  projects: Record<string, ProjectTotals>
}

const HOUR = 3600_000
const DAY = 24 * HOUR
const BLOCK = 5 * HOUR // Claude usage limits reset in 5-hour windows
export const RECENT_MS = DAY
export const LOOKBACK_MS = 30 * DAY // projects and repos you worked in this recently

export function totalTokens(tokens: Tokens): number {
  return Object.values(tokens).reduce((n, counts) => n + counts.reduce((a, b) => a + b, 0), 0)
}

export function priceFor(model: string, prices: Prices): Price | null {
  return prices[model] ?? prices[model.replace(/-\d{8}$/, '')] ?? null
}

/** API-equivalent cost in USD; null when a model that was used has no known price. */
export function costOf(tokens: Tokens, prices: Prices): number | null {
  let total = 0
  for (const [model, counts] of Object.entries(tokens)) {
    if (!counts.some(Boolean)) continue
    const p = priceFor(model, prices)
    if (!p) return null
    counts.forEach((n, i) => {
      const kind = KINDS[i]!
      total += n * (p[kind] ?? p.cache_write ?? 0)
    })
  }

  return total
}

export type SkillCost = { name: string; cost: number | null }

/** What the work under each skill cost; null where no response is marked with it, or a model has no known price. */
export function skillCosts(skills: Record<string, Tokens>, prices: Prices): SkillCost[] {
  return Object.entries(skills).map(([name, tokens]) => ({ name, cost: Object.keys(tokens).length ? costOf(tokens, prices) : null }))
}

/** What the work under all the skills cost: zero before the first. */
export function skillsCost(skills: Record<string, Tokens>, prices: Prices): number | null {
  const all: Tokens = {}
  for (const tokens of Object.values(skills)) for (const [model, counts] of Object.entries(tokens)) addTokens(all, model, counts)

  return costOf(all, prices)
}

/** Usage of one transcript, from its lines. */
export function parseFile(lines: Iterable<string>, sessionId: string, now: number): FileUsage {
  const out: FileUsage = { days: {}, recent: [], cwd: '', lastTs: null, worked: 0 }
  const seen = new Set<string>()
  const worked = new Map<string, number>()
  let prompt: string | null = null
  for (const line of lines) {
    if (!line) continue
    let rec: any
    try {
      rec = JSON.parse(line)
    } catch {
      continue
    }
    if (!rec || typeof rec !== 'object') continue
    if (!out.cwd && typeof rec.cwd === 'string') out.cwd = rec.cwd
    if (rec.type === 'user' && humanPrompt(rec)) {
      prompt = typeof rec.timestamp === 'string' ? rec.timestamp : null
    } else if (rec.type === 'system' && rec.subtype === 'turn_duration' && prompt !== null && typeof rec.durationMs === 'number') {
      worked.set(prompt, Math.max(worked.get(prompt) ?? 0, rec.durationMs / 1000))
    }
    if (rec.type !== 'assistant') continue
    if (rec.sessionId !== undefined && rec.sessionId !== null && rec.sessionId !== sessionId) continue
    const msg = rec.message ?? {}
    const ts = parseTs(rec.timestamp)
    if (!msg.usage || !msg.model || ts === null) continue
    const key = `${msg.id}/${rec.requestId}`
    if (seen.has(key)) continue
    seen.add(key)
    const counts = tokensOf(msg.usage)
    addTokens((out.days[dayOf(ts)] ??= {}), msg.model, counts)
    if (now - ts < RECENT_MS) out.recent.push([ts, msg.model, counts])
    out.lastTs = out.lastTs === null ? ts : Math.max(out.lastTs, ts)
  }
  out.worked = [...worked.values()].reduce((a, b) => a + b, 0)

  return out
}

function humanPrompt(rec: any): boolean {
  const kind = rec.origin && typeof rec.origin === 'object' ? rec.origin.kind : rec.turnOrigin

  return kind === 'human'
}

/** The session a transcript belongs to: its own name, or the session folder of a subagent's. */
export function ownerSession(relParts: readonly string[]): string {
  return relParts.length === 2 ? relParts[1]!.replace(/\.jsonl$/, '') : relParts[1]!
}

function localMidnight(ms: number, daysBack = 0): Date {
  const d = new Date(ms)

  return new Date(d.getFullYear(), d.getMonth(), d.getDate() - daysBack)
}

export function monthsAgo(ms: number, months: number): Date {
  const d = new Date(ms)
  const target = new Date(d.getFullYear(), d.getMonth() - months, 1)
  const last = new Date(target.getFullYear(), target.getMonth() + 1, 0).getDate()

  return new Date(target.getFullYear(), target.getMonth(), Math.min(d.getDate(), last))
}

/** Monday of the week `ms` falls in, at local midnight. */
export function mondayOf(ms: number): Date {
  const d = localMidnight(ms)

  return new Date(d.getFullYear(), d.getMonth(), d.getDate() - ((d.getDay() + 6) % 7))
}

/** `files` is keyed by the transcript's path relative to the projects folder (`<project>/<session>.jsonl`, …). */
export function summarize(files: Record<string, FileUsage>, prices: Prices, now: number, limitResets: number | null): Totals {
  const days: Record<string, Tokens> = {}
  for (const data of Object.values(files)) {
    for (const [day, tokens] of Object.entries(data.days)) {
      const bucket = (days[day] ??= {})
      for (const [model, counts] of Object.entries(tokens)) addTokens(bucket, model, counts)
    }
  }
  const today = dayOf(now)
  const period = (start: string): Period => {
    const tokens: Tokens = {}
    for (const [day, t] of Object.entries(days)) {
      if (day >= start) for (const [model, counts] of Object.entries(t)) addTokens(tokens, model, counts)
    }

    return { tokens: totalTokens(tokens), cost: costOf(tokens, prices) }
  }
  const monthAgo = dayOf(localMidnight(now, 29).getTime())
  const previous = Object.entries(days)
    .filter(([day]) => day >= monthAgo && day < today)
    .map(([, t]) => costOf(t, prices))
    .filter((c): c is number => !!c)

  return {
    generated: now,
    today: period(today),
    avgDayCost: previous.length ? previous.reduce((a, b) => a + b, 0) / previous.length : null,
    last30: period(monthAgo),
    last6m: period(dayOf(monthsAgo(now, 6).getTime())),
    week: period(dayOf(mondayOf(now).getTime())),
    burn: burnRate(files, prices, now, limitResets),
    projects: projectTotals(files, prices, now),
  }
}

function projectTotals(files: Record<string, FileUsage>, prices: Prices, now: number): Record<string, ProjectTotals> {
  const groups: Record<string, [string[], FileUsage][]> = {}
  for (const [rel, data] of Object.entries(files)) {
    const parts = rel.split('/')
    ;(groups[parts[0]!] ??= []).push([parts, data])
  }
  const totals: Record<string, ProjectTotals> = {}
  for (const [folder, entries] of Object.entries(groups)) {
    if (!entries.some(([, d]) => d.lastTs !== null && now - d.lastTs < LOOKBACK_MS)) continue
    const tokens: Tokens = {}
    const allDays: string[] = []
    for (const [, d] of entries) {
      for (const [day, t] of Object.entries(d.days)) {
        allDays.push(day)
        for (const [model, counts] of Object.entries(t)) addTokens(tokens, model, counts)
      }
    }
    if (!allDays.length) continue
    const sessions = entries.filter(([parts]) => parts.length === 2)
    totals[folder] = {
      tokens: totalTokens(tokens),
      cost: costOf(tokens, prices),
      sessions: sessions.length,
      worked: entries.reduce((n, [, d]) => n + (d.worked || 0), 0),
      since: allDays.reduce((a, b) => (a < b ? a : b)),
      cwd: sessions.map(([, d]) => d.cwd).find(Boolean) ?? '',
    }
  }

  return totals
}

function recentResponses(files: Record<string, FileUsage>, since: number): [number, string, number[]][] {
  return Object.values(files)
    .flatMap(d => d.recent.filter(r => r[0] >= since))
    .sort((a, b) => a[0] - b[0])
}

/**
 * Cost rate of the current 5-hour window and where it ends up when the window closes. The window is the 5h limit's
 * when Claude Code reports it; otherwise it is guessed as ccusage does.
 */
export function burnRate(files: Record<string, FileUsage>, prices: Prices, now: number, resetsAt: number | null): Burn | null {
  const [block, end] = resetsAt ? [recentResponses(files, resetsAt - BLOCK), resetsAt] : guessedBlock(files, now)
  if (!block.length || now >= end) return null
  const tokens: Tokens = {}
  for (const [, model, counts] of block) addTokens(tokens, model, counts)
  const cost = costOf(tokens, prices)
  const elapsed = block[block.length - 1]![0] - block[0]![0]
  if (cost === null || elapsed < 60_000) return null
  const perHour = (cost / elapsed) * HOUR

  return { perHour, projected: cost + (perHour * Math.max(0, end - now)) / HOUR, ends: end }
}

function guessedBlock(files: Record<string, FileUsage>, now: number): [[number, string, number[]][], number] {
  let start: number | null = null
  let last = 0
  let block: [number, string, number[]][] = []
  for (const r of recentResponses(files, now - 2 * BLOCK)) {
    const ts = r[0]
    if (start === null || ts >= start + BLOCK || ts - last >= BLOCK) {
      start = ts - (ts % HOUR)
      block = []
    }
    block.push(r)
    last = ts
  }
  if (!block.length || start === null || now - last >= BLOCK) return [[], now]

  return [block, start + BLOCK]
}
