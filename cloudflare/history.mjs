// One D1 row per receiver and one observer row (empty name). Only the name
// is indexed. A normal heartbeat updates one row, including all three charts.
// All timestamps come from the Worker, never from the sender.
const WEEK = 604800, OLD_GRACE = 30, GAP = 150, LIMIT = 20, RECENT = 32;
const STEPS = new Map([[1, 10], [24, 240], [168, 1800]]);
const floor = (t, step) => Math.floor(t / step) * step;
const ms = t => Math.round(t * 1000);
// adaptive_s is the promised period, 0 for a fixed 5 s client, NULL before
// migration. Four pre-upgrade slots (three radios and Browser-test) can
// consume 4/5 of the shared rate, leaving up to 16 new clients on 80 s.
const FIXED = 5, MAX_INTERVAL = (LIMIT - 4) * FIXED;
const grace = interval => interval == null ? OLD_GRACE : 2 * (interval || FIXED);

function cadence(rows, name, now, restart) {
  let modern = 1, legacy = 0;
  for (const r of rows) {
    if (r.name === name || r.stamp < restart || now >= r.stamp + grace(r.adaptive_s)) continue;
    if (r.adaptive_s) modern++;
    else legacy++;
  }
  if (!legacy) return modern;
  // Reserve one fifth of a request per second per fixed sender. Rounding up
  // keeps the combined rate within one request per second.
  return legacy >= FIXED ? MAX_INTERVAL : Math.ceil(modern * FIXED / (FIXED - legacy));
}

function checkTime(now) {
  if (!Number.isFinite(now) || now < 0 || now >= 253402300800)
    throw new RangeError('Use UTC seconds.');
  return ms(now) / 1000;
}

function stepFor(hours) {
  if (!STEPS.has(hours)) throw new RangeError('Select 1, 24 or 168 hours.');
  return STEPS.get(hours);
}

export async function init(db) {
  await db.prepare(`CREATE TABLE IF NOT EXISTS health45 (
    name TEXT PRIMARY KEY NOT NULL, rev INTEGER NOT NULL, stamp REAL, state TEXT NOT NULL,
    adaptive_s INTEGER
  )`).run();
  // SQLite's INTEGER affinity on existing stamp columns also stores fractional
  // seconds as REAL. A nullable column lets old rows retain their 30 s grace
  // until the next accepted check-in, without rewriting any of their history.
  const hasInterval = async () => (await db.prepare('PRAGMA table_info(health45)').all())
    .results.some(c => c.name === 'adaptive_s');
  if (!await hasInterval()) {
    try { await db.prepare('ALTER TABLE health45 ADD COLUMN adaptive_s INTEGER').run(); }
    catch (error) { if (!await hasInterval()) throw error; } // concurrent setup
  }
  await db.prepare("INSERT OR IGNORE INTO health45(name,rev,stamp,state) VALUES('',0,NULL,'[]')").run();
}

// Use a consistent view of the roster, without reading other receivers' charts
// into the Worker on every pulse.
async function read(db, now, name) {
  const { results } = await db.prepare(`SELECT name,rev,stamp,adaptive_s,
    CASE WHEN name='' OR name=? OR ?=1 THEN state END AS state FROM health45`)
    .bind(name ?? '', name === undefined ? 1 : 0).all();
  const clock = results.find(r => !r.name);
  if (!clock) throw new Error('Initialize the health database first.');
  const rows = results.filter(r => r.name);
  const prior = Math.max(clock.stamp ?? -1, ...rows.map(r => r.stamp));
  // A delayed request must never move a clock backwards.
  now = Math.max(prior, now);
  const gap = prior >= 0 && now > prior + GAP;
  const gaps = JSON.parse(clock.state);
  let drop = 0;
  while (gaps[drop + 1] <= now - WEEK - 2 * MAX_INTERVAL) drop += 2;
  if (drop) gaps.splice(0, drop);
  if (gap) gaps.push(prior, now);
  return { now, prior, gap, gaps, clock, rows };
}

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
  now = checkTime(now);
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

