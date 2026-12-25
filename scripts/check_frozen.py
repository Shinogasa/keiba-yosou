#!/usr/bin/env python3
"""発走後に、印と買い目を変えていないかの検査。

front matter に race_start（発走時刻）がある記事（content/races/*.md）で、
発走後のコミットが印（印と馬番）か買い目（券種、馬番の組、金額）を変えていたら不合格にする。
馬名の誤字や文章の直しは通す。取り消し線（~~…~~）の中は、変える前の記述なので比べない。

基準から HEAD までのコミットを1つずつ、その親と比べる。
変えてしまっても、変える前の内容に戻すコミットを足せば合格になる。

通す例外は2つ。
- 未着だった買い目を足し、`### 買い目` に「買い目は発走後に受領」と書いたもの
- `## 更新履歴` に、変更前後を書いた誤記の訂正を足したもの。
  例: 「誤記の訂正：Muse の3連単の点数を「8点」から「6点」に直した」（AI の名前も要る）

使い方: python3 scripts/check_frozen.py [基準のコミット]
  基準は PR の base や push の直前コミット。CI から渡す。
  基準が無い・解決できないときは、CI（GITHUB_ACTIONS=true）では不合格、手元では警告で通す。
終了コード: 0=合格（手元では検査不能につき警告も含む）, 1=不合格

限界: 時刻はコミットした時刻（committer date）で見る。発走前のコミットを、発走後に
rebase や squash マージすると時刻が変わり、発走後の変更に見える。マージコミットの中の変更は見ない。
"""
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JST = timezone(timedelta(hours=9))
RACES = "content/races/"
AIS = ("Muse", "Claude")
KINDS = r"単勝|複勝|枠連|馬連|ワイド|馬単|3連複|3連単"


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), "-c", "core.quotePath=false", *args],
                          capture_output=True, text=True)


def show(commit, path):
    r = git("show", f"{commit}:{path}")
    return r.stdout if r.returncode == 0 else ""


def section(text, h2, h3=None):
    """`## h2` の本文。h3 を渡すと、その中の `### h3` の本文。無ければ空。"""
    m = re.search(rf"^## {re.escape(h2)}[ \t]*$(.*?)(?=^## |\Z)", text, re.M | re.S)
    if m and h3:
        m = re.search(rf"^### {re.escape(h3)}[ \t]*$(.*?)(?=^### |\Z)", m.group(1), re.M | re.S)
    return m.group(1) if m else ""


def without_strikethrough(text):
    return re.sub(r"~~[^~\n]*~~", "", text)


def marks(text, ai):
    """(印, 馬番) の並び。"""
    body = without_strikethrough(section(text, f"{ai} の予想", "印"))
    return re.findall(r"^\|\s*([◎○▲△☆注])\s*\|\s*(\d+)", body, re.M)


def bets(text, ai):
    """買い目の行から、券種、数字、区切りだけを順に取り出したもの。馬名は含めない。"""
    body = without_strikethrough(section(text, f"{ai} の予想", "買い目"))
    body = re.sub(r"[-‐–—－]", "−", re.sub(r"^- ", "", body, flags=re.M))
    lines = [ln for ln in body.splitlines() if re.match(r"(組み合わせ|金額|合計)[:：]", ln)]
    return [re.findall(rf"{KINDS}|[\d,]+|[①-⑳]|[・−→]", ln) for ln in lines]


def race_start(text):
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    m = m and re.search(r"""^race_start:\s*["']?([^"'\s#]+)""", m.group(1), re.M)
    if not m:
        return None
    try:
        value = datetime.fromisoformat(m.group(1))
    except ValueError:
        return None
    return value if value.tzinfo else value.replace(tzinfo=JST)


def is_correction(before, now, ai):
    """更新履歴に、この AI の誤記の訂正が、変更前後つきで足されているか。"""
    old = set(section(before, "更新履歴").splitlines())
    return any("誤記の訂正" in ln and ai in ln and re.search(r"「[^」]+」から「[^」]+」", ln)
               for ln in section(now, "更新履歴").splitlines() if ln not in old)


def cannot_check(reason):
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::error::発走後の変更の検査: {reason}。検査できないので不合格にします")
        return 1
    print(f"::warning::発走後の変更の検査: {reason}。検査できませんでした")
    return 0


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else ""
    if not base or set(base) == {"0"}:
        return cannot_check("基準コミットがありません")
    if git("rev-parse", "--verify", "--quiet", f"{base}^{{commit}}").returncode != 0:
        return cannot_check(f"基準 {base} を解決できません")
    commits = git("rev-list", "--reverse", "--topo-order", "--no-merges", f"{base}..HEAD", "--", RACES)
    if commits.returncode != 0:
        return cannot_check("コミットの一覧を取得できません")

    # (記事, AI, 何を) → 発走後に最初に変えたコミットと、その前の記事
    changed = {}
    for commit in commits.stdout.split():
        when = datetime.fromisoformat(git("show", "-s", "--format=%cI", commit).stdout.strip())
        diff = git("diff-tree", "-r", "-M", "--no-commit-id", "--name-status", commit, "--", RACES)
        for line in diff.stdout.splitlines():
            status, *paths = line.split("\t")
            if status[0] not in "MR":
                continue
            before, after = show(f"{commit}^", paths[0]), show(commit, paths[-1])
            # 発走時刻を後ろへ書き換えて抜けられないように、前後の早いほうで見る
            starts = [s for s in (race_start(before), race_start(after)) if s]
            if not starts or when < min(starts):
                continue
            for ai in AIS:
                for what, read in (("印", marks), ("買い目", bets)):
                    if read(before, ai) != read(after, ai):
                        changed.setdefault((paths[-1], ai, what), (commit, when, before, read))

    errors = []
    for (path, ai, what), (commit, when, before, read) in changed.items():
        now = show("HEAD", path)
        if read(before, ai) == read(now, ai):
            continue  # 元に戻してある
        if what == "買い目" and not bets(before, ai) and "発走後に受領" in section(now, f"{ai} の予想", "買い目"):
            continue
        if is_correction(before, now, ai):
            continue
        errors.append(f"{path}: {ai} の{what}が、発走後のコミット {commit[:7]}"
                      f"（{when.astimezone(JST):%Y-%m-%d %H:%M}）で変わっています")
    if errors:
        print("発走後の変更の検査: 不合格")
        for e in errors:
            print(f"  - {e}")
        print("  元に戻すか、事実の誤りなら更新履歴に"
              "「誤記の訂正：<AI の名前> の…を「変更前」から「変更後」に直した」と書いてください")
        return 1
    print("発走後の変更の検査: 合格")
    return 0


if __name__ == "__main__":
    sys.exit(main())
