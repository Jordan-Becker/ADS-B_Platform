import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { test } from 'node:test';
import { demo, fleetWindows, init, pulse, snapshot, tick } from './history.mjs';

const T = 1_800_000_000, WEEK = 604800;
class FakeD1 {
  sql = new DatabaseSync(':memory:');
  rowsRead = 0;
  rowsWritten = 0;
  statements = new Map();
  prepare(query) {
    let statement = this.statements.get(query);
    if (!statement) {
      statement = this.sql.prepare(query);
      this.statements.set(query, statement);
    }
    const bind = (...args) => ({
      async all() {
        const results = statement.all(...args);
        db.rowsRead += results.length;
        return { success: true, results, meta: { rows_read: results.length, changes: 0 } };
      },
      async run() {
        const result = statement.run(...args);
        // sqlite3_changes() retains the previous DML count across DDL.
        const changes = /^(CREATE|ALTER)/.test(query) ? 0 : result.changes;
        db.rowsWritten += changes;
        return { success: true, results: [], meta: { changes, rows_written: changes } };
      }
    });
    const db = this;
    return { bind, ...bind() };
  }
}
async function fresh(t) {
  const db = new FakeD1();
  t.after(() => db.sql.close());
  await init(db);
  db.rowsWritten = 0;
  return db;
}
async function receiver(db, at, hours = 1) {
  const { receivers } = await snapshot(db, T + at, hours);
  assert.equal(receivers.length, 1);
  return receivers[0];
}

test('empty database, idempotent setup, isolated preview and malformed inputs', async t => {
  const db = await fresh(t);
  await init(db);
  for (const [hours, size] of [[1, 10], [24, 240], [168, 1800]]) {
    const view = demo(T, hours);
    assert.equal(view.preview, true);
    assert.equal(view.bucket_s, size);
    assert.equal(view.monitor_gap_s, 180);
    assert.deepEqual(view.receivers.map(r => r.name), ['North', 'South', 'West']);
    assert.equal(view.receivers[1].online, false);
    assert.equal(view.receivers[2].healthy, false);
    const real = await snapshot(db, T, hours);
    assert.equal(real.preview, false);
    assert.deepEqual(real.receivers, []);
  }
  await assert.rejects(snapshot(db, T, 2));
  for (const invalid of [-1, NaN, Infinity, '123', null, 253402300800]) {
    await assert.rejects(tick(db, invalid));
  }
  await assert.rejects(pulse(db, 'x'.repeat(49), T, null, null, null));
  await assert.rejects(pulse(db, 'x', T, null, null, null, 'yes'));
  const calls = [['', T, 1, true, 1], ['test', T, 60001, true, 0],
    ['a b', T, 1, null, 2], ['x', T, 0, true, -1], ['x', T, 1, 0, 1]];
  for (const args of calls) await assert.rejects(pulse(db, ...args));
  assert.equal(db.rowsWritten, 0);
});

test('1 Hz, one miss, exactly two misses, then recovery with millisecond precision', async t => {
  const db = await fresh(t);
  assert.deepEqual(await pulse(db, 'Shop', T + .25, null, true, 32), { interval_s: 1, accepted: true });
  assert.equal((await receiver(db, .25)).uptime, null);
  await pulse(db, 'Shop', T + 1.25, 0, false, 0);
  const seen = await receiver(db, 2.249);
  assert.equal(seen.online, true);
  assert.equal(seen.missed, 0);
  assert.equal(seen.interval_s, 1);
  assert.equal(seen.healthy, false);
  assert.equal(seen.aircraft, 0);
  assert.equal(seen.rtt_ms, 0);
  assert.equal(seen.uptime, 100);
  assert.equal(seen.deadline, T + 3.25);
  assert.equal((await receiver(db, 2.25)).missed, 1);
  assert.equal((await receiver(db, 3.249)).online, true);
  const edge = await receiver(db, 3.25);
  assert.deepEqual(edge.outages, [[T + 3.25, null]]);
  assert.equal(edge.online, false);
  assert.equal(edge.missed, 2);
  assert.equal(edge.down_s, 0);
  for (const field of ['rtt_ms','healthy','aircraft']) assert.equal(edge[field], null);
  assert.equal((await receiver(db, 3.251)).down_s, .001);
  await tick(db, T + 60);
  await pulse(db, 'Shop', T + 65.25, 25, true, 3);
  const back = await receiver(db, 66.25);
  assert.deepEqual(back.outages, [[T + 3.25, T + 65.25]]);
  assert.equal(back.monitored_s, 66);
  assert.equal(back.down_s, 62);
  assert.equal(back.uptime, 6.06);
  assert.deepEqual(back.series[0], [T, 0, 30.77]);
  assert.deepEqual(back.series[3], [T + 30, null, 0]);
  assert.deepEqual(back.series[6], [T + 60, 25, 16]);
  await init(db);
  assert.deepEqual(await receiver(db, 66.25), back);
});

