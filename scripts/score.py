#!/usr/bin/env python3
"""2つの AI の成績を、同じ計算で比べる。

記事（content/races/*.md）の印と結果、ledger.md の収支表だけから計算する。AI は計算しない。
印の付け方や買い目の形は AI ごとに自由で、ここで共通にするのは採点だけ。

- ◎：勝率、3着内率、単勝と複勝を100円ずつ買ったことにした回収率
- 上位3頭：印を ◎○▲ の順に並べた先頭の3頭の3着内率（○が空席なら▲が繰り上がる）
- 買い目：ledger.md の購入額と払戻額
- 基準：1番人気の単勝と複勝を、同じ100円ずつ買ったことにした成績

印は、発走時点のもの（取り消し線 ~~…~~ の中は数えない）を使う。
結果が出ていない記事は飛ばす。結果が読めない記事があれば、計算せずに不合格で終わる。

使い方:
  python3 scripts/score.py            計算して表示する
  python3 scripts/score.py --write    comparison.md に書く
"""
import re
import sys
from pathlib import Path

AIS = ("Muse", "Claude")
BASE = "1番人気"
CIRCLED = {chr(0x2460 + i): str(i + 1) for i in range(18)}


class ScoreError(Exception):
    pass


def section(text, level, title):
    """見出しの本文。次の同じか上の階層の見出しまで。無ければ None。"""
    m = re.search(rf"^{'#' * level} {re.escape(title)}\s*$", text, re.M)
    if not m:
        return None
    rest = text[m.end():]
    end = re.search(rf"^#{{1,{level}}} ", rest, re.M)
    return rest[:end.start()] if end else rest


def marks(text, ai):
    """発走時点の印。[(印, 馬番)] を、表の順のまま返す。"""
    body = section(text, 2, f"{ai} の予想")
    table = section(body or "", 3, "印") or ""
    found = []
    for line in table.splitlines():
        cells = [c.strip() for c in re.sub(r"~~.*?~~", "", line).strip().strip("|").split("|")]
        if len(cells) >= 2 and cells[0] in ("◎", "○", "▲", "△", "☆", "注") and cells[1].isdigit():
            found.append((cells[0], int(cells[1])))
    return found


def top3(mark_list):
    """◎○▲ の順に並べた先頭の3頭の馬番。"""
    return [n for m in "◎○▲" for k, n in mark_list if k == m][:3]


def finishers(result):
    """1〜3着の {馬番: (着順, 人気)}。同着があれば3頭より多い。"""
    m = re.search(r"着順[:：](.*)", result)
    if not m:
        raise ScoreError("「着順」の行がありません")
    # 4着以下が同じ行に続いていてもよい
    found = re.findall(r"([123])着\s*(\d+)\s*([^、（]*)（(\d+)番人気", m.group(1))
    out = {int(n): (int(p), int(pop)) for p, n, _, pop in found}
    if len(out) < 3:
        raise ScoreError("1〜3着の馬番と人気が読めません（「1着 13 馬名（2番人気）、2着 …」の形で書く）")
    return out


def payouts(result, kind):
    """単勝か複勝の払戻 {馬番: 100円あたりの円}。表と、1行にまとめた書き方の両方を読む。"""
    for ch, n in CIRCLED.items():
        result = result.replace(ch, n)
    row = re.search(rf"^\|\s*{kind}\s*\|([^|]*)\|([^|]*)\|", result, re.M)
    if row:
        horses = re.findall(r"\d+", row.group(1))
        yen = [y.replace(",", "") for y in re.findall(r"([\d,]+)\s*円", row.group(2))]
    else:
        line = re.search(rf"{kind}\s*((?:\d+(?:\s+|[:：])[\d,]+円[／/・\s]*)+)", result)
        pairs = re.findall(r"(\d+)(?:\s+|[:：])([\d,]+)円", line.group(1)) if line else []
        horses, yen = [p[0] for p in pairs], [p[1].replace(",", "") for p in pairs]
    if not horses or len(horses) != len(yen):
        raise ScoreError(f"{kind}の払戻が読めません")
    return {int(h): int(y) for h, y in zip(horses, yen)}


def ledger_rows(text, ai):
    """{日付: (購入額, 払戻額)}"""
    body = section(text, 2, ai) or ""
    out = {}
    for line in body.splitlines():
        c = [x.strip().replace(",", "") for x in line.strip().strip("|").split("|")]
        if len(c) >= 5 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", c[0]) and c[3].isdigit() and c[4].isdigit():
            out[c[0]] = (int(c[3]), int(c[4]))
    return out


