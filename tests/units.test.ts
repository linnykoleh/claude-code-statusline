import { expect, test } from 'claude-code/testing'

import { barQuarters, clip, fmtDuration, fmtTokens, fmtUsd, printable, toolName, widthOf } from '../hooks/format'
import { burnRate, costOf, mondayOf, parseFile, skillCosts, skillsCost, summarize } from '../hooks/totals'
import type { FileUsage, Prices } from '../hooks/totals'
import { applyLine, lineDiff, newState, speed, toolsAtWork, wholeLines } from '../hooks/transcript'

const SID = 's1'
const near = (x: number | null | undefined, y: number) => typeof x === 'number' && Math.abs(x - y) < 1e-9
const at = (iso: string) => Date.parse(iso)
const line = (rec: Record<string, unknown>) => JSON.stringify({ sessionId: SID, ...rec })

test('numbers, money and durations are written as before', () => {
  expect([fmtTokens(999), fmtTokens(1_500), fmtTokens(1_234_567), fmtTokens(42_000_000), fmtTokens(3_000_000_000)])
    .toEqual(['999', '1k', '1.2M', '42M', '3B'])
  expect([fmtUsd(0.42), fmtUsd(12.4), fmtUsd(1340), fmtUsd(null)]).toEqual(['$0.42', '$12', '$1.3k', '$?'])
  expect([fmtDuration(45), fmtDuration(72, { seconds: true }), fmtDuration(8040), fmtDuration(274_000), fmtDuration(91_620, { days: false })])
    .toEqual(['45s', '1m 12s', '2h 14m', '3d 4h', '25h 27m'])
})

test('outside text is printable, clipped by columns, and wide characters take two', () => {
  expect(printable('a\x1b]52;c;ZXZpbA==\x07b\x1b[2Jc\nd')).toBe('abc d')
  expect(widthOf('日本')).toBe(4)
  expect(clip('Refund retries for the payments API', 12)).toBe('Refund retr…')
  expect(toolName('mcp__claude_ai_Jira__jira_search')).toBe('jira_search')
})

test('a bar fills by quarters of its 10 cells, and any use fills one', () => {
  expect([0, 0.01, 0.28, 0.61, 1, 1.4].map(f => barQuarters(f))).toEqual([0, 1, 11, 24, 40, 40])
})

test('lines are counted by what is not common to both versions', () => {
  expect(lineDiff(['a', 'b', 'c'], ['a', 'x', 'c', 'd'])).toEqual([2, 1])
  expect(lineDiff([], ['a'])).toEqual([1, 0])
})

test('only whole lines are taken, and the offset counts bytes', () => {
  expect(wholeLines('{"a":"é"}\n{"b"', 10)).toEqual({ lines: ['{"a":"é"}'], offset: 10 + 11 })
  expect(wholeLines('partial', 5)).toEqual({ lines: [], offset: 5 })
})

