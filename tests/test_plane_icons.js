'use strict';
const path=require('node:path');
const assert=require('node:assert/strict');
global.window={};
let builds=0;
global.Path2D=class Path {
  constructor(s) { this.outline=s; builds++; }
};
require(path.join(__dirname,'../source/playback/web/plane-icons.js'));
const {resolve,draw,compatible}=window.StationPlaneIcons;
const type=t=>resolve({t}), cat=category=>resolve({category});
for(const [code,expected] of [
  ['C172','single'],['PA34','twinProp'],['C130','fourProp'],['B738','b737'],
  ['B748','b747'],['R44','rotor'],['GLID','glider'],['F16','fighter'],['C25B','business']
]) assert.equal(type(code).shape,expected,code);
for(const [code,target] of [
  ['A1','light'],['A2','small'],['A3','narrow'],['A4','longNarrow'],['A5','heavy'],
  ['A6','fighter'],['A7','helicopter'],['B1','glider'],['B2','balloon'],['B3','canopy'],
  ['B4','ultralight'],['B6','uav'],['C1','vehicle'],['C3','obstacle'],['A0','unknown']
]) assert.equal(cat(code).kind,target);
const families = ['B38M', 'B748', 'B752', 'B763', 'B77W', 'B789', 'A20N', 'A333', 'A346', 'A359', 'A388'];
assert.equal(new Set(families.map(code=>type(code).shape)).size, families.length);
assert.equal(type('B77L').shape,type('B777').shape);
assert.equal(type('A321').shape,type('A318').shape);
assert.equal(type('B39M').shape,type('B733').shape);
assert.equal(type('CH47').shape,'tandemRotor');
assert.equal(type('H47').shape,type('H46').shape);
assert.notEqual(type('CH47').shape,cat('A7').shape);
assert(compatible('A7','H47'));assert(!compatible('A3','H47'));
for(const t of families) {
  const category=type(t).kind==='narrow'?'A3':type(t).kind==='longNarrow'?'A4':'A5';
  assert(compatible(category,t),t);
  assert(!compatible('A7',t),t);
}
assert.equal(type('C172').shape,resolve({t:'C172',category:'A5'}).shape);
assert.equal(type('MQ9').shape,cat('B6').shape);
assert.equal(resolve({t:'UNK'}),resolve(null));
assert.equal(resolve({category:'A0'}),resolve(null));
assert.equal(resolve({category:'B5'}),resolve(null));
assert.equal(resolve({category:'A2'}).shape,'straightWing');
assert.equal(resolve({descType:'H2T',category:'A7'}).shape,'rotor');
assert.equal(resolve({category:'A5'}).label,'Heavy airplane');
assert.equal(resolve({}).span,resolve({}).length);
assert(resolve({}).radius<type('C172').radius);
const span=t=>type(t).span;
assert(span('C172')<span('B738') && span('B738')<span('B77W') && span('B77W')<span('A388'));
assert(type('B773').length>type('B772').length && type('B773').span===type('B772').span);
assert.equal(type(' b738 '),type('B738')); assert.equal(type('NOTATYPE'),resolve(null));
assert.equal(resolve({type:'adsb_icao',t:'',category:'A7'}),cat('A7'));
assert.equal(resolve({descType:'L2J'}).kind,'jetUnknown');assert.equal(resolve({descType:'L4T'}).kind,'transportProp');
assert(compatible('a3',' B738 '));assert(!compatible('A7','B738'));assert(!compatible('A5','C172'));
assert(compatible('A7','R44'));assert(compatible('B1','GLID'));assert(compatible('A0','R44'));
const calls=[];const ctx={save(){calls.push('save')},rotate(v){calls.push(v)},scale(w,h){calls.push([w,h])},
  stroke(p){assert(p.outline.length>10);calls.push('stroke')},fill(){calls.push('fill')},restore(){calls.push('restore')}};
const glyph=type('B738');
draw(ctx,glyph,90,'white','black');assert.equal(calls[1],Math.PI/2);assert.deepEqual(calls.slice(-3),['stroke','fill','restore']);
draw(ctx,glyph,180,'white','black');assert.equal(builds,1);
assert(type('A388').radius*2>type('A388').length);
const silhouettes=new Set();
for (const code of families) {
  let path;
  const probe={...ctx,stroke(p){path=p.outline}};
  draw(probe,type(code),null,'a','b');
  assert(!/NaN|undefined/.test(path));
  assert(!silhouettes.has(path),code);
  silhouettes.add(path);
}
let unknownOutline;draw({...ctx,stroke(p){unknownOutline=p.outline}},resolve(null),90,'a','b');
assert.equal(unknownOutline,'M0 -9 A9 9 0 1 1 0 9 A9 9 0 1 1 0 -9Z');
console.log('Passed family silhouettes, class fallbacks, dimensions, helicopter/drone types, unknown dot, path caching and category conflicts.');
