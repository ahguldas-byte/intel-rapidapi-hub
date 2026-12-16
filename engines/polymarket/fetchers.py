"""Async pure-JSON fetchers and normalizers for Polymarket Gamma API & Kalshi Trade API v2."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

import httpx

logger = logging.getLogger(__name__)

POLYMARKET_EVENTS_URL = "https://gamma-api.polymarket.com/events"
KALSHI_EVENTS_URL = "https://api.elections.kalshi.com/trade-api/v2/events"
KALSHI_MARKETS_URL = "https://api.elections.kalshi.com/trade-api/v2/markets"

# Flagship high-volume Kalshi series queried concurrently alongside general open-market pagination
KALSHI_FLAGSHIP_SERIES: tuple[str, ...] = (
    # Economics & Fed
    "KXFEDDECISION", "KXFED", "KXFEDCHAIRNOM", "KXRATECUTCOUNT", "KXCPI", "KXCPICORE",
    "KXGDP", "KXRECSSNBER", "KXU3", "KXPCE",
    # Crypto
    "KXBTC", "KXBTCMAXY", "KXBTCMINY", "KXETH", "KXETHMAXY", "KXSOL",
    # Politics & Geopolitics
    "KXPRESPERSON", "KXPRESNOMD", "KXPRESNOMR", "KXSENATE", "KXHOUSE",
    "KXPRESFR", "KXSHUTDOWN", "KXTARIFF",
    # Major Sports (Game + Championship futures)
    "KXNBAGAME", "KXNBA", "KXNFLGAME", "KXSB", "KXNHLGAME", "KXNHL",
    "KXEPLGAME", "KXUCL", "KXUFCFIGHT",
    # Tech, AI & Culture
    "KXTOPMODEL", "KXOSCAR", "KXBOXOFFICE",
)

DEFAULT_HEADERS = {
    "User-Agent": "PredictionMarketIntelBot/1.0 (+https://apify.com)",
    "Accept": "application/json",
}

CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "politics": (
        "trump", "biden", "election", "president", "senate", "house", "congress",
        "governor", "democrat", "republican", "gop", "parliament", "prime minister",
        "tariff", "white house", "cabinet", "nato", "ukraine", "russia", "china",
        "israel", "iran", "gaza", "geopolitics", "politics", "supreme court",
        "midterm", "nominee", "mayor", "minister", "vote", "impeach", "ceasefire",
    ),
    "economics": (
        "fed", "fomc", "interest rate", "rate cut", "rate hike", "bps", "cpi",
        "inflation", "recession", "gdp", "unemployment", "payroll", "jobs report",
        "treasury", "powell", "warsh", "s&p", "nasdaq", "dow", "oil", "gold",
        "economics", "economy", "finance", "debt ceiling", "shutdown", "tariff",
    ),
    "crypto": (
        "bitcoin", "btc", "ethereum", "eth", "solana", "sol", "crypto", "xrp",
        "dogecoin", "doge", "stablecoin", "etf", "binance", "coinbase", "token",
        "airdrop", "microstrategy", "mstr", "defi", "memecoin", "usdc", "tether",
    ),
    "sports": (
        "nba", "nfl", "mlb", "nhl", "ufc", "fifa", "premier league", "champions league",
        "world cup", "super bowl", "playoffs", "championship", "mvp", "f1", "formula 1",
        "tennis", "golf", "masters", "pga", "ncaa", "march madness", "soccer", "football",
        "basketball", "baseball", "hockey", "boxing", "olympics", "stanley cup", "world series",
        "kxnbagame", "kxnba", "kxnflgame", "kxnhlgame", "kxnhl", "kxeplgame", "kxucl", "kxufc", "kxsb",
    ),
    "tech": (
        "openai", "anthropic", "google", "gemini", "claude", "gpt", "chatgpt", "ai ",
        "artificial intelligence", "apple", "nvidia", "tesla", "spacex", "starship",
        "meta", "microsoft", "tiktok", "xai", "grok", "deepseek", "ipo", "robotaxi",
    ),
    "culture": (
        "oscar", "grammy", "emmy", "box office", "movie", "album", "spotify", "taylor swift",
        "netflix", "gta", "video game", "eurovision", "nobel", "time person", "celebrity",
        "rotten tomatoes", "youtube", "mrbeast", "twitter", "twitch", "billboard",
    ),
}


def _safe_float(val: Any, default: float | None = None) -> float | None:
    if val is None or val == "":
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _parse_json_list(val: Any) -> list[Any]:
    if isinstance(val, list):
        return val
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return []
        try:
            parsed = json.loads(s)
            return parsed if isinstance(parsed, list) else []
        except json.JSONDecodeError:
            return []
    return []


def _parse_kalshi_price(market: dict[str, Any], dollar_key: str, cent_key: str) -> float | None:
    """Parse modern Kalshi `_dollars` (0..1) or legacy cent (0..100) price fields into 0..1 float."""
    d_val = _safe_float(market.get(dollar_key))
    if d_val is not None:
        if d_val > 1.0:
            d_val = d_val / 100.0
        if 0.0 <= d_val <= 1.0:
            return round(d_val, 4)

    c_val = _safe_float(market.get(cent_key))
    if c_val is not None:
        if c_val > 1.0:
            c_val = c_val / 100.0
        if 0.0 <= c_val <= 1.0:
            return round(c_val, 4)
    return None


def _parse_kalshi_volume(market: dict[str, Any], fp_key: str, int_key: str) -> float:
    for key in (fp_key, int_key):
        val = _safe_float(market.get(key))
        if val is not None and val >= 0:
            return round(val, 2)
    return 0.0


def classify_category(text: str, raw_tags: list[str] | None = None) -> str:
    combined = f"{text} {' '.join(raw_tags or [])}".lower()
    padded = f" {combined} "
    best_cat = "other"
    best_hits = 0
    for cat, kws in CATEGORY_KEYWORDS.items():
        hits = 0
        for kw in kws:
            if len(kw) <= 3 and kw.isalpha():
                if re.search(rf"\b{re.escape(kw)}\b", padded):
                    hits += 1
            else:
                if kw in padded:
                    hits += 1
        if hits > best_hits:
            best_hits = hits
            best_cat = cat
    return best_cat


def compute_market_quality_score(
    volume_24h: float,
    liquidity: float,
    spread_pct: float | None,
) -> int:
    """0-100 liquidity & tradability score for AI agents & trading bots."""
    score = 0.0
    if volume_24h >= 500_000:
        score += 45
    elif volume_24h >= 100_000:
        score += 36
    elif volume_24h >= 25_000:
        score += 28
    elif volume_24h >= 5_000:
        score += 18
    elif volume_24h >= 500:
        score += 10
    elif volume_24h > 0:
        score += 4

    if liquidity >= 250_000:
        score += 35
    elif liquidity >= 50_000:
        score += 26
    elif liquidity >= 10_000:
        score += 18
    elif liquidity >= 1_000:
        score += 10
    elif liquidity > 0:
        score += 4

    if spread_pct is not None:
        if spread_pct <= 1.0:
            score += 20
        elif spread_pct <= 2.5:
            score += 15
        elif spread_pct <= 5.0:
            score += 9
        elif spread_pct <= 10.0:
            score += 4
    else:
        score += 8

    return int(round(min(100.0, max(0.0, score))))


async def _get_json_with_retry(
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
                wait_s = 1.5 * (attempt + 1)
                logger.warning("Rate limited (429) on %s, retrying in %.1fs...", url, wait_s)
                await asyncio.sleep(wait_s)
                continue
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:
            last_err = exc
            if attempt < retries - 1:
                await asyncio.sleep(0.8 * (attempt + 1))
    raise RuntimeError(f"Failed GET {url} after {retries} attempts: {last_err}")


def _matches_filters(
    market: dict[str, Any],
    search_query: str,
    category: str,
    min_volume_24h: float,
) -> bool:
    if min_volume_24h > 0 and (market.get("volume24hUsd") or 0.0) < min_volume_24h:
        return False
    if category and category != "all":
        if market.get("category") != category:
            return False
    if search_query:
        q_tokens = [t for t in re.split(r"\s+", search_query.strip().lower()) if t]
        haystack = " ".join([
            str(market.get("eventTitle") or ""),
            str(market.get("question") or ""),
            str(market.get("outcomeLabel") or ""),
            " ".join(market.get("tags") or []),
        ]).lower()
        if not all(tok in haystack for tok in q_tokens):
            return False
    return True


async def fetch_polymarket_markets(
    client: httpx.AsyncClient,
    max_markets: int = 150,
    search_query: str = "",
    category: str = "all",
    min_volume_24h: float = 0.0,
) -> list[dict[str, Any]]:
    """Fetch and normalize active high-volume Polymarket markets via Gamma API."""
    fetched_at = datetime.now(timezone.utc).isoformat()
    markets_out: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    # Fetch more pages when filtering by keyword/category so we still fill max_markets
    filtered_mode = bool(search_query.strip()) or (category and category != "all")
    page_limit = 100
    max_pages = 8 if filtered_mode else max(2, min(8, (max_markets // 30) + 2))

    for page in range(max_pages):
        offset = page * page_limit
        params = {
            "active": "true",
            "closed": "false",
            "order": "volume24hr",
            "ascending": "false",
            "limit": page_limit,
            "offset": offset,
        }
        try:
            events = await _get_json_with_retry(client, POLYMARKET_EVENTS_URL, params=params)
        except Exception as exc:
            logger.warning("Polymarket page %d error: %s", page, exc)
            break

        if not isinstance(events, list) or not events:
            break

        for ev in events:
            if not isinstance(ev, dict):
                continue
            ev_id = str(ev.get("id") or "")
            ev_slug = str(ev.get("slug") or "")
            ev_title = str(ev.get("title") or "").strip()
            ev_tags_raw = ev.get("tags") or []
            tags: list[str] = []
            for t in ev_tags_raw:
                if isinstance(t, dict):
                    lbl = str(t.get("label") or t.get("slug") or "").strip()
                    if lbl:
                        tags.append(lbl)
                elif isinstance(t, str) and t.strip():
                    tags.append(t.strip())

            nested = ev.get("markets") or []
            if not isinstance(nested, list):
                continue

            for m in nested:
                if not isinstance(m, dict):
                    continue
                if m.get("closed") is True or m.get("active") is False:
                    continue
                m_id = str(m.get("id") or m.get("conditionId") or "")
                if not m_id or m_id in seen_ids:
                    continue

                outcomes = _parse_json_list(m.get("outcomes"))
                prices_raw = _parse_json_list(m.get("outcomePrices"))
                clob_ids = [str(x) for x in _parse_json_list(m.get("clobTokenIds"))]

                yes_price: float | None = None
                no_price: float | None = None
                if prices_raw:
                    # Identify Yes/No index explicitly if labels exist
                    yes_idx = 0
                    no_idx = 1 if len(prices_raw) > 1 else None
                    for i, o_lbl in enumerate(outcomes):
                        low = str(o_lbl).strip().lower()
                        if low == "yes":
                            yes_idx = i
                        elif low == "no":
                            no_idx = i
                    yes_price = _safe_float(prices_raw[yes_idx] if yes_idx < len(prices_raw) else None)
                    if no_idx is not None and no_idx < len(prices_raw):
                        no_price = _safe_float(prices_raw[no_idx])

                if yes_price is None:
                    yes_price = _safe_float(m.get("lastTradePrice"))
                if yes_price is None or not (0.0 <= yes_price <= 1.0):
                    continue
                # Skip completely settled 0/1 zombie markets that haven't flipped closed yet
                if yes_price <= 0.0005 or yes_price >= 0.9995:
                    continue
                if no_price is None:
                    no_price = round(max(0.0, min(1.0, 1.0 - yes_price)), 4)

                yes_bid = _safe_float(m.get("bestBid"))
                yes_ask = _safe_float(m.get("bestAsk"))
                if yes_bid is not None and not (0.0 <= yes_bid <= 1.0):
                    yes_bid = None
                if yes_ask is not None and not (0.0 <= yes_ask <= 1.0):
                    yes_ask = None

                spread_val = _safe_float(m.get("spread"))
                if spread_val is None and yes_bid is not None and yes_ask is not None and yes_ask >= yes_bid:
                    spread_val = yes_ask - yes_bid
                spread_pct = round(spread_val * 100.0, 2) if spread_val is not None else None

                # Estimate executable NO ask from YES bid (on Polymarket binary CLOB, No Ask ~= 1 - Yes Bid)
                no_ask = round(1.0 - yes_bid, 4) if yes_bid is not None and yes_bid > 0 else round(no_price, 4)

                vol_24h = _safe_float(m.get("volume24hr"), 0.0) or 0.0
                vol_total = _safe_float(m.get("volumeNum"), _safe_float(m.get("volume"), 0.0)) or 0.0
                liq = _safe_float(m.get("liquidityNum"), _safe_float(m.get("liquidity"), 0.0)) or 0.0
                one_day_chg = _safe_float(m.get("oneDayPriceChange"))
                one_day_chg_pct = round(one_day_chg * 100.0, 2) if one_day_chg is not None else None

                question = str(m.get("question") or ev_title).strip()
                outcome_label = str(m.get("groupItemTitle") or "").strip()
                if not outcome_label and len(outcomes) >= 2 and str(outcomes[0]).lower() not in ("yes", "no"):
                    outcome_label = str(outcomes[0]).strip()

                cat = classify_category(f"{ev_title} {question} {outcome_label}", tags)
                m_slug = str(m.get("slug") or "")
                url = f"https://polymarket.com/event/{ev_slug}" if ev_slug else (
                    f"https://polymarket.com/market/{m_slug}" if m_slug else "https://polymarket.com"
                )

                rec = {
                    "recordType": "market",
                    "platform": "polymarket",
                    "marketId": m_id,
                    "eventId": ev_id,
                    "slug": m_slug or ev_slug,
                    "url": url,
                    "eventTitle": ev_title or question,
                    "question": question,
                    "outcomeLabel": outcome_label,
                    "category": cat,
                    "tags": tags[:8],
                    "yesPrice": round(yes_price, 4),
                    "noPrice": round(no_price, 4),
                    "yesBid": round(yes_bid, 4) if yes_bid is not None else None,
                    "yesAsk": round(yes_ask, 4) if yes_ask is not None else None,
                    "noAsk": round(no_ask, 4) if no_ask is not None else None,
                    "spreadPct": spread_pct,
                    "impliedProbabilityPct": round(yes_price * 100.0, 2),
                    "oneDayPriceChangePct": one_day_chg_pct,
                    "volume24hUsd": round(vol_24h, 2),
                    "totalVolumeUsd": round(vol_total, 2),
                    "liquidityUsd": round(liq, 2),
                    "openInterestUsd": None,
                    "endDate": str(m.get("endDate") or ev.get("endDate") or ""),
                    "status": "open",
                    "clobTokenIds": clob_ids,
                    "marketQualityScore": compute_market_quality_score(vol_24h, liq, spread_pct),
                    "scrapedAt": fetched_at,
                }

                if _matches_filters(rec, search_query, category, min_volume_24h):
                    seen_ids.add(m_id)
                    markets_out.append(rec)

        if len(events) < page_limit:
            break
        # Stop early once we have plenty of candidates sorted by volume
        if not filtered_mode and len(markets_out) >= max_markets * 2:
            break

    markets_out.sort(key=lambda r: (r["volume24hUsd"], r["liquidityUsd"]), reverse=True)
    return markets_out[:max_markets]


def _normalize_kalshi_market(m: dict[str, Any], fetched_at: str, search_query: str) -> dict[str, Any] | None:
    if not isinstance(m, dict):
        return None
    status = str(m.get("status") or "active").lower()
    if status not in ("active", "open", "initialized"):
        return None

    ticker = str(m.get("ticker") or "").strip()
    if not ticker:
        return None

    yes_bid = _parse_kalshi_price(m, "yes_bid_dollars", "yes_bid")
    yes_ask = _parse_kalshi_price(m, "yes_ask_dollars", "yes_ask")
    no_ask = _parse_kalshi_price(m, "no_ask_dollars", "no_ask")
    last_price = _parse_kalshi_price(m, "last_price_dollars", "last_price")
    prev_price = _parse_kalshi_price(m, "previous_price_dollars", "previous_price")

    yes_price: float | None = None
    if yes_bid is not None and yes_ask is not None and yes_bid > 0 and yes_ask < 1.0 and yes_ask >= yes_bid:
        yes_price = round((yes_bid + yes_ask) / 2.0, 4)
    elif last_price is not None and 0.0 < last_price < 1.0:
        yes_price = last_price
    elif yes_ask is not None and 0.0 < yes_ask < 1.0:
        yes_price = yes_ask
    elif yes_bid is not None and 0.0 < yes_bid < 1.0:
        yes_price = yes_bid

    if yes_price is None or yes_price <= 0.0005 or yes_price >= 0.9995:
        return None

    no_price = round(max(0.0, min(1.0, 1.0 - yes_price)), 4)
    if no_ask is None and yes_bid is not None and yes_bid > 0:
        no_ask = round(1.0 - yes_bid, 4)

    spread_pct: float | None = None
    if yes_bid is not None and yes_ask is not None and yes_ask >= yes_bid:
        spread_pct = round((yes_ask - yes_bid) * 100.0, 2)

    vol_24h = _parse_kalshi_volume(m, "volume_24h_fp", "volume_24h")
    vol_total = _parse_kalshi_volume(m, "volume_fp", "volume")
    open_int = _parse_kalshi_volume(m, "open_interest_fp", "open_interest")
    liq = _parse_kalshi_volume(m, "liquidity_dollars", "liquidity")
    if liq == 0.0 and open_int > 0:
        liq = round(open_int * yes_price, 2)

    if not search_query and vol_24h <= 0 and open_int < 100 and vol_total < 500:
        return None

    one_day_chg_pct: float | None = None
    if prev_price is not None and prev_price > 0:
        one_day_chg_pct = round((yes_price - prev_price) * 100.0, 2)

    ev_ticker = str(m.get("event_ticker") or "").strip()
    series_ticker = str(m.get("series_ticker") or (ev_ticker.split("-")[0] if ev_ticker else "")).strip()
    m_title = str(m.get("title") or "").strip()
    yes_sub = str(m.get("yes_sub_title") or m.get("subtitle") or "").strip()
    question = m_title or (f"{ev_ticker} ({yes_sub})" if yes_sub else ticker)

    outcome_label = yes_sub
    if outcome_label.lower() in ("yes", "no", m_title.lower()):
        outcome_label = ""

    cat_raw = str(m.get("category") or "").strip()
    tags = [t for t in (cat_raw, series_ticker, ev_ticker) if t]
    cat = classify_category(f"{question} {outcome_label} {series_ticker}", tags)

    url_slug = (series_ticker or ev_ticker or ticker).lower()
    url = f"https://kalshi.com/markets/{url_slug}"

    return {
        "recordType": "market",
        "platform": "kalshi",
        "marketId": ticker,
        "eventId": ev_ticker,
        "slug": ticker,
        "url": url,
        "eventTitle": m_title or ev_ticker,
        "question": question,
        "outcomeLabel": outcome_label,
        "category": cat,
        "tags": tags[:6],
        "yesPrice": round(yes_price, 4),
        "noPrice": round(no_price, 4),
        "yesBid": round(yes_bid, 4) if yes_bid is not None else None,
        "yesAsk": round(yes_ask, 4) if yes_ask is not None else None,
        "noAsk": round(no_ask, 4) if no_ask is not None else None,
        "spreadPct": spread_pct,
        "impliedProbabilityPct": round(yes_price * 100.0, 2),
        "oneDayPriceChangePct": one_day_chg_pct,
        "volume24hUsd": round(vol_24h, 2),
        "totalVolumeUsd": round(vol_total, 2),
        "liquidityUsd": round(liq, 2),
        "openInterestUsd": round(open_int, 2),
        "endDate": str(m.get("close_time") or m.get("expiration_time") or ""),
        "status": "open",
        "clobTokenIds": [],
        "marketQualityScore": compute_market_quality_score(vol_24h, liq or open_int, spread_pct),
        "scrapedAt": fetched_at,
    }


async def _fetch_kalshi_series(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    series_ticker: str,
) -> list[dict[str, Any]]:
    async with sem:
        await asyncio.sleep(0.11)
        try:
            payload = await _get_json_with_retry(
                client,
                KALSHI_MARKETS_URL,
                params={"status": "open", "series_ticker": series_ticker, "limit": 200},
                retries=2,
            )
            if isinstance(payload, dict) and isinstance(payload.get("markets"), list):
                return payload["markets"]
        except Exception:
            pass
    return []


async def fetch_kalshi_markets(
    client: httpx.AsyncClient,
    max_markets: int = 150,
    search_query: str = "",
    category: str = "all",
    min_volume_24h: float = 0.0,
) -> list[dict[str, Any]]:
    """Fetch Kalshi's flagship high-volume series + paginated open markets (excluding MVE combos)."""
    fetched_at = datetime.now(timezone.utc).isoformat()
    markets_out: list[dict[str, Any]] = []
    seen_tickers: set[str] = set()

    def _ingest(raw_list: list[dict[str, Any]]) -> None:
        for m in raw_list:
            rec = _normalize_kalshi_market(m, fetched_at, search_query)
            if rec is None or rec["marketId"] in seen_tickers:
                continue
            if _matches_filters(rec, search_query, category, min_volume_24h):
                seen_tickers.add(rec["marketId"])
                markets_out.append(rec)

    # 1. Concurrently query flagship Kalshi series (paced to stay cleanly below Kalshi public rate limit)
    sem = asyncio.Semaphore(2)
    series_results = await asyncio.gather(
        *(_fetch_kalshi_series(client, sem, s) for s in KALSHI_FLAGSHIP_SERIES),
        return_exceptions=True,
    )
    for res in series_results:
        if isinstance(res, list):
            _ingest(res)

    # 2. Also scan 6 pages (up to 6,000 non-MVE open markets) to capture breaking trending topics
    loop = asyncio.get_running_loop()
    deadline = loop.time() + 7.0
    cursor = ""
    for page in range(6):
        if page > 0 and loop.time() > deadline:
            break
        params: dict[str, Any] = {
            "status": "open",
            "mve_filter": "exclude",
            "limit": 1000,
        }
        if cursor:
            params["cursor"] = cursor
        try:
            payload = await _get_json_with_retry(client, KALSHI_MARKETS_URL, params=params, retries=2)
        except Exception as exc:
            logger.warning("Kalshi /markets page %d error: %s", page, exc)
            break
        if not isinstance(payload, dict):
            break
        raw_markets = payload.get("markets") or []
        if not isinstance(raw_markets, list) or not raw_markets:
            break
        _ingest(raw_markets)
        next_cursor = str(payload.get("cursor") or "").strip()
        if not next_cursor or next_cursor == cursor:
            break
        cursor = next_cursor

    markets_out.sort(
        key=lambda r: (r["volume24hUsd"], r["openInterestUsd"] or 0.0, r["totalVolumeUsd"]),
        reverse=True,
    )
    return markets_out[:max_markets]