test('the transcript gives the prompt, its tools, todos, files, title and speed', () => {
  const s = newState()
  const feed = (...recs: Record<string, unknown>[]) => recs.forEach(r => applyLine(s, line(r), SID))
  feed(
    { type: 'ai-title', aiTitle: 'Refund retries' },
    { type: 'user', timestamp: '2026-12-10T10:00:00Z', origin: { kind: 'human' }, message: { content: 'Add the retry limit' } },
    { type: 'assistant', timestamp: '2026-12-10T10:00:04Z', requestId: 'r1', message: {
      id: 'm1', stop_reason: 'tool_use', usage: { input_tokens: 10, output_tokens: 200, cache_read_input_tokens: 1000 },
      content: [
        { type: 'tool_use', id: 't1', name: 'Read', input: { file_path: '/repo/refund.py' } },
        { type: 'tool_use', id: 't2', name: 'Edit', input: { file_path: '/repo/refund.py', old_string: 'a\nb', new_string: 'a\nc\nd' } },
        { type: 'tool_use', id: 't3', name: 'Bash', input: { command: 'pytest -q' } },
        { type: 'tool_use', id: 't4', name: 'TodoWrite', input: { todos: [
          { content: 'Read the code', status: 'completed' }, { content: 'Add the retry limit', status: 'in_progress' },
        ] } },
      ] } },
    { type: 'user', timestamp: '2026-12-10T10:00:06Z', toolUseResult: { filePath: '/repo/refund.py', structuredPatch: [{ lines: [' a', '-b', '+c', '+d'] }] },
      message: { content: [
        { type: 'tool_result', tool_use_id: 't1' },
        { type: 'tool_result', tool_use_id: 't2' },
        { type: 'tool_result', tool_use_id: 't3', is_error: true },
      ] } },
  )
  expect(s.aiTitle).toBe('Refund retries')
  expect(s.turn).toMatchObject({ n: 1, busy: true, start: at('2026-12-10T10:00:00Z') })
  expect(s.counts).toEqual({ Read: 1, Edit: 1, Bash: 1 })
  expect(s.errors).toEqual({ Bash: 1 })
  expect(s.now.failed).toEqual({ name: 'Bash', target: '' }) // never the shell command
  expect(s.files).toEqual({ '/repo/refund.py': [2, 1] })
  expect(s.todos.map(t => t.status)).toEqual(['completed', 'in_progress'])
  expect(speed(s)).toBe(50) // 200 tokens in the 4 s since the prompt
  feed({ type: 'system', subtype: 'turn_duration', durationMs: 9000, timestamp: '2026-12-10T10:00:09Z' })
  expect(s.turn).toMatchObject({ busy: false, took: 9000 })
  // another session's message brings Claude back for a 2 s turn: the prompt still took from its start
  feed(
    { type: 'user', timestamp: '2026-12-10T10:00:10Z', origin: { kind: 'peer' }, message: { content: 'Another Claude session sent a message' } },
    { type: 'system', subtype: 'turn_duration', durationMs: 2000, timestamp: '2026-12-10T10:00:12Z' },
  )
  expect(s.turn).toMatchObject({ n: 1, busy: false, took: 12_000 })
  feed({ type: 'custom-title', customTitle: 'My name' })
  expect(s.title).toBe('My name')
})

test('what a Bash command changed counts as an edit does, from the diff Claude Code logs with its result', () => {
  const s = newState()
  const bash = (id: string, command: string, bashEditDiff: unknown) => {
    applyLine(s, line({ type: 'assistant', message: { content: [{ type: 'tool_use', id, name: 'Bash', input: { command } }] } }), SID)
    applyLine(s, line({ type: 'user', toolUseResult: { stdout: '', bashEditDiff }, message: { content: [{ type: 'tool_result', tool_use_id: id }] } }), SID)
  }
  const file = (filePath: string, ...lines: string[]) => ({ filePath, hunks: [{ lines }] })
  bash('b1', "cat > /repo/Fps.java <<'EOF'", { files: [file('/repo/Fps.java', '+a', '+b')], moreFiles: 0, changedFiles: ['/repo/Fps.java'] })
  bash('b2', "sed -i '' s/a/c/ /repo/Fps.java", { files: [file('/repo/Fps.java', '-a', '+c', ' b')], moreFiles: 0 })
  expect(s.files).toEqual({ '/repo/Fps.java': [3, 1] })
  // past its first five files a command logs names alone, or their counts where Claude Code gives them
  bash('b3', 'python3 rename.py', { files: [file('/repo/a', '+1')], moreFiles: 2, changedFiles: ['/repo/a', '/repo/b', '/repo/c'], changedLines: [null, null, { added: 4, removed: 2 }] })
  expect(s.files).toEqual({ '/repo/Fps.java': [3, 1], '/repo/a': [1, 0], '/repo/b': [0, 0], '/repo/c': [4, 2] })
})

test('what git itself moves, such as a pull or a branch switch, is not the session\'s work', () => {
  const changed = (command: string) => {
    const s = newState()
    applyLine(s, line({ type: 'assistant', message: { content: [{ type: 'tool_use', id: 'g', name: 'Bash', input: { command } }] } }), SID)
    const bashEditDiff = { files: [{ filePath: '/repo/a', hunks: [{ lines: ['+1'] }] }], moreFiles: 0 }
    applyLine(s, line({ type: 'user', toolUseResult: { bashEditDiff }, message: { content: [{ type: 'tool_result', tool_use_id: 'g' }] } }), SID)

    return Object.keys(s.files).length === 1
  }
  expect(['git pull', 'cd /repo && git checkout main', 'git -C /repo stash push -m wip', 'git switch main', 'git reset --hard HEAD~1'].map(changed))
    .toEqual([false, false, false, false, false])
  expect(['git checkout -b fix && ./gen.sh', 'git switch -c fix; ./gen.sh', 'git stash list; ./gen.sh', 'git merge-base a b; ./gen.sh', 'echo "git pull" > a'].map(changed))
    .toEqual([true, true, true, true, true])
})

