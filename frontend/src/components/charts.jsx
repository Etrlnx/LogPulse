// Hand-built SVG charts on one shared graph-paper style. No chart library:
// every mark is drawn from real API data, draws itself in when it scrolls
// into view, and explains itself on hover.
import { useMemo, useState } from 'react'
import clsx from 'clsx'
import { motion } from 'framer-motion'

const EASE = [0.16, 1, 0.3, 1]
export const INK = {
  ink: '#1a1c1e', ink2: '#45484e', ink3: '#6f737a', signal: '#0e7469', amber: '#c06a00',
  fault: '#b0204e', truth: '#5b3fa0', grid: 'rgb(47 111 84 / 0.16)', rule: 'rgb(26 28 30 / 0.12)',
}
export const SEV_COLOR = { high: INK.fault, medium: INK.amber, low: '#a39d8c' }

export function niceMax(v) {
  if (!v || v <= 0) return 1
  const p = 10 ** Math.floor(Math.log10(v))
  const m = v / p
  return (m <= 1 ? 1 : m <= 2 ? 2 : m <= 5 ? 5 : 10) * p
}
export const compact = (v) => {
  if (v == null) return '—'
  const a = Math.abs(v)
  if (a >= 1e6) return `${(v / 1e6).toFixed(a >= 1e7 ? 0 : 1)}M`
  if (a >= 1e3) return `${(v / 1e3).toFixed(a >= 1e4 ? 0 : 1)}k`
  return Number.isInteger(v) ? String(v) : v.toFixed(v < 10 ? 2 : 1)
}
const dateLabel = (iso, short) => {
  const d = new Date(iso)
  return short
    ? d.toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
    : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: '2-digit' })
}

function Tip({ x, children }) {
  return (
    <div className="card absolute top-0 z-10 px-2.5 py-2 text-[11.5px] leading-snug pointer-events-none whitespace-nowrap"
      style={{ left: `${x * 100}%`, transform: `translateX(${x > 0.75 ? '-100%' : x < 0.25 ? '0' : '-50%'})`, boxShadow: 'var(--shadow-raise)' }}>
      {children}
    </div>
  )
}

export function Legend({ items, className }) {
  return (
    <span className={clsx('flex flex-wrap items-center gap-x-3.5 gap-y-1 text-[11.5px] text-ink-3', className)}>
      {items.map(([label, color, kind = 'box']) => (
        <span key={label} className="inline-flex items-center gap-1.5">
          {kind === 'line'
            ? <span className="w-3.5 h-[2px] rounded-full" style={{ background: color }} />
            : <span className="w-2.5 h-2.5 rounded-[2px]" style={{ background: color }} />}
          {label}
        </span>
      ))}
    </span>
  )
}

// ---------------------------------------------------------------- strip chart

/** The recorder trace: log volume, errors and warnings per window, with the
 *  detected anomalies on a rug above and the labelled windows below. */
