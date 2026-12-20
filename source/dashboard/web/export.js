/* Downloads are built from published telemetry on this receiver. */
'use strict';
(() => {
  const $ = id => document.getElementById(id);
  if (document.documentElement.hasAttribute('data-waiting')) {
    for (const id of ['fx-submit','export-csv','export-json','export-snapshot-json']) $(id).disabled=true;
    $('fx-status').textContent='No flights recorded yet.';
    $('export-status').textContent='No minutes recorded yet.';
    $('snapshot-status').textContent='Waiting for receiver.';
    return;
  }
  const stationClock = new Intl.DateTimeFormat('en-US', {
    timeZone: AdsbStation.tz, hourCycle: 'h23',
    year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit', timeZoneName: 'short'
  });
  const unit = {
    ts: 'Unix seconds', aircraft: 'aircraft', positioned: 'aircraft', msg_s: 'messages/s',
    signal_dbfs: 'dBFS', peak_signal_dbfs: 'dBFS', noise_dbfs: 'dBFS', range_nm: 'NM',
    temp_c: '°C', ghz: 'GHz', ram_used_mb: 'MiB', disk_used_gb: 'GiB', gain_db: 'dB',
    snr_db: 'dB', fan_high_s: 's', fan_observed_s: 's', sdr_dropped_per_min: 'samples/min'
  };

  function stationTime(ts) {
    const p = Object.fromEntries(stationClock.formatToParts(ts * 1000).map(({type, value}) => [type, value]));
    return p.year+'-'+p.month+'-'+p.day+' '+p.hour+':'+p.minute+':'+p.second+' '+p.timeZoneName;
  }

  const parseStamp = ts => Number.isFinite(ts) && ts > 0 && ts < 253402300800;

  async function readDataset(name) {
    const response = await fetch('data/'+name+'.json', {cache:'no-store', signal:AbortSignal.timeout(15000)});
    if (!response.ok) throw Error('The dashboard returned HTTP '+response.status+'.');
    const payload = await response.json();
    if (!parseStamp(payload?.ts)) throw Error('The snapshot has no valid collection time.');
    return payload;
  }

  function sliceHistory(h, hours) {
    if (![1,24,168].includes(hours)) throw Error('Choose an available time range.');
    if (!Array.isArray(h.fields) || !Array.isArray(h.rows) ||
        !h.fields.every(k => typeof k === 'string' && /^[a-z][a-z0-9_]*$/.test(k)) ||
        new Set(h.fields).size !== h.fields.length || !h.fields.includes('ts')) {
      throw Error('The history file has an invalid column list.');
    }
    const ti = h.fields.indexOf('ts');
    // Match the Trends window, including a current partial minute published on shutdown.
    const minute = Math.floor(h.ts / 60) * 60;
    const latest = h.rows.at(-1)?.[ti];
    const end = parseStamp(latest) && latest >= minute && latest <= h.ts ? minute + 60 : minute;
    const start = end - hours * 3600;
    const inside = t => parseStamp(t) && t >= start && t < end && t <= h.ts;
    const rows = h.rows.filter(row => Array.isArray(row) && inside(row[ti]));
    if (!rows.length) throw Error('There are no recorded minutes in this range.');
    const result = {ts:h.ts, fields:h.fields, rows};
    if (Array.isArray(h.fan_starts)) result.fan_starts = h.fan_starts.filter(e => inside(e?.[0]));
    if (Array.isArray(h.cooling_events)) result.cooling_events = h.cooling_events.filter(e => inside(e?.ts));
    return result;
  }

  function historyCSV(history) {
    const tsIndex = history.fields.indexOf('ts');
    const header = history.fields.map(key => {
      const suffix = unit[key] || (key.endsWith('_pct') ? '%' : key.endsWith('_ghz') ? 'GHz' : '');
      return suffix ? key+' ['+suffix+']' : key;
    });
    // Only validated identifiers and finite numbers enter metric columns.
    // Unit/clock headers contain no CSV delimiters. A missing metric stays blank.
    const parts = ['\uFEFFtime_station,time_utc,' + header.join(',') + '\r\n'];
    for (const row of history.rows) {
      const ts = row[tsIndex];
      const readings = history.fields.map((_, i) => Number.isFinite(row[i]) ? String(row[i]) : '');
      parts.push([stationTime(ts), new Date(ts * 1000).toISOString(), ...readings].join(',') + '\r\n');
    }
    return new Blob(parts, {type:'text/csv;charset=utf-8'});
  }

  function jsonBlob(data) {
    return new Blob([JSON.stringify(data)], {type:'application/json;charset=utf-8'});
  }

  function download(blob, filename) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.append(link);
    try {
      link.click();
    } finally {
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
    }
  }

  function datedName(dataset, ts, extension) {
    const stamp = new Date(ts * 1000).toISOString().slice(0,19).replace(/:/g,'-') + 'Z';
    return 'station-' + dataset + '-' + stamp + '.' + extension;
  }

  function freshness(ts, ageLimit) {
    const age = Date.now() / 1000 - ts;
    if (age > ageLimit) return ' Last available snapshot was collected '+stationTime(ts)+'.';
    if (age < -90) return ' Snapshot time is ahead of your device clock.';
    return '';
  }

  async function serve(group, status, prepare) {
    group.forEach(control => { control.disabled = true; });
    status.textContent = 'Preparing download…';
    try {
      const file = await prepare();
      download(file.blob, file.name);
      status.textContent = 'Download started. '+file.detail;
    } catch (err) {
      status.textContent = 'Download failed. '+(err.name === 'TimeoutError' ?
        'The receiver took too long to respond.' : err.message || 'Try again.');
    } finally {
      group.forEach(control => { control.disabled = false; });
    }
  }

  const historyControls = [$('export-window'), $('export-csv'), $('export-json')];
  for (const type of ['csv', 'json']) {
    $('export-'+type).addEventListener('click', () => serve(historyControls, $('export-status'), async () => {
      const hours = Number($('export-window').value);
      const data = sliceHistory(await readDataset('history'), hours);
      const stamp = data.rows.at(-1)[data.fields.indexOf('ts')];
      return {
        blob:type === 'csv' ? historyCSV(data) : jsonBlob(data),
        name:datedName('history-'+(hours === 168 ? '7d' : hours+'h'), data.ts, type),
        detail:data.rows.length.toLocaleString()+' recorded minutes through '+stationTime(stamp)+'.'+freshness(data.ts, 180)
      };
    }));
  }
  const snapshotControls = [$('export-snapshot'), $('export-snapshot-json')];
  $('export-snapshot-json').addEventListener('click', () => serve(snapshotControls, $('snapshot-status'), async () => {
    const name = $('export-snapshot').value;
    if (!['live','coverage','events'].includes(name)) throw Error('Choose an available dataset.');
    const data = await readDataset(name);
    if ((name === 'live' && (typeof data.radio !== 'object' || !data.radio)) ||
        (name === 'coverage' && !Array.isArray(data.today)) ||
        (name === 'events' && !Array.isArray(data.events))) {
      throw Error('The receiver returned an incomplete snapshot.');
    }
    return {blob:jsonBlob(data), name:datedName(name, data.ts, 'json'),
      detail:'Collected '+stationTime(data.ts)+'.'+freshness(data.ts, name === 'live' ? 30 : 180)};
  }));
})();
