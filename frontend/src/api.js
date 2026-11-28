// Small fetch wrapper: JSON in/out, bearer token, readable errors.
const TOKEN_KEY = 'erp_token'

export const auth = {
  get token() { return localStorage.getItem(TOKEN_KEY) },
  set(t) { t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY) },
}

let onUnauthorized = () => {}
export function setUnauthorizedHandler(fn) { onUnauthorized = fn }

export async function api(method, url, body) {
  const headers = { 'Content-Type': 'application/json' }
  if (auth.token) headers.Authorization = 'Bearer ' + auth.token
  let res
  try {
    res = await fetch(url, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) })
  } catch {
    throw new Error('Cannot reach the server — is the backend running?')
  }
  const data = await res.json().catch(() => ({}))
  if (res.status === 401 && !url.endsWith('/api/login')) {
    auth.set(null)
    onUnauthorized()
  }
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`)
  return data
}

export const GET = (url) => api('GET', url)
export const POST = (url, body = {}) => api('POST', url, body)
export const PUT = (url, body = {}) => api('PUT', url, body)
export const DEL = (url) => api('DELETE', url)

export function qs(params) {
  const p = Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '')
  return p.length ? '?' + new URLSearchParams(p).toString() : ''
}

// Simple in-memory cache for master lists (customers, products, ...)
const cache = {}
export async function lookup(name, url) {
  if (!cache[name]) cache[name] = GET(url).catch((e) => { delete cache[name]; throw e })
  return cache[name]
}
export function clearCache(name) {
  if (name) delete cache[name]
  else Object.keys(cache).forEach((k) => delete cache[k])
}
