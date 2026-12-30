#!/usr/bin/env python3
"""記事と収支表に載せる買い目を組む。計算は必ずこれで行い、金額や組を手で変えない。

  python3 ai/claude/bet.py plan   <データ>/<レースの名前>.csv   型を決め、オッズを読む組を並べる
  python3 ai/claude/bet.py buy    <データ>/<レースの名前>.csv <発走時刻 HH:MM>
                                                                読んだオッズで買い目か見送りを決める。発走前に1回だけ
  python3 ai/claude/bet.py settle <データ>/<レースの名前>.csv   払戻とガミの有無を計算し、_log.csv に書く（レース後）
  python3 ai/claude/bet.py summary <データ>                        そのディレクトリの _log.csv を型ごとにまとめる（レース後と見直し）

<データ> は、レースごとの CSV を置くデータのディレクトリ。保管庫にあり、場所は指示書に書いてある。

使うファイル（同じディレクトリ）
  <レースの名前>.csv       no,name,mark,rank,odds,finish を使う。rank は印の順（◎=1、○=2、▲=3、…。印の無い馬は空）
  <レースの名前>_odds.csv  kind,combo,odds,as_of,source  複勝とワイドは幅の下限を書く。読めなかった組は行を作らない。
                           as_of は、ページにある更新の時刻（YYYY-MM-DD HH:MM）。発走の70分前より古い行は使わない
  <レースの名前>_bets.csv  kind,combo,stake,odds         buy が書く。このファイルがあれば、判定は済んでいる
  <レースの名前>_pay.csv   kind,combo,yen                確定した払戻（100円あたり）。レース後に書く
  combo は、馬番を小さい順に「-」でつなぐ（2-8-11）。馬単だけは着順に「>」でつなぐ（2>8）
  <レースの名前>_log.csv   1行。settle が書く列と、AI が書く列（*_pred、*_real）がある
  レースごとに分けるのは、前のレースの PR が未マージでも、次のレースと衝突しないようにするため

決まりの意味は rules.md の4。
"""
import csv
import math
import sys
from itertools import combinations
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from score import (JUDGE_Z, NOT_RUN, REVIEW_EVERY, check_open, normalize, odds_problem, place_probabilities,  # noqa: E402
                   race_start, records_dir)

# 決まりの数字。変えるときは rules.md と hypotheses.md にも書く（一度に1つだけ）
BUDGET = 5000       # 1レースの合計
SINGLE_BUDGET = 3000  # 買い目が1点だけのレースの合計（残りは買わない）
MIN_RETURN = 2.0    # 戻りの下限。どの1組が当たっても、見た時点のオッズで合計のこの倍以上が戻る（数字を書くのはここだけ）
SOLID = 0.50        # ◎の3着以内の見積もり（単勝オッズから）がこれ以上なら「堅い」
STRONG_WIN = 0.40   # ◎の勝つ見積もりがこれ以上なら、3連複より馬単を先に見る
LONG_ODDS = 10.0    # 単勝がこれ以上なら「人気薄」
MAX_ODDS = 30.0     # これより人気のない馬は、印があっても買い目に入れない
LIMITS = {"堅い・相手も人気": (("3連複", 4), ("馬単", 4)),
          "堅い・相手に人気薄": (("ワイド", 2), ("3連複", 4)),
          "混戦": (("ワイド", 3), ("複勝", 2))}
WIN_LIMIT = 3       # 組のオッズが1つも読めなかったときだけ、狙い馬の単勝をこの点数まで
LOG_COLUMNS = ("race,kind,points,stake,back,hits,gami,min_return,value,value_in3,value_expected,value_spread,"
               "lead_pred,lead_real,pace_pred,pace_real").split(",")


def read(path, need):
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    missing = [c for c in need if rows and c not in rows[0]]
    if not rows or missing:
        sys.exit(f"不合格: {path} が空か、列がありません: {missing}")
    return rows


def side(path, name):
    path = Path(path)
    return path.with_name(f"{path.stem}_{name}.csv")


