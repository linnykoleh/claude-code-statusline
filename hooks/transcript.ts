// What a session does, from its transcript: the tools it runs and has run, its todo list, its title, the tokens it
// used, how fast its last response was written, the files it changed, and the prompt it works on. A transcript only
// grows, so it is read from where the previous read stopped (`offset`). Pure: the caller hands in the lines.

import { parseTs } from './format'

export type Lines = [number, number] // added, removed
export type Tokens = Record<string, number[]> // model -> counts in the order of tokensOf
export type RunningTool = { name: string; target: string; about?: string; start: number | null; file?: string; lines?: Lines; byGit?: boolean }
export type Todo = { content: string; status: string; active: string }
export type Turn = { n: number; start: number; busy: boolean; took: number | null } // ms
export type TurnNow = {
  failed: { name: string; target: string } | null
  denied: Record<string, number>
  effort: string
}
/** What went wrong over the whole session: API errors by status, failing hooks by event, MCP servers that dropped. */
export type Alarms = { api: Record<string, number>; hooks: Record<string, number>; mcp: string[] }
export type SessionState = {
  offset: number
  running: Record<string, RunningTool>
  counts: Record<string, number>
  errors: Record<string, number>
  todos: Todo[]
  taskIds: Record<string, number>
  creating: Record<string, number>
  title: string
  aiTitle: string
  tokens: [number, number, number, number] // input, output, cache written, cache read
  seen: string[]
  used: Tokens // the same by model, to price an agent's
  context: number // what its last response read and wrote
  samples: number[] // the last readings of `context`, one a response
  started: number | null // an agent's first prompt; older records are copied into its transcript
  lastTs: number | null
  did: RunningTool | null // the last tool it started
  prevTs: number | null
  last: { key: string; start: number | null; end: number; out: number } | null
  turn: Turn | null
  files: Record<string, Lines>
  workflows: Record<string, { name: string; script: string }> // the runs it started, by id, and the script's path
  mcpOk: string[]
  skills: Record<string, Tokens> // the skills the session used, and the tokens of the responses Claude Code marks with each
  alarms: Alarms
  now: TurnNow
}

