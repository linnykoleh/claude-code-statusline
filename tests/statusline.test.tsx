import type { On, RenderElement, RenderPropsOf } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'

import { buildRows, plainRow } from '../hooks/rows'
import type { Row, Snapshot } from '../hooks/rows'
import { prettyModel } from '../hooks/register'
import { agentRows, projectColumns, sessionRows, totalsColumns } from '../hooks/panel'
import type { AgentEntry } from '../hooks/panel'

const NOW = Date.parse('2026-12-10T12:00:00')
// a pill's rounded ends, and the icons of context (sun, cloud), cache, agents and skills
const [L, R] = ['\ue0b6', '\ue0b4']
const [SUN, CLOUD, CACHE, ROBOT, SKILLS] = ['\uf185', '\uf0c2', '\uf254', '🤖', '\uf02d']
const pillOf = (text: string) => `${L}${text}${R}`
const GAP = '  ' // after an icon
const SNAP: Snapshot = {
  now: NOW, frame: 0, model: 'Opus 5.5', effort: 'xhigh', fast: false, thinking: true, light: false, turnEffort: '', project: 'payments-api',
  branch: 'PAY-512-refund-retries', dirty: true, issueUrl: 'https://jira/browse/{key}', title: 'Refund retries',
  elapsedMs: 8_040_000, cost: 12.4, context: 61,
  limits: [{ label: '5h', percent: 28, resetsAt: NOW + 9_900_000 }, { label: 'Week', percent: 38, resetsAt: NOW + 274_000_000 }],
  activity: 'working', turn: { n: 12, start: NOW - 73_000, busy: true, took: null }, promptCost: 0.42, speed: 42,
  cache: { warm: true, expiresAt: NOW + 58 * 60_000 }, tokens: [12_000, 210_000, 300_000, 1_400_000],
  happened: { failed: { name: 'Bash', target: '' }, denied: {}, effort: '' },
  agents: { running: 3, runningTypes: [['Explore', 2], ['Plan', 1]], done: 2, cost: 3.43 }, skills: { count: 2, cost: 1.76 },
  added: 97, removed: 37, files: 2, commitsToday: 3,
  totals: {
    generated: NOW, today: { tokens: 21e6, cost: 36 }, avgDayCost: 24, last30: { tokens: 5e8, cost: 745 },
    last6m: { tokens: 3e9, cost: 4200 }, week: { tokens: 9e7, cost: 85 },
    burn: { perHour: 11, projected: 56, ends: Date.parse('2026-12-10T18:00:00') }, projects: {},
  },
}

// before anything happened: the same parts, with zeros
const NO_AGENTS: Snapshot['agents'] = { running: 0, runningTypes: [], done: 0, cost: 0 }
const NO_SKILLS: Snapshot['skills'] = { count: 0, cost: 0 }
const NO_TOKENS: Snapshot['tokens'] = [0, 0, 0, 0]
const NONE_YET = `${pillOf(`${ROBOT} 0 · $0.00`)}    ${pillOf(`${SKILLS}${GAP}0 · $0.00`)}`
const NOTHING_SENT = `Tokens 0 (in 0 · out 0 · cache 0)    ${pillOf(`${CACHE}${GAP}no cache yet`)}`

const lines = (s: Snapshot, columns: number, maxRows = 5) => buildRows(s, columns, maxRows).map(r => plainRow(r, columns))

test('five rows on a wide screen: identity with time and cost at the edge, pills, now, work, tokens and cache', () => {
  const rows = lines(SNAP, 160)
  expect(rows.length).toBe(5)
  expect(rows[0]).toStartWith('Opus 5.5 xhigh    payments-api    ⎇ PAY-512-refund-retries*    Refund retries')
  expect(rows[0]).toEndWith(pillOf('⏱ 2h 14m · $12.40'))
  expect(rows[0]!.length).toBe(160)
  expect(rows[1]).toBe([
    pillOf(`${CLOUD}${GAP}██████░░░░ 61%`), pillOf('5h ██▓░░░░░░░ 28% · 2h 45m'), pillOf('7d ███▓░░░░░░ 38% · 3d 4h'),
  ].join('  '))
  expect(rows[2]).toBe('◐ #12 1m 13s · $0.42 · 42 tok/s    ✗ Bash    Burn $11/h → $56 by 18:00')
  expect(rows[3]).toBe(`+97 −37 in 2 files · 3 commits today    ${pillOf(`${ROBOT} 5 · $3.43`)}    ${pillOf(`${SKILLS}${GAP}2 · $1.76`)}`) // the skills by count; their names and the todo are in the Session panel
  expect(rows[4]).toBe(`Tokens 1.9M (in 12k · out 210k · cache 1.7M)    ${pillOf(`${CACHE}${GAP}cache 58m left`)}`)
})

