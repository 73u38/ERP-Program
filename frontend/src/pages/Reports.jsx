import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { GET, lookup, qs } from '../api.js'
import { DataTable, Field, Loading, PageHeader, Stat, useAsync } from '../components/ui.jsx'
import { fmtDate, money, monthStart, today } from '../format.js'
import { useAuth } from '../App.jsx'
import { Stock } from './Inventory.jsx'

export const REPORTS = [
  { key: 'sales', title: 'Sales report', perms: ['rpt_sales'] },
  { key: 'purchases', title: 'Purchase report', perms: ['rpt_purchases'] },
  { key: 'stock', title: 'Stock & valuation', perms: ['rpt_stock'] },
  { key: 'cash-summary', title: 'Cash & bank summary', perms: ['rpt_cash'] },
  { key: 'cashbook', title: 'Cash book', perms: ['rpt_cash'] },
  { key: 'aging-ar', title: 'Receivables aging', perms: ['rpt_receivables'] },
  { key: 'due-ar', title: 'Receivables due', perms: ['rpt_receivables'] },
  { key: 'aging-ap', title: 'Payables aging', perms: ['rpt_payables'] },
  { key: 'due-ap', title: 'Payables due', perms: ['rpt_payables'] },
  { key: 'ledger', title: 'General ledger', perms: ['rpt_ledger'] },
  { key: 'trial-balance', title: 'Trial balance', perms: ['rpt_ledger'] },
  { key: 'pl', title: 'Profit & loss', perms: ['rpt_pl'] },
  { key: 'bs', title: 'Balance sheet', perms: ['rpt_bs'] },
]

const Range = ({ f, setF }) => (
  <>
    <Field label="From"><input type="date" value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} /></Field>
    <Field label="To"><input type="date" value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} /></Field>
  </>
)

function SalesReport() {
  const [f, setF] = useState({ from: monthStart(), to: today(), group: 'invoice' })
  const st = useAsync(() => GET('/api/reports/sales' + qs(f)), [JSON.stringify(f)])
  const cols = f.group === 'product'
    ? [{ key: 'sku', label: 'SKU' }, { key: 'name', label: 'Product' }, { key: 'qty', label: 'Pairs', type: 'qty', sum: true },
      { key: 'amount', label: 'Amount', type: 'money', sum: true }, { key: 'cogs', label: 'COGS', type: 'money', sum: true, optional: true },
      { key: 'margin', label: 'Margin', type: 'money', sum: true, optional: true }]
    : [{ key: 'label', label: { invoice: 'Invoice', day: 'Date', customer: 'Customer', salesman: 'Salesman' }[f.group],
      render: (r) => (f.group === 'day' ? fmtDate(r.label) : r.label) },
    ...(f.group === 'invoice' ? [{ key: 'date', label: 'Date', render: (r) => fmtDate(r.date) }, { key: 'customer', label: 'Customer' },
      { key: 'salesman', label: 'Sales' }, { key: 'payment_type', label: 'Pay' }] : [{ key: 'invoices', label: 'Invoices', type: 'qty', sum: true }]),
    { key: 'gross', label: 'Gross', type: 'money', sum: true }, { key: 'discount', label: 'Discount', type: 'money', sum: true },
    { key: 'net', label: 'Net', type: 'money', sum: true }, { key: 'total', label: 'Total', type: 'money', sum: true },
    { key: 'margin', label: 'Gross profit', type: 'money', sum: true, optional: true },
    ...(f.group === 'salesman' ? [{ key: 'commission', label: 'Commission', type: 'money', sum: true }] : [])]
  return (
    <>
      <div className="filters card">
        <Range f={f} setF={setF} />
        <Field label="Group by">
          <select value={f.group} onChange={(e) => setF({ ...f, group: e.target.value })}>
            <option value="invoice">Invoice</option><option value="day">Day</option><option value="customer">Customer</option>
            <option value="salesman">Salesman (commission)</option><option value="product">Product</option>
          </select>
        </Field>
      </div>
      <Loading state={st}><div className="card"><DataTable key={f.group} columns={cols} rows={st.data?.rows || []} csv="sales-report.csv" /></div></Loading>
    </>
  )
}

