import { useEffect, useState } from 'react'
import { GET, POST, PUT, DEL, clearCache, lookup, qs } from '../api.js'
import { Badge, DataTable, Form, Loading, Modal, PageHeader, useAsync, useToast } from '../components/ui.jsx'
import { money } from '../format.js'
import { useAuth } from '../App.jsx'
import Barcode from '../components/Barcode.jsx'

// Generic list + edit-in-modal page for master data.
function CrudPage({ title, url, saveUrl = url, cache, columns, fields, defaults = {}, fetchList, extraHeader, canDelete, beforeSave }) {
  const toast = useToast()
  const [edit, setEdit] = useState(null)
  const [err, setErr] = useState('')
  const st = useAsync(fetchList || (() => GET(url)), [url])
  const save = async () => {
    try {
      const b = beforeSave ? beforeSave(edit) : edit
      if (edit.id) await PUT(`${saveUrl}/${edit.id}`, b)
      else await POST(saveUrl, b)
      cache && clearCache(cache)
      toast('Saved')
      setEdit(null)
      st.reload()
    } catch (e) { setErr(e.message) }
  }
  const remove = async () => {
    if (!window.confirm('Delete this record?')) return
    try { await DEL(`${saveUrl}/${edit.id}`); cache && clearCache(cache); setEdit(null); st.reload() } catch (e) { setErr(e.message) }
  }
  return (
    <>
      <PageHeader title={title}>
        {extraHeader}
        <button className="primary" onClick={() => { setErr(''); setEdit({ active: 1, ...defaults }) }}>+ New</button>
      </PageHeader>
      <Loading state={st}>
        <div className="card">
          <DataTable columns={columns} rows={(st.data && (st.data.rows || st.data)) || []} csv={`${title.toLowerCase()}.csv`}
                     onRow={(r) => { setErr(''); setEdit({ ...r }) }} rowClass={(r) => (r.active === 0 ? 'void' : '')} />
        </div>
      </Loading>
      {edit && (
        <Modal title={`${edit.id ? 'Edit' : 'New'} — ${title}`} onClose={() => setEdit(null)} width={720}
               footer={<>{edit.id && canDelete && <button className="danger" onClick={remove}>Delete</button>}
                 <button className="primary" onClick={save}>Save</button></>}>
          <Form fields={typeof fields === 'function' ? fields(edit) : fields} value={edit} onChange={setEdit} />
          {err && <div className="alert error">{err}</div>}
        </Modal>
      )}
    </>
  )
}

const active = { key: 'active', label: 'Active', type: 'check' }

export function Categories() {
  return <CrudPage title="Categories" url="/api/categories" cache="categories" canDelete
                   columns={[{ key: 'name', label: 'Name' }, { key: 'code', label: 'SKU prefix' }, { key: 'products', label: 'Products', type: 'qty' }]}
                   fields={[{ key: 'name', label: 'Name' }, { key: 'code', label: 'SKU prefix', hint: 'e.g. FS → FS-00001' }]} />
}

export function Salesmen() {
  return <CrudPage title="Salesmen" url="/api/salesmen" cache="salesmen"
                   columns={[{ key: 'code', label: 'Code' }, { key: 'name', label: 'Name' }, { key: 'area', label: 'Area' },
                     { key: 'phone', label: 'Phone' }, { key: 'commission', label: 'Commission %', type: 'qty' },
                     { key: 'active', label: 'Active', render: (r) => (r.active ? '✔' : '') }]}
                   fields={[{ key: 'code', label: 'Code', hint: 'Appears in the invoice number (00 = office)' }, { key: 'name', label: 'Name' },
                     { key: 'phone', label: 'Phone' }, { key: 'area', label: 'Area' }, { key: 'commission', label: 'Commission %', type: 'number' }, active]} />
}

export function Customers() {
  const [smen, setSmen] = useState([])
  useEffect(() => { lookup('salesmen', '/api/salesmen').then(setSmen) }, [])
  return <CrudPage title="Customers" url="/api/customers" cache="customers" defaults={{ term_days: 30 }}
                   columns={[{ key: 'code', label: 'Code' }, { key: 'name', label: 'Name' }, { key: 'city', label: 'City' },
                     { key: 'phone', label: 'Phone' }, { key: 'salesman_code', label: 'Sales' }, { key: 'term_days', label: 'Term', type: 'qty' },
                     { key: 'disc1', label: 'D1%', type: 'qty' }, { key: 'credit_limit', label: 'Credit limit', type: 'money' },
                     { key: 'balance', label: 'Balance', type: 'money', sum: true }]}
                   fields={[{ key: 'code', label: 'Code', hint: 'Empty = automatic' }, { key: 'name', label: 'Name' },
                     { key: 'address', label: 'Address', wide: true }, { key: 'city', label: 'City' }, { key: 'phone', label: 'Phone' },
                     { key: 'salesman_id', label: 'Default salesman', type: 'select', options: smen.map((s) => [s.id, `${s.code} ${s.name}`]) },
                     { key: 'term_days', label: 'Payment term (days)', type: 'number' }, { key: 'credit_limit', label: 'Credit limit (0 = none)', type: 'number' },
                     { key: 'disc1', label: 'Default discount 1 %', type: 'number' }, { key: 'disc2', label: 'Discount 2 %', type: 'number' },
                     { key: 'disc3', label: 'Discount 3 %', type: 'number' }, { key: 'tax_id', label: 'Tax ID' }, active]} />
}

