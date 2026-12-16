"""Cross-venue Polymarket vs Kalshi market matcher & arbitrage/spread calculator."""

from __future__ import annotations

import math
import re
from collections import Counter
from datetime import datetime, timezone
from typing import Any

STOPWORDS = {
    "will", "the", "a", "an", "in", "on", "of", "to", "for", "by", "at", "be",
    "is", "are", "was", "were", "has", "have", "had", "do", "does", "did",
    "this", "that", "it", "its", "or", "and", "as", "from", "with", "into",
    "before", "after", "during", "between", "under", "over", "more", "less",
    "than", "end", "next", "new", "any", "who", "what", "when", "where", "which",
    "yes", "no", "market", "contract", "event", "price", "win", "winner",
    "happen", "reach", "hit", "close", "above", "below", "at least", "least",
}

SYNONYMS: dict[str, str] = {
    "btc": "bitcoin",
    "eth": "ethereum",
    "sol": "solana",
    "doge": "dogecoin",
    "fed": "federalreserve",
    "fomc": "federalreserve",
    "bps": "basispoints",
    "gop": "republican",
    "dem": "democrat",
    "dems": "democrat",
    "democrats": "democrat",
    "republicans": "republican",
    "potus": "president",
    "presidential": "president",
    "us": "usa",
    "u.s.": "usa",
    "u.s": "usa",
    "united": "usa",
    "cpi": "inflation",
    "jan": "january",
    "feb": "february",
    "mar": "march",
    "apr": "april",
    "jun": "june",
    "jul": "july",
    "aug": "august",
    "sep": "september",
    "sept": "september",
    "oct": "october",
    "nov": "november",
    "dec": "december",
    "cuts": "cut",
    "cutting": "cut",
    "hikes": "hike",
    "hiking": "hike",
    "wins": "win",
    "winning": "win",
    "rates": "rate",
    "tariffs": "tariff",
    "elections": "election",
    "nominated": "nominee",
    "nominate": "nominee",
    "nomination": "nominee",
    "championship": "champion",
    "finals": "champion",
    # NBA city <-> team nickname normalization for Polymarket vs Kalshi game/futures matching
    "spurs": "sanantonio",
    "cavaliers": "cleveland",
    "cavs": "cleveland",
    "lakers": "lalakers",
    "clippers": "laclippers",
    "celtics": "boston",
    "nuggets": "denver",
    "warriors": "goldenstate",
    "knicks": "nyknicks",
    "nets": "brooklyn",
    "thunder": "oklahomacity",
    "okc": "oklahomacity",
    "bucks": "milwaukee",
    "mavericks": "dallas",
    "mavs": "dallas",
    "heat": "miami",
    "suns": "phoenix",
    "76ers": "philadelphia",
    "sixers": "philadelphia",
    "rockets": "houston",
    "grizzlies": "memphis",
    "timberwolves": "minnesota",
    "wolves": "minnesota",
    "pacers": "indiana",
    "magic": "orlando",
    "pistons": "detroit",
    "hawks": "atlanta",
    "bulls": "chicago",
    "raptors": "toronto",
    "hornets": "charlotte",
    "wizards": "washington",
    "pelicans": "neworleans",
    "blazers": "portland",
    "kings": "sacramento",
    "jazz": "utah",
}

MONTHS = {
    "january", "february", "march", "april", "may", "june",
    "july", "august", "september", "october", "november", "december",
    "q1", "q2", "q3", "q4",
}

DIRECTION_POS = {"above", "over", "exceed", "more", "higher", "hike", "increase", "rise", "up", "reach", "hit"}
DIRECTION_NEG = {"below", "under", "less", "lower", "cut", "decrease", "drop", "fall", "down", "dip"}
LONG_HORIZON_WORDS = {"decade", "century", "ever", "lifetime"}


