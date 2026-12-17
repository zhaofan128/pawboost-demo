#!/usr/bin/env python3
"""PawBoost E2E (headless Chromium). Serves this repo locally; never touches production.
Optional env: PAWBOOST_CHROMIUM=/path/to/chrome-headless-shell
"""
import functools, http.server, json, os, sys, tempfile, threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sys.path.insert(0, os.path.join(ROOT, '..', 'video-build', '.pw', 'pylib'))
    from playwright.sync_api import sync_playwright

EXE = os.environ.get('PAWBOOST_CHROMIUM') or os.path.join(
    ROOT, '..', 'video-build', '.pw', 'browsers',
    'chromium_headless_shell-1259', 'chrome-headless-shell-linux64', 'chrome-headless-shell')
CAT = os.path.join(ROOT, '..', 'video-build', 'demo-cat2.jpg')
RESULTS = []

def rec(name, ok, detail=''):
    RESULTS.append((name, bool(ok), str(detail)[:300]))
    print(('PASS' if ok else 'FAIL'), name, '|', str(detail)[:180], flush=True)

class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=ROOT))
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f'http://127.0.0.1:{srv.server_address[1]}/'

with tempfile.TemporaryDirectory() as td:
    dark = os.path.join(td, 'dark.png')
    try:
        from PIL import Image
        Image.new('RGB', (800, 1200), (12, 12, 22)).save(dark)
        if not os.path.exists(CAT):
            CAT = os.path.join(td, 'cat.jpg')
            Image.new('RGB', (640, 480), (180, 120, 70)).save(CAT)
    except Exception:
        dark = CAT
    bad_model = os.path.join(td, 'bad.json'); open(bad_model, 'w').write('{"version":2}')
    import_file = os.path.join(td, 'pets.json')
    json.dump({'pets': [{'id': 'imp-1', 'name': 'Imported Boi', 'species': 'dog', 'ageMonths': 20,
                         'traits': ['calm'], 'need': 'High', 'needProb': 0.9, 'goal': 100,
                         'use': 'food', 'status': 'available', 'source': 'demo', 'blurb': 'local import'}]},
              open(import_file, 'w'))

    with sync_playwright() as p:
        launch = {'args': ['--no-sandbox', '--no-proxy-server']}
        if os.path.exists(EXE):
            launch['executable_path'] = EXE
        browser = p.chromium.launch(**launch)
        ctx = browser.new_context(viewport={'width': 390, 'height': 844}, has_touch=True,
                                  is_mobile=True, bypass_csp=True, permissions=['clipboard-read', 'clipboard-write'])
        page = ctx.new_page(); page.set_default_timeout(15000)
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.on('console', lambda m: errors.append(m.text) if m.type == 'error' and 'Failed to load resource' not in m.text else None)
        # Classifier CDN is optional in E2E: abort it to verify the offline fallback deterministically.
        page.route('**cdn.jsdelivr.net/**', lambda r: r.abort())
        page.goto(URL, wait_until='networkidle')
        rec('load + CSP meta', page.locator('meta[http-equiv="Content-Security-Policy"]').count() == 1)
        rec('no horizontal overflow (mobile)', page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'))
        rec('demo pets labelled', 'DEMO SAMPLE' in page.inner_text('#petGrid'))

        # Photo: valid, classifier fallback, invalid magic, damaged, empty, oversize, cancel
        page.evaluate("showPage('makeover')")
        page.set_input_files('#photoInput', CAT)
        page.wait_for_function("document.getElementById('appealScore').textContent !== '–'")
        rec('photo upload + appeal score', page.inner_text('#appealScore').strip().isdigit(), page.inner_text('#appealScore'))
        page.click('#classifyBtn'); page.wait_for_timeout(2500)
        rec('MobileNet CDN failure fallback', 'unavailable' in page.inner_text('#cdnNotice'), page.inner_text('#cdnNotice'))
        page.set_input_files('#photoInput', {'name': 'evil.jpg', 'mimeType': 'image/jpeg', 'buffer': b'<svg onload=alert(1)>'})
        page.wait_for_timeout(500)
        rec('fake image magic rejected + old result cleared',
            'not a real' in page.inner_text('#statList') and page.inner_text('#appealScore').strip() == '–')
        page.set_input_files('#photoInput', {'name': 'broken.jpg', 'mimeType': 'image/jpeg', 'buffer': b'\xff\xd8\xff' + b'x' * 100})
        page.wait_for_timeout(700)
        rec('damaged image rejected', 'damaged' in page.inner_text('#statList'))
        page.set_input_files('#photoInput', {'name': 'empty.jpg', 'mimeType': 'image/jpeg', 'buffer': b''})
        page.wait_for_timeout(400)
        rec('empty file rejected', 'empty' in page.inner_text('#statList'))
        page.set_input_files('#photoInput', {'name': 'big.jpg', 'mimeType': 'image/jpeg',
                                             'buffer': b'\xff\xd8\xff' + b'x' * (12 * 1024 * 1024)})
        page.wait_for_timeout(700)
        rec('oversize photo rejected', '12 MB' in page.inner_text('#statList'))
        page.set_input_files('#photoInput', CAT)
        page.wait_for_function("document.getElementById('appealScore').textContent !== '–'")
        page.click('#photoCancelBtn')
        rec('photo cancel clears state', page.inner_text('#appealScore').strip() == '–')

        # Need: constructor regression, integer validation, save -> Match/Shelter sync
        page.evaluate("showPage('need')")
        page.wait_for_function("document.getElementById('needBtn').disabled === false")
        page.click('#needForm details summary'); page.fill('#fName', 'Audit Cat'); page.fill('#fDesc', 'gentle constructor cat')
        page.click('#needBtn'); page.wait_for_timeout(700)
        rec('need score with prototype word', 'Long-wait risk probability' in page.inner_text('#needResult'),
            page.inner_text('#needResult')[:120])
        page.fill('#fAge', '6.5'); page.click('#needBtn'); page.wait_for_timeout(300)
        rec('non-integer age rejected', 'whole number' in page.inner_text('#needForm'))
        page.fill('#fAge', '14'); page.click('#needBtn'); page.wait_for_timeout(700)
        page.click('#saveNeedPet'); page.wait_for_timeout(600)
        rec('need result saved to Match', 'Audit Cat' in page.inner_text('#petGrid'))
        rec('need result synced to Shelter', 'Audit Cat' in page.inner_text('#shelterRows'))

        # Local data: XSS-safe add, status sync, delete/undo, import source, reset
        page.fill('#newPetName', '<img src=x onerror="window.__xss=1">')
        page.click('#addPetBtn'); page.wait_for_timeout(500)
        rec('pet name XSS inert', page.evaluate('window.__xss || 0') == 0 and '<img' in page.inner_text('#petGrid'))
        page.evaluate("""() => { const s=[...document.querySelectorAll('[data-status]')].find(x=>x.closest('tr').textContent.includes('Audit Cat'));
          s.value='adopted'; s.dispatchEvent(new Event('change',{bubbles:true})); }""")
        page.wait_for_timeout(500)
        rec('adopted excluded from Match, kept in Shelter',
            'Audit Cat' not in page.inner_text('#petGrid') and 'Audit Cat' in page.inner_text('#shelterRows'))
        page.set_input_files('#importPetsFile', import_file); page.wait_for_timeout(600)
        rec('import works, source cannot spoof demo', 'Imported Boi' in page.inner_text('#petGrid')
            and 'IMPORTED' in page.inner_text('#petGrid'))
        page.click('#resetPetsBtn'); page.wait_for_timeout(500)
        rec('reset demo pets', 'Mimi' in page.inner_text('#petGrid') and 'Imported Boi' not in page.inner_text('#petGrid'))

        # Deck keyboard
        page.evaluate("document.querySelector('.deck-card.top').focus()")
        before = page.inner_text('.deck-card.top h3')
        page.keyboard.press('ArrowRight'); page.wait_for_timeout(400)
        rec('deck keyboard next card', page.inner_text('.deck-card.top h3') != before, before)

        # Copy: no invented payment claim, edit preserved across language, clipboard
        page.evaluate("showPage('copy')")
        page.fill('#cName', ''); page.click('#copyGenBtn'); page.wait_for_timeout(300)
        rec('copy empty name validation', "can't be empty" in page.inner_text('#page-copy'))
        page.fill('#cName', 'Mimi'); page.click('#copyGenBtn'); page.wait_for_timeout(300)
        copy = page.input_value('#copyOut')
        rec('copy has no paid-to-shelter claim', 'paid directly' not in copy and 'does not confirm' in copy)
        page.fill('#copyOut', 'MY EDITED COPY')
        page.evaluate("LANG='zh'; applyLang()"); page.wait_for_timeout(500)
        rec('edited copy preserved + Chinese UI', page.input_value('#copyOut') == 'MY EDITED COPY')
        page.evaluate("LANG='en'; applyLang()"); page.wait_for_timeout(500)
        page.click('#copyBtn'); page.wait_for_timeout(500)
        rec('clipboard copy', 'Copied' in page.inner_text('#copyStatus'))

        # Background dark theme + reset; bad manual model + retry
        page.set_input_files('#bgInput', dark); page.wait_for_timeout(900)
        rec('dark background adaptive theme', page.evaluate("document.body.classList.contains('theme-dark')"))
        page.evaluate("document.getElementById('bgResetBtn').click()"); page.wait_for_timeout(300)
        rec('background reset', not page.evaluate("document.body.classList.contains('theme-dark')"))
        page.evaluate("showPage('need')")
        page.set_input_files('#modelFile', bad_model); page.wait_for_timeout(500)
        rec('bad model schema rejected', 'Model rejected' in page.inner_text('#modelNotice'))
        page.click('#modelRetryBtn'); page.wait_for_timeout(1200)
        rec('model retry recovers', page.evaluate("document.getElementById('needBtn').disabled") is False)

        # Desktop overflow + reduced motion + localStorage unavailable
        page2 = browser.new_page(bypass_csp=True, viewport={'width': 1280, 'height': 800})
        page2.goto(URL, wait_until='networkidle')
        rec('no horizontal overflow (desktop)', page2.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'))
        ctx3 = browser.new_context(viewport={'width': 390, 'height': 844}, reduced_motion='reduce', bypass_csp=True)
        page3 = ctx3.new_page()
        page3.add_init_script("""Object.defineProperty(window,'localStorage',{get(){throw new Error('denied')}})""")
        page3.goto(URL, wait_until='networkidle')
        rec('localStorage unavailable still loads demo', 'Mimi' in page3.inner_text('#petGrid'))
        rec('no page JS errors', not errors, errors[:3])
        browser.close()

srv.shutdown()
failed = [r for r in RESULTS if not r[1]]
print(f'\n{len(RESULTS)-len(failed)}/{len(RESULTS)} E2E checks passed')
sys.exit(1 if failed else 0)