test('recovery exactly on deadline costs zero, fractional jitter does not drop readings', async t => {
  const db = await fresh(t);
  for (const time of [0, .952, 2.006, 4.006, 5.001, 7.002]) {
    assert.ok((await pulse(db, 'Shop', T + time, 10, true, 1)).accepted);
  }
  const row = await receiver(db, 7.055);
  assert.equal(row.down_s, .001);
  assert.deepEqual(row.outages, [[T + 7.001, T + 7.002]]);
  assert.equal(row.pulses_today, 6);
});

test('browser and radio share 2 s, then settle back to 1 s without changing old deadlines', async t => {
  const db = await fresh(t);
  const send = async (name, s) => (await pulse(db, name, T + s, 10, true, 3)).interval_s;
  const shop = s => send('Shop', s), browser = s => send('Browser-test', s);
  const rows = async s => (await snapshot(db, T + s)).receivers;
  assert.equal(await shop(0), 1);
  assert.equal(await browser(.1), 2);
  assert.equal((await rows(.1))[1].deadline, T + 2);
  assert.equal(await shop(1), 2);
  assert.equal(await browser(2.1), 2);
  assert.equal(await shop(3), 2);
  assert.equal(await shop(5), 2);
  assert.equal((await rows(6.099))[0].missed, 1);
  const [stale, live] = await rows(6.1);
  assert.equal(stale.missed, 2);
  assert.equal(stale.online, false);
  assert.equal(live.deadline, T + 9);
  assert.equal(live.interval_s, 2);
  assert.equal(await shop(7), 1);
  assert.equal(await shop(9.1), 1);
  assert.equal(await browser(9.2), 2);
  assert.equal(await shop(10.1), 2);
  const [recovered, current] = await rows(10.2);
  assert.equal(current.down_s, .1);
  assert.equal(recovered.down_s, 3.1);
  assert.deepEqual(current.outages, [[T + 9, T + 9.1]]);
  assert.deepEqual(recovered.outages, [[T + 6.1, T + 9.2]]);
});

test('a running observer records a multi-hour receiver outage', async t => {
  const db = await fresh(t);
  await pulse(db, 'Shop', T, 35, true, 2);
  for (let s = 60; s <= 10800; s += 60) await tick(db, T + s);
  const report = await receiver(db, 10800, 24);
  assert.equal(report.down_s, 10798);
  assert.equal(report.unknown_s, 0);
  assert.equal(report.uptime, 0.02);
  assert.equal((await receiver(db, 10800, 1)).uptime, 0);
  await pulse(db, 'Shop', T + 10805, null, false, null);
  const back = await receiver(db, 10806, 1);
  assert.deepEqual(back.outages, [[T + 7206, T + 10805]]);
  assert.equal(back.down_s, 3599);
  assert.equal(back.online, true);
  assert.equal(back.healthy, false);
});

test('monitor restart is unknown, with grace and pre-gap downtime intact', async t => {
  const db = await fresh(t);
  await pulse(db, 'Shop', T, 16, true, 0);
  await tick(db, T + 60);
  const writes = db.rowsWritten;
  assert.equal((await receiver(db, 210)).unknown_s, 0);
  const pending = await receiver(db, 230);
  assert.equal(pending.unknown_s, 170);
  assert.equal(pending.uptime, null);
  assert.equal(pending.awaiting, true);
  assert.equal(db.rowsWritten, writes);
  await tick(db, T + 240);
  const waiting = await receiver(db, 241);
  assert.equal(waiting.awaiting, true);
  assert.equal(waiting.down_s, 58);
  assert.equal(waiting.unknown_s, 181);
  assert.deepEqual(waiting.outages, [[T + 2, T + 60]]);
  assert.equal((await receiver(db, 242)).awaiting, false);
  await pulse(db, 'Shop', T + 280, 25, true, 2);
  const active = await receiver(db, 281);
  assert.equal(active.online, true);
  assert.equal(active.down_s, 96);
  assert.equal(active.unknown_s, 182);
  assert.equal(active.uptime, null);
  assert.deepEqual(active.outages, [[T + 242, T + 280], [T + 2, T + 60]]);
  assert.deepEqual((await snapshot(db, T + 290)).monitor_gaps, [[T + 60, T + 240]]);
});

