from __future__ import annotations

import json
import re
from html import unescape
from typing import Any, Dict, List, Optional, Tuple
from bs4 import BeautifulSoup

BASE_URL = "https://apps.shopify.com"


def normalize_handle(raw: str) -> Optional[str]:
    s = str(raw or "").strip()
    if not s:
        return None
    if s.startswith("http"):
        m = re.match(r"https?://apps\.shopify\.com/([a-z0-9][a-z0-9\-]*)", s, re.I)
        if m:
            cand = m.group(1).lower()
            if cand not in ("search", "categories", "sitemap", "stories", "collections"):
                return cand
        return None
    s = s.strip("/").lower()
    if re.match(r"^[a-z0-9][a-z0-9\-]*$", s):
        return s
    return None


def extract_handles_from_listing(html: str) -> Tuple[List[str], bool]:
    """Extracts unique Shopify app handles from a Search Turbo-Frame or Category page."""
    handles = list(dict.fromkeys(re.findall(r'data-app-card-handle-value="([a-z0-9-]+)"', html)))
    if not handles:
        soup = BeautifulSoup(html, "html.parser")
        for el in soup.select("[data-app-card-handle-value]"):
            h = normalize_handle(el.get("data-app-card-handle-value", ""))
            if h and h not in handles:
                handles.append(h)
    has_next = bool(re.search(r'rel="next"|aria-label="Go to Next Page"|page=\d+[^"]*"[^>]*>\s*Next', html, re.I))
    return handles, has_next


def _clean_text(s: str) -> str:
    return " ".join(unescape(str(s or "")).split()).strip()


def _parse_count(text: str) -> Optional[int]:
    s = str(text or "").strip()
    m_km = re.search(r"(\d+(?:\.\d+)?)\s*([kKmM])\b", s)
    if m_km:
        val = float(m_km.group(1))
        mult = 1000.0 if m_km.group(2).lower() == "k" else 1_000_000.0
        return int(round(val * mult))
    m = re.search(r"(\d[\d,]*)", s)
    if not m:
        return None
    try:
        return int(m.group(1).replace(",", ""))
    except ValueError:
        return None


def _parse_monthly_usd(price_text: str) -> Optional[float]:
    txt = str(price_text or "")
    if re.search(r"\bfree\b", txt, re.I) and "$" not in txt:
        return 0.0
    m_mo = re.search(r"\$\s*([\d,]+(?:\.\d+)?)\s*/\s*mo", txt, re.I)
    if m_mo:
        return float(m_mo.group(1).replace(",", ""))
    m_yr = re.search(r"\$\s*([\d,]+(?:\.\d+)?)\s*/\s*y", txt, re.I)
    if m_yr:
        return round(float(m_yr.group(1).replace(",", "")) / 12.0, 2)
    m_any = re.search(r"\$\s*([\d,]+(?:\.\d+)?)", txt)
    if m_any:
        return float(m_any.group(1).replace(",", ""))
    return None