// Split one silence using the interval promised at its START. During a gap
// and the first two chances to reconnect, the monitor cannot assign blame.
// Intervals are half-open, so recovery exactly at the deadline costs zero.
function silence(start, end, wait, gaps, emit) {
  let deadline = start + wait, restarted = false;
  for (let i = 0; i < gaps.length && gaps[i] < end; i += 2) {
    if (gaps[i + 1] <= start) continue;
    if (deadline < gaps[i]) emit(deadline, gaps[i], false);
    deadline = gaps[i + 1] + wait;
    emit(gaps[i], Math.min(deadline, end, gaps[i + 2] ?? end), true);
    restarted = true;
  }
  if (deadline < end) emit(deadline, end, false);
  return { deadline, awaiting: restarted && end < deadline };
}

// Up to 302,400 short outages can fit in a week. Two full timestamps apiece
// would exceed D1's 2 MB row limit. Store 120 s blocks with total milliseconds
// for the longer charts, and small variable-length integers for exact cuts.
// Each pair encodes the time from the previous end, then duration plus a flag.
// Even a continuous 2.016 s failure/recovery cycle uses only 5 ASCII bytes
// per event, plus one header per block. Only the last block changes on append.
const BLOCK = 120, digits = '0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ-_';
function pack(value) {
  let s = '';
  while (value >= 32) {
    s += digits[32 + (value & 31)];
    value >>>= 5;
  }
  return s + digits[value];
}

function archive(state, start, end, unknown) {
  if (!unknown) {
    state.outages.push([start, end]);
    if (state.outages.length > RECENT) state.outages.shift();
  }
  const blocks = state.blocks;
  let a = ms(start), b = ms(end);
  while (a < b) {
    const stamp = floor(a, BLOCK * 1000);
    // Keep a multi-day outage or monitor gap as one run of whole blocks.
    // Expanding a week into 5,040 records per receiver would penalize every
    // subsequent heartbeat and every dashboard read after recovery.
    if (stamp === a && b - a >= BLOCK * 1000) {
      const next = floor(b, BLOCK * 1000);
      blocks.push([a, unknown ? 0 : next - a, unknown ? next - a : 0]);
      a = next;
      continue;
    }
    let block = blocks.at(-1);
    if (!block || block[0] !== stamp) {
      block = [stamp, 0, 0, 0, '']; // UTC ms, down, unknown, last offset, detail
      blocks.push(block);
    }
    const next = Math.min(stamp + BLOCK * 1000, b);
    block[unknown ? 2 : 1] += next - a;
    block[4] += pack(a - stamp - block[3]) + pack((next - a) * 2 + Number(unknown));
    block[3] = next - stamp;
    a = next;
  }
}

function blockEnd(block) {
  return block[0] + (block.length === 3 ? block[1] + block[2] : BLOCK * 1000);
}

function detail(block, emit) {
  const data = block[4];
  let pos = 0, cursor = block[0];
  function unpack() {
    let n = 0, shift = 0, digit;
    do {
      digit = digits.indexOf(data[pos++]);
      n |= (digit & 31) << shift;
      shift += 5;
    } while (digit >= 32);
    return n;
  }
  while (pos < data.length) {
    const start = cursor + unpack(), value = unpack();
    cursor = start + (value >>> 1);
    emit(start, cursor, !!(value & 1));
  }
}

// Previous versions stored [last seen, recovery] pairs, not outage boundaries.
// Convert those with their original deadline. Reading a report remains read-only,
// and the next normal heartbeat persists the conversion in its single update.
function restore(row, gaps, now) {
  const state = JSON.parse(row.state);
  if (state.silent) {
    state.blocks = [];
    state.outages = [];
    for (let i = 0; i < state.silent.length; i += 2) {
      if (state.silent[i + 1] <= now - WEEK) continue;
      silence(state.silent[i], state.silent[i + 1], OLD_GRACE, gaps,
        (a, b, unknown) => archive(state, Math.max(a, now - WEEK), b, unknown));
    }
    delete state.silent;
  }
  return state;
}

function record(old, now, rtt_ms, healthy, aircraft, previous, gaps) {
  const state = old ?? { since: now, last: now, blocks: [], outages: [], samples: {} };
  const { samples, last, blocks } = state;
  if (now > last + Math.min(grace(previous), GAP)) {
    silence(last, now, grace(previous), gaps, (a, b, unknown) => archive(state, a, b, unknown));
  }
  let drop = 0;
  while (drop < blocks.length && blockEnd(blocks[drop]) <= ms(now - WEEK)) drop++;
  if (drop) blocks.splice(0, drop);
  while (state.outages.length && state.outages[0][1] <= now - WEEK) state.outages.shift();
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
  const pulses = floor(now, 86400) === floor(last, 86400) ? (state.pulses || 0) + 1 : 1;
  return Object.assign(state, { last: now, rtt_ms, healthy, aircraft, pulses });
}