class Race:
    def __init__(self, rows):
        run = [r for r in rows if r["odds"].strip()]
        if len(run) < 5:
            sys.exit("不合格: オッズのある馬が5頭未満です")
        self.name = {int(r["no"]): r["name"] for r in run}
        self.odds = {int(r["no"]): float(r["odds"]) for r in run}
        marked = [r for r in run if r["mark"].strip()]
        try:
            self.rank = {int(r["no"]): int(r["rank"]) for r in marked}
        except ValueError:
            sys.exit("不合格: 印のある馬の rank が数字ではありません")
        self.mark = {int(r["no"]): r["mark"].strip() for r in marked}
        order = sorted(self.rank, key=self.rank.get)
        if [self.rank[h] for h in order] != list(range(1, len(order) + 1)):
            sys.exit("不合格: rank は、走る印馬に 1 から順に、重ならないように付ける（取消が出たら詰める）")
        if not order or self.mark[order[0]] != "◎" or list(self.mark.values()).count("◎") != 1:
            sys.exit("不合格: rank 1 の馬に ◎ がちょうど1頭必要です")
        self.axis = order[0]
        nos = list(self.odds)
        market = normalize([1 / self.odds[h] for h in nos])
        self.p_win = dict(zip(nos, market))
        self.p_place = dict(zip(nos, place_probabilities(market)))
        self.popularity = {h: 1 + sum(o < self.odds[h] for o in self.odds.values()) for h in nos}
        self.usable = [h for h in order if self.odds[h] <= MAX_ODDS]
        # 狙い馬：見立て（印の順）が、オッズ（人気の順）より上の馬
        self.value = [h for h in self.usable if self.popularity[h] > self.rank[h]]
        self.long = [h for h in self.value if self.odds[h] >= LONG_ODDS]
        if self.p_place[self.axis] < SOLID:
            self.kind = "混戦"
        elif any(h != self.axis for h in self.long):
            self.kind = "堅い・相手に人気薄"
        else:
            self.kind = "堅い・相手も人気"

    def ordered(self, combos):
        """印の順の合計が小さい（見立てが上の）組から並べる。"""
        return sorted(combos, key=lambda c: (sum(self.rank[h] for h in c), sorted(self.rank[h] for h in c)))

    def candidates(self):
        """[(券種, 何点まで, [馬番の組])]。どの組にも狙い馬が1頭は入る。"""
        ax, use = self.axis, self.usable
        others = [h for h in use if h != ax]
        targets = {h for h in (self.long or self.value)}
        out = []
        for kind, limit in LIMITS[self.kind]:
            if self.kind == "混戦":
                pool = [(h,) for h in use] if kind == "複勝" else list(combinations(use, 2))
                pool = [c for c in pool if targets & set(c)]
            elif self.kind == "堅い・相手に人気薄":
                partners = targets - {ax}
                pool = [(ax, h) for h in others] if kind == "ワイド" else [(ax, *c) for c in combinations(others, 2)]
                pool = [c for c in pool if partners & set(c)]
            else:
                pool = [(ax, h) for h in others] if kind == "馬単" else [(ax, *c) for c in combinations(others, 2)]
                pool = [c for c in pool if set(self.value) & set(c)]
            if ax not in use and self.kind != "混戦":
                pool = []
            out.append((kind, limit, self.ordered(pool)))
        if self.kind == "堅い・相手も人気" and self.p_win[ax] >= STRONG_WIN:
            out.reverse()
        return out


def key(kind, combo):
    return ">".join(map(str, combo)) if kind == "馬単" else "-".join(map(str, sorted(combo)))


def floor_stake(odds):
    """MIN_RETURN を満たす最低の金額（100円単位）。"""
    return 100 * math.ceil(BUDGET * MIN_RETURN / odds / 100 - 1e-9)


def choose(race, odds):
    """[[券種, 組, 金額, オッズ]] を返す。1つも入らなければ空（見送り）。

    券種は LIMITS の順に見る。「堅い・相手に人気薄」だけは両方を合わせて買い、
    ほかの型は、先の券種で1点でも組めたら次の券種は見ない。
    """
    picks, used = [], 0
    plans = race.candidates()
    if not odds:
        # 組のオッズが読めない日。単勝のオッズだけで組む
        plans = [("単勝", WIN_LIMIT, [(h,) for h in race.value])]
        odds = {("単勝", str(h)): race.odds[h] for h in race.value}
    for kind, limit, combos in plans:
        n = 0
        for c in combos:
            o = odds.get((kind, key(kind, c)))
            if n == limit or o is None:
                continue
            stake = floor_stake(o)
            if used + stake <= BUDGET:
                picks.append([kind, c, stake, o])
                used += stake
                n += 1
        if picks and race.kind != "堅い・相手に人気薄":
            break
    if len(picks) == 1:
        picks[0][2] = SINGLE_BUDGET
        return picks
    # 余りは、戻りがいちばん少ない組に100円ずつ足す
    while picks and used < BUDGET:
        min(picks, key=lambda p: p[2] * p[3])[2] += 100
        used += 100
    return picks


def load_odds(path, start):
    out = {}
    for r in read(path, ("kind", "combo", "odds", "as_of", "source")):
        if not r["as_of"].strip() or not r["source"].strip():
            sys.exit(f"不合格: {r['kind']} {r['combo']} に、読んだ時刻か出典がありません")
        problem = odds_problem(r["as_of"], start)
        if problem:
            print(f"使わない：{r['kind']} {r['combo']} は{problem}（{r['as_of']}）")
            continue
        out[r["kind"], r["combo"]] = float(r["odds"])
    return out


