import { useEffect, useState } from 'react'
import { GET, POST, lookup, qs } from '../api.js'
import { Badge, DataTable, Field, Loading, Modal, PageHeader, SearchSelect, useAsync, useToast } from '../components/ui.jsx'
import { fmtDate, money, qty, today } from '../format.js'

function NewReturn({ kind, onClose, onSaved }) {
  const sales = kind === 'SALES'
  const toast = useToast()
  const [partners, setPartners] = useState([])
  const [partner, setPartner] = useState('')
  const [docs, setDocs] = useState([])
  const [source, setSource] = useState('')
  const [items, setItems] = useState([])
  const [h, setH] = useState({ date: today(), note: '' })
  useEffect(() => { lookup(sales ? 'customers' : 'suppliers', sales ? '/api/customers' : '/api/suppliers').then(setPartners) }, [sales])
  useEffect(() => {
    setDocs([]); setSource(''); setItems([])
    if (partner) GET(`/api/${sales ? 'sales' : 'purchases'}` + qs({ partner_id: partner, status: 'POSTED', limit: 200 })).then(setDocs)
  }, [partner, sales])
  useEffect(() => {
    if (!source) return setItems([])
    GET(`/api/returns/source/${kind}/${source}`).then((d) => setItems(d.items.map((i) => ({ ...i, qty: '' }))))
  }, [source, kind])
  const total = items.reduce((s, i) => s + (Number(i.qty) || 0) * i.price, 0)
  const save = async () => {
    try {
      const r = await POST('/api/returns', { kind, partner_id: partner, source_id: source || null, ...h,
        items: items.filter((i) => Number(i.qty) > 0).map((i) => ({ product_id: i.product_id, qty: i.qty, price: i.price, source_item_id: i.source_item_id })) })
      toast(`Saved ${r.no} — ${money(r.total)}. Settle it from the list.`)
      onSaved()
    } catch (e) { toast(e.message, 'error') }
  }
  return (
    <Modal title={sales ? 'New sales return' : 'New purchase return'} onClose={onClose} width={860}
           footer={<><span className="muted">Value {money(total)}</span><button className="primary" onClick={save}>Save return</button></>}>
      <div className="form-grid">
        <Field label={sales ? 'Customer' : 'Supplier'}>
          <SearchSelect options={partners.map((p) => ({ value: String(p.id), label: p.name, code: p.code, extra: p.city }))} value={partner} onChange={setPartner} />
        </Field>
        <Field label="From invoice">
          <select value={source} onChange={(e) => setSource(e.target.value)}>
            <option value="">—</option>{docs.map((d) => <option key={d.id} value={d.id}>{d.no} · {fmtDate(d.date)} · {money(d.total)}</option>)}
          </select>
        </Field>
        <Field label="Date"><input type="date" value={h.date} onChange={(e) => setH({ ...h, date: e.target.value })} /></Field>
        <Field label="Reason / note"><input value={h.note} onChange={(e) => setH({ ...h, note: e.target.value })} /></Field>
      </div>
      <table className="grid">
        <thead><tr><th>Product</th><th className="r">Sold</th><th className="r">Returnable</th><th className="r">Value / pair</th><th className="r">Return qty</th></tr></thead>
        <tbody>
          {items.map((i, n) => (
            <tr key={i.source_item_id}>
              <td>{i.sku} {i.name}</td><td className="r">{qty(i.qty_sold)}</td><td className="r">{qty(i.qty_left)}</td><td className="r">{money(i.price)}</td>
              <td className="r"><input type="number" className="qty" value={i.qty} max={i.qty_left}
                                       onChange={(e) => { const x = [...items]; x[n] = { ...i, qty: e.target.value }; setItems(x) }} /></td>
            </tr>
          ))}
          {!items.length && <tr><td colSpan={5} className="muted center">Choose the partner and the source invoice.</td></tr>}
        </tbody>
      </table>
      <p className="muted">The return becomes a deposit for the {sales ? 'customer' : 'supplier'}; settle it afterwards by offsetting a credit invoice or with a cash refund.</p>
    </Modal>
  )
}