export async function pulse(db, name, now, rtt_ms, healthy, aircraft, adaptive = true) {
  now = checkTime(now);
  if (typeof name !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$/.test(name))
    throw new TypeError('Invalid receiver name.');
  if (healthy !== null && typeof healthy !== 'boolean') throw new TypeError('Invalid decoder state.');
  if (typeof adaptive !== 'boolean') throw new TypeError('Invalid heartbeat mode.');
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
    // A duplicate cannot change the previous promise or postpone a deadline.
    // Permit normal jitter on the next check-in, including subsecond arrivals.
    if (row && now < row.stamp + (row.adaptive_s || FIXED) / 2)
      return { interval_s: row.adaptive_s || FIXED, accepted: false };
    if (!row && v.rows.length >= LIMIT) {
      if (!v.rows.some(r => r.stamp <= v.now - WEEK)) throw new RangeError('Receiver limit reached.');
      await expire(db, v.now);
      continue;
    }
    // Count this sender exactly once, even on recovery. Retained offline rows
    // do not slow the active group. Concurrent joins settle on the next round.
    const promise = adaptive ? cadence(v.rows, name, v.now, v.gaps.at(-1) ?? -1) : 0;
    const old = row && row.stamp > v.now - WEEK ? restore(row, v.gaps, v.now) : null;
    const state = JSON.stringify(record(old, v.now, rtt_ms, healthy, aircraft, row?.adaptive_s, v.gaps));
    // The revision tests prevent losing samples on overlapping requests or
    // committing an old reading inside a gap just closed by another Worker.
    const write = row
      ? db.prepare(`UPDATE health45 SET rev=rev+1, stamp=?, state=?, adaptive_s=?
          WHERE name=? AND rev=? AND stamp=?
          AND (SELECT rev FROM health45 WHERE name='')=?`)
          .bind(v.now, state, promise, name, row.rev, row.stamp, v.clock.rev)
      : db.prepare(`INSERT INTO health45(name,rev,stamp,state,adaptive_s) SELECT ?,1,?,?,?
          WHERE (SELECT rev FROM health45 WHERE name='')=?
          AND (SELECT count(*) FROM health45 WHERE name<>'')<?
          ON CONFLICT(name) DO NOTHING`)
          .bind(name, v.now, state, promise, v.clock.rev, LIMIT);
    if ((await write.run()).meta.changes === 1) return { interval_s: promise || FIXED, accepted: true };
  }
  throw new Error('Monitor busy. Retry the heartbeat.');
}

function percent(span, down, unknown) {
  if (span <= 0 || unknown) return null;
  if (!down) return 100;
  if (down === span) return 0;
  return Math.min(99.99, Math.max(0.01, Math.round(10000 * (span - down) / span) / 100));
}

