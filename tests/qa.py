#!/usr/bin/env python3
"""RateCheck end-to-end QA with Playwright (desktop + mobile).

Serves dist/ on a local port, walks every view and interaction, asserts on real
DOM content, saves screenshots and a printable PDF, and checks that no API key
pattern ever reaches the page or the network.

Usage:
    python tests/qa.py [--url http://127.0.0.1:PORT] [--dist dist] [--shots qa/shots]
"""
from __future__ import annotations

import argparse
import functools
import http.server
import json
import re
import socketserver
import threading
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
RESULTS = []
SECRET_RE = re.compile(r"ctxt_[A-Za-z0-9_\-]{8,}")


def check(name: str, ok: bool, detail: str = "") -> bool:
    RESULTS.append((name, bool(ok), detail))
    print(("PASS" if ok else "FAIL"), "-", name, ("· " + detail if detail else ""), flush=True)
    return bool(ok)


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def serve(directory: Path):
    handler = functools.partial(QuietHandler, directory=str(directory))
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    httpd.daemon_threads = True
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, port


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dist", default=str(ROOT / "dist"))
    ap.add_argument("--shots", default=str(ROOT / "qa" / "shots"))
    ap.add_argument("--url", default="")
    args = ap.parse_args()
    shots = Path(args.shots); shots.mkdir(parents=True, exist_ok=True)

    httpd = None
    if args.url:
        base = args.url.rstrip("/")
    else:
        httpd, port = serve(Path(args.dist))
        base = f"http://127.0.0.1:{port}"
    print("Testing", base)

    snap = json.loads((Path(args.dist) / "data" / "benchmarks.json").read_text("utf-8"))
    meta = snap["meta"]

    def expected_median(role, region):
        b = snap["benchmarks"][f"{role}|{region}"]
        vals = sorted(p["value"] for p in b["points"] if p.get("verified"))
        if len(vals) < 3:
            vals = sorted(p["value"] for p in b["points"])
        n = len(vals)
        k = (n - 1) * 0.5
        f = int(k); c = min(f + 1, n - 1)
        v = vals[f] + (vals[c] - vals[f]) * (k - f)
        return round(v), n, len(b["sources"])

    with sync_playwright() as p:
        browser = p.chromium.launch()
        # ---------------- desktop ----------------
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1, accept_downloads=True)
        page = ctx.new_page()
        console_errors, page_errors, requests_seen = [], [], []
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: page_errors.append(str(e)))
        page.on("request", lambda r: requests_seen.append(r.url))

        page.goto(base + "/", wait_until="networkidle")
        page.wait_for_timeout(400)
        page.screenshot(path=str(shots / "01-desktop-home-top.png"))
        page.screenshot(path=str(shots / "02-desktop-home-full.png"), full_page=True)

        check("home title", "RateCheck" in page.title())
        check("hero heading", "Know what freelancers" in page.inner_text("h1"))
        check("datalist has 16 roles", page.locator("#role-list option").count() == 16, str(page.locator("#role-list option").count()))
        check("region select has 5 regions", page.locator("#region-select option").count() == 5)
        check("popular cards rendered", page.locator("#popular-grid .pop-card").count() == 4)
        check("coverage matrix rows = 16", page.locator("#coverage-matrix tbody tr").count() == 16)
        check("coverage matrix cells = 80", page.locator("#coverage-matrix .cell-btn").count() == 80)
        txt = page.inner_text("#stat-strip")
        check("stat strip numbers match snapshot", f"{meta['point_count']:,}" in txt and f"{meta['verified_point_count']:,}" in txt, txt.replace("\n", " ")[:120])
        check("footer contact", "k198km@gmail.com" in page.inner_text("footer"))
        check("no API key pattern on home", not SECRET_RE.search(page.content()))
        check("no console errors on home", len(console_errors) == 0, str(console_errors[:3]))
        check("no page errors on home", len(page_errors) == 0, str(page_errors[:3]))
        check("no api.context.dev call from browser", not any("context.dev" in u and "api." in u for u in requests_seen))

        # --- search a role ---
        page.fill("#role-input", "React developer")
        page.select_option("#region-select", "united-states")
        page.click("#search-submit")
        page.wait_for_selector("#view-result:not([hidden]) .bench-median .num")
        page.wait_for_timeout(300)
        page.screenshot(path=str(shots / "03-desktop-result-react-us.png"))
        page.screenshot(path=str(shots / "04-desktop-result-react-us-full.png"), full_page=True)

        exp_med, exp_n, exp_src = expected_median("react-developer", "united-states")
        shown = page.inner_text(".bench-median .num")
        check("result URL hash", page.url.endswith("#/r/react-developer/united-states"), page.url)
        check("median matches snapshot", shown == "$" + f"{exp_med:,}", f"{shown} vs ${exp_med:,}")
        check("sample count matches", f"Based on {exp_n} verified" in page.inner_text(".bench-note") or f"Based on {exp_n} rate" in page.inner_text(".bench-note") or f"{exp_n} verified" in page.inner_text(".bench-note"), page.inner_text(".bench-note"))
        check("distribution dots drawn", page.locator(".dist-dot").count() == len(snap["benchmarks"]["react-developer|united-states"]["points"]))
        check("sources preview = 3 items", page.locator("#sources .source-item").count() == 3, str(page.locator("#sources .source-item").count()))
        check("locked overlay shown for free", page.locator("#points .lock-overlay").count() == 1)
        check("rate points preview rows = 3", page.locator("#points tbody tr").count() == 3)
        check("free sources hide quotes", page.locator("#sources .source-quote").count() == 0)
        check("usage note decremented", "4</b> of 5" in page.inner_html(".usage-note") or "Free lookups left today: <b>4" in page.inner_html(".usage-note"), page.inner_text(".usage-note"))

        # --- seniority tab ---
        level_btn = page.locator('[data-level="mid"]')
        if level_btn.count() and level_btn.is_enabled():
            level_btn.click(); page.wait_for_timeout(250)
            check("seniority tab switches to mid", page.locator('[data-level="mid"]').get_attribute("aria-pressed") == "true")
            check("mid hash updated", page.url.endswith("/mid"), page.url)
            page.screenshot(path=str(shots / "05-desktop-result-mid.png"))
            page.locator('[data-level="all"]').click(); page.wait_for_timeout(200)
        else:
            check("seniority tab available", False, "mid-level tab disabled for react-developer US")

        # --- region switch via bar click ---
        page.locator('[data-region-switch="europe"]').click()
        page.wait_for_selector(".result-title h1")
        page.wait_for_timeout(300)
        check("region switch to europe", "europe" in page.url and "Europe" in page.inner_text(".result-title h1"), page.url)

        # --- role switch via select ---
        page.select_option("#result-role", "video-editor")
        page.wait_for_timeout(350)
        check("role switch select", "video-editor" in page.url)

        # --- copy summary ---
        ctx.grant_permissions(["clipboard-read", "clipboard-write"])
        page.click("#btn-copy"); page.wait_for_timeout(250)
        check("copy summary toast", "copied" in page.inner_text("#toast").lower() or "copy" in page.inner_text("#toast").lower(), page.inner_text("#toast"))

        # --- free limit reached ---
        keys = [f"fake-{i}|global" for i in range(5)]
        page.evaluate("(keys) => { const d=new Date(); const k=d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0'); localStorage.setItem('rc_usage_v1', JSON.stringify({date:k, keys})); }", keys)
        page.goto("about:blank")
        page.goto(base + "/#/r/copywriter/global", wait_until="networkidle")
        page.wait_for_selector("#view-result:not([hidden])")
        page.wait_for_timeout(300)
        check("limit banner appears after 5 lookups", page.locator(".limit-banner").count() == 1)
        page.screenshot(path=str(shots / "06-desktop-limit-banner.png"))
        # search from home should open upgrade modal when limit reached
        page.goto(base + "/#/", wait_until="networkidle")
        page.wait_for_timeout(200)
        page.fill("#role-input", "SEO specialist")
        page.click("#search-submit")
        page.wait_for_timeout(300)
        check("form at limit opens upgrade modal", page.locator("#upgrade-modal:not([hidden])").count() == 1)
        page.screenshot(path=str(shots / "07-desktop-upgrade-modal.png"))

        # --- preview unlock ---
        page.fill("#license-input", "RATECHECK-PREVIEW")
        page.click("#license-submit")
        page.wait_for_timeout(400)
        check("preview code unlocks pro", page.evaluate("!!localStorage.getItem('rc_pro_v1')"))
        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
        page.goto(base + "/#/r/react-developer/united-states", wait_until="networkidle")
        page.wait_for_timeout(400)
        page.screenshot(path=str(shots / "08-desktop-pro-result.png"))
        page.screenshot(path=str(shots / "09-desktop-pro-result-full.png"), full_page=True)
        total_src = len(snap["benchmarks"]["react-developer|united-states"]["sources"])
        check("pro shows all sources", page.locator("#sources .source-item").count() == total_src, f"{page.locator('#sources .source-item').count()} vs {total_src}")
        check("pro shows quotes", page.locator("#sources .source-quote").count() > 0)
        check("pro unlocks compare select", page.locator("#compare-select").count() == 1)
        check("pro unlocks csv button", page.locator("#btn-csv").inner_text().strip() == "Export CSV")
        check("pro has no locked overlays", page.locator(".lock-overlay").count() == 0)
        check("usage note says Pro", "Pro · unlimited" in page.inner_text(".usage-note"))

        # --- compare ---
        page.select_option("#compare-select", "video-editor")
        page.wait_for_timeout(350)
        check("compare adds a column", page.locator(".compare-col").count() == 2, str(page.locator(".compare-col").count()))

        # --- CSV export ---
        with page.expect_download() as dl:
            page.click("#btn-csv")
        download = dl.value
        csv_path = shots.parent / "ratecheck-export.csv"
        download.save_as(str(csv_path))
        csv_text = csv_path.read_text("utf-8")
        check("CSV has header + points", csv_text.startswith("\ufeff\"role\",\"region\"") and len(csv_text.splitlines()) > 5, f"{len(csv_text.splitlines())} lines")

        # --- report page (pro) ---
        rp = ctx.new_page()
        rp.goto(base + "/report.html?role=react-developer&region=united-states", wait_until="networkidle")
        rp.wait_for_timeout(500)
        check("report sheet visible for pro", rp.locator("#report-sheet:not([hidden])").count() == 1 and rp.locator("#report-sheet").is_visible())
        check("report lock hidden for pro", not rp.locator("#report-lock").is_visible())
        rp_text = rp.inner_text("#report-sheet")
        rp_low = rp_text.lower()
        check("report has median + methodology + appendix", "median" in rp_low and "methodology" in rp_low and "source appendix" in rp_low and "usd / hour" in rp_low)
        rp.screenshot(path=str(shots / "10-desktop-report.png"), full_page=True)
        rp.emulate_media(media="print")
        rp.pdf(path=str(shots.parent / "ratecheck-report-react-us.pdf"), format="A4", print_background=True)
        pdf_path = shots.parent / "ratecheck-report-react-us.pdf"
        check("print PDF generated", pdf_path.exists() and pdf_path.stat().st_size > 20000, f"{pdf_path.stat().st_size if pdf_path.exists() else 0} bytes")
        rp.close()

        # --- report page (not pro) ---
        ctx2 = browser.new_context(viewport={"width": 1440, "height": 900})
        rp2 = ctx2.new_page()
        rp2.goto(base + "/report.html?role=react-developer&region=united-states", wait_until="networkidle")
        rp2.wait_for_timeout(300)
        check("report locked without pro", rp2.locator("#report-lock:not([hidden])").count() == 1 and rp2.locator("#report-lock").is_visible() and not rp2.locator("#report-sheet").is_visible())
        rp2.screenshot(path=str(shots / "11-desktop-report-locked.png"))
        ctx2.close()

        # --- legal pages ---
        for path, needle in [("/terms.html", "Terms of Service"), ("/privacy.html", "Privacy Policy"), ("/404.html", "doesn’t exist")]:
            pg = ctx.new_page()
            resp = pg.goto(base + path, wait_until="networkidle")
            check(f"{path} loads 200", resp is not None and resp.status == 200, str(resp.status if resp else None))
            check(f"{path} renders", needle in pg.inner_text("body"))
            pg.close()

        check("no console errors overall (desktop)", len(console_errors) == 0, str(console_errors[:3]))
        check("no page errors overall (desktop)", len(page_errors) == 0, str(page_errors[:3]))
        check("no API host requests (desktop)", not any("api.context.dev" in u for u in requests_seen))
        check("no secret pattern in result page source", not SECRET_RE.search(page.content()))
        ctx.close()

        # ---------------- mobile ----------------
        mctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
        mp = mctx.new_page()
        merr = []
        mp.on("console", lambda m: merr.append(m.text) if m.type == "error" else None)
        mp.on("pageerror", lambda e: merr.append(str(e)))
        mp.goto(base + "/", wait_until="networkidle")
        mp.wait_for_timeout(400)
        mp.screenshot(path=str(shots / "20-mobile-home-top.png"))
        mp.screenshot(path=str(shots / "21-mobile-home-full.png"), full_page=True)
        overflow = mp.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        check("mobile home: no horizontal overflow", overflow <= 1, f"overflow={overflow}px")
        check("mobile: search form visible", mp.locator("#search-form").is_visible())
        mp.fill("#role-input", "Video editor")
        mp.select_option("#region-select", "europe")
        mp.tap("#search-submit")
        mp.wait_for_selector("#view-result:not([hidden]) .bench-median .num")
        mp.wait_for_timeout(350)
        mp.screenshot(path=str(shots / "22-mobile-result-top.png"))
        mp.screenshot(path=str(shots / "23-mobile-result-full.png"), full_page=True)
        overflow2 = mp.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        check("mobile result: no horizontal overflow", overflow2 <= 1, f"overflow={overflow2}px")
        check("mobile result: median shown", mp.locator(".bench-median .num").inner_text().startswith("$"))
        check("mobile: no console errors", len(merr) == 0, str(merr[:3]))

        # mobile screenshot of report (pro context is desktop; use mctx unlocked via preview code)
        mp.evaluate("localStorage.setItem('rc_pro_v1', JSON.stringify({kind:'preview', key:'RATECHECK-PREVIEW', since:new Date().toISOString()}))")
        mp.goto(base + "/report.html?role=video-editor&region=europe", wait_until="networkidle")
        mp.wait_for_timeout(400)
        mp.screenshot(path=str(shots / "24-mobile-report.png"), full_page=True)
        check("mobile report visible with pro", mp.locator("#report-sheet:not([hidden])").count() == 1)
        mctx.close()
        browser.close()

    if httpd:
        httpd.shutdown()

    failed = [r for r in RESULTS if not r[1]]
    out = {"passed": len(RESULTS) - len(failed), "failed": len(failed), "results": [{"name": n, "ok": o, "detail": d} for n, o, d in RESULTS]}
    (shots.parent / "qa-results.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
    print(f"\n=== QA: {out['passed']} passed, {out['failed']} failed ===")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
