"""Unified 6-in-1 Intelligence REST API Hub for RapidAPI Marketplace (FastAPI + OpenAPI 3.0)."""
from __future__ import annotations

import asyncio
import os
import time
from datetime import datetime, timezone
from typing import Any

import httpx
from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from mcp_server import create_mcp_router

from engines.appstore import analyzer as appstore_analyzer
from engines.appstore import client as appstore_client
from engines.chrome import analyzer as chrome_analyzer
from engines.chrome import parser as chrome_parser
from engines.football import analyzer as football_analyzer
from engines.football import espn_client
from engines.polymarket import arbitrage as poly_arb
from engines.polymarket import fetchers as poly_fetch
from engines.shopify import analyzer as shopify_analyzer
from engines.shopify import parser as shopify_parser
from engines.steam import analyzer as steam_analyzer
from engines.steam import client as steam_client

CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

app = FastAPI(
    title="MarketPulse & Arbitrage Intelligence API",
    version="1.1.0",
    description=(
        "High-speed, zero-browser JSON intelligence APIs & Hosted MCP Server covering Polymarket vs Kalshi cross-venue prediction arbitrage, "
        "Shopify App Store pain-point & niche gaps, Chrome Web Store SaaS acquisition intelligence, Steam Games revenue & "
        "review mining, Apple App Store review intelligence, and Global Football confirmed XI lineup shocks."
    ),
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["MCP-Protocol-Version", "Mcp-Session-Id"],
)

# Simple in-memory TTL cache to keep RapidAPI latency low & protect upstream endpoints
_CACHE: dict[str, tuple[float, Any]] = {}


def _cache_get(key: str) -> Any | None:
    hit = _CACHE.get(key)
    if not hit:
        return None
    exp, val = hit
    if time.time() > exp:
        _CACHE.pop(key, None)
        return None
    return val


def _cache_set(key: str, val: Any, ttl_sec: int = 180) -> Any:
    if len(_CACHE) > 250:
        _CACHE.clear()
    _CACHE[key] = (time.time() + ttl_sec, val)
    return val


@app.middleware("http")
async def rapidapi_proxy_secret_guard(request: Request, call_next):
    """If RAPIDAPI_PROXY_SECRET is set in production, enforce it on all /v1/* paid API routes."""
    secret = (os.environ.get("RAPIDAPI_PROXY_SECRET") or "").strip()
    if secret and request.url.path.startswith("/v1/"):
        got = (request.headers.get("X-RapidAPI-Proxy-Secret") or "").strip()
        if got != secret:
            return JSONResponse(status_code=403, content={"error": "Forbidden: valid X-RapidAPI-Proxy-Secret required."})
    return await call_next(request)


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def root():
    return """<!doctype html><html><head><meta charset="utf-8"><title>MarketPulse & Arbitrage API Hub</title>
    <style>body{font-family:Inter,system-ui,sans-serif;max-width:860px;margin:40px auto;padding:0 20px;color:#0f172a;line-height:1.6}
    h1{margin-bottom:4px} .card{border:1px solid #e2e8f0;border-radius:10px;padding:14px 16px;margin:10px 0}
    code{background:#f1f5f9;padding:2px 6px;border-radius:5px;font-size:13px}</style></head>
    <body><h1>MarketPulse &amp; Arbitrage Intelligence API &amp; MCP Hub</h1>
    <p>6 live JSON intelligence APIs ready for RapidAPI &amp; Hosted MCP (Claude / Cursor / Windsurf). Swagger UI: <a href="/docs">/docs</a> • OpenAPI: <a href="/openapi.json">/openapi.json</a> • MCP Endpoint: <a href="/mcp">/mcp</a> • MCP Server Card: <a href="/.well-known/mcp/server-card.json">/.well-known/mcp/server-card.json</a></p>
    <div class="card"><strong>1. Prediction Market Arbitrage:</strong> <code>GET /v1/polymarket-kalshi/arbitrage</code></div>
    <div class="card"><strong>2. Shopify App Store Pain-Point Intel:</strong> <code>GET /v1/shopify-apps/intel?query=wholesale&amp;limit=5</code></div>
    <div class="card"><strong>3. Chrome Web Store SaaS Intel:</strong> <code>GET /v1/chrome-extensions/intel?query=shopify&amp;limit=5</code></div>
    <div class="card"><strong>4. Steam Games Revenue &amp; Pain-Point Intel:</strong> <code>GET /v1/steam-games/intel?query=roguelike&amp;limit=5</code></div>
    <div class="card"><strong>5. Apple App Store Pain-Point Intel:</strong> <code>GET /v1/appstore/intel?query=habit&amp;country=us&amp;limit=5</code></div>
    <div class="card"><strong>6. Football Lineup Shock &amp; Live xG:</strong> <code>GET /v1/football/lineup-shock?leagues=eng.1,esp.1,uefa.champions</code></div>
    </body></html>"""


