"""Zero-LLM deterministic Steam market sizing (Boxleiter) & 10-category negative-review pain-point engine."""

from __future__ import annotations

import re
import statistics
from typing import Any

PAIN_POINT_RULES: dict[str, tuple[str, ...]] = {
    "Crashes, Bugs & Broken Saves": (
        "crash", "crashing", "crashed", "ctd", "freeze", "freezing", "froze", "bug",
        "bugs", "buggy", "glitch", "glitches", "softlock", "hardlock", "save file",
        "lost my save", "corrupted save", "won't launch", "wont launch", "doesn't launch",
        "black screen", "unplayable", "broken", "memory leak",
    ),
    "Performance, FPS Drops & Optimization": (
        "fps", "frame rate", "framerate", "stutter", "stuttering", "laggy", "low fps",
        "optimization", "unoptimized", "poorly optimized", "cpu", "gpu", "rtx",
        "performance", "slideshow", "frame drop", "drops to", "loading screen", "loading time",
    ),
    "Monetization, Microtransactions & DLC Greed": (
        "microtransaction", "mtx", "pay to win", "pay-to-win", "p2w", "cash grab",
        "greedy", "overpriced", "battle pass", "season pass", "dlc", "paywall",
        "in-game shop", "cash shop", "loot box", "gacha", "too expensive", "not worth",
        "rip off", "ripoff", "money grab", "nickel and dime",
    ),
    "Cheaters, Hackers & Anti-Cheat Issues": (
        "cheater", "cheaters", "hacker", "hackers", "hacking", "aimbot", "wallhack",
        "anti-cheat", "anticheat", "easy anti-cheat", "kernel", "denuvo", "drm",
        "smurf", "smurfs", "bots", "botting", "script", "exploiter",
    ),
    "Server Lag, Matchmaking & Disconnections": (
        "server", "servers", "disconnect", "disconnected", "dc", "ping", "high ping",
        "packet loss", "rubberband", "matchmaking", "queue time", "queue", "connection",
        "always online", "offline mode", "co-op", "coop", "multiplayer broken", "netcode",
    ),
    "Missing Localization & Language Requests": (
        "translation", "translate", "translated", "localization", "localisation",
        "machine translation", "google translate", "no turkish", "add turkish",
        "turkish", "türkçe", "chinese", "spanish", "portuguese", "russian", "japanese",
        "korean", "german", "french", "polish", "arabic", "language", "subtitles",
    ),
    "Controls, UI & UX Friction": (
        "ui", "ux", "interface", "menu", "menus", "controls", "clunky", "keybind",
        "keybinds", "remapping", "controller", "gamepad", "mouse", "camera",
        "inventory", "tutorial", "confusing", "font", "tiny text", "unreadable",
        "steam deck", "ultrawide", "fov",
    ),
    "Lack of Content, Repetitive & Short Playtime": (
        "repetitive", "lack of content", "no content", "barebones", "empty",
        "too short", "short game", "nothing to do", "endgame", "shallow",
        "gets boring", "boring", "same thing", "variety", "early access",
        "unfinished", "incomplete", "half baked", "half-baked",
    ),
    "Unfair Balance, Grind & Difficulty Spikes": (
        "balance", "unbalanced", "imbalanced", "nerf", "nerfed", "grind", "grindy",
        "grinding", "tedious", "rng", "unfair", "bullet sponge", "difficulty spike",
        "too hard", "punishing", "meta", "one shot", "one-shot", "paywall grind",
    ),
    "Abandoned / Slow Updates & Dev Silence": (
        "abandoned", "dead game", "no updates", "dev abandoned", "devs abandoned",
        "developers abandoned", "cash and run", "stopped updating", "roadmap",
        "broken promise", "lied", "false advertising", "dev doesn't care",
        "devs don't care", "ignored", "radio silence", "still not fixed",
    ),
}

LANGUAGE_DEMAND_MAP: dict[str, tuple[str, ...]] = {
    "Turkish": ("turkish", "türkçe", "turkce"),
    "Chinese": ("chinese", "mandarin", "中文", "汉化"),
    "Spanish": ("spanish", "español", "espanol"),
    "Portuguese": ("portuguese", "português", "brazilian", "pt-br"),
    "Russian": ("russian", "русский"),
    "Japanese": ("japanese", "日本語"),
    "Korean": ("korean", "한국어"),
    "German": ("german", "deutsch"),
    "French": ("french", "français"),
    "Polish": ("polish", "polski"),
    "Arabic": ("arabic", "العربية"),
    "Italian": ("italian", "italiano"),
}

