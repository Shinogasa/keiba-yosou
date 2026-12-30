#!/usr/bin/env python3
"""非公開側ファイルの混入検査（design-decisions 4.3 / 2.1）。

公開リポジトリの境界は「誰が書いたか」。他所から取ってきた情報と作業物
（データパック、調査メモ、prompts/ など）は非公開側のものなので、
このリポジトリに入っていたら不合格にする。

- パスの検査: リポジトリ全体（.git とビルド出力 public/ を除く）
- 中身の検査: リポジトリ全体のテキストファイル。リポジトリそのものを公開するので、
  サイトに出る面（content/、layouts/、static/）に限らない
  （scripts/ と .github/ は検査ルール自体を含むので対象外。NUL を含むファイルはバイナリとして飛ばす）

使い方: python3 scripts/check_private_files.py [リポジトリのルート]
終了コード: 0=合格, 1=不合格
"""
import sys
from pathlib import Path

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent
errors = []

FORBIDDEN_PREFIXES = ("prompts/", "tasks/", "races/", "docs/")
FORBIDDEN_NAMES = {"design-decisions.md"}
FORBIDDEN_PARTS = ("data-pack",)

FORBIDDEN_CONTENTS = (
    "docs.google.com/spreadsheets/d/",  # 収支シートのURL（IDそのものは書かない）
    "keiba-yosou-private",              # 非公開リポジトリへの言及
    "MEMORY.md",                        # 内部メモへの言及
    "standing-for-",                    # AI への指示書のファイル名
    "materials/weights",                # 当日の表を渡すブランチ
    "purchases.md",                     # 実際の購入の記録
)

SKIP_DIRS = {".git", "public"}
CONTENT_SKIP_PREFIXES = ("scripts/", ".github/")


def walk(base):
    for p in sorted(base.rglob("*")):
        # 読み飛ばすのは直下の .git とビルド出力 public/ だけ。入れ子の public/ は配信されうる
        parts = p.relative_to(ROOT).parts
        if parts and parts[0] in SKIP_DIRS:
            continue
        yield p


for p in walk(ROOT):
    if not p.is_file():
        continue
    rel = p.relative_to(ROOT).as_posix()
    if any(rel.startswith(prefix) for prefix in FORBIDDEN_PREFIXES):
        errors.append(f"パス: {rel} は非公開側の置き場所です")
    if p.name in FORBIDDEN_NAMES:
        errors.append(f"パス: {rel} は非公開側の文書です")
    if any(part in p.name for part in FORBIDDEN_PARTS):
        errors.append(f"パス: {rel} は非公開側のデータパックです")

for p in walk(ROOT):
    if not p.is_file():
        continue
    rel = p.relative_to(ROOT).as_posix()
    if rel.startswith(CONTENT_SKIP_PREFIXES):
        continue
    data = p.read_bytes()
    if b"\0" in data:
        continue
    text = data.decode("utf-8", errors="replace")
    for pattern in FORBIDDEN_CONTENTS:
        if pattern in text:
            errors.append(f"中身: {rel} に非公開側の情報（{pattern}）が含まれています")

if errors:
    print("非公開側ファイルの混入検査: 不合格")
    for e in errors:
        print(f"  - {e}")
    sys.exit(1)
print("非公開側ファイルの混入検査: 合格")
