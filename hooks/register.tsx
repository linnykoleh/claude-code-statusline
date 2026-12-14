// The status line as a Claude Code mod: four rows under the prompt (identity, gauges, what runs now, the work), the
// Project, Totals, Agents and Session panels above it, the rows of the agent list, and /totals.
//
// The render hook only reads what timers keep up to date, so drawing never waits on git, a transcript or the network:
// every second the session's transcript is read from where it stopped and the line redrawn; every few seconds git
// and the agents; every minute the pull request and the commits; every five minutes all transcripts are summed up.

import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import { registerAgentRows } from './agent-row'
import { dayOf, firstLine, fmtDuration, fmtTokens, fmtUsd, parseTs } from './format'
import { agentRows, columnWidth, drawPanel, projectColumns, sessionRows, totalsColumns } from './panel'
import type { AgentEntry } from './panel'
import { buildRows, drawRows, plainRow } from './rows'
import type { AgentsSummary, Activity, Limit, Pr, Row, Snapshot } from './rows'
import {
  branchStatus, changedFiles, countCommits, paths, projectChanges, pullRequest, repoTop, scanTotals,
  syncSession,
} from './sources'
import type { Paths, SessionData } from './sources'
import type { Totals } from './totals'
import { newState, speed } from './transcript'
import type { OpenPanel } from '../types'

type $ = EngineInterface
type Stamp = { at: number; busy: boolean }

const FRAME_MS = 1000
const GIT_MS = 5_000
const SLOW_MS = 60_000
const TOTALS_MS = 5 * 60_000
const BURN_RETRY_MS = 60_000 // how soon totals are counted again while the burn rate is not of this 5-hour window
const LIMITS: Record<string, string> = { five_hour: '5h', seven_day: 'Week' }

// What the module keeps; a reload starts it over and the timers fill it again within seconds.
let where: Paths | null = null
let issueUrl = '' // the plugin's option: the tracker's URL with {key}
let sessionId = ''
let transcript = ''
let session: SessionData = { main: newState(), agents: {} }
let frame = 0
let model = ''
let effort = ''
let fast = false
let thinking = true
let light = false
let project = ''
let projectFolder = ''
let cwd = ''
let top: string | null = null
let branch = { branch: '', dirty: false }
let change = { added: 0, removed: 0, files: 0 }
let commitsToday: number | null = null
let pr: Pr | null = null
let totals: Totals | null = null
let totalsResets: number | null = null // the end of the 5-hour window the totals were counted with
let projectCommits: number | null = null
let knownLimits: Limit[] = []
let promptCost = { start: null as number | null, base: null as number | null, cost: null as number | null }
const agentsSeen = new Map<string, AgentEntry>() // every agent of the session, those Claude Code has dropped too
const stamps: Record<'frame' | 'git' | 'slow' | 'totals', Stamp> = {
  frame: { at: 0, busy: false },
  git: { at: 0, busy: false },
  slow: { at: 0, busy: false },
  totals: { at: 0, busy: false },
}
let ticker: { cancel(): void } | undefined
// which panel above the prompt is open, if any: one at a time, as tabs; kept across reloads
const openPanel = atom({ plugin: 'statusline', key: 'openPanel' } as const, null)

