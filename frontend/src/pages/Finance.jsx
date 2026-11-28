import { useEffect, useState } from 'react'
import { GET, POST, PUT, clearCache, lookup, qs } from '../api.js'
import { Badge, DataTable, Field, Form, Loading, Modal, PageHeader, SearchSelect, Tabs, useAsync, useToast } from '../components/ui.jsx'
import { fmtDate, money, monthStart, today } from '../format.js'
import { useAuth } from '../App.jsx'

const useBooks = () => {
  const [b, setB] = useState([])
  useEffect(() => { lookup('cashbooks', '/api/cashbooks').then((x) => setB(x.filter((y) => y.active))) }, [])
  return b
}

// ---------------------------------------------------------------- receipts & payments
function SettlementForm({ kind, onClose, onSaved }) {
  const toast = useToast()
  const books = useBooks()
  const [partners, setPartners] = useState([])
  const [h, setH] = useState({ partner_id: '', cash_book_id: '', date: today(), reference: '', note: '' })
  const [docs, setDocs] = useState([])
  useEffect(() => { lookup(kind === 'AR' ? 'customers' : 'suppliers', kind === 'AR' ? '/api/customers' : '/api/suppliers').then(setPartners) }, [kind])
  useEffect(() => {
    if (!h.partner_id) return setDocs([])
    GET('/api/open-docs' + qs({ kind, partner_id: h.partner_id })).then((d) => setDocs(d.map((x) => ({ ...x, amount: '' }))))
  }, [h.partner_id, kind])
  const total = docs.reduce((s, d) => s + (Number(d.amount) || 0), 0)
  const save = async () => {
    try {
      const r = await POST('/api/settlements', { kind, ...h, lines: docs.filter((d) => Number(d.amount) > 0).map((d) => ({ doc_id: d.id, amount: d.amount })) })
      toast(`Saved ${r.no} — ${money(r.total)}`)
      clearCache(kind === 'AR' ? 'customers' : 'suppliers')
      onSaved()
    } catch (e) { toast(e.message, 'error') }
  }
  return (
    <Modal title={kind === 'AR' ? 'Customer receipt' : 'Supplier payment'} onClose={onClose} width={820}
           footer={<><span className="muted">Total {money(total)}</span><button className="primary" onClick={save}>Save</button></>}>
      <div className="form-grid">
        <Field label={kind === 'AR' ? 'Customer' : 'Supplier'}>
          <SearchSelect options={partners.filter((p) => p.balance > 0).map((p) => ({ value: String(p.id), label: p.name, code: p.code, extra: money(p.balance) }))}
                        value={h.partner_id} onChange={(v) => setH({ ...h, partner_id: v })} />
        </Field>
        <Field label={kind === 'AR' ? 'Received into' : 'Paid from'}>
          <select value={h.cash_book_id} onChange={(e) => setH({ ...h, cash_book_id: e.target.value })}>
            <option value="">—</option>{books.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
          </select>
        </Field>
        <Field label="Date"><input type="date" value={h.date} onChange={(e) => setH({ ...h, date: e.target.value })} /></Field>
        <Field label="Reference (transfer / giro no.)"><input value={h.reference} onChange={(e) => setH({ ...h, reference: e.target.value })} /></Field>
      </div>
      <table className="grid">
        <thead><tr><th>Invoice</th><th>Date</th><th>Due</th><th className="r">Balance</th><th className="r">Pay</th><th /></tr></thead>
        <tbody>
          {docs.map((d, i) => (
            <tr key={d.id}>
              <td>{d.no}</td><td>{fmtDate(d.date)}</td><td>{fmtDate(d.due_date)}</td><td className="r">{money(d.balance)}</td>
              <td className="r"><input type="number" className="price" value={d.amount}
                                       onChange={(e) => { const n = [...docs]; n[i] = { ...d, amount: e.target.value }; setDocs(n) }} /></td>
              <td><button className="ghost small" onClick={() => { const n = [...docs]; n[i] = { ...d, amount: d.balance }; setDocs(n) }}>Full</button></td>
            </tr>
          ))}
          {!docs.length && <tr><td colSpan={6} className="muted center">{h.partner_id ? 'No open invoices' : 'Choose a partner'}</td></tr>}
        </tbody>
      </table>
    </Modal>
  )
}

export function Settlements() {
  const toast = useToast()
  const [kind, setKind] = useState('AR')
  const [form, setForm] = useState(false)
  const st = useAsync(() => GET('/api/settlements' + qs({ kind })), [kind])
  const voidIt = async (r) => {
    if (!window.confirm(`Void ${r.no}? The invoices become unpaid again.`)) return
    try { await POST(`/api/settlements/${r.id}/void`); st.reload() } catch (e) { toast(e.message, 'error') }
  }
  return (
    <>
      <PageHeader title="Receipts & Payments">
        <button className="primary" onClick={() => setForm(true)}>+ {kind === 'AR' ? 'New customer receipt' : 'New supplier payment'}</button>
      </PageHeader>
      <Tabs tabs={[['AR', 'Customer receipts'], ['AP', 'Supplier payments']]} value={kind} onChange={setKind} />
      <Loading state={st}>
        <div className="card">
          <DataTable rows={st.data || []} csv="settlements.csv" rowClass={(r) => (r.status === 'VOID' ? 'void' : '')}
                     columns={[{ key: 'no', label: 'No.' }, { key: 'date', label: 'Date', render: (r) => fmtDate(r.date) },
                       { key: 'partner_name', label: kind === 'AR' ? 'Customer' : 'Supplier' }, { key: 'cash_book', label: 'Book' },
                       { key: 'docs', label: 'Invoices' }, { key: 'reference', label: 'Reference' }, { key: 'total', label: 'Amount', type: 'money', sum: true },
                       { key: 'act', label: '', render: (r) => r.status === 'VOID' ? <Badge tone="red">VOID</Badge>
                         : <button className="ghost small" onClick={() => voidIt(r)}>Void</button> }]} />
        </div>
      </Loading>
      {form && <SettlementForm kind={kind} onClose={() => setForm(false)} onSaved={() => { setForm(false); st.reload() }} />}
    </>
  )
}

// ---------------------------------------------------------------- cash & bank
export function CashBank() {
  const toast = useToast()
  const [f, setF] = useState({ from: monthStart(), to: today(), cash_book_id: '' })
  const [entry, setEntry] = useState(null)
  const [book, setBook] = useState(null)
  const [accounts, setAccounts] = useState([])
  const books = useAsync(() => GET('/api/cashbooks'))
  const st = useAsync(() => GET('/api/cash' + qs(f)), [JSON.stringify(f)])
  useEffect(() => { lookup('accounts', '/api/accounts').then((a) => setAccounts(a.filter((x) => !x.is_header && x.active))) }, [])
  const act = (books.data || []).filter((b) => b.active)
  const save = async () => {
    try { const r = await POST('/api/cash', entry); toast(`Saved ${r.no}`); setEntry(null); st.reload(); books.reload() } catch (e) { toast(e.message, 'error') }
  }
  const saveBook = async () => {
    try {
      if (book.id) await PUT(`/api/cashbooks/${book.id}`, book); else await POST('/api/cashbooks', book)
      clearCache('cashbooks'); clearCache('accounts'); setBook(null); books.reload()
    } catch (e) { toast(e.message, 'error') }
  }
  const voidIt = async (r) => {
    if (!window.confirm(`Void ${r.no}?`)) return
    try { await POST(`/api/cash/${r.id}/void`); st.reload(); books.reload() } catch (e) { toast(e.message, 'error') }
  }
  const bookOpts = act.map((b) => [b.id, b.name])
  return (
    <>
      <PageHeader title="Cash & Bank">
        <button className="ghost" onClick={() => setBook({ type: 'BANK', active: 1 })}>+ Cash/bank book</button>
        <button className="primary" onClick={() => setEntry({ kind: 'OUT', date: today(), cash_book_id: act[0]?.id || '' })}>+ New entry</button>
      </PageHeader>
      <div className="books">
        {act.map((b) => (
          <div key={b.id} className={`book click ${String(f.cash_book_id) === String(b.id) ? 'sel' : ''}`}
               onClick={() => setF({ ...f, cash_book_id: String(f.cash_book_id) === String(b.id) ? '' : b.id })}>
            <small>{b.type} · {b.account_code}</small><b>{b.name}</b><span>{money(b.balance)}</span>
            <button className="icon" onClick={(e) => { e.stopPropagation(); setBook({ ...b }) }}>✏</button>
          </div>
        ))}
      </div>
      <div className="filters card">
        <Field label="From"><input type="date" value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} /></Field>
        <Field label="To"><input type="date" value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} /></Field>
      </div>
      <Loading state={st}>
        <div className="card">
          <DataTable rows={st.data || []} csv="cash.csv" rowClass={(r) => (r.status === 'VOID' ? 'void' : '')}
                     columns={[{ key: 'no', label: 'No.' }, { key: 'date', label: 'Date', render: (r) => fmtDate(r.date) },
                       { key: 'kind', label: 'Kind', render: (r) => <Badge tone={r.kind === 'IN' ? 'green' : r.kind === 'OUT' ? 'red' : 'blue'}>{r.kind}</Badge> },
                       { key: 'cash_book', label: 'Book' }, { key: 'account_name', label: 'Account / to', render: (r) => r.to_cash_book || `${r.account_code || ''} ${r.account_name || ''}` },
                       { key: 'description', label: 'Description' }, { key: 'amount', label: 'Amount', type: 'money', sum: true },
                       { key: 'act', label: '', render: (r) => r.status === 'VOID' ? <Badge tone="red">VOID</Badge> : <button className="ghost small" onClick={() => voidIt(r)}>Void</button> }]} />
        </div>
      </Loading>
      {entry && (
        <Modal title="Cash / bank entry" onClose={() => setEntry(null)} footer={<button className="primary" onClick={save}>Save</button>}>
          <Form value={entry} onChange={setEntry} fields={[
            { key: 'kind', label: 'Kind', type: 'select', blank: false, options: [['IN', 'Money in'], ['OUT', 'Money out'], ['TRANSFER', 'Transfer between books']] },
            { key: 'date', label: 'Date', type: 'date' },
            { key: 'cash_book_id', label: entry.kind === 'TRANSFER' ? 'From book' : 'Book', type: 'select', options: bookOpts },
            entry.kind === 'TRANSFER' ? { key: 'to_cash_book_id', label: 'To book', type: 'select', options: bookOpts }
              : { key: 'counter_account_id', label: entry.kind === 'IN' ? 'Income / source account' : 'Expense account', type: 'select',
                  options: accounts.filter((a) => !['AR', 'AP', 'INVENTORY'].includes(a.system_key)).map((a) => [a.id, `${a.code} ${a.name}`]) },
            { key: 'amount', label: 'Amount', type: 'number' }, { key: 'description', label: 'Description', wide: true }]} />
        </Modal>
      )}
      {book && (
        <Modal title={book.id ? `Edit ${book.code}` : 'New cash/bank book'} onClose={() => setBook(null)} footer={<button className="primary" onClick={saveBook}>Save</button>}>
          <Form value={book} onChange={setBook} fields={[
            ...(book.id ? [] : [{ key: 'code', label: 'Code' }, { key: 'type', label: 'Type', type: 'select', blank: false, options: [['CASH', 'Cash'], ['BANK', 'Bank']] }]),
            { key: 'name', label: 'Name' }, { key: 'bank_name', label: 'Bank' }, { key: 'account_no', label: 'Account no.' },
            { key: 'account_holder', label: 'Account holder' }, ...(book.id ? [{ key: 'active', label: 'Active (close only when the balance is 0)', type: 'check' }] : [])]} />
          {!book.id && <p className="muted">A general-ledger account is created automatically.</p>}
        </Modal>
      )}
    </>
  )
}

