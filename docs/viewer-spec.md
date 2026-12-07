# Viewer 仕様

Parquet の軽い Viewer（`ddviewer`）に固有の決定とその理由、確かめたことを書く。ddviz と共有するパッケージの構成と名前は [ddviz 仕様](spec.md) の「共有部分と Viewer のパッケージ」にある。

- 計画は #532 で追跡する。各項目の「5-1」などは #532 の計画の項目の番号で、その項目で実装する。
- 今の状態（2026-12-07）：5-1（Issue #549）で共有する部品を `ddcommon` に移し、5-2（Issue #551）で最初の版（引数かダイアログで開く、表、列の索引、「ddviz で開く」）を実装した。開発環境では `uv run -m ddviewer <path>` で動く。`ddviewer.exe` のビルド（5-3）と `.parquet` との関連付け（5-4）はまだ（下の「配布」「.parquet との関連付け」）。
- 「ユーザー判断」はユーザーが決めたこと、「決定」はそれに沿って開発の中で決めたこと。
- ddviz の仕組みの名前（「子の起動」「認証」など）は [ddviz 仕様](spec.md) の同じ名前の項目を指す。

## Viewer とは

- Viewer は ddviz と別のアプリ。ddviz と同じリポジトリから別の exe（`ddviewer.exe`）で出し、同じ配布フォルダ（同じ zip）に並べる（2026-12-06 ユーザー判断。5-2・5-3）。
- 1 回の起動が 1 つの独立したプロセス（1 プロセス = 1 データセット = 1 ウィンドウ）。プロセス同士では何も共有しない（2026-12-06 ユーザー判断。5-2）。
- 先行の下書き（htmx の表とページ送りを前提にしていた。git 管理外）から引き継ぐのは、起動の引数、localhost のトークン、ログ、タブ方式を採らない理由。ページ送り（と「仮想スクロールはやらない」）、リポジトリを分けることは引き継がない（2026-12-06 ユーザー判断）。

## 起動の引数（2026-12-06 ユーザー判断。5-2）

- `ddviewer.exe <path>`：`<path>` には Parquet ファイルかディレクトリ（hive パーティションを含む）を指定する。exe へのドラッグ&ドロップや、エクスプローラーの「プログラムから開く」は、この形で起動される。
- 引数がないとき：ウィンドウにスタート画面を出し、すぐにファイル選択ダイアログを開く。
  - スタート画面には「ファイルを開く」と「フォルダーを開く」のボタンを置く。
  - ダイアログを閉じても、スタート画面に戻るだけにする。
- 引数を 2 つ以上渡したとき：1 つ目だけを開き、残りはそれぞれ別のプロセスで開く。
- 表示中の画面に「開く」ボタンを置く。選んだファイルは新しいプロセス（新しいウィンドウ）で開き、今の表示は置き換えない。
- 先行の下書きでは「.parquet の関連付けは最初の版でやらない」だったが、この計画では 5-4 でメニューから HKCU に書く（下の「.parquet との関連付け」）。引数の形は同じ。

ddviz の仕組みに合わせたところ：

- 自分の起動（2026-12-06 決定。5-2）：ddviz の「子の起動」と同じ形にする。exe では `subprocess.Popen([sys.executable, <path>])`（PyInstaller では `sys.executable` が exe 自身）、開発環境では `[sys.executable, "-m", "ddviewer", <path>]`。
  - 理由：ddviz の子の起動と同じく、exe でも開発環境でも同じ形で書ける。
- ボタンの文言（2026-12-06 決定。5-2）：`Open file…`・`Open folder…`。ファイルのダイアログでは 1 つだけ選べる。
  - 理由：ddviz の「選択の画面の並びと文言」に合わせて英語にする。1 つだけ選べるのは、1 プロセス = 1 データセットのため。
- ディレクトリの読み方（2026-12-06 決定。5-2）：サブフォルダも読む（ddviz の `--recursive` と同じ）。`year=2024` のようなフォルダ名は列にしない（ddviz の「入力がフォルダのとき」と同じ）。読むファイルと並び順も ddviz と同じ規則（`inputs`・`natural`。5-1 で `ddcommon` に移す）。
  - 理由：hive パーティションのディレクトリを開くには、サブフォルダを読む必要がある。フォルダ名を列にしないのは、ddviz の 2026-10-30 のユーザー判断に合わせる。
