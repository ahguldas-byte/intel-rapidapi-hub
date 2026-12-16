"""Deterministic Football Lineup Shock, Rest-Day Fatigue, Pitch xG & Live Pressure Analyzer."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any


def _safe_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        s = str(val).replace("%", "").strip()
        return float(s)
    except (TypeError, ValueError):
        return None


def _safe_int(val: Any, default: int = 0) -> int:
    f = _safe_float(val)
    return int(round(f)) if f is not None else default


def _parse_iso_dt(val: Any) -> datetime | None:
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


def _norm_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (name or "").lower())


def _american_to_decimal(odds_val: Any) -> float | None:
    f = _safe_float(odds_val)
    if f is None or f == 0:
        return None
    if f >= 100:
        return round(1.0 + (f / 100.0), 3)
    if f <= -100:
        return round(1.0 + (100.0 / abs(f)), 3)
    # Already decimal
    if 1.01 <= f <= 100.0:
        return round(f, 3)
    return None


def parse_scoreboard_fixture(ev: dict[str, Any]) -> dict[str, Any] | None:
    eid = str(ev.get("id") or "").strip()
    comps = ev.get("competitions") or []
    if not eid or not comps or not isinstance(comps[0], dict):
        return None
    comp = comps[0]
    competitors = comp.get("competitors") or []
    home = next((c for c in competitors if isinstance(c, dict) and c.get("homeAway") == "home"), None)
    away = next((c for c in competitors if isinstance(c, dict) and c.get("homeAway") == "away"), None)
    if not home or not away:
        return None

    h_team = home.get("team") or {}
    a_team = away.get("team") or {}
    status = comp.get("status") or ev.get("status") or {}
    st_type = status.get("type") or {}
    state = str(st_type.get("state") or "pre").lower()  # pre / in / post
    detail = str(st_type.get("shortDetail") or st_type.get("detail") or "").strip()
    clock = str(status.get("displayClock") or detail or "").strip()

    h_score = _safe_int(home.get("score"), 0) if state != "pre" else None
    a_score = _safe_int(away.get("score"), 0) if state != "pre" else None
    score_str = f"{h_score}-{a_score}" if h_score is not None and a_score is not None else "vs"

    # Extract scoreboard-level odds if present
    odds_list = comp.get("odds") or []
    odds_obj: dict[str, Any] = {}
    if isinstance(odds_list, list) and odds_list and isinstance(odds_list[0], dict):
        o0 = odds_list[0]
        odds_obj = {
            "provider": str((o0.get("provider") or {}).get("name") or ""),
            "details": str(o0.get("details") or ""),
            "overUnder": _safe_float(o0.get("overUnder")),
            "homeWinDecimal": _american_to_decimal((o0.get("homeTeamOdds") or {}).get("moneyLine")),
            "awayWinDecimal": _american_to_decimal((o0.get("awayTeamOdds") or {}).get("moneyLine")),
            "drawDecimal": _american_to_decimal((o0.get("drawOdds") or {}).get("moneyLine")),
        }

    league_name = str(
        ev.get("_leagueName")
        or (ev.get("league") or {}).get("name")
        or (ev.get("season") or {}).get("slug")
        or ev.get("_sourceLeagueSlug")
        or ""
    ).strip()

    # For soccer/all, each event carries its league inside competitions[0] or links/season
    if not league_name or league_name == "all":
        season_slug = str((ev.get("season") or {}).get("slug") or "").strip()
        league_name = season_slug or "Global Soccer"

    venue = comp.get("venue") if isinstance(comp.get("venue"), dict) else {}

    return {
        "eventId": eid,
        "league": league_name,
        "leagueSlug": str(ev.get("_sourceLeagueSlug") or "all"),
        "kickoffUtc": str(comp.get("date") or ev.get("date") or ""),
        "state": state,
        "statusDetail": detail,
        "clock": clock,
        "homeTeamId": str(h_team.get("id") or home.get("id") or ""),
        "awayTeamId": str(a_team.get("id") or away.get("id") or ""),
        "homeTeam": str(h_team.get("displayName") or h_team.get("name") or "").strip(),
        "awayTeam": str(a_team.get("displayName") or a_team.get("name") or "").strip(),
        "homeScore": h_score,
        "awayScore": a_score,
        "score": score_str,
        "venue": str(venue.get("fullName") or ""),
        "odds": odds_obj,
        "espnUrl": f"https://www.espn.com/soccer/match/_/gameId/{eid}",
        "scrapedAt": datetime.now(timezone.utc).isoformat(),
    }


def _parse_rosters(summary: dict[str, Any], home_id: str, away_id: str) -> dict[str, Any]:
    out = {
        "lineupConfirmed": False,
        "home": {"formation": "", "starters": [], "bench": [], "goalkeeper": ""},
        "away": {"formation": "", "starters": [], "bench": [], "goalkeeper": ""},
    }
    rosters = summary.get("rosters") or []
    if not isinstance(rosters, list):
        return out

    for r in rosters:
        if not isinstance(r, dict):
            continue
        side = str(r.get("homeAway") or "").lower()
        tid = str((r.get("team") or {}).get("id") or "")
        if side not in ("home", "away"):
            side = "home" if tid == home_id else ("away" if tid == away_id else "")
        if side not in ("home", "away"):
            continue

        formation = str(r.get("formation") or "").strip()
        starters: list[dict[str, Any]] = []
        bench: list[dict[str, Any]] = []
        gk_name = ""

        for entry in r.get("roster") or []:
            if not isinstance(entry, dict):
                continue
            ath = entry.get("athlete") or {}
            name = str(ath.get("displayName") or ath.get("shortName") or "").strip()
            pos = str((entry.get("position") or ath.get("position") or {}).get("abbreviation") or "").strip()
            jersey = str(entry.get("jersey") or ath.get("jersey") or "").strip()
            if not name:
                continue
            p_obj = {"name": name, "position": pos, "jersey": jersey}
            if entry.get("starter") is True:
                starters.append(p_obj)
                if pos.upper() in ("G", "GK") and not gk_name:
                    gk_name = name
            else:
                bench.append(p_obj)

        out[side] = {
            "formation": formation,
            "starters": starters,
            "bench": bench,
            "goalkeeper": gk_name,
        }

    if len(out["home"]["starters"]) >= 11 and len(out["away"]["starters"]) >= 11:
        out["lineupConfirmed"] = True
    return out


def _parse_leaders_and_shocks(
    summary: dict[str, Any],
    rosters: dict[str, Any],
    home_id: str,
    away_id: str,
) -> dict[str, Any]:
    """Detect missing/benched top goal scorers & assist leaders from confirmed Starting XIs."""
    leaders_by_side: dict[str, dict[str, Any]] = {"home": {}, "away": {}}
    raw_leaders = summary.get("leaders") or []
    if isinstance(raw_leaders, list):
        for blk in raw_leaders:
            if not isinstance(blk, dict):
                continue
            tid = str((blk.get("team") or {}).get("id") or "")
            side = "home" if tid == home_id else ("away" if tid == away_id else "")
            if not side:
                continue
            for cat in blk.get("leaders") or []:
                if not isinstance(cat, dict):
                    continue
                cname = str(cat.get("name") or "").lower()
                items = cat.get("leaders") or []
                if not items or not isinstance(items[0], dict):
                    continue
                top = items[0]
                ath = top.get("athlete") or {}
                pname = str(ath.get("displayName") or "").strip()
                val = _safe_float(top.get("value")) or 0.0
                if "goal" in cname and pname:
                    leaders_by_side[side]["topScorer"] = {"name": pname, "goals": int(round(val))}
                elif "assist" in cname and pname:
                    leaders_by_side[side]["topAssister"] = {"name": pname, "assists": int(round(val))}

    shocks: list[str] = []
    shock_details: dict[str, Any] = {"home": [], "away": []}

    if rosters.get("lineupConfirmed"):
        for side in ("home", "away"):
            starter_norms = {_norm_name(p["name"]) for p in rosters[side]["starters"]}
            bench_norms = {_norm_name(p["name"]) for p in rosters[side]["bench"]}

            scorer = leaders_by_side[side].get("topScorer")
            if scorer and scorer["goals"] >= 3:
                sn = _norm_name(scorer["name"])
                if sn and sn not in starter_norms:
                    if sn in bench_norms:
                        shocks.append(f"{side.upper()}_TOP_SCORER_BENCHED")
                        shock_details[side].append(
                            f"Top scorer {scorer['name']} ({scorer['goals']}G) starts on the bench"
                        )
                    else:
                        shocks.append(f"{side.upper()}_TOP_SCORER_MISSING")
                        shock_details[side].append(
                            f"Top scorer {scorer['name']} ({scorer['goals']}G) OUT of matchday squad"
                        )

            assister = leaders_by_side[side].get("topAssister")
            if assister and assister["assists"] >= 3:
                an = _norm_name(assister["name"])
                if an and an not in starter_norms:
                    shocks.append(f"{side.upper()}_ASSIST_LEADER_OUT")
                    shock_details[side].append(
                        f"Top assister {assister['name']} ({assister['assists']}A) not in Starting XI"
                    )

    return {
        "teamLeaders": leaders_by_side,
        "lineupShockAlerts": shocks,
        "lineupShockDetails": shock_details,
    }


def _parse_form_and_rest(
    summary: dict[str, Any],
    kickoff_dt: datetime | None,
    home_id: str,
    away_id: str,
) -> dict[str, Any]:
    form_out: dict[str, Any] = {"home": {}, "away": {}, "restDaysDiff": None, "fatigueAlert": None}
    last_five = summary.get("lastFiveGames") or []
    if not isinstance(last_five, list):
        return form_out

    for blk in last_five:
        if not isinstance(blk, dict):
            continue
        tid = str((blk.get("team") or {}).get("id") or "")
        side = "home" if tid == home_id else ("away" if tid == away_id else "")
        if not side:
            continue

        events = blk.get("events") or []
        results: list[str] = []
        gf_list: list[int] = []
        ga_list: list[int] = []
        most_recent_dt: datetime | None = None

        for ev in events[:5]:
            if not isinstance(ev, dict):
                continue
            res = str(ev.get("gameResult") or "").upper()
            if res in ("W", "D", "L"):
                results.append(res)
            at_vs = str(ev.get("atVs") or "")
            hs = _safe_int(ev.get("homeTeamScore"), -1)
            as_ = _safe_int(ev.get("awayTeamScore"), -1)
            ev_home_id = str(ev.get("homeTeamId") or "")
            if hs >= 0 and as_ >= 0:
                is_home_ev = (ev_home_id == tid) if ev_home_id else (at_vs == "vs")
                gf_list.append(hs if is_home_ev else as_)
                ga_list.append(as_ if is_home_ev else hs)

            gdt = _parse_iso_dt(ev.get("gameDate"))
            if gdt and (kickoff_dt is None or gdt < kickoff_dt):
                if most_recent_dt is None or gdt > most_recent_dt:
                    most_recent_dt = gdt

        rest_days: float | None = None
        if kickoff_dt and most_recent_dt:
            diff_d = (kickoff_dt - most_recent_dt).total_seconds() / 86400.0
            if 0.5 <= diff_d <= 45.0:
                rest_days = round(diff_d, 1)

        form_out[side] = {
            "last5": "".join(results),
            "avgGoalsFor": round(sum(gf_list) / len(gf_list), 2) if gf_list else None,
            "avgGoalsAgainst": round(sum(ga_list) / len(ga_list), 2) if ga_list else None,
            "restDays": rest_days,
        }

    h_rest = form_out["home"].get("restDays")
    a_rest = form_out["away"].get("restDays")
    if h_rest is not None and a_rest is not None:
        diff = round(h_rest - a_rest, 1)
        form_out["restDaysDiff"] = diff
        if diff >= 2.0 and a_rest <= 3.5:
            form_out["fatigueAlert"] = "AWAY_FATIGUE_DISADVANTAGE"
        elif diff <= -2.0 and h_rest <= 3.5:
            form_out["fatigueAlert"] = "HOME_FATIGUE_DISADVANTAGE"

    return form_out


def _parse_boxscore_stats(summary: dict[str, Any], home_id: str, away_id: str) -> dict[str, Any]:
    stats_out: dict[str, Any] = {
        "home": {},
        "away": {},
        "homePitchXg": None,
        "awayPitchXg": None,
        "pitchXgDiff": None,
        "pressureAlert": None,
        "redCardAlert": None,
    }
    box = summary.get("boxscore") or {}
    teams = box.get("teams") or []
    if not isinstance(teams, list):
        return stats_out

    for tb in teams:
        if not isinstance(tb, dict):
            continue
        side = str(tb.get("homeAway") or "").lower()
        tid = str((tb.get("team") or {}).get("id") or "")
        if side not in ("home", "away"):
            side = "home" if tid == home_id else ("away" if tid == away_id else "")
        if side not in ("home", "away"):
            continue

        raw_map: dict[str, float] = {}
        for st in tb.get("statistics") or []:
            if not isinstance(st, dict):
                continue
            key = str(st.get("name") or "").strip()
            val = _safe_float(st.get("displayValue"))
            if key and val is not None:
                raw_map[key] = val

        shots = int(raw_map.get("totalShots", 0))
        sot = int(raw_map.get("shotsOnTarget", 0))
        corners = int(raw_map.get("wonCorners", 0))
        poss = raw_map.get("possessionPct")
        saves = int(raw_map.get("saves", 0))
        yc = int(raw_map.get("yellowCards", 0))
        rc = int(raw_map.get("redCards", 0))
        fouls = int(raw_map.get("foulsCommitted", 0))

        # Estimate pitch xG from shot quality + corners when shots exist
        pitch_xg: float | None = None
        if shots > 0 or corners > 0:
            off_target = max(0, shots - sot)
            pitch_xg = round(off_target * 0.075 + sot * 0.31 + corners * 0.04, 2)

        stats_out[side] = {
            "totalShots": shots,
            "shotsOnTarget": sot,
            "shotAccuracyPct": round((sot / shots) * 100.0, 1) if shots > 0 else None,
            "possessionPct": poss,
            "corners": corners,
            "saves": saves,
            "yellowCards": yc,
            "redCards": rc,
            "fouls": fouls,
            "estimatedPitchXg": pitch_xg,
        }

    h_xg = stats_out["home"].get("estimatedPitchXg")
    a_xg = stats_out["away"].get("estimatedPitchXg")
    if h_xg is not None and a_xg is not None:
        stats_out["homePitchXg"] = h_xg
        stats_out["awayPitchXg"] = a_xg
        diff = round(h_xg - a_xg, 2)
        stats_out["pitchXgDiff"] = diff
        if diff >= 1.1:
            stats_out["pressureAlert"] = "HOME_ONE_WAY_PRESSURE"
        elif diff <= -1.1:
            stats_out["pressureAlert"] = "AWAY_ONE_WAY_PRESSURE"

    h_rc = stats_out["home"].get("redCards", 0)
    a_rc = stats_out["away"].get("redCards", 0)
    if h_rc > a_rc:
        stats_out["redCardAlert"] = "HOME_RED_CARD"
    elif a_rc > h_rc:
        stats_out["redCardAlert"] = "AWAY_RED_CARD"

    return stats_out


def _parse_key_events(summary: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    events_out: list[dict[str, Any]] = []
    subs_out: list[dict[str, Any]] = []

    for ke in summary.get("keyEvents") or []:
        if not isinstance(ke, dict):
            continue
        etype = str((ke.get("type") or {}).get("text") or "").strip()
        clock = str((ke.get("clock") or {}).get("displayValue") or "").strip()
        team = str((ke.get("team") or {}).get("displayName") or "").strip()
        text = str(ke.get("text") or "").strip()
        participants = [
            str((p.get("athlete") or {}).get("displayName") or "").strip()
            for p in (ke.get("participants") or [])
            if isinstance(p, dict) and (p.get("athlete") or {}).get("displayName")
        ]

        if "substitution" in etype.lower():
            subs_out.append({
                "minute": clock,
                "team": team,
                "playerIn": participants[0] if len(participants) >= 1 else "",
                "playerOut": participants[1] if len(participants) >= 2 else "",
                "text": text,
            })
        elif any(k in etype.lower() for k in ("goal", "penalty", "card", "var")):
            events_out.append({
                "minute": clock,
                "type": etype,
                "team": team,
                "players": participants,
                "text": text,
            })

    return events_out[:30], subs_out[:20]


def enrich_match_with_summary(fixture: dict[str, Any], summary: dict[str, Any] | None) -> dict[str, Any]:
    """Combine scoreboard fixture with deep ESPN /summary lineup shock, fatigue, and pitch xG intelligence."""
    rec = dict(fixture)
    if not summary:
        rec.update({
            "lineupConfirmed": False,
            "shockAlerts": [],
            "signalScore": 0,
            "restDaysDiff": None,
            "pitchXgDiff": None,
            "deepIntelLoaded": False,
        })
        return rec

    # Pull cleaner league name from summary header if available
    hdr = summary.get("header") or {}
    hdr_league = str((hdr.get("league") or {}).get("name") or "").strip()
    if hdr_league:
        rec["league"] = hdr_league

    home_id = rec["homeTeamId"]
    away_id = rec["awayTeamId"]
    kickoff_dt = _parse_iso_dt(rec.get("kickoffUtc"))

    rosters = _parse_rosters(summary, home_id, away_id)
    shock_info = _parse_leaders_and_shocks(summary, rosters, home_id, away_id)
    form_rest = _parse_form_and_rest(summary, kickoff_dt, home_id, away_id)
    box = _parse_boxscore_stats(summary, home_id, away_id)
    key_events, subs = _parse_key_events(summary)

    # Supplement odds from pickcenter if scoreboard odds were empty
    if not rec.get("odds") and isinstance(summary.get("pickcenter"), list) and summary["pickcenter"]:
        pc = summary["pickcenter"][0]
        if isinstance(pc, dict):
            rec["odds"] = {
                "provider": str((pc.get("provider") or {}).get("name") or ""),
                "details": str(pc.get("details") or ""),
                "overUnder": _safe_float(pc.get("overUnder")),
                "homeWinDecimal": _american_to_decimal((pc.get("homeTeamOdds") or {}).get("moneyLine")),
                "awayWinDecimal": _american_to_decimal((pc.get("awayTeamOdds") or {}).get("moneyLine")),
                "drawDecimal": _american_to_decimal((pc.get("drawOdds") or {}).get("moneyLine")),
            }

    alerts: list[str] = list(shock_info["lineupShockAlerts"])
    if form_rest.get("fatigueAlert"):
        alerts.append(form_rest["fatigueAlert"])
    if box.get("redCardAlert"):
        alerts.append(box["redCardAlert"])
    if box.get("pressureAlert") and rec["state"] == "in":
        alerts.append(box["pressureAlert"])

    # Compute 0-100 Signal Score for quant bots & AI agents
    sig = 0
    if rosters["lineupConfirmed"]:
        sig += 15
    for a in alerts:
        if "TOP_SCORER_MISSING" in a:
            sig += 35
        elif "TOP_SCORER_BENCHED" in a:
            sig += 26
        elif "ASSIST_LEADER_OUT" in a:
            sig += 18
        elif "RED_CARD" in a:
            sig += 30
        elif "ONE_WAY_PRESSURE" in a:
            sig += 24
        elif "FATIGUE" in a:
            sig += 18
    if rec.get("odds") and rec["odds"].get("homeWinDecimal"):
        sig += 8

    rec.update({
        "lineupConfirmed": rosters["lineupConfirmed"],
        "shockAlerts": alerts,
        "signalScore": min(100, sig),
        "restDaysDiff": form_rest.get("restDaysDiff"),
        "pitchXgDiff": box.get("pitchXgDiff"),
        "lineups": {
            "home": rosters["home"],
            "away": rosters["away"],
        },
        "lineupShockDetails": shock_info["lineupShockDetails"],
        "teamLeaders": shock_info["teamLeaders"],
        "formAndRest": {
            "home": form_rest["home"],
            "away": form_rest["away"],
        },
        "matchStats": {
            "home": box["home"],
            "away": box["away"],
        },
        "keyEvents": key_events,
        "substitutions": subs,
        "deepIntelLoaded": True,
    })
    return rec
