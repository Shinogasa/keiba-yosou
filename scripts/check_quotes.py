#!/usr/bin/env python3
"""引用の網（2026-11-25 ユーザーが決定）。警告を出すだけで、不合格にはしない。

記事（content/races/*.md、_index.md を除く）で、次の行を警告する。
- 他人の発言を示す言い回し（「コメント」「〜と話した」「によると」「という情報」「陣営」「関係者」など）が
  「」の外にある行。`## 出典` と `## 更新履歴` は見ない（出典名や直した経緯に同じ語が出るため）
- レース前の節にある、レース当日（記事のファイル名の日付）より後の日付。
  レース前の節は `## レース概要` と、AI の節のうち `### レース後の振り返り` より前
- ファイル名から日付が読めない記事（日付の検査ができないので、黙って通さない）

GitHub Actions の中では `::warning file=...,line=...::` の形で出し、PR の画面に注記させる。
直し方は、「」で引用して出典を添えるか、その文を消すかの2つ。言い換えて警告を消さない。

使い方: python3 scripts/check_quotes.py [リポジトリのルート]
終了コード: 常に0（警告だけ）
"""
import os
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent
IN_CI = os.environ.get("GITHUB_ACTIONS") == "true"

HEARSAY = re.compile(r"コメント|と話[しす]|と語[っる]|によると|によれば|という情報|との情報|とのこと|陣営|関係者")
QUOTED = re.compile(r"「[^」]*」|『[^』]*』")
SKIP_H2 = ("出典", "更新履歴")
OVERVIEW = "レース概要"
POST_RACE_H3 = "レース後の振り返り"
DATE_NUMERIC = re.compile(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})")
DATE_JA = re.compile(r"(?:(\d{4})年)?(\d{1,2})月(\d{1,2})日")
FILE_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")

warnings = []


def warn(rel, line, message):
    warnings.append((rel, line, message))


def dates_in(line, year):
    """行の中の日付をすべて返す。年の無い「M月D日」はレースの年とみなす。読めない日付は飛ばす。"""
    found = []
    for m in DATE_NUMERIC.finditer(line):
        found.append((int(m.group(1)), int(m.group(2)), int(m.group(3))))
    for m in DATE_JA.finditer(line):
        found.append((int(m.group(1)) if m.group(1) else year, int(m.group(2)), int(m.group(3))))
    result = []
    for y, mo, d in found:
        try:
            result.append(date(y, mo, d))
        except ValueError:
            continue
    return result


def front_matter_lines(lines):
    """先頭の `---` で囲まれた front matter の行数（無ければ0）。"""
    if not lines or lines[0].strip() != "---":
        return 0
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            return i + 1
    return 0


def check_article(path):
    rel = path.relative_to(ROOT).as_posix()
    lines = path.read_text(encoding="utf-8").splitlines()
    m = FILE_DATE.match(path.name)
    race_day = None
    if m:
        try:
            race_day = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            race_day = None
    if race_day is None:
        warn(rel, 1, "ファイル名からレースの日付が読めないため、レース後の日付を確かめられません")
    h2 = h3 = None
    for n, line in enumerate(lines, 1):
        if n <= front_matter_lines(lines):
            continue
        h = re.match(r"^(#{2,3})(?!#)\s*(.+?)\s*$", line)
        if h:
            if h.group(1) == "##":
                h2, h3 = h.group(2), None
            else:
                h3 = h.group(2)
        if h2 in SKIP_H2:
            continue
        hit = HEARSAY.findall(QUOTED.sub("", line))
        if hit:
            warn(rel, n, f"他人の発言を示す言い回し（{'、'.join(dict.fromkeys(hit))}）が「」の外にあります。"
                         "「」で引用して出典を添えるか、その文を消してください")
        pre_race = h2 == OVERVIEW or (h2 is not None and h2.endswith(" の予想") and h3 != POST_RACE_H3)
        if pre_race and race_day is not None:
            late = [d for d in dates_in(line, race_day.year) if d > race_day]
            if late:
                warn(rel, n, f"レース前の節に、レース当日（{race_day.isoformat()}）より後の日付"
                             f"（{'、'.join(d.isoformat() for d in late)}）があります")


def escape(text):
    """GitHub Actions のワークフローコマンドで意味を持つ文字を逃がす。"""
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def main():
    races = ROOT / "content" / "races"
    if races.exists():
        for article in sorted(races.glob("*.md")):
            if article.name != "_index.md":
                check_article(article)
    for rel, line, message in warnings:
        if IN_CI:
            print(f"::warning file={escape(rel)},line={line}::{escape(message)}")
        else:
            text = (ROOT / rel).read_text(encoding="utf-8").splitlines()[line - 1]
            print(f"警告: {rel}:{line}: {message}\n    {text}")
    print(f"引用の網: 警告 {len(warnings)} 件（警告だけで、不合格にはしない）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
