#!/usr/bin/env python3
"""AI の決まりと、サイトの説明の版の検査。

- 決まりの中身を変えたら、版も上げてあること
- サイトの要約ページ（content/ai/）に書いた版が、決まりの版と同じであること

確かめるのは版の番号までで、要約の本文を直したかどうかは見ない。
それは PR の説明に「要約のどこを直したか。直さなかったなら理由」を書き、マージの前に人が確かめる。

使い方: python3 scripts/check_rules_version.py [基準のコミット]
  基準は PR の base や push の直前コミット。CI から渡す。
  基準が無い・解決できないときは検査できない。CI（GITHUB_ACTIONS=true）では
  不合格にし、手元では警告を出して通す。検査できなかったことを合格に畳まないため。
終了コード: 0=合格（手元では検査不能につき警告も含む）, 1=不合格
"""
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# （版を書くファイル, 変更を数えるファイル, 要約ページ, 要約ページのキー）
RULES = (
    ("ai/claude/rules.md",
     ("ai/claude/rules.md", "ai/claude/improvement.md", "ai/claude/score.py", "ai/claude/bet.py"),
     "content/ai/claude/_index.md", "rules_version"),
    ("ai/muse/rules.md", ("ai/muse/rules.md", "ai/muse/parallel-record.md"),
     "content/ai/muse/_index.md", "rules_version"),
    ("workflow.md", ("workflow.md",), "content/ai/muse/_index.md", "workflow_version"),
)
# workflow.md のうち、書き足しても予想のしかたが変わらない節
NOTES = ("情報源リスト", "参照ソース", "仮説バックログ")


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True)


def split(text):
    """front matter と本文に分ける。front matter が無ければ空文字と全文。"""
    m = re.match(r"---\n(.*?\n)---\n", text, re.S)
    return (m.group(1), text[m.end():]) if m else ("", text)


def value(text, key):
    m = re.search(rf"^{key}:\s*[\"']?([^\"'\n]+?)[\"']?\s*$", split(text)[0], re.M)
    return m.group(1) if m else None


def body(rel, text):
    text = split(text)[1]
    if rel == "workflow.md":
        text = "".join(s for s in re.split(r"^(?=## )", text, flags=re.M) if not s[3:].startswith(NOTES))
    return text.strip()


def read(rel):
    p = ROOT / rel
    return p.read_text(encoding="utf-8") if p.is_file() else None


def cannot_check(reason):
    """検査できなかった。CI では不合格、手元では警告で通す。"""
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::error::決まりの版の検査: {reason}。検査できないので不合格にします")
        return 1
    print(f"::warning::決まりの版の検査: {reason}。検査できませんでした")
    return 0


def check_summaries(errors):
    """決まりと要約ページの版が同じか。基準のコミットは要らない。"""
    for owner, files, page, key in RULES:
        for rel in files:
            if read(rel) is None:
                errors.append(f"{rel}: ファイルがありません")
        version = value(read(owner) or "", "version")
        shown = value(read(page) or "", key)
        if version is None:
            errors.append(f"{owner}: 先頭に version がありません")
        elif shown != version:
            errors.append(f"{page}: {key}（{shown}）が、{owner} の version（{version}）と違います。要約を読み直してから合わせてください")


def check_changes(base, errors):
    """基準から中身を変えたのに、版が同じままになっていないか。"""
    for owner, files, _, _ in RULES:
        old_owner = git("show", f"{base}:{owner}")
        old_version = value(old_owner.stdout, "version") if old_owner.returncode == 0 else None
        if old_version is None or old_version != value(read(owner) or "", "version"):
            continue  # 初めて版を付けたか、版を変えてある
        for rel in files:
            old, new = git("show", f"{base}:{rel}"), read(rel)
            if new is None:
                continue  # check_summaries が不合格にする
            if old.returncode != 0 or body(rel, old.stdout) != body(rel, new):
                errors.append(f"{rel}: 中身が変わっていますが、{owner} の version（{old_version}）が同じままです")


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else ""
    errors = []
    check_summaries(errors)
    reason = None
    if not base or set(base) == {"0"}:
        reason = "基準コミットがありません"
    elif git("rev-parse", "--verify", "--quiet", f"{base}^{{commit}}").returncode != 0:
        reason = f"基準 {base} を解決できません"
    else:
        check_changes(base, errors)
    if errors:
        print("決まりの版の検査: 不合格")
        for e in errors:
            print(f"  - {e}")
        return 1
    if reason:
        return cannot_check(reason)
    print("決まりの版の検査: 合格")
    return 0


if __name__ == "__main__":
    sys.exit(main())
