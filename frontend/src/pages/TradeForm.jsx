import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { GET, POST, PUT, lookup, qs } from '../api.js'
import { Field, Modal, PageHeader, SearchSelect, useToast } from '../components/ui.jsx'
import { addDays, money, qty as fq, today } from '../format.js'
import { useAuth } from '../App.jsx'

const r2 = (v) => Math.round((Number(v) || 0) * 100) / 100
const step = (p) => (p.sale_step > 0 ? p.sale_step : p.pack_qty > 0 && p.pack_qty % 5 === 0 && p.pack_qty % 6 !== 0 ? 5 : 6)

// Same maths as backend core.calc_document (3-tier line discount, cash discount, VAT).
export function calc(lines, cashPct, cashAmt, vatPct) {
  let gross = 0, sub = 0
  const out = lines.map((l) => {
    const net = l.price * (1 - (l.disc1 || 0) / 100) * (1 - (l.disc2 || 0) / 100) * (1 - (l.disc3 || 0) / 100)
    const amount = r2(net * l.qty)
    gross += l.qty * l.price
    sub += amount
    return { ...l, net, amount }
  })
  sub = r2(sub)
  const cash = cashPct > 0 ? r2((sub * cashPct) / 100) : r2(cashAmt)
  const dpp = r2(sub - cash)
  const vat = r2((dpp * (vatPct || 0)) / 100)
  return { lines: out, gross: r2(gross), sub, cash, dpp, vat, total: r2(dpp + vat) }
}

