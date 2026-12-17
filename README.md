# PawBoost — AI Listing Makeover & Sponsor Match (Prototype)

Live demo: https://zhaofan128.github.io/pawboost-demo/

PawBoost is a prototype digital fundraising system built for the
[Kaggle PetFinder.my — AI Fur Good](https://www.kaggle.com/competitions/petfinder-ai-fur-good)
hackathon. Pet owners pay a small fee for an AI photo check and listing-copy
makeover; that revenue is pooled and directed — using an ML "long-wait risk /
need score" — to shelter pets who have waited the longest for adoption. Donors
are matched to the pets who need them most, and shelters get a free priority
board.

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