def _parse_iso_date(val: Any) -> datetime | None:
    if not val or not isinstance(val, str):
        return None
    s = val.strip()
    if not s:
        return None
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def _expand_number_shorthand(text: str) -> str:
    """Convert $100k -> 100000, $1.5m -> 1500000, 100,000 -> 100000."""
    s = text.lower()
    s = re.sub(r"(\d),(\d{3})", r"\1\2", s)
    s = re.sub(r"(\d),(\d{3})", r"\1\2", s)

    def _repl_k(m: re.Match[str]) -> str:
        val = float(m.group(1)) * 1000
        return str(int(val)) if val.is_integer() else str(val)

    def _repl_m(m: re.Match[str]) -> str:
        val = float(m.group(1)) * 1_000_000
        return str(int(val)) if val.is_integer() else str(val)

    s = re.sub(r"\$?(\d+(?:\.\d+)?)\s*k\b", _repl_k, s)
    s = re.sub(r"\$?(\d+(?:\.\d+)?)\s*(?:m|million)\b", _repl_m, s)
    s = s.replace("federal reserve", "federalreserve")
    s = s.replace("united states", "usa")
    s = s.replace("interest rate", "interestrate")
    s = s.replace("basis points", "basispoints")
    s = s.replace("s&p 500", "sp500").replace("s&p500", "sp500")
    s = s.replace("san antonio", "sanantonio")
    s = s.replace("golden state", "goldenstate")
    s = s.replace("oklahoma city", "oklahomacity")
    s = s.replace("new orleans", "neworleans")
    s = s.replace("los angeles lakers", "lalakers").replace("la lakers", "lalakers")
    s = s.replace("los angeles clippers", "laclippers").replace("la clippers", "laclippers")
    s = s.replace("new york knicks", "nyknicks")
    s = s.replace("no change", "nochange").replace("hold rates", "nochange").replace("maintain", "nochange")
    return s


def _tokenize(text: str) -> list[str]:
    s = _expand_number_shorthand(text)
    raw = re.findall(r"[a-z0-9]+(?:\.[0-9]+)?", s)
    out: list[str] = []
    for tok in raw:
        mapped = SYNONYMS.get(tok, tok)
        if mapped in STOPWORDS or len(mapped) <= 1:
            continue
        out.append(mapped)
    return out


def _extract_features(market: dict[str, Any]) -> dict[str, Any]:
    ev_title = str(market.get("eventTitle") or "")
    question = str(market.get("question") or "")
    outcome = str(market.get("outcomeLabel") or "")
    full_text = f"{ev_title} {question} {outcome}"
    expanded = _expand_number_shorthand(full_text)

    tokens = set(_tokenize(full_text))
    outcome_tokens = set(_tokenize(outcome))

    years = set(re.findall(r"\b(202[4-9]|203[0-5])\b", expanded))
    months = tokens & MONTHS
    # Extract meaningful numeric thresholds (excluding years)
    all_nums = set(re.findall(r"\b\d+(?:\.\d+)?\b", expanded))
    thresholds = {n for n in all_nums if n not in years}

    raw_words = set(re.findall(r"[a-z]+", expanded))
    has_pos = bool(raw_words & DIRECTION_POS)
    has_neg = bool(raw_words & DIRECTION_NEG)
    has_long_horizon = bool(raw_words & LONG_HORIZON_WORDS)
    is_range = bool(
        "price range" in expanded
        or "between " in expanded
        or re.search(r"\b\d+(?:\.\d+)?\s+to\s+\d+(?:\.\d+)?\b", expanded)
    )
    is_nomination = bool(
        {"nominee", "nomination", "nominate", "primary"} & raw_words
    )
    end_dt = _parse_iso_date(market.get("endDate"))

    return {
        "tokens": tokens,
        "outcome_tokens": outcome_tokens,
        "years": years,
        "months": months,
        "thresholds": thresholds,
        "has_pos": has_pos,
        "has_neg": has_neg,
        "has_long_horizon": has_long_horizon,
        "is_range": is_range,
        "is_nomination": is_nomination,
        "end_dt": end_dt,
    }


def _compute_idf(all_feats: list[dict[str, Any]]) -> dict[str, float]:
    doc_freq: Counter[str] = Counter()
    n = max(1, len(all_feats))
    for f in all_feats:
        for tok in f["tokens"]:
            doc_freq[tok] += 1
    return {tok: math.log((n + 1.0) / (df + 1.0)) + 1.0 for tok, df in doc_freq.items()}


