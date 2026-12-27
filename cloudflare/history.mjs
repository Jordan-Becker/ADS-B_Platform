// One D1 row per receiver and one observer row (empty name). The name index
// is stable. A normal heartbeat updates exactly one row, including all three
// charts. All timestamps come from the Worker, never from the sender.
const WEEK = 604800, GRACE = 30, GAP = 150, LIMIT = 4, RECENT = 32;
const STEPS = new Map([[1, 10], [24, 240], [168, 1800]]);
const floor = (t, step) => Math.floor(t / step) * step;

function checkTime(now) {
  if (!Number.isSafeInteger(now) || now < 0 || now >= 253402300800)
    throw new RangeError('Use UTC seconds.');
}

function stepFor(hours) {
  if (!STEPS.has(hours)) throw new RangeError('Select 1, 24 or 168 hours.');
  return STEPS.get(hours);
}

export async function init(db) {
  await db.prepare(`CREATE TABLE IF NOT EXISTS health45 (
    name TEXT PRIMARY KEY NOT NULL, rev INTEGER NOT NULL, stamp INTEGER, state TEXT NOT NULL
  )`).run();
  await db.prepare("INSERT OR IGNORE INTO health45 VALUES('', 0, NULL, '[]')").run();
}

// Use a consistent, single-statement view of the small roster. Heartbeats
// fetch only their own payload, not other receivers' full chart histories.
async function read(db, now, name) {
  const { results } = await db.prepare(`SELECT name,rev,stamp,
    CASE WHEN name='' OR name=? OR ?=1 THEN state END AS state FROM health45`)
    .bind(name ?? '', name === undefined ? 1 : 0).all();
  const clock = results.find(r => !r.name);
  if (!clock) throw new Error('Initialize the health database first.');
  const rows = results.filter(r => r.name);
  const prior = Math.max(clock.stamp ?? -1, ...rows.map(r => r.stamp));
  // A delayed request must never move a clock backwards.
  now = Math.max(prior, now);
  const gap = prior >= 0 && now - prior > GAP;
  const gaps = JSON.parse(clock.state);
  prune(gaps, now - WEEK - GRACE);
  if (gap) gaps.push(prior, now);
  return { now, prior, gap, gaps, clock, rows };
}

// Compare-and-swap on both the clock and latest evidence of availability.
// A concurrent pulse can shorten or eliminate a suspected monitoring gap.
async function saveClock(db, view) {
  const { now, prior, gaps, clock } = view;
  const result = await db.prepare(`UPDATE health45 SET stamp=?,state=?,rev=rev+1
    WHERE name='' AND rev=? AND (SELECT coalesce(max(stamp),-1) FROM health45)=?`)
    .bind(now, JSON.stringify(gaps), clock.rev, prior).run();
  return result.meta.changes === 1;
}

async function expire(db, now) {
  await db.prepare("DELETE FROM health45 WHERE name<>'' AND stamp<=?").bind(now - WEEK).run();
}

export async function tick(db, now) {
  checkTime(now);
  for (let i = 0; i < 6; i++) {
    const v = await read(db, now, '');
    if (v.clock.stamp !== null && v.clock.stamp >= now) return;
    if (await saveClock(db, v)) {
      if (v.rows.some(r => r.stamp <= v.now - WEEK)) await expire(db, v.now);
      return;
    }
  }
  throw new Error('Monitor busy. Retry the tick.');
}

// Flat pairs of seconds, chronological [start,end) intervals. At most one
// silence per 31 seconds or one monitor gap per 151 seconds can be retained.
function prune(pairs, cut) {
  let drop = 0;
  while (pairs[drop + 1] <= cut) drop += 2;
  if (drop) pairs.splice(0, drop);
}

