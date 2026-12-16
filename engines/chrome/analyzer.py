from __future__ import annotations

import math
import re
from collections import defaultdict
from typing import Any, Dict, List

PAIN_RULES: List[tuple[str, str, str]] = [
    (
        "paywall_pricing",
        "Paywall & Pricing Backlash",
        r"\b(paywall|paid\s+only|subscription|expensive|used\s+to\s+be\s+free|now\s+charges|greedy|money\s+grab|premium\s+only|credit\s+card|trial\s+ended|price)\b",
    ),
    (
        "broken_bugs",
        "Broken / Stopped Working",
        r"\b(broken|doesn'?t\s+work|stopped\s+working|not\s+working|crash|crashes|bug|bugs|glitch|error|blank|fails|failed|useless\s+now|update\s+broke)\b",
    ),
    (
        "privacy_ads_bloat",
        "Privacy, Ads & Bloatware",
        r"\b(malware|spyware|adware|tracking|privacy|too\s+many\s+permissions|injects\s+ads|spam|popup|pop-ups|bloat|slows\s+down|memory\s+hog|cpu)\b",
    ),
    (
        "ux_missing_features",
        "Clunky UX & Missing Features",
        r"\b(confusing|ugly|outdated|clunky|hard\s+to\s+use|wish\s+it|missing|doesn'?t\s+support|no\s+option|please\s+add|can'?t\s+even)\b",
    ),
    (
        "support_abandoned",
        "Abandoned / No Developer Support",
        r"\b(abandoned|dead|no\s+support|no\s+reply|never\s+responded|outdated|not\s+maintained|manifest\s+v2|mv2|deprecated)\b",
    ),
]


def analyze_extension_opportunity(profile: Dict[str, Any], reviews: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Computes SaaS Micro-Acquisition & Competitor Disruption Intelligence:
    - Abandoned extension detection (daysSinceUpdate >= 365)
    - Manifest V2 deprecation risk flag
    - Review pain-point categorization across recent reviews
    - Contactability flag (direct supportEmail / websiteUrl present)
    - Opportunity Score (0-100) tailored for Indie Makers & Acquisition Hunters
    """
    users = int(profile.get("users") or 0)
    neg_ratio = float(profile.get("negativeRatioPct") or 0.0)
    days_stale = profile.get("daysSinceUpdate")
    mv = profile.get("manifestVersion")
    has_email = bool(profile.get("supportEmail"))
    has_site = bool(profile.get("websiteUrl"))
    rating = profile.get("rating")

    is_abandoned = bool(days_stale is not None and int(days_stale) >= 365)
    is_mv2_risk = bool(mv == 2)

    bucket_counts: Dict[str, int] = defaultdict(int)
    bucket_quotes: Dict[str, List[str]] = defaultdict(list)
    bucket_labels: Dict[str, str] = {bid: lbl for bid, lbl, _ in PAIN_RULES}
    low_revs = [r for r in reviews if (r.get("rating") is not None and int(r["rating"]) <= 3)]

    for rv in low_revs:
        body = str(rv.get("body") or "").strip()
        if not body:
            continue
        for bid, _lbl, pat in PAIN_RULES:
            if re.search(pat, body, re.I):
                bucket_counts[bid] += 1
                if len(bucket_quotes[bid]) < 2:
                    q = body[:220].strip() + ("..." if len(body) > 220 else "")
                    bucket_quotes[bid].append(q)

    pain_breakdown = []
    n_low = len(low_revs)
    for bid, cnt in sorted(bucket_counts.items(), key=lambda x: x[1], reverse=True):
        pain_breakdown.append({
            "category": bid,
            "label": bucket_labels[bid],
            "mentions": cnt,
            "sharePct": round((cnt / n_low) * 100.0, 1) if n_low else 0.0,
            "sampleQuotes": bucket_quotes[bid],
        })

    # Opportunity Score (0-100):
    # 1) Audience scale (0-35): log10(users) -> 10k=20, 100k=25, 1M=30, 10M=35
    scale_pts = min(35.0, max(0.0, math.log10(max(10, users)) * 5.0))
    # 2) Staleness / Abandonment (0-25)
    stale_pts = 0.0
    if days_stale is not None:
        d = int(days_stale)
        if d >= 730:
            stale_pts = 25.0
        elif d >= 365:
            stale_pts = 20.0
        elif d >= 180:
            stale_pts = 12.0
        elif d >= 90:
            stale_pts = 6.0
    # 3) User frustration / Negative review ratio (0-22)
    pain_pts = min(22.0, neg_ratio * 1.1)
    if rating is not None and float(rating) < 4.0:
        pain_pts = min(22.0, pain_pts + 5.0)
    # 4) Manifest V2 deprecation risk (0-10)
    mv2_pts = 10.0 if is_mv2_risk else 0.0
    # 5) Direct outreach contactability (0-8)
    contact_pts = (5.0 if has_email else 0.0) + (3.0 if has_site else 0.0)

    opp_score = int(round(min(100.0, scale_pts + stale_pts + pain_pts + mv2_pts + contact_pts)))

    tags: List[str] = []
    if users >= 50_000:
        tags.append(f"High Demand ({users:,} users)")
    elif users >= 10_000:
        tags.append(f"Proven Niche ({users:,} users)")
    if is_abandoned:
        tags.append(f"Abandoned ({days_stale}d stale)")
    if is_mv2_risk:
        tags.append("Manifest V2 Risk")
    if neg_ratio >= 15.0:
        tags.append(f"High Frustration ({neg_ratio:.1f}% 1-2★)")
    if has_email:
        tags.append("Direct Email Available")

    return {
        "isAbandoned": is_abandoned,
        "isManifestV2Risk": is_mv2_risk,
        "hasDirectContact": has_email or has_site,
        "recentReviewsSampled": len(reviews),
        "recentLowRatingCount": n_low,
        "topPainPoints": [f"{b['label']} ({b['sharePct']:.0f}%)" for b in pain_breakdown[:3]],
        "painPointBreakdown": pain_breakdown,
        "opportunityTags": tags,
        "opportunityScore": opp_score,
    }
