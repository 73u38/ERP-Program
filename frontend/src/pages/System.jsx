import { useEffect, useState } from 'react'
import { GET, POST, PUT, auth, lookup, qs } from '../api.js'
import { Badge, Card, DataTable, Field, Form, Loading, Modal, PageHeader, useAsync, useToast } from '../components/ui.jsx'
import { money, today } from "../format.js"
import { useAuth } from '../App.jsx'

export function Users() {
  const toast = useToast()
  const [edit, setEdit] = useState(null)
  const [roles, setRoles] = useState([])
  const [smen, setSmen] = useState([])
  const st = useAsync(() => GET('/api/users'))
  useEffect(() => { GET('/api/roles').then(setRoles); lookup('salesmen', '/api/salesmen').then(setSmen) }, [])
  const save = async () => {
    try {
      if (edit.id) await PUT(`/api/users/${edit.id}`, edit); else await POST('/api/users', edit)
      toast('Saved'); setEdit(null); st.reload()
    } catch (e) { toast(e.message, 'error') }
  }
  return (
    <>
      <PageHeader title="Users"><button className="primary" onClick={() => setEdit({ role: 'cashier', active: 1 })}>+ User</button></PageHeader>
      <Loading state={st}>
        <div className="card"><DataTable rows={st.data || []} onRow={(r) => setEdit({ ...r, password: '' })} rowClass={(r) => (r.active ? '' : 'void')}
                                         columns={[{ key: 'username', label: 'Username' }, { key: 'fullname', label: 'Name' }, { key: 'role', label: 'Role' },
                                           { key: 'salesman_code', label: 'Locked salesman' }, { key: 'daily_sales_limit', label: 'Daily limit', type: 'money' },
                                           { key: 'can_authorize', label: 'Approver', render: (r) => (r.can_authorize ? '✔' : '') },
                                           { key: 'otp_enabled', label: 'OTP', render: (r) => (r.otp_enabled ? <Badge tone="green">on</Badge> : '') }]} /></div>
      </Loading>
      {edit && (
        <Modal title={edit.id ? `User ${edit.username}` : 'New user'} onClose={() => setEdit(null)} footer={<button className="primary" onClick={save}>Save</button>}>
          <Form value={edit} onChange={setEdit} fields={[
            ...(edit.id ? [] : [{ key: 'username', label: 'Username' }]),
            { key: 'password', label: edit.id ? 'New password (leave empty to keep)' : 'Password', type: 'password' },
            { key: 'fullname', label: 'Full name' },
            { key: 'role', label: 'Role', type: 'select', blank: false, options: roles.map((r) => [r.code, r.name]) },
            { key: 'salesman_id', label: 'Lock invoices to salesman', type: 'select', blank: '— not locked —', options: smen.map((s) => [s.id, `${s.code} ${s.name}`]) },
            { key: 'daily_sales_limit', label: 'Daily sales limit (0 = none)', type: 'number' },
            { key: 'can_authorize', label: 'May approve cash discounts with OTP', type: 'check' },
            { key: 'active', label: 'Active', type: 'check' },
            ...(edit.id && edit.otp_enabled ? [{ key: 'reset_otp', label: 'Reset OTP (user must enrol again)', type: 'check' }] : [])]} />
        </Modal>
      )}
    </>
  )
}

