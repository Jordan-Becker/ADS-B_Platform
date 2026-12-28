// Only the private station bridge can register digests. A receiver key can
// post its own measurements, never read a roster or enroll other receivers.
import {fleetWindows} from './history.mjs'
const matches = (v,re) => typeof v==='string' && re.test(v)
const validID = v => matches(v,/^[a-f0-9]{12}$/)
const tag = id => 'rx.'+id
const LIMIT=16  // plus three manual keys and one browser trial
const list = async db => (await db.prepare('SELECT id, label, digest FROM stations45').all()).results
export async function setupFleet(db) {
  await db.prepare('CREATE TABLE IF NOT EXISTS stations45(id TEXT PRIMARY KEY,label TEXT NOT NULL,digest TEXT UNIQUE NOT NULL)').run()
}
export async function resolveKey(db,digest) {
  const item=await db.prepare('SELECT id FROM stations45 WHERE digest=?').bind(digest).first()
  return item ? tag(item.id) : null
}
function labelFor(item, roster) {
  const dup=roster.filter(r=>r.label.toLowerCase()===item.label.toLowerCase()).length>1 ||
    ['browser-test','shop-pi','receiver-2','receiver-3'].includes(item.label.toLowerCase())
  return dup ? item.label+' · '+item.id.slice(-6) : item.label
}
export async function named(db,view) {
  if(!view.receivers.some(r=>r.name.startsWith('rx.'))) return view
  const roster=await list(db)
  view.receivers=view.receivers.flatMap(r=>{
    if (!r.name.startsWith('rx.')) return [r]
    const item=roster.find(i=>tag(i.id)===r.name)
    return item ? [{...r,name:labelFor(item,roster)}] : []
  })
  return view
}
function chart(series) {
  const bins=[]
  for (let i=Math.max(0,series.length-360);i<series.length;i+=6) {
    const group=series.slice(i,i+6)
    const average=k=>{
      const values=group.map(x=>x[k]).filter(Number.isFinite)
      if(!values.length || (k===2 && values.length!==group.length))return null
      return Math.round(values.reduce((a,b)=>a+b,0)*100/values.length)/100
    }
    bins.push([group[0][0],average(1),average(2)])
  }
  return bins
}
function compact(views,roster) {
  const [hour,,week]=views
  const monitor={gaps:week.monitor_gaps.slice(0,12)}
  const keys=['1','24','7']
  views.forEach((view,i)=>monitor['unknown'+keys[i]]=view.monitor_gap_s)
  const receivers=[]
  for (const [i,r] of hour.receivers.entries()) {
    const id=r.name.startsWith('rx.') ? r.name.slice(3) : r.name
    const rec=roster.find(s=>s.id===id)
    if(r.name.startsWith('rx.') && !rec)continue
    const row={id,name:rec?.label || r.name,series:chart(r.series),outages:week.receivers[i].outages.slice(0,12)}
    for (const k of ['last','since','pulses_today','interval_s','deadline','missed','online','awaiting','healthy','aircraft','rtt_ms']) row[k]=r[k]
    views.forEach((view,j)=>{
      const m=view.receivers[i]
      if(m.name!==r.name)throw Error('Inconsistent receiver order')
      row['uptime'+keys[j]]=m.uptime
      row['down'+keys[j]]=m.down_s
      row['unknown'+keys[j]]=m.unknown_s
    })
    receivers.push(row)
  }
  return {generated:hour.generated,monitor,receivers}
}
export async function synchronize(db,body,now,env) {
  if (!body || Object.keys(body).sort().join(',')!=='leave,members') return null
  const {members,leave}=body
  if (!Array.isArray(members) || members.length>LIMIT || !Array.isArray(leave) || leave.length>64 ||
      !leave.every(validID)) return null
  const reserved = [env.OWNER_SHA256,env.SYNC_SHA256,env.SHOP_SHA256,env.SECOND_SHA256,env.THIRD_SHA256]
  const ids=new Set(leave), seen=new Set(reserved)
  for(const m of members) {
    if(!m || Object.keys(m).sort().join(',')!=='id,name,sha' || !validID(m.id) || ids.has(m.id) ||
       !matches(m.name,/^[a-zA-Z0-9][a-zA-Z0-9_-]{2,23}$/) ||
       !matches(m.sha,/^[a-f0-9]{64}$/) || seen.has(m.sha)) return null
    ids.add(m.id); seen.add(m.sha)
  }
  const old=await list(db)
  const changes=[]
  for (const item of old) {
    if(!leave.includes(item.id)) continue
    changes.push(db.prepare('DELETE FROM stations45 WHERE id=?').bind(item.id),
      db.prepare('DELETE FROM health45 WHERE name=?').bind(tag(item.id)))
  }
  const active=old.filter(i=>!leave.includes(i.id))
  let n=active.length
  for (const m of members) {
    const current=active.find(t=>t.id===m.id)
    if(current?.label===m.name && current?.digest===m.sha)continue
    if(active.some(t=>t.id!==m.id && t.digest===m.sha))continue
    if(!current && n>=LIMIT)continue
    if(!current)n++
    changes.push(db.prepare('INSERT INTO stations45(id,label,digest) VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET label=excluded.label,digest=excluded.digest').bind(m.id,m.name,m.sha))
  }
  if(changes.length) await db.batch(changes)
  const roster=changes.length ? await list(db) : old
  return {cloud:compact(await fleetWindows(db,now),roster),
    confirmed:members.filter(m=>roster.some(r=>r.id===m.id && r.digest===m.sha)).map(m=>m.id)}
}
