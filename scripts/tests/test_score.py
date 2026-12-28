"""採点（score.py）の自己テスト。使い方: python3 -m unittest discover -s scripts/tests"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import score  # noqa: E402

TOP = "- 着順：1着 13 馬A（2番人気、クビ差）、2着 4 馬B（1番人気）、3着 9 馬C（7番人気）\n"
PAY_TABLE = TOP + "| 単勝 | 13 | 1,260円 |\n| 複勝 | 13 / 4 / 9 | 390円 / 180円 / 210円 |\n"
PAY_LINE = TOP + "- 払戻：単勝13 1,260円、複勝13 390円／4 180円／9 210円、枠連1-8 750円、ワイド4-13 380円\n"


class TestScore(unittest.TestCase):
    def test_payouts_in_both_formats(self):
        for body in (PAY_TABLE, PAY_LINE):
            self.assertEqual(score.payouts(body, "単勝"), {13: 1260})
            self.assertEqual(score.payouts(body, "複勝"), {13: 390, 4: 180, 9: 210})

    def test_finishers(self):
        self.assertEqual(score.finishers(TOP), {13: (1, 2), 4: (2, 1), 9: (3, 7)})

    def test_unreadable_result_is_error(self):
        for body in ("- 着順：未確認\n", "- 着順：1着 13 馬A、2着 4 馬B、3着 9 馬C\n"):
            with self.assertRaises(score.ScoreError):
                score.finishers(body)
        with self.assertRaises(score.ScoreError):
            score.payouts(TOP, "単勝")

    def test_marks_use_the_final_one(self):
        text = ("## Muse の予想\n\n### 印\n\n| 印 | 馬番 | 馬名 |\n|---|---|---|\n"
                "| ◎ | 4 | 馬B |\n| ~~△~~ ▲ | 8 | 馬D |\n| ~~▲~~ △ | 9 | 馬C |\n\n### 決め手\n\n| ○ | 1 | 別の表 |\n")
        self.assertEqual(score.marks(text, "Muse"), [("◎", 4), ("▲", 8), ("△", 9)])
        self.assertEqual(score.marks(text, "Claude"), [])

    def test_top3_fills_a_missing_circle(self):
        self.assertEqual(score.top3([("◎", 7), ("▲", 13), ("▲", 11), ("△", 15)]), [7, 13, 11])
        self.assertEqual(score.top3([("▲", 3), ("◎", 1), ("○", 2)]), [1, 2, 3])

    def test_summary(self):
        race = {"date": "2027-02-21", "name": "R", "fin": score.finishers(TOP), "win": {13: 1260},
                "place": {13: 390, 4: 180, 9: 210}, "picks": {"Muse": [13, 4, 1], "Claude": [2, 9, 4], "1番人気": [4]}}
        ledger = {"Muse": {"2027-02-21": (5000, 0)}, "Claude": {"2027-02-21": (0, 0)}}
        muse, claude, base = score.summarize([race], ledger)
        self.assertEqual((muse["win"], muse["win_yen"], muse["place_yen"], muse["top3"]), (1, 1260, 390, 2))
        self.assertEqual((claude["win"], claude["place"], claude["top3"]), (0, 0, 2))
        self.assertEqual((base["win"], base["place"], base["place_yen"]), (0, 1, 180))
        self.assertIn("—", score.table([claude]))  # 購入0円でも0で割らない


if __name__ == "__main__":
    unittest.main()
