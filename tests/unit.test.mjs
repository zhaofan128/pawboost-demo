import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const html = fs.readFileSync(path.join(root, 'index.html'), 'utf8');
const model = JSON.parse(fs.readFileSync(path.join(root, 'model.json'), 'utf8'));
const regression = JSON.parse(fs.readFileSync(path.join(root, 'tests/fixtures/model-regression.json'), 'utf8'));

function extractFunction(name) {
  const endMarkers = { validateModel:'\nfunction setModel', predictNeed:'\n$("needForm")',
    sanitizePets:'\nfunction loadPets', scorePet:'\nfunction needClass' };
  if (endMarkers[name]) {
    const a = html.indexOf(`function ${name}(`), b = html.indexOf(endMarkers[name], a);
    assert.ok(a >= 0 && b > a, `missing ${name}`); return html.slice(a, b);
  }
  let start = html.indexOf(`function ${name}(`);
  assert.notEqual(start, -1, `missing ${name}`);
  if (html.slice(start-6,start)==='async ') start -= 6;
  let i = html.indexOf('{', start), depth = 0, quote = null, esc = false;
  for (; i < html.length; i++) {
    const c = html[i];
    if (quote) {
      if (esc) esc = false;
      else if (c === '\\') esc = true;
      else if (c === quote) quote = null;
      continue;
    }
    if (c === '"' || c === "'" || c === '`') quote = c;
    else if (c === '{') depth++;
    else if (c === '}' && --depth === 0) return html.slice(start, i + 1);
  }
  throw new Error(`unterminated ${name}`);
}

const prelude = `
const clamp=(v,lo,hi)=>Math.max(lo,Math.min(hi,v));
const isFiniteNum=v=>typeof v==='number'&&Number.isFinite(v);
const TRAITS=['cuddly','calm','playful','gentle','independent','energetic'];
const NEED_WEIGHT={High:1,Elevated:.75,Moderate:.5,Lower:.25};
const PET_STATUSES=['available','featured','paused','adopted'];
let LANG='en'; const isZh=()=>LANG==='zh';
`;
const escLine = html.match(/const esc = .*;/)[0];
const names = ['needLevelFromProb','sniffImage','validateModel','predictNeed','cosine','scorePet','cleanText','sanitizePet','sanitizePets'];
const api = new Function(`${prelude}\n${escLine}\n${names.map(extractFunction).join('\n')}\nreturn {esc,${names.join(',')},setLang:v=>LANG=v};`)();

let passed = 0;
async function test(name, fn) {
  await fn(); passed++; console.log(`PASS ${name}`);
}

await test('esc neutralises HTML/attribute payloads', () => {
  assert.equal(api.esc('<img src=x onerror="a">\''), '&lt;img src=x onerror=&quot;a&quot;&gt;&#39;');
});
await test('need levels at thresholds', () => {
  assert.deepEqual([.75,.5,.3,.29].map(api.needLevelFromProb), ['High','Elevated','Moderate','Lower']);
});
await test('sniffImage uses magic bytes, not names', async () => {
  const file = bytes => ({ size: bytes.length, slice: () => ({ arrayBuffer: async () => new Uint8Array(bytes).buffer }) });
  assert.equal(await api.sniffImage(file([0xff,0xd8,0xff,0])), 'jpeg');
  assert.equal(await api.sniffImage(file([0x89,0x50,0x4e,0x47])), 'png');
  assert.equal(await api.sniffImage(file([...'RIFFxxxxWEBP'].map(c=>c.charCodeAt(0)))), 'webp');
  assert.equal(await api.sniffImage(file([...'<svg onload='].map(c=>c.charCodeAt(0)))), null);
  assert.equal(await api.sniffImage(file([])), null);
});
await test('shipped model passes strict schema', () => {
  assert.deepEqual(api.validateModel(model), { ok: true, errors: [] });
});
await test('schema rejects dimension, non-finite, TF-IDF and scaler damage', () => {
  const clone = () => JSON.parse(JSON.stringify(model));
  let m = clone(); m.coef.pop(); assert.equal(api.validateModel(m).ok, false);
  m = clone(); m.coef[0] = Infinity; assert.equal(api.validateModel(m).ok, false);
  m = clone(); m.text_model.idf.pop(); assert.equal(api.validateModel(m).ok, false);
  m = clone(); delete m.numeric[m.features.find(f=>!f.includes('='))]; assert.equal(api.validateModel(m).ok, false);
  m = clone(); m.calibration.a = -1; assert.equal(api.validateModel(m).ok, false);
  m = clone(); m.features[0] = 'Type=999'; assert.equal(api.validateModel(m).ok, false);
});
await test('model regression probabilities unchanged (tol 1e-12)', () => {
  for (const c of regression) {
    const r = api.predictNeed(model, c.raw, c.desc);
    assert.ok(Math.abs(r.prob - c.prob) <= 1e-12, `${r.prob} vs ${c.prob}`);
    assert.ok(Math.abs(r.rawProb - c.rawProb) <= 1e-12);
    assert.ok(Math.abs(r.z - c.z) <= 1e-12);
  }
});
await test('TF-IDF prototype words do not poison inference', () => {
  const c = regression[0];
  const r = api.predictNeed(model, c.raw, 'gentle constructor toString hasOwnProperty');
  assert.ok(Number.isFinite(r.prob) && r.prob >= 0 && r.prob <= 1);
});
await test('match handles zero budget, no preference and no traits', () => {
  const pet = { traits: [], species: 'cat', goal: 300, need: 'High', needProb: null };
  const zero = api.scorePet(pet, { trait: 'any', species: 'any', budget: 0 });
  assert.equal(zero.budgetFit, 0); assert.ok(Number.isFinite(zero.total));
  const free = api.scorePet({...pet, goal:0}, { trait: 'cuddly', species: 'dog', budget: 0 });
  assert.equal(free.budgetFit, 1); assert.equal(free.traitCos, 0); assert.equal(free.speciesFit, 0);
});
await test('sanitizePet whitelists fields and rejects invalid records', () => {
  const pet = api.sanitizePet({ id:'x"><svg', name:' <b>Mimi</b> ', species:'cat', ageMonths:14,
    traits:['calm','evil','calm'], need:'High', needProb:2, goal:350, use:'vet', status:'available',
    source:'demo', blurb:'ok', injected:'<script>' }, 'local');
  assert.match(pet.id, /^[A-Za-z0-9_-]+$/);
  assert.deepEqual(pet.traits, ['calm']);
  assert.equal(pet.needProb, null);
  assert.equal('injected' in pet, false);
  assert.equal(api.sanitizePet({name:'x',species:'fish',ageMonths:1,goal:1}), null);
  assert.equal(api.sanitizePets('nope'), null);
});
await test('Chinese match reasons are generated', () => {
  api.setLang('zh');
  const r = api.scorePet({traits:['calm'],species:'cat',goal:100,need:'High',needProb:.8},
    {trait:'calm',species:'cat',budget:300});
  assert.match(r.reasons.join(' '), /性格|物种|预算/);
  api.setLang('en');
});
console.log(`\n${passed} unit tests passed`);
