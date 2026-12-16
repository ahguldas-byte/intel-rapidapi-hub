from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

BASE_URL = "https://chromewebstore.google.com"
EXT_ID_RE = re.compile(r"\b([a-p]{32})\b")


def extract_ext_id(raw: str) -> Optional[str]:
    s = str(raw or "").strip()
    if not s:
        return None
    m = EXT_ID_RE.search(s)
    return m.group(1) if m else None


def extract_af_datasets(html: str) -> Dict[str, Any]:
    """Extracts all embedded Google AF_initDataCallback JSON datasets from CWS HTML."""
    out: Dict[str, Any] = {}
    for m in re.finditer(
        r"AF_initDataCallback\(\{key:\s*'(ds:\d+)'[^}]*?data:(\[[\s\S]*?\]),\s*sideChannel:",
        html,
    ):
        try:
            out[m.group(1)] = json.loads(m.group(2))
        except Exception:
            continue
    return out


def extract_extension_ids_from_listing(html: str) -> List[str]:
    """Extracts ordered unique 32-char Chrome extension IDs from a Search or Category page."""
    ids = list(dict.fromkeys(re.findall(r"/detail/[^\"/\s]+/([a-p]{32})", html)))
    if not ids:
        ids = list(dict.fromkeys(re.findall(r'"([a-p]{32})"', html)))
    return ids


def _safe_get(arr: Any, idx: int, default: Any = None) -> Any:
    if isinstance(arr, list) and -len(arr) <= idx < len(arr):
        return arr[idx]
    return default


def _ts_to_iso(ts_val: Any) -> Optional[str]:
    try:
        if isinstance(ts_val, list) and ts_val:
            sec = int(ts_val[0])
        elif isinstance(ts_val, (int, float)):
            sec = int(ts_val)
        else:
            return None
        if sec <= 0:
            return None
        return datetime.fromtimestamp(sec, tz=timezone.utc).strftime("%Y-%m-%d")
    except Exception:
        return None


def _parse_manifest_info(raw_manifest: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "manifestVersion": None,
        "permissions": [],
        "hostPermissions": [],
        "optionalPermissions": [],
    }
    if not isinstance(raw_manifest, str) or "{" not in raw_manifest:
        return out
    try:
        mf = json.loads(raw_manifest)
        if not isinstance(mf, dict):
            return out
        if mf.get("manifest_version") is not None:
            out["manifestVersion"] = int(mf["manifest_version"])
        perms = mf.get("permissions") or []
        host_p = mf.get("host_permissions") or []
        opt_p = mf.get("optional_permissions") or []
        if isinstance(perms, list):
            out["permissions"] = [str(p) for p in perms if isinstance(p, str)][:40]
        if isinstance(host_p, list):
            out["hostPermissions"] = [str(p) for p in host_p if isinstance(p, str)][:25]
        if isinstance(opt_p, list):
            out["optionalPermissions"] = [str(p) for p in opt_p if isinstance(p, str)][:20]
    except Exception:
        m_mv = re.search(r'"manifest_version"\s*:\s*(\d)', raw_manifest)
        if m_mv:
            out["manifestVersion"] = int(m_mv.group(1))
    return out


