// Run with the version of Miniflare supplied by the pinned Wrangler install.
import { Miniflare } from 'miniflare'
import {createHash, randomBytes} from 'node:crypto'
import assert from 'node:assert/strict'

const sha = k => createHash('sha256').update(k).digest('hex')
const password = randomBytes(16).toString('hex')
const token = randomBytes(32).toString('hex')
const origin = 'https://monitor.example.workers.dev'
const mf = new Miniflare({
  modules: true, scriptPath: 'worker.mjs', compatibilityDate: '2025-11-03',
  d1Databases: ['DB'], cf: false, host:'127.0.0.1',
  bindings: {OWNER_SHA256:sha(password), SHOP_SHA256:sha(token), INSTALL_TAG:randomBytes(16).toString('hex')}
})
const request = (path,options) => mf.dispatchFetch(origin+path,{...options,redirect:'manual'})
try {
  assert.equal((await request('/api/status')).status,401)
  const login = await request('/login',{method:'POST',headers:{origin,'Content-Type':'application/x-www-form-urlencoded'},
    body:'password='+password+'&remember=yes'})
  assert.equal(login.status,303)
  const cookie=login.headers.get('set-cookie').split(';')[0]
  const db=await mf.getD1Database('DB')
  const check=async ms => {
    const r=await request('/api/pulse',{method:'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},
        body:JSON.stringify({rtt_ms:ms,healthy:true,aircraft:17})})
    assert.equal(r.status,204)
  }
  await check(null)
  await new Promise(resolve=>setTimeout(resolve,5100))
  await check(37)
  const status=await request('/api/status?hours=168',{headers:{cookie}})
  assert.equal(status.status,200)
  const data=await status.json()
  assert.equal(data.preview,false)
  assert.equal(data.receivers.length,1)
  const [row]=data.receivers
  assert.equal(row.rtt_ms,37)
  assert.equal(row.aircraft,17)
  assert.equal(row.online,true)
  assert.equal((await db.prepare("SELECT rev FROM health45 WHERE name='Shop-Pi'").first()).rev,2)
  assert.equal((await request('/logout',{method:'POST',headers:{cookie,origin}})).status,303)
  assert.equal((await request('/api/status',{headers:{cookie}})).status,401)
  console.log('PASS - local workerd, D1, session and both live-format check-ins')
} finally {
  await mf.dispose()
}
