import type { EngineInterface } from 'claude-code'
import { expect, test } from 'claude-code/testing'

import { agentsOf, agentsSummary, parseRun } from '../hooks/agents'
import type { Crew } from '../hooks/agents'
import { agentRows } from '../hooks/panel'
import type { AgentEntry } from '../hooks/panel'
import { plainRow } from '../hooks/rows'
import { syncCrew } from '../hooks/sources'
import { applyLine, newState } from '../hooks/transcript'
import type { SessionState } from '../hooks/transcript'

const SID = 's1'
const START = Date.parse('2026-12-16T13:00:00Z')
const PRICES = { 'claude-opus-5-5': { input: 1e-5, output: 5e-5, cache_write: 1e-5, cache_write_1h: 2e-5, cache_read: 1e-6 } }
const DIR = '/p/s1/subagents'
const SCRIPT = `export const meta = {
  name: 'judge-the-change',
  description: 'Critics, then a judge',
  phases: [
    { title: 'Critics', detail: 'requirements [and] runtime' },
    { title: 'Judge', detail: 'rules on every finding' },
  ],
}

const FINDING = { properties: { title: 'not a phase' } }`
const started = (agentId: string, label: string, phase: string) => JSON.stringify({ type: 'started', agentId, label, phase })
const ended = (agentId: string, type = 'result') => JSON.stringify({ type, agentId })

/** An agent's transcript: it starts at `at` s and, 10 s on, has answered once and runs a command. */
function log(at: number, output = 1000): SessionState {
  const s = newState()
  const feed = (rec: Record<string, unknown>, seconds: number) =>
    applyLine(s, JSON.stringify({ sessionId: SID, timestamp: new Date(START + seconds * 1000).toISOString(), ...rec }), SID)
  feed({ type: 'attachment', attachment: { type: 'environment' } }, at - 600) // older than the agent: it is not its start
  feed({ type: 'user', message: { content: 'Review the change' } }, at)
  feed({
    type: 'assistant', requestId: 'r', message: {
      id: 'm', model: 'claude-opus-5-5', stop_reason: 'tool_use', usage: { input_tokens: 99_000, output_tokens: output },
      content: [{ type: 'tool_use', id: 't', name: 'Bash', input: { command: 'mvn -o test', description: 'Run the test suite' } }],
    },
  }, at + 10)

  return s
}

const CREW: Crew = {
  runs: { wf_1: parseRun('wf_1', [started('c1', 'critic:runtime', 'Critics'), started('c2', 'critic:api', 'Critics'), ended('c2')], 'judge-the-change', SCRIPT, false) },
  metas: { [`${DIR}/agent-e1.jsonl`]: { type: 'Explore', label: 'Find the callers' } },
}
const LOGS = {
  [`${DIR}/agent-e1.jsonl`]: log(0),
  [`${DIR}/workflows/wf_1/agent-c1.jsonl`]: log(60),
  [`${DIR}/workflows/wf_1/agent-c2.jsonl`]: log(60),
}
const NOW = START + 120_000
const all = (native: AgentEntry[] = [], crew = CREW, now = NOW) => agentsOf(native, LOGS, crew, PRICES, { model: 'claude-opus-5-5', window: 1_000_000 }, now)

test('a run of a workflow, from its journal and its script', () => {
  const run = CREW.runs.wf_1!
  expect([run.name, run.phases, run.over]).toEqual(['judge-the-change', ['Critics', 'Judge'], false])
  expect(run.agents).toEqual({ c1: { label: 'critic:runtime', phase: 'Critics', state: 'open' }, c2: { label: 'critic:api', phase: 'Critics', state: 'done' } })
  expect(parseRun('wf_2', ['{"type":"launched"}', 'broken', started('x', 'a', 'P'), ended('x', 'failed')], undefined, '', true))
    .toEqual({ id: 'wf_2', name: 'wf_2', phases: [], over: true, agents: { x: { label: 'a', phase: 'P', state: 'failed' } } })
})

