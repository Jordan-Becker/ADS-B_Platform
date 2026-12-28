'use strict';
(() => {
  const $ = id => document.getElementById(id);
  const zone = AdsbStation.tz;
  const waiting = document.documentElement.hasAttribute('data-waiting');
  const pages = { overview:'Receiver overview', trends:'Trends', cooling:'Cooling & receiver', replay:'Aircraft playback', spotting:'Aircraft spotting', shared:'Shared traffic', events:'Aircraft events', coverage:'Coverage', records:'Traffic records', system:'System & feeders', export:'Export data', links:'Links' };
  const data = {};
  const issues = new Set(), pending = new Set(), requestedAt = {};
  let active = 'overview', hours = 24, mapReady = false;
  let linksOpened = false;
  let lastTrendKey = '', lastCoverageKey = '', lastEventsKey = '';
  let lastFeederList = '';
  const now = () => Date.now()/1000;
  const number = v => typeof v === 'number' && Number.isFinite(v);
  const fmt = (v, n=0) => number(v) ? v.toLocaleString('en-US',{minimumFractionDigits:n,maximumFractionDigits:n}) : '—';
  const value = (v, unit='', n=0) => number(v) ? fmt(v,n)+(unit?' '+unit:'') : '—';
  const dateFmt = new Intl.DateTimeFormat('en-US',{timeZone:zone,month:'short',day:'numeric',hour:'numeric',minute:'2-digit'});
  const clockFmt = new Intl.DateTimeFormat('en-US',{timeZone:zone,hour:'numeric',minute:'2-digit',second:'2-digit'});
  const date = ts => number(ts) ? dateFmt.format(ts*1000) : '—';
  function age(seconds) {
    if (!number(seconds)) return '—';
    seconds = Math.max(0,Math.floor(seconds));
    if(seconds<60)return seconds+'s';
    if(seconds<3600)return Math.floor(seconds/60)+'m';
    if(seconds<86400)return Math.floor(seconds/3600)+'h '+Math.floor((seconds%3600)/60)+'m';
    return Math.floor(seconds/86400)+'d '+Math.floor((seconds%86400)/3600)+'h';
  }
  function node(tag,cls,text) {
    const elem=document.createElement(tag);
    if(cls)elem.className=cls;
    if(text!==undefined)elem.textContent=text;
    return elem;
  }
  const clear = (id, children) => $(id).replaceChildren(...children);
  const empty = text => node('p','empty',text);
  function cell(label, text) {
    const elem=node('div');elem.append(node('span',null,label),node('strong',null,text));return elem;
  }
  function kv(label,text,cls) {
    const elem=node('div','kv');elem.append(node('span',null,label),node('strong',cls,text));return elem;
  }
  function tone(status) {
    const s=String(status||'').toLowerCase();
    if(/disconnected|offline|failed|stopped|missing|not running/.test(s)) return 'bad';
    if(/no peers|no sync|not sync|wait|unable|pending|starting/.test(s)) return 'warn';
    if(/connected|running|synchronized|synchronised|ready|producing positions/.test(s)) return 'good';
    return 'dim';
  }
  function pill(text) {
    const elem=node('span','pill '+tone(text));elem.append(node('i','dot'),document.createTextNode(text||'Unknown'));return elem;
  }
  function bearing(v) {
    if(!number(v))return '—';
    const d=['N','NNE','NE','ENE','E','ESE','SE','SSE','S','SSW','SW','WSW','W','WNW','NW','NNW'];
    return d[Math.round(v/22.5)%16]+' '+Math.round(v)%360+'°';
  }
  // Local timings are collected on successful HTTPS replies. Only Cloudflare
  // can supply uptime, including periods when this computer had no power.
  const receiverMonitor = (() => {
    const intervals={1:10,24:240,168:1800};
    const valid=(n,lo,hi)=>number(n)&&n>=lo&&n<=hi;
    const fresh=(stamp,limit)=>number(stamp)&&valid(now()-stamp,-5,limit);
    const ms=n=>value(n,'ms',1);
    const percent=n=>!valid(n,0,100)?'—':n>99.99&&n<100?'>99.99%':n>0&&n<.01?'<0.01%':n.toFixed(2)+'%';
    function elapsed(seconds) {
      if(seconds>0&&seconds<1)return '<1s';
      const s=Math.floor(seconds);
      return s<60?s+'s':s<3600?Math.floor(s/60)+'m '+s%60+'s':Math.floor(s/3600)+'h '+Math.floor(s%3600/60)+'m';
    }
    let history=null, cloud=null, station=null, simulated=false, rosterAt=null;

    function latency(h) {
      const w=history?.windows?.[h], step=intervals[h];
      const empty={samples:[],mean:null,min:null,max:null,count:0};
      if (!w || w.step!==step || !Number.isSafeInteger(w.start) ||
          !Array.isArray(w.bins) || w.bins.length>h*3600/step) return empty;
      const samples=[];
      let count=0,sum=0,min=null,max=null;
      for (const pair of w.bins) {
        const t=w.start+samples.length*step;
        if (!valid(t,history.generated-h*3600,history.generated) ||
            !Array.isArray(pair) || pair.length!==2 || !Number.isSafeInteger(pair[1]) ||
            !valid(pair[1],0,step*3+5) || !Number.isSafeInteger(pair[0]) || !valid(pair[0],0,pair[1]*60000)) return empty;
        const [total,n]=pair, v=n?total/n:null;
        samples.push({t,v});
        if (!n) continue;
        count+=n;
        sum+=total;
        min=Math.min(min??v,v);
        max=Math.max(max??v,v);
      }
      return {samples,mean:count?sum/count:null,min,max,count};
    }

    const panel=node('section','panel');
    panel.id='receiver-uptime';
    panel.hidden=true;
    panel.setAttribute('aria-label','Receiver uptime');
    const bar=node('div','su-bar'), state=node('span','su-state'), stamp=node('span','su-stamp');
    bar.append(node('h2',null,'Receiver uptime'),state,stamp);
    const grid=node('div','su-grid'), readings=[];
    for(const [label,key,span] of [['Last hour','1',3600],['Last 24 hours','24',86400],['Last 7 days','7',604800]]) {
      const box=node('div','su-stat'), reading=node('strong'), detail=node('small');
      box.append(node('span',null,label),reading,detail);
      grid.append(box);
      readings.push({key,span,reading,detail});
    }
    const link=node('a','su-stat su-link'), rtt=node('strong');
    link.href='#trends';
    link.append(node('span',null,'Average round trip · 24h'),rtt,node('small',null,'View Trends →'));
    link.addEventListener('click',event=>{
      if(event.button>0||event.ctrlKey||event.metaKey||event.altKey||event.shiftKey)return;
      metricMenu();
      $('metric').value='receiver_rtt';
      $('window').querySelector('[data-hours="24"]').click();
    });
    grid.append(link);
    const about=node('details','su-help');
    about.append(node('summary',null,'How uptime is measured'),
      node('p',null,'Cloudflare measures check-ins from this receiver. Downtime begins at the second missed check and ends with the next check-in. A power failure, lost connection or stopped sender can all cause an outage.'),
      node('p',null,'Each period begins at enrollment if you joined recently. Gaps in monitoring make uptime unknown. Decoder health and time since boot are separate readings.'));
    panel.append(bar,grid,about);
    $('kpis').after(panel);

    function draw() {
      const r=station;
      state.textContent=!r?'Unknown':r.awaiting?'Checking':!r.online?'Offline':r.missed===1?'One missed':'Online';
      state.dataset.link=!r||r.awaiting?'unknown':!r.online?'down':r.missed===1?'slow':'up';
      stamp.textContent=(simulated?'Simulated · ':'')+(r?'Cloudflare · '+clockFmt.format(cloud.generated*1000):'Waiting for Cloudflare');
      for (const {key,span,reading,detail} of readings) {
        const lost=r?.['unknown'+key], down=r?.['down'+key], uptime=r?.['uptime'+key];
        reading.textContent=!r||lost>0?'Unknown':percent(uptime);
        detail.textContent=!r?'No current reading':lost>0?elapsed(lost)+' unmonitored':
          !valid(uptime,0,100)?'Waiting for history':down>0?elapsed(down)+' offline':
          cloud.generated-r.since<span?'Since '+date(r.since):'No downtime';
      }
      rtt.textContent=ms(latency(24).mean);
      if(active==='trends')trends();
    }

    function accept(doc) {
      // The local ID is derived from this installation's listing. Display names
      // can collide. Never fall back to a peer or to the relay's own uptime.
      const id=doc?.self;
      const live=doc?.state==='live'||doc?.state==='test';
      const identified=typeof id==='string'&&/^[a-f0-9]{12}$/.test(id);
      const own=identified&&live&&fresh(doc.generated,30)&&Array.isArray(doc.receivers)
        ?doc.receivers.find(r=>r?.id===id):null;
      const report=doc?.cloud;
      const row=own&&fresh(report?.generated,120)&&Array.isArray(report.receivers)
        ?report.receivers.find(r=>r?.id===id&&r.name===own.name):null;
      station=row&&valid(row.since,0,report.generated)&&valid(row.last,row.since,report.generated)&&
        typeof row.online==='boolean'?row:null;
      cloud=station?report:null;
      rosterAt=station?doc.generated:null;
      const local=doc?.localTrend;
      history=identified&&(own||doc.state==='unavailable'||doc.state==='connecting')&&
        local?.id===id&&fresh(local.generated,120)?local:null;
      if(doc) {
        panel.hidden=!history&&!station;
        simulated=doc.state==='test';
      }
      draw();
    }
    document.addEventListener('receiver-monitor-snapshot',event=>accept(event.detail));
    function expire() {
      const lost=cloud&&(!fresh(cloud.generated,120)||!fresh(rosterAt,30));
      const stale=history&&!fresh(history.generated,120);
      if(lost)station=cloud=null;
      if(stale)history=null;
      if(lost||stale)draw();
    }
    document.addEventListener('visibilitychange',expire);
    setInterval(expire,5000);

    function trend(h,label,period) {
      const end=history?.generated??now(), step=intervals[h], stats=latency(h);
      const resolution=h===1?'10 seconds':h===24?'4 minutes':'30 minutes';
      $('trend-group').textContent=simulated?'Simulated · Cloudflare':'Cloudflare';
      window.ReceiverPlots?.trend($('trend-plot'),{start:end-h*3600,end,data:stats.samples},'receiver_rtt',h,
        {label,period,unit:'ms',decimals:1,tz:zone,color:'var(--accent)',bucketSeconds:step});
      clear('trend-stats',[cell('Average',ms(stats.mean)),cell('Lowest interval',ms(stats.min)),
        cell('Highest interval',ms(stats.max)),cell('Timed checks',fmt(stats.count))]);
      $('history-note').textContent='Each point averages '+resolution+' of HTTPS check-ins from this receiver to Cloudflare. Each timed reply counts once toward the average. Gaps have no readings. The first interval is omitted if it crosses the start of the window. Times use the station clock.';
    }
    return {trend,enabled:()=>!panel.hidden,revision:()=>[simulated,history?.id,history?.generated].join('/')};
  })();
  const metrics = {
    msg_s:['Message rate','msg/s',1,'Receiver'],aircraft:['Aircraft heard','aircraft',1,'Receiver'],
    sdr_dropped_per_min:['Dropped SDR samples per minute','samples/min',1,'Receiver'],
    positioned:['Positioned aircraft','aircraft',1,'Receiver'],range_nm:['Farthest aircraft','NM',1,'Receiver'],
    receiver_rtt:['Average round trip','ms',1,'Cloudflare'],
    signal_dbfs:['Signal level','dBFS',1,'Signal & gain'],
    gain_db:['Tuner gain','dB',1,'Signal & gain'],
    rtl_agc_pct:['Hardware AGC activity','%',1,'Signal & gain'],
    strong_pct:['Strong message share','%',2,'Signal & gain'],
    peak_signal_dbfs:['Peak message signal','dBFS',1,'Signal & gain'],
    noise_dbfs:['Noise level','dBFS',1,'Signal & gain'],
    snr_db:['Signal-to-noise estimate','dB',1,'Signal & gain'],
    corrected_pct:['Corrected message share','%',2,'Signal & gain'],
    temp_c:['CPU temperature','°C',1,'System'],
    fan_duty_pct:['Fan duty','%',1,'System'],
    cpu_pct:['CPU utilization','%',1,'System'],ghz:['CPU clock','GHz',2,'System'],
    ram_used_mb:['RAM used','MiB',0,'System'],disk_used_gb:['Storage used','GiB',2,'System']
  };
  const metricNotes = {
    sdr_dropped_per_min:'Raw radio samples readsb reports as dropped, expressed per minute. A zero means no drops were reported during the measured interval. Gaps indicate unavailable data.',
    fan_duty_pct:'The line shows commanded fan duty. Green dots mark the command when the fan starts.',
    msg_s:'Uses local SDR messages when available and otherwise the decoder counter.',
    signal_dbfs:'Uses local SDR signal power when available and otherwise the median signal of recent direct tracks.',
    gain_db:'Each minute shows the last observed tuner setting. Numeric values are applied gain steps. During hardware AGC the tuner controls gain internally and the numeric trace has a gap.',
    rtl_agc_pct:'Share of tuner samples in hardware automatic gain control (AGC). At 100%, all sampled readings were in hardware AGC.',
    strong_pct:'Share of locally accepted messages above −3 dBFS, near the receiver’s full scale. A rising share is worth comparing with message rate and nearby tracks.',
    peak_signal_dbfs:'Strongest message signal reported in each minute. Values closer to 0 dBFS leave less headroom.',
    noise_dbfs:'Local SDR noise power reported by readsb. Gaps mean the receiver supplied no usable noise reading.',
    snr_db:'Difference between local SDR signal and noise power for the same decoder interval. A larger gap indicates more separation from noise.',
    corrected_pct:'Share of locally accepted messages that needed at least one bit corrected. Compare with message rate and aircraft counts under similar traffic.'
  };
  let seenHistory, menuKey;
  const observed = new Set();
  function metricMenu() {
    const h=data.history, s=data.live?.system || {};
    if (h && h!==seenHistory) {
      seenHistory=h;
      observed.clear();
      h.fields.forEach((key,i)=>{
        if (/^(?:core\d+_(?:pct|ghz)|temp_c|ghz|fan_duty_pct)$/.test(key) &&
            h.rows.some(row=>number(row[i]))) observed.add(key);
      });
    }
    const available=new Set(observed);
    if(receiverMonitor.enabled()) available.add('receiver_rtt');
    if (number(s.temp_c)) available.add('temp_c');
    if (number(s.ghz)) available.add('ghz');
    if (number(s.fan?.duty_pct)) available.add('fan_duty_pct');
    for (const c of s.cores || []) {
      available.add('core'+c.id+'_pct');
      if (number(c.ghz)) available.add('core'+c.id+'_ghz');
    }
    const signature=[...available].join(',');
    if (signature===menuKey) return;
    menuKey=signature;
    for (const key of available) {
      const core=/^core(\d+)_(pct|ghz)$/.exec(key);
      if (core) metrics[key]=core[2]==='pct' ? ['Core '+core[1]+' utilization','%',1,'Per core'] :
        ['Core '+core[1]+' frequency','GHz',2,'Per core'];
    }
    const select=$('metric'), selected=select.value, groups={};
    select.replaceChildren();
    for(const [key,[label,,,group]] of Object.entries(metrics)){
      if ((group==='Per core'||['fan_duty_pct','temp_c','ghz','receiver_rtt'].includes(key)) && !available.has(key)) continue;
      if(!groups[group]){groups[group]=node('optgroup'); groups[group].label=group; select.append(groups[group]);}
      const opt=node('option',null,label); opt.value=key; opt.selected=selected===key; groups[group].append(opt);
    }
    if (!select.value || (selected==='receiver_rtt' && !available.has(selected))) select.value='msg_s';
  }
  function kpi(label,num,unit,description){
    const item=node('div','kpi'),main=node('div','big',num);
    if(unit&&num!=='—')main.append(node('small',null,unit));
    item.append(node('div','kpilabel',label),main,node('div','small',description));return item;
  }
  function cores(rows, full) {
    if(!rows?.length)return [empty('Waiting for per-core readings.')];
    return rows.map(c=>{
      const row=node('div','core'), rail=node('div','rail'),bar=node('span');
      bar.style.width=(number(c.pct)?Math.min(100,Math.max(0,c.pct)):0)+'%';rail.append(bar);
      if(number(c.pct))rail.setAttribute('aria-hidden','true');
      row.append(node('span',null,'Core '+c.id),rail,node('span','util',value(c.pct,'%')));
      if(full && number(c.ghz))row.append(node('span','freq',value(c.ghz,'GHz',2)));
      return row;
    });
  }
  function fanRow(fan) {
    const labels={spinning:'On',stopped:'Off',commanded_on:'On',commanded_off:'Off'};
    const output=fan?.state==='commanded_on'||fan?.state==='commanded_off';
    const duty=fan?.duty_pct;
    const value=output && Number.isInteger(duty) ? labels[fan.state]+' ('+duty+'%)' : labels[fan?.state]||'Unknown';
    return kv(output?'Cooling fan output':'Cooling fan',value);
  }
  function coordinate(v,positive,negative) {
    return number(v)?fmt(Math.abs(v),6)+'° '+(v<0?negative:positive):'—';
  }
  function feederList(clients) {
    const key = JSON.stringify(clients.map(f => [f.id, f.name, f.service, f.link, f.mlat]));
    if (key === lastFeederList) return;
    lastFeederList = key;
    const providers = window.StationLinks?.providers || [];
    const rows = clients.filter(f => f.service !== 'Not installed').map(f => {
      const row = node('div', 'feedrow');
      const label = node('div', 'feed-name');
      const provider = providers.find(p => p.id === f.id);
      const url = provider?.links?.[0]?.url;
      const link = url && addressLink(url, f.name, f.name + ' feeder website (opens in a new tab)');
      label.append(link || node('strong', null, f.name));
      const subtitle = f.id === 'planefinder' ? 'Client · ' + (f.service || 'Unknown') : 'MLAT · ' + (f.mlat || 'Unknown');
      label.append(node('small', null, subtitle));
      row.append(label, pill(f.link));
      return row;
    });
    clear('feedlist', rows.length ? rows : [empty(clients.length ? 'No optional feeders installed.' : 'Waiting for feeder reports.')]);
  }
  function recentReport(ts, maxAge) {
    return number(ts) && now() - ts >= -20 && now() - ts <= maxAge;
  }
  function aircraftUsed(used, total) {
    return number(used) && number(total) ? fmt(used) + ' of ' + fmt(total) : '—';
  }
  function airplanesReport(feeder) {
    $('airplanes-report').hidden = !feeder || feeder.service === 'Not installed';
    if ($('airplanes-report').hidden) return;
    const report = feeder?.network_report || {};
    const states = {confirmed:'Listed', unlisted:'Not listed', unknown:'Unknown'};
    const networkFresh = report.state === 'checked' && recentReport(report.ts, 600);
    const stateLabels = {checking:'Checking network status', unavailable:'Network check unavailable',
      'identity-unavailable':'Receiver identity unavailable', checked:networkFresh?'Checked':'Network report is stale'};
    const networkTime = stateLabels[report.state] || 'Awaiting network check';
    $('network-time').textContent = number(report.ts) ? networkTime + ' · ' + date(report.ts) : networkTime;
    clear('network-stats', [
      cell('ADS-B feed', networkFresh ? states[report.adsb] || 'Unknown' : 'Unknown'),
      cell('MLAT feed', networkFresh ? states[report.mlat] || 'Unknown' : 'Unknown'),
      cell('ADS-B rate at network', value(networkFresh && report.adsb === 'confirmed' ? report.adsb_msg_s : null, 'msg/s', 1)),
      cell('Peers at network', value(networkFresh && report.mlat === 'confirmed' ? report.mlat_peers : null))
    ]);

    const stats = feeder?.mlat_stats || {};
    const localFresh = recentReport(stats.ts, 20 * 60);
    $('mlat-connections').hidden = !localFresh;
    if (!localFresh) {
      $('mlat-time').textContent = number(stats.ts) ? 'Last report · ' + date(stats.ts) : 'Awaiting recent client report';
      clear('mlat-stats', [empty('Rates and peer counts appear when the MLAT client reports.')]);
      clear('mlat-links', []);
      return;
    }
    $('mlat-time').textContent = 'Reported · ' + date(stats.ts);
    clear('mlat-stats', [
      cell('Receiver input', value(stats.received_msg_s, 'msg/s', 1)),
      cell('Messages processed', value(stats.processed_msg_s, 'msg/s', 1)),
      cell('Share processed', value(stats.processed_pct, '%', 0)),
      cell('MLAT results', value(feeder.positions, 'positions/min', 1)),
      cell('Sync peers', value(feeder.peers)),
      cell('Outliers', value(stats.outlier_pct, '%', 1)),
      cell('Bad sync timeout', value(stats.bad_sync_timeout)),
      cell('Mode S aircraft used', aircraftUsed(stats.mode_s_used, stats.mode_s_total)),
      cell('ADS-B aircraft used', aircraftUsed(stats.adsb_used, stats.adsb_total))
    ]);
    clear('mlat-links', [
      cell('Receiver link', stats.receiver || 'Unknown'),
      cell('Server link', stats.server || 'Unknown'),
      cell('From server', value(stats.from_server_kb_s, 'kB/s', 1)),
      cell('To server', value(stats.to_server_kb_s, 'kB/s', 1))
    ]);
  }
  function overview() {
    const radio=data.live?.radio||{}, sys=data.live?.system||{}, site=data.live?.site||{}, rec=data.coverage?.today_best;
    const shortRate=number(radio.decoder_msg_s);
    const localRate=radio.msg_source==='local_sdr_1m' && number(radio.msg_s);
    const rateNote=localRate?'Local SDR · '+fmt(radio.msg_s,1)+' msg/s over 1 min':
      radio.fresh===false?'Decoder data is stale':shortRate?'Latest decoder interval':'Waiting for decoder rate';
    clear('kpis',[
      kpi('Aircraft heard',fmt(radio.aircraft),'',number(radio.positioned)?fmt(radio.positioned)+' with a position':'Waiting for aircraft data'),
      kpi(shortRate?'Live decoder rate':'Message rate',fmt(shortRate?radio.decoder_msg_s:radio.msg_s,1),'msg/s',rateNote),
      kpi('Farthest today',fmt(rec?.nm,1),'NM',rec?[rec.flight,bearing(rec.bearing)].filter(Boolean).join(' · '):'Awaiting a direct position'),
      number(sys.temp_c) ? kpi('CPU temperature',fmt(sys.temp_c,1),'°C',number(sys.ghz)?fmt(sys.ghz,2)+' GHz current clock':'CPU sensor') :
        kpi('CPU utilization',fmt(sys.cpu_pct,1),'%',sys.cores?.length ? sys.cores.length+' logical CPUs' : 'Waiting for readings')
    ]);
    const clients=data.live?.feeders||[];
    feederList(clients);
    airplanesReport(clients.find(f => f.id === 'airplaneslive'));
    clear('cores-overview',cores(sys.cores,false));
    $('fan-overview').hidden=!sys.fan;
    clear('fan-overview',sys.fan?[fanRow(sys.fan)]:[]);
    clear('activity',[
      cell(radio.signal_source==='track_median'?'Signal · track median':radio.signal_source==='local_sdr_1m'?'Signal · SDR average':'Signal level',value(radio.signal_dbfs,'dBFS',1)),cell('Last direct track message',number(radio.last_msg_ts)?age(now()-radio.last_msg_ts)+' ago':'—'),
      cell('Farthest now',value(radio.farthest?.nm,'NM',1)),cell('Decoder data age',value(radio.age_s,'s',1))
    ]);
    $('mapcoords').textContent=number(site.lat)&&number(site.lon)?coordinate(site.lat,'N','S')+' · '+coordinate(site.lon,'E','W'):'Station antenna';
  }
  function system() {
    const s=data.live?.system||{}, clients=data.live?.feeders||[];
    const details=clients.map(f=>{
      const row=node('div','feeder-card'),name=node('strong','network-name',f.name);
      row.append(name);
      for(const [k,v] of [['Process',f.service],['Uplink',f.link],['MLAT',f.mlat],['Last report',number(f.last_activity)?date(f.last_activity):'—']]){
        const part=node('div');part.append(node('span','itemlbl',k),node('span','statusval '+(k==='Last report'?'':tone(v)),v||'Unknown'));row.append(part);
      }
      const info=[];
      if(number(f.peers))info.push(fmt(f.peers)+' synchronized peers');
      if(number(f.positions))info.push(fmt(f.positions,1)+' positions/min');
      if(f.detail)info.push(f.detail);
      if(info.length)row.append(node('div','subdetail',info.join(' · ')));
      return row;
    });
    clear('feeder-details',details.length?details:[node('div','pad empty','Waiting for feeder reports.')]);
    const used=(a,b,u,n)=>number(a)&&number(b)?fmt(a,n)+' / '+fmt(b,n)+' '+u:'—';
    const flags=a=>Array.isArray(a)?(a.length?a.join(', '):'None reported'):'Unavailable';
    clear('health',[
      number(s.temp_c) && kv('CPU temperature',value(s.temp_c,'°C',1)),
      kv('CPU utilization',value(s.cpu_pct,'%',1)),
      number(s.ghz) && kv('Clock frequency',value(s.ghz,'GHz',2)),
      s.fan && fanRow(s.fan),
      kv('RAM used / total',used(s.ram_used_mb,s.ram_total_mb,'MiB',0)),kv('Storage used / total',used(s.disk_used_gb,s.disk_total_gb,'GiB',1)),
      kv('Time since boot',age(s.uptime_s)),kv('Last boot',date(s.boot_ts)),
      s.usb_expected!==false && kv('RTL-SDR USB',s.usb===true?'Detected':s.usb===false?'Missing':'Unknown',s.usb===true?'good':s.usb===false?'bad':'dim'),
      s.throttle && kv('Power / throttle flags',flags(s.throttle.current),s.throttle.current?.length?'warn':''),
      s.throttle && kv('Flags since boot',flags(s.throttle.past),s.throttle.past?.length?'warn':'')
    ].filter(Boolean));
    clear('cores-system',cores(s.cores,true));
    const states=Object.entries(data.live?.units||{});
    if(states.length){
      $('cores-system').append(node('h3','serviceheading','Local services'));
      for(const [name,state] of states) $('cores-system').append(kv(name,state,tone(state)));
    }
    if(lastEventsKey!==data.events?.ts||!$('events').hasChildNodes()){
      const es=(data.events?.events||[]);
      clear('events',es.length?es.map(e=>{const row=node('div','event');row.append(node('time',null,date(e.ts)),node('span',null,e.text));return row;}):[node('div','pad empty','No changes recorded yet.')]);
      lastEventsKey=data.events?.ts;
    }
  }
  function rfReadings() {
    const live = data.live;
    const fresh = live?.radio?.fresh === true && number(live.ts) && Math.abs(now() - live.ts) <= 20;
    const radio = fresh ? live.radio : {};
    $('rf-time').textContent = fresh ? clockFmt.format(live.ts * 1000) : 'Awaiting receiver';
    clear('rf-values', [
      cell('Tuner gain', radio.rtl_agc_pct === 100 ? 'Hardware AGC' : value(radio.gain_db, 'dB', 1)),
      cell('Strong messages', value(radio.strong_pct, '%', 2)),
      cell('Peak message signal', value(radio.peak_signal_dbfs, 'dBFS', 1)),
      cell('Message rate', value(radio.msg_s, 'msg/s', 1))
    ]);
  }
  function trends(force=false) {
    metricMenu();
    const key = $('metric').value;
    const [label, unit, precision, group] = metrics[key];
    const receiver = group === 'Receiver' || group === 'Signal & gain';
    $('rf-panel').hidden = !receiver;
    if (receiver) rfReadings();
    const h = data.history;
    const sig = key + '-' + hours + '-' + (key==='receiver_rtt'?receiverMonitor.revision():h?.ts);
    if (!force && sig === lastTrendKey) return;
    lastTrendKey = sig;
    const period = hours === 168 ? 'Last 7 days' : hours === 24 ? 'Last 24 hours' : 'Last hour';
    $('metric-title').textContent = label;
    $('trend-group').textContent = group;
    $('trend-period').textContent = period;
    if (key==='receiver_rtt') return receiverMonitor.trend(hours,label,period);
    const rows = h?.rows || [];
    const pos = h?.fields?.indexOf(key) ?? -1;
    const ti = h?.fields?.indexOf('ts') ?? -1;
    const published = h?.ts ?? now();
    // Rows are timestamped at the start of each sampled minute. Include a final
    // partial minute if the collector published it while shutting down.
    const minute = Math.floor(published / 60) * 60;
    const latest = rows.at(-1)?.[ti];
    const end = number(latest) && latest >= minute && latest <= published ? minute + 60 : minute;
    const start = end - hours * 3600;
    const samples = [];
    let count=0,min=Infinity,max=-Infinity,sum=0;
    for (const row of rows) {
      const t = row[ti], v = row[pos];
      if (!number(t) || t < start || t >= end || t > published) continue;
      samples.push({t, v});
      if (!number(v)) continue;
      count++;
      min = Math.min(min, v);
      max = Math.max(max, v);
      sum += v;
    }
    const starts = key === 'fan_duty_pct' ? (h?.fan_starts || []).filter(([t])=>t >= start && t < end && t <= published) : [];
    window.ReceiverPlots?.trend($('trend-plot'), {start, end, data: samples, starts}, key, hours,
      {label, period, unit, decimals:precision, tz:zone, color:receiver?'var(--accent, #efbb75)':'#e6a6af'});
    clear('trend-stats',[
      cell('Minimum',value(count?min:null,unit,precision)),cell('Average',value(count?sum/count:null,unit,precision)),
      cell('Maximum',value(count?max:null,unit,precision)),cell('Recorded minutes',fmt(count))
    ]);
    let note = 'Each point is a one-minute average.';
    if (key === 'range_nm') note = 'Each minute retains the farthest direct position.';
    if (key === 'gain_db' || key === 'peak_signal_dbfs' || key === 'sdr_dropped_per_min') note = '';
    const newMetric = group === 'Signal & gain' && key !== 'signal_dbfs';
    const missing = h && !count && newMetric ? 'Recording begins with the first available reading after the dashboard update.' : '';
    $('history-note').textContent = ['Station time.', note, metricNotes[key], missing].filter(Boolean).join(' ');
  }
  const recClock = new Intl.DateTimeFormat('en-US', {timeZone:zone, hour:'numeric', minute:'2-digit'});
  const recDay = new Intl.DateTimeFormat('en-US', {timeZone:zone, month:'short', day:'numeric'});
  let recKey = '';

  function gainSummary(window) {
    const gains = window?.gains_db || [];
    const modes = [];
    if (gains.length === 1) modes.push(value(gains[0], 'dB', 1));
    if (gains.length > 1) modes.push(fmt(gains[0], 1) + '–' + value(gains[gains.length-1], 'dB', 1));
    if (window?.agc) modes.push('tuner AGC');
    return modes.join(' + ') || 'unavailable';
  }

  function renderReception(report, force=false) {
    const select = $('rec-reference'), days = report?.days || [];
    const key = [report?.end, select.value].join('|');
    if (!force && recKey === key) return;
    recKey = key;
    const remembered = select.value;
    const opt = (v,t) => { const o = node('option',null,t); o.value = v; return o; };
    const dayLabel = d => recDay.format(d.start * 1000);
    select.replaceChildren(opt('week','Typical past week'), ...days.map(d => opt(dayLabel(d), dayLabel(d))));
    select.value = days.some(d => dayLabel(d) === remembered) ? remembered : 'week';
    const current = report?.current;
    const prior = days.find(d => dayLabel(d) === select.value) || report?.typical;
    const support = current?.samples ?? 0;
    const weekDays = report?.typical?.n_days ?? 0;
    $('rec-window').textContent = current ? dayLabel(current) + ' · ' + recClock.format(current.start*1000) +
      ' – ' + recClock.format(report.end*1000) + ' station time' : 'Waiting for receiver samples';
    const supportText = n => n + '/30 samples' + (n > 0 && n < report.minimum ? ' (partial)' : '');
    $('rec-coverage').textContent = report ? 'Current ' + supportText(support) + ' · ' +
      (select.value === 'week' ? weekDays + (weekDays === 1 ? ' matching day' : ' matching days') :
       'Prior ' + supportText(prior.samples)) +
      (select.value === 'week' && !weekDays ? ' · The baseline builds as comparable days are recorded.' : '') : '';
    $('rec-gain').textContent = report ? 'Observed gain · Current ' + gainSummary(current) + ' · Prior ' + gainSummary(prior) : '';
    const dirs = ['N','NE','E','SE','S','SW','W','NW'];
    clear('rec-body', dirs.map((d,i) => {
      const row = node('tr'), name = node('th',null,d); name.scope='row';
      const show = n => number(n) ? fmt(n, Number.isInteger(n) ? 0 : 1) : '—';
      row.append(name, ...[current?.counts?.[i], prior?.counts?.[i], current?.ranges_nm?.[i], prior?.ranges_nm?.[i]]
        .map(n => node('td',null,show(n))));
      return row;
    }));
  }

  function coverage(force=false) {
    const c=data.coverage,site=data.live?.site||{};
    const hasChange=number(c?.marker?.ts);
    $('coverage-controls').hidden=!hasChange;
    if(!hasChange)$('coverage-mode').value='site';
    const mode=$('coverage-mode').value;
    const sig=[mode,c?.ts,site.lat,site.lon,site.elev_ft,site.agl_ft].join('|');
    if(!force&&sig===lastCoverageKey)return;lastCoverageKey=sig;
    window.ReceiverPlots?.coverage($('coverage-plot'),c,mode);
    renderReception(c?.comparison, force);
    const bl=c?.before_since;
    const periods=hasChange?('Antenna change · '+(c.marker.label||'Recorded change')+' · '+date(c.marker.ts)+'. '+(number(bl)?'Earlier records begin '+date(bl)+'. ':'')):'';
    $('coverage-caption').textContent=mode==='site'?'Maximum direct range per bearing, measured from the station antenna. The station baseline began '+(c?.site_since?date(c.site_since):'—')+'.':mode==='low'?periods+'Direct positions below '+fmt(c?.low_alt_ft??5000)+' ft reported altitude.':periods+'Direct positions from the two most recent antenna configurations.';
    const records=[['Today',c?.today_best],['Station baseline',c?.site_best]].map(([name,point])=>{
      const r=node('div','record'),v=node('div','value',fmt(point?.nm,1));if(point)v.append(node('small',null,' NM'));
      r.append(node('div','overline',name),v,node('div','small',point?[point.flight,bearing(point.bearing),date(point.ts)].filter(Boolean).join(' · '):'No direct positions recorded.'));return r;
    });
    clear('range-records',records);
    clear('site-details',[
      kv('Latitude',coordinate(site.lat,'N','S')),kv('Longitude',coordinate(site.lon,'E','W')),
      kv('Antenna elevation',value(site.elev_ft,'ft above sea level')),kv('Height above ground',value(site.agl_ft,'ft'))
    ]);
  }
  function addressLink(url,label,description) {
    const link=node('a','address-link',label);
    try {
      const address=new URL(url);
      if(!['http:','https:'].includes(address.protocol))return null;
      link.href=address.href;
    } catch { return null; }
    if(label===url){
      const prefix=url.indexOf('://')+3;
      const parts=url.slice(prefix).split(/(?=[:/?#&])/);
      link.textContent=url.slice(0,prefix)+parts.shift();
      for(const part of parts)link.append(node('wbr'),document.createTextNode(part));
    }
    if(description)link.setAttribute('aria-label',description);
    link.target='_blank';
    link.rel='noopener noreferrer';
    return link;
  }
  function renderLinks(extra={}) {
    const catalog=window.StationLinks||{};
    const receivers=[...(catalog.receivers||[]),...(Array.isArray(extra.receivers)?extra.receivers:[])];
    const table=node('table','receiver-table'),heading=node('thead'),body=node('tbody'),headRow=node('tr');
    for(const title of ['Service','Local network','Remote']){
      const th=node('th',null,title);th.scope='col';headRow.append(th);
    }
    heading.append(headRow);table.append(heading,body);
    const seenReceiver=new Set();
    for(const r of receivers){
      if(!r?.name)continue;
      const pair=JSON.stringify([r.stationUrl,r.remoteUrl]);
      if(seenReceiver.has(pair))continue;
      seenReceiver.add(pair);
      const row=node('tr'),name=node('th',null,r.name);name.scope='row';
      if(r.note)name.append(node('span','link-note',r.note));
      row.append(name);
      for(const [context,url,note] of [['Local network',r.stationUrl],['Remote',r.remoteUrl,r.remoteNote]]){
        const cell=node('td'),mobileLabel=node('span','mobile-context',context);
        mobileLabel.setAttribute('aria-hidden','true');
        const link=url&&addressLink(url,url,r.name+' · '+context+' · '+url);
        cell.append(mobileLabel,link||node('span','link-note','Unavailable'));
        if(note)cell.append(node('span','link-note',note));
        row.append(cell);
      }
      body.append(row);
    }
    clear('receiver-links',body.children.length?[table]:[node('p','pad empty','Receiver links are unavailable.')]);
    const providers=new Map();
    for(const p of [...(catalog.providers||[]),...(Array.isArray(extra.providers)?extra.providers:[])]){
      if(!p?.name||!Array.isArray(p.links))continue;
      const key=p.name.trim().toLowerCase();
      if(!providers.has(key))providers.set(key,{name:p.name,entries:new Map()});
      const entries=providers.get(key).entries;
      for(const item of p.links)if(item?.label&&item?.url&&!entries.has(item.url))entries.set(item.url,item);
    }
    const groups=[];
    for(const p of providers.values()){
      const block=node('section','provider-group'),list=node('ul');
      for(const item of p.entries.values()){
        const anchor=addressLink(item.url,item.label);
        if(!anchor)continue;
        const li=node('li');li.append(anchor);
        if(item.note)li.append(node('span','link-note',item.note));
        list.append(li);
      }
      if(list.children.length){block.append(node('h3',null,p.name),list);groups.push(block);}
    }
    clear('provider-links',groups.length?groups:[node('p','pad empty','Feeder websites are unavailable.')]);
  }
  async function openLinks(){
    if(linksOpened)return;
    linksOpened=true;
    renderLinks();
    try{
      const r=await fetch('data/links.json',{cache:'no-store',signal:AbortSignal.timeout(7000)});
      if(r.ok){const extra=await r.json();if(extra && typeof extra==='object')renderLinks(extra);}
    }catch{/* The built-in directory is available without the optional file. */}
  }
  let lastAlertSummary = '', lastAlertTable = '';
  function stationChecks() {
    const latest = data.live?.alerts;
    const fresh = latest && recentReport(latest.ts, 25) && !issues.has('live');
    const alerts = fresh && Array.isArray(latest.active) ? latest.active : [];
    const banner = $('local-alert-banner');
    banner.hidden = !alerts.length || active === 'system';
    if (alerts.length && !banner.hidden) {
      const summary = alerts.length === 1 ? 'Station alert · ' + alerts[0].title : alerts.length + ' active station alerts';
      if (summary !== lastAlertSummary) {
        $('local-alert-summary').textContent = summary;
        lastAlertSummary = summary;
      }
    }
    if (active !== 'system') return;
    const pendingChecks = fresh ? latest.pending || [] : [];
    const unknown = fresh ? latest.unknown || [] : [];
    const key = JSON.stringify([!!fresh, alerts, pendingChecks, unknown]);
    if (lastAlertTable === key) return;
    lastAlertTable = key;
    $('station-check-count').textContent = fresh ? (alerts.length ? alerts.length + ' active' : '0 active') : 'Awaiting update';
    const rows = [];
    function add(label, tone, title, detail) {
      const row = node('div', 'station-check');
      row.append(node('span', 'station-state ' + tone, label));
      const body = node('div');
      body.append(node('strong', '', title));
      if (detail) body.append(node('p', 'caption', detail));
      row.append(body);
      rows.push(row);
    }
    if (waiting) {
      add('Pending', 'dim', 'Waiting for receiver', '');
    } else if (!fresh) {
      add('Unknown', 'dim', 'Current checks unavailable', 'Waiting for a fresh reading from the dashboard collector.');
    } else {
      for (const item of alerts) {
        const extra = item.verified === false ? ' Waiting for a fresh observation.' : '';
        add('Active', 'bad', item.title, [item.detail, 'First observed ' + date(item.since) + '.' + extra].filter(Boolean).join(' '));
      }
      for (const item of pendingChecks) {
        add('Watching', 'warn', item.title, [item.detail, 'First observed ' + date(item.since) + '.'].filter(Boolean).join(' '));
      }
      for (const item of unknown) add('Unknown', 'dim', item.title, item.detail || '');
      if (!rows.length) add('Clear', 'good', 'No active station alerts', '');
    }
    clear('station-checks', rows);
  }

  function flags(){
    stationChecks();
    if(waiting){
      $('feedbadge').className='feedbadge dim';
      $('feedbadge').lastElementChild.textContent='Waiting for receiver';
      $('last-update').hidden=true;
      $('warning').hidden=!issues.size;
      $('warning').textContent=issues.size?'Could not load dashboard data. Try Refresh.':'';
      return;
    }
    const ts=data.live?.ts, freshAge=number(ts)?now()-ts:Infinity,stale=freshAge>20||freshAge< -20;
    $('feedbadge').className='feedbadge '+(!number(ts)?'dim':stale||issues.has('live')?'warn':'good');
    $('feedbadge').lastElementChild.textContent=!number(ts)?'Awaiting data':stale||issues.has('live')?'Delayed':'Live';
    $('last-update').textContent=number(ts)?'Updated '+clockFmt.format(ts*1000):'Waiting for first update';
    const warnings=[];
    if(issues.has('live')) warnings.push('Live readings are unavailable. Check the dashboard collector.');
    else if(number(ts)&&stale)warnings.push('The last live reading is '+date(ts)+'. Check the collector and device clocks.');
    if(data.live?.radio?.site_match===false)warnings.push('The decoder location differs from the station antenna location. New coverage records are paused.');
    const relevant=active==='system'?['events']:(active==='trends'||active==='cooling')?['history']:(active==='overview'||active==='coverage')?['coverage']:[];
    for(const name of relevant)if(issues.has(name))warnings.push('Could not load '+name+' data.');
    $('warning').textContent=warnings.join(' ');$('warning').hidden=!warnings.length;
  }
  function render(force=false) {
    if(active==='overview')overview();
    if(active==='trends')trends(force);
    if(active==='cooling')window.StationCooling.render(data.live,data.history);
    if(active==='coverage')coverage(force);
    if(active==='system')system();
    flags();
  }
  async function load(name, interval, force){
    const started=performance.now();
    if(pending.has(name)||(!force&&name in requestedAt&&started-requestedAt[name]<interval))return;
    pending.add(name);
    requestedAt[name]=started;
    $('refresh').classList.add('refreshing');
    try{
      const r=await fetch('data/'+name+'.json',{cache:'no-store',signal:AbortSignal.timeout(9000)});
      if(!r.ok)throw Error();
      const obj=await r.json();
      if(!number(obj.ts))throw Error();
      data[name]=obj;issues.delete(name);
    }catch{issues.add(name);}
    finally{
      pending.delete(name);
      $('refresh').classList.toggle('refreshing',pending.size>0);
    }
    render();
  }
  function refresh(force=false){
    if(document.hidden)return;
    if(active==='events' && force)window.StationAircraftEvents.refresh();
    if(active==='shared'&&!/[?&]receiver=/.test(location.hash))window.StationShared.refresh(force);
    if(active==='replay' && force)window.StationReplay.reload();
    const fast=['overview','system','trends'].includes(active);
    load('live',fast?0:10000,force);
    if(active==='system')load('events',10000,force);
    if(active==='overview'||active==='coverage')load('coverage',10000,force);
    if(active==='trends'||active==='cooling')load('history',issues.has('history')?10000:60000,force);
  }
  async function initMap(){
    if(mapReady)return;mapReady=true;
    const route=$('maplink').href;
    try{
      const res=await fetch(route,{signal:AbortSignal.timeout(5000)});
      if(!res.ok||!(/<title[^>]*>\s*tar1090|script\.js|tar1090/i.test(await res.text())))throw Error();
    }catch{
      $('mapempty').textContent='Live map unavailable. Open Full map to retry.';
      mapReady=false;
      return;
    }
    $('airmap').src=route;
    $('airmap').hidden=false;$('mapempty').hidden=true;
  }
  function route(){
    const page=location.hash.slice(1).split('?',1)[0].toLowerCase();
    if(page==='content') { $('content').focus(); return; }
    active=Object.hasOwn(pages,page)?page:'overview';
    for(const id of Object.keys(pages))$('page-'+id).hidden=id!==active;
    for(const a of document.querySelectorAll('nav a')) {
      if(a.hash==='#'+active)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current');
    }
    $('page-title').textContent=pages[active];document.title=pages[active]+' · ADS-B Platform';
    render(true);
    if(active==='events')window.StationAircraftEvents.open();else window.StationAircraftEvents.close();
    if(active==='replay') {
      const target=window.StationAircraftEvents.replayTarget();
      // Spotting and Records link to the exact frame in the requested second.
      const frame=Number(new URLSearchParams(location.hash.split('?')[1]).get('frame'));
      if(target && Number.isSafeInteger(frame) && Math.floor(frame/1000)===target.ms/1000)target.ms=frame;
      window.StationReplay.open(target);
    } else window.StationReplay.close();
    if(active==='overview')initMap();
    if(active==='links')openLinks();
    refresh();
  }
  $('metric').addEventListener('change',()=>trends(true));
  $('coverage-mode').addEventListener('change',()=>coverage(true));
  $('rec-reference').addEventListener('change',()=>renderReception(data.coverage?.comparison,true));
  $('window').addEventListener('click',ev=>{
    const btn=ev.target.closest('[data-hours]');if(!btn)return;
    hours=Number(btn.dataset.hours);
    for(const b of $('window').querySelectorAll('button'))b.setAttribute('aria-pressed',String(b===btn));
    trends(true);
  });
  $('refresh').addEventListener('click',()=>refresh(true));
  window.addEventListener('hashchange',route);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});
  if(waiting) document.querySelector('.mappanel h2').textContent='Local airspace';
  else setInterval(()=>refresh(),2000);
  route();
})();
