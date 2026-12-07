import { useMemo, useState } from 'react'
import clsx from 'clsx'
import { motion } from 'framer-motion'
import { CircleAlert } from 'lucide-react'
import { Card, CardHead, Empty, Tag } from '../components/ui'
import {
  AnomalyScatter, BarList, Heatmap, Histogram, INK, Legend, Meter, SEV_COLOR, Sparkline, SplitBar, StripChart, compact,
} from '../components/charts'
import { fmtInt, useData } from '../lib/hooks'
import { useStore } from '../store/useStore'

const EASE = [0.16, 1, 0.3, 1]
const pretty = (s) => s.replace(/_/g, ' ')
const human = (s) => (s < 90 ? `${Math.round(s)} s` : s < 5400 ? `${Math.round(s / 60)} min` : s < 172800 ? `${(s / 3600).toFixed(s < 36000 ? 1 : 0)} h` : `${(s / 86400).toFixed(1)} d`)

function Fig({ children, className, delay = 0 }) {
  return (
    <motion.div className={className} initial={{ opacity: 0, y: 18 }} whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, margin: '-8% 0px' }} transition={{ duration: 0.6, ease: EASE, delay }}>
      {children}
    </motion.div>
  )
}

// ---------------------------------------------------------------- readings strip

function Readings({ items }) {
  return (
    <dl className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-6 border-y border-rule">
      {items.map(([k, v, tone, note], i) => (
        <motion.div key={k} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.5, ease: EASE, delay: i * 0.05 }}
          className="py-4 pr-4 border-b xl:border-b-0 border-rule xl:[&:not(:last-child)]:border-r xl:pl-4 xl:first:pl-0">
          <dt className="text-[12px] text-ink-3">{k}</dt>
          <dd className="num text-[26px] font-semibold leading-tight mt-0.5" style={tone ? { color: tone } : undefined}>{v}</dd>
          {note && <p className="text-[11px] text-ink-3">{note}</p>}
        </motion.div>
      ))}
    </dl>
  )
}

// ---------------------------------------------------------------- figures

function Scoreboard({ e }) {
  const h = e?.headline
  if (!h) return <Empty title="Not scored yet" />
  const missed = Math.max(0, h.of - h.caught)
  return (
    <div className="px-5 py-5 flex flex-col gap-5">
      <SplitBar parts={[
        { label: `Caught`, value: h.caught, color: INK.signal },
        { label: 'Missed', value: missed, color: INK.truth },
        { label: 'False alarms', value: h.false_alarms, color: INK.amber },
      ]} />
      <div className="grid grid-cols-3 gap-4">
        <Meter label="Recall" value={h.recall} color={INK.signal} note="share of real problems caught" />
        <Meter label="Precision" value={h.precision} note="share of alarms that were real" />
        <Meter label="F1" value={h.f1} color={INK.ink2} note="balance of the two" />
      </div>
      <p className="flex gap-2 text-[11.5px] leading-snug text-truth">
        <CircleAlert size={14} className="flex-none mt-px" />
        Scored per {h.unit}. Labels are joined only after detection; no detector or model sees them.
        {e.incidents && h.unit === 'alert episode' && ` ${e.incidents.false_alarms_per_day} false alarms per day on the timeline.`}
      </p>
    </div>
  )
}

function DetectorPerformance({ e }) {
  const rows = []
  for (const [k, d] of Object.entries(e?.window_level?.detectors || {})) {
    if (!d.flagged) continue
    rows.push({ name: pretty(k), value: d.flagged, sub: `precision ${d.precision == null ? '—' : Math.round(d.precision * 100) + '%'} · recall ${Math.round((d.recall || 0) * 100)}%`, color: INK.ink })
  }
  for (const [k, d] of Object.entries(e?.sessions?.detectors || {})) {
    if (!d.flagged) continue
    rows.push({ name: `${pretty(k)} · per ${e.sessions.unit}`, value: d.flagged, sub: `precision ${d.precision == null ? '—' : Math.round(d.precision * 100) + '%'} · recall ${Math.round((d.recall || 0) * 100)}%`, color: INK.signal })
  }
  if (!rows.length) return <Empty title="No detector fired" />
  rows.sort((a, b) => b.value - a.value)
  return <BarList rows={rows} labelWidth={190} />
}