def parse_app_detail(handle: str, html: str) -> Dict[str, Any]:
    """Parses a Shopify App Store app detail page into rich, structured B2B SaaS JSON."""
    soup = BeautifulSoup(html, "html.parser")

    # 1. JSON-LD SoftwareApplication metadata
    ld_data: Dict[str, Any] = {}
    for sc in soup.find_all("script", type="application/ld+json"):
        raw = sc.string or sc.get_text()
        if not raw:
            continue
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict) and obj.get("@type") == "SoftwareApplication":
                ld_data = obj
                break
        except Exception:
            continue

    name = _clean_text(ld_data.get("name", ""))
    if not name:
        h1 = soup.find("h1")
        name = _clean_text(h1.get_text(" ", strip=True)) if h1 else handle

    description = _clean_text(ld_data.get("description", ""))
    icon_url = ""
    imgs = ld_data.get("image")
    if isinstance(imgs, list) and imgs:
        icon_url = str(imgs[0])
    elif isinstance(imgs, str):
        icon_url = imgs

    agg = ld_data.get("aggregateRating") or {}
    rating: Optional[float] = None
    total_reviews: int = 0
    if agg.get("ratingValue") is not None:
        try:
            rating = round(float(agg["ratingValue"]), 2)
        except (TypeError, ValueError):
            pass
    if agg.get("ratingCount") is not None:
        try:
            total_reviews = int(agg["ratingCount"])
        except (TypeError, ValueError):
            pass

    author = ld_data.get("author") or {}
    developer_name = _clean_text(author.get("name", ""))
    developer_url = ""
    dev_a = soup.find("a", href=re.compile(r"/partners/"))
    if dev_a:
        if not developer_name:
            developer_name = _clean_text(dev_a.get_text(" ", strip=True))
        href = dev_a.get("href", "")
        developer_url = href if href.startswith("http") else f"{BASE_URL}{href}"

    # 2. Built for Shopify badge (strictly inside app hero/main header, not site footer!)
    hero_sec = soup.find(id="adp-hero") or soup.find("main")
    hero_txt = _clean_text(hero_sec.get_text(" "))[:1800] if hero_sec else ""
    built_for_shopify = bool(re.search(r"\bBuilt for Shopify\b", hero_txt))

    # 3. Launched date, Categories, Languages, Works With
    launched_date: Optional[str] = None
    m_launch = re.search(r"Launched\s*</[^>]+>\s*<[^>]+>\s*([A-Z][a-z]+\s+\d{1,2},\s+\d{4})", html)
    if not m_launch:
        m_launch = re.search(r"Launched\s+([A-Z][a-z]+\s+\d{1,2},\s+\d{4})", _clean_text(soup.get_text(" ")))
    if m_launch:
        launched_date = m_launch.group(1)

    categories: List[str] = []
    main_scope = soup.find("main") or soup
    for a in main_scope.find_all("a", href=re.compile(r"/categories/")):
        href_c = str(a.get("href") or "")
        if "navbar-categories" in href_c or "surface_type=navbar" in href_c:
            continue
        ct = _clean_text(a.get_text(" ", strip=True))
        if ct and len(ct) < 60 and ct not in categories and "all categories" not in ct.lower():
            categories.append(ct)
    categories = categories[:8]

    languages: List[str] = []
    lang_el = soup.find(string=re.compile(r"^\s*Languages\s*$", re.I))
    if lang_el and lang_el.parent:
        sib = lang_el.parent.find_next_sibling()
        if sib:
            raw_lang = _clean_text(sib.get_text(" ", strip=True)).replace(" and ", ", ")
            languages = [x.strip() for x in raw_lang.split(",") if x.strip() and len(x.strip()) < 40]

    integrations: List[str] = []
    ww_el = soup.find(string=re.compile(r"^\s*Works with\s*$", re.I))
    if ww_el and ww_el.parent:
        sib = ww_el.parent.find_next_sibling()
        if sib:
            raw_ww = _clean_text(sib.get_text(", ", strip=True))
            integrations = [x.strip() for x in re.split(r"[,·•]", raw_ww) if x.strip() and len(x.strip()) < 45][:15]

    # 4. Rating breakdown (5★..1★ — supports '3.1K' shorthand + reconciles exact 5★ count with JSON-LD totalReviews!)
    rating_breakdown: Dict[str, int] = {"5": 0, "4": 0, "3": 0, "2": 0, "1": 0}
    abbreviated_stars = set()
    for star_s in ("5", "4", "3", "2", "1"):
        a_star = soup.find("a", href=re.compile(rf"ratings(?:\[\]|%5B%5D)={star_s}\b"))
        if a_star:
            raw_t = a_star.get_text(" ", strip=True)
            if re.search(r"[kKmM]\b", raw_t):
                abbreviated_stars.add(star_s)
            cnt = _parse_count(raw_t)
            if cnt is not None:
                rating_breakdown[star_s] = cnt

    if total_reviews > 0 and abbreviated_stars == {"5"}:
        other4 = rating_breakdown["4"] + rating_breakdown["3"] + rating_breakdown["2"] + rating_breakdown["1"]
        if total_reviews >= other4:
            rating_breakdown["5"] = total_reviews - other4

    sum_bd = sum(rating_breakdown.values())
    if total_reviews == 0 and sum_bd > 0:
        total_reviews = sum_bd
    neg_count = rating_breakdown["1"] + rating_breakdown["2"]
    denom = max(total_reviews, sum_bd)
    negative_ratio_pct = round((neg_count / denom) * 100.0, 2) if denom > 0 else 0.0

    # 5. Pricing Plans (#adp-pricing)
    pricing_plans: List[Dict[str, Any]] = []
    pricing_sec = soup.find(id="adp-pricing")
    has_free_plan = False
    free_trial_days: Optional[int] = None
    paid_prices: List[float] = []

    if pricing_sec:
        # Each plan card typically lives inside a bordered container with a heading + price
        cards = pricing_sec.select(".app-details-pricing-plan-card, [data-test-id*='plan'], div.tw-border")
        seen_plans = set()
        for card in cards:
            txt = _clean_text(card.get_text(" | ", strip=True))
            if len(txt) < 10 or len(txt) > 1500:
                continue
            if not re.search(r"free|\$\d+", txt, re.I):
                continue
            h_el = card.find(["h3", "h4", "p"])
            plan_name = _clean_text(h_el.get_text(" ", strip=True)) if h_el else "Plan"
            if len(plan_name) > 55 or plan_name.lower() in ("pricing", "choose the plan that best fits your business."):
                continue
            price_m = re.search(
                r"(Free to install|Free plan available|Free|\$\s*[\d,]+(?:\.\d+)?\s*(?:/\s*(?:month|year|mo|yr))?)",
                txt,
                re.I,
            )
            price_text = price_m.group(1) if price_m else ""
            if not price_text:
                continue
            sig = (plan_name.lower(), price_text.lower())
            if sig in seen_plans:
                continue
            seen_plans.add(sig)

            mo_usd = _parse_monthly_usd(price_text)
            if mo_usd == 0.0:
                has_free_plan = True
            elif mo_usd is not None and mo_usd > 0:
                paid_prices.append(mo_usd)

            trial_m = re.search(r"(\d+)-day free trial", txt, re.I)
            if trial_m:
                td = int(trial_m.group(1))
                free_trial_days = max(free_trial_days or 0, td)

            feats = [_clean_text(li.get_text(" ", strip=True)) for li in card.find_all("li") if _clean_text(li.get_text(" ", strip=True))]
            pricing_plans.append({
                "name": plan_name,
                "priceText": price_text,
                "monthlyUsd": mo_usd,
                "features": feats[:10],
            })

    # Fallback trial/free check across pricing section, JSON-LD offers, and hero header (for 100% Free apps!)
    if pricing_sec:
        full_p_txt = _clean_text(pricing_sec.get_text(" "))
        if re.search(r"\bFree plan\b|\bFree to install\b|\bFree\b", full_p_txt, re.I):
            has_free_plan = True
        if free_trial_days is None:
            tm = re.search(r"(\d+)-day free trial", full_p_txt, re.I)
            if tm:
                free_trial_days = int(tm.group(1))
        if not paid_prices:
            for pm in re.findall(r"\$\s*([\d,]+(?:\.\d+)?)\s*/\s*month", full_p_txt, re.I):
                val = float(pm.replace(",", ""))
                if val > 0:
                    paid_prices.append(val)

    offers = ld_data.get("offers")
    if isinstance(offers, dict):
        try:
            if float(offers.get("price", -1)) == 0.0:
                has_free_plan = True
        except (TypeError, ValueError):
            pass
    if not has_free_plan and not paid_prices and re.search(r"\bPricing\s+Free\b|\bFree to install\b|\bFree plan available\b", hero_txt, re.I):
        has_free_plan = True
        if not pricing_plans:
            pricing_plans.append({"name": "Free", "priceText": "Free", "monthlyUsd": 0.0, "features": []})

    lowest_paid = min(paid_prices) if paid_prices else None
    highest_paid = max(paid_prices) if paid_prices else None

    return {
        "handle": handle,
        "url": f"{BASE_URL}/{handle}",
        "name": name,
        "description": description,
        "iconUrl": icon_url,
        "developerName": developer_name,
        "developerUrl": developer_url,
        "launchedDate": launched_date,
        "builtForShopify": built_for_shopify,
        "categories": categories,
        "languages": languages,
        "integrations": integrations,
        "rating": rating,
        "totalReviews": total_reviews,
        "ratingBreakdown": rating_breakdown,
        "negativeReviewCount": neg_count,
        "negativeRatioPct": negative_ratio_pct,
        "hasFreePlan": has_free_plan,
        "freeTrialDays": free_trial_days,
        "lowestPaidMonthlyUsd": lowest_paid,
        "highestPaidMonthlyUsd": highest_paid,
        "pricingPlans": pricing_plans[:8],
    }