test('on 80 columns every row fits, parts going from the end', () => {
  for (const row of lines(SNAP, 80)) expect([...row].length).toBeLessThanOrEqual(80)
  const rows = lines(SNAP, 80)
  expect(rows[1]).toBe([pillOf(`${CLOUD}${GAP}██████░░░░ 61%`), pillOf('5h ██▓░░░░░░░ 28% · 2h 45m'), pillOf('7d ███▓░░░░░░ 38% · 3d 4h')].join('  '))
  expect(lines(SNAP, 56)[3]).toBe(`+97 −37 in 2 files · 3 commits today    ${pillOf(`${ROBOT} 5 · $3.43`)}`) // the skills went
  expect(lines(SNAP, 50).slice(3)).toEqual([
    '+97 −37 in 2 files · 3 commits today', // the agents went too
    'Tokens 1.9M (in 12k · out 210k · cache 1.7M)', // the cache went
  ])
})

test('a row too long for its gaps gets them half as wide before it loses a part', () => {
  const [tokens, cache] = ['Tokens 1.9M (in 12k · out 210k · cache 1.7M)', pillOf(`${CACHE}${GAP}cache 58m left`)]
  expect([67, 66, 65, 64].map(columns => lines(SNAP, columns)[4])).toEqual([`${tokens}    ${cache}`, `${tokens}  ${cache}`, `${tokens}  ${cache}`, tokens])
})

test('colour: the session time and cost share a grey pill, the cached tokens are teal as the cache pill beside them; both follow the theme', () => {
  const colours = (light: boolean) => {
    const rows = buildRows({ ...SNAP, light }, 160, 5)
    const find = (row: Row, text: string) => [...row.left, ...(row.right ?? [])].flat().find(seg => seg.text === text)

    return [find(rows[0]!, '2h 14m')?.bg, find(rows[0]!, '$12.40')?.bg, find(rows[4]!, '1.7M')?.color]
  }
  expect(colours(false)).toEqual(['#4a4a4a', '#4a4a4a', '#6fb7ba'])
  expect(colours(true)).toEqual(['#dcdcdc', '#dcdcdc', '#2b7a7e'])
})

test('a bar shades the cell after its full ones by quarters: 1 % is a quarter, not a whole cell', () => {
  const gauges = (percent: number) => lines({ ...SNAP, context: null, limits: [{ label: '5h', percent, resetsAt: null }] }, 160)[1]
  expect(gauges(1)).toBe(pillOf('5h ░░░░░░░░░░ 1%')) // the first quarter in the bar's colour, the track dim
  const one = buildRows({ ...SNAP, context: null, limits: [{ label: '5h', percent: 1, resetsAt: null }] }, 160, 5)[1]!.left[0]!
  expect(one.filter(seg => seg.text.includes('░')).map(seg => [seg.text, seg.color ?? 'dim'])).toEqual([['░', 'suggestion'], ['░░░░░░░░░', 'dim']])
  expect([5, 10, 61, 99, 100].map(gauges)).toEqual([
    pillOf('5h ▒░░░░░░░░░ 5%'), pillOf('5h █░░░░░░░░░ 10%'), pillOf('5h ██████░░░░ 61%'),
    pillOf('5h ██████████ 99%'), pillOf('5h ██████████ 100%'),
  ])
})

