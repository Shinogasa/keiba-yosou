"""score.py の自己テスト。使い方: python3 ai/claude/test_score.py"""
import math
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from io import StringIO
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import score  # noqa: E402


BEFORE = datetime(2027, 2, 21, 14, 52, tzinfo=score.JST)
MARKS = {1: "◎", 2: "○", 3: "▲", 4: "△", 5: "△", 6: "☆"}


def rows(points, odds, marks=None, finish=None):
    base = dict.fromkeys(score.COLUMNS, "")
    return [{**base, "no": str(i + 1), "name": f"馬{i + 1}", "ability": str(p), "form": "0", "fit": "0",
             "condition": "0", "pace": "0", "train": "0", "ground": "0", "odds": str(o), "mark": (marks or MARKS).get(i + 1, ""),
             "finish": str((finish or {}).get(i + 1, ""))} for i, (p, o) in enumerate(zip(points, odds))]


class TestScore(unittest.TestCase):
    def run_day(self, data):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "2027-02-21_test.csv"
            score.save(path, data)
            out = StringIO()
            with redirect_stdout(out), patch.object(score, "now", lambda: BEFORE):
                score.friday(path)
                score.day(path, "14:41", "15:40")
            return score.load(path), out.getvalue()

    def test_probabilities_sum_to_one(self):
        got, _ = self.run_day(rows([5, 3, 2, 1, 0, 0], [2.0, 4.0, 8.0, 10.0, 20.0, 40.0]))
        for key in ("p_own", "p_market", "p_final"):
            self.assertAlmostEqual(sum(float(r[key]) for r in got), 1, places=2)
        self.assertAlmostEqual(sum(float(r["p_place"]) for r in got), 3, places=2)

    def test_scratched_horse_is_excluded(self):
        got, out = self.run_day(rows([5, 3, 2, 1, 0, 0], [2.0, "", 8.0, 10.0, 20.0, 40.0]))
        self.assertEqual(got[1]["p_final"], "")
        self.assertIn("2 馬2", out)
        self.assertAlmostEqual(sum(float(r["p_final"] or 0) for r in got), 1, places=2)

    def test_skip_and_buy(self):
        self.assertIn("見送り", self.run_day(rows([5, 3, 2, 1, 0, 0], [1.4, 5.0, 8.0, 10.0, 15.0, 20.0]))[1])
        _, out = self.run_day(rows([0, 0, 0, 0, 5, 5], [1.5, 6.0, 9.0, 12.0, 25.0, 100.0]))
        self.assertIn("腕試し：単勝 5 馬5", out)  # 6 は期待値が高くても、人気が無さすぎるので買わない
        _, out = self.run_day(rows([0, 0, 0, 0, 5, 5], [1.5, 6.0, 9.0, 12.0, 25.0, 100.0], {1: "◎"}))
        self.assertIn("見送り", out)  # 印の無い馬は買わない

    def test_axis_mark_is_required(self):
        with self.assertRaises(SystemExit):
            self.run_day(rows([5, 3, 2, 1, 0, 0], [2.0, 4.0, 8.0, 10.0, 20.0, 40.0], {2: "○"}))

    def test_race_score(self):
        got, _ = self.run_day(rows([5, 3, 2, 1, 0, 0], [2.0, 4.0, 8.0, 10.0, 20.0, 40.0],
                                   {1: "◎", 2: "○", 3: "▲"}, {1: 1, 4: 2, 3: 3, 2: 4, 5: 5, 6: 6}))
        s = score.score_race(got)
        self.assertEqual([hit for _, hit in s["place"]], [True, False, True])
        self.assertLess(s["混ぜた後"], 1.0)
        for r in got:
            r["finish"] = ""
        self.assertIsNone(score.score_race(got))

    def test_reading_changes_order_but_not_p_own(self):
        data = rows([3, 3, 2, 1, 0, 0], [2.0, 4.0, 8.0, 10.0, 20.0, 40.0])
        plain = score.own_probabilities(data)
        data[1].update(pace="1", train="1", ground="1")  # 3つそろっても +1 まで
        self.assertEqual(score.readings(data)[1], 1)
        self.assertEqual(score.own_probabilities(data), plain)
        self.assertGreater(score.own_probabilities(data, reading=True)[1], plain[1])
        out = StringIO()
        with tempfile.TemporaryDirectory() as d, redirect_stdout(out):
            score.save(Path(d) / "r.csv", data)
            score.friday(Path(d) / "r.csv")
        self.assertIn("2 馬2", out.getvalue().splitlines()[1])

    def test_review_is_due_until_written(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(score.review_due(11, d))
            self.assertEqual(score.review_due(12, d), "review-after-012.md")
            self.assertEqual(score.review_due(13, d), "review-after-012.md")
            (Path(d) / "review-after-012.md").write_text("")
            self.assertIsNone(score.review_due(23, d))
            self.assertEqual(score.review_due(24, d), "review-after-024.md")

    def test_stale_win_odds_stop(self):
        data = rows([5, 3, 2, 1, 0, 0], [2.0, 4.0, 8.0, 10.0, 20.0, 40.0])
        for as_of, start in (("05:29", "15:40"), ("14:29", "15:40"), ("15:41", "15:40")):
            with tempfile.TemporaryDirectory() as d, redirect_stdout(StringIO()), \
                    patch.object(score, "now", lambda: BEFORE), self.assertRaises(SystemExit):
                path = Path(d) / "2027-02-21_test.csv"
                score.save(path, data)
                score.friday(path)
                score.day(path, as_of, start)

    def test_start_can_be_moved_to_another_day(self):
        path = "claude/data/2027-02-21_test.csv"
        self.assertEqual(score.race_start(path, "15:40").day, 21)
        moved = score.race_start(path, "2027-02-23 15:40")
        self.assertIsNone(score.odds_problem("2027-02-23 14:41", moved))
        self.assertIsNotNone(score.odds_problem("2027-02-21 14:41", moved))
        with self.assertRaises(SystemExit):
            score.race_start(path, "15時40分")

    def test_top3_order(self):
        run = [{"no": n, "finish": f} for n, f in (("1", "2"), ("2", "1"), ("3", "3"), ("4", "4"), ("5", "中止"))]
        self.assertEqual(score.top3_orders(run), [("2", "1", "3")])
        p = {"1": 0.2, "2": 0.4, "3": 0.2, "4": 0.1, "5": 0.1}
        self.assertAlmostEqual(score.order_loss(p, [("2", "1", "3")]), -math.log(0.4 * (0.2 / 0.6) * (0.2 / 0.4)))
        run[3]["finish"] = "3"  # 3着同着は、2通りの平均
        self.assertEqual(score.top3_orders(run), [("2", "1", "3"), ("2", "1", "4")])
        run[0]["finish"] = "?"  # 2着が分からなければ、並びでは測らない
        self.assertEqual(score.top3_orders(run), [])

    def test_position_rate(self):
        def r(pairs):
            return score.position_rate([{"pos": a, "corner": b} for a, b in pairs])
        self.assertEqual(r([("逃げ", "1"), ("先行", "3"), ("差し", "8"), ("差し", "9")]), 1)
        self.assertEqual(r([("逃げ", "9"), ("差し", "1")]), 0)
        self.assertIsNone(r([("差し", "1"), ("差し", "2"), ("", "3")]))

    def test_judge_has_three_answers(self):
        self.assertEqual(score.judge([1.0] * 5 + [0.9] * 6), "まだ分からない")  # 12レース未満
        self.assertEqual(score.judge([0.3, -0.3] * 6), "まだ分からない")
        self.assertEqual(score.judge([0.3, 0.2] * 6), "はっきり良い")
        self.assertEqual(score.judge([-0.3, -0.2] * 6), "はっきり悪い")

    def test_finish_words(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.csv"
            data = rows([5, 3], [2.0, 4.0])
            for word, ok in (("?", True), ("取消", True), ("未確認", False)):
                data[0]["finish"] = word
                score.save(path, data)
                if ok:
                    self.assertEqual(score.load(path)[0]["finish"], word)
                else:
                    with self.assertRaises(SystemExit):
                        score.load(path)

    def test_report_keeps_practice_apart(self):
        got, _ = self.run_day(rows([5, 3, 2, 1, 0, 0], [2.0, 4.0, 8.0, 10.0, 20.0, 40.0],
                                   finish={1: 1, 2: 2, 3: 3, 4: 4, 5: "?"}))
        for i, r in enumerate(got):
            r.update(odds_final=r["odds"], pos="先行" if i < 2 else "差し", corner=str(i + 1))
        with tempfile.TemporaryDirectory() as d, patch.object(score, "HERE", Path(d)), redirect_stdout(StringIO()) as out:
            for folder in ("data", "practice"):
                (Path(d) / folder).mkdir()
            score.save(Path(d) / "practice" / "2027-01-31_test.csv", got)
            score.save(Path(d) / "data" / "2027-02-21_test.csv", rows([1, 0], ["", ""]))
            score.report(Path(d) / "data")
            self.assertIn("採点できるレースがありません", out.getvalue())
            score.report(Path(d) / "practice")
        text = out.getvalue()
        self.assertIn("着順が空の馬：2027-01-31_test の 6", text)
        self.assertIn("前後の当たり率。当て推量は50%）：平均 100%", text)
        self.assertIn("混ぜた後は、確定オッズより：まだ分からない", text)
        self.assertIn("本番のレース数と見直しには数えない", text)

    def test_missing_folder_stops(self):
        with tempfile.TemporaryDirectory() as d, self.assertRaises(SystemExit) as e:
            score.report(Path(d) / "nai")
        self.assertIn("不合格", str(e.exception))

    def test_folder_without_records_stops(self):
        """1つ上のディレクトリを渡した間違いを、「0レース」と読まない。"""
        with tempfile.TemporaryDirectory() as d, redirect_stdout(StringIO()), self.assertRaises(SystemExit) as e:
            (Path(d) / "data").mkdir()
            (Path(d) / "data" / "2027-02-21_test.csv").touch()
            score.report(Path(d))
        self.assertIn("不合格", str(e.exception))

    def test_folder_is_shown(self):
        with tempfile.TemporaryDirectory() as d, redirect_stdout(StringIO()) as out:
            folder = Path(d) / "data"
            folder.mkdir()
            score.save(folder / "2027-02-21_test.csv", rows([1, 0], ["", ""]))
            score.report(folder)
        self.assertIn(f"読んだ場所：{folder}", out.getvalue())

    def test_command_needs_a_folder(self):
        with self.assertRaises(SystemExit) as e:
            score.main(["report"])
        self.assertIn("データのディレクトリ", str(e.exception))

    def test_out_of_range_points_stop(self):
        with self.assertRaises(SystemExit):
            self.run_day(rows([9, 3, 2, 1, 0, 0], [2.0, 4.0, 8.0, 10.0, 20.0, 40.0]))


if __name__ == "__main__":
    unittest.main()