@app.get("/health", tags=["System"])
async def health():
    return {"ok": True, "service": "intel-rapidapi-hub", "time": datetime.now(timezone.utc).isoformat()}


# ---------------------------------------------------------------------------
# 1. Polymarket vs Kalshi Cross-Venue Arbitrage & Odds API
# ---------------------------------------------------------------------------
@app.get(
    "/v1/polymarket-kalshi/arbitrage",
    tags=["Prediction Markets"],
    summary="Live Polymarket vs Kalshi Cross-Venue Odds & Arbitrage",
)
async def get_prediction_arbitrage(
    max_markets: int = Query(150, ge=25, le=400, description="Max active markets per venue"),
    min_divergence_pct: float = Query(1.0, ge=0.0, le=50.0, description="Minimum cross-venue probability spread %"),
    search: str = Query("", description="Optional keyword filter (e.g. bitcoin, fed, election)"),
    category: str = Query("all", description="Category filter: all, crypto, politics, economics, sports, tech"),
):
    ck = f"arb:{max_markets}:{min_divergence_pct}:{search.lower()}:{category.lower()}"
    cached = _cache_get(ck)
    if cached:
        return {**cached, "cached": True}

    async with httpx.AsyncClient(headers={"User-Agent": CHROME_UA}, timeout=10.0, follow_redirects=True) as client:
        try:
            poly_markets, kalshi_markets = await asyncio.wait_for(
                asyncio.gather(
                    poly_fetch.fetch_polymarket_markets(client, max_markets=max_markets, search_query=search, category=category, min_volume_24h=0),
                    poly_fetch.fetch_kalshi_markets(client, max_markets=max_markets, search_query=search, category=category, min_volume_24h=0),
                ),
                timeout=22.0,
            )
        except asyncio.TimeoutError:
            poly_markets, kalshi_markets = [], []

    pairs = poly_arb.find_cross_market_pairs(
        poly_markets,
        kalshi_markets,
        min_confidence=0.45,
        min_divergence_pct=min_divergence_pct,
        max_pairs=40,
    )
    true_arbs = [p for p in pairs if p.get("signal") == "TRUE_ARBITRAGE"]
    payload = {
        "ok": True,
        "cached": False,
        "polymarket_count": len(poly_markets),
        "kalshi_count": len(kalshi_markets),
        "matched_pairs_count": len(pairs),
        "true_arbitrage_count": len(true_arbs),
        "pairs": pairs,
        "top_polymarket": poly_markets[:15],
        "top_kalshi": kalshi_markets[:15],
    }
    return _cache_set(ck, payload, ttl_sec=120)