export function Suppliers() {
  return <CrudPage title="Suppliers" url="/api/suppliers" cache="suppliers" defaults={{ term_days: 30 }}
                   columns={[{ key: 'code', label: 'Code' }, { key: 'name', label: 'Name' }, { key: 'city', label: 'City' },
                     { key: 'brand', label: 'Brand' }, { key: 'term_days', label: 'Term', type: 'qty' },
                     { key: 'balance', label: 'Payable', type: 'money', sum: true }]}
                   fields={[{ key: 'code', label: 'Code', hint: 'Empty = automatic' }, { key: 'name', label: 'Name' },
                     { key: 'address', label: 'Address', wide: true }, { key: 'city', label: 'City' }, { key: 'phone', label: 'Phone' },
                     { key: 'brand', label: 'Default brand' }, { key: 'term_days', label: 'Payment term (days)', type: 'number' },
                     { key: 'disc1', label: 'Discount 1 %', type: 'number' }, { key: 'disc2', label: 'Discount 2 %', type: 'number' },
                     { key: 'disc3', label: 'Discount 3 %', type: 'number' }, { key: 'tax_id', label: 'Tax ID' }, active]} />
}

export function Products() {
  const { has } = useAuth()
  const [cats, setCats] = useState([])
  const [q, setQ] = useState('')
  const [qq, setQQ] = useState('')
  const [label, setLabel] = useState(null)
  useEffect(() => { lookup('categories', '/api/categories').then(setCats) }, [])
  useEffect(() => { const t = setTimeout(() => setQQ(q), 300); return () => clearTimeout(t) }, [q])
  const cost = has('cost_view')
  return (
    <>
      <CrudPage key={qq} title="Products" url="/api/products" cache="products" fetchList={() => GET('/api/products' + qs({ q: qq, limit: 1000, active: 'all' }))}
                defaults={{ pack_qty: 12, sale_step: 0 }}
                extraHeader={<input className="search" placeholder="Search products on the server…" value={q} onChange={(e) => setQ(e.target.value)} />}
                columns={[{ key: 'sku', label: 'SKU' }, { key: 'barcode', label: 'Barcode' }, { key: 'name', label: 'Name' },
                  { key: 'category', label: 'Category' }, { key: 'pack_qty', label: 'Pairs/box', type: 'qty' },
                  { key: 'stock_qty', label: 'Stock', type: 'qty', sum: true }, { key: 'price_sell', label: 'Sell price', type: 'money' },
                  ...(cost ? [{ key: 'avg_cost', label: 'Avg cost', type: 'money', optional: true }] : []),
                  { key: 'active', label: '', render: (r) => (r.active ? '' : <Badge tone="red">inactive</Badge>) },
                  { key: 'lbl', label: '', render: (r) => <button className="icon" title="Barcode label" onClick={(e) => { e.stopPropagation(); setLabel(r) }}>▥</button> }]}
                fields={(v) => [
                  { key: 'sku', label: 'SKU', hint: v.id ? '' : 'Empty = automatic from the category prefix' },
                  { key: 'barcode', label: 'Barcode (EAN-13)', hint: v.id ? '' : 'Empty = automatic in-store barcode' },
                  { key: 'name', label: 'Name', wide: true },
                  { key: 'category_id', label: 'Category', type: 'select', options: cats.map((c) => [c.id, c.name]) },
                  { key: 'brand', label: 'Brand' }, { key: 'color', label: 'Colour' }, { key: 'size', label: 'Size range' },
                  { key: 'pack_qty', label: 'Pairs per box', type: 'number', hint: '0 = sold per pair only' },
                  { key: 'sale_step', label: 'Selling multiple', type: 'select', blank: false,
                    options: [[0, 'Automatic (6 or 5 from box size)'], [1, 'Free (any number of pairs)'], [6, '6 pairs'], [5, '5 pairs'], [12, '12 pairs']] },
                  { key: 'price_sell', label: 'Selling price / pair', type: 'number' },
                  { key: 'min_price', label: 'Minimum price / pair', type: 'number', hint: 'Selling below it shows a warning' },
                  ...(cost ? [{ key: 'price_buy', label: 'Last purchase price / pair', type: 'number' }] : []),
                  { key: 'min_stock', label: 'Minimum stock (pairs)', type: 'number' }, active]} />
      {label && (
        <Modal title="Barcode label" onClose={() => setLabel(null)} width={380}
               footer={<button className="primary" onClick={() => window.print()}>Print</button>}>
          <div className="label printable">
            <div className="label-name">{label.name}</div>
            <Barcode code={label.barcode} />
            <div className="label-price">{money(label.price_sell)}</div>
          </div>
        </Modal>
      )}
    </>
  )
}
