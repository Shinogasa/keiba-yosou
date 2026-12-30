# keiba-yosou（AI 競馬予想サイトの記事・手順書・収支）

JRA の G1 を対象に、2つの AI（Muse と Claude）がそれぞれ予想し、1本の記事にまとめて公開するサイト「競馬予想 AI運用実験」の元になるファイルを置くリポジトリ。予想の手順書と、公開した買い目の収支もここに置く。

サイト：https://keiba.shinonono.net/

## 構成

- `content/races/` — レースごとの記事（2つの AI の印・根拠・買い目、結果と振り返り）
- `content/about.md` — サイトの説明と免責
- `ledger.md` — 収支表。公開した買い目どおりに買った場合の計算
- `comparison.md` — 2つの AI の成績を同じ計算で比べた表。`scripts/score.py` が記事と収支表から作る
- `ai/` — 2つの AI の予想の決まりの原文（`ai/muse/`、`ai/claude/`）。Claude の計算プログラムもここに置く。サイトの `/ai/` に出る
- `content/ai/` — 決まりのやさしい説明。原文の版と合わせて直す
- `workflow.md` — 予想フローの手順書（Step 0〜7、情報源、改訂履歴、仮説バックログ）
- `template.md` — レースごとの予想記録のテンプレート
- `article-template.md` — 記事のテンプレート
- `layouts/`・`static/`・`hugo.toml` — サイトの見た目と設定（Hugo）。front matter に `layout: reasoning` がある記事は、`layouts/races/reasoning.html` の表示になる
- `hugo.sample.toml` — 記事の表示の見本を手元で見るための設定。`hugo server --config hugo.toml,hugo.sample.toml` で、`/races/` に見本が2本加わる
- `scripts/` — 記事と収支表の検査（金額、免責、更新履歴、引用、非公開側のファイルの混入、発走後の印と買い目の変更など）と、その自己テスト
- `.github/workflows/check.yml` — 検査を CI で動かし、`main` に入ったらサイトのデプロイを起動する

## 運用

1. レースごとに `template.md` をもとに記録を作り、手順書の順番で進める
2. 記事は `article-template.md` をもとに作り、プルリクエストで検査を通してから `main` に入れる
   - GitHub のルール「main に入れる前に検査を通す」で、検査 `check` に通らない変更は `main` に入らない
   - マージには「Create a merge commit」を使う。squash や rebase でマージするとコミットの時刻が変わり、発走前に足した買い目が、発走後の変更と判定されることがある
   - 発走の直前でも、検査 `check` が不合格なら、先に記事を直して検査に通す。配信は `main` での検査に通ったときだけ始まるので、ルールを外してマージしても、記事は公開されない
3. レース後はレビュー欄を埋める
4. 改善点は `workflow.md` の改訂履歴に版を重ねて反映し、コミットメッセージに理由を残す

## 置くもの・置かないもの

- 置く：自分たちが書いたもの（記事、手順書、テンプレート、収支、予想の印と根拠、検査）
- 置かない：他のサイトから取ってきた情報の要約や、調査の途中の作業物。これらは別の非公開リポジトリに置く

## 注意

このリポジトリの予想と収支は、馬券の購入を勧めるものではない。20歳未満は馬券を購入できない。