export const register: Register = (on, options) => {
  issueUrl = typeof options.issueUrl === 'string' ? options.issueUrl : ''
  registerAgentRows(on)

  on('session.start', async ($, e, next) => {
    const result = await next(e)
    await $.command.register({ name: 'totals', description: 'Tokens and cost of today, this week, 30 days and 6 months, and of this project' })
    ticker?.cancel()
    ticker = $.clock.every(FRAME_MS, () => void tick($))
    void tick($)

    return result
  })

  on('session.end', async ($, e, next) => {
    ticker?.cancel()
    ticker = undefined

    return next(e)
  })

  on('ui.render', { component: 'StatusLine' }, async ($, e, next) => {
    if (e.surface !== 'terminal' || e.props.isManaged) return next(e)
    const snap = await snapshot($).catch(() => null)
    if (!snap) return next(e)
    const { Box, Text, Link } = $.ui.resolve(e)
    const rows = buildRows(snap, Math.max(20, e.props.columns - 2), e.props.maxRows)

    return rows.length ? drawRows({ Box, Text, Link }, rows) : next(e)
  })

  // the band above the prompt: the Project, Totals, Agents and Session buttons, and the panel the pressed one opens
  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    if (e.props.hasSurvey) return next(e)
    const { Box, Button, Text, Link } = $.ui.resolve(e)
    const open = await read($, openPanel)
    const toggle = (panel: OpenPanel) => update($, openPanel, now => (now === panel ? null : panel))
    const buttons = (
      <Box flexDirection="row" justifyContent="flex-end" columnGap={2}>
        <Button key="project" plain label={open === 'project' ? 'Project ▴' : 'Project ▾'} onPress={() => toggle('project')} />
        <Button key="totals" plain label={open === 'totals' ? 'Totals ▴' : 'Totals ▾'} onPress={() => toggle('totals')} />
        <Button key="agents" plain label={open === 'agents' ? 'Agents ▴' : 'Agents ▾'} onPress={() => toggle('agents')} />
        <Button key="session" plain label={open === 'session' ? 'Session ▴' : 'Session ▾'} onPress={() => toggle('session')} />
      </Box>
    )
    if (!open) return buttons
    await ensureSession($)
    if (open === 'agents' || open === 'session') {
      let rows: Row[]
      if (open === 'session') {
        const s = session.main
        rows = sessionRows(s.counts, s.errors, s.skills, e.props.bodyColumns, Math.max(3, Math.min(10, e.props.maxRows - 1)))
      } else {
        await readAgents($)
        const max = Math.max(3, Math.min(10, e.props.maxRows - 4))
        rows = agentRows([...agentsSeen.values()], await $.clock.now(), frame, e.props.bodyColumns, max)
      }

      return (
        <Box flexDirection="column">
          {buttons}
          {drawRows({ Box, Text, Link }, rows)}
        </Box>
      )
    }
    const width = columnWidth(e.props.bodyColumns)
    const columns =
      open === 'project'
        ? projectColumns(project, totals?.projects[projectFolder] ?? null, projectCommits, commitsToday)
        : totalsColumns(totals, { cost: (await $.session.usage()).cost?.usd ?? null, tokens: session.main.tokens })

    return (
      <Box flexDirection="column">
        {buttons}
        {drawPanel({ Box, Text }, columns, width)}
      </Box>
    )
  })

  on('command.run', { command: 'totals' }, async $ => ({ text: await totalsText($) })).catch(() => ({
    text: 'The totals could not be read just now; try again in a moment.',
  }))
}

// --- timers ---

async function tick($: $): Promise<void> {
  frame += 1
  const now = await $.clock.now()
  await run(stamps.frame, now, 0, () => readSession($))
  $.ui.invalidate('ui.render')
  void run(stamps.git, now, GIT_MS, () => readGit($))
  void run(stamps.slow, now, SLOW_MS, () => readSlow($))
  // counted again at once when the 5-hour window becomes known or renews, so the burn rate is of that window; every
  // minute while it has no rate yet (too early in the window); else every five minutes
  const resets = fiveHourResets()
  const every = totals && resets !== totalsResets ? 0 : resets !== null && totals?.burn?.ends !== resets ? BURN_RETRY_MS : TOTALS_MS
  void run(stamps.totals, now, every, () => readTotals($))
}

/** Runs `work` when its period has passed and it is not already running. */
async function run(stamp: Stamp, now: number, every: number, work: () => Promise<void>): Promise<void> {
  if (stamp.busy || (stamp.at && now - stamp.at < every)) return
  stamp.busy = true
  try {
    await work()
  } catch {
    // the next period tries again
  } finally {
    stamp.at = now
    stamp.busy = false
  }
}

async function readSession($: $): Promise<void> {
  where ??= await paths($)
  const [id, info, root, here, current] = await Promise.all([
    $.session.id(), $.session.info(), $.session.root(), $.session.cwd(), $.session.model(),
  ])
  if (id !== sessionId) {
    // a new session, or /clear: start over
    sessionId = id
    session = { main: newState(), agents: {} }
    agentsSeen.clear()
    promptCost = { start: null, base: null, cost: null }
    stamps.git.at = stamps.slow.at = 0
  }
  model = current
  cwd = here
  project = root.split('/').filter(Boolean).pop() ?? ''
  transcript = info.transcriptPath
  projectFolder = transcript.split('/').slice(-2, -1)[0] ?? ''
  if (transcript) session = await syncSession($, transcript, sessionId, session)
}

