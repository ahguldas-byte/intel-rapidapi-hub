"""Live E2E Test Suite + OpenAPI 3.0 Spec Exporter for MarketPulse & Arbitrage RapidAPI Hub."""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
from app import app


def main() -> None:
    # 1. Export clean OpenAPI 3.0 spec for 1-click RapidAPI Studio import
    spec = app.openapi()
    spec["servers"] = [{"url": "https://intel-rapidapi-hub.onrender.com", "description": "Production Render Server"}]
    out_spec = ROOT / "openapi-rapidapi.json"
    out_spec.write_text(json.dumps(spec, indent=2), encoding="utf-8")
    v1_paths = [p for p in spec["paths"] if p.startswith("/v1/")]
    assert len(v1_paths) == 6, f"Expected 6 /v1/ endpoints, got {v1_paths}"
    print(f"[PASS] 1. Exported OpenAPI spec ({len(v1_paths)} /v1/ endpoints) -> {out_spec.name}")

    client = TestClient(app)

    # 2. Health & RapidAPI Proxy Secret guard
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["ok"] is True

    os.environ["RAPIDAPI_PROXY_SECRET"] = "test_rapid_secret_2026"
    try:
        r_forbid = client.get("/v1/steam-games/intel?query=hades&limit=1")
        assert r_forbid.status_code == 403, f"Expected 403 without secret, got {r_forbid.status_code}"
        print("[PASS] 2. RapidAPI Proxy Secret middleware enforced (403 blocked unauthorized call)")

        hdr = {"X-RapidAPI-Proxy-Secret": "test_rapid_secret_2026"}

        # 3. Live Steam Games Intel
        rs = client.get("/v1/steam-games/intel?query=roguelike&limit=2&max_reviews=10", headers=hdr)
        assert rs.status_code == 200 and rs.json()["count"] >= 1, rs.text[:300]
        print(f"[PASS] 3. Live /v1/steam-games/intel -> {rs.json()['count']} games ({rs.json()['games'][0]['name']})")

        # 4. Live Apple App Store Intel
        ra = client.get("/v1/appstore/intel?query=notion&country=us&limit=2", headers=hdr)
        assert ra.status_code == 200 and ra.json()["count"] >= 1, ra.text[:300]
        print(f"[PASS] 4. Live /v1/appstore/intel -> {ra.json()['count']} apps ({ra.json()['apps'][0]['name']})")

        # 5. Live Football Lineup Shock
        rf = client.get("/v1/football/lineup-shock?leagues=eng.1,esp.1,uefa.champions&limit=3", headers=hdr)
        assert rf.status_code == 200 and rf.json()["ok"] is True, rf.text[:300]
        print(f"[PASS] 5. Live /v1/football/lineup-shock -> {rf.json()['count']} matches")

        # 6. Live Shopify App Store Intel
        rsh = client.get("/v1/shopify-apps/intel?query=order+export&limit=2", headers=hdr)
        assert rsh.status_code == 200 and rsh.json()["count"] >= 1, rsh.text[:300]
        print(f"[PASS] 6. Live /v1/shopify-apps/intel -> {rsh.json()['count']} apps")

        # 7. Live Chrome Web Store Intel
        rc = client.get("/v1/chrome-extensions/intel?query=shopify&limit=2", headers=hdr)
        assert rc.status_code == 200 and rc.json()["ok"] is True, rc.text[:300]
        print(f"[PASS] 7. Live /v1/chrome-extensions/intel -> {rc.json()['count']} extensions")

        # 8. Polymarket vs Kalshi Arbitrage (geo-blocked on TR ISP; full live runs on US Render Cloud)
        rp = client.get("/v1/polymarket-kalshi/arbitrage?max_markets=40&min_divergence_pct=1.0", headers=hdr)
        assert rp.status_code == 200 and rp.json()["ok"] is True, rp.text[:300]
        pj = rp.json()
        print(f"[PASS] 8. /v1/polymarket-kalshi/arbitrage -> HTTP 200 (Poly={pj['polymarket_count']}, Kalshi={pj['kalshi_count']}, Pairs={pj['matched_pairs_count']})")

        print("ALL_6_RAPIDAPI_ENDPOINTS_VERIFIED")
    finally:
        os.environ.pop("RAPIDAPI_PROXY_SECRET", None)


if __name__ == "__main__":
    main()
