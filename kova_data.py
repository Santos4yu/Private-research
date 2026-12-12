"""Kova's data (the new research site, santos4yu/kova): one read-only
endpoint (/api/kova, routed by dev_server.py; kept out of api/ so the
handler count stays inside its budget) that answers in exactly the shapes Kova's src/data/api.js reads,
built on the code this site already has. No member login (Kova is a public
research page), nothing written but caches, and every answer kept a few
minutes in KV so a free server isn't rebuilding it for each visit.

    /api/kova?resource=league            teams, players, tonight's games, injuries,
                                         defense vs position, team ranks, pace, zones
    /api/kova?resource=player&id=<espn>  his game log, shot zones, usage, PrizePicks
    /api/kova?resource=starters&team=X   starters who faced X, with their lines that night
    /api/kova?resource=trends            tonight's standard lines his last 10 games clear

Answers come from saved copies (memory, else KV) and are rebuilt in the
background (start_background, run by dev_server.py on the hosted copy): a
visit waits on a build only when nothing is saved at all. PrizePicks is read
every minute and its lines merged into the saved Trends and player pages.
Every answer carries `updatedAt` (and Trends / players `linesAt` and
`statsUpdatedAt`), also sent as the X-Kova-Updated-At header.

Team codes are Kova's (GSW, NYK, SAS, NOP, UTA, WAS), not ESPN's short ones.
Defense ranks keep this code's order (1 = allows the fewest); Kova flips them
on screen.
"""
from __future__ import annotations

import base64
import importlib.util
import json
import sys
import threading
import time
import zlib
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from v2.board import store  # noqa: E402
from backend.sports.wnba import nba_starter_slots  # noqa: E402

# ESPN's short team codes -> Kova's.
TO_KOVA = {"GS": "GSW", "NY": "NYK", "SA": "SAS", "NO": "NOP", "UTAH": "UTA", "WSH": "WAS"}
FROM_KOVA = {kova: espn for espn, kova in TO_KOVA.items()}
# The stats Kova shows, as context.STAT_KEYS names them -> Kova's key.
DVP_STATS = {"pts": "pts", "reb": "reb", "ast": "ast", "tpm": "tpm", "stl": "stl", "blk": "blk", "to": "tov"}
# The board's market keys -> Kova's stat keys.
MARKETS = {"player_points": "pts", "player_rebounds": "reb", "player_assists": "ast", "player_threes": "tpm",
           "player_steals": "stl", "player_blocks": "blk", "player_turnovers": "tov",
           "player_points_rebounds": "pr", "player_points_assists": "pa", "player_rebounds_assists": "ra",
           "player_points_rebounds_assists": "pra"}
# Trends: the stats listed, and how many of his last 10 a line must clear.
TREND_STATS = ("pts", "reb", "ast", "tpm", "pra")
TREND_MIN_HITS = 6
POSITION = {"PG": "G", "SG": "G", "G": "G", "SF": "F", "PF": "F", "F": "F", "C": "C"}
POSITION_NAME = {"G": "Guard", "F": "Forward", "C": "Center"}

# How old a saved answer may get before a visit rebuilds it in the background
# (it is still served meanwhile). Game logs and starters only change when
# games finish, which the background jobs watch for.
KEEP = {"league": 10 * 60, "player": 3 * 3600, "starters": 3 * 3600, "trends": 15 * 60}
PREFIX = "kova:v1"
_memory: dict = {}
_building: dict = {}
_lock = threading.Lock()


def kova(code):
    code = str(code or "").upper()
    return TO_KOVA.get(code, code)


def espn_code(code):
    code = str(code or "").upper()
    return FROM_KOVA.get(code, code)


def _wnba():
    """api/wnba.py, the module dev_server already loaded when it did (so its
    caches are shared), else loaded here."""
    module = sys.modules.get("api_wnba")
    if module is None:
        spec = importlib.util.spec_from_file_location("api_wnba", ROOT / "api" / "wnba.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules["api_wnba"] = module
        spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------- keeping
#
# Every answer is served from a saved copy (this server's memory, else KV)
# whenever one exists, however old: a copy past its time is still served at
# once and rebuilt in the background (stale-while-revalidate). A request
# only waits on a build when there is no copy anywhere. The background jobs
# (start_background, below) rebuild the heavy answers before anyone asks.

SAVED_FOR = 2 * 24 * 3600  # how long KV keeps a copy (served stale meanwhile)
# One background rebuild at a time: the server has 512 MB.
_refresh_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="kova-refresh")
_refreshing: set = set()