test('what went wrong is kept over the whole session: API errors by status, failing hooks by event, MCP servers that dropped', () => {
  const s = newState()
  const feed = (...recs: Record<string, unknown>[]) => recs.forEach(r => applyLine(s, line(r), SID))
  const prompt = (ts: string) => ({ type: 'user', timestamp: ts, origin: { kind: 'human' }, message: { content: 'Go on' } })
  const apiError = (id: string) => ({ type: 'assistant', requestId: id, isApiErrorMessage: true, apiErrorStatus: 529, message: { id, content: [] } })
  const hook = (event: string) => ({ type: 'attachment', attachment: { type: 'hook_non_blocking_error', hookEvent: event } })
  feed(
    prompt('2026-12-10T10:00:00Z'), apiError('m1'), apiError('m2'), hook('Stop'),
    { type: 'attachment', attachment: { type: 'deferred_tools_delta', addedNames: ['mcp__jira__search'] } },
    { type: 'attachment', attachment: { type: 'deferred_tools_delta', failedMcpServers: [{ name: 'jira' }] } },
    prompt('2026-12-10T10:05:00Z'), apiError('m3'), hook('Stop'), hook('PreToolUse'),
  )
  expect(s.alarms).toEqual({ api: { '529': 3 }, hooks: { Stop: 2, PreToolUse: 1 }, mcp: ['jira'] }) // a new prompt keeps them
})

test('a Stop hook fails once for its error, not for the summary Claude Code writes at the end of every prompt', () => {
  const s = newState()
  const feed = (...recs: Record<string, unknown>[]) => recs.forEach(r => applyLine(s, line(r), SID))
  const summary = (hookErrors: string[]) => ({ type: 'system', subtype: 'stop_hook_summary', hookCount: 1, hookErrors })
  feed(summary([]), summary([]))
  expect(s.alarms.hooks).toEqual({}) // a hook that ran fine
  feed(summary(['Failed to run: no such file']), { type: 'attachment', attachment: { type: 'hook_non_blocking_error', hookEvent: 'Stop' } })
  expect(s.alarms.hooks).toEqual({ Stop: 1 }) // the failure writes both records
})

test('records of another session and broken lines are skipped', () => {
  const s = newState()
  applyLine(s, JSON.stringify({ sessionId: 'other', type: 'custom-title', customTitle: 'x' }), SID)
  applyLine(s, '{not json', SID)
  expect(s.title).toBe('')
})

const PRICES: Prices = { 'claude-opus-5-5': { input: 1e-5, output: 5e-5, cache_write: 1e-5, cache_write_1h: 2e-5, cache_read: 1e-6 } }
const answer = (ts: string, id: string, output = 1000) =>
  line({ type: 'assistant', timestamp: ts, requestId: id, message: { id, model: 'claude-opus-5-5', usage: { input_tokens: 0, output_tokens: output } } })

test('a response logged twice counts once, by its local day', () => {
  const now = at('2026-12-10T12:00:00')
  const usage = parseFile([answer('2026-12-10T09:00:00', 'a'), answer('2026-12-10T09:00:00', 'a'), answer('2026-12-09T09:00:00', 'b')], SID, now)
  expect(Object.keys(usage.days).sort()).toEqual(['2026-12-09', '2026-12-10'])
  expect(near(costOf(usage.days['2026-12-10']!, PRICES), 0.05)).toBe(true)
  expect(usage.recent.length).toBe(1)
})