def text(race, combo, kind):
    mid = " → " if kind == "馬単" else " − "
    order = combo if kind == "馬単" else sorted(combo, key=race.rank.get)
    return f"{kind} " + mid.join(map(str, order))


def describe(race):
    ax = race.axis
    print(f"型：{race.kind}（◎{ax} {race.name[ax]} の3着以内の見積もり {100 * race.p_place[ax]:.0f}%、"
          f"勝つ見積もり {100 * race.p_win[ax]:.0f}%）")
    print("狙い馬（印の順が人気の順より上）：" + ("、".join(
        f"{h} {race.name[h]}（印{race.rank[h]}番目・{race.popularity[h]}番人気・{race.odds[h]}倍）"
        for h in race.value) or "なし"))


def plan(path):
    race = Race(read(path, ("no", "name", "mark", "rank", "odds")))
    describe(race)
    for kind, limit, combos in race.candidates():
        print(f"\n{kind}（{limit}点まで。上から順に、下のオッズ以上なら入る）")
        for c in combos[:limit + 6]:
            print(f"  {key(kind, c)}")
    print(f"\n戻りの下限は合計の{MIN_RETURN:g}倍なので、{MIN_RETURN:g}倍より安い組は入らない。"
          "上の組のオッズを _odds.csv に書いて buy を実行する（1つも読めなければ、書かずに buy）")


