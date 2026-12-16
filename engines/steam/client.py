"""Official Steam 2026 JSON WebAPI & Store API async client (zero headless browser)."""

from __future__ import annotations

import asyncio
import html
import logging
import re
from typing import Any

import httpx

logger = logging.getLogger(__name__)

STEAM_SEARCH_RESULTS_URL = "https://store.steampowered.com/search/results/"
STEAM_FEATURED_CATS_URL = "https://store.steampowered.com/api/featuredcategories"
STEAM_APP_DETAILS_URL = "https://store.steampowered.com/api/appdetails"
STEAM_CURRENT_PLAYERS_URL = "https://api.steampowered.com/ISteamUserStats/GetNumberOfCurrentPlayers/v1/"
STEAM_USER_REVIEWS_URL = "https://api.steampowered.com/IUserReviewsService/GetAppReviews/v1/"

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
}


def parse_app_id(raw: str | int) -> int | None:
    s = str(raw).strip()
    if s.isdigit():
        return int(s)
    m = re.search(r"/app/(\d+)", s)
    if m:
        return int(m.group(1))
    return None


def parse_supported_languages(raw_html: str) -> list[str]:
    if not raw_html:
        return []
    # Strip the "*languages with full audio support" footnote after <br>
    main_part = re.split(r"<br\s*/?>", raw_html, maxsplit=1, flags=re.IGNORECASE)[0]
    cleaned = re.sub(r"<[^>]+>", "", main_part)
    cleaned = html.unescape(cleaned).replace("*", "")
    langs: list[str] = []
    for part in cleaned.split(","):
        name = part.strip()
        if name and name not in langs:
            langs.append(name)
    return langs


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
            if resp.status_code == 429:
                wait_s = 2.0 * (attempt + 1)
                logger.warning("Steam 429 on %s, retrying in %.1fs...", url, wait_s)
                await asyncio.sleep(wait_s)
                continue
            if resp.status_code == 403 and attempt < retries - 1:
                await asyncio.sleep(1.5 * (attempt + 1))
                continue
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:
            last_err = exc
            if attempt < retries - 1:
                await asyncio.sleep(0.8 * (attempt + 1))
    raise RuntimeError(f"Steam GET failed for {url}: {last_err}")


async def discover_from_search(
    client: httpx.AsyncClient,
    term: str,
    limit: int = 25,
    cc: str = "us",
) -> list[int]:
    """Paginated Steam store search returning real game App IDs (category1=998 filters to games)."""
    found: list[int] = []
    seen: set[int] = set()
    start = 0
    page_size = min(50, max(25, limit))

    while len(found) < limit and start < 400:
        params = {
            "query": "",
            "start": str(start),
            "count": str(page_size),
            "term": term,
            "category1": "998",  # Games only (excludes DLC/soundtracks/bundles)
            "cc": cc,
            "l": "english",
            "infinite": "1",
        }
        try:
            payload = await _get_json_retry(client, STEAM_SEARCH_RESULTS_URL, params=params, retries=2)
        except Exception as exc:
            logger.warning("Search failed for %r at start=%d: %s", term, start, exc)
            break

        results_html = str(payload.get("results_html") or "")
        if not results_html:
            break

        # Extract primary appid from each search result row
        matches = re.findall(r'data-ds-appid="(\d+)"', results_html)
        if not matches:
            break
        added = 0
        for m in matches:
            aid = int(m)
            if aid not in seen:
                seen.add(aid)
                found.append(aid)
                added += 1
                if len(found) >= limit:
                    break
        if added == 0:
            break
        start += page_size
    return found


async def discover_from_chart(
    client: httpx.AsyncClient,
    chart_type: str,
    cc: str = "us",
) -> list[int]:
    if not chart_type or chart_type == "none":
        return []
    try:
        payload = await _get_json_retry(
            client,
            STEAM_FEATURED_CATS_URL,
            params={"cc": cc, "l": "english"},
            retries=2,
        )
    except Exception as exc:
        logger.warning("Featured chart %s failed: %s", chart_type, exc)
        return []

    block = payload.get(chart_type)
    if not isinstance(block, dict):
        return []
    out: list[int] = []
    for item in block.get("items") or []:
        if not isinstance(item, dict):
            continue
        aid = item.get("id")
        if isinstance(aid, int) and aid > 0 and aid not in out:
            out.append(aid)
    return out


