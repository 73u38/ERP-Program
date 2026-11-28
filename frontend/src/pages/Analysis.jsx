import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { GET, qs } from '../api.js'
import { BarChart } from '../components/Charts.jsx'
import { Badge, Card, DataTable, Field, Loading, PageHeader, Stat, Tabs, useAsync } from '../components/ui.jsx'
import { addDays, fmtDate, money, pct, qty, today } from '../format.js'

const TONE = { OUT: 'red', CRITICAL: 'red', ORDER: 'amber', OK: 'green', DEAD: 'red', SLOW: 'amber', NEW: 'blue' }

function Top() {
  const [f, setF] = useState({ from: addDays(today(), -29), to: today(), by: 'product' })
  const st = useAsync(() => GET('/api/analysis/top' + qs(f)), [JSON.stringify(f)])
  return (
    <>
      <div className="filters card">
        <Field label="From"><input type="date" value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} /></Field>
        <Field label="To"><input type="date" value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} /></Field>
        <Field label="By"><select value={f.by} onChange={(e) => setF({ ...f, by: e.target.value })}>
          <option value="product">Product</option><option value="brand">Brand</option><option value="category">Category</option></select></Field>
        {st.data && <span className="muted">compared with {fmtDate(st.data.prev_from)} – {fmtDate(st.data.prev_to)}</span>}
      </div>
      <Loading state={st}>
        <div className="card">
          <DataTable key={f.by} rows={st.data?.rows || []} csv="best-sellers.csv" columns={[
            ...(f.by === 'product' ? [{ key: 'sku', label: 'SKU' }] : []), { key: 'label', label: f.by === 'product' ? 'Product' : f.by === 'brand' ? 'Brand' : 'Category' },
            { key: 'qty', label: 'Pairs', type: 'qty', sum: true }, { key: 'amount', label: 'Sales', type: 'money', sum: true },
            { key: 'margin', label: 'Gross profit', type: 'money', sum: true, optional: true }, { key: 'customers', label: 'Customers', type: 'qty' },
            { key: 'prev_qty', label: 'Prev. pairs', type: 'qty' },
            { key: 'growth_pct', label: 'Growth', align: 'right', render: (r) => r.growth_pct === null ? <Badge tone="blue">new</Badge>
              : <span className={r.growth_pct < 0 ? 'neg' : 'pos'}>{pct(r.growth_pct)}</span> },
            ...(f.by === 'product' ? [{ key: 'stock', label: 'Stock', type: 'qty' }, { key: 'days_cover', label: 'Days of stock', type: 'qty' }] : [])]} />
        </div>
      </Loading>
    </>
  )
}

function Monthly() {
  const st = useAsync(() => GET('/api/analysis/monthly' + qs({ months: 12 })))
  const d = st.data
  return (
    <Loading state={st}>
      {d && (
        <>
          <div className="stats">
            <Stat label="Busiest month" value={d.best || '—'} />
            <Stat label="Quietest month" value={d.worst || '—'} />
          </div>
          <div className="cols">
            <Card title="Monthly sales (marker = same month last year)" className="grow">
              <BarChart data={d.months} x="month" y="total" compare="last_year" label={(m) => m.month.slice(2)} />
            </Card>
            <Card title="By category (12 months)">
              <DataTable rows={d.by_category} footer columns={[{ key: 'category', label: 'Category' }, { key: 'pairs', label: 'Pairs', type: 'qty', sum: true },
                { key: 'amount', label: 'Sales', type: 'money', sum: true }]} />
            </Card>
          </div>
          <div className="card">
            <DataTable rows={d.months} csv="monthly.csv" columns={[{ key: 'month', label: 'Month' }, { key: 'invoices', label: 'Invoices', type: 'qty', sum: true },
              { key: 'pairs', label: 'Pairs', type: 'qty', sum: true }, { key: 'total', label: 'Sales', type: 'money', sum: true },
              { key: 'gross_profit', label: 'Gross profit', type: 'money', sum: true, optional: true }, { key: 'last_year', label: 'Last year', type: 'money' },
              { key: 'yoy_pct', label: 'vs last year', align: 'right', render: (r) => (r.yoy_pct === null ? '' : pct(r.yoy_pct)) }]} />
          </div>
        </>
      )}
    </Loading>
  )
}

