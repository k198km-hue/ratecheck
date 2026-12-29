import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pipeline.aggregate import build_benchmark, quantile, summarize  # noqa: E402
from pipeline.normalize import (  # noqa: E402
    clean_point,
    is_verified,
    norm_seniority,
    quote_score,
    region_matches,
)


def make_raw(**over):
    raw = {
        "label": "US mid-level",
        "seniority": "mid",
        "region": "United States (remote)",
        "hourly_usd": 75,
        "low_usd": 60,
        "high_usd": 90,
        "source_title": "Rate guide",
        "source_url": "https://example.com/rates",
        "quote": "Mid-level freelance developers charge $60 to $90 per hour in the United States.",
        "date_published": "2026-05-01",
    }
    raw.update(over)
    return raw


def test_quantile_linear():
    vals = [10, 20, 30, 40]
    assert quantile(vals, 0.5) == 25.0
    assert quantile(vals, 0.25) == 17.5
    assert quantile(vals, 0.75) == 32.5
    assert quantile([42], 0.5) == 42
    assert quantile([], 0.5) is None


def test_summarize():
    s = summarize([10, 20, 30, 40, 50])
    assert s["n"] == 5
    assert s["median"] == 30
    assert s["min"] == 10 and s["max"] == 50
    assert s["p25"] == 20 and s["p75"] == 40


def test_clean_point_uses_range_midpoint_when_no_single_value():
    p = clean_point(make_raw(hourly_usd=0, low_usd=60, high_usd=90))
    assert p is not None
    assert p["value"] == 75.0
    assert p["basis"] == "range"


def test_clean_point_prefers_single_median():
    p = clean_point(make_raw(hourly_usd=72, low_usd=60, high_usd=90))
    assert p["value"] == 72.0 and p["basis"] == "median"


def test_clean_point_rejects_salary_and_advice_quotes():
    salary = make_raw(quote="The average motion designer gross salary in Mexico is $394,221 or an equivalent hourly rate of $145.79.")
    assert clean_point(salary) is None
    total_pay = make_raw(quote="Levels.fyi's 2026 data puts median total pay for data analysts at $10K (Colombia)")
    assert clean_point(total_pay) is None
    floor = make_raw(quote="Your floor rate is $107/hr — never discount below it.")
    assert clean_point(floor) is None
    breakeven = make_raw(quote="Break-even rate: $47/hr")
    assert clean_point(breakeven) is None


def test_clean_point_rejects_implausible_and_bad_urls():
    assert clean_point(make_raw(hourly_usd=1)) is None
    assert clean_point(make_raw(hourly_usd=5000)) is None
    assert clean_point(make_raw(source_url="not-a-url")) is None
    assert clean_point(make_raw(quote="too short")) is None


def test_clean_point_drops_inconsistent_range():
    p = clean_point(make_raw(hourly_usd=200, low_usd=20, high_usd=40))
    assert p["low"] is None and p["high"] is None and p["value"] == 200


def test_percentile_quote_gets_all_seniority():
    p = clean_point(make_raw(seniority="senior", quote="The top tenth of 48 2D animators ask $120/hr or more."))
    assert p["seniority"] == "all"


def test_norm_seniority():
    assert norm_seniority("Junior (0-2 yrs)") == "junior"
    assert norm_seniority("mid-level") == "mid"
    assert norm_seniority("Expert") == "senior"
    assert norm_seniority("") == "all"


def test_region_matches():
    europe = {"code": "europe", "match": [r"\beurope\b", r"\bgermany\b", r"\buk\b"]}
    us = {"code": "united-states", "match": [r"\bunited states\b", r"\bsilicon valley\b"]}
    asia = {"code": "asia", "match": [r"\bindia\b", r"\basia\b"]}
    pt_de = {"region_label": "Germany"}
    assert region_matches(europe, pt_de)
    assert not region_matches(us, pt_de)
    assert not region_matches(asia, pt_de)
    assert region_matches(us, {"region_label": "United States (Silicon Valley)"})
    assert region_matches(asia, {"region_label": "India (remote)"})
    assert not region_matches(us, {"region_label": "Australia"})
    assert region_matches({"code": "global", "match": []}, pt_de)


def test_quote_score_and_verification():
    page = "# Freelance rates\nMid-level freelance developers charge $60 to $90 per hour in the United States."
    q = "Mid-level freelance developers charge $60 to $90 per hour in the United States."
    assert quote_score(q, page) >= 0.95
    assert is_verified(quote_score(q, page), True)
    invented = "Senior designers in Mars charge $999 per hour in 2031."
    assert not is_verified(quote_score(invented, page), True)
    assert not is_verified(1.0, False)


def test_build_benchmark_falls_back_when_few_verified():
    pts = [
        {"value": 50.0, "low": None, "high": None, "basis": "median", "seniority": "all", "region_label": "US",
         "source_title": "A", "source_url": "https://a.example/x", "quote": "quote a " * 4, "date_published": "",
         "label": "", "verified": True, "quote_score": 1.0},
        {"value": 70.0, "low": None, "high": None, "basis": "median", "seniority": "all", "region_label": "US",
         "source_title": "B", "source_url": "https://b.example/x", "quote": "quote b " * 4, "date_published": "",
         "label": "", "verified": False, "quote_score": 0.1},
    ]
    b = build_benchmark("x", "united-states", pts, "Summary", "2026-12-29T00:00:00Z")
    assert b["stats_basis"] == "all"
    assert b["stats"]["n"] == 2 and b["n_verified"] == 1
    assert b["stats"]["median"] == 60.0
    assert b["key"] == "x|united-states"


def test_snapshot_invariants():
    snap = json.loads((ROOT / "data" / "snapshot" / "benchmarks.json").read_text("utf-8"))
    meta = snap["meta"]
    assert meta["role_count"] == 16 and meta["region_count"] == 5
    assert len(snap["benchmarks"]) == 80
    assert meta["verified_point_count"] <= meta["point_count"]
    assert meta["source_count"] > 50
    assert "ctxt_" not in json.dumps(snap)
    for key, b in snap["benchmarks"].items():
        assert b["key"] == key
        assert b["n"] == b["stats"]["n"] == len([p for p in b["points"] if p["verified"]] if b["n_verified"] >= 3 else b["points"])
        assert b["stats_basis"] in ("verified", "all")
        for p in b["points"]:
            assert 2 <= p["value"] <= 1200
            assert p["quote"] and len(p["quote"]) >= 12
            assert p["seniority"] in ("all", "junior", "mid", "senior")
        for s in b["sources"]:
            assert s["url"].startswith("https://") or s["url"].startswith("http://")
    # every role×region combination exists
    for r in snap["roles"]:
        for rg in snap["regions"]:
            assert f"{r['slug']}|{rg['code']}" in snap["benchmarks"]