def buy(path, start):
    begin = race_start(path, start)
    check_open(path, begin)
    race = Race(read(path, ("no", "name", "mark", "rank", "odds")))
    odds = load_odds(side(path, "odds"), begin) if side(path, "odds").exists() else {}
    picks = choose(race, odds)
    describe(race)
    unread = [f"{k} {key(k, c)}" for k, limit, cs in race.candidates() for c in cs[:limit + 6]
              if (k, key(k, c)) not in odds]
    if not odds:
        print("組のオッズが1つも無いので、狙い馬の単勝だけで組む")
    elif unread:
        print("オッズが無く、候補から外した組：" + "、".join(unread))
    with open(side(path, "bets"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["kind", "combo", "stake", "odds"])
        w.writerows([k, key(k, c), s, o] for k, c, s, o in picks)
    print("\n記事の「### 買い目」に写す\n")
    if not picks:
        why = "どの組も、戻りの下限に届かない" if race.value else "印の順が人気より上の馬がいない"
        amount = f"{SINGLE_BUDGET:,}円（各{SINGLE_BUDGET:,}円×1点）"
        best = next((f"{text(race, cs[0], k)}" for k, _, cs in race.candidates() if cs), f"単勝 {race.axis}")
        print(f"見送り。{why}。\n\n- 組み合わせ：~~{best}~~\n- 金額：~~{amount}~~\n\n合計：0円")
        return
    total = sum(p[2] for p in picks)
    for k, c, s, _ in picks:
        print(f"- 組み合わせ：{text(race, c, k)}\n- 金額：{s:,}円（各{s:,}円×1点）")
    print(f"\n合計：{total:,}円\n\n記事の「### 買い方の想定」に写す\n")
    print("| 組 | オッズ | その組だけ当たったときの戻り | ガミになるオッズ |\n|---|---|---|---|")
    for k, c, s, o in picks:
        print(f"| {text(race, c, k)} | {o} | {o * s:,.0f}円（合計の{o * s / total:.1f}倍） | {total / s:.1f}倍以下 |")


def write_log(path, row):
    """やり直しても行は増えない。AI が書いた列は残す。"""
    log = side(path, "log")
    old = read(log, ("race",))[0] if log.exists() else {}
    with open(log, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, LOG_COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerow({c: row.get(c, old.get(c, "")) for c in LOG_COLUMNS})


def settle(path):
    data = read(path, ("no", "name", "mark", "rank", "odds", "finish"))
    name = Path(path).stem
    empty = {"race": name, "points": 0, "stake": 0, "back": 0, "hits": 0, "gami": 0}
    if not any(r["odds"].strip() for r in data):
        print("単勝のオッズが無いレース。見送りとして記録する")
        write_log(path, {**empty, "kind": "オッズ未確認", "value_in3": 0, "value_expected": 0, "value_spread": 0})
        return 0, 0, []
    race = Race(data)
    # 発走前に判定が入っていないレースは、後から組まない
    late = not side(path, "bets").exists()
    rows = []
    if late:
        print("発走前の判定が無いレース。見送り（間に合わず）として記録する")
    else:
        with open(side(path, "bets"), encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
    gone = {r["no"] for r in data if r["finish"].strip() in NOT_RUN}
    refund = [r for r in rows if gone & set(r["combo"].replace(">", "-").split("-"))]
    for r in refund:
        print(f"返還：{r['kind']} {r['combo']} {int(r['stake']):,}円（購入額から引く）")
    rows = [r for r in rows if r not in refund]
    pay = {(r["kind"], r["combo"]): int(r["yen"]) for r in read(side(path, "pay"), ("kind", "combo", "yen"))}
    places = 3 if len(race.odds) >= 8 else 2  # 7頭以下は、複勝の払戻が2着まで
    if sum(k == "複勝" for k, _ in pay) < places:
        sys.exit(f"不合格: _pay.csv に、複勝の払戻が{places}頭分ありません（全券種の払戻を書く）")
    total = sum(int(r["stake"]) for r in rows)
    hits = [(r["kind"], r["combo"], int(r["stake"]) // 100 * pay[r["kind"], r["combo"]])
            for r in rows if (r["kind"], r["combo"]) in pay]
    back = sum(h[2] for h in hits)
    gami = sum(h[2] <= total for h in hits)
    print(f"購入 {total:,}円、払戻 {back:,}円、収支 {back - total:+,}円")
    for k, c, yen in hits:
        print(f"  当たり：{k} {c} {yen:,}円" + ("（この1組だけだとガミ）" if yen <= total else ""))
    print(f"ガミの組：{gami}")
    top = {int(r["no"]) for r in data if r["finish"].strip() in ("1", "2", "3")}
    value = [h for h in race.value if str(h) not in gone]
    write_log(path, {
        **empty, "kind": "間に合わず" if late else race.kind, "points": len(rows), "stake": total, "back": back,
        "hits": len(hits), "gami": gami,
        "min_return": f"{min(int(r['stake']) * float(r['odds']) for r in rows) / total:.1f}" if rows else "",
        "value": "・".join(map(str, value)), "value_in3": len(top & set(value)),
        "value_expected": f"{sum(race.p_place[h] for h in value):.2f}",
        "value_spread": f"{sum(race.p_place[h] * (1 - race.p_place[h]) for h in value):.2f}"})
    return total, back, hits


def judge_value(rows):
    """狙い馬が、オッズの見積もりより多く来ているか。レース数が足りなければ、いつも「まだ分からない」。"""
    gap = sum(int(r["value_in3"]) - float(r["value_expected"]) for r in rows)
    spread = math.sqrt(sum(float(r["value_spread"]) for r in rows))
    if len(rows) < REVIEW_EVERY or abs(gap) <= JUDGE_Z * spread:
        return "まだ分からない"
    return "はっきり多い" if gap > 0 else "はっきり少ない"


def summary(folder):
    logs = sorted(records_dir(folder).glob("*_log.csv"))
    if not logs:
        print("_log.csv がまだありません")
        return
    rows = [read(p, LOG_COLUMNS)[0] for p in logs]
    others = sorted({r["kind"] for r in rows} - set(LIMITS))
    print("| 型 | レース | 見送り | 当たり | ガミの組 | 購入 | 払戻 | 回収率 |\n|---|---|---|---|---|---|---|---|")
    for kind in [*LIMITS, *others, "合計"]:
        sub = [r for r in rows if kind in (r["kind"], "合計")]
        stake, back = (sum(int(r[c]) for r in sub) for c in ("stake", "back"))
        print(f"| {kind} | {len(sub)} | {sum(r['points'] == '0' for r in sub)} | {sum(int(r['hits']) > 0 for r in sub)} "
              f"| {sum(int(r['gami']) for r in sub)} | {stake:,} | {back:,} | {f'{100 * back / stake:.0f}%' if stake else '—'} |")
    print(f"\n狙い馬の3着以内：実際 {sum(int(r['value_in3']) for r in rows)}頭、"
          f"オッズからの見積もり {sum(float(r['value_expected']) for r in rows):.1f}頭、判定：{judge_value(rows)}")
    skipped = [r for r in rows if r["points"] == "0"]
    if skipped:
        print("見送ったレースの狙い馬の3着以内：" + "、".join(f"{r['race']} {r['value_in3']}頭" for r in skipped))
    for name, a, b in (("逃げ馬", "lead_pred", "lead_real"), ("ペース", "pace_pred", "pace_real")):
        known = [r for r in rows if r[a].strip() and r[b].strip()]
        hit = sum(r[b] in r[a].split("・") for r in known)
        extra = ""
        if name == "ペース" and known:
            real = [r[b] for r in known]
            extra = f"（いちばん多かった実際のペースを毎回言った場合 {max(map(real.count, real))}）"
        print(f"{name}の読み：当たり {hit}／{len(known)}{extra}")


def main(argv):
    if len(argv) == 2 and argv[0] in ("plan", "settle"):
        {"plan": plan, "settle": settle}[argv[0]](argv[1])
    elif len(argv) == 3 and argv[0] == "buy":
        buy(*argv[1:])
    elif len(argv) == 2 and argv[0] == "summary":
        summary(argv[1])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