function ByDetector({ anomalies }) {
  const rows = useMemo(() => {
    const agg = {}
    for (const a of anomalies) {
      const r = (agg[a.detector] ||= { high: 0, medium: 0, low: 0 })
      r[a.severity]++
    }
    return Object.entries(agg).map(([k, r]) => ({
      name: pretty(k), value: r.high + r.medium + r.low,
      sub: `${r.high} high · ${r.medium} medium · ${r.low} low`,
      parts: ['high', 'medium', 'low'].map((s) => ({ value: r[s], color: SEV_COLOR[s] })),
    })).sort((a, b) => b.value - a.value)
  }, [anomalies])
  if (!rows.length) return <Empty title="No anomalies" />
  return <BarList rows={rows} labelWidth={150} />
}

function LeadTimes({ anomalies }) {
  const leads = useMemo(() => anomalies.flatMap((a) => (a.precedes || []).map((p) => p.lead_s)).filter((v) => v > 0), [anomalies])
  if (!leads.length) return <Empty title="No early signals">No anomaly ended shortly before a high-severity one.</Empty>
  const sorted = [...leads].sort((a, b) => a - b)
  const median = sorted[Math.floor(sorted.length / 2)]
  return (
    <div className="px-5 py-4">
      <div className="flex flex-wrap gap-x-8 gap-y-2 mb-2">
        <div><p className="text-[11.5px] text-ink-3">Signal → failure pairs</p><p className="num text-[20px] font-medium">{fmtInt(leads.length)}</p></div>
        <div><p className="text-[11.5px] text-ink-3">Median lead</p><p className="num text-[20px] font-medium text-amber-ink">{human(median)}</p></div>
        <div><p className="text-[11.5px] text-ink-3">Longest</p><p className="num text-[20px] font-medium">{human(sorted.at(-1))}</p></div>
      </div>
      <Histogram values={leads} bins={12} format={human} />
    </div>
  )
}

const ARGS = {
  busier_not_sicker: ['Busier, not sicker', 'more lines, same error share'],
  routine_messages: ['Routine messages', 'never errors, no failure signal'],
  routine_schedule: ['Looks scheduled', 'same hour on several days'],
  lone_weak: ['Weak and alone', 'low z, one detector'],
}

function SkepticVerdicts({ e, anomalies }) {
  const sk = e?.skeptic
  const counts = useMemo(() => {
    const c = { upheld: 0, dismissed: 0 }
    const args = {}
    for (const a of anomalies) {
      const v = a.skeptic?.verdict
      if (!v) continue
      c[v]++
      for (const k of a.skeptic.arguments || []) args[k] = (args[k] || 0) + 1
    }
    return { ...c, args }
  }, [anomalies])
  if (!counts.upheld && !counts.dismissed) return <Empty title="Not reviewed yet">Run the agents to let the Skeptic challenge each anomaly.</Empty>
  const rows = Object.entries(ARGS).map(([k, [name, sub]]) => ({ name, sub, value: counts.args[k] || 0, color: INK.amber }))
  return (
    <div className="px-5 py-5 flex flex-col gap-5">
      <SplitBar parts={[
        { label: 'Upheld', value: counts.upheld, color: INK.ink },
        { label: 'Dismissed as benign', value: counts.dismissed, color: INK.amber },
      ]} />
      <BarList rows={rows} labelWidth={170} />
      {sk && sk.real_share_dismissed != null && (
        <div className="grid grid-cols-2 gap-4">
          <Meter label="Upheld that were real" value={sk.real_share_upheld} color={INK.signal} note="touched a labelled problem" />
          <Meter label="Dismissed that were real" value={sk.real_share_dismissed} color={INK.amber} note="lower is a better Skeptic" />
        </div>
      )}
      {sk?.incidents_after && sk?.incidents_before && (
        <p className="flex gap-2 text-[11.5px] leading-snug text-truth">
          <CircleAlert size={14} className="flex-none mt-px" />
          On the timeline: precision {Math.round(sk.incidents_before.precision * 100)}% before the Skeptic,
          {' '}{Math.round(sk.incidents_after.precision * 100)}% after; episodes caught {sk.incidents_before.caught} → {sk.incidents_after.caught}.
          Dismissed anomalies stay visible, they just do not become incidents.
        </p>
      )}
    </div>
  )
}

