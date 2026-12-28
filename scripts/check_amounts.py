#!/usr/bin/env python3
"""金額の検査（design-decisions 4.3）。

- ledger.md（リポジトリ直下が正本）。表は AI ごと（`## Muse` と `## Claude`）に分かれ、
  次の確かめは表ごとに行う。行が0件の表は合格:
  - 各行の収支が「払戻 - 購入額」と一致すること
  - 1レースの購入額が 10,000 円を超えていないこと
  - 「通算」節の合計・収支・回収率が、行の合計と一致すること（通算の記載がある場合）
- 記事（content/races/*.md）:
  - 「## Muse の予想」「## Claude の予想」の節があり、それぞれに「### 買い目」が1つあること
  - 買い目の「金額：N円」の合計が「合計：N円」と一致し、AI ごとの合計が 10,000 円以下であること
    （「買い目：未着」と書いた節は飛ばす）
    （見送りは、「見送り」で始まる行と「合計：0円」を書く。候補の買い目は取り消し線で残す）
  - 取り消し線（~~…~~）の中は、発走前に変えた元の記述なので数えない
  - 「買い目」を含む見出しが、AI 節の中の「### 買い目」以外に無いこと
  - 「## 結果」「## 2つの予想の違い」の節があること
  - レース後（「## 結果」が「（発走前）」でない）の記事は、AI ごとの合計が、
    ledger.md のその AI の表で、記事のファイル名と同じ日付の行の購入額と一致すること

使い方: python3 scripts/check_amounts.py [リポジトリのルート]
終了コード: 0=合格, 1=不合格
"""
import re
import sys
from pathlib import Path

LIMIT = 10000
AIS = ("Muse", "Claude")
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


def h2_sections(text):
    """`## 見出し` ごとに本文を分ける（`###` 以下は本文に含める）。見出し → 本文。"""
    sections = {}
    matches = list(re.finditer(r"^##(?!#)\s*(.+?)\s*$", text, re.M))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        sections[m.group(1)] = text[m.end():end]
    return sections


def parse_table(body):
    """表の見出し行（購入額と払戻を含む）とデータ行を読む。

    戻り値: (見出し行があったか, 行の辞書のリスト, 読めなかった行のリスト)。
    行の辞書は date, label, invest, ret, profit, cum（読めない値は None）。
    """
    header = None
    rows = []
    bad = []
    for line in body.splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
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
        cum_key = next((k for k in d if "累計" in k), None)
        invest = num(d.get(invest_key, ""))
        ret = num(d.get(return_key, ""))
        if invest is None or ret is None:
            # 行はあるのに購入額か払戻額が読めない。素通りさせない
            bad.append(line.strip())
            continue
        rows.append({
            "date": cells[0],
            "label": cells[1] if len(cells) > 1 else f"行{len(rows) + 1}",
            "invest": invest,
            "ret": ret,
            "profit": num(d.get(profit_key, "")) if profit_key else None,
            "cum": num(d.get(cum_key, "")) if cum_key else None,
        })
    return header is not None, rows, bad


def ledger_rows(path):
    """AI 名 → その AI の表の行（parse_table の行の辞書）。節が無い AI は含めない。"""
    sections = h2_sections(path.read_text(encoding="utf-8"))
    return {ai: parse_table(sections[ai])[1] for ai in AIS if ai in sections}


def check_ledger(path):
    if not path.exists():
        errors.append(f"ledger.md がありません: {path}")
        return
    sections = h2_sections(path.read_text(encoding="utf-8"))
    for ai in AIS:
        if ai not in sections:
            errors.append(f"ledger: 「## {ai}」の節がありません")
            continue
        check_ledger_section(ai, sections[ai])


