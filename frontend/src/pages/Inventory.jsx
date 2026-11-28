import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { GET, POST, PUT, lookup, qs } from '../api.js'
import { Badge, DataTable, Field, Loading, Modal, PageHeader, Stat, useAsync, useToast } from '../components/ui.jsx'
import { fmtDate, money, monthStart, qty, today } from '../format.js'
import { useAuth } from '../App.jsx'

export function StockCard({ product, onClose }) {
  const [f, setF] = useState({ from: monthStart().slice(0, 5) + '01-01', to: today() })
  const st = useAsync(() => GET('/api/reports/stock-card' + qs({ product_id: product.id, ...f })), [product.id, f.from, f.to])
  return (
    <Modal title={`Stock card — ${product.sku} ${product.name}`} onClose={onClose} width={900}>
      <div className="filters">
        <Field label="From"><input type="date" value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} /></Field>
        <Field label="To"><input type="date" value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} /></Field>
      </div>
      <Loading state={st}>
        {st.data && (
          <>
            <div className="muted pad">Opening balance: <b>{qty(st.data.opening)}</b> pairs · closing <b>{qty(st.data.closing)}</b></div>
            <DataTable columns={[{ key: 'date', label: 'Date', render: (r) => fmtDate(r.date) }, { key: 'ref_type', label: 'Type' },
              { key: 'ref_no', label: 'Document' }, { key: 'qty_in', label: 'In', type: 'qty', sum: true },
              { key: 'qty_out', label: 'Out', type: 'qty', sum: true }, { key: 'balance', label: 'Balance', type: 'qty' },
              { key: 'unit_cost', label: 'Unit cost', type: 'money', optional: true }, { key: 'note', label: 'Note' }]}
                       rows={st.data.moves} />
          </>
        )}
      </Loading>
    </Modal>
  )
}

export function Stock() {
  const [sp] = useSearchParams()
  const [cats, setCats] = useState([])
  const [f, setF] = useState({ q: '', category_id: '', stock: sp.get('stock') || '' })
  const [card, setCard] = useState(null)
  useEffect(() => { lookup('categories', '/api/categories').then(setCats) }, [])
  const st = useAsync(() => GET('/api/reports/stock' + qs(f)), [JSON.stringify(f)])
  return (
    <>
      <PageHeader title="Stock" sub="Always counted in pairs; boxes = pairs ÷ pairs per box" />
      <div className="filters card">
        <Field label="Search"><input value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} placeholder="SKU, name, brand" /></Field>
        <Field label="Category">
          <select value={f.category_id} onChange={(e) => setF({ ...f, category_id: e.target.value })}>
            <option value="">All</option>{cats.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </Field>
        <Field label="Stock">
          <select value={f.stock} onChange={(e) => setF({ ...f, stock: e.target.value })}>
            <option value="">All</option><option value="in">In stock</option><option value="zero">Zero</option>
            <option value="negative">Negative</option><option value="low">Below minimum</option>
          </select>
        </Field>
      </div>
      <Loading state={st}>
        {st.data && (
          <>
            <div className="stats">
              <Stat label="Pairs in stock" value={qty(st.data.qty)} />
              {st.data.value !== undefined && <Stat label="Stock value (at cost)" value={money(st.data.value)} />}
            </div>
            <div className="card">
              <DataTable csv="stock.csv" onRow={setCard} rows={st.data.rows}
                         rowClass={(r) => (r.stock_qty < 0 ? 'negrow' : r.min_stock > 0 && r.stock_qty < r.min_stock ? 'warnrow' : '')}
                         columns={[{ key: 'sku', label: 'SKU' }, { key: 'name', label: 'Product' }, { key: 'category', label: 'Category' },
                           { key: 'stock_qty', label: 'Pairs', type: 'qty', sum: true }, { key: 'boxes', label: 'Boxes', type: 'qty' },
                           { key: 'min_stock', label: 'Min', type: 'qty' }, { key: 'avg_cost', label: 'Avg cost', type: 'money', optional: true },
                           { key: 'value', label: 'Value', type: 'money', sum: true, optional: true }, { key: 'price_sell', label: 'Sell price', type: 'money' }]} />
            </div>
          </>
        )}
      </Loading>
      {card && <StockCard product={card} onClose={() => setCard(null)} />}
    </>
  )
}