function Incidents({ ds }) {
  const { data } = useData(`/datasets/${ds}/incidents?limit=6`)
  const items = data?.items || []
  if (!items.length) return <Empty title="No incidents yet">Run the agents; the Correlator groups upheld anomalies into incidents.</Empty>
  return (
    <ol className="divide-y divide-rule">
      {items.map((inc) => {
        const span = Math.max(1, ...inc.chain.map((c) => c.offset_s))
        return (
          <li key={inc.id} className="px-5 py-3.5 grid gap-x-5 gap-y-2 md:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)] items-center">
            <div className="min-w-0">
              <p className="flex items-center gap-2 text-[13px]">
                <span className="num text-[11px] text-ink-3">{inc.id}</span>
                <span className="w-2 h-2 rounded-full flex-none" style={{ background: SEV_COLOR[inc.severity] }} />
                <span className="font-medium truncate">{inc.title}</span>
              </p>
              <p className="mt-0.5 text-[11.5px] text-ink-3 truncate">
                Root: <span className="text-ink-2">{inc.root.component || '—'}</span> · {inc.root.title}
                {inc.lead_s ? <> · <span className="text-amber-ink">warned {human(inc.lead_s)} ahead</span></> : null}
              </p>
            </div>
            <div className="relative h-7" title={inc.links.join(' · ')}>
              <div className="absolute inset-x-0 top-1/2 h-px bg-rule" />
              {inc.chain.map((c, i) => (
                <motion.span key={c.id} title={`${c.id} · ${c.title} · +${human(c.offset_s)}`}
                  className="absolute top-1/2 -translate-y-1/2 w-2.5 h-2.5 rounded-full border border-sheet"
                  style={{ left: `calc(${(c.offset_s / span) * 100}% - 5px)`, background: SEV_COLOR[c.severity] }}
                  initial={{ scale: 0 }} whileInView={{ scale: 1 }} viewport={{ once: true }}
                  transition={{ duration: 0.35, ease: EASE, delay: i * 0.04 }} />
              ))}
              <span className="absolute right-0 -bottom-1.5 text-[10px] text-ink-3 num">{inc.anomalies.length} · {human(span)}</span>
            </div>
          </li>
        )
      })}
    </ol>
  )
}

function TopTemplates({ templates }) {
  const rows = useMemo(() => [...templates].sort((a, b) => b.count - a.count).slice(0, 12).map((t) => {
    const other = Math.max(0, t.count - t.n_error - t.n_warn)
    const meaning = t.annotation?.meaning
    return {
      name: meaning || t.template, title: t.template, value: t.count,
      sub: `T${t.id}${t.annotation?.severity ? ` · model: ${t.annotation.severity}` : ''}${t.annotation?.subsystem ? ` · ${t.annotation.subsystem}` : ''}`,
      parts: [{ value: t.n_error, color: INK.fault }, { value: t.n_warn, color: INK.amber }, { value: other, color: INK.ink }],
    }
  }), [templates])
  return <BarList rows={rows} labelWidth={260} />
}

function MinedMetrics({ ds, windows, anomalies }) {
  const { data: metrics } = useData(`/datasets/${ds}/metrics`)
  const keys = useMemo(() => Object.keys(windows[0] || {}).filter((k) => /^M\d+_mean$/.test(k)).map((k) => k.split('_')[0]), [windows])
  if (!keys.length) return null
  const byId = Object.fromEntries((metrics || []).map((m) => [m.id, m]))
  return (
    <Card>
      <CardHead fig="Fig. 11" title="Metrics mined from log text"
        note="Numbers hidden inside log messages, turned into time series by the Cartographer. Shaded spans are metric anomalies." />
      <div className="grid grid-cols-1 md:grid-cols-2 gap-x-8 gap-y-5 px-5 py-5">
        {keys.map((id) => {
          const m = byId[id]
          const vals = windows.map((w) => w[`${id}_mean`])
          const marks = anomalies.filter((a) => a.metric === id).map((a) => ({ i0: a.i_start, i1: a.i_end, severity: a.severity }))
          return (
            <div key={id}>
              <div className="flex items-baseline justify-between gap-3">
                <p className="text-[12.5px] font-medium min-w-0 truncate"><span className="num text-signal mr-1.5">{id}</span>{m?.name ?? id}</p>
                {m && <span className="num text-[11px] text-ink-3 flex-none">median {compact(m.sample_median)} · p95 {compact(m.sample_p95)}</span>}
              </div>
              {m?.template && <p className="text-[11px] text-ink-3 truncate" title={m.template}>{m.template}</p>}
              <div className="mt-1.5 bar-grid border-y border-rule"><Sparkline values={vals} marks={marks} /></div>
              <p className="mt-1 text-[11px] text-ink-3">{marks.length} anomal{marks.length === 1 ? 'y' : 'ies'}</p>
            </div>
          )
        })}
      </div>
    </Card>
  )
}