def _iso(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat() if seconds else None


def _cache_seconds(name, value, seconds):
    if isinstance(value, dict) and value.get("complete") is False and name.startswith(("trends", "trend-base")):
        # An unfinished Trends base: retried, but not so often a small server
        # does nothing else.
        return min(seconds, 15) if name.startswith("trends") else min(seconds, 15 * 60)
    return seconds


def _remember(name, at, value):
    _memory[name] = (at, value)
    if len(_memory) > 400:
        for key in sorted(_memory, key=lambda key: _memory[key][0])[:100]:
            _memory.pop(key, None)


def _pack(text):
    """Big copies go to KV compressed (Trends' base runs to megabytes)."""
    if len(text) < 64 * 1024:
        return text
    return "z:" + base64.b64encode(zlib.compress(text.encode("utf-8"), 6)).decode("ascii")


def _unpack(raw):
    return zlib.decompress(base64.b64decode(raw[2:])).decode("utf-8") if raw.startswith("z:") else raw


def _saved(name):
    """(at, value) from KV, any age; None without one."""
    try:
        raw = store.get(f"{PREFIX}:{name}")
        envelope = json.loads(_unpack(raw)) if raw else None
        if isinstance(envelope, dict) and "value" in envelope:
            return float(envelope.get("at") or 0), envelope["value"]
    except Exception:  # noqa: BLE001 -- storage down: no saved copy
        pass
    return None


def _save(name, at, value):
    try:
        store.set(f"{PREFIX}:{name}", _pack(json.dumps({"at": at, "value": value}, separators=(",", ":"))), ex=SAVED_FOR)
    except Exception:  # noqa: BLE001 -- kept in memory only
        pass


def _gate(name):
    with _lock:
        return _building.setdefault(name, threading.Lock())


def _built(name, build):
    value = build()
    at = time.time()
    if isinstance(value, dict):
        value["updatedAt"] = _iso(at)
    _remember(name, at, value)
    _save(name, at, value)
    return at, value


def rebuild(name, build):
    """Build `name` now and save it, whatever its copy's age (the background
    jobs). One build per name at a time."""
    with _gate(name):
        return _built(name, build)


def _refresh_later(name, build):
    with _lock:
        if name in _refreshing:
            return
        _refreshing.add(name)

    def run():
        try:
            rebuild(name, build)
        except Exception:  # noqa: BLE001 -- the old copy stands
            import traceback
            traceback.print_exc()
        finally:
            with _lock:
                _refreshing.discard(name)
    _refresh_pool.submit(run)


def stamped(name, seconds, build):
    """(saved at, value) for `name`: any saved copy at once (rebuilt in the
    background once older than `seconds`); built here only with no copy."""
    hit = _memory.get(name)
    if hit is None:
        # The saved copy first, without the build lock: a background rebuild
        # (as at every server start) holds it, and a visitor mustn't wait on
        # that when a copy is already saved.
        hit = _saved(name)
        if hit is None:
            with _gate(name):
                hit = _memory.get(name) or _saved(name)
                if hit is None:
                    return _built(name, build)
        if isinstance(hit[1], dict):
            hit[1].setdefault("updatedAt", _iso(hit[0]))
        if name not in _memory:
            _remember(name, *hit)
        hit = _memory.get(name) or hit
    if time.time() - hit[0] >= _cache_seconds(name, hit[1], seconds):
        _refresh_later(name, build)
    return hit


def kept(name, seconds, build):
    return stamped(name, seconds, build)[1]


def _season():
    """This NBA season as stored (league.py), last season's games joined in
    early on (opportunity.blend), and this season's alone."""
    from backend.sports.wnba import league, opportunity
    w = _wnba()
    season = league.current_season(league="nba")
    own = league.ensure(season, "nba") or {}
    payload = own
    games = len(own.get("games") or {})
    teams = len({team for game in (own.get("games") or {}).values() for team in (game.get("t") or {})}) or 1
    if games * 2 / teams < opportunity.BLEND_GAMES:
        previous = w._last_season(season, "nba")
        if previous:
            payload = opportunity.blend(previous, own) if games else previous
    return season, own, payload


# ---------------------------------------------------------------- league

def _tonight_games(now=None):
    """Each NBA game from three hours ago to 72 hours ahead (ESPN's
    scoreboard), with its injury report and prices (matchup.matchup)."""
    from backend.sports.wnba import matchup
    w = _wnba()
    now = now or datetime.now(timezone.utc)
    east = now - timedelta(hours=5)
    games = sorted((game for offset in range(4) for game in w._safe(w._nba_day, (east + timedelta(days=offset)).strftime("%Y%m%d"), [])
                    if now - timedelta(hours=3) < game["start"] < now + timedelta(hours=72)), key=lambda game: game["start"])

    def report(game):
        try:
            return game, matchup.matchup(game["id"], "nba")
        except Exception:  # noqa: BLE001 -- that game shows without its report
            return game, {}

    with ThreadPoolExecutor(max_workers=6) as pool:
        return list(pool.map(report, games))


def _injury(item):
    note = " · ".join(part for part in (item.get("injury"), item.get("detail")) if part)
    return {"name": item.get("name"), "id": item.get("id"), "pos": POSITION.get(str(item.get("position") or "").upper(), item.get("position") or ""),
            "status": item.get("status") or "", "note": note}


def _records(schedule):
    """team -> "W-L" from the stored schedule's finals."""
    wins, losses = defaultdict(int), defaultdict(int)
    for game in schedule or []:
        score = game.get("score")
        if not game.get("completed") or not score or len(score) != 2:
            continue
        (a, pa), (b, pb) = score.items()
        if pa is None or pb is None or pa == pb:
            continue
        winner, loser = (a, b) if pa > pb else (b, a)
        wins[winner] += 1
        losses[loser] += 1
    return {team: f"{wins[team]}-{losses[team]}" for team in set(wins) | set(losses)}


def _last_played(schedule, before):
    """team -> the date of its last finished game before `before`."""
    last = {}
    for game in schedule or []:
        if not game.get("completed"):
            continue
        try:
            when = datetime.fromisoformat(str(game.get("date")).replace("Z", "+00:00"))
        except ValueError:
            continue
        if when >= before:
            continue
        for team in (game.get("home"), game.get("away")):
            if team and (team not in last or when > last[team]):
                last[team] = when
    return last


def _three_point_pct(by_team):
    """{"off": team -> [3-point %, rank 1 = best], "def": team -> [% allowed,
    rank 1 = lowest]}. Worked out here: context.team_stats counts each
    3-point attempt twice (tpa is in its STAT_KEYS and added again), which
    halves its tpPct."""
    from backend.sports.wnba.league import FIELDS
    made, tried = FIELDS.index("tpm") + 2, FIELDS.index("tpa") + 2
    out = {"off": {}, "def": {}}
    for which, side in (("off", "own"), ("def", "opp")):
        values = {}
        for team, games in by_team.items():
            rows = [row for game in games for row in game[side]["p"]]
            attempts = sum(row[tried] or 0 for row in rows)
            values[team] = round(100 * sum(row[made] or 0 for row in rows) / attempts, 1) if attempts else None
        ordered = sorted((value for value in values.values() if value is not None), reverse=which == "off")
        out[which] = {team: [value, ordered.index(value) + 1] for team, value in values.items() if value is not None}
    return out


def team_leaders(own, players):
    """Current roster leaders by total points and assists in stored season games."""
    from backend.sports.wnba.context import stat_value
    roster = {p["id"]: p["team"] for p in players}
    totals = defaultdict(lambda: defaultdict(lambda: defaultdict(int)))
    for game in (own.get("games") or {}).values():
        for abbr, side in (game.get("t") or {}).items():
            team = kova(abbr)
            for row in side.get("p") or []:
                pid = str(row[0])
                if roster.get(pid) != team:
                    continue
                for stat in ("pts", "ast"):
                    value = stat_value(row, stat)
                    if value is not None:
                        totals[team][stat][pid] += value
    result = {}
    for team, categories in totals.items():
        leaders = defaultdict(list)
        for stat, scores in categories.items():
            best = max(scores.values())
            for pid, score in scores.items():
                if score == best and best > 0:
                    leaders[pid].append(stat)
        result[team] = dict(leaders)
    return result


SLOTS = nba_starter_slots.SLOTS

def _starter_windows(results, stats, rank_teams):
    from backend.sports.wnba.context import _rank

    windows = {}
    for key, size, minimum in (("l10", 10, 3), ("l5", 5, 2)):
        by_team = {}
        for team, games in results.items():
            sample = [game for game in games[-size:] if game]
            if len(sample) >= minimum:
                by_team[team] = {
                    "coverage": len(sample), "defenseRanks": {},
                    "defense": {pos: {stat: sum(game[pos][stat] for game in sample) / len(sample)
                                      for stat in stats} for pos in SLOTS},
                }
        if len(by_team) != rank_teams:
            continue
        for pos in SLOTS:
            for stat in stats:
                ranks = _rank({team: row["defense"][pos][stat] for team, row in by_team.items()}, ascending=False)
                for team, rank in ranks.items():
                    by_team[team]["defenseRanks"].setdefault(pos, {})[stat] = rank
        for team, row in by_team.items():
            windows.setdefault(team, {})[key] = row
    return windows


def similarity_index(payload, starter_days=None):
    """Pregame season-to-date summaries, excluding every game on the target date."""
    from backend.sports.wnba import context, opportunity
    totals = defaultdict(lambda: {"pace": [], "defense": defaultdict(list)})
    timeline = {}
    starter_results = defaultdict(list)
    players = payload.get("players") or {}
    stats = TREND_STATS + ("pr", "pa", "ra", "stl", "blk", "tov")

    def snapshot():
        summary = {team: {"pace": sum(cell["pace"]) / len(cell["pace"]) if len(cell["pace"]) >= 5 else None,
                       "defense": {pos: {stat: sum(row[stat] for row in rows) / len(rows) for stat in TREND_STATS + ("pr", "pa", "ra", "stl", "blk", "tov")}
                                   for pos, rows in cell["defense"].items() if len(rows) >= (10 if pos in SLOTS else 5)}}
                for team, cell in totals.items()}
        pace_ranks = context._rank({team: row["pace"] for team, row in summary.items()}, ascending=False)
        for team, row in summary.items():
            row["paceRank"] = pace_ranks.get(team)
            row["defenseRanks"] = {}
        for pos in ("G", "F", "C") + SLOTS:
            for stat in TREND_STATS + ("pr", "pa", "ra", "stl", "blk", "tov"):
                ranks = context._rank({team: row["defense"].get(pos, {}).get(stat) for team, row in summary.items()}, ascending=False)
                if pos in SLOTS and len(ranks) != 30:
                    continue
                for team, rank in ranks.items():
                    summary[team]["defenseRanks"].setdefault(pos, {})[stat] = rank
        for team, row in summary.items():
            row["coverage"] = {pos: len(rows) for pos, rows in totals[team]["defense"].items() if pos in SLOTS}
        return summary

    by_day = defaultdict(list)
    for game in (payload.get("games") or {}).values():
        if game.get("type") in (1, "pre"):
            continue
        by_day[str(game.get("date") or "")[:10]].append(game)
    for day, games in sorted(by_day.items()):
        timeline[day] = snapshot()
        for game in sorted(games, key=lambda game: game.get("date") or ""):
            sides = game.get("t") or {}
            if len(sides) != 2:
                continue
            starters = nba_starter_slots.match(game, players, starter_days, kova) if starter_days else {}
            teams = list(sides)
            boxes = [opportunity.side_totals(sides[team]) for team in teams]
            minutes = sum(box["min"] for box in boxes) / 10
            pace = opportunity.possessions(*boxes) * 48 / minutes if minutes > 0 else None
            for team, opponent in ((teams[0], teams[1]), (teams[1], teams[0])):
                cell = totals[kova(team)]
                if pace is not None:
                    cell["pace"].append(pace)
                side = sides[opponent]
                labels = side.get("g") or {}
                played = [row for row in side.get("p") or [] if row[context._I["min"]] > 0]
                known = all(context.family(labels.get(str(row[0]))) for row in played)
                assignments = starters.get(opponent, {})
                starter_result = {}
                for pos in ("G", "F", "C") + SLOTS:
                    if pos in SLOTS:
                        rows = [assignments[pos]] if assignments else []
                    else:
                        if not known:
                            continue
                        rows = [row for row in played if context.family(labels.get(str(row[0]))) == pos]
                    if rows:
                        values = {stat: [context.stat_value(row, "to" if stat == "tov" else stat) for row in rows] for stat in stats}
                        if all(value is not None for group in values.values() for value in group):
                            record = {stat: sum(group) for stat, group in values.items()}
                            cell["defense"][pos].append(record)
                            if pos in SLOTS:
                                starter_result[pos] = record
                starter_results[kova(team)].append(starter_result if len(starter_result) == len(SLOTS) else None)
    current = snapshot()
    for team, windows in _starter_windows(starter_results, stats, 30).items():
        current[team]["starterWindows"] = windows
    return {"days": timeline, "current": current}


def _confirmed_starter_days(games, season):
    days = nba_starter_slots.archived_days(season)
    needed = {day for game in games for day in nba_starter_slots.dates_for(game)} - days.keys()

    def fetch(day):
        try:
            return day, kept(f"nba-starters:{day}", 6 * 3600, lambda: nba_starter_slots.fetch_day(day))
        except (OSError, ValueError):
            return day, []

    if needed:
        with ThreadPoolExecutor(max_workers=8) as pool:
            days.update(pool.map(fetch, sorted(needed)))
    return days


def _similarity(own, season):
    return kept(f"similarity-starter-windows-v1:{season}", KEEP["league"], lambda:
                similarity_index(own, _confirmed_starter_days((own.get("games") or {}).values(), season)))


def listed_positions(players, season, now):
    from backend.sports.wnba import depth
    index = depth.index_for(season)
    if not index:
        return {}
    groups = defaultdict(dict)
    for player in players:
        groups[espn_code(player["team"])][str(player["id"])] = player.get("pos")
    result = {}
    for team, labels in groups.items():
        spots, _ = index.spots(team, depth.minute_of(now) + depth.TIP_MARGIN_MINUTES + 1, labels)
        for pid in labels:
            slot = spots.get(pid, (None,))[0]
            if slot:
                result[pid] = "DC" if slot == "c" else slot.upper()
    return result


def build_league():
    from backend.sports.wnba import context, opportunity
    w = _wnba()
    season, own, payload = _season()
    by_team = context.team_games(payload) if payload.get("games") else {}
    own_by_team = context.team_games(own) if own.get("games") else {}
    # Defense vs position from this season's games once every team has
    # played (as the old site's league context does), else the blend.
    dvp_games = own_by_team if own_by_team and set(by_team) <= set(own_by_team) else by_team
    dvp_players = (own if dvp_games is own_by_team else payload).get("players") or {}
    table = context.defense_vs_position(dvp_games, dvp_players) if dvp_games else {}
    dvp = {}
    for team, positions in table.items():
        dvp[kova(team)] = {}
        for position, cell in positions.items():
            stats = cell.get("stats") or {}
            row = {kova_key: {window: (stats.get(key) or {}).get(window) or [None, None] for window in ("szn", "l10", "l5")}
                   for key, kova_key in DVP_STATS.items()}
            if any(value[1] for windows in row.values() for value in windows.values()):
                dvp[kova(team)][position] = row

    ranks = {}
    stats = context.team_stats(by_team) if by_team else {}
    three = _three_point_pct(by_team)
    pace = opportunity.team_table(by_team) if by_team else {"teams": {}, "league": {}}
    for team, row in stats.items():
        poss = (pace["teams"].get(team) or {}).get("poss") or [None, None]
        side = lambda which: {"pts": row[which]["pts"], "reb": row[which]["reb"], "ast": row[which]["ast"],
                              "tpp": three[which].get(team) or [None, None], "pace": poss}
        ranks[kova(team)] = {"off": side("off"), "def": side("def")}
    zones, league_zones = context.zone_defense(by_team) if by_team else ({}, {})

    teams = {}
    for abbr, team in (payload.get("teams") or {}).items():
        color = str(team.get("color") or "").strip("#")
        teams[kova(abbr)] = {"name": team.get("short") or team.get("name"), "full": team.get("name"),
                             "color": f"#{color}" if color else "#2b2d35"}

    now = datetime.now(timezone.utc)
    records = _records(payload.get("schedule"))
    reports = _tonight_games(now)
    games, injuries, starts = [], {}, {}
    for game, report in reports:
        home, away = game["home"]["abbr"], game["away"]["abbr"]
        odds = report.get("odds") or {}
        no_vig = odds.get("noVig") or {}
        for side, other in (("home", "away"), ("away", "home")):
            abbr = game[side]["abbr"]
            if abbr not in starts:
                starts[abbr] = game["start"]
            listed = (report.get("injuries") or {}).get(abbr)
            if listed is not None and kova(abbr) not in injuries:
                injuries[kova(abbr)] = [_injury(item) for item in listed]
        games.append({"id": game["id"], "startsAt": game["start"].isoformat(), "state": game.get("state"),
                      "home": {"team": kova(home), "record": records.get(home), "price": (odds.get("home") or {}).get("moneyline"),
                               "chance": no_vig.get("home")},
                      "away": {"team": kova(away), "record": records.get(away), "price": (odds.get("away") or {}).get("moneyline"),
                               "chance": no_vig.get("away")},
                      "spread": (odds.get("home") or {}).get("spread"), "total": odds.get("total"),
                      "espnPredictor": report.get("predictor"), "draftKingsSpread": report.get("draftKingsSpread")})
    # Days of rest before each team's next game.
    rest = {}
    for abbr, start in starts.items():
        last = _last_played(payload.get("schedule"), start).get(abbr)
        if last:
            rest[kova(abbr)] = max(0, ((start - timedelta(hours=5)).date() - (last - timedelta(hours=5)).date()).days - 1)

    players = []
    try:
        directory = w._roster_directory("nba")
    except Exception:  # noqa: BLE001 -- search waits for ESPN's rosters
        directory = {"players": {}}
    seen = set()
    for entries in (directory.get("players") or {}).values():
        for entry in entries:
            if not entry.get("id") or entry["id"] in seen or not entry.get("teamAbbr"):
                continue
            seen.add(entry["id"])
            pos = POSITION.get(str(entry.get("position") or "").upper(), "F")
            players.append({"id": str(entry["id"]), "name": entry.get("name"), "team": kova(entry["teamAbbr"]),
                            "pos": pos, "position": POSITION_NAME[pos], "jersey": entry.get("jersey")})
    players.sort(key=lambda item: item["name"] or "")

    return {"season": season, "builtAt": payload.get("builtAt"), "teamCount": len(by_team),
            "games": games, "injuries": injuries, "rest": rest, "teams": teams, "players": players,
            "listedPositions": listed_positions(players, season, now), "teamLeaders": team_leaders(own, players),
            "similarityTeams": _similarity(own, season)["current"], "defensePositionSource": "nba-confirmed-starters",
            "dvp": dvp, "teamRanks": ranks, "zoneDefense": {kova(team): {zone: value[:2] for zone, value in row.items()} for team, row in zones.items()},
            "leagueZones": league_zones, "leaguePace": (pace.get("league") or {}).get("poss"),
            "fetchedAt": now.isoformat()}


# ---------------------------------------------------------------- player

def _score(text):
    try:
        own, other = str(text or "").split()[0].split("-")
        return [int(own), int(other)]
    except (ValueError, IndexError):
        return None


def _game_rows(player_id, season, notes, raw_rows=None):
    """His games, newest first, in Kova's shape."""
    w = _wnba()
    if raw_rows is None:
        raw_rows = _trend_history(w, player_id)
    rows = [row for row in raw_rows if (row.get("minutes") or 0) > 0]
    rows.sort(key=lambda row: row.get("date") or "")
    out, previous = [], None
    for row in rows:
        box, values = row.get("box") or {}, row.get("values") or {}
        when = datetime.fromisoformat(str(row["date"]).replace("Z", "+00:00")) - timedelta(hours=5)
        rest = max(0, (when.date() - previous.date()).days - 1) if previous else 3
        previous = when
        score = _score(row.get("score"))
        note = notes.get(str(row.get("gameId"))) or {}
        kind = {"regular": "reg", "preseason": "pre", "postseason": "post"}.get(row.get("seasonKind"), "reg")
        out.append({"id": str(row.get("gameId")), "date": when.date().isoformat(), "season": row.get("season"),
                    "current": row.get("season") == season, "type": kind, "opp": kova(row.get("opponent")),
                    "team": kova(row.get("team")), "home": bool(row.get("isHome")), "win": row.get("result") == "W",
                    "margin": (score[0] - score[1]) if score else 0, "score": score, "min": box.get("min") or 0,
                    "pts": box.get("pts") or 0, "reb": box.get("reb") or 0, "ast": box.get("ast") or 0,
                    "tpm": box.get("tpm") or 0, "stl": box.get("stl") or 0, "blk": box.get("blk") or 0,
                    "tov": box.get("to") or 0, "pf": box.get("pf"), "fgm": box.get("fgm"), "fga": box.get("fga"),
                    "tpa": box.get("tpa"), "ftm": box.get("ftm"), "fta": box.get("fta"),
                    "oreb": values.get("player_offensive_rebounds"), "dreb": values.get("player_defensive_rebounds"),
                    "rest": rest, "usage": note.get("usage"), "started": note.get("started"),
                    "without": [item["name"] for item in note.get("out") or [] if item.get("name")],
                    # Teammates (ESPN ids) who played / sat that game, for the
                    # with / without filters; absent where it isn't known.
                    "teamPlayed": note.get("played"), "teamSat": note.get("sat"),
                    "oppOut": [{"name": item.get("name"), "pos": POSITION.get(str(item.get("pos") or "").upper(), item.get("pos") or "")}
                               for item in note.get("oppOut") or []]})
    out.reverse()
    return out


def _zones(payload, player_id):
    from backend.sports.wnba.league import ZONES
    zones = {zone: [0, 0] for zone in ZONES}
    found = False
    for game in (payload.get("games") or {}).values():
        for side in (game.get("t") or {}).values():
            for pid, index, made, attempts in side.get("z") or []:
                if pid == player_id:
                    zones[ZONES[index]][0] += made
                    zones[ZONES[index]][1] += attempts
                    found = True
    return zones if found else None


def _prizepicks(player_id, name, board=None):
    """His PrizePicks lines tonight by Kova stat: the standard line, goblins
    and demons, and the standard line's moves (line_moves), newest first."""
    import line_moves
    w = _wnba()
    if board is None:
        board = current_lines()[0]
    if not board:
        return {}
    lines = {}
    for row in board:
        stat = MARKETS.get(row.get("marketKey"))
        if str(row.get("playerId") or "") != player_id or not stat or row.get("gameState") not in (None, "pre"):
            continue
        if _started(row.get("startsAt")):
            continue  # started since PrizePicks was last read
        entry = lines.setdefault(stat, {"standard": None, "goblins": [], "demons": [], "startsAt": row.get("startsAt"),
                                        "stat": row.get("market")})
        kind = row.get("modifier") or "standard"
        if kind == "goblin":
            entry["goblins"].append(row["line"])
        elif kind == "demon":
            entry["demons"].append(row["line"])
        else:
            entry["standard"] = row["line"]
    lines = {stat: entry for stat, entry in lines.items() if entry["standard"] is not None}
    if not lines:
        return {}
    try:
        moves, checked = line_moves.player_moves("nba", name), line_moves.checked().get("nba")
    except Exception:  # noqa: BLE001 -- the lines stand without their moves
        moves, checked = [], None
    for stat, entry in lines.items():
        entry["goblins"] = sorted(set(entry["goblins"]))
        entry["demons"] = sorted(set(entry["demons"]))
        mine = [move for move in moves if move.get("kind") == "line"
                and MARKETS.get(w._market_of(line_moves.norm(move.get("stat")))) == stat
                and (not entry["startsAt"] or not move.get("startsAt") or str(move["startsAt"])[:10] == str(entry["startsAt"])[:10])]
        entry["moves"] = [{"at": move.get("at"), "from": move.get("from"), "to": move.get("to")} for move in mine]
        entry["opened"] = mine[-1]["from"] if mine else entry["standard"]
        entry["checked"] = checked
    return lines


def build_player(player_id, with_lines=True):
    from backend.sports.wnba import context
    season, own, payload = _season()
    notes = context.game_notes([own], player_id) if own.get("games") else {}
    games = _game_rows(player_id, season, notes)
    index = _similarity(own, season)
    stored = own.get("games") or {}
    for game in games:
        source = stored.get(game["id"])
        if source and game["current"]:
            day = str(source.get("date") or "")[:10]
            before = index["days"].get(day, {})
            ours, theirs = before.get(game["team"], {}), before.get(game["opp"], {})
            game["pregame"] = {"pace": (ours["pace"] + theirs["pace"]) / 2 if ours.get("pace") is not None and theirs.get("pace") is not None else None,
                               "defense": theirs.get("defense", {}), "paceRank": theirs.get("paceRank"), "defenseRanks": theirs.get("defenseRanks", {})}
    current = [game for game in games if game["current"] and game["type"] != "pre"]
    used = [game["usage"] for game in current if game.get("usage") is not None]
    usage = {"season": round(sum(used) / len(used), 1), "l5": round(sum(used[:5]) / len(used[:5]), 1)} if len(used) >= 3 else None
    name = ""
    for entries in (_wnba()._roster_directory("nba").get("players") or {}).values():
        for entry in entries:
            if str(entry.get("id")) == player_id:
                name = entry.get("name") or ""
    return {"id": player_id, "name": name, "season": season, "games": games,
            "shots": _zones(own, player_id) if own.get("games") else None, "usage": usage,
            "prizepicks": (_prizepicks(player_id, name) if name else {}) if with_lines else {},
            "fetchedAt": datetime.now(timezone.utc).isoformat()}


_player_answers: dict = {}


def player_answer(player_id):
    """His saved games (rebuilt in the background) with tonight's lines as
    of the last PrizePicks check, composed once per check."""
    name = f"player-base-v4:{player_id}"
    at, base = stamped(name, KEEP["player"], lambda: build_player(player_id, with_lines=False))
    rows, lines_at = current_lines()
    key = (at, lines_at)
    hit = _player_answers.get(player_id)
    if hit and hit[0] == key:
        return hit[1]
    try:
        prizepicks = _prizepicks(player_id, base.get("name") or "", rows) if base.get("name") else {}
    except Exception:  # noqa: BLE001 -- the games stand without the lines
        prizepicks = {}
    value = {**base, "prizepicks": prizepicks, "statsUpdatedAt": base.get("updatedAt") or _iso(at),
             "linesAt": _iso(lines_at), "updatedAt": _iso(max(at, lines_at or 0))}
    if len(_player_answers) > 300:
        _player_answers.clear()
    _player_answers[player_id] = (key, value)
    return value


# ---------------------------------------------------------------- starters vs a team

def _archive(days):
    """day -> {player (line_moves.norm): {Kova stat: line}}, every day in one read."""
    import line_archive
    import line_moves
    w = _wnba()
    days = sorted(set(days))
    try:
        reply = line_moves._pipeline([["HGETALL", line_archive.key("nba", day)] for day in days]) or []
    except Exception:  # noqa: BLE001 -- the games show without their lines
        reply = []
    out = {}
    for day, flat in zip(days, reply):
        kept = {}
        for field, value in zip((flat or [])[0::2], (flat or [])[1::2]):
            player, _, stat = str(field).partition("|")
            key = MARKETS.get(w._market_of(stat))
            try:
                if key:
                    kept.setdefault(player, {})[key] = float(value)
            except (TypeError, ValueError):
                continue
        out[day] = kept
    return out


def build_starters(team):
    """Every starter who faced `team` this season, by G / F / C, newest
    first, with his standard PrizePicks line that night when it was kept."""
    import line_moves
    from backend.sports.wnba import context
    from backend.sports.wnba.league import FIELDS
    index = {name: number + 2 for number, name in enumerate(FIELDS)}
    season, own, _ = _season()
    games = context.team_games(own).get(espn_code(team), []) if own.get("games") else []
    players = own.get("players") or {}
    days = {game["id"]: (datetime.fromisoformat(str(game["date"]).replace("Z", "+00:00")) - timedelta(hours=6)).date().isoformat()
            for game in games}
    lines = _archive(days.values())
    raw_games = own.get("games") or {}
    starter_days = _confirmed_starter_days(
        (raw_games.get(str(game["id"]), {}) for game in games), season)
    out = {pos: [] for pos in ("G", "F", "C") + SLOTS}
    for game in reversed(games):
        confirmed = nba_starter_slots.match(raw_games.get(str(game["id"]), {}), players, starter_days, kova)
        slots = {str(row[0]): pos for pos, row in confirmed.get(game["opponent"], {}).items()}
        for row in game["opp"]["p"]:
            if not row[1] or not row[index["min"]]:
                continue
            person = players.get(row[0]) or ["", ""]
            position = context.primary_position(person)
            if position not in out:
                continue
            value = lambda key: row[index[key]] or 0
            result = {"date": days[game["id"]], "name": person[0], "espnId": row[0], "team": kova(game["opponent"]),
                                  "atTeam": bool(game["home"]), "started": True, "min": value("min"),
                                  "pts": value("pts"), "reb": value("reb"), "ast": value("ast"), "tpm": value("tpm"),
                                  "stl": value("stl"), "blk": value("blk"), "tov": value("to"),
                      "lines": lines.get(days[game["id"]], {}).get(line_moves.norm(person[0])) or None}
            out[position].append(result)
            if slot := slots.get(str(row[0])):
                out[slot].append(result)
    return {"team": team, "positions": out, "fetchedAt": datetime.now(timezone.utc).isoformat()}


# ---------------------------------------------------------------- trends

TREND_BUDGET = 8
_trend_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="kova-trends")
_trend_jobs = {}
_trend_lock = threading.Lock()


