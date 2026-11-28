import { Link, useNavigate, useParams } from 'react-router-dom'
import { GET, POST } from '../api.js'
import { Badge, Loading, PageHeader, useAsync, useToast } from '../components/ui.jsx'
import { fmtDate, money, qty } from '../format.js'
import { useAuth } from '../App.jsx'

export default function InvoiceView() {
  const { kind, id } = useParams()
  const sales = kind === 'sales'
  const st = useAsync(() => GET(`/api/${kind}/${id}`), [kind, id])
  const { has } = useAuth()
  const toast = useToast()
  const nav = useNavigate()
  const d = st.data
  const voidDoc = async () => {
    const reason = window.prompt('Reason for voiding this invoice?')
    if (!reason) return
    try { await POST(`/api/${kind}/${id}/void`, { reason }); toast('Invoice voided'); st.reload() } catch (e) { toast(e.message, 'error') }
  }
  return (
    <Loading state={st}>
      {d && (
        <>
          <PageHeader title={`${sales ? 'Sales' : 'Purchase'} invoice ${d.no}`}
                      sub={<>{d.status === 'VOID' ? <Badge tone="red">VOID</Badge> : <Badge tone="green">POSTED</Badge>} {d.edit_count ? <Badge tone="amber">edited {d.edit_count}×</Badge> : null}</>}>
            <button className="ghost" onClick={() => nav(-1)}>← Back</button>
            <button className="ghost" onClick={() => window.print()}>🖨 Print</button>
            {sales && d.status === 'POSTED' && has('sales_edit') && <Link className="btn ghost" to={`/pos/edit/${d.id}`}>✏ Edit</Link>}
            {d.status === 'POSTED' && has(sales ? 'sales_void' : 'purchase') && <button className="danger" onClick={voidDoc}>Void</button>}
          </PageHeader>
          <div className="card invoice printable">
            <div className="inv-head">
              <div>
                <h2>{d.company.name}</h2>
                <div className="muted">{d.company.address} · {d.company.phone}</div>
              </div>
              <div className="inv-title">
                <h2>{sales ? 'INVOICE' : 'PURCHASE'}</h2>
                <div>No. <b>{d.no}</b></div>
                <div>Date {fmtDate(d.date)}</div>
                {d.due_date && <div>Due {fmtDate(d.due_date)}</div>}
              </div>
            </div>
            <div className="inv-party">
              <div><small className="muted">{sales ? 'Bill to' : 'Supplier'}</small><b>{d.partner_code} — {d.partner_name}</b>
                <div>{[d.partner_address, d.partner_city].filter(Boolean).join(', ')}</div></div>
              <div><small className="muted">Payment</small><b>{d.payment_type}</b>{d.cash_book_name && <div>{d.cash_book_name}</div>}
                {sales && d.salesman && <div>Salesman {d.salesman.code} {d.salesman.name}</div>}
                {d.supplier_inv_no && <div>Supplier inv. {d.supplier_inv_no}</div>}</div>
            </div>
            <table className="grid">
              <thead><tr><th>#</th><th>SKU</th><th>Product</th><th className="r">Qty</th><th className="r">Price</th><th className="r">Disc.</th>
                <th className="r">Amount</th></tr></thead>
              <tbody>
                {d.items.map((i, n) => (
                  <tr key={i.id}>
                    <td>{n + 1}</td><td>{i.sku}</td><td>{i.name}</td>
                    <td className="r">{i.uom === 'BOX' ? `${qty(i.uom_qty)} BOX (${qty(i.qty)} pr)` : `${qty(i.qty)} pr`}</td>
                    <td className="r">{money(i.uom_price ?? i.price)}</td>
                    <td className="r">{[i.disc1, i.disc2, i.disc3].filter((x) => x).map((x) => `${x}%`).join(' + ')}</td>
                    <td className="r">{money(i.amount)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="inv-foot">
              <div>{d.note && <><small className="muted">Note</small><div>{d.note}</div></>}</div>
              <div className="totals">
                <div><span>Gross</span><b>{money(d.gross)}</b></div>
                <div><span>Line discounts</span><b>−{money(d.line_disc)}</b></div>
                {d.cash_disc > 0 && <div><span>Cash discount{d.cash_disc_pct ? ` ${d.cash_disc_pct}%` : ''}</span><b>−{money(d.cash_disc)}</b></div>}
                {d.vat > 0 && <div><span>VAT {d.vat_pct}%</span><b>{money(d.vat)}</b></div>}
                <div className="grand"><span>Total</span><b>{money(d.total)}</b></div>
                {d.payment_type === 'CREDIT' && <><div><span>Paid</span><b>{money(d.paid)}</b></div>
                  <div><span>Balance</span><b>{money(d.total - d.paid)}</b></div></>}
              </div>
            </div>
          </div>
          {(d.payments.length > 0 || d.returns.length > 0) && (
            <div className="card">
              <h3>Payment history</h3>
              <table className="grid">
                <thead><tr><th>Date</th><th>Document</th><th>Via</th><th className="r">Amount</th></tr></thead>
                <tbody>
                  {d.payments.map((p) => <tr key={p.no}><td>{fmtDate(p.date)}</td><td>{p.no} {p.reference}</td><td>{p.cash_book}</td><td className="r">{money(p.amount)}</td></tr>)}
                  {d.returns.map((p) => <tr key={p.no}><td>{fmtDate(p.date)}</td><td>{p.no}</td><td>Return offset</td><td className="r">{money(p.amount)}</td></tr>)}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </Loading>
  )
}