function Settle({ ret, onClose, onSaved }) {
  const sales = ret.kind === 'SALES'
  const toast = useToast()
  const [doc, setDoc] = useState(null)
  const [docs, setDocs] = useState([])
  const [books, setBooks] = useState([])
  const [a, setA] = useState({ kind: 'NOTE', doc_id: '', cash_book_id: '', amount: '' })
  const load = () => GET(`/api/returns/${ret.id}`).then(setDoc)
  useEffect(() => {
    load()
    GET('/api/open-docs' + qs({ kind: sales ? 'AR' : 'AP', partner_id: ret.partner_id })).then(setDocs)
    lookup('cashbooks', '/api/cashbooks').then(setBooks)
  }, []) // eslint-disable-line react-hooks/exhaustive-deps
  const remaining = doc ? doc.total - doc.allocated : 0
  const save = async () => {
    try { await POST(`/api/returns/${ret.id}/settle`, { allocs: [a] }); toast('Settled'); setA({ ...a, amount: '' }); load(); onSaved(false) } catch (e) { toast(e.message, 'error') }
  }
  const voidAlloc = async (id) => {
    try { await POST(`/api/returns/allocs/${id}/void`); load(); onSaved(false) } catch (e) { toast(e.message, 'error') }
  }
  const voidReturn = async () => {
    if (!window.confirm(`Void return ${ret.no}? Stock movement is reversed.`)) return
    try { await POST(`/api/returns/${ret.id}/void`); onSaved(true) } catch (e) { toast(e.message, 'error') }
  }
  return (
    <Modal title={`Return ${ret.no}`} onClose={onClose} width={760}
           footer={doc && doc.status === 'POSTED' && doc.allocated < 0.005 && <button className="danger" onClick={voidReturn}>Void return</button>}>
      {doc && (
        <>
          <p>{doc.partner.code} {doc.partner.name} · {fmtDate(doc.date)} {doc.source_no && `· from ${doc.source_no}`} · value <b>{money(doc.total)}</b> · unused <b>{money(remaining)}</b></p>
          <table className="grid"><thead><tr><th>Product</th><th className="r">Pairs</th><th className="r">Value</th></tr></thead>
            <tbody>{doc.items.map((i) => <tr key={i.id}><td>{i.sku} {i.name}</td><td className="r">{qty(i.qty)}</td><td className="r">{money(i.amount)}</td></tr>)}</tbody></table>
          <h4>Settlements</h4>
          <table className="grid"><tbody>
            {doc.allocs.map((x) => (
              <tr key={x.id} className={x.status === 'VOID' ? 'void' : ''}>
                <td>{fmtDate(x.date)}</td><td>{x.kind === 'NOTE' ? `Offset ${x.doc_no}` : `Refund via ${x.cash_book}`}</td><td className="r">{money(x.amount)}</td>
                <td>{x.status === 'POSTED' ? <button className="ghost small" onClick={() => voidAlloc(x.id)}>Void</button> : <Badge tone="red">VOID</Badge>}</td>
              </tr>
            ))}
            {!doc.allocs.length && <tr><td className="muted">None yet</td></tr>}
          </tbody></table>
          {doc.status === 'POSTED' && remaining > 0.005 && (
            <div className="filters">
              <Field label="Settle by"><select value={a.kind} onChange={(e) => setA({ ...a, kind: e.target.value })}>
                <option value="NOTE">Offset a credit invoice</option><option value="CASH">{sales ? 'Cash refund' : 'Cash received'}</option></select></Field>
              {a.kind === 'NOTE'
                ? <Field label="Invoice"><select value={a.doc_id} onChange={(e) => setA({ ...a, doc_id: e.target.value })}>
                  <option value="">—</option>{docs.map((d) => <option key={d.id} value={d.id}>{d.no} · balance {money(d.balance)}</option>)}</select></Field>
                : <Field label="Book"><select value={a.cash_book_id} onChange={(e) => setA({ ...a, cash_book_id: e.target.value })}>
                  <option value="">—</option>{books.filter((b) => b.active).map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></Field>}
              <Field label="Amount"><input type="number" value={a.amount} placeholder={money(remaining)} onChange={(e) => setA({ ...a, amount: e.target.value })} /></Field>
              <button className="primary" onClick={save}>Apply</button>
            </div>
          )}
        </>
      )}
    </Modal>
  )
}

export default function Returns({ kind }) {
  const sales = kind === 'SALES'
  const [form, setForm] = useState(false)
  const [open, setOpen] = useState(null)
  const st = useAsync(() => GET('/api/returns' + qs({ kind })), [kind])
  return (
    <>
      <PageHeader title={sales ? 'Sales Returns' : 'Purchase Returns'} sub="Return → deposit → offset an invoice and/or refund in cash">
        <button className="primary" onClick={() => setForm(true)}>+ New return</button>
      </PageHeader>
      <Loading state={st}>
        <div className="card">
          <DataTable rows={st.data || []} onRow={setOpen} csv="returns.csv" rowClass={(r) => (r.status === 'VOID' ? 'void' : '')}
                     columns={[{ key: 'no', label: 'No.' }, { key: 'date', label: 'Date', render: (r) => fmtDate(r.date) },
                       { key: 'partner_name', label: sales ? 'Customer' : 'Supplier' }, { key: 'source_no', label: 'From invoice' },
                       { key: 'total', label: 'Value', type: 'money', sum: true }, { key: 'remaining', label: 'Unused', type: 'money', sum: true },
                       { key: 'status', label: 'Status', render: (r) => r.status === 'VOID' ? <Badge tone="red">VOID</Badge> : r.remaining > 0.005 ? <Badge tone="amber">open</Badge> : <Badge tone="green">settled</Badge> },
                       { key: 'note', label: 'Note' }]} />
        </div>
      </Loading>
      {form && <NewReturn kind={kind} onClose={() => setForm(false)} onSaved={() => { setForm(false); st.reload() }} />}
      {open && <Settle ret={open} onClose={() => setOpen(null)} onSaved={(close) => { st.reload(); if (close) setOpen(null) }} />}
    </>
  )
}
