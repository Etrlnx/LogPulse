import { create } from 'zustand'
import { api } from '../lib/api'

// The UI is a live projection of the backend event stream. Every event is
// folded through reduce(); nothing on screen is invented client-side.

const KEEP = 400

function reduce(s, ev) {
  if (ev.type === 'heartbeat') return { heartbeat: ev }

  const events = [ev, ...s.events].slice(0, KEEP)
  const next = { events }
  const ds = ev.dataset

  if (ev.type === 'run_start') {
    next.runs = { ...s.runs, [ds]: { status: 'running', run_id: ev.run_id, started: ev.ts } }
    next.agents = { ...s.agents, [ds]: {} }
  } else if (ev.type === 'run_end' || ev.type === 'run_fail') {
    next.runs = {
      ...s.runs,
      [ds]: { ...(s.runs[ds] || {}), status: ev.type === 'run_end' ? 'done' : 'failed', error: ev.error, ms: ev.ms },
    }
    next.dataVersion = s.dataVersion + 1
  }

  if (ev.node && ds && ['agent_start', 'agent_end', 'agent_fail', 'llm_call', 'progress'].includes(ev.type)) {
    const key = ev.detector ? `${ev.node}:${ev.detector}` : ev.node
    const prev = s.agents[ds]?.[key] || {}
    const status = {
      agent_start: 'running', agent_end: 'done', agent_fail: 'failed',
      llm_call: prev.status || 'running', progress: 'running',
    }[ev.type]
    next.agents = {
      ...s.agents,
      ...(next.agents || {}),
      [ds]: {
        ...((next.agents || s.agents)[ds] || {}),
        [key]: { ...prev, status, summary: ev.summary ?? prev.summary, error: ev.error ?? prev.error,
                 ms: ev.ms ?? prev.ms, ts: ev.ts, done: ev.done, total: ev.total },
      },
    }
  }

  if (ev.type === 'llm_call' && ev.ok) {
    next.llm = {
      calls: s.llm.calls + 1,
      tokensIn: s.llm.tokensIn + (ev.tokens_in || 0),
      tokensOut: s.llm.tokensOut + (ev.tokens_out || 0),
      ms: s.llm.ms + (ev.ms || 0),
    }
  }
  return next
}

export const useStore = create((set, get) => ({
  connected: false,
  events: [],
  heartbeat: null,
  agents: {},
  runs: {},
  llm: { calls: 0, tokensIn: 0, tokensOut: 0, ms: 0 },
  dataVersion: 0,
  datasets: [],
  health: null,

  async loadDatasets() {
    try {
      const [datasets, health] = await Promise.all([api('/datasets'), api('/health')])
      const runs = { ...get().runs }
      for (const d of datasets) if (d.run && !runs[d.id]) runs[d.id] = d.run
      set({ datasets, health, runs })
    } catch {
      set({ datasets: [], health: null })
    }
  },

  connect() {
    if (get()._ws) return
    const proto = window.location.protocol === 'https:' ? 'wss' : 'ws'
    const ws = new WebSocket(`${proto}://${window.location.host}/ws`)
    set({ _ws: ws })
    ws.onopen = () => set({ connected: true })
    ws.onmessage = (m) => {
      const ev = JSON.parse(m.data)
      if (ev.type === '__replay__') {
        let s = { ...get(), events: [] }
        for (const e of ev.events) s = { ...s, ...reduce(s, e) }
        set({ events: s.events, agents: s.agents, runs: s.runs, llm: s.llm, heartbeat: s.heartbeat })
        return
      }
      set((s) => reduce(s, ev))
      if (ev.type === 'run_end' || ev.type === 'run_fail') get().loadDatasets()
    }
    ws.onclose = () => {
      set({ connected: false, _ws: null })
      setTimeout(() => get().connect(), 1500)
    }
  },
}))
