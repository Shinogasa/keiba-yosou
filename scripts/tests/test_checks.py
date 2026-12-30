"""検査スクリプトの自己テスト。

検査は「落ちるべき入力で落ちる」ことが価値なので、わざと壊した入力で終了コードを確かめる。
リポジトリをまるごと一時ディレクトリへ写し、写した先で壊して検査を走らせる。

使い方: python3 -m unittest discover -s scripts/tests
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FIXTURES = REPO / "scripts" / "tests" / "fixtures"
# 自己テストで置く記事。日付 2026-11-15 は ledger.md の Muse の行（5,300円）と同じ日
ARTICLE = "content/races/2026-11-15_test-race.md"
CLAUDE_EMPTY = ("|---|---|---|---:|---:|---:|---:|---|\n\n### 通算\n\n- 対象レース数：0（うち事前公開：0）\n"
                "- 購入額合計：0円\n- 払戻額合計：0円\n- 収支：0円")


def git(root, *args):
    return subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args],
        capture_output=True, text=True, check=True,
    ).stdout.strip()


class Sandbox:
    """リポジトリの作業ツリーを写し、独立した git リポジトリにする。"""

    def __init__(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "repo"
        shutil.copytree(REPO, self.root, ignore=shutil.ignore_patterns(".git", "public", "tasks"))
        # 本物の ledger.md は運用で行が増える。テストは固定の fixture を使う
        shutil.copy(REPO / "scripts" / "tests" / "fixtures" / "ledger.md", self.root / "ledger.md")
        # 本物の記事も運用で増える。テストは install_article で fixture の記事を置く
        for article in (self.root / "content" / "races").glob("*.md"):
            if not article.name.startswith("_"):
                article.unlink()
        git(self.root, "init", "-q")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "base")

    def close(self):
        self._tmp.cleanup()

    def head(self):
        return git(self.root, "rev-parse", "HEAD")

    def edit(self, rel, old, new):
        p = self.root / rel
        text = p.read_text(encoding="utf-8")
        assert old in text, f"{rel} に {old!r} が無い"
        p.write_text(text.replace(old, new, 1), encoding="utf-8")

    def write(self, rel, text):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def commit(self, msg="change"):
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", msg)

    def run(self, script, *args, ci=False):
        env = {k: v for k, v in os.environ.items() if k != "GITHUB_ACTIONS"}
        if ci:
            env["GITHUB_ACTIONS"] = "true"
        r = subprocess.run(
            [sys.executable, "-I", str(self.root / "scripts" / script), *args],
            cwd=self.root, capture_output=True, text=True, env=env,
        )
        return r.returncode, r.stdout + r.stderr


class CheckTestCase(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()

    def tearDown(self):
        self.sb.close()

    def assertFails(self, script, *args, ci=False):
        code, out = self.sb.run(script, *args, ci=ci)
        self.assertEqual(code, 1, out)

    def assertPasses(self, script, *args, ci=False):
        code, out = self.sb.run(script, *args, ci=ci)
        self.assertEqual(code, 0, out)

    def add_claude_row(self, invest=5200, cumulative=None):
        """収支表の Claude の表に 2026-11-15 の行を足し、通算もそろえる。"""
        cum = -invest if cumulative is None else cumulative
        row = (f"| 2026-11-15 | テストレース | なし | {invest:,} | 0 | {-invest:,} | {cum:,} | x |")
        self.sb.edit("ledger.md", CLAUDE_EMPTY,
                     f"|---|---|---|---:|---:|---:|---:|---|\n{row}\n\n### 通算\n\n"
                     f"- 対象レース数：1（うち事前公開：0）\n- 購入額合計：{invest:,}円\n"
                     f"- 払戻額合計：0円\n- 収支：{-invest:,}円")

    def install_article(self, kind, name="2026-11-15_test-race.md"):
        """fixture の記事を content/races/ に置く。post のときは収支表に Claude の行も足す
        （Muse の 2026-11-15 の行 5,300円 は ledger.md に元からある）。"""
        rel = f"content/races/{name}"
        self.sb.write(rel, (FIXTURES / f"article_{kind}_race.md").read_text(encoding="utf-8"))
        if kind == "post":
            self.add_claude_row()
        return rel


class TestBaseline(CheckTestCase):
    def test_all_pass_on_clean_tree(self):
        for script in ("check_amounts.py", "check_disclaimer.py", "check_private_files.py", "check_hash_order.py"):
            with self.subTest(script=script):
                self.assertPasses(script)


class TestAmounts(CheckTestCase):
    def test_total_mismatch(self):
        self.install_article("post")
        self.sb.edit(ARTICLE, "合計：5,300円", "合計：5,400円")
        self.assertFails("check_amounts.py")

    def test_over_limit(self):
        self.install_article("post")
        self.sb.edit(ARTICLE, "- 金額：1,100円", "- 金額：5,801円")
        self.sb.edit(ARTICLE, "合計：5,300円", "合計：10,001円")
        self.assertFails("check_amounts.py")

    def test_ledger_profit_mismatch(self):
        self.sb.edit("ledger.md", "| 5,300 | 0 | -5,300 | -5,300 |", "| 5,300 | 0 | -5,200 | -5,300 |")
        self.assertFails("check_amounts.py")


class TestLedgerPerAi(CheckTestCase):
    """収支表は AI ごとの表に分け、累計と通算も表ごとに計算する。"""

    # Muse の累計 -10,600 と混ざらない
    def test_cumulative_is_per_ai(self):
        self.add_claude_row()
        self.assertPasses("check_amounts.py")

    def test_claude_cumulative_mismatch(self):
        self.add_claude_row(cumulative=-15800)
        self.assertFails("check_amounts.py")

    def test_empty_ai_table_passes(self):
        self.assertPasses("check_amounts.py")

    def test_ai_section_missing(self):
        text = (self.sb.root / "ledger.md").read_text(encoding="utf-8")
        self.sb.write("ledger.md", text[:text.index("## Claude")])
        self.assertFails("check_amounts.py")

    def test_per_ai_total_mismatch(self):
        self.sb.edit("ledger.md", "- 購入額合計：10,600円", "- 購入額合計：10,700円")
        self.assertFails("check_amounts.py")


class TestDisclaimer(CheckTestCase):
    def test_footer_without_age_notice(self):
        self.sb.edit("layouts/_default/baseof.html", "20歳未満は馬券を購入できません。", "")
        self.assertFails("check_disclaimer.py")

    def test_about_without_independence_note(self):
        self.sb.edit("content/about.md", "技術的な証明ではない", "証明ではない")
        self.assertFails("check_disclaimer.py")


class TestPrivateFiles(CheckTestCase):
    def test_prompts_dir(self):
        self.sb.write("prompts/x.md", "x")
        self.assertFails("check_private_files.py")

    def test_article_mentions_private_repo(self):
        self.install_article("post")
        self.sb.edit(ARTICLE, "## 更新履歴", "keiba-yosou-private\n\n## 更新履歴")
        self.assertFails("check_private_files.py")

    def test_article_mentions_private_files(self):
        self.install_article("post")
        self.sb.commit("記事を置く")
        for word in ("standing-for-muse", "materials/weights", "purchases.md"):
            with self.subTest(word=word):
                self.sb.edit(ARTICLE, "## 更新履歴", f"{word}\n\n## 更新履歴")
                self.assertFails("check_private_files.py")
                git(self.sb.root, "checkout", "--", ARTICLE)
                self.assertPasses("check_private_files.py")

    # static/ はそのまま配信される（U4）
    def test_static_contains_sheet_url(self):
        self.sb.write("static/note.txt", "https://docs.google.com/spreadsheets/d/xxx")
        self.assertFails("check_private_files.py")

    # リポジトリ全体が公開になる（U5）
    def test_config_mentions_private_repo(self):
        self.sb.edit("hugo.toml", "title = ", "# keiba-yosou-private\ntitle = ")
        self.assertFails("check_private_files.py")

    def test_nested_non_markdown_file(self):
        self.sb.write("data/notes.yaml", "memo: MEMORY.md を見る")
        self.assertFails("check_private_files.py")

    # 読み飛ばすのは直下のビルド出力 public/ だけ。content/public/ は配信される
    def test_nested_public_dir_is_checked(self):
        self.sb.write("content/public/x.md", "keiba-yosou-private")
        self.assertFails("check_private_files.py")

    # 検査の規則そのものは対象外のまま
    def test_rules_in_scripts_and_workflows_are_ignored(self):
        self.sb.write(".github/workflows/x.yml", "# keiba-yosou-private")
        self.assertPasses("check_private_files.py")


class TestHashOrder(CheckTestCase):
    def test_prediction_file_present(self):
        self.sb.write("predictions/x.md", "x")
        self.assertFails("check_hash_order.py")


class TestChangelog(CheckTestCase):
    def setUp(self):
        super().setUp()
        self.install_article("post")
        self.sb.commit("記事を置く")
    def change_article_without_entry(self):
        self.sb.edit(ARTICLE, "◎ | 7 | テスト馬エー", "◎ | 7 | テスト馬エース")
        self.sb.commit()

    def test_change_without_entry(self):
        base = self.sb.head()
        self.change_article_without_entry()
        self.assertFails("check_changelog.py", base)

    def test_change_with_entry(self):
        base = self.sb.head()
        self.sb.edit(ARTICLE, "◎ | 7 | テスト馬エー", "◎ | 7 | テスト馬エース")
        self.sb.edit(ARTICLE, "結果と振り返りを足した\n",
                     "結果と振り返りを足した\n- 2026-11-25 10:00 馬名を直した。\n")
        self.sb.commit()
        self.assertPasses("check_changelog.py", base)

    def test_section_removed(self):
        base = self.sb.head()
        text = (self.sb.root / ARTICLE).read_text(encoding="utf-8")
        self.sb.write(ARTICLE, text[:text.index("## 更新履歴")])
        self.sb.commit()
        self.assertFails("check_changelog.py", base)

    # 存在しない SHA（main を force push した後の before）を合格に畳まない（U1）
    def test_unknown_base_fails_in_ci(self):
        self.change_article_without_entry()
        self.assertFails("check_changelog.py", "1234567890abcdef1234567890abcdef12345678", ci=True)

    # 基準が無いことを合格に畳まない（U2）
    def test_zero_base_fails_in_ci(self):
        self.change_article_without_entry()
        self.assertFails("check_changelog.py", "0" * 40, ci=True)

    def test_empty_base_fails_in_ci(self):
        self.change_article_without_entry()
        self.assertFails("check_changelog.py", "", ci=True)

    # 手元では git の情報が無くても警告で通す（今までの使い方を保つ）
    def test_empty_base_warns_locally(self):
        self.assertPasses("check_changelog.py")

    # 日本語のファイル名でも検査を飛ばさない（git は既定で非 ASCII のパスを引用符で囲む）
    def test_non_ascii_filename_without_entry(self):
        jp = "content/races/2026-12-27_有馬記念.md"
        shutil.copy(self.sb.root / ARTICLE, self.sb.root / jp)
        self.sb.commit("日本語名の記事を足す")
        base = self.sb.head()
        self.sb.edit(jp, "◎ | 7 | テスト馬エー", "◎ | 7 | テスト馬エース")
        self.sb.commit()
        self.assertFails("check_changelog.py", base)

    # 改名して中身を変えても、更新履歴を求める（U3）
    def test_rename_with_change_without_entry(self):
        base = self.sb.head()
        new = "content/races/2026-11-15_test-race-2.md"
        git(self.sb.root, "mv", ARTICLE, new)
        self.sb.edit(new, "◎ | 7 | テスト馬エー", "◎ | 7 | テスト馬エース")
        self.sb.commit()
        self.assertFails("check_changelog.py", base)


class TestArticle(CheckTestCase):
    """記事の買い目は AI の節（## <AI> の予想）ごとに確かめる。読めない形は素通りさせない。"""

    def cut_section(self, rel, heading):
        """`heading` の行から次の `## ` 見出しの手前までを消す。"""
        text = (self.sb.root / rel).read_text(encoding="utf-8")
        start = text.index(heading + "\n")
        nxt = text.find("\n## ", start + len(heading))
        self.sb.write(rel, text[:start] + (text[nxt + 1:] if nxt != -1 else ""))

    def test_pre_race_passes(self):
        self.install_article("pre")
        self.assertPasses("check_amounts.py")

    def test_post_race_passes(self):
        self.install_article("post")
        self.assertPasses("check_amounts.py")

    def test_claude_total_mismatch(self):
        rel = self.install_article("post")
        self.sb.edit(rel, "合計：5,200円", "合計：5,300円")
        self.assertFails("check_amounts.py")

    def test_claude_over_limit(self):
        rel = self.install_article("post")
        self.sb.edit(rel, "- 金額：600円", "- 金額：5,401円")
        self.sb.edit(rel, "合計：5,200円", "合計：10,001円")
        self.assertFails("check_amounts.py")

    # 金曜〜日曜の途中：Claude が未着でも、Muse の買い目は確かめる
    def test_one_ai_pending_other_checked(self):
        rel = self.install_article("pre")
        self.sb.edit(rel, "合計：5,300円", "合計：5,400円")
        self.assertFails("check_amounts.py")

    def test_ai_section_missing(self):
        rel = self.install_article("post")
        self.cut_section(rel, "## Claude の予想")
        self.assertFails("check_amounts.py")

    def test_bets_heading_missing(self):
        rel = self.install_article("post")
        text = (self.sb.root / rel).read_text(encoding="utf-8")
        i = text.index("## Claude の予想")
        self.sb.write(rel, text[:i] + text[i:].replace("### 買い目\n", "", 1))
        self.assertFails("check_amounts.py")

    def test_stray_bets_heading(self):
        rel = self.install_article("post")
        self.sb.edit(rel, "## 結果", "## 買い目\n\n- 金額：100円\n\n合計：100円\n\n## 結果")
        self.assertFails("check_amounts.py")

    def test_result_section_missing(self):
        rel = self.install_article("post")
        self.cut_section(rel, "## 結果")
        self.assertFails("check_amounts.py")

    def test_diff_section_missing(self):
        rel = self.install_article("post")
        self.cut_section(rel, "## 2つの予想の違い")
        self.assertFails("check_amounts.py")


