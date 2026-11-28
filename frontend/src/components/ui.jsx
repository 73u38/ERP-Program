import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { downloadCSV, money, qty } from '../format.js'

// ---------------------------------------------------------------- toast
const ToastCtx = createContext(() => {})
export const useToast = () => useContext(ToastCtx)

export function ToastProvider({ children }) {
  const [items, setItems] = useState([])
  const push = useCallback((text, kind = 'ok') => {
    const id = Math.random()
    setItems((x) => [...x, { id, text, kind }])
    setTimeout(() => setItems((x) => x.filter((i) => i.id !== id)), kind === 'error' ? 6000 : 3500)
  }, [])
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="toasts">
        {items.map((t) => <div key={t.id} className={`toast ${t.kind}`}>{t.text}</div>)}
      </div>
    </ToastCtx.Provider>
  )
}

// ---------------------------------------------------------------- async data hook
export function useAsync(fn, deps = []) {
  const [state, setState] = useState({ data: null, error: null, loading: true })
  const [tick, setTick] = useState(0)
  useEffect(() => {
    let alive = true
    setState((s) => ({ ...s, loading: true, error: null }))
    fn().then((data) => alive && setState({ data, error: null, loading: false }))
      .catch((error) => alive && setState({ data: null, error, loading: false }))
    return () => { alive = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick])
  return { ...state, reload: () => setTick((t) => t + 1) }
}

export function Loading({ state, children }) {
  if (state.error) return <div className="alert error">{state.error.message}</div>
  if (state.loading && !state.data) return <div className="muted pad">Loading…</div>
  return children
}

// ---------------------------------------------------------------- layout bits
export function PageHeader({ title, sub, children }) {
  return (
    <div className="page-head">
      <div><h1>{title}</h1>{sub && <div className="muted">{sub}</div>}</div>
      <div className="actions">{children}</div>
    </div>
  )
}

export function Card({ title, children, className = '', right }) {
  return (
    <div className={`card ${className}`}>
      {(title || right) && <div className="card-head"><h3>{title}</h3>{right}</div>}
      {children}
    </div>
  )
}

export function Stat({ label, value, sub, tone }) {
  return (
    <div className={`stat ${tone || ''}`}>
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      {sub && <div className="stat-sub">{sub}</div>}
    </div>
  )
}

export function Badge({ children, tone = 'gray' }) {
  return <span className={`badge ${tone}`}>{children}</span>
}

export function Tabs({ tabs, value, onChange }) {
  return (
    <div className="tabs">
      {tabs.map(([k, label]) => (
        <button key={k} className={value === k ? 'active' : ''} onClick={() => onChange(k)}>{label}</button>
      ))}
    </div>
  )
}

export function Field({ label, children, hint, wide }) {
  return (
    <label className={`field ${wide ? 'wide' : ''}`}>
      <span>{label}</span>
      {children}
      {hint && <small className="muted">{hint}</small>}
    </label>
  )
}

// ---------------------------------------------------------------- modal
export function Modal({ title, onClose, children, footer, width = 560 }) {
  useEffect(() => {
    const k = (e) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [onClose])
  return (
    <div className="ovl" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal" style={{ width }}>
        <div className="modal-head"><h3>{title}</h3><button className="icon" onClick={onClose}>✕</button></div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-foot">{footer}</div>}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------- data table
// columns: [{key, label, type: 'money'|'qty'|'date'|'text', render(row), sum: true, align}]
export function DataTable({ columns, rows, onRow, empty = 'No data', csv, maxRows = 1000, rowClass, footer = true }) {
  const [sort, setSort] = useState(null)
  const [filter, setFilter] = useState('')
  // hide numeric columns the server did not send (e.g. cost figures for users without permission)
  const cols = useMemo(() => columns.filter((c) => !c.optional || rows.some((r) => r[c.key] !== undefined)), [columns, rows])
  const shown = useMemo(() => {
    let r = rows
    if (filter) {
      const words = filter.toLowerCase().split(/\s+/).filter(Boolean)
      r = r.filter((x) => { const s = cols.map((c) => x[c.key]).join(' ').toLowerCase(); return words.every((w) => s.includes(w)) })
    }
    if (sort) {
      const { key, dir } = sort
      r = [...r].sort((a, b) => {
        const x = a[key], y = b[key]
        if (typeof x === 'number' || typeof y === 'number') return ((x || 0) - (y || 0)) * dir
        return String(x ?? '').localeCompare(String(y ?? ''), undefined, { numeric: true }) * dir
      })
    }
    return r
  }, [rows, sort, filter, cols])
  const fmt = (c, r) => {
    if (c.render) return c.render(r)
    const v = r[c.key]
    if (c.type === 'money') return money(v)
    if (c.type === 'qty') return qty(v)
    return v
  }
  const align = (c) => c.align || (c.type === 'money' || c.type === 'qty' ? 'right' : 'left')
  const hasSum = footer && cols.some((c) => c.sum)
  return (
    <div className="table-wrap">
      <div className="table-tools">
        <input className="search" placeholder="Filter…" value={filter} onChange={(e) => setFilter(e.target.value)} />
        <span className="muted">{shown.length} row(s)</span>
        {csv && <button className="ghost" onClick={() => downloadCSV(csv, cols, shown)}>⬇ CSV</button>}
      </div>
      <div className="table-scroll">
        <table className="grid">
          <thead>
            <tr>
              {cols.map((c) => (
                <th key={c.key} style={{ textAlign: align(c) }}
                    onClick={() => setSort((s) => ({ key: c.key, dir: s && s.key === c.key ? -s.dir : 1 }))}>
                  {c.label}{sort && sort.key === c.key ? (sort.dir > 0 ? ' ▲' : ' ▼') : ''}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.slice(0, maxRows).map((r, i) => (
              <tr key={r.id ?? i} onClick={onRow ? () => onRow(r) : undefined}
                  className={`${onRow ? 'click' : ''} ${rowClass ? rowClass(r) || '' : ''}`}>
                {cols.map((c) => <td key={c.key} style={{ textAlign: align(c) }}>{fmt(c, r)}</td>)}
              </tr>
            ))}
            {!shown.length && <tr><td colSpan={cols.length} className="muted center">{empty}</td></tr>}
          </tbody>
          {hasSum && shown.length > 0 && (
            <tfoot>
              <tr>
                {cols.map((c, i) => (
                  <td key={c.key} style={{ textAlign: align(c) }}>
                    {c.sum ? (c.type === 'qty' ? qty : money)(shown.reduce((s, r) => s + (Number(r[c.key]) || 0), 0)) : i === 0 ? 'Total' : ''}
                  </td>
                ))}
              </tr>
            </tfoot>
          )}
        </table>
      </div>
      {shown.length > maxRows && <div className="muted pad">Showing the first {maxRows} rows — use the filter.</div>}
    </div>
  )
}

// ---------------------------------------------------------------- searchable select (combobox)
// options: [{value, label, code, extra}] — an exact code match is picked without opening the list.
export function SearchSelect({ options, value, onChange, placeholder = 'Search…', autoFocus, inputRef, onEnter }) {
  const [q, setQ] = useState('')
  const [open, setOpen] = useState(false)
  const [hi, setHi] = useState(0)
  const own = useRef()
  const ref = inputRef || own
  const current = options.find((o) => String(o.value) === String(value))
  useEffect(() => { if (!open) setQ(current ? current.label : '') }, [current, open])
  const words = q.toLowerCase().split(/\s+/).filter(Boolean)
  const list = open && words.length && !(current && q === current.label)
    ? options.filter((o) => { const s = `${o.code || ''} ${o.label} ${o.extra || ''}`.toLowerCase(); return words.every((w) => s.includes(w)) }).slice(0, 50)
    : open ? options.slice(0, 50) : []
  const pick = (o) => { onChange(o.value); setOpen(false); setQ(o.label); onEnter && setTimeout(onEnter, 0) }
  const key = (e) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); setOpen(true); setHi((h) => Math.min(h + 1, list.length - 1)) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setHi((h) => Math.max(h - 1, 0)) }
    else if (e.key === 'Enter') {
      e.preventDefault()
      const exact = options.find((o) => o.code && o.code.toLowerCase() === q.trim().toLowerCase())
      if (exact) return pick(exact)
      if (list[hi]) return pick(list[hi])
      if (current && onEnter) onEnter()
    } else if (e.key === 'Escape') { setOpen(false) }
  }
  return (
    <div className="combo">
      <input ref={ref} value={q} placeholder={placeholder} autoFocus={autoFocus}
             onFocus={(e) => { e.target.select(); setOpen(true); setHi(0) }}
             onBlur={() => setTimeout(() => setOpen(false), 150)}
             onChange={(e) => { setQ(e.target.value); setOpen(true); setHi(0) }} onKeyDown={key} />
      {list.length > 0 && (
        <div className="combo-list">
          {list.map((o, i) => (
            <div key={o.value} className={i === hi ? 'hi' : ''} onMouseDown={() => pick(o)}>
              <b>{o.code}</b> {o.label} {o.extra && <span className="muted">· {o.extra}</span>}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------- simple form builder
// fields: [{key, label, type: text|number|select|check|date|textarea, options:[[v,l]], hint}]
export function Form({ fields, value, onChange }) {
  const set = (k, v) => onChange({ ...value, [k]: v })
  return (
    <div className="form-grid">
      {fields.map((f) => {
        const v = value[f.key] ?? ''
        let input
        if (f.type === 'select') {
          input = (
            <select value={v} onChange={(e) => set(f.key, e.target.value)}>
              {f.blank !== false && <option value="">{f.blank || '—'}</option>}
              {f.options.map(([ov, ol]) => <option key={ov} value={ov}>{ol}</option>)}
            </select>
          )
        } else if (f.type === 'check') {
          return (
            <label key={f.key} className="check">
              <input type="checkbox" checked={!!Number(v) || v === true} onChange={(e) => set(f.key, e.target.checked ? 1 : 0)} />
              {f.label}
            </label>
          )
        } else if (f.type === 'textarea') {
          input = <textarea rows={3} value={v} onChange={(e) => set(f.key, e.target.value)} />
        } else {
          input = <input type={f.type || 'text'} value={v} step={f.type === 'number' ? 'any' : undefined}
                         onChange={(e) => set(f.key, e.target.value)} />
        }
        return <Field key={f.key} label={f.label} hint={f.hint} wide={f.wide}>{input}</Field>
      })}
    </div>
  )
}

export function ErrorText({ error }) {
  return error ? <div className="alert error">{error}</div> : null
}
