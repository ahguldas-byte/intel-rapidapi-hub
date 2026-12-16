"""Async pure-JSON client for official Apple iTunes Search, Lookup, Top Charts & RSS Reviews APIs."""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

import httpx

logger = logging.getLogger(__name__)

ITUNES_SEARCH_URL = "https://itunes.apple.com/search"
ITUNES_LOOKUP_URL = "https://itunes.apple.com/lookup"

CHART_FEED_MAP = {
    "top_free": "topfreeapplications",
    "top_paid": "toppaidapplications",
    "top_grossing": "topgrossingapplications",
}

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
}


def parse_apple_app_id(raw: str | int) -> int | None:
    s = str(raw).strip()
    if s.isdigit():
        return int(s)
    m = re.search(r"/id(\d+)", s)
    if m:
        return int(m.group(1))
    m2 = re.search(r"\bid=(\d+)", s)
    if m2:
        return int(m2.group(1))
    return None


async def _get_json_retry(
    client: httpx.AsyncClient,
    url: str,
    params: dict[str, Any] | None = None,
    retries: int = 3,
) -> Any:
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            resp = await client.get(url, params=params)
            if resp.status_code in (429, 403):
                await asyncio.sleep(1.5 * (attempt + 1))
                continue
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:
            last_err = exc
            if attempt < retries - 1:
                await asyncio.sleep(0.7 * (attempt + 1))
    raise RuntimeError(f"Apple API GET failed for {url}: {last_err}")


async def search_apps(
    client: httpx.AsyncClient,
    term: str,
    country: str = "us",
    limit: int = 50,
) -> list[dict[str, Any]]:
    try:
        payload = await _get_json_retry(
            client,
            ITUNES_SEARCH_URL,
            params={
                "term": term,
                "country": country,
                "entity": "software",
                "limit": str(min(200, max(1, limit))),
            },
            retries=3,
        )
        results = payload.get("results") if isinstance(payload, dict) else []
        return [r for r in results if isinstance(r, dict) and r.get("trackId")]
    except Exception as exc:
        logger.warning("iTunes search failed for %r: %s", term, exc)
        return []


async def fetch_chart_app_ids(
    client: httpx.AsyncClient,
    chart_type: str,
    country: str = "us",
    genre_id: str = "",
    limit: int = 100,
) -> list[int]:
    feed = CHART_FEED_MAP.get(chart_type)
    if not feed:
        return []
    lim = min(200, max(10, limit))
    genre_part = f"/genre={genre_id}" if genre_id and str(genre_id).isdigit() else ""
    url = f"https://itunes.apple.com/{country}/rss/{feed}/limit={lim}{genre_part}/json"
    try:
        payload = await _get_json_retry(client, url, retries=3)
    except Exception as exc:
        logger.warning("Apple chart fetch failed (%s): %s", url, exc)
        return []

    entries = (payload.get("feed") or {}).get("entry") or []
    if isinstance(entries, dict):
        entries = [entries]
    out: list[int] = []
    for e in entries:
        if not isinstance(e, dict):
            continue
        raw_id = ((e.get("id") or {}).get("attributes") or {}).get("im:id")
        if raw_id and str(raw_id).isdigit():
            aid = int(raw_id)
            if aid not in out:
                out.append(aid)
    return out


async def lookup_apps_batch(
    client: httpx.AsyncClient,
    app_ids: list[int],
    country: str = "us",
) -> list[dict[str, Any]]:
    """Batch-lookup up to 50 iOS apps per HTTP call via official iTunes Lookup API."""
    results_out: list[dict[str, Any]] = []
    for i in range(0, len(app_ids), 50):
        chunk = app_ids[i : i + 50]
        try:
            payload = await _get_json_retry(
                client,
                ITUNES_LOOKUP_URL,
                params={"id": ",".join(str(x) for x in chunk), "country": country},
                retries=3,
            )
            for r in payload.get("results") or []:
                if isinstance(r, dict) and r.get("trackId"):
                    results_out.append(r)
        except Exception as exc:
            logger.warning("iTunes lookup batch failed: %s", exc)
    return results_out


async def fetch_rss_reviews(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    app_id: int,
    country: str = "us",
    max_pages: int = 2,
) -> list[dict[str, Any]]:
    """Fetch up to max_pages (50 reviews/page) of most recent App Store customer reviews."""
    reviews: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    pages = max(1, min(6, max_pages))

    async with sem:
        for page in range(1, pages + 1):
            url = f"https://itunes.apple.com/{country}/rss/customerreviews/page={page}/id={app_id}/sortby=mostrecent/json"
            try:
                payload = await _get_json_retry(client, url, retries=2)
            except Exception:
                break

            entries = (payload.get("feed") or {}).get("entry") or []
            if isinstance(entries, dict):
                entries = [entries]
            if not entries:
                break

            added = 0
            for e in entries:
                if not isinstance(e, dict):
                    continue
                rating_raw = (e.get("im:rating") or {}).get("label")
                if not rating_raw or not str(rating_raw).isdigit():
                    continue
                rid = str((e.get("id") or {}).get("label") or "")
                if rid and rid in seen_ids:
                    continue
                if rid:
                    seen_ids.add(rid)
                reviews.append({
                    "id": rid,
                    "rating": int(rating_raw),
                    "version": str((e.get("im:version") or {}).get("label") or "").strip(),
                    "title": str((e.get("title") or {}).get("label") or "").strip(),
                    "body": str((e.get("content") or {}).get("label") or "").strip(),
                    "author": str(((e.get("author") or {}).get("name") or {}).get("label") or "").strip(),
                    "updatedAt": str((e.get("updated") or {}).get("label") or "").strip(),
                })
                added += 1

            if added < 40:
                break

    return reviews