def _pair_similarity(
    f_a: dict[str, Any],
    f_b: dict[str, Any],
    m_a: dict[str, Any],
    m_b: dict[str, Any],
    idf: dict[str, float],
) -> float:
    toks_a: set[str] = f_a["tokens"]
    toks_b: set[str] = f_b["tokens"]
    if len(toks_a) < 2 or len(toks_b) < 2:
        return 0.0

    shared = toks_a & toks_b
    if len(shared) < 2:
        return 0.0

    # Hard guard 1: Explicit years must not conflict (e.g. 2026 vs 2027)
    if f_a["years"] and f_b["years"] and not (f_a["years"] & f_b["years"]):
        return 0.0

    # Hard guard 1b: Resolution horizon compatibility ("end of decade" vs single year, or >150 days apart)
    if f_a["has_long_horizon"] != f_b["has_long_horizon"]:
        return 0.0
    if f_a["end_dt"] is not None and f_b["end_dt"] is not None:
        days_apart = abs((f_a["end_dt"] - f_b["end_dt"]).days)
        if days_apart > 150:
            return 0.0

    # Hard guard 2: Explicit target months/quarters must not conflict
    if f_a["months"] and f_b["months"] and not (f_a["months"] & f_b["months"]):
        return 0.0

    # Hard guard 3: Numeric thresholds (e.g., $100k vs $150k, 25 bps vs 50 bps) must overlap
    if f_a["thresholds"] and f_b["thresholds"] and not (f_a["thresholds"] & f_b["thresholds"]):
        return 0.0

    # Hard guard 3b: Range contract ("$46,000 to $46,249.99") must never match an open-ended threshold ("above $46,000")
    # and two range contracts must have identical range bounds (not just a touching endpoint like 44k-46k vs 46k-46.25k)
    if f_a["is_range"] != f_b["is_range"]:
        return 0.0
    if f_a["is_range"] and f_b["is_range"] and f_a["thresholds"] != f_b["thresholds"]:
        return 0.0

    # Hard guard 3c: Party nomination primary must never match general presidential election
    if f_a["is_nomination"] != f_b["is_nomination"]:
        return 0.0

    # Hard guard 4: Opposite directional markets ("above $100k" vs "below $100k", "hike" vs "cut")
    if (f_a["has_pos"] and not f_a["has_neg"]) and (f_b["has_neg"] and not f_b["has_pos"]):
        return 0.0
    if (f_a["has_neg"] and not f_a["has_pos"]) and (f_b["has_pos"] and not f_b["has_neg"]):
        return 0.0

    # Hard guard 5: Multi-choice sub-labels (candidate names / teams / specific targets)
    # If both markets specify a distinct outcomeLabel, require overlap in outcome tokens
    out_a: set[str] = f_a["outcome_tokens"]
    out_b: set[str] = f_b["outcome_tokens"]
    if out_a and out_b:
        if not (out_a & out_b):
            return 0.0
    elif out_a and not (out_a & toks_b):
        return 0.0
    elif out_b and not (out_b & toks_a):
        return 0.0

    # Weighted cosine / Jaccard blend using IDF weights
    w_shared = sum(idf.get(t, 1.0) for t in shared)
    w_a = sum(idf.get(t, 1.0) for t in toks_a)
    w_b = sum(idf.get(t, 1.0) for t in toks_b)
    if w_a <= 0 or w_b <= 0:
        return 0.0

    weighted_dice = (2.0 * w_shared) / (w_a + w_b)
    weighted_overlap = w_shared / min(w_a, w_b)
    score = 0.65 * weighted_dice + 0.35 * weighted_overlap

    # Category consistency adjustment
    cat_a = m_a.get("category") or "other"
    cat_b = m_b.get("category") or "other"
    if cat_a != "other" and cat_b != "other":
        if cat_a == cat_b:
            score += 0.05
        else:
            score -= 0.12

    # Bonus for matching exact outcome label tokens (e.g., same candidate / threshold)
    if out_a and out_b and (out_a & out_b):
        score += 0.07

    return round(min(0.99, max(0.0, score)), 4)


