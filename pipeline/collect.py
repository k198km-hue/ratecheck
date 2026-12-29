#!/usr/bin/env python3
"""RateCheck collector — pulls live freelance rate benchmarks through Context.dev.

Usage (local):
    export CONTEXT_DEV_API_KEY=...        # never commit this value
    python pipeline/collect.py            # uses cached answers when fresh enough
    python pipeline/collect.py --fresh    # always calls Context.dev
    python pipeline/collect.py --fill-under 4   # second query for thin benchmarks
    python pipeline/collect.py --roles react-developer,video-editor --regions united-states

What it does
1. For every (role, region) asks Context.dev Answer (mode=fast) for recent published
   freelance rates with a strict JSON shape (rate points + verbatim quotes + source URLs).
2. Validates and normalises every point (USD/hour, range/median, seniority, region).
3. Assigns each point to the regions its own region label belongs to (plus Worldwide).
4. Optionally re-queries thin benchmarks with a different angle (--fill-under N).
5. Re-reads every unique source page with Context.dev Scrape and verifies the quote
   actually appears on the page (quote_score). Unverified points are kept out of the
   statistics unless a benchmark would have fewer than 3 verified points.
6. Writes data/snapshot/benchmarks.json (public site data) and data/collection_log.json
   (request ids, credits used — usage evidence for the Hackmas submission).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import re
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pipeline.aggregate import build_snapshot  # noqa: E402
from pipeline.contextdev import ContextDevClient, ContextDevError  # noqa: E402
from pipeline.normalize import (  # noqa: E402
    clean_point,
    is_verified,
    point_dedupe_key,
    quote_score,
    region_matches,
    source_dedupe_key,
)

CONFIG = ROOT / "config"
SNAP_DIR = ROOT / "data" / "snapshot"
LOG_FILE = ROOT / "data" / "collection_log.json"

KST = timezone(timedelta(hours=9))

JSON_FORMAT = {
    "rate_points": [
        {
            "label": "",
            "seniority": "all",
            "region": "",
            "hourly_usd": 0,
            "low_usd": 0,
            "high_usd": 0,
            "currency_notes": "",
            "source_title": "",
            "source_url": "",
            "quote": "",
            "date_published": "",
        }
    ],
    "market_summary": "",
}

TASK_TEMPLATE = (
    "You are compiling 2026 freelance rate benchmarks for a {role} working in {region_phrase}. "
    "Search for recent (2024-2026) public sources that state what freelancers in this role charge: "
    "freelance rate guides, rate surveys, marketplace rate pages and freelance job postings with stated pay. "
    "Return up to 8 distinct rate points that describe {region_phrase}. "
    "Rules for each point: hourly_usd = the single typical, median or average hourly rate in USD when the source gives one number; "
    "low_usd and high_usd = the low and high end of the hourly range in USD when the source gives a range; "
    "convert other currencies to USD and day rates to an hourly figure (divide by 8); skip sources that only give project budgets with no hourly equivalent; "
    "seniority = junior, mid, senior or all; region = the geographic market the figure describes (e.g. 'United States (remote)', 'Germany', 'India'); "
    "source_title and source_url = the page the figure comes from; quote = a short verbatim sentence (under 240 characters) from that page that contains the figure; "
    "date_published = YYYY or YYYY-MM-DD if shown, else 'unknown'. "
    "Also return market_summary: 2-3 plain sentences describing the rate range in {region_phrase}. "
    "Never invent figures, quotes or URLs. Omit anything you cannot quote from a source. "
    "If no region-specific data exists, return an empty rate_points list."
)

ALT_TASK_TEMPLATE = (
    "Find specific published hourly rates that freelancers charge for {role} work in {region_phrase}. "
    "Prefer country-by-country rate tables, 2026 rate guides, and marketplace or survey data (Upwork, Fiverr, Contra, Freelancer, agency rate cards). "
    "Return up to 8 distinct rate points with a country or city in the region field (for example 'Germany', 'United Kingdom', 'India', 'Philippines', 'Brazil'). "
    "Rules: hourly_usd = a single typical/median/average hourly rate in USD; low_usd and high_usd = the ends of an hourly range in USD; "
    "convert other currencies to USD and day rates to hourly (divide by 8); skip project-only budgets; seniority = junior, mid, senior or all; "
    "source_title and source_url = the page; quote = a short verbatim sentence (under 240 characters) from that page that contains the figure; "
    "date_published = YYYY or YYYY-MM-DD if shown, else 'unknown'. Also return market_summary in 2-3 sentences. "
    "Never invent figures, quotes or URLs. Omit anything you cannot quote. If nothing region-specific exists, return an empty rate_points list."
)


def load_yaml(name: str):
    with open(CONFIG / name, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def parse_json_content(body: dict) -> dict:
    jc = body.get("json_content")
    if isinstance(jc, dict):
        return jc
    if isinstance(jc, str):
        text = jc.strip()
        text = re.sub(r"^```(?:json)?", "", text).strip()
        text = re.sub(r"```$", "", text).strip()
        try:
            parsed = json.loads(text)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def ask(client: ContextDevClient, task: str, lock: threading.Lock, label: str) -> dict:
    try:
        res = client.answer(task, JSON_FORMAT, mode="fast", timeout_ms=50000)
    except ContextDevError as exc:
        with lock:
            print(f"[collect] FAIL {label}: {exc}", flush=True)
        return {"key": label, "error": str(exc)}
    body = res["body"] or {}
    meta = res["meta"]
    jc = parse_json_content(body)
    raw_points = jc.get("rate_points") if isinstance(jc, dict) else None
    if not isinstance(raw_points, list):
        raw_points = []
    with lock:
        print(
            f"[collect] {label}: {len(raw_points)} raw points, credits={meta.get('credits_used')}, "
            f"{'cache' if meta.get('cached') else 'api'}, sources={len(body.get('sources') or [])}",
            flush=True,
        )
    return {
        "key": label,
        "raw_points": raw_points,
        "summary": str(jc.get("market_summary") or "") if isinstance(jc, dict) else "",
        "sources": body.get("sources") or [],
        "request_id": body.get("request_id") or meta.get("request_id"),
        "credits_used": meta.get("credits_used", 0),
        "cached": bool(meta.get("cached")),
        "fetched_at": meta.get("fetched_at"),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fresh", action="store_true", help="ignore the on-disk answer cache")
    ap.add_argument("--roles", default="", help="comma separated role slugs (default: all)")
    ap.add_argument("--regions", default="", help="comma separated region codes (default: all)")
    ap.add_argument("--fill-under", type=int, default=0, help="re-query benchmarks with fewer than N points")
    ap.add_argument("--skip-verify", action="store_true", help="skip quote verification scrapes")
    ap.add_argument("--workers", type=int, default=2, help="parallel requests (Free plan allows 2 concurrent)")
    args = ap.parse_args()

    all_roles = load_yaml("roles.yml")["roles"]
    all_regions = load_yaml("regions.yml")["regions"]
    roles = all_roles
    regions = all_regions
    if args.roles:
        wanted = {s.strip() for s in args.roles.split(",") if s.strip()}
        roles = [r for r in roles if r["slug"] in wanted]
    if args.regions:
        wanted = {s.strip() for s in args.regions.split(",") if s.strip()}
        regions = [r for r in regions if r["code"] in wanted]
    specific_region_defs = [r for r in all_regions if r["code"] != "global"]
    region_by_code = {r["code"]: r for r in all_regions}

    client = ContextDevClient(use_cache=not args.fresh)
    lock = threading.Lock()
    started = time.time()
    workers = max(1, min(args.workers, 4))

    print(f"[collect] {len(roles)} roles x {len(regions)} regions = {len(roles) * len(regions)} Context.dev Answer requests", flush=True)

    role_region_points: dict[tuple[str, str], list[dict]] = {}
    global_extras: dict[str, list[dict]] = {}
    summaries: dict[str, str] = {}
    dropped = 0
    accepted = 0
    all_answer_results: list[dict] = []
    alt_jobs_run = 0

    def ingest(results: list[dict]) -> None:
        nonlocal dropped, accepted
        for res in results:
            if "error" in res:
                continue
            role_slug, region_code = res["key"].split("|")
            if len(res.get("summary", "").strip()) > 20:
                existing = summaries.get(res["key"], "")
                if not existing or len(res["summary"]) > len(existing):
                    summaries[res["key"]] = res["summary"].strip()
            for raw in res["raw_points"]:
                pt = clean_point(raw)
                if pt is None:
                    dropped += 1
                    continue
                pt["role_slug"] = role_slug
                pt["collected_from"] = res["key"]
                accepted += 1
                matched_any = False
                for rd in specific_region_defs:
                    if region_matches(rd, pt):
                        role_region_points.setdefault((role_slug, rd["code"]), []).append(pt)
                        matched_any = True
                if not matched_any:
                    global_extras.setdefault(role_slug, []).append(pt)

    # ---- pass 1: one Answer per (role, region) ----
    jobs = []
    for role in roles:
        for region in regions:
            key = f"{role['slug']}|{region['code']}"
            task = TASK_TEMPLATE.format(role=role["query"], region_phrase=region["query_phrase"])
            jobs.append((key, task))

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda j: ask(client, j[1], lock, j[0]), jobs))
    all_answer_results.extend(results)
    ingest(results)
    print(f"[collect] pass 1 cleaned points: accepted={accepted}, dropped={dropped}", flush=True)

    # ---- pass 2: enrich thin benchmarks with a differently phrased query ----
    if args.fill_under > 0:
        thin = []
        for role in roles:
            for region in regions:
                if region["code"] == "global":
                    continue
                pts = role_region_points.get((role["slug"], region["code"]), [])
                unique_n = len({point_dedupe_key(p) for p in pts})
                if unique_n < args.fill_under:
                    thin.append((role, region, unique_n))
        if thin:
            print(f"[collect] pass 2: {len(thin)} thin benchmarks (< {args.fill_under} points) -> alternate query", flush=True)
            alt_jobs = []
            for role, region, n in thin:
                key = f"{role['slug']}|{region['code']}"
                task = ALT_TASK_TEMPLATE.format(role=role["query"], region_phrase=region["query_phrase"])
                alt_jobs.append((key, task))
            with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
                alt_results = list(pool.map(lambda j: ask(client, j[1], lock, j[0]), alt_jobs))
            alt_jobs_run = len(alt_jobs)
            all_answer_results.extend(alt_results)
            ingested_before = accepted
            # Only accept alt points that match the target region (or a specific region) via normal routing.
            ingest(alt_results)
            print(f"[collect] pass 2 added {accepted - ingested_before} raw points", flush=True)

    # ---- verify quotes against the real source pages ----
    verify_map: dict[str, dict] = {}
    if not args.skip_verify:
        unique_urls = {}
        for pts in list(role_region_points.values()) + list(global_extras.values()):
            for p in pts:
                unique_urls.setdefault(source_dedupe_key(p["source_url"]), p["source_url"])
        print(f"[collect] verifying {len(unique_urls)} unique source pages via Context.dev Scrape", flush=True)

        def run_scrape(item):
            skey, url = item
            try:
                res = client.scrape(url)
                md_block = res["body"].get("markdown") or {}
                md = md_block.get("data") or ""
                ok = bool(md) and bool(md_block.get("success"))
                return skey, {"url": url, "ok": ok, "markdown": md, "credits": res["meta"].get("credits_used", 0),
                              "cached": res["meta"].get("cached"), "fetched_at": res["meta"].get("fetched_at")}
            except ContextDevError as exc:
                return skey, {"url": url, "ok": False, "markdown": "", "error": str(exc), "credits": 0, "cached": False}

        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            for skey, v in pool.map(run_scrape, list(unique_urls.items())):
                verify_map[skey] = v
        ok_count = sum(1 for v in verify_map.values() if v["ok"])
        print(f"[collect] scraped pages: {ok_count}/{len(verify_map)} ok", flush=True)

        for bucket in (role_region_points, global_extras):
            for pts in bucket.values():
                for p in pts:
                    v = verify_map.get(source_dedupe_key(p["source_url"]))
                    if v and v.get("ok"):
                        score = quote_score(p["quote"], v["markdown"])
                        p["quote_score"] = score
                        p["verified"] = is_verified(score, True)
                        p["source_fetched_at"] = v.get("fetched_at")
                    else:
                        p["quote_score"] = 0.0
                        p["verified"] = False
    else:
        for bucket in (role_region_points, global_extras):
            for pts in bucket.values():
                for p in pts:
                    p["verified"] = True
                    p["quote_score"] = 1.0

    # ---- build snapshot ----
    now = datetime.now(timezone.utc)
    usage = None
    try:
        u = client.usage()
        usage = u["body"]
    except ContextDevError as exc:
        print(f"[collect] usage check failed: {exc}", flush=True)

    meta = {
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "generated_at_kst": now.astimezone(KST).strftime("%Y-%m-%d %H:%M KST"),
        "provider": "Context.dev API v1 (POST /web/answers fast + POST /web/scrape quote verification)",
        "method_version": "1.0",
        "roles_requested": [r["slug"] for r in roles],
        "regions_requested": [r["code"] for r in regions],
        "credits_remaining": (usage or {}).get("credits_remaining"),
        "run_requests": client.requests,
        "run_cache_hits": client.cache_hits,
        "run_credits_used": round(client.credits_used, 1),
        "run_seconds": round(time.time() - started, 1),
        "answer_queries": len(jobs) + alt_jobs_run,
    }
    snapshot = build_snapshot(all_roles, all_regions, role_region_points, summaries, meta, global_extras=global_extras)
    requested_role_set = {r["slug"] for r in roles}
    requested_region_set = {r["code"] for r in regions}
    # Blank out benchmarks outside a partial selection so a dev run cannot publish stale halves.
    if args.roles or args.regions:
        for b in snapshot["benchmarks"].values():
            if b["role_slug"] not in requested_role_set or (b["region_code"] != "global" and b["region_code"] not in requested_region_set):
                b["points"] = []
                b["sources"] = []
                b["stats"] = {"n": 0, "min": None, "p25": None, "median": None, "p75": None, "max": None, "mean": None}
                b["n"] = b["n_points"] = b["n_verified"] = b["n_sources"] = 0
        snapshot["meta"]["partial"] = True

    partial = bool(args.roles or args.regions)
    out_dir = SNAP_DIR / "partial" if partial else SNAP_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    snapshot_file = out_dir / "benchmarks.json"
    snapshot_file.write_text(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")), "utf-8")

    # ---- collection log (usage evidence, no secrets) ----
    log = {"runs": []}
    if LOG_FILE.exists():
        try:
            log = json.loads(LOG_FILE.read_text("utf-8"))
        except json.JSONDecodeError:
            log = {"runs": []}
    run_entry = {
        "run_at": meta["generated_at"],
        "run_at_kst": meta["generated_at_kst"],
        "roles": meta["roles_requested"],
        "regions": meta["regions_requested"],
        "answer_requests": len(jobs) + alt_jobs_run,
        "scrape_requests": len(verify_map),
        "requests_sent": client.requests,
        "cache_hits": client.cache_hits,
        "credits_used": round(client.credits_used, 1),
        "credits_remaining": meta["credits_remaining"],
        "seconds": meta["run_seconds"],
        "partial": partial,
        "request_ids": [r.get("request_id") for r in all_answer_results if r.get("request_id")][:120],
        "result": {
            "benchmarks": snapshot["meta"]["benchmark_count"],
            "points": snapshot["meta"]["point_count"],
            "verified_points": snapshot["meta"]["verified_point_count"],
            "sources": snapshot["meta"]["source_count"],
        },
    }
    # Do not bloat the log with request ids from cache-hit re-assembly runs.
    if run_entry["requests_sent"] == 0:
        run_entry["request_ids"] = []
    log["runs"].append(run_entry)
    log["runs"] = log["runs"][-40:]
    LOG_FILE.write_text(json.dumps(log, ensure_ascii=False, indent=1), "utf-8")

    m = snapshot["meta"]
    print(
        f"[collect] DONE in {m['run_seconds']}s — benchmarks={m['benchmark_count']} points={m['point_count']} "
        f"verified={m['verified_point_count']} sources={m['source_count']} credits_used={m['run_credits_used']} "
        f"remaining={(usage or {}).get('credits_remaining')}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