FEATURE_REQUEST_RE = re.compile(
    r"(?:wish|needs?|please add|should have|missing|would be great|desperately needs?|give us|add a|needs a)\s+[^.!?\n]{8,110}",
    re.IGNORECASE,
)


def estimate_boxleiter(
    total_reviews: int,
    price_usd: float,
    is_free: bool,
    release_year: int | None,
) -> dict[str, Any]:
    """Industry-standard Boxleiter estimate of owners & gross Steam revenue."""
    if total_reviews <= 0:
        return {
            "boxleiterMultiplier": 30,
            "estimatedOwners": 0,
            "estimatedGrossRevenueUsd": 0,
            "estimateNote": "No reviews yet.",
        }

    # Modern Steam review-to-buyer multiplier (2023+ ~28-32, older pre-2020 ~45-55)
    if release_year and release_year <= 2017:
        mult = 50
    elif release_year and release_year <= 2020:
        mult = 38
    else:
        mult = 30

    est_owners = int(round(total_reviews * mult))
    if is_free or price_usd <= 0:
        est_rev = 0
        note = "Free-to-play title; owner count estimated via Boxleiter multiplier (IAP/DLC revenue excluded)."
    else:
        # Factor 0.72 accounts for regional pricing & seasonal Steam sales discounts
        est_rev = int(round(est_owners * price_usd * 0.72))
        note = "Boxleiter estimate (reviews x multiplier x price x 0.72 discount/regional factor)."

    return {
        "boxleiterMultiplier": mult,
        "estimatedOwners": est_owners,
        "estimatedGrossRevenueUsd": est_rev,
        "estimateNote": note,
    }


def extract_release_year(release_date_str: str) -> int | None:
    m = re.search(r"\b(199\d|20[0-3]\d)\b", str(release_date_str or ""))
    return int(m.group(1)) if m else None


