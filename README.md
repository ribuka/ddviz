# ddviz

巨大な Parquet データを、ドラッグ＆ドロップでグラフにするアプリです。データをメモリに載せずに集計し、オフラインで動く exe（Windows x64）で配布します。

## Quickstart

exe で使う（Python や uv は要りません）：

1. [Releases](https://github.com/ribuka/ddviz/releases) の Assets から `ddviz-<版>-win-x64.zip` を取る
2. 自分が書き込めるフォルダに展開する
3. `ddviz\ddviz.exe` を起動する

ソースから使う（[uv](https://docs.astral.sh/uv/) が要ります）：

```bash
# リポジトリのルートで実行する。Parquet を省くとファイル選択ダイアログが開く
uv run -m ddviz path/to/data.parquet
```

## 以前の版で `.parquet` を関連付けていたとき

以前の版の `ddviewer.exe` は無くなり、`.parquet` の関連付けもやめました。`ddviewer.exe` に関連付けていたときは、Windows の設定で別のアプリに変えます（ddviz はその設定を消しません）。

1. 「設定」→「アプリ」→「既定のアプリ」を開く
2. 「ファイルの種類またはリンクの種類の既定値を設定する」に `.parquet` と入力する（Windows 10 では「ファイルの種類ごとに既定のアプリを選ぶ」）
3. `.parquet` の行のアプリ（`ddviewer.exe`）を選び、使うアプリに変える

## Docs

- [exe の入手と起動](docs/install.md)：展開する場所、zip の「許可する」が要るとき
- [WebView2 の入っていない PC や共有の場所に置くとき](docs/shared-install.md)：WebView2 の固定版ランタイムの置き方、.NET Framework の版
- [ソースから動かす・exe を作る](docs/build.md)：ブラウザで使う `--port`、exe の作成と配布
