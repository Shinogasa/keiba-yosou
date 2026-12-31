#!/usr/bin/env python3
"""Claude の確率の計算と採点。計算は必ずこれで行い、頭の中や文章の中でしない。

  python3 ai/claude/score.py friday <データ>/<レースの名前>.csv   点数 → 自分の勝率（金曜）
  python3 ai/claude/score.py day    <データ>/<レースの名前>.csv <オッズの時刻> <発走時刻>
                                                                 オッズと混ぜる → 期待値と、腕試しの単勝（当日）。時刻は HH:MM
  python3 ai/claude/score.py report <データ>                        そのディレクトリの全レースの採点（レース後）

<データ> は、レースごとの CSV を置くデータのディレクトリ。保管庫にあり、場所は指示書に書いてある。
名前が practice のディレクトリは練習とみなし、本番のレース数に数えない。

CSV の列: COLUMNS のとおり（古い CSV に無い列は、空として読む）
AI が書くのは no,name,mark,rank,ability,form,fit,condition,pos,pace,train,ground,odds,finish,corner,odds_final だけ。
ほかはこのプログラムが書く。
rank は印の順（◎=1、○=2、…）。pace,train,ground は読みの点で、印の順にだけ使い、p_own には入れない。
pos は発走前に書く位置の読み（逃げ・先行・差し）。corner は、実際の最初のコーナーの順番（数字）。
odds は判定のときの単勝オッズで、空の馬は、当日は取消・除外として扱う。odds_final は確定した単勝オッズ。
finish は着順の数字。数字でないときは「取消」「除外」「中止」「失格」、着順を確かめられなければ「?」。
"""
import csv
import math
import re
import sys
from datetime import datetime, timedelta, timezone
from itertools import permutations, product
from pathlib import Path

HERE = Path(__file__).resolve().parent
COLUMNS = ("no,name,mark,rank,ability,form,fit,condition,pos,pace,train,ground,p_own,odds,p_market,p_final,ev,p_place,"
           "finish,corner,odds_final").split(",")
LATER = {"pos", "corner", "odds_final"}  # 2027-3 で足した列。無い CSV もそのまま読む

# 決まりの数字。変えるときは rules.md と hypotheses.md にも書く（一度に1つだけ）
SCALE = 0.4        # 点数の差を勝率の差に直す強さ
OWN_WEIGHT = 0.2   # 自分の勝率を混ぜる割合。残りはオッズの確率
MIN_EV = 1.0       # 腕試しの単勝にする期待値の下限（印を付けた馬の中から選ぶ）
MAX_ODDS = 30.0    # これより人気のない馬は買わない
RANGE = {"ability": (0, 5), "form": (0, 3), "fit": (0, 2), "condition": (-1, 0)}
READING = {"pace": (-1, 1), "train": (0, 1), "ground": (-1, 1)}
REVIEW_EVERY = 12  # 何レースごとに見直すか
JUDGE_Z = 1.64     # 差の平均が、ばらつきの何倍を超えたら「はっきり」と言うか
ODDS_MINUTES = 70  # 発走の何分前より古いオッズを使わないか
POSITIONS = ("逃げ", "先行", "差し")
NOT_RUN = ("取消", "除外")
FINISH_WORDS = (*NOT_RUN, "中止", "失格", "?")
JST = timezone(timedelta(hours=9))


