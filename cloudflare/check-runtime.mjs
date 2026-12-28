// Run with the same Wrangler and workerd combination as the Windows setup.
// No live Cloudflare account, production database or public network listener.
import assert from 'node:assert/strict'
import {createHash,randomBytes} from 'node:crypto'
import {mkdtempSync,readFileSync,copyFileSync,writeFileSync,rmSync} from 'node:fs'
import {join,resolve} from 'node:path'
import {tmpdir} from 'node:os'
import {spawn,execFileSync} from 'node:child_process'
import https from 'node:https'
import {setTimeout as pause} from 'node:timers/promises'

const sha = k => createHash('sha256').update(k).digest('hex')
const password = randomBytes(16).toString('hex')
const token = randomBytes(32).toString('hex')
const syncKey = randomBytes(32).toString('hex')
const autoKey = randomBytes(32).toString('hex')
const folder = mkdtempSync(join(tmpdir(),'monitor45-'))
const origin = 'https://127.0.0.1:8787'
const cfg = {
  name:'adsb-test', main:'worker.mjs', compatibility_date:'2025-11-03',
  workers_dev:true, preview_urls:false, send_metrics:false,
  d1_databases:[{binding:'DB',database_name:'adsb-test'}],
  triggers:{crons:['* * * * *']},
  vars:{SYNC_SHA256:sha(syncKey),OWNER_SHA256:sha(password),SHOP_SHA256:sha(token),INSTALL_TAG:randomBytes(16).toString('hex')}
}
for (const f of ['worker.mjs','assets.mjs','history.mjs','fleet.mjs']) copyFileSync(f,join(folder,f))
writeFileSync(join(folder,'wrangler.json'),JSON.stringify(cfg))
execFileSync('openssl',['req','-x509','-newkey','rsa:2048','-nodes','-days','1',
  '-subj','/CN=localhost','-addext','subjectAltName=IP:127.0.0.1','-keyout','key.pem','-out','cert.pem'],
  {cwd:folder,stdio:'ignore'})
const ca = readFileSync(join(folder,'cert.pem'))
const cli = spawn(process.execPath,[resolve('node_modules/wrangler/bin/wrangler.js'),'dev','--local','--ip','127.0.0.1',
  '--port','8787','--local-protocol','https','--https-cert-path','cert.pem','--https-key-path','key.pem'],
  {cwd:folder,stdio:['ignore','inherit','inherit'],detached:true})
function request(path,options={}) {
  return new Promise((resolve,reject)=>{
    const req=https.request(origin+path,{ca,method:options.method||'GET',headers:options.headers||{},timeout:5000}, res=>{
      let content=''
      res.on('data',b=>content+=b)
      res.on('end',()=>resolve({status:res.statusCode,headers:res.headers,content}))
    })
    req.on('timeout',()=>req.destroy(new Error('Local request timeout')))
    req.on('error',reject)
    req.end(options.body)
  })
}
try {
  for(let i=0;i<60;++i) {
    if(cli.exitCode!==null) throw new Error('Local Wrangler exited')
    try { if ((await request('/healthz')).status===200) break } catch {}
    await pause(500)
  }
  assert.equal((await request('/api/status')).status,401)
  const login = await request('/login',{method:'POST',headers:{origin,'Content-Type':'application/x-www-form-urlencoded'},
    body:'password='+password+'&remember=yes'})
  assert.equal(login.status,303)
  const cookie=login.headers['set-cookie'][0].split(';')[0]
  for(const ms of [null,37]) {
    if(ms) await pause(5100)
    const r=await request('/api/pulse',{method:'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},
        body:JSON.stringify({rtt_ms:ms,healthy:true,aircraft:17})})
    assert.equal(r.status,204)
  }
  const status=await request('/api/status?hours=168',{headers:{cookie}})
  assert.equal(status.status,200)
  const data=JSON.parse(status.content)
  assert.equal(data.preview,false)
  assert.equal(data.receivers.length,1)
  const [row]=data.receivers
  assert.equal(row.rtt_ms,37)
  assert.equal(row.aircraft,17)
  assert.equal(row.online,true)
  // Confirm a second station can join and leave via a real D1 batch.
  const autoID='bbcc10203040'
  const sync=(members,leave)=>request('/api/fleet',{method:'POST',
    headers:{Authorization:'Bearer '+syncKey,'Content-Type':'application/json'},
    body:JSON.stringify({members,leave})})
  const rx=()=>request('/api/pulse',{method:'POST',headers:{Authorization:'Bearer '+autoKey,
    'Content-Type':'application/json','X-ADSB-Adaptive':'1'},
    body:JSON.stringify({rtt_ms:18,healthy:true,aircraft:5})})
  assert.equal((await rx()).status,401)
  const added=await sync([{id:autoID,name:'Nearby',sha:sha(autoKey)}],[])
  assert.equal(added.status,200)
  assert.deepEqual(JSON.parse(added.content).confirmed,[autoID])
  const first=await rx()
  assert.equal(first.status,204)
  assert.equal(first.headers['x-adsb-interval'],'2')
  const report=JSON.parse((await sync([],[])).content).cloud
  assert.equal(report.receivers.find(r=>r.id===autoID).rtt_ms,18)
  assert.equal((await sync([],[autoID])).status,200)
  assert.equal((await rx()).status,401)
  assert.equal((await request('/logout',{method:'POST',headers:{cookie,origin}})).status,303)
  assert.equal((await request('/api/status',{headers:{cookie}})).status,401)
  console.log('PASS - local workerd, D1, session and both live-format check-ins')
} finally {
  if(cli.exitCode===null) process.kill(-cli.pid,'SIGTERM')
  await pause(500)
  rmSync(folder,{recursive:true,force:true})
}
