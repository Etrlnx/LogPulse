// The terrain as a flat strip chart: the same real grid drawn in SVG, for
// small screens, reduced motion, and while the 3D scene loads.
const SEV = { high: '#b0204e', medium: '#c06a00', low: '#9a9384' }

export function TerrainFlat({ data, className }) {
  if (!data?.rows) return <div className={className} />
  const R = data.rows.length
  const C = data.cols
  const cw = 10
  const rh = 34
  const left = 92
  const W = left + C * cw + 8
  const H = R * rh + 26
  const anom = new Map(data.anomalies.map((a) => [`${a.col},${a.row}`, a]))
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className={className} role="img"
      aria-label={`Log volume per component over time for ${data.dataset}, with ${data.anomalies.length} detected anomalies marked`}>
      {data.rows.map((name, r) => (
        <g key={name}>
          <text x={left - 8} y={r * rh + rh / 2 + 4} fontSize="10" textAnchor="end" fill="#45484e"
            fontFamily="var(--font-mono)">{name.length > 13 ? `${name.slice(0, 12)}…` : name}</text>
          <line x1={left} x2={W - 8} y1={r * rh + rh - 2} y2={r * rh + rh - 2} stroke="rgb(47 111 84 / 0.2)" />
          {data.volume[r].map((v, c) => {
            const a = anom.get(`${c},${r}`)
            const h = Math.max(1, v * (rh - 6))
            return (
              <rect key={c} x={left + c * cw + 1.5} y={r * rh + rh - 2 - h} width={cw - 3} height={h}
                fill={a ? SEV[a.severity] : '#fbfaf4'} stroke={a ? 'none' : '#1a1c1e'} strokeOpacity="0.45" strokeWidth="0.7" />
            )
          })}
        </g>
      ))}
      <text x={left} y={H - 6} fontSize="10" fill="#6f737a" fontFamily="var(--font-mono)">{String(data.start).slice(0, 10)}</text>
      <text x={W - 8} y={H - 6} fontSize="10" fill="#6f737a" textAnchor="end" fontFamily="var(--font-mono)">{String(data.end).slice(0, 10)}</text>
    </svg>
  )
}
