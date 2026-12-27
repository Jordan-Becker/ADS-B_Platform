import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { test } from 'node:test';
import { demo, init, pulse, snapshot, tick } from './history.mjs';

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
        const changes = query.startsWith('CREATE') ? 0 : result.changes;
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
  await assert.rejects(tick(db, -1));
  const calls = [['', T, 1, true, 1], ['test', T, 60001, true, 0],
    ['a b', T, 1, null, 2], ['x', T, 0, true, -1], ['x', T, 1, 0, 1]];
  for (const args of calls) await assert.rejects(pulse(db, ...args));
  assert.equal(db.rowsWritten, 0);
});

test('actual outage, recovery, stale data and honest uptime at the exact boundary', async t => {
  const db = await fresh(t);
  await pulse(db, 'Shop', T, null, true, 32);
  assert.equal((await receiver(db, 0)).uptime, null);
  await pulse(db, 'Shop', T + 5, 0, false, 0);
  const seen = await receiver(db, 34);
  assert.equal(seen.online, true);
  assert.equal(seen.healthy, false);
  assert.equal(seen.aircraft, 0);
  assert.equal(seen.rtt_ms, 0);
  assert.equal(seen.uptime, 100);
  const edge = await receiver(db, 35);
  assert.deepEqual(edge.outages, [[T + 35, null]]);
  assert.equal(edge.online, false);
  for (const field of ['rtt_ms','healthy','aircraft']) assert.equal(edge[field], null);
  await tick(db, T + 60);
  await pulse(db, 'Shop', T + 65, 25, true, 3);
  const back = await receiver(db, 80);
  assert.deepEqual(back.outages, [[T + 35, T + 65]]);
  assert.equal(back.monitored_s, 80);
  assert.equal(back.down_s, 30);
  assert.equal(back.uptime, 62.5);
  assert.deepEqual(back.series[0], [T, 0, 100]);
  assert.deepEqual(back.series[3], [T + 30, null, 50]);
  assert.deepEqual(back.series[6], [T + 60, 25, 50]);
  assert.deepEqual(back.series.at(-1), [T + 80, null, null]);
  await init(db);
  assert.deepEqual(await receiver(db, 80), back);
});

test('a running observer records a multi-hour receiver outage', async t => {
  const db = await fresh(t);
  await pulse(db, 'Shop', T, 35, true, 2);
  for (let s = 60; s <= 10800; s += 60) await tick(db, T + s);
  const report = await receiver(db, 10800, 24);
  assert.equal(report.down_s, 10770);
  assert.equal(report.unknown_s, 0);
  assert.equal(report.uptime, 0.28);
  assert.equal((await receiver(db, 10800, 1)).uptime, 0);
  await pulse(db, 'Shop', T + 10805, null, false, null);
  const back = await receiver(db, 10810, 1);
  assert.deepEqual(back.outages, [[T + 7210, T + 10805]]);
  assert.equal(back.down_s, 3595);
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
  const waiting = await receiver(db, 250);
  assert.equal(waiting.awaiting, true);
  assert.equal(waiting.down_s, 30);
  assert.equal(waiting.unknown_s, 190);
  assert.deepEqual(waiting.outages, [[T + 30, T + 60]]);
  assert.equal((await receiver(db, 270)).awaiting, false);
  await pulse(db, 'Shop', T + 280, 25, true, 2);
  const active = await receiver(db, 290);
  assert.equal(active.online, true);
  assert.equal(active.down_s, 40);
  assert.equal(active.unknown_s, 210);
  assert.equal(active.uptime, null);
  assert.deepEqual(active.outages, [[T + 270, T + 280], [T + 30, T + 60]]);
  assert.deepEqual((await snapshot(db, T + 290)).monitor_gaps, [[T + 60, T + 240]]);
});