function record(old, now, rtt_ms, healthy, aircraft) {
  const state = old ?? { since: now, last: now, silent: [], samples: {} };
  const { silent, samples, last } = state;
  if (now - last > GRACE) silent.push(last, now);
  prune(silent, now - WEEK);
  // [total, count] pairs ending at the bucket containing 'last'. Preserve
  // empty buckets, as zero milliseconds and no measurement differ.
  for (const [hours, step] of STEPS) {
    const a = samples[hours] ??= [0, 0];
    const limit = hours * 3600 / step + 1;
    const add = Math.min(limit, (floor(now, step) - floor(last, step)) / step);
    if (add) {
      const drop = a.length + 2 * (add - limit);
      if (drop > 0) a.splice(0, drop);
      for (let i = 0; i < add; i++) a.push(0, 0);
    }
    if (rtt_ms !== null) {
      a[a.length - 2] += rtt_ms;
      a[a.length - 1]++;
    }
  }
  return Object.assign(state, { last: now, rtt_ms, healthy, aircraft });
}

export async function pulse(db, name, now, rtt_ms, healthy, aircraft) {
  checkTime(now);
  if (typeof name !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$/.test(name))
    throw new TypeError('Invalid receiver name.');
  if (healthy !== null && typeof healthy !== 'boolean') throw new TypeError('Invalid decoder state.');
  for (const [value, max] of [[rtt_ms, 60000], [aircraft, 100000]]) {
    if (value !== null && (!Number.isInteger(value) || value < 0 || value > max))
      throw new RangeError('Invalid receiver reading.');
  }
  for (let i = 0; i < 8; i++) {
    const v = await read(db, now, name);
    if (v.gap) {
      // Close the shared gap once, even when several senders reconnect.
      await saveClock(db, v);
      continue;
    }
    const row = v.rows.find(r => r.name === name);
    // Coalesce retries. A noisy sender cannot keep rewriting its row on
    // every request, and stale concurrent packets cannot replace new data.
    if (row && now - row.stamp < 4) return;
    if (!row && v.rows.length >= LIMIT) {
      if (!v.rows.some(r => r.stamp <= v.now - WEEK)) throw new RangeError('Receiver limit reached.');
      await expire(db, v.now);
      continue;
    }
    const old = row && row.stamp > v.now - WEEK ? JSON.parse(row.state) : null;
    const state = JSON.stringify(record(old, v.now, rtt_ms, healthy, aircraft));
    // The revision tests prevent losing samples on overlapping requests or
    // committing an old reading inside a gap just closed by another Worker.
    const write = row
      ? db.prepare(`UPDATE health45 SET rev=rev+1, stamp=?, state=?
          WHERE name=? AND rev=? AND stamp=?
          AND (SELECT rev FROM health45 WHERE name='')=?`)
          .bind(v.now, state, name, row.rev, row.stamp, v.clock.rev)
      : db.prepare(`INSERT INTO health45 SELECT ?,1,?,?
          WHERE (SELECT rev FROM health45 WHERE name='')=?
          AND (SELECT count(*) FROM health45 WHERE name<>'')<?
          ON CONFLICT(name) DO NOTHING`)
          .bind(name, v.now, state, v.clock.rev, LIMIT);
    if ((await write.run()).meta.changes === 1) return;
  }
  throw new Error('Monitor busy. Retry the heartbeat.');
}

function percent(span, down, unknown) {
  if (span <= 0 || unknown) return null;
  if (!down) return 100;
  if (down === span) return 0;
  return Math.min(99.99, Math.max(0.01, Math.round(10000 * (span - down) / span) / 100));
}

