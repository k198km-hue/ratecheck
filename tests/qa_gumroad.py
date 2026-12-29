#!/usr/bin/env python3
"""RateCheck site QA after the $19 Gumroad Purchase Guide upgrade (desktop 1440x900 + mobile 390x844)."""
import functools, http.server, json, os, socketserver, sys, threading
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
SHOTS = ROOT / "qa" / "shots_gumroad"
SHOTS.mkdir(parents=True, exist_ok=True)
CHECKOUT = "https://krypton756.gumroad.com/l/ratecheck-pro?wanted=true"
res = {"checks": [], "console_errors": []}


def check(name, cond, detail=""):
    res["checks"].append({"name": name, "ok": bool(cond), "detail": str(detail)[:300]})
    print(("PASS " if cond else "FAIL ") + name + (" — " + str(detail) if detail else ""))


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def serve(directory):
    handler = functools.partial(Quiet, directory=str(directory))
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    httpd.daemon_threads = True
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, port


def run(p, base, label, viewport, mobile=False):
    b = p.chromium.launch()
    ctx = b.new_context(viewport=viewport, device_scale_factor=2 if mobile else 1, is_mobile=mobile, has_touch=mobile)
    page = ctx.new_page()
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append("pageerror: " + str(e)))
    page.goto(base + "/", wait_until="load")
    page.wait_for_timeout(700)

    check(f"{label}: title", "RateCheck" in page.title(), page.title())
    check(f"{label}: loaded data (stat points)", page.inner_text("#stat-points").strip() not in ("", "__STAT_POINTS__"), page.inner_text("#stat-points"))
    check(f"{label}: no console errors on load", len(errors) == 0, errors[:3])
    ov = page.evaluate("() => ({sw: document.documentElement.scrollWidth, iw: window.innerWidth})")
    check(f"{label}: no horizontal overflow", ov["sw"] <= ov["iw"] + 1, ov)

    # no stale $9 anywhere on the page
    import re as _re
    html = page.content()
    body_txt = page.inner_text("body")
    stale9 = _re.search(r"\$9(?!\d)", body_txt) is not None
    check(f"{label}: no stale $9 / Unlock Pro / Polar text", (not stale9) and ("Unlock Pro" not in html) and ("Polar" not in html), body_txt[:80])

    # nav button + hero promo
    navtxt = page.inner_text("#nav-pro")
    check(f"{label}: nav button shows RateCheck Pro · $19", "RateCheck Pro" in navtxt and "$19" in navtxt, navtxt)
    check(f"{label}: hero pro bar visible", page.locator("#hero-pro").is_visible())
    check(f"{label}: hero pro button shows $19", "$19" in page.inner_text("#hero-pro-btn"), page.inner_text("#hero-pro-btn"))

    # open modal from nav button
    page.click("#nav-pro")
    page.wait_for_timeout(250)
    check(f"{label}: purchase guide modal opens", page.locator("#upgrade-modal").is_visible())
    href = page.get_attribute("#checkout-link", "href")
    check(f"{label}: modal checkout = ?wanted=true", href == CHECKOUT, href)
    check(f"{label}: modal checkout target _blank", page.get_attribute("#checkout-link", "target") == "_blank")
    mtxt = page.inner_text("#upgrade-modal").lower()
    check(f"{label}: modal shows Purchase guide + $19", "purchase guide" in mtxt and "$19" in mtxt)
    page.screenshot(path=str(SHOTS / f"{label}_modal.png"))
    page.keyboard.press("Escape")
    page.wait_for_timeout(150)
    check(f"{label}: modal closes with Escape", page.locator("#upgrade-modal").is_hidden())

    # pricing section
    page.evaluate("document.querySelector('#pricing').scrollIntoView()")
    page.wait_for_timeout(200)
    ptxt = page.inner_text("#pricing")
    check(f"{label}: pricing shows $19 one-time", "$19" in ptxt)
    check(f"{label}: pricing pro CTA visible", page.locator("#pro-cta").is_visible())
    page.click("#pro-cta")
    page.wait_for_timeout(200)
    check(f"{label}: pricing CTA opens purchase guide", page.locator("#upgrade-modal").is_visible())
    page.click("#upgrade-modal .modal-close")
    page.wait_for_timeout(150)

    # hero pro button opens modal
    page.evaluate("window.scrollTo(0,0)")
    page.click("#hero-pro-btn")
    page.wait_for_timeout(200)
    check(f"{label}: hero buy button opens modal", page.locator("#upgrade-modal").is_visible())
    page.keyboard.press("Escape"); page.wait_for_timeout(120)

    # mobile sticky buy bar (visible only ≤860px)
    if mobile:
        check(f"{label}: mobile buy bar visible", page.locator(".buybar").is_visible())
    else:
        check(f"{label}: mobile buy bar hidden on desktop", not page.locator(".buybar").is_visible())

    # search → result view, fully open (no gate)
    page.fill("#role-input", "React developer")
    page.click("#search-submit")
    page.wait_for_timeout(700)
    body = page.inner_text("body")
    check(f"{label}: result view shows React rates", "React Developer rates" in body, body[:80])
    check(f"{label}: no lock overlays (free open tool)", page.locator(".lock-overlay").count() == 0, page.locator(".lock-overlay").count())
    check(f"{label}: all sources visible w/ quotes", page.locator("#sources .source-item").count() > 0 and page.locator("#sources .source-quote").count() > 0)
    check(f"{label}: compare select present", page.locator("#compare-select").count() == 1)
    check(f"{label}: CSV export button enabled", page.inner_text("#btn-csv").strip() == "Export CSV", page.inner_text("#btn-csv"))
    check(f"{label}: report button = Download PDF report", "Download PDF report" in page.inner_text("#btn-report"), page.inner_text("#btn-report"))
    check(f"{label}: usage note says free live tool", "Free live tool" in page.inner_text(".action-bar"), page.inner_text(".action-bar")[:120])
    ov2 = page.evaluate("() => ({sw: document.documentElement.scrollWidth, iw: window.innerWidth})")
    check(f"{label}: no horizontal overflow on result view", ov2["sw"] <= ov2["iw"] + 1, ov2)
    page.screenshot(path=str(SHOTS / f"{label}_result.png"))

    # PDF report opens free (new tab)
    with ctx.expect_page() as pinfo:
        page.click("#btn-report")
    rp = pinfo.value
    rp.wait_for_load_state("load"); rp.wait_for_timeout(800)
    rep_ok = rp.locator("#report-sheet").is_visible() and rp.locator("#report-lock").is_hidden()
    check(f"{label}: PDF report renders free without license", rep_ok, rp.title())
    rp.close()

    res["console_errors"] += [f"{label}: {e}" for e in errors]
    check(f"{label}: 0 console errors total", len(errors) == 0, errors[:3])
    ctx.close(); b.close()


httpd, port = serve(DIST)
base = f"http://127.0.0.1:{port}"
print("serving", base)
with sync_playwright() as p:
    run(p, base, "desktop", {"width": 1440, "height": 900}, False)
    run(p, base, "mobile", {"width": 390, "height": 844}, True)

fails = [c for c in res["checks"] if not c["ok"]]
res["summary"] = {"total": len(res["checks"]), "passed": len(res["checks"]) - len(fails), "failed": len(fails)}
(ROOT / "qa" / "qa_gumroad_result.json").write_text(json.dumps(res, indent=2, ensure_ascii=False))
print("\nSUMMARY:", res["summary"])
sys.exit(0 if not fails else 1)
