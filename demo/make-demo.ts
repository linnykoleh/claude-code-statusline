// Draws the README picture, the social preview and the plugin's icon from made-up data, through the mod's own
// functions, so nothing of yours ends up in them. Needs Google Chrome (or Chromium) and a Nerd Font, MesloLGS NF.
//
//   npx tsx demo/make-demo.ts
//
// writes demo/statusline.png, demo/social-preview.png and .claude-plugin/icon.png.

import { execFileSync } from 'node:child_process'
import { existsSync, mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

import { agentRowBody } from '../hooks/agent-row'
import { columnWidth, totalsColumns } from '../hooks/panel'
import type { Column } from '../hooks/panel'
import { buildRows } from '../hooks/rows'
import type { Row, Seg, Snapshot } from '../hooks/rows'

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const COLUMNS = 150
const NOW = new Date(2026, 5, 18, 14, 20).getTime() // a Thursday afternoon
const H = 3600_000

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

const SNAP: Snapshot = {
  now: NOW, frame: 0, model: 'Opus 5.5', effort: 'xhigh', fast: false, thinking: true, light: false, turnEffort: '',
  project: 'payments-api', branch: 'PAY-512-refund-retries', dirty: true, issueUrl: '', title: 'Refund retries',
  elapsedMs: 2 * H + 14 * 60_000, cost: 12.4, context: 61,
  limits: [{ label: '5h', percent: 28, resetsAt: NOW + 2.75 * H }, { label: 'Week', percent: 38, resetsAt: NOW + 76 * H }],
  activity: 'working', turn: { n: 12, start: NOW - 74_000, busy: true, end: null, took: null }, promptCost: 0.42, speed: 42,
  cache: { warm: true, expiresAt: NOW + 59 * 60_000 },
  running: [{ name: 'Edit', target: 'refund.py', start: NOW - 3000 }, { name: 'Bash', target: '', start: NOW - 1000 }],
  counts: { Read: 6, Bash: 5, Edit: 2, Grep: 2 }, errors: { Bash: 1 },
  happened: { failed: { name: 'Bash', target: '' }, denied: {}, api: null, hooks: [], mcp: [], skill: '', effort: '' },
  agents: { running: 3, runningTypes: [['Explore', 2], ['Plan', 1]], done: 2, cost: 3.43 }, skills: ['superpowers:brainstorming', 'writing-plans'],
  todos: [
    { content: 'Read the retry loop', status: 'completed', active: '' },
    { content: 'Add the retry limit', status: 'in_progress', active: '' },
    { content: 'Test three failures in a row', status: 'pending', active: '' },
  ],
  added: 97, removed: 37, files: 2, commitsToday: 3, pr: { number: 128, url: '', state: 'approved', kind: 'pr' },
  totals: {
    generated: NOW, today: { tokens: 21e6, cost: 36 }, avgDayCost: 24, last30: { tokens: 532e6, cost: 745 },
    last6m: { tokens: 3e9, cost: 4200 }, week: { tokens: 61e6, cost: 85 },
    burn: { perHour: 11, projected: 56, ends: NOW + 2.75 * H }, projects: {},
  },
}

const AGENTS = [
  { type: 'Explore', label: 'Reading refund.py for the retry loop', tokens: 62_000, window: 200_000, cost: 0.42, ran: 72_000,
    samples: [40_000, 44_000, 49_000, 55_000, 58_000, 57_000, 59_000, 61_000, 62_000] },
  { type: 'Explore', label: 'Grepping the refund handlers', tokens: 48_000, window: 200_000, cost: 0.31, ran: 58_000,
    samples: [30_000, 31_000, 33_000, 34_000, 38_000, 40_000, 44_000, 46_000, 48_000] },
  { type: 'Plan', label: 'Weighing a cap of three retries', tokens: 114_000, window: 200_000, cost: 0.66, ran: 125_000,
    samples: [90_000, 95_000, 101_000, 104_000, 105_000, 108_000, 111_000, 113_000, 114_000] },
]

const esc = (text: string) => text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
const colour = (c: unknown) => (typeof c === 'string' ? (THEME[c] ?? c) : undefined)

function seg(s: Seg): string {
  const style = [`color:${colour(s.color) ?? (s.dim ? DIM : FG)}`]
  if (s.bg) style.push(`background:${s.bg}`)
  if (s.bold) style.push('font-weight:700')

  return `<span style="${style.join(';')}">${esc(s.text)}</span>`
}

function row(r: Row): string {
  const join = (parts: Seg[][], sep: Seg) => parts.flatMap((p, i) => (i ? [sep, ...p] : p)).map(seg).join('')
  const left = join(r.left, r.sep ?? { text: ' │ ', dim: true })
  const right = r.right?.length ? join(r.right, { text: '  ' }) : ''

  return `<div class="line"><span>${left}</span><span>${right}</span></div>`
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

function terminal(): string {
  const bodyColumns = COLUMNS - 5
  const width = columnWidth(bodyColumns)
  const band = [
    `<div class="line"><span></span><span>Project ▾  <span class="inv">Totals ▴</span>  Agents ▾ <span class="dim">[-]</span></span></div>`,
    panel(totalsColumns(SNAP.totals, { cost: SNAP.cost, tokens: [12_000, 210_000, 300_000, 1_400_000] }), width),
  ]
  const rule = `<div class="rule">${'─'.repeat(COLUMNS)}</div>`
  const status = buildRows(SNAP, COLUMNS - 4, 5).map(row)
  const agents = AGENTS.map((a, i) =>
    agentRowBody(
      {
        id: `a${i}`, type: a.type, label: a.label, status: 'running', startTime: NOW - a.ran, columns: COLUMNS - 4,
        tokenCount: a.tokens, contextWindowSize: a.window, cost: { usd: a.cost }, tokenSamples: a.samples,
      } as never,
      NOW + i * 1000, // a different quarter of the turning mark each
      undefined,
      COLUMNS - 4,
    ),
  )

  return [
    ...band,
    rule,
    `<div class="line"><span>❯ </span></div>`,
    rule,
    `<div class="pad">${status.join('')}</div>`,
    `<div class="line"> </div>`,
    `<div class="pad"><div class="line"><span>⏺ <b>main</b></span></div>${agents.map(a => `<div class="line"><span><span class="dim">◯</span> ${ansi(a)}</span></div>`).join('')}</div>`,
  ].join('')
}

const CSS = `
  body { margin: 0; background: #15161c; }
  .win { background: ${BG}; color: ${FG}; border-radius: 12px; box-shadow: 0 10px 40px #000a; overflow: hidden; }
  .bar { height: 34px; background: #2a2b36; display: flex; align-items: center; gap: 8px; padding-left: 14px; }
  .bar i { width: 12px; height: 12px; border-radius: 50%; display: inline-block; }
  .body { padding: 18px 22px; font: 15px/1.45 "MesloLGS NF", "JetBrainsMono Nerd Font", Menlo, monospace; white-space: pre; }
  .line { display: flex; justify-content: space-between; min-height: 1.45em; }
  .pad { padding-left: 2ch; padding-right: 2ch; }
  .rule { color: #4a4d5a; overflow: hidden; }
  .panel { display: flex; margin-bottom: 0.2em; }
  .cell { overflow: hidden; }
  .dim { color: ${DIM}; }
  .inv { background: ${FG}; color: ${BG}; }
`

function page(inner: string, extraCss = ''): string {
  return `<!doctype html><html><head><meta charset="utf-8"><style>${CSS}${extraCss}</style></head><body>${inner}</body></html>`
}

function window(inner: string): string {
  return `<div class="win"><div class="bar"><i style="background:#ff5f57"></i><i style="background:#febc2e"></i><i style="background:#28c840"></i></div><div class="body">${inner}</div></div>`
}

function shoot(html: string, out: string, width: number, height: number, scale = 2, transparent = false): void {
  const chrome = CHROME.find(p => existsSync(p))
  if (!chrome) throw new Error('Google Chrome or Chromium is needed to draw the pictures')
  const dir = mkdtempSync(join(tmpdir(), 'statusline-demo-'))
  const file = join(dir, 'page.html')
  writeFileSync(file, html)
  execFileSync(chrome, [
    '--headless=new', '--disable-gpu', '--hide-scrollbars', `--force-device-scale-factor=${scale}`,
    ...(transparent ? ['--default-background-color=00000000'] : []),
    `--window-size=${width},${height}`, `--screenshot=${out}`, `file://${file}`,
  ], { stdio: 'ignore' })
  console.log(out)
}

const lines = 17 // band 4, prompt 3, status 5, a blank, the agent list 4
const termWidth = Math.ceil(COLUMNS * 9.04 + 44)
shoot(page(`<div style="padding:24px">${window(terminal())}</div>`), join(ROOT, 'demo/statusline.png'), termWidth + 48, Math.ceil(lines * 21.75 + 36 + 34 + 48 + 4))

shoot(
  page(
    `<div class="social"><h1>claude-code-statusline</h1><p>The Claude Code status line as a mod: what every prompt costs, and why.</p>${window(terminal())}</div>`,
    `.social { width: 1280px; height: 640px; box-sizing: border-box; padding: 44px 56px; background: linear-gradient(135deg, #1b1c24, #262838); color: ${FG}; font-family: -apple-system, "Helvetica Neue", sans-serif; overflow: hidden; }
     .social h1 { margin: 0; font-size: 46px; color: #fff; } .social p { margin: 8px 0 26px; font-size: 22px; color: ${DIM}; }
     .social .body { font-size: 11px; }`,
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
