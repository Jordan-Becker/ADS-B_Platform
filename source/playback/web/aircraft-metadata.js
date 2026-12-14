'use strict';
(() => {
  const minuteMS = 60000, dayMS = 86400000;
  const tar = '/tar1090/';
  const empty = new Map();
  const records = new Map(), archivedFrames = new Map(), archivedDays = new Map();
  const blocks = new Map(), resolved = new Map(), waiting = new Set(), pending = new Set();
  let descriptors=null, nextTypesAttempt=0;
  const typeJob='@types';
  let folder = null, controller = null, discovering = false, afterLookup = null, pendingPaint = 0;
  function put(map, key, value, limit) {
    map.delete(key);
    map.set(key,value);
    if(map.size>limit) map.delete(map.keys().next().value);
    return value;
  }
  function typeCode(value) {
    if(typeof value!=='string') return '';
    value=value.trim().toUpperCase();
    return /^[0-9A-Z]{2,4}$/.test(value) && value!=='ZZZZ' ? value : '';
  }
  function normalize(record) {
    if(!record || typeof record!=='object') return null;
    const t=typeCode(record.t) || typeCode(record.typeDesignator);
    const cat=typeof record.category==='string'?record.category.trim().toUpperCase():'';
    const category=/^[ABC][1-7]$/.test(cat)?cat:'';
    const desc=typeof record.descType==='string'?record.descType.toUpperCase():'';
    const descType=/^[A-Z][0-9][A-Z]$/.test(desc)?desc:'';
    if(!t && !category && !descType) return null;
    const key=[t,category,descType].join('|');
    return records.get(key)||put(records,key,{t,category,descType},2048);
  }
  function changed() {
    if(afterLookup && !pendingPaint) {
      pendingPaint=requestAnimationFrame(()=>{
        pendingPaint=0;
        if(afterLookup)afterLookup();
      });
    }
  }

  function archived(byStamp) {
    for(const [stamp,aircraft] of byStamp) {
      const min=Math.floor(stamp/minuteMS), day=Math.floor(stamp/dayMS);
      const frames=archivedFrames.get(min)||put(archivedFrames,min,new Map(),10);
      const dayHints=archivedDays.get(day)||put(archivedDays,day,new Map(),2);
      const frame=new Map();
      for(const [id,record] of Object.entries(aircraft)) {
        let hint=normalize(record);
        if(!hint)continue;
        // A non-ICAO address may be temporary. Use only its recorded sample.
        if(id[0]!=='~') {
          hint=carryRecordedType(hint,dayHints.get(id));
          put(dayHints,id,hint,8192);
        }
        frame.set(id,hint);
      }
      frames.set(stamp,frame);
    }
    changed();
  }

  // tar1090-db publishes local JSON shards named <hex-prefix>.js. An entry is
  // indexed by its remaining hex digits; 'children' points to smaller shards.
  // Fetch only shards needed by visible traffic, independent of playback speed.
  async function request(path, signal, html=false) {
    const timeout=new AbortController();
    const cancel=()=>timeout.abort();
    if(signal.aborted)cancel();
    signal.addEventListener('abort',cancel,{once:true});
    const timer=setTimeout(cancel,5000);
    try {
      const r=await fetch(path,{signal:timeout.signal,mode:'same-origin',redirect:'error'});
      if(r.status===404||r.status===410)return null;
      if(!r.ok)throw Error('Registry request failed');
      if(!html) {
        // Some lighttpd configurations serve a *.gz file as opaque gzip
        // instead of attaching Content-Encoding; the file bytes identify it.
        const bytes=new Uint8Array(await r.arrayBuffer());
        if(bytes[0]===31 && bytes[1]===139) {
          const stream=new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
          return await new Response(stream).json();
        }
        return JSON.parse(new TextDecoder().decode(bytes));
      }
      return await r.text();
    } finally {signal.removeEventListener('abort',cancel); clearTimeout(timer);}
  }

  async function discover(signal) {
    const version=await request(tar+'version.json',signal).catch(()=>null);
    if(signal.aborted)return;
    if(typeof version?.databaseVersion==='string' && /^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$/.test(version.databaseVersion))
      return tar+'db-'+version.databaseVersion+'/';
    // Older tar1090 pages embed the active folder in an inline declaration.
    const html=await request(tar,signal,true).catch(()=>null);
    const match=typeof html==='string' && html.match(/\b(?:let|const|var)\s+databaseFolder\s*=\s*["'](?:\.\/)?(db(?:-[A-Za-z0-9._-]+)?)\/?["']/);
    return tar+(match?match[1]:'db')+'/';
  }
  function decodeBlock(prefix, doc) {
    const children=new Set(), types=new Map();
    if(Array.isArray(doc?.children)) {
      for(const code of doc.children) {
        if(typeof code!=='string')continue;
        const child=code.toUpperCase();
        if(child.length===prefix.length+1 && child.startsWith(prefix) && /^[A-F0-9]+$/.test(child))children.add(child);
      }
    }
    for(const [suffix,entry] of Object.entries(doc||{})) {
      if(prefix.length+suffix.length!==6 || !/^[a-f0-9]+$/i.test(suffix))continue;
      const type=typeCode(Array.isArray(entry)?entry[1]:entry?.t);
      if(type)types.set(suffix.toUpperCase(),type);
    }
    return {children,types};
  }
  async function getTable(name, signal) {
    const doc=await request(folder+name+'.js',signal);
    return doc!==null ? doc : request(folder+name+'.js.gz',signal);
  }
  async function load(prefix, signal) {
    if(prefix===typeJob) {
      let table=await getTable('icao_aircraft_types2',signal);
      if(table===null)table=await getTable('icao_aircraft_types',signal);
      if(signal.aborted)return;
      descriptors=new Map();
      for(const [type,record] of Object.entries(table||{})) {
        const desc=Array.isArray(record)?record.find(v=>typeof v==='string' && /^[A-Z][0-9][A-Z]$/.test(v)):
          record?.descType||record?.desc;
        if(typeof desc==='string' && /^[A-Z][0-9][A-Z]$/.test(desc))descriptors.set(type.toUpperCase(),desc);
      }
      return;
    }
    let doc=await getTable(prefix,signal);
    if(doc===null && prefix.toLowerCase()!==prefix)
      doc=await getTable(prefix.toLowerCase(),signal);
    if(signal.aborted)return;
    if(doc===null) {
      put(blocks,prefix,{children:new Set(),types:empty},96);
    } else {
      if(typeof doc!=='object' || Array.isArray(doc))throw Error('Invalid aircraft registry');
      put(blocks,prefix,decodeBlock(prefix,doc),96);
    }
  }
  function pump() {
    if(!controller || !afterLookup || !waiting.size)return;
    const signal=controller.signal;
    if(!folder) {
      if(discovering)return;
      discovering=true;
      discover(signal).then(path=>{if(path && !signal.aborted)folder=path;}).finally(()=>{
        if(!signal.aborted) {discovering=false; pump();}
      }); return;
    }
    while(waiting.size && pending.size<2) {
      const prefix=waiting.values().next().value;
      waiting.delete(prefix); pending.add(prefix);
      load(prefix,signal).catch(()=>{
        if(signal.aborted)return;
        if(prefix===typeJob)nextTypesAttempt=Date.now()+60000;
        else put(blocks,prefix,{retry:Date.now()+60000},96);
      }).finally(()=>{
        if(!signal.aborted){pending.delete(prefix); pump(); changed();}
      });
    }
  }
  function registry(id) {
    if(!controller || !/^[0-9a-f]{6}$/i.test(id))return null;
    if(resolved.has(id))return resolved.get(id);
    const hex=id.toUpperCase();
    for(let length=1;length<6;length++){
      const prefix=hex.slice(0,length);
      const block=blocks.get(prefix);
      if(!block || block.retry) {
        if((!block || Date.now()>=block.retry) && !pending.has(prefix) && waiting.size<128) {
          waiting.add(prefix); pump();
        }
        return null;
      }
      const type=block.types.get(hex.slice(length));
      if(type)return put(resolved,id,normalize({t:type}),8192);
      if(!block.children.has(hex.slice(0,length+1)))break;
    }
    return put(resolved,id,null,8192);
  }
  function descriptor(t) {
    if(!t) return '';
    if(descriptors)return descriptors.get(t)||'';
    if(controller && !pending.has(typeJob) && Date.now()>=nextTypesAttempt) {
      waiting.add(typeJob); pump();
    }
    return '';
  }
  const merged=new WeakMap();
  function join(source,t,category,descType) {
    // Common category-only samples share the answer across aircraft and paints.
    const key=t+'|'+descType;
    let options=merged.get(source);
    if(!options){options=new Map();merged.set(source,options);}
    if(options.has(key))return options.get(key);
    const result=(source.t || !category || window.StationPlaneIcons.compatible(category,t,descType))
      ? normalize({t, category, descType}) : source;
    options.set(key,result);return result;
  }
  // The decoder may omit a database model from a later snapshot. Prefer an
  // adjacent recorded identification to today's registry for the same address.
  function carryRecordedType(point, previous) {
    if(!point || point.t || !previous?.t)return point;
    if(point.descType && previous.descType && point.descType!==previous.descType)return point;
    return join(point,previous.t,point.category,point.descType || previous.descType);
  }
  function lookup(id, stamp) {
    if(typeof id!=='string' || !Number.isFinite(stamp))return null;
    const point=archivedFrames.get(Math.floor(stamp/minuteMS))?.get(stamp)?.get(id);
    const daily=archivedDays.get(Math.floor(stamp/dayMS))?.get(id);
    const hinted=point?carryRecordedType(point,daily):daily;
    if(hinted?.t) {
      if(hinted.descType)return hinted;
      const descriptorType=descriptor(hinted.t);
      return descriptorType?join(hinted,hinted.t,hinted.category,descriptorType):hinted;
    }
    const local=registry(id);
    if(!local)return hinted||null;
    const descType=hinted?.descType || descriptor(local.t);
    if(hinted)return join(hinted,local.t,hinted.category,descType);
    return descType?join(local,local.t,'',descType):local;
  }

  window.StationAircraftMetadata={
    lookup, archived,
    open(redraw) {
      if(controller)return;
      controller=new AbortController(); afterLookup=redraw;
    },
    close() {
      afterLookup=null;
      controller?.abort(); controller=null; discovering=false;
      pending.clear(); waiting.clear();
      if(pendingPaint)cancelAnimationFrame(pendingPaint);
      pendingPaint=0;
    }
  };
})();
