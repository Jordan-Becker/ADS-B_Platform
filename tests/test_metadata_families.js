'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const stamp = Date.UTC(2026, 11, 9, 12);
// Representative tar1090 database shards and readsb details. The test only
// mocks HTTP; the artwork and address resolver are the shipping implementations.
const models = ['B77W', 'B789', 'B744', 'B738', 'A388', 'A20N', 'R44', 'H47', 'UAV'];
const categories = ['A5', 'A5', 'A5', 'A3', 'A5', 'A3', 'A7', 'A7', 'B6'];
const ids = models.map((unused, i) => (0xa01000 + i).toString(16));
const shard = Object.fromEntries(ids.map((id, i) => [id.slice(1).toUpperCase(), ['NTEST', models[i]]]));
const files = {'/tar1090/version.json': {databaseVersion: 'flight-test'},
  '/tar1090/db-flight-test/A.js': shard,
  '/tar1090/db-flight-test/icao_aircraft_types2.js': {}};
const context = {
  window: {}, AbortController, TextDecoder, TextEncoder, Response, Uint8Array,
  setTimeout, clearTimeout, requestAnimationFrame: f => setTimeout(f, 0), cancelAnimationFrame: clearTimeout,
  fetch: async url => new Response(JSON.stringify(files[url] || {}), {status: files[url] ? 200 : 404})
};
for (const file of ['plane-icons.js', 'aircraft-metadata.js'])
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../source/playback/web/', file), 'utf8'), context);
const meta = context.window.StationAircraftMetadata, icons = context.window.StationPlaneIcons;
const wait = () => new Promise(resolve => setTimeout(resolve, 10));
async function main() {
  meta.open(() => {});
  for (let round = 0; round < 5; round++) {
    ids.forEach(id => meta.lookup(id, stamp));
    await wait();
  }
  // Original compact archive: model comes from local tar1090.
  for (const [i, id] of ids.entries()) assert.equal(meta.lookup(id, stamp)?.t, models[i]);
  // New archive with only broadcast categories can still show exact families.
  meta.archived(new Map([[stamp, Object.fromEntries(ids.map((id, i) => [id, {category: categories[i]}]))]]));
  const shapes = ids.map((id, i) => {
    const result = meta.lookup(id, stamp);
    assert.equal(result.t, models[i], categories[i] + ' should permit ' + models[i]);
    return icons.resolve(result).shape;
  });
  assert.equal(new Set(shapes).size, models.length);
  // More recent registry entry (B77W) disagrees with this day's recorded B789.
  // The next simulator tick omits the model. Keep its recorded identification.
  const typed = stamp + 10000, partial = typed + 10000, conflict = partial + 10000;
  const anon = '~a01000';
  meta.archived(new Map([[typed, {[ids[0]]: {category:'A5', t:'B789'}, [anon]: {t:'H47'}}],
    [partial, {[ids[0]]: {category:'A5'}}]]));
  assert.equal(meta.lookup(ids[0], partial).t, 'B789');
  assert.equal(meta.lookup(anon, partial), null);
  meta.archived(new Map([[conflict, {[ids[0]]: {category:'A7'}}]]));
  assert.equal(meta.lookup(ids[0], conflict).t, '');
  assert.equal(meta.lookup(ids[0], partial).t, 'B789');
  meta.close();
  console.log('PASS nine distinct known shapes, archived vs current model precedence, conflicting class and temporary address.');
}
main().catch(err => { console.error(err); process.exitCode = 1; });
