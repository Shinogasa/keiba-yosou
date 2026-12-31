"""AI の決まりを出すページと、版の検査の自己テスト。

ページは、一時ディレクトリに写したリポジトリを Hugo でビルドして確かめる。
Hugo が無いと、手元では飛ばし、CI では不合格にする（確かめていないことを合格に畳まない）。

使い方: python3 -m unittest discover -s scripts/tests
"""
import os
import re
import shutil
import subprocess
import unittest

from test_checks import REPO, CheckTestCase, Sandbox

CLAUDE_SOURCES = ("rules", "improvement", "sources", "hypotheses", "review-2026", "backtest-bets-2026")
MUSE_SOURCES = ("rules", "parallel-record")


def front_matter(rel, key):
    """REPO のファイルの front matter から値を読む。"""
    head = (REPO / rel).read_text(encoding="utf-8").split("---\n")[1]
    return re.search(rf'^{key}: "(.+)"$', head, re.M).group(1)


class TestSite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if shutil.which("hugo") is None:
            if os.environ.get("GITHUB_ACTIONS") == "true":
                raise AssertionError("Hugo がありません")
            raise unittest.SkipTest("Hugo が無いので、ページは確かめられない")
        cls.sb = Sandbox()
        cls.addClassCleanup(cls.sb.close)
        # 見直しの記録が増えたときも、ページとリンクが自動で出ることを確かめる
        cls.sb.write("ai/claude/review-after-012.md", '---\ntitle: "見直しの試し"\n---\n\n本文\n')
        shutil.copy(REPO / "scripts/tests/fixtures/article_reasoning_pre.md",
                    cls.sb.root / "content/races/2027-02-21_test-race.md")
        r = subprocess.run(["hugo", "--quiet", "--destination", "public"], cwd=cls.sb.root,
                           capture_output=True, text=True)
        if r.returncode:
            raise AssertionError(r.stdout + r.stderr)

    def page(self, url):
        p = self.sb.root / "public" / url.strip("/") / "index.html"
        self.assertTrue(p.is_file(), f"{url} がありません")
        return p.read_text(encoding="utf-8")

    def assertLinks(self, html, *urls):
        for url in urls:
            with self.subTest(link=url):
                self.assertRegex(html, rf'href="?{re.escape(url)}["> ]')

    def test_pages_exist(self):
        for url in ("/ai/", "/ai/muse/", "/ai/claude/", "/ai/workflow/",
                    *(f"/ai/muse/{n}/" for n in MUSE_SOURCES), *(f"/ai/claude/{n}/" for n in CLAUDE_SOURCES)):
            with self.subTest(url=url):
                self.page(url)

    def test_index_links_to_summaries_and_workflow(self):
        self.assertLinks(self.page("/ai/"), "/ai/muse/", "/ai/claude/", "/ai/workflow/")

    def test_summary_links_to_every_source(self):
        self.assertLinks(self.page("/ai/claude/"), *(f"/ai/claude/{n}/" for n in CLAUDE_SOURCES))
        self.assertLinks(self.page("/ai/muse/"), *(f"/ai/muse/{n}/" for n in MUSE_SOURCES))

    def test_source_page_shows_version(self):
        for rel, url, parent in (("ai/claude/rules.md", "/ai/claude/rules/", "/ai/claude/"),
                                 ("ai/muse/rules.md", "/ai/muse/rules/", "/ai/muse/"),
                                 ("workflow.md", "/ai/workflow/", "/ai/")):
            with self.subTest(url=url):
                html = self.page(url)
                self.assertIn(front_matter(rel, "version"), html)
                self.assertLinks(html, parent)

    def test_source_page_has_one_title(self):
        for url in ("/ai/workflow/", "/ai/claude/rules/", "/ai/muse/rules/"):
            with self.subTest(url=url):
                self.assertEqual(self.page(url).count("<h1"), 1)

    def test_new_review_file_appears(self):
        self.assertIn("見直しの試し", self.page("/ai/claude/review-after-012/"))
        self.assertLinks(self.page("/ai/claude/"), "/ai/claude/review-after-012/")

    def test_about_links_to_summaries(self):
        self.assertLinks(self.page("/about/"), "/ai/muse/", "/ai/claude/")

    def test_home_lists_only_races(self):
        items = re.findall(r"<li>.*?</li>", self.page("/"), re.S)
        self.assertTrue(any("/races/2027-02-21_test-race/" in i for i in items), items)
        self.assertFalse([i for i in items if "/ai/" in i])

    def test_feed_lists_only_races(self):
        feed = (self.sb.root / "public" / "index.xml").read_text(encoding="utf-8")
        links = re.findall(r"<item>.*?<link>(.*?)</link>", feed, re.S)
        self.assertTrue(links)
        self.assertEqual([u for u in links if "/races/" not in u], [])


