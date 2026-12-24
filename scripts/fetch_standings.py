#!/usr/bin/env python3
"""STATUS: LIVE. Run each morning by .github/workflows/tracker-update.yml.

Write ``standings.json`` from ESPN's public standings feed.

Why a feed instead of computing from schedule.json: NBA seeding uses a long
tiebreaker chain (head to head, division record, conference record, record
versus playoff teams, point differential), and some of those steps are circular
because they depend on who else is in. ESPN already applies all of it, so this
script just reads the official numbers: seed, wins, losses, win percentage,
games behind, current streak, last ten, and the clinch or elimination marker.

Output shape (tricodes are the app's own, from espn.NAME2TRI):

    {
      "updated": "2026-12-24T09:47:12Z",
      "source": "espn",
      "teams": {
        "BKN": {"w":18,"l":14,"pct":0.563,"gb":6.0,"conf":"East",
                "seed":3,"streak":"W3","l10":"7-3","clinch":""},
        ...
      }
    }

The app reads this file for the Standings tab and prefers it over its own
schedule based compute, which stays as the offline fallback. If ESPN returns
nothing usable the old file is left in place, so a bad fetch never blanks the
tab.

Run from the repo root:

    python scripts/fetch_standings.py
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from espn import canonical_name, fetch_json, name_to_tricode

OUT = Path(__file__).resolve().parents[1] / "standings.json"

# ESPN's grouped standings. level=3 carries the per conference groups we need;
# the default season is the current one, matching how fetch_schedule.py works.
STANDINGS_URL = (
    "https://site.web.api.espn.com/apis/v2/sports/basketball/nba/standings"
    "?region=us&lang=en&contentorigin=espn&level=3"
)


def _stats_by_type(entry: dict) -> dict:
    """Index an entry's stat blocks by their lowercase ESPN type name."""
    out = {}
    for s in entry.get("stats") or []:
        key = str(s.get("type") or s.get("name") or "").lower()
        if key:
            out[key] = s
    return out


def _num(stat: dict | None):
    if not stat:
        return None
    v = stat.get("value")
    return v if isinstance(v, (int, float)) else None


def _streak_text(by_type: dict) -> str:
    """'W4' / 'L3' from the streak block, however ESPN phrases it."""
    s = by_type.get("streak")
    if not s:
        return ""
    disp = str(s.get("displayValue") or "").strip()
    if disp and disp[0] in "WL":
        return disp
    v = _num(s)
    if v:
        n = int(abs(v))
        return ("W" if v > 0 else "L") + str(n)
    return ""


def _l10_text(by_type: dict) -> str:
    """'7-3' from the last ten block."""
    s = by_type.get("lasttengames") or by_type.get("lastten")
    if not s:
        return ""
    return str(s.get("displayValue") or "").strip()


def _conf_name(group_name: str) -> str:
    g = group_name.lower()
    if "east" in g:
        return "East"
    if "west" in g:
        return "West"
    return ""


def _walk_entries(node: dict, conf: str, acc: list) -> None:
    """Collect (conf, entry) pairs from ESPN's nested standings tree."""
    here = _conf_name(node.get("name") or "") or conf
    standings = node.get("standings") or {}
    for entry in standings.get("entries") or []:
        acc.append((here, entry))
    for child in node.get("children") or []:
        _walk_entries(child, here, acc)


def parse(feed: dict) -> dict:
    """ESPN standings JSON to the app's {tricode: record} map."""
    pairs: list = []
    for child in feed.get("children") or []:
        _walk_entries(child, "", pairs)
    if not pairs:  # some responses put the groups at the top level
        _walk_entries(feed, "", pairs)

    teams: dict = {}
    for conf, entry in pairs:
        name = canonical_name((entry.get("team") or {}).get("displayName", ""))
        tri = name_to_tricode(name)
        if not tri or tri in teams:
            continue
        bt = _stats_by_type(entry)
        wins, losses = _num(bt.get("wins")), _num(bt.get("losses"))
        if wins is None or losses is None:
            continue
        pct = _num(bt.get("winpercent"))
        gb = _num(bt.get("gamesbehind"))
        seed = _num(bt.get("playoffseed"))
        clinch = str((bt.get("clincher") or {}).get("displayValue") or "").strip()
        teams[tri] = {
            "w": int(wins),
            "l": int(losses),
            "pct": round(pct, 3) if pct is not None else None,
            "gb": round(gb, 1) if gb is not None else 0.0,
            "conf": conf,
            "seed": int(seed) if seed is not None else None,
            "streak": _streak_text(bt),
            "l10": _l10_text(bt),
            "clinch": clinch if clinch not in ("-", "") else "",
        }
    return teams


def main() -> int:
    try:
        feed = fetch_json(STANDINGS_URL)
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: could not fetch ESPN standings: {exc}", file=sys.stderr)
        return 1

    teams = parse(feed)
    if len(teams) < 20:  # a healthy feed has all 30; bail rather than overwrite
        print(f"ERROR: parsed only {len(teams)} teams. Leaving standings.json untouched.",
              file=sys.stderr)
        return 1

    payload = {
        "updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "espn",
        "teams": teams,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    print(f"Wrote {len(teams)} teams to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
