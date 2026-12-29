"""Context.dev API client for RateCheck.

The API key is read from the CONTEXT_DEV_API_KEY environment variable only.
It is never logged, never written to disk, and never sent to the browser.
Raw API responses are cached under data/raw/ (git-ignored) so that re-running a
build does not spend credits twice.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE_URL = "https://api.context.dev/v1"
ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"


class ContextDevError(RuntimeError):
    """A Context.dev request failed. Messages never include the API key."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _cache_name(path: str, payload: dict, suffix: str) -> str:
    canonical = json.dumps({"path": path, "payload": payload}, sort_keys=True, ensure_ascii=False)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]
    return f"{path.strip('/').replace('/', '_')}_{digest}.{suffix}"


class ContextDevClient:
    def __init__(
        self,
        api_key: str | None = None,
        raw_dir: Path | str | None = None,
        use_cache: bool = True,
        cache_max_age_hours: float = 72.0,
        max_retries: int = 3,
    ) -> None:
        self._api_key = api_key or os.environ.get("CONTEXT_DEV_API_KEY", "")
        if not self._api_key:
            raise ContextDevError(
                "CONTEXT_DEV_API_KEY is not set. Add it as a repository secret (GitHub Actions) "
                "or export it locally before running the collector."
            )
        self.raw_dir = Path(raw_dir or RAW_DIR)
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self.use_cache = use_cache
        self.cache_max_age_hours = cache_max_age_hours
        self.max_retries = max_retries
        self.credits_used = 0.0
        self.requests = 0
        self.cache_hits = 0

    # -- low level ---------------------------------------------------------
    def _request(self, method: str, path: str, payload: dict | None, timeout: float) -> tuple[dict, dict]:
        url = BASE_URL + path
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": "application/json",
            "User-Agent": "ratecheck-collector/1.0 (+https://github.com/k198km-hue/ratecheck)",
        }
        if data is not None:
            headers["Content-Type"] = "application/json"
        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            req = urllib.request.Request(url, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                    meta = {
                        "status": resp.status,
                        "credits_used": float(resp.headers.get("X-Credits-Used") or 0),
                        "credits_remaining": resp.headers.get("X-Credits-Remaining"),
                        "request_id": resp.headers.get("X-Request-Id") or body.get("request_id"),
                    }
                    return body, meta
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:300]
                if exc.code in (429, 408) or 500 <= exc.code < 600:
                    wait = float(exc.headers.get("Retry-After") or (2 ** (attempt + 1)))
                    last_error = ContextDevError(f"HTTP {exc.code} on {path}: {detail}")
                    if attempt < self.max_retries:
                        time.sleep(min(wait, 20))
                        continue
                raise ContextDevError(f"HTTP {exc.code} on {path}: {detail}") from None
            except (urllib.error.URLError, TimeoutError) as exc:
                last_error = exc
                if attempt < self.max_retries:
                    time.sleep(2 ** (attempt + 1))
                    continue
                raise ContextDevError(f"Network error on {path}: {exc}") from None
        raise ContextDevError(str(last_error))

    def call(self, method: str, path: str, payload: dict | None = None, timeout: float = 90.0) -> dict:
        """POST/GET a Context.dev endpoint with an on-disk response cache."""
        cache_file = None
        meta_file = None
        if method == "POST" and payload is not None:
            name = _cache_name(path, payload, "json")
            cache_file = self.raw_dir / name
            meta_file = self.raw_dir / name.replace(".json", ".meta.json")
        elif method == "GET":
            name = _cache_name(path, {}, "json")
            cache_file = self.raw_dir / name
            meta_file = self.raw_dir / name.replace(".json", ".meta.json")

        if self.use_cache and cache_file and cache_file.exists() and meta_file and meta_file.exists():
            meta = json.loads(meta_file.read_text("utf-8"))
            age_h = (time.time() - meta.get("fetched_epoch", 0)) / 3600.0
            if age_h <= self.cache_max_age_hours:
                self.cache_hits += 1
                meta["cached"] = True
                return {"body": json.loads(cache_file.read_text("utf-8")), "meta": meta}

        body, meta = self._request(method, path, payload, timeout)
        meta = dict(meta)
        meta["fetched_at"] = _utc_now()
        meta["fetched_epoch"] = time.time()
        meta["path"] = path
        meta["cached"] = False
        self.credits_used += meta.get("credits_used", 0)
        self.requests += 1
        if cache_file:
            cache_file.write_text(json.dumps(body, ensure_ascii=False), "utf-8")
            meta_file.write_text(json.dumps(meta, ensure_ascii=False), "utf-8")
        return {"body": body, "meta": meta}

    # -- endpoints used by RateCheck --------------------------------------
    def answer(self, task: str, json_format: dict, mode: str = "fast", timeout_ms: int = 50000) -> dict:
        payload = {
            "mode": mode,
            "task": task,
            "json_format": json_format,
            "timeoutOpts": {"milliseconds": timeout_ms, "behavior": "return-partial"},
            "tags": ["ratecheck", mode],
        }
        return self.call("POST", "/web/answers", payload, timeout=timeout_ms / 1000.0 + 20)

    def search(self, query: str, limit: int = 10, highlights: bool = True) -> dict:
        payload = {"query": query, "limit": limit}
        if highlights:
            payload["index"] = {"id": "web", "highlights": {"maxCharacters": 220}}
        return self.call("POST", "/search", payload, timeout=40.0)

    def scrape(self, url: str) -> dict:
        payload = {
            "url": url,
            "formats": {"markdown": True},
            "sharedParams": {"mainContentOnly": True},
        }
        return self.call("POST", "/web/scrape", payload, timeout=60.0)

    def usage(self) -> dict:
        body, meta = self._request("GET", "/org/usage", None, 30.0)
        return {"body": body, "meta": meta}