class TestRulesVersion(CheckTestCase):
    SCRIPT = "check_rules_version.py"
    CLAUDE = "content/ai/claude/_index.md"

    def setUp(self):
        super().setUp()
        self.base = self.sb.head()

    def append(self, rel, text="\n追記\n"):
        p = self.sb.root / rel
        p.write_text(p.read_text(encoding="utf-8") + text, encoding="utf-8")

    def bump(self, rel, key, value="2099-1"):
        p = self.sb.root / rel
        text, n = re.subn(rf'^{key}: ".*"$', f'{key}: "{value}"', p.read_text(encoding="utf-8"), count=1, flags=re.M)
        self.assertEqual(n, 1)
        p.write_text(text, encoding="utf-8")

    def fails(self, *words):
        self.sb.commit()
        code, out = self.sb.run(self.SCRIPT, self.base)
        self.assertEqual(code, 1, out)
        for w in words:
            self.assertIn(w, out)

    def passes(self):
        self.sb.commit()
        self.assertPasses(self.SCRIPT, self.base, ci=True)

    def test_no_change_passes(self):
        self.assertPasses(self.SCRIPT, self.base, ci=True)

    def test_rule_change_without_version_fails(self):
        for rel, where in (("ai/claude/rules.md",) * 2, ("ai/claude/improvement.md", "ai/claude/rules.md"),
                           ("ai/claude/score.py", "ai/claude/rules.md"), ("ai/claude/bet.py", "ai/claude/rules.md"),
                           ("ai/muse/rules.md",) * 2, ("ai/muse/parallel-record.md", "ai/muse/rules.md")):
            with self.subTest(rel=rel):
                self.append(rel)
                self.fails(rel, where)
                self.base = self.sb.head()

    def test_version_bump_without_summary_fails(self):
        self.append("ai/claude/rules.md")
        self.bump("ai/claude/rules.md", "version")
        self.fails(self.CLAUDE, "rules_version")

    def test_rule_version_and_summary_pass(self):
        self.append("ai/claude/rules.md")
        self.bump("ai/claude/rules.md", "version")
        self.bump(self.CLAUDE, "rules_version")
        self.passes()

    def test_summary_mismatch_fails(self):
        self.bump(self.CLAUDE, "rules_version")
        self.fails(self.CLAUDE)

    def test_workflow_summary_mismatch_fails(self):
        self.bump("content/ai/muse/_index.md", "workflow_version")
        self.fails("workflow_version")

    def test_workflow_step_change_fails(self):
        self.sb.edit("workflow.md", "## 大原則\n", "## 大原則\n\n追記\n")
        self.fails("workflow.md")

    def test_workflow_notes_pass(self):
        for heading in ("## 情報源リスト", "## 参照ソース", "## 仮説バックログ"):
            text = (self.sb.root / "workflow.md").read_text(encoding="utf-8")
            line = next(ln for ln in text.splitlines() if ln.startswith(heading))
            self.sb.edit("workflow.md", line + "\n", line + "\n\n追記\n")
        self.passes()

    def test_sources_and_hypotheses_pass(self):
        self.append("ai/claude/sources.md")
        self.append("ai/claude/hypotheses.md")
        self.passes()

    def test_front_matter_only_change_passes(self):
        self.sb.edit("ai/claude/rules.md", "weight: 1", "weight: 9")
        self.passes()

    def test_deleted_rule_or_version_fails(self):
        for rel, change in (("ai/muse/rules.md", lambda p: p.unlink()),
                            ("ai/claude/score.py", lambda p: p.unlink()),
                            ("ai/claude/rules.md", lambda p: p.write_text(
                                re.sub(r"^version:.*\n", "", p.read_text(encoding="utf-8"), flags=re.M), encoding="utf-8"))):
            with self.subTest(rel=rel):
                p = self.sb.root / rel
                before = p.read_text(encoding="utf-8")
                change(p)
                self.fails(rel)
                p.write_text(before, encoding="utf-8")
                self.sb.commit("戻す")

    def test_first_addition_passes(self):
        kept = {}
        for rel in ("ai", "content/ai"):
            for p in (self.sb.root / rel).rglob("*"):
                if p.is_file():
                    kept[p] = p.read_bytes()
            shutil.rmtree(self.sb.root / rel)
        self.sb.commit("ai の無い時点")
        self.base = self.sb.head()
        for p, data in kept.items():
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        self.passes()

    def test_no_base_fails_in_ci(self):
        self.assertFails(self.SCRIPT, "", ci=True)
        self.assertPasses(self.SCRIPT, "")
        self.assertFails(self.SCRIPT, "1" * 40, ci=True)


if __name__ == "__main__":
    unittest.main()