def check_ledger_section(ai, body):
    has_header, rows, bad = parse_table(body)
    if not has_header:
        errors.append(f"ledger: {ai} の表の見出し行（購入額・払戻額）が読めません")
        return
    for line in bad:
        errors.append(f"ledger: {ai} の表に、購入額か払戻額を数字として読めない行があります: {line}")
    total_invest = 0
    total_return = 0
    for r in rows:
        label = f"{ai} の {r['label']}"
        invest, ret = r["invest"], r["ret"]
        if invest > LIMIT:
            errors.append(f"ledger: {label} の購入額 {invest:,}円 が上限 {LIMIT:,}円 を超えています")
        if r["profit"] is not None and r["profit"] != ret - invest:
            errors.append(
                f"ledger: {label} の収支 {r['profit']:,}円 が計算値 {ret - invest:,}円 と合いません")
        total_invest += invest
        total_return += ret
        if r["cum"] is not None and r["cum"] != total_return - total_invest:
            errors.append(
                f"ledger: {label} の累計収支 {r['cum']:,}円 が計算値 {total_return - total_invest:,}円 と合いません")
    for label, actual in (("購入額合計", total_invest), ("払戻額合計", total_return),
                          ("収支", total_return - total_invest)):
        m = re.search(rf"{label}[:：]\s*(-?[\d,]+)\s*円", body)
        if m and int(m.group(1).replace(",", "")) != actual:
            errors.append(
                f"ledger: {ai} の通算の{label} {m.group(1)}円 が行の合計 {actual:,}円 と合いません")
    m = re.search(r"回収率[:：]\s*([\d.]+)\s*%", body)
    if m and total_invest:
        expected = round(total_return / total_invest * 100, 1)
        if abs(float(m.group(1)) - expected) > 0.05 and abs(float(m.group(1)) - round(expected)) > 0.05:
            errors.append(f"ledger: {ai} の通算の回収率 {m.group(1)}% が計算値 {expected}% と合いません")


PENDING_BETS = "買い目：未着"
PRE_RACE = "（発走前）"
RESULT = "結果"
DIFF = "2つの予想の違い"
BETS_H3 = re.compile(r"^###(?!#)\s*買い目\s*$", re.M)


def h3_sections(body):
    """`### 見出し` ごとに本文を分ける。見出し → 本文。"""
    sections = {}
    matches = list(re.finditer(r"^###(?!#)\s*(.+?)\s*$", body, re.M))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
        sections[m.group(1)] = body[m.end():end]
    return sections


def ai_sections(text):
    """AI 名 → `## <AI> の予想` 節の本文。節が無い AI は含めない。"""
    h2 = h2_sections(text)
    return {ai: h2[f"{ai} の予想"] for ai in AIS if f"{ai} の予想" in h2}


AMOUNT = re.compile(r"金額[:：]\s*([\d,]+)\s*円")


def is_pending(bets):
    """未着とみなすのは、「買い目：未着」があり、金額の行が1つも無いときだけ。
    テンプレートの注記にも「買い目：未着」の文字列があるため、金額の行があれば未着ではない。"""
    return PENDING_BETS in bets and not AMOUNT.search(bets)


def bet_total(section):
    """AI 節の買い目の「合計」。未着や読めないときは None。"""
    bets = h3_sections(section).get("買い目")
    if bets is None or is_pending(bets):
        return None
    m = re.search(r"合計[:：]\s*([\d,]+)\s*円", bets)
    return int(m.group(1).replace(",", "")) if m else None


def is_pre_race(text):
    """`## 結果` の中身が「（発走前）」だけなら発走前。"""
    return h2_sections(text).get(RESULT, "").strip() == PRE_RACE


def strip_front_matter(text):
    """先頭の `---` で囲まれた front matter を除く（YAML コメントの `#` を見出しと数えないため）。"""
    m = re.match(r"---\n.*?\n---\n", text, re.S)
    return text[m.end():] if m else text


def strip_strikethrough(text):
    """取り消し線の中を除く。発走前に買い目を変えると、元の金額が `~~700円~~ 500円` の形で残る。"""
    return re.sub(r"~~[^~\n]*~~[ \t]*", "", text)


