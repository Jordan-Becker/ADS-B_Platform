import { init, pulse, tick, snapshot, demo } from './history.mjs'
import { setupFleet, resolveKey, named, synchronize } from './fleet.mjs'
import { files } from './assets.mjs'

const security = {
  'Cache-Control': 'private, no-store',
  'Content-Security-Policy': "default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; img-src 'self' data:; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
  'X-Content-Type-Options': 'nosniff',
  'X-Frame-Options': 'DENY',
  'Referrer-Policy': 'same-origin',
  'Permissions-Policy': 'camera=(), microphone=(), geolocation=()',
  'Strict-Transport-Security': 'max-age=31536000'
}
const cookieName = '__Host-adsb45'
const encoder = new TextEncoder()
const ready = new WeakMap()
const hex = data => Array.from(new Uint8Array(data), b => b.toString(16).padStart(2, '0')).join('')
const digest = async s => hex(await crypto.subtle.digest('SHA-256', encoder.encode(s)))
const isHash = s => typeof s === 'string' && /^[0-9a-f]{64}$/.test(s)
const valid = env => env.DB && isHash(env.OWNER_SHA256) && isHash(env.SHOP_SHA256) &&
  env.OWNER_SHA256 !== env.SHOP_SHA256 && /^[0-9a-f]{32}$/.test(env.INSTALL_TAG || '')

function ensure(db) {
  if (!ready.has(db)) {
    const promise = (async () => {
      await db.prepare('CREATE TABLE IF NOT EXISTS sessions45 (id TEXT PRIMARY KEY, expires INTEGER NOT NULL)').run()
      await init(db)
      await setupFleet(db)
    })().catch(e => { ready.delete(db); throw e })
    ready.set(db, promise)
  }
  return ready.get(db)
}
const response = (body, status = 200, extra = {}) => new Response(body, {status, headers:{...security, ...extra}})
const json = (data, status = 200) => response(JSON.stringify(data), status, {'Content-Type':'application/json; charset=utf-8'})
const go = (location, cookie) => response(null, 303, {Location: location, ...(cookie ? {'Set-Cookie':cookie} : {})})
const session = (token, maxAge) => cookieName + '=' + token + '; Path=/; HttpOnly; Secure; SameSite=Lax' +
  (maxAge == null ? '' : '; Max-Age=' + maxAge)
const asset = name => response(files[name], 200, {'Content-Type': (
  name.endsWith('.js') ? 'text/javascript' : name.endsWith('.css') ? 'text/css' : 'text/html') + '; charset=utf-8'})
const deny = () => json({error:'Sign in required'}, 401)
const bad = () => json({error:'Invalid request'}, 400)

async function read(req, type,maximum=1024) {
  if ((req.headers.get('content-type') || '').split(';')[0].trim().toLowerCase() !== type ||
      Number(req.headers.get('content-length')) > maximum || !req.body) return null
  const reader = req.body.getReader()
  let length = 0, text = ''
  const decoder = new TextDecoder()
  for (;;) {
    const chunk = await reader.read()
    if (chunk.done) return text + decoder.decode()
    length += chunk.value.length
    if (length > maximum) { await reader.cancel(); return null }
    text += decoder.decode(chunk.value, {stream:true})
  }
}
async function sid(req, env) {
  const value = (req.headers.get('cookie') || '').split(';').map(x => x.trim())
    .find(x => x.startsWith(cookieName + '='))?.slice(cookieName.length + 1)
  return isHash(value) ? digest(env.OWNER_SHA256 + ':' + value) : null
}
async function receive(req, env, name, now) {
  const raw = await read(req, 'application/json')
  if (!raw) return bad()
  let body
  try { body = JSON.parse(raw) } catch { return bad() }
  const browser = name === 'Browser-test'
  if (!body || typeof body !== 'object' || Object.keys(body).sort().join(',') !==
        (browser ? 'rtt_ms' : 'aircraft,healthy,rtt_ms')) return bad()
  const {rtt_ms, healthy = null, aircraft = null} = body
  const optionalInt = (n, max) => n === null || (Number.isInteger(n) && n >= 0 && n <= max)
  if (!optionalInt(rtt_ms, 60000) || !optionalInt(aircraft, 100000) ||
      (healthy !== null && typeof healthy !== 'boolean')) return bad()
  await ensure(env.DB)
  const adaptive=req.headers.get('X-ADSB-Adaptive')==='1'
  const result=await pulse(env.DB,name,now,rtt_ms,healthy,aircraft,adaptive)
  const interval_s=result.interval_s
  return browser ? json({ok:true,interval_s}) : response(null,204,{'X-ADSB-Interval':String(interval_s)})
}