test('the session name takes up to 42 columns, cut to the room row 1 has left before it goes', () => {
  const named = { ...SNAP, title: 'Guardrails for observability in the payments API refunds' }
  expect(lines(named, 200)[0]).toContain('    Guardrails for observability in the payme…  ')
  const narrow = lines(named, 100)[0]!
  expect(narrow).toBe(`Opus 5.5 xhigh    payments-api    ⎇ PAY-512-refund-retries*    Guardrails for…   ${pillOf('⏱ 2h 14m · $12.40')}`)
  expect(lines(named, 80)[0]).toStartWith('Opus 5.5 xhigh    payments-api    ⎇ PAY-512-refund-retries*  ') // too little room: it goes
})

test('a short window keeps the first rows; what has not happened yet shows as zero', () => {
  expect(lines(SNAP, 160, 2).length).toBe(2)
  const quiet = { ...SNAP, added: 0, removed: 0, files: 0, commitsToday: 0, agents: NO_AGENTS, skills: NO_SKILLS, tokens: NO_TOKENS, cache: null }
  expect(lines(quiet, 160).slice(3)).toEqual([`+0 −0 in 0 files · 0 commits today    ${NONE_YET}`, NOTHING_SENT])
})

test('a new session without totals, transcript or limits still draws who and where', () => {
  const fresh: Snapshot = {
    ...SNAP, branch: '', dirty: false, title: '', cost: 0, context: 0, limits: [], activity: '', turn: null, promptCost: null,
    speed: null, happened: null, agents: NO_AGENTS, skills: NO_SKILLS, added: 0, removed: 0,
    files: 0, commitsToday: null, totals: null, cache: null, tokens: NO_TOKENS,
  }
  const rows = lines(fresh, 120)
  expect(rows.length).toBe(4)
  expect(rows[0]).toMatch(new RegExp(`^Opus 5\\.5 xhigh    payments-api +${pillOf('⏱ 2h 14m · \\$0\\.00')}$`))
  expect(rows[0]!.length).toBe(120)
  expect(rows.slice(1)).toEqual([pillOf(`${SUN}${GAP}░░░░░░░░░░ 0%`), `+0 −0 in 0 files    ${NONE_YET}`, NOTHING_SENT]) // no repository: no commits to count
})

test('waiting: row 3 keeps the prompt and the burn rate, the prompt cache pill after the tokens on row 5: how long it stays warm, or what a cold one costs', () => {
  const waiting: Snapshot = {
    ...SNAP, activity: 'waiting', turn: { n: 12, start: NOW - 120_000, busy: false, took: 52_000 },
    cache: { warm: false, recache: 180_000 }, happened: null,
  }
  expect(lines(waiting, 200)[2]).toBe('○ #12 52s · $0.42 · 42 tok/s    Burn $11/h → $56 by 18:00')
  expect(lines(waiting, 200)[4]).toBe(`Tokens 1.9M (in 12k · out 210k · cache 1.7M)    ${pillOf(`${CACHE}${GAP}cache cold · +180k tok`)}`)
  const warm = { ...waiting, cache: { warm: true, expiresAt: NOW + 59 * 60_000 } }
  expect(lines(warm, 200)[4]).toEndWith(`    ${pillOf(`${CACHE}${GAP}cache 59m left`)}`)
  expect(lines(warm, 200).slice(0, 4).join('')).not.toContain(CACHE) // on row 5 alone
})

test('the effort: the session level, and the level of a turn in yellow only where it is known to differ', () => {
  const head = (effort: string, turnEffort: string) => lines({ ...SNAP, effort, turnEffort }, 160)[0]!
  expect(head('xhigh', '')).toStartWith('Opus 5.5 xhigh    ')
  expect(head('xhigh', 'xhigh')).toStartWith('Opus 5.5 xhigh    ')
  expect(head('xhigh', 'max')).toStartWith('Opus 5.5 max·turn    ')
  expect(head('', 'xhigh')).toStartWith('Opus 5.5 xhigh    ') // the session's level not known yet: no ·turn
  expect(head('', '')).toStartWith('Opus 5.5    ')
})

