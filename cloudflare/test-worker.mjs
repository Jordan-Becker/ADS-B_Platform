import test from 'node:test'
import assert from 'node:assert/strict'
import {DatabaseSync} from 'node:sqlite'
import {createHash,randomBytes} from 'node:crypto'
import worker from './worker.mjs'

const sha = s => createHash('sha256').update(s).digest('hex')
const token = () => randomBytes(32).toString('hex')
const secret = token(), radio = token(), other = token(), third = token()
const origin = 'https://test.example.workers.dev'
const D1 = () => {
  const sql = new DatabaseSync(':memory:')
  return {async batch(items){for(const q of items)await q.run()}, prepare(query) {
    let args = []
    const stmt = sql.prepare(query)
    return {bind(...a){ args = a; return this },
      async all(){return {results:stmt.all(...args)}},
      async first(){return stmt.get(...args) || null},
      async run(){return {meta:stmt.run(...args)}}}
  }}
}
const environment = DB => ({DB,OWNER_SHA256:sha(secret),SHOP_SHA256:sha(radio),SECOND_SHA256:sha(other),
  THIRD_SHA256:sha(third),INSTALL_TAG:token().slice(0,32)})
function api(env) {
  return (path, opts={}) => worker.fetch(new Request(origin+path,opts),env)
}
const signIn = (password,remember='yes',site=origin) => ({method:'POST',headers:{origin:site},
  body:new URLSearchParams({password,remember})})
const pulse = (key,payload) => ({method:'POST',headers:{Authorization:'Bearer '+key,
  'Content-Type':'application/json'},body:JSON.stringify(payload)})
const cookieOf = res => res.headers.get('set-cookie').split(';')[0]
const normal = {rtt_ms:22,healthy:true,aircraft:55}

test('private by default, POST redirect, expiry, cross-origin, sign out and retry',async()=>{
  const env = environment(D1()), req=api(env)
  assert.equal((await api({})('/')).status,503)
  assert.equal((await req('/healthz')).status,200)
  for (const page of ['/','/demo']) assert.equal((await req(page)).headers.get('location'),'/login')
  for (const path of ['/api/status','/api/demo','/api/pulse']) {
    const resp = await req(path,path.endsWith('pulse')?pulse(secret,normal):{})
    assert.equal(resp.status,401)
    assert.match(resp.headers.get('cache-control'),/no-store/)
  }
  for (const path of ['/login','/login.js','/style.css','/app.js']) {
    const resp = await req(path)
    assert.equal(resp.status,200)
    assert.ok((await resp.text()).length>50)
  }
  assert.equal((await req('/login',signIn(secret,'yes','https://elsewhere.example'))).status,403)
  for (const pass of ['wrong',radio,'b'.repeat(1025)]) {
    const res = await req('/login',signIn(pass))
    assert.equal(res.status,303)
    assert.equal(res.headers.get('location'),'/login?error=1')
    assert.equal(res.headers.get('set-cookie'),null)
  }
  const res = await req('/login',signIn(secret)), cookie=cookieOf(res)
  assert.equal(res.headers.get('location'),'/')
  assert.match(res.headers.get('set-cookie'),/^__Host-.*; Path=\/; HttpOnly; Secure; SameSite=Lax; Max-Age=2592000$/)
  const get = {headers:{cookie}}
  assert.equal((await req('/',get)).status,200)
  assert.equal((await req('/api/status?hours=88',get)).status,400)
  assert.equal((await req('/logout',{method:'POST',headers:{cookie}})).status,403)
  const out = await req('/logout',{method:'POST',headers:{cookie,origin}})
  assert.match(out.headers.get('set-cookie'),/Max-Age=0/)
  assert.equal((await req('/api/status',get)).status,401)
  const temp=await req('/login',signIn(secret,''))
  assert.doesNotMatch(temp.headers.get('set-cookie'),/Max-Age/)
  await env.DB.prepare('UPDATE sessions45 SET expires=1').run()
  assert.equal((await req('/api/status',{headers:{cookie:cookieOf(temp)}})).status,401)
})