def load(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        sys.exit(f"不合格: {path} に行がありません")
    missing = [c for c in COLUMNS if c not in rows[0] and c not in LATER]
    if missing:
        sys.exit(f"不合格: 列がありません: {missing}")
    if len({r["no"] for r in rows}) != len(rows):
        sys.exit("不合格: 馬番が重なっています")
    rows = [{c: (r.get(c) or "").strip() for c in COLUMNS} for r in rows]
    for r in rows:
        if r["finish"] and not r["finish"].isdigit() and r["finish"] not in FINISH_WORDS:
            sys.exit(f"不合格: {r['no']} {r['name']} の finish は、数字か {'・'.join(FINISH_WORDS)} で書く")
        if r["corner"] and not r["corner"].isdigit():
            sys.exit(f"不合格: {r['no']} {r['name']} の corner は数字で書く")
        if r["pos"] and r["pos"] not in POSITIONS:
            sys.exit(f"不合格: {r['no']} {r['name']} の pos は、{'・'.join(POSITIONS)} で書く")
    return rows


def now():
    return datetime.now(JST)


def race_start(path, start):
    """発走の日時。ふだんは HH:MM で、日付はファイル名から取る。代わりの日に行うときだけ「YYYY-MM-DD HH:MM」と書く。"""
    if re.fullmatch(r"\d{1,2}:\d{2}", start):
        start = f"{Path(path).stem[:10]} {start}"
    try:
        return datetime.strptime(start, "%Y-%m-%d %H:%M").replace(tzinfo=JST)
    except ValueError:
        sys.exit(f"不合格: 発走時刻は HH:MM（代わりの日なら YYYY-MM-DD HH:MM）で書く（{start}）")


def odds_problem(as_of, start):
    """使えないオッズなら理由。使えるなら None。as_of は YYYY-MM-DD HH:MM。"""
    try:
        at = datetime.strptime(as_of.strip(), "%Y-%m-%d %H:%M").replace(tzinfo=JST)
    except ValueError:
        sys.exit(f"不合格: オッズの時刻は YYYY-MM-DD HH:MM で書く（{as_of}）")
    if at < start - timedelta(minutes=ODDS_MINUTES):
        return f"発走の{ODDS_MINUTES}分前より古い"
    if at >= start:
        return "発走後のオッズ"
    return None


def check_open(path, start):
    """判定は、発走前に1回だけ。もう決まっているか、発走後なら止める。"""
    bets = Path(path).with_name(f"{Path(path).stem}_bets.csv")
    if bets.exists():
        sys.exit(f"止める: 判定は済んでいます（{bets.name} がある）。買い目を作り直さない")
    if now() >= start and Path(path).resolve().parent.name != "practice":
        sys.exit("止める: 発走時刻を過ぎています。買い目は「見送り（間に合わず）」にする")


def save(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def normalize(values):
    total = sum(values)
    return [v / total for v in values]


def points(rows, columns=RANGE):
    out = []
    for r in rows:
        total = 0.0
        for key, (low, high) in columns.items():
            try:
                v = float(r[key])
            except ValueError:
                sys.exit(f"不合格: {r['no']} {r['name']} の {key} が数字ではありません")
            if not low <= v <= high:
                sys.exit(f"不合格: {r['no']} {r['name']} の {key} は {low}〜{high} で書く")
            total += v
        out.append(total)
    return out


def readings(rows):
    """展開・調教・馬場の読み。3つを足して、−1〜+1 に丸める。"""
    return [max(-1.0, min(1.0, v)) for v in points(rows, READING)]


def own_probabilities(rows, reading=False):
    """点数から出した自分の勝率。reading=True は、読みを足したときの勝率（比べるためだけに使う）。"""
    add = readings(rows) if reading else [0.0] * len(rows)
    return normalize([math.exp(SCALE * (p + a)) for p, a in zip(points(rows), add)])


def place_probabilities(p):
    """勝率から3着以内の確率を出す（Harville の式）。人気馬をやや高めに出す癖がある。"""
    n = len(p)
    out = list(p)
    for a in range(n):
        for b in range(n):
            if b == a:
                continue
            ab = p[a] * p[b] / (1 - p[a])
            out[b] += ab
            for c in range(n):
                if c not in (a, b) and 1 - p[a] - p[b] > 1e-12:
                    out[c] += ab * p[c] / (1 - p[a] - p[b])
    return out


def friday(path):
    rows = load(path)
    for r, p in zip(rows, own_probabilities(rows)):
        r["p_own"] = f"{p:.4f}"
    save(path, rows)
    print("点数＋読みの高い順。この順に印と rank を付ける（同点は人気が上の馬を先に。◎の決まりは rules.md）")
    table = zip(rows, points(rows), readings(rows))
    for r, p, a in sorted(table, key=lambda t: -(t[1] + t[2])):
        print(f"{r['no']:>3} {r['name']}  {p + a:.0f}点（点数{p:.0f}、読み{a:+.0f}）  勝率 {100 * float(r['p_own']):.1f}%  "
              f"いまの印：{r['mark'] or 'なし'}")


def day(path, as_of, start):
    begin = race_start(path, start)
    check_open(path, begin)
    problem = odds_problem(f"{begin:%Y-%m-%d} {as_of}", begin)
    if problem:
        sys.exit(f"不合格: 単勝のオッズ（{as_of}）は使えません：{problem}")
    rows = load(path)
    if any(not r["p_own"] for r in rows):
        sys.exit("不合格: p_own が空です。先に friday を実行してください")
    run = [r for r in rows if r["odds"].strip()]
    if len(run) < 5:
        sys.exit("不合格: オッズのある馬が5頭未満です")
    if [r["mark"] for r in run].count("◎") != 1:
        sys.exit("不合格: 走る馬の中に ◎ がちょうど1頭必要です（◎が取消なら、rules.md のとおりに印を繰り上げる）")
    for r in rows:
        r["p_market"] = r["p_final"] = r["ev"] = r["p_place"] = ""
    odds = [float(r["odds"]) for r in run]
    market = normalize([1 / o for o in odds])
    own = normalize([float(r["p_own"]) for r in run])
    final = [(1 - OWN_WEIGHT) * m + OWN_WEIGHT * o for m, o in zip(market, own)]
    for r, m, f, o, pl in zip(run, market, final, odds, place_probabilities(final)):
        r.update(p_market=f"{m:.4f}", p_final=f"{f:.4f}", ev=f"{f * o:.3f}", p_place=f"{pl:.4f}")
    save(path, rows)
    print("馬番 馬名  印  オッズ  オッズの確率  自分  混ぜた後  期待値  3着以内")
    for r, o in zip(run, own):
        print(f"{r['no']:>3} {r['name']}  {r['mark'] or '・'}  {r['odds']}倍  {100 * float(r['p_market']):.1f}%  "
              f"{100 * o:.1f}%  {100 * float(r['p_final']):.1f}%  {100 * float(r['ev']):.0f}%  "
              f"{100 * float(r['p_place']):.0f}%")
    out = [f"{r['no']} {r['name']}" for r in rows if r not in run]
    if out:
        print("オッズが無い馬（取消・除外か確かめる）：" + "、".join(out))
    best = max((r for r in run if r["mark"] and float(r["odds"]) <= MAX_ODDS), key=lambda r: float(r["ev"]),
               default=None)
    if best is None:
        print("\n腕試し：見送り（印を付けた馬がどれも人気薄）")
        return
    ev = float(best["ev"])
    if ev >= MIN_EV:
        print(f"\n腕試し：単勝 {best['no']} {best['name']} 100円（期待値 {100 * ev:.0f}%）")
    else:
        print(f"\n腕試し：見送り（いちばん高い単勝 {best['no']} {best['name']} でも期待値 {100 * ev:.0f}%）")


def top3_orders(run):
    """1〜3着の馬番の並び。同着があれば、ありうる並びを全部返す。3着までそろっていなければ空。"""
    groups = {}
    for r in run:
        if r["finish"].isdigit():
            groups.setdefault(int(r["finish"]), []).append(r["no"])
    orders, count = [[]], 0
    for place in sorted(groups):
        if count >= 3:
            break
        if place != count + 1:
            return []
        orders = [a + list(b) for a, b in product(orders, permutations(groups[place]))]
        count += len(groups[place])
    return sorted({tuple(o[:3]) for o in orders}) if count >= 3 else []


def order_loss(p, orders):
    """1〜3着の並びに付けていた確率の外れ具合（小さいほど正確）。勝つ確率から、残った馬の中で順に選ばれるとみなす。"""
    total = 0.0
    for order in orders:
        rest = 1.0
        for no in order:
            total -= math.log(max(p[no], 1e-6) / max(rest, 1e-6))
            rest -= p[no]
    return total / len(orders)


def position_rate(rows):
    """位置の読みの当たり率。読みで前後を分けた2頭のうち、実際もその順だった割合。当て推量なら5割。"""
    known = [(POSITIONS.index(r["pos"]), int(r["corner"])) for r in rows if r["pos"] and r["corner"]]
    pairs = [(a, b) for i, a in enumerate(known) for b in known[i + 1:] if a[0] != b[0] and a[1] != b[1]]
    return sum((a[0] < b[0]) == (a[1] < b[1]) for a, b in pairs) / len(pairs) if pairs else None


def judge(diffs):
    """差（プラスが良い）の並びから、3つのどれかを返す。レース数が足りなければ、いつも「まだ分からない」。"""
    n = len(diffs)
    if n < REVIEW_EVERY:
        return "まだ分からない"
    mean = sum(diffs) / n
    se = math.sqrt(sum((d - mean) ** 2 for d in diffs) / (n - 1) / n)
    if se == 0 or abs(mean) <= JUDGE_Z * se:
        return "まだ分からない"
    return "はっきり良い" if mean > 0 else "はっきり悪い"


def score_race(rows):
    """1レースの採点。結果か当日の計算が無ければ None。"""
    run = [r for r in rows if r["p_final"] and r["finish"] not in NOT_RUN]
    won = [r for r in run if r["finish"].strip() == "1"]
    if not run or not won:
        return None
    own = dict(zip((r["no"] for r in run), normalize([float(r["p_own"]) for r in run])))
    read = dict(zip((r["no"] for r in run), own_probabilities(run, reading=True)))
    out, orders = {"order": {}}, top3_orders(run)
    views = {"オッズ": {r["no"]: float(r["p_market"]) for r in run}, "自分": own, "自分＋読み": read,
             "混ぜた後": {r["no"]: float(r["p_final"]) for r in run}}
    if all(r["odds_final"] for r in run):
        views["確定オッズ"] = {r["no"]: 1 / float(r["odds_final"]) for r in run}
    for key, p in views.items():
        p = dict(zip(p, normalize(p.values())))
        out[key] = sum(-math.log(max(p[r["no"]], 1e-6)) for r in won) / len(won)
        if orders:
            out["order"][key] = order_loss(p, orders)
    out["position"] = position_rate(run)
    out["blank"] = [r["no"] for r in rows if not r["finish"]]
    order = {"◎": 0, "○": 1, "▲": 2}
    top = sorted((r for r in run if r["mark"] in order), key=lambda r: order[r["mark"]])[:3]
    out["place"] = [(float(r["p_place"]), r["finish"].strip() in ("1", "2", "3")) for r in top]
    return out


def records(folder, pattern, keep=lambda path: True):
    """（データのディレクトリ, その中の CSV）。どちらかが無ければ止める（場所の間違いを「0レース」と読まないため）。"""
    folder = Path(folder)
    if not folder.is_dir():
        sys.exit(f"不合格: データのディレクトリがありません: {folder}")
    print(f"読んだ場所：{folder}")
    found = sorted(p for p in folder.glob(pattern) if keep(p))
    if not found:
        sys.exit(f"不合格: {folder} に {pattern} の記録がありません。場所を確かめてください")
    return folder, found


def report(folder):
    # _odds・_bets・_pay・_log は、レースの表ではないので飛ばす
    folder, paths = records(folder, "*.csv", lambda p: p.stem.count("_") == 1)
    practice = folder.resolve().name == "practice"
    done = []
    for path in paths:
        s = score_race(load(path))
        if s is None:
            print(f"未採点：{path.stem}（当日の計算か着順がまだ）")
        else:
            done.append((path.stem, s))
            if s["blank"]:
                print(f"着順が空の馬：{path.stem} の {'・'.join(s['blank'])}（確かめられなければ「?」、取消は「取消」と書く）")
    if not done:
        print("採点できるレースがありません")
        return
    keys = ("オッズ", "確定オッズ", "自分", "自分＋読み", "混ぜた後")

    def table(title, races):
        print(title + "\n| レース | " + " | ".join(keys) + " |\n|---|" + "---|" * len(keys))
        for name, s in races:
            print(f"| {name} | " + " | ".join(f"{s[k]:.3f}" if k in s else "—" for k in keys) + " |")
        if races:
            cells = [[s[k] for _, s in races if k in s] for k in keys]
            print(f"| 平均（{len(races)}レース） | " + " | ".join(
                f"{sum(c) / len(c):.3f}" if len(c) == len(races) else "—" for c in cells) + " |")

    ordered = [(name, s["order"]) for name, s in done if s["order"]]
    table("1〜3着の並びに付けていた確率の外れ具合（小さいほど正確。判定はこの表で行う）", ordered)
    table("\n参考：勝ち馬だけで見た外れ具合", done)

    def compare(better, base):
        return judge([s[base] - s[better] for _, s in ordered if base in s and better in s])

    print("\n判定（はっきり良い／はっきり悪い／まだ分からない）")
    print(f"  混ぜた後は、同じ時刻のオッズより：{compare('混ぜた後', 'オッズ')}")
    print(f"  混ぜた後は、確定オッズより：{compare('混ぜた後', '確定オッズ')}")
    print(f"  読みを足した勝率は、足さないより：{compare('自分＋読み', '自分')}")

    rates = [s["position"] for _, s in done if s["position"] is not None]
    if rates:
        print(f"\n位置の読み（前後の当たり率。当て推量は50%）：平均 {100 * sum(rates) / len(rates):.0f}%（{len(rates)}レース）、"
              f"当て推量より：{judge([x - 0.5 for x in rates])}")
    pairs = [x for _, s in done for x in s["place"]]
    if pairs:
        print(f"◎○▲の3着以内：見積もりの平均 {100 * sum(p for p, _ in pairs) / len(pairs):.0f}%、"
              f"実際 {100 * sum(h for _, h in pairs) / len(pairs):.0f}%（{len(pairs)}頭）")
    if practice:
        print(f"\n練習 {len(done)}レース。本番のレース数と見直しには数えない")
        return
    due = review_due(len(done), HERE)
    print(f"\n採点済み {len(done)}レース。" + (
        f"見直しの時期：続けて〈見直し〉の段を行い、{due} を作る" if due else "見直しはまだ。決まりは変えない"))


def review_due(count, folder):
    """まだ書いていない見直しのファイル名。無ければ None。レース数の区切りを過ぎても、書くまで出し続ける。"""
    for n in range(REVIEW_EVERY, count + 1, REVIEW_EVERY):
        if not (Path(folder) / f"review-after-{n:03d}.md").exists():
            return f"review-after-{n:03d}.md"
    return None


def main(argv):
    if len(argv) == 2 and argv[0] == "friday":
        friday(argv[1])
    elif len(argv) == 4 and argv[0] == "day":
        day(*argv[1:])
    elif len(argv) == 2 and argv[0] == "report":
        report(argv[1])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