export function StripChart({ windows, anomalies = [], log = false, height = 230 }) {
  const [hover, setHover] = useState(null)
  const n = windows.length
  const B = Math.min(560, n)
  const W = 1200
  const L = 54
  const TOP = 22
  const H = height
  const BOT = 30
  const plotH = H - TOP - BOT

  const model = useMemo(() => {
    const buckets = Array.from({ length: B }, (_, b) => {
      const s = Math.floor((b * n) / B)
      const e = Math.max(s + 1, Math.floor(((b + 1) * n) / B))
      let vn = 0, ve = 0, vw = 0, lab = 0
      for (let i = s; i < e; i++) {
        const w = windows[i]
        vn = Math.max(vn, w.n || 0)
        ve = Math.max(ve, w.err || 0)
        vw = Math.max(vw, w.warn || 0)
        lab += w.lab_lines || 0
      }
      return { s, e, n: vn, err: ve, warn: vw, lab }
    })
    const max = niceMax(Math.max(...buckets.map((b) => b.n)))
    return { buckets, max }
  }, [windows, n, B])

  const { buckets, max } = model
  const xb = (b) => L + (b / Math.max(1, B - 1)) * (W - L)
  const xi = (i) => L + (i / Math.max(1, n - 1)) * (W - L)
  const yv = (v) => {
    const f = log ? Math.log1p(v) / Math.log1p(max) : v / max
    return TOP + plotH - f * plotH
  }
  const path = (key) => buckets.map((b, i) => `${i ? 'L' : 'M'}${xb(i).toFixed(1)} ${yv(b[key]).toFixed(1)}`).join('')
  const area = `${path('n')}L${xb(B - 1)} ${TOP + plotH}L${L} ${TOP + plotH}Z`
  const ticks = log ? [max, Math.round(Math.expm1(Math.log1p(max) / 2)), 0] : [max, max / 2, 0]
  const hb = hover != null ? buckets[hover] : null
  const hovAnoms = hb ? anomalies.filter((a) => a.i_start < hb.e && a.i_end >= hb.s) : []

  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-auto select-none"
        onMouseMove={(e) => {
          const r = e.currentTarget.getBoundingClientRect()
          const px = ((e.clientX - r.left) / r.width) * W
          setHover(Math.max(0, Math.min(B - 1, Math.round(((px - L) / (W - L)) * (B - 1)))))
        }}
        onMouseLeave={() => setHover(null)}>
        {ticks.map((v, i) => (
          <g key={i}>
            <line x1={L} x2={W} y1={yv(v)} y2={yv(v)} stroke={INK.grid} />
            <text x={L - 8} y={yv(v) + 4} fontSize="11" textAnchor="end" fill={INK.ink3} fontFamily="var(--font-mono)">{compact(v)}</text>
          </g>
        ))}
        {[0, 0.25, 0.5, 0.75, 1].map((t) => {
          const i = Math.min(n - 1, Math.round(t * (n - 1)))
          return (
            <g key={t}>
              <line x1={xi(i)} x2={xi(i)} y1={TOP} y2={TOP + plotH} stroke={INK.grid} strokeDasharray="2 4" />
              <text x={xi(i)} y={H - 8} fontSize="11" textAnchor={t === 0 ? 'start' : t === 1 ? 'end' : 'middle'} fill={INK.ink3}
                fontFamily="var(--font-mono)">{dateLabel(windows[i].w, n < 3000)}</text>
            </g>
          )
        })}
        <motion.path d={area} fill={INK.ink} fillOpacity="0.07" initial={{ opacity: 0 }} whileInView={{ opacity: 1 }} viewport={{ once: true }} transition={{ duration: 0.8 }} />
        <motion.path d={path('n')} fill="none" stroke={INK.ink} strokeWidth="1.3" strokeLinejoin="round"
          initial={{ pathLength: 0 }} whileInView={{ pathLength: 1 }} viewport={{ once: true }} transition={{ duration: 1.2, ease: EASE }} />
        <motion.path d={path('warn')} fill="none" stroke={INK.amber} strokeWidth="1.1" strokeLinejoin="round"
          initial={{ pathLength: 0 }} whileInView={{ pathLength: 1 }} viewport={{ once: true }} transition={{ duration: 1.2, ease: EASE, delay: 0.15 }} />
        <motion.path d={path('err')} fill="none" stroke={INK.fault} strokeWidth="1.4" strokeLinejoin="round"
          initial={{ pathLength: 0 }} whileInView={{ pathLength: 1 }} viewport={{ once: true }} transition={{ duration: 1.2, ease: EASE, delay: 0.3 }} />

        {/* detections, above the trace */}
        <text x={L - 8} y={13} fontSize="10" textAnchor="end" fill={INK.ink3}>found</text>
        {anomalies.map((a) => (
          <rect key={a.id} x={xi(a.i_start)} y={4} width={Math.max(2, xi(a.i_end + 1) - xi(a.i_start))} height={12}
            fill={SEV_COLOR[a.severity]} opacity={a.severity === 'low' ? 0.5 : 0.85} />
        ))}
        {/* labelled windows, below the trace: ground truth, for scoring only */}
        <text x={L - 8} y={TOP + plotH + 11} fontSize="10" textAnchor="end" fill={INK.truth}>labels</text>
        {buckets.map((b, i) => (b.lab > 0 ? (
          <rect key={i} x={xb(i) - 1} y={TOP + plotH + 3} width={Math.max(2, (W - L) / B)} height={8} fill={INK.truth} opacity="0.75" />
        ) : null))}

        {hb && (
          <g pointerEvents="none">
            <line x1={xb(hover)} x2={xb(hover)} y1={TOP} y2={TOP + plotH} stroke={INK.ink} strokeOpacity="0.45" strokeDasharray="3 3" />
            <rect x={xb(hover) - 3.5} y={yv(hb.n) - 3.5} width="7" height="7" rx="1.5" fill="#fcfaf5" stroke={INK.ink} strokeWidth="1.5" />
            {hb.err > 0 && <rect x={xb(hover) - 3} y={yv(hb.err) - 3} width="6" height="6" rx="1.5" fill="#fcfaf5" stroke={INK.fault} strokeWidth="1.5" />}
          </g>
        )}
      </svg>
      {hb && (
        <Tip x={(xb(hover) - 0) / W}>
          <p className="num font-medium text-ink">{dateLabel(windows[hb.s].w, true)}{hb.e - hb.s > 1 ? ` + ${hb.e - hb.s - 1} more` : ''}</p>
          <p className="num text-ink-2">{compact(hb.n)} lines · <span className="text-fault">{compact(hb.err)} errors</span> · <span className="text-amber-ink">{compact(hb.warn)} warnings</span></p>
          {hovAnoms.length > 0 && (
            <p className="mt-0.5 text-ink-2">{hovAnoms.length} anomal{hovAnoms.length > 1 ? 'ies' : 'y'}: {hovAnoms.slice(0, 3).map((a) => a.id).join(', ')}{hovAnoms.length > 3 ? '…' : ''}</p>
          )}
          {hb.lab > 0 && <p className="text-truth">{compact(hb.lab)} labelled lines</p>}
        </Tip>
      )}
    </div>
  )
}

