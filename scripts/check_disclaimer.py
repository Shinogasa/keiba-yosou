#!/usr/bin/env python3
"""免責の検査（design-decisions 4.3）。

- 全ページ共通のフッター（layouts/）に、20歳未満は馬券を購入できない旨が入っていること
- /about/（content/about.md）に、免責と「独立性は手順で守るもので技術的な証明ではない」
  という正直な表記と、収支が計算上の成績である表記が入っていること

使い方: python3 scripts/check_disclaimer.py [リポジトリのルート]
終了コード: 0=合格, 1=不合格
"""
import sys
from pathlib import Path

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent
errors = []

layouts_text = ""
layouts = ROOT / "layouts"
if layouts.exists():
    for f in layouts.rglob("*.html"):
        layouts_text += f.read_text(encoding="utf-8")
if "20歳未満" not in layouts_text or "馬券" not in layouts_text:
    errors.append("layouts: フッターに「20歳未満は馬券を購入できない」旨の免責がありません")

about = ROOT / "content" / "about.md"
if not about.exists():
    errors.append("content/about.md がありません")
else:
    text = about.read_text(encoding="utf-8")
    for phrase, what in (
        ("20歳未満", "20歳未満は馬券を購入できない旨"),
        ("技術的な証明ではない", "独立性は手順で守るもので技術的な証明ではない旨"),
        ("買った場合の計算", "収支は公開した買い目どおりに買った場合の計算である旨"),
    ):
        if phrase not in text:
            errors.append(f"content/about.md: {what}（「{phrase}」）がありません")

if errors:
    print("免責の検査: 不合格")
    for e in errors:
        print(f"  - {e}")
    sys.exit(1)
print("免責の検査: 合格")