- ddviz との違い：ddviz は複数のファイルの引数を縦に並べて 1 つの表として読む（ddviz の「複数のファイルの入力」）。Viewer は 1 つ目だけを開き、残りを別々のウィンドウで開く。

実装で決めたこと（2026-12-07 決定。Issue #551。5-2）：

- 開発用の `--port N`：ddviz の `--port` と同じく、窓を開かずに UI のサーバーだけを `127.0.0.1:N` で動かし、トークン付きの URL を標準出力に出す。`<path>` はちょうど 1 つ要る（無いか 2 つ以上なら argparse のエラー、終了コード 2）。`--help` に出す。
  - 理由：ブラウザでの手の確かめに使う。2 つ目以降を別プロセスにする扱いはブラウザでは要らない。
- 子の入口 `--worker`：`ddviewer.exe --worker`（開発環境では `-m ddviewer.workers.worker`）は子として動く。`--help` には出さない（使う人が打つものではない）。argparse より先に見る（ddviz と同じ）。
- 開けないパス（引数のパスが無い、または Parquet ファイルが 1 つも無いフォルダ）：窓を開かずに `show_warning` でメッセージボックスを出し、終了コード 1 で終わる（`--port` でも同じ）。文は ddviz の選択の画面と同じ形の英語：無いパスは `"<path>" was not found.`、Parquet が無いフォルダは `No .parquet files in "<path>" or its subfolders.`。ファイルは中身を確かめない（読めなければ表がエラーを出す）。
  - スタート画面のダイアログで選んだフォルダに Parquet が無いときは、同じ文をスタート画面に出してスタート画面に留まる。
  - 理由：引数のときは窓に戻る先が無い。
  - 引数が 2 つ以上で 1 つ目が開けないときも、2 つ目以降はそれぞれのプロセスで開く（それぞれが自分のパスを確かめる）。
- 2 つ目以降のパスと、表示中の画面の `Open file…`・`Open folder…` は、`subprocess.Popen` で起動して待たない。exe では環境変数 `PYINSTALLER_RESET_ENVIRONMENT=1` を付ける。「ddviz で開く」も同じ。
  - 理由：PyInstaller の bootloader が、起動した exe を自分の一部（スプラッシュや一時フォルダを共有するもの）ではなく、別のアプリとして始めるため（PyInstaller 6.9 以降の取り決め）。exe での確かめは 5-3（下の「未確認事項」）。

## localhost のトークン（2026-12-06 ユーザー判断。5-2）

ddviz の仕組みを、`ddcommon` に移したもの（5-1）として使う。

- `127.0.0.1` にだけ bind する。
- ポート：`127.0.0.1` のポート 0 でソケットを先に開き、OS が割り当てたポートを使う。開いたソケットはそのままサーバーに渡すので、別のプロセスとポートがぶつからない。ddviz の `browsable_socket`（Chromium の拒むポートを引いたら選び直す。Issue #434）をそのまま使う。
- 起動ごとに `secrets.token_urlsafe(32)` でトークンを作り、最初の URL に含める。最初のリクエストでトークンを Cookie（`HttpOnly`、`SameSite=Strict`）に移し、以後のリクエストは Cookie で認証する。トークンが合わないリクエストには 403 を返す。ddviz の `TokenAuth`（「認証」）を使う。
  - 理由：同じ PC のほかのプロセスやブラウザのタブから、データを読まれないようにするため。
- Cookie の名前（2026-12-06 決定。5-1・5-2）：アプリが `TokenAuth` に渡す。ddviz は今の `ddviz-token`、Viewer は `ddviewer-token-<ポート>`。
  - 理由：Cookie はポートで分かれない（同じ `127.0.0.1` のどのポートにも送られる）。Viewer のウィンドウは、複数のプロセスで WebView2 のユーザーデータを共有する（下の「子プロセスとメモリ」）。同じ名前だと、後から開いたウィンドウの Cookie が先のウィンドウの Cookie を上書きし、先のウィンドウの要求が 403 になる。

