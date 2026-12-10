// Everything the status line reads from outside the engine's own figures: transcripts, git, gh, the price table and
// the cache, all through `$`. The render hook never waits on these: timers refresh them into module variables.

import type { EngineInterface } from 'claude-code'

import { applyLine, newState, addChanged, utf8Length } from './transcript'
import type { Lines, SessionState } from './transcript'
import { LOOKBACK_MS, ownerSession, parseFile, summarize } from './totals'
import type { FileUsage, Prices, Totals } from './totals'

type $ = EngineInterface

const GIT_FLAGS = ['-c', 'core.fsmonitor=', '-c', 'log.showSignature=false', '-c', 'safe.bareRepository=explicit']
// The same settings for the git that another program runs (gh), through the environment (git 2.31+), which outranks
// the repository's own config: a .git that came with a download must not get its programs run.
const GIT_SAFE_ENV: Record<string, string> = {
  GIT_NO_LAZY_FETCH: '1',
  GIT_CONFIG_COUNT: '3',
  GIT_CONFIG_KEY_0: 'core.fsmonitor',
  GIT_CONFIG_VALUE_0: '',
  GIT_CONFIG_KEY_1: 'log.showSignature',
  GIT_CONFIG_VALUE_1: 'false',
  GIT_CONFIG_KEY_2: 'safe.bareRepository',
  GIT_CONFIG_VALUE_2: 'explicit',
}
const PRICES_URL = 'https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json'
const PRICES_MAX_AGE = 7 * 24 * 3600_000
const CACHE_VERSION = 2 // 1 read no transcript over 4 MiB

export type Paths = { home: string; claude: string; projects: string; cache: string }

export async function paths($: $): Promise<Paths> {
  const home = (await $.env.get('HOME')) ?? ''
  const claude = (await $.env.get('CLAUDE_CONFIG_DIR')) || `${home}/.claude`
  const xdg = (await $.env.get('XDG_CACHE_HOME')) || `${home}/.cache`

  return { home, claude, projects: `${claude}/projects`, cache: `${xdg}/claude-code-statusline-mod` }
}

// --- reading files ---

const CHUNK = 4 << 20 // what one $.fs.read returns at most

/**
 * The whole lines a file gained since `offset` (bytes), and the offset after the last of them. Read 4 MiB at a time,
 * each read starting where a line starts, so a character cut at a read's end is in the part read again next time. A
 * line longer than a read (a huge tool result) is skipped; the last line, still being written, waits for the next call.
 */
export type Files = { stat: (path: string) => Promise<{ kind: string; size: number }>; read: (path: string, options: { offset: number; length: number }) => Promise<unknown> }

/** The engine's reads, for readGrowth: `$` is only ever called at the call site. */
function reader($: $): Files {
  return { stat: path => $.fs.stat(path), read: (path, options) => $.fs.read(path, options) }
}

export async function readGrowth(fs: Files, path: string, offset: number, chunk = CHUNK) {
  const stat = await fs.stat(path).catch(() => null)
  if (!stat || stat.kind !== 'file') return null
  const start = stat.size < offset ? 0 : offset // rewritten: read it again
  const lines: string[] = []
  let at = start
  let skipping = false
  while (at < stat.size) {
    const length = Math.min(chunk, stat.size - at)
    const text = (await fs.read(path, { offset: at, length }).catch(() => null)) as string | null
    if (text === null) break
    const end = text.lastIndexOf('\n')
    if (end < 0) {
      if (length < chunk) break
      skipping = true
      at += length

      continue
    }
    const done = text.slice(0, end)
    const from = skipping ? done.indexOf('\n') + 1 : 0 // the rest of a skipped line goes too
    if (!skipping || from > 0) lines.push(...done.slice(from).split('\n'))
    skipping = false
    at += utf8Length(done) + 1
  }

  return { lines, offset: at, reset: start === 0 && offset > 0 }
}

async function list($: $, path: string) {
  return $.fs.list(path).catch(() => [])
}

