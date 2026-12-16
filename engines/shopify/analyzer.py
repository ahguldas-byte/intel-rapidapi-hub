from __future__ import annotations

import math
import re
from collections import defaultdict
from datetime import datetime
from typing import Any, Dict, List


PAIN_POINT_RULES: List[tuple[str, str, str]] = [
    (
        "pricing_billing",
        "Pricing & Unexpected Billing",
        r"\b(expensive|overpriced|price\s+hike|price\s+increase|hidden\s+fee|charged|billing|invoice|paywall|too\s+much\s+money|rip\s*off|greedy|costly|upgrade\s+just\s+to|doubled\s+the\s+price)\b",
    ),
    (
        "bugs_crashes",
        "Bugs, Broken Sync & Reliability",
        r"\b(bug|bugs|broken|crash|error|glitch|doesn'?t\s+work|stopped\s+working|not\s+working|sync\s+fail|failed\s+to|breaks\s+checkout|broke\s+my|unreliable|malfunction)\b",
    ),
    (
        "support_unresponsive",
        "Slow / Unhelpful Support",
        r"\b(support|customer\s+service|no\s+reply|no\s+response|never\s+replied|ignored|unhelpful|rude|ai\s+bot|chatbot|ticket|days\s+to\s+respond|ghosted|terrible\s+service)\b",
    ),
    (
        "cancellation_lockin",
        "Cancellation & Refund Friction",
        r"\b(cancel|uninstall|refund|still\s+charging|charged\s+after|refused\s+to\s+refund|locked\s+in|contract|trapped|hard\s+to\s+cancel|deleted\s+the\s+app)\b",
    ),
    (
        "theme_speed_impact",
        "Store Speed & Theme Code Mess",
        r"\b(slow|slows\s+down|page\s+speed|core\s+web\s+vitals|laggy|heavy\s+script|leftover\s+code|broke\s+my\s+theme|messed\s+up\s+my\s+theme|theme\s+code|loading\s+time)\b",
    ),
    (
        "ux_setup_hard",
        "Clunky UX & Hard Setup",
        r"\b(confusing|complicated|hard\s+to\s+use|not\s+intuitive|clunky|outdated\s+ui|difficult\s+to\s+set\s+up|steep\s+learning|terrible\s+interface|messy\s+dashboard)\b",
    ),
    (
        "missing_features",
        "Missing Core Features",
        r"\b(missing|doesn'?t\s+support|does\s+not\s+support|cannot\s+even|can'?t\s+even|no\s+way\s+to|wish\s+it|would\s+be\s+nice|lacks|limited\s+customization|basic\s+feature)\b",
    ),
    (
        "integration_issues",
        "Multi-Currency / Markets / Integration Gaps",
        r"\b(shopify\s+markets|multi-?currency|pos\b|checkout\s+extensibility|klaviyo|meta\s+pixel|google\s+analytics|webhook|api\s+limit|third-?party|translation|language)\b",
    ),
]

FEATURE_REQUEST_RE = re.compile(
    r"([^.!?]*\b(?:wish\s+(?:it|they|there)|would\s+be\s+(?:great|nice|better)\s+if|please\s+add|needs?\s+(?:to\s+add|a\s+way|support\s+for)|doesn'?t\s+support|does\s+not\s+support|no\s+way\s+to|missing\s+basic|should\s+allow)\b[^.!?]*[.!?]?)",
    re.I,
)


