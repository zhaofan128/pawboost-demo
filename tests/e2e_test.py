#!/usr/bin/env python3
"""PawBoost E2E (headless Chromium). Serves this repo locally; never touches production.

Self-contained: fixtures live in tests/fixtures/. Optional env:
  PAWBOOST_CHROMIUM=/path/to/chrome-headless-shell   (else Playwright's Chromium)
  PAWBOOST_BROWSER=firefox                           (default chromium; engine
    substitution is reported in the run log, never silently claimed)
  PAWBOOST_SCREENSHOT_DIR=/path                      (mobile/desktop screenshots)
  PAWBOOST_SKIP_CDN=1                                (skip live-CDN checks offline)
  PAWBOOST_CDN_FIXTURE_DIR=/path                     (serve real CDN bytes from a
    local cache dir: tfjs.js, mobilenet.js, tfhub-model.json, group1-shard*.bin;
    for sandboxes whose browser cannot egress — SRI/CSP/classify still real)
CSP is enforced (no bypass_csp anywhere): violation-injection checks below
prove the meta CSP actually blocks scripts, they do not just read the meta tag.
"""
import functools, http.server, json, os, sys, tempfile, threading, time
from urllib.parse import urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, 'tests', 'fixtures')
CAT = os.path.join(FIX, 'cat-synthetic.jpg')   # synthetic cat-like JPEG (see fixtures/README.md)
DARK = os.path.join(FIX, 'dark.png')
BRIGHT = os.path.join(FIX, 'bright.png')
from playwright.sync_api import sync_playwright

RESULTS = []  # (name, ok, detail, skipped)
def rec(name, ok, detail='', skipped=False):
    RESULTS.append((name, bool(ok), str(detail)[:300], skipped))
    print(('SKIP' if skipped else 'PASS' if ok else 'FAIL'), name, '|', str(detail)[:180], flush=True)

class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=ROOT))
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f'http://127.0.0.1:{srv.server_address[1]}/'
SHOT_DIR = os.environ.get('PAWBOOST_SCREENSHOT_DIR') or tempfile.mkdtemp(prefix='pawboost-shots-')
os.makedirs(SHOT_DIR, exist_ok=True)


CDN_FIXTURE = os.environ.get('PAWBOOST_CDN_FIXTURE_DIR')
def route_cdn(page):
    """Optionally fulfil CDN/tfhub requests from a local cache of the real bytes."""
    if not CDN_FIXTURE:
        return
    def handler(route):
        url = route.request.url
        name = ('tfjs.js' if 'tfjs@' in url else 'mobilenet.js' if 'mobilenet@' in url
                else 'tfhub-model.json' if url.split('?')[0].endswith('model.json')
                else url.split('?')[0].rsplit('/', 1)[-1])
        path = os.path.join(CDN_FIXTURE, name)
        if os.path.exists(path):
            ctype = ('application/javascript' if name.endswith('.js')
                     else 'application/json' if name.endswith('.json')
                     else 'application/octet-stream')
            route.fulfill(body=open(path, 'rb').read(), content_type=ctype,
                          headers={'Access-Control-Allow-Origin': '*'})
        else:
            route.continue_()
    page.route('**cdn.jsdelivr.net/**', handler)
    page.route('**tfhub.dev/**', handler)
    page.route('**storage.googleapis.com/**', handler)

def pets_in_storage(page):
    return page.evaluate("""() => { try { return JSON.parse(localStorage.getItem('pawboost-pets-v1')).pets; }
                                    catch (e) { return null; } }""")