test('adjacent gaps do not double-count recovery grace, early pulse ends grace', async t => {
  const db = await fresh(t);
  await pulse(db, 'Shop', T, 10, true, 5);
  await tick(db, T + 180);
  await tick(db, T + 360);
  await pulse(db, 'Shop', T + 361, 20, true, 6);
  const report = await receiver(db, 362);
  assert.equal(report.monitored_s, 1);
  assert.equal(report.down_s, 0);
  assert.equal(report.unknown_s, 361);
  assert.equal(report.uptime, null);
  assert.equal(report.series[36][2], null);
  assert.equal(report.online, true);
  assert.equal((await snapshot(db, T + 380)).monitor_gap_s, 360);
});

test('concurrent arrivals share one monitor gap, never overwrite another sender', async t => {
  const db = await fresh(t);
  await pulse(db, 'Shop', T, 30, true, 0);
  await pulse(db, 'West', T, 38, true, 4);
  await Promise.all([tick(db, T + 300),
    pulse(db, 'Shop', T + 300, 32, true, 8), pulse(db, 'West', T + 300, 40, true, 1)]);
  let result = await snapshot(db, T + 300);
  assert.deepEqual(result.monitor_gaps, [[T, T + 300]]);
  assert.deepEqual(result.receivers.map(r => r.unknown_s), [300, 300]);
  const before = db.rowsWritten;
  const replies = await Promise.all(Array.from({ length: 8 }, () =>
    pulse(db, 'Shop', T + 301, 36, true, 9)));
  assert.equal(replies.filter(x => x.accepted).length, 1);
  for (const reply of replies) assert.equal(reply.interval_s, 2);
  for (const time of [301.05, 301.1, 300.5, 298]) {
    assert.deepEqual(await pulse(db, 'Shop', T + time, 500, false, 0),
      { interval_s: 2, accepted: false });
  }
  assert.equal(db.rowsWritten - before, 1);
  result = await snapshot(db, T + 301.9);
  assert.equal(result.receivers[0].rtt_ms, 36);
  assert.equal(result.receivers[0].series.at(-1)[1], 34);
  assert.equal(result.receivers[1].rtt_ms, 40);
  for (let s = 302; s <= 700; s++) await pulse(db, 'West', T + s, 38, true, 1);
  result = await snapshot(db, T + 700);
  assert.equal(result.monitor_gap_s, 300);
  assert.equal(result.receivers[0].down_s, 395);
  assert.equal(result.receivers[1].online, true);
});

test('concurrent new roster settles, no history loss, 20 identities including test', async t => {
  const db = await fresh(t);
  const ids = ['x'.repeat(48), 'Browser-test', ...Array.from({length: 18}, (_, i) => 'Pi-' + i)];
  await Promise.all(ids.map(name => pulse(db, name, T, null, null, null)));
  await assert.rejects(pulse(db, 'Overflow', T, 10, true, 1), /limit/);
  const promises = await Promise.all(ids.map(name => pulse(db, name, T + 1, 10, true, 1)));
  for (const p of promises) assert.deepEqual(p, {interval_s: 20, accepted: true});
  const {receivers} = await snapshot(db, T + 40.999);
  assert.equal(receivers.length, 20);
  for (const r of receivers) {
    assert.equal(r.online, true);
    assert.equal(r.missed, 1);
    assert.equal(r.since, T);
  }
  assert.ok((await snapshot(db, T + 41)).receivers.every(r => !r.online));
  await tick(db, T + 1 + WEEK);
  assert.deepEqual((await snapshot(db, T + 1 + WEEK)).receivers, []);
  await pulse(db, 'New', T + 1 + WEEK, 0, true, 0);
  assert.equal((await receiver(db, 1 + WEEK)).unknown_s, 0);
});

