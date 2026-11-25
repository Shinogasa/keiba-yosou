#!/usr/bin/env python3
"""更新履歴の検査（design-decisions 4.1 / 4.3）。

公開済みの記事（content/races/*.md）を変更するコミットでは、
その記事の「## 更新履歴」節が増えていることを確かめる。

使い方: python3 scripts/check_changelog.py [基準のコミット]
  基準は PR の base や push の直前コミット。CI から渡す。
  基準が無い・解決できないときは検査できない。CI（GITHUB_ACTIONS=true）では
  不合格にし、手元では警告を出して通す。検査できなかったことを合格に畳まないため。
  改名（R）された記事は、改名前の内容と比べる。
終了コード: 0=合格（手元では検査不能につき警告も含む）, 1=不合格
"""
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def git(*args):
    # core.quotePath=false: 非 ASCII のパスを引用符で囲ませない（囲まれると git show で読めない）
    return subprocess.run(["git", "-C", str(ROOT), "-c", "core.quotePath=false", *args],
                          capture_output=True, text=True)


def section_lines(text):
    m = re.search(r"^##\s*更新履歴\s*$", text, re.M)
    if not m:
        return None
    rest = text[m.end():]
    nxt = re.search(r"^##\s", rest, re.M)
    if nxt:
        rest = rest[:nxt.start()]
    return len([ln for ln in rest.splitlines() if ln.strip()])


def cannot_check(reason):
    """検査できなかった。CI では不合格、手元では警告で通す。"""
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::error::更新履歴の検査: {reason}。検査できないので不合格にします")
        return 1
    print(f"::warning::更新履歴の検査: {reason}。検査できませんでした")
    return 0


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else ""
    if not base or set(base) == {"0"}:
        return cannot_check("基準コミットがありません")
    # --verify だけだと、40桁の SHA は存在しなくても成功する。^{commit} で実在を確かめる
    probe = git("rev-parse", "--verify", "--quiet", f"{base}^{{commit}}")
    if probe.returncode != 0:
        return cannot_check(f"基準 {base} を解決できません")
    diff = git("diff", "--name-status", "-M", base, "HEAD", "--", "content/races/")
    if diff.returncode != 0:
        return cannot_check("diff を取得できません")
    errors = []
    for line in diff.stdout.splitlines():
        parts = line.split("\t")
        status = parts[0]
        if status.startswith("M") and len(parts) == 2:
            old_path = path = parts[1]
        elif status.startswith("R") and len(parts) == 3:
            old_path, path = parts[1], parts[2]
        else:
            continue
        old = git("show", f"{base}:{old_path}")
        new_path = ROOT / path
        if old.returncode != 0:
            errors.append(f"{path}: 基準の内容を読めないため検査できません")
            continue
        if not new_path.exists():
            continue
        old_count = section_lines(old.stdout)
        new_count = section_lines(new_path.read_text(encoding="utf-8"))
        if new_count is None:
            errors.append(f"{path}: 「## 更新履歴」節がありません")
        elif old_count is not None and new_count <= old_count:
            errors.append(f"{path}: 記事を変更していますが更新履歴が増えていません")
    if errors:
        print("更新履歴の検査: 不合格")
        for e in errors:
            print(f"  - {e}")
        return 1
    print("更新履歴の検査: 合格")
    return 0


if __name__ == "__main__":
    sys.exit(main())