with tempfile.TemporaryDirectory() as td:
    bad_model = os.path.join(td, 'bad.json'); open(bad_model, 'w').write('{"version":2}')
    # Platt-extreme model: shipped model with calibration.a blown up (generated, not committed).
    model = json.load(open(os.path.join(ROOT, 'model.json')))
    model['calibration'] = {'method': 'platt', 'a': 1e9, 'b': 0}
    platt_model = os.path.join(td, 'platt.json'); json.dump(model, open(platt_model, 'w'))
    import_file = os.path.join(td, 'pets.json')
    json.dump({'pets': [{'id': 'imp-1', 'name': 'Imported Boi', 'species': 'dog', 'ageMonths': 20,
                         'traits': ['calm'], 'need': 'High', 'needProb': 0.9, 'goal': 100,
                         'use': 'food', 'status': 'available', 'source': 'demo', 'blurb': 'local import'}]},
              open(import_file, 'w'))
    edge_import = os.path.join(td, 'edge.json')
    json.dump({'pets': [
        {'id': 'dup-1', 'name': 'Dup One', 'species': 'cat', 'ageMonths': 5, 'goal': 10},
        {'id': 'dup-1', 'name': 'Dup Two', 'species': 'cat', 'ageMonths': 5, 'goal': 10},
        {'id': 'long-1', 'name': 'L' * 500, 'species': 'dog', 'ageMonths': 5, 'goal': 10, 'blurb': 'B' * 5000},
        {'id': 'evil-1', 'name': '<img src=x onerror="window.__xss2=1">', 'species': 'cat',
         'ageMonths': 5, 'goal': 10, 'blurb': '<script>window.__xss2=2</script>'},
    ]}, open(edge_import, 'w'))

    with sync_playwright() as p:
        launch = {'args': ['--no-sandbox']}
        proxy = os.environ.get('HTTPS_PROXY') or os.environ.get('https_proxy')
        if proxy:  # respect corporate/sandbox proxies for the live-CDN checks
            u = urlparse(proxy)
            launch['proxy'] = {'server': f'{u.scheme}://{u.hostname}:{u.port}',
                               'username': u.username or '', 'password': u.password or '',
                               'bypass': '127.0.0.1,localhost'}
        exe = os.environ.get('PAWBOOST_CHROMIUM')
        if exe and os.path.exists(exe):
            launch['executable_path'] = exe
        engine = os.environ.get('PAWBOOST_BROWSER', 'chromium')
        print('E2E engine:', engine, flush=True)
        if engine != 'chromium':
            launch.pop('proxy', None)
        browser = getattr(p, engine).launch(**launch)
        ctx_kwargs = {'viewport': {'width': 390, 'height': 844}}
        if engine == 'chromium':
            ctx_kwargs.update(has_touch=True, is_mobile=True,
                              permissions=['clipboard-read', 'clipboard-write'])
        ctx = browser.new_context(**ctx_kwargs)
        page = ctx.new_page(); page.set_default_timeout(20000)
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.on('console', lambda m: errors.append(m.text) if m.type == 'error'
                and 'Failed to load resource' not in m.text
                and 'Content Security Policy' not in m.text
                and 'Content-Security-Policy' not in m.text
                and 'Refused to' not in m.text
                and 'Cross-Origin Request Blocked' not in m.text
                and 'integrity attribute' not in m.text else None)
        # Classifier CDN is optional in the main flow: abort it to verify offline fallback.
        page.route('**cdn.jsdelivr.net/**', lambda r: r.abort())
        page.goto(URL, wait_until='networkidle')
        rec('load + CSP meta', page.locator('meta[http-equiv="Content-Security-Policy"]').count() == 1)
        rec('no horizontal overflow (mobile 390x844)',
            page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'))
        rec('demo pets labelled', 'DEMO SAMPLE' in page.inner_text('#petGrid'))
        rec('funding copy is planned/demo, nothing collected',
            'Nothing is collected yet' in page.inner_text('#page-home')
            and 'pool funds' not in page.inner_text('body'))

        # --- CSP enforced for real (no bypass_csp): injected scripts must not run ---
        page.evaluate("""() => { window.__csp = [];
          addEventListener('securitypolicyviolation', e =>
            window.__csp.push(e.violatedDirective + ' ' + e.blockedURI)); }""")
        page.evaluate("""() => { const s = document.createElement('script');
          s.src = 'https://evil.example/x.js'; document.head.appendChild(s); }""")
        page.evaluate("""() => { const s = document.createElement('script');
          s.textContent = 'window.__evilInline = 1'; document.head.appendChild(s); }""")
        page.wait_for_timeout(800)
        csp = page.evaluate('window.__csp')
        rec('CSP blocks injected external script', any('evil.example' in v for v in csp), csp)
        rec('CSP blocks injected inline script',
            page.evaluate('window.__evilInline || 0') == 0 and any('script-src' in v for v in csp), csp)

        # --- Photo: valid, rapid re-upload (last wins), cancel mid-analysis ---
        page.evaluate("showPage('makeover')")
        page.set_input_files('#photoInput', CAT)
        page.wait_for_function("document.getElementById('appealScore').textContent !== '–'")
        rec('photo upload + appeal score (fixture JPEG)', page.inner_text('#appealScore').strip().isdigit(),
            page.inner_text('#appealScore'))
        page.set_input_files('#photoInput', DARK)
        page.set_input_files('#photoInput', CAT)  # immediately supersede
        page.wait_for_function("document.getElementById('dropName').textContent.includes('cat-synthetic')")
        page.wait_for_timeout(900)
        rec('rapid re-upload: result belongs to last image',
            'cat-synthetic' in page.inner_text('#dropName')
            and page.inner_text('#appealScore').strip().isdigit(), page.inner_text('#dropName'))
        page.set_input_files('#photoInput', BRIGHT)
        page.wait_for_function("!document.getElementById('photoCancelBtn').classList.contains('hidden')")
        page.evaluate("document.getElementById('photoCancelBtn').click()")  # cancel while analysing
        page.wait_for_timeout(900)
        rec('cancel during upload/analysis clears and stays cleared',
            page.inner_text('#appealScore').strip() == '–')
        page.set_input_files('#photoInput', CAT)
        page.wait_for_function("document.getElementById('appealScore').textContent !== '–'")
        page.click('#classifyBtn'); page.wait_for_timeout(2500)
        rec('MobileNet CDN failure fallback', 'unavailable' in page.inner_text('#cdnNotice'),
            page.inner_text('#cdnNotice'))
        page.set_input_files('#photoInput', {'name': 'evil.jpg', 'mimeType': 'image/jpeg',
                                             'buffer': b'<svg onload=alert(1)>'})
        page.wait_for_timeout(500)
        rec('fake image magic rejected + old result cleared',
            'not a real' in page.inner_text('#statList') and page.inner_text('#appealScore').strip() == '–')
        page.set_input_files('#photoInput', {'name': 'broken.jpg', 'mimeType': 'image/jpeg',
                                             'buffer': b'\xff\xd8\xff' + b'x' * 100})
        page.wait_for_timeout(700)
        rec('damaged image rejected', 'damaged' in page.inner_text('#statList'))
        page.set_input_files('#photoInput', {'name': 'empty.jpg', 'mimeType': 'image/jpeg', 'buffer': b''})
        page.wait_for_timeout(400)
        rec('empty file rejected', 'empty' in page.inner_text('#statList'))
        page.set_input_files('#photoInput', {'name': 'big.jpg', 'mimeType': 'image/jpeg',
                                             'buffer': b'\xff\xd8\xff' + b'x' * (12 * 1024 * 1024)})
        page.wait_for_timeout(700)
        rec('oversize photo rejected', '12 MB' in page.inner_text('#statList'))

        # --- Need: save to chosen record; same-name pets coexist ---
        page.evaluate("showPage('need')")
        page.wait_for_function("document.getElementById('needBtn').disabled === false")
        page.click('#needForm details summary'); page.fill('#fName', 'Audit Cat')
        page.fill('#fDesc', 'gentle constructor cat')
        page.click('#needBtn'); page.wait_for_timeout(700)
        rec('need score with prototype word', 'Long-wait risk probability' in page.inner_text('#needResult'),
            page.inner_text('#needResult')[:120])
        opts = page.evaluate("[...document.getElementById('saveNeedTarget').options].map(o => o.textContent)")
        rec('save target lists name/species/ID/status + new-pet option',
            opts[0].startswith('＋ New') and any('Mimi · cat · #o-mimi · available' in o for o in opts), opts[:3])
        page.fill('#fAge', '6.5'); page.click('#needBtn'); page.wait_for_timeout(300)
        rec('non-integer age rejected', 'whole number' in page.inner_text('#needForm'))
        page.fill('#fAge', '14'); page.click('#needBtn'); page.wait_for_timeout(700)
        page.select_option('#saveNeedTarget', '__new__')
        page.click('#saveNeedPet'); page.wait_for_timeout(600)
        rec('need result saved (new pet) to Match', 'Audit Cat' in page.inner_text('#petGrid'))
        rec('need result synced to Shelter', 'Audit Cat' in page.inner_text('#shelterRows'))
        # second same-name pet via explicit "new"
        page.evaluate("showPage('need')"); page.click('#needBtn'); page.wait_for_timeout(700)
        page.select_option('#saveNeedTarget', '__new__')
        page.click('#saveNeedPet'); page.wait_for_timeout(600)
        stored = pets_in_storage(page) or []
        audits = [x for x in stored if x['name'] == 'Audit Cat']
        rec('same-name pets coexist with distinct IDs',
            len(audits) == 2 and audits[0]['id'] != audits[1]['id'],
            [a['id'] for a in audits])
        rec('both same-name pets in Match + Shelter',
            page.evaluate("document.querySelectorAll('#petGrid .pet-card').length") >= 8
            and page.evaluate("[...document.querySelectorAll('#shelterRows tr')]"
                              ".filter(r => r.textContent.includes('Audit Cat')).length") == 2)
        # save again to the FIRST Audit Cat by ID: count stays 2, only that record updates
        first_id, second_id = audits[0]['id'], audits[1]['id']
        page.evaluate("showPage('need')"); page.fill('#fAge', '20')
        page.click('#needBtn'); page.wait_for_timeout(700)
        page.select_option('#saveNeedTarget', first_id)
        page.click('#saveNeedPet'); page.wait_for_timeout(600)
        stored = pets_in_storage(page) or []
        by_id = {x['id']: x for x in stored}
        rec('re-save by ID updates only the chosen same-name pet',
            len([x for x in stored if x['name'] == 'Audit Cat']) == 2
            and by_id[first_id]['ageMonths'] == 20 and by_id[second_id]['ageMonths'] == 14)
        # photo result attaches to the selected pet ID and is retained in storage
        first_photo_before = (pets_in_storage(page) or [])
        first_photo_before = {x['id']: x.get('photo') for x in first_photo_before}[first_id]
        page.evaluate("showPage('makeover')")
        page.select_option('#photoPetTarget', second_id)
        page.set_input_files('#photoInput', CAT)
        page.wait_for_function("document.getElementById('appealScore').textContent !== '–'")
        page.wait_for_timeout(600)
        stored = pets_in_storage(page) or []
        by_id = {x['id']: x for x in stored}
        rec('photo score attached to selected pet ID + retained',
            bool(by_id[second_id].get('photo')) and by_id[second_id]['photo']['appeal'] >= 0
            and by_id[first_id].get('photo') == first_photo_before, by_id[second_id].get('photo'))
        # rapid double-tap on save creates exactly one pet
        page.evaluate("showPage('need')"); page.fill('#fName', 'Tap Cat')
        page.click('#needBtn'); page.wait_for_timeout(700)
        page.select_option('#saveNeedTarget', '__new__')
        page.evaluate("const b=document.getElementById('saveNeedPet'); b.click(); b.click(); b.click();")
        page.wait_for_timeout(600)
        stored = pets_in_storage(page) or []
        rec('rapid save taps create exactly one pet',
            len([x for x in stored if x['name'] == 'Tap Cat']) == 1)

        # --- Local data: XSS-safe add, status sync, import edges, reset ---
        page.fill('#newPetName', '<img src=x onerror="window.__xss=1">')
        page.click('#addPetBtn'); page.wait_for_timeout(500)
        rec('pet name XSS inert', page.evaluate('window.__xss || 0') == 0
            and '<img' in page.inner_text('#petGrid'))
        page.evaluate("""() => { const s=[...document.querySelectorAll('[data-status]')]
          .find(x=>x.closest('tr').textContent.includes('Tap Cat'));
          s.value='adopted'; s.dispatchEvent(new Event('change',{bubbles:true})); }""")
        page.wait_for_timeout(500)
        rec('adopted excluded from Match, kept in Shelter',
            'Tap Cat' not in page.inner_text('#petGrid') and 'Tap Cat' in page.inner_text('#shelterRows'))
        page.set_input_files('#importPetsFile', import_file); page.wait_for_timeout(600)
        rec('import works, source cannot spoof demo', 'Imported Boi' in page.inner_text('#petGrid')
            and 'IMPORTED' in page.inner_text('#petGrid'))
        page.set_input_files('#importPetsFile', edge_import); page.wait_for_timeout(700)
        stored = pets_in_storage(page) or []
        grid = page.inner_text('#petGrid')
        rec('import duplicate ID deduped (first wins)',
            len([x for x in stored if x['id'] == 'dup-1']) == 1 and 'Dup One' in grid and 'Dup Two' not in grid)
        rec('import overlong name/blurb truncated, no overflow',
            max(len(x['name']) for x in stored) <= 60 and max(len(x['blurb']) for x in stored) <= 240
            and page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'))
        rec('import malicious HTML inert', page.evaluate('window.__xss2 || 0') == 0 and '<img' in grid)
        page.click('#resetPetsBtn'); page.wait_for_timeout(500)
        rec('reset demo pets', 'Mimi' in page.inner_text('#petGrid')
            and 'Imported Boi' not in page.inner_text('#petGrid'))

        # --- Deck keyboard, rapid mobile taps ---
        page.evaluate("showPage('match')")
        page.evaluate("document.querySelector('.deck-card.top').focus()")
        before = page.inner_text('.deck-card.top h3')
        page.keyboard.press('ArrowRight'); page.wait_for_timeout(400)
        rec('deck keyboard next card', page.inner_text('.deck-card.top h3') != before, before)
        cards_before = page.evaluate("document.querySelectorAll('#petGrid .pet-card').length")
        for _ in range(3):
            if engine == 'chromium':
                page.tap('#matchBtn')
            else:
                page.click('#matchBtn')
            page.wait_for_timeout(120)
        page.wait_for_timeout(900)
        rec('mobile rapid taps: no duplicate/crash',
            page.evaluate("document.querySelectorAll('#petGrid .pet-card').length") == cards_before
            and not errors, errors[:2])

        # --- Copy: planned wording, edit preserved, clipboard ok + denied fallback ---
        page.evaluate("showPage('copy')")
        page.fill('#cName', ''); page.click('#copyGenBtn'); page.wait_for_timeout(300)
        rec('copy empty name validation', "can't be empty" in page.inner_text('#page-copy'))
        page.fill('#cName', 'Mimi'); page.click('#copyGenBtn'); page.wait_for_timeout(300)
        copy = page.input_value('#copyOut')
        rec('copy has no paid-to-shelter claim, planned/demo wording',
            'paid directly' not in copy and 'No payment is collected here' in copy
            and 'no real pool or settlement' in copy)
        page.fill('#copyOut', 'MY EDITED COPY')
        page.evaluate("LANG='zh'; applyLang()"); page.wait_for_timeout(500)
        rec('edited copy preserved + Chinese UI', page.input_value('#copyOut') == 'MY EDITED COPY')
        rec('Chinese funding copy planned-only',
            '目前不收取任何款项' in page.inner_text('#page-home'))
        page.evaluate("LANG='en'; applyLang()"); page.wait_for_timeout(500)
        page.click('#copyGenBtn'); page.wait_for_timeout(300)
        page.click('#copyBtn'); page.wait_for_timeout(500)
        rec('clipboard copy', 'Copied' in page.inner_text('#copyStatus'))
        page.evaluate("""() => { Object.defineProperty(navigator, 'clipboard',
            { value: { writeText: () => Promise.reject(new Error('denied')) }, configurable: true });
          document.execCommand = () => false; }""")
        page.click('#copyBtn'); page.wait_for_timeout(600)
        rec('clipboard permission denied -> manual-copy fallback',
            'copy manually' in page.inner_text('#copyStatus'), page.inner_text('#copyStatus'))

        # --- Background, bad/extreme models, quota-full storage ---
        page.set_input_files('#bgInput', DARK); page.wait_for_timeout(900)
        rec('dark background adaptive theme', page.evaluate("document.body.classList.contains('theme-dark')"))
        page.evaluate("document.getElementById('bgResetBtn').click()"); page.wait_for_timeout(300)
        rec('background reset', not page.evaluate("document.body.classList.contains('theme-dark')"))
        page.evaluate("showPage('need')")
        page.set_input_files('#modelFile', bad_model); page.wait_for_timeout(500)
        rec('bad model schema rejected', 'Model rejected' in page.inner_text('#modelNotice'))
        page.set_input_files('#modelFile', platt_model); page.wait_for_timeout(500)
        rec('extreme Platt calibration rejected', 'Model rejected' in page.inner_text('#modelNotice'),
            page.inner_text('#modelNotice')[:120])
        page.click('#modelRetryBtn'); page.wait_for_timeout(1500)
        rec('model retry recovers', page.evaluate("document.getElementById('needBtn').disabled") is False)
        page.evaluate("""() => { window.__origSetItem = Storage.prototype.setItem;
          Storage.prototype.setItem = () => { const e = new Error('quota');
            e.name = 'QuotaExceededError'; throw e; }; }""")
        page.evaluate("showPage('match')")
        page.fill('#newPetName', 'Quota Cat'); page.click('#addPetBtn'); page.wait_for_timeout(600)
        rec('localStorage quota full: session kept + honest status',
            'Quota Cat' in page.inner_text('#petGrid')
            and 'Storage unavailable/full' in page.inner_text('#petDataStatus'),
            page.inner_text('#petDataStatus'))
        page.evaluate("Object.defineProperty(Storage.prototype, 'setItem', { value: window.__origSetItem, configurable: true, writable: true })")
        page.screenshot(path=os.path.join(SHOT_DIR, 'mobile-390x844.png'))

        # --- Desktop layout, localStorage disabled ---
        page2 = browser.new_page(viewport={'width': 1280, 'height': 800})
        page2.goto(URL, wait_until='networkidle')
        rec('no horizontal overflow (desktop 1280x800)',
            page2.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'))
        page2.screenshot(path=os.path.join(SHOT_DIR, 'desktop-1280x800.png'))
        ctx3 = browser.new_context(viewport={'width': 390, 'height': 844}, reduced_motion='reduce')
        page3 = ctx3.new_page()
        page3.add_init_script(
            "Object.defineProperty(window,'localStorage',{get(){throw new Error('denied')}})")
        page3.goto(URL, wait_until='networkidle')
        rec('localStorage disabled still loads demo', 'Mimi' in page3.inner_text('#petGrid'))

        # --- Live CDN: SRI scripts load + MobileNet runs under real CSP ---
        if os.environ.get('PAWBOOST_SKIP_CDN'):
            rec('CDN SRI + MobileNet under CSP', False, 'PAWBOOST_SKIP_CDN set', skipped=True)
            rec('removing unsafe-eval breaks TFJS (evidence)', False, 'skipped with CDN', skipped=True)
        else:
            ctx4 = browser.new_context(viewport={'width': 390, 'height': 844})
            page4 = ctx4.new_page(); page4.set_default_timeout(30000); route_cdn(page4)
            try:
                page4.goto(URL, wait_until='networkidle')
                page4.evaluate("showPage('makeover')")
                page4.set_input_files('#photoInput', CAT)
                page4.wait_for_function("document.getElementById('appealScore').textContent !== '–'")
                page4.click('#classifyBtn')
                page4.wait_for_function(
                    "document.getElementById('classifyResult').textContent.includes('predictions')"
                    " || !document.getElementById('cdnNotice').classList.contains('hidden')",
                    timeout=90000)
                sri = page4.evaluate("""[...document.querySelectorAll('script[src*=\"jsdelivr\"]')]
                    .map(s => s.src.split('/npm/')[1] + ' ' + (s.integrity || 'NO-SRI'))""")
                ok = 'predictions' in page4.inner_text('#classifyResult') \
                    and len(sri) == 2 and all('sha384-' in s for s in sri)
                rec('CDN SRI scripts load + MobileNet classifies under CSP', ok,
                    (page4.inner_text('#classifyResult')[:100] + ' || ' + '; '.join(sri)))
            except Exception as e:
                rec('CDN SRI scripts load + MobileNet classifies under CSP', False, repr(e)[:200])
            # Same page with 'unsafe-eval' stripped from CSP: TFJS must break.
            ctx5 = browser.new_context(viewport={'width': 390, 'height': 844})
            page5 = ctx5.new_page(); page5.set_default_timeout(30000); route_cdn(page5)
            html = open(os.path.join(ROOT, 'index.html')).read().replace(" 'unsafe-eval'", '')
            page5.route(URL, lambda r: r.fulfill(body=html, content_type='text/html'))
            try:
                page5.goto(URL, wait_until='networkidle')
                page5.evaluate("""() => { window.__csp5 = [];
                  addEventListener('securitypolicyviolation', e =>
                    window.__csp5.push(e.violatedDirective + ' ' + e.blockedURI)); }""")
                page5.evaluate("showPage('makeover')")
                page5.set_input_files('#photoInput', CAT)
                for _ in range(60):  # poll from Python: in-page eval is CSP-blocked here
                    if page5.inner_text('#appealScore').strip() != '–':
                        break
                    page5.wait_for_timeout(500)
                page5.click('#classifyBtn')
                for _ in range(180):
                    if 'unavailable' in page5.inner_text('#cdnNotice') \
                            or 'predictions' in page5.inner_text('#classifyResult'):
                        break
                    page5.wait_for_timeout(500)
                broke = 'unavailable' in page5.inner_text('#cdnNotice')
                rec('removing unsafe-eval breaks TFJS (evidence)', broke,
                    page5.inner_text('#cdnNotice') + ' || ' + str(page5.evaluate('window.__csp5'))[:160])
            except Exception as e:
                rec('removing unsafe-eval breaks TFJS (evidence)', False, repr(e)[:200])


        # --- Round 3: storage integrity, async races, CSP narrowing ---
        empty_import = os.path.join(td, 'empty.json'); json.dump({'pets': []}, open(empty_import, 'w'))
        ctx6 = browser.new_context(viewport={'width': 390, 'height': 844})
        page6 = ctx6.new_page(); page6.set_default_timeout(20000)
        page6.route('**cdn.jsdelivr.net/**', lambda r: r.abort())
        page6.goto(URL, wait_until='networkidle')
        # refresh recovery: add a pet, reload, it must persist
        page6.evaluate("showPage('match')")
        page6.fill('#newPetName', 'Persist Cat'); page6.click('#addPetBtn'); page6.wait_for_timeout(500)
        page6.reload(wait_until='networkidle'); page6.evaluate("showPage('match')")
        rec('round3 refresh recovery: local pet persists',
            'Persist Cat' in page6.inner_text('#petGrid'))
        # empty import must not wipe existing pets
        page6.set_input_files('#importPetsFile', empty_import); page6.wait_for_timeout(600)
        rec('round3 empty import keeps existing pets',
            'Persist Cat' in page6.inner_text('#petGrid')
            and 'Import failed' in page6.inner_text('#petDataStatus'),
            page6.inner_text('#petDataStatus'))
        # corrupted main + valid backup -> backup recovered, raw quarantined
        page6.evaluate("""() => {
          const good = localStorage.getItem('pawboost-pets-v1');
          localStorage.setItem('pawboost-pets-v1-backup', good);
          localStorage.setItem('pawboost-pets-v1', '{corrupted!!!');
        }""")
        page6.reload(wait_until='networkidle'); page6.evaluate("showPage('match')")
        rec('round3 corrupted main recovers from backup + quarantines raw',
            'Persist Cat' in page6.inner_text('#petGrid')
            and page6.evaluate("localStorage.getItem('pawboost-pets-v1-quarantine')") == '{corrupted!!!')
        # future-version store: demo fallback, raw preserved in quarantine
        page6.evaluate("""() => { localStorage.removeItem('pawboost-pets-v1-backup');
          localStorage.removeItem('pawboost-pets-v1-quarantine');
          localStorage.setItem('pawboost-pets-v1', JSON.stringify({version: 99, pets: []})); }""")
        page6.reload(wait_until='networkidle')
        rec('round3 future-version store falls back to demo, raw quarantined',
            'Mimi' in page6.inner_text('#petGrid')
            and '99' in (page6.evaluate("localStorage.getItem('pawboost-pets-v1-quarantine')") or ''))
        # pre-version bare array migrates
        page6.evaluate("""() => { localStorage.removeItem('pawboost-pets-v1-quarantine');
          localStorage.setItem('pawboost-pets-v1', JSON.stringify(
            [{id:'old-1',name:'Legacy Cat',species:'cat',ageMonths:9,goal:100}])); }""")
        page6.reload(wait_until='networkidle'); page6.evaluate("showPage('match')")
        rec('round3 legacy bare-array store migrates',
            'Legacy Cat' in page6.inner_text('#petGrid'))
        # CSP: another jsdelivr package (outside pinned scopes) must be blocked
        page6.evaluate("""() => { window.__csp6 = [];
          addEventListener('securitypolicyviolation', e =>
            window.__csp6.push(e.violatedDirective + ' ' + e.blockedURI)); }""")
        page6.evaluate("""() => { const s = document.createElement('script');
          s.src = 'https://cdn.jsdelivr.net/npm/jquery@3.7.1/dist/jquery.min.js';
          document.head.appendChild(s); }""")
        page6.wait_for_timeout(800)
        rec('round3 CSP blocks non-pinned jsdelivr package',
            any('jquery' in v for v in page6.evaluate('window.__csp6')),
            page6.evaluate('window.__csp6'))
        # bad manual model keeps previous validated model working
        page6.evaluate("showPage('need')")
        page6.wait_for_function("document.getElementById('needBtn').disabled === false")
        page6.set_input_files('#modelFile', bad_model); page6.wait_for_timeout(600)
        kept = page6.evaluate("document.getElementById('needBtn').disabled") is False
        page6.click('#needBtn'); page6.wait_for_timeout(900)
        rec('round3 bad manual model rejected, previous model kept',
            kept and 'Previous validated model kept' in page6.inner_text('#modelNotice')
            and 'Long-wait risk probability' in page6.inner_text('#needResult'),
            page6.inner_text('#modelNotice')[:140])
        # rapid Need resubmit: latest submission wins, save snapshot matches
        page6.evaluate("document.querySelector('#needForm details').open = true")
        page6.fill('#fName', 'Race Cat'); page6.fill('#fAge', '14')
        page6.click('#needBtn')
        page6.fill('#fAge', '200'); page6.click('#needBtn')
        page6.wait_for_timeout(1200)
        race_prob = page6.inner_text('#needResult')
        page6.select_option('#saveNeedTarget', '__new__')
        page6.click('#saveNeedPet'); page6.wait_for_timeout(600)
        stored6 = pets_in_storage(page6) or []
        race = [x for x in stored6 if x['name'] == 'Race Cat']
        rec('round3 rapid Need resubmit: latest wins, snapshot saved',
            len(race) == 1 and race[0]['ageMonths'] == 200, race_prob[:90])
        # background reset during upload cancels the pending background
        page6.evaluate("showPage('home')")
        page6.set_input_files('#bgInput', DARK)
        page6.evaluate("document.getElementById('bgResetBtn').click()")
        page6.wait_for_timeout(1200)
        rec('round3 background reset cancels in-flight upload',
            not page6.evaluate("document.body.classList.contains('has-bg')"))
        # small screen 320px: no horizontal overflow
        page6.set_viewport_size({'width': 320, 'height': 640}); page6.wait_for_timeout(400)
        rec('round3 no horizontal overflow (320px)',
            page6.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'))
        ctx6.close()

        # --- Round 4: functional regressions found by six-page probing ---
        ctx7 = browser.new_context(viewport={'width': 390, 'height': 844})
        page7 = ctx7.new_page(); page7.set_default_timeout(20000)
        page7.route('**cdn.jsdelivr.net/**', lambda r: r.abort())
        page7.goto(URL, wait_until='networkidle')
        # header menus are mutually exclusive, aria-expanded stays truthful
        page7.click('#langBtn'); page7.wait_for_timeout(150)
        page7.click('#bgBtn'); page7.wait_for_timeout(150)
        menus = page7.evaluate("""() => [langMenu.classList.contains('open'),
            bgMenu.classList.contains('open'), langBtn.getAttribute('aria-expanded'),
            bgBtn.getAttribute('aria-expanded')]""")
        page7.click('#langBtn'); page7.wait_for_timeout(150)
        menus2 = page7.evaluate("""() => [langMenu.classList.contains('open'),
            bgMenu.classList.contains('open'), bgBtn.getAttribute('aria-expanded')]""")
        page7.keyboard.press('Escape')
        rec('round4 header menus mutually exclusive + aria',
            menus == [False, True, 'false', 'true'] and menus2 == [True, False, 'false'], menus + menus2)
        # empty budget is an error, not silently RM0
        page7.evaluate("showPage('match')")
        page7.fill('#pBudget', ''); page7.click('#matchBtn'); page7.wait_for_timeout(400)
        rec('round4 empty budget rejected',
            'Budget must be between' in page7.inner_text('#page-match'))
        # invalid budget must not stale the grid or steal focus on data changes
        page7.fill('#pBudget', '-5'); page7.fill('#newPetName', 'Sync Cat')
        page7.fill('#newPetGoal', '100'); page7.click('#addPetBtn'); page7.wait_for_timeout(500)
        sync = page7.evaluate("""() => [document.activeElement.id,
            petGrid.textContent.includes('Sync Cat'),
            shelterRows.textContent.includes('Sync Cat')]""")
        rec('round4 invalid budget: add-pet still syncs grid, no focus steal',
            sync[0] != 'pBudget' and sync[1] and sync[2], sync)
        # budget stepper: rapid taps accumulate
        page7.fill('#pBudget', '300')
        page7.evaluate("""() => { const b = document.querySelectorAll('.step-btn');
            b[1].click(); b[1].click(); }""")
        page7.wait_for_timeout(700)
        rec('round4 budget stepper rapid ++ accumulates to 400',
            page7.input_value('#pBudget') == '400', page7.input_value('#pBudget'))
        # delete toast says Deleted (not Hid / (demo)); import cap message is honest
        page7.evaluate("document.querySelector('[data-delete-pet=\"demo-rocky\"]').click()")
        page7.wait_for_timeout(500)
        toast = page7.inner_text('#undoToast')
        rec('round4 delete toast wording', toast.startswith('Deleted Rocky') and '(demo)' not in toast, toast)
        big_import = os.path.join(td, 'big.json')
        json.dump({'pets': [{'id': f'p{i}', 'name': f'Pet{i}', 'species': 'cat',
                             'ageMonths': 5, 'goal': 10} for i in range(201)]},
                  open(big_import, 'w'))
        page7.set_input_files('#importPetsFile', big_import); page7.wait_for_timeout(600)
        rec('round4 import over 200 pets: honest message, data unchanged',
            'over 200 pets' in page7.inner_text('#petDataStatus')
            and 'Sync Cat' in page7.inner_text('#shelterRows'),
            page7.inner_text('#petDataStatus'))
        # Need result follows language; language persists across reload
        page7.evaluate("showPage('need')")
        page7.wait_for_function("document.getElementById('needBtn').disabled === false")
        page7.click('#langBtn'); page7.click('[data-lang="zh"]'); page7.wait_for_timeout(300)
        page7.click('#needBtn'); page7.wait_for_timeout(800)
        zh_need = page7.inner_text('#needResult')
        page7.click('#langBtn'); page7.click('[data-lang="en"]'); page7.wait_for_timeout(300)
        en_need = page7.inner_text('#needResult')
        rec('round4 need result bilingual on language switch',
            '久待风险概率' in zh_need and 'Long-wait risk probability' in en_need,
            zh_need[:60])
        page7.click('#langBtn'); page7.click('[data-lang="zh"]'); page7.wait_for_timeout(300)
        page7.reload(wait_until='networkidle'); page7.wait_for_timeout(400)
        rec('round4 language persists across reload',
            page7.evaluate("document.documentElement.lang") == 'zh-CN'
            and '首页' in page7.inner_text('nav.tabs'))
        # copy button label returns in the current language after the morph
        page7.evaluate("showPage('copy')"); page7.click('#copyGenBtn'); page7.wait_for_timeout(200)
        page7.click('#copyBtn'); page7.wait_for_timeout(2100)
        rec('round4 copy button label restored in Chinese',
            page7.inner_text('#copyBtn') == '复制到剪贴板', page7.inner_text('#copyBtn'))
        page7.click('#langBtn'); page7.click('[data-lang="en"]'); page7.wait_for_timeout(300)
        # transparent background composites light, does not flip to dark theme
        import base64 as _b64
        page7.set_input_files('#bgInput', {'name': 't.png', 'mimeType': 'image/png',
            'buffer': _b64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8Xw8AAwMCAO+ip1sAAAAASUVORK5CYII=')})
        page7.wait_for_timeout(900)
        rec('round4 transparent background stays light',
            page7.evaluate("document.body.classList.contains('has-bg')")
            and not page7.evaluate("document.body.classList.contains('theme-dark')"))
        ctx7.close()

        rec('no page JS errors', not errors, errors[:3])
        browser.close()

srv.shutdown()
failed = [r for r in RESULTS if not r[1] and not r[3]]
skipped = [r for r in RESULTS if r[3]]
print(f'\n{len(RESULTS)-len(failed)-len(skipped)}/{len(RESULTS)-len(skipped)} E2E checks passed'
      + (f' ({len(skipped)} skipped)' if skipped else ''))
print('screenshots:', SHOT_DIR)
sys.exit(1 if failed else 0)
