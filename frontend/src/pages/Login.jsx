import { useState } from 'react'
import { auth, POST } from '../api.js'

const DEMO = [['admin', 'admin123', 'Administrator'], ['supervisor', 'super123', 'Supervisor'],
  ['cashier', 'cashier123', 'Cashier (POS only)'], ['sales01', 'sales123', 'Salesman 01']]

export default function Login({ onLogin }) {
  const [u, setU] = useState('admin')
  const [p, setP] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const submit = async (e, user = u, pass = p) => {
    e && e.preventDefault()
    setBusy(true)
    setErr('')
    try {
      const r = await POST('/api/login', { username: user, password: pass })
      auth.set(r.token)
      onLogin(r.user)
    } catch (ex) {
      setErr(ex.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="login">
      <form className="login-card" onSubmit={submit}>
        <div className="brand big"><img src="/favicon.svg" alt="" /><div><b>ERP-Program</b><small>Footwear wholesale ERP</small></div></div>
        <label className="field"><span>Username</span><input value={u} onChange={(e) => setU(e.target.value)} autoFocus /></label>
        <label className="field"><span>Password</span><input type="password" value={p} onChange={(e) => setP(e.target.value)} /></label>
        {err && <div className="alert error">{err}</div>}
        <button className="primary" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
        <div className="demo-logins">
          <div className="muted">Demo accounts (fictional data):</div>
          {DEMO.map(([user, pass, label]) => (
            <button type="button" key={user} className="ghost small" onClick={() => { setU(user); setP(pass); submit(null, user, pass) }}>
              {label} <code>{user}</code>
            </button>
          ))}
        </div>
      </form>
    </div>
  )
}