test('separate receiver tokens, payload limits, private browser test, scheduled D1 work and demo isolation',async()=>{
  const env = environment(D1()), req=api(env)
  await worker.scheduled({scheduledTime:0},env)
  const cookie=cookieOf(await req('/login',signIn(secret))), get={headers:{cookie}}
  const status = async path => (await req(path||'/api/status',get)).json()
  assert.equal((await status('/api/demo?hours=1')).preview,true)
  assert.equal((await status()).receivers.length,0)
  for (const invalid of [{...normal,location:'somewhere'},[],null,{...normal,aircraft:-1},
    {...normal,healthy:5},{...normal,rtt_ms:1.5},{...normal,unwanted:'x'.repeat(2048)}])
    assert.equal((await req('/api/pulse',pulse(radio,invalid))).status,400)
  for (const key of [radio,other,third]) assert.equal((await req('/api/pulse',pulse(key,normal))).status,204)
  const check = {method:'POST',headers:{cookie,origin,'content-type':'application/json','X-ADSB-Check':'browser'},
    body:JSON.stringify({rtt_ms:null})}
  assert.equal((await req('/api/browser',check)).status,200)
  const live = await status('/api/status?hours=168')
  assert.deepEqual(live.receivers.map(r=>r.name),['Browser-test','Receiver-2','Receiver-3','Shop-Pi'])
  assert.equal(live.receivers[3].aircraft,55)
  assert.equal(live.preview,false)
  for (const key of [secret,radio,env.OWNER_SHA256,cookie]) assert.equal(JSON.stringify(live).includes(key),false)
  const faulty=environment({prepare(){throw new Error('private db internals')}})
  const error=await api(faulty)('/api/pulse',pulse(radio,normal))
  assert.equal(error.status,503)
  assert.doesNotMatch(await error.text(),/private db internals/)
})

test('only the bridge enrolls a named receiver, pacing and consent removal', async()=>{
  const sync=token(), receiver=token(), id='123456abcdef'
  const req=api({...environment(D1()),SYNC_SHA256:sha(sync)})
  const send=async key=>{
    const o=pulse(key,normal)
    o.headers['X-ADSB-Adaptive']='1'
    return req('/api/pulse',o)
  }
  const roster={members:[{id,name:'Wing-North',sha:sha(receiver)}],leave:[]}
  const fleet=(body=roster,key=sync)=>req('/api/fleet',pulse(key,body))
  for (const key of [receiver,secret,radio]) assert.equal((await fleet(roster,key)).status,401)
  assert.equal((await send(receiver)).status,401)
  assert.equal((await send(radio)).headers.get('X-ADSB-Interval'),'1')
  const bad=await fleet({members:[{...roster.members[0],location:'nope'}],leave:[]})
  assert.equal(bad.status,400)
  assert.deepEqual((await (await fleet()).json()).confirmed,[id])
  assert.equal((await send(receiver)).headers.get('X-ADSB-Interval'),'2')
  const {cloud}=await (await fleet()).json()
  const item=cloud.receivers.find(r=>r.id===id)
  assert.equal(item.name,'Wing-North')
  assert.equal(item.interval_s,2)
  assert.equal(item.pulses_today,1)
  assert.ok(item.series.length<=60)
  const cookie=cookieOf(await req('/login',signIn(secret)))
  const status=async()=> (await req('/api/status',{headers:{cookie}})).json()
  const view=await status()
  assert.ok(view.receivers.some(r=>r.name==='Wing-North'))
  for(const hidden of [sync,receiver,sha(receiver),sha(sync)])assert.ok(!JSON.stringify({cloud,view}).includes(hidden))
  assert.equal((await fleet({members:[],leave:[id]})).status,200)
  assert.equal((await send(receiver)).status,401)
  assert.deepEqual((await status()).receivers.map(r=>r.name),['Shop-Pi'])
})