def parse_extension_reviews_page(ext_id: str, html: str) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]], List[str]]:
    """
    Single-request parser for https://chromewebstore.google.com/detail/_/{ext_id}/reviews
    Extracts:
      1) Full extension profile + developer contact/email + manifest.json (ds:0)
      2) Exact 1-5 star rating breakdown (ds:1)
      3) Recent user reviews (ds:2)
      4) Related competitor extension IDs (ds:0[22])
    """
    ds = extract_af_datasets(html)
    d0 = ds.get("ds:0")
    if not isinstance(d0, list) or not d0 or not isinstance(d0[0], list):
        return None, [], []

    core = d0[0]
    parsed_id = str(_safe_get(core, 0) or ext_id)
    icon_url = str(_safe_get(core, 1) or "")
    name = str(_safe_get(core, 2) or parsed_id).strip()
    rating_raw = _safe_get(core, 3)
    rating = round(float(rating_raw), 2) if isinstance(rating_raw, (int, float)) else None
    rating_count = int(_safe_get(core, 4) or 0)
    short_desc = str(_safe_get(core, 6) or "").strip()
    publisher_domain = str(_safe_get(core, 7) or "").strip()
    featured = bool(_safe_get(core, 8) == 1)
    established_publisher = bool(_safe_get(core, 9) == 1)

    cat_arr = _safe_get(core, 11)
    category = str(_safe_get(cat_arr, 0) or "").strip() if isinstance(cat_arr, list) else ""
    users = int(_safe_get(core, 14) or 0)
    created_date = _ts_to_iso(_safe_get(core, 17))
    manifest_info = _parse_manifest_info(_safe_get(core, 18))

    full_desc = str(_safe_get(d0, 6) or short_desc).strip()
    dev_block = _safe_get(d0, 10)
    support_email = ""
    developer_address = ""
    developer_name = publisher_domain
    company_name = ""
    if isinstance(dev_block, list):
        if isinstance(_safe_get(dev_block, 0), str):
            support_email = dev_block[0].strip()
        if isinstance(_safe_get(dev_block, 1), str):
            developer_address = " ".join(dev_block[1].split())
        cand_names = [str(x).strip() for x in dev_block[5:8] if isinstance(x, str) and x.strip()]
        if cand_names:
            developer_name = cand_names[0]
            if len(cand_names) >= 2:
                company_name = cand_names[-1]

    version = str(_safe_get(d0, 13) or "").strip()
    last_updated_ts = _safe_get(d0, 14)
    last_updated = _ts_to_iso(last_updated_ts)
    size_str = str(_safe_get(d0, 15) or "").strip()
    langs = _safe_get(d0, 16)
    languages = [str(x) for x in langs if isinstance(x, str)] if isinstance(langs, list) else []
    website_url = str(_safe_get(d0, 26) or "").strip()
    privacy_url = str(_safe_get(d0, 33) or "").strip()

    # Related competitor extension IDs from ds:0[22]
    related_ids: List[str] = []
    rel_block = _safe_get(d0, 22)
    if isinstance(rel_block, list):
        for item in rel_block:
            if isinstance(item, list) and item and isinstance(item[0], str):
                rid = extract_ext_id(item[0])
                if rid and rid != parsed_id and rid not in related_ids:
                    related_ids.append(rid)

    # Exact 1-5 star breakdown from ds:1
    rating_breakdown: Dict[str, int] = {"5": 0, "4": 0, "3": 0, "2": 0, "1": 0}
    d1 = ds.get("ds:1")
    if isinstance(d1, list):
        # Flatten nested lists until we find [star, count] pairs
        stack = [d1]
        while stack:
            cur = stack.pop()
            if isinstance(cur, list):
                if len(cur) == 2 and isinstance(cur[0], int) and 1 <= cur[0] <= 5 and isinstance(cur[1], int):
                    rating_breakdown[str(cur[0])] = cur[1]
                else:
                    for sub in cur:
                        if isinstance(sub, list):
                            stack.append(sub)

    sum_bd = sum(rating_breakdown.values())
    if rating_count == 0 and sum_bd > 0:
        rating_count = sum_bd
    neg_count = rating_breakdown["1"] + rating_breakdown["2"]
    denom = max(rating_count, sum_bd)
    neg_ratio_pct = round((neg_count / denom) * 100.0, 2) if denom > 0 else 0.0

    # Days since last update
    days_since_update: Optional[int] = None
    if isinstance(last_updated_ts, list) and last_updated_ts and isinstance(last_updated_ts[0], (int, float)):
        now_sec = datetime.now(timezone.utc).timestamp()
        days_since_update = max(0, int((now_sec - float(last_updated_ts[0])) / 86400.0))

    # Recent reviews from ds:2
    reviews: List[Dict[str, Any]] = []
    d2 = ds.get("ds:2")
    raw_revs = _safe_get(d2, 1) if isinstance(d2, list) else None
    if isinstance(raw_revs, list):
        for rv in raw_revs:
            if not isinstance(rv, list) or len(rv) < 5:
                continue
            author_arr = _safe_get(rv, 1)
            author_name = str(_safe_get(author_arr, 0) or "").strip() if isinstance(author_arr, list) else ""
            rv_rating = int(rv[2]) if isinstance(_safe_get(rv, 2), (int, float)) else None
            rv_body = str(_safe_get(rv, 3) or "").strip()
            rv_date = _ts_to_iso(_safe_get(rv, 4))
            rv_ver = str(_safe_get(rv, 11) or "").strip()
            rv_lang = str(_safe_get(rv, 13) or "").strip()
            reviews.append({
                "reviewId": str(_safe_get(rv, 0) or ""),
                "author": author_name,
                "rating": rv_rating,
                "body": rv_body,
                "date": rv_date,
                "extensionVersion": rv_ver,
                "language": rv_lang,
            })

    profile: Dict[str, Any] = {
        "extensionId": parsed_id,
        "url": f"{BASE_URL}/detail/{parsed_id}",
        "name": name,
        "shortDescription": short_desc,
        "description": full_desc[:1200],
        "iconUrl": icon_url,
        "category": category,
        "users": users,
        "rating": rating,
        "ratingCount": rating_count,
        "ratingBreakdown": rating_breakdown,
        "negativeReviewCount": neg_count,
        "negativeRatioPct": neg_ratio_pct,
        "featured": featured,
        "establishedPublisher": established_publisher,
        "developerName": developer_name,
        "companyName": company_name,
        "publisherDomain": publisher_domain,
        "supportEmail": support_email,
        "developerAddress": developer_address,
        "websiteUrl": website_url,
        "privacyPolicyUrl": privacy_url,
        "version": version,
        "createdDate": created_date,
        "lastUpdated": last_updated,
        "daysSinceUpdate": days_since_update,
        "size": size_str,
        "languages": languages[:20],
        "manifestVersion": manifest_info["manifestVersion"],
        "permissions": manifest_info["permissions"],
        "hostPermissions": manifest_info["hostPermissions"],
        "relatedExtensionIds": related_ids[:10],
    }
    return profile, reviews, related_ids
