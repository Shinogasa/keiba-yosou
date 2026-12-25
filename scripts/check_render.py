#!/usr/bin/env python3
"""新しい表示の読み取り。警告を出すだけで、不合格にはしない。

front matter に `layout: reasoning` がある記事（content/races/*.md）が、書式どおりに読めたかを確かめる。
買い目が読めるか、点数と金額が合うか、必要な見出しがあるかを見る。

読み取りは Hugo のテンプレート（layouts/partials/race/）が行い、結果をページに埋め込む。
この検査は、ビルドしたページからそれを読むだけにする。同じ書式を2か所で解釈しないため。

使い方: hugo --destination public のあとに python3 scripts/check_render.py [リポジトリのルート]
終了コード: 常に0（警告だけ）
"""
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent
IN_CI = os.environ.get("GITHUB_ACTIONS") == "true"
DATA = re.compile(r'<script type="application/json" id="race-data">(.*?)</script>', re.S)


def uses_new_layout(path):
    m = re.match(r"---\n(.*?)\n---\n", path.read_text(encoding="utf-8"), re.S)
    return bool(m and re.search(r"""^layout:\s*["']?reasoning["']?\s*(#.*)?$""", m.group(1), re.M))


def escape(text):
    """GitHub Actions のワークフローコマンドで意味を持つ文字を逃がす。"""
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def main():
    articles = sorted(p for p in (ROOT / "content" / "races").glob("*.md") if uses_new_layout(p))
    pages = {}
    for page in (ROOT / "public" / "races").glob("*/index.html"):
        m = DATA.search(page.read_text(encoding="utf-8"))
        if m:
            data = json.loads(m.group(1))
            pages[data["file"]] = data
    count = 0
    for article in articles:
        rel = article.relative_to(ROOT).as_posix()
        data = pages.get(f"races/{article.name}")
        found = data["warnings"] if data else [
            "新しい表示になっていない（ビルドしたページが無いか、「## Muse の予想」「## Claude の予想」「## 結果」のどれかが無い）"]
        for message in found:
            count += 1
            print(f"::warning file={escape(rel)}::{escape(message)}" if IN_CI else f"警告: {rel}: {message}")
    print(f"新しい表示の読み取り: 対象 {len(articles)} 本、警告 {count} 件（警告だけで、不合格にはしない）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
