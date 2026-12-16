import asyncio
import json
import httpx
import app as hub_app

async def main():
    transport = httpx.ASGITransport(app=hub_app.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # 1. Server card discovery
        sc = await client.get("/.well-known/mcp/server-card.json")
        assert sc.status_code == 200, f"server card failed: {sc.status_code}"
        card = sc.json()
        assert len(card["tools"]) == 6, f"expected 6 tools, got {len(card['tools'])}"
        print("[1/5] Server card OK (6 tools)")

        # 2. MCP initialize
        init_res = await client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "test", "version": "1.0"}},
            },
        )
        assert init_res.status_code == 200
        init_data = init_res.json()
        assert init_data["result"]["serverInfo"]["name"] == "marketpulse-intelligence-mcp"
        print("[2/5] MCP initialize OK")

        # 3. MCP tools/list
        list_res = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        assert list_res.status_code == 200
        tools = list_res.json()["result"]["tools"]
        names = [t["name"] for t in tools]
        assert "get_polymarket_kalshi_arbitrage" in names
        assert "analyze_shopify_app_pain_points" in names
        assert "analyze_chrome_extension_saas" in names
        assert "analyze_steam_game_pain_points" in names
        assert "analyze_apple_app_store_pain_points" in names
        assert "get_football_lineup_shock" in names
        print("[3/5] MCP tools/list OK (6/6 tools registered)")

        # 4. Live tools/call (Apple App Store — fast & works from any region)
        call_res = await client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "analyze_apple_app_store_pain_points",
                    "arguments": {"query": "habit tracker", "limit": 1, "country": "us"},
                },
            },
        )
        assert call_res.status_code == 200
        call_data = call_res.json()["result"]
        assert not call_data.get("isError"), f"tool call error: {call_data}"
        payload = json.loads(call_data["content"][0]["text"])
        assert payload["tier"] == "free"
        assert payload["data"]["ok"] is True
        assert payload["data"]["count"] >= 1
        print(f"[4/5] Live MCP tools/call OK (apps={payload['data']['count']}, remaining={payload['free_calls_remaining_today']})")

        # 5. Invalid Polar key rejected cleanly
        bad_key = await client.post(
            "/mcp",
            headers={"Authorization": "Bearer INVALID-KEY-12345"},
            json={
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "get_football_lineup_shock", "arguments": {"limit": 1}},
            },
        )
        assert bad_key.status_code == 200
        assert bad_key.json()["result"]["isError"] is True
        print("[5/5] Invalid Polar Pro key guard OK")

    print("ALL_MCP_E2E_TESTS_PASSED")

if __name__ == "__main__":
    asyncio.run(main())