def check_article(path, ledger):
    text = strip_strikethrough(strip_front_matter(path.read_text(encoding="utf-8")))
    h2 = h2_sections(text)
    sections = ai_sections(text)
    inside = 0
    for ai in AIS:
        if ai not in sections:
            errors.append(f"{path.name}: 「## {ai} の予想」の節がありません")
            continue
        n = len(BETS_H3.findall(sections[ai]))
        inside += n
        if n != 1:
            errors.append(f"{path.name}: {ai} の節に「### 買い目」がちょうど1つありません（{n}個）")
            continue
        check_bets(path, ai, h3_sections(sections[ai])["買い目"])
    # 「買い目」を含む見出しは、AI 節の中の「### 買い目」だけ。ほかは素通りさせない
    bet_headings = re.findall(r"^#{1,6}[^\n]*買い目[^\n]*$", text, re.M)
    if len(bet_headings) != inside:
        errors.append(f"{path.name}: AI の節の外に「買い目」を含む見出しがあります: {bet_headings}")
    for name in (RESULT, DIFF):
        if name not in h2:
            errors.append(f"{path.name}: 「## {name}」の節がありません")
    if not is_pre_race(text):
        check_against_ledger(path, sections, ledger)


def check_against_ledger(path, sections, ledger):
    """レース後の記事の AI ごとの合計を、収支表の同じ日付の行の購入額と突き合わせる。"""
    date = path.name[:10]
    for ai, section in sections.items():
        total = bet_total(section)
        if total is None:
            continue
        rows = [r for r in ledger.get(ai, []) if r["date"] == date]
        if not rows:
            errors.append(f"{path.name}: レース後の記事ですが、収支表の {ai} の表に {date} の行がありません"
                          "（結果と収支の行は同じ PR で入れる）")
        elif rows[0]["invest"] != total:
            errors.append(f"{path.name}: {ai} の買い目合計 {total:,}円 が、"
                          f"収支表の {date} の購入額 {rows[0]['invest']:,}円 と合いません")


def check_bets(path, ai, bets):
    if is_pending(bets):
        return
    amounts = [int(x.replace(",", "")) for x in AMOUNT.findall(bets)]
    total_m = re.search(r"合計[:：]\s*([\d,]+)\s*円", bets)
    # 買い目を見送った回。「見送り」で始まる行と「合計：0円」の両方があるときだけ通す
    if not amounts and total_m and total_m.group(1) == "0" and re.search(r"^見送り", bets, re.M):
        return
    if not amounts:
        errors.append(f"{path.name}: {ai} の買い目に「金額：N円」の行がありません（届く前なら「{PENDING_BETS}」と書く）")
        return
    if total_m is None:
        errors.append(f"{path.name}: {ai} の買い目に「合計：N円」の行がありません")
        return
    total = int(total_m.group(1).replace(",", ""))
    if sum(amounts) != total:
        errors.append(
            f"{path.name}: {ai} の買い目の金額の合計 {sum(amounts):,}円 が合計欄 {total:,}円 と合いません")
    if total > LIMIT:
        errors.append(f"{path.name}: {ai} の買い目合計 {total:,}円 が上限 {LIMIT:,}円 を超えています")


def main():
    ledger_path = ROOT / "ledger.md"
    check_ledger(ledger_path)
    ledger = ledger_rows(ledger_path) if ledger_path.exists() else {}
    races = ROOT / "content" / "races"
    if races.exists():
        for article in sorted(races.glob("*.md")):
            # 一覧ページ _index.md だけは記事ではない。ほかの _ で始まる名前は外さない（検査の抜け道になる）
            if article.name != "_index.md":
                check_article(article, ledger)
    if errors:
        print("金額の検査: 不合格")
        for e in errors:
            print(f"  - {e}")
        return 1
    print("金額の検査: 合格")
    return 0


if __name__ == "__main__":
    sys.exit(main())