def _trend_history(w, player_id):
    # Trends only needs full-game stats, not period/dunk enrichment.
    games = {}
    for season in w._nba_seasons():
        for game in w._game_logs(player_id, season, "nba").get("rows", []):
            games[str(game.get("gameId"))] = game
    return sorted(games.values(), key=lambda game: game.get("date") or "")


def _trend_histories(w, ids, budget=None):
    now = time.time()
    with _trend_lock:
        for player_id, (at, job) in list(_trend_jobs.items()):
            if job.done() and (player_id not in ids or now - at >= KEEP["player"]):
                del _trend_jobs[player_id]
        for player_id in ids:
            if player_id not in _trend_jobs:
                _trend_jobs[player_id] = (now, _trend_pool.submit(_trend_history, w, player_id))
        jobs = {player_id: _trend_jobs[player_id][1] for player_id in ids}
    wait(list(jobs.values()), timeout=TREND_BUDGET if budget is None else budget)
    histories = {}
    for player_id, job in jobs.items():
        if not job.done():
            continue
        try:
            histories[player_id] = job.result()
        except Exception:  # A failed player is retried, never treated as checked.
            with _trend_lock:
                if _trend_jobs.get(player_id, (None, None))[1] is job:
                    del _trend_jobs[player_id]
    return histories