// ---------------------------------------------------------------- bars

/** Horizontal bars on a graticule. rows: {name, value, color?, sub?, parts?: [{value, color}]} */
export function BarList({ rows, max: fixedMax, format = compact, unit = '', labelWidth = 150 }) {
  const max = fixedMax || niceMax(Math.max(...rows.map((r) => r.value), 0))
  const ticks = [...new Set([0, 0.5, 1].map((t) => max * t))]
  const cols = { gridTemplateColumns: `minmax(90px,${labelWidth}px) 1fr 64px` }
  return (
    <div className="px-5 py-4">
      <div className="grid gap-x-4" style={cols}>
        <span />
        <div className="relative h-5">
          {ticks.map((v) => (
            <span key={v} className="num absolute -translate-x-1/2 text-[10px] text-ink-3" style={{ left: `${(v / max) * 100}%` }}>{format(v)}</span>
          ))}
        </div>
        <span />
      </div>
      <ul className="flex flex-col">
        {rows.map((r, i) => (
          <li key={`${i}-${r.name}`} className="grid gap-x-4 items-center min-h-8 py-0.5" style={cols}>
            <span className="min-w-0">
              <span className="block text-[12.5px] text-ink-2 truncate" title={r.title || r.name}>{r.name}</span>
              {r.sub && <span className="block text-[10.5px] text-ink-3 truncate">{r.sub}</span>}
            </span>
            <span className="relative h-7 border-x border-rule bar-grid">
              <motion.span className="absolute left-0 top-1/2 -translate-y-1/2 h-[12px] origin-left flex"
                style={{ width: `${(r.value / max) * 100}%` }}
                initial={{ scaleX: 0 }} whileInView={{ scaleX: 1 }} viewport={{ once: true }}
                transition={{ duration: 0.7, ease: EASE, delay: i * 0.035 }}>
                {(r.parts || [{ value: r.value, color: r.color || INK.ink }]).map((p, k) => (
                  <span key={k} className="h-full" style={{ width: `${r.value ? (p.value / r.value) * 100 : 0}%`, background: p.color }} />
                ))}
              </motion.span>
            </span>
            <span className="num text-[12px] text-ink text-right">{format(r.value)}{unit}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

/** One bar split into labelled parts, e.g. caught / missed / false alarms. */
export function SplitBar({ parts, height = 26 }) {
  const total = parts.reduce((s, p) => s + p.value, 0) || 1
  return (
    <div>
      <div className="flex w-full overflow-hidden rounded-[4px] border border-rule" style={{ height }}>
        {parts.map((p, i) => (
          <motion.div key={p.label} className="h-full origin-left" title={`${p.label}: ${p.value.toLocaleString()}`}
            style={{ width: `${(p.value / total) * 100}%`, background: p.color }}
            initial={{ scaleX: 0 }} whileInView={{ scaleX: 1 }} viewport={{ once: true }}
            transition={{ duration: 0.7, ease: EASE, delay: i * 0.12 }} />
        ))}
      </div>
      <div className="mt-2.5 grid gap-2" style={{ gridTemplateColumns: `repeat(${parts.length}, minmax(0,1fr))` }}>
        {parts.map((p) => (
          <div key={p.label}>
            <p className="flex items-center gap-1.5 text-[11.5px] text-ink-3"><span className="w-2.5 h-2.5 rounded-[2px]" style={{ background: p.color }} />{p.label}</p>
            <p className="num text-[18px] font-medium leading-tight">{p.value.toLocaleString()}</p>
          </div>
        ))}
      </div>
    </div>
  )
}

/** A meter: hairline track on the graticule, value as a filled bar. */
export function Meter({ label, value, color = INK.ink, note }) {
  const pct = value == null ? 0 : Math.max(0, Math.min(1, value)) * 100
  return (
    <div>
      <div className="flex items-baseline justify-between gap-3">
        <span className="text-[12px] text-ink-2">{label}</span>
        <span className="num text-[15px] font-medium" style={{ color }}>{value == null ? '—' : `${Math.round(value * 100)}%`}</span>
      </div>
      <div className="relative mt-1.5 h-[8px] bar-grid border-y border-rule">
        <motion.div className="absolute inset-y-0 left-0 origin-left" style={{ width: `${pct}%`, background: color }}
          initial={{ scaleX: 0 }} whileInView={{ scaleX: 1 }} viewport={{ once: true }} transition={{ duration: 0.8, ease: EASE }} />
      </div>
      {note && <p className="mt-1 text-[11px] text-ink-3">{note}</p>}
    </div>
  )
}

// ---------------------------------------------------------------- histogram

export function Histogram({ values, bins = 12, format = compact, color = INK.amber, xLabel, height = 170 }) {
  const [hover, setHover] = useState(null)
  const model = useMemo(() => {
    if (!values.length) return null
    const lo = Math.min(...values)
    const hi = Math.max(...values)
    const span = hi - lo || 1
    const k = Math.min(bins, new Set(values).size)
    const counts = Array(k).fill(0)
    values.forEach((v) => { counts[Math.min(k - 1, Math.floor(((v - lo) / span) * k))]++ })
    return { lo, hi, k, counts, w: span / k, max: niceMax(Math.max(...counts)) }
  }, [values, bins])
  if (!model) return null
  const W = 600, L = 36, BOT = 26, H = height, plotH = H - BOT - 8
  const bw = (W - L) / model.k
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-auto" onMouseLeave={() => setHover(null)}>
        {[1, 0.5, 0].map((t) => (
          <g key={t}>
            <line x1={L} x2={W} y1={8 + plotH * (1 - t)} y2={8 + plotH * (1 - t)} stroke={INK.grid} />
            <text x={L - 6} y={12 + plotH * (1 - t)} fontSize="10.5" textAnchor="end" fill={INK.ink3} fontFamily="var(--font-mono)">{compact(model.max * t)}</text>
          </g>
        ))}
        {model.counts.map((c, i) => {
          const h = (c / model.max) * plotH
          return (
            <g key={i} onMouseEnter={() => setHover(i)}>
              <rect x={L + i * bw} y={8} width={bw} height={plotH} fill="transparent" />
              <motion.rect x={L + i * bw + 2} width={bw - 4} y={8 + plotH - h} height={h} fill={color} opacity={hover == null || hover === i ? 0.9 : 0.45}
                style={{ transformOrigin: `0px ${8 + plotH}px`, transformBox: 'view-box' }}
                initial={{ scaleY: 0 }} whileInView={{ scaleY: 1 }} viewport={{ once: true }} transition={{ duration: 0.6, ease: EASE, delay: i * 0.03 }} />
            </g>
          )
        })}
        {[0, model.k].map((i) => (
          <text key={i} x={L + i * bw} y={H - 8} fontSize="10.5" textAnchor={i ? 'end' : 'start'} fill={INK.ink3} fontFamily="var(--font-mono)">
            {format(model.lo + i * model.w)}
          </text>
        ))}
        {xLabel && <text x={(W + L) / 2} y={H - 8} fontSize="10.5" textAnchor="middle" fill={INK.ink3}>{xLabel}</text>}
      </svg>
      {hover != null && (
        <Tip x={(L + (hover + 0.5) * bw) / W}>
          <span className="num">{model.counts[hover]}</span> between <span className="num">{format(model.lo + hover * model.w)}</span> and <span className="num">{format(model.lo + (hover + 1) * model.w)}</span>
        </Tip>
      )}
    </div>
  )
}

// ---------------------------------------------------------------- heatmap

export function Heatmap({ data }) {
  const [hover, setHover] = useState(null)
  if (!data?.rows) return null
  const R = data.rows.length, C = data.cols
  const L = 120, cw = (1200 - L) / C, rh = 22, H = R * rh + 26
  const anom = new Map(data.anomalies.map((a) => [`${a.col},${a.row}`, a]))
  const t0 = new Date(data.start).getTime(), t1 = new Date(data.end).getTime()
  const colTime = (c) => new Date(t0 + ((c + 0.5) / C) * (t1 - t0)).toISOString()
  return (
    <div className="relative">
      <svg viewBox={`0 0 1200 ${H}`} className="w-full h-auto" onMouseLeave={() => setHover(null)}>
        {data.rows.map((name, r) => (
          <g key={name}>
            <text x={L - 8} y={r * rh + rh / 2 + 4} fontSize="11" textAnchor="end" fill={INK.ink2} fontFamily="var(--font-mono)">
              {name.length > 16 ? `${name.slice(0, 15)}…` : name}
            </text>
            {data.volume[r].map((v, c) => {
              const e = data.errors[r][c]
              const a = anom.get(`${c},${r}`)
              return (
                <rect key={c} x={L + c * cw + 0.5} y={r * rh + 1} width={cw - 1} height={rh - 2} rx="1.5"
                  fill={e > 0.3 ? INK.fault : INK.signal} fillOpacity={v === 0 ? 0.03 : 0.08 + v * (e > 0.3 ? 0.75 : 0.7)}
                  stroke={a ? SEV_COLOR[a.severity] : 'none'} strokeWidth={a ? 1.6 : 0}
                  onMouseEnter={() => setHover({ r, c, v, e, a })} />
              )
            })}
          </g>
        ))}
        {[0, 0.5, 1].map((t) => (
          <text key={t} x={L + t * (1200 - L)} y={H - 6} fontSize="10.5" textAnchor={t === 0 ? 'start' : t === 1 ? 'end' : 'middle'} fill={INK.ink3} fontFamily="var(--font-mono)">
            {dateLabel(colTime(Math.min(C - 1, Math.round(t * (C - 1)))))}
          </text>
        ))}
      </svg>
      {hover && (
        <Tip x={(L + (hover.c + 0.5) * cw) / 1200}>
          <p className="font-medium">{data.rows[hover.r]}</p>
          <p className="num text-ink-2">{dateLabel(colTime(hover.c))} · volume {Math.round(hover.v * 100)}% of peak · {Math.round(hover.e * 100)}% errors</p>
          {hover.a && <p style={{ color: SEV_COLOR[hover.a.severity] }}>{hover.a.id}: {hover.a.title} ({hover.a.severity})</p>}
        </Tip>
      )}
    </div>
  )
}

// ---------------------------------------------------------------- scatter

/** Anomalies over time: x = when, y = how extreme (z, log scale), colour =
 *  severity, violet ring = it overlapped a labelled problem. */
export function AnomalyScatter({ anomalies, windows, height = 250 }) {
  const [hover, setHover] = useState(null)
  const n = windows.length
  const W = 1200, L = 54, TOP = 10, BOT = 28, H = height, plotH = H - TOP - BOT
  const zs = anomalies.map((a) => Math.max(1, a.z || 1))
  const zmax = niceMax(Math.max(...zs, 10))
  const x = (i) => L + (i / Math.max(1, n - 1)) * (W - L)
  const y = (z) => TOP + plotH - (Math.log10(Math.max(1, z)) / Math.log10(zmax)) * plotH
  const zt = [1, 3, 10, 30, 100, 300, 1000].filter((v) => v <= zmax)
  const h = hover != null ? anomalies[hover] : null
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-auto" onMouseLeave={() => setHover(null)}>
        {zt.map((v) => (
          <g key={v}>
            <line x1={L} x2={W} y1={y(v)} y2={y(v)} stroke={INK.grid} />
            <text x={L - 8} y={y(v) + 4} fontSize="11" textAnchor="end" fill={INK.ink3} fontFamily="var(--font-mono)">z {v}</text>
          </g>
        ))}
        {[0, 0.5, 1].map((t) => {
          const i = Math.round(t * (n - 1))
          return <text key={t} x={x(i)} y={H - 8} fontSize="11" textAnchor={t === 0 ? 'start' : t === 1 ? 'end' : 'middle'} fill={INK.ink3} fontFamily="var(--font-mono)">{dateLabel(windows[i].w, n < 3000)}</text>
        })}
        {anomalies.map((a, i) => (
          <motion.g key={a.id} initial={{ opacity: 0 }} whileInView={{ opacity: 1 }} viewport={{ once: true }}
            transition={{ duration: 0.4, delay: Math.min(1.2, i * 0.002) }} onMouseEnter={() => setHover(i)}>
            {a.truth?.overlaps_label && <circle cx={x(a.i_start)} cy={y(a.z)} r="6.5" fill="none" stroke={INK.truth} strokeWidth="1.3" opacity="0.8" />}
            <circle cx={x(a.i_start)} cy={y(a.z)} r={hover === i ? 5 : 3.4} fill={SEV_COLOR[a.severity]} fillOpacity="0.85" />
          </motion.g>
        ))}
      </svg>
      {h && (
        <Tip x={x(h.i_start) / W}>
          <p className="font-medium">{h.id} · {h.title}</p>
          <p className="num text-ink-2">{dateLabel(h.start, true)} · z {h.z} · score {h.score}</p>
          <p style={{ color: SEV_COLOR[h.severity] }}>{h.severity} severity{h.corroborated_by?.length ? ` · confirmed by ${h.corroborated_by.length} more` : ''}</p>
          {h.truth?.overlaps_label && <p className="text-truth">overlaps a labelled problem</p>}
        </Tip>
      )}
    </div>
  )
}

// ---------------------------------------------------------------- sparkline

export function Sparkline({ values, marks = [], color = INK.signal, height = 54 }) {
  const W = 300, H = height
  const pts = values.map((v, i) => [i, v]).filter(([, v]) => v != null)
  if (pts.length < 2) return <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-auto" />
  const max = Math.max(...pts.map(([, v]) => v)) || 1
  const min = Math.min(...pts.map(([, v]) => v))
  const x = (i) => (i / (values.length - 1)) * W
  const y = (v) => H - 4 - ((v - min) / (max - min || 1)) * (H - 8)
  const d = pts.map(([i, v], k) => `${k ? 'L' : 'M'}${x(i).toFixed(1)} ${y(v).toFixed(1)}`).join('')
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-auto">
      {marks.map((m, k) => <rect key={k} x={x(m.i0)} y={0} width={Math.max(2, x(m.i1 + 1) - x(m.i0))} height={H} fill={SEV_COLOR[m.severity]} opacity="0.16" />)}
      <motion.path d={d} fill="none" stroke={color} strokeWidth="1.4" strokeLinejoin="round"
        initial={{ pathLength: 0 }} whileInView={{ pathLength: 1 }} viewport={{ once: true }} transition={{ duration: 1, ease: EASE }} />
    </svg>
  )
}