# ---------------------------------------------------------------------------
# 2. Steam Games Revenue (Boxleiter) & Negative Review Pain-Point Intel
# ---------------------------------------------------------------------------
@app.get(
    "/v1/steam-games/intel",
    tags=["Gaming Intelligence"],
    summary="Steam Games Revenue Estimate & Negative Review Pain-Point Analysis",
)
async def get_steam_intel(
    query: str = Query("roguelike", description="Search keyword (ignored if app_id is provided)"),
    app_id: str = Query("", description="Specific Steam AppID or store URL"),
    limit: int = Query(5, ge=1, le=12, description="Max games to analyze"),
    country: str = Query("us", description="2-letter Steam store country code"),
    max_reviews: int = Query(25, ge=5, le=60, description="Negative reviews to mine per game"),
):
    ck = f"steam:{query.lower()}:{app_id}:{limit}:{country.lower()}:{max_reviews}"
    cached = _cache_get(ck)
    if cached:
        return {**cached, "cached": True}

    async with httpx.AsyncClient(headers={"User-Agent": CHROME_UA}, timeout=20.0, follow_redirects=True) as client:
        if app_id.strip():
            aid = steam_client.parse_app_id(app_id)
            app_ids = [aid] if aid else []
        else:
            app_ids = await steam_client.discover_from_search(client, term=query, limit=limit, cc=country)

        results = []
        for aid in app_ids[:limit]:
            details = await steam_client.fetch_app_details(client, aid, cc=country)
            if not details:
                continue
            players, summary, neg_revs = await asyncio.gather(
                steam_client.fetch_current_players(client, aid),
                steam_client.fetch_review_summary(client, aid),
                steam_client.fetch_negative_reviews(client, aid, max_reviews=max_reviews, language="all"),
            )
            langs = steam_client.parse_supported_languages(details.get("supported_languages", ""))
            is_free = bool(details.get("is_free"))
            price_usd = 0.0 if is_free else round(float((details.get("price_overview") or {}).get("final", 0)) / 100.0, 2)
            total_revs = int(summary.get("total_reviews", 0) or 0)
            pos_pct = float(summary.get("positive_ratio_pct", 0.0) or 0.0)
            rel_year = steam_analyzer.extract_release_year((details.get("release_date") or {}).get("date", ""))
            box = steam_analyzer.estimate_boxleiter(total_revs, price_usd, is_free, rel_year)
            pain = steam_analyzer.analyze_negative_reviews(
                neg_revs,
                total_reviews=total_revs,
                positive_ratio_pct=pos_pct,
                current_players=players,
                estimated_gross_rev_usd=box["estimatedGrossRevenueUsd"],
                supported_languages=langs,
                include_raw_samples=True,
            )
            results.append(
                {
                    "app_id": aid,
                    "name": details.get("name"),
                    "developers": details.get("developers") or [],
                    "publishers": details.get("publishers") or [],
                    "price_usd": price_usd,
                    "current_players": players,
                    "total_reviews": total_revs,
                    "positive_ratio_pct": pos_pct,
                    "supported_languages": langs,
                    "revenue_estimate": box,
                    "pain_point_analysis": pain,
                }
            )

    payload = {"ok": True, "cached": False, "count": len(results), "games": results}
    return _cache_set(ck, payload, ttl_sec=240)


# ---------------------------------------------------------------------------
# 3. Apple App Store Charts & Review Pain-Point Intel
# ---------------------------------------------------------------------------
@app.get(
    "/v1/appstore/intel",
    tags=["Mobile App Intelligence"],
    summary="Apple App Store Search / Charts & Review Pain-Point Intelligence",
)
async def get_appstore_intel(
    query: str = Query("habit tracker", description="App Store search keyword"),
    chart: str = Query("", description="Optional chart instead of search: topfree, toppaid, topgrossing"),
    country: str = Query("us", description="2-letter country code (us, gb, tr, de, jp...)"),
    limit: int = Query(5, ge=1, le=12, description="Max apps to analyze"),
):
    ck = f"ios:{query.lower()}:{chart.lower()}:{country.lower()}:{limit}"
    cached = _cache_get(ck)
    if cached:
        return {**cached, "cached": True}

    sem = asyncio.Semaphore(4)
    async with httpx.AsyncClient(headers={"User-Agent": CHROME_UA}, timeout=20.0, follow_redirects=True) as client:
        if chart.strip().lower() in ("topfree", "toppaid", "topgrossing"):
            ids = await appstore_client.fetch_chart_app_ids(client, chart_type=chart.lower(), country=country, genre_id=None, limit=limit)
            raw_apps = await appstore_client.lookup_apps_batch(client, ids, country=country)
        else:
            raw_apps = await appstore_client.search_apps(client, term=query, country=country, limit=limit)

        results = []
        for raw in raw_apps[:limit]:
            profile = appstore_analyzer.normalize_app_profile(raw)
            aid = profile.get("appId")
            revs = await appstore_client.fetch_rss_reviews(client, sem, aid, country=country, max_pages=2) if aid else []
            intel = appstore_analyzer.analyze_app_reviews(profile, revs, include_samples=True)
            results.append({**profile, "pain_point_analysis": intel})

    payload = {"ok": True, "cached": False, "count": len(results), "apps": results}
    return _cache_set(ck, payload, ttl_sec=240)


