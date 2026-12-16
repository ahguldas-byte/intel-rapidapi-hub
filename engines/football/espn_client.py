"""Async pure-JSON ESPN Football/Soccer API client (zero API key, zero browser)."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

logger = logging.getLogger(__name__)

ESPN_BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer"

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
}


def resolve_dates(date_str: str, days_ahead: int = 0) -> list[str]:
    now = datetime.now(timezone.utc)
    s = (date_str or "today").strip().lower()
    if s == "today":
        base = now
    elif s == "yesterday":
        base = now - timedelta(days=1)
    elif s == "tomorrow":
        base = now + timedelta(days=1)
    else:
        clean = s.replace("-", "")
        try:
            base = datetime.strptime(clean, "%Y%m%d").replace(tzinfo=timezone.utc)
        except ValueError:
            base = now

    days = max(0, min(3, int(days_ahead or 0)))
    return [(base + timedelta(days=i)).strftime("%Y%m%d") for i in range(days + 1)]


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
                await asyncio.sleep(1.2 * (attempt + 1))
                continue
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:
            last_err = exc
            if attempt < retries - 1:
                await asyncio.sleep(0.6 * (attempt + 1))
    raise RuntimeError(f"ESPN GET failed for {url}: {last_err}")


async def fetch_scoreboard_events(
    client: httpx.AsyncClient,
    leagues: list[str],
    dates: list[str],
) -> list[dict[str, Any]]:
    """Fetch ESPN scoreboard events per league and per single day (ESPN rejects range queries with 400)."""
    clean_leagues = [lg.strip().lower() for lg in (leagues or ["all"]) if lg.strip()]
    if not clean_leagues or "all" in clean_leagues:
        clean_leagues = ["all"]

    sem = asyncio.Semaphore(6)

    async def _fetch_one(lg: str, dt: str) -> list[dict[str, Any]]:
        url = f"{ESPN_BASE}/{lg}/scoreboard"
        async with sem:
            try:
                payload = await _get_json_retry(client, url, params={"dates": dt}, retries=2)
            except Exception as exc:
                logger.warning("Scoreboard fetch failed for %s %s: %s", lg, dt, exc)
                return []

        league_name = ""
        lg_list = payload.get("leagues") or []
        if isinstance(lg_list, list) and lg_list and isinstance(lg_list[0], dict):
            league_name = str(lg_list[0].get("name") or "")

        out: list[dict[str, Any]] = []
        for ev in payload.get("events") or []:
            if isinstance(ev, dict):
                ev["_sourceLeagueSlug"] = lg
                if league_name and not ev.get("_leagueName"):
                    ev["_leagueName"] = league_name
                out.append(ev)
        return out

    tasks = [_fetch_one(lg, dt) for lg in clean_leagues for dt in dates]
    chunks = await asyncio.gather(*tasks, return_exceptions=True)

    seen_ids: set[str] = set()
    events_out: list[dict[str, Any]] = []
    for chunk in chunks:
        if not isinstance(chunk, list):
            continue
        for ev in chunk:
            eid = str(ev.get("id") or "")
            if eid and eid not in seen_ids:
                seen_ids.add(eid)
                events_out.append(ev)
    return events_out


async def fetch_match_summary(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    event_id: str,
    league_slug: str = "all",
) -> dict[str, Any] | None:
    url = f"{ESPN_BASE}/{league_slug or 'all'}/summary"
    async with sem:
        try:
            payload = await _get_json_retry(client, url, params={"event": str(event_id)}, retries=2)
            return payload if isinstance(payload, dict) else None
        except Exception as exc:
            logger.warning("Summary fetch failed for event %s: %s", event_id, exc)
            return None
