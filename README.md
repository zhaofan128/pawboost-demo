# PawBoost — AI Listing Makeover & Sponsor Match (Prototype)

Live demo: https://zhaofan128.github.io/pawboost-demo/

PawBoost is a prototype digital fundraising system built for the
[Kaggle PetFinder.my — AI Fur Good](https://www.kaggle.com/competitions/petfinder-ai-fur-good)
hackathon. **Planned model (demo only — nothing is collected yet):** pet
owners would pay a small illustrative fee (RM9) for an AI photo check and
listing-copy makeover; that revenue would be pooled and directed — using an
ML "long-wait risk / need score" — to shelter pets who have waited the
longest for adoption. Donors would be matched to the pets who need them
most, and shelters get a free priority board. There is no real payment,
pool or settlement in this prototype.

Everything runs in the browser (static hosting + client-side inference), so
running costs stay near zero for shelters and rescuers:

- **Photo Makeover** — TensorFlow.js + MobileNet classify an uploaded pet
  photo on-device; canvas pixel statistics (brightness, contrast, sharpness,
  subject size) form a Photo Appeal Score with improvement tips. Photos never
  leave the device.
- **Need Score** — a calibrated logistic-regression model (`model.json`,
  trained on public PetFinder.my adoption data; held-out ROC-AUC 0.707)
  estimates a pet's risk of a long wait for adoption, with the driving
  features shown.
- **Sponsor Match & Shelter Board** — preference-based donor matching and a
  priority board driven by the need score.
- **Fundraising copy generator** — transparent templates, zero API cost.

## Demo data notice

Sample pets, prices (e.g. the illustrative RM9 fee), and fundraising goals on
the page are clearly labelled **demo** and are not real listings. No payment
is collected anywhere in this prototype. The models themselves run on real
user inputs in the browser.

## Run locally

```bash
git clone https://github.com/zhaofan128/pawboost-demo.git
cd pawboost-demo
python3 -m http.server 8000
# open http://localhost:8000
```

Serving over HTTP lets the page auto-load `model.json` (opening `index.html`
as a `file://` URL may block that fetch; the page offers a manual loader).

## Files

- `index.html` — the whole prototype (single file).
- `model.json` — exported need-score model coefficients and metrics.

## Local pet data

Need Score, Sponsor Match and the Shelter Board share one pet record model
(unique ID, profile, need score, photo result and adoption status). Edits are
stored only in the current browser via `localStorage` and can be exported or
imported as JSON. This is **not** a shared shelter database and does not sync
between users or devices. Demo pets remain labelled; imported pets are
labelled `IMPORTED`. Stored data is versioned (`{version: 1, pets: [...]}`;
pre-version shapes are migrated in memory). Before each save the previous
known-good envelope is kept under a backup key; if the main copy is
corrupted or from an unknown future version, the raw bytes are quarantined
(not silently destroyed) and the backup is restored, falling back to the
labelled demo seed only if no backup exists. An empty or invalid import
never wipes existing pets.

## Security and privacy notes

- Pet photos and background images are processed locally and are not uploaded.
- Uploads are checked by magic bytes and size/dimension limits.
- `model.json` is schema-validated before inference; invalid models are rejected.
- MobileNet libraries are version-pinned and loaded with SRI on demand.
- CSP is delivered by meta tag (inline script/style pinned by SHA-256 hash;
  no `unsafe-inline` for scripts or style elements; jsDelivr is narrowed to
  the two pinned package scopes `@tensorflow/` and `@tensorflow-models/`,
  not the whole domain). `style-src-attr
  'unsafe-inline'` remains for inline style attributes, and TFJS needs
  `'unsafe-eval'` — removing it was E2E-tested and breaks MobileNet
  classification (see Tests). Isolating TFJS to drop `unsafe-eval` from the
  main page would mean a sandboxed iframe on a separate origin or a Web
  Worker (`importScripts` has no SRI, so libraries would need self-hosting;
  image pixels would cross as ImageBitmap/ArrayBuffer) — a medium refactor,
  not done here.
- GitHub Pages cannot set response headers. On a header-capable host, serve
  at least:

  ```
  Content-Security-Policy: <same policy as the meta tag>; frame-ancestors 'none'
  X-Content-Type-Options: nosniff
  Referrer-Policy: no-referrer
  Strict-Transport-Security: max-age=31536000; includeSubDomains
  Permissions-Policy: camera=(), microphone=(), geolocation=()
  ```

  `frame-ancestors`, HSTS and friends cannot be delivered by meta tag, so
  clickjacking/transport hardening needs that host migration.

## Tests

Requirements: Node.js ≥ 18 and Python ≥ 3.10. Everything needed is in this
repo (`tests/fixtures/` included; the small image fixtures can also be
regenerated with `python3 tests/gen_fixtures.py`); no external files are
required.

```bash
pip install -r tests/requirements.txt
python3 -m playwright install chromium   # one-time browser download
bash tests/run_all.sh                    # JS syntax + unit + E2E, one command
```

`run_all.sh` writes `tests/last-run-report.txt` and exits non-zero on any
failure. Individual suites: `node tests/unit.test.mjs`,
`python3 tests/e2e_test.py`. The live-CDN checks (SRI load + MobileNet, and
the `unsafe-eval`-removal evidence) need network access to jsDelivr/tfhub;
set `PAWBOOST_SKIP_CDN=1` to skip them offline (reported as SKIP, never as
passed), or `PAWBOOST_CDN_FIXTURE_DIR=/path` to serve the real CDN bytes
from a local cache (see `tests/e2e_test.py` header) when the browser
cannot egress. `PAWBOOST_CHROMIUM=/path` overrides the browser binary;
`PAWBOOST_SCREENSHOT_DIR=/path` chooses where layout screenshots go.

Unit tests cover escaping, image sniffing, model schema/regression
(4 probability groups, tolerance 1e-12), a 13-case model-consistency set
recorded from the previous audit round (normal/boundary/unknown-category/
unicode/long-text inputs, tolerance 1e-12), Platt-calibration bounds,
same-name pet identity, import dedupe/truncation, prototype-pollution
inertness, pet-store migration/corruption/future-version handling, CSP
hash/policy checks, planned-only funding copy and fixture magic bytes.
E2E runs headless Chromium with CSP **enforced** (no `bypass_csp`):
injected external/inline scripts and a non-pinned jsDelivr package are
proven blocked via `securitypolicyviolation`, CDN scripts load with SRI,
and removing `unsafe-eval` is shown to break TFJS. It also covers photo
upload races/cancel, Need save-by-ID with same-name pets, rapid Need
resubmission (latest wins), a bad manual model file keeping the previous
validated model, photo-score attachment by pet ID, storage
quota/disabled/corruption-recovery/refresh-persistence, empty-import
protection, clipboard denial, rapid taps, and 320px / mobile (390×844) /
desktop (1280×800) overflow.

`python3 tests/compat_test.py` runs a core-flow smoke in every Playwright
engine installed locally (`playwright install firefox` etc.) and reports
`NOT TESTED` for engines that cannot launch. Engine results are not device
results: iOS Safari, Android Chrome, Firefox Android and real-device touch
remain untested unless run on those devices.
