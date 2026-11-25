#!/usr/bin/env python3
"""金額の検査（design-decisions 4.3）。

- ledger.md（リポジトリ直下が正本）:
  - 各行の収支が「払戻 - 購入額」と一致すること
  - 1レースの購入額が 10,000 円を超えていないこと
  - 「通算」節の合計・収支・回収率が、行の合計と一致すること（通算の記載がある場合）
- 記事（content/races/*.md）:
  - 「## 買い目」節がある記事は、各ブロックの「金額：N円」の合計が
    「合計：N円」と一致すること
  - 合計が 10,000 円を超えていないこと

使い方: python3 scripts/check_amounts.py [リポジトリのルート]
終了コード: 0=合格, 1=不合格
"""
import re
import sys
from pathlib import Path

LIMIT = 10000
ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent
errors = []


def yen(text):
    m = re.search(r"(-?[\d,]+)\s*円", text)
    return int(m.group(1).replace(",", "")) if m else None


def num(cell):
    cell = cell.strip().replace(",", "").replace("円", "")
    if cell in ("", "-", "—"):
        return None
    try:
        return int(cell)
    except ValueError:
        return None


def check_ledger(path):
    if not path.exists():
        errors.append(f"ledger.md がありません: {path}")
        return
    lines = path.read_text(encoding="utf-8").splitlines()
    header = None
    total_invest = 0
    total_return = 0
    rows = 0
    for line in lines:
        if not line.strip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip().strip("|").split("|")]
        if header is None:
            if any("購入額" in c or "投資" in c for c in cells) and any("払戻" in c for c in cells):
                header = cells
            continue
        if all(set(c) <= set("-: ") for c in cells):
            continue
        d = dict(zip(header, cells))
        invest_key = next((k for k in d if "購入額" in k or "投資" in k), None)
        return_key = next((k for k in d if "払戻" in k), None)
        profit_key = next((k for k in d if k.strip() == "収支"), None)
        if invest_key is None or return_key is None:
            continue
        invest, ret = num(d[invest_key]), num(d[return_key])
        if invest is None or ret is None:
            continue
        rows += 1
        label = cells[1] if len(cells) > 1 else f"行{rows}"
        if invest > LIMIT:
            errors.append(f"ledger: {label} の購入額 {invest:,}円 が上限 {LIMIT:,}円 を超えています")
        if profit_key is not None:
            profit = num(d[profit_key])
            if profit is not None and profit != ret - invest:
                errors.append(
                    f"ledger: {label} の収支 {profit:,}円 が計算値 {ret - invest:,}円 と合いません")
        total_invest += invest
        total_return += ret
        cum_key = next((k for k in d if "累計" in k), None)
        if cum_key is not None:
            cum = num(d[cum_key])
            if cum is not None and cum != total_return - total_invest:
                errors.append(
                    f"ledger: {label} の累計収支 {cum:,}円 が計算値 {total_return - total_invest:,}円 と合いません")
    if rows == 0:
        errors.append("ledger: 金額の行が1つも読めませんでした（表の形式を確認してください）")
        return
    text = "\n".join(lines)
    for label, actual in (("購入額合計", total_invest), ("払戻額合計", total_return),
                          ("収支", total_return - total_invest)):
        m = re.search(rf"{label}[:：]\s*(-?[\d,]+)\s*円", text)
        if m and int(m.group(1).replace(",", "")) != actual:
            errors.append(
                f"ledger: 通算の{label} {m.group(1)}円 が行の合計 {actual:,}円 と合いません")
    m = re.search(r"回収率[:：]\s*([\d.]+)\s*%", text)
    if m and total_invest:
        expected = round(total_return / total_invest * 100, 1)
        if abs(float(m.group(1)) - expected) > 0.05 and abs(float(m.group(1)) - round(expected)) > 0.05:
            errors.append(f"ledger: 通算の回収率 {m.group(1)}% が計算値 {expected}% と合いません")


def check_article(path):
    text = path.read_text(encoding="utf-8")
    m = re.search(r"^##\s*買い目\s*$", text, re.M)
    if not m:
        return
    section = text[m.end():]
    next_h2 = re.search(r"^##\s", section, re.M)
    if next_h2:
        section = section[:next_h2.start()]
    amounts = [int(x.replace(",", "")) for x in re.findall(r"金額[:：]\s*([\d,]+)\s*円", section)]
    total_m = re.search(r"合計[:：]\s*([\d,]+)\s*円", section)
    if not amounts:
        errors.append(f"{path.name}: 買い目節に「金額：N円」の行がありません")
        return
    if total_m is None:
        errors.append(f"{path.name}: 買い目節に「合計：N円」の行がありません")
        return
    total = int(total_m.group(1).replace(",", ""))
    if sum(amounts) != total:
        errors.append(
            f"{path.name}: 買い目の金額の合計 {sum(amounts):,}円 が合計欄 {total:,}円 と合いません")
    if total > LIMIT:
        errors.append(f"{path.name}: 買い目合計 {total:,}円 が上限 {LIMIT:,}円 を超えています")


def main():
    check_ledger(ROOT / "ledger.md")
    races = ROOT / "content" / "races"
    if races.exists():
        for article in sorted(races.glob("*.md")):
            check_article(article)
    if errors:
        print("金額の検査: 不合格")
        for e in errors:
            print(f"  - {e}")
        return 1
    print("金額の検査: 合格")
    return 0


if __name__ == "__main__":
    sys.exit(main())
