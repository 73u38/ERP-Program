import { money } from '../format.js'

const short = (v) => {
  const a = Math.abs(v)
  if (a >= 1e9) return (v / 1e9).toFixed(1) + 'B'
  if (a >= 1e6) return (v / 1e6).toFixed(a >= 1e8 ? 0 : 1) + 'M'
  if (a >= 1e3) return (v / 1e3).toFixed(0) + 'k'
  return String(Math.round(v))
}

function niceMax(v) {
  if (v <= 0) return 1
  const p = Math.pow(10, Math.floor(Math.log10(v)))
  const n = v / p
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p
}

// Single-series bar chart; optional `compare` key drawn as a thin marker (e.g. last year).
export function BarChart({ data, x, y, compare, height = 220, label = (d) => d[x] }) {
  const W = 720, H = height, L = 48, B = 26, T = 10
  const max = niceMax(Math.max(1, ...data.map((d) => Math.max(d[y] || 0, compare ? d[compare] || 0 : 0))))
  const bw = (W - L - 8) / Math.max(1, data.length)
  const sy = (v) => T + (H - T - B) * (1 - (v || 0) / max)
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((t) => t * max)
  const every = Math.ceil(data.length / 12)
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="chart" role="img">
      {ticks.map((t) => (
        <g key={t}>
          <line x1={L} x2={W - 4} y1={sy(t)} y2={sy(t)} className="gridline" />
          <text x={L - 6} y={sy(t) + 4} textAnchor="end" className="axis">{short(t)}</text>
        </g>
      ))}
      {data.map((d, i) => {
        const h = H - B - sy(d[y])
        return (
          <g key={i}>
            <rect x={L + i * bw + bw * 0.15} y={sy(d[y])} width={bw * 0.7} height={Math.max(0, h)} rx="2" className="bar">
              <title>{`${label(d)}: ${money(d[y])}${compare && d[compare] ? ` (last year ${money(d[compare])})` : ''}`}</title>
            </rect>
            {compare && d[compare] ? <line x1={L + i * bw + bw * 0.1} x2={L + i * bw + bw * 0.9} y1={sy(d[compare])}
                                           y2={sy(d[compare])} className="marker" /> : null}
            {i % every === 0 && <text x={L + i * bw + bw / 2} y={H - 8} textAnchor="middle" className="axis">{label(d)}</text>}
          </g>
        )
      })}
    </svg>
  )
}

// Horizontal bars for rankings.
export function RankBars({ data, label, value, fmt = money }) {
  const max = Math.max(1, ...data.map((d) => d[value] || 0))
  return (
    <div className="rank">
      {data.map((d, i) => (
        <div key={i} className="rank-row">
          <div className="rank-label" title={d[label]}>{d[label]}</div>
          <div className="rank-bar"><div style={{ width: `${(100 * (d[value] || 0)) / max}%` }} /></div>
          <div className="rank-val">{fmt(d[value])}</div>
        </div>
      ))}
    </div>
  )
}