def _evaluate_arbitrage(poly: dict[str, Any], kalshi: dict[str, Any], confidence: float) -> dict[str, Any]:
    """Calculate midpoint divergence and executable cross-venue YES+NO arbitrage."""
    p_yes = float(poly["yesPrice"])
    k_yes = float(kalshi["yesPrice"])
    price_diff_pct = round(abs(p_yes - k_yes) * 100.0, 2)

    # Use real orderbook asks when both venues provide valid ask prices; otherwise midpoint estimate
    p_yes_ask = poly.get("yesAsk")
    p_no_ask = poly.get("noAsk")
    k_yes_ask = kalshi.get("yesAsk")
    k_no_ask = kalshi.get("noAsk")

    has_orderbook = all(
        v is not None and 0.001 < float(v) < 0.999
        for v in (p_yes_ask, p_no_ask, k_yes_ask, k_no_ask)
    )

    if has_orderbook:
        pricing_basis = "orderbook_ask"
        cost_poly_yes_kalshi_no = float(p_yes_ask) + float(k_no_ask)
        cost_kalshi_yes_poly_no = float(k_yes_ask) + float(p_no_ask)
        leg_a = (f"Buy YES on Polymarket @ {float(p_yes_ask):.3f} + Buy NO on Kalshi @ {float(k_no_ask):.3f}", cost_poly_yes_kalshi_no)
        leg_b = (f"Buy YES on Kalshi @ {float(k_yes_ask):.3f} + Buy NO on Polymarket @ {float(p_no_ask):.3f}", cost_kalshi_yes_poly_no)
    else:
        pricing_basis = "midpoint_estimate"
        cost_poly_yes_kalshi_no = p_yes + float(kalshi["noPrice"])
        cost_kalshi_yes_poly_no = k_yes + float(poly["noPrice"])
        leg_a = (f"Buy YES on Polymarket @ {p_yes:.3f} + Buy NO on Kalshi @ {float(kalshi['noPrice']):.3f}", cost_poly_yes_kalshi_no)
        leg_b = (f"Buy YES on Kalshi @ {k_yes:.3f} + Buy NO on Polymarket @ {float(poly['noPrice']):.3f}", cost_kalshi_yes_poly_no)

    best_action, best_cost = leg_a if leg_a[1] <= leg_b[1] else leg_b
    best_cost = round(best_cost, 4)

    if best_cost > 0 and best_cost < 1.0:
        gross_arb_roi_pct = round(((1.0 - best_cost) / best_cost) * 100.0, 2)
    else:
        gross_arb_roi_pct = 0.0

    if gross_arb_roi_pct >= 0.5 and pricing_basis == "orderbook_ask":
        signal_type = "TRUE_ARBITRAGE"
    elif gross_arb_roi_pct >= 2.0:
        signal_type = "POTENTIAL_ARBITRAGE"
    elif price_diff_pct >= 4.0:
        signal_type = "HIGH_DIVERGENCE"
    else:
        signal_type = "PRICE_ALIGNMENT"

    cheaper_yes_venue = "polymarket" if p_yes < k_yes else ("kalshi" if k_yes < p_yes else "equal")
    combined_vol_24h = round((poly.get("volume24hUsd") or 0.0) + (kalshi.get("volume24hUsd") or 0.0), 2)
    combined_liq = round((poly.get("liquidityUsd") or 0.0) + (kalshi.get("liquidityUsd") or 0.0), 2)

    return {
        "recordType": "arbitrage_pair",
        "platform": "polymarket_vs_kalshi",
        "signalType": signal_type,
        "matchConfidence": confidence,
        "category": poly.get("category") if poly.get("category") != "other" else kalshi.get("category", "other"),
        "eventTitle": poly.get("eventTitle") or kalshi.get("eventTitle"),
        "question": f"PM: {poly['question']}  ||  KS: {kalshi['question']}",
        "impliedProbabilityPct": round(((p_yes + k_yes) / 2.0) * 100.0, 2),
        "polymarketYesPct": poly["impliedProbabilityPct"],
        "kalshiYesPct": kalshi["impliedProbabilityPct"],
        "priceDiffPct": price_diff_pct,
        "cheaperYesVenue": cheaper_yes_venue,
        "pricingBasis": pricing_basis,
        "bestArbCombinedCost": best_cost,
        "grossArbitrageRoiPct": gross_arb_roi_pct,
        "suggestedTrade": best_action,
        "volume24hUsd": combined_vol_24h,
        "liquidityUsd": combined_liq,
        "url": poly["url"],
        "polymarket": {
            "marketId": poly["marketId"],
            "question": poly["question"],
            "outcomeLabel": poly["outcomeLabel"],
            "yesPrice": poly["yesPrice"],
            "yesBid": poly["yesBid"],
            "yesAsk": poly["yesAsk"],
            "noAsk": poly["noAsk"],
            "volume24hUsd": poly["volume24hUsd"],
            "liquidityUsd": poly["liquidityUsd"],
            "url": poly["url"],
        },
        "kalshi": {
            "marketId": kalshi["marketId"],
            "question": kalshi["question"],
            "outcomeLabel": kalshi["outcomeLabel"],
            "yesPrice": kalshi["yesPrice"],
            "yesBid": kalshi["yesBid"],
            "yesAsk": kalshi["yesAsk"],
            "noAsk": kalshi["noAsk"],
            "volume24hUsd": kalshi["volume24hUsd"],
            "liquidityUsd": kalshi["liquidityUsd"],
            "openInterestUsd": kalshi["openInterestUsd"],
            "url": kalshi["url"],
        },
        "scrapedAt": datetime.now(timezone.utc).isoformat(),
    }


