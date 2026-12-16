// The session's agents, from two places put together by the agent's id, which is the same in both: the engine's list,
// where it has the agent, and else the files Claude Code keeps beside the transcript. The engine never lists a
// workflow's agents, and drops the others some time after they end. Pure: the caller hands in what it read.

import type { AgentEntry } from './panel'
import type { AgentsSummary } from './rows'
import { costOf } from './totals'
import type { Prices } from './totals'
import { RUNNING_TOOL_MS } from './transcript'
import type { SessionState } from './transcript'

type RunAgent = { label: string; phase: string; state: 'open' | 'done' | 'failed' }
/** A run of a workflow: its phases in order, its agents in the order they started; `over` once the run ended; `size` is
 * its journal's when it was read. */
export type WorkflowRun = { id: string; name: string; phases: string[]; over: boolean; agents: Record<string, RunAgent>; size?: number }
/** What the files beside the transcripts say: the workflows' runs by id, and the other agents by their transcript. */
export type Crew = { runs: Record<string, WorkflowRun>; metas: Record<string, { type: string; label: string }> }

const str = (value: unknown) => (typeof value === 'string' ? value : '')

/** A run from its journal and its script, whose `meta` literal has the phases. */
export function parseRun(id: string, journal: readonly string[], name: string | undefined, script: string, over: boolean): WorkflowRun {
  const agents: Record<string, RunAgent> = {}
  for (const line of journal) {
    let rec: Record<string, unknown>
    try {
      rec = JSON.parse(line)
    } catch {
      continue
    }
    const agent = str(rec?.agentId)
    if (!agent) continue
    if (rec.type === 'started') agents[agent] = { label: str(rec.label) || 'agent', phase: str(rec.phase), state: 'open' }
    else if (agents[agent] && (rec.type === 'result' || rec.type === 'failed')) agents[agent].state = rec.type === 'failed' ? 'failed' : 'done'
  }
  const meta = script.slice(0, Math.max(0, script.indexOf('\n}')))
  const listed = /\bphases\s*:([\s\S]*)/.exec(meta)?.[1] ?? ''
  const phases = [...listed.matchAll(/\btitle\s*:\s*(['"`])(.*?)\1/g)].map(m => m[2]!)

  return { id, name: name || id, phases, over, agents }
}

/**
 * Every agent of the session, none twice: the engine's entries as they are, then those only the transcripts in `logs`
 * have. Of these only a workflow's can run: while its run is not over, it has no result, and it wrote something not
 * long ago (Claude Code closed in the middle leaves a run without an end).
 */
export function agentsOf(
  native: readonly AgentEntry[], logs: Record<string, SessionState>, crew: Crew, prices: Prices, main: { model: string; window: number }, now: number,
): AgentEntry[] {
  const known = new Set(native.map(a => a.id))
  const out = [...native]
  for (const [log, s] of Object.entries(logs)) {
    const id = /\/agent-([^/]+)\.jsonl$/.exec(log)?.[1]
    if (!id || known.has(id) || s.started === null) continue
    const run = crew.runs[/\/workflows\/([^/]+)\/agent-[^/]+$/.exec(log)?.[1] ?? '']
    const mine = run?.agents[id]
    const last = s.lastTs ?? s.started
    const running = !!mine && !run.over && mine.state === 'open' && now - last < RUNNING_TOOL_MS
    const model = Object.keys(s.used).pop() ?? ''
    out.push({
      id, running, startTime: s.started, endedAt: running ? null : last, tokens: s.context, samples: s.samples,
      type: mine?.label ?? crew.metas[log]?.type ?? 'agent',
      label: mine ? (running ? doing(s) : mine.state === 'open' ? 'stopped' : mine.state) : (crew.metas[log]?.label ?? ''),
      window: model === main.model.replace(/\[.*\]$/, '') ? main.window : 0, // of another model it is not known
      cost: costOf(s.used, prices),
      ...(run ? { run: run.id } : {}),
    })
  }

  return out
}

/** What an agent does now, or did last: the tool and what for, `Bash · Run the test suite`. */
function doing(s: SessionState): string {
  const tool = s.did

  return tool ? `${tool.name}${tool.about || tool.target ? ` · ${tool.about || tool.target}` : ''}` : 'starting'
}

/** How many agents there are and what they cost, for the pill on row 4: of the same list as the Agents panel's. */
export function agentsSummary(list: readonly AgentEntry[]): AgentsSummary {
  const running = list.filter(a => a.running)
  const types = new Map<string, number>()
  for (const a of running) types.set(a.type, (types.get(a.type) ?? 0) + 1)
  const costs = list.map(a => a.cost)

  return {
    running: running.length,
    runningTypes: [...types.entries()].sort((a, b) => b[1] - a[1]),
    done: list.length - running.length,
    cost: !costs.length || costs.some(c => c !== null) ? costs.reduce<number>((n, c) => n + (c ?? 0), 0) : null,
  }
}
