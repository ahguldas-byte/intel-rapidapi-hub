"""Zero-LLM deterministic Apple App Store pain-point, rating decay & abandonment analyzer."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

PAIN_POINT_RULES: dict[str, tuple[str, ...]] = {
    "Paywall, Subscription Trap & Pricing Backlash": (
        "paywall", "subscription", "subscribe", "weekly", "monthly", "yearly", "overpriced",
        "too expensive", "expensive", "free trial", "charged", "charge", "scam", "greedy",
        "rip off", "ripoff", "money grab", "pay to", "can't do anything free", "nothing is free",
        "forced to pay", "cancel", "cancelled", "auto renew", "auto-renew", "billing",
    ),
    "Crashes, Freezes & Broken After Update": (
        "crash", "crashing", "crashes", "crashed", "freeze", "freezing", "froze", "bug",
        "bugs", "buggy", "glitch", "broken", "stopped working", "won't open", "wont open",
        "doesn't open", "after the update", "latest update", "new update", "since updating",
        "blank screen", "white screen", "black screen", "lost my data", "deleted my",
    ),
    "Login, Account & Cloud Sync Failures": (
        "login", "log in", "sign in", "signin", "sign up", "account", "password", "sync",
        "syncing", "icloud", "backup", "restore", "verification code", "otp", "locked out",
        "won't let me sign", "apple id", "cross device", "ipad", "apple watch",
    ),
    "Excessive Ads & Intrusive Popups": (
        "ads", "ad ", "advert", "popup", "pop-up", "pop up", "unskippable", "too many ads",
        "constant ads", "spam", "banner", "commercials", "annoying pop",
    ),
    "Missing Features & Basic Limitations": (
        "missing", "doesn't have", "doesnt have", "no option", "can't even", "cannot even",
        "wish it had", "needs a", "please add", "should have", "limited", "basic",
        "export", "widget", "widgets", "dark mode", "reminder", "notification", "offline",
    ),
    "Clunky UI, Slow Performance & Battery Drain": (
        "ui", "ux", "interface", "clunky", "confusing", "hard to use", "unintuitive",
        "ugly", "slow", "lag", "laggy", "battery", "drain", "overheat", "heavy",
        "navigation", "layout", "redesign", "ruined the", "old version",
    ),
    "Customer Support, Billing & Refund Issues": (
        "support", "customer service", "no response", "never replied", "ignored", "refund",
        "email", "contacted", "help desk", "nobody responds", "terrible service",
    ),
    "Privacy, Tracking & Permission Concerns": (
        "privacy", "tracking", "data", "personal info", "sell my data", "permissions",
        "location", "contacts", "camera", "microphone", "creepy", "invasive",
    ),
    "Localization & Language Gaps": (
        "language", "translation", "translate", "turkish", "spanish", "german", "french",
        "chinese", "japanese", "korean", "portuguese", "arabic", "russian", "only english",
    ),
}

FEATURE_REQUEST_RE = re.compile(
    r"(?:wish|needs?|please add|should have|would love|missing|add a|give us|can't even)\s+[^.!?\n]{8,110}",
    re.IGNORECASE,
)


def _parse_iso(val: Any) -> datetime | None:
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


def normalize_app_profile(raw: dict[str, Any]) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    app_id = int(raw["trackId"])
    release_dt = _parse_iso(raw.get("releaseDate"))
    updated_dt = _parse_iso(raw.get("currentVersionReleaseDate"))

    days_stale = max(0, (now - updated_dt).days) if updated_dt else None
    app_age_years = round((now - release_dt).days / 365.25, 1) if release_dt else None

    file_bytes = raw.get("fileSizeBytes")
    file_mb = round(int(file_bytes) / (1024 * 1024), 1) if file_bytes and str(file_bytes).isdigit() else None

    langs = raw.get("languageCodesISO2A") if isinstance(raw.get("languageCodesISO2A"), list) else []
    avg_rating = raw.get("averageUserRating")
    avg_rating = round(float(avg_rating), 2) if isinstance(avg_rating, (int, float)) else None
    rating_cnt = int(raw.get("userRatingCount") or 0)

    return {
        "appId": app_id,
        "bundleId": str(raw.get("bundleId") or ""),
        "name": str(raw.get("trackName") or "").strip(),
        "developer": str(raw.get("sellerName") or raw.get("artistName") or "").strip(),
        "developerUrl": str(raw.get("sellerUrl") or raw.get("artistViewUrl") or "").strip(),
        "storeUrl": str(raw.get("trackViewUrl") or f"https://apps.apple.com/app/id{app_id}").strip(),
        "primaryGenre": str(raw.get("primaryGenreName") or "").strip(),
        "genres": [str(g) for g in (raw.get("genres") or []) if g],
        "price": round(float(raw.get("price") or 0.0), 2),
        "formattedPrice": str(raw.get("formattedPrice") or "Free"),
        "currency": str(raw.get("currency") or "USD"),
        "averageRating": avg_rating,
        "ratingCount": rating_cnt,
        "version": str(raw.get("version") or "").strip(),
        "releaseDate": str(raw.get("releaseDate") or ""),
        "lastUpdated": str(raw.get("currentVersionReleaseDate") or ""),
        "daysSinceLastUpdate": days_stale,
        "isAbandoned": bool(days_stale is not None and days_stale >= 365),
        "appAgeYears": app_age_years,
        "fileSizeMb": file_mb,
        "minimumOsVersion": str(raw.get("minimumOsVersion") or ""),
        "contentRating": str(raw.get("contentAdvisoryRating") or ""),
        "supportedLanguageCodes": langs,
        "languageCount": len(langs),
        "releaseNotes": str(raw.get("releaseNotes") or "")[:400],
        "descriptionSnippet": str(raw.get("description") or "")[:400],
        "iconUrl": str(raw.get("artworkUrl512") or raw.get("artworkUrl100") or ""),
        "scrapedAt": now.isoformat(),
    }


def analyze_app_reviews(
    profile: dict[str, Any],
    reviews: list[dict[str, Any]],
    include_samples: bool = True,
) -> dict[str, Any]:
    if not reviews:
        return {
            "recentReviewsScanned": 0,
            "negativeReviewsCount": 0,
            "negativeReviewSharePct": None,
            "recentAvgRating": None,
            "ratingDecayDelta": None,
            "latestVersionBadReviewPct": None,
            "painPointBreakdown": [],
            "topPainPoints": [],
            "featureRequests": [],
            "opportunityScore": 0,
            "sampleNegativeReviews": [],
        }

    total_scanned = len(reviews)
    recent_avg = round(sum(r["rating"] for r in reviews) / total_scanned, 2)
    lifetime = profile.get("averageRating")
    decay_delta = round(recent_avg - lifetime, 2) if lifetime is not None else None

    neg_reviews = [r for r in reviews if r["rating"] <= 2]
    neg_count = len(neg_reviews)
    neg_share = round((neg_count / total_scanned) * 100.0, 1)

    cur_ver = str(profile.get("version") or "").strip()
    latest_ver_bad = sum(1 for r in neg_reviews if cur_ver and r.get("version") == cur_ver)
    latest_ver_bad_pct = round((latest_ver_bad / neg_count) * 100.0, 1) if neg_count > 0 else 0.0

    cat_hits: dict[str, int] = {k: 0 for k in PAIN_POINT_RULES}
    feature_requests: list[str] = []
    seen_fr: set[str] = set()
    samples: list[dict[str, Any]] = []

    for r in neg_reviews:
        full_txt = f"{r.get('title', '')}. {r.get('body', '')}".strip(". ")
        low = full_txt.lower()
        matched: list[str] = []
        for cat_name, kws in PAIN_POINT_RULES.items():
            if any(kw in low for kw in kws):
                cat_hits[cat_name] += 1
                matched.append(cat_name)

        if len(feature_requests) < 8:
            for m in FEATURE_REQUEST_RE.findall(full_txt):
                snip = re.sub(r"\s+", " ", m).strip(" .,;:-")
                key = snip.lower()[:40]
                if len(snip) >= 14 and key not in seen_fr:
                    seen_fr.add(key)
                    feature_requests.append(snip)
                    if len(feature_requests) >= 8:
                        break

        if include_samples and full_txt:
            samples.append({
                "rating": r["rating"],
                "version": r.get("version", ""),
                "title": r.get("title", ""),
                "body": r.get("body", "")[:400],
                "updatedAt": r.get("updatedAt", ""),
                "matchedPainPoints": matched,
            })

    breakdown = []
    if neg_count > 0:
        for cat_name, cnt in sorted(cat_hits.items(), key=lambda kv: kv[1], reverse=True):
            if cnt > 0:
                breakdown.append({
                    "category": cat_name,
                    "mentions": cnt,
                    "shareOfNegativeReviewsPct": round((cnt / neg_count) * 100.0, 1),
                })

    top_pains = [f"{b['category']} ({b['shareOfNegativeReviewsPct']}%)" for b in breakdown[:3]]

    # Disruption / Indie Competitor Opportunity Score (0-100):
    # High proven audience (ratingCount) + rating decay + high recent negative share + staleness/paywall backlash
    opp = 0.0
    rc = profile.get("ratingCount") or 0
    if rc >= 50_000:
        opp += 28
    elif rc >= 10_000:
        opp += 24
    elif rc >= 2_000:
        opp += 18
    elif rc >= 300:
        opp += 12
    elif rc >= 50:
        opp += 6

    if neg_share >= 50:
        opp += 28
    elif neg_share >= 35:
        opp += 22
    elif neg_share >= 20:
        opp += 15
    elif neg_share >= 10:
        opp += 9
    elif neg_share > 0:
        opp += 4

    # Massive bonus for apps whose recent sentiment crashed below their legacy lifetime rating
    if decay_delta is not None:
        if decay_delta <= -1.5:
            opp += 22
        elif decay_delta <= -0.8:
            opp += 16
        elif decay_delta <= -0.4:
            opp += 9

    days_stale = profile.get("daysSinceLastUpdate")
    if days_stale is not None:
        if days_stale >= 365:
            opp += 14
        elif days_stale >= 180:
            opp += 9
        elif days_stale >= 90:
            opp += 4

    if breakdown and breakdown[0]["shareOfNegativeReviewsPct"] >= 35:
        opp += 8

    samples.sort(key=lambda s: (len(s["matchedPainPoints"]), len(s["body"])), reverse=True)

    return {
        "recentReviewsScanned": total_scanned,
        "negativeReviewsCount": neg_count,
        "negativeReviewSharePct": neg_share,
        "recentAvgRating": recent_avg,
        "ratingDecayDelta": decay_delta,
        "latestVersionBadReviewPct": latest_ver_bad_pct,
        "painPointBreakdown": breakdown,
        "topPainPoints": top_pains,
        "featureRequests": feature_requests,
        "opportunityScore": int(round(min(100.0, max(0.0, opp)))),
        "sampleNegativeReviews": samples[:10] if include_samples else [],
    }