test('old SQLite rows retain their 30 s history, then use the new per-pulse promise', async t => {
  const db = new FakeD1();
  t.after(() => db.sql.close());
  db.sql.exec(`CREATE TABLE health45 (name TEXT PRIMARY KEY NOT NULL, rev INTEGER NOT NULL,
    stamp INTEGER, state TEXT NOT NULL);
    INSERT INTO health45 VALUES('', 0, NULL, '[]')`);
  const state = {since:T, last:T+90, silent:[T,T+60], healthy:true, rtt_ms:12, aircraft:4,
    samples:{1:[12,1],24:[12,1],168:[12,1]}};
  db.sql.prepare("INSERT INTO health45 VALUES('Shop',7,?,?)").run(T+90, JSON.stringify(state));
  await Promise.all([init(db), init(db)]);
  const initial = await receiver(db, 115);
  assert.equal(initial.down_s, 30);
  assert.equal(initial.deadline, T + 120);
  assert.equal(initial.online, true);
  assert.equal((await receiver(db, 121)).down_s, 31);
  assert.equal(db.rowsWritten, 0);
  assert.equal(db.sql.prepare("SELECT state FROM health45 WHERE name='Shop'").get().state,
    JSON.stringify(state));
  await pulse(db, 'Shop', T + 125.301, 25, true, 7);
  assert.equal(db.rowsWritten, 1);
  const back = await receiver(db, 126);
  assert.equal(back.since, T);
  assert.equal(back.interval_s, 1);
  assert.equal(back.deadline, T + 127.301);
  assert.equal(back.down_s, 35.301);
  assert.deepEqual(back.outages, [[T + 120,T + 125.301],[T + 30,T + 60]]);
  assert.equal(back.series[9][1], 12);
  assert.equal(back.series[12][1], 25);
  assert.equal((await receiver(db, 127.301)).online, false);
  await init(db);
  assert.deepEqual(await receiver(db, 126), back);
});

test('legacy stays at 5 s and misses twice, adaptive rejoin uses prior legacy deadline', async t => {
  const db = await fresh(t);
  for (const s of [0,5,10]) assert.equal((await pulse(db, 'Shop', T+s, 10, true, 2, false)).interval_s, 5);
  assert.equal((await receiver(db, 15)).missed, 1);
  assert.equal((await receiver(db, 19.999)).online, true);
  assert.equal((await receiver(db, 20)).online, false);
  assert.equal((await pulse(db, 'Shop', T+25, 12, true, 2)).interval_s, 1);
  const upgraded = await receiver(db, 25);
  assert.equal(upgraded.down_s, 5);
  assert.deepEqual(upgraded.outages, [[T+20,T+25]]);
  assert.equal(upgraded.deadline, T + 27);
});

test('settled rosters fit daily requests, writes and read budget with ticks and dashboard refreshes', async t => {
  for (const [legacy, modern, period] of [[0,1,1], [0,2,2], [0,3,3], [0,10,10], [0,20,20],
    [1,1,2], [2,3,5], [4,16,80]]) {
    const db = await fresh(t);
    const group = Array.from({length: legacy + modern}, (_, i) => ({
      name: 'Pi-' + i, adaptive:i >= legacy, due:0
    }));
    const minuteSpan = 240;
    let requests = 0;
    for (let s = 0; s <= minuteSpan * 2; s++) {
      for (const unit of group) {
        if (unit.due !== s) continue;
        const reply = await pulse(db, unit.name, T+s, 28, true, 2, unit.adaptive);
        assert.ok(reply.accepted);
        if (s >= minuteSpan) assert.equal(reply.interval_s, unit.adaptive ? period : 5);
        unit.due += reply.interval_s;
        requests++;
      }
      if (s % 60 === 0) { await tick(db, T+s); requests++; }
      if (s % 15 === 0) {
        const views = await fleetWindows(db, T+s);
        assert.deepEqual(views.map(r => r.hours), [1,24,168]);
        assert.ok(views.every(view => view.receivers.every(r => r.online && r.down_s === 0)));
        requests++;
      }
      if (s === minuteSpan) {
        requests = 0;
        db.rowsRead = db.rowsWritten = 0;
      }
    }
    const daily = 86400 / minuteSpan;
    assert.ok(requests * daily <= 93600);
    assert.ok(db.rowsWritten * daily <= 87840);
    assert.equal(db.rowsWritten + minuteSpan / 15, requests);
    assert.equal(db.rowsRead, requests * (group.length + 1));
    // Estimate extra predicate/index reads on D1 in addition to result rows.
    assert.ok((db.rowsRead + 6 * db.rowsWritten + group.length * 4) * daily < 5000000);
  }
});