class TestArticleLedger(CheckTestCase):
    """レース後の記事は、AI ごとの合計と収支表のその AI の同じ日付の行の購入額を突き合わせる。"""

    # 表としては整合しているが、記事の 5,200 と食い違う
    def test_post_race_ledger_mismatch(self):
        self.sb.write(ARTICLE, (FIXTURES / "article_post_race.md").read_text(encoding="utf-8"))
        self.add_claude_row(invest=5300)
        self.assertFails("check_amounts.py")

    def test_post_race_missing_claude_row(self):
        self.sb.write(ARTICLE, (FIXTURES / "article_post_race.md").read_text(encoding="utf-8"))
        self.assertFails("check_amounts.py")

    def test_pre_race_needs_no_row(self):
        self.install_article("pre")
        self.assertPasses("check_amounts.py")

    def test_pre_race_with_blank_lines(self):
        rel = self.install_article("pre")
        self.sb.edit(rel, "## 結果\n\n（発走前）\n", "## 結果\n\n\n（発走前）\n\n\n")
        self.assertPasses("check_amounts.py")


def load_check_amounts():
    """検査スクリプトの関数を使うために読み込む（main は走らない）。"""
    import importlib.util
    spec = importlib.util.spec_from_file_location("check_amounts", REPO / "scripts" / "check_amounts.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestTemplate(unittest.TestCase):
    """記事テンプレートは、2つの AI の節を同じ見出しで省略せずに持つ。"""

    AI_H3 = ["### 印", "### 決め手", "### 展開の想定", "### 根拠", "### 当日の変更", "### 買い方の想定",
             "### 買い目", "### レース後の振り返り"]

    def setUp(self):
        self.text = (REPO / "article-template.md").read_text(encoding="utf-8")

    def test_ai_sections_have_same_headings(self):
        import re
        sections = load_check_amounts().ai_sections(self.text)
        self.assertEqual(sorted(sections), ["Claude", "Muse"])
        for ai, body in sections.items():
            with self.subTest(ai=ai):
                self.assertEqual(re.findall(r"^### .+$", body, re.M), self.AI_H3)

    def test_template_has_shared_sections(self):
        import re
        h2 = re.findall(r"^## (?!.+ の予想$).+$", self.text, re.M)
        self.assertEqual(h2, ["## レース概要", "## 結果", "## 2つの予想の違い", "## 出典", "## 更新履歴"])

    def test_template_is_not_a_page(self):
        config = (REPO / "hugo.toml").read_text(encoding="utf-8")
        self.assertNotIn("article-template", config)


class TestReviewFindings(CheckTestCase):
    """ブランチ全体のレビュー（2026-11-25）で見つかった抜け道。"""

    NOTE = "（届く前は、上の買い目の代わりに「買い目：未着」とだけ書く）"

    # C1: テンプレートの注記を残したまま金額を書くと、未着とみなされて素通りしていた
    def test_template_note_left_with_amounts(self):
        rel = self.install_article("post")
        self.sb.edit(rel, "合計：5,200円", "合計：12,000円\n\n" + self.NOTE)
        self.assertFails("check_amounts.py")

    # C1: 未着のときに注記が残っていても、未着として通す
    def test_pending_with_template_note(self):
        rel = self.install_article("pre")
        self.sb.edit(rel, "買い目：未着\n", "買い目：未着\n\n" + self.NOTE + "\n")
        self.assertPasses("check_amounts.py")

    # I1: front matter の YAML コメントは見出しではない
    def test_front_matter_comment_is_not_heading(self):
        rel = self.install_article("pre")
        self.sb.edit(rel, "---\ntitle:", "---\n# 届く前の買い目は「買い目：未着」とだけ書く。\ntitle:")
        self.assertPasses("check_amounts.py")

    # M1: 行はあるのに金額が読めない行を、黙って通さない
    def test_unreadable_ledger_row(self):
        self.sb.edit("ledger.md", CLAUDE_EMPTY,
                     "|---|---|---|---:|---:|---:|---:|---|\n| 2026-11-15 | t | なし | ¥15,200 | 0 | x | x | x |")
        self.assertFails("check_amounts.py")

    # M2: セルが足りない行はトレースバックではなく、検査のメッセージで落とす
    def test_short_ledger_row(self):
        self.sb.edit("ledger.md", CLAUDE_EMPTY,
                     "|---|---|---|---:|---:|---:|---:|---|\n| 2026-11-15 | t | なし | 5,200 |")
        code, out = self.sb.run("check_amounts.py")
        self.assertEqual(code, 1, out)
        self.assertNotIn("Traceback", out)


class TestSandboxLedger(CheckTestCase):
    """自己テストは本物の ledger.md に依存しない。本物に行が足されても壊れないよう、
    Sandbox は fixtures/ledger.md（Muse 2行、Claude 0行）を使う。"""

    # 本物の記事も運用で増える。テストは自分で fixture の記事を置くので、本物は写さない
    def test_sandbox_has_no_real_articles(self):
        races = self.sb.root / "content" / "races"
        self.assertEqual(sorted(p.name for p in races.glob("*.md")) if races.exists() else [], [])

    def test_sandbox_uses_fixture_ledger(self):
        self.assertEqual((self.sb.root / "ledger.md").read_text(encoding="utf-8"),
                         (FIXTURES / "ledger.md").read_text(encoding="utf-8"))


class TestUnderscoreArticle(CheckTestCase):
    """検査から外すのは一覧ページ _index.md だけ。名前が _ で始まるだけでは外さない。"""

    def test_underscore_article_is_checked(self):
        rel = self.install_article("post", name="_2026-11-15_test-race.md")
        self.sb.edit(rel, "合計：5,200円", "合計：12,000円")
        self.assertFails("check_amounts.py")

    def test_index_page_is_skipped(self):
        self.sb.write("content/races/_index.md", "---\ntitle: \"レース\"\n---\n")
        self.assertPasses("check_amounts.py")


class TestQuotes(CheckTestCase):
    """引用の網（2026-11-25 ユーザーが決定）。警告を PR に注記するだけで、不合格にはしない。

    - 他人の発言を示す言い回しが「」の外にある行（`## 出典` と `## 更新履歴` は除く）
    - レース前の節（AI の節のうち「### レース後の振り返り」より前と、`## レース概要`）にある、
      レース当日（記事のファイル名の日付）より後の日付
    """

    REASON = "自己テスト用の根拠。"

    def warnings(self, ci=True):
        code, out = self.sb.run("check_quotes.py", ci=ci)
        self.assertEqual(code, 0, out)
        return [line for line in out.splitlines() if line.startswith("::warning")], out

    def line_of(self, rel, text):
        lines = (self.sb.root / rel).read_text(encoding="utf-8").splitlines()
        return next(i for i, line in enumerate(lines, 1) if text in line)

    def test_clean_article_has_no_warning(self):
        self.install_article("post")
        self.assertEqual(self.warnings()[0], [])

    def test_hearsay_outside_quotes_warns_with_line(self):
        rel = self.install_article("post")
        self.sb.edit(rel, self.REASON, "陣営のコメントでは状態が良いとのこと。")
        found, out = self.warnings()
        self.assertEqual(len(found), 1, out)
        self.assertIn(f"file={rel},line={self.line_of(rel, '陣営のコメント')}", found[0])

    def test_each_hearsay_phrase_warns(self):
        rel = self.install_article("post")
        for phrase in ("騎手は手応えが良いと話した。", "記者によると仕上がりは良い。",
                       "好調という情報があった。", "関係者は自信を見せていた。",
                       "厩舎のコメントは前向きだった。"):
            with self.subTest(phrase=phrase):
                self.sb.edit(rel, self.REASON, phrase)
                self.assertEqual(len(self.warnings()[0]), 1, phrase)
                self.sb.edit(rel, phrase, self.REASON)

    def test_hearsay_inside_quotes_passes(self):
        rel = self.install_article("post")
        self.sb.edit(rel, self.REASON, "騎手は「手応えが良いと話していいくらい」と述べた（出典：テスト新聞、2026-11-14）。")
        self.sb.edit(rel, self.REASON, "「陣営のコメントでは状態が良い」（出典：テスト新聞、2026-11-14）")
        self.assertEqual(self.warnings()[0], [])

    def test_hearsay_in_post_race_review_warns(self):
        rel = self.install_article("post")
        self.sb.edit(rel, "- 軸は来たが相手が外れた。", "- 騎手のコメントでは馬場に苦しんだ。")
        self.assertEqual(len(self.warnings()[0]), 1)

    def test_sources_and_changelog_are_skipped(self):
        rel = self.install_article("post")
        self.sb.edit(rel, "## 出典\n\n- テスト", "## 出典\n\n- テスト新聞：陣営のコメント（2026-11-20）")
        self.sb.edit(rel, "- 2026-11-15 17:00 結果と振り返りを足した",
                     "- 2026-11-15 17:00 結果と振り返りを足した\n- 2026-11-20 10:00 騎手コメント由来の1文を消した")
        self.assertEqual(self.warnings()[0], [])

    def test_late_date_in_reasoning_warns(self):
        rel = self.install_article("post")
        for date in ("2026-11-16", "2026/11/16", "2026年11月16日", "11月16日"):
            with self.subTest(date=date):
                sentence = f"前走の内容が良い（出典：テスト、{date}）。"
                self.sb.edit(rel, self.REASON, sentence)
                found, out = self.warnings()
                self.assertEqual(len(found), 1, out)
                self.assertIn(f"line={self.line_of(rel, '前走の内容')}", found[0])
                self.sb.edit(rel, sentence, self.REASON)

    def test_race_day_date_passes(self):
        rel = self.install_article("post")
        self.sb.edit(rel, self.REASON, "当日の馬場を見た（出典：テスト、2026-11-15）。")
        self.assertEqual(self.warnings()[0], [])

    def test_late_date_in_overview_warns(self):
        rel = self.install_article("post")
        self.sb.edit(rel, "（出典：テスト）\n\n## Muse", "（出典：テスト、2026-11-20）\n\n## Muse")
        self.assertEqual(len(self.warnings()[0]), 1)

    def test_late_date_after_race_sections_passes(self):
        rel = self.install_article("post")
        self.sb.edit(rel, "- 軸は来たが相手が外れた。", "- 2026-11-20 に見直した。")
        self.sb.edit(rel, "（出典：テスト）\n\n## 2つの", "（出典：テスト、2026-11-16）\n\n## 2つの")
        self.assertEqual(self.warnings()[0], [])

    def test_undated_filename_warns(self):
        self.install_article("post", name="test-race.md")
        found, out = self.warnings()
        self.assertEqual(len(found), 1, out)
        self.assertIn("日付", found[0])

    def test_local_run_prints_plain_warning(self):
        rel = self.install_article("post")
        self.sb.edit(rel, self.REASON, "陣営のコメントでは状態が良い。")
        found, out = self.warnings(ci=False)
        self.assertEqual(found, [])
        self.assertIn("陣営のコメントでは状態が良い。", out)

    def test_baseline_passes(self):
        self.assertPasses("check_quotes.py")


if __name__ == "__main__":
    unittest.main()