const SEEN_KEEP = 64 // one response is often logged in several records
const TARGET_LEN = 40
export const RUNNING_TOOL_MS = 15 * 60_000
const SAMPLES_KEEP = 16 // as many as the engine keeps of its agents
const FILES_KEEP = 1000
const CREATED = /^Task #(\S+) created successfully/
const NOT_TOOLS = new Set(['Task', 'Agent', 'TodoWrite', 'TaskCreate', 'TaskUpdate', 'TaskGet', 'TaskList'])
const EDIT_TOOLS = new Set(['Edit', 'Write', 'MultiEdit', 'NotebookEdit'])
// a command where git itself moves the working tree to another version: what changed is not the session's work
const GIT_MOVES =
  /(?:^|[\n;&|(])\s*git\s+(?:-[cC]\s+\S+\s+)*(?:pull|rebase|revert|cherry-pick|restore|merge(?!-)|reset\s+--hard|stash(?!\s+(?:list|show))|checkout(?!\s+-[bB])|switch(?!\s+-[cC]))\b/
const INTERRUPTED = '[Request interrupted by user'
const NOT_PROMPTS = ['<command-', '<local-command-', '<task-notification', '<system-reminder', INTERRUPTED]

type Rec = Record<string, any>

export function newTurnNow(): TurnNow {
  return { failed: null, denied: {}, effort: '' }
}

export function newState(): SessionState {
  return {
    offset: 0, running: {}, counts: {}, errors: {}, todos: [], taskIds: {}, creating: {}, title: '', aiTitle: '',
    tokens: [0, 0, 0, 0], used: {}, context: 0, samples: [], started: null, lastTs: null, did: null, seen: [], prevTs: null, last: null, turn: null, files: {}, workflows: {}, mcpOk: [], skills: {},
    alarms: { api: {}, hooks: {}, mcp: [] }, now: newTurnNow(),
  }
}

/** Splits text read from `offset` into whole lines; returns them and the offset after the last whole one. */
export function wholeLines(text: string, offset: number): { lines: string[]; offset: number } {
  const end = text.lastIndexOf('\n')
  if (end < 0) return { lines: [], offset }
  const done = text.slice(0, end)

  return { lines: done.split('\n'), offset: offset + utf8Length(done) + 1 }
}

export function utf8Length(text: string): number {
  let n = 0
  for (let i = 0; i < text.length; i++) {
    const c = text.charCodeAt(i)
    if (c < 0x80) n += 1
    else if (c < 0x800) n += 2
    else if (c >= 0xd800 && c <= 0xdbff) {
      n += 4
      i++
    } else n += 3
  }

  return n
}

export function applyLine(state: SessionState, line: string, sessionId: string): void {
  if (!line) return
  let rec: Rec
  try {
    rec = JSON.parse(line)
  } catch {
    return
  }
  if (!rec || typeof rec !== 'object' || (rec.sessionId !== undefined && rec.sessionId !== null && rec.sessionId !== sessionId)) {
    return // a resumed or forked session can carry records copied from the one it came from
  }
  try {
    const kind = rec.type
    if (kind === 'custom-title' && typeof rec.customTitle === 'string') state.title = rec.customTitle
    else if (kind === 'ai-title' && typeof rec.aiTitle === 'string') state.aiTitle = rec.aiTitle
    else if (kind === 'assistant') assistant(state, rec)
    else if (kind === 'user') user(state, rec)
    else if (kind === 'system') system(state, rec)
    else if (kind === 'attachment' && rec.attachment && typeof rec.attachment === 'object') attachment(state, rec.attachment)
  } catch {
    // a record of a shape we do not know is skipped
  } finally {
    const ts = parseTs(rec.timestamp)
    if (ts !== null) state.lastTs = Math.max(state.lastTs ?? ts, ts)
    if (ts !== null && rec.type === 'user') state.started ??= ts
    if (ts !== null && (rec.type === 'user' || rec.type === 'api-request')) state.prevTs = ts
  }
}

/** The tools at work, in the order they started, less those that started long ago and never got their result. */
export function toolsAtWork(state: SessionState, now: number): RunningTool[] {
  return Object.values(state.running)
    .filter(t => t.start !== null && now - t.start < RUNNING_TOOL_MS)
    .sort((a, b) => (a.start ?? 0) - (b.start ?? 0))
}

/** Output tokens per second of the last response to the current prompt. */
export function speed(state: SessionState): number | null {
  const last = state.last
  if (!last || last.start === null) return null
  const took = (last.end - last.start) / 1000

  return took >= 1 ? last.out / took : null
}

export function tokensOf(usage: Rec): [number, number, number, number, number] {
  const written = Number(usage.cache_creation_input_tokens) || 0
  const written1h = Math.min(Number(usage.cache_creation?.ephemeral_1h_input_tokens) || 0, written)

  return [
    Number(usage.input_tokens) || 0,
    Number(usage.output_tokens) || 0,
    written - written1h,
    written1h,
    Number(usage.cache_read_input_tokens) || 0,
  ]
}

export function addTokens(into: Tokens, model: string, counts: readonly number[]): void {
  const mine = (into[model] ??= [0, 0, 0, 0, 0])
  counts.forEach((v, i) => (mine[i] = (mine[i] ?? 0) + v))
}

/** What the session keeps of a skill, from its first use. Claude Code may name one skill with its plugin
 * (`tools:docs`) where it is loaded and without it (`docs`) where a response is marked with it: both are one. */
function skillOf(state: SessionState, name: string): Tokens {
  const bare = (n: string) => n.slice(n.lastIndexOf(':') + 1)
  const known = Object.keys(state.skills).find(k => k === name || ((k === bare(k) || name === bare(name)) && bare(k) === bare(name)))

  return (state.skills[known ?? name] ??= {})
}

function assistant(state: SessionState, rec: Rec): void {
  const msg = rec.message ?? {}
  const usage = msg.usage
  const key = `${msg.id}/${rec.requestId}`
  if (usage && typeof usage === 'object') {
    if (!state.seen.includes(key)) {
      state.seen = [...state.seen, key].slice(-SEEN_KEEP)
      const counts = tokensOf(usage)
      const [i, o, w, w1h, r] = counts
      const t = state.tokens
      state.tokens = [t[0] + i, t[1] + o, t[2] + w + w1h, t[3] + r]
      addTokens(state.used, str(msg.model), counts)
      state.context = i + o + w + w1h + r
      state.samples = [...state.samples, state.context].slice(-SAMPLES_KEEP)
      if (str(rec.attributionSkill)) addTokens(skillOf(state, rec.attributionSkill), str(msg.model), counts)
    }
    timed(state, key, parseTs(rec.timestamp), Number(usage.output_tokens) || 0)
  }
  for (const block of Array.isArray(msg.content) ? msg.content : []) {
    if (block && block.type === 'tool_use') toolUse(state, block, parseTs(rec.timestamp))
  }
  const now = state.now
  if (rec.isApiErrorMessage) {
    const status = String(rec.apiErrorStatus ?? rec.error ?? 'error')
    state.alarms.api[status] = (state.alarms.api[status] ?? 0) + 1
  }
  if (typeof rec.perTurnEffort === 'string' && rec.perTurnEffort) now.effort = rec.perTurnEffort
  if (msg.stop_reason === 'end_turn') endTurn(state, parseTs(rec.timestamp))
  else if (msg.stop_reason === 'tool_use' && state.turn) state.turn.busy = true
}

function timed(state: SessionState, key: string, ts: number | null, out: number): void {
  if (ts === null) return
  if (state.last && state.last.key === key) {
    state.last.end = ts
    state.last.out = out
  } else {
    state.last = { key, start: state.prevTs, end: ts, out }
  }
}

function toolUse(state: SessionState, block: Rec, ts: number | null): void {
  const name: string = typeof block.name === 'string' ? block.name : ''
  const inp: Rec = block.input && typeof block.input === 'object' ? block.input : {}
  const id = block.id
  if (name === 'TodoWrite') {
    state.todos = (Array.isArray(inp.todos) ? inp.todos : [])
      .filter((t: unknown) => t && typeof t === 'object')
      .map((t: Rec) => ({ content: str(t.content), status: str(t.status) || 'pending', active: str(t.activeForm) }))
    state.taskIds = {}
  } else if (name === 'TaskCreate') {
    state.todos.push({
      content: str(inp.subject) || str(inp.description) || 'Untitled task',
      status: str(inp.status) || 'pending',
      active: str(inp.activeForm),
    })
    if (typeof id === 'string') state.creating[id] = state.todos.length - 1
  } else if (name === 'TaskUpdate') {
    const i = taskIndex(state, inp.taskId)
    const todo = i === null ? undefined : state.todos[i]
    if (todo) {
      todo.status = str(inp.status) || todo.status
      todo.content = str(inp.subject) || todo.content
      todo.active = str(inp.activeForm) || todo.active
    }
  } else if (!NOT_TOOLS.has(name) && typeof id === 'string' && id) {
    const tool: RunningTool = { name, target: target(name, inp), start: ts }
    const path = inp.file_path ?? inp.notebook_path
    if (EDIT_TOOLS.has(name) && typeof path === 'string' && path) {
      tool.file = path
      tool.lines = editLines(name, inp)
    }
    if (typeof inp.command === 'string' && GIT_MOVES.test(inp.command)) tool.byGit = true
    if (str(inp.description)) tool.about = str(inp.description)
    state.running[id] = state.did = tool
    if (name === 'Skill' && typeof inp.skill === 'string' && inp.skill) skillOf(state, inp.skill)
  }
}

function str(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

/** The lines an edit adds and removes, judged from what it was asked to write (subagents' transcripts carry no patch). */
export function editLines(name: string, inp: Rec): Lines {
  if (name === 'Write') return [splitLines(str(inp.content)).length, 0]
  if (name === 'NotebookEdit') return [inp.edit_mode === 'delete' ? 0 : splitLines(str(inp.new_source)).length, 0]
  const edits = name === 'MultiEdit' ? inp.edits : [inp]
  let added = 0
  let removed = 0
  for (const edit of Array.isArray(edits) ? edits : []) {
    if (!edit || typeof edit !== 'object') continue
    const [a, r] = lineDiff(splitLines(str(edit.old_string)), splitLines(str(edit.new_string)))
    added += a
    removed += r
  }

  return [added, removed]
}

function splitLines(text: string): string[] {
  if (!text) return []
  const lines = text.split(/\r\n|\r|\n/)
  if (lines[lines.length - 1] === '') lines.pop()

  return lines
}

/** Lines added and removed between two versions: what is not in their longest common subsequence. */
export function lineDiff(old: string[], next: string[]): Lines {
  let start = 0
  while (start < old.length && start < next.length && old[start] === next[start]) start++
  let endOld = old.length
  let endNew = next.length
  while (endOld > start && endNew > start && old[endOld - 1] === next[endNew - 1]) {
    endOld--
    endNew--
  }
  const a = old.slice(start, endOld)
  const b = next.slice(start, endNew)
  if (a.length * b.length > 1_000_000) return [b.length, a.length]
  let prev = new Array<number>(b.length + 1).fill(0)
  for (let i = 1; i <= a.length; i++) {
    const row = new Array<number>(b.length + 1).fill(0)
    for (let j = 1; j <= b.length; j++) {
      row[j] = a[i - 1] === b[j - 1] ? prev[j - 1]! + 1 : Math.max(prev[j]!, row[j - 1]!)
    }
    prev = row
  }
  const common = prev[b.length]!

  return [b.length - common, a.length - common]
}

/** The lines an edit added and removed, from the patch Claude Code logs with its result; null without one. */
export function patchLines(result: unknown, path: string): Lines | null {
  const r = result as Rec
  if (!r || typeof r !== 'object' || r.filePath !== path || !Array.isArray(r.structuredPatch)) return null
  const [added, removed] = hunkLines(r.structuredPatch)
  if (!added && !removed && r.type === 'create') return [splitLines(str(r.content)).length, 0]

  return [added, removed]
}

function hunkLines(hunks: unknown): Lines {
  let added = 0
  let removed = 0
  for (const hunk of Array.isArray(hunks) ? hunks : []) {
    for (const line of Array.isArray(hunk?.lines) ? hunk.lines : []) {
      if (str(line).startsWith('+')) added++
      else if (str(line).startsWith('-')) removed++
    }
  }

  return [added, removed]
}

/**
 * The files a shell command changed in the working tree, from the diff Claude Code logs with its result. It holds the
 * lines of five files at most; of the others a command changed only the names, so they count as files without lines,
 * unless it gives their counts too.
 */
function commandChanges(result: unknown): Record<string, Lines> {
  const diff = (result as Rec | undefined)?.bashEditDiff as Rec | undefined
  const files: Record<string, Lines> = {}
  if (!diff || typeof diff !== 'object') return files
  const names: unknown[] = Array.isArray(diff.changedFiles) ? diff.changedFiles : []
  names.forEach((path, i) => {
    const counted = diff.changedLines?.[i]
    if (str(path)) files[str(path)] = [Number(counted?.added) || 0, Number(counted?.removed) || 0]
  })
  for (const file of Array.isArray(diff.files) ? diff.files : []) if (str(file?.filePath)) files[file.filePath] = hunkLines(file.hunks)

  return files
}

export function addChanged(files: Record<string, Lines>, path: string, lines: Lines): void {
  const had = files[path]
  if (had) files[path] = [had[0] + lines[0], had[1] + lines[1]]
  else if (Object.keys(files).length < FILES_KEEP) files[path] = [lines[0], lines[1]]
}

function taskIndex(state: SessionState, taskId: unknown): number | null {
  if (taskId === undefined || taskId === null) return null
  const known = state.taskIds[String(taskId)]
  if (known !== undefined) return known
  if (Object.keys(state.taskIds).length) return null
  const n = Number.parseInt(String(taskId), 10)

  return Number.isInteger(n) && n >= 1 && n <= state.todos.length ? n - 1 : null
}

function user(state: SessionState, rec: Rec): void {
  const content = rec.message?.content
  const ts = parseTs(rec.timestamp)
  const starter = turnStarter(rec, content)
  if (starter === 'human' && ts !== null) {
    const pos = rec.turnPosition
    const n = typeof pos?.promptIndex === 'number' ? pos.promptIndex : (state.turn?.n ?? 0) + 1
    state.turn = { n, start: ts, busy: true, took: null }
    state.now = newTurnNow()
    state.last = null
  } else if (starter && state.turn) {
    state.turn.busy = true
  } else if (rec.interruptedMessageId || textOf(content).startsWith(INTERRUPTED)) {
    endTurn(state, ts)
  }
  const run = rec.toolUseResult
  if (run && str(run.runId)) state.workflows[run.runId] = { name: str(run.workflowName), script: str(run.scriptPath) }
  const denied = rec.toolDenialKind
  if (typeof denied === 'string' && denied) state.now.denied[denied] = (state.now.denied[denied] ?? 0) + 1
  for (const block of Array.isArray(content) ? content : []) {
    if (!block || block.type !== 'tool_result') continue
    const id = block.tool_use_id
    const done = state.running[id]
    if (done) {
      delete state.running[id]
      state.counts[done.name] = (state.counts[done.name] ?? 0) + 1
      if (block.is_error) {
        state.errors[done.name] = (state.errors[done.name] ?? 0) + 1
        if (!denied) state.now.failed = { name: done.name, target: done.target }
      } else if (done.file) {
        addChanged(state.files, done.file, patchLines(rec.toolUseResult, done.file) ?? done.lines ?? [0, 0])
      } else if (!done.byGit) {
        for (const [path, lines] of Object.entries(commandChanges(rec.toolUseResult))) addChanged(state.files, path, lines)
      }
    }
    const created = state.creating[id]
    if (created !== undefined) {
      delete state.creating[id]
      const m = CREATED.exec(resultText(block))
      const todo = state.todos[created]
      if (block.is_error && todo) todo.status = 'deleted'
      else if (m) state.taskIds[m[1]!] = created
    }
  }
}

function turnStarter(rec: Rec, content: unknown): string | null {
  if (rec.isMeta || rec.isCompactSummary) return null
  const kind = rec.origin && typeof rec.origin === 'object' ? rec.origin.kind : rec.turnOrigin
  if (typeof kind === 'string' && kind) return kind
  if ('promptId' in rec) return null
  if (Array.isArray(content) && content.some(b => b && b.type === 'tool_result')) return null
  const text = textOf(content).trimStart()

  return text && !NOT_PROMPTS.some(p => text.startsWith(p)) ? 'human' : null
}

function textOf(content: unknown): string {
  if (Array.isArray(content)) return content.map(b => (b && b.type === 'text' ? str(b.text) : '')).join('')

  return str(content)
}

/**
 * Claude is done with the prompt and waits for you. The prompt took from its start to now: a turn it came back for
 * (a task notification, another session's message) reports only its own duration, which is not the prompt's.
 */
function endTurn(state: SessionState, ts: number | null, tookMs?: number): void {
  const turn = state.turn
  if (!turn || ts === null) return
  turn.busy = false
  turn.took = Math.max(tookMs ?? 0, ts - turn.start, 0)
}

function system(state: SessionState, rec: Rec): void {
  if (rec.subtype === 'turn_duration' && typeof rec.durationMs === 'number') {
    endTurn(state, parseTs(rec.timestamp), rec.durationMs)
  }
  // a Stop hook's failure is counted from its `hook_*_error` attachment: the `stop_hook_summary` written at the end of
  // every prompt lists the same errors again, and an empty list when the hooks ran fine
}

function attachment(state: SessionState, a: Rec): void {
  if (a.type === 'hook_non_blocking_error' || a.type === 'hook_blocking_error') {
    hookFailed(state, typeof a.hookEvent === 'string' ? a.hookEvent : 'hook')
  } else if (a.type === 'deferred_tools_delta') {
    for (const name of Array.isArray(a.addedNames) ? a.addedNames : []) {
      if (typeof name === 'string' && name.startsWith('mcp__')) {
        const server = name.split('__')[1]!
        if (!state.mcpOk.includes(server)) state.mcpOk.push(server)
      }
    }
    for (const failed of Array.isArray(a.failedMcpServers) ? a.failedMcpServers : []) {
      const name = failed && typeof failed === 'object' ? failed.name : failed
      if (typeof name !== 'string') continue
      const server = name.replace(/[^A-Za-z0-9_-]/g, '_')
      const at = state.mcpOk.indexOf(server)
      if (at >= 0) {
        state.mcpOk.splice(at, 1)
        if (!state.alarms.mcp.includes(name)) state.alarms.mcp.push(name)
      }
    }
  }
}

function hookFailed(state: SessionState, event: string): void {
  state.alarms.hooks[event] = (state.alarms.hooks[event] ?? 0) + 1
}

function resultText(block: Rec): string {
  const c = block.content
  if (Array.isArray(c)) return c.map(x => str(x?.text)).join('')

  return str(c)
}

/** What a tool works on, in a few words: a file name, a pattern, a host. Never a shell command. */
export function target(name: string, inp: Rec): string {
  let text = ''
  if (['Read', 'Edit', 'Write', 'MultiEdit', 'NotebookEdit'].includes(name)) {
    text = String(inp.file_path ?? inp.notebook_path ?? '').split('/').pop() ?? ''
  } else if (name === 'Grep' || name === 'Glob') {
    text = String(inp.pattern ?? '')
  } else if (name === 'WebFetch') {
    text = String(inp.url ?? '').split('://').pop()!.split('/')[0] ?? ''
  } else if (name === 'WebSearch') {
    text = String(inp.query ?? '')
  }

  return text.length <= TARGET_LEN ? text : `${text.slice(0, TARGET_LEN - 1)}…`
}
