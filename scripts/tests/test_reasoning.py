"""新しい表示（layout: reasoning）と、その検査の自己テスト。

表示は、一時ディレクトリに写したリポジトリを Hugo でビルドして確かめる。
Hugo が無いと、手元では飛ばし、CI では不合格にする（確かめていないことを合格に畳まない）。

使い方: python3 -m unittest discover -s scripts/tests
"""
import json
import os
import re
import shutil
import subprocess
import sys
import unittest

from test_checks import FIXTURES, CheckTestCase, git

ARTICLE = "content/races/2027-02-21_test-race.md"
PAGE = "public/races/2027-02-21_test-race/index.html"
BEFORE = "2027-02-21T15:00:00+09:00"
AFTER = "2027-02-21T17:00:00+09:00"


class ReasoningTestCase(CheckTestCase):
    def install(self, kind="pre", rel=ARTICLE):
        self.sb.write(rel, (FIXTURES / f"article_reasoning_{kind}.md").read_text(encoding="utf-8"))

    def build(self):
        if shutil.which("hugo") is None:
            if os.environ.get("GITHUB_ACTIONS") == "true":
                self.fail("Hugo がありません")
            self.skipTest("Hugo が無いので、表示は確かめられない")
        r = subprocess.run(["hugo", "--quiet", "--destination", "public"], cwd=self.sb.root,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return (self.sb.root / PAGE).read_text(encoding="utf-8")

    def data(self):
        """ビルドしたページに埋め込まれた、読み取りの結果。"""
        return json.loads(re.search(r'id="race-data">(.*?)</script>', self.build(), re.S).group(1))

    def cards(self, html, panel="muse"):
        """指定した節のカード。段は (見出し, [(馬番, 名前, 着順, 塗るか), ...]) の並び。"""
        body = re.search(rf'<section class="tab" id="{panel}".*?(?=<section class="tab"|<script|<footer)', html, re.S).group(0)
        found = []
        for part in body.split('<div class="ticket')[1:]:
            way = re.search(r'<span class="way">(.*?)</span>', part)
            legs = [(label, [(no, name, place, bool(on)) for on, no, name, place in re.findall(
                        r'<span class="pick( on)?"><span class="no">(\d+)</span>([^<]*)(?:<small>(\d)着</small>)?</span>', dd)])
                    for label, dd in re.findall(r"<dt>(.*?)</dt><dd>(.*?)</dd>", part, re.S)]
            found.append({"hit": part.startswith(" hit"), "way": way and way.group(1), "legs": legs, "html": part})
        return found


@unittest.skipIf(shutil.which("hugo") is None and os.environ.get("GITHUB_ACTIONS") != "true", "Hugo が無い")
class TestReasoningPage(ReasoningTestCase):
    def set_ticket(self, combo, amount="100円（各100円×1点）"):
        """Muse の買い目を1組だけにする。"""
        text = (self.sb.root / ARTICLE).read_text(encoding="utf-8")
        head, rest = text.split("### 買い目\n", 1)
        tail = rest[rest.index("### レース後の振り返り"):]
        self.sb.write(ARTICLE, f"{head}### 買い目\n\n- 組み合わせ：{combo}\n- 金額：{amount}\n\n合計：100円\n\n{tail}")

    def test_samples_have_no_warning(self):
        for kind in ("pre", "post"):
            with self.subTest(kind=kind):
                self.install(kind)
                self.assertEqual(self.data()["warnings"], [])

    # 買い目の書き方と点数（article-template.md の表と同じ）
    def test_ticket_points(self):
        self.install()
        for combo, points in (
            ("単勝 11", 1), ("複勝 8イッペイ", 1), ("ワイド 11 − 2・17・8", 3), ("馬連 2・4 − 4・8", 3),
            ("馬単 11 → 2・4", 2), ("3連複 11 − 2・4・8・10・12・13・17", 21), ("3連複 11 − 2 − 4・8・10", 3),
            ("3連複 2・4・8・11", 4), ("3連単 2 → 11・17・4", 6), ("3連単 11 → 2・4 → 2・4・8・17", 6),
            ("3連単 1・3・5", 6), ("枠連 1 − 3・5", 2), ("ワイド 11 - 2", 1),
        ):
            with self.subTest(combo=combo):
                self.set_ticket(combo, f"{points * 100:,}円（各100円×{points}点）")
                ticket = self.data()["ais"][0]["tickets"][0]
                self.assertTrue(ticket["ok"])
                self.assertEqual(len(ticket["combos"]), points)

    # check_amounts.py は半角コロンも通すので、表示も同じように読む
    def test_half_width_colon(self):
        self.install()
        expected = self.build()
        text = (self.sb.root / ARTICLE).read_text(encoding="utf-8")
        for label in ("組み合わせ", "金額", "合計"):
            text = text.replace(f"{label}：", f"{label}: ")
        self.sb.write(ARTICLE, text)
        self.assertEqual(self.build().replace("合計: ", "合計："), expected)

    # 取り消しがあると、頭数より大きい馬番が、印の無い買い目だけに残ることがある
    def test_last_number_includes_tickets(self):
        self.install()
        self.assertEqual(self.data()["last"], 16)
        self.set_ticket("単勝 18")
        self.assertEqual(self.data()["last"], 18)

    # 2026-12-20 の記事にあった誤り。2着と3着に同じ馬は置けないので、8点ではなく6点
    def test_wrong_points_warns(self):
        self.install()
        self.set_ticket("3連単 11 → 2・4 → 2・4・8・17", "800円（各100円×8点）")
        data = self.data()
        self.assertFalse(data["ais"][0]["tickets"][0]["ok"])
        self.assertIn("書いた点数 8、組み合わせ 6", data["warnings"][0])

    # 読めない書き方でもビルドは止まらず、書いたとおりの文が出る
    def test_unreadable_ticket_is_shown_as_written(self):
        self.install()
        for combo, amount in (("3連複 ②軸1頭流し − ⑪⑰④", "300円（各100円×3点）"), ("変な券 1", "100円"),
                              ("ワイド 1 − 2", "100円"), ("ワイド 1 − 2 − 3", "100円（各100円×1点）"),
                              ("ワイド 1 − 2・3", "500円（各100円×2点）")):
            with self.subTest(combo=combo):
                self.set_ticket(combo, amount)
                html = self.build()
                self.assertIn(combo, html)
                data = self.data()
                self.assertFalse(data["ais"][0]["tickets"][0]["ok"])
                self.assertEqual(len(data["warnings"]), 1)

    # 買い方の名前と段（設計書の判断表と同じ）
    def test_card_way_and_legs(self):
        self.install()
        for combo, points, way, legs in (
            ("単勝 11", 1, "1点", [("馬", "11", True)]),
            ("複勝 8・2", 2, None, [("馬", "8 2", True)]),
            ("ワイド 11 − 2", 1, "1点", [("軸", "11", True), ("相手", "2", False)]),
            ("ワイド 11 − 2・17・8", 3, "1頭軸流し", [("軸", "11", True), ("相手", "2 17 8", False)]),
            ("枠連 1 − 3・5", 2, "1頭軸流し", [("軸", "1", True), ("相手", "3 5", False)]),
            ("馬連 2・4 − 4・8", 3, "フォーメーション", [("1頭目", "2 4", False), ("2頭目", "4 8", False)]),
            ("3連複 11 − 2・4・8", 3, "1頭軸流し", [("軸", "11", True), ("相手", "2 4 8", False)]),
            ("3連複 11 − 2 − 4・8・10", 3, "2頭軸流し", [("軸", "11 2", True), ("相手", "4 8 10", False)]),
            ("3連複 2・4・8・11", 4, "ボックス", [("馬", "2 4 8 11", False)]),
            ("3連複 2・4 − 8・10", 2, "フォーメーション", [("1頭目", "2 4", False), ("2・3頭目", "8 10", False)]),
            ("3連複 2・4 − 8 − 10・11", 4, "フォーメーション",
             [("1頭目", "2 4", False), ("2頭目", "8", False), ("3頭目", "10 11", False)]),
            ("馬単 11 → 2・4", 2, "1着固定", [("1着", "11", True), ("2着", "2 4", False)]),
            ("馬単 2・4 → 11", 2, "フォーメーション", [("1着", "2 4", True), ("2着", "11", False)]),
            ("3連単 2 → 11・17・4", 6, "1着固定", [("1着", "2", True), ("2・3着", "11 17 4", False)]),
            ("3連単 11 → 2・4 → 2・4・8・17", 6, "フォーメーション",
             [("1着", "11", True), ("2着", "2 4", False), ("3着", "2 4 8 17", False)]),
            ("3連単 1・3・5", 6, "ボックス", [("馬", "1 3 5", False)]),
        ):
            with self.subTest(combo=combo):
                self.set_ticket(combo, f"{points * 100:,}円（各100円×{points}点）")
                card, = self.cards(self.build())
                self.assertEqual(card["way"], way)
                self.assertEqual([(label, " ".join(p[0] for p in picks)) for label, picks in card["legs"]],
                                 [(label, nos) for label, nos, _ in legs])
                self.assertEqual([[p[3] for p in picks] for _, picks in card["legs"]],
                                 [[key] * len(nos.split()) for _, nos, key in legs])

    # 馬名は印の表、買い目の順に引く。どちらにも無ければ馬番だけ。枠連の番号は枠番なので名前を付けない
    def test_card_names(self):
        self.install()
        for combo, names in (("ワイド 11ちがう名前 − 6", ["テストアルファ", "テストゼータ"]),
                             ("ワイド 11 − 16テストイータ", ["テストアルファ", "テストイータ"]),
                             # 括弧の注記は馬名ではない
                             ("ワイド 11 − 16（注）", ["テストアルファ", ""]), ("ワイド 11 − 16(注)", ["テストアルファ", ""]),
                             ("ワイド 11 − 16テストイータ（注）", ["テストアルファ", "テストイータ"]),
                             ("ワイド 11 − 16", ["テストアルファ", ""]), ("枠連 2 − 4", ["", ""])):
            with self.subTest(combo=combo):
                self.set_ticket(combo)
                card, = self.cards(self.build())
                self.assertEqual([p[1] for _, picks in card["legs"] for p in picks], names)

    def test_card_amount(self):
        self.install()
        self.set_ticket("ワイド 11 − 2・8", "1,400円（各700円×2点）")
        card, = self.cards(self.build())
        self.assertIn('<span class="yen">1点 <b>700円</b> × 2点 ＝ 1,400円</span>', card["html"])

    # 取り消し線がある買い目と、読めない買い目は、段に分けず元の文を出す
    def test_card_keeps_original_text(self):
        self.install()
        cards = self.cards(self.build())
        self.assertEqual([bool(c["legs"]) for c in cards], [False, True, False, True, True])
        self.assertIn("<del>ワイド 11 − 2・4</del> ワイド 11 − 4・8", cards[0]["html"])
        self.assertIn("<del>1,000円（各500円×2点）</del>", cards[2]["html"])
        self.set_ticket("3連複 ②軸1頭流し − ⑪⑰④", "300円（各100円×3点）")
        card, = self.cards(self.build())
        self.assertEqual(card["legs"], [])
        self.assertIn("3連複 ②軸1頭流し − ⑪⑰④", card["html"])
        self.assertIn("300円（各100円×3点）", card["html"])

    def test_changed_mark_and_ticket_show_before_and_after(self):
        self.install()
        html = self.build()
        self.assertIn('<td class="mark"><del>△</del>→▲</td>', html)
        self.assertIn("<del>ワイド 11 − 2・4</del> ワイド 11 − 4・8", html)

    def test_cancelled_ticket_is_not_judged(self):
        self.install()
        self.sb.edit(ARTICLE, "- 組み合わせ：複勝 8\n- 金額：800円（各800円×1点）",
                     "- 組み合わせ：~~複勝 8~~\n- 金額：~~800円（各800円×1点）~~")
        self.assertIn("<del>複勝 8</del>", self.build())
        data = self.data()
        self.assertEqual(len(data["ais"][0]["tickets"]), 4)
        self.assertEqual(data["warnings"], [])

    def skip_bet(self):
        """Muse の買い目を見送りにする。候補を取り消し線で残し、合計を0円にする。"""
        text = (self.sb.root / ARTICLE).read_text(encoding="utf-8")
        head, rest = text.split("### 買い目\n", 1)
        tail = rest[rest.index("### レース後の振り返り"):]
        self.sb.write(ARTICLE, f"{head}### 買い目\n\n見送り。\n\n- 組み合わせ：~~単勝 4~~\n"
                               f"- 金額：~~100円（各100円×1点）~~\n\n合計：0円\n\n{tail}")

    # 買い目を見送った回
    def test_skipped_bet_shows_zero_yen(self):
        self.install()
        self.skip_bet()
        self.assertIn("<td>0円</td>", self.build())
        self.assertEqual(self.data()["warnings"], [])
        r = subprocess.run([sys.executable, "scripts/check_amounts.py"], cwd=self.sb.root,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # 金額の行が無いだけでは通さない
        self.sb.edit(ARTICLE, "見送り。\n", "")
        r = subprocess.run([sys.executable, "scripts/check_amounts.py"], cwd=self.sb.root,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)

    def finish(self, top, rest="4着 2 テストデルタ、5着 14 テストイプシロン、6着 6 テストゼータ"):
        """結果の欄に着順を書く。"""
        self.sb.edit(ARTICLE, "（発走前）\n", f"- 着順：{top}\n- 4着以下：{rest}\n")

    def verdicts(self):
        """Muse の買い目の当たり外れ。"""
        html = self.build()
        panel = html[html.index('id="muse-review"'):html.index('id="claude-review"')]
        return re.findall(r'<span class="verdict">(.*?)</span>', panel)

    def assertOrder(self, html, *parts):
        at = [html.index(part) for part in parts]
        self.assertEqual(at, sorted(at), parts)

    # 結果は、予想を読み終えた後に出す
    def test_result_comes_after_reasoning(self):
        self.install("post")
        html = self.build()
        self.assertOrder(html, 'id="overview"', 'id="diff"', 'id="reasoning"', 'id="claude"', 'id="result"',
                         'id="review"', 'id="muse-review"', "買い目の合計4,900円に対して払戻は0円",
                         'id="claude-review"', "見落とし：6 ロンドンガーズ", 'id="diff-after"', "順序が逆だった", "<h2>出典</h2>")
        self.assertEqual(html.count("買い目の合計4,900円に対して払戻は0円"), 1)
        before = html[html.index('id="diff"'):html.index('id="reasoning"')]
        self.assertNotIn("着順", before)
        self.assertNotIn("ディープリメンバー", before)
        self.assertNotIn('id="finish"', html)

    def test_before_the_race(self):
        self.install()
        html = self.build()
        for part in ('id="result"', 'id="review"', 'id="diff-after"', "レース後に書き足します"):
            self.assertNotIn(part, html)
        self.assertOrder(html, 'id="reasoning"', 'id="finish"', "<h2>出典</h2>")

    # 結果だけ先に書いた記事でも、買い目がどうなったかは出す
    def test_review_not_written_yet(self):
        self.install()
        self.finish("1着 11 テストアルファ、2着 4 テストベータ、3着 8 テストガンマ")
        self.assertEqual(self.verdicts(), ["当たり"] * 5)
        html = self.build()
        self.assertIn("当たった組：4 − 11、8 − 11", html)
        self.assertIn("当たった組：11 → 4 → 8", html)
        self.assertIn("買い目は未掲載", html[html.index('id="claude-review"'):])

    def after_bets(self, panel="muse"):
        """「買い目がどうなったか」の見出しから、その節の終わりまで。"""
        html = self.build()
        panel = re.search(rf'<section class="tab" id="{panel}-review".*?</section>', html, re.S).group(0)
        return panel.split("<h4>買い目がどうなったか</h4>", 1)[1]

    # 見送った回は、判定する買い目が無い。見出しの下を空にせず、見送りと書く
    def test_review_of_skipped_bet(self):
        self.install()
        self.skip_bet()
        # 発走前は、振り返りを出さない
        self.assertNotIn('id="review"', self.build())
        self.finish("1着 4 テストベータ、2着 11 テストアルファ、3着 8 テストガンマ")
        shown = self.after_bets()
        self.assertIn("<p>見送り（買い目なし）</p>", shown)
        # 候補が1着でも、当たりとは出さない
        self.assertNotIn('class="ticket', shown)
        self.assertNotIn("未掲載", shown)
        # 買い目がまだ届いていない AI は、今までどおり
        self.assertIn("<p>買い目は未掲載</p>", self.after_bets("claude"))
        self.assertNotIn("見送り", self.after_bets("claude"))

    # 着順の試し計算（static/js/reasoning.js）は、この skipped を見て、見送りと未掲載を書き分ける
    def test_skipped_flag_for_finish_simulator(self):
        self.install()
        self.assertEqual(["skipped" in a for a in self.data()["ais"]], [False, False])
        self.skip_bet()
        muse, claude = self.data()["ais"]
        self.assertEqual((muse["tickets"], muse.get("skipped")), ([], True))
        # 買い目がまだ届いていない AI は、見送りにしない
        self.assertEqual((claude["tickets"], claude.get("skipped")), ([], None))

    # 一部だけ取り消した回は、残した買い目だけを出し、見送りとは書かない
    def test_review_of_partly_cancelled_bets(self):
        self.install()
        self.sb.edit(ARTICLE, "- 組み合わせ：複勝 8\n- 金額：800円（各800円×1点）",
                     "- 組み合わせ：~~複勝 8~~\n- 金額：~~800円（各800円×1点）~~")
        self.finish("1着 11 テストアルファ、2着 4 テストベータ、3着 8 テストガンマ")
        self.assertEqual(self.verdicts(), ["当たり"] * 4)
        self.assertNotIn("見送り", self.after_bets())
        self.assertNotIn("skipped", self.data()["ais"][0])

    def test_verdict_by_kind(self):
        cases = (
            # 1着から順に 11、4、8
            ("1着 11 A、2着 4 B、3着 8 C", (
                ("単勝 11", "当たり"), ("単勝 4", "外れ"), ("複勝 8", "当たり"), ("複勝 2", "外れ"),
                ("馬連 4 − 11", "当たり"), ("馬連 8 − 11", "外れ"), ("ワイド 4 − 8", "当たり"), ("ワイド 2 − 11", "外れ"),
                ("馬単 11 → 4", "当たり"), ("馬単 4 → 11", "外れ"), ("3連複 4 − 8 − 11", "当たり"), ("3連複 2 − 4 − 11", "外れ"),
                ("3連単 11 → 4 → 8", "当たり"), ("3連単 11 → 8 → 4", "外れ"), ("枠連 1 − 3", "判定できない"),
                # 着順に無い馬は、取り消し（返還）かもしれないので外れと決めない
                ("ワイド 11 − 16", "判定できない"))),
            # 3着が同着。3着どうしのワイドは当たらない
            ("1着 11 A、2着 4 B、3着 8 C、3着 2 D", (
                ("複勝 2", "当たり"), ("ワイド 2 − 8", "外れ"), ("ワイド 2 − 11", "当たり"),
                ("3連複 2 − 4 − 11", "当たり"), ("3連単 11 → 4 → 2", "当たり"), ("3連複 2 − 8 − 11", "外れ"))),
            # 1着が同着
            ("1着 11 A、1着 4 B、3着 8 C", (
                ("単勝 4", "当たり"), ("馬連 4 − 11", "当たり"), ("馬単 4 → 11", "当たり"), ("馬単 11 → 4", "当たり"),
                ("馬単 11 → 8", "外れ"), ("3連単 4 → 11 → 8", "当たり"))),
            # 3着までそろっていない
            ("1着 11 A、2着 4 B", (("単勝 11", "判定できない"),)),
        )
        for top, tickets in cases:
            for combo, expected in tickets:
                with self.subTest(top=top, combo=combo):
                    self.install()
                    self.set_ticket(combo)
                    rest = "5着 14 E" if " 2 D" in top else "4着 2 D、5着 14 E"
                    self.finish(top, rest)
                    self.assertEqual(self.verdicts(), [expected])

    def placed(self, combo, top, rest="4着 2 D、5着 14 E", field=16, points=1):
        """振り返りのカード1枚を、(当たったか, [(馬番, 着順の札, 塗るか), ...]) で返す。"""
        self.install()
        self.set_ticket(combo, f"{points * 100}円（各100円×{points}点）")
        self.sb.edit(ARTICLE, "- 頭数：16頭", f"- 頭数：{field}頭")
        self.finish(top, rest)
        card, = self.cards(self.build(), "muse-review")
        return card["hit"], [(no, place, on) for _, picks in card["legs"] for no, _, place, on in picks]

    def test_review_card_marks_placed_horses(self):
        plain, tie = "1着 11 A、2着 4 B、3着 8 C", "1着 11 A、2着 4 B、3着 8 C、3着 2 D"
        for combo, points, top, field, expected in (
            ("ワイド 11 − 4・14", 2, plain, 16, (True, [("11", "1", True), ("4", "2", True), ("14", "", False)])),
            # 外れた買い目でも、来た馬は塗る
            ("ワイド 11 − 14", 1, plain, 16, (False, [("11", "1", True), ("14", "", False)])),
            # 馬連の対象は2着まで。3着の馬は札だけ
            ("馬連 11 − 8", 1, plain, 16, (False, [("11", "1", True), ("8", "3", False)])),
            # 3連単は、段と同じ着順に来た馬だけを塗る
            ("3連単 11 → 4・8 → 4・8", 2, plain, 16,
             (True, [("11", "1", True), ("4", "2", True), ("8", "3", False), ("4", "2", False), ("8", "3", True)])),
            ("3連単 11 → 4・8", 2, plain, 16, (True, [("11", "1", True), ("4", "2", True), ("8", "3", True)])),
            # 3着が同着
            ("3連単 11 → 4 → 2・8", 2, tie, 16,
             (True, [("11", "1", True), ("4", "2", True), ("2", "3", True), ("8", "3", True)])),
            # 7頭以下の複勝は2着まで
            ("複勝 8", 1, plain, 7, (False, [("8", "3", False)])),
            # 着順に無い馬がいると判定できないので、塗らない
            ("ワイド 11 − 16", 1, plain, 16, (False, [("11", "1", False), ("16", "", False)])),
            ("3連単 11 → 4 → 16", 1, plain, 16, (False, [("11", "1", False), ("4", "2", False), ("16", "", False)])),
            # 枠連の番号は枠番なので、札も付けない
            ("枠連 4 − 8", 1, plain, 16, (False, [("4", "", False), ("8", "", False)])),
        ):
            with self.subTest(combo=combo, field=field):
                rest = "5着 14 E" if top == tie else "4着 2 D、5着 14 E"
                self.assertEqual(self.placed(combo, top, rest, field, points), expected)

    # 取り消し線がある買い目は元の文で出し、買い目ごと取り消したものは出さない
    def test_review_card_of_changed_tickets(self):
        self.install()
        self.finish("1着 11 テストアルファ、2着 4 テストベータ、3着 8 テストガンマ")
        cards = self.cards(self.build(), "muse-review")
        self.assertEqual([c["hit"] for c in cards], [True] * 5)
        self.assertIn("<del>ワイド 11 − 2・4</del> ワイド 11 − 4・8", cards[0]["html"])
        self.assertIn("当たった組：4 − 11、8 − 11", cards[0]["html"])
        self.assertNotIn("円", "".join(c["html"] for c in cards[:4]))
        self.sb.edit(ARTICLE, "- 組み合わせ：複勝 8\n- 金額：800円（各800円×1点）",
                     "- 組み合わせ：~~複勝 8~~\n- 金額：~~800円（各800円×1点）~~")
        html = self.build()
        self.assertEqual(len(self.cards(html, "muse")), 5)
        self.assertEqual(len(self.cards(html, "muse-review")), 4)

    def test_place_bet_in_small_field(self):
        self.install()
        self.set_ticket("複勝 8")
        self.sb.edit(ARTICLE, "- 頭数：16頭", "- 頭数：7頭")
        self.finish("1着 11 A、2着 4 B、3着 8 C")
        self.assertEqual(self.verdicts(), ["外れ"])

    def test_unreadable_ticket_has_no_verdict(self):
        self.install()
        self.set_ticket("変な券 1")
        self.finish("1着 11 A、2着 4 B、3着 8 C")
        self.assertEqual(self.verdicts(), ["判定できない"])

    def test_unknown_heading_is_kept(self):
        self.install()
        self.sb.edit(ARTICLE, "### 当日の変更\n", "### 思いつき\n\n知らない見出しの文。\n\n### 当日の変更\n")
        self.assertIn("知らない見出しの文。", self.build())

    def test_ai_without_marks_is_not_published(self):
        self.install()
        text = (self.sb.root / ARTICLE).read_text(encoding="utf-8")
        start, end = text.index("## Claude の予想"), text.index("## 結果")
        self.sb.write(ARTICLE, text[:start] + "## Claude の予想\n\n### 印\n\n（まだ）\n\n### 買い目\n\n買い目：未着\n\n" + text[end:])
        self.assertIn("<p>未掲載</p>", self.build())

    # 節が足りない記事は、今までの表示に戻す
    def test_falls_back_without_result_section(self):
        self.install()
        self.sb.edit(ARTICLE, "## 結果", "## けっか")
        html = self.build()
        self.assertNotIn("race-data", html)
        self.assertIn("重馬場で2戦2勝", html)

    def test_article_without_layout_is_unchanged(self):
        self.install()
        self.sb.edit(ARTICLE, "layout: reasoning\n", "")
        html = self.build()
        self.assertNotIn("race-data", html)
        self.assertNotIn("reasoning.js", html)


@unittest.skipIf(shutil.which("hugo") is None and os.environ.get("GITHUB_ACTIONS") != "true", "Hugo が無い")
class TestRender(ReasoningTestCase):
    """check_render.py は、警告を出しても終了コードは0。"""

    def warnings(self):
        self.build()
        code, out = self.sb.run("check_render.py", ci=True)
        self.assertEqual(code, 0, out)
        return [ln for ln in out.splitlines() if ln.startswith("::warning")]

    def test_clean_article(self):
        self.install()
        self.assertEqual(self.warnings(), [])

    def test_broken_article_warns(self):
        for old, new, expected in (
            ("### 買い方の想定\n", "### 想定\n", "「### 買い方の想定」が無い"),
            ("- ペース：ミドル", "- 流れ：ミドル", "「- ペース：」の行が無い"),
            ("#### ◎ 11 テストアルファ", "#### ◎テストアルファ", "「#### ◎ 11 テストアルファ」の見出しが無い"),
            ("| ☆ | 14 |", "| 星 | 14 |", "読めない行が1行"),
            ("- 頭数：16頭", "- 16頭", "「- 頭数：N頭」の行が無い"),
            ("race_start: 2027-02-21T15:40:00+09:00\n", "", "race_start が無い"),
            ("## 結果", "## けっか", "新しい表示になっていない"),
        ):
            with self.subTest(expected=expected):
                self.install()
                self.sb.edit(ARTICLE, old, new)
                found = self.warnings()
                self.assertEqual(len(found), 1, found)
                self.assertIn(expected, found[0])
                self.assertIn(f"file={ARTICLE}", found[0])

    def test_not_built(self):
        self.install()
        code, out = self.sb.run("check_render.py", ci=True)
        self.assertEqual(code, 0, out)
        self.assertIn("::warning", out)


class TestAmountsWithStrikethrough(ReasoningTestCase):
    def test_changed_amounts_pass(self):
        self.install()
        self.assertPasses("check_amounts.py")

    def test_new_amount_is_checked(self):
        self.install()
        self.sb.edit(ARTICLE, "~~5,200円~~ 5,000円", "~~5,200円~~ 5,100円")
        self.assertFails("check_amounts.py")

    def test_cancelled_ticket_is_not_counted(self):
        self.install()
        self.sb.edit(ARTICLE, "- 組み合わせ：複勝 8\n- 金額：800円（各800円×1点）",
                     "- 組み合わせ：~~複勝 8~~\n- 金額：~~800円（各800円×1点）~~")
        self.sb.edit(ARTICLE, "~~5,200円~~ 5,000円", "~~5,200円~~ 4,200円")
        self.assertPasses("check_amounts.py")


class TestFrozen(ReasoningTestCase):
    CORRECTION = "- 2027-02-21 17:00 誤記の訂正：Muse の馬単の金額を「800円」から「700円」に直した\n"

    def setUp(self):
        super().setUp()
        self.install()
        self.commit(BEFORE)
        self.base = self.sb.head()

    def commit(self, when):
        git(self.sb.root, "add", "-A")
        env = {**os.environ, "GIT_COMMITTER_DATE": when}
        subprocess.run(["git", "-C", str(self.sb.root), "-c", "user.name=test", "-c", "user.email=test@example.invalid",
                        "commit", "-qm", "change"], env=env, check=True)

    def change(self, old, new, when=AFTER):
        self.sb.edit(ARTICLE, old, new)
        self.commit(when)

    def passes(self):
        self.assertPasses("check_frozen.py", self.base, ci=True)

    def fails(self):
        self.assertFails("check_frozen.py", self.base, ci=True)

    def test_mark_change_after_start(self):
        self.change("| ○ | 4 |", "| ▲ | 4 |")
        self.fails()

    def test_mark_change_before_start(self):
        self.change("| ○ | 4 |", "| ▲ | 4 |", when=BEFORE)
        self.passes()

    def test_bet_changes_after_start(self):
        for old, new in (("3連複 11 − 2・4・8・14", "3連複 11 − 2・4・8・13"), ("3連複 11 − 2・4・8・14", "3連複 11・2 − 4・8・14"),
                         ("馬単 11 → 4・8", "馬連 11 → 4・8"), ("800円（各800円×1点）", "900円（各900円×1点）")):
            with self.subTest(new=new):
                self.change(old, new)
                self.fails()
                git(self.sb.root, "reset", "-q", "--hard", self.base)

    # 取り消し線で残しても、発走後の変更は通さない
    def test_strikethrough_after_start(self):
        self.change("| ○ | 4 |", "| ~~○~~ ▲ | 4 |")
        self.fails()

    def test_name_and_text_fix_passes(self):
        self.change("| ○ | 4 | テストベータ |", "| ○ | 4 | テストベータア |")
        self.change("- 組み合わせ：複勝 8", "- 組み合わせ：複勝 8テストガンマ")
        self.change("2番は内枠から前へ行ける。", "2番は、内枠から前へ行ける。")
        self.passes()

    def test_result_and_review_pass(self):
        self.change("（発走前）\n", "- 着順：1着 4 テストベータ、2着 11 テストアルファ、3着 8 テストガンマ\n")
        self.change("（レース後に書き足します）", "外れた。")
        self.passes()

    def test_restored_passes(self):
        self.change("| ○ | 4 |", "| ▲ | 4 |")
        self.change("| ▲ | 4 |", "| ○ | 4 |")
        self.passes()

    def test_late_bets_need_the_note(self):
        bets = "- 組み合わせ：単勝 4\n- 金額：500円（各500円×1点）\n\n合計：500円"
        self.change("買い目：未着", bets)
        self.fails()
        self.change(bets, f"買い目は発走後に受領\n\n{bets}")
        self.passes()

    def test_correction_needs_ai_and_before_after(self):
        last = "合わせて印と買い目を変えた\n"
        self.change("~~1,000円（各500円×2点）~~ 800円（各400円×2点）", "700円（各350円×2点）")
        self.fails()
        for entry in (self.CORRECTION.replace("Muse", "Claude"), self.CORRECTION.replace("「800円」から「700円」に", "")):
            with self.subTest(entry=entry):
                self.change(last, last + entry)
                self.fails()
                self.change(entry, "")
        self.change(last, last + self.CORRECTION)
        self.passes()

    # 発走時刻を後ろへ書き換えても、消しても、抜けられない
    def test_moving_race_start_does_not_help(self):
        for new in ("race_start: 2027-02-21T23:00:00+09:00\n", ""):
            with self.subTest(new=new):
                self.sb.edit(ARTICLE, "race_start: 2027-02-21T15:40:00+09:00\n", new)
                self.change("| ○ | 4 |", "| ▲ | 4 |")
                self.fails()
                git(self.sb.root, "reset", "-q", "--hard", self.base)

    def test_rename_does_not_help(self):
        git(self.sb.root, "mv", ARTICLE, "content/races/2027-02-21_renamed.md")
        self.sb.edit("content/races/2027-02-21_renamed.md", "| ○ | 4 |", "| ▲ | 4 |")
        self.commit(AFTER)
        self.fails()

    # race_start の無い記事（2026年までの記事）は対象にしない
    def test_article_without_race_start_is_skipped(self):
        self.change("race_start: 2027-02-21T15:40:00+09:00\n", "", when=BEFORE)
        self.base = self.sb.head()
        self.change("| ○ | 4 |", "| ▲ | 4 |")
        self.passes()

    def test_missing_base_fails_in_ci(self):
        self.assertFails("check_frozen.py", "0" * 40, ci=True)
        self.assertFails("check_frozen.py", "", ci=True)
        self.assertPasses("check_frozen.py")


if __name__ == "__main__":
    unittest.main()