test('adjacent gaps do not double-count recovery grace, early pulse ends grace', async t => {
  const db = await fresh(t);
  await pulse(db, 'Shop', T, 10, true, 5);
  await tick(db, T + 180);
  await tick(db, T + 360);
  await pulse(db, 'Shop', T + 370, 20, true, 6);
  const report = await receiver(db, 380);
  assert.equal(report.monitored_s, 10);
  assert.equal(report.down_s, 0);
  assert.equal(report.unknown_s, 370);
  assert.equal(report.uptime, null);
  assert.equal(report.series[37][2], 100);
  assert.equal(report.online, true);
  assert.equal((await snapshot(db, T + 380)).monitor_gap_s, 360);
});

test('concurrent arrivals share one monitor gap, never overwrite another sender', async t => {
  const db = await fresh(t);
  await pulse(db, 'Shop', T, 30, true, 0);
  await pulse(db, 'West', T, 38, true, 4);
  await Promise.all([tick(db, T + 300),
    pulse(db, 'Shop', T + 300, 32, true, 8), pulse(db, 'West', T + 300, 40, true, 1)]);
  let result = await snapshot(db, T + 310);
  assert.deepEqual(result.monitor_gaps, [[T, T + 300]]);
  assert.deepEqual(result.receivers.map(r => r.unknown_s), [300, 300]);
  const before = db.rowsWritten;
  await Promise.all([pulse(db, 'Shop', T + 305, 34, false, 0),
    pulse(db, 'Shop', T + 310, 36, true, 9)]);
  await pulse(db, 'Shop', T + 311, 500, false, 0);
  await pulse(db, 'Shop', T + 309, 500, false, 0);
  assert.equal(db.rowsWritten - before, 2);
  result = await snapshot(db, T + 312);
  assert.equal(result.receivers[0].rtt_ms, 36);
  assert.equal(result.receivers[0].series.at(-1)[1], 34);
  assert.equal(result.receivers[1].rtt_ms, 40);
  for (let s = 320; s < 700; s += 10) await pulse(db, 'West', T + s, 38, true, 1);
  result = await snapshot(db, T + 700);
  assert.equal(result.monitor_gap_s, 300);
  assert.equal(result.receivers[0].down_s, 360);
  assert.equal(result.receivers[1].online, true);
});

test('constant roster size, duplicate suppression, single-row readings and bounded writes', async t => {
  const db = await fresh(t);
  const ids = ['Shop', 'Browser-test', 'North', 'West'];
  await Promise.all(ids.map(name => pulse(db, name, T, null, null, null)));
  await assert.rejects(pulse(db, 'Fifth', T, 10, true, 1), /limit/);
  db.rowsRead = db.rowsWritten = 0;
  for (let s = 5; s <= 60; s += 5) {
    for (const name of ids) await pulse(db, name, T + s, 20, true, 0);
    await snapshot(db, T + s);
  }
  await tick(db, T + 60);
  assert.equal(db.rowsWritten, 49);
  assert.equal(db.rowsRead, 61 * 5);
  assert.ok(db.rowsWritten * 1440 < 100000);
  // Include ample margin for D1's extra internal reads for predicates.
  assert.ok((db.rowsRead + 5 * db.rowsWritten) * 1440 < 5000000);
  await tick(db, T + 60 + WEEK);
  assert.deepEqual((await snapshot(db, T + 60 + WEEK)).receivers, []);
  await pulse(db, 'New', T + 60 + WEEK, 0, true, 0);
  assert.equal((await receiver(db, 60 + WEEK)).unknown_s, 0);
});

test('rolling histories stay bounded, cut intervals, preserve all counts beyond 32 events', async t => {
  const db = await fresh(t);
  for (let s = 0; s <= WEEK; s += 120) await pulse(db, 'Test', T + s, 10, true, 2);
  const size = db.sql.prepare("SELECT length(state) AS bytes FROM health45 WHERE name='Test'").get().bytes;
  assert.ok(size < 160000);
  for (const [hours, length] of [[1, 361], [24, 361], [168, 337]]) {
    const out = await receiver(db, WEEK + 5, hours);
    assert.equal(out.uptime, 25);
    assert.equal(out.outages.length, Math.min(32, hours * 30));
    assert.equal(out.series.length, length);
    assert.equal(out.series.at(-1)[1], 10);
    assert.equal(out.series.at(-1)[2], 100);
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
