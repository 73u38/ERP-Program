import { createContext, useContext, useEffect, useState } from 'react'
import { HashRouter, Navigate, NavLink, Route, Routes, useLocation } from 'react-router-dom'
import { auth, GET, POST, clearCache, setUnauthorizedHandler } from './api.js'
import { ToastProvider } from './components/ui.jsx'
import Login from './pages/Login.jsx'
import Dashboard from './pages/Dashboard.jsx'
import TradeForm from './pages/TradeForm.jsx'
import Invoices from './pages/Invoices.jsx'
import InvoiceView from './pages/InvoiceView.jsx'
import Returns from './pages/Returns.jsx'
import { Products, Categories, Customers, Suppliers, Salesmen } from './pages/Master.jsx'
import { Stock, Opname } from './pages/Inventory.jsx'
import { Settlements, CashBank, Journals, Accounts, Periods } from './pages/Finance.jsx'
import Reports, { REPORTS } from './pages/Reports.jsx'
import Analysis from './pages/Analysis.jsx'
import Calls from './pages/Calls.jsx'
import { Users, Roles, Settings, Audit, Backup, MyAccount } from './pages/System.jsx'

const AuthCtx = createContext(null)
export const useAuth = () => useContext(AuthCtx)

export const MENU = [
  ['General', [['/', 'Dashboard', ['dashboard'], '◧']]],
  ['Sales', [
    ['/pos', 'Point of Sale', ['pos'], '🛒'],
    ['/sales', 'Sales Invoices', ['pos', 'sales'], '🧾'],
    ['/returns/sales', 'Sales Returns', ['sales'], '↩'],
    ['/calls', 'Daily Call Tasks', ['calls'], '☎'],
  ]],
  ['Purchasing', [
    ['/purchase/new', 'New Purchase', ['purchase'], '＋'],
    ['/purchases', 'Purchase Invoices', ['purchase'], '📦'],
    ['/returns/purchase', 'Purchase Returns', ['purchase'], '↪'],
  ]],
  ['Inventory', [
    ['/products', 'Products', ['master'], '👟'],
    ['/categories', 'Categories', ['master'], '🏷'],
    ['/stock', 'Stock', ['inventory', 'rpt_stock'], '▤'],
    ['/opname', 'Stock Opname', ['inventory'], '✓'],
  ]],
  ['Partners', [
    ['/customers', 'Customers', ['master'], '👥'],
    ['/suppliers', 'Suppliers', ['master', 'purchase'], '🏭'],
    ['/salesmen', 'Salesmen', ['master'], '🧑‍💼'],
  ]],
  ['Finance', [
    ['/settlements', 'Receipts & Payments', ['finance'], '💳'],
    ['/cash', 'Cash & Bank', ['finance'], '🏦'],
    ['/journals', 'Journals', ['finance'], '📒'],
    ['/accounts', 'Chart of Accounts', ['finance'], '#'],
    ['/periods', 'Periods', ['finance'], '📅'],
  ]],
  ['Reports', [
    ...REPORTS.map((r) => [`/reports/${r.key}`, r.title, r.perms, '·']),
    ['/analysis', 'Analysis', ['analysis'], '📈'],
  ]],
  ['System', [
    ['/users', 'Users', ['system'], '👤'],
    ['/roles', 'Roles & Permissions', ['system'], '🔐'],
    ['/settings', 'Settings', ['system'], '⚙'],
    ['/audit', 'Activity Log', ['system', 'audit_view'], '🕘'],
    ['/backup', 'Backup', ['system'], '💾'],
    ['/account', 'My Account', [], '🙂'],
  ]],
]

function makeHas(user) {
  return (...perms) => {
    if (!user) return false
    const p = user.perms || []
    if (p.includes('*') || perms.length === 0) return true
    return perms.some((x) => p.includes(x) || (x === 'reports' && p.some((y) => y.startsWith('rpt_'))))
  }
}