function PurchaseReport() {
  const [f, setF] = useState({ from: monthStart(), to: today(), group: 'invoice' })
  const st = useAsync(() => GET('/api/reports/purchases' + qs(f)), [JSON.stringify(f)])
  const cols = f.group === 'product'
    ? [{ key: 'sku', label: 'SKU' }, { key: 'name', label: 'Product' }, { key: 'qty', label: 'Pairs', type: 'qty', sum: true },
      { key: 'amount', label: 'Amount', type: 'money', sum: true }]
    : f.group === 'supplier'
      ? [{ key: 'label', label: 'Supplier' }, { key: 'invoices', label: 'Invoices', type: 'qty', sum: true }, { key: 'gross', label: 'Gross', type: 'money', sum: true },
        { key: 'discount', label: 'Discount', type: 'money', sum: true }, { key: 'total', label: 'Total', type: 'money', sum: true }, { key: 'balance', label: 'Unpaid', type: 'money', sum: true }]
      : [{ key: 'label', label: 'Invoice' }, { key: 'date', label: 'Date', render: (r) => fmtDate(r.date) }, { key: 'supplier', label: 'Supplier' },
        { key: 'supplier_inv_no', label: 'Supplier inv.' }, { key: 'payment_type', label: 'Pay' }, { key: 'gross', label: 'Gross', type: 'money', sum: true },
        { key: 'discount', label: 'Discount', type: 'money', sum: true }, { key: 'total', label: 'Total', type: 'money', sum: true }, { key: 'balance', label: 'Unpaid', type: 'money', sum: true }]
  return (
    <>
      <div className="filters card">
        <Range f={f} setF={setF} />
        <Field label="Group by">
          <select value={f.group} onChange={(e) => setF({ ...f, group: e.target.value })}>
            <option value="invoice">Invoice</option><option value="supplier">Supplier</option><option value="product">Product</option>
          </select>
        </Field>
      </div>
      <Loading state={st}><div className="card"><DataTable key={f.group} columns={cols} rows={st.data?.rows || []} csv="purchase-report.csv" /></div></Loading>
    </>
  )
}

function CashSummary() {
  const [f, setF] = useState({ from: monthStart(), to: today() })
  const st = useAsync(() => GET('/api/reports/cash-summary' + qs(f)), [f.from, f.to])
  return (
    <>
      <div className="filters card"><Range f={f} setF={setF} /></div>
      <Loading state={st}><div className="card"><DataTable rows={st.data || []} columns={[{ key: 'code', label: 'Code' }, { key: 'name', label: 'Book' },
        { key: 'type', label: 'Type' }, { key: 'opening', label: 'Opening', type: 'money', sum: true }, { key: 'cash_in', label: 'In', type: 'money', sum: true },
        { key: 'cash_out', label: 'Out', type: 'money', sum: true }, { key: 'closing', label: 'Closing', type: 'money', sum: true }]} /></div></Loading>
    </>
  )
}

function LedgerView({ data }) {
  return (
    <div className="card">
      <div className="muted pad">Opening balance <b>{money(data.opening)}</b> · debit {money(data.debit)} · credit {money(data.credit)} · closing <b>{money(data.closing)}</b></div>
      <DataTable rows={data.lines} csv="ledger.csv" columns={[{ key: 'date', label: 'Date', render: (r) => fmtDate(r.date) }, { key: 'no', label: 'No.' },
        { key: 'source', label: 'Source' }, { key: 'description', label: 'Description', render: (r) => r.memo ? `${r.description} — ${r.memo}` : r.description },
        { key: 'debit', label: 'Debit', type: 'money', sum: true }, { key: 'credit', label: 'Credit', type: 'money', sum: true },
        { key: 'balance', label: 'Balance', type: 'money' }]} footer />
    </div>
  )
}

