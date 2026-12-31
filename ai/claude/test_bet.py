"""bet.py の自己テスト。使い方: python3 ai/claude/test_bet.py"""
import csv
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from io import StringIO
from itertools import combinations
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bet  # noqa: E402
import score  # noqa: E402

MARKS = "◎○▲△△△☆注"
NOON = datetime(2027, 2, 21, 14, 52, tzinfo=score.JST)  # 発走前の時計


def race(odds, ranks):
    """odds は馬番1から順。ranks は印の順に並べた馬番。"""
    return bet.Race([{"no": str(i), "name": f"馬{i}", "odds": str(o),
                      "mark": MARKS[ranks.index(i)] if i in ranks else "",
                      "rank": str(ranks.index(i) + 1) if i in ranks else ""} for i, o in enumerate(odds, 1)])


def prices(r, **by_kind):
    """全部の組に同じオッズを付ける。"""
    n = sorted(r.odds)
    out = {}
    for kind, o in by_kind.items():
        size = {"複勝": 1, "ワイド": 2, "馬単": 2, "3連複": 3}[kind]
        for c in combinations(n, size):
            out[kind, bet.key(kind, c)] = o
            out[kind, bet.key(kind, c[::-1])] = o
    return out


SOLID_LONG = race([1.8, 5.0, 8.0, 9.0, 15.0, 20.0, 40.0, 60.0], [1, 2, 5, 3])   # 5 は3番目の印で5番人気
SOLID_SHORT = race([1.8, 5.0, 6.0, 9.0, 15.0, 20.0, 40.0], [1, 3, 2, 4])          # 3 は2番目の印で3番人気
OPEN = race([5.0, 5.5, 6.0, 6.5, 9.0, 12.0, 14.0, 20.0, 35.0, 22.0], [4, 1, 6, 7, 9])