def parse_reviews_page(html: str) -> Tuple[List[Dict[str, Any]], bool]:
    """Parses individual merchant reviews from a Shopify App Store reviews page."""
    soup = BeautifulSoup(html, "html.parser")
    reviews: List[Dict[str, Any]] = []

    blocks = soup.select("[data-review-content-id]")
    for blk in blocks:
        rid = str(blk.get("data-review-content-id") or "").strip()
        # Star rating from aria-label (e.g. '1 out of 5 stars')
        star_el = blk.find(attrs={"aria-label": re.compile(r"\d\s+out of 5", re.I)})
        rating: Optional[int] = None
        if star_el:
            m_st = re.search(r"(\d)\s+out of 5", star_el.get("aria-label", ""), re.I)
            if m_st:
                rating = int(m_st.group(1))

        # Review date (e.g., 'December 12, 2026' or 'Edited December 12, 2026')
        blk_text = _clean_text(blk.get_text(" | ", strip=True))
        date_m = re.search(r"(?:Edited\s+)?([A-Z][a-z]+\s+\d{1,2},\s+\d{4})", blk_text)
        review_date = date_m.group(1) if date_m else None

        # Review body paragraphs inside data-truncate-content-copy
        body_el = blk.select_one("[data-truncate-content-copy]")
        if body_el:
            body = _clean_text(body_el.get_text(" ", strip=True))
        else:
            ps = [_clean_text(p.get_text(" ", strip=True)) for p in blk.find_all("p")]
            body = " ".join([p for p in ps if len(p) > 20])[:1200]

        # Merchant metadata column (store name, country, time using app)
        time_using = None
        m_tu = re.search(r"((?:About|Over|Less than)?\s*\d+\s+(?:day|week|month|year)s?\s+using the app)", blk_text, re.I)
        if m_tu:
            time_using = _clean_text(m_tu.group(1))

        merchant_name = ""
        country = ""
        meta_col = blk.find("div", class_=re.compile(r"tw-order-2|tw-col-span-1"))
        if meta_col:
            meta_lines = [_clean_text(x) for x in meta_col.stripped_strings if _clean_text(x)]
            if meta_lines:
                merchant_name = meta_lines[0]
            for ln in meta_lines[1:]:
                if "using the app" not in ln.lower() and len(ln) <= 40:
                    country = ln
                    break

        # Developer reply detection (sibling or inside parent merchant-review container)
        parent_card = blk.find_parent(attrs={"data-merchant-review": True}) or blk.parent
        has_reply = False
        reply_date = None
        if parent_card:
            ptxt = _clean_text(parent_card.get_text(" "))
            m_rep = re.search(r"replied\s+([A-Z][a-z]+\s+\d{1,2},\s+\d{4})", ptxt, re.I)
            if m_rep:
                has_reply = True
                reply_date = m_rep.group(1)
            elif "developer replied" in ptxt.lower() or "replied" in ptxt.lower():
                if parent_card.select_one("[data-reply-id], .merchant-review-reply"):
                    has_reply = True

        if body or rating is not None:
            reviews.append({
                "reviewId": rid,
                "rating": rating,
                "date": review_date,
                "merchantName": merchant_name,
                "country": country,
                "timeUsingApp": time_using,
                "body": body,
                "hasDeveloperReply": has_reply,
                "developerReplyDate": reply_date,
            })

    has_next = bool(re.search(r'rel="next"|aria-label="Go to Next Page"', html, re.I))
    return reviews, has_next
