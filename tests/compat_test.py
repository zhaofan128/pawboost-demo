#!/usr/bin/env python3
"""Cross-browser smoke (Round 3). Runs the core flow in every Playwright
browser engine available locally and reports NOT TESTED for the rest.
Engines are not devices: WebKit here is NOT iOS Safari, and headless
Firefox/Chromium are NOT Android Chrome / Firefox Android.

Usage: python3 tests/compat_test.py [chromium] [firefox] [webkit]
Exit code is non-zero only if a browser that launched fails a check.
"""
import functools, http.server, os, sys, threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAT = os.path.join(ROOT, 'tests', 'fixtures', 'cat-synthetic.jpg')
from playwright.sync_api import sync_playwright

class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=ROOT))
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f'http://127.0.0.1:{srv.server_address[1]}/'

def smoke(browser, name):
    ctx = browser.new_context(viewport={'width': 390, 'height': 844})
    page = ctx.new_page(); page.set_default_timeout(20000)
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.route('**cdn.jsdelivr.net/**', lambda r: r.abort())
    page.goto(URL, wait_until='networkidle')
    checks = []
    checks.append(('load + demo pets', 'Mimi' in page.inner_text('#petGrid')))
    checks.append(('no h-overflow 390px',
                   page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')))
    page.evaluate("showPage('makeover')")
    page.set_input_files('#photoInput', CAT)
    page.wait_for_function("document.getElementById('appealScore').textContent !== '–'")
    checks.append(('photo upload + appeal', page.inner_text('#appealScore').strip().isdigit()))
    page.evaluate("showPage('need')")
    page.wait_for_function("document.getElementById('needBtn').disabled === false")
    page.click('#needBtn'); page.wait_for_timeout(1000)
    checks.append(('need score', 'Long-wait risk probability' in page.inner_text('#needResult')))
    page.evaluate("showPage('match')")
    page.fill('#newPetName', 'Compat Cat'); page.click('#addPetBtn'); page.wait_for_timeout(500)
    page.reload(wait_until='networkidle'); page.evaluate("showPage('match')")
    checks.append(('localStorage persist across reload',
                   'Compat Cat' in page.inner_text('#petGrid')))
    checks.append(('no page JS errors', not errors))
    ctx.close()
    return checks, errors

names = sys.argv[1:] or ['chromium', 'firefox', 'webkit']
failed = 0
with sync_playwright() as p:
    for name in names:
        try:
            browser = getattr(p, name).launch(args=['--no-sandbox'] if name == 'chromium' else [])
        except Exception as e:
            print(f'NOT TESTED {name}: launch failed ({type(e).__name__}: {str(e)[:160]})')
            continue
        try:
            version = browser.version
            checks, errors = smoke(browser, name)
            for label, ok in checks:
                print(('PASS' if ok else 'FAIL'), f'{name} {version}', '|', label,
                      ('| ' + str(errors)[:160]) if not ok and errors else '')
                failed += 0 if ok else 1
        except Exception as e:
            print(f'FAIL {name}: {type(e).__name__}: {str(e)[:200]}')
            failed += 1
        finally:
            browser.close()
srv.shutdown()
print('compat done, failures:', failed)
sys.exit(1 if failed else 0)