def read_race(path):
    """1レースの採点の材料。結果が出ていなければ None。"""
    text = path.read_text(encoding="utf-8")
    result = section(text, 2, "結果")
    if result is None or "着順" not in result:
        return None
    try:
        fin, win, place = finishers(result), payouts(result, "単勝"), payouts(result, "複勝")
        picks = {}
        for ai in AIS:
            t = top3(marks(text, ai))
            if not t:
                raise ScoreError(f"{ai} の ◎○▲ が読めません")
            picks[ai] = t
    except ScoreError as e:
        raise ScoreError(f"{path.name}: {e}") from None
    title = re.search(r'^title:\s*"?(.*?)"?\s*$', text, re.M)
    name = re.sub(r"\s*予想$", "", title.group(1)) if title else path.stem[11:]
    # 1番人気が3着までにいなければ、馬番が分からなくても外れと決まる
    favorite = [n for n, (_, pop) in fin.items() if pop == 1]
    return {"date": path.name[:10], "name": name, "fin": fin, "win": win, "place": place,
            "picks": {**picks, BASE: favorite}}


def summarize(races, ledger):
    """[{who, n, win, place, win_yen, place_yen, top3, top3_n, invest, back}]"""
    out = []
    for who in (*AIS, BASE):
        s = dict(who=who, n=len(races), win=0, place=0, win_yen=0, place_yen=0,
                 top3=0, top3_n=0, invest=0, back=0)
        for r in races:
            t = r["picks"][who]
            if t:
                s["win"] += t[0] in r["win"]
                s["place"] += t[0] in r["fin"]
                s["win_yen"] += r["win"].get(t[0], 0)
                s["place_yen"] += r["place"].get(t[0], 0)
            if who != BASE:
                s["top3"] += sum(n in r["fin"] for n in t)
                s["top3_n"] += len(t)
                invest, back = ledger[who].get(r["date"], (0, 0))
                s["invest"] += invest
                s["back"] += back
        out.append(s)
    return out


def pct(a, b):
    return f"{100 * a / b:.0f}%" if b else "—"


def table(rows):
    lines = ["| 予想 | ◎の勝ち | ◎の3着内 | ◎の単勝回収率 | ◎の複勝回収率 | 上位3頭の3着内 | 買い目の回収率 |",
             "|---|---|---|---|---|---|---|"]
    for s in rows:
        n = s["n"]
        lines.append(
            f"| {s['who']} | {s['win']}/{n}（{pct(s['win'], n)}） | {s['place']}/{n}（{pct(s['place'], n)}） "
            f"| {pct(s['win_yen'], 100 * n)} | {pct(s['place_yen'], 100 * n)} "
            f"| {str(s['top3']) + '/' + str(s['top3_n']) + '（' + pct(s['top3'], s['top3_n']) + '）' if s['top3_n'] else '—'} "
            f"| {pct(s['back'], s['invest'])} |")
    return "\n".join(lines)


def render(races, ledger):
    parts = ["# 2つの AI の成績の比較", "",
             "`python3 scripts/score.py --write` で作るファイル。手で書き換えない。", "",
             "- 印の付け方、買い目の形、改善の進め方は AI ごとに自由。共通にしているのは、この採点だけ",
             "- 比べているのは、モデルそのものではなく「モデルと、そのモデルが自分で直してきた方法」の組",
             "- ◎の回収率は、◎の単勝と複勝を毎回100円ずつ買ったことにした計算",
             "- 上位3頭は、印を ◎○▲ の順に並べた先頭の3頭",
             "- 「1番人気」は、印の代わりに1番人気を選び続けた場合。どちらの AI にとっても、まず越えるべき基準",
             "- レース数が少ないうちは、差の多くが偶然による", ""]
    for year in sorted({r["date"][:4] for r in races}, reverse=True):
        sub = [r for r in races if r["date"].startswith(year)]
        parts += [f"## {year}年（{len(sub)}レース）", "", table(summarize(sub, ledger)), "",
                  "| 日付 | レース | Muse の◎ | Claude の◎ | 1番人気 |", "|---|---|---|---|---|"]
        for r in sub:
            cell = [f"{r['fin'][t[0]][0]}着" if t and t[0] in r["fin"] else "4着以下"
                    for t in (r["picks"][w] for w in (*AIS, BASE))]
            parts.append(f"| {r['date']} | {r['name']} | " + " | ".join(cell) + " |")
        parts.append("")
    return "\n".join(parts)


def main(argv):
    root = Path(__file__).resolve().parent.parent
    try:
        races = [r for p in sorted((root / "content/races").glob("[0-9]*.md")) if (r := read_race(p))]
    except ScoreError as e:
        print(f"不合格: {e}")
        return 1
    text = (root / "ledger.md").read_text(encoding="utf-8")
    ledger = {ai: ledger_rows(text, ai) for ai in AIS}
    for ai in AIS:
        for r in races:
            if r["date"] not in ledger[ai]:
                print(f"不合格: ledger.md の {ai} の表に {r['date']} の行がありません")
                return 1
    out = render(races, ledger)
    if "--write" in argv:
        (root / "comparison.md").write_text(out, encoding="utf-8")
        print(f"comparison.md に書きました（{len(races)}レース）")
    else:
        print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
