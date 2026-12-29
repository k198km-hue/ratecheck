# RateCheck — Live Freelance Rate Benchmarks

**Live site:** https://k198km-hue.github.io/ratecheck/
**Product:** RateCheck (Ivy Studio) — enter a freelance role, region and seniority → get the median hourly rate, typical range (P25–P75), sample size and the verified sources behind every number. A print-ready PDF report is available on Pro.

RateCheck was built for **Hackmas 2026** (Context.dev). Context.dev is the product's core data engine, not a decoration: every rate point and every verification check comes from the Context.dev API.

---

## How it works

```
Context.dev API  ──►  pipeline/collect.py  ──►  data/snapshot/benchmarks.json  ──►  build.py  ──►  dist/ (GitHub Pages)
(POST /v1/web/answers,      normalise · verify       public snapshot (no key)          static site       https://k198km-hue.github.io/ratecheck/
 POST /v1/web/scrape)       · dedupe · statistics
```

1. **Ask** — for each of 16 roles × 5 regions the collector sends a Context.dev Answer request (`mode=fast`) asking for recent (2024–2026) public freelance rates: rate guides, surveys, marketplace rate pages and job posts, each with a verbatim quote and source URL.
2. **Fill thin benchmarks** — role/region slices with fewer than 4 points get a second, differently phrased Context.dev query (country-by-country rate tables).
3. **Validate** — every point is converted to USD/hour, range midpoints are used when no single figure is stated, implausible values ($2–$1,200/hr) are dropped, and non-freelance data (annual salaries, gross salary conversions, "floor rate" advice) is filtered out.
4. **Verify quotes** — each unique source page is re-read with Context.dev Scrape and the quote is matched against the live page text (token coverage + numbers). Points that fail re-verification are marked and kept out of the headline statistics unless a slice has fewer than 3 verified points (then it is flagged as limited data).
5. **Aggregate** — median = 50th percentile; typical range = 25th–75th percentile (linear interpolation); seniority breakdown junior/mid/senior where tagged; region comparisons across Global / United States / Europe / Asia / Latin America.
6. **Publish** — the browser only ever reads the public JSON snapshot. **The Context.dev API key never exists in the repo, the HTML or the JS.**

### Context.dev usage evidence

- Every request goes through `pipeline/contextdev.py` (`POST /v1/web/answers`, `POST /v1/web/scrape`, `GET /v1/org/usage`).
- `data/collection_log.json` records each run: answer/scrape request counts, credit usage, remaining balance, response `request_id`s and resulting point/verified/source counts.
- Latest snapshot (`data/snapshot/benchmarks.json` → `meta`): 16 roles · 5 regions · 80 benchmarks · 888 rate points · 838 quote-verified · 157 unique source pages · generated 2026-12-29 11:54 KST.
- Context.dev credits: started 21,000 → 18,550 after build + one full CI refresh (2,450 used: local collection, pilot tests and the GitHub Actions `refresh.yml` run of 101 Answer queries + 157 scrape verifications = 1,167 credits).
- The `Weekly Context.dev data refresh` workflow was executed end-to-end on GitHub Actions on 2026-12-29 (run 52435756629): it collected 101 answers + verified 157 source pages with the `CONTEXT_DEV_API_KEY` repository secret, committed the new snapshot and redeployed Pages (80 benchmarks · 888 points · 838 verified · 157 sources · 11:54 KST).
- Raw API responses (full page text) are cached under `data/raw/` and are git-ignored; only the distilled snapshot is published.

---

## Free tier vs RateCheck Pro ($9 one-time)

| | Free | Pro |
|---|---|---|
| Benchmark lookups | 5 per day per browser (localStorage) | Unlimited |
| Median, typical range, low–high, sample size | ✅ | ✅ |
| Seniority filter & region comparison bars | ✅ | ✅ |
| Sources | Top 3 with links | All sources + quotes + quote-match score |
| Rate points table | First 3 rows | Full table |
| Role comparison (up to 4 roles) | — | ✅ |
| CSV export | — | ✅ |
| Print-ready PDF report (`report.html`) | — | ✅ (full source appendix) |
| Price | $0 | **$9 one-time**, no subscription |