export function Roles() {
  const toast = useToast()
  const st = useAsync(() => Promise.all([GET('/api/roles'), GET('/api/permissions')]))
  const [edit, setEdit] = useState(null)
  const save = async () => {
    try {
      if (edit.isNew) await POST('/api/roles', edit); else await PUT(`/api/roles/${edit.code}`, edit)
      toast('Saved'); setEdit(null); st.reload()
    } catch (e) { toast(e.message, 'error') }
  }
  const [roles, perms] = st.data || [[], []]
  const groups = [...new Set(perms.map((p) => p.group))]
  return (
    <>
      <PageHeader title="Roles & Permissions" sub="Permissions are checked by the server on every request">
        <button className="primary" onClick={() => setEdit({ isNew: true, code: '', name: '', perms: [] })}>+ Role</button>
      </PageHeader>
      <Loading state={st}>
        <div className="card table-scroll">
          <table className="grid matrix">
            <thead><tr><th>Permission</th>{roles.map((r) => <th key={r.code} className="click" onClick={() => setEdit({ ...r })}>{r.name}<br /><small>{r.users} user(s)</small></th>)}</tr></thead>
            <tbody>
              {groups.map((g) => [
                <tr key={g} className="sec"><td colSpan={roles.length + 1}>{g}</td></tr>,
                ...perms.filter((p) => p.group === g).map((p) => (
                  <tr key={p.key}><td>{p.label}</td>{roles.map((r) => <td key={r.code} className="center">{r.perms.includes('*') || r.perms.includes(p.key) ? '✔' : ''}</td>)}</tr>
                )),
              ])}
            </tbody>
          </table>
        </div>
      </Loading>
      {edit && (
        <Modal title={edit.isNew ? 'New role' : `Role ${edit.name}`} onClose={() => setEdit(null)} width={720}
               footer={!edit.perms.includes('*') && <button className="primary" onClick={save}>Save</button>}>
          <div className="form-grid">
            {edit.isNew && <Field label="Code"><input value={edit.code} onChange={(e) => setEdit({ ...edit, code: e.target.value })} /></Field>}
            <Field label="Name"><input value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} /></Field>
          </div>
          {edit.perms.includes('*') ? <p className="muted">The administrator role always has every permission.</p> : groups.map((g) => (
            <div key={g} className="permgroup"><h4>{g}</h4>
              {perms.filter((p) => p.group === g).map((p) => (
                <label key={p.key} className="check">
                  <input type="checkbox" checked={edit.perms.includes(p.key)}
                         onChange={(e) => setEdit({ ...edit, perms: e.target.checked ? [...edit.perms, p.key] : edit.perms.filter((x) => x !== p.key) })} />
                  {p.label}
                </label>
              ))}
            </div>
          ))}
        </Modal>
      )}
    </>
  )
}

export function Settings() {
  const toast = useToast()
  const st = useAsync(() => GET('/api/settings'))
  const [v, setV] = useState(null)
  const [books, setBooks] = useState([])
  useEffect(() => { if (st.data) setV(st.data.values) }, [st.data])
  useEffect(() => { lookup('cashbooks', '/api/cashbooks').then(setBooks) }, [])
  const save = async () => {
    try { const r = await PUT('/api/settings', v); toast(r.changed.length ? `Saved: ${r.changed.join(', ')}` : 'No changes') } catch (e) { toast(e.message, 'error') }
  }
  return (
    <>
      <PageHeader title="Settings"><button className="primary" onClick={save}>Save</button></PageHeader>
      <Loading state={st}>
        {v && (
          <div className="card settings">
            {Object.entries(st.data.descriptions).map(([k, desc]) => (
              <Field key={k} label={desc} hint={k}>
                {k === 'pos_cash_book_id'
                  ? <select value={v[k] || ''} onChange={(e) => setV({ ...v, [k]: e.target.value })}>{books.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select>
                  : <input value={v[k] ?? ''} onChange={(e) => setV({ ...v, [k]: e.target.value })} />}
              </Field>
            ))}
          </div>
        )}
      </Loading>
    </>
  )
}

export function Audit() {
  const [f, setF] = useState({ from: today(), to: today(), q: '', action: '' })
  const [open, setOpen] = useState(null)
  const st = useAsync(() => GET('/api/audit' + qs(f)), [JSON.stringify(f)])
  return (
    <>
      <PageHeader title="Activity Log" sub="Every write request is recorded — including rejected ones" />
      <div className="filters card">
        <Field label="From"><input type="date" value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} /></Field>
        <Field label="To"><input type="date" value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} /></Field>
        <Field label="Action starts with"><input value={f.action} onChange={(e) => setF({ ...f, action: e.target.value })} placeholder="SALES_, REJECTED…" /></Field>
        <Field label="Search (document no., content)"><input value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} /></Field>
      </div>
      <p className="muted small-note">Times are stored in UTC.</p>
      <Loading state={st}>
        <div className="card"><DataTable rows={st.data || []} csv="activity-log.csv" onRow={setOpen}
                                         rowClass={(r) => (r.action.startsWith('REJECTED') ? 'negrow' : '')}
                                         columns={[{ key: 'created_at', label: 'Time (UTC)' }, { key: 'username', label: 'User' }, { key: 'action', label: 'Action' },
                                           { key: 'ref', label: 'Reference' }, { key: 'ip', label: 'IP' },
                                           { key: 'detail', label: 'Detail', render: (r) => <span className="clip">{r.detail}</span> }]} /></div>
      </Loading>
      {open && (
        <Modal title={open.action} onClose={() => setOpen(null)} width={720}>
          <p>{open.created_at} · {open.username} · {open.ref}</p>
          <pre className="json">{open.detail ? JSON.stringify(JSON.parse(open.detail), null, 2) : ''}</pre>
        </Modal>
      )}
    </>
  )
}