async def fetch_app_details(
    client: httpx.AsyncClient,
    app_id: int,
    cc: str = "us",
) -> dict[str, Any] | None:
    try:
        payload = await _get_json_retry(
            client,
            STEAM_APP_DETAILS_URL,
            params={"appids": str(app_id), "cc": cc, "l": "english"},
            retries=3,
        )
    except Exception as exc:
        logger.warning("appdetails failed for %d: %s", app_id, exc)
        return None

    entry = payload.get(str(app_id)) if isinstance(payload, dict) else None
    if not isinstance(entry, dict) or not entry.get("success"):
        return None
    data = entry.get("data")
    return data if isinstance(data, dict) else None


async def fetch_current_players(client: httpx.AsyncClient, app_id: int) -> int | None:
    try:
        payload = await _get_json_retry(
            client,
            STEAM_CURRENT_PLAYERS_URL,
            params={"appid": str(app_id)},
            retries=2,
        )
        resp = payload.get("response") if isinstance(payload, dict) else None
        if isinstance(resp, dict) and resp.get("result") == 1:
            return int(resp.get("player_count", 0))
    except Exception:
        pass
    return None


async def fetch_review_summary(client: httpx.AsyncClient, app_id: int) -> dict[str, Any]:
    """Fetch global all-language review summary using Steam's 2026 IUserReviewsService WebAPI."""
    try:
        payload = await _get_json_retry(
            client,
            STEAM_USER_REVIEWS_URL,
            params={
                "appid": str(app_id),
                "num_per_page": "1",
                "language": "all",
                "review_type": "0",
            },
            retries=3,
        )
        summary = (payload.get("response") or {}).get("query_summary") or {}
        if isinstance(summary, dict):
            return summary
    except Exception as exc:
        logger.warning("Review summary failed for %d: %s", app_id, exc)
    return {}


async def fetch_negative_reviews(
    client: httpx.AsyncClient,
    app_id: int,
    max_reviews: int = 40,
    language: str = "english",
) -> list[dict[str, Any]]:
    """Fetch 100% pure negative reviews (review_type=2) with cursor pagination via IUserReviewsService."""
    reviews_out: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    cursor = "*"
    pages = max(1, (max_reviews + 99) // 100)

    for _ in range(pages):
        batch_size = min(100, max_reviews - len(reviews_out))
        if batch_size <= 0:
            break
        params = {
            "appid": str(app_id),
            "num_per_page": str(batch_size),
            "language": language or "english",
            "review_type": "2",  # Integer enum 2 = Negative reviews only on IUserReviewsService
            "filter": "1",       # 1 = Recent
            "cursor": cursor,
        }
        try:
            payload = await _get_json_retry(client, STEAM_USER_REVIEWS_URL, params=params, retries=3)
        except Exception as exc:
            logger.warning("Negative reviews failed for %d: %s", app_id, exc)
            break

        resp = payload.get("response") if isinstance(payload, dict) else None
        if not isinstance(resp, dict):
            break
        raw_revs = resp.get("reviews") or []
        if not isinstance(raw_revs, list) or not raw_revs:
            break

        added = 0
        for r in raw_revs:
            if not isinstance(r, dict):
                continue
            # Defensive guard: only include genuine negative reviews
            if r.get("voted_up") is True:
                continue
            rid = str(r.get("recommendationid") or "")
            if rid and rid in seen_ids:
                continue
            if rid:
                seen_ids.add(rid)
            reviews_out.append(r)
            added += 1
            if len(reviews_out) >= max_reviews:
                break

        next_cursor = str(resp.get("cursor") or "")
        if added == 0 or not next_cursor or next_cursor == cursor:
            break
        cursor = next_cursor

    return reviews_out