## ログ（5-1・5-2）

- 置き場所（2026-12-06 ユーザー判断）：`%LOCALAPPDATA%\ddviewer\logs\` に書く。ファイル名にはプロセス ID を含め（`ddviewer-<プロセス ID>.log`）、古いログは件数で削除する。
  - 理由：同時に複数のプロセスが書くので、ファイルを分ける。
- 中身（2026-12-06 決定）：ddviz の `RunLog`（「アプリの終了と異常終了」）と同じ（未処理の例外、uvicorn のログ、`faulthandler`）。`RunLog` を `ddcommon` に移し、ファイル名と残す件数を渡せるようにする（5-1）。ddviz は今の `ddviz.log`（1 つ）のまま。
  - 実装（2026-12-07。Issue #549）：`RunLog(base, log_name, *, keep, marker)`（`ddcommon.desktop.runlog`。引数の意味は [ddviz 仕様](spec.md) の「共有部分と Viewer のパッケージ」の「移動の実装」）。Viewer は 5-2 で `RunLog(app_data_dir("ddviewer"), f"ddviewer-{os.getpid()}.log", keep=20, marker=False)` を渡す。
- 残す件数（2026-12-06 決定）：20。起動時に、自分のファイルを開いた後、更新日時の新しい順に 20 件を残して消す。ほかのプロセスが開いていて消せないファイルは飛ばす。
  - 理由：数日分の起動を残す目安。
- 「実行中」の目印（2026-12-06 決定）：ddviz の目印（前回の異常終了を次の起動で知らせる）は、Viewer の最初の版では使わない。
  - 理由：複数のプロセスが同時に動くので「前回」が決まらない。落ちても失うのはそのウィンドウだけ。異常終了に気付けない場合があることは受け入れる。

## 窓と画面（2026-12-07 決定。Issue #551。5-2）

- 窓は pywebview（WinForms + WebView2）。OS のタイトルバーをそのまま使う（ddviz のタイトルバーの段 `ddviz.desktop.titlebar` は使わない。[ddviz 仕様](spec.md) の「移さないもの」で、最初の版の範囲に無いとしている）。
- 窓のタイトル：スタート画面は `ddviewer`、表の画面は `ddviewer - <ファイル名かフォルダ名>`（ddviz の `ddviz - <入力>` と同じ形）。
- 窓の起動の処理は ddviz と同じ部品を使う：同梱 DLL の印の解除（`ddcommon.desktop.dll_access`。窓を開く起動のときだけ、pywebview を import する前）、スプラッシュを閉じる（窓が出たとき、メッセージボックスの前、`--worker`・`--port` に分かれた直後）、WebView2 のランタイムの選び方（`ddcommon.desktop.webview2_access.choose_runtime`。ddviz の `_choose_runtime` をこの Issue で移した。[ddviz 仕様](spec.md) の「移動の実装」）、窓が外へ通信しないことと WebView2 のブラウザーの引数（`ddcommon.desktop.offline.OfflineGuard`）、既定の右クリックメニューを出さない、ファイルの URL を許さない。
- スタート画面：`Open file…`・`Open folder…` の 2 つのボタンと、開けない理由の文。引数なしの起動では、窓が出るとすぐにファイルのダイアログを開く。ダイアログを閉じるとスタート画面のまま。選んだデータはその窓で開く。
- 表の画面の並び（UI のサーバーが返す `index.html`）：
  - 上端にツールバー（高さ 40 CSS px）。左から `Open file…`、`Open folder…`、`Open in ddviz`、開いているパス（長ければ末尾を `…` で省き、全体は `title` に出す）。
  - その下の左に列の索引の欄（幅 280 CSS px。畳まない）、右の残り全部に表。窓の大きさに合わせて広がる。表のスクロールの箱の高さは部品の `--dt-max-height` を `100%` にして表の欄に合わせる（ddviz の表と同じ）。
  - 3 つのボタンは窓のとき（サーバーが `<html class="desktop">` を付けたページ）だけ出す。`--port` のブラウザでは出さない。
  - 理由：ダイアログとプロセスの起動は窓の JS API に閉じ込める（ddviz の「窓への依存の閉じ込め」と同じ）。表と索引は HTTP だけで動き、ブラウザでも使える。索引と表を同時に見られ、表を最大にできる。
- 見た目の色は部品の `--dt-*` の CSS 変数の既定のまま（ddviz の画面の CSS は読まない）。
- ページから窓への呼び出しは pywebview の JS API（`ddviewer.desktop.window._Api`）の 1 か所にまとめる：`choose(kind)`（スタート画面のダイアログ。`kind` は `"file"` か `"folder"`）、`open_new(kind)`（表の画面のダイアログ。選んだら新しいプロセスで開く）、`open_in_ddviz()`。ファイルのダイアログは 1 つだけ選べ、種類は `Parquet (*.parquet)` と `All files (*.*)`。

## 表の読み出し（2026-12-07 決定。Issue #551。5-2）

- UI のサーバー（`ddviewer.server`）の経路（部品の README の取り決めどおり）：
  - `GET /api/table/info` → `TableInfo` の JSON（列の名前と型、行数）。最初の 1 回だけ子に読ませ、サーバーが持つ（データセットはプロセスの間変わらない）。
  - `POST /api/table/read`（`ReadRequest`）→ `ReadResponse` か `{"seq": n, "cancelled": true}`。
  - `POST /api/table/stats`（`ColumnStatsRequest`）→ `ColumnStatsResponse` か取り消し。
  - `POST /api/table/cancel`（`CancelRequest`）→ 本文の無い 204（部品は読まない）。
  - 本文は部品の `from_json` で検査し、誤りは 400 `{"detail": "<誤り>"}`。表に合わない要求（無い列の並べ替え、列の種類が取らないフィルタ、読めない境界、無い列の集計）は子が 400 の文を返す。子の失敗（読めないファイルなど）は 500 `{"detail": "<子の文>"}`。
  - ページは `mountLargeTable(element, { infoUrl, readUrl, statsUrl, cancelUrl })` にこの 4 つを渡す。部品の静的ファイル（`STATIC_DIR`）はサーバーの `/large/` から、Viewer のページの JS・CSS は `/static/` から配る。
- 子のプールは 2 つ：`table`（info と read）と `stats`（集計）。
  - 理由：部品は読み出しと集計を同時に送り、プールにタスクを渡すとそのプールで走っているタスクを kill するため（ddviz の #544 と同じ）。読み出し同士は、新しい読み出しが古いものを kill してよい（部品は最新の `seq` の応答しか使わない）。待機プロセスが 2 つ常駐する（約 50MB ずつ）のは受け入れる。
- 取り消し：`POST /api/table/cancel` の `seq` の要求がプールで走っていれば、そのプールの `cancel()` で子を kill し、元の要求には `{"seq": n, "cancelled": true}` を返す。走っていない（まだ始まっていない・終わった）`seq` は何もしない。どのプールがどの `seq` を走らせているかは、プールへの渡しと取り消しを 1 つのロックの中で行って持つ（取り消しが、その間に渡された新しいタスクを kill しないため）。
- 子への受け渡しは `ddviewer.server.broker.TableBroker`。ddviz の `TaskBroker` は移さない。
  - 理由：ddviz の `TaskBroker` は 6 つのプール・進捗のイベント・重い処理の枠を持ち、Viewer に要らない。
- 子の入口 `ddviewer.workers.worker` は ddviz の `ddviz.workers.worker` と同じ取り決め（`ready`、標準入力から 1 行のタスク、`done`・`error`）で、子が起動した後に `ddviewer.compute` を import する。答えは `done` に載せる（`{"type": "done", "answer": {"response": ...}}` か、表に合わない要求の `{"answer": {"error": ...}}`）。プールが足す `out` は使わない。
  - 理由：答えは 1 つの JSON で、ddviz のように結果のファイルを書いて読む手間が要らない。
- 子は、開くパスの Parquet ファイルの一覧（`ddcommon.shared.inputs` で求めた絶対パス。UI のサーバーが起動時に 1 回求めてタスクに入れる）を `LargeTableReader` に渡して答える。子はタスクごとに新しく起動するので、読み手もタスクごとに作る（スキーマと行数をファイルのメタデータから読み直す）。並べ替えとフィルタのキャッシュはプロセスのフォルダ（下の「キャッシュの置き場所」）に残り、後のタスクが使う。
- ddviz の「同時利用の制限」と「重い処理の枠」は使わない（下の「子プロセスとメモリ」）。
- アクセスログ：窓の起動では uvicorn のアクセスログをログ（下の「ログ」）に書く（表の要求とその状態を後で見るため）。最初の URL のクエリ（トークン）はログに書かない（`ddviewer.desktop.window.WithoutQuery`。Viewer の経路はクエリを取らないので、クエリをまるごと落とす）。

## 列の索引（2026-12-06 ユーザー判断・2026-12-07 決定。Issue #551。5-2）

- 部品の `mountColumnIndex(indexElement, table, { jumpable: true })` を使う。部品が ddviz の #509 の操作をそのまま持つ：入口は項目の左クリック（シングルクリック）だけ、押すとその列の左端が行番号の列の右端に来て縦のスクロールは変えず、見出しを 1.5 秒強調する、後のクリックが勝つ。
- 写し方（2026-12-07 決定）：Viewer の表は常に窓の表の領域いっぱいに出ていて、ddviz の「描画領域いっぱいに広げる」に当たる状態が無い（畳む・元の高さに戻すが無い）。そのため、ddviz で「いっぱいに広げている間」に当たる状態が常に続いているとみなし、索引は常にジャンプできる（`jumpable: true` のまま、`setJumpable(false)` を呼ばない）。
  - 理由：Viewer にはジャンプできない状態を作る理由が無い。部品の既定も `jumpable: true`。

## パッケージの中の置き場所（2026-12-07 決定。Issue #551。5-2）

[ddviz 仕様](spec.md) の「パッケージ構成」のサブパッケージの規則に従い、使うものだけを作る。

| モジュール | 中身 |
| --- | --- |
| `__main__.py` | 引数、`--port`、`--worker`、2 つ目以降のパスの起動、開けないパスのメッセージ |
| `desktop/window.py` | 窓、スタート画面、ダイアログ、窓の JS API（`_Api`）、ログ（`RunLog`）、アクセスログからトークンを落とす |
| `desktop/launch.py` | 自分の起動と ddviz の起動のコマンド、ddviz.exe が無いときの文 |
| `desktop/cache.py` | プロセスごとのキャッシュのフォルダの作成と掃除、プロセスが動いているか |
| `desktop/appdir.py` | アプリの名前（`ddviewer`）、`%LOCALAPPDATA%\ddviewer`、メッセージボックス |
| `server/app.py` | `create_app`：トークン（Cookie の名前）、ページ、静的ファイル、子の Job（メモリの上限）、終了時に子を止める |
| `server/api_table.py` | 表の 4 つの経路 |
| `server/broker.py` | 2 つのプールへの受け渡しと、`seq` での取り消し（`TableBroker`） |
| `server/page.py` | ページ（開いているパス、窓のときの印とタイトル） |
| `shared/dataset.py` | 開くパスが開けるか、Parquet ファイルの一覧、名前 |
| `shared/tasks.py` | 子に渡すタスクの形（`TableTask`） |
| `compute/table.py` | `LargeTableReader` でタスクに答える（polars を使うのはここだけ） |
| `workers/worker.py` | 子の入口 |
| `static/` | ページの `index.html`・`viewer.js`・`viewer.css` |

## 子プロセスとメモリ（5-1・5-2）

- Viewer も UI のプロセスは polars を import せず、読み出しは子プロセスで動かす（2026-12-06 ユーザー判断）。
  - 大規模な表の部品（ribuka/awesome-datatable の大規模用の部品。#532 の 2-x）の「polars で読み出す部分」は子で、「polars を import しない部分」は UI のプロセスで使う。
  - パッケージの分け方と検査は [ddviz 仕様](spec.md) の「共有部分と Viewer のパッケージ」。
- 子の仕組み（2026-12-06 決定）：子の起動・待機プロセス・タスクの受け渡し・古い子の kill・Job Object（`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`）は、ddviz の「UI のサーバーと使い捨てプロセスの通信」と同じ仕組み（`ddcommon` に移したもの）を使う。
  - 子のコマンド：exe では `ddviewer.exe --worker`、開発環境では `sys.executable -m ddviewer.workers.worker`。
- 子の合計のメモリの上限（2026-12-06 決定）：Viewer のプロセスごとに、物理メモリの 0.5（ddviz の `workers.max_memory_ratio` の既定と同じ）。最初の版では設定にしない。
- ddviz の「同時利用の制限」と「重い処理の枠」は、Viewer では使わない（2026-12-06 決定）。
  - 理由：1 プロセス = 1 データセットで、複数のウィンドウを同時に開くのが前提。最初の版は行の範囲の読み出しが中心。
  - 複数のウィンドウがそれぞれ上限まで使うと、合計が物理メモリを超えうる。これは受け入れる。
- キャッシュの置き場所（2026-12-06 決定）：部品に渡すキャッシュは `%LOCALAPPDATA%\ddviewer\cache\` に置く。キャッシュの形と寿命は、部品の設計（#532 の 0-1・1-2 の計測）で決まる。
  - 理由：部品はアプリから置き場所を受け取る。ddviz の `%LOCALAPPDATA%\ddviz\` の下の作りに合わせる。
  - プロセスごとのフォルダ（2026-12-07 決定。Issue #551）：プロセスごとに `cache\<プロセス ID>\` を作って `cache_dir` に渡し、窓を閉じて（`--port` ではサーバーが止まって）終わるときに消す（消せないファイルは飛ばす）。起動時に、`cache\` の下の、名前がプロセス ID で、そのプロセスが動いていないフォルダを消す（落ちたプロセスの残り）。動いているかは Windows の `OpenProcess` と `GetExitCodeProcess`（`STILL_ACTIVE`）で調べ、開けないが在るプロセス（権限が無い）は動いているとみなす。子のログ（`workers.log`）もこのフォルダに置く。
    - 理由：部品はキャッシュを消さない。複数のプロセスが同じフォルダに書くと、片方の掃除がもう片方の使っているキャッシュを消しうる。プロセス ID の再利用で、落ちたプロセスのフォルダが残る場合があるのは受け入れる。
  - 部品（`awesome_datatable_large` v0.2.0）の API とキャッシュの形は、この文書の決定（アプリが渡す `cache_dir` の下に書き、消すのはアプリ）と食い違わなかった（2026-12-07 確認。Issue #551）。
- WebView2 のユーザーデータ（2026-12-06 決定）：`%LOCALAPPDATA%\ddviewer\webview2` を Viewer のすべてのプロセスで共有する。
  - 理由：共有すれば、起動ごとにプロファイルを作らずに済む。
  - 複数のプロセスから同時に使えること（2026-12-07 確認。Issue #551）：Windows 11 Pro（10.0.26200）、WebView2 Runtime 158.0.4370.61（Evergreen）、開発環境で確かめた。共有のまま実装した。
    - 確かめ方：`uv run -m ddviewer <a.parquet>` と `uv run -m ddviewer <b.parquet>` を続けて起動した（WebView2 のデバッグ用ポートを両方の環境変数 `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS` に足し、そこから先の窓の表を操作した）。
    - 結果：両方のプロセスのログで `GET /api/table/info` と `POST /api/table/read` が 200。2 つ目の窓が開いた後に先の窓の表をスクロールした読み出しも 200（403 にならない。Cookie の名前がポートで分かれているため）。2 つ目の窓を閉じる（終了コード 0）と、先の窓は動き続け、その後のスクロールの読み出しも 200。先の窓も閉じると終了コード 0 で、プロセスとキャッシュのフォルダが残らなかった。

## タブ方式を採らない理由（2026-12-06 ユーザー判断）

1 つのプロセスとウィンドウで、複数のファイルをタブで開く方式は技術的には可能（2 つ目以降のファイルは polars の import が要らないので速く開ける）だが、採用しない。

- タブを閉じても、polars のアロケーターがメモリを OS にすぐ返すとは限らない。メモリ負荷の小ささに反する。プロセスを分ければ、閉じたときに確実に返る。
- 1 つのファイルでプロセスが落ちると、全部のタブが閉じる。
- タブの UI、データセットの寿命の管理、シングルインスタンスのためのプロセス間通信が増える。

## 最初の版の範囲（2026-12-06 ユーザー判断。5-2）

- 最初の版は、引数かダイアログでファイルを開く、表、列の索引、「ddviz で開く」。加工の画面（式の列、join、重複の抽出）は別の版（5-5）。
- 表は ribuka/awesome-datatable の大規模用の部品（縦横の仮想スクロール）を使う。ページ送りはしない。
- 列の索引のクリック操作は、ddviz の Issue #509（表を描画領域いっぱいに広げている間だけ、列リストのシングルクリックで移動する）にそろえる。

「ddviz で開く」（2026-12-06 決定。5-2）：

- 同じフォルダの `ddviz.exe` を、Viewer が開いているパスを引数にして、新しいプロセスで起動する。ディレクトリなら `--recursive` を付ける（Viewer はサブフォルダも読むため）。開発環境では `[sys.executable, "-m", "ddviz", <path>]`。
  - コマンド（2026-12-07 実装。Issue #551）：exe では `[Path(sys.executable).with_name("ddviz.exe"), <path>]`、開発環境では `[sys.executable, "-m", "ddviz", <path>]`。ディレクトリならどちらも末尾に `"--recursive"`。
- exe で、同じフォルダに `ddviz.exe` が無いとき（2026-12-07 決定。Issue #551）：起動せず、`show_warning` で `ddviz.exe was not found next to ddviewer.exe: "<探したパス>"` を出す。Viewer は動き続ける。
  - 理由：zip から `ddviewer.exe` だけを別の場所に写した場合に、黙って何も起きないのを避ける。
- ddviz がすでに動いていれば、ddviz の「同時利用の制限」の今の動き（今の窓を前に出し、そのパスは開かない）のまま。Viewer からは変えない。
  - 理由：ddviz の同時利用の制限を変えるのは、この計画の範囲の外。開きたいパスが開かれない場合があることは受け入れ、変えるなら別の Issue にする。

## 配布（2026-12-06 ユーザー判断。5-3）

- 同じ配布フォルダ（同じ zip）に 2 つ目の exe を並べる：`ddviz-<版>-win-x64.zip` の `ddviz\` に、`ddviz.exe` と `ddviewer.exe` を並べる。
- ビルドの方法、CI と `release.yml`：[ddviz 仕様](spec.md) の「リリースの exe」の「2 つの exe」（1 つの `COLLECT` で `_internal` を共有する）と、`packaging/smoke.py` の確かめ（同じ節の「確かめ方」）。`release.yml` は zip の名前と元のフォルダが変わらないので、手順を変えていない（2026-12-07。Issue #552）。
- 版は ddviz と同じ（[ddviz 仕様](spec.md) の「共有部分と Viewer のパッケージ」）。

## .parquet との関連付け（2026-12-06 ユーザー判断。5-4）

- ユーザーごとの設定 HKCU に書く。
- Viewer のメニューで「関連付ける」「外す」を選んだときだけ書き、起動時に自動では書かない。
- テストはこのマシンの実際のレジストリを書き換えない（書き込む先を差し替えて確かめる）。

## 未確認事項

- exe での起動（5-3 で `ddviewer.exe` ができてから確かめる）：`PYINSTALLER_RESET_ENVIRONMENT=1` を付けた自分の起動と `ddviz.exe` の起動が、別のアプリとして（それぞれのスプラッシュで）始まること、`ddviewer.exe --worker` が子として答えること。5-2 の時点では `ddviewer.exe` が無く、開発環境でだけ確かめた。