# ---------------------------------------------------------------------------
# 4. Global Football Confirmed XI Lineup Shock & Live Stats
# ---------------------------------------------------------------------------
@app.get(
    "/v1/football/lineup-shock",
    tags=["Sports Intelligence"],
    summary="Global Football Fixtures, Confirmed Lineups, Missing Top-Scorer Shocks & Live xG",
)
async def get_football_lineup_shock(
    leagues: str = Query("eng.1,esp.1,ita.1,ger.1,uefa.champions", description="Comma-separated ESPN soccer league slugs"),
    date: str = Query("today", description="Date: today, tomorrow, or YYYYMMDD"),
    limit: int = Query(12, ge=1, le=30, description="Max matches to enrich"),
):
    league_list = [x.strip() for x in leagues.split(",") if x.strip()][:8]
    ck = f"fb:{','.join(league_list)}:{date}:{limit}"
    cached = _cache_get(ck)
    if cached:
        return {**cached, "cached": True}

    dates = espn_client.resolve_dates(date, days_ahead=1)
    sem = asyncio.Semaphore(5)
    async with httpx.AsyncClient(headers={"User-Agent": CHROME_UA}, timeout=20.0, follow_redirects=True) as client:
        events = await espn_client.fetch_scoreboard_events(client, league_list, dates)
        matches = []
        for ev in events[:limit]:
            fx = football_analyzer.parse_scoreboard_fixture(ev)
            if not fx:
                continue
            summary = await espn_client.fetch_match_summary(client, sem, fx["eventId"], fx["leagueSlug"])
            matches.append(football_analyzer.enrich_match_with_summary(fx, summary))

    payload = {"ok": True, "cached": False, "dates": dates, "count": len(matches), "matches": matches}
    return _cache_set(ck, payload, ttl_sec=90)


# ---------------------------------------------------------------------------
# 5. Shopify App Store Pain-Point & Niche Gap Intel
# ---------------------------------------------------------------------------
@app.get(
    "/v1/shopify-apps/intel",
    tags=["SaaS Market Intelligence"],
    summary="Shopify App Store Niche Opportunity & Negative Review Pain-Point Intel",
)
async def get_shopify_app_intel(
    query: str = Query("wholesale pricing", description="Shopify App Store search keyword"),
    limit: int = Query(5, ge=1, le=10, description="Max Shopify apps to analyze"),
):
    ck = f"shopify:{query.lower()}:{limit}"
    cached = _cache_get(ck)
    if cached:
        return {**cached, "cached": True}

    headers = {
        "User-Agent": CHROME_UA,
        "Accept": "text/html,application/xhtml+xml",
        "Turbo-Frame": "search_page",
    }
    async with httpx.AsyncClient(headers=headers, timeout=20.0, follow_redirects=True) as client:
        search_res = await client.get("https://apps.shopify.com/search", params={"q": query})
        handles = shopify_parser.extract_handles_from_listing(search_res.text)[:limit]

        apps_out = []
        for handle in handles:
            detail_res, rev_res = await asyncio.gather(
                client.get(f"https://apps.shopify.com/{handle}"),
                client.get(f"https://apps.shopify.com/{handle}/reviews", params={"ratings[]": "1", "sort_by": "newest"}),
            )
            app_data = shopify_parser.parse_app_detail(handle, detail_res.text)
            neg_revs, _ = shopify_parser.parse_reviews_page(rev_res.text)
            pain = shopify_analyzer.analyze_pain_points(app_data, neg_revs)
            apps_out.append({**app_data, "pain_point_analysis": pain})

    payload = {"ok": True, "cached": False, "query": query, "count": len(apps_out), "apps": apps_out}
    return _cache_set(ck, payload, ttl_sec=300)


