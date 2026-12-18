"""Spec-compliant Streamable HTTP MCP Server for MarketPulse 6-in-1 Intelligence Hub.

Exposes all 6 live intelligence engines as Model Context Protocol (MCP) tools
with zero extra runtime dependencies, 15 free daily calls per IP for instant
evaluation, and unlimited access via Polar.sh ($19/mo) License Key validation.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from typing import Any, Callable, Awaitable

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

POLAR_ORG_ID = "851767e0-8e67-4d0e-aa95-508a41d0eb48"
POLAR_VALIDATE_URL = "https://api.polar.sh/v1/customer-portal/license-keys/validate"
MCP_PRO_CHECKOUT_URL = os.environ.get(
    "MCP_PRO_CHECKOUT_URL",
    "https://buy.polar.sh/polar_cl_MuOq8vRWSotTcDv0LJEYlZcwWhXyFUolwooL34cWQ37",
)
FREE_DAILY_LIMIT = int(os.environ.get("MCP_FREE_DAILY_LIMIT", "15"))

SERVER_INFO = {
    "name": "marketpulse-intelligence-mcp",
    "title": "MarketPulse & Arbitrage Intelligence MCP",
    "version": "1.0.0",
}

PROTOCOL_VERSION = "2025-03-26"

# In-memory caches: key validation (5 min TTL) + daily IP free usage counter
_KEY_CACHE: dict[str, tuple[float, bool]] = {}
_FREE_USAGE: dict[str, int] = {}

READ_ONLY_ANNOTATIONS = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": True,
}

MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_polymarket_kalshi_arbitrage",
        "title": "Polymarket vs Kalshi Live Arbitrage",
        "description": (
            "Scan live Polymarket and Kalshi prediction markets, match equivalent events across venues, "
            "and detect cross-exchange TRUE_ARBITRAGE opportunities and probability spreads."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "max_markets": {
                    "type": "integer",
                    "description": "Max active markets to fetch per exchange (25-400).",
                    "default": 120,
                    "minimum": 25,
                    "maximum": 400,
                },
                "min_divergence_pct": {
                    "type": "number",
                    "description": "Minimum probability spread percentage to include (0-50).",
                    "default": 1.0,
                },
                "search": {
                    "type": "string",
                    "description": "Optional keyword filter (e.g. 'bitcoin', 'fed', 'election').",
                    "default": "",
                },
                "category": {
                    "type": "string",
                    "description": "Category filter: all, crypto, politics, economics, sports, tech.",
                    "default": "all",
                },
            },
        },
        "annotations": READ_ONLY_ANNOTATIONS,
    },
    {
        "name": "analyze_shopify_app_pain_points",
        "title": "Shopify App Store Pain-Point Intel",
        "description": (
            "Search the Shopify App Store and mine 1-star negative reviews to uncover SaaS product gaps, "
            "merchant complaints, and niche opportunities."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Shopify App Store search keyword (e.g. 'wholesale pricing', 'order export').",
                    "default": "wholesale pricing",
                },
                "limit": {
                    "type": "integer",
                    "description": "Max Shopify apps to analyze (1-10).",
                    "default": 4,
                    "minimum": 1,
                    "maximum": 10,
                },
            },
            "required": ["query"],
        },
        "annotations": READ_ONLY_ANNOTATIONS,
    },
    {
        "name": "analyze_chrome_extension_saas",
        "title": "Chrome Web Store SaaS & Acquisition Intel",
        "description": (
            "Analyze Chrome Web Store extensions to extract developer support emails, exact user counts, "
            "MV2/MV3 manifest risk, abandonment metrics, and Acquisition Opportunity Scores."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Chrome Web Store search keyword (e.g. 'shopify spy', 'screenshot blur').",
                    "default": "shopify spy",
                },
                "limit": {
                    "type": "integer",
                    "description": "Max extensions to analyze (1-10).",
                    "default": 4,
                    "minimum": 1,
                    "maximum": 10,
                },
            },
            "required": ["query"],
        },
        "annotations": READ_ONLY_ANNOTATIONS,
    },
    {
        "name": "analyze_steam_game_pain_points",
        "title": "Steam Games Revenue & Pain-Point Intel",
        "description": (
            "Estimate Steam game gross revenue (Boxleiter model), fetch live concurrent players, "
            "supported languages, and mine negative reviews via Valve's 2026 review API."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Steam search keyword (ignored if app_id is provided).",
                    "default": "roguelike",
                },
                "app_id": {
                    "type": "string",
                    "description": "Optional specific Steam AppID or store URL.",
                    "default": "",
                },
                "limit": {
                    "type": "integer",
                    "description": "Max games to analyze (1-10).",
                    "default": 4,
                    "minimum": 1,
                    "maximum": 10,
                },
                "country": {
                    "type": "string",
                    "description": "2-letter Steam country code (us, gb, tr, de...).",
                    "default": "us",
                },
            },
        },
        "annotations": READ_ONLY_ANNOTATIONS,
    },
    {
        "name": "analyze_apple_app_store_pain_points",
        "title": "Apple App Store Charts & Review Intel",
        "description": (
            "Search Apple App Store or fetch Top Free/Paid/Grossing charts and analyze iOS customer reviews "
            "for recurring user complaints and product opportunities."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "App Store search keyword (ignored when chart is set).",
                    "default": "habit tracker",
                },
                "chart": {
                    "type": "string",
                    "description": "Optional chart: topfree, toppaid, topgrossing.",
                    "default": "",
                },
                "country": {
                    "type": "string",
                    "description": "2-letter App Store country code.",
                    "default": "us",
                },
                "limit": {
                    "type": "integer",
                    "description": "Max apps to analyze (1-10).",
                    "default": 4,
                    "minimum": 1,
                    "maximum": 10,
                },
            },
        },
        "annotations": READ_ONLY_ANNOTATIONS,
    },
    {
        "name": "get_football_lineup_shock",
        "title": "Global Football Lineup Shock & Live Stats",
        "description": (
            "Fetch global football fixtures, confirmed starting XI lineups, missing key-player shock scores, "
            "and live match statistics from ESPN."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "leagues": {
                    "type": "string",
                    "description": "Comma-separated ESPN league slugs (e.g. 'eng.1,esp.1,ita.1,uefa.champions').",
                    "default": "eng.1,esp.1,ita.1,ger.1,uefa.champions",
                },
                "date": {
                    "type": "string",
                    "description": "Date: 'today', 'tomorrow', or YYYYMMDD.",
                    "default": "today",
                },
                "limit": {
                    "type": "integer",
                    "description": "Max matches to return (1-25).",
                    "default": 10,
                    "minimum": 1,
                    "maximum": 25,
                },
            },
        },
        "annotations": READ_ONLY_ANNOTATIONS,
    },
]


def _extract_api_key(request: Request, arguments: dict[str, Any] | None = None) -> str:
    auth = (request.headers.get("authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    for hdr in ("x-api-key", "x-mcp-api-key", "x-polar-key"):
        val = (request.headers.get(hdr) or "").strip()
        if val:
            return val
    for qp in ("apiKey", "api_key", "key"):
        val = (request.query_params.get(qp) or "").strip()
        if val:
            return val
    if arguments and isinstance(arguments.get("api_key"), str) and arguments["api_key"].strip():
        return arguments["api_key"].strip()
    return ""


async def _validate_polar_key(key: str) -> bool:
    if len(key) < 8:
        return False
    now = time.time()
    cached = _KEY_CACHE.get(key)
    if cached and cached[0] > now:
        return cached[1]
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            res = await client.post(
                POLAR_VALIDATE_URL,
                json={"key": key, "organization_id": POLAR_ORG_ID, "benefit_id": "8b8792e0-1d4b-4560-ba6a-250185b80c14"},  # only this product's keys
                headers={"Accept": "application/json"},
            )
            ok = False
            if res.status_code == 200:
                data = res.json()
                status = str(data.get("status") or "").lower()
                ok = status == "granted"
    except Exception:
        ok = False
    if len(_KEY_CACHE) > 500:
        _KEY_CACHE.clear()
    _KEY_CACHE[key] = (now + (300 if ok else 30), ok)
    return ok


def _check_and_increment_free_quota(request: Request) -> tuple[bool, int]:
    fwd = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    ip = fwd or (request.client.host if request.client else "unknown")
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    bucket = f"{day}:{ip}"
    if len(_FREE_USAGE) > 2000:
        _FREE_USAGE.clear()
    used = _FREE_USAGE.get(bucket, 0)
    if used >= FREE_DAILY_LIMIT:
        return False, 0
    _FREE_USAGE[bucket] = used + 1
    return True, FREE_DAILY_LIMIT - (used + 1)


def _rpc_ok(req_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _rpc_err(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def create_mcp_router(handlers: dict[str, Callable[..., Awaitable[Any]]]) -> APIRouter:
    router = APIRouter()

    @router.get("/mcp/.well-known/glama.json", include_in_schema=False)
    @router.get("/.well-known/glama.json", include_in_schema=False)
    async def glama_claim():
        return {
            "$schema": "https://glama.ai/mcp/schemas/connector.json",
            "claim": "glama_claim_OJg8BQpeaKx7ubuSyuE5b-4YQk8j9H-k",
        }

    @router.get("/.well-known/mcp/server-card.json", include_in_schema=False)
    async def mcp_server_card():
        return {
            "serverInfo": SERVER_INFO,
            "authentication": {
                "required": False,
                "schemes": ["bearer", "apiKey"],
                "description": (
                    f"Includes {FREE_DAILY_LIMIT} free live tool calls/day per IP. "
                    f"Upgrade to MarketPulse MCP Pro ($19/mo) for unlimited calls: {MCP_PRO_CHECKOUT_URL}"
                ),
            },
            "tools": MCP_TOOLS,
            "resources": [],
            "prompts": [],
        }

    @router.get("/mcp", tags=["MCP Server"])
    async def mcp_info():
        return {
            "ok": True,
            "protocol": "Model Context Protocol (Streamable HTTP JSON-RPC 2.0)",
            "protocolVersion": PROTOCOL_VERSION,
            "serverInfo": SERVER_INFO,
            "endpoint": "/mcp",
            "serverCard": "/.well-known/mcp/server-card.json",
            "freeDailyCalls": FREE_DAILY_LIMIT,
            "proUpgradeUrl": MCP_PRO_CHECKOUT_URL,
            "tools": [t["name"] for t in MCP_TOOLS],
        }

    @router.delete("/mcp", include_in_schema=False)
    async def mcp_delete_session():
        return Response(status_code=204)

    @router.post("/mcp", tags=["MCP Server"])
    async def mcp_rpc(request: Request):
        try:
            payload = await request.json()
        except Exception:
            return JSONResponse(_rpc_err(None, -32700, "Parse error: invalid JSON body"), status_code=400)

        is_batch = isinstance(payload, list)
        messages = payload if is_batch else [payload]
        responses: list[dict[str, Any]] = []

        for msg in messages:
            if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
                responses.append(_rpc_err(None, -32600, "Invalid JSON-RPC 2.0 request"))
                continue

            method = msg.get("method", "")
            req_id = msg.get("id")
            params = msg.get("params") or {}

            # Notifications have no id and require no JSON-RPC response
            if req_id is None and str(method).startswith("notifications/"):
                continue

            if method == "initialize":
                responses.append(
                    _rpc_ok(
                        req_id,
                        {
                            "protocolVersion": PROTOCOL_VERSION,
                            "capabilities": {
                                "tools": {"listChanged": False},
                            },
                            "serverInfo": SERVER_INFO,
                            "instructions": (
                                f"MarketPulse provides 6 live market, SaaS, gaming, sports, and prediction-market arbitrage tools. "
                                f"Free tier includes {FREE_DAILY_LIMIT} calls/day; pass a Polar.sh Pro API key via Authorization: Bearer <KEY> "
                                f"for unlimited access ({MCP_PRO_CHECKOUT_URL})."
                            ),
                        },
                    )
                )
            elif method == "ping":
                responses.append(_rpc_ok(req_id, {}))
            elif method == "tools/list":
                responses.append(_rpc_ok(req_id, {"tools": MCP_TOOLS}))
            elif method == "resources/list":
                responses.append(_rpc_ok(req_id, {"resources": []}))
            elif method == "prompts/list":
                responses.append(_rpc_ok(req_id, {"prompts": []}))
            elif method == "tools/call":
                tool_name = params.get("name")
                args = params.get("arguments") or {}
                if tool_name not in handlers:
                    responses.append(_rpc_err(req_id, -32602, f"Unknown tool: {tool_name}"))
                    continue

                api_key = _extract_api_key(request, args)
                tier = "free"
                remaining = None
                if api_key:
                    valid = await _validate_polar_key(api_key)
                    if not valid:
                        responses.append(
                            _rpc_ok(
                                req_id,
                                {
                                    "isError": True,
                                    "content": [
                                        {
                                            "type": "text",
                                            "text": (
                                                "Invalid or inactive MarketPulse MCP Pro API key. "
                                                f"Get an active $19/mo Pro key here: {MCP_PRO_CHECKOUT_URL}"
                                            ),
                                        }
                                    ],
                                },
                            )
                        )
                        continue
                    tier = "pro"
                else:
                    allowed, remaining = _check_and_increment_free_quota(request)
                    if not allowed:
                        responses.append(
                            _rpc_ok(
                                req_id,
                                {
                                    "isError": True,
                                    "content": [
                                        {
                                            "type": "text",
                                            "text": (
                                                f"Free daily limit ({FREE_DAILY_LIMIT} calls/day) reached. "
                                                f"Upgrade to MarketPulse MCP Pro ($19/mo) for unlimited calls across all 6 tools: "
                                                f"{MCP_PRO_CHECKOUT_URL} — then pass your Polar license key as "
                                                f"`Authorization: Bearer <YOUR_KEY>` or `?apiKey=<YOUR_KEY>`."
                                            ),
                                        }
                                    ],
                                },
                            )
                        )
                        continue

                try:
                    result_obj = await handlers[tool_name](args)
                    envelope = {
                        "tier": tier,
                        **({"free_calls_remaining_today": remaining} if remaining is not None else {}),
                        "data": result_obj,
                    }
                    responses.append(
                        _rpc_ok(
                            req_id,
                            {
                                "content": [
                                    {
                                        "type": "text",
                                        "text": json.dumps(envelope, ensure_ascii=False, indent=2),
                                    }
                                ],
                                "structuredContent": envelope,
                            },
                        )
                    )
                except Exception as exc:
                    responses.append(
                        _rpc_ok(
                            req_id,
                            {
                                "isError": True,
                                "content": [{"type": "text", "text": f"Tool execution error: {exc}"}],
                            },
                        )
                    )
            else:
                responses.append(_rpc_err(req_id, -32601, f"Method not found: {method}"))

        if not responses:
            return Response(status_code=202)
        body = responses if is_batch else responses[0]
        return JSONResponse(body, headers={"MCP-Protocol-Version": PROTOCOL_VERSION})

    return router