// ---------------------------------------------------------------- page

export default function Analysis({ ds }) {
  const d = useStore((s) => s.datasets.find((x) => x.id === ds))
  const { data: windows } = useData(`/datasets/${ds}/windows`)
  const { data: an } = useData(`/datasets/${ds}/anomalies?limit=2000`)
  const { data: e } = useData(`/datasets/${ds}/evaluation`)
  const { data: templates } = useData(`/datasets/${ds}/templates`)
  const { data: terrain } = useData(`/datasets/${ds}/terrain?cols=110&rows=10`)
  const [log, setLog] = useState(ds !== 'openstack')
  const anomalies = an?.items || []
  const p = d?.profile
  const h = e?.headline
  const sev = useMemo(() => anomalies.reduce((m, a) => ({ ...m, [a.severity]: (m[a.severity] || 0) + 1 }), {}), [anomalies])
  const early = anomalies.filter((a) => a.precedes?.length).length

  if (!d?.analyzed) return <Empty title="Not analysed yet">Run the agents on this system first; the figures are drawn from what they find.</Empty>

  return (
    <div className="flex flex-col gap-6">
      <div>
        <p className="text-[12px] font-medium text-ink-3">Analysis · {d.kind}</p>
        <h1 className="mt-1 font-display text-[clamp(1.9rem,3vw,2.6rem)] leading-none font-semibold">{d.title}, in figures</h1>
        <p className="mt-2 text-[13.5px] text-ink-2 max-w-[80ch]">
          Everything the agents measured on this system, drawn from the saved run. Hover any chart for the exact values.
        </p>
      </div>

      <Readings items={[
        ['Lines read', compact(p?.lines)],
        ['Message templates', fmtInt(p?.templates)],
        ['Anomalies', fmtInt(an?.total), null, `${sev.high || 0} high · ${sev.medium || 0} medium`],
        ['Early signals', fmtInt(early), INK.amber],
        ['Recall', h ? `${Math.round(h.recall * 100)}%` : '—', INK.signal, h && `per ${h.unit}`],
        ['Precision', h ? `${Math.round(h.precision * 100)}%` : '—', null, h && `F1 ${h.f1?.toFixed(2)}`],
      ]} />

      <Fig>
        <Card>
          <CardHead fig="Fig. 1" title="The trace"
            note={`Log volume, errors and warnings per ${p?.window ?? 'window'}. Above: what the agents found. Below, in violet: the labelled problems, used only for scoring.`}
            right={
              <div className="flex rounded-[6px] border border-rule-2 p-0.5 bg-paper text-[12px]">
                {[[false, 'Linear'], [true, 'Log scale']].map(([v, l]) => (
                  <button key={l} type="button" onClick={() => setLog(v)}
                    className={clsx('h-7 px-2.5 rounded-[4px] transition-colors', log === v ? 'bg-ink text-paper' : 'text-ink-2 hover:text-ink')}>{l}</button>
                ))}
              </div>
            } />
          <div className="px-4 pt-3 pb-4">
            <Legend className="px-1 mb-2" items={[['lines', INK.ink, 'line'], ['errors', INK.fault, 'line'], ['warnings', INK.amber, 'line'],
              ['high', SEV_COLOR.high], ['medium', SEV_COLOR.medium], ['low', SEV_COLOR.low], ['labelled', INK.truth]]} />
            {windows ? <StripChart windows={windows} anomalies={anomalies} log={log} /> : <div className="h-[230px]" />}
          </div>
        </Card>
      </Fig>

      <div className="grid gap-6 xl:grid-cols-2">
        <Fig><Card className="h-full">
          <CardHead fig="Fig. 2" title="Scoreboard" note={h ? `Caught ${fmtInt(h.caught)} of ${fmtInt(h.of)} labelled ${h.unit}s.` : 'Detections scored against labels.'} />
          <Scoreboard e={e} />
        </Card></Fig>
        <Fig delay={0.06}><Card className="h-full">
          <CardHead fig="Fig. 3" title="Detector performance" note="How many windows or sessions each detector flagged, and how often it was right."
            right={<Legend items={[["per window", INK.ink], ...(e?.sessions?.unit ? [[`per ${e.sessions.unit}`, INK.signal]] : [])]} />} />
          <DetectorPerformance e={e} />
        </Card></Fig>
      </div>

      {terrain?.rows && (
        <Fig><Card>
          <CardHead fig="Fig. 4" title="Where it happened"
            note="Each cell is one component over one slice of time. Darker is more log volume; crimson cells are mostly errors; outlined cells hold a top anomaly."
            right={<Legend items={[['volume', INK.signal], ['mostly errors', INK.fault]]} />} />
          <div className="px-4 py-4"><Heatmap data={terrain} /></div>
        </Card></Fig>
      )}

      <div className="grid gap-6 xl:grid-cols-2">
        <Fig><Card className="h-full">
          <CardHead fig="Fig. 5" title="Anomalies by detector" note="After triage: each detector's anomalies, split by severity."
            right={<Legend items={[['high', SEV_COLOR.high], ['medium', SEV_COLOR.medium], ['low', SEV_COLOR.low]]} />} />
          <ByDetector anomalies={anomalies} />
        </Card></Fig>
        <Fig delay={0.06}><Card className="h-full">
          <CardHead fig="Fig. 6" title="Early-signal lead times" note="Each pair is one early signal followed by a high-severity anomaly; one signal can warn of several. Found without labels." />
          <LeadTimes anomalies={anomalies} />
        </Card></Fig>
      </div>

      <div className="grid gap-6 xl:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)]">
        <Fig><Card className="h-full">
          <CardHead fig="Fig. 7" title="The Skeptic's verdicts"
            note="IV Skeptic argues each anomaly is benign. Only the ones it cannot explain away become incidents." />
          <SkepticVerdicts e={e} anomalies={anomalies} />
        </Card></Fig>
        <Fig delay={0.06}><Card className="h-full">
          <CardHead fig="Fig. 8" title="Incidents and their root causes"
            note="V Correlator links upheld anomalies that are close in time and share a component, a message or an early-signal link. Dots are members, from the root (left)." />
          <Incidents ds={ds} />
        </Card></Fig>
      </div>

      <Fig><Card>
        <CardHead fig="Fig. 9" title="Every anomaly, by time and strength"
          note="Height is how far from normal (robust z, log scale). A violet ring means it overlapped a labelled problem."
          right={<Legend items={[['high', SEV_COLOR.high], ['medium', SEV_COLOR.medium], ['low', SEV_COLOR.low], ['hit a label', INK.truth]]} />} />
        <div className="px-4 py-4">{windows && <AnomalyScatter anomalies={anomalies} windows={windows} />}</div>
      </Card></Fig>

      <Fig><Card>
        <CardHead fig="Fig. 10" title="What the logs say most"
          note="The most frequent message templates, in the words of the local model where it explained them."
          right={<Legend items={[['logged ERROR', INK.fault], ['logged WARN', INK.amber], ['other levels', INK.ink]]} />} />
        {templates ? <TopTemplates templates={templates} /> : <div className="h-40" />}
        {templates && <p className="px-5 pb-4 -mt-1 text-[11.5px] text-ink-3"><Tag className="mr-1.5">{templates.filter((t) => t.annotation).length} of {templates.length}</Tag>templates explained by the model</p>}
      </Card></Fig>

      {windows && <Fig><MinedMetrics ds={ds} windows={windows} anomalies={anomalies} /></Fig>}
    </div>
  )
}