test('three private windows are one consistent read, UTC daily count excludes retries', async t => {
  const db = await fresh(t);
  const midnight = Math.floor(T/86400) * 86400;
  await pulse(db, 'Shop', midnight-1, 5, true, 0);
  await pulse(db, 'Shop', midnight-.9, 5, true, 0);
  assert.equal((await snapshot(db, midnight-1)).receivers[0].pulses_today, 1);
  assert.equal((await snapshot(db, midnight)).receivers[0].pulses_today, 0);
  await pulse(db, 'Shop', midnight, 6, true, 0);
  await pulse(db, 'Shop', midnight+1, 7, true, 0);
  db.rowsRead = db.rowsWritten = 0;
  const result = await fleetWindows(db, midnight+1.234);
  assert.equal(db.rowsRead, 2);
  assert.equal(db.rowsWritten, 0);
  for (const view of result) {
    assert.equal(view.receivers[0].pulses_today, 2);
    assert.deepEqual(view, await snapshot(db, midnight+1.234, view.hours));
  }
});

test('rolling histories stay bounded, cut intervals, preserve all counts beyond 32 events', async t => {
  const db = await fresh(t);
  // Seed an entire old-format week without issuing thousands of slow D1 round trips.
  const old = {since:T, last:T+WEEK, silent:[], healthy:true, rtt_ms:10, aircraft:2,
    samples:{1:[10,1],24:[10,1],168:[10,1]}};
  for (let s = 0; s < WEEK; s += 120) old.silent.push(T+s,T+s+120);
  db.sql.prepare("INSERT INTO health45(name,rev,stamp,state) VALUES('Test',1,?,?)")
    .run(T+WEEK, JSON.stringify(old));
  await pulse(db, 'Test', T+WEEK+5, 10, true, 2);
  const size = db.sql.prepare("SELECT length(state) AS bytes FROM health45 WHERE name='Test'").get().bytes;
  assert.ok(size < 250000);
  for (const [hours, length] of [[1, 361], [24, 361], [168, 337]]) {
    const out = await receiver(db, WEEK + 5, hours);
    assert.equal(out.uptime, 25);
    assert.equal(out.outages.length, Math.min(32, hours * 30));
    assert.equal(out.series.length, length);
    assert.equal(out.series.at(-1)[1], 10);
    assert.equal(out.series.at(-1)[2], 100);
  }
  for (let s = 8; s <= 68; s += 3) await pulse(db, 'Test', T + WEEK + s, 10, true, 2);
  for (const hours of [1,24,168]) {
    // The rolling cut clips the first 90 s outage. New outages cost 1 s each.
    const out = await receiver(db, WEEK + 68, hours);
    assert.equal(out.down_s, hours * 2700 - 38 + 21);
    assert.deepEqual(out.outages[0], [T+WEEK+67,T+WEEK+68]);
  }
});

test('monitor gap total is not truncated to recent events', async t => {
  const db = await fresh(t);
  await tick(db, T);
  for (let s = 180; s <= 7200; s += 180) await tick(db, T + s);
  const view = await snapshot(db, T + 7200);
  assert.equal(view.monitor_gaps.length, 32);
  assert.equal(view.monitor_gap_s, 7200);
});

test('a long gap and long outage stay compact on recovery and clip to all chart windows', async t => {
  const db = await fresh(t);
  await pulse(db, 'Shop', T, 20, true, 1);
  const resume = WEEK - 90000;
  await tick(db, T + resume);
  for (let s = resume + 120; s <= WEEK - 120; s += 120) await tick(db, T + s);
  await pulse(db, 'Shop', T + WEEK - 1.5, 25, true, 2);
  const size = db.sql.prepare("SELECT length(state) AS bytes FROM health45 WHERE name='Shop'").get().bytes;
  assert.ok(size < 12000);
  const [hour, day, week] = (await fleetWindows(db, T + WEEK)).map(view => view.receivers[0]);
  assert.equal(hour.down_s, 3598.5);
  assert.equal(day.down_s, 86398.5);
  assert.equal(week.down_s, 89996.5);
  assert.equal(week.unknown_s, resume + 2);
  assert.equal(day.unknown_s, 0);
  assert.equal(hour.unknown_s, 0);
  assert.deepEqual(hour.outages, [[T + WEEK - 3600, T + WEEK - 1.5]]);
  assert.deepEqual(week.outages, [[T + resume + 2, T + WEEK - 1.5]]);
  assert.equal(week.series[0][2], null);
  assert.equal(day.series[0][2], 0);
});