def analyze_pain_points(app_data: Dict[str, Any], neg_reviews: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Deterministic, zero-LLM-cost SaaS Competitor Intelligence analyzer:
    - Classifies 1-2 star merchant complaints into 8 B2B pain-point buckets with verbatim quotes.
    - Extracts concrete feature requests straight from merchant text.
    - Computes Developer Reply Rate (%) and a 0-100 Disruption Opportunity Score.
    """
    n_rev = len(neg_reviews)
    bucket_counts: Dict[str, int] = defaultdict(int)
    bucket_quotes: Dict[str, List[str]] = defaultdict(list)
    bucket_labels: Dict[str, str] = {bid: lbl for bid, lbl, _ in PAIN_POINT_RULES}
    feature_requests: List[str] = []
    replied_cnt = 0

    for rv in neg_reviews:
        body = str(rv.get("body") or "").strip()
        if rv.get("hasDeveloperReply"):
            replied_cnt += 1
        if not body:
            continue

        for bid, _lbl, pat in PAIN_POINT_RULES:
            if re.search(pat, body, re.I):
                bucket_counts[bid] += 1
                if len(bucket_quotes[bid]) < 2:
                    quote = body[:220].strip()
                    if len(body) > 220:
                        quote += "..."
                    bucket_quotes[bid].append(quote)

        if len(feature_requests) < 6:
            for m_fr in FEATURE_REQUEST_RE.finditer(body):
                sent = " ".join(m_fr.group(1).split()).strip()
                if 20 <= len(sent) <= 220 and sent not in feature_requests:
                    feature_requests.append(sent)
                    if len(feature_requests) >= 6:
                        break

    breakdown: List[Dict[str, Any]] = []
    for bid, cnt in sorted(bucket_counts.items(), key=lambda x: x[1], reverse=True):
        breakdown.append({
            "category": bid,
            "label": bucket_labels[bid],
            "mentions": cnt,
            "sharePct": round((cnt / n_rev) * 100.0, 1) if n_rev else 0.0,
            "sampleQuotes": bucket_quotes[bid],
        })

    top_pain_points = [f"{b['label']} ({b['sharePct']:.0f}%)" for b in breakdown[:3]]
    reply_rate_pct = round((replied_cnt / n_rev) * 100.0, 1) if n_rev > 0 else None

    # Disruption Opportunity Score (0-100):
    # High score = strong proven merchant demand + high pricing + elevated 1-2★ pain + neglected support + legacy incumbent
    tot_rev = int(app_data.get("totalReviews") or 0)
    neg_ratio = float(app_data.get("negativeRatioPct") or 0.0)
    min_paid = app_data.get("lowestPaidMonthlyUsd")
    launched = str(app_data.get("launchedDate") or "")

    # 1) Demand score (0-30): log-scaled total review volume
    demand_pts = min(30.0, math.log10(tot_rev + 1.0) * 10.0) if tot_rev > 0 else 0.0

    # 2) Pain intensity (0-30): higher 1-2★ percentage & pricing/support/bug concentration
    pain_pts = min(22.0, neg_ratio * 1.45)
    if bucket_counts.get("pricing_billing", 0) >= 2 or bucket_counts.get("bugs_crashes", 0) >= 2:
        pain_pts += 5.0
    if bucket_counts.get("support_unresponsive", 0) >= 2:
        pain_pts += 3.0
    pain_pts = min(30.0, pain_pts)

    # 3) Monetization headroom (0-20): higher paid plan price = easier to undercut/differentiate
    if min_paid is not None and float(min_paid) >= 29.0:
        price_pts = 20.0
    elif min_paid is not None and float(min_paid) >= 15.0:
        price_pts = 15.0
    elif min_paid is not None and float(min_paid) >= 5.0:
        price_pts = 10.0
    else:
        price_pts = 5.0

    # 4) Developer neglect / responsiveness gap (0-12)
    if reply_rate_pct is None:
        neglect_pts = 4.0
    elif reply_rate_pct <= 20.0:
        neglect_pts = 12.0
    elif reply_rate_pct <= 50.0:
        neglect_pts = 8.0
    else:
        neglect_pts = 3.0

    # 5) Legacy incumbent age bonus (0-8): older apps (>=4 years) often carry UX/pricing debt
    age_pts = 3.0
    m_yr = re.search(r"(20\d{2})", launched)
    if m_yr:
        age_years = max(0, datetime.now().year - int(m_yr.group(1)))
        age_pts = min(8.0, float(age_years) * 1.3)

    opp_score = int(round(min(100.0, max(0.0, demand_pts + pain_pts + price_pts + neglect_pts + age_pts))))

    return {
        "negativeReviewsAnalyzed": n_rev,
        "developerReplyRatePct": reply_rate_pct,
        "topPainPoints": top_pain_points,
        "painPointBreakdown": breakdown,
        "featureRequests": feature_requests,
        "disruptionOpportunityScore": opp_score,
    }
