"""NBA.com confirmed starting slots, matched to ESPN's actual starters."""
import json
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen

SLOTS = ("PG", "SG", "SF", "PF", "DC")
URL = "https://stats.nba.com/js/data/leaders/00_daily_lineups_{}.json"
ARCHIVE = Path(__file__).with_name("nba_starter_slots_2027.json")


def name_key(name):
    return "".join(c for c in unicodedata.normalize("NFKD", name.lower()) if c.isalnum())


def dates_for(game):
    try:
        tip = datetime.fromisoformat(str(game.get("date")).replace("Z", "+00:00"))
    except ValueError:
        return ()
    day = tip.astimezone(timezone.utc).date() if tip.tzinfo else tip.date()
    # Check both UTC and the preceding date because NBA.com's feed uses Eastern dates.
    return day.isoformat(), (day - timedelta(days=1)).isoformat()


def fetch_day(day):
    request = Request(URL.format(day.replace("-", "")), headers={"User-Agent": "Mozilla/5.0"})
    with urlopen(request, timeout=4) as response:
        payload = json.load(response)
    games = []
    for game in payload.get("games", []):
        if game.get("gameStatus") != 3:
            continue
        sides = {}
        for key in ("homeTeam", "awayTeam"):
            team = game.get(key) or {}
            entries = [(item["position"], item["playerName"]) for item in team.get("players", [])
                       if item.get("lineupStatus") == "Confirmed" and item.get("rosterStatus") == "Active"
                       and item.get("position") in ("PG", "SG", "SF", "PF", "C") and item.get("playerName")]
            if len(entries) == 5 and len(dict(entries)) == 5 and team.get("teamAbbreviation"):
                sides[team["teamAbbreviation"]] = dict(entries)
        if len(sides) == 2:
            games.append(sides)
    return games


def archived_days(season):
    return json.loads(ARCHIVE.read_text(encoding="utf-8")) if season == 2027 else {}


def match(game, players, days, team_code):
    teams = game.get("t") or {}
    if len(teams) != 2:
        return {}
    result = {}
    for day in dates_for(game):
        for confirmed in days.get(day, []):
            if set(confirmed) != {team_code(team) for team in teams}:
                continue
            matched = {}
            for team, box in teams.items():
                starters = [row for row in box.get("p", []) if row[1]]
                names = {name_key((players.get(str(row[0])) or [""])[0]): row for row in starters}
                assignments = {("DC" if pos == "C" else pos): names.get(name_key(name))
                               for pos, name in confirmed[team_code(team)].items()}
                if (len(starters) == len(names) == len(assignments) == 5 and all(assignments.values())
                        and len({row[0] for row in assignments.values()}) == 5):
                    matched[team] = assignments
            if len(matched) == 2:
                if result and result != matched:
                    return {}
                result = matched
    return result