export function Opname() {
  const toast = useToast()
  const { has } = useAuth()
  const [cats, setCats] = useState([])
  const [open, setOpen] = useState(null)
  const [newF, setNewF] = useState(null)
  useEffect(() => { lookup('categories', '/api/categories').then(setCats) }, [])
  const st = useAsync(() => GET('/api/opnames'))
  const create = async () => {
    try { const r = await POST('/api/opnames', newF); setNewF(null); st.reload(); openDoc(r.id) } catch (e) { toast(e.message, 'error') }
  }
  const openDoc = async (id) => setOpen(await GET(`/api/opnames/${id}`))
  const saveCounts = async (post) => {
    try {
      await PUT(`/api/opnames/${open.id}`, { lines: open.lines.map((l) => ({ id: l.id, counted_qty: l.counted_qty })) })
      if (post) {
        if (!window.confirm('Post the stock opname? Stock will be set to the counted quantities.')) return
        const r = await POST(`/api/opnames/${open.id}/post`)
        toast(`Posted — gain ${money(r.gain)}, loss ${money(r.loss)}`)
        setOpen(null)
      } else toast('Counts saved')
      st.reload()
    } catch (e) { toast(e.message, 'error') }
  }
  return (
    <>
      <PageHeader title="Stock Opname" sub="Physical stock count; differences are posted to Stock Adjustments">
        <button className="primary" onClick={() => setNewF({ date: today(), category_id: '', note: '' })}>+ New count</button>
      </PageHeader>
      <Loading state={st}>
        <div className="card">
          <DataTable rows={st.data || []} onRow={(r) => openDoc(r.id)}
                     columns={[{ key: 'no', label: 'No.' }, { key: 'date', label: 'Date', render: (r) => fmtDate(r.date) },
                       { key: 'category', label: 'Category', render: (r) => r.category || 'All' }, { key: 'lines', label: 'Products', type: 'qty' },
                       { key: 'status', label: 'Status', render: (r) => <Badge tone={r.status === 'POSTED' ? 'green' : 'amber'}>{r.status}</Badge> },
                       { key: 'diff_value', label: 'Difference value', type: 'money', optional: true }, { key: 'note', label: 'Note' }]} />
        </div>
      </Loading>
      {newF && (
        <Modal title="New stock count" onClose={() => setNewF(null)} footer={<button className="primary" onClick={create}>Create</button>}>
          <Field label="Date"><input type="date" value={newF.date} onChange={(e) => setNewF({ ...newF, date: e.target.value })} /></Field>
          <Field label="Category">
            <select value={newF.category_id} onChange={(e) => setNewF({ ...newF, category_id: e.target.value })}>
              <option value="">All products</option>{cats.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </Field>
          <Field label="Note"><input value={newF.note} onChange={(e) => setNewF({ ...newF, note: e.target.value })} /></Field>
        </Modal>
      )}
      {open && (
        <Modal title={`Stock opname ${open.no} (${open.status})`} onClose={() => setOpen(null)} width={860}
               footer={open.status === 'DRAFT' && has('inventory') && <><button className="ghost" onClick={() => saveCounts(false)}>Save counts</button>
                 <button className="primary" onClick={() => saveCounts(true)}>Post</button></>}>
          <div className="table-scroll" style={{ maxHeight: 480 }}>
            <table className="grid">
              <thead><tr><th>SKU</th><th>Product</th><th className="r">System</th><th className="r">Counted</th><th className="r">Diff</th></tr></thead>
              <tbody>
                {open.lines.map((l, i) => {
                  const diff = l.counted_qty === null || l.counted_qty === '' || l.counted_qty === undefined ? null
                    : open.status === 'POSTED' ? l.diff_qty : Number(l.counted_qty) - l.system_qty
                  return (
                    <tr key={l.id}>
                      <td>{l.sku}</td><td>{l.name}</td><td className="r">{qty(l.system_qty)}</td>
                      <td className="r">{open.status === 'DRAFT'
                        ? <input type="number" className="qty" value={l.counted_qty ?? ''}
                                 onChange={(e) => { const lines = [...open.lines]; lines[i] = { ...l, counted_qty: e.target.value }; setOpen({ ...open, lines }) }} />
                        : qty(l.counted_qty)}</td>
                      <td className={`r ${diff < 0 ? 'neg' : ''}`}>{diff === null ? '' : qty(diff)}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <p className="muted">Leave "Counted" empty for products that were not counted — they are not changed.</p>
        </Modal>
      )}
    </>
  )
}