# ---------------------------------------------------------------------------
# 6. Chrome Web Store SaaS & Acquisition Intel
# ---------------------------------------------------------------------------
@app.get(
    "/v1/chrome-extensions/intel",
    tags=["SaaS Market Intelligence"],
    summary="Chrome Web Store Extension Acquisition Score, Dev Email & Abandonment Intel",
)
async def get_chrome_ext_intel(
    query: str = Query("shopify spy", description="Chrome Web Store search keyword"),
    limit: int = Query(5, ge=1, le=10, description="Max Chrome extensions to analyze"),
):
    ck = f"cws:{query.lower()}:{limit}"
    cached = _cache_get(ck)
    if cached:
        return {**cached, "cached": True}

    async with httpx.AsyncClient(headers={"User-Agent": CHROME_UA}, timeout=20.0, follow_redirects=True) as client:
        sr = await client.get(f"https://chromewebstore.google.com/search/{httpx.URL(query).raw_path.decode('utf-8', 'ignore') or query}")
        ext_ids = chrome_parser.extract_extension_ids_from_listing(sr.text)[:limit]

        exts_out = []
        for eid in ext_ids:
            rev_r = await client.get(f"https://chromewebstore.google.com/detail/{eid}/reviews")
            profile, reviews, _ = chrome_parser.parse_extension_reviews_page(eid, rev_r.text)
            if not profile:
                continue
            intel = chrome_analyzer.analyze_extension_opportunity(profile, reviews)
            exts_out.append({**profile, "acquisition_analysis": intel})

    payload = {"ok": True, "cached": False, "query": query, "count": len(exts_out), "extensions": exts_out}
    return _cache_set(ck, payload, ttl_sec=300)


# ---------------------------------------------------------------------------
# Hosted Streamable HTTP MCP Server (/mcp)
# ---------------------------------------------------------------------------
async def _mcp_arbitrage(args: dict[str, Any]):
    return await get_prediction_arbitrage(
        max_markets=max(25, min(400, int(args.get("max_markets", 120)))),
        min_divergence_pct=float(args.get("min_divergence_pct", 1.0)),
        search=str(args.get("search", "")),
        category=str(args.get("category", "all")),
    )


async def _mcp_shopify(args: dict[str, Any]):
    return await get_shopify_app_intel(
        query=str(args.get("query", "wholesale pricing")),
        limit=max(1, min(10, int(args.get("limit", 4)))),
    )


async def _mcp_chrome(args: dict[str, Any]):
    return await get_chrome_ext_intel(
        query=str(args.get("query", "shopify spy")),
        limit=max(1, min(10, int(args.get("limit", 4)))),
    )


async def _mcp_steam(args: dict[str, Any]):
    return await get_steam_intel(
        query=str(args.get("query", "roguelike")),
        app_id=str(args.get("app_id", "")),
        limit=max(1, min(10, int(args.get("limit", 4)))),
        country=str(args.get("country", "us")),
        max_reviews=25,
    )


async def _mcp_appstore(args: dict[str, Any]):
    return await get_appstore_intel(
        query=str(args.get("query", "habit tracker")),
        chart=str(args.get("chart", "")),
        country=str(args.get("country", "us")),
        limit=max(1, min(10, int(args.get("limit", 4)))),
    )


async def _mcp_football(args: dict[str, Any]):
    return await get_football_lineup_shock(
        leagues=str(args.get("leagues", "eng.1,esp.1,ita.1,ger.1,uefa.champions")),
        date=str(args.get("date", "today")),
        limit=max(1, min(25, int(args.get("limit", 10)))),
    )


app.include_router(
    create_mcp_router(
        {
            "get_polymarket_kalshi_arbitrage": _mcp_arbitrage,
            "analyze_shopify_app_pain_points": _mcp_shopify,
            "analyze_chrome_extension_saas": _mcp_chrome,
            "analyze_steam_game_pain_points": _mcp_steam,
            "analyze_apple_app_store_pain_points": _mcp_appstore,
            "get_football_lineup_shock": _mcp_football,
        }
    )
)