def analyze_negative_reviews(
    reviews: list[dict[str, Any]],
    total_reviews: int,
    positive_ratio_pct: float | None,
    current_players: int | None,
    estimated_gross_rev_usd: int,
    supported_languages: list[str],
    include_raw_samples: bool = True,
) -> dict[str, Any]:
    """Classify negative reviews into 10 studio-actionable pain points, churn metrics & Opportunity Score."""
    if not reviews:
        return {
            "negativeReviewsAnalyzed": 0,
            "painPointBreakdown": [],
            "topPainPoints": [],
            "requestedMissingLanguages": [],
            "featureRequests": [],
            "medianNegativePlaytimeHours": None,
            "refundWindowChurnPct": None,
            "veteranChurnPct": None,
            "earlyAccessNegativePct": None,
            "competitorOpportunityScore": 0,
            "sampleNegativeReviews": [],
        }

    cat_hits: dict[str, int] = {k: 0 for k in PAIN_POINT_RULES}
    lang_requests: dict[str, int] = {}
    feature_requests: list[str] = []
    seen_fr: set[str] = set()

    playtimes_hours: list[float] = []
    refund_window = 0
    veteran_churn = 0
    ea_count = 0
    samples: list[dict[str, Any]] = []

    supported_lower = {l.lower() for l in supported_languages}

    for r in reviews:
        text = str(r.get("review") or "").strip()
        low = text.lower()
        author = r.get("author") if isinstance(r.get("author"), dict) else {}
        pt_min = author.get("playtime_at_review") or author.get("playtime_forever")
        pt_hrs: float | None = None
        if isinstance(pt_min, (int, float)) and pt_min >= 0:
            pt_hrs = round(float(pt_min) / 60.0, 1)
            playtimes_hours.append(pt_hrs)
            if pt_hrs <= 2.0:
                refund_window += 1
            if pt_hrs >= 20.0:
                veteran_churn += 1

        if r.get("written_during_early_access") is True:
            ea_count += 1

        matched_cats: list[str] = []
        for cat_name, keywords in PAIN_POINT_RULES.items():
            if any(kw in low for kw in keywords):
                cat_hits[cat_name] += 1
                matched_cats.append(cat_name)

        # Detect explicit missing language demand
        if any(w in low for w in ("language", "translat", "localiz", "subtitl", "no ", "add ", "support")):
            for lang_name, aliases in LANGUAGE_DEMAND_MAP.items():
                if any(a in low for a in aliases):
                    if not any(lang_name.lower() in sl for sl in supported_lower):
                        lang_requests[lang_name] = lang_requests.get(lang_name, 0) + 1

        # Extract verbatim feature requests
        if len(feature_requests) < 8:
            for m in FEATURE_REQUEST_RE.findall(text):
                snippet = re.sub(r"\s+", " ", m).strip(" .,;:-")
                key = snippet.lower()[:40]
                if len(snippet) >= 14 and key not in seen_fr:
                    seen_fr.add(key)
                    feature_requests.append(snippet)
                    if len(feature_requests) >= 8:
                        break

        if include_raw_samples and text:
            samples.append({
                "reviewText": text[:450],
                "playtimeAtReviewHours": pt_hrs,
                "votesUp": int(r.get("votes_up") or 0),
                "earlyAccess": bool(r.get("written_during_early_access")),
                "matchedPainPoints": matched_cats,
            })

    n = len(reviews)
    breakdown = []
    for cat_name, count in sorted(cat_hits.items(), key=lambda kv: kv[1], reverse=True):
        if count > 0:
            breakdown.append({
                "category": cat_name,
                "mentions": count,
                "shareOfNegativeReviewsPct": round((count / n) * 100.0, 1),
            })

    top_pains = [f"{b['category']} ({b['shareOfNegativeReviewsPct']}%)" for b in breakdown[:3]]

    median_pt = round(statistics.median(playtimes_hours), 1) if playtimes_hours else None
    refund_pct = round((refund_window / len(playtimes_hours)) * 100.0, 1) if playtimes_hours else None
    vet_pct = round((veteran_churn / len(playtimes_hours)) * 100.0, 1) if playtimes_hours else None
    ea_pct = round((ea_count / n) * 100.0, 1)

    req_langs = [
        {"language": lang, "mentions": cnt}
        for lang, cnt in sorted(lang_requests.items(), key=lambda kv: kv[1], reverse=True)
    ]

    # Competitor Opportunity Score (0-100):
    # Proven market demand (reviews + revenue + live players) x player dissatisfaction x fixable pain density
    opp = 0.0
    if total_reviews >= 20_000:
        opp += 24
    elif total_reviews >= 5_000:
        opp += 20
    elif total_reviews >= 1_000:
        opp += 15
    elif total_reviews >= 200:
        opp += 10
    elif total_reviews >= 50:
        opp += 5

    if estimated_gross_rev_usd >= 5_000_000:
        opp += 16
    elif estimated_gross_rev_usd >= 1_000_000:
        opp += 13
    elif estimated_gross_rev_usd >= 250_000:
        opp += 9
    elif estimated_gross_rev_usd >= 50_000:
        opp += 5

    if current_players is not None:
        if current_players >= 5_000:
            opp += 10
        elif current_players >= 1_000:
            opp += 8
        elif current_players >= 200:
            opp += 5
        elif current_players >= 30:
            opp += 2

    if positive_ratio_pct is not None:
        neg_pct = 100.0 - positive_ratio_pct
        if neg_pct >= 40:
            opp += 30
        elif neg_pct >= 28:
            opp += 24
        elif neg_pct >= 18:
            opp += 17
        elif neg_pct >= 10:
            opp += 10
        elif neg_pct >= 5:
            opp += 5

    # Fixable pain-point concentration bonus (top pain category >= 35% of negative reviews)
    if breakdown:
        top_share = breakdown[0]["shareOfNegativeReviewsPct"]
        if top_share >= 45:
            opp += 20
        elif top_share >= 30:
            opp += 14
        elif top_share >= 18:
            opp += 8
        else:
            opp += 4

    samples.sort(key=lambda s: (s["votesUp"], len(s["matchedPainPoints"])), reverse=True)

    return {
        "negativeReviewsAnalyzed": n,
        "painPointBreakdown": breakdown,
        "topPainPoints": top_pains,
        "requestedMissingLanguages": req_langs,
        "featureRequests": feature_requests,
        "medianNegativePlaytimeHours": median_pt,
        "refundWindowChurnPct": refund_pct,
        "veteranChurnPct": vet_pct,
        "earlyAccessNegativePct": ea_pct,
        "competitorOpportunityScore": int(round(min(100.0, max(0.0, opp)))),
        "sampleNegativeReviews": samples[:10] if include_raw_samples else [],
    }