function CashBook() {
  const [books, setBooks] = useState([])
  const [f, setF] = useState({ from: monthStart(), to: today(), cash_book_id: '' })
  useEffect(() => { lookup('cashbooks', '/api/cashbooks').then((b) => { setBooks(b); setF((x) => ({ ...x, cash_book_id: x.cash_book_id || b[0]?.id })) }) }, [])
  const st = useAsync(() => (f.cash_book_id ? GET('/api/reports/cashbook' + qs(f)) : Promise.resolve(null)), [JSON.stringify(f)])
  return (
    <>
      <div className="filters card">
        <Field label="Book"><select value={f.cash_book_id} onChange={(e) => setF({ ...f, cash_book_id: e.target.value })}>
          {books.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></Field>
        <Range f={f} setF={setF} />
      </div>
      <Loading state={st}>{st.data && <LedgerView data={st.data} />}</Loading>
    </>
  )
}

function Ledger() {
  const [accounts, setAccounts] = useState([])
  const [f, setF] = useState({ from: monthStart(), to: today(), account_id: '' })
  useEffect(() => { lookup('accounts', '/api/accounts').then((a) => setAccounts(a.filter((x) => !x.is_header))) }, [])
  const st = useAsync(() => (f.account_id ? GET('/api/reports/ledger' + qs(f)) : Promise.resolve(null)), [JSON.stringify(f)])
  return (
    <>
      <div className="filters card">
        <Field label="Account"><select value={f.account_id} onChange={(e) => setF({ ...f, account_id: e.target.value })}>
          <option value="">Choose…</option>{accounts.map((a) => <option key={a.id} value={a.id}>{a.code} {a.name}</option>)}</select></Field>
        <Range f={f} setF={setF} />
      </div>
      <Loading state={st}>{st.data ? <LedgerView data={st.data} /> : <div className="muted pad">Choose an account.</div>}</Loading>
    </>
  )
}

function Aging({ kind }) {
  const [asOf, setAsOf] = useState(today())
  const st = useAsync(() => GET('/api/reports/aging' + qs({ kind, as_of: asOf })), [kind, asOf])
  return (
    <>
      <div className="filters card"><Field label="As of"><input type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} /></Field></div>
      <Loading state={st}><div className="card"><DataTable rows={st.data?.rows || []} csv={`aging-${kind}.csv`} columns={[
        { key: 'code', label: 'Code' }, { key: 'name', label: kind === 'AR' ? 'Customer' : 'Supplier' }, { key: 'city', label: 'City' },
        { key: 'docs', label: 'Invoices', type: 'qty', sum: true }, { key: 'current', label: 'Not due', type: 'money', sum: true },
        { key: 'd1_30', label: '1–30 days', type: 'money', sum: true }, { key: 'd31_60', label: '31–60', type: 'money', sum: true },
        { key: 'd61_90', label: '61–90', type: 'money', sum: true }, { key: 'd90', label: '> 90', type: 'money', sum: true },
        { key: 'total', label: 'Total', type: 'money', sum: true }]} /></div></Loading>
    </>
  )
}