def _stored_trend_inputs(ids):
    """Index completed ESPN box scores once for the slate."""
    from backend.sports.wnba import context, league

    season = league.current_season(league="nba")
    own = league.stored(season, "nba") or {}
    histories = defaultdict(list)
    shots = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    wanted = set(ids)
    for game in (own.get("games") or {}).values():
        sides = game.get("t") or {}
        if len(sides) != 2:
            continue
        for team, side in sides.items():
            opponent = next(code for code in sides if code != team)
            for row in side.get("p") or []:
                pid = str(row[0])
                if pid not in wanted or not row[2]:
                    continue
                box = dict(zip(league.FIELDS, row[2:]))
                values = {market: context.stat_value(row, stat) for market, stat in MARKETS.items() if stat in TREND_STATS}
                histories[pid].append({"gameId": game["id"], "date": game["date"], "season": season,
                                       "seasonKind": {1: "preseason", 3: "postseason"}.get(game.get("type"), "regular"),
                                       "opponent": opponent, "team": team, "minutes": box["min"], "box": box, "values": values})
            for pid, index, made, attempts in side.get("z") or []:
                if pid in wanted:
                    cell = shots[pid][league.ZONES[index]]
                    cell[0] += made
                    cell[1] += attempts
    ready = {pid: sorted(games, key=lambda game: game["date"]) for pid, games in histories.items()
             if len([game for game in games if game["seasonKind"] != "preseason"]) >= 10}
    return season, own, ready, shots



