// Draws the README's GIF, the social preview and the plugin's icon from made-up data, through the mod's own
// functions, so nothing of yours ends up in them. Needs Google Chrome (or Chromium), ffmpeg and a Nerd Font,
// MesloLGS NF.
//
//   npx tsx demo/make-demo.ts
//
// writes demo/statusline.gif, demo/social-preview.png and .claude-plugin/icon.png.
//
// The GIF is a loop of LOOP seconds: a prompt is sent, three agents start under it one by one and work, and the
// Project, Totals, Agents and Session panels open above the prompt in turn. `scene(t)` draws the terminal at `t`
// seconds into the loop; each frame is shot by headless Chrome, and ffmpeg joins them with one palette.

import { execFile, execFileSync } from 'node:child_process'
import { existsSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { promisify } from 'node:util'

import { agentRowBody } from '../hooks/agent-row'
import { agentRows, columnWidth, projectColumns, sessionRows, totalsColumns } from '../hooks/panel'
import type { AgentEntry, Column } from '../hooks/panel'
import { buildRows } from '../hooks/rows'
import type { Row, Seg, Snapshot } from '../hooks/rows'
import type { RunningTool } from '../hooks/transcript'

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const COLUMNS = 150
const NOW = new Date(2026, 5, 18, 14, 20).getTime() // a Thursday afternoon; the loop's start
const H = 3600_000
const FPS = 2
const LOOP = 18 // seconds
const LINES = 22 // the window's height in lines; what is taller scrolls off the top, as in a terminal
const SCALE = 2 // the GIF's pixels a CSS pixel: sharp on a Retina screen, where the README shows it at about 900 px
const PROMPT = 'add a retry limit to refunds'
const SENT = 1.5 // when the prompt is sent
const TOKENS: Snapshot['tokens'] = [12_000, 210_000, 300_000, 1_400_000] // the session's: input, output, cache written, cache read
const SKILLS = [{ name: 'superpowers:brainstorming', cost: 1.12 }, { name: 'superpowers:writing-plans', cost: 0.64 }]

type Panel = 'project' | 'totals' | 'agents' | 'session' | null
const PANELS: [number, Panel][] = [[5, 'project'], [8, 'totals'], [11, 'agents'], [14, 'session'], [17, null]]
const BUTTONS: [Exclude<Panel, null>, string][] = [['project', 'Project'], ['totals', 'Totals'], ['agents', 'Agents'], ['session', 'Session']]

// Claude Code's dark theme, for the theme colours the mod draws with
const THEME: Record<string, string> = {
  claude: '#d77757', success: '#4eba65', error: '#ff6b80', warning: '#ffc107',
  suggestion: '#b1b9f9', permission: '#b1b9f9', inactive: '#999999', subtle: '#505050', text: '#ffffff',
}
const BG = '#1e1f29'
const FG = '#d6d6d6'
const DIM = '#868b96'
const ANSI: Record<number, string> = { 31: THEME.error!, 33: THEME.warning!, 34: '#61afef' }
const CHROME = [
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  '/Applications/Chromium.app/Contents/MacOS/Chromium',
  '/usr/bin/google-chrome',
  '/usr/bin/chromium',
  '/usr/bin/chromium-browser',
]

// --- the made-up session ---

/** An agent of the prompt: it starts at `start` s, ends at `end` (or runs on) and reads `unit` tokens times a step a
 * second, the steps uneven, as tool results come in lumps. */
type Agent = { type: string; label: string; start: number; end: number | null; from: number; unit: number; usd: number; seed: number }
const STEPS = [3, 7, 2, 9, 5, 1, 8, 4, 6, 10]
const AGENTS: Agent[] = [
  { type: 'Explore', label: 'Reading refund.py for the retry loop', start: 2, end: 12.5, from: 9_000, unit: 900, usd: 6.8e-6, seed: 0 },
  { type: 'Explore', label: 'Grepping the refund handlers', start: 2.5, end: null, from: 7_000, unit: 480, usd: 6.8e-6, seed: 3 },
  { type: 'Plan', label: 'Weighing a cap of three retries', start: 3, end: null, from: 21_000, unit: 1_300, usd: 5.8e-6, seed: 6 },
]
// two agents of earlier prompts, ended: the Agents panel lists them and the 🤖 pill counts them
const EARLIER: AgentEntry[] = [
  {
    id: 'e1', type: 'general-purpose', label: 'Reviewing the refund API', running: false, startTime: NOW - 40 * 60_000,
    endedAt: NOW - 33 * 60_000 - 12_000, tokens: 88_000, window: 200_000, cost: 1.21,
    samples: [10_000, 22_000, 30_000, 47_000, 55_000, 61_000, 74_000, 80_000, 88_000],
  },
  {
    id: 'e2', type: 'Explore', label: 'Finding where refunds are retried', running: false, startTime: NOW - 52 * 60_000,
    endedAt: NOW - 49 * 60_000 - 40_000, tokens: 41_000, window: 200_000, cost: 0.83,
    samples: [6_000, 9_000, 15_000, 18_000, 27_000, 30_000, 36_000, 41_000],
  },
]
// what the main session runs while the agents work: [from, to, tool]
const MAIN_TOOLS: [number, number, Omit<RunningTool, 'start'>][] = [
  [SENT, 3.5, { name: 'Agent', target: '' }],
  [4, 8.5, { name: 'Read', target: 'refund.py' }],
  [8.5, 10, { name: 'Bash', target: '' }],
  [10, 13, { name: 'Grep', target: 'max_retries' }],
  [13, LOOP, { name: 'Edit', target: 'refund.py' }],
]
const TRANSCRIPT_BEFORE = [
  '<span class="you">&gt; log each refund attempt</span>',
  '',
  '⏺ Each refund attempt is now logged with its order id and its try.',
  '  <span class="dim">⎿  Edited refund.py (+12 −3)</span>',
  '  <span class="dim">⎿  Ran pytest tests/refunds: 14 passed</span>',
  '',
  '⏺ Done. The change is committed, and the tests pass.',
]
const TRANSCRIPT_AFTER = [
  '',
  `<span class="you">&gt; ${PROMPT}</span>`,
  '',
  "⏺ I'll read the refund code and weigh a retry cap, with three agents.",
]

const tokensAt = (a: Agent, seconds: number) => {
  let n = a.from
  for (let k = 0; k < seconds; k++) n += a.unit * STEPS[(k + a.seed) % STEPS.length]! * Math.min(1, seconds - k)

  return Math.round(n)
}

/** The prompt's agents at `t`, as the Agents panel takes them; those not started yet are left out. */
function agentsAt(t: number): AgentEntry[] {
  return AGENTS.filter(a => t >= a.start).map((a, i) => {
    const ended = a.end !== null && t >= a.end
    const ran = (ended ? a.end! : t) - a.start
    const tokens = tokensAt(a, ran)

    return {
      id: `a${i}`, type: a.type, label: a.label, running: !ended, startTime: NOW + a.start * 1000,
      endedAt: ended ? NOW + a.end! * 1000 : null, tokens, window: 200_000, cost: tokens * a.usd,
      samples: Array.from({ length: Math.floor(ran) + 1 }, (_, k) => tokensAt(a, k)), // a reading a second
    }
  })
}

function snapshot(t: number, mine: AgentEntry[]): Snapshot {
  const now = NOW + t * 1000
  const sent = t >= SENT
  const all = [...mine, ...EARLIER]
  const running = mine.filter(a => a.running)
  const types: Record<string, number> = {}
  for (const a of running) types[a.type] = (types[a.type] ?? 0) + 1
  const turnCost = 0.05 * Math.max(0, t - SENT) + mine.reduce((sum, a) => sum + (a.cost ?? 0), 0)

  return {
    now, frame: Math.floor(t), model: 'Opus 5.5', effort: 'xhigh', fast: false, thinking: true, light: false, turnEffort: '',
    project: 'payments-api', branch: 'PAY-512-refund-retries', dirty: true, issueUrl: '', title: 'Refund retries',
    elapsedMs: 2 * H + 14 * 60_000 + t * 1000, cost: 11.98 + turnCost, context: 61 + Math.floor(Math.max(0, t - SENT) / 4),
    limits: [{ label: '5h', percent: 28, resetsAt: NOW + 2.75 * H }, { label: 'Week', percent: 38, resetsAt: NOW + 76 * H }],
    activity: sent ? 'working' : 'waiting',
    turn: sent
      ? { n: 12, start: NOW + SENT * 1000, busy: true, end: null, took: null }
      : { n: 11, start: NOW - 3 * 60_000, busy: false, end: NOW - 40_000, took: 2 * 60_000 + 20_000 },
    promptCost: sent ? turnCost : 0.42, speed: 42,
    cache: { warm: true, expiresAt: (sent ? now : NOW) + 59 * 60_000 + 30_000 },
    tokens: TOKENS,
    running: MAIN_TOOLS.filter(([from, to]) => t >= from && t < to).map(([from, , tool]) => ({ ...tool, start: NOW + from * 1000 })),
    happened: { failed: t >= 10 ? { name: 'Bash', target: '' } : null, denied: {}, skill: '', effort: '' },
    agents: {
      running: running.length, runningTypes: Object.entries(types), done: all.length - running.length,
      cost: all.reduce((sum, a) => sum + (a.cost ?? 0), 0),
    },
    skills: { count: SKILLS.length, cost: SKILLS.reduce((sum, s) => sum + s.cost, 0) },
    added: t >= 16 ? 109 : 97, removed: t >= 16 ? 40 : 37, files: 2, commitsToday: 3,
    totals: {
      generated: NOW, today: { tokens: 21e6, cost: 36 }, avgDayCost: 24, last30: { tokens: 532e6, cost: 745 },
      last6m: { tokens: 3e9, cost: 4200 }, week: { tokens: 61e6, cost: 85 },
      burn: { perHour: 11, projected: 56, ends: NOW + 2.75 * H }, projects: {},
    },
  }
}

/** The Session panel's lists at `t`: the counts grow as the main session runs its tools. */
function sessionUse(t: number, mine: AgentEntry[]) {
  const after = (at: number) => Number(t >= at)

  return {
    todos: [
      { content: 'Read the refund handlers', status: 'completed', active: '' },
      { content: 'Add the retry limit', status: 'in_progress', active: '' },
      { content: 'Cover three failures in a row with a test', status: 'pending', active: '' },
      { content: 'Note it in the changelog', status: 'pending', active: '' },
    ],
    alarms: { api: {}, hooks: { Stop: 2 }, mcp: [] },
    counts: {
      Read: 14 + after(4), Bash: 9 + after(8.5), Edit: 6 + after(13), Grep: 5 + after(10), Agent: 2 + mine.length,
      TodoWrite: 3, Skill: 2,
    },
    errors: { Bash: 1 + after(10) },
    skills: SKILLS,
  }
}

// --- drawing ---

const esc = (text: string) => text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
const colour = (c: unknown) => (typeof c === 'string' ? (THEME[c] ?? c) : undefined)
const line = (inner: string, right = '') => `<div class="line"><span>${inner}</span><span>${right}</span></div>`

function seg(s: Seg): string {
  const style = [`color:${colour(s.color) ?? (s.dim ? DIM : FG)}`]
  if (s.bg) style.push(`background:${s.bg}`)
  if (s.bold) style.push('font-weight:700')

  return `<span style="${style.join(';')}">${esc(s.text)}</span>`
}

function row(r: Row): string {
  const join = (parts: Seg[][], sep: Seg) => parts.flatMap((p, i) => (i ? [sep, ...p] : p)).map(seg).join('')

  return line(join(r.left, r.sep ?? { text: ' │ ', dim: true }), r.right?.length ? join(r.right, { text: '  ' }) : '')
}

/** The agent rows' text: their own SGR styles, as the terminal draws them. */
function ansi(text: string): string {
  let out = ''
  let dim = false
  let fg: string | undefined
  for (const part of text.split(/(\x1b\[[0-9;]*m)/)) {
    const m = /^\x1b\[([0-9;]*)m$/.exec(part)
    if (!m) {
      if (part) out += `<span style="color:${fg ?? (dim ? DIM : FG)}">${esc(part)}</span>`
      continue
    }
    const code = Number(m[1])
    if (code === 2) dim = true
    else if (code === 22) dim = false
    else if (code === 39) fg = undefined
    else if (ANSI[code]) fg = ANSI[code]
  }

  return out
}

function panel(columns: Column[], width: number): string {
  const cells = columns
    .map(c => `<div class="cell" style="width:${width}ch"><div class="dim">${esc(c.label)}</div><b>${esc(c.value)}</b><div class="dim">${esc(c.detail)}</div></div>`)
    .join('')

  return `<div class="panel">${cells}</div>`
}

const openAt = (t: number): Panel => PANELS.filter(([at]) => t >= at).pop()?.[1] ?? null

/** The band above the prompt: the four buttons, the open one pressed, and its panel. */
function band(open: Panel, t: number, s: Snapshot, mine: AgentEntry[]): string {
  const bodyColumns = COLUMNS - 5
  const buttons = BUTTONS.map(([p, name]) => (p === open ? `<span class="inv">${name} ▴</span>` : `${name} ▾`)).join('  ')
  const out = [line('', `${buttons} <span class="dim">[-]</span>`)]
  if (open === 'project') {
    const project = { tokens: 180e6, cost: 612, sessions: 41, worked: 63 * 3600, since: '2026-03-02', cwd: '' }
    out.push(panel(projectColumns('payments-api', project, 214, s.commitsToday), columnWidth(bodyColumns)))
  } else if (open === 'totals') {
    out.push(panel(totalsColumns(s.totals, { cost: s.cost, tokens: TOKENS }), columnWidth(bodyColumns)))
  } else if (open === 'agents') {
    out.push(...agentRows([...mine, ...EARLIER], s.now, s.frame, bodyColumns, 10).map(row))
  } else if (open === 'session') {
    out.push(...sessionRows(sessionUse(t, mine), bodyColumns, 15).map(row))
  }

  return out.join('')
}

/** The terminal at `t` seconds into the loop; `open` forces a panel open. */
function scene(t: number, open: Panel = openAt(t)): string {
  const mine = agentsAt(t)
  const s = snapshot(t, mine)
  const sent = t >= SENT
  const typed = sent ? '' : PROMPT.slice(0, Math.round(PROMPT.length * Math.min(1, (t + 0.5) / SENT)))
  const transcript = [...TRANSCRIPT_BEFORE, ...(sent ? TRANSCRIPT_AFTER : [])].map(text => line(text || ' '))
  const rule = `<div class="rule">${'─'.repeat(COLUMNS)}</div>`
  const status = buildRows(s, COLUMNS - 4, 5).map(row)
  const agents = AGENTS.filter(a => t >= a.start).map((a, i) => {
    const entry = mine[i]!
    const body = agentRowBody(
      {
        id: entry.id, type: a.type, label: a.label, status: entry.running ? 'running' : 'completed', startTime: entry.startTime,
        columns: COLUMNS - 4, tokenCount: entry.tokens, contextWindowSize: entry.window, cost: { usd: entry.cost },
        tokenSamples: entry.samples,
      } as never,
      s.now,
      entry.endedAt ?? undefined,
      COLUMNS - 4,
    )

    return line(`<span class="dim">${entry.running ? '◯' : '●'}</span> ${ansi(body)}`)
  })

  return [
    ...transcript,
    line(' '),
    band(open, t, s, mine),
    rule,
    line(`❯ ${esc(typed)}<span class="cur"> </span>`),
    rule,
    `<div class="pad">${status.join('')}</div>`,
    ...(agents.length ? [line(' '), `<div class="pad">${line('⏺ <b>main</b>')}${agents.join('')}</div>`] : []),
  ].join('')
}

const CSS = `
  body { margin: 0; background: #15161c; }
  .win { background: ${BG}; color: ${FG}; border-radius: 12px; box-shadow: 0 10px 40px #000a; overflow: hidden; }
  .bar { height: 34px; background: #2a2b36; display: flex; align-items: center; gap: 8px; padding-left: 14px; }
  .bar i { width: 12px; height: 12px; border-radius: 50%; display: inline-block; }
  .body { padding: 18px 22px; font: 15px/1.45 "MesloLGS NF", "JetBrainsMono Nerd Font", Menlo, monospace; white-space: pre;
          height: calc(${LINES} * 1.45em); display: flex; flex-direction: column; justify-content: flex-end; overflow: hidden; }
  .line { display: flex; justify-content: space-between; min-height: 1.45em; flex: none; }
  .pad { padding-left: 2ch; padding-right: 2ch; flex: none; }
  .rule { color: #4a4d5a; overflow: hidden; flex: none; }
  .panel { display: flex; margin-bottom: 0.2em; flex: none; }
  .cell { overflow: hidden; }
  .dim { color: ${DIM}; }
  .you { color: ${DIM}; }
  .inv { background: ${FG}; color: ${BG}; }
  .cur { background: ${FG}; }
`

function page(inner: string, extraCss = ''): string {
  return `<!doctype html><html><head><meta charset="utf-8"><style>${CSS}${extraCss}</style></head><body>${inner}</body></html>`
}

function window(inner: string): string {
  return `<div class="win"><div class="bar"><i style="background:#ff5f57"></i><i style="background:#febc2e"></i><i style="background:#28c840"></i></div><div class="body">${inner}</div></div>`
}

// --- shooting ---

function chrome(): string {
  const found = CHROME.find(p => existsSync(p))
  if (!found) throw new Error('Google Chrome or Chromium is needed to draw the pictures')

  return found
}

const chromeArgs = (width: number, height: number, scale: number, transparent: boolean) => [
  '--headless=new', '--disable-gpu', '--hide-scrollbars', `--force-device-scale-factor=${scale}`,
  ...(transparent ? ['--default-background-color=00000000'] : []), `--window-size=${width},${height}`,
]

function shoot(html: string, out: string, width: number, height: number, scale = 2, transparent = false): void {
  const dir = mkdtempSync(join(tmpdir(), 'statusline-demo-'))
  const file = join(dir, 'page.html')
  writeFileSync(file, html)
  execFileSync(chrome(), [...chromeArgs(width, height, scale, transparent), `--screenshot=${out}`, `file://${file}`], { stdio: 'ignore' })
  rmSync(dir, { recursive: true, force: true })
  console.log(out)
}

/** The GIF: a frame every 1/FPS s, shot by a few Chromes at once, each with its own profile, joined by ffmpeg. */
async function gif(out: string, width: number, height: number): Promise<void> {
  try {
    execFileSync('ffmpeg', ['-version'], { stdio: 'ignore' })
  } catch {
    throw new Error('ffmpeg is needed to join the frames into the GIF')
  }
  const dir = mkdtempSync(join(tmpdir(), 'statusline-gif-'))
  const frames = Array.from({ length: LOOP * FPS }, (_, i) => page(`<div style="padding:24px">${window(scene(i / FPS))}</div>`))
  const run = promisify(execFile)
  let next = 0
  const worker = async () => {
    for (let i = next++; i < frames.length; i = next++) {
      const name = join(dir, `frame-${String(i).padStart(3, '0')}`)
      writeFileSync(`${name}.html`, frames[i]!)
      await run(chrome(), [...chromeArgs(width, height, SCALE, false), `--user-data-dir=${name}.profile`, `--screenshot=${name}.png`, `file://${name}.html`])
    }
  }
  await Promise.all(Array.from({ length: 6 }, worker))
  execFileSync('ffmpeg', [
    '-y', '-v', 'error', '-framerate', String(FPS), '-i', join(dir, 'frame-%03d.png'),
    '-vf', 'split[a][b];[a]palettegen=stats_mode=full[p];[b][p]paletteuse=dither=none:diff_mode=rectangle',
    '-loop', '0', out,
  ])
  rmSync(dir, { recursive: true, force: true })
  console.log(out)
}

async function main(): Promise<void> {
  const termWidth = Math.ceil(COLUMNS * 9.04 + 44)
  await gif(join(ROOT, 'demo/statusline.gif'), termWidth + 48, Math.ceil(LINES * 21.75 + 36 + 34 + 48))

  shoot(
    page(
      `<div class="social"><h1>claude-code-statusline</h1><p>The Claude Code status line as a mod: what every prompt costs, and why.</p>${window(scene(9.5, 'totals'))}</div>`,
      `.social { width: 1280px; height: 640px; box-sizing: border-box; padding: 44px 56px; background: linear-gradient(135deg, #1b1c24, #262838); color: ${FG}; font-family: -apple-system, "Helvetica Neue", sans-serif; overflow: hidden; }
       .social h1 { margin: 0; font-size: 46px; color: #fff; } .social p { margin: 8px 0 26px; font-size: 22px; color: ${DIM}; }
       .social .body { font-size: 11px; } .social .win { width: max-content; }`,
    ),
    join(ROOT, 'demo/social-preview.png'),
    1280,
    640,
  )

  const pill = (w: number, fill: number, tint: string, colour: string) =>
    `<div style="display:flex;align-items:center;height:64px;width:${w}px;border-radius:32px;background:${tint};padding:0 26px;gap:7px;box-sizing:border-box">${Array.from({ length: 8 }, (_, i) => `<i style="flex:1;height:26px;border-radius:4px;background:${i < fill ? colour : '#ffffff22'}"></i>`).join('')}</div>`
  shoot(
    page(
      `<div style="width:512px;height:512px;border-radius:96px;background:${BG};display:flex;flex-direction:column;justify-content:center;align-items:center;gap:30px">${pill(380, 5, '#3d3218', THEME.warning!)}${pill(380, 2, '#1c2c42', '#61afef')}${pill(380, 6, '#1d3325', THEME.success!)}</div>`,
      'body { background: transparent; }',
    ),
    join(ROOT, '.claude-plugin/icon.png'),
    512,
    512,
    1,
    true,
  )
}

main().catch(err => {
  console.error(err instanceof Error ? err.message : err)
  process.exit(1)
})