test('a run is named by the result of its Workflow call, one of a script saved under another run too', async () => {
  const s = newState()
  const script = '/p/s1/workflows/scripts/judge-the-change-wf_0.js' // the first run's: the second is of the same file
  applyLine(s, JSON.stringify({
    type: 'user', sessionId: SID, toolUseResult: { status: 'async_launched', runId: 'wf_1', workflowName: 'judge-the-change', scriptPath: script },
    message: { content: [{ type: 'tool_result', tool_use_id: 'w' }] },
  }), SID)
  const files: Record<string, string> = { '/p/s1/subagents/workflows/wf_1/journal.jsonl': `${started('c1', 'critic:runtime', 'Critics')}\n`, [script]: SCRIPT }
  const $ = { fs: {
    stat: async (path: string) => {
      if (files[path] === undefined) throw new Error('no such file')

      return { kind: 'file', size: files[path].length, mtimeMs: 1 }
    },
    read: async (path: string) => files[path],
  } } as unknown as EngineInterface
  const data = { main: s, agents: { [`${DIR}/workflows/wf_1/agent-c1.jsonl`]: log(0) } }
  const crew = await syncCrew($, '/p/s1.jsonl', data, { runs: {}, metas: {} })
  expect(crew.runs.wf_1).toMatchObject({ name: 'judge-the-change', phases: ['Critics', 'Judge'], over: false })
  // ended: the run's own file is there, as new as the journal
  files['/p/s1/workflows/wf_1.json'] = '{}'
  expect((await syncCrew($, '/p/s1.jsonl', data, crew)).runs.wf_1).toMatchObject({ name: 'judge-the-change', phases: ['Critics', 'Judge'], over: true })
})

test('an agent the engine lists is taken from it; the others, a workflow\'s always, from their transcripts, none twice', () => {
  const native: AgentEntry = {
    id: 'e1', type: 'Explore', label: 'Reading Main.java', running: true, startTime: START, endedAt: null, tokens: 5, window: 10, cost: 0.5, samples: [],
  }
  expect(all([native]).map(a => a.id).sort()).toEqual(['c1', 'c2', 'e1'])
  expect(all([native]).find(a => a.id === 'e1')).toEqual(native)
  // dropped by the engine, or from before the mod loaded: what is on the disk, and it does not run
  const found = all().find(a => a.id === 'e1')!
  expect(found).toMatchObject({ type: 'Explore', label: 'Find the callers', running: false, startTime: START, endedAt: START + 10_000, tokens: 100_000, window: 1_000_000 })
  expect(found.cost!.toFixed(2)).toBe('1.04') // 99k in and 1k out
  expect(all().find(a => a.id === 'c1')).toMatchObject({ type: 'critic:runtime', label: 'Bash · Run the test suite', running: true, endedAt: null, run: 'wf_1' })
  expect(all().find(a => a.id === 'c2')).toMatchObject({ running: false, label: 'done' })
})

test('a workflow\'s agent does not run once its run is over, or when nothing was written for long', () => {
  const runs = (crew: Crew, now = NOW) => all([], crew, now).filter(a => a.running).map(a => a.id)
  expect(runs(CREW)).toEqual(['c1'])
  expect(runs({ ...CREW, runs: { wf_1: { ...CREW.runs.wf_1!, over: true } } })).toEqual([])
  expect(runs(CREW, NOW + 3600_000)).toEqual([]) // Claude Code was closed in the middle
})

test('the robot pill counts the same agents and money as the panel, a workflow\'s among them', () => {
  const list = all()
  const pill = agentsSummary(list)
  expect([pill.running, pill.done, pill.cost!.toFixed(2)]).toEqual([1, 2, '3.12'])
  expect(plainRow(agentRows(list, CREW.runs, NOW, 0, 110, 10)[0]!, 110)).toBe('agents 3 · 1 running · $3.12')
  expect(agentsSummary([])).toEqual({ running: 0, runningTypes: [], done: 0, cost: 0 })
})

test('the Agents panel: a workflow that runs is a line of its own with its agents under it, one that ended a line alone', () => {
  const draw = (crew: Crew, max = 10) => agentRows(all([], crew), crew.runs, NOW, 0, 110, max).map(r => plainRow(r, 110))
  const lines = draw(CREW)
  expect(lines[1]).toMatch(/^◐ workflow  judge-the-change  phase 1 of 2 Critics +1 of 2 done · \$2\.08 · 1m 0s · ↓ 200k$/)
  expect(lines[2]).toMatch(/^  ◐ critic:runtime  Bash · Run the test suite +ctx 10% · \$1\.04 · 1m 0s · ↓ 100k$/)
  expect(lines[3]).toMatch(/^    critic:api      done +ctx 10% · \$1\.04 · 10s · ↓ 100k$/)
  expect(lines[4]).toMatch(/^  Explore  Find the callers +ctx 10% · \$1\.04 · 10s · ↓ 100k$/)
  expect(lines.every(l => [...l].length <= 110)).toBe(true)
  expect(draw(CREW, 2).slice(-1)).toEqual(['+2 more'])
  const over = draw({ ...CREW, runs: { wf_1: { ...CREW.runs.wf_1!, over: true } } })
  expect(over.length).toBe(3)
  expect(over[1]).toMatch(/^  workflow  judge-the-change +1 of 2 done · \$2\.08 · 10s · ↓ 200k$/)
})