def _started(starts, now=None):
    try:
        return bool(starts) and datetime.fromisoformat(str(starts).replace("Z", "+00:00")) <= (now or datetime.now(timezone.utc))
    except ValueError:
        return False


def _trend_wanted(board, now=None):
    """The standard lines Trends reads, still to start."""
    now = now or datetime.now(timezone.utc)
    out = []
    for row in board or []:
        if not row.get("playerId") or (row.get("modifier") or "standard") != "standard":
            continue
        if MARKETS.get(row.get("marketKey")) not in TREND_STATS or row.get("gameState") not in (None, "pre"):
            continue
        if _started(row.get("startsAt"), now):
            continue
        out.append(row)
    return out


def build_trend_base(board=None, budget=None):
    """The heavy half of Trends, built in the background: for each player
    with a line, his last 10 games' values by stat (newest first) and his
    profile. The lines themselves are merged in later (merge_trends)."""
    w = _wnba()
    if board is None:
        board = current_lines()[0]
    ids = sorted({str(row["playerId"]) for row in _trend_wanted(board)})
    season, own, histories, shots = _stored_trend_inputs(ids) if ids else (None, {}, {}, {})
    missing = [pid for pid in ids if pid not in histories]
    if missing:
        histories.update(_trend_histories(w, missing, budget))
    values = {}
    for pid, history in histories.items():
        logs = [log for log in history or [] if log.get("seasonKind") != "preseason" and (log.get("minutes") or 0) > 0]
        mine = {}
        for market, stat in MARKETS.items():
            if stat not in TREND_STATS:
                continue
            found = [(log.get("values") or {}).get(market) for log in logs]
            found = [value for value in found if value is not None][-10:]
            if len(found) == 10:
                mine[market] = list(reversed(found))
        values[pid] = mine
    from backend.sports.wnba.context import game_notes_many
    notes = game_notes_many([own], set(histories)) if histories else {}
    profiles = {}
    for pid in histories:
        games = _game_rows(pid, season, notes.get(pid) or {}, raw_rows=histories[pid])
        used = [game["usage"] for game in games if game["current"] and game["type"] != "pre" and game["usage"] is not None]
        usage = {"season": round(sum(used) / len(used), 1), "l5": round(sum(used[:5]) / len(used[:5]), 1)} if len(used) >= 3 else None
        fields = ("id", "date", "opp", "current", "type", "min", "pts", "reb", "ast", "tpm", "without")
        profiles[pid] = {"games": [{key: g[key] for key in fields} for g in games if g["type"] != "pre"],
                         "shots": shots.get(pid), "usage": usage}
    return {"season": season, "values": values, "profiles": profiles, "checked": sorted(histories),
            "complete": len(histories) == len(ids), "finals": sorted(_finals()),
            "fetchedAt": datetime.now(timezone.utc).isoformat()}