class TestBet(unittest.TestCase):
    def check(self, r, odds):
        picks = bet.choose(r, odds)
        if picks:
            total = sum(p[2] for p in picks)
            self.assertEqual(total, bet.SINGLE_BUDGET if len(picks) == 1 else bet.BUDGET)
        for kind, c, stake, o in picks:
            self.assertGreaterEqual(stake * o, total * bet.MIN_RETURN)       # どの1組でもガミらない
            self.assertTrue(set(c) & set(r.value))                           # 狙い馬が必ず入る
            self.assertTrue(all(r.odds[h] <= bet.MAX_ODDS and h in r.rank for h in c))
        return picks

    def test_kinds(self):
        self.assertEqual([r.kind for r in (SOLID_LONG, SOLID_SHORT, OPEN)],
                         ["堅い・相手に人気薄", "堅い・相手も人気", "混戦"])

    def test_solid_with_longshot(self):
        picks = self.check(SOLID_LONG, prices(SOLID_LONG, ワイド=8.0, **{"3連複": 40.0}))
        self.assertEqual({p[0] for p in picks}, {"ワイド", "3連複"})
        self.assertTrue(all({1, 5} <= set(p[1]) for p in picks))

    def test_single_ticket_is_capped(self):
        for o in (2.1, 6.0):  # 2.1倍は、下限どおりに積むと3,000円を超える
            self.assertEqual([p[2] for p in self.check(SOLID_LONG, {("ワイド", "1-5"): o})], [3000])

    def test_cheap_wide_is_dropped(self):
        picks = self.check(SOLID_LONG, prices(SOLID_LONG, ワイド=1.9, **{"3連複": 40.0}))
        self.assertEqual({p[0] for p in picks}, {"3連複"})

    def test_solid_favorites_prefers_exacta_when_strong(self):
        both = prices(SOLID_SHORT, 馬単=9.0, **{"3連複": 9.0})
        self.assertEqual({p[0] for p in self.check(SOLID_SHORT, both)}, {"馬単"})
        self.assertEqual({p[0] for p in self.check(SOLID_SHORT, prices(SOLID_SHORT, **{"3連複": 9.0}))}, {"3連複"})

    def test_open_race_uses_place_when_no_wide(self):
        self.assertEqual({p[0] for p in self.check(OPEN, prices(OPEN, ワイド=12.0, 複勝=4.5))}, {"ワイド"})
        self.assertEqual({p[0] for p in self.check(OPEN, prices(OPEN, 複勝=4.5))}, {"複勝"})
        self.assertFalse(any(9 in p[1] for p in self.check(OPEN, prices(OPEN, ワイド=12.0))))  # 35倍の馬は入れない

    def test_skip(self):
        self.assertEqual(self.check(OPEN, {("ワイド", "1-2"): 1.1}), [])
        self.assertEqual(self.check(OPEN, prices(OPEN, ワイド=1.9, 複勝=1.5)), [])
        plain = race([1.8, 5.0, 6.0, 9.0, 15.0, 20.0], [1, 2, 3, 4])  # 印の順が人気どおりなら、狙い馬がいない
        self.assertEqual(self.check(plain, prices(plain, 馬単=50.0, **{"3連複": 50.0})), [])

    def test_win_only_when_no_combination_odds(self):
        picks = self.check(OPEN, {})
        self.assertEqual({p[0] for p in picks}, {"単勝"})
        self.assertLessEqual(len(picks), bet.WIN_LIMIT)

    def test_rank_must_be_complete(self):
        rows = [{"no": str(i), "name": "", "odds": "5", "mark": m, "rank": k}
                for i, (m, k) in enumerate([("◎", "1"), ("○", "3"), ("", ""), ("", ""), ("", "")], 1)]
        with self.assertRaises(SystemExit):
            bet.Race(rows)

    def write(self, path, header, rows):
        with open(path, "w", encoding="utf-8", newline="") as f:
            csv.writer(f).writerows([header.split(","), *rows])

    def run_files(self, r, odds, pay, stem="2027-02-21_test", finish=None, again=None):
        """plan → buy → settle → summary を、ファイルを通して実行する。"""
        out = StringIO()
        with tempfile.TemporaryDirectory() as d, redirect_stdout(out), \
                patch.object(score, "now", lambda: NOON):
            (Path(d) / "data").mkdir()
            path = Path(d) / "data" / f"{stem}.csv"
            places = finish or {int(p[1]): i for i, p in enumerate(self.PLACES, 1)}
            self.write(path, "no,name,mark,rank,odds,finish",
                       [[h, r.name[h], r.mark.get(h, ""), r.rank.get(h, ""), r.odds[h], places.get(h, "?")]
                        for h in r.odds])
            self.write(bet.side(path, "odds"), "kind,combo,odds,as_of,source", odds)
            self.write(bet.side(path, "pay"), "kind,combo,yen", pay)
            bet.plan(path)
            bet.buy(path, "15:40")
            if again:
                again(path)
            bet.settle(path)
            log = bet.side(path, "log")
            rows = bet.read(log, bet.LOG_COLUMNS)
            rows[0].update(pace_pred="速い", pace_real="速い")
            self.write(log, ",".join(bet.LOG_COLUMNS), [list(rows[0].values())])
            bet.settle(path)  # やり直しても行は増えず、AI が書いた列も残る
            rows = bet.read(log, bet.LOG_COLUMNS)
            bet.summary(Path(d) / "data")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["pace_real"], "速い")
        return rows[0], out.getvalue()

    PLACES = [["複勝", "1", 110], ["複勝", "5", 300], ["複勝", "7", 900]]

    def test_files_round_trip(self):
        row, out = self.run_files(SOLID_LONG, [["ワイド", "1-5", 6.0, "2027-02-21 14:50", "x"]],
                                  [["ワイド", "1-5", 550], *self.PLACES])
        self.assertEqual((row["stake"], row["back"], row["gami"], row["value_in3"]), ("3000", "16500", "0", "1"))
        self.assertIn("- 組み合わせ：ワイド 1 − 5\n- 金額：3,000円（各3,000円×1点）", out)
        self.assertIn("ペースの読み：当たり 1／1", out)

    def test_gami_is_counted(self):
        row, _ = self.run_files(SOLID_LONG, [["ワイド", "1-5", 6.0, "2027-02-21 14:50", "x"]],
                                [["ワイド", "1-5", 100], *self.PLACES])
        self.assertEqual(row["gami"], "1")

    def test_old_odds_are_not_used(self):
        for as_of in ("2027-02-20 20:00", "2027-02-21 05:29", "2027-02-21 14:29", "2027-02-21 15:41"):
            row, out = self.run_files(SOLID_LONG, [["ワイド", "1-5", 6.0, as_of, "x"]], self.PLACES)
            self.assertIn("使わない：ワイド 1-5", out)
            self.assertIn("組み合わせ：単勝 5", out)
            self.assertEqual(row["hits"], "0")

    def test_second_buy_stops_and_changes_nothing(self):
        def again(path):
            before = bet.side(path, "bets").read_text()
            self.write(bet.side(path, "odds"), "kind,combo,odds,as_of,source",
                       [["ワイド", "1-5", 9.0, "2027-02-21 14:55", "x"]])
            with self.assertRaises(SystemExit) as e:
                bet.buy(path, "15:40")
            self.assertIn("判定は済んでいます", str(e.exception))
            self.assertEqual(bet.side(path, "bets").read_text(), before)
        self.run_files(SOLID_LONG, [["ワイド", "1-5", 6.0, "2027-02-21 14:50", "x"]], self.PLACES, again=again)

    def test_no_buy_after_the_start(self):
        with tempfile.TemporaryDirectory() as d, patch.object(score, "now", lambda: NOON.replace(hour=15, minute=40)):
            for folder, stops in (("data", True), ("practice", False)):
                path = Path(d) / folder / "2027-02-21_test.csv"
                if stops:
                    with self.assertRaises(SystemExit):
                        score.check_open(path, score.race_start(path, "15:40"))
                else:
                    score.check_open(path, score.race_start(path, "15:40"))

    def test_late_race_is_logged_without_bets(self):
        row, out = self.run_files(SOLID_LONG, [["ワイド", "1-5", 6.0, "2027-02-21 14:50", "x"]], self.PLACES,
                                  again=lambda path: bet.side(path, "bets").unlink())
        self.assertEqual((row["kind"], row["stake"], row["points"]), ("間に合わず", "0", "0"))
        self.assertIn("| 間に合わず | 1 | 1 |", out)

    def test_scratched_after_buy_is_refunded(self):
        row, out = self.run_files(SOLID_LONG, [["ワイド", "1-5", 6.0, "2027-02-21 14:50", "x"],
                                               ["ワイド", "1-2", 6.0, "2027-02-21 14:50", "x"],
                                               ["3連複", "1-2-5", 30.0, "2027-02-21 14:50", "x"]],
                                  [["ワイド", "1-5", 550], *self.PLACES], finish={1: 1, 5: 2, 7: 3, 2: "取消"})
        self.assertIn("返還：3連複 1-2-5", out)
        self.assertEqual(row["points"], "1")

    def test_seven_runners_pay_two_places(self):
        r = race([1.8, 5.0, 8.0, 9.0, 15.0, 20.0, 40.0], [1, 2, 5, 3])
        row, _ = self.run_files(r, [["ワイド", "1-5", 6.0, "2027-02-21 14:50", "x"]], self.PLACES[:2],
                                finish={1: 1, 2: 2, 5: 3})
        self.assertEqual(row["value_in3"], "1")

    def test_value_needs_a_clear_gap(self):
        r = {"value_in3": "1", "value_expected": "0.8", "value_spread": "0.6"}
        self.assertEqual(bet.judge_value([r] * 12), "まだ分からない")
        self.assertEqual(bet.judge_value([{**r, "value_in3": "2"}] * 11), "まだ分からない")
        self.assertEqual(bet.judge_value([{**r, "value_in3": "2"}] * 12), "はっきり多い")
        self.assertEqual(bet.judge_value([{**r, "value_in3": "0"}] * 12), "はっきり少ない")

    def test_skip_is_logged(self):
        row, out = self.run_files(SOLID_LONG, [["ワイド", "1-5", 1.5, "2027-02-21 14:50", "x"]], self.PLACES)
        self.assertEqual((row["points"], row["stake"]), ("0", "0"))
        self.assertIn("見送り。", out)
        self.assertIn("合計：0円", out)
        self.assertIn("見送ったレースの狙い馬の3着以内：2027-02-21_test 1頭", out)

    def test_race_without_win_odds_is_logged(self):
        with tempfile.TemporaryDirectory() as d, redirect_stdout(StringIO()):
            (Path(d) / "data").mkdir()
            path = Path(d) / "data" / "2027-02-21_test.csv"
            self.write(path, "no,name,mark,rank,odds,finish", [[1, "馬1", "◎", 1, "", ""], [2, "馬2", "", "", "", ""]])
            bet.settle(path)
            bet.summary(Path(d) / "data")
            self.assertEqual(bet.read(bet.side(path, "log"), bet.LOG_COLUMNS)[0]["kind"], "オッズ未確認")

    def test_missing_folder_stops(self):
        with tempfile.TemporaryDirectory() as d, self.assertRaises(SystemExit) as e:
            bet.summary(Path(d) / "nai")
        self.assertIn("不合格", str(e.exception))

    def test_folder_without_records_stops(self):
        """1つ上のディレクトリを渡した間違いを、「0レース」と読まない。"""
        with tempfile.TemporaryDirectory() as d, redirect_stdout(StringIO()), self.assertRaises(SystemExit) as e:
            (Path(d) / "data").mkdir()
            (Path(d) / "data" / "2027-02-21_test_log.csv").touch()
            bet.summary(Path(d))
        self.assertIn("不合格", str(e.exception))

    def test_folder_is_shown(self):
        with tempfile.TemporaryDirectory() as d, redirect_stdout(StringIO()) as out:
            folder = Path(d) / "data"
            folder.mkdir()
            path = folder / "2027-02-21_test.csv"
            self.write(path, "no,name,mark,rank,odds,finish", [[1, "馬1", "◎", 1, "", ""], [2, "馬2", "", "", "", ""]])
            bet.settle(path)
            bet.summary(folder)
        self.assertIn(f"読んだ場所：{folder}", out.getvalue())

    def test_command_needs_a_folder(self):
        with self.assertRaises(SystemExit) as e:
            bet.main(["summary"])
        self.assertIn("データのディレクトリ", str(e.exception))

    def test_practice_does_not_touch_the_record(self):
        with tempfile.TemporaryDirectory() as d, redirect_stdout(StringIO()) as out:
            for folder in ("data", "practice"):
                (Path(d) / folder).mkdir()
            path = Path(d) / "practice" / "2027-01-31_test.csv"
            self.write(path, "no,name,mark,rank,odds,finish", [[1, "馬1", "◎", 1, "", ""], [2, "馬2", "", "", "", ""]])
            bet.settle(path)
            with self.assertRaises(SystemExit):
                bet.summary(Path(d) / "data")
            self.assertEqual(list((Path(d) / "data").iterdir()), [])
            bet.summary(Path(d) / "practice")
            self.assertIn("オッズ未確認", out.getvalue())


if __name__ == "__main__":
    unittest.main()
