import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { GET, POST, clearCache, qs } from '../api.js'
import { Badge, DataTable, Field, Form, Loading, Modal, PageHeader, Tabs, useAsync, useToast } from '../components/ui.jsx'
import { addDays, fmtDate, today } from '../format.js'
import { useAuth } from '../App.jsx'

const KIND = { FOLLOWUP: ['Follow-up', 'blue'], PROSPECT: ['New shop', 'green'], REORDER: ['Time to reorder', 'amber'], DORMANT: ['Dormant', 'red'] }

export default function Calls() {
  const toast = useToast()
  const nav = useNavigate()
  const { user, has } = useAuth()
  const [date, setDate] = useState(today())
  const [tab, setTab] = useState('tasks')
  const [res, setRes] = useState(null)
  const [pros, setPros] = useState(null)
  const [ready, setReady] = useState(false)
  useEffect(() => {
    setReady(false)
    ;(date === today() ? POST('/api/calls/generate', { date }) : Promise.resolve()).catch(() => {}).finally(() => setReady(true))
  }, [date])
  const st = useAsync(() => (ready ? GET('/api/calls' + qs({ date })) : new Promise(() => {})), [date, ready])
  const sum = useAsync(() => GET('/api/calls/summary' + qs({ from: addDays(date, -6), to: date })), [date, tab])
  const prospects = useAsync(() => (tab === 'prospects' ? GET('/api/calls/prospects') : Promise.resolve([])), [tab])
  const save = async () => {
    try { await POST(`/api/calls/${res.id}/result`, res); toast('Saved'); setRes(null); st.reload() } catch (e) { toast(e.message, 'error') }
  }
  const addProspect = async () => {
    try { await POST('/api/calls/prospects', pros); toast('Prospect added — it will appear in tomorrow\'s tasks'); setPros(null); prospects.reload() } catch (e) { toast(e.message, 'error') }
  }
  const toCustomer = async (t) => {
    try {
      const r = await POST(`/api/calls/prospects/${t.prospect_id}/customer`)
      clearCache('customers')
      nav(`/pos?customer=${r.customer_id}`)
    } catch (e) { toast(e.message, 'error') }
  }
  const results = st.data?.results || {}
  const tasks = st.data?.tasks || []
  const done = tasks.filter((t) => t.status === 'DONE').length
  return (
    <>
      <PageHeader title="Daily Call Tasks" sub={user.salesman_code ? `Your tasks as salesman ${user.salesman_code}` : 'Who each salesman should phone today'}>
        <input type="date" value={date} onChange={(e) => setDate(e.target.value)} />
        <button className="ghost" onClick={() => setPros({ name: '', city: '', phone: '', address: '', maps_url: '', note: '' })}>+ Manual prospect</button>
      </PageHeader>
      <Tabs tabs={[['tasks', `Tasks (${done}/${tasks.length})`], ['summary', 'Summary (7 days)'], ['prospects', 'Prospects']]} value={tab} onChange={setTab} />
      {tab === 'tasks' && (
        <Loading state={st}>
          <div className="tasks">
            {tasks.map((t) => (
              <div key={t.id} className={`task card ${t.status === 'DONE' ? 'done' : ''}`}>
                <div className="task-head">
                  <Badge tone={KIND[t.kind][1]}>{KIND[t.kind][0]}</Badge>
                  {!user.salesman_code && <span className="muted">{t.salesman_code} {t.salesman_name}</span>}
                  {t.status === 'DONE' && <Badge tone={t.result === 'ORDER' ? 'green' : 'gray'}>{results[t.result]}</Badge>}
                </div>
                <h3>{t.customer_code && <small className="muted">{t.customer_code} </small>}{t.name}</h3>
                <div className="muted">{t.city} · {t.phone ? <a href={`tel:${t.phone}`}>{t.phone}</a> : 'no phone number'}
                  {t.last_order && ` · last order ${fmtDate(t.last_order)}`}</div>
                <p>{t.reason}</p>
                {t.note && <p className="muted">“{t.note}”{t.next_date && ` — next call ${fmtDate(t.next_date)}`}</p>}
                <div className="task-actions">
                  {t.phone && <a className="btn ghost small" target="_blank" rel="noreferrer"
                                 href={`https://wa.me/${t.phone.replace(/\D/g, '').replace(/^0/, '62')}`}>💬 WhatsApp</a>}
                  <button className="primary small" onClick={() => setRes({ id: t.id, result: t.result || 'ORDER', note: t.note || '', next_date: t.next_date || '', phone: '' })}>Record result</button>
                  {t.customer_id && has('pos') && <button className="ghost small" onClick={() => nav(`/pos?customer=${t.customer_id}`)}>Open POS</button>}
                  {t.prospect_id && <button className="ghost small" onClick={() => toCustomer(t)}>Make customer → POS</button>}
                </div>
              </div>
            ))}
            {!tasks.length && <div className="muted pad">No tasks for this date.</div>}
          </div>
        </Loading>
      )}
      {tab === 'summary' && (
        <Loading state={sum}>
          <div className="card"><DataTable rows={sum.data || []} columns={[{ key: 'code', label: 'Code' }, { key: 'name', label: 'Salesman' },
            { key: 'tasks', label: 'Tasks', type: 'qty', sum: true }, { key: 'done', label: 'Done', type: 'qty', sum: true },
            { key: 'orders', label: 'Orders', type: 'qty', sum: true }, { key: 'promised', label: 'Promised', type: 'qty', sum: true },
            { key: 'no_answer', label: 'No answer', type: 'qty', sum: true }]} /></div>
        </Loading>
      )}
      {tab === 'prospects' && (
        <Loading state={prospects}>
          <div className="card"><DataTable rows={prospects.data || []} columns={[{ key: 'name', label: 'Shop' }, { key: 'city', label: 'City' },
            { key: 'phone', label: 'Phone' }, { key: 'status', label: 'Status', render: (r) => <Badge>{r.status}</Badge> }, { key: 'note', label: 'Note' }]} /></div>
        </Loading>
      )}
      {res && (
        <Modal title="Call result" onClose={() => setRes(null)} footer={<button className="primary" onClick={save}>Save</button>}>
          <Form value={res} onChange={setRes} fields={[
            { key: 'result', label: 'Result', type: 'select', blank: false, options: Object.entries(results) },
            { key: 'next_date', label: 'Call again on', type: 'date', hint: 'Promised / call again / no answer default to +3 days' },
            { key: 'note', label: 'Note', type: 'textarea', wide: true }, { key: 'phone', label: 'New phone number (optional)' }]} />
        </Modal>
      )}
      {pros && (
        <Modal title="Manual prospect" onClose={() => setPros(null)} footer={<button className="primary" onClick={addProspect}>Add</button>}>
          <p className="muted">Found a shop on a maps app? Type it in — numbers that already belong to a customer or prospect are rejected.</p>
          <Form value={pros} onChange={setPros} fields={[{ key: 'name', label: 'Shop name' }, { key: 'city', label: 'City' }, { key: 'phone', label: 'Phone' },
            { key: 'address', label: 'Address', wide: true }, { key: 'maps_url', label: 'Maps link', wide: true }, { key: 'note', label: 'Note', wide: true }]} />
        </Modal>
      )}
    </>
  )
}
