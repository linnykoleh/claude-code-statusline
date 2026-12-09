import type { AgentInfo, On, RenderPropsOf, RenderSurface } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'
import type { Engine } from 'claude-code/testing'

type Row = RenderPropsOf['AgentRow']

const NOW = 1_800_000_000_000 // a frame boundary: the mark starts at ◐
const AGENT: AgentInfo = {
  id: 'a1',
  description: 'Compare outputs',
  type: 'general-purpose',
  status: 'running',
  kind: 'local_agent',
  taskStatus: 'running',
  label: 'Запускаю compare.py\nthen the diff',
  startTime: NOW - 393_000,
  cwd: '/',
  model: 'claude-opus-4-1',
  contextWindowSize: 200_000,
  tokenCount: 106_200,
  tokenSamples: [100_000, 100_000, 101_000, 102_000, 104_000, 106_200],
  cost: { usd: 0.84 },
  hasRow: true,
}
const ROW: Row = { ...AGENT, rowIds: ['a1'], columns: 100, isHidden: false }
const RIGHT = '▁▄▄▇█ · ctx 53% · $0.84 · 6m 33s · ↓ 106k'
const SGR = /\x1b\[[0-9;]*m/g

const plain = (body: string | undefined) => (body ?? '').replace(SGR, '')

// The test's own hook stands beneath the mod, for the engine: it keeps the props the mod passed down.
function rows(on: On, agents: () => AgentInfo[] = () => [AGENT]) {
  const seen: Row[] = []
  on('ui.render', { component: 'AgentRow' }, (_, e, next) => {
    seen.push(e.props)

    return next(e)
  })
  on('agent.list', () => ({ value: agents() }))

  return seen
}

async function draw($: Engine, props: Row, surface: RenderSurface = 'terminal') {
  return $.ui.mount({ plugin: 'agent-rows', surface, component: 'AgentRow', requestId: props.id, props })
}

test('a running row: yellow mark, type, first line of the label, and the right side aligned to the edge', async ($, on) => {
  mock.clock(on, { now: NOW })
  const seen = rows(on)
  const ui = await draw($, ROW)
  const body = seen.at(-1)?.body

  expect(plain(body)).toBe(`◐ general-purpose  Запускаю compare.py${' '.repeat(21)}${RIGHT}`)
  expect(body).toStartWith('\x1b[33m◐\x1b[39m \x1b[34mgeneral-purpose\x1b[39m  Запускаю compare.py ')
  expect(body).toContain('\x1b[2mctx\x1b[22m \x1b[33m53%\x1b[39m')
  expect(body).toContain('\x1b[2m6m 33s\x1b[22m')
  expect(seen.at(-1)?.label).toBe(ROW.label)
  expect(seen.at(-1)?.isHidden).toBe(false)

  // The first reading is the prompt, not growth; with fewer than two readings there is no spark.
  await ui.redraw({ ...ROW, tokenSamples: [0, 0, 40_000, 40_500, 41_500] })
  expect(plain(seen.at(-1)?.body)).toContain('  ▅█ · ctx 53% · ')
  await ui.redraw({ ...ROW, tokenSamples: [0, 0, 40_000] })
  expect(plain(seen.at(-1)?.body)).toContain('  ctx 53% · ')
  await ui.unmount()
})

test('while it runs the mark turns and the seconds tick; the timer stops when no agent runs', async ($, on) => {
  const clock = mock.clock(on, { now: NOW })
  let agents = [AGENT]
  let asked = 0
  const seen = rows(on, () => (asked++, agents))
  const ui = await draw($, ROW)

  await clock.advance(500)
  await ui.drawn()
  expect(plain(seen.at(-1)?.body)).toStartWith('◐ ') // a quarter turn a second, as the status line's mark
  await clock.advance(500)
  await ui.drawn()
  expect(plain(seen.at(-1)?.body)).toStartWith('◓ ')
  expect(plain(seen.at(-1)?.body)).toContain(' 6m 34s · ')
  await clock.advance(1000)
  await ui.drawn()
  expect(plain(seen.at(-1)?.body)).toStartWith('◑ ')

  agents = [{ ...AGENT, status: 'completed', taskStatus: 'completed' }]
  await clock.advance(1000)
  const [drawn, lists] = [seen.length, asked]
  await clock.advance(2000)
  await ui.drawn()
  expect(seen.length).toBe(drawn)
  expect(asked).toBe(lists)
  await ui.unmount()
})

test('a finished, failed or idle row: no mark, the type in its column, nothing yellow, its time standing still', async ($, on) => {
  const clock = mock.clock(on, { now: NOW })
  const seen = rows(on, () => [])
  const done: Row = { ...ROW, status: 'completed', taskStatus: 'completed', contextWindowSize: 1_000_000 }
  const ui = await draw($, done)

  expect(seen.at(-1)?.body).toStartWith('  \x1b[34mgeneral-purpose\x1b[39m  ')
  expect(seen.at(-1)?.body).not.toContain('\x1b[33m')
  await clock.advance(10_000)
  await ui.redraw(done)
  expect(plain(seen.at(-1)?.body)).toContain(' · 6m 33s · ')

  for (const status of ['failed', 'killed', 'idle'] as const) {
    await ui.redraw({ ...done, status })
    expect(plain(seen.at(-1)?.body)).toStartWith('  general-purpose  Запускаю compare.py ')
  }
  await ui.unmount()
})

test('ctx is dim below 50 %, yellow from 50 % and red from 80 %', async ($, on) => {
  mock.clock(on, { now: NOW })
  const seen = rows(on)
  const ui = await draw($, ROW)
  const cases = [
    [80_000, '\x1b[2m40%\x1b[22m'],
    [100_000, '\x1b[33m50%\x1b[39m'],
    [158_000, '\x1b[33m79%\x1b[39m'],
    [160_000, '\x1b[31m80%\x1b[39m'],
    [190_000, '\x1b[31m95%\x1b[39m'],
  ] as const

  for (const [tokenCount, ctx] of cases) {
    await ui.redraw({ ...ROW, tokenCount })
    expect(seen.at(-1)?.body).toContain(`\x1b[2mctx\x1b[22m ${ctx}`)
  }
  await ui.unmount()
})

test('a narrow row clips the label first, then drops spark, tokens, ctx and cost; the time stays', async ($, on) => {
  mock.clock(on, { now: NOW })
  const seen = rows(on)
  const long: Row = { ...ROW, label: 'Запускаю compare.py над усіма звітами за тиждень' }
  const ui = await draw($, long)
  const cases = [
    [78, 'Запускаю compar…', RIGHT],
    [77, 'Запускаю compare.py на…', 'ctx 53% · $0.84 · 6m 33s · ↓ 106k'],
    [61, 'Запускаю compar…', 'ctx 53% · $0.84 · 6m 33s'],
    [51, 'Запускаю compar…', '$0.84 · 6m 33s'],
    [43, 'Запускаю compar…', '6m 33s'],
    [30, 'За…', '6m 33s'],
  ] as const

  for (const [columns, label, right] of cases) {
    await ui.redraw({ ...long, columns })
    const body = plain(seen.at(-1)?.body)
    expect(body).toStartWith(`◐ general-purpose  ${label}  `)
    expect(body).toEndWith(`  ${right}`)
    expect([...body].length).toBe(columns)
  }

  await ui.redraw({ ...long, columns: 120 })
  expect(plain(seen.at(-1)?.body)).toContain('Запускаю compare.py над усіма звітами за тиждень')

  // A nested row's connector takes two columns a level.
  await ui.redraw({ ...long, id: 'a2', parentId: 'a1', rowIds: ['a1', 'a2'], columns: 80 })
  expect([...plain(seen.at(-1)?.body)].length).toBe(78)
  await ui.unmount()
})

test('a label or type with escape sequences or control characters reaches the row as plain text', async ($, on) => {
  mock.clock(on, { now: NOW })
  const seen = rows(on)
  const evil: Row = {
    ...ROW,
    status: 'completed',
    type: 'gen\x1b[5meral‮',
    label: '\x1b[31mevil\x1b[0m \x1b]8;;https://x.test\x07link\x1b]8;;\x07 \x9b2J tab\there\x07\x1b]52;c;aGk=\x1b\\\nsecond line',
  }
  const ui = await draw($, evil)
  const body = seen.at(-1)?.body ?? ''

  expect(plain(body)).toStartWith('  general  evil link tab here  ')
  expect(plain(body)).not.toContain('second line')
  expect(body.replace(/\x1b\[(?:2|22|31|33|34|39)m/g, '')).not.toMatch(/[\x00-\x1f\x7f-\x9f‮]/)
  await ui.unmount()
})

test('the row is the engine’s where the mod cannot draw it well', async ($, on) => {
  mock.clock(on, { now: NOW })
  const seen = rows(on)
  const cases: [Row, RenderSurface][] = [
    [ROW, 'desktop'],
    [ROW, 'vscode'],
    [ROW, 'mobile'],
    [{ ...ROW, columns: undefined }, 'terminal'],
    [{ ...ROW, startTime: Number.NaN }, 'terminal'],
    [{ ...ROW, isHidden: true, columns: undefined }, 'terminal'],
  ]

  for (const [props, surface] of cases) {
    const ui = await draw($, props, surface)
    expect(seen.at(-1)?.body).toBeUndefined()
    expect(seen.at(-1)?.isHidden).toBe(props.isHidden)
    expect(seen.at(-1)?.label).toBe(ROW.label)
    await ui.unmount()
  }

  // A body the person's settings already set is left as it is.
  const ui = await draw($, { ...ROW, body: 'from settings' })
  expect(seen.at(-1)?.body).toBe('from settings')
  await ui.unmount()

  // A hidden row is drawn, and stays hidden.
  const hidden = await draw($, { ...ROW, isHidden: true })
  expect(seen.at(-1)?.isHidden).toBe(true)
  expect(plain(seen.at(-1)?.body)).toStartWith('◐ general-purpose  ')
  await hidden.unmount()
})
