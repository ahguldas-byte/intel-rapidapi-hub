# MarketPulse & Arbitrage Intelligence — Hosted MCP Server & REST API

Give Claude, Cursor, Windsurf, ChatGPT, and custom AI agents **live, browserless market & arbitrage intelligence** across 6 high-signal data sources — zero setup, instant Streamable HTTP MCP.

- **Hosted MCP Endpoint (Streamable HTTP):** `https://intel-rapidapi-hub.onrender.com/mcp`
- **Glama.ai Listing:** `https://glama.ai/mcp/connectors/com.onrender.intel-rapidapi-hub/market-pulse-and-arbitrage-intelligence-mcp`
- **MCP Server Card:** `https://intel-rapidapi-hub.onrender.com/.well-known/mcp/server-card.json`
- **RapidAPI Hub (REST):** `https://rapidapi.com/AhmetG%C3%BClda%C5%9F/api/marketpulse-arbitrage-intelligence-api`
- **Apify Store Actors:** `https://apify.com/ahguldas`
- **Pricing:** **5 Free live tool calls / day** (no key required) • **[MarketPulse MCP Pro — $19/mo Unlimited API Key](https://buy.polar.sh/polar_cl_MuOq8vRWSotTcDv0LJEYlZcwWhXyFUolwooL34cWQ37)**

---

## 6 Live MCP Tools Included

| Tool Name | What It Does |
|---|---|
| `get_polymarket_kalshi_arbitrage` | Matches active Polymarket & Kalshi prediction markets live to detect cross-exchange `TRUE_ARBITRAGE` spreads & ROI %. |
| `analyze_shopify_app_pain_points` | Searches the Shopify App Store and mines 1-star negative reviews to surface SaaS gaps & merchant complaints. |
| `analyze_chrome_extension_saas` | Extracts Chrome Web Store developer emails, exact user counts, MV2/MV3 manifest risk & Acquisition Opportunity Scores. |
| `analyze_steam_game_pain_points` | Estimates Steam gross revenue (Boxleiter model), live concurrent players & Valve 2026 negative review pain-points. |
| `analyze_apple_app_store_pain_points` | Queries iTunes Search / Top Grossing charts & RSS customer reviews to discover iOS app opportunities. |
| `get_football_lineup_shock` | Fetches ESPN confirmed starting XI lineups, missing key-player shock scores & live match stats. |

---

## Quick Connect (Cursor, Claude Desktop, Windsurf, Antigravity)

Add this to your MCP config (`mcp.json` / `claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "marketpulse": {
      "url": "https://intel-rapidapi-hub.onrender.com/mcp",
      "headers": {
        "Authorization": "Bearer YOUR_POLAR_PRO_KEY_OPTIONAL"
      }
    }
  }
}
```

- Leave out `headers` to try **5 free live calls/day** immediately.
- For **unlimited monthly access ($19/mo)** across all 6 tools, grab your instant Polar.sh license key here:
  **[Get MarketPulse MCP Pro ($19/mo)](https://buy.polar.sh/polar_cl_MuOq8vRWSotTcDv0LJEYlZcwWhXyFUolwooL34cWQ37)**

---

## License
MIT