async function readGit($: $): Promise<void> {
  await readModelSettings($)
  if (!cwd) return
  top = await repoTop($, cwd)
  branch = top ? await branchStatus($, cwd) : { branch: '', dirty: false }
  change = await projectChanges($, changedFiles(session), top ?? cwd, cwd)
  await readAgents($)
}

async function readSlow($: $): Promise<void> {
  if (!top) {
    commitsToday = projectCommits = null
    pr = null

    return
  }
  const now = await $.clock.now()
  const midnight = new Date(`${dayOf(now)}T00:00:00`)
  commitsToday = (await countCommits($, [top], midnight)).commits
  const since = totals?.projects[projectFolder]?.since
  projectCommits = since ? (await countCommits($, [top], new Date(`${since}T00:00:00`))).commits : null
  pr = await pullRequest($, cwd)
}

async function readTotals($: $): Promise<void> {
  where ??= await paths($)
  const now = await $.clock.now()
  readLimits((await $.session.usage()).rateLimits) // the burn rate's window is the 5-hour limit's: know it first
  const resets = fiveHourResets()
  totals = await scanTotals($, where, now, resets)
  totalsResets = resets
}

async function readAgents($: $): Promise<void> {
  const now = await $.clock.now()
  for (const a of await $.agent.list().catch(() => [])) {
    if (a.kind !== 'local_agent') continue
    const running = ['pending', 'running', 'waiting'].includes(a.status)
    const had = agentsSeen.get(a.id)
    agentsSeen.set(a.id, {
      id: a.id,
      type: a.type || 'agent',
      label: firstLine(a.label || a.description),
      running,
      startTime: a.startTime,
      endedAt: running ? null : (had?.endedAt ?? now),
      tokens: a.tokenCount,
      window: a.contextWindowSize ?? 0,
      cost: a.cost?.usd ?? null,
      samples: a.tokenSamples ?? [],
    })
  }
}

/** The session's effort (what Claude Code also gives hooks and Bash as CLAUDE_EFFORT), fast mode, thinking, theme. */
async function readModelSettings($: $): Promise<void> {
  // CLAUDE_EFFORT is not always there: keep the level last read, else the one settings.json starts sessions at
  const level = await $.env.get('CLAUDE_EFFORT').catch(() => undefined)
  if (level) effort = level
  else if (!effort && where) effort = await settingsEffort($, where)
  const rows = await $.config.list().catch(() => [])
  fast = rows.find(r => r.key === 'fast')?.value === true
  thinking = rows.find(r => r.key === 'thinking')?.value !== false
  light = /light/i.test(String(rows.find(r => r.key === 'theme')?.value ?? ''))
}

/** The effort level Claude Code's own settings start a session at; empty when they name none. */
async function settingsEffort($: $, p: Paths): Promise<string> {
  try {
    const level = JSON.parse((await $.fs.read(`${p.claude}/settings.json`)) as string).effortLevel

    return typeof level === 'string' ? level : ''
  } catch {
    return ''
  }
}

/** The 5-hour and weekly limits the engine reports, kept while a moment reports none. */
function readLimits(rateLimits: readonly { kind: string; percentUsed: number; resetsAt?: string }[]): Limit[] {
  const limits = rateLimits
    .filter(l => LIMITS[l.kind])
    .map(l => ({ label: LIMITS[l.kind]!, percent: l.percentUsed, resetsAt: parseTs(l.resetsAt) }))
  if (limits.length) knownLimits = limits

  return limits
}

function fiveHourResets(): number | null {
  return knownLimits.find(l => l.label === '5h')?.resetsAt ?? null
}

// --- the snapshot a drawing reads ---

/** What the session is, read now where a drawing comes before the first tick. */
async function ensureSession($: $): Promise<void> {
  if (!sessionId) await run(stamps.frame, await $.clock.now(), 0, () => readSession($))
}

