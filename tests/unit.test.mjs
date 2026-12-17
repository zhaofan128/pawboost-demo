import assert from 'node:assert/strict';
import fs from 'node:fs';
import crypto from 'node:crypto';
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
const names = ['needLevelFromProb','sniffImage','validateModel','predictNeed','cosine','scorePet','cleanText','sanitizePet','sanitizePets','saveNeedToPets','petOptionLabel','parsePetStore'];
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

await test('same-name pets coexist; Need saves only to the chosen ID', () => {
  const pets = [];
  const r = { prob: .8, level: 'High', name: 'Mimi', species: 'cat', ageMonths: 14 };
  const a = api.saveNeedToPets(pets, r, '__new__', null);
  const b = api.saveNeedToPets(pets, { ...r, prob: .4, level: 'Moderate' }, '__new__', { appeal: 88 });
  assert.equal(pets.length, 2); assert.notEqual(a.id, b.id);
  assert.equal(a.needProb, .8); assert.equal(b.needProb, .4); assert.equal(b.photo.appeal, 88);
  assert.match(api.petOptionLabel(a), /Mimi · cat · #.+ · available/);
  const again = api.saveNeedToPets(pets, { ...r, prob: .9 }, a.id, null);
  assert.equal(pets.length, 2); assert.equal(again.id, a.id); assert.equal(a.needProb, .9);
  assert.equal(b.needProb, .4, 'other same-name pet untouched');
  assert.equal(api.saveNeedToPets(pets, r, 'missing-id', null), null);
  assert.equal(pets.length, 2, 'missing ID never falls back to name matching');
});
await test('import dedupe by ID, overlong text truncated, HTML kept inert as text', () => {
  const list = api.sanitizePets([
    { id: 'dup', name: 'One', species: 'cat', ageMonths: 1, goal: 1 },
    { id: 'dup', name: 'Two', species: 'cat', ageMonths: 1, goal: 1 },
    { id: 'long', name: 'x'.repeat(500), species: 'dog', ageMonths: 1, goal: 1, blurb: 'y'.repeat(5000) },
    { id: 'evil', name: '<img src=x onerror="window.__xss=1">', species: 'cat', ageMonths: 1, goal: 1 },
  ], 'imported');
  assert.equal(list.length, 3);
  assert.equal(list.find(p => p.id === 'long').name.length, 60);
  assert.equal(list.find(p => p.id === 'long').blurb.length, 240);
  assert.ok(api.esc(list.find(p => p.id === 'evil').name).includes('&lt;img'));
});
await test('model validation rejects missing params and bad Platt calibration', () => {
  const clone = () => JSON.parse(JSON.stringify(model));
  let m = clone(); delete m.calibration; assert.equal(api.validateModel(m).ok, false);
  m = clone(); m.calibration.a = NaN; assert.equal(api.validateModel(m).ok, false);
  m = clone(); delete m.calibration.b; assert.equal(api.validateModel(m).ok, false);
  m = clone(); m.calibration.a = 1e9; assert.equal(api.validateModel(m).ok, false, 'extreme Platt a');
  m = clone(); m.calibration.b = -1e9; assert.equal(api.validateModel(m).ok, false, 'extreme Platt b');
  m = clone(); m.calibration.a = 0; assert.equal(api.validateModel(m).ok, false);
  m = clone(); delete m.intercept; assert.equal(api.validateModel(m).ok, false);
  m = clone(); delete m.text_model; assert.equal(api.validateModel(m).ok, false);
  m = clone(); delete m.features; assert.equal(api.validateModel(m).ok, false);
});
await test('CSP hashes match inline script/style; no unsafe-inline; SRI pinned', () => {
  const csp = html.match(/Content-Security-Policy" content="([^"]+)"/)[1];
  for (const tag of ['script', 'style']) {
    const body = html.match(new RegExp(`<${tag}>([\\s\\S]*?)</${tag}>`))[1];
    const digest = 'sha256-' + crypto.createHash('sha256').update(body).digest('base64');
    assert.ok(csp.includes(`'${digest}'`), `${tag} hash in CSP`);
  }
  assert.ok(!/script-src[^;]*unsafe-inline/.test(csp));
  assert.ok(!/style-src 'self'[^;]*unsafe-inline/.test(csp.replace('style-src-attr','')));
  assert.ok(csp.includes("object-src 'none'") && csp.includes("base-uri 'self'"));
  assert.ok(csp.includes('https://cdn.jsdelivr.net') && csp.includes('https://tfhub.dev'));
  assert.match(html, /tfjs@4\.22\.0", "sha384-/);
  assert.match(html, /mobilenet@2\.1\.1", "sha384-/);
});
await test('funding copy is planned/demo only, nothing collected', () => {
  for (const banned of ['pool funds this list', 'revenue goes to', 'revenue is pooled',
                        'directly to the shelter</b>', 'owners fund a makeover',
                        '资金池自上而下资助', '收益汇入资金池', '直达收容所'])
    assert.ok(!html.includes(banned), `banned phrase: ${banned}`);
  assert.ok(html.includes('Nothing is collected yet'));
  assert.ok(html.includes('no real pool or settlement yet'));
  assert.ok(html.includes('目前没有真实资金池或结算'));
});
await test('image fixtures are real JPEG/PNG by magic bytes', async () => {
  const file = name => { const buf = fs.readFileSync(path.join(root, 'tests/fixtures', name));
    return { size: buf.length, slice: () => ({ arrayBuffer: async () => buf.buffer.slice(buf.byteOffset, buf.byteOffset + 16) }) }; };
  assert.equal(await api.sniffImage(file('cat-synthetic.jpg')), 'jpeg');
  assert.equal(await api.sniffImage(file('dark.png')), 'png');
  assert.equal(await api.sniffImage(file('bright.png')), 'png');
});

await test('round3 model consistency: fixed inputs match audit-round2 outputs (tol 1e-12)', () => {
  const cases = JSON.parse(fs.readFileSync(path.join(root, 'tests/fixtures/model-consistency.json'), 'utf8'));
  assert.equal(cases.length, 13);
  for (const c of cases) {
    const r = api.predictNeed(model, c.raw, c.desc);
    assert.ok(Math.abs(r.prob - c.prob) <= 1e-12, `${c.name} prob ${r.prob} vs ${c.prob}`);
    assert.ok(Math.abs(r.rawProb - c.rawProb) <= 1e-12, `${c.name} rawProb`);
    assert.ok(Math.abs(r.z - c.z) <= 1e-12, `${c.name} z`);
    assert.equal(api.needLevelFromProb(r.prob), c.level, `${c.name} level`);
  }
});
await test('round3 pet store: migration, corruption and future version handling', () => {
  const pet = { id: 'a1', name: 'Mimi', species: 'cat', ageMonths: 14, goal: 100 };
  assert.equal(api.parsePetStore(JSON.stringify({ version: 1, pets: [pet] })).pets.length, 1);
  const bare = api.parsePetStore(JSON.stringify([pet]));
  assert.equal(bare.pets.length, 1); assert.equal(bare.migrated, true);
  const noVer = api.parsePetStore(JSON.stringify({ pets: [pet] }));
  assert.equal(noVer.pets.length, 1); assert.equal(noVer.migrated, true);
  assert.equal(api.parsePetStore('{broken json').error, 'corrupt-json');
  assert.equal(api.parsePetStore(JSON.stringify({ version: 99, pets: [pet] })).error, 'unknown-version');
  assert.equal(api.parsePetStore(JSON.stringify({ version: 1, pets: 'nope' })).error, 'invalid-records');
  assert.equal(api.parsePetStore(null).error, 'empty');
  assert.equal(api.parsePetStore(JSON.stringify({ version: 1, pets: [] })).pets.length, 0);
});
await test('round3 import: prototype pollution and dangerous IDs are inert', () => {
  const payload = JSON.parse('{"pets":[{"id":"__proto__","name":"Evil","species":"cat","ageMonths":1,"goal":1,"__proto__":{"polluted":1}},{"id":"constructor","name":"E2","species":"dog","ageMonths":2,"goal":2}]}');
  const list = api.sanitizePets(payload.pets, 'imported');
  assert.equal({}.polluted, undefined);
  assert.equal(Object.prototype.polluted, undefined);
  for (const pet of list) assert.ok(!['__proto__', 'constructor', 'prototype'].includes(pet.id), pet.id);
  const merged = Object.assign({}, ...list);
  assert.equal({}.polluted, undefined);
});
await test('round3 sanitize: boolean numerics rejected, lone surrogate trimmed', () => {
  assert.equal(api.sanitizePet({ name: 'x', species: 'cat', ageMonths: true, goal: 1 }), null);
  assert.equal(api.sanitizePet({ name: 'x', species: 'cat', ageMonths: 1, goal: false }), null);
  assert.ok(api.sanitizePet({ name: 'x', species: 'cat', ageMonths: '14', goal: '100' }));
  const pet = api.sanitizePet({ name: 'a'.repeat(59) + '\uD83D\uDC31', species: 'cat', ageMonths: 1, goal: 1 });
  assert.ok(!/[\uD800-\uDBFF]$/.test(pet.name), 'no lone high surrogate at truncation boundary');
});
await test('round3 CSP: CDN narrowed to pinned package scopes, no unused data/media', () => {
  const csp = html.match(/Content-Security-Policy" content="([^"]+)"/)[1];
  assert.ok(csp.includes('https://cdn.jsdelivr.net/npm/@tensorflow/'));
  assert.ok(csp.includes('https://cdn.jsdelivr.net/npm/@tensorflow-models/'));
  assert.ok(!/script-src[^;]*jsdelivr\.net;/.test(csp), 'no whole-domain jsdelivr script-src');
  assert.ok(!csp.includes("font-src 'self' data:"));
  assert.ok(csp.includes("frame-src 'none'") && csp.includes("manifest-src 'none'"));
});

console.log(`\n${passed} unit tests passed`);
