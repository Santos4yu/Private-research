"""kova_data.py (/api/kova): the new Kova site's read-only data, in the shapes its
src/data/api.js reads (PrizePicks, line moves and kept lines stubbed)."""
import importlib.util
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def load():
    spec = importlib.util.spec_from_file_location("kova_under_test", ROOT / "kova_data.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def row(player_id, market, line, modifier="standard", starts="2099-12-09T00:00:00+00:00"):
    return {"playerId": player_id, "marketKey": market, "market": "Points", "line": line, "modifier": modifier,
            "startsAt": starts, "gameState": "pre"}


class KovaTests(unittest.TestCase):
    def test_archive_status_reads_saved_count(self):
        import line_moves
        with mock.patch.object(line_moves, "_pipeline", return_value=[12]) as read, \
                mock.patch.object(line_moves, "enabled", return_value=True):
            status, answer = self.kova.answer("line-archive-status", {"date": ["2026-12-10"]})
        self.assertEqual(status, 200)
        self.assertEqual(answer, {"date": "2026-12-10", "archivedLines": 12, "captureEnabled": True})
        read.assert_called_once_with([["HLEN", "krazy:lines:v1:nba:2026-12-10"]])

    def test_recent_starter_windows_do_not_backfill_missing_games(self):
        from backend.sports.wnba.nba_starter_slots import SLOTS

        def game(points):
            return {position: {"pts": points} for position in SLOTS}

        results = {"A": [game(99)] * 6 + [game(10), None, game(20), None, game(30)],
                   "B": [game(15)] * 11}
        recent = self.kova._starter_windows(results, ("pts",), 2)
        last_five = recent["A"]["l5"]
        self.assertEqual(last_five["coverage"], 3)
        self.assertEqual(last_five["defense"]["PG"]["pts"], 20)
        self.assertEqual(last_five["defenseRanks"]["PG"]["pts"], 1)
        self.assertEqual(recent["A"]["l10"]["coverage"], 8)

    @classmethod
    def setUpClass(cls):
        cls.kova = load()

    def test_team_codes(self):
        self.assertEqual(self.kova.kova("GS"), "GSW")
        self.assertEqual(self.kova.kova("UTAH"), "UTA")
        self.assertEqual(self.kova.kova("BOS"), "BOS")
        self.assertEqual(self.kova.espn_code("WAS"), "WSH")
        self.assertEqual(self.kova.espn_code("ATL"), "ATL")

    def test_similarity_uses_only_prior_dates_and_normalizes_overtime(self):
        from backend.sports.wnba.league import FIELDS
        def side(points=10, minutes=240, attempts=100):
            values = {"pts": points, "min": minutes, "fga": attempts}
            return {"p": [["1", True, *(values.get(field, 0) for field in FIELDS)]], "g": {"1": "G"}}
        games = {str(day): {"date": f"2026-11-{day:02d}T20:00:00Z", "type": "reg",
                           "t": {"AAA": side(), "BBB": side()}} for day in range(1, 6)}
        games["6"] = {"date": "2026-11-06T20:00:00Z", "type": "reg",
                      "t": {"AAA": side(100, 265, 100 * 53 / 48), "BBB": side(100, 265, 100 * 53 / 48)}}
        index = self.kova.similarity_index({"games": games})
        self.assertIsNone(index["days"]["2026-11-05"]["AAA"]["pace"])
        self.assertEqual(index["days"]["2026-11-06"]["AAA"]["defense"]["G"]["pts"], 10)
        self.assertAlmostEqual(index["current"]["AAA"]["pace"], 100)
        self.assertEqual(index["current"]["AAA"]["defense"]["G"]["pts"], 25)

    def test_similarity_does_not_guess_missing_position_labels(self):
        from backend.sports.wnba.league import FIELDS
        values = {"min": 240, "fga": 100}
        side = {"p": [["1", True, *(values.get(field, 0) for field in FIELDS)]]}
        games = {str(day): {"date": f"2026-11-{day:02d}", "type": "reg", "t": {"A": side, "B": side}} for day in range(1, 7)}
        self.assertEqual(self.kova.similarity_index({"games": games})["current"]["A"]["defense"], {})

    def test_similarity_ranks_allowance_most_first_and_preserves_ties(self):
        from backend.sports.wnba.league import FIELDS
        def side(points):
            values = {"min": 240, "pts": points, "fga": 100}
            return {"p": [["1", True, *(values.get(field, 0) for field in FIELDS)]], "g": {"1": "G"}}
        games = {str(day): {"date": f"2026-11-{day:02d}", "type": 2, "t": {"A": side(10), "B": side(20)}} for day in range(1, 7)}
        index = self.kova.similarity_index({"games": games})
        self.assertEqual(index["current"]["A"]["defenseRanks"]["G"]["pts"], 1)
        self.assertEqual(index["current"]["B"]["defenseRanks"]["G"]["pts"], 2)
        self.assertEqual(index["current"]["A"]["paceRank"], index["current"]["B"]["paceRank"])
        self.assertIsNone(index["days"]["2026-11-05"]["A"]["paceRank"])

    def test_schedule_includes_props_after_empty_tomorrow(self):
        from datetime import datetime, timedelta, timezone
        from backend.sports.wnba import matchup
        now = datetime(2026, 12, 9, 4, tzinfo=timezone.utc)
        game = {"id": "next", "start": now + timedelta(hours=45),
                "home": {"abbr": "CLE"}, "away": {"abbr": "MIA"}}
        w = self.kova._wnba()
        def day(date):
            return [game] if date == "20261210" else []
        with mock.patch.object(w, "_nba_day", side_effect=day), \
                mock.patch.object(matchup, "matchup", return_value={}):
            self.assertEqual(self.kova._tonight_games(now), [(game, {})])

    def test_team_leaders_keep_ties_and_count_only_current_team(self):
        from backend.sports.wnba.league import FIELDS
        def box(pid, pts, ast):
            values = {"pts": pts, "ast": ast}
            return [pid, True, *(values.get(field, 0) for field in FIELDS)]
        games = {"1": {"t": {"SA": {"p": [box("1", 8, 4), box("2", 10, 2)]}}},
                 "2": {"t": {"SA": {"p": [box("1", 2, 3), box("3", 50, 20)]}}}}
        roster = [{"id": pid, "team": team} for pid, team in
                  [("1", "SAS"), ("2", "SAS"), ("3", "BOS")]]
        self.assertEqual(self.kova.team_leaders({"games": games}, roster),
                         {"SAS": {"1": ["pts", "ast"], "2": ["pts"]}})

    def test_prizepicks_tiers_and_moves(self):
        import line_moves
        w = self.kova._wnba()
        board = {"rows": [row("1", "player_points", 26.5), row("1", "player_points", 24.5, "goblin"),
                          row("1", "player_points", 29.5, "demon"), row("1", "player_points", 31.5, "demon"),
                          row("2", "player_points", 10.5), row("1", "player_rebounds", 3.5, "goblin")]}
        moves = [{"kind": "line", "stat": "Points", "from": 25.5, "to": 26.5, "at": "2026-12-08T18:00:00+00:00",
                  "startsAt": "2099-12-09T00:00:00+00:00"},
                 {"kind": "line", "stat": "Points", "from": 24.5, "to": 25.5, "at": "2026-12-08T16:00:00+00:00",
                  "startsAt": "2099-12-09T00:00:00+00:00"},
                 {"kind": "line", "stat": "Rebounds", "from": 3.5, "to": 4.5, "at": "2026-12-08T16:00:00+00:00"}]
        with mock.patch.object(w, "_nba_board", return_value=board), \
                mock.patch.object(line_moves, "player_moves", return_value=moves), \
                mock.patch.object(line_moves, "checked", return_value={"nba": "2026-12-08T19:00:00+00:00"}):
            lines = self.kova._prizepicks("1", "Jalen Brunson")
        # Rebounds has only a goblin: no standard line, so no entry.
        self.assertEqual(sorted(lines), ["pts"])
        points = lines["pts"]
        self.assertEqual(points["standard"], 26.5)
        self.assertEqual(points["goblins"], [24.5])
        self.assertEqual(points["demons"], [29.5, 31.5])
        self.assertEqual(points["opened"], 24.5)
        self.assertEqual([move["to"] for move in points["moves"]], [26.5, 25.5])
        self.assertEqual(points["checked"], "2026-12-08T19:00:00+00:00")

    def test_trends_keep_lines_his_last_ten_clear(self):
        w = self.kova._wnba()
        board = {"rows": [row("1", "player_points", 20.5), row("2", "player_points", 20.5),
                          row("1", "player_points", 18.5, "goblin")]}
        logs = lambda scores: [{"gameId": str(i), "date": f"2026-11-{i + 1:02d}", "season": 2027, "box": {"min": 30, "pts": score},
                              "minutes": 30, "seasonKind": "regular", "values": {"player_points": score}}
                              for i, score in enumerate(scores)]
        histories = {"1": logs([10, 22, 25, 30, 18, 24, 26, 21, 23, 27, 28]), "2": logs([10] * 12)}
        with mock.patch.object(w, "_nba_board", return_value=board), \
                mock.patch.object(self.kova, "_stored_trend_inputs", return_value=(2027, {}, {}, {})), \
                mock.patch.object(self.kova, "_trend_histories", return_value=histories):
            found = self.kova.build_trends()
        self.assertEqual(len(found["rows"]), 1)
        trend = found["rows"][0]
        self.assertEqual((trend["id"], trend["stat"], trend["line"]), ("1", "pts", 20.5))
        # Newest first: 28, 27, 23, 21 over, then 26, 24 over, 18 under...
        self.assertEqual(trend["hits"], [1, 1, 1, 1, 1, 1, 0, 1, 1, 1])
        self.assertEqual(trend["streak"], 6)
        self.assertEqual(found["profiles"]["1"]["games"][0]["pts"], 28)

    def test_three_point_pct_counts_each_attempt_once(self):
        from backend.sports.wnba.league import FIELDS
        def player(tpm, tpa):
            values = dict.fromkeys(FIELDS, 0)
            values.update(min=30, tpm=tpm, tpa=tpa)
            return ["p", 1] + [values[field] for field in FIELDS]
        game = lambda own, opp: {"own": {"p": [player(*own)]}, "opp": {"p": [player(*opp)]}}
        found = self.kova._three_point_pct({"AAA": [game((4, 10), (3, 10))], "BBB": [game((3, 10), (4, 10))]})
        self.assertEqual(found["off"]["AAA"], [40.0, 1])
        self.assertEqual(found["def"]["AAA"], [30.0, 1])
        self.assertEqual(found["off"]["BBB"], [30.0, 2])

    def test_trend_jobs_continue_after_request_budget(self):
        import threading
        gate = threading.Event()
        module = load()
        def history(w, player_id):
            if player_id == "slow":
                gate.wait(2)
            return [{"gameId": player_id}]
        try:
            with mock.patch.object(module, "TREND_BUDGET", 0.01), mock.patch.object(module, "_trend_history", side_effect=history) as fetch:
                first = module._trend_histories(None, ["fast", "slow"])
                self.assertIn("fast", first)
                self.assertNotIn("slow", first)
                gate.set()
                with mock.patch.object(module, "TREND_BUDGET", 1):
                    second = module._trend_histories(None, ["fast", "slow"])
                self.assertEqual(set(second), {"fast", "slow"})
                self.assertEqual(fetch.call_count, 2)
        finally:
            gate.set()
            module._trend_pool.shutdown(wait=True)

    def test_trend_history_deduplicates_without_period_enrichment(self):
        w = mock.Mock()
        w._nba_seasons.return_value = [2026, 2027]
        w._game_logs.side_effect = [{"rows": [{"gameId":"1", "date":"2026-01-01"}]},
                                    {"rows": [{"gameId":"1", "date":"2026-01-01"}, {"gameId":"2", "date":"2026-12-01"}]}]
        self.assertEqual(len(self.kova._trend_history(w, "3992")), 2)
        w._history.assert_not_called()

    def test_partial_trends_expire_quickly_and_all_qualifiers_are_returned(self):
        module = load()
        self.assertEqual(module._cache_seconds("trends-v3", {"complete":False},900),15)
        self.assertEqual(module._cache_seconds("trends-v3", {"complete":True},900),900)
        board = {"rows": [row(str(i), "player_points",20.5) for i in range(70)]}
        histories = {str(i): [{"gameId": str(j), "date": f"2026-11-{j + 1:02d}", "season": 2027, "minutes": 30,
                               "box": {"min": 30, "pts": 25}, "seasonKind": "regular", "values": {"player_points": 25}}
                              for j in range(10)] for i in range(70)}
        with mock.patch.object(module,"_wnba") as factory, \
                mock.patch.object(module, "_stored_trend_inputs", return_value=(2027, {}, histories, {})), \
                mock.patch.object(module,"_trend_histories") as fallback:
            factory.return_value._nba_board.return_value=board
            result=module.build_trends()
        self.assertTrue(result["complete"])
        self.assertEqual(len(result["rows"]),70)
        self.assertEqual(len(result["profiles"]),70)
        fallback.assert_not_called()

    def test_depth_keeps_espn_slot_order_and_names(self):
        from backend.sports.wnba import depth
        payload = {"depthchart": [{"positions": {slot: {"position":{"abbreviation":slot.upper()}, "athletes":[{"id":"2","displayName":"Listed first","rank":1},{"id":"1","displayName":"Backup","rank":2}]} for slot in depth.SLOTS}}]}
        with mock.patch.object(depth,"_get",return_value=(payload,"ok")) as fetch:
            result=self.kova.build_depth("GSW")
        self.assertEqual(list(result["positions"]),["PG","SG","SF","PF","C"])
        self.assertEqual(result["positions"]["PG"],[{"id":"2","name":"Listed first"},{"id":"1","name":"Backup"}])
        self.assertEqual(result["source"],"ESPN")
        self.assertIn("teams/gs/depthcharts",fetch.call_args.args[0])

    def test_depth_rejects_unknown_teams_and_does_not_invent_missing_chart(self):
        from backend.sports.wnba import depth
        self.assertEqual(self.kova.answer("depth",{"team":["BAD"]})[0],400)
        with mock.patch.object(depth,"_get",return_value=({},"failed")):
            with self.assertRaises(ValueError): self.kova.build_depth("ORL")

    def test_saved_copy_is_served_at_once_and_rebuilt_in_the_background(self):
        import json
        import threading
        import time
        module = load()
        envelope = json.dumps({"at": time.time() - 99999, "value": {"old": True}})
        rebuilt = threading.Event()

        def build():
            rebuilt.set()
            return {"old": False}
        with mock.patch.object(module.store, "get", return_value=envelope), \
                mock.patch.object(module.store, "set", return_value=True):
            started = time.time()
            first = module.kept("thing", 60, build)
            self.assertLess(time.time() - started, 0.5)
            self.assertEqual(first["old"], True)
            self.assertIn("updatedAt", first)
            self.assertTrue(rebuilt.wait(5))
            module._refresh_pool.shutdown(wait=True)
            self.assertEqual(module.kept("thing", 60, build)["old"], False)

    def test_saved_copy_is_served_while_a_rebuild_holds_the_lock(self):
        # Server start: the background job is rebuilding (holding the lock)
        # and memory is empty; the visitor gets the saved copy at once.
        import json
        import time
        module = load()
        envelope = json.dumps({"at": time.time() - 30, "value": {"saved": True}})
        with mock.patch.object(module.store, "get", return_value=envelope):
            with module._gate("busy"):
                started = time.time()
                value = module.kept("busy", 600, lambda: {"saved": False})
                self.assertLess(time.time() - started, 0.5)
        self.assertTrue(value["saved"])

    def test_nothing_saved_builds_once_and_saves(self):
        module = load()
        with mock.patch.object(module.store, "get", return_value=None), \
                mock.patch.object(module.store, "set", return_value=True) as save:
            value = module.kept("fresh", 60, lambda: {"n": 1})
            again = module.kept("fresh", 60, lambda: {"n": 2})
        self.assertEqual((value["n"], again["n"]), (1, 1))
        self.assertTrue(value["updatedAt"])
        save.assert_called_once()

    def test_line_change_moves_hit_rates_and_started_lines_drop(self):
        base = {"values": {"1": {"player_points": [30, 28, 27, 26, 25, 24, 23, 22, 21, 20]}}, "checked": ["1"],
                "profiles": {"1": {"games": []}}}
        found = self.kova.merge_trends(base, [row("1", "player_points", 23.5)])
        self.assertEqual(found["rows"][0]["hits"], [1, 1, 1, 1, 1, 1, 0, 0, 0, 0])
        self.assertEqual(self.kova.merge_trends(base, [row("1", "player_points", 24.5)])["rows"], [])
        moved = self.kova.merge_trends(base, [row("1", "player_points", 22.5)])
        self.assertEqual(sum(moved["rows"][0]["hits"]), 7)
        self.assertEqual(moved["rows"][0]["line"], 22.5)
        # Only hit rates follow the line: nothing here scores the matchup.
        self.assertNotIn("score", moved["rows"][0])
        started = self.kova.merge_trends(base, [row("1", "player_points", 22.5, starts="2020-01-01T00:00:00+00:00")])
        self.assertEqual(started["rows"], [])
        self.assertTrue(found["complete"])
        newcomer = self.kova.merge_trends(base, [row("1", "player_points", 22.5), row("9", "player_points", 10.5)])
        self.assertFalse(newcomer["complete"])

    def test_trends_answer_follows_the_background_lines_without_rebuilding(self):
        import time
        module = load()
        base = {"values": {"1": {"player_points": [30, 28, 27, 26, 25, 24, 23, 22, 21, 20]}}, "checked": ["1"],
                "profiles": {"1": {"games": []}}, "complete": True}
        module._remember(module.TREND_BASE, time.time(), base)
        module._background["started"] = True
        build = mock.Mock(side_effect=AssertionError("no rebuild on a request"))
        with mock.patch.object(module, "build_trend_base", build):
            module._lines.update(rows=[row("1", "player_points", 23.5)], at=time.time())
            first = module.trends_answer()
            module._lines.update(rows=[row("1", "player_points", 21.5)], at=time.time() + 1)
            second = module.trends_answer()
            module._lines.update(rows=[], at=time.time() + 2)
            gone = module.trends_answer()
        self.assertEqual(sum(first["rows"][0]["hits"]), 6)
        self.assertEqual(sum(second["rows"][0]["hits"]), 8)
        self.assertEqual(gone["rows"], [])
        for answer in (first, second):
            self.assertTrue(answer["linesAt"] and answer["statsUpdatedAt"] and answer["updatedAt"])
        self.assertIs(module.trends_answer(), gone)  # composed once per read of the lines

    def test_no_lines_read_yet_serves_saved_trends_without_started_lines(self):
        import time
        module = load()
        module._remember(module.TREND_BASE, time.time(), {"values": {}, "checked": [], "profiles": {}})
        module._remember(module.TREND_LIVE, time.time(), {"rows": [
            {"id": "1", "startsAt": "2099-01-01T00:00:00+00:00"}, {"id": "2", "startsAt": "2020-01-01T00:00:00+00:00"}],
            "updatedAt": "x"})
        module._background["started"] = True
        found = module.trends_answer()
        self.assertEqual([item["id"] for item in found["rows"]], ["1"])
        module._lines.update(rows=[row("1", "player_points", 1.5)], at=time.time() - module.LINES_STALE - 5)
        self.assertEqual(module.current_lines(), (None, None))

    def test_big_copies_are_compressed_in_storage_and_read_back(self):
        module = load()
        kept = {}
        value = {"rows": ["x" * 100] * 2000}
        with mock.patch.object(module.store, "set", side_effect=lambda key, raw, ex=None: kept.update({key: raw})), \
                mock.patch.object(module.store, "get", side_effect=lambda key: kept.get(key)):
            module._save("big", 5.0, value)
            raw = kept["kova:v1:big"]
            self.assertTrue(raw.startswith("z:"))
            self.assertLess(len(raw), 10000)
            self.assertEqual(module._saved("big"), (5.0, value))

    def test_unknown_and_bad_requests(self):
        self.assertEqual(self.kova.answer("nope", {})[0], 404)
        self.assertEqual(self.kova.answer("player", {"id": ["abc"]})[0], 400)
        self.assertEqual(self.kova.answer("starters", {"team": ["A1"]})[0], 400)


if __name__ == "__main__":
    unittest.main()