async function route(req, env) {
  const url = new URL(req.url), path = url.pathname
  const now = Date.now()/1000
  const get = req.method === 'GET'
  if (url.protocol !== 'https:') return response('HTTPS required', 403)
  if (!valid(env)) return response('Monitor setup incomplete', 503)
  if (!get && req.method !== 'POST') return response(null,405)
  if (get && path === '/healthz') return json({version:'4.5-cf3', installation:env.INSTALL_TAG})
  if (get && ['/style.css','/app.js','/login.js'].includes(path)) return asset(path.slice(1))
  if (get && path === '/login') return asset('login.html')
  if (path === '/api/fleet') {
    if(get)return response(null,405)
    const token=/^Bearer ([a-f0-9]{64})$/.exec(req.headers.get('authorization') || '')?.[1]
    if(!token || !isHash(env.SYNC_SHA256) || await digest(token)!==env.SYNC_SHA256)return deny()
    const raw=await read(req,'application/json',8192)
    let body
    try{body=JSON.parse(raw)}catch{return bad()}
    await ensure(env.DB)
    const result=await synchronize(env.DB,body,now,env)
    return result ? json(result) : bad()
  }
  if (path === '/api/pulse') {
    if (get) return response(null,405)
    const token = /^Bearer ([a-f0-9]{64})$/.exec(req.headers.get('authorization') || '')?.[1]
    if (!token) return deny()
    const hash = await digest(token)
    await ensure(env.DB)
    const name = hash === env.SHOP_SHA256 ? 'Shop-Pi' :
      hash === env.SECOND_SHA256 ? 'Receiver-2' : hash === env.THIRD_SHA256 ? 'Receiver-3' : await resolveKey(env.DB,hash)
    return name ? receive(req,env,name,now) : deny()
  }
  if (!get && req.headers.get('origin') !== url.origin) return response(null,403)
  if (!get && path === '/login') {
    const data = await read(req,'application/x-www-form-urlencoded')
    if (!data) return go('/login?error=1')
    const form = new URLSearchParams(data)
    const pass = form.get('password')
    if (!pass || (await digest(pass)) !== env.OWNER_SHA256) return go('/login?error=1')
    await ensure(env.DB)
    const token = hex(crypto.getRandomValues(new Uint8Array(32)))
    const remember = form.get('remember') === 'yes'
    const lifetime = remember ? 30*86400 : 43200
    const id = await digest(env.OWNER_SHA256 + ':' + token)
    await env.DB.prepare('INSERT INTO sessions45 (id,expires) VALUES (?,?)').bind(id,now+lifetime).run()
    return go('/',session(token,remember ? lifetime : null))
  }
  const id = await sid(req,env)
  if (id) await ensure(env.DB)
  if (!get && path === '/logout') {
    if (id) await env.DB.prepare('DELETE FROM sessions45 WHERE id=?').bind(id).run()
    return go('/login',session('',0))
  }
  if (!id || !(await env.DB.prepare('SELECT expires FROM sessions45 WHERE id=? AND expires>?').bind(id,now).first())) {
    return path.startsWith('/api/') ? deny() : go('/login')
  }
  if (get && (path === '/' || path === '/demo')) return asset('index.html')
  if (get && (path === '/api/status' || path === '/api/demo')) {
    const hours = Number(url.searchParams.get('hours') || 24)
    if (![1,24,168].includes(hours)) return bad()
    return json(path === '/api/demo' ? await demo(now,hours) : await named(env.DB,await snapshot(env.DB,now,hours)))
  }
  if (!get && path === '/api/browser' && req.headers.get('X-ADSB-Check') === 'browser')
    return receive(req,env,'Browser-test',now)
  return response(null,404)
}

export default {
  async fetch(req,env) {
    try { return await route(req,env) }
    catch { return json({error:'Monitor temporarily unavailable. Check the D1 binding and account limits.'},503) }
  },
  async scheduled(event,env) {
    if (!valid(env)) throw new Error('Incomplete configuration')
    const now = Date.now()/1000
    await ensure(env.DB)
    await tick(env.DB,now)
    if (new Date(event.scheduledTime).getUTCMinutes() === 0)
      await env.DB.prepare('DELETE FROM sessions45 WHERE expires<=?').bind(now).run()
  }
}
