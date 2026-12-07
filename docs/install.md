# exe の入手と起動

Releases の zip から exe を使う人向けの手順です。

## 入手

- [GitHub の Releases](https://github.com/ribuka/ddviz/releases) の各版の Assets から `ddviz-<版>-win-x64.zip` を取ります（Windows x64）。
- Python や uv は要りません。

## 展開と起動

- zip を、自分が書き込めるフォルダに展開し、`ddviz\ddviz.exe` を起動します。
- Parquet を表で見るだけなら `ddviz\ddviewer.exe` を起動します（下の「Parquet の Viewer」）。
- zip の「許可する」は要りません。
  - インターネットから取った zip を展開すると、中の DLL に「インターネットから取得した」印が付くことがあります。
  - `ddviz.exe` と `ddviewer.exe` は、起動時に同梱の DLL の印を自動で外します。

## Parquet の Viewer（`ddviewer.exe`）

- Parquet のファイルかフォルダを、`ddviewer.exe` にドラッグ＆ドロップして開きます（フォルダはサブフォルダの Parquet もまとめて 1 つの表にします）。
- ダブルクリックで起動すると、開く画面とファイルを選ぶダイアログが出ます。
- 左の列の一覧の項目を押すと、表がその列へ移ります。
- ツールバーの `Open file…`・`Open folder…` は新しい窓で開き、`Open in ddviz` は同じデータを ddviz で開きます（`ddviz.exe` が同じフォルダに要ります）。
- 右上の `…` のメニューで `Associate .parquet files with ddviewer` を選ぶと、エクスプローラーで `.parquet` をダブルクリックしたときに `ddviewer.exe` で開きます（自分のユーザーの設定だけを書きます）。`Remove .parquet association` は ddviewer が書いた関連付けを消します（関連付ける前に使っていたアプリの設定は戻しません）。
  - 以前に別のアプリを「常にこのアプリを使う」で選んでいたときは、`.parquet` を右クリックして「プログラムから開く」で ddviewer を選び、「常に使う」にチェックを入れます。
  - exe のフォルダを消したり移したりする前に、`Remove .parquet association` を選んでください（移した後は、移した先の `ddviewer.exe` でもう一度 `Associate…` を選びます）。

## 印を外せないとき

- 書き込めない場所に展開したときなどは、起動時に、対象のパスと対処をメッセージボックスで示して終了します。
- そのときは次の手順で展開し直します。
  1. 元の zip を右クリックして「プロパティ」を開く
  2. 「許可する」にチェックを入れて「OK」を押す
  3. 書き込める別のフォルダへ展開する

## 共有の場所や WebView2 の入っていない PC に置くとき

- [shared-install.md](shared-install.md) を参照してください。