def merge_trends(base, board, now=None):
    """Trends at the current lines: each standard line his last 10 cleared
    at least TREND_MIN_HITS times, best first. Hit rates follow the line;
    nothing here scores the matchup."""
    wanted = _trend_wanted(board, now)
    ids = {str(row["playerId"]) for row in wanted}
    values, checked = base.get("values") or {}, set(base.get("checked") or ())
    rows = []
    for row in wanted:
        last10 = (values.get(str(row["playerId"])) or {}).get(row["marketKey"])
        if not last10 or len(last10) < 10:
            continue
        hits = [value > row["line"] for value in last10]
        if sum(hits) < TREND_MIN_HITS:
            continue
        streak = 0
        for hit in hits:
            if not hit:
                break
            streak += 1
        rows.append({"id": str(row["playerId"]), "stat": MARKETS[row["marketKey"]], "line": row["line"],
                     "hits": [1 if hit else 0 for hit in hits], "streak": streak, "league": "NBA", "startsAt": row.get("startsAt")})
    rows.sort(key=lambda item: (-sum(item["hits"]), -item["streak"]))
    profiles = base.get("profiles") or {}
    return {"rows": rows, "profiles": {pid: profiles[pid] for pid in {row["id"] for row in rows} if pid in profiles},
            "players": len(ids & checked), "asked": len(ids), "complete": ids <= checked,
            "fetchedAt": datetime.now(timezone.utc).isoformat()}


