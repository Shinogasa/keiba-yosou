#!/usr/bin/env python3
"""更新履歴の検査（design-decisions 4.1 / 4.3）。

公開済みの記事（content/races/*.md）を変更するコミットでは、
その記事の「## 更新履歴」節が増えていることを確かめる。

使い方: python3 scripts/check_changelog.py [基準のコミット]
  基準は PR の base や push の直前コミット。CI から渡す。
  git の情報が無い環境では、警告を出して通す（CI では必ず走る）。
終了コード: 0=合格（または検査不能につき警告）, 1=不合格
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args],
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


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else ""
    if not base or set(base) == {"0"}:
        print("::warning::更新履歴の検査: 基準コミットが無いため検査できませんでした")
        return 0
    probe = git("rev-parse", "--verify", base)
    if probe.returncode != 0:
        print(f"::warning::更新履歴の検査: 基準 {base} を解決できないため検査できませんでした")
        return 0
    diff = git("diff", "--name-status", base, "HEAD", "--", "content/races/")
    if diff.returncode != 0:
        print("::warning::更新履歴の検査: diff を取得できないため検査できませんでした")
        return 0
    errors = []
    for line in diff.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 2 or not parts[0].startswith("M"):
            continue
        path = parts[1]
        old = git("show", f"{base}:{path}")
        new_path = ROOT / path
        if old.returncode != 0 or not new_path.exists():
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