def find_cross_market_pairs(
    poly_markets: list[dict[str, Any]],
    kalshi_markets: list[dict[str, Any]],
    min_confidence: float = 0.55,
    min_divergence_pct: float = 0.5,
    max_pairs: int = 50,
) -> list[dict[str, Any]]:
    """Find 1-to-1 matched Polymarket vs Kalshi pairs and rank by arbitrage edge & divergence."""
    if not poly_markets or not kalshi_markets:
        return []

    poly_feats = [_extract_features(m) for m in poly_markets]
    kalshi_feats = [_extract_features(m) for m in kalshi_markets]
    idf = _compute_idf(poly_feats + kalshi_feats)

    # Inverted index on Kalshi tokens for fast candidate retrieval
    kalshi_inv: dict[str, list[int]] = {}
    for j, feat in enumerate(kalshi_feats):
        for tok in feat["tokens"]:
            kalshi_inv.setdefault(tok, []).append(j)

    candidates: list[tuple[float, int, int]] = []
    for i, pf in enumerate(poly_feats):
        hit_counts: Counter[int] = Counter()
        for tok in pf["tokens"]:
            for j in kalshi_inv.get(tok, ()):
                hit_counts[j] += 1
        for j, hits in hit_counts.items():
            if hits < 2:
                continue
            sim = _pair_similarity(pf, kalshi_feats[j], poly_markets[i], kalshi_markets[j], idf)
            if sim >= min_confidence:
                candidates.append((sim, i, j))

    # Greedy 1-to-1 matching by highest confidence first
    candidates.sort(key=lambda x: x[0], reverse=True)
    used_poly: set[int] = set()
    used_kalshi: set[int] = set()
    pairs: list[dict[str, Any]] = []

    for sim, i, j in candidates:
        if i in used_poly or j in used_kalshi:
            continue
        pair = _evaluate_arbitrage(poly_markets[i], kalshi_markets[j], sim)
        used_poly.add(i)
        used_kalshi.add(j)
        if pair["priceDiffPct"] >= min_divergence_pct or pair["grossArbitrageRoiPct"] > 0:
            pairs.append(pair)

    # Rank: true arbitrage first, then highest gross ROI, then price divergence, then combined volume
    signal_priority = {
        "TRUE_ARBITRAGE": 4,
        "POTENTIAL_ARBITRAGE": 3,
        "HIGH_DIVERGENCE": 2,
        "PRICE_ALIGNMENT": 1,
    }
    pairs.sort(
        key=lambda p: (
            signal_priority.get(p["signalType"], 0),
            p["grossArbitrageRoiPct"],
            p["priceDiffPct"],
            p["volume24hUsd"],
        ),
        reverse=True,
    )
    return pairs[:max_pairs]
