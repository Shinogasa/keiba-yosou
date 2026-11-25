#!/usr/bin/env python3
"""ハッシュ値と予想ファイルのコミット順序の検査（design-decisions 4.3）。

予想ファイルの書式が未決（Muse と Claude.ai で合わせる前）のため、
順序の検査はまだ作れない。黙って通すことはしない:

- 予想ファイル（predictions/）がまだ無い間は、大きな警告を出して通す
（検査する対象が存在しないため）
- 予想ファイルが置かれたら、この検査は未実装のままなので不合格にする
書式が決まったら、このスクリプトを実物に差し替えること

使い方: python3 scripts/check_hash_order.py [リポジトリのルート]
終了コード: 0=対象なし（警告つき）, 1=未実装のまま予想ファイルがある
"""
import sys
from pathlib import Path

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent

predictions = ROOT / "predictions"
files = [p for p in predictions.rglob("*") if p.is_file()] if predictions.exists() else []

if files:
    print("ハッシュ順序の検査: 不合格（未実装）")
    print("  - predictions/ に予想ファイルがありますが、順序の検査は未実装です")
    print("  - 予想ファイルの書式が決まるまで、この検査は通りません")
    sys.exit(1)

print("::warning::ハッシュ順序の検査は未実装です（予想ファイルの書式が未決）。"
      "predictions/ が無いため、今回は対象なしとして通します")
print("ハッシュ順序の検査: 対象なし（未実装・警告つき）")
