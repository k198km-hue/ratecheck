"""Statistics and snapshot assembly for RateCheck benchmarks."""
from __future__ import annotations

import hashlib
import math
from datetime import datetime, timezone

from .normalize import point_dedupe_key, source_dedupe_key

UNIT = "USD/hour"


def quantile(sorted_values: list[float], q: float) -> float | None:
    """Linear-interpolation quantile (same method as numpy's default)."""
    n = len(sorted_values)
    if n == 0:
        return None
    if n == 1:
        return float(sorted_values[0])
    k = (n - 1) * q
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return float(sorted_values[int(k)])
    return sorted_values[f] + (sorted_values[c] - sorted_values[f]) * (k - f)


def _r(value: float | None, digits: int = 0):
    if value is None:
        return None
    return int(round(value)) if digits == 0 else round(value, digits)


def summarize(values: list[float]) -> dict:
    vals = sorted(float(v) for v in values)
    n = len(vals)
    if n == 0:
        return {"n": 0, "min": None, "p25": None, "median": None, "p75": None, "max": None, "mean": None}
    return {
        "n": n,
        "min": _r(vals[0], 1),
        "p25": _r(quantile(vals, 0.25), 1),
        "median": _r(quantile(vals, 0.5), 1),
        "p75": _r(quantile(vals, 0.75), 1),
        "max": _r(vals[-1], 1),
        "mean": _r(sum(vals) / n, 1),
    }


def point_id(role_slug: str, point: dict) -> str:
    raw = "|".join([role_slug, point["source_url"], point["quote"], str(point["value"])])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def source_id(url: str) -> str:
    return hashlib.sha1(source_dedupe_key(url).encode("utf-8")).hexdigest()[:10]


def build_benchmark(role_slug: str, region_code: str, points: list[dict], summary: str, updated_at: str) -> dict:
    """Build one benchmark entry from already validated points (deduped inside)."""
    seen = set()
    clean = []
    for p in sorted(points, key=lambda x: (x["value"], x["source_url"])):
        key = point_dedupe_key(p)
        if key in seen:
            continue
        seen.add(key)
        q = dict(p)
        q["id"] = point_id(role_slug, q)
        q["source_id"] = source_id(q["source_url"])
        clean.append(q)
    clean.sort(key=lambda x: (x["value"], x["source_url"]))

    values = [p["value"] for p in clean if p.get("verified")]
    n_verified = len(values)
    basis = "verified"
    if n_verified < 3:
        # Not enough re-verified quotes: fall back to every point that has a source URL.
        values = [p["value"] for p in clean]
        basis = "all"
    stats = summarize(values)

    seniority_out = {}
    for level in ("junior", "mid", "senior"):
        subset = [p["value"] for p in clean if p["seniority"] == level and p.get("verified")]
        if len(subset) >= 1:
            seniority_out[level] = summarize(subset)

    by_source = {}
    for p in clean:
        by_source.setdefault(p["source_id"], {
            "id": p["source_id"],
            "url": p["source_url"],
            "title": p["source_title"],
            "verified": p.get("verified", False),
            "quote_score": p.get("quote_score", 0),
        })

    return {
        "key": f"{role_slug}|{region_code}",
        "role_slug": role_slug,
        "region_code": region_code,
        "unit": UNIT,
        "n": stats["n"],
        "n_points": len(clean),
        "n_verified": n_verified,
        "stats_basis": basis,
        "n_sources": len(by_source),
        "stats": stats,
        "seniority": seniority_out,
        "summary": (summary or "").strip()[:600],
        "updated_at": updated_at,
        "sources": sorted(by_source.values(), key=lambda s: (-int(s["verified"]), s["title"])),
        "points": [
            {
                "id": p["id"],
                "seniority": p["seniority"],
                "value": p["value"],
                "low": p["low"],
                "high": p["high"],
                "basis": p["basis"],
                "region_label": p["region_label"],
                "label": p["label"],
                "source_id": p["source_id"],
                "quote": p["quote"],
                "date_published": p["date_published"],
                "verified": p.get("verified", False),
                "quote_score": p.get("quote_score", 0),
            }
            for p in clean
        ],
    }


def build_snapshot(roles: list[dict], regions: list[dict], role_region_points: dict, summaries: dict,
                   meta: dict, global_extras: dict | None = None) -> dict:
    """role_region_points: {(role_slug, region_code): [points]}"""
    updated_at = meta.get("generated_at") or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Global = union of every region's points for the role + points that match no specific region.
    global_points: dict[str, list[dict]] = {}
    for (role_slug, region_code), pts in role_region_points.items():
        global_points.setdefault(role_slug, []).extend(pts)
    for role_slug, pts in (global_extras or {}).items():
        global_points.setdefault(role_slug, []).extend(pts)

    benchmarks = {}
    for role in roles:
        slug = role["slug"]
        for region in regions:
            code = region["code"]
            if code == "global":
                pts = global_points.get(slug, [])
                summary = summaries.get(f"{slug}|global", "")
            else:
                pts = role_region_points.get((slug, code), [])
                summary = summaries.get(f"{slug}|{code}", "")
            bench = build_benchmark(slug, code, pts, summary, updated_at)
            benchmarks[bench["key"]] = bench

    role_out = [
        {
            "slug": r["slug"],
            "name": r["name"],
            "category": r.get("category", ""),
            "blurb": r.get("blurb", ""),
            "aliases": r.get("aliases", []),
        }
        for r in roles
    ]
    region_out = [
        {"code": r["code"], "name": r["name"], "short": r.get("short", r["name"])}
        for r in regions
    ]

    total_points = sum(b["n_points"] for b in benchmarks.values())
    total_verified = sum(b["n_verified"] for b in benchmarks.values())
    source_urls = set()
    for b in benchmarks.values():
        for s in b["sources"]:
            source_urls.add(source_dedupe_key(s["url"]))

    snapshot_meta = dict(meta)
    snapshot_meta.update({
        "role_count": len(role_out),
        "region_count": len(region_out),
        "benchmark_count": len(benchmarks),
        "point_count": total_points,
        "verified_point_count": total_verified,
        "source_count": len(source_urls),
    })

    return {
        "meta": snapshot_meta,
        "roles": role_out,
        "regions": region_out,
        "benchmarks": benchmarks,
    }
