#!/usr/bin/env python3
"""RateCheck static site builder.

Takes site/ + data/snapshot/benchmarks.json and writes dist/ (what GitHub Pages serves).
- Injects public config (Polar checkout / org id / preview code) from environment variables
  into dist/config.js. The Context.dev API key is NEVER read or written here.
- Fails the build if a Context.dev secret pattern appears anywhere in dist/.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
SITE = ROOT / "site"
DEFAULT_SNAPSHOT = ROOT / "data" / "snapshot" / "benchmarks.json"
DEFAULT_OUT = ROOT / "dist"

FONT_BOLD = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
FONT_REG = "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"


def env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def fmt_date(iso: str) -> str:
    try:
        d = datetime.strptime(iso[:10], "%Y-%m-%d")
        return d.strftime("%b %d, %Y").replace(" 0", " ")
    except Exception:
        return iso[:10] if iso else "—"


def build_config() -> dict:
    checkout = env("POLAR_CHECKOUT_URL")
    preview_default = "" if checkout else "RATECHECK-PREVIEW"
    preview = env("RATECHECK_PREVIEW_CODE", preview_default)
    return {
        "siteUrl": env("SITE_URL", "https://k198km-hue.github.io/ratecheck").rstrip("/"),
        "contactEmail": env("CONTACT_EMAIL", "k198km@gmail.com"),
        "freeDailyLimit": int(env("FREE_DAILY_LIMIT", "5") or 5),
        "previewCode": preview,
        "polar": {
            "checkoutUrl": checkout,
            "organizationId": env("POLAR_ORGANIZATION_ID"),
            "benefitId": env("POLAR_BENEFIT_ID"),
            "licenseValidateUrl": "https://api.polar.sh/v1/customer-portal/license-keys/validate",
        },
    }


def make_og_image(snapshot: dict, site_url: str, out_path: Path) -> None:
    meta = snapshot["meta"]
    w, h = 1200, 630
    img = Image.new("RGB", (w, h), "#070b14")
    draw = ImageDraw.Draw(img)
    # vertical gradient
    for y in range(h):
        t = y / h
        r = int(7 + 5 * t); g = int(11 + 12 * t); b = int(20 + 26 * t)
        draw.line([(0, y), (w, y)], fill=(r, g, b))
    # soft glow circles (RGBA overlay)
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for cx, cy, rad, col in [(120, 20, 360, (127, 240, 182, 46)), (1100, 80, 380, (87, 199, 255, 42))]:
        for k in range(rad, 0, -8):
            alpha = int(26 * (1 - k / rad) ** 1.5)
            od.ellipse([cx - k, cy - k, cx + k, cy + k], fill=(col[0], col[1], col[2], alpha))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(img)

    def font(path, size):
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            return ImageFont.load_default()

    f_brand = font(FONT_BOLD, 30)
    f_h1 = font(FONT_BOLD, 74)
    f_h1b = font(FONT_BOLD, 74)
    f_sub = font(FONT_REG, 27)
    f_lbl = font(FONT_BOLD, 17)
    f_val = font(FONT_BOLD, 34)

    # logo mark
    draw.rounded_rectangle([64, 56, 116, 108], radius=15, fill="#7ff0b6")
    draw.line([(78, 98), (78, 66)], fill="#06131f", width=7)
    draw.line([(78, 82), (94, 82)], fill="#06131f", width=7)
    draw.line([(94, 98), (94, 70), (108, 70)], fill="#06131f", width=7)
    draw.text((132, 64), "RateCheck", font=f_brand, fill="#eef2f8")

    draw.text((64, 168), "Live freelance", font=f_h1, fill="#eef2f8")
    draw.text((64, 250), "rate benchmarks.", font=f_h1b, fill="#7ff0b6")
    draw.text((64, 356), "Median, typical range and verified sources — for 16 roles across 5 regions.", font=f_sub, fill="#9aa6ba")

    stats = [
        ("RATE POINTS", f"{meta.get('point_count', 0):,}"),
        ("QUOTE-VERIFIED", f"{meta.get('verified_point_count', 0):,}"),
        ("SOURCES", f"{meta.get('source_count', 0):,}"),
        ("BENCHMARKS", f"{meta.get('benchmark_count', 0):,}"),
    ]
    x = 64
    for lbl, val in stats:
        draw.rounded_rectangle([x, 444, x + 252, 560], radius=18, fill=(15, 24, 42), outline="#2a3850", width=2)
        draw.text((x + 22, 464), lbl, font=f_lbl, fill="#6e7b91")
        draw.text((x + 22, 494), val, font=f_val, fill="#eef2f8")
        x += 268
    draw.text((64, 588), f"Updated {fmt_date(meta.get('generated_at', ''))} · Powered by Context.dev · {site_url.replace('https://', '')}", font=font(FONT_REG, 19), fill="#6e7b91")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "PNG", optimize=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshot", default=str(DEFAULT_SNAPSHOT))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    args = ap.parse_args()

    snap_path = Path(args.snapshot)
    out = Path(args.out)
    if not snap_path.exists():
        print(f"[build] snapshot not found: {snap_path}", file=sys.stderr)
        return 1
    snapshot = json.loads(snap_path.read_text("utf-8"))
    meta = snapshot.get("meta", {})
    if not snapshot.get("benchmarks"):
        print("[build] snapshot has no benchmarks", file=sys.stderr)
        return 1

    cfg = build_config()
    site_url = cfg["siteUrl"]

    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    tokens = {
        "__SITE_URL__": site_url,
        "__CONTACT_EMAIL__": cfg["contactEmail"],
        "__DATE__": fmt_date(meta.get("generated_at", "")),
        "__STAT_POINTS__": f"{meta.get('point_count', 0):,}",
        "__STAT_VERIFIED__": f"{meta.get('verified_point_count', 0):,}",
        "__STAT_SOURCES__": f"{meta.get('source_count', 0):,}",
        "__STAT_BENCHMARKS__": f"{meta.get('benchmark_count', 0):,}",
    }

    for src in sorted(SITE.rglob("*")):
        if src.is_dir():
            continue
        rel = src.relative_to(SITE)
        if rel.name == "config.js":
            continue
        dest = out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if src.suffix.lower() in (".html", ".xml", ".txt"):
            text = src.read_text("utf-8")
            for k, v in tokens.items():
                text = text.replace(k, v)
            dest.write_text(text, "utf-8")
        else:
            shutil.copy2(src, dest)

    # public runtime config (never contains the Context.dev key)
    (out / "config.js").write_text(
        "/* Generated by build.py — public runtime configuration only. */\n"
        "window.RATECHECK_CONFIG = " + json.dumps(cfg, ensure_ascii=False, indent=2) + ";\n",
        "utf-8",
    )

    # snapshot data
    (out / "data").mkdir(exist_ok=True)
    shutil.copy2(snap_path, out / "data" / "benchmarks.json")

    # OG image
    make_og_image(snapshot, site_url, out / "assets" / "og-image.png")

    # robots + sitemap
    (out / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {site_url}/sitemap.xml\n", "utf-8")
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    sitemap = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "".join(f"  <url><loc>{site_url}/{p}</loc><lastmod>{today}</lastmod></url>\n" for p in ["", "terms.html", "privacy.html"])
        + "</urlset>\n"
    )
    (out / "sitemap.xml").write_text(sitemap, "utf-8")

    # --- security guard: no API key / secret pattern may reach dist ---
    key = os.environ.get("CONTEXT_DEV_API_KEY", "")
    secret_patterns = [r"ctxt_[A-Za-z0-9_\-]{8,}"]
    if key:
        secret_patterns.append(re.escape(key))
    leaks = []
    for f in out.rglob("*"):
        if f.is_dir() or f.suffix.lower() in (".png", ".woff2", ".svg"):
            continue
        text = f.read_text("utf-8", errors="ignore")
        for pat in secret_patterns:
            if re.search(pat, text):
                leaks.append((str(f.relative_to(out)), pat[:12]))
    if leaks:
        print(f"[build] SECURITY FAILURE — secret-like content in dist: {leaks}", file=sys.stderr)
        return 2

    files = sum(1 for f in out.rglob("*") if f.is_file())
    size = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
    print(f"[build] dist/ ready — {files} files, {size/1024:.0f} KB · snapshot {meta.get('generated_at_kst', meta.get('generated_at'))}")
    print(f"[build] config: checkout={'set' if cfg['polar']['checkoutUrl'] else 'not set'}, preview={'set' if cfg['previewCode'] else 'off'}, org={'set' if cfg['polar']['organizationId'] else 'not set'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