test('the tools at work are in the order they started, without one whose result never came', () => {
  const s = newState()
  const start = (id: string, name: string, timestamp: string) =>
    applyLine(s, line({ type: 'assistant', timestamp, requestId: id, message: { id, content: [{ type: 'tool_use', id, name, input: {} }] } }), SID)
  start('a', 'Bash', '2026-12-10T09:30:00Z') // half an hour ago
  start('c', 'Grep', '2026-12-10T09:59:50Z')
  start('b', 'Read', '2026-12-10T09:59:40Z')
  expect(toolsAtWork(s, at('2026-12-10T10:00:00Z')).map(t => t.name)).toEqual(['Read', 'Grep'])
})

test('the work under each skill is priced from the responses Claude Code marks with it', () => {
  const s = newState()
  const model = 'claude-opus-5-5'
  const reply = (id: string, output: number, more: Record<string, unknown> = {}, content: unknown[] = []) =>
    applyLine(s, line({ type: 'assistant', timestamp: '2026-12-10T10:00:00Z', requestId: id, ...more, message: { id, model, usage: { output_tokens: output }, content } }), SID)
  const load = (skill: string) => [{ type: 'tool_use', id: `t-${skill}`, name: 'Skill', input: { skill } }]
  expect(skillsCost(s.skills, PRICES)).toBe(0) // none yet
  reply('a', 1000, {}, load('tools:docs')) // the response that loads a skill is not yet its work
  reply('b', 2000, { attributionSkill: 'docs' }) // the same skill, named without its plugin
  reply('b', 2000, { attributionSkill: 'docs' }) // one response logged twice
  reply('c', 1000, { attributionSkill: 'insights' }) // typed as /insights: no Skill call
  reply('d', 1000, {}, load('cdn-db')) // loaded, and no response marked with it
  reply('e', 5000) // no skill at work
  const costs = skillCosts(s.skills, PRICES)
  expect(costs.map(c => c.name)).toEqual(['tools:docs', 'insights', 'cdn-db'])
  expect(near(costs[0]!.cost, 0.1)).toBe(true)
  expect(near(costs[1]!.cost, 0.05)).toBe(true)
  expect(costs[2]!.cost).toBeNull()
  expect(near(skillsCost(s.skills, PRICES), 0.15)).toBe(true)
  expect(skillCosts(s.skills, {})[0]!.cost).toBeNull() // the prices are not known
  expect(skillsCost(s.skills, {})).toBeNull()
})

test('totals: today, the average of earlier days, the week from Monday and each project', () => {
  const now = at('2026-12-10T12:00:00') // a Thursday: the week began on Monday the 7th
  const files: Record<string, FileUsage> = {
    'p1/s1.jsonl': parseFile([answer('2026-12-10T09:00:00', 'a', 2000), answer('2026-12-08T09:00:00', 'b')], SID, now),
    'p1/s1/subagents/agent-x.jsonl': parseFile([answer('2026-12-10T10:00:00', 'c')], SID, now),
    'p2/s2.jsonl': parseFile([answer('2026-12-01T09:00:00', 'd')], SID, now), // before the week and the 30 days' average
  }
  const t = summarize(files, PRICES, now, null)
  expect(near(t.today.cost, 0.15)).toBe(true)
  expect(near(t.avgDayCost, 0.05)).toBe(true) // the 8th and the 1st, 0.05 each
  expect(mondayOf(now).getDate()).toBe(7)
  expect(near(t.week.cost, 0.2)).toBe(true)
  expect(t.projects.p1).toMatchObject({ sessions: 1, since: '2026-12-08' })
  expect(t.projects.p2).toMatchObject({ sessions: 1, since: '2026-12-01' })
  expect(near(t.last30.cost, 0.25)).toBe(true)
  expect(near(t.projects.p1!.cost, 0.2)).toBe(true)
})

test('the burn rate is that of the 5-hour window the limit reports', () => {
  const now = at('2026-12-10T12:00:00')
  const files = { 'p/s.jsonl': parseFile([answer('2026-12-10T10:00:00', 'a'), answer('2026-12-10T11:00:00', 'b')], SID, now) }
  const burn = burnRate(files, PRICES, now, at('2026-12-10T14:00:00'))
  expect(near(burn?.perHour, 0.1)).toBe(true)
  expect(near(burn?.projected, 0.3)).toBe(true)
  expect(burnRate(files, PRICES, now, at('2026-12-10T11:30:00'))).toBeNull() // the window is over
})