async function snapshot($: $): Promise<Snapshot> {
  await ensureSession($)
  const [now, usage, info] = await Promise.all([$.clock.now(), $.session.usage(), $.session.info()])
  const s = session.main
  const limits = readLimits(usage.rateLimits)
  const shown = (limits.length ? limits : knownLimits).map(l => (l.resetsAt !== null && l.resetsAt <= now ? { ...l, percent: 0, resetsAt: null } : l))
  const status = info.state?.status
  const activity: Activity =
    status === 'busy' ? 'working' : status === 'waiting' ? 'needs you' : status === 'idle' ? 'waiting' : s.turn?.busy ? 'working' : s.turn ? 'waiting' : ''
  const cost = usage.cost?.usd ?? null
  const context = usage.context.percent ?? (usage.context.window ? 0 : null)

  return {
    now,
    frame,
    model: prettyModel(model),
    effort,
    fast,
    thinking,
    light,
    turnEffort: activity === 'working' || activity === 'needs you' ? s.now.effort : '',
    project,
    branch: branch.branch,
    dirty: branch.dirty,
    issueUrl,
    title: s.title || s.aiTitle,
    elapsedMs: now - usage.startedAt,
    cost,
    context,
    limits: shown,
    activity,
    turn: s.turn,
    promptCost: turnCost(s.turn?.start ?? null, cost),
    speed: speed(s),
    cache: usage.promptCache
      ? {
          warm: usage.promptCache.isWarm,
          ...(usage.promptCache.expiresAt !== undefined ? { expiresAt: usage.promptCache.expiresAt } : {}),
          ...(usage.promptCache.recacheTokens !== undefined ? { recache: usage.promptCache.recacheTokens } : {}),
        }
      : null,
    running: Object.values(s.running),
    happened: s.now,
    agents: agentsSummary(),
    skills: s.skills.length,
    todos: s.todos,
    added: change.added,
    removed: change.removed,
    files: change.files,
    commitsToday,
    pr,
    totals,
  }
}

/** What the current prompt has cost: the session's cost now, less the last cost seen before the prompt began. */
function turnCost(start: number | null, total: number | null): number | null {
  if (total === null) return null
  if (promptCost.start !== start) promptCost = { start, base: promptCost.cost, cost: total }
  promptCost.cost = total
  const base = promptCost.base

  return start !== null && base !== null && base <= total ? total - base : null
}

function agentsSummary(): AgentsSummary | null {
  if (!agentsSeen.size) return null
  const running = [...agentsSeen.values()].filter(a => a.running)
  const types = new Map<string, number>()
  for (const a of running) types.set(a.type, (types.get(a.type) ?? 0) + 1)
  const costs = [...agentsSeen.values()].map(a => a.cost)

  return {
    running: running.length,
    runningTypes: [...types.entries()].sort((a, b) => b[1] - a[1]),
    done: agentsSeen.size - running.length,
    cost: costs.some(c => c !== null) ? costs.reduce<number>((n, c) => n + (c ?? 0), 0) : null,
  }
}

/** claude-opus-5-5 → Opus 5.5; claude-sonnet-4-5-20250929[1m] → Sonnet 4.5 1M. A display name stays as it is. */
export function prettyModel(id: string): string {
  const m = /^claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:-\d{8})?(\[1m\])?$/i.exec(id.trim())
  if (!m) return id

  return `${m[1]![0]!.toUpperCase()}${m[1]!.slice(1)} ${m[2]}${m[3] ? `.${m[3]}` : ''}${m[4] ? ' 1M' : ''}`
}

// --- /totals ---

async function totalsText($: $): Promise<string> {
  const snap = await snapshot($)
  const lines = buildRows(snap, 200, 5).map(row => plainRow(row, 120))
  const t = totals
  const [given, out, written, read] = session.main.tokens
  lines.push('', `Session tokens ${fmtTokens(given + out + written + read)} (in ${fmtTokens(given)} · out ${fmtTokens(out)} · cache ${fmtTokens(written + read)})`)
  if (t) {
    const period = (label: string, p: { tokens: number; cost: number | null }) => `${label} ${fmtTokens(p.tokens)} tok · ${fmtUsd(p.cost)}`
    lines.push(period('Today', t.today), period('This week', t.week), period('Last 30 days', t.last30), period('Last 6 months', t.last6m))
    const p = t.projects[projectFolder]
    if (p) {
      lines.push(`Project ${project}: ${fmtTokens(p.tokens)} tok · ${fmtUsd(p.cost)} · ${p.sessions} sessions · ${fmtDuration(p.worked, { days: false })} with Claude · since ${p.since}`)
    }
  } else {
    lines.push('Totals are still being counted.')
  }

  return lines.join('\n')
}
