'use strict';
(() => {
  const el = name => document.getElementById('sh-' + name);
  const page = document.getElementById('page-shared');
  if (!page) return;
  const waiting = document.documentElement.hasAttribute('data-waiting');
  const text = (id, value) => {
    if (el(id).textContent !== value) el(id).textContent = value;
  };
  const states = {
    waiting: ['Waiting for receiver', 'Open a radio recording to view its messages.'],
    checking: ['Checking feed…', 'Waiting for the latest samples.'],
    listening: ['Listening', 'Open a recording or try the sample.'],
    connected: ['Connected', 'Samples are grouped by aircraft address. Each aircraft leaves the list 90 seconds after its last report.'],
    offline: ['Feed offline', 'Waiting for the local receiver to reconnect.'],
    clock: ['Check clocks', 'The timestamp is outside the expected time range.'],
    delayed: ['Feed delayed', 'Waiting for a fresh update from the sharing service.'],
    missing: ['No local feed', 'Open a radio recording or try the sample.'],
    file: ['Recorded traffic', 'This recording is open only in your browser. Messages are listed newest first.'],
    demo: ['Sample recording', 'Two simulated aircraft. Select TEST124 or TEST382 to check the timestamps and radio messages.']
  };
  const pageSize = 20;
  const format = n => n.toLocaleString('en-US');
  const byteHex = Array.from({length:256}, (_,i) => i.toString(16).padStart(2,'0').toUpperCase());
  const bytesHex = bytes => {
    let result = '';
    for (const b of bytes) result += byteHex[b];
    return result;
  };
  const clock = zone => new Intl.DateTimeFormat('en-GB', {
    timeZone:zone, hour:'2-digit', minute:'2-digit', second:'2-digit', hourCycle:'h23'
  });
  const date = zone => new Intl.DateTimeFormat('en-US', {
    timeZone:zone, day:'numeric', month:'short', year:'numeric', hour:'2-digit', minute:'2-digit',
    second:'2-digit', hourCycle:'h23', timeZoneName:'short'
  });
  const utc = date('UTC'), station = date(window.AdsbStation.tz);
  let time = clock('UTC');
  const shortTime = us => time.format(Math.floor(us/1000));
  const fullTime = us => shortTime(us) + '.' + String(us%1000000).padStart(6,'0');
  const datePair = us => utc.format(Math.floor(us/1000)) + ' · ' + station.format(Math.floor(us/1000));
  let snapshot = null, selected = '', offset = 0, paused = false, pending = null, loading = false;
  const liveMode = () => !snapshot?.file;
  const validTime = n => Number.isSafeInteger(n) && n >= 946684800000000;
  function address(dfByte, hex) {
    const df = dfByte >> 3, cf = dfByte & 7;
    if (df === 17 || (df === 18 && cf === 0)) return hex;
    if (df === 18 && cf === 1) return '~' + hex;
    return '';
  }

  function liveData(data) {
    if (data?.version !== 1 || !['listening','connected','offline','clock'].includes(data.state) ||
        !Array.isArray(data.aircraft) || data.aircraft.length > 8192) throw Error('Invalid feed.');
    if (!['listening','connected'].includes(data.state)) return {state:data.state, aircraft:[]};
    const now = Date.now()/1000;
    if (!Number.isFinite(data.generated) || now - data.generated > 20) return {state:'delayed',aircraft:[]};
    if (data.generated - now > 20) return {state:'clock',aircraft:[]};
    const byHex = new Map();
    for (const a of data.aircraft) {
      if (!a || typeof a.hex !== 'string' || !/^~?[A-F0-9]{6}$/.test(a.hex) ||
          typeof a.flight !== 'string' || !/^[A-Z0-9 ]{0,8}$/.test(a.flight) ||
          !validTime(a.first) || !validTime(a.last) || a.first > a.last ||
          !Number.isSafeInteger(a.count) || !Array.isArray(a.rows) || !a.rows.length ||
          a.rows.length > pageSize || a.count < a.rows.length || byHex.has(a.hex)) throw Error('Invalid aircraft.');
      for (const row of a.rows) {
        if (!Array.isArray(row) || row.length !== 3) throw Error('Invalid message.');
        const [stamp, level, hex] = row;
        if (!validTime(stamp) || stamp < a.first || stamp > a.last ||
            (level !== null && (!Number.isInteger(level) || level < 0 || level > 255)) ||
            typeof hex !== 'string' || !/^[A-F0-9]{28}$/.test(hex) ||
            address(parseInt(hex.slice(0,2),16),hex.slice(2,8)) !== a.hex) throw Error('Invalid message.');
      }
      a.rows.sort((x,y) => y[0]-x[0]);
      if (a.rows[0][0] !== a.last) throw Error('Invalid last message.');
      if (data.generated - a.last/1e6 <= 90 && a.last/1e6 - data.generated <= 31) byHex.set(a.hex,a);
    }
    return {state:byHex.size ? 'connected' : 'listening', generated:data.generated, aircraft:[...byHex.values()]};
  }

  // Validate direct 112-bit extended squitters. Ignore hardware clock bytes except for the MLAT marker.
  function validParity(bytes, start) {
    let remainder = 0;
    for (let j=start; j<start+14; j++) {
      remainder ^= bytes[j] << 16;
      for (let i=0; i<8; i++) remainder = ((remainder << 1) ^ (remainder & 0x800000 ? 0xfff409 : 0)) & 0xffffff;
    }
    return remainder === 0;
  }
  function flightName(bytes, start) {
    const type = bytes[start+4] >> 3;
    if (type < 1 || type > 4) return '';
    let name = '';
    for (let i=start+5; i<start+11; i+=3) {
      const group = (bytes[i] << 16) | (bytes[i+1] << 8) | bytes[i+2];
      for (const shift of [18,12,6,0]) {
        const code = (group >> shift) & 63;
        name += code >= 1 && code <= 26 ? String.fromCharCode(64+code) :
                code >= 48 && code <= 57 ? String.fromCharCode(code) : ' ';
      }
    }
    return name.trim();
  }
  const fileLimit = 16*1024*1024;
  async function unpack(file) {
    if (!file.size || file.size > fileLimit) throw Error('Choose a nonempty radio recording up to 16 MiB.');
    const magic = new Uint8Array(await file.slice(0,2).arrayBuffer());
    if (magic[0] !== 31 || magic[1] !== 139) return new Uint8Array(await file.arrayBuffer());
    if (!window.DecompressionStream) throw Error('This browser cannot open gzip. Try a current browser.');
    const reader = file.stream().pipeThrough(new DecompressionStream('gzip')).getReader();
    const bytes = new Uint8Array(fileLimit);
    let length = 0;
    try {
      while (true) {
        const {value,done} = await reader.read();
        if (done) break;
        if (length + value.length > bytes.length) throw Error('This recording expands beyond 16 MiB.');
        bytes.set(value,length);
        length += value.length;
      }
    } finally { await reader.cancel().catch(() => {}); }
    return bytes.subarray(0,length);
  }
  function readMinute(bytes) {
    const view = new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);
    if (bytes.length < 41 || (bytes.length-16)%25 || String.fromCharCode(...bytes.subarray(0,8)) !== 'SWRADIO1')
      throw Error('Choose an original .radio.gz file downloaded from Playback.');
    const minute = Number(view.getBigUint64(8))*1000;
    if (!validTime(minute) || minute%60000000 || !Number.isSafeInteger(minute+60000000))
      throw Error('Invalid recording minute.');
    const aircraft = new Map();
    let previous = -1, rejected = 0;
    for (let k=16; k<bytes.length; k+=25) {
      const delta = view.getUint32(k), m = k+11;
      if (delta >= 60000000 || delta < previous) throw Error('Invalid radio message time.');
      previous = delta;
      if (view.getUint32(k+4) === 0xff004d4c && view.getUint16(k+8) === 0x4154) continue;
      const hex = address(bytes[m],bytesHex(bytes.subarray(m+1,m+4)));
      if (!hex) continue;
      if (!validParity(bytes,m)) { rejected++; continue; }
      const stamp = minute+delta;
      if (!aircraft.has(hex)) {
        if (aircraft.size >= 8192) throw Error('Too many addresses for one recording.');
        aircraft.set(hex,{hex,flight:'',first:stamp,rows:[],count:0});
      }
      const a = aircraft.get(hex);
      a.last = stamp;
      a.count++;
      a.flight = flightName(bytes,m) || a.flight;
      // Keep offsets instead of allocating one string and object per message.
      a.rows.push(k);
    }
    if (!aircraft.size) throw Error('This file contains no valid direct ADS-B messages.');
    for (const a of aircraft.values()) a.rows.reverse();
    return {state:'file', file:true, minute, rejected, aircraft:[...aircraft.values()],
            row:k => [minute+view.getUint32(k),bytes[k+10],bytesHex(bytes.subarray(k+11,k+25))]};
  }

  function tableRow(body, columns) {
    const tr = body.insertRow();
    for (const col of columns) tr.insertCell().textContent = col;
    return tr;
  }
  function drawDetail(aircraft) {
    el('detail').hidden = !aircraft;
    el('choose').hidden = !!aircraft;
    if (!aircraft) {
      el('raw').replaceChildren();
      for (const id of ['id','span','dates','position']) text(id,'');
      return;
    }
    const a = aircraft, rows = a.rows;
    text('id', a.flight ? a.flight+' · '+a.hex : a.hex);
    const unit = snapshot.file ? 'message' : 'sample';
    text('span', (a.count > rows.length ? 'Latest '+rows.length+' of ' : '')+format(a.count)+
         ' '+unit+(a.count === 1 ? '' : 's'));
    text('dates','Last heard '+datePair(a.last));
    const body = el('raw');
    body.replaceChildren();
    el('frames').classList.toggle('sh-no-signal', !snapshot.file && rows.every(r => r[1] === null));
    for (const row of rows.slice(offset,offset+pageSize)) {
      const [stamp, level, frame] = snapshot.file ? snapshot.row(row) : row;
      const tr = tableRow(body,[fullTime(stamp),parseInt(frame.slice(0,2),16) >> 3,level ?? '—',frame]);
      tr.cells[0].title = datePair(stamp);
    }
    el('pager').hidden = rows.length <= pageSize;
    el('new').disabled = offset === 0;
    el('old').disabled = offset+pageSize >= rows.length;
    text('position',format(offset+1)+'–'+format(Math.min(offset+pageSize,rows.length))+' of '+format(rows.length));
  }

  function drawList() {
    if (!snapshot) return;
    const filter = el('filter').value.trim().toUpperCase();
    const list = snapshot.aircraft.filter(a => a.hex.includes(filter) || a.flight.includes(filter));
    if (!list.some(a => a.hex === selected)) { selected = list[0]?.hex || ''; offset = 0; }
    text('total',(filter ? format(list.length)+' of ' : '')+format(snapshot.aircraft.length));
    text('when','Last heard ('+(el('zone').value === 'UTC' ? 'UTC' : 'station')+')');
    text('stamp',el('zone').value === 'UTC' ? 'Time (UTC)' : 'Station time');
    const body = el('planes');
    const kept = new Map(Array.from(body.rows, tr => [tr.dataset.id,tr]));
    for (const [i,a] of list.entries()) {
      let tr = kept.get(a.hex);
      if (!tr) {
        tr = tableRow(body,['','','']);
        tr.dataset.id = a.hex;
        const button = document.createElement('button');
        button.type = 'button';
        button.setAttribute('aria-controls','sh-detail');
        tr.cells[0].append(button,document.createElement('small'));
      }
      if (body.rows[i] !== tr) body.insertBefore(tr,body.rows[i] || null);
      kept.delete(a.hex);
      const [button, label] = tr.cells[0].children;
      tr.classList.toggle('sh-selected',a.hex === selected);
      button.setAttribute('aria-pressed',String(a.hex === selected));
      button.textContent = a.flight || a.hex;
      label.textContent = a.flight ? a.hex : '';
      tr.cells[1].textContent = format(a.count);
      tr.cells[2].textContent = shortTime(a.last);
    }
    for (const tr of kept.values()) tr.remove();
    el('empty').hidden = !!list.length;
    el('list').hidden = !list.length;
    drawDetail(list.find(a => a.hex === selected));
  }
  function display(data) {
    snapshot = data;
    data.aircraft.sort((a,b) => (a.flight || a.hex).localeCompare(b.flight || b.hex) || a.hex.localeCompare(b.hex));
    const [title, note] = states[data.state];
    text('source', data.state === 'demo' ? 'Practice data' : data.file ? 'Shared recording' : 'Local feed');
    text('list-title', data.file ? 'Aircraft heard' : 'Aircraft');
    text('unit', data.file ? 'Messages' : 'Samples');
    text('title', data.file ? 'Radio messages' : 'Radio samples');
    text('legend', data.file ?
         'Time is when the message was read. Signal is the original 0–255 byte, when available.' :
         'Up to 20 samples from the past 90 seconds, newest first. Times come from the local receiver.');
    text('notice', data.file ?
         'This view stays separate from local statistics, coverage, events, recordings and feeder uploads.' :
         'Raw messages stay on this computer. Community maps use separate summaries.');
    text('state', paused ? 'Paused' : title);
    el('state').className = data.state==='waiting' ? 'dim' :
      !paused && (['listening','connected'].includes(data.state) || data.file) ? 'good' : 'warn';
    text('report',data.file ? datePair(data.minute) :
         data.generated ? 'Snapshot · '+datePair(data.generated*1e6) : '');
    text('note', paused ? 'The displayed messages are frozen. Resume to see the latest traffic.' :
         note + (data.rejected ? ' Messages with invalid parity skipped · '+format(data.rejected) : ''));
    el('live').hidden = !data.file;
    el('hold').hidden = waiting || !!data.file;
    text('hold',paused ? 'Resume' : 'Pause');
    el('grid').hidden = !data.aircraft.length;
    if (data.aircraft.length && !el('help').dataset.touched) el('help').open = false;
    drawList();
  }
  function reset() {
    selected = '';
    offset = 0;
    paused = false;
    el('filter').value = '';
    el('list').scrollTop = 0;
    el('error').hidden = true;
  }

  let requested = -Infinity;
  async function refresh(force=false) {
    if (!liveMode() || paused || loading || page.hidden || document.hidden) return;
    if (waiting) return display({state:'waiting', aircraft:[]});
    if (!force && (pending || performance.now()-requested<7500)) return;
    requested=performance.now();
    pending?.abort();
    const current = pending = new AbortController();
    const timer = setTimeout(() => current.abort(),8000);
    try {
      const response = await fetch('shared-data/recent.json',{cache:'no-store',signal:current.signal,mode:'same-origin'});
      if (!response.ok) throw Error();
      const data = liveData(await response.json());
      if (current === pending && !paused && !loading && liveMode()) display(data);
    } catch {
      if (current === pending && !paused && !loading && liveMode()) display({state:'missing',aircraft:[]});
    } finally {
      clearTimeout(timer);
      if (current === pending) pending = null;
    }
  }
  if (waiting) {
    el('demo').hidden = true;
    text('live','Close recording');
  } else el('demo').addEventListener('click',() => {
    if (loading) return;
    // Synthetic SWRADIO1 minute with two identification messages repeated four times each.
    const sample='U1dSQURJTzEAAAGigHC2AAAB4kAAAAAAAABAjbzeRSBQVNTPjKA2bEYAUsFgAAAAAAAAQY2rwSMgUFTUxy0gdy/YAKOggAAAAAAAAEKNvN5FIFBU1M+MoDZsRgD0f6AAAAAAAABDjavBIyBQVNTHLSB3L9gBRV7AAAAAAAAARI283kUgUFTUz4ygNmxGAZY94AAAAAAAAEWNq8EjIFBU1MctIHcv2AHnHQAAAAAAAABGjbzeRSBQVNTPjKA2bEYCN/wgAAAAAAAAR42rwSMgUFTUxy0gdy/Y';
    const data=readMinute(Uint8Array.from(atob(sample), ch=>ch.charCodeAt(0)));
    data.state='demo';
    reset();
    display(data);
  });
  el('open').addEventListener('click',() => el('file').click());
  el('file').addEventListener('change',async event => {
    const file = event.target.files[0];
    if (!file) return;
    event.target.value = '';
    loading = true;
    el('demo').disabled = el('live').disabled = el('open').disabled = true;
    try {
      const data = readMinute(await unpack(file));
      reset();
      display(data);
    } catch (e) {
      text('error',e instanceof TypeError ? 'Could not open this radio recording. Check the file and try again.' : e.message);
      el('error').hidden = false;
    } finally {
      loading = false;
      el('demo').disabled = el('live').disabled = el('open').disabled = false;
    }
  });
  el('live').addEventListener('click',() => {
    reset();
    display({state:'checking',aircraft:[]});
    refresh(true);
  });
  el('hold').addEventListener('click',() => {
    paused = !paused;
    if (paused) display(snapshot);
    else { display({state:'checking',aircraft:[]}); refresh(true); }
  });
  el('planes').addEventListener('click',e => {
    const button = e.target.closest('button');
    if (!button) return;
    selected = button.closest('tr').dataset.id;
    offset = 0;
    drawList();
    if (matchMedia('(max-width:980px)').matches) el('title').scrollIntoView({block:'start'});
  });
  el('filter').addEventListener('input',() => { offset = 0; drawList(); });
  el('zone').addEventListener('change',() => { time = clock(el('zone').value); drawList(); });
  el('new').addEventListener('click',() => { offset = Math.max(0,offset-pageSize); drawList(); });
  el('old').addEventListener('click',() => { offset += pageSize; drawList(); });
  el('help').addEventListener('click',() => { el('help').dataset.touched = '1'; });
  window.StationShared = {refresh};
  if(!waiting && window.AdsbStation.simulated && !document.documentElement.hasAttribute('data-local-radio'))el('demo').click();
})();