function Reorder() {
  const [f, setF] = useState({ days: 60, lead: 14, cover: 30 })
  const st = useAsync(() => GET('/api/analysis/reorder' + qs(f)), [JSON.stringify(f)])
  return (
    <>
      <div className="filters card">
        <Field label="Sales history (days)"><input type="number" value={f.days} onChange={(e) => setF({ ...f, days: e.target.value })} /></Field>
        <Field label="Supplier lead time (days)"><input type="number" value={f.lead} onChange={(e) => setF({ ...f, lead: e.target.value })} /></Field>
        <Field label="Cover after arrival (days)"><input type="number" value={f.cover} onChange={(e) => setF({ ...f, cover: e.target.value })} /></Field>
      </div>
      <Loading state={st}>
        {(st.data?.groups || []).map((g) => (
          <Card key={g.supplier} title={g.supplier} right={g.est_cost !== undefined && <span className="muted">est. {money(g.est_cost)}</span>}>
            <DataTable rows={g.items} footer={false} columns={[{ key: 'sku', label: 'SKU' }, { key: 'name', label: 'Product' },
              { key: 'status', label: 'Status', render: (r) => <Badge tone={TONE[r.status]}>{r.status}</Badge> },
              { key: 'stock', label: 'Stock', type: 'qty' }, { key: 'per_day', label: 'Pairs/day', type: 'qty' },
              { key: 'days_left', label: 'Days left', type: 'qty' }, { key: 'suggest', label: 'Suggested order', type: 'qty',
                render: (r) => <b>{qty(r.suggest)}{r.pack_qty ? ` (${qty(r.suggest / r.pack_qty)} box)` : ''}</b> },
              { key: 'last_buy_date', label: 'Last purchase', render: (r) => fmtDate(r.last_buy_date) }]} />
          </Card>
        ))}
        {st.data && !st.data.groups.length && <div className="muted pad">Nothing to reorder.</div>}
      </Loading>
    </>
  )
}

function Slow() {
  const [f, setF] = useState({ days: 90, show_new: '' })
  const st = useAsync(() => GET('/api/analysis/slow' + qs(f)), [JSON.stringify(f)])
  return (
    <>
      <div className="filters card">
        <Field label="Window (days)"><input type="number" value={f.days} onChange={(e) => setF({ ...f, days: e.target.value })} /></Field>
        <label className="check"><input type="checkbox" checked={f.show_new === '1'} onChange={(e) => setF({ ...f, show_new: e.target.checked ? '1' : '' })} />Include new arrivals</label>
        <span className="muted">Judged only while the product was in stock: DEAD = no sale since available, SLOW = more than 6 months of stock.</span>
      </div>
      <Loading state={st}>
        {st.data && (
          <>
            {st.data.value !== undefined && <div className="stats"><Stat label="Value tied up" value={money(st.data.value)} tone="warn" /></div>}
            <div className="card"><DataTable rows={st.data.rows} csv="slow-movers.csv" columns={[{ key: 'sku', label: 'SKU' }, { key: 'name', label: 'Product' },
              { key: 'status', label: 'Status', render: (r) => <Badge tone={TONE[r.status]}>{r.status}</Badge> }, { key: 'stock', label: 'Stock', type: 'qty', sum: true },
              { key: 'value', label: 'Value', type: 'money', sum: true, optional: true }, { key: 'available_since', label: 'In stock since', render: (r) => fmtDate(r.available_since) },
              { key: 'sold', label: 'Sold', type: 'qty' }, { key: 'last_sale', label: 'Last sale', render: (r) => fmtDate(r.last_sale) },
              { key: 'days_cover', label: 'Days of stock', type: 'qty' }]} /></div>
          </>
        )}
      </Loading>
    </>
  )
}

export default function Analysis() {
  const [sp, setSp] = useSearchParams()
  const t = sp.get('t') || 'top'
  const V = { top: Top, monthly: Monthly, reorder: Reorder, slow: Slow }[t] || Top
  return (
    <>
      <PageHeader title="Analysis" sub="Sales history turned into buying decisions" />
      <Tabs tabs={[['top', 'Best sellers'], ['monthly', 'Monthly trend'], ['reorder', 'Reorder'], ['slow', 'Slow & dead stock']]} value={t}
            onChange={(k) => setSp({ t: k })} />
      <V />
    </>
  )
}
