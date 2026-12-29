"""Normalisation, validation and quote verification for extracted rate points."""
from __future__ import annotations

import html
import re
import unicodedata

SENIORITY_MAP = {
    "junior": ("junior", "entry", "beginner", "entry-level", "entry level", "low", "novice"),
    "mid": ("mid", "mid-level", "mid level", "midlevel", "intermediate", "average", "median"),
    "senior": ("senior", "expert", "lead", "advanced", "specialist", "high-level", "principal"),
}

MIN_HOURLY_USD = 2.0
MAX_HOURLY_USD = 1200.0
MAX_QUOTE_LEN = 400

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were", "have", "has",
    "per", "hour", "hourly", "rate", "rates", "you", "your", "can", "will", "not", "but",
    "their", "they", "them", "who", "what", "when", "where", "which", "into", "than", "then",
    "about", "over", "under", "more", "most", "some", "such", "also", "been", "being", "its",
}


def strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def norm_text(text: str) -> str:
    text = html.unescape(str(text or ""))
    text = text.replace("\u00a0", " ").replace("\u2009", " ").replace("\u202f", " ")
    text = strip_accents(text).lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def norm_seniority(value: str | None) -> str:
    v = norm_text(value or "")
    if not v:
        return "all"
    if any(k in v for k in ("junior", "entry", "beginner", "novice")):
        return "junior"
    if "senior" in v or "expert" in v or "lead" in v or "principal" in v:
        return "senior"
    if any(k in v for k in ("mid", "intermediate", "average")):
        return "mid"
    return "all"


def to_number(value) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        num = float(value)
    else:
        s = str(value).replace(",", "").strip()
        m = re.search(r"-?\d+(?:\.\d+)?", s)
        if not m:
            return None
        num = float(m.group(0))
    if num != num:  # NaN
        return None
    return num


def clean_point(raw: dict) -> dict | None:
    """Turn one raw extracted point into a validated rate point or None."""
    if not isinstance(raw, dict):
        return None
    hourly = to_number(raw.get("hourly_usd"))
    low = to_number(raw.get("low_usd"))
    high = to_number(raw.get("high_usd"))

    if low is not None and high is not None and low > high:
        low, high = high, low

    if hourly is not None and hourly <= 0:
        hourly = None
    if low is not None and low <= 0:
        low = None
    if high is not None and high <= 0:
        high = None

    if hourly is None and low is not None and high is not None:
        value = (low + high) / 2.0
    elif hourly is not None:
        value = hourly
    elif low is not None:
        value = low
    elif high is not None:
        value = high
    else:
        return None

    if value < MIN_HOURLY_USD or value > MAX_HOURLY_USD:
        return None
    for bound in (low, high):
        if bound is not None and (bound < MIN_HOURLY_USD or bound > MAX_HOURLY_USD):
            low = high = None
            break

    # A range that does not contain its stated median is inconsistent; drop the range.
    if low is not None and high is not None and not (low * 0.85 <= value <= high * 1.15):
        low = high = None

    url = str(raw.get("source_url") or "").strip()
    if not re.match(r"^https?://", url):
        return None
    quote = str(raw.get("quote") or "").strip()
    quote = re.sub(r"\s+", " ", quote)[:MAX_QUOTE_LEN]
    if len(quote) < 12:
        return None

    title = re.sub(r"\s+", " ", str(raw.get("source_title") or "")).strip()[:160]
    region_label = re.sub(r"\s+", " ", str(raw.get("region") or "")).strip()[:80]
    label = re.sub(r"\s+", " ", str(raw.get("label") or "")).strip()[:120]
    date_published = str(raw.get("date_published") or "").strip()
    if not re.match(r"^\d{4}(-\d{2}(-\d{2})?)?$", date_published):
        date_published = ""

    # --- relevance rules -------------------------------------------------
    qlow = quote.lower()
    # Employment salaries (annual pay, gross salary, take-home, Levels.fyi-style totals) are
    # not freelance rates: drop them even when the page helpfully shows an hourly equivalent.
    if re.search(r"gross salary|\bsalary\b|total pay|levels\.fyi|take[- ]home|annual pay|per year|/yr\b|average .*salary", qlow):
        return None
    # Advice-style derived numbers (floor rate, break-even rate) are calculations, not market rates.
    if re.search(r"break[- ]even rate|floor rate|never discount|minimum viable rate", qlow):
        return None

    seniority = norm_seniority(raw.get("seniority"))
    # Percentile statements ("cheapest tenth", "top 10%") are distribution ends, not seniority levels.
    if re.search(r"\btenth\b|percentile|top \d+\s?%|cheapest", qlow):
        seniority = "all"

    return {
        "label": label,
        "seniority": seniority,
        "region_label": region_label,
        "value": round(value, 2),
        "low": round(low, 2) if low is not None else None,
        "high": round(high, 2) if high is not None else None,
        "basis": "median" if hourly is not None else ("range" if low is not None and high is not None else "single"),
        "source_title": title,
        "source_url": url,
        "quote": quote,
        "date_published": date_published,
    }


def point_dedupe_key(point: dict) -> tuple:
    return (
        point["source_url"].split("#")[0].rstrip("/").lower(),
        point["seniority"],
        norm_text(point.get("region_label", "")),
        round(point["value"], 1),
        round(point.get("low") or 0, 1),
        round(point.get("high") or 0, 1),
    )


def source_dedupe_key(url: str) -> str:
    u = url.strip().split("#")[0].rstrip("/").lower()
    u = re.sub(r"^https?://(www\.)?", "", u)
    u = u.replace("http://", "").replace("https://", "")
    return u


def region_matches(region: dict, point: dict) -> bool:
    """Does a point's region label belong to the requested region?"""
    if region["code"] == "global":
        return True
    label = norm_text(point.get("region_label", ""))
    if not label:
        return False
    text = f" {label} "
    for pattern in region.get("match", []):
        if re.search(pattern, text):
            return True
    return False


# -- quote verification -----------------------------------------------------
def _tokens(text: str) -> list[str]:
    return [t for t in norm_text(text).split() if len(t) >= 3 and t not in _STOPWORDS]


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:\.\d+)?", str(text or "")))


def quote_score(quote: str, page_markdown: str) -> float:
    """Fraction of a quote's significant tokens found (in order-agnostic bag) on the page."""
    page = norm_text(page_markdown)
    if not page or not quote:
        return 0.0
    page_tokens = set(page.split())
    q_tokens = _tokens(quote)
    if not q_tokens:
        return 0.0
    hit = sum(1 for t in q_tokens if t in page_tokens)
    coverage = hit / len(q_tokens)
    # Numbers in the quote must also appear on the page (catches invented figures).
    q_nums = [n for n in _numbers(quote) if len(n) >= 2]
    if q_nums:
        page_nums = page
        num_hit = sum(1 for n in q_nums if re.search(rf"(?<!\d){re.escape(n)}(?!\d)", page_nums))
        num_ratio = num_hit / len(q_nums)
        coverage = coverage * (0.6 + 0.4 * num_ratio) if num_ratio < 1 else coverage
    return round(min(coverage, 1.0), 3)


def is_verified(score: float, page_ok: bool) -> bool:
    return bool(page_ok) and score >= 0.62