/** Transcripts of a session's subagents: `<session>/subagents/**\/agent-*.jsonl`, a few levels deep. */
async function subagentLogs($: $, sessionDir: string, depth = 4): Promise<string[]> {
  const out: string[] = []
  const walk = async (dir: string, left: number) => {
    for (const e of await list($, dir)) {
      const path = `${dir}/${e.name}`
      if (e.kind === 'dir' && left > 0) await walk(path, left - 1)
      else if (e.kind === 'file' && e.name.startsWith('agent-') && e.name.endsWith('.jsonl')) out.push(path)
    }
  }
  await walk(`${sessionDir}/subagents`, depth)

  return out
}

// --- the session's own transcript and its subagents' ---

export type SessionData = { main: SessionState; agents: Record<string, SessionState> }

export async function syncSession($: $, transcript: string, sessionId: string, data: SessionData): Promise<SessionData> {
  const main = await syncOne($, transcript, sessionId, data.main)
  const agents: Record<string, SessionState> = {}
  for (const log of await subagentLogs($, transcript.replace(/\.jsonl$/, ''))) {
    agents[log] = await syncOne($, log, sessionId, data.agents[log] ?? newState())
  }

  return { main, agents }
}

async function syncOne($: $, path: string, sessionId: string, state: SessionState): Promise<SessionState> {
  const got = await readGrowth(reader($), path, state.offset)
  if (!got) return state
  const next = got.reset ? newState() : state
  for (const line of got.lines) applyLine(next, line, sessionId)
  next.offset = got.offset

  return next
}

/** Files the session and its agents changed, with the lines added and removed in each. */
export function changedFiles(data: SessionData): Record<string, Lines> {
  const files: Record<string, Lines> = {}
  for (const s of [data.main, ...Object.values(data.agents)]) {
    for (const [path, lines] of Object.entries(s.files)) addChanged(files, path, lines)
  }

  return files
}

// --- git ---

export async function git($: $, cwd: string, args: string[], timeoutMs = 2000, stdin?: string): Promise<string | null> {
  try {
    const r = await $.process.run(['git', ...GIT_FLAGS, '-C', cwd, ...args], {
      env: { GIT_NO_LAZY_FETCH: '1', GIT_OPTIONAL_LOCKS: '0' },
      timeoutMs,
      ...(stdin !== undefined ? { stdin } : {}),
    })

    return r.exitCode === 0 ? r.stdout : null
  } catch {
    return null
  }
}

/** Whether the repository's own config (not yours) names a filter program, which `git status` would run. */
async function hasOwnFilters($: $, cwd: string): Promise<boolean> {
  try {
    const r = await $.process.run(
      ['git', ...GIT_FLAGS, '-C', cwd, 'config', '--show-scope', '--get-regexp', '^filter\\..+\\.(clean|process)$'],
      { timeoutMs: 2000 },
    )
    if (r.exitCode !== 0 && r.exitCode !== 1) return true

    return r.stdout.split('\n').some(line => ['local', 'worktree'].includes(line.split('\t')[0] ?? ''))
  } catch {
    return true
  }
}

export async function branchStatus($: $, cwd: string): Promise<{ branch: string; dirty: boolean }> {
  const out = (await hasOwnFilters($, cwd))
    ? null
    : await git($, cwd, ['status', '--porcelain=v2', '--branch', '--ignore-submodules=dirty'], 1500)
  if (out === null) {
    const head = await git($, cwd, ['symbolic-ref', '--quiet', '--short', 'HEAD'])

    return { branch: head?.trim() ?? '', dirty: false }
  }
  let branch = ''
  let dirty = false
  for (const line of out.split('\n')) {
    if (line.startsWith('# branch.head ')) {
      const head = line.slice('# branch.head '.length)
      branch = head === '(detached)' ? '' : head
    } else if (line && !line.startsWith('#')) {
      dirty = true
    }
  }

  return { branch, dirty }
}

export async function repoTop($: $, cwd: string): Promise<string | null> {
  return (await git($, cwd, ['rev-parse', '--show-toplevel']))?.trim() || null
}

/** Your commits (author = the repo's user.email) since a moment, over the repos. */
export async function countCommits($: $, repos: string[], since: Date): Promise<{ commits: number; repos: number }> {
  let commits = 0
  let active = 0
  for (const repo of repos) {
    const email = (await git($, repo, ['config', 'user.email']))?.trim()
    if (!email) continue
    const out = await git($, repo, ['log', '--all', `--since=${since.toISOString()}`, `--author=${email}`, '--format=%H'], 5000)
    const n = new Set((out ?? '').split(/\s+/).filter(Boolean)).size
    commits += n
    if (n) active++
  }

  return { commits, repos: active }
}

