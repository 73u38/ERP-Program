import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { GET, qs } from '../api.js'
import { Badge, DataTable, Field, Loading, PageHeader, useAsync } from '../components/ui.jsx'
import { fmtDate, monthStart, today } from '../format.js'

export default function Invoices({ kind }) {
  const sales = kind === 'sales'
  const nav = useNavigate()
  const [f, setF] = useState({ from: monthStart(), to: today(), status: '', payment_type: '', open: '' })
  const st = useAsync(() => GET(`/api/${kind}` + qs(f)), [kind, JSON.stringify(f)])
  const cols = [
    { key: 'no', label: 'No.' },
    { key: 'date', label: 'Date', render: (r) => fmtDate(r.date) },
    { key: 'partner_name', label: sales ? 'Customer' : 'Supplier' },
    ...(sales ? [{ key: 'salesman_code', label: 'Sales' }] : [{ key: 'supplier_inv_no', label: 'Supplier inv.' }]),
    { key: 'payment_type', label: 'Payment', render: (r) => <Badge tone={r.payment_type === 'CASH' ? 'green' : 'blue'}>{r.payment_type}</Badge> },
    { key: 'due_date', label: 'Due', render: (r) => fmtDate(r.due_date) },
    { key: 'total', label: 'Total', type: 'money', sum: true },
    { key: 'balance', label: 'Balance', type: 'money', sum: true },
    { key: 'status', label: 'Status', render: (r) => r.status === 'VOID' ? <Badge tone="red">VOID</Badge> : r.edit_count ? <Badge tone="amber">edited</Badge> : '' },
    { key: 'username', label: 'User' },
  ]
  return (
    <>
      <PageHeader title={sales ? 'Sales Invoices' : 'Purchase Invoices'}>
        <Link className="btn primary" to={sales ? '/pos' : '/purchase/new'}>{sales ? '+ New sale' : '+ New purchase'}</Link>
      </PageHeader>
      <div className="filters card">
        <Field label="From"><input type="date" value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} /></Field>
        <Field label="To"><input type="date" value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} /></Field>
        <Field label="Payment">
          <select value={f.payment_type} onChange={(e) => setF({ ...f, payment_type: e.target.value })}>
            <option value="">All</option><option value="CASH">Cash</option><option value="CREDIT">Credit</option>
          </select>
        </Field>
        <Field label="Status">
          <select value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })}>
            <option value="">All</option><option value="POSTED">Posted</option><option value="VOID">Void</option>
          </select>
        </Field>
        <label className="check"><input type="checkbox" checked={f.open === '1'} onChange={(e) => setF({ ...f, open: e.target.checked ? '1' : '' })} />Unpaid only</label>
      </div>
      <Loading state={st}>
        <div className="card">
          <DataTable columns={cols} rows={st.data || []} csv={`${kind}.csv`} onRow={(r) => nav(`/invoice/${kind}/${r.id}`)}
                     rowClass={(r) => (r.status === 'VOID' ? 'void' : '')} />
        </div>
      </Loading>
    </>
  )
}