function ProductPicker({ onPick, onClose }) {
  const [q, setQ] = useState('')
  const [list, setList] = useState([])
  const [hi, setHi] = useState(0)
  useEffect(() => {
    const t = setTimeout(() => GET('/api/products' + qs({ q, limit: 60 })).then((r) => { setList(r.rows); setHi(0) }), 150)
    return () => clearTimeout(t)
  }, [q])
  const key = (e) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); setHi((h) => Math.min(h + 1, list.length - 1)) }
    if (e.key === 'ArrowUp') { e.preventDefault(); setHi((h) => Math.max(h - 1, 0)) }
    if (e.key === 'Enter' && list[hi]) { e.preventDefault(); onPick(list[hi]) }
  }
  return (
    <Modal title="Find product (F2)" onClose={onClose} width={820}>
      <input autoFocus className="search wide" placeholder="Type SKU, name, brand, colour… (all words must match)"
             value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={key} />
      <div className="table-scroll" style={{ maxHeight: 420 }}>
        <table className="grid">
          <thead><tr><th>SKU</th><th>Name</th><th className="r">Per box</th><th className="r">Stock</th><th className="r">Price</th></tr></thead>
          <tbody>
            {list.map((p, i) => (
              <tr key={p.id} className={`click ${i === hi ? 'kbsel' : ''}`} onClick={() => onPick(p)}>
                <td>{p.sku}</td><td>{p.name}</td><td className="r">{p.pack_qty || '—'}</td>
                <td className={`r ${p.stock_qty <= 0 ? 'neg' : ''}`}>{fq(p.stock_qty)}</td><td className="r">{money(p.price_sell)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Modal>
  )
}

function OtpDialog({ purpose, pct, amount, onDone, onClose }) {
  const [approvers, setApprovers] = useState([])
  const [who, setWho] = useState('')
  const [code, setCode] = useState('')
  const [err, setErr] = useState('')
  useEffect(() => { GET('/api/approvers').then((a) => { setApprovers(a); setWho(a[0]?.username || '') }) }, [])
  const go = async (e) => {
    e.preventDefault()
    try {
      const r = await POST('/api/otp/authorize', { approver: who, code, purpose, max_pct: pct, max_amount: amount })
      onDone(r)
    } catch (ex) { setErr(ex.message) }
  }
  return (
    <Modal title="Cash discount authorisation" onClose={onClose} width={420}>
      <form onSubmit={go}>
        <p className="muted">A supervisor approves the cash discount of <b>{pct ? `${pct}%` : money(amount)}</b> with the 6-digit
          code from their authenticator app (Google / Microsoft Authenticator).</p>
        <Field label="Approver">
          <select value={who} onChange={(e) => setWho(e.target.value)}>
            {approvers.map((a) => <option key={a.username} value={a.username}>{a.fullname || a.username}</option>)}
          </select>
        </Field>
        {!approvers.length && <div className="alert">No user has OTP enabled yet (System → My Account).</div>}
        <Field label="OTP code"><input autoFocus inputMode="numeric" maxLength={6} value={code} onChange={(e) => setCode(e.target.value)} /></Field>
        {err && <div className="alert error">{err}</div>}
        <div className="modal-foot"><button className="primary">Authorise</button></div>
      </form>
    </Modal>
  )
}

export default function TradeForm({ kind }) {
  const sales = kind === 'sales'
  const { id: editId } = useParams()
  const [sp] = useSearchParams()
  const nav = useNavigate()
  const toast = useToast()
  const { user, has, refresh } = useAuth()
  const [partners, setPartners] = useState([])
  const [salesmen, setSalesmen] = useState([])
  const [books, setBooks] = useState([])
  const [settings, setSettings] = useState({})
  const blank = () => ({ date: today(), partner_id: '', salesman_id: '', payment_type: sales ? 'CASH' : 'CREDIT',
    cash_book_id: '', note: '', supplier_inv_no: '', cash_disc_pct: '', cash_disc: '', vat_pct: '', tendered: '' })
  const [h, setH] = useState(blank)
  const [lines, setLines] = useState([])
  const [picker, setPicker] = useState(false)
  const [otp, setOtp] = useState(null)
  const [authTok, setAuthTok] = useState(null)
  const [nextNo, setNextNo] = useState('')
  const [last, setLast] = useState(null)
  const [busy, setBusy] = useState(false)
  const scan = useRef()
  const partnerRef = useRef()
  const showCost = has('cost_view')

  useEffect(() => {
    lookup(sales ? 'customers' : 'suppliers', sales ? '/api/customers' : '/api/suppliers').then((p) => setPartners(p.filter((x) => x.active)))
    lookup('salesmen', '/api/salesmen').then((s) => setSalesmen(s.filter((x) => x.active)))
    lookup('cashbooks', '/api/cashbooks').then((b) => setBooks(b.filter((x) => x.active)))
    GET('/api/settings').then((s) => setSettings(s.values))
  }, [sales])

  // defaults once partners are loaded (walk-in customer for the POS, ?customer= from call tasks)
  useEffect(() => {
    if (!partners.length || editId || h.partner_id) return
    const want = sp.get('customer')
    const p = want ? partners.find((x) => String(x.id) === want) : sales ? partners.find((x) => x.code === 'GENERAL') : null
    if (p) setH((x) => ({ ...x, partner_id: String(p.id), payment_type: p.code === 'GENERAL' ? 'CASH' : x.payment_type }))
    if (settings.vat_pct && sales) setH((x) => ({ ...x, vat_pct: settings.vat_pct === '0' ? '' : settings.vat_pct }))
  }, [partners, settings]) // eslint-disable-line react-hooks/exhaustive-deps

  // edit mode
  useEffect(() => {
    if (!editId) return
    GET(`/api/sales/${editId}`).then((d) => {
      setH({ date: d.date, partner_id: String(d.customer_id), salesman_id: String(d.salesman_id || ''), payment_type: d.payment_type,
        cash_book_id: String(d.cash_book_id || ''), note: d.note || '', cash_disc_pct: d.cash_disc_pct || '',
        cash_disc: d.cash_disc_pct ? '' : d.cash_disc || '', vat_pct: d.vat_pct || '', tendered: '' })
      setLines(d.items.map((i) => ({ key: Math.random(), product_id: i.product_id, sku: i.sku, name: i.name, pack_qty: i.pack_qty,
        uom: i.uom || 'PR', qty: i.uom_qty ?? i.qty, price: i.uom_price ?? i.price, disc1: i.disc1, disc2: i.disc2, disc3: i.disc3,
        stock: null, step: 6, avg_cost: i.cost })))
      setNextNo(d.no)
    })
  }, [editId])

  const partner = partners.find((p) => String(p.id) === String(h.partner_id))
  const locked = !!user.salesman_id

  useEffect(() => {
    if (!sales || editId) return
    const t = setTimeout(() => GET('/api/sales/next-no' + qs({ date: h.date, customer_id: h.partner_id, salesman_id: h.salesman_id }))
      .then((r) => setNextNo(r.no)).catch(() => {}), 200)
    return () => clearTimeout(t)
  }, [h.date, h.partner_id, h.salesman_id, sales, editId, last])

  const addProduct = useCallback((p) => {
    setPicker(false)
    setLines((ls) => {
      const st = sales ? step(p) : 1
      const ex = ls.find((l) => l.product_id === p.id && l.uom === 'PR')
      if (ex) return ls.map((l) => (l === ex ? { ...l, qty: Number(l.qty) + st } : l))
      const pr = partners.find((x) => String(x.id) === String(h.partner_id)) || {}
      return [...ls, { key: Math.random(), product_id: p.id, sku: p.sku, name: p.name, pack_qty: p.pack_qty, uom: 'PR', qty: st,
        price: sales ? p.price_sell : p.price_buy, disc1: pr.disc1 || 0, disc2: pr.disc2 || 0, disc3: pr.disc3 || 0,
        stock: p.stock_qty, step: sales ? step(p) : 1, avg_cost: p.avg_cost }]
    })
    setTimeout(() => scan.current && scan.current.focus(), 0)
  }, [partners, h.partner_id, sales])

  const onScan = async (e) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      const inputs = document.querySelectorAll('.lines input.qty')
      const el = e.key === 'ArrowDown' ? inputs[0] : inputs[inputs.length - 1]
      el && el.focus()
      return
    }
    if (e.key !== 'Enter') return
    e.preventDefault()
    const el = e.currentTarget
    const code = el.value.trim()
    if (!code) { setPicker(true); return }
    el.value = ''
    try {
      addProduct(await GET('/api/products/lookup' + qs({ code })))
    } catch (ex) { el.value = code; el.select(); toast(ex.message, 'error') }
  }

  const setLine = (key, patch) => setLines((ls) => ls.map((l) => (l.key === key ? { ...l, ...patch } : l)))
  const changeUom = (l, uom) => {
    if (uom === l.uom || !l.pack_qty) return
    const f = l.pack_qty
    setLine(l.key, uom === 'BOX' ? { uom, qty: Math.max(1, Math.round(l.qty / f)), price: r2(l.price * f) }
      : { uom, qty: l.qty * f, price: r2(l.price / f) })
  }

  const cashPct = Number(h.cash_disc_pct) || 0
  const cashAmt = Number(h.cash_disc) || 0
  const c = useMemo(() => calc(lines.map((l) => ({ ...l, qty: Number(l.qty) || 0, price: Number(l.price) || 0 })), cashPct, cashAmt,
    Number(h.vat_pct) || 0), [lines, cashPct, cashAmt, h.vat_pct])
  const change = r2((Number(h.tendered) || 0) - c.total)
  const needOtp = c.cash > 0 && settings.cash_disc_otp !== '0' && !authTok

  const save = async (token = authTok) => {
    if (!h.partner_id) return toast(sales ? 'Choose a customer' : 'Choose a supplier', 'error')
    if (!lines.length) return toast('Add at least one product', 'error')
    if (needOtp && !token) { setOtp({ pct: cashPct, amount: c.cash }); return }
    const pairsBad = sales && lines.filter((l) => l.step > 1 && ((l.uom === 'BOX' ? l.qty * l.pack_qty : l.qty) % l.step) !== 0)
    if (pairsBad && pairsBad.length && !window.confirm(`${pairsBad.map((l) => l.name).join(', ')}: quantity is not a multiple of ` +
      `${pairsBad[0].step}. Save anyway?`)) return
    setBusy(true)
    try {
      const body = { ...h, items: lines.map((l) => ({ product_id: l.product_id, qty: l.qty, uom: l.uom, price: l.price,
        disc1: l.disc1, disc2: l.disc2, disc3: l.disc3 })), auth_token: token }
      const r = editId ? await PUT(`/api/sales/${editId}`, body) : await POST(`/api/${kind}`, body)
      toast(`Saved ${r.no} — total ${money(r.total)}`)
      r.warnings?.forEach((w) => toast(w, 'warn'))
      setLast({ ...r, change: h.payment_type === 'CASH' && Number(h.tendered) ? change : null })
      if (editId) return nav(`/invoice/sales/${r.id}`)
      setLines([])
      setAuthTok(null)
      setH((x) => ({ ...blank(), date: x.date, partner_id: sales ? x.partner_id : '', payment_type: x.payment_type,
        cash_book_id: x.cash_book_id, vat_pct: x.vat_pct }))
      refresh()
      scan.current && scan.current.focus()
    } catch (ex) { toast(ex.message, 'error') } finally { setBusy(false) }
  }

  // keyboard shortcuts
  useEffect(() => {
    const k = (e) => {
      if (document.querySelector('.ovl')) return
      if (e.key === 'F2') { e.preventDefault(); setPicker(true) }
      else if (e.key === 'F3') { e.preventDefault(); partnerRef.current && partnerRef.current.focus() }
      else if (e.key === 'F4') { e.preventDefault(); document.getElementById('paytype')?.focus() }
      else if (e.key === 'F8') { e.preventDefault(); document.getElementById('tendered')?.focus() }
      else if (e.key === 'F9') { e.preventDefault(); save() }
      else if (e.key === 'Escape') { scan.current && scan.current.focus() }
    }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  })

  const partnerOpts = partners.map((p) => ({ value: String(p.id), label: p.name, code: p.code, extra: [p.city, p.phone].filter(Boolean).join(' · ') }))
  const salesmanOpts = salesmen.map((s) => ({ value: String(s.id), label: s.name, code: s.code }))
  const limit = user.daily_sales_limit > 0 ? user.daily_sales_limit - user.sales_today : null

  return (
    <>
      <PageHeader title={editId ? `Edit invoice ${nextNo}` : sales ? 'Point of Sale' : 'New Purchase'}
                  sub="F2 find product · F3 customer · F4 payment · F8 tendered · F9 save · Esc scan">
        {sales && <Link className="btn ghost" to="/sales">Invoices</Link>}
        {!sales && <Link className="btn ghost" to="/purchases">Purchase invoices</Link>}
      </PageHeader>
      <div className="pos-layout">
        <div className="pos-main card">
          <div className="scanrow">
            <input ref={scan} autoFocus className="scan" placeholder="Scan barcode / type SKU and press Enter (empty Enter = search)" onKeyDown={onScan} />
            <button className="ghost" onClick={() => setPicker(true)}>🔍 Find (F2)</button>
          </div>
          <div className="table-scroll">
            <table className="grid lines">
              <thead>
                <tr><th>#</th><th>Product</th><th>Unit</th><th className="r">Qty</th><th className="r">Price</th>
                  <th className="r">D1%</th><th className="r">D2%</th><th className="r">D3%</th><th className="r">Amount</th><th /></tr>
              </thead>
              <tbody>
                {c.lines.map((l, i) => {
                  const pairs = l.uom === 'BOX' ? l.qty * l.pack_qty : l.qty
                  const bad = sales && l.step > 1 && pairs % l.step !== 0
                  const perPair = l.uom === 'BOX' && l.pack_qty ? l.net / l.pack_qty : l.net
                  const navKey = (e, col) => {
                    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return
                    e.preventDefault()
                    const all = document.querySelectorAll(`.lines input.${col}`)
                    const el = all[i + (e.key === 'ArrowDown' ? 1 : -1)]
                    if (el) el.focus(); else scan.current.focus()
                  }
                  const num = (col, cls = '') => (
                    <input className={`${col} ${cls}`} type="number" step="any" value={lines[i][col]}
                           onKeyDown={(e) => { navKey(e, col); if (e.key === 'Delete' && e.ctrlKey) setLines((ls) => ls.filter((x) => x.key !== l.key)) }}
                           onChange={(e) => setLine(l.key, { [col]: e.target.value })} />
                  )
                  return (
                    <tr key={l.key}>
                      <td>{i + 1}</td>
                      <td>
                        <div>{l.name}</div>
                        <small className="muted">{l.sku}{l.stock !== null && l.stock !== undefined ? ` · stock ${fq(l.stock)}` : ''}
                          {sales && l.step > 1 && <span className={bad ? 'neg' : ''}> · ×{l.step} ({fq(pairs)} pairs)</span>}
                          {sales && showCost && l.avg_cost > 0 && <span> · cost {money(l.avg_cost)} · {((perPair / l.avg_cost - 1) * 100).toFixed(1)}%</span>}
                        </small>
                      </td>
                      <td>
                        <select value={l.uom} onChange={(e) => changeUom(l, e.target.value)} disabled={!l.pack_qty}>
                          <option value="PR">PR</option>{l.pack_qty > 0 && <option value="BOX">BOX ({l.pack_qty})</option>}
                        </select>
                      </td>
                      <td className="r">{num('qty', 'qty')}</td>
                      <td className="r">{num('price', 'price')}</td>
                      <td className="r">{num('disc1', 'd')}</td>
                      <td className="r">{num('disc2', 'd')}</td>
                      <td className="r">{num('disc3', 'd')}</td>
                      <td className="r">{money(l.amount)}</td>
                      <td><button className="icon" title="Remove (Ctrl+Del)" onClick={() => setLines((ls) => ls.filter((x) => x.key !== l.key))}>✕</button></td>
                    </tr>
                  )
                })}
                {!lines.length && <tr><td colSpan={10} className="muted center pad">Scan a barcode or press F2 to add products.</td></tr>}
              </tbody>
            </table>
          </div>
        </div>
        <div className="pos-side card">
          {sales && <div className="nextno"><small>{editId ? 'Invoice' : 'Next invoice no.'}</small><b>{nextNo || '…'}</b></div>}
          <Field label="Date"><input type="date" value={h.date} onChange={(e) => setH({ ...h, date: e.target.value })} /></Field>
          <Field label={sales ? 'Customer (F3)' : 'Supplier (F3)'}>
            <SearchSelect inputRef={partnerRef} options={partnerOpts} value={h.partner_id}
                          onChange={(v) => {
                            const p = partners.find((x) => String(x.id) === v)
                            setH({ ...h, partner_id: v, payment_type: p && p.code === 'GENERAL' ? 'CASH' : h.payment_type })
                            setLines((ls) => ls.map((l) => ({ ...l, disc1: p?.disc1 || 0, disc2: p?.disc2 || 0, disc3: p?.disc3 || 0 })))
                          }}
                          placeholder="Code or name…" />
          </Field>
          {partner && sales && partner.balance > 0 && (
            <div className="muted small-note">Open balance {money(partner.balance)}{partner.credit_limit > 0 ? ` / limit ${money(partner.credit_limit)}` : ''}</div>
          )}
          {sales && (
            <Field label="Salesman">
              {locked ? <input disabled value={`${user.salesman_code} ${user.salesman_name}`} />
                : <SearchSelect options={salesmanOpts} value={h.salesman_id || (partner?.salesman_id ? String(partner.salesman_id) : '')}
                                onChange={(v) => setH({ ...h, salesman_id: v })} placeholder="Customer default" />}
            </Field>
          )}
          <div className="row2">
            <Field label="Payment (F4)">
              <select id="paytype" value={h.payment_type} onChange={(e) => setH({ ...h, payment_type: e.target.value })}>
                <option value="CASH">Cash</option>
                <option value="CREDIT" disabled={partner?.code === 'GENERAL'}>Credit</option>
              </select>
            </Field>
            {!sales && h.payment_type === 'CASH' && (
              <Field label="Paid from">
                <select value={h.cash_book_id} onChange={(e) => setH({ ...h, cash_book_id: e.target.value })}>
                  <option value="">—</option>{books.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
                </select>
              </Field>
            )}
            {h.payment_type === 'CREDIT' && partner && (
              <Field label="Due date"><input disabled value={addDays(h.date, partner.term_days || 0)} /></Field>
            )}
          </div>
          {!sales && <Field label="Supplier invoice no."><input value={h.supplier_inv_no} onChange={(e) => setH({ ...h, supplier_inv_no: e.target.value })} /></Field>}
          <div className="row2">
            <Field label="Cash disc. %"><input type="number" step="any" value={h.cash_disc_pct}
                                             onChange={(e) => { setAuthTok(null); setH({ ...h, cash_disc_pct: e.target.value, cash_disc: '' }) }} /></Field>
            <Field label="or amount"><input type="number" step="any" value={h.cash_disc}
                                           onChange={(e) => { setAuthTok(null); setH({ ...h, cash_disc: e.target.value, cash_disc_pct: '' }) }} /></Field>
          </div>
          <Field label="VAT %"><input type="number" step="any" value={h.vat_pct} onChange={(e) => setH({ ...h, vat_pct: e.target.value })} /></Field>
          <div className="totals">
            <div><span>Gross</span><b>{money(c.gross)}</b></div>
            <div><span>Line discounts</span><b>−{money(c.gross - c.sub)}</b></div>
            {c.cash > 0 && <div><span>Cash discount {authTok ? '✔' : needOtp ? '(OTP)' : ''}</span><b>−{money(c.cash)}</b></div>}
            {c.vat > 0 && <div><span>VAT</span><b>{money(c.vat)}</b></div>}
            <div className="grand"><span>Total</span><b>{money(c.total)}</b></div>
          </div>
          {sales && h.payment_type === 'CASH' && (
            <div className="row2">
              <Field label="Tendered (F8)"><input id="tendered" type="number" value={h.tendered} onChange={(e) => setH({ ...h, tendered: e.target.value })}
                                                 onKeyDown={(e) => e.key === 'Enter' && save()} /></Field>
              <Field label="Change"><input disabled value={h.tendered ? money(change) : ''} className={change < 0 ? 'neg' : ''} /></Field>
            </div>
          )}
          <Field label="Note"><input value={h.note} onChange={(e) => setH({ ...h, note: e.target.value })} /></Field>
          {limit !== null && sales && <div className="muted small-note">Daily limit left: {money(limit)}</div>}
          <button className="primary block" disabled={busy} onClick={() => save()}>{busy ? 'Saving…' : 'Save (F9)'}</button>
          {last && (
            <div className="lastdoc">
              Saved <b>{last.no}</b> · {money(last.total)}{last.change !== null && last.change !== undefined ? ` · change ${money(last.change)}` : ''}
              <Link to={`/invoice/${kind}/${last.id}`}>View / print</Link>
            </div>
          )}
        </div>
      </div>
      {picker && <ProductPicker onPick={addProduct} onClose={() => setPicker(false)} />}
      {otp && <OtpDialog purpose={sales ? 'SALES_CASH_DISC' : 'PURCHASE_CASH_DISC'} pct={otp.pct} amount={otp.amount}
                         onClose={() => setOtp(null)}
                         onDone={(r) => { setOtp(null); setAuthTok(r.token); toast(`Authorised by ${r.approver}`); save(r.token) }} />}
    </>
  )
}
