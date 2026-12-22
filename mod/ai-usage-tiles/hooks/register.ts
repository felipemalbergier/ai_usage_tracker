import type { EngineInterface, Register, SessionRateLimit } from 'claude-code'

// Saves the plan's 5h and weekly usage to ~/.claude/ai-usage-tiles-limits.json after each
// turn, for the AI Usage Tiles collector. Only these numbers are written: no prompts, paths or keys.
// File format (shared with the collector): {"windows": {"five_hour": {"used_percentage",
// "resets_at" (epoch s), "saved_at" (epoch s)}, "seven_day": {...}}, "writers": [...]}

const FILE = 'ai-usage-tiles-limits.json'
const WINDOWS = ['five_hour', 'seven_day']
const MAX_WRITERS = 20
const REWRITE_SECONDS = 120 // rewrite unchanged numbers at most this often, so saved_at stays honest

type Saved = {
  windows?: Record<string, { used_percentage: number; resets_at: number | null; saved_at: number }>
  writers?: { at: number; via: string; version?: string; entrypoint?: string | null }[]
  [key: string]: unknown
}

let lastKey = ''
let lastAt = 0

async function limitsPath($: EngineInterface): Promise<string | null> {
  const configDir = await $.env.get('CLAUDE_CONFIG_DIR')
  if (configDir) return `${configDir.replace(/[\\/]+$/, '')}/${FILE}`
  const home = (await $.env.get('HOME')) ?? (await $.env.get('USERPROFILE'))
  return home ? `${home.replace(/[\\/]+$/, '')}/.claude/${FILE}` : null
}

async function save($: EngineInterface, limits: SessionRateLimit[]): Promise<void> {
  const now = Math.round((await $.clock.now()) / 1000)
  const fresh = limits.filter(l => WINDOWS.includes(l.kind) && typeof l.percentUsed === 'number')
  if (!fresh.length) return
  const key = JSON.stringify(fresh.map(l => [l.kind, l.percentUsed, l.resetsAt]))
  if (key === lastKey && now - lastAt < REWRITE_SECONDS) return
  const path = await limitsPath($)
  if (!path) return
  let saved: Saved = {}
  try {
    const old = JSON.parse(await $.fs.read(path))
    if (old && typeof old === 'object') saved = old
  } catch {}
  const windows = { ...(saved.windows ?? {}) }
  for (const l of fresh) {
    const resets = l.resetsAt ? Math.round(Date.parse(l.resetsAt) / 1000) : NaN
    windows[l.kind] = { used_percentage: l.percentUsed, resets_at: Number.isFinite(resets) ? resets : null, saved_at: now }
  }
  const entrypoint = await $.env.get('CLAUDE_CODE_ENTRYPOINT')
  let version: string | undefined
  try { version = (await $.session.version()).version } catch {}
  const writers = [...(saved.writers ?? []), { at: now, via: 'mod', version, entrypoint }].slice(-MAX_WRITERS)
  await $.fs.write(path, JSON.stringify({ ...saved, windows, writers }, null, 1))
  lastKey = key
  lastAt = now
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const result = await next(e)
    try { await save($, (await $.session.usage()).rateLimits) } catch {}
    return result
  })

  on('session.measure', async ($, e, next) => {
    const result = await next(e)
    try { await save($, e.rateLimits) } catch {}
    return result
  })
}