function Due({ kind }) {
  const [f, setF] = useState({ from: today(), to: '', overdue: '' })
  const [sort, setSort] = useState('code')
  const st = useAsync(() => GET('/api/reports/due' + qs({ kind, ...f })), [kind, JSON.stringify(f)])
  const parts = [...(st.data?.partners || [])].sort((a, b) => ({
    code: () => a.code.localeCompare(b.code, undefined, { numeric: true }), name: () => a.name.localeCompare(b.name),
    nearest: () => a.nearest.localeCompare(b.nearest), balance: () => b.balance - a.balance, latest: () => b.latest - a.latest,
  })[sort]())
  return (
    <>
      <div className="filters card">
        <Field label="Due from"><input type="date" value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} /></Field>
        <Field label="Due to"><input type="date" value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} /></Field>
        <label className="check"><input type="checkbox" checked={f.overdue === '1'} onChange={(e) => setF({ ...f, overdue: e.target.checked ? '1' : '' })} />Overdue only</label>
        <Field label="Sort">
          <select value={sort} onChange={(e) => setSort(e.target.value)}>
            <option value="code">Code</option><option value="name">Name</option><option value="nearest">Nearest due date</option>
            <option value="balance">Largest balance</option><option value="latest">Most overdue</option>
          </select>
        </Field>
      </div>
      <Loading state={st}>
        {st.data && (
          <>
            <div className="stats"><Stat label="Balance" value={money(st.data.balance)} /><Stat label="Overdue / due today" value={money(st.data.overdue)} tone="warn" /></div>
            {parts.map((p) => (
              <div key={p.partner_id} className="card">
                <div className={`card-head ${p.overdue > 0 ? 'neg' : ''}`}><h3>{p.code} — {p.name} <small className="muted">{p.city}</small></h3>
                  <b>{money(p.balance)}</b></div>
                <table className="grid">
                  <thead><tr><th>Invoice</th><th>Date</th><th>Due</th><th>Status</th>{kind === 'AR' && <th>Sales</th>}<th className="r">Total</th><th className="r">Balance</th></tr></thead>
                  <tbody>
                    {p.docs.map((d) => (
                      <tr key={d.id} className={d.days <= 0 ? 'neg strong' : ''}>
                        <td>{d.no}</td><td>{fmtDate(d.date)}</td><td>{fmtDate(d.due_date)}</td><td>{d.status}</td>{kind === 'AR' && <td>{d.salesman_code}</td>}
                        <td className="r">{money(d.total)}</td><td className="r">{money(d.balance)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ))}
            {!parts.length && <div className="muted pad">Nothing due in this range.</div>}
          </>
        )}
      </Loading>
    </>
  )
}

function TrialBalance() {
  const [to, setTo] = useState(today())
  const st = useAsync(() => GET('/api/reports/trial-balance' + qs({ to })), [to])
  return (
    <>
      <div className="filters card"><Field label="As of"><input type="date" value={to} onChange={(e) => setTo(e.target.value)} /></Field></div>
      <Loading state={st}><div className="card"><DataTable rows={st.data?.rows || []} csv="trial-balance.csv" maxRows={500} columns={[
        { key: 'code', label: 'Code' }, { key: 'name', label: 'Account' }, { key: 'type', label: 'Type' },
        { key: 'dr', label: 'Debit', type: 'money', sum: true }, { key: 'cr', label: 'Credit', type: 'money', sum: true }]} /></div></Loading>
    </>
  )
}

const Section = ({ title, rows, total, neg }) => (
  <>
    <tr className="sec"><td colSpan={2}>{title}</td></tr>
    {rows.map((r) => <tr key={r.code + r.name}><td className="indent">{r.code} {r.name}</td><td className="r">{money(neg ? -r.balance : r.balance)}</td></tr>)}
    <tr className="subtotal"><td>Total {title.toLowerCase()}</td><td className="r">{money(total)}</td></tr>
  </>
)

function PL() {
  const [f, setF] = useState({ from: today().slice(0, 4) + '-01-01', to: today() })
  const st = useAsync(() => GET('/api/reports/pl' + qs(f)), [f.from, f.to])
  const d = st.data
  return (
    <>
      <div className="filters card"><Range f={f} setF={setF} /></div>
      <Loading state={st}>
        {d && (
          <div className="card statement">
            <table className="grid">
              <tbody>
                <Section title="Revenue" rows={d.sections.REVENUE} total={d.totals.REVENUE} />
                <Section title="Cost of goods sold" rows={d.sections.COGS} total={d.totals.COGS} />
                <tr className="grand"><td>Gross profit</td><td className="r">{money(d.gross_profit)}</td></tr>
                <Section title="Operating expenses" rows={d.sections.EXPENSE} total={d.totals.EXPENSE} />
                <tr className="grand"><td>Operating profit</td><td className="r">{money(d.operating_profit)}</td></tr>
                {d.sections.OTHER_INCOME.length > 0 && <Section title="Other income" rows={d.sections.OTHER_INCOME} total={d.totals.OTHER_INCOME} />}
                {d.sections.OTHER_EXPENSE.length > 0 && <Section title="Other expenses" rows={d.sections.OTHER_EXPENSE} total={d.totals.OTHER_EXPENSE} />}
                <tr className="grand big"><td>Net profit</td><td className="r">{money(d.net_profit)}</td></tr>
              </tbody>
            </table>
          </div>
        )}
      </Loading>
    </>
  )
}

function BS() {
  const [asOf, setAsOf] = useState(today())
  const st = useAsync(() => GET('/api/reports/bs' + qs({ as_of: asOf })), [asOf])
  const d = st.data
  return (
    <>
      <div className="filters card"><Field label="As of"><input type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} /></Field></div>
      <Loading state={st}>
        {d && (
          <div className="cols">
            <div className="card statement grow"><table className="grid"><tbody>
              <Section title="Assets" rows={d.assets} total={d.total_assets} />
            </tbody></table></div>
            <div className="card statement grow"><table className="grid"><tbody>
              <Section title="Liabilities" rows={d.liabilities} total={d.total_liabilities} />
              <Section title="Equity" rows={d.equity} total={d.total_equity} />
              <tr className="grand"><td>Liabilities + equity</td><td className="r">{money(d.total_liabilities + d.total_equity)}</td></tr>
            </tbody></table>
            <div className={d.balanced ? 'ok-note' : 'alert error'}>{d.balanced ? '✔ Balanced' : 'Not balanced!'}</div></div>
          </div>
        )}
      </Loading>
    </>
  )
}

const VIEWS = {
  sales: SalesReport, purchases: PurchaseReport, stock: Stock, 'cash-summary': CashSummary, cashbook: CashBook,
  'aging-ar': () => <Aging kind="AR" />, 'aging-ap': () => <Aging kind="AP" />, 'due-ar': () => <Due kind="AR" />,
  'due-ap': () => <Due kind="AP" />, ledger: Ledger, 'trial-balance': TrialBalance, pl: PL, bs: BS,
}

export default function Reports() {
  const { name } = useParams()
  const { has } = useAuth()
  const r = REPORTS.find((x) => x.key === name)
  if (!r) return <div className="alert error">Unknown report</div>
  if (!has(...r.perms)) return <div className="alert error">You do not have access to this report.</div>
  const View = VIEWS[name]
  if (name === 'stock') return <View />
  return (
    <>
      <PageHeader title={r.title} />
      <View key={name} />
    </>
  )
}