function Sidebar({ user, has, onLogout }) {
  const loc = useLocation()
  const [open, setOpen] = useState(() => JSON.parse(localStorage.getItem('erp_menu') || '{}'))
  const toggle = (g) => {
    const n = { ...open, [g]: !(open[g] ?? true) }
    setOpen(n)
    localStorage.setItem('erp_menu', JSON.stringify(n))
  }
  return (
    <aside className="sidebar">
      <div className="brand">
        <img src="/favicon.svg" alt="" />
        <div><b>ERP-Program</b><small>{user.company_name}</small></div>
      </div>
      <nav>
        {MENU.map(([group, items]) => {
          const vis = items.filter(([, , perms]) => has(...perms))
          if (!vis.length) return null
          const isOpen = (open[group] ?? true) || vis.some(([p]) => loc.pathname === p)
          return (
            <div key={group} className="nav-group">
              <div className="nav-title" onClick={() => toggle(group)}>{group}<span>{isOpen ? '▾' : '▸'}</span></div>
              {isOpen && vis.map(([path, label, , icon]) => (
                <NavLink key={path} to={path} end={path === '/'} className={({ isActive }) => (isActive ? 'active' : '')}>
                  <i>{icon}</i>{label}
                </NavLink>
              ))}
            </div>
          )
        })}
      </nav>
      <div className="me">
        <div><b>{user.fullname || user.username}</b><small>{user.role_name}{user.salesman_code ? ` · salesman ${user.salesman_code}` : ''}</small></div>
        <button className="ghost small" onClick={onLogout}>Log out</button>
      </div>
    </aside>
  )
}

function Guard({ perms, children }) {
  const { has } = useAuth()
  return has(...perms) ? children : <div className="alert error">You do not have access to this page.</div>
}

function Shell({ user, setUser }) {
  const has = makeHas(user)
  const logout = async () => {
    try { await POST('/api/logout') } catch { /* ignore */ }
    auth.set(null)
    clearCache()
    setUser(null)
  }
  const refresh = async () => setUser(await GET('/api/me'))
  const home = has('dashboard') ? '/' : has('pos') ? '/pos' : '/account'
  const R = (path, perms, el) => <Route path={path} element={<Guard perms={perms}>{el}</Guard>} />
  return (
    <AuthCtx.Provider value={{ user, has, refresh }}>
      <div className="app">
        <Sidebar user={user} has={has} onLogout={logout} />
        <main className="content">
          <Routes>
            <Route path="/" element={has('dashboard') ? <Dashboard /> : <Navigate to={home} replace />} />
            {R('/pos', ['pos'], <TradeForm kind="sales" />)}
            {R('/pos/edit/:id', ['sales_edit'], <TradeForm kind="sales" />)}
            {R('/purchase/new', ['purchase'], <TradeForm kind="purchases" />)}
            {R('/sales', ['pos', 'sales', 'reports'], <Invoices kind="sales" />)}
            {R('/purchases', ['purchase', 'reports'], <Invoices kind="purchases" />)}
            {R('/invoice/:kind/:id', [], <InvoiceView />)}
            {R('/returns/sales', ['sales'], <Returns kind="SALES" />)}
            {R('/returns/purchase', ['purchase'], <Returns kind="PURCHASE" />)}
            {R('/calls', ['calls'], <Calls />)}
            {R('/products', ['master'], <Products />)}
            {R('/categories', ['master'], <Categories />)}
            {R('/customers', ['master'], <Customers />)}
            {R('/suppliers', ['master', 'purchase'], <Suppliers />)}
            {R('/salesmen', ['master'], <Salesmen />)}
            {R('/stock', ['inventory', 'rpt_stock'], <Stock />)}
            {R('/opname', ['inventory'], <Opname />)}
            {R('/settlements', ['finance'], <Settlements />)}
            {R('/cash', ['finance'], <CashBank />)}
            {R('/journals', ['finance'], <Journals />)}
            {R('/accounts', ['finance'], <Accounts />)}
            {R('/periods', ['finance'], <Periods />)}
            {R('/reports/:name', [], <Reports />)}
            {R('/analysis', ['analysis'], <Analysis />)}
            {R('/users', ['system'], <Users />)}
            {R('/roles', ['system'], <Roles />)}
            {R('/settings', ['system'], <Settings />)}
            {R('/audit', ['system', 'audit_view'], <Audit />)}
            {R('/backup', ['system'], <Backup />)}
            <Route path="/account" element={<MyAccount />} />
            <Route path="*" element={<Navigate to={home} replace />} />
          </Routes>
        </main>
      </div>
    </AuthCtx.Provider>
  )
}

export default function App() {
  const [user, setUser] = useState(null)
  const [ready, setReady] = useState(false)
  useEffect(() => {
    setUnauthorizedHandler(() => setUser(null))
    if (!auth.token) { setReady(true); return }
    GET('/api/me').then(setUser).catch(() => auth.set(null)).finally(() => setReady(true))
  }, [])
  if (!ready) return null
  return (
    <ToastProvider>
      <HashRouter>
        {user ? <Shell user={user} setUser={setUser} /> : <Login onLogin={setUser} />}
      </HashRouter>
    </ToastProvider>
  )
}
