import { Link } from 'react-router-dom'
import { GET } from '../api.js'
import { BarChart, RankBars } from '../components/Charts.jsx'
import { Card, Loading, PageHeader, Stat, useAsync } from '../components/ui.jsx'
import { fmtDate, money, qty } from '../format.js'
import { useAuth } from '../App.jsx'

export default function Dashboard() {
  const st = useAsync(() => GET('/api/dashboard'))
  const { user } = useAuth()
  const d = st.data
  return (
    <>
      <PageHeader title="Dashboard" sub={`Welcome back, ${user.fullname || user.username}`} />
      <Loading state={st}>
        {d && (
          <>
            <div className="stats">
              <Stat label="Sales today" value={money(d.sales_today)} />
              <Stat label="Sales this month" value={money(d.sales_month)} sub={`${d.invoices_month} invoices`} />
              {d.gross_profit !== undefined && <Stat label="Gross profit (month)" value={money(d.gross_profit)} tone="good" />}
              <Stat label="Receivables" value={money(d.ar)} sub={<Link to="/reports/due-ar">{money(d.ar_overdue)} overdue</Link>}
                    tone={d.ar_overdue > 0 ? 'warn' : ''} />
              <Stat label="Payables" value={money(d.ap)} sub={`${money(d.ap_due_7d)} due within 7 days`} />
              {d.cash_total !== undefined && <Stat label="Cash & bank" value={money(d.cash_total)} />}
              <Stat label="Low stock items" value={d.low_stock} sub={<Link to="/stock?stock=low">view</Link>} tone={d.low_stock ? 'warn' : ''} />
            </div>
            <div className="cols">
              <Card title="Sales — last 30 days" className="grow">
                <BarChart data={d.daily} x="date" y="total" label={(r) => fmtDate(r.date).slice(0, 5)} />
              </Card>
              <Card title="Top products this month">
                <RankBars data={d.top} label="name" value="amount" />
                <div className="muted small-note">{d.top.reduce((s, t) => s + t.qty, 0) ? `${qty(d.top.reduce((s, t) => s + t.qty, 0))} pairs` : ''}</div>
              </Card>
            </div>
            {d.books && (
              <Card title="Cash & bank balances">
                <div className="books">
                  {d.books.map((b) => (
                    <div key={b.code} className="book"><small>{b.type}</small><b>{b.name}</b><span>{money(b.balance)}</span></div>
                  ))}
                </div>
              </Card>
            )}
          </>
        )}
      </Loading>
    </>
  )
}