### Connecting Polar checkout after KYC

The checkout link is **not hard-coded**. `build.py` writes `dist/config.js` from repository variables:

| Repository variable | Meaning |
|---|---|
| `POLAR_CHECKOUT_URL` | Polar checkout link (e.g. `https://buy.polar.sh/polar_cl_…`). When set, the upgrade modal opens it and the preview code is disabled automatically. |
| `POLAR_ORGANIZATION_ID` | Polar organization id — used to validate license keys client-side via `POST https://api.polar.sh/v1/customer-portal/license-keys/validate` (public endpoint, no token). |
| `POLAR_BENEFIT_ID` | Optional license-key benefit id to scope validation to the RateCheck Pro product. |
| `RATECHECK_PREVIEW_CODE` | Optional override for the preview code (default `RATECHECK-PREVIEW` **only while checkout is not configured**). |

So once 남진님 completes Polar identity/payout verification and the product has a checkout link + license-key benefit: set `POLAR_CHECKOUT_URL`, `POLAR_ORGANIZATION_ID` (and `POLAR_BENEFIT_ID`) under **Settings → Secrets and variables → Actions → Variables**, then re-run the *Build and deploy GitHub Pages* workflow. No code change is needed.

While checkout is not connected, the upgrade modal shows "Checkout opens soon" and accepts the preview code `RATECHECK-PREVIEW` as a license key so Pro features (all sources, quotes, compare, CSV, PDF report) can be evaluated end-to-end.

---

## Repository layout

```
config/roles.yml        16 seed roles (slug, name, category, aliases, query)
config/regions.yml      5 regions + label matching regexes
config/fx.json          fallback FX note (extraction returns USD)
pipeline/contextdev.py  Context.dev client (key from env only; disk cache; retries)
pipeline/normalize.py   cleaning, seniority/region normalisation, quote scoring
pipeline/aggregate.py   quantile statistics + snapshot builder
pipeline/collect.py     collector CLI (--fresh, --fill-under N, --roles, --regions)
data/snapshot/benchmarks.json   the published snapshot (single source of truth for the site)
data/collection_log.json        per-run Context.dev usage evidence (request ids, credits)
site/                   static site sources (index, report, terms, privacy, 404, css, js, fonts)
build.py                copies site/ + snapshot → dist/, writes config.js, og-image, sitemap; secret guard
tests/test_pipeline.py  unit tests for statistics/normalisation/verification + snapshot invariants
tests/test_build.py     build output & config tests
tests/qa.py             Playwright desktop + mobile E2E QA (59 checks) → qa/qa-results.json, screenshots, PDF
.github/workflows/      pages.yml (build & deploy) · refresh.yml (weekly Context.dev refresh)
```

## Local development

```bash
pip install -r requirements.txt
pip install playwright && playwright install chromium   # for tests/qa.py

export CONTEXT_DEV_API_KEY=...        # never commit this value
python pipeline/collect.py --fill-under 4        # full collection (~103 answers + ~163 scrapes)
python pipeline/collect.py --roles react-developer --regions united-states   # partial dev run
python build.py                        # → dist/
python -m pytest -q
python tests/qa.py                     # starts a local server on dist/ and walks every view
```

Partial collection runs (`--roles/--regions`) write to `data/snapshot/partial/` so they can never overwrite the published snapshot.

## Security notes

- The Context.dev key is read from the `CONTEXT_DEV_API_KEY` environment variable only (local shell or GitHub Actions secret `CONTEXT_DEV_API_KEY` for `refresh.yml`). It is never logged, never written to `data/`, never passed to `build.py` in CI, and `build.py` fails if a `ctxt_…` key pattern appears anywhere in `dist/`.
- Browser network calls are same-origin only (snapshot JSON, fonts, static assets); no request goes to Context.dev from the browser (checked by `tests/qa.py`).
- Payments: Polar is merchant of record; the site stores only the license key/preview status and today's lookup counter in `localStorage` — no accounts, no analytics, no cookies.
- Rate quotes are escaped before rendering (source titles/quotes are untrusted web text) and links are restricted to http(s).