def build_trends():
    """Base and lines in one go (no background jobs, and the tests)."""
    board = current_lines()[0]
    return merge_trends(build_trend_base(board), board)


TREND_BASE = "trend-base-v1"
TREND_LIVE = "trends-live-v1"
TREND_BASE_KEEP = 3 * 3600
_trend_answer = {"key": None, "value": None}


def trends_answer():
    """Saved Trends at the latest PrizePicks lines. With no lines read yet
    (the server just started), the last saved Trends, minus started lines."""
    building = TREND_BASE not in _memory and _gate(TREND_BASE).locked()
    if not building:
        at, base = stamped(TREND_BASE, TREND_BASE_KEEP, lambda: build_trend_base(budget=90))
    rows, lines_at = current_lines()
    if rows is None or building:
        # No lines yet, or the first base is still being built (a new
        # server): the last saved Trends rather than a wait.
        saved = _memory.get(TREND_LIVE) or _saved(TREND_LIVE) or _saved("trends-profiles-v1")
        if saved:
            value = saved[1]
            return {**value, "rows": [row for row in value.get("rows") or [] if not _started(row.get("startsAt"))]}
        if building:
            at, base = stamped(TREND_BASE, TREND_BASE_KEEP, lambda: build_trend_base(budget=90))
        rows = rows or []
    key = (at, lines_at)
    if _trend_answer["key"] == key:
        return _trend_answer["value"]
    value = merge_trends(base, rows)
    value.update(statsUpdatedAt=base.get("updatedAt") or _iso(at), linesAt=_iso(lines_at),
                 updatedAt=_iso(max(at, lines_at or 0)))
    if not value["complete"] and time.time() - at > 10 * 60:
        # Players new on the board since the base was built.
        _refresh_later(TREND_BASE, lambda: build_trend_base(budget=90))
    _trend_answer.update(key=key, value=value)
    return value


# ---------------------------------------------------------------- current depth charts

def build_depth(team):
    from backend.sports.wnba import depth
    payload, status = depth._get(depth.SITE.format(team=espn_code(team).lower()))
    parsed = depth.parse(payload)
    chart = depth.valid_chart(depth.ids_of(parsed))
    if not chart:
        raise ValueError("ESPN depth chart unavailable")
    positions = {}
    for slot in depth.SLOTS:
        names = {aid: name for _, aid, name in parsed[slot]}
        positions[slot.upper()] = [{"id": aid, "name": names.get(aid) or None} for aid in chart[slot]]
    return {"team": team, "positions": positions, "source": "ESPN", "fetchedAt": datetime.now(timezone.utc).isoformat()}


# ---------------------------------------------------------------- background jobs
#
# Started with the server (dev_server.py, on Render). Two loops' worth of work
# on one thread:
#   - PrizePicks every LINES_EVERY seconds (no faster): the lines Trends and
#     the player pages read, merged into the saved Trends;
#   - the heavy answers (league, Trends' base, starters vs every team, the
#     players with lines) rebuilt and saved every HEAVY_EVERY, and soon after
#     games go final, so no visitor waits on them.

LINES_EVERY = 60
LINES_STALE = 20 * 60  # lines older than this (PrizePicks down) are not shown
HEAVY_EVERY = 6 * 3600
FINALS_EVERY = 10 * 60
HEAVY_GAP = 30 * 60  # at most one rebuild for finished games this often
HEAVY_PAUSE = 0.5
LEAGUE = "league-matchup-market-v1"
LEAGUE_EVERY = 5 * 60  # tonight's injuries and prices, kept current without a visit
TEAMS = ("ATL", "BOS", "BKN", "CHA", "CHI", "CLE", "DAL", "DEN", "DET", "GSW", "HOU", "IND", "LAC", "LAL", "MEM", "MIA",
         "MIL", "MIN", "NOP", "NYK", "OKC", "ORL", "PHI", "PHX", "POR", "SAC", "SAS", "TOR", "UTA", "WAS")
_lines = {"at": 0.0, "rows": None, "signature": None, "saved": 0.0, "dirty": False}
_background = {"started": False, "heavy": False, "heavyAt": 0.0}


def poll_lines():
    """PrizePicks now (not its two-minute copy): the NBA board's rows."""
    import prizepicks_export_core as feed
    w = _wnba()
    feed._fetch_projection_rows(force=True, league="NBA")
    loaded = (feed._PROJECTION_CACHE.get("NBA") or {}).get("loaded_at") or time.time()
    w._nba_memory["at"] = 0.0  # the board from the rows just read
    rows = w._nba_board(include_history=False).get("rows") or []
    _lines.update(at=float(loaded), rows=rows)
    return rows


def current_lines():
    """(rows, read at): the background reader's latest lines. Without the
    background jobs (tests, a local run), the board read here. (None, None)
    while the background reader has none yet or PrizePicks has been down
    for LINES_STALE."""
    if _background["started"]:
        if _lines["rows"] is None or time.time() - _lines["at"] > LINES_STALE:
            return None, None
        return _lines["rows"], _lines["at"]
    try:
        board = _wnba()._nba_board(include_history=False)
    except Exception:  # noqa: BLE001 -- PrizePicks down: no lines
        return None, None
    try:
        at = datetime.fromisoformat(str(board.get("fetchedAt"))).timestamp()
    except (TypeError, ValueError):
        at = time.time()
    return board.get("rows") or [], at


def _finals():
    """ESPN's finished NBA games yesterday and today (US dates)."""
    w = _wnba()
    east = datetime.now(timezone.utc) - timedelta(hours=5)
    return {game["id"] for offset in (-1, 0) for game in w._safe(w._nba_day, (east + timedelta(days=offset)).strftime("%Y%m%d"), [])
            if game.get("state") == "post"}


def _after_lines():
    """Trends at the new lines, saved (at most every few minutes) when they
    changed, so a restart has them before PrizePicks is read again."""
    rows = _lines["rows"] or []
    signature = hash(tuple(sorted((str(row.get("playerId")), row.get("marketKey"), row.get("modifier"), row.get("line"))
                                  for row in rows)))
    if signature != _lines["signature"]:
        _lines["signature"], _lines["dirty"] = signature, True
    value = trends_answer()
    if _lines.get("dirty") and time.time() - _lines["saved"] >= 180:
        _lines["saved"], _lines["dirty"] = time.time(), False
        _remember(TREND_LIVE, time.time(), value)
        _save(TREND_LIVE, time.time(), value)