/** The lines added and removed, and the files, of the changes inside the repo at `root` that git does not ignore. */
export async function projectChanges($: $, files: Record<string, Lines>, root: string, cwd: string) {
  const inside: Record<string, Lines> = {}
  for (const [path, lines] of Object.entries(files)) {
    const full = normalize(path.startsWith('/') ? path : `${cwd}/${path}`)
    if (full === root || full.startsWith(`${root}/`)) addChanged(inside, full, lines)
  }
  const names = Object.keys(inside)
  if (names.length) {
    const out = await git($, root, ['check-ignore', '-z', '--stdin'], 2000, `${names.join('\0')}\0`)
    for (const ignored of (out ?? '').split('\0').filter(Boolean)) {
      delete inside[normalize(ignored.startsWith('/') ? ignored : `${root}/${ignored}`)]
    }
  }
  const all = Object.values(inside)

  return { added: all.reduce((n, l) => n + l[0], 0), removed: all.reduce((n, l) => n + l[1], 0), files: all.length }
}

function normalize(path: string): string {
  const out: string[] = []
  for (const part of path.split('/')) {
    if (!part || part === '.') continue
    if (part === '..') out.pop()
    else out.push(part)
  }

  return `/${out.join('/')}`
}

/**
 * The branch's pull request with its review state, from `gh`; null without gh, a PR or a network. gh runs git in the
 * folder: with the safe settings, and not at all where the repository's own config names a filter program.
 */
export async function pullRequest($: $, cwd: string) {
  if (await hasOwnFilters($, cwd)) return null
  try {
    const r = await $.process.run(['gh', 'pr', 'view', '--json', 'number,url,reviewDecision,state,isDraft'], {
      cwd,
      timeoutMs: 8000,
      env: { ...GIT_SAFE_ENV, GH_PROMPT_DISABLED: '1', NO_COLOR: '1' },
    })
    if (r.exitCode !== 0) return null
    const pr = JSON.parse(r.stdout)
    if (typeof pr?.number !== 'number') return null
    const state = pr.state === 'MERGED' ? 'merged' : pr.state === 'CLOSED' ? 'closed' : pr.isDraft ? 'draft'
      : String(pr.reviewDecision ?? '').toLowerCase().replace('review_required', 'pending')

    return { number: pr.number, url: String(pr.url ?? ''), state, kind: 'pr' as const }
  } catch {
    return null
  }
}

// --- the cache folder ---

async function readJson<T>($: $, path: string): Promise<T | null> {
  try {
    return JSON.parse((await $.fs.read(path)) as string) as T
  } catch {
    return null
  }
}

async function writeJson($: $, dir: string, name: string, data: unknown): Promise<void> {
  try {
    await $.process.run(['mkdir', '-p', '-m', '700', dir], { timeoutMs: 2000 })
    await $.fs.write(`${dir}/${name}.tmp`, JSON.stringify(data))
    await $.fs.rename(`${dir}/${name}.tmp`, `${dir}/${name}`)
  } catch {
    // no cache this time; the next refresh tries again
  }
}

// --- prices ---

export async function loadPrices($: $, p: Paths, now: number): Promise<Prices> {
  const path = `${p.cache}/prices.json`
  const stat = await $.fs.stat(path).catch(() => null)
  if (!stat || now - stat.mtimeMs > PRICES_MAX_AGE) {
    // curl, not $.http: the table is over the 4 MiB a mod's fetch returns; read back in pieces
    const full = `${p.cache}/litellm-prices.json`
    try {
      await $.process.run(['mkdir', '-p', '-m', '700', p.cache], { timeoutMs: 2000 })
      const r = await $.process.run(['curl', '-fsSL', '--max-time', '20', '-o', full, PRICES_URL], { timeoutMs: 25_000 })
      const got = r.exitCode === 0 ? await readGrowth(reader($), full, 0) : null
      if (got) {
        const table = JSON.parse(got.lines.join('\n')) as Record<string, any>
        const prices: Prices = {}
        for (const [name, e] of Object.entries(table)) {
          if (!name.startsWith('claude-') || !e || typeof e !== 'object') continue
          prices[name] = {
            input: e.input_cost_per_token || 0,
            output: e.output_cost_per_token || 0,
            cache_write: e.cache_creation_input_token_cost || 0,
            cache_write_1h: e.cache_creation_input_token_cost_above_1hr || e.cache_creation_input_token_cost || 0,
            cache_read: e.cache_read_input_token_cost || 0,
          }
        }
        if (Object.keys(prices).length) await writeJson($, p.cache, 'prices.json', prices)
      }
    } catch {
      // offline: a stale table, or none
    } finally {
      await $.fs.remove(full).catch(() => undefined)
    }
  }

  return (await readJson<Prices>($, path)) ?? {}
}