test('row 3: the prompt, the call that failed and the burn rate, which stays whole when it is narrow', () => {
  expect(lines(SNAP, 160)[2]).toBe('◐ #12 1m 13s · $0.42 · 42 tok/s    ✗ Bash    Burn $11/h → $56 by 18:00')
  expect(lines(SNAP, 59)[2]).toBe('◐ #12 1m 13s · $0.42 · 42 tok/s  Burn $11/h → $56 by 18:00') // the failed call went
  expect(lines(SNAP, 30)[2]).toBe('Burn $11/h → $56 by 18:00')
})

test('model ids read as names', () => {
  expect([prettyModel('claude-opus-5-5'), prettyModel('claude-sonnet-4-5-20250929[1m]'), prettyModel('Opus 5.5')])
    .toEqual(['Opus 5.5', 'Sonnet 4.5 1M', 'Opus 5.5'])
})

// --- the hook itself, as the engine runs it ---

const flat = (node: unknown): string => {
  if (typeof node === 'string' || typeof node === 'number') return String(node)
  if (Array.isArray(node)) return node.map(flat).join('')
  const el = node as RenderElement & { children?: unknown }

  return el && typeof el === 'object' ? flat(el.children ?? []) : ''
}

function engine(on: On) {
  on('session.id', () => ({ value: 'sid' }))
  on('session.info', () => ({ value: { transcriptPath: '', state: { status: 'idle' } } }))
  on('session.root', () => ({ value: '/work/payments-api' }))
  on('session.cwd', () => ({ value: '/work/payments-api' }))
  on('session.model', () => ({ value: 'claude-opus-5-5' }))
  on('session.usage', () => ({
    value: {
      startedAt: NOW - 60_000, context: { window: 200_000, tokens: 40_000, percent: 20 }, cost: { usd: 0.5 },
      rateLimits: [{ kind: 'five_hour', percentUsed: 10, resetsAt: new Date(NOW + 3_600_000).toISOString() }],
    },
  }))
  on('config.list', () => ({ value: [] }))
  on('agent.list', () => ({ value: [] }))
  on('env.get', () => ({ value: undefined }))
  on('fs.read', () => ({ value: '' }))
  on('fs.list', () => ({ value: [] }))
  on('process.run', () => ({ value: { exitCode: 1, stdout: '', stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }))
}

test('the StatusLine hook draws the rows under the prompt from what the engine says', async ($, on) => {
  mock.clock(on, { now: NOW })
  engine(on)
  const props: RenderPropsOf['StatusLine'] = { text: null, isManaged: false, isWorking: false, maxRows: 5, columns: 100 }
  const ui = await $.ui.mount({ plugin: 'statusline', surface: 'terminal', component: 'StatusLine', requestId: 'status', props })
  const tree = await ui.drawn()
  const text = flat(tree)
  expect(await ui.keepsBeneath()).toBe(false) // the mod is the status line: nothing beneath is drawn with it
  expect(text).toContain('Opus 5.5')
  expect(text).toContain('payments-api')
  expect(text).toContain('⏱ 1m')
  expect(text).toContain('$0.50')
  expect(text).toContain(pillOf(`${SUN}${GAP}██░░░░░░░░ 20%`))
  expect(text).toContain(pillOf('5h █░░░░░░░░░ 10% · 1h 0m'))
  expect(text).toContain(`+0 −0 in 0 files    ${NONE_YET}`)
  expect(text).toContain('Tokens 0 (in 0 · out 0 · cache 0)')
  await ui.unmount()
})

test('where the organization draws the status line, the mod leaves it alone', async ($, on) => {
  mock.clock(on, { now: NOW })
  engine(on)
  const props: RenderPropsOf['StatusLine'] = { text: 'managed', isManaged: true, isWorking: false, maxRows: 5, columns: 100 }
  const ui = await $.ui.mount({ plugin: 'statusline', surface: 'terminal', component: 'StatusLine', requestId: 'status', props })
  expect(flat(await ui.drawn())).not.toContain('Opus')
  await ui.unmount()
})

test('the Project, Totals, Agents and Session buttons above the prompt open their panels, one at a time, as tabs', async ($, on) => {
  mock.clock(on, { now: NOW })
  engine(on)
  const props: RenderPropsOf['AbovePrompt'] = {
    hasSurvey: false, isCollapsed: false, isWorking: false, maxRows: 10, bodyColumns: 150,
    scroll: { offset: 0, bodyRows: 9, totalRows: 1 } as never, view: {} as never,
  }
  const ui = await $.ui.mount({ plugin: 'statusline', surface: 'terminal', component: 'AbovePrompt', requestId: 'band', props })
  expect(await ui.find({ key: 'project' })).toBeDefined()
  expect(await ui.find({ key: 'totals' })).toBeDefined()
  expect(flat(await ui.drawn())).toBe('') // the buttons alone: their labels are props
  await ui.press({ key: 'totals' })
  await ui.redraw(props)
  expect(flat(await ui.drawn())).toContain('$0.50') // the session's column
  await ui.press({ key: 'project' }) // the other tab: Totals closes
  await ui.redraw(props)
  const project = flat(await ui.drawn())
  expect(project).toContain('payments-api')
  expect(project).toContain('still counting')
  expect(project).not.toContain('$0.50')
  await ui.press({ key: 'agents' }) // the third tab
  await ui.redraw(props)
  expect(flat(await ui.drawn())).toContain('No agents in this session yet.')
  await ui.press({ key: 'session' }) // the fourth tab
  await ui.redraw(props)
  expect(flat(await ui.drawn())).toContain('No tools in this session yet.')
  await ui.press({ key: 'session' })
  await ui.redraw(props)
  expect(flat(await ui.drawn())).toBe('')
  await ui.unmount()
})

const used = (more: Partial<Parameters<typeof sessionRows>[0]>) => ({
  todos: [], running: [], counts: {}, errors: {}, skills: [], alarms: { api: {}, hooks: {}, mcp: [] }, ...more,
})
const named = (...names: string[]) => names.map(name => ({ name, cost: null }))
const IDLE = 'now     nothing running' // on every Session panel while no tool runs
const plain = (rows: Row[]) => rows.map(r => plainRow(r, 100)).filter(text => text !== IDLE)
const todo = (content: string, status: string) => ({ content, status, active: '' })

test('the Session panel: every tool by count with its failures, then the skills by full name, wrapped', () => {
  expect(plain(sessionRows(used({ counts: { Read: 6, Bash: 5, Edit: 2, Grep: 2 }, errors: { Bash: 1 }, skills: named('superpowers:brainstorming', 'cdn-db') }), 100, 10)))
    .toEqual(['tools   Read ×6 · Bash ×5 (1✗) · Edit ×2 · Grep ×2', `skills  ${L}superpowers:brainstorming${R} ${L}cdn-db${R}`])
  expect(plain(sessionRows(used({ counts: { Read: 6, Bash: 5, Edit: 2, Grep: 2 } }), 30, 10)))
    .toEqual(['tools   Read ×6 · Bash ×5', '        Edit ×2 · Grep ×2'])
  expect(plain(sessionRows(used({ skills: named('cdn-db') }), 100, 10))).toEqual([`skills  ${L}cdn-db${R}`])
  expect(plain(sessionRows(used({}), 100, 10))).toEqual(['No tools in this session yet.'])
  expect(plain(sessionRows(used({ counts: { Bash: 1 }, skills: named('plugin:a-skill-whose-name-is-much-longer-than-thirty') }), 30, 10)))
    .toEqual(['tools   Bash ×1', `skills  ${L}plugin:a-skill-whose-name-is-much-longer-than-thirty${R}`])
  expect(plain(sessionRows(used({ counts: { 'evil\x1b[31m': 1 }, skills: named('bad\x1b]0;x\x07') }), 100, 10))).toEqual(['tools   evil ×1', `skills  ${L}bad${R}`]) // no escape reaches the terminal
})

test('the Session panel says what runs now, calls alike counted together, on a line that stays when nothing does', () => {
  const bash = { name: 'Bash', target: '', start: NOW }
  const running = [{ name: 'Edit', target: 'refund.py', start: NOW }, bash, bash, { name: 'mcp__jira__search', target: '', start: NOW }]
  expect(plain(sessionRows(used({ todos: [todo('Add the limit', 'in_progress')], running, counts: { Bash: 3 } }), 100, 10)))
    .toEqual(['todo    ▸ Add the limit', 'now     ◐ Edit refund.py · ◐ Bash ×2 · ◐ search', 'tools   Bash ×3'])
  expect(sessionRows(used({ counts: { Bash: 3 } }), 100, 10).map(r => plainRow(r, 100))).toEqual([IDLE, 'tools   Bash ×3'])
})

test('the Session panel says what the work under each skill cost, where it is known', () => {
  const rows = sessionRows(used({ skills: [{ name: 'superpowers:brainstorming', cost: 1.01 }, { name: 'cdn-db', cost: null }] }), 100, 10)
  expect(plain(rows)).toEqual([`skills  ${L}superpowers:brainstorming · $1.01${R} ${L}cdn-db${R}`])
})

test('the skills pill is the count alone while the prices are not known', () => {
  expect(lines({ ...SNAP, skills: { count: 2, cost: null } }, 160)[3]).toEndWith(pillOf(`${SKILLS}${GAP}2`))
})

test('the Session panel leaves the Skill tool out of the tools when the skills line names them, unless a call failed', () => {
  const counts = { Bash: 7, Skill: 3, Write: 2, Read: 1 }
  expect(plain(sessionRows(used({ counts, skills: named('a', 'b', 'c') }), 100, 10)))
    .toEqual(['tools   Bash ×7 · Write ×2 · Read ×1', `skills  ${L}a${R} ${L}b${R} ${L}c${R}`])
  expect(plain(sessionRows(used({ counts, errors: { Skill: 1 }, skills: named('a', 'b') }), 100, 10)))
    .toEqual(['tools   Bash ×7 · Skill ×3 (1✗) · Write ×2 · Read ×1', `skills  ${L}a${R} ${L}b${R}`]) // the failure would be lost
  expect(plain(sessionRows(used({ counts }), 100, 10))).toEqual(['tools   Bash ×7 · Skill ×3 · Write ×2 · Read ×1']) // no names to show
})

test('the Session panel lists what went wrong in the session after the todo list: API errors, failing hooks, MCP servers that dropped', () => {
  const alarms = { api: { '529': 2 }, hooks: { Stop: 3, PreToolUse: 1 }, mcp: ['jira'] }
  const rows = sessionRows(used({ todos: [todo('Add the retry limit', 'in_progress')], alarms, counts: { Bash: 1 } }), 100, 10)
  expect(plain(rows)).toEqual([
    'todo    ▸ Add the retry limit', 'alarms  API 529 ×2 · hook ✗ Stop ×3 · hook ✗ PreToolUse · MCP ✗ jira', 'tools   Bash ×1',
  ])
  expect(rows[2]!.left[0]!.filter(seg => seg.text === '✗').map(seg => seg.color)).toEqual(['error', 'error', 'error'])
  expect(plain(sessionRows(used({ alarms: { api: {}, hooks: { 'evil\x1b[31m': 1 }, mcp: [] } }), 100, 10))).toEqual(['alarms  hook ✗ evil'])
})

test('the Session panel draws each skill as a pill in the tint of the skills pill on row 4, dark or light', () => {
  const tints = (light: boolean) => sessionRows(used({ skills: named('cdn-db') }), 100, 10, light).at(-1)!.left[0]!.filter(seg => seg.text === 'cdn-db').map(seg => seg.bg)
  expect(tints(false)).toEqual(['#43243a'])
  expect(tints(true)).toEqual(['#fbe1ef'])
})

test('the Session panel starts with the todo list: done, at work, waiting, one a line, cut to the room', () => {
  const todos = [
    todo('Read the retry loop', 'completed'), todo('Add the retry limit', 'in_progress'),
    todo('Test three failures in a row', 'pending'), todo('Dropped', 'deleted'),
  ]
  const rows = sessionRows(used({ todos, counts: { Bash: 1 } }), 100, 10)
  expect(plain(rows)).toEqual([
    'todo    ✓ Read the retry loop', '        ▸ Add the retry limit', '        · Test three failures in a row', 'tools   Bash ×1',
  ])
  expect(rows.slice(0, 2).map(r => r.left[0]![1]!.color)).toEqual(['success', 'warning']) // ✓ green, ▸ yellow
  expect(plain(sessionRows(used({ todos: [todo('Add the retry limit and a test for three failures', 'in_progress')] }), 30, 10)))
    .toEqual(['todo    ▸ Add the retry limit…'])
  expect(plain(sessionRows(used({ counts: { A: 1, B: 1, C: 1, D: 1, E: 1, F: 1 }, skills: named('s') }), 20, 3)))
    .toEqual(['tools   A ×1 · B ×1', '+3 more']) // cut to the room, and says so
})

test('the Agents panel: a line of totals, then an agent a line, those that run first, the newest next', () => {
  const agent = (id: string, more: Partial<AgentEntry>): AgentEntry => ({
    id, type: 'Explore', label: 'Reading refund.py', running: false, startTime: NOW - 60_000, endedAt: NOW - 10_000,
    tokens: 50_000, window: 200_000, cost: 0.2, samples: [], ...more,
  })
  const list = [
    agent('a', { label: 'An old one', startTime: NOW - 600_000, endedAt: NOW - 500_000 }),
    agent('b', { type: 'Plan', label: 'Weighing a cap', running: true, endedAt: null, tokens: 120_000, cost: 0.66 }),
    agent('c', { label: 'Grepping the handlers' }),
  ]
  const lines = agentRows(list, {}, NOW, 0, 100, 10).map(r => plainRow(r, 100))
  expect(lines[0]).toBe('agents 3 · 1 running · $1.06')
  expect(lines[1]).toMatch(/^◐ Plan     Weighing a cap +ctx 60% · \$0\.66 · 1m 0s · ↓ 120k$/)
  expect(lines[2]).toMatch(/^  Explore  Grepping the handlers +ctx 25% · \$0\.20 · 50s · ↓ 50k$/) // ended: its time stands
  expect(lines[3]).toMatch(/^  Explore  An old one +ctx 25% · \$0\.20 · 1m 40s · ↓ 50k$/)
  expect(lines.every(l => [...l].length <= 100)).toBe(true)
  expect(agentRows(list, {}, NOW, 0, 100, 2).map(r => plainRow(r, 100)).at(-1)).toBe('+1 more')
  expect(agentRows([], {}, NOW, 0, 100, 10).map(r => plainRow(r, 100))).toEqual(['No agents in this session yet.'])
})

test('the project panel: cost, sessions, time with Claude and commits, each with its detail', () => {
  const p = { tokens: 998e6, cost: 1340, sessions: 60, worked: 6480, since: '2026-06-12', cwd: '/r' }
  expect(projectColumns('payments-api', p, 5, 2)).toEqual([
    { label: 'project', value: 'payments-api', detail: 'since 12 Jun' },
    { label: 'cost', value: '$1.3k', detail: '998M tok' },
    { label: 'sessions', value: '60', detail: '$22 a session' },
    { label: 'with Claude', value: '1h 48m', detail: '1m a session' },
    { label: 'commits', value: '5', detail: '2 today' },
  ])
  expect(projectColumns('new-repo', p, null, null).map(c => c.label)).toEqual(['project', 'cost', 'sessions', 'with Claude'])
})

test('the Totals panel: a column a period, its cost and its tokens', () => {
  const cols = totalsColumns(SNAP.totals, { cost: 10.9, tokens: [234, 135_000, 1_000_000, 25_000_000] })
  expect(cols.map(c => `${c.label}: ${c.value}`)).toEqual([
    'session: $10.90', 'today: $36', 'this week: $85', 'last 30 days: $745', 'last 6 months: $4.2k',
  ])
  expect(cols[0]!.detail).toBe('26M tok · out 135k')
  expect(cols[1]!.detail).toBe('21M tok · 1.5× avg')
  expect(cols[2]!.detail).toBe('90M tok') // this week
  expect(cols[3]!.detail).toBe('500M tok') // the last 30 days
})