// ---------------------------------------------------------------- journals
export function Journals() {
  const toast = useToast()
  const [f, setF] = useState({ from: monthStart(), to: today(), source: '', q: '' })
  const [open, setOpen] = useState(null)
  const [form, setForm] = useState(null)
  const [accounts, setAccounts] = useState([])
  useEffect(() => { lookup('accounts', '/api/accounts').then((a) => setAccounts(a.filter((x) => !x.is_header && x.active))) }, [])
  const st = useAsync(() => GET('/api/journals' + qs(f)), [JSON.stringify(f)])
  const tot = (form?.lines || []).reduce((s, l) => [s[0] + (Number(l.debit) || 0), s[1] + (Number(l.credit) || 0)], [0, 0])
  const save = async () => {
    try { const r = await POST('/api/journals', form); toast(`Saved ${r.no}`); setForm(null); st.reload() } catch (e) { toast(e.message, 'error') }
  }
  return (
    <>
      <PageHeader title="Journals">
        <button className="primary" onClick={() => setForm({ date: today(), description: '', lines: [{}, {}] })}>+ General journal</button>
      </PageHeader>
      <div className="filters card">
        <Field label="From"><input type="date" value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} /></Field>
        <Field label="To"><input type="date" value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} /></Field>
        <Field label="Source">
          <select value={f.source} onChange={(e) => setF({ ...f, source: e.target.value })}>
            <option value="">All</option>{['SALES', 'PURCHASE', 'AR_PAY', 'AP_PAY', 'CASH', 'RETURN', 'OPNAME', 'MANUAL', 'OPENING'].map((s) => <option key={s}>{s}</option>)}
          </select>
        </Field>
        <Field label="Search"><input value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} /></Field>
      </div>
      <Loading state={st}>
        <div className="card">
          <DataTable rows={(st.data || []).map((j) => ({ ...j, amount: j.lines.reduce((s, l) => s + l.debit, 0) }))} onRow={setOpen}
                     rowClass={(r) => (r.status === 'VOID' ? 'void' : '')}
                     columns={[{ key: 'no', label: 'No.' }, { key: 'date', label: 'Date', render: (r) => fmtDate(r.date) }, { key: 'source', label: 'Source' },
                       { key: 'description', label: 'Description' }, { key: 'amount', label: 'Amount', type: 'money' }, { key: 'status', label: 'Status' }]} />
        </div>
      </Loading>
      {open && (
        <Modal title={`Journal ${open.no}`} onClose={() => setOpen(null)} width={720}
               footer={open.source === 'MANUAL' && open.status === 'POSTED' &&
                 <button className="danger" onClick={async () => { try { await POST(`/api/journals/${open.id}/void`); setOpen(null); st.reload() } catch (e) { toast(e.message, 'error') } }}>Void</button>}>
          <p>{fmtDate(open.date)} · {open.description}</p>
          <table className="grid">
            <thead><tr><th>Account</th><th>Memo</th><th className="r">Debit</th><th className="r">Credit</th></tr></thead>
            <tbody>{open.lines.map((l) => <tr key={l.id}><td>{l.code} {l.name}</td><td>{l.memo}</td><td className="r">{money(l.debit)}</td><td className="r">{money(l.credit)}</td></tr>)}</tbody>
          </table>
        </Modal>
      )}
      {form && (
        <Modal title="General journal" onClose={() => setForm(null)} width={820}
               footer={<><span className={Math.abs(tot[0] - tot[1]) > 0.005 ? 'neg' : 'muted'}>Debit {money(tot[0])} · Credit {money(tot[1])}</span>
                 <button className="primary" onClick={save}>Post</button></>}>
          <div className="form-grid">
            <Field label="Date"><input type="date" value={form.date} onChange={(e) => setForm({ ...form, date: e.target.value })} /></Field>
            <Field label="Description" wide><input value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></Field>
          </div>
          <table className="grid">
            <thead><tr><th>Account</th><th>Memo</th><th className="r">Debit</th><th className="r">Credit</th></tr></thead>
            <tbody>
              {form.lines.map((l, i) => {
                const set = (k, v) => { const lines = [...form.lines]; lines[i] = { ...l, [k]: v }; setForm({ ...form, lines }) }
                return (
                  <tr key={i}>
                    <td><select value={l.account_id || ''} onChange={(e) => set('account_id', e.target.value)}>
                      <option value="">—</option>{accounts.map((a) => <option key={a.id} value={a.id}>{a.code} {a.name}</option>)}</select></td>
                    <td><input value={l.memo || ''} onChange={(e) => set('memo', e.target.value)} /></td>
                    <td><input type="number" className="price" value={l.debit || ''} onChange={(e) => set('debit', e.target.value)} /></td>
                    <td><input type="number" className="price" value={l.credit || ''} onChange={(e) => set('credit', e.target.value)} /></td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          <button className="ghost small" onClick={() => setForm({ ...form, lines: [...form.lines, {}] })}>+ line</button>
        </Modal>
      )}
    </>
  )
}

// ---------------------------------------------------------------- chart of accounts & periods
const TYPES = ['ASSET', 'LIABILITY', 'EQUITY', 'REVENUE', 'COGS', 'EXPENSE', 'OTHER_INCOME', 'OTHER_EXPENSE']

export function Accounts() {
  const toast = useToast()
  const [edit, setEdit] = useState(null)
  const st = useAsync(() => GET('/api/accounts'))
  const save = async () => {
    try {
      if (edit.id) await PUT(`/api/accounts/${edit.id}`, edit); else await POST('/api/accounts', edit)
      clearCache('accounts'); setEdit(null); st.reload()
    } catch (e) { toast(e.message, 'error') }
  }
  return (
    <>
      <PageHeader title="Chart of Accounts"><button className="primary" onClick={() => setEdit({ type: 'EXPENSE', active: 1 })}>+ Account</button></PageHeader>
      <Loading state={st}>
        <div className="card">
          <DataTable rows={st.data || []} onRow={(r) => setEdit({ ...r })} csv="accounts.csv" maxRows={500}
                     rowClass={(r) => (r.is_header ? 'header-row' : '')}
                     columns={[{ key: 'code', label: 'Code' }, { key: 'name', label: 'Name' }, { key: 'type', label: 'Type' },
                       { key: 'system_key', label: 'System' }, { key: 'balance', label: 'Balance (Dr − Cr)', type: 'money' }]} />
        </div>
      </Loading>
      {edit && (
        <Modal title={edit.id ? `Account ${edit.code}` : 'New account'} onClose={() => setEdit(null)} footer={<button className="primary" onClick={save}>Save</button>}>
          <Form value={edit} onChange={setEdit} fields={[{ key: 'code', label: 'Code' }, { key: 'name', label: 'Name' },
            { key: 'type', label: 'Type', type: 'select', blank: false, options: TYPES.map((t) => [t, t]) },
            { key: 'is_header', label: 'Header (no postings)', type: 'check' }, { key: 'active', label: 'Active', type: 'check' }]} />
        </Modal>
      )}
    </>
  )
}

export function Periods() {
  const toast = useToast()
  const { has } = useAuth()
  const st = useAsync(() => GET('/api/periods'))
  const act = async (p, what) => {
    if (!window.confirm(`${what === 'close' ? 'Close' : 'Re-open'} ${String(p.month).padStart(2, '0')}/${p.year}?`)) return
    try { await POST(`/api/periods/${p.id}/${what}`); st.reload() } catch (e) { toast(e.message, 'error') }
  }
  return (
    <>
      <PageHeader title="Accounting Periods" sub="A closed month rejects every new or changed transaction" />
      <Loading state={st}>
        <div className="card">
          <DataTable rows={st.data || []}
                     columns={[{ key: 'p', label: 'Period', render: (r) => `${String(r.month).padStart(2, '0')}/${r.year}` },
                       { key: 'status', label: 'Status', render: (r) => <Badge tone={r.status === 'OPEN' ? 'green' : 'gray'}>{r.status}</Badge> },
                       { key: 'closed_by_name', label: 'Closed by' }, { key: 'closed_at', label: 'Closed at' },
                       { key: 'act', label: '', render: (r) => r.status === 'OPEN' ? <button className="ghost small" onClick={() => act(r, 'close')}>Close</button>
                         : has('period_open') && <button className="ghost small" onClick={() => act(r, 'open')}>Re-open</button> }]} />
        </div>
      </Loading>
    </>
  )
}