def refresh_heavy():
    """Rebuild and save every heavy answer, one at a time (a small server)."""
    started = time.time()
    jobs = [(LEAGUE, build_league), (TREND_BASE, lambda: build_trend_base(budget=180))]
    jobs += [(f"starters-confirmed-v1:{team}", lambda team=team: build_starters(team)) for team in TEAMS]
    ids = {str(row["playerId"]) for row in (_lines["rows"] or []) if row.get("playerId")}
    ids |= {name.split(":", 1)[1] for name in list(_memory) if name.startswith("player-base-v4:")}
    jobs += [(f"player-base-v4:{pid}", lambda pid=pid: build_player(pid, with_lines=False)) for pid in sorted(ids)[:250]]
    failed = 0
    for name, build in jobs:
        try:
            rebuild(name, build)
        except Exception:  # noqa: BLE001 -- that one keeps its old copy
            failed += 1
        time.sleep(HEAVY_PAUSE)  # room for visitors on a 0.1-CPU server
    import gc
    gc.collect()
    print(f"kova: rebuilt {len(jobs) - failed}/{len(jobs)} saved answers in {time.time() - started:.0f}s", flush=True)


def _heavy_in_background():
    if _background["heavy"]:
        return
    _background["heavy"] = True
    _background["heavyAt"] = time.time()

    def run():
        try:
            refresh_heavy()
        except Exception:  # noqa: BLE001
            import traceback
            traceback.print_exc()
        finally:
            _background["heavy"] = False
    threading.Thread(target=run, name="kova-heavy", daemon=True).start()


def _background_loop():
    saved = _memory.get(TREND_BASE) or _saved(TREND_BASE)
    if saved:
        _remember(TREND_BASE, *saved)
        # A copy from before a restart counts: no full rebuild at every deploy.
        _background["heavyAt"] = saved[0]
    finals_checked = 0.0
    while True:
        began = time.time()
        try:
            poll_lines()
        except Exception as error:  # noqa: BLE001 -- the last lines stand until LINES_STALE
            print(f"kova: PrizePicks read failed ({type(error).__name__})", flush=True)
        try:
            _after_lines()
        except Exception:  # noqa: BLE001
            import traceback
            traceback.print_exc()
        league = _memory.get(LEAGUE)
        if not _background["heavy"] and LEAGUE not in _refreshing and (league is None or time.time() - league[0] >= LEAGUE_EVERY):
            _refresh_later(LEAGUE, build_league)
        due = time.time() - _background["heavyAt"] >= HEAVY_EVERY
        if not due and time.time() - finals_checked >= FINALS_EVERY:
            finals_checked = time.time()
            try:
                base = (_memory.get(TREND_BASE) or (0, {}))[1]
                new = _finals() - set(base.get("finals") or ())
                due = bool(new) and time.time() - _background["heavyAt"] >= HEAVY_GAP
            except Exception:  # noqa: BLE001 -- ESPN down: next check
                pass
        if due:
            _heavy_in_background()
        time.sleep(max(5.0, LINES_EVERY - (time.time() - began)))


def start_background():
    """Start the background jobs once (dev_server.py calls this on Render)."""
    with _lock:
        if _background["started"]:
            return False
        _background["started"] = True
    threading.Thread(target=_background_loop, name="kova-background", daemon=True).start()
    print("kova: background lines and saved answers started", flush=True)
    return True


# ---------------------------------------------------------------- handler

def answer(resource, query):
    arg = lambda name: (query.get(name) or [""])[0].strip()
    if resource == "league":
        return 200, kept(LEAGUE, KEEP["league"], build_league)
    if resource == "player":
        player_id = arg("id")
        if not player_id.isdigit() or len(player_id) > 12:
            return 400, {"error": "A player id is required."}
        return 200, player_answer(player_id)
    if resource == "starters":
        team = arg("team").upper()
        if not team.isalpha() or not 2 <= len(team) <= 4:
            return 400, {"error": "A team is required."}
        return 200, kept(f"starters-confirmed-v1:{team}", KEEP["starters"], lambda: build_starters(team))
    if resource == "depth":
        team = arg("team").upper()
        if team not in {"ATL", "BOS", "BKN", "CHA", "CHI", "CLE", "DAL", "DEN", "DET", "GSW", "HOU", "IND", "LAC", "LAL", "MEM", "MIA", "MIL", "MIN", "NOP", "NYK", "OKC", "ORL", "PHI", "PHX", "POR", "SAC", "SAS", "TOR", "UTA", "WAS"}:
            return 400, {"error": "A valid NBA team is required."}
        return 200, kept(f"depth-v1:{team}", 15 * 60, lambda: build_depth(team))
    if resource == "trends":
        return 200, trends_answer()
    if resource == "line-archive-status":
        import line_archive
        import line_moves
        from datetime import date

        requested = arg("date")
        try:
            day = date.fromisoformat(requested).isoformat() if requested else line_archive.day_of(time.time())
        except ValueError:
            return 400, {"error": "Use an archive date in YYYY-MM-DD format."}
        try:
            match = line_moves._pipeline([["HLEN", line_archive.key("nba", day)]])
            if match is None:
                return 503, {"error": "Line archive storage is unavailable."}
            return 200, {"date": day, "archivedLines": int(match[0]), "captureEnabled": line_moves.enabled()}
        except Exception:  # noqa: BLE001 -- a failed read is distinct from an empty archive.
            return 503, {"error": "Line archive storage is unavailable."}
    return 404, {"error": "Unknown resource."}


_bodies: dict = {}


def _encoded(payload):
    """The JSON bytes, worked out once per saved answer (answers are reused
    as-is until rebuilt; the payload is held so its id isn't reused)."""
    hit = _bodies.get(id(payload))
    if hit and hit[0] is payload:
        return hit[1]
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    if isinstance(payload, dict) and payload.get("updatedAt"):
        if len(_bodies) >= 64:
            _bodies.pop(next(iter(_bodies)))
        _bodies[id(payload)] = (payload, body)
    return body


class handler(BaseHTTPRequestHandler):
    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.send_header("Access-Control-Max-Age", "86400")
        self.end_headers()

    def do_GET(self):
        query = parse_qs(urlparse(self.path).query)
        resource = (query.get("resource") or [""])[0]
        try:
            status, payload = answer(resource, query)
        except Exception:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            status, payload = 503, {"error": "Kova's data is temporarily unavailable."}
        body = _encoded(payload)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        live = resource in ("trends", "player")
        self.send_header("Cache-Control", ("public, max-age=30, stale-while-revalidate=60" if live else
                                           "public, max-age=60, stale-while-revalidate=300") if status == 200 else "no-store")
        if status == 200 and isinstance(payload, dict) and payload.get("updatedAt"):
            self.send_header("X-Kova-Updated-At", str(payload["updatedAt"]))
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.end_headers()
        self.wfile.write(body)