export function Backup() {
  const toast = useToast()
  const st = useAsync(() => GET('/api/backups'))
  const make = async () => { try { const r = await POST('/api/backups'); toast(`Backup ${r.name} created`); st.reload() } catch (e) { toast(e.message, 'error') } }
  return (
    <>
      <PageHeader title="Backup" sub="An automatic backup is also made once a day (kept 14 days)"><button className="primary" onClick={make}>Back up now</button></PageHeader>
      <Loading state={st}>
        <div className="card"><DataTable rows={st.data || []} columns={[{ key: 'name', label: 'File' }, { key: 'time', label: 'Time' },
          { key: 'size', label: 'Size (KB)', align: 'right', render: (r) => money(r.size / 1024) },
          { key: 'dl', label: '', render: (r) => <a href={`/api/backups/${r.name}?token=${auth.token}`}>Download</a> }]} /></div>
      </Loading>
    </>
  )
}

export function MyAccount() {
  const toast = useToast()
  const { user, refresh } = useAuth()
  const [pw, setPw] = useState({ old_password: '', new_password: '' })
  const [otp, setOtp] = useState(null)
  const [code, setCode] = useState('')
  const changePw = async () => { try { await POST('/api/me/password', pw); toast('Password changed'); setPw({ old_password: '', new_password: '' }) } catch (e) { toast(e.message, 'error') } }
  const start = async () => { try { setOtp(await POST('/api/me/otp/setup')) } catch (e) { toast(e.message, 'error') } }
  const verify = async () => { try { await POST('/api/me/otp/verify', { code }); toast('OTP enabled'); setOtp(null); refresh() } catch (e) { toast(e.message, 'error') } }
  return (
    <>
      <PageHeader title="My Account" sub={`${user.username} · ${user.role_name}`} />
      <div className="cols">
        <Card title="Change password" className="grow">
          <Field label="Current password"><input type="password" value={pw.old_password} onChange={(e) => setPw({ ...pw, old_password: e.target.value })} /></Field>
          <Field label="New password (min. 6)"><input type="password" value={pw.new_password} onChange={(e) => setPw({ ...pw, new_password: e.target.value })} /></Field>
          <button className="primary" onClick={changePw}>Change password</button>
        </Card>
        <Card title="One-time passwords (approvals)" className="grow">
          <p>Status: {user.otp_enabled ? <Badge tone="green">enabled</Badge> : <Badge>not enabled</Badge>}
            {user.can_authorize ? '' : <span className="muted"> — your user is not an approver</span>}</p>
          <p className="muted">Approvers confirm cash discounts at the POS with a 6-digit code from Google / Microsoft Authenticator (TOTP, RFC 6238).</p>
          {!otp ? <button className="ghost" onClick={start}>{user.otp_enabled ? 'Re-enrol authenticator' : 'Set up authenticator'}</button> : (
            <>
              <p>In the authenticator app choose <b>Enter a setup key</b> and type this key (time-based):</p>
              <pre className="json">{otp.secret}</pre>
              <p className="muted small-note">{otp.uri}</p>
              <Field label="Code shown in the app"><input value={code} onChange={(e) => setCode(e.target.value)} maxLength={6} inputMode="numeric" /></Field>
              <button className="primary" onClick={verify}>Verify & enable</button>
            </>
          )}
        </Card>
      </div>
    </>
  )
}