function report(name, state, interval, now, cut, step, hours, gaps) {
  const { since, last, healthy, rtt_ms, aircraft } = state;
  const lower = Math.max(since, cut), lowerMs = ms(lower);
  const first = floor(lower, step), firstMs = ms(first), stepMs = step * 1000;
  const n = (floor(now, step) - first) / step + 1;
  const down = Array(n).fill(0), unknown = Array(n).fill(0);
  const outages = state.outages.filter(([, b]) => b > lower).map(([a, b]) => [Math.max(a, lower), b]);
  const lat = state.samples[hours];
  const latFirst = floor(last, step) - (lat.length / 2 - 1) * step;
  function distribute(start, end, isUnknown) {
    const data = isUnknown ? unknown : down;
    start = Math.max(lowerMs, start);
    while (start < end) {
      const i = Math.floor((start - firstMs) / stepMs);
      const next = Math.min(end, firstMs + (i + 1) * stepMs);
      data[i] += next - start;
      start = next;
    }
  }

  for (const block of state.blocks) {
    if (blockEnd(block) <= lowerMs) continue;
    if (block.length === 3) distribute(block[0], blockEnd(block), !!block[2]);
    else if (step < BLOCK || block[0] < lowerMs) detail(block, distribute);
    else {
      const i = Math.floor((block[0] - firstMs) / stepMs);
      down[i] += block[1];
      unknown[i] += block[2];
    }
  }
  const wait = grace(interval);
  const { deadline, awaiting } = silence(last, now, wait, gaps, (a, b, isUnknown) => {
    distribute(ms(a), ms(b), isUnknown);
    if (!isUnknown && b > lower) outages.push([Math.max(lower, a), b]);
  });
  const online = !awaiting && now < deadline;
  if (!online && !awaiting) {
    if (now === deadline) outages.push([deadline, null]);
    else outages.at(-1)[1] = null;
  }
  const missed = awaiting ? 0 : !online ? 2 : now >= deadline - wait / 2 ? 1 : 0;
  let unknownMs = 0, downMs = 0;
  const series = [];
  for (let i = 0; i < n; i++) {
    const stamp = first + i * step;
    const span = ms(Math.min(stamp + step, now)) - ms(Math.max(stamp, lower));
    const j = 2 * (stamp - latFirst) / step;
    const latency = lat[j + 1] ? Math.round(10 * lat[j] / lat[j + 1]) / 10 : null;
    series.push([stamp, latency, percent(span, down[i], unknown[i])]);
    unknownMs += unknown[i];
    downMs += down[i];
  }
  const span = ms(now) - lowerMs;
  return {
    name, since, last, online, awaiting, interval_s: interval || FIXED, missed, deadline,
    pulses_today: floor(now, 86400) === floor(last, 86400) ? state.pulses || 0 : 0,
    healthy: online ? healthy : null, aircraft: online ? aircraft : null,
    rtt_ms: online ? rtt_ms : null, uptime: percent(span, downMs, unknownMs),
    monitored_s: (span - unknownMs) / 1000, down_s: downMs / 1000, unknown_s: unknownMs / 1000,
    outages: outages.slice(-RECENT).reverse(), series
  };
}

function build(now, hours, gaps, entries, preview) {
  const step = stepFor(hours), cut = now - hours * 3600;
  const monitor_gaps = [];
  let gapMs = 0;
  for (let i = gaps.length - 2; i >= 0 && gaps[i + 1] > cut; i -= 2) {
    const a = Math.max(cut, gaps[i]), b = gaps[i + 1];
    gapMs += ms(b) - ms(a);
    if (monitor_gaps.length < RECENT) monitor_gaps.push([a, b]);
  }
  entries.sort(([a], [b]) => {
    a = a.toLowerCase();
    b = b.toLowerCase();
    return a === b ? 0 : a < b ? -1 : 1;
  });
  return {
    generated: now, hours, bucket_s: step, preview, monitor_gaps, monitor_gap_s: gapMs / 1000,
    receivers: entries.map(([name, state, interval]) => report(name, state, interval, now, cut, step, hours, gaps))
  };
}

async function windows(db, now, hours) {
  const v = await read(db, checkTime(now));
  // A reader may show an open monitoring gap but cannot close it. Decode
  // once even when exporting all three ranges to the private fleet view.
  const entries = v.rows.filter(r => r.stamp > v.now - WEEK)
    .map(r => [r.name, restore(r, v.gaps, v.now), r.adaptive_s]);
  return hours.map(h => build(v.now, h, v.gaps, entries, false));
}

export async function snapshot(db, now, hours = 24) {
  stepFor(hours);
  return (await windows(db, now, [hours]))[0];
}

export async function fleetWindows(db, now) {
  return windows(db, now, [...STEPS.keys()]);
}

export function demo(now, hours = 24) {
  now = checkTime(now);
  stepFor(hours);
  const gaps = [now - 2490, now - 2310];
  let north, west, south;
  for (let age = 4500; age >= 0; age -= 3) {
    if (age > 2310 && age < 2490) continue;
    const t = now - age;
    north = record(north, t, 21 + (age / 3) % 8, true, 47 + Math.floor(age / 30) % 20, 3, gaps);
    if (age <= 780 || age >= 1170)
      west = record(west, t, 46 + Math.floor(age / 30) % 13, age > 240, age > 240 ? 32 : null, 3, gaps);
    if (age >= 390) south = record(south, t, 67 + (age / 3) % 21, true, 12, 3, gaps);
  }
  return build(now, hours, gaps, [['North', north, 3], ['South', south, 3], ['West', west, 3]], true);
}