function report(name, state, now, cut, step, hours, gaps) {
  const { since, last, silent, healthy, rtt_ms, aircraft } = state;
  const lower = Math.max(since, cut);
  const first = floor(lower, step);
  const n = (floor(now, step) - first) / step + 1;
  const down = Array(n).fill(0), unknown = Array(n).fill(0), outages = [];
  const lat = state.samples[hours];
  const latFirst = floor(last, step) - (lat.length / 2 - 1) * step;
  function distribute(a, start, end) {
    start = Math.max(lower, start);
    while (start < end) {
      const i = Math.floor((start - first) / step);
      const next = Math.min(end, first + (i + 1) * step);
      a[i] += next - start;
      start = next;
    }
  }
  function offline(start, end, open) {
    start = Math.max(lower, start);
    if (start < end || open) {
      distribute(down, start, end);
      outages.push([start, open ? null : end]);
    }
  }

  // A monitor gap can only occur between accepted heartbeats. Merge the
  // two ordered interval lists once. After each gap, allow a new check-in
  // for 30 s before attributing additional silence to this receiver.
  let g = 0, online = false, awaiting = false;
  for (let p = 0; p <= silent.length; p += 2) {
    const current = p === silent.length;
    const start = current ? last : silent[p];
    const end = current ? now : silent[p + 1];
    if (!current && end <= lower) continue;
    let deadline = start + GRACE, restarted = false;
    while (g < gaps.length && gaps[g + 1] <= start) g += 2;
    while (g < gaps.length && gaps[g] < end) {
      offline(deadline, gaps[g], false);
      deadline = gaps[g + 1] + GRACE;
      distribute(unknown, gaps[g], Math.min(deadline, end, gaps[g + 2] ?? end));
      restarted = true;
      g += 2;
    }
    offline(deadline, end, current && end >= deadline);
    if (current && end < deadline) {
      awaiting = restarted;
      online = !restarted;
    }
  }
  let unknown_s = 0, down_s = 0;
  const series = [];
  for (let i = 0; i < n; i++) {
    const stamp = first + i * step;
    const span = Math.min(stamp + step, now) - Math.max(stamp, lower);
    const j = 2 * (stamp - latFirst) / step;
    const ms = lat[j + 1] ? Math.round(10 * lat[j] / lat[j + 1]) / 10 : null;
    series.push([stamp, ms, percent(span, down[i], unknown[i])]);
    unknown_s += unknown[i];
    down_s += down[i];
  }
  return {
    name, since, last, online, awaiting,
    healthy: online ? healthy : null, aircraft: online ? aircraft : null,
    rtt_ms: online ? rtt_ms : null, uptime: percent(now - lower, down_s, unknown_s),
    monitored_s: now - lower - unknown_s, down_s, unknown_s,
    outages: outages.slice(-RECENT).reverse(), series
  };
}

function build(now, hours, gaps, entries, preview) {
  const step = stepFor(hours), cut = now - hours * 3600;
  const monitor_gaps = [];
  let monitor_gap_s = 0;
  for (let i = gaps.length - 2; i >= 0 && gaps[i + 1] > cut; i -= 2) {
    const a = Math.max(cut, gaps[i]), b = gaps[i + 1];
    monitor_gap_s += b - a;
    if (monitor_gaps.length < RECENT) monitor_gaps.push([a, b]);
  }
  entries.sort(([a], [b]) => {
    a = a.toLowerCase();
    b = b.toLowerCase();
    return a === b ? 0 : a < b ? -1 : 1;
  });
  return {
    generated: now, hours, bucket_s: step, preview, monitor_gaps, monitor_gap_s,
    receivers: entries.map(([name, state]) => report(name, state, now, cut, step, hours, gaps))
  };
}

export async function snapshot(db, now, hours = 24) {
  checkTime(now);
  stepFor(hours);
  const v = await read(db, now);
  // Read-only. Display a currently open monitoring gap without closing it
  // just because somebody is refreshing their browser.
  const entries = v.rows.filter(r => r.stamp > v.now - WEEK).map(r => [r.name, JSON.parse(r.state)]);
  return build(v.now, hours, v.gaps, entries, false);
}

export function demo(now, hours = 24) {
  checkTime(now);
  stepFor(hours);
  let north, west, south;
  for (let age = 4500; age >= 0; age -= 15) {
    if (age > 2310 && age < 2490) continue;
    const t = now - age;
    north = record(north, t, 21 + (age / 15) % 8, true, 47 + Math.floor(age / 30) % 20);
    if (age <= 780 || age >= 1170)
      west = record(west, t, 46 + Math.floor(age / 30) % 13, age > 240, age > 240 ? 32 : null);
    if (age >= 390) south = record(south, t, 67 + (age / 15) % 21, true, 12);
  }
  return build(now, hours, [now - 2490, now - 2310],
    [['North', north], ['South', south], ['West', west]], true);
}