// --- all transcripts ---

type CacheEntry = { key: [number, number]; data: FileUsage }

/** Every transcript under the projects folder, by its path relative to it. */
async function allTranscripts($: $, projects: string): Promise<{ rel: string; size: number; mtimeMs: number }[]> {
  const out: { rel: string; size: number; mtimeMs: number }[] = []
  for (const project of await list($, projects)) {
    if (project.kind !== 'dir') continue
    const dir = `${projects}/${project.name}`
    for (const e of await list($, dir)) {
      if (e.kind === 'file' && e.name.endsWith('.jsonl')) {
        out.push({ rel: `${project.name}/${e.name}`, size: e.size, mtimeMs: e.mtimeMs })
      } else if (e.kind === 'dir') {
        for (const log of await subagentLogs($, `${dir}/${e.name}`)) {
          const stat = await $.fs.stat(log).catch(() => null)
          if (stat) out.push({ rel: log.slice(projects.length + 1), size: stat.size, mtimeMs: stat.mtimeMs })
        }
      }
    }
  }

  return out
}

/** Reads the transcripts that changed since the cache, and sums them up. */
export async function scanTotals($: $, p: Paths, now: number, limitResets: number | null): Promise<Totals> {
  const prices = await loadPrices($, p, now)
  const cached = (await readJson<{ version: number; files: Record<string, CacheEntry> }>($, `${p.cache}/transcripts.json`))
  const old = cached?.version === CACHE_VERSION ? cached.files : {}
  const entries: Record<string, CacheEntry> = {}
  const files: Record<string, FileUsage> = {}
  for (const t of await allTranscripts($, p.projects)) {
    const key: [number, number] = [t.mtimeMs, t.size]
    const hit = old[t.rel]
    let data = hit && hit.key[0] === key[0] && hit.key[1] === key[1] ? hit.data : null
    if (!data) {
      const got = await readGrowth(reader($), `${p.projects}/${t.rel}`, 0)
      data = parseFile(got?.lines ?? [], ownerSession(t.rel.split('/')), now)
    }
    // the last 24 hours move on: drop responses that fell out of it
    data = { ...data, recent: data.recent.filter(r => now - r[0] < 24 * 3600_000) }
    entries[t.rel] = { key, data }
    files[t.rel] = data
  }
  await writeJson($, p.cache, 'transcripts.json', { version: CACHE_VERSION, files: entries })

  return summarize(files, prices, now, limitResets)
}

/** Git repositories you ran Claude in during the last 30 days, plus those under `repoDirs`. */
export async function recentRepos($: $, totals: Totals, repoDirs: string[], home: string): Promise<string[]> {
  const repos = new Set<string>()
  for (const t of Object.values(totals.projects)) {
    if (!t.cwd) continue
    const top = await repoTop($, t.cwd)
    if (top) repos.add(top)
  }
  for (const d of repoDirs) {
    const root = d.replace(/^~(?=\/|$)/, home)
    const walk = async (dir: string, left: number) => {
      const entries = await list($, dir)
      if (entries.some(e => e.name === '.git')) {
        repos.add(dir)

        return
      }
      if (left > 0) for (const e of entries) if (e.kind === 'dir' && !e.name.startsWith('.')) await walk(`${dir}/${e.name}`, left - 1)
    }
    await walk(root, 2)
  }

  return [...repos].sort()
}

export { LOOKBACK_MS }
