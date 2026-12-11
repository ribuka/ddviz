# Viewer 仕様

Parquet の軽い Viewer（`ddviewer`）に固有の決定とその理由、確かめたことを書く。ddviz と共有するパッケージの構成と名前は [ddviz 仕様](spec.md) の「共有部分と Viewer のパッケージ」にある。

- 計画は #532 で追跡する。各項目の「5-1」などは #532 の計画の項目の番号で、その項目で実装する。
- 今の状態（2026-12-07）：5-1（Issue #549）で共有する部品を `ddcommon` に移し、5-2（Issue #551）で最初の版（引数かダイアログで開く、表、列の索引、「ddviz で開く」）を実装した。開発環境では `uv run -m ddviewer <path>` で動き、配布の zip には `ddviewer.exe` が入る（5-3。Issue #552。下の「配布」）。5-4（Issue #553）で、メニューから `.parquet` を `ddviewer.exe` に関連付けられるようにした（下の「.parquet との関連付け」）。5-5 の 1 つ目（Issue #558）で、加工の土台と式の列を足し（下の「加工」）、2 つ目（Issue #559）で重複のフラグを、3 つ目（Issue #560）で別のファイルとの join を足した（下の「重複のフラグ」「join」）。結果の保存は 5-5 の残り（#561）。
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
  - 理由：PyInstaller の bootloader が、起動した exe を自分の一部（スプラッシュや一時フォルダを共有するもの）ではなく、別のアプリとして始めるため（PyInstaller 6.9 以降の取り決め）。exe の窓からの起動はまだ確かめていない（下の「未確認事項」）。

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

- 窓は pywebview（WinForms + WebView2）。タイトルバーの段はページが描き、OS は最小化・最大化・閉じるボタンだけを描く（ddviz と同じ仕組み。下の「タイトルバー」。2026-12-10。Issue #577。それまでは OS のタイトルバーをそのまま使っていた）。
- 窓のタイトル：スタート画面は `ddviewer`、表の画面は `ddviewer - <開いたパスの絶対パス>`（2026-12-10 ユーザー判断。Issue #577。それまではファイル名かフォルダ名だけ）。OS のタスクバーの名前（`window.title`）とページの `<title>` も同じ文字列。タイトルバーの段に収まらなければ途中を省く（下の「タイトルバー」）。
  - 理由：上の帯をなくし、開いているパスを出す場所がタイトルだけになった。
- 窓の起動の処理は ddviz と同じ部品を使う：同梱 DLL の印の解除（`ddcommon.desktop.dll_access`。窓を開く起動のときだけ、pywebview を import する前）、スプラッシュを閉じる（窓が出たとき、メッセージボックスの前、`--worker`・`--port` に分かれた直後）、WebView2 のランタイムの選び方（`ddcommon.desktop.webview2_access.choose_runtime`。ddviz の `_choose_runtime` をこの Issue で移した。[ddviz 仕様](spec.md) の「移動の実装」）、窓が外へ通信しないことと WebView2 のブラウザーの引数（`ddcommon.desktop.offline.OfflineGuard`）、既定の右クリックメニューを出さない、ファイルの URL を許さない。
- スタート画面：タイトルバーの段の下に、`Open file…`・`Open folder…` の 2 つのボタンと、開けない理由の文。引数なしの起動では、ファイルのダイアログを自動で開かず、スタート画面を出す（2026-12-10 ユーザー判断。Issue #577。それまでは窓が出るとすぐにファイルのダイアログを開いていた。すぐ開くとスタート画面が見えない）。選んだデータはその窓で開く。
- 表の画面の並び（UI のサーバーが返す `index.html`）：
  - 上端にタイトルバーの段（下の「タイトルバー」）、そのすぐ下に表の上の 1 度だけの案内（下の「加工」の「画面」）。上の帯（ツールバー）は無い（2026-12-10 ユーザー判断。Issue #577。それまでは高さ 40 CSS px のツールバーに `Open file…`、`Open folder…`、`Open in ddviz`、`Transform`、開いているパス、関連付けの `…` があった）。ボタン類は段の `…` メニューに、列に紐づく操作は列の右クリックのメニューに置く。
  - その下の左に列の索引の欄（幅 280 CSS px。畳まない。上に `Added columns only` のチェックボックス。下の「列の索引」）、右の残り全部に表。窓の大きさに合わせて広がる。表のスクロールの箱の高さは部品の `--dt-max-height` を `100%` にして表の欄に合わせる（ddviz の表と同じ）。
  - 窓の JS API を呼ぶ項目（`Open file…`・`Open folder…`・`Open in ddviz`・関連付け、ダイアログの `Browse…`）は窓のとき（サーバーが `<html class="desktop">` を付けたページ）だけ出す。`--port` のブラウザでは出さない。加工と保存は HTTP だけで動くので、窓でもブラウザでも出す。
  - 理由：ダイアログとプロセスの起動は窓の JS API に閉じ込める（ddviz の「窓への依存の閉じ込め」と同じ）。表と索引は HTTP だけで動き、ブラウザでも使える。索引と表を同時に見られ、表を最大にできる。
- 表と列の索引の色は部品の `--dt-*` の CSS 変数の既定のまま（ddviz の画面の CSS は読まない）。まわりの色は下の「色と OS のダークモード」。
- ページから窓への呼び出しは pywebview の JS API（`ddviewer.desktop.window._Api`）の 1 か所にまとめる：`choose(kind)`（スタート画面のダイアログ。`kind` は `"file"` か `"folder"`）、`open_new(kind)`（表の画面のダイアログ。選んだら新しいプロセスで開く）、`open_in_ddviz()`、`…` メニューの `association_state()`・`associate()`・`dissociate()`（下の「.parquet との関連付け」）。ファイルのダイアログは 1 つだけ選べ、種類は `Parquet (*.parquet)` と `All files (*.*)`。
- スタート画面から開くデータのページの読み込み（2026-12-11 決定・実装。Issue #609。ddviz の同じ問題は [ddviz 仕様](spec.md) の「選択の画面から開く入力のページの読み込み」）：
  - スタート画面の JS API（`_Api.choose`）からデータを開くとき、`_App._open` は今までどおり呼び出しの中でサーバーを起動し、表の画面の `load_url` だけを、呼び出しを受けた pywebview のスレッドが終わってから行う（`_App.answering` がそのスレッドに印を付け、`_App._show` が `ddcommon.desktop.jsapi.after_this_thread` で待つ）。引数で渡したデータ（`start`）は JS API の呼び出しではないので、今までどおりすぐ読み込む。
  - 原因：pywebview は JS API の呼び出しを別のスレッドで動かし、戻った後に同じスレッドで `evaluate_js` で返り値をページのコールバックへ渡す（pywebview 6.2.1）。呼び出しの中で `load_url` すると、返り値は表の画面へ渡り、そこにはコールバックが無く `JavascriptException`（`... _returnValuesCallbacks.choose.<id> is not a function`）になる。スレッドの未処理の例外なので、`runlog` が CRITICAL でログに書く。
  - 後に回すのはページの移動だけ。理由：呼び出し全体を別のスレッドへ移すと、OS のダイアログを開いている間にスタート画面の呼び出しが先に終わり、画面の振る舞いが変わる。開けない理由の文（`evaluate_js` で出す）は移動ではないので、今までどおり呼び出しの中で出す。
  - 後に回す仕組み（`after_this_thread`）は ddviz と共有する（`ddcommon.desktop.jsapi`）。理由：同じ pywebview の振る舞いへの対処で、写して持つと片方の直しがもう片方に届かない。スレッドに印を付ける部分（`answering`）は、印を付ける呼び出しと移動する処理がアプリごとに違うので、それぞれの `_App` に置く。
  - 後に回した `load_url` の間に窓が閉じられた場合は扱いを足さない。理由：pywebview 6.2.1 の WinForms の `load_url` は、閉じた窓（`BrowserView.instances` から消えた窓）には何もせずに戻る（ソースで確認し、下の実際の窓でも確かめた）。窓が閉じた後はプロセスが終わるので、待つスレッド（daemon）も残らない。
  - 確かめたこと（2026-12-11）：`tests/ddviewer/desktop/test_viewer_window.py` で、`_Api.choose` を pywebview と同じ形（別のスレッドで呼び、戻った後に同じスレッドで窓の状態を読む）で呼ぶと、その時点では表の画面を読み込んでおらず、スレッドが終わった後に読み込むこと（変更の前は失敗した）。開発環境の本物の窓（`_run`。Windows 11 Pro 26200、pywebview 6.2.1、WebView2 158.0.4370.61。OS のダイアログだけを差し替えて Parquet ファイルを返し、`Open file…` のボタンは `evaluate_js` でクリック）で、変更の前は `_returnValuesCallbacks.choose.<id>` の `JavascriptException` がスレッドの未処理の例外になり、変更の後は出ないこと（3 回）。ダイアログの中で窓を閉じてから Parquet ファイルを返すと、後に回した `load_url` は閉じた窓に対して走り、例外を出さずに戻ること。未確認：exe と本物の OS のダイアログでの操作。

### タイトルバー（2026-12-10 ユーザー判断・決定。Issue #577）

- ddviz のタイトルバーの仕組み（[ddviz 仕様](spec.md) の「アプリメニュー」の「タイトルバー」）を `ddcommon.desktop.titlebar.TitleBar` に移して使う。ページ側の段の高さとボタンの幅を受け取る部分（`window.ddvizCaption`、`--caption-buttons-width`・`--caption-row`）は `ddcommon/static/caption.js`、段とメニューの CSS は `ddcommon/static/titlebar.css`（[ddviz 仕様](spec.md) の「共有部分と Viewer のパッケージ」）。
- 段の左から：`…`（アプリのメニュー。`title` と `aria-label` は `Menu`）、窓のタイトル、OS の最小化・最大化・閉じるボタン。段の印は表の画面の `index.html` とスタート画面にあり、`static/app_menu.js` の `mountAppMenu` がメニューとタイトルを付ける。`Opening…` の画面は段とタイトルだけ（メニューは無い）。
- 窓のタイトル：段に収まらなければ、パスの途中のフォルダを先頭から順に `…` にする（先頭のドライブ（`C:\`、`\\server\share\`、`/`）と末尾のファイル名かフォルダ名は残す。`shortenTitle`）。`C:\…\<名前>` でも収まらなければ、CSS の `text-overflow` で末尾を省く。全体は `title` に出す。段の幅が変わるたびに（`ResizeObserver`）求め直す。
- `--port`（ブラウザ）：OS のボタンは無いが、同じ段（高さ 30 CSS px。`html:not(.desktop)` は右の余白 0）と `…` メニューを出す（E2E が `…` メニューを使うため。ddviz の `--port` は段を出さないが、Viewer は帯が無いので操作の入口が要る）。窓だけの項目は出さない。
- 色：段の色は `theme.css` の `--viewer-titlebar-bg`（ライト `#f3f3f3`（ddviz の段と同じ）、ダーク `#1c2128`（`--viewer-raised-bg` と同じ面の色））。段とメニューの色は `ddcommon` の `titlebar.css` が読む `--titlebar-*` の変数で、`theme.css` が Viewer の変数から決める（ライトとダークで替わる。ddviz は変数を決めず、`titlebar.css` の既定の明るい色のまま）。
- OS のボタンと上端の帯の色（`TitleBar` に渡す `CaptionColors`）：窓を開くときに 1 回だけ OS の「アプリのモード」（`HKCU\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize` の `AppsUseLightTheme`。`ddviewer.desktop.theme.caption_colors`）を読み、0 ならダーク（`DWMWA_USE_IMMERSIVE_DARK_MODE` 1、`DWMWA_CAPTION_COLOR` `#1c2128`）、それ以外と読めないとき（値やキーが無い、数でない、Windows 以外）はライト（0、`#f3f3f3`）。開いている間に OS の設定を変えても、OS のボタンは追従しない。ページの CSS（段も）は追従する（ユーザー判断）。
- 確かめ方：`tests/ddviewer/desktop/test_viewer_caption_colors.py`（偽の `winreg` で、ライト・ダーク・読めないとき）、`tests/ddviewer/test_viewer_theme.py`（`CaptionColors` の色が `theme.css` の `--viewer-titlebar-bg` と同じこと、`titlebar.css` の読む `--titlebar-*` をすべて `theme.css` が決めること）、`tests/js/test_viewer_menu.py`（短いパスと長いパスの表示と `title`）、`tests/e2e/test_viewer_colors.py`（ダークで段と `…` メニューと右クリックのメニューが暗く、文字が読めること）。窓の中の操作（ドラッグ、最大化、スナップ、リサイズ）と、ダークのテーマの PC での OS のボタンの色は確かめていない（下の「未確認事項」）。

### `…` メニュー（2026-12-10 ユーザー判断・決定。Issue #577）

表の画面の項目（上から。`—` は区切り線）：

- `Open file…`、`Open folder…`、`Open in ddviz`（窓だけ）
- —
- `Add column by expression…`、`Flag duplicates…`、`Join…`、`Filter rows by expression…`（Issue #579。下の「行のフィルタ」）
- —
- `Save as…`
- —
- 関連付けの 1 項目（窓だけ。下の「.parquet との関連付け」）

- スタート画面の項目：`Open file…`、`Open folder…`、—、関連付けの 1 項目。加工と保存は出さない。スタート画面の `Open file…`・`Open folder…` はその窓で開く（`choose`）、表の画面のものは新しいプロセスで開く（`open_new`）。
- 窓だけの項目を除いた後に端に来る区切り線と、続く区切り線は出さない（`shownItems`。`--port` の表の画面は `Add column by expression…`、`Flag duplicates…`、`Join…`、`Filter rows by expression…`、—、`Save as…`）。
- 操作は Issue #558 の `Transform` のメニューと同じ：クリックか Enter・Space で選び、Esc（`…` にフォーカスを戻す）と外側の押下で閉じ、開くと有効な最初の項目にフォーカスを移す。`setOff(name, reason)` で理由つきで無効にできる（理由は `title`）。加工か保存が走っている間は加工と保存の項目を無効にする（`setRunning`）。開いている間に変わっても追従する。
- 部品は `static/app_menu.js`（`mountAppMenu`、`PopupMenu`、関連付けの項目の `associationItem`）と、関連付けの結果のダイアログの `app_menu.css`。スタート画面（サーバーの無い `html=` のページ）は `ddviewer.desktop.window.start_page` が中身を埋めて使うので、`app_menu.js` は何も import しない。
- なくしたもの：ツールバー（`header.viewer-toolbar`）、`Transform` のボタンとメニュー（`transform_menu.js`）、関連付けの 2 項目のメニュー（`association_menu.js`）、`Added columns…` のダイアログ（`added_columns_dialog.js`）。

### 色と OS のダークモード（2026-12-10 決定。Issue #575）

- Viewer の画面全体（表の画面、スタート画面、`Opening…` の画面）は OS の色の設定（ライト・ダーク）に従う。アプリの中で切り替える設定は作らない。
  - 理由：表の部品（`large_table.css` の `@media (prefers-color-scheme: dark)`）と窓のタイトルバーはすでに OS に従っていて、まわりだけ明るいと中途半端に見える（ユーザー判断）。切り替えは部品の `data-dt-theme` で後から足せる。
- Viewer 自身の色は `static/theme.css` の `:root` の CSS 変数（`--viewer-*`）にまとめ、ほかの CSS は変数だけで書く。`@media (prefers-color-scheme: dark)` では変数の値だけを替える。部品の `--dt-*` は上書きしない（部品が自分で従う）。
- `:root` に `color-scheme: light dark` を置き、標準のボタン・入力欄・ラジオ・スクロールバーも OS に従わせる。`body` の背景と文字、`<dialog>` の背景と文字も変数で明示する。
- 変数は役割ごとに 1 つ。ダークの値は表の部品のダークの値に揃える（表とまわりの暗さを揃えるため）。

| 変数 | 役割 | ライト | ダーク（出どころ） |
| --- | --- | --- | --- |
| `--viewer-fg` | 文字 | `#000` | `#e6edf3`（`--dt-fg`） |
| `--viewer-muted` | 弱い文字（join の情報） | `#555` | `#9aa5b1`（`--dt-muted`） |
| `--viewer-disabled` | 使えないメニューの項目 | `#999` | `#6e7681`（部品に無い。弱い文字より暗くする） |
| `--viewer-bg` | 面の背景 | `#fff` | `#0d1117`（`--dt-bg`） |
| `--viewer-raised-bg` | 浮く要素（メニュー、候補の一覧、ダイアログ）の背景 | `#fff` | `#1c2128`（`--dt-menu-bg`） |
| `--viewer-border` | 枠線と区切りの線 | `#d0d0d0` | `#30363d`（`--dt-border`） |
| `--viewer-accent` | アクセント（待つ間の輪） | `#1a73e8` | `#4c9aff`（`--dt-accent`） |
| `--viewer-accent-soft` | 項目のホバーと選択の背景 | `#e8f0fe` | `#1b2a40`（`--dt-accent-soft`） |
| `--viewer-danger` | エラーの文 | `#b00020` | `#f47067`（`--dt-danger`） |
| `--viewer-notice-bg`・`--viewer-notice-border` | 表の上の案内の帯の背景と下の線 | `#fef7e0`・`#f0d78c` | `#272115`・`#4d3b11`（部品に無い。黄みの暗い色） |
| `--viewer-shadow` | 浮く要素の影 | `0 2px 8px rgb(0 0 0 / 18%)` | `0 4px 16px rgb(0 0 0 / 50%)`（`--dt-menu-shadow`） |
| `--viewer-titlebar-bg` | タイトルバーの段（Issue #577） | `#f3f3f3`（ddviz の段） | `#1c2128`（`--viewer-raised-bg` と同じ） |
| `--viewer-titlebar-hover` | 段の `…` のホバー（Issue #577） | `rgb(0 0 0 / 8%)`（ddviz の段） | `rgb(255 255 255 / 8%)` |

- ライトの値：面の背景・浮く要素の背景・案内の帯・文字・アクセントは Issue #575 の前の値のまま。役割ごとに 1 つにしたので、前は場所ごとに違った灰色をまとめた：弱い文字（`#444`・`#555`・`#666` → `#555`）、線（`#c8c8c8`・`#d0d0d0`・`#ddd`・`#eee` → `#d0d0d0`）、エラー（スタート画面の `#b3261e` → `#b00020`）、スタート画面と `Opening…` の文字（`#333` → `#000`）。
- スタート画面と `Opening…` の画面（サーバーの無い `html=` のページ）は `ddviewer.desktop.window.start_page`・`loading_page` が `theme.css` の中身を埋めて使う。表の画面は `index.html` が最初に `/static/theme.css` を読む。
  - 理由：同じファイルを埋めれば、変数を 2 か所に書かずに済む。`viewer.css` の一部を切り出して埋めるより、ファイルを分ける方が壊れにくい。
- 確かめ方：`tests/ddviewer/test_viewer_theme.py`（変数の定義の外に `#xxx`・`rgb(` が無いこと（スタート画面と `Opening…` の画面が埋める `ddcommon` の `titlebar.css` は除く。その色は `theme.css` の `--titlebar-*` が決める）、どの変数にもダークの値があること）、`tests/e2e/test_viewer_colors.py`（ダークで面の相対輝度 0.1 以下・文字とのコントラスト比 4.5 以上・標準の入力欄とボタンの背景 0.2 以下、ライトで前の色のまま）。

## 表の読み出し（2026-12-07 決定。Issue #551。5-2）

- UI のサーバー（`ddviewer.server`）の経路（部品の README の取り決めどおり）：
  - `GET /api/table/info` → `TableInfo` の JSON（列の名前と型、行数）。最初の 1 回だけ子に読ませ、サーバーが持つ（データセットはプロセスの間変わらない）。
  - `POST /api/table/read`（`ReadRequest`）→ `ReadResponse` か `{"seq": n, "cancelled": true}`。
  - `POST /api/table/stats`（`ColumnStatsRequest`）→ `ColumnStatsResponse` か取り消し。
  - `POST /api/table/cancel`（`CancelRequest`）→ 本文の無い 204（部品は読まない）。
  - 本文は部品の `from_json` で検査し、誤りは 400 `{"error": "<誤り>"}`。表に合わない要求（無い列の並べ替え、列の種類が取らないフィルタ、読めない境界、無い列の集計、断る式のフィルタ（下の「行のフィルタ」））は子が 400 の文を返す。子の失敗（読めないファイルなど）は 500 `{"detail": "<子の文>"}`。
    - 400 の本文の鍵は `error`（2026-12-10 決定。Issue #579。それまでは `detail`）：部品は 400 の答えの `error` を読み、式のフィルタを断られたときにその文を `onError` に渡す（ddviz の表の経路と同じ鍵）。
  - ページは `mountLargeTable(element, { infoUrl, readUrl, statsUrl, cancelUrl })` にこの 4 つを渡す。部品の静的ファイル（`STATIC_DIR`）はサーバーの `/large/` から、Viewer のページの JS・CSS は `/static/` から配る。
- 子のプールは 2 つ：`table`（info と read）と `stats`（集計。式のフィルタの検査も。Issue #579）。5-5 で 3 つ目の `transform`（加工）を足した（下の「加工」。Issue #558）。
  - 理由：部品は読み出しと集計を同時に送り、プールにタスクを渡すとそのプールで走っているタスクを kill するため（ddviz の #544 と同じ）。読み出し同士は、新しい読み出しが古いものを kill してよい（部品は最新の `seq` の応答しか使わない）。待機プロセスが 2 つ常駐する（約 50MB ずつ）のは受け入れる。
  - `table` の子は常駐する（2026-12-10 決定。Issue #568）：`table` のプールは答えた子を使い回す（`WorkerPool(reuse=True)`。子は `--reuse` を付けて起動する。仕組みは [ddviz の仕様](spec.md) の「UI のサーバーと使い捨てプロセスの通信」の「答えた子の使い回し」）。最初の読み出しの後は、`table` の待機プロセスに加えて、読み手を持った子が 1 つ常駐する（メモリは下の「計測（2026-12-10。Issue #568）」）。新しい読み出しが走っている読み出しを kill すると、次の読み出しは待機プロセスが受けて読み手を作り直し、その子が次から使い回される。`stats`・`transform` のプールは使い捨てのまま。
    - 理由：横長の表（10 万列）は、読み手を作るときのフッタの解析が 1 回約 0.4 秒かかり（下の「計測（2026-12-07。Issue #558）」）、子をタスクごとに起動すると読み出しのたびにかかった。解析は子のプロセスの中でしか使い回せず、スキーマだけを渡しても値を読むときにフッタ（行グループの位置）が要る。待機の子に先に読み手を作らせる案は、続けて読むと待機の子の起動が間に合わず効かない。
    - 取り消しは変えない：新しい読み出しは走っている読み出しの子を kill する（子の中の `LargeTableReader.cancel(seq)` に替えない）。スクロールで読み出しが重なると、そのたびに次の子が読み手を作り直す。
- 取り消し：`POST /api/table/cancel` の `seq` の要求がプールで走っていれば、そのプールの `cancel()` で子を kill し、元の要求には `{"seq": n, "cancelled": true}` を返す。走っていない（まだ始まっていない・終わった）`seq` は何もしない。どのプールがどの `seq` を走らせているかは、プールへの渡しと取り消しを 1 つのロックの中で行って持つ（取り消しが、その間に渡された新しいタスクを kill しないため）。
- 終わるとき（窓を閉じた、`--port` の Ctrl+C）（2026-12-07 決定。Issue #551 のレビュー）：サーバーは走っている要求を `SHUTDOWN_SECONDS`（1 秒。`ddviewer.server.app`）だけ待ち、終わらなければ取り消す（uvicorn の `timeout_graceful_shutdown`）。その後のアプリの終了処理で、プールの子を kill し、Job とログを閉じる。取り消した要求はログに `CancelledError` の例外として残る。
  - 理由：uvicorn は既定では走っている要求の終わりを無期限に待ち、アプリの終了処理（子を止める処理）はその後に走る。期限が無いと、並べ替えなどの長い計算の間に窓を閉じても、計算が終わるまで親・子・キャッシュのフォルダが残る。
  - 確かめたこと（2026-12-07、Windows 11 Pro 10.0.26200）：9000 万行のファイルの文字列の列の並べ替え（そのままなら約 2.0 秒で 200）を読み出し、0.4 秒後に窓の終了処理（`_App.stop`）を呼んだ。終了は 1.17 秒で返り、読み出しは 500（取り消し）、子のプロセスもプロセスのキャッシュのフォルダも残らなかった。
- 子への受け渡しは `ddviewer.server.broker.TableBroker`。ddviz の `TaskBroker` は移さない。
  - 理由：ddviz の `TaskBroker` は 6 つのプール・進捗のイベント・重い処理の枠を持ち、Viewer に要らない。
- 子の入口 `ddviewer.workers.worker` は ddviz の `ddviz.workers.worker` と同じ取り決め（`ready`、標準入力から 1 行のタスク、`done`・`error`）で、子が起動した後に `ddviewer.compute` を import する。タスクは `ddviewer.compute.tasks.answer` が `op` で振り分ける（表の `info`・`read`・`stats`・`filter-check`（Issue #579）と、式の列の `expression-check`・`expression-write`、重複のフラグの `duplicate-write`（Issue #559）。2026-12-07。Issue #558。入口は `ddviewer.shared` を import できない：`tests/test_layers.py`）。答えは `done` に載せる（`{"type": "done", "answer": {"response": ...}}` か、表に合わない要求の `{"answer": {"error": ...}}`）。プールが足す `out` は使わない。`--reuse`（`ddviewer.workers.worker.REUSE`）を付けて起動した子（`table` のプールの子）は、`done`・`error` の後も次の行を読み、標準入力が閉じたら終わる（2026-12-10。Issue #568）。
  - 理由：答えは 1 つの JSON で、ddviz のように結果のファイルを書いて読む手間が要らない。
- 子は、開くパスの Parquet ファイルの一覧（`ddcommon.shared.inputs` で求めた絶対パス。UI のサーバーが起動時に 1 回求めてタスクに入れる）を `LargeTableReader` に渡して答える。並べ替えとフィルタのキャッシュはプロセスのフォルダ（下の「キャッシュの置き場所」）に残り、後のタスクが使う。
  - 読み手の使い回し（2026-12-10 決定。Issue #568）：子は最後に作った読み手を 1 つだけ、キー（ファイルの一覧・`cache_dir`・加工の `cache_key`。加工が無ければ `None`）とともにプロセスの中に持つ（`ddviewer.compute.table.table_reader`）。次のタスクのキーが同じならその読み手で答え、違えば作り直して持ち替える（前の読み手は捨てる）。`table` の子は使い回される（上の「子のプール」）ので、`info` と `read` は同じ読み手で答え、スキーマと行数を読み直さない。使い捨ての `stats` の子は、今までどおりタスクごとに読み手を作る。
    - 加工を足すか外すとキーが変わる（`cache_key` に加工の一覧が入る）ので、古い読み手で新しい加工の列を読まない。
    - データセット（開いたパスの下のファイル）はプロセスの間変わらないとみなす（`GET /api/table/info` の答えを持つのと同じ前提）。
    - 持つのは最後の 1 つだけ：加工を足し外ししたときに古い読み手のメモリを持ち続けない。
- ddviz の「同時利用の制限」と「重い処理の枠」は使わない（下の「子プロセスとメモリ」）。
- タイムゾーン付きの日時の列（例：`Datetime("us", "Asia/Tokyo")`）も読める。セルはその列のタイムゾーンの壁時計の時刻（`%Y-%m-%d %H:%M:%S`、オフセットなし）（2026-12-08。Issue #567）。部品の読み手は Python の値にしてから書くので、Windows（OS に IANA のタイムゾーンのデータが無い）では `tzdata` が要る。依存と exe に入れる（[ddviz の仕様](spec.md) の「リリースの exe」の「タイムゾーンのデータ」）。確かめは `tests/ddviewer/compute/test_viewer_table_task.py`（OS のデータを隠して読む）と `packaging/smoke.py` の `check_viewer_time_zones`。
- アクセスログ：窓の起動では uvicorn のアクセスログをログ（下の「ログ」）に書く（表の要求とその状態を後で見るため）。最初の URL のクエリ（トークン）はログに書かない（`ddviewer.desktop.window.WithoutQuery`。Viewer の経路はクエリを取らないので、クエリをまるごと落とす）。

## 列の索引（2026-12-06 ユーザー判断・2026-12-07 決定。Issue #551。5-2）

- 部品の `mountColumnIndex(indexElement, table, { jumpable: true })` を使う。部品が ddviz の #509 の操作をそのまま持つ：入口は項目の左クリック（シングルクリック）だけ、押すとその列の左端が行番号の列の右端に来て縦のスクロールは変えず、見出しを 1.5 秒強調する、後のクリックが勝つ。
- 写し方（2026-12-07 決定）：Viewer の表は常に窓の表の領域いっぱいに出ていて、ddviz の「描画領域いっぱいに広げる」に当たる状態が無い（畳む・元の高さに戻すが無い）。そのため、ddviz で「いっぱいに広げている間」に当たる状態が常に続いているとみなし、索引は常にジャンプできる（`jumpable: true` のまま、`setJumpable(false)` を呼ばない）。
  - 理由：Viewer にはジャンプできない状態を作る理由が無い。部品の既定も `jumpable: true`。
- `Added columns only`（2026-12-10 ユーザー判断・決定。Issue #577）：索引の上のチェックボックス。オンのとき、索引は足した列（加工の一覧の列。join はその列すべて。置き換えた列も。Issue #578）だけを出す（部品の `setShown`。検索と一緒に効く）。足した列が無いときは無効（そのときはオフに戻す。無効のままオンだと索引が空になり、外せないため）。表を作り直した後もオン・オフを保つ。
- 足した列の項目の `title` に、加工の種類と説明を 1 行足す（部品の `describe`。`static/added_columns.js` の `describeTransform`）：`Expression: <式>`、`Duplicates: <選んだ列（, で区切る）> (<重複の値> / <一意の値>)`、`Join: <結合する表のパス> (by keys: <表の列> = <結合する表の列>, …)` か `Join: <結合する表のパス> (by rows)`、`Transformed: <式>`（置き換え。Issue #578。同じ列を足した加工や前の置き換えがあっても、最後の置き換えの 1 行だけ）。
- 列の右クリックのメニュー（2026-12-10 ユーザー判断・決定。Issue #577。`static/column_menu.js`）：表の見出しのセルと索引の項目で右クリックすると、その列のメニューを出す（部品の `data-column` で列の位置を知る）。ほかの場所の右クリックは今のまま（窓は既定の右クリックメニューを出さない）。
  - 項目：`Transform column…`（Issue #578。下の「列の置き換え」）、`Remove`。`Transform column…` はどの列でも有効（列の名前をまだ知らない間だけ無効）。`Remove` は足した列と置き換えた列にだけ有効で、ほかの列では無効（`title` に `Only added or transformed columns can be removed.`。Issue #578 で置き換えた列も外せるようにしたので文を変えた。それまでは `Only added columns can be removed.`）。操作は `…` メニューと同じ（`PopupMenu`）。
  - `Remove` は、その列を足した加工か、その列を最後に置き換えた加工を外す（`DELETE /api/transforms/{id}`。join の列なら join で足した列をすべて。置き換えた列なら最後の置き換えだけを外し、前の値に戻る）。確かめは出さない（`Added columns…` の `Remove` と同じ。作り直せる）。外せたら案内を消し、表と索引を作り直して加工の一覧を読み直す。409・404 の文と届かなかったときの文は表の上の案内の帯に出す。

## 行のフィルタ（2026-12-10 ユーザー判断・決定。Issue #579）

- `…` メニューの `Filter rows by expression…` で polars の式を書き、表の表示をその式に合う行だけにする。列ごとのフィルタでは書けない `or` や列どうしの比べ合い（`pl.col("a") > pl.col("b")`）のため（ユーザー判断）。
- 形：表の部品の view の式のフィルタ（ribuka/awesome-datatable#59。依存の v0.2.1 に入っている）で表示だけ絞る。行の数と順を変える加工にはしない（ユーザー判断）。
  - 理由：行番号と足した列のファイルが、元の表と同じ行の数と順に頼る（上の「加工の一覧」）。行を減らす加工は土台を作り直すことになる。
- 式：書き方と許可リストは式の列と同じ（`ddcommon.shared.flagexpr.check_expression`。`.alias` は書けない。10,000 文字まで）。式のフィルタは 1 つ（複数の条件は 1 つの式の中で `&`・`|`）。
  - 読める列は表の全列：元の列と足した列のすべて（式の列と重複のフラグも）。加工の読める列の制限（上の「transform のプールと 1 度に 1 つ」）は無い。
    - 理由：式のフィルタは表示だけで、ほかの加工が頼る列を作らない（外す順の制約が生まれない）。
  - 結果は Boolean でなければ断る。結果が null の行は出さない。列ごとのフィルタとは AND。並べ替えは絞った後の行に効く。列のメニューの集計は式のフィルタで変わらない（部品の取り決め）。
- 値（NaN）：式はそのまま `LazyFrame.filter` に当てる（部品が当てる）。読む float の列の NaN を null にしない（式の列と違う。列の置き換えと同じ）。polars は NaN をどの数よりも大きいとして比べるので、`pl.col("a") > 1` は `a` が NaN の行を残す。
  - 理由：Issue の受け入れ条件の「polars で同じ式で絞った行と同じ」。式の列が NaN を null にするのは ddviz の式のフラグと同じ値を作るためで、行を選ぶだけのフィルタは polars の `filter` と同じ行を出すほうが、ユーザーが polars で確かめた結果と合う。
- 子：表の読み手（`LargeTableReader`）に `compile_expression` として `ddviewer.compute.table.RowFilter` を渡す（部品の `LargeTableReader` の引数。写しは作らない（`copy_mode="never"`）。UI のプロセスは polars を import しない）。`RowFilter` は、構文と許可リスト（`check_expression`）→ 読む列が表にあるか（無ければ `Column not found: <列>`、位置はその `pl.col(...)`）→ polars の式を組む（`ddcommon.compute.flagexpr.flag_expression`。型を揃えない。組めなければ `The expression filter cannot be used: <polars の文の最初の行>`）。その後、部品が表のスキーマの空の表に式を当てて、当てられなければ `The expression filter cannot be used: <polars の文の最初の行>`、Boolean でなければ `The expression filter must give true or false (it gives <型>).`（部品の文）。
  - 読み出しと集計：子は `read`・`stats` の前に部品の `expression_filter` で式を確かめ、断れば表に合わない要求と同じ 400 `{"error": <文>}` を返す（上の「表の読み出し」）。部品の `read` は断る式で `ValueError` を投げ、そのままでは子の失敗の 500 になり、ページの部品は 400 でしか式を外さないため。
  - 値で失敗する式（文字列の列の数でない値の strict な `cast` など）は、空の表に当てる検査を通り、行を絞るときに初めて失敗する。式のフィルタのある読み出しで polars が失敗したら、子は 400 `{"error": "The expression filter cannot be used: <polars の文の最初の行>"}` を返す（PR #620 のレビュー）。ページの部品は式を外して前の状態に戻り、ページは帯を消して文を出す（下の「表の作り直し」と同じ）。
    - 理由：500 だと部品は前の状態に戻るが `onError` を呼ばず、帯が新しい式を出したまま、表は前の行を出すことになる。
    - 集計は式のフィルタで絞らない（部品の取り決め）ので、値で失敗することは無い。
- 検査の経路：`POST /api/table/filter/check`（本文 `{"expr"}`）→ 200 `{"ok": true}` か `{"ok": false, "message", "start", "end"}`（式の列の検査と同じ形）。本文が `{"expr": <文字列>}` でなければ 400 `{"error"}`。段は、書いたままの文の `RowFilter`（位置は書いたままの文の位置。空と空白だけは `check_expression` の文）→ 部品の `expression_filter`（結果の型）。
  - 式の列の検査（`POST /api/transforms/expression/check`）は使わない：`Name` が要る、加工の読める列しか読めない（足した式の列と重複のフラグを読めない）、加工を作っている間は 409 になる。
  - プールは `stats`。待機プロセスは増やさない。
    - 理由：`transform` のプールは、加工を作る子を kill するか 409 で断ることになる。`table` のプールは、走っている読み出し（並べ替えなど）を kill する。4 つ目のプールは待機プロセスが 1 つ増える。`stats` の集計は列のメニューを開いたときだけ走り、ダイアログ（modal）を開いている間は列のメニューを開けない。
    - 集計と検査は互いに kill する。kill された検査は 409 `{"detail": "cancelled"}`（ダイアログは文に出し、打ち直すと検査し直す）。
    - `stats` の子は使い捨てなので、検査のたびに読み手を作る（スキーマと行数を読む。10 万列の表で約 0.4 秒。下の「計測（2026-12-07。Issue #558）」）。打つのが止まってから 300ms 後の検査なので受け入れる。
- 画面：
  - `…` メニューの `Join…` の下に `Filter rows by expression…`（スタート画面には出さない）。加工ではないので、加工が走っている間も無効にしない（`runs` を付けない）。
  - ダイアログ（modal）：式の列と同じ部品（`static/expression_dialog.js` の `ExpressionDialog`、`mode: "filter"`。クラスは `viewer-filter-dialog`）。見出しは `Filter rows by expression`、式の欄と誤りの欄、`Name` の欄は無い。ボタンは `Apply`・`Clear`・`Cancel`。開くと今の式が入っていて、あればすぐ検査する。`Clear` は式のフィルタがあるときだけ有効。打つたびの検査（300ms 待つ）、誤りの位置のクリック、Ctrl+Enter（`Apply`）、Escape は式の列と同じ。`Apply` は検査が通ったときだけ有効で、閉じて部品の `setExpressionFilter(<式>)` を呼ぶ。`Clear` は閉じて `setExpressionFilter(null)`。
  - 表の上の帯（`#row-filter`。`static/row_filter.js` の `mountRowFilter`）：式のフィルタがかかっている間、タイトルバーの段の下に `Rows filtered by: <式>`（前後の空白を除いた式。1 行に収まらなければ末尾を省き、全体は `title`）と `Edit`（ダイアログを開く）・`Clear` を出し続ける。1 度だけの案内（上の「加工」の「画面」）とは別の帯で、両方あれば式のフィルタの帯が上。色は `--viewer-accent-soft` の面と `--viewer-border` の下線。
- 表の作り直し：加工を足す・外すと表を作り直す（並べ替えと列ごとのフィルタは初期に戻る。上の「加工」の「画面」）。式のフィルタは、作り直した表にすぐかけ直す。
  - かけ直しが断られたら（式が読む足した列を外したなど）、部品が式を外して前の状態に戻り、ページは帯を消して、表の上の案内の帯に `The expression filter was cleared: <部品に渡った文>` を出す（例：`Column not found: twice`）。`Apply` が断られたときも同じ。
- 保存：`Save as…` は今のまま全行を書く（式のフィルタは反映しない。列ごとのフィルタと同じく、部品に今の view を外から読む API が無い）。
- 確かめ：`tests/ddviewer/server/test_viewer_row_filter_api.py`（`(pl.col("a") > 1) | (pl.col("b") == "x")`、`pl.col("a") > pl.col("c")`、文字列の式、行の残らない式、式の列と重複のフラグを読む式で、表の読み出しの行番号と値を `pl.scan_parquet(...).filter(...)` と比べる。NaN と null を含み、行グループをまたぐ。列ごとのフィルタとの AND と並べ替え、断る式の 400 と検査の文、値で失敗する式（検査は通り、読み出しは 400）、読む列を外した後の 400、加工を作っている間の検査）、`tests/js/test_viewer_transforms.py`（ダイアログと帯）、`tests/e2e/test_viewer_row_filter.py`（`…` メニューから式をかけて行数が変わり帯が出る。式の列を足してもかかったまま。`Clear` で戻る。式が読む足した列を外すと式が外れ、文が出る。値で失敗する式も外れ、文が出る）、`tests/e2e/test_viewer_menu.py`（メニューの項目）。

## パッケージの中の置き場所（2026-12-07 決定。Issue #551。5-2）

[ddviz 仕様](spec.md) の「パッケージ構成」のサブパッケージの規則に従い、使うものだけを作る。

| モジュール | 中身 |
| --- | --- |
| `__main__.py` | 引数、`--port`、`--worker`、2 つ目以降のパスの起動、開けないパスのメッセージ |
| `desktop/window.py` | 窓、スタート画面、`Opening…` の画面、ダイアログ、窓の JS API（`_Api`。join の結合する表を選ぶ `choose_join` は Issue #560、保存の書く先を選ぶ `choose_save` は Issue #561）、ログ（`RunLog`）、アクセスログからトークンを落とす |
| `desktop/launch.py` | 自分の起動と ddviz の起動のコマンド、ddviz.exe が無いときの文 |
| `desktop/cache.py` | プロセスごとのキャッシュのフォルダの作成と掃除、プロセスが動いているか |
| `desktop/appdir.py` | アプリの名前（`ddviewer`）、`%LOCALAPPDATA%\ddviewer`、メッセージボックス |
| `desktop/association.py` | `.parquet` の関連付け（HKCU）：書く値、外すもの、メニューの状態、レジストリの取り決め（`Registry`）と `winreg` の実装（`WinRegistry`）、エクスプローラーへの知らせ（Issue #553） |
| `server/app.py` | `create_app`：トークン（Cookie の名前）、ページ、静的ファイル、子の Job（メモリの上限）、終了時に子を止める |
| `server/api_table.py` | 表の 4 つの経路と式のフィルタの検査の経路（`TableAnswers`。表の列を持ち、加工が変わったら捨てる。検査は Issue #579） |
| `server/api_transforms.py` | 加工の経路（下の「加工」。Issue #558。重複のフラグと加工が読める列の経路は Issue #559、join の経路は Issue #560、保存の経路は Issue #561） |
| `server/transforms.py` | 加工の一覧、1 度に 1 つ、加工を作る流れ（`_make`。検査、子での書き出し、取り消しと後始末）、式の列・重複のフラグ・join の作成、結合する表の読み込み、外すときの依存、保存（`Transforms`。Issue #558・#559・#560・#561） |
| `server/duplicates.py` | 重複のフラグの検査（列、値の文字、同じ定義、行数の上限）と既定の名前・値の文字（Issue #559） |
| `server/join.py` | join の検査（種類とキー、1 つまで、キーの列、行の数）と、読んだ結合する表（`JoinSource`）（Issue #560） |
| `server/save.py` | 保存の書く先の検査（絶対パス、フォルダ、表の読むファイル）、既定の書く先、一時の名前（Issue #561） |
| `server/broker.py` | 3 つのプールへの受け渡しと、`seq` での取り消しとプールの取り消し（`TableBroker`） |
| `server/page.py` | ページ（開いているパス、窓のときの印とタイトル） |
| `shared/dataset.py` | 開くパスが開けるか、Parquet ファイルの一覧、名前 |
| `shared/tasks.py` | 子に渡すタスクの形（`TableTask`、式の列の `ExpressionCheckTask`・`ExpressionWriteTask`、重複のフラグの `DuplicateWriteTask`（Issue #559）、join の `JoinSourceTask`・`JoinTask`（Issue #560）、保存の `SaveTask`（Issue #561）） |
| `shared/transforms.py` | 加工の 1 件の形（`Transform`。ファイルを持たない行の順の join の列は `JoinedFiles`。Issue #560）、足した列のファイルとその作業フォルダ（`work_folder`。Issue #559）の名前、`cache_key`（Issue #558）、表の読むファイルの一覧（`read_files`。Issue #561） |
| `compute/tasks.py` | 子のタスクを `op` で振り分ける（子の入口が `ddviewer.shared` を import できないため。Issue #558） |
| `compute/table.py` | `LargeTableReader` で表のタスクに答える（加工があれば加工した表で）。式のフィルタの式を作る `RowFilter` とその検査（Issue #579） |
| `compute/transforms.py` | 加工した表の LazyFrame（`table_frame`）、式の列の型の検査と書き出し（Issue #558）、保存の書き出し（Issue #561） |
| `compute/duplicates.py` | 重複のフラグの書き出し（`polars_helpers.flag_duplicates_on_disk`。Issue #559） |
| `compute/join.py` | 結合する表を読む（`LargeTableReader` の `info`）、キーと型と重複の確かめ、キーの join の書き出し（`polars_helpers.merge_on_disk`）、同じ名前の列を比べる、行の順の join の足す列（Issue #560） |
| `workers/worker.py` | 子の入口 |
| `static/` | ページの `index.html`・`viewer.js`・`viewer.css`、色の変数の `theme.css`（スタート画面と `Opening…` の画面も中に埋めて使う。Issue #575）、タイトルバーの `…` メニューと関連付けの項目の `app_menu.js`・`app_menu.css`（スタート画面も中に埋めて使う。Issue #577）、列の右クリックのメニューの `column_menu.js`、足した列の説明の `added_columns.js`（Issue #577）、加工の `expression_dialog.js`・`transform_send.js`・`transform.css`（Issue #558）、重複のフラグの `duplicate_dialog.js`、列を選ぶ欄の `column_field.js`、表の上の 1 度だけの案内の `transform_notice.js`（Issue #559）、表の上の式のフィルタの帯の `row_filter.js`（Issue #579）、join の `join_dialog.js`（Issue #560）、保存の `save_dialog.js`（Issue #561） |

## 加工（2026-12-06 ユーザー判断・2026-12-07 決定。Issue #558。5-5 の 1）

5-5 は、表の画面に加工（式の列を足す・別のファイルと join する・任意の列の組で重複を抽出する）と結果の保存を足す項目で、4 つの Issue に分けた。Issue #558 は、3 つの加工が共通に使う土台（加工の一覧、加工した結果を表で読む経路、`Transform` のメニュー、足した列を外す）と、最初の加工の式の列。重複の抽出（#559）・join（#560）は、この土台に加工の種類を足す。結果の保存（#561）は、加工した表を新しい Parquet ファイルに書き出す（下の「保存」）。

前提（ユーザー判断）：

- 列の加工・join・重複の抽出はアプリ側に置く。重い polars の処理（ディスクを使った重複の抽出など）は ribuka/polars-helpers に置く。
- Viewer も UI のプロセスは polars を import しない。加工は子プロセスで動かす。
- 加工の画面は、Viewer の最初の版とは別の版で出す（ゲート③）。

### 加工の一覧（2026-12-07 決定。Issue #558）

- 加工は、UI のサーバーがプロセスの間だけメモリに持つ、作った順の一覧（`ddviewer.server.transforms.Transforms`）。1 件（`ddviewer.shared.transforms.Transform`）は、識別子（作った順の整数。1 から。作れなかった加工は番号を使わず、外した加工の番号はもう使わない）、種類（`"expression"`、`"duplicate"`（Issue #559）、`"join"`（Issue #560）、`"replace"`（Issue #578））、定義（式の列なら `{"name", "expr"}`、重複のフラグなら `{"name", "subset", "labels"}`、join なら `{"path", "by", "keys"}`、置き換えなら `{"column", "expr"}`）、足した列の名前（置き換えは置き換える列の名前）、読む列（置き換えは置き換える列も読む列に数える）、足した列のファイル（行の順の join は持たない）、ほかの加工から読めるか（`readable`）、ファイルを持たない加工の列の読み方（`joined`。行の順の join の結合する表のファイルと名前の対応）、足した列を作るときに読んだ表のほかのファイル（`sources`。join の結合する表のファイル。保存が上書きを断るのに使う。Issue #561）を持つ。
  - 窓を閉じると消える。同じファイルを開き直しても加工は戻らない。描画設定のような保存のファイルは作らない。
  - 理由：1 プロセス = 1 データセットで、残すと保存のファイルの形と作り直しの規則が増える。
- 足した列の作り方：加工を作るとき、子が足した列の値を全行について求め、プロセスのキャッシュのフォルダ（`cache\<プロセス ID>\`。下の「キャッシュの置き場所」）の下の `transforms\<識別子>.parquet` に書く。行は元の表と同じ行数・同じ順（polars の `sink_parquet` の既定の `maintain_order=True`）。`<識別子>.parquet.part` に書いてから改名する（書きかけのファイルを読まない）。
  - 理由：作るときに全行を求めるので、値で失敗する式（数値にできない文字列の `cast` など）は作るときに断れる（ddviz の式のフラグと同じ）。読み出しの経路が加工の種類によらず 1 つになる。最悪は 1 億行の式で作るのに数秒〜十数秒かかることで、受け入れる。
- 表の読み出し：加工の一覧が空でなければ、子は `pl.concat([pl.scan_parquet(<元のファイルの一覧>), pl.scan_parquet(<加工 1 のファイル>), ...], how="horizontal")` の LazyFrame（加工の作った順。ファイルを持たない行の順の join は、結合する表のファイルの一覧を `scan_parquet` して足す列を選び名前を付け替えたもの。`ddviewer.compute.transforms.table_frame`）を `LargeTableReader(lazy, cache_dir=..., cache_key=...)` に渡す。置き換え（Issue #578）のファイルは横に並べず、列ごとに最後の置き換えのファイルの列を内部の名前（NUL で始まる。列の名前にできない）で横に足してから、`with_columns(pl.col(<内部の名前>).alias(<列>))` で同じ名前・同じ位置の列を置き換え、内部の名前の列を落とす（前の置き換えの値は、後の置き換えが作るときに読んだだけで、表からは読まない）。加工の一覧が空なら、今と同じくファイルの一覧を渡す（5-2 の経路と計測を変えない）。
  - `cache_key`（`ddviewer.shared.transforms.cache_key`）：元のファイルごとの絶対パス・大きさ・更新日時（ns）と、加工の一覧（識別子・種類・定義・足した列のファイルの名前。ファイルを持たない行の順の join は、ファイルの名前の代わりに結合する表のファイルごとの絶対パス・大きさ・更新日時と名前の対応（Issue #560））を JSON（キーを並べた形）にした文字列の SHA-256 の 16 進。子が求める。加工を足すか外すと変わる（並べ替えとフィルタのキャッシュを前の表と混ぜない）。
  - 足した列は元の表の右に作った順で並べ、行の数と順は変えない。行を減らす・増やす加工はできないが、受け入れる（今の表の部品・索引・行番号をそのまま使え、足した列だけをファイルにすればよい）。
- 子に渡すタスク：`TableTask` に加工の一覧（`transforms`。各加工の `Transform` の全体）を足した。UI のサーバーは表の要求を受けたときの加工の一覧をタスクに入れる。
- `GET /api/table/info` の答え（サーバーが持つ `TableInfo`）は、加工の一覧が変わったら捨て（`TableAnswers.forget`）、次の要求で子に読み直させる。一覧が変わる前に始まった読み直しの答えは持たない。
- 子のタスクの振り分け：子の入口（`ddviewer.workers.worker`）は `ddviewer.shared` を import できない（`tests/test_layers.py`）ので、`ddviewer.compute.tasks.answer` が `op` で振り分ける。
- `GET /api/transforms`：`{"transforms": [{"id", "kind", "columns": [足した列], ...定義}]}`（作った順）。

### transform のプールと 1 度に 1 つ（2026-12-07 決定。Issue #558）

- `TableBroker` に 3 つ目のプール `transform` を足した。加工を作るタスクと、式の型を確かめるタスク（ダイアログの検査と、作るときの検査し直し）、join の結合する表を読むタスク（Issue #560）、保存のタスク（Issue #561）はこのプールで動かす。待機プロセスが 1 つ増える（約 50MB）のは受け入れる。
- 加工は 1 度に 1 つ：加工を作る要求（と保存の要求。Issue #561）の間に、別の加工を作る要求・保存の要求・外す要求・式の検査（`POST /api/transforms/expression/check`）・結合する表を読む要求（`POST /api/transforms/join/source`。Issue #560）が来たら、409 `{"detail": "Another transform is running."}` で断る。
  - 理由：プールにタスクを渡すと、そのプールで走っているタスクを kill する（上の「表の読み出し」）。式の検査を作る間に `transform` のプールへ渡すと、作る子を kill する。式の検査を別のプールにする案は、待機プロセスがもう 1 つ増え、Issue の「3 つ目のプール」と食い違うので採らない（検査はダイアログからしか来ず、作る間はダイアログの欄が無効なので、断っても困らない）。
  - 検査が作る要求の前に始まっていても、子に渡す直前にもう一度確かめて断る（作る子を kill しない）。
  - 新しい検査に kill された古い検査（と、作る要求の検査に kill された検査）は 409 `{"detail": "cancelled"}`（ddviz の `POST /api/flags/check` と同じ）。ページは最新の検査の答えしか使わない。
- 取り消し：`POST /api/transforms/cancel`（本文なし、204）。加工を作っている間なら、取り消しの印を付けて `transform` のプールの子を kill する（`TableBroker.cancel_pool`）。止めた作る要求は 409 `{"detail": "cancelled"}`。作っていなければ何もしない（ダイアログの検査の子は kill しない）。
  - 型の検査の間に取り消しが来たら、検査が通っても書き出しのタスクを渡さない。
  - 書き出しのタスクをプールに渡している間（まだ走っていないので kill できない）に来た取り消しも、書き出しが終わった後に印を見て、作る要求を 409 `cancelled` にし、書いたファイルを消す（PR #562 のレビュー）。
  - 書きかけのファイル（`.part`）は、子を kill した後にサーバーが消す。値で失敗した子は自分で消す。
- 外す：`DELETE /api/transforms/{id}`。その加工を一覧から外し、足した列のファイルを消す（消せなければ飛ばす。窓を閉じるときのフォルダの掃除で消える）。204。
  - それより後に作った加工が、その加工の足した列を読んでいれば 409 `{"detail": "\"<他の加工の列>\" reads \"<この加工の列>\". Remove it first."}`。後の加工が同じ列の置き換えなら（置き換えは置き換える列を読む）409 `{"detail": "\"<この加工の列>\" is transformed later. Remove that first."}`。
    - 前に作った加工は見ない（2026-12-10 決定。Issue #578）：前の加工は、その加工ができる前の値（置き換える前の値）を読んで作ってあり、外しても変わらない。置き換えが無い間は、加工は前に作った加工の列しか読めないので、前と同じ結果になる。
  - 無い識別子は 404 `{"detail": "Transform <id> was not found."}`。
- 加工が読める列：元の表の列と、`readable` な加工の足した列（join（Issue #560）の足した列）。式の列と重複のフラグ（Issue #559）は `readable` でない。置き換え（Issue #578）は、置き換える列の読める・読めないを継ぐ（元の列と join の列の置き換えは読め、式の列と重複のフラグの置き換えは読めない）。
  - `GET /api/transforms/columns`：`{"columns": [加工が読める列]}`（表の列の順）。重複のフラグのダイアログが候補に使う（2026-12-07 決定。Issue #559。join のダイアログも使える）。
  - 理由：ddviz の式のフラグがフラグ列を読めないのと同じく、加工どうしの依存を 1 段に留め、外す順の制約を小さくする。
  - 足した列は、ファイルの一覧ではなく加工の一覧から作った LazyFrame（`table_frame`）から読む（join の足した列を読めるようにする）。

### 式の列（2026-12-07 決定。Issue #558）

- 書き方・許可リスト・断りの文・値は ddviz の式のフラグと同じ（[ddviz 仕様](spec.md) の「式のフラグ」）。1 つの式で `.alias` は書かず、列名は `Name` の欄。10,000 文字まで。検査は `ddcommon.shared.flagexpr.check_expression`、値は `ddcommon.compute.flagexpr`（`flag_expression`・`typed`）。この Issue で ddviz から `ddcommon` に移した（[ddviz 仕様](spec.md) の「共有部分と Viewer のパッケージ」の「後で移したもの」）。
  - 値：読む float の列は NaN を null として式に渡す（表に出す元の列の NaN は変えない）。結果が数値か日時ならその型のまま、それ以外（文字列、Boolean、null）は文字列にする（`kept_type`）。
  - 理由：同じ式が 2 つのアプリで同じ値になる。
- 名前：`Name` の欄の文字をそのまま（前後の空白も残す）。必須。空白だけは `Name is required.`、NUL で始まるのは `This name cannot be a column name: <name>`、表の列（元の列と足した列）と同じ名前（大文字小文字を区別）は `A column named "<name>" already exists.`。
- 同じ式の列があっても断らない（Viewer では同じ列が 2 つあっても困ることが無く、検査を増やさない）。
- 経路：
  - `POST /api/transforms/expression/check`（本文 `{"expr", "name"}`）→ 200 `{"ok": true}` か `{"ok": false, "message", "start", "end"}`。位置は ddviz の `POST /api/flags/check` と同じ形（`{"line", "column"}` か null）。段は、構文と許可リスト（`check_expression`）→ 読む列が加工の読める列にあるか（無ければ `Column not found: <列>`、読めない足した列なら `"<列>" is a column added by an expression or a flag of duplicates and cannot be read.`。どちらも位置はその `pl.col(...)`）→ 名前（位置なし）→ 型。型は `transform` のプールの子で、読む列の型だけの空の LazyFrame に式を当てて確かめ（列の型は `table_frame` のスキーマから）、失敗は `Types do not match (polars): <polars の文の最初の段落>`。許可リストを通るが polars が式を組めない（`pl.col("n").clip(1, 2, 3)` のように取らない引数を渡す）ときも同じ文で断る（子の失敗の 500 にしない。ddviz の `run_flag_check` と同じ。PR #562 のレビュー）。
  - `POST /api/transforms/expression`（同じ本文）→ 上の検査をもう一度して、子で全行の値を求めて書く。成功は 200 `{"id", "columns": [<name>]}`。検査の誤りは 400 `{"detail": <message>, "start", "end"}`。値で失敗したら 400 `{"detail": "Could not make the column: <polars の文の最初の段落>", "start": null, "end": null}`。
  - 構文と許可リストの誤りの文は `check_expression` の文（日本語）のまま出す。ほかの文は Viewer の画面の文と同じく英語。
  - 理由：検査の文を英語にするには 100 近い文に引数を足すことになる。2 つの言語が混ざるのは受け入れる。
- 断ったときは、加工の一覧も表の列も変わらず、`transforms\` の下にファイルが残らない。
- 行数の上限は置かない（式の列は行をまたがない）。

### 列の置き換え（2026-12-10 決定。Issue #578）

- 列を選び、その列の値を polars の式で置き換える（`with_columns(<式>.alias(<列>))` に当たる）。加工の種類 `"replace"`、定義 `{"column", "expr"}`。加工の一覧に、作った順でほかの加工と並ぶ。
- 置き換える列：元の表の列と、足した列（式の列・重複のフラグ・join の列・ほかの置き換え）のどれでもよい。同じ列を何度でも置き換えられ、後の置き換えは前の置き換えの値を読む。
- 書き方と許可リストは式の列と同じ（`ddcommon.shared.flagexpr`。10,000 文字まで）。読める列は加工の読める列と、置き換える列（読めない足した列でも、その列自身は読める。ダイアログの初めの式が `pl.col("<列>")` なので）。
- 値：その時点の表（それより前に作った加工をすべて当てた `table_frame`）に式を当てた結果を、`with_columns` と同じく、そのまま書く。式の列と違い、読む float の列の NaN を null にせず、結果の型も変えない（Boolean は Boolean のまま。`kept_type` を通さない）。
  - 理由：Issue の「型は式の結果の型」と、受け入れ条件の「`pl.scan_parquet(...).with_columns(...)` と値・型が一致する」。
- 足した列のファイル：式の列と同じ子のタスク（`ExpressionWriteTask`、`replace=True`）が、置き換えた値の 1 列（名前は置き換える列）を `transforms\<識別子>.parquet` に書く。型の検査も同じタスク（`ExpressionCheckTask`、`replace=True`）で、結果を `kept_type` に揃えずに確かめる。表は、その列を同じ名前・同じ位置のまま置き換えて組む（上の「表の読み出し」）。表・索引・保存・後の加工（式の列・重複のフラグ・join のキー）はすべて置き換えた値を読む。
- `readable`：置き換える列の読める・読めないを継ぐ（上の「transform のプールと 1 度に 1 つ」）。
  - 理由：置き換えを読めないとすると、置き換えた元の列が後の加工から読めなくなる。
- 外す：右クリックのメニューの `Remove`（上の「列の索引」）。外すと前の値（元の値か前の置き換えの値）に戻る。後の加工がその列を読んでいれば先に外させる（上の「transform のプールと 1 度に 1 つ」。前に作った加工は見ない）。足した列に後の置き換えがあれば、置き換えを先に外させる。
- 経路：
  - `POST /api/transforms/replace/check`（本文 `{"column", "expr"}`）→ 式の列の検査と同じ答え。段は、構文と許可リスト → 置き換える列があるか（無ければ `Column not found: <列>`、位置なし）→ 読む列 → 型。名前の検査は無い。
  - `POST /api/transforms/replace`（同じ本文）→ 検査をもう一度して、子で全行の値を求めて書く。成功は 200 `{"id", "columns": [<列>]}`。断りの文と状態コードは式の列と同じ。
- 画面：列の右クリックのメニュー（見出しと左の索引）の `Transform column…` で、式の列と同じ部品のダイアログ（`static/expression_dialog.js` の `ExpressionDialog`、`mode: "replace"`。クラスは `viewer-replace-dialog`）を開く。見出しは `Transform "<列名>"`、`Name` の欄は無く、式の欄の初めの文は `pl.col("<列名>")`（列名は JSON の文字列の書き方。開くとすぐ検査する）、`Create` の代わりに `Apply`。ほかの操作（検査、Ctrl+Enter、Escape、`Abort`、誤りの位置）は式の列と同じ。成功したら表と索引を作り直し、その列へ移る（式の列と同じ）。
- 確かめ：`tests/ddviewer/compute/test_viewer_replace.py`（元の列・式の列・行の順の join の列の置き換え、同じ列の 2 回の置き換え、型が変わる式、NaN を、`pl.scan_parquet(...).with_columns(...)` と `assert_frame_equal` で比べる。後の式の列・表の読み出し・並べ替え・保存が置き換えた値を読むこと）、`tests/ddviewer/server/test_viewer_replace_api.py`（経路、キーの join の列の置き換え、置き換えたキーで join すること、外す順と断り、保存の値）、`tests/js/test_viewer_menu.py`・`tests/js/test_viewer_transforms.py`（メニューの項目とダイアログ）、`tests/e2e/test_viewer_expression_column.py`（見出しの右クリック → `Transform column…` → `pl.col("n") * 2` → `Apply` で値が 2 倍になり、`Remove` で戻る）。

### 画面（2026-12-07 決定。Issue #558）

- 加工の項目はタイトルバーの `…` メニュー（上の「`…` メニュー」）に置く。列に紐づけない（2026-12-10 ユーザー判断。Issue #577。それまではツールバーの `Transform` のボタンのメニュー `static/transform_menu.js`）。窓でも `--port` のブラウザでも出す（加工は HTTP だけで動き、E2E で確かめられる）。
- メニューの項目：`Add column by expression…`、`Flag duplicates…`（Issue #559）、`Join…`（Issue #560）、`Filter rows by expression…`（加工ではない。下の「行のフィルタ」。Issue #579）、区切り線、`Save as…`（Issue #561）。項目は `mountAppMenu(bar, items)` の `items` の `{name, text, open, runs}`。項目ごとに理由を付けて無効にできる（`setOff(name, reason)`。理由は `title`。Issue #560）。
- `Add column by expression…` のダイアログ（modal。`static/expression_dialog.js`）：上から `Name` の欄、式の欄（`<textarea>`、等幅、6 行、`wrap="off"`、`spellcheck="false"`、例を `placeholder` に）、誤りの欄、ボタンの行（待ちの表示、`Create`、`Cancel`）。
  - 打つたびに（300ms 待ってから）`POST /api/transforms/expression/check` を送り、`ok: false` なら誤りの欄に文を出す。`ok: true` のときだけ `Create` を有効にする。打つとすぐ `Create` を無効にする。古い答えは捨てる。
  - 誤りの位置（2026-12-07 ユーザー判断。Issue #558）：答えが来たときには式の欄の範囲を選ばない。位置のある誤りの文をクリックしたときだけ、式の欄のその範囲を選ぶ（ddviz の式のフラグのダイアログと同じ。PR #406 のレビュー）。
    - 理由：答えのたびに範囲を選ぶと、打つのを 300ms 止めるたびに選択状態になり、次に打った文字が選択範囲を置き換えて消す。Issue の「位置があれば式の欄のその範囲を選ぶ」は、位置を見せる意図を保ったまま、選ぶ時期をクリックに言い直した。
  - 式の欄の Enter は改行、Ctrl+Enter は `Create`。`Name` の欄の Enter も `Create`。Escape と `Cancel` は作らずに閉じる。
  - `Create` の間は欄と `Create`・`Cancel` を無効にし、Escape でも閉じない。待ちの表示にスピナーと `Abort` を出し、`Abort` で `POST /api/transforms/cancel` を送る。409 `cancelled` が返ったら欄を戻し、`Cancelled.` を出して開いたまま（`Create` は有効）。
  - 成功したら閉じ、表と列の索引を作り直し（`destroy` してから `mountLargeTable`・`mountColumnIndex`）、表の情報が届いたら足した列へ `scrollToColumn(<位置>, { highlight: true })` で移る。並べ替え・フィルタ・スクロールの位置は初期に戻る。
    - 理由：部品に、並べ替えとフィルタを外から入れる API が無い。
  - 断られたら開いたまま、誤りの欄に `detail` を出す（`Create` は打ち直すまで無効）。
- 足した列（と置き換えた列。Issue #578）を外すのは、列の右クリックのメニューの `Remove`（上の「列の索引」。2026-12-10。Issue #577。それまでは `Added columns…` のダイアログ）。足した列の種類と説明は索引の項目の `title` に出す（同じ所。種類ごとの見せ方は `static/added_columns.js` の `KINDS` の表で、後の Issue が種類を足す）。
- 加工が走っている間（どのダイアログからでも）、メニューの加工の項目を無効にする（`setRunning`）。
- 表の上の 1 度だけの案内（2026-12-07 決定。Issue #559）：タイトルバーの段のすぐ下の 1 行（2026-12-10。Issue #577。それまではツールバーと表の間）（`#notice`。`static/transform_notice.js` の `mountTransformNotice(container)` が `{show(text), clear()}` を返す）。文と閉じるボタン `×`（`Close`）。次の加工を作り始めたとき（どのダイアログからでも）、加工を外したとき、`×` で消える。重複のフラグ（下の「重複のフラグ」）と join（下の「join」）が出す。保存（下の「保存」）も同じ部品を使う。
  - 外したときも消す理由：外した列の絞り方を案内し続けないため。
- 列の索引に、足した列の印は付けない（部品に印の API が無い）。足した列だけにするのは `Added columns only`（上の「列の索引」）。「ddviz で開く」には加工を渡さない（今と同じく開いたパスだけを渡す）。

### 重複のフラグ（2026-12-07 決定。Issue #559。5-5 の 2）

選んだ列の組（1 列以上）について、表全体に同じ値の組の行が別にあるかを「重複 / 一意」の列として足す。表のフィルタでその列を絞ると重複の行だけを見られる。行の数と順は変えない（[ddviz 仕様](spec.md) の「重複のフラグ」と同じ形。重複の行だけの表示は、部品にフィルタを外から入れる API が無いので作らない）。

- 値：選んだ列の組の値が表の別の行と同じなら重複の値の文字、ほかは一意の値の文字。既定は `duplicated`・`unique`。同じ値の組の行はすべて重複（最初の行も。polars の `is_duplicated` と同じ）。null の値は作らない。列の型は String。
  - 比べる範囲は元の表（開いたパスのすべての Parquet ファイルをつないだもの）と、加工が読める足した列の全行。表のフィルタ・並べ替えには関係しない。
  - null・NaN・`-0.0` は `polars_helpers.flag_duplicates_on_disk` の比べ方のまま（null は値の 1 つ、NaN は NaN と等しい、`0.0` と `-0.0` は等しい）。
  - 理由：ddviz の重複のフラグと同じ値・比べ方で、2 つのアプリで同じ列の組が同じ結果になる。
- 選べる列：加工が読める列（上の「transform のプールと 1 度に 1 つ」）。1 列以上、同じ列は 1 回まで、上限なし。式の列・重複のフラグは選べない。
- 値の文字：前後の空白を除いて持つ（ddviz の `check_labels` と同じ）。空なら `The values must not be empty.`、2 つが同じなら `The two values must differ.`。`labels` が null なら既定。
- 同じ定義：列の集合（順を問わない）と値の文字 2 つが同じ重複のフラグがあれば `The same flag of duplicates already exists: <列名>`。
- 名前：`name` が null か空白だけなら、`duplicated` が空いていればそれ、無ければ `duplicated_2`、`duplicated_3` …の最初の空き（表のすべての列の名前と比べる。大文字小文字を区別。`ddcommon.shared.names.free_name`。ddviz から移した：[ddviz 仕様](spec.md) の「共有部分と Viewer のパッケージ」の「後で移したもの」）。書いた名前は前後の空白も残してそのまま。名前の検査は式の列と同じ文（NUL で始まる、既にある名前）。
- 行数の上限：表の全行数が 4,294,967,295（`2**32 - 1`。`ddviewer.server.duplicates.MAX_ROWS`）を超えたら、子に渡す前に `A flag of duplicates takes at most 4,294,967,295 rows (<全行数> rows).` で断る（ddviz と同じ。Viewer の polars は 32 ビットの行番号の runtime で、超えると polars の中で panic することがある）。
- 子のタスク（`DuplicateWriteTask`、`op` は `duplicate-write`。`ddviewer.compute.duplicates.write_duplicate_flag`）：
  - 選んだ列を、加工した表の LazyFrame（`table_frame`。元のファイルと加工の足した列のファイル）から選んで読む。
    - 理由：join（#560）の行の順の結合は足した列のファイルを持たないことがあるので、元のファイルや足した列のファイルを直に読まず、表と同じ LazyFrame から読む（まとめ役の指示。Issue #559）。
  - `polars_helpers.flag_duplicates_on_disk(frame, subset=<選んだ列>, name=<選んだ列のどれとも違う内部の名前>, directory=<作業フォルダ>/duplicates, delete_on_exit=False)` の印を `pl.when(印).then(重複の値).otherwise(一意の値)` にして、足した列のファイルに streaming（`sink_parquet(..., engine="streaming")`）で書く。`.part` に書いてから改名するのは式の列と同じ。
  - 作業フォルダ：足した列のファイルの横の `transforms\<識別子>.parquet.work\`（`ddviewer.shared.transforms.work_folder`。プロセスのキャッシュのフォルダの下。OS の一時フォルダと polars-helpers の既定の場所は使わない）。子は書き終えても失敗しても消す。UI のサーバーも、タスクが終わったら（作れた、断った、取り消した、子が落ちた）消す。ディスクの空きは先に調べない（キャッシュのドライブに、選んだ列の大きさの 3 倍程度の空きが要る。ddviz の計測）。
    - 理由：プールがタスクごとに作るフォルダ（`tasks\transform\<n>\`）は、取り消しでは消えるが、子が落ちたとき（メモリの上限など）は残る。サーバーが名前を決めて渡せば、どの終わり方でもサーバーが消せる。
  - 失敗（ハッシュできない型、ディスクの空きが無いなど）は `Could not make the flag of duplicates: <例外の文の最初の段落>`。
- 経路：`POST /api/transforms/duplicate`、本文 `{"columns": [str, ...], "labels": [str, str] | null, "name": str | null}`（`labels`・`name` は省ける）。成功は 200 `{"id", "columns": [<名前>]}`。400 は検査の順に、`Choose one column or more.`・`"<列>" is chosen twice.`・`Column not found: <列>`・`"<列>" is a column added by an expression or a flag of duplicates and cannot be read.`・値の文字・同じ定義・名前・行数の上限、子の失敗。409 は式の列と同じ（ほかの加工が走っている、取り消した）。断ったときは加工の一覧も表の列も変わらず、`transforms\` の下にファイルも作業フォルダも残らない。
- 画面：
  - `…` メニューの `Add column by expression…` の下に `Flag duplicates…`。
  - ダイアログ（modal。`static/duplicate_dialog.js`）：上から、列の行（行ごとに列を選ぶ欄と、行を外す `×`（行が 1 つなら無効））と行を足す `+ Add column`、`Duplicated rows`（既定 `duplicated`）と `Unique rows`（既定 `unique`）、`Name`（空で開き、placeholder は `duplicated`）、誤りの欄、ボタンの行（待ちの表示、`Create`、`Cancel`）。開くと `GET /api/transforms/columns` で選べる列を読む。
    - 幅（2026-12-10。Issue #574）：`width: min(440px, calc(100vw - 32px))`（`.viewer-duplicate-dialog`）。`Duplicated rows` と `Unique rows` は横に並べたまま。加工のダイアログの幅は、共通の `.viewer-transform-dialog` の既定 `min(640px, calc(100vw - 32px))` を、中身に合わせてダイアログのクラスで上書きする（ユーザー判断：ダイアログごとに決める）。ほかのダイアログ（`Join…`・式の列・`Save as…`）は既定のまま。
      - 理由：640px は `Join…`（パスの欄とボタン 3 つ）に要る幅で、重複のフラグの欄では横が余る（ユーザーが窓で確認）。440px は 2 つの値の欄を横に並べたまま収まる幅（提案の 420〜460px の中央）。
      - 2 つの値の欄は既定の幅（20 文字分。Windows で 150px）より縮められる（ラベルと欄に `min-width: 0`）、名前の文字は折り返さない（`white-space: nowrap`）。
        - 理由：既定の幅のままでは縮まず、Windows ではラベルの文字が 2 行に折り返し、CI（Linux。フォントが広い）ではダイアログに横のスクロールが出た（PR #612 の CI）。縮めると、Windows で 114px と 134px、幅の広い Verdana でも 102px と 125px で 1 行に収まる。
      - 確かめ：`tests/e2e/test_viewer_duplicate_flag.py`（窓の幅 1200px）で、ダイアログの `width` が 440px、横のスクロールが無く、2 つの値の欄の上端が同じで幅がどちらも 80px 以上、`Join…` の `width` が 640px なこと。
  - 列を選ぶ欄（`static/column_field.js`。join のダイアログでも使う）：打った文字を含む列名（大文字小文字を区別しない）を、表の列の順で最初の 100 件まで候補の一覧に出す（10 万列の表でも打つたびに固まらない）。選べない列は候補に出さない。クリックか、↑↓で印を付けて Enter で選ぶ（印が無く候補が 1 つならそれ）。Escape は一覧だけを閉じる（ダイアログは閉じない）。欄の文字が選べる列の名前と同じなら、その列を選んだことにする。
    - 列の一覧が届く前に打ち始めても、届いたときに欄にフォーカスがあれば候補を出す。
    - 候補の一覧の出し方（2026-12-10。Issue #573）：一覧はダイアログの外（最上位のレイヤー）に出す。`popover="manual"` にし、開くとき `showPopover()`、閉じるとき `hidePopover()`。位置は CSS の anchor positioning で入力欄に付ける（入力欄に `anchor-name`、一覧に `position-anchor`。名前は欄ごとに別で、`column_field.js` が付ける）。入力欄の真下（2px の隙間）に、入力欄と同じ幅（`anchor-size(width)`）で出し、下に入らないときは `position-try-fallbacks: flip-block` で入力欄の上に出す。最大の高さ（220px）、中のスクロール、キー操作、最初の 100 件は前と同じ。
      - 理由：前は一覧をダイアログの中に `position: absolute` で置いていたので、ダイアログの下端を越えると見切れ、ダイアログにスクロールバーが出た（ユーザーが窓で確認。列が 12 の表で、候補が 4 行ほどしか見えなかった）。ダイアログを `overflow: visible` にする直し方は、窓の下端で窓からはみ出し、背の高いダイアログがスクロールできなくなるので採らない（ユーザー判断）。位置は CSS で決まるので、位置を求める JS は要らない（WebView2 と CI の Chrome は anchor positioning に対応している Chromium）。
      - 上にも下にも入らない低い窓では、一覧は下に出て窓の下端で切れる（高さは縮めない）。
      - ダイアログを閉じると（`Cancel`・Escape・作った後・コードからの `close()`）、欄のフォーカスが外れて一覧も閉じる。
      - 確かめ：`tests/e2e/test_viewer_column_list.py`（`desktop=False` のサーバー）で、窓の高さ 600px で `Join…` と `Flag duplicates…` の最初の欄の一覧（12 列）を中でスクロールした後、最後の候補の中央の `elementFromPoint` がその候補で、ダイアログの `scrollHeight` が `clientHeight` を超えないこと。`Join…` にキーの行を 4 つ足した最後の行の欄で、下に入らず上に入る高さ（測った配置から求める）まで窓を低くすると、一覧の下端が欄の上端より上にあり、窓の中にあること。閉じた後に `:popover-open` の一覧が無いことは `tests/js/test_viewer_transforms.py` と `tests/js/test_viewer_join_dialog.py`。
  - `Create` は、全部の行で列を選んであり、同じ列が 2 回無く、値の文字（前後の空白を除いて）が空でなく同じでないときだけ有効。Enter（候補の一覧を開いている間は効かない）は `Create` と同じ。Escape と `Cancel` は作らずに閉じる。
  - 待つ間・`Abort`・成功・断りの扱いは式の列のダイアログと同じ（成功したら閉じ、表と索引を作り直し、足した列へ移る。断られたら、欄を変えるまで `Create` は無効）。
  - 成功したら、ダイアログを閉じた後に、表の上に `To see only the duplicated rows, filter "<名前>" by "<重複の値>" in its column menu.` を 1 度だけ出す（上の「画面」の「表の上の 1 度だけの案内」）。重複のフラグの列は String なので、表の部品のフィルタは文字の検索（`Search`）になる。
- exe：`packaging/ddviz.spec` の Viewer の hiddenimports に `ddviewer.compute.duplicates` と `polars_helpers` を足した。`packaging/smoke.py` の Viewer の確かめで、同じファイルを 2 つ並べた表の重複のフラグを `ddviewer.exe --worker` で書き、その列のある表の `read` で全行が `duplicated` なことを確かめる。

計測（2026-12-07。Issue #559）：

- 条件：Issue #558 の計測と同じ縦長（1 億行 × 60 列、30.1GB。awesome-datatable の `benchmarks/large_table/generate.py` で `tmp/` の下に作り直した）、同じマシン、polars 2.1.0、polars-helpers 0.5.0。CI では判定しない。
- 測ったもの：Viewer の子と同じ処理（`DuplicateWriteTask` を `ddviewer.compute.tasks.answer` に渡す）を 1 つのプロセスで動かした。時間はその答えの時間（polars の import と子の起動を除く）、メモリは `uv run` のランチャーから下のプロセスツリーの、プロセスごとの `peak_wset` の和、作業フォルダは 0.2 秒ごとに測った中身の大きさの最大。
- それぞれ 3 回。時間は中央値、メモリと作業フォルダは最大で、括弧の中は最小〜最大。6 回とも成功し、作業フォルダは残らなかった。

| 選んだ列 | 重複の行 | 時間 | ピークメモリ | 作業フォルダのピーク | 足した列のファイル |
| --- | --- | --- | --- | --- | --- |
| `i00`（int64。値は 100 万通り） | 100,000,000 | 6.74 秒（6.27〜6.98） | 1.77GiB（1.50〜1.77） | 1.47GiB（1.45〜1.47） | 0.24MB |
| `i00`・`s00`（int64 と 20 通りの文字列） | 99,327,015 | 10.73 秒（10.25〜10.83） | 2.24GiB（1.82〜2.24） | 1.61GiB（1.60〜1.61） | 1.6MB |

- ピークメモリは Viewer の子のメモリの上限（物理メモリの 0.5。このマシンで約 15.5GiB）の 15% 以下。ddviz の重複のフラグ（[ddviz 仕様](spec.md) の「計測結果」の「重複のフラグ」）と同じ程度。

### join（2026-12-07 決定。Issue #560。5-5 の 3）

開いている表（元の表）に、別の Parquet（結合する表）の列を、キーか行の順で横に結合して足す。元の表の行の数と順は変わらない。規則は ddviz の横の結合（[ddviz 仕様](spec.md) の「横の結合」）と同じにする（同じ操作が 2 つのアプリで同じ結果になる）。

- 種類（`by`）：
  - `key`：キーで left join。キーは 1 組以上の `{left: 元の表の列, right: 結合する表の列}`。元の表の各行は、キーの値がすべて一致する結合する表の行の値を持ち、無ければ null。組ごとに 2 つの列を `polars_helpers.get_common_dtype` の上位型に揃えて比べる。null のキーはどの行とも一致しない。
  - `rows`：行の順で横に並べる（元の表の i 行目と結合する表の i 行目）。
- キー：元の表の側は元の表のファイルの列だけ（足した列は使えない）。結合する表の側はどの列でもよい。同じ列を同じ側に 2 回は使えない。
  - 理由：式の列などの足した列をキーにすると、外す順の依存が join の前にも生まれる。
  - 置き換えた元の列（Issue #578）は元の表のファイルの列のままで、キーにできる（ダイアログの候補にも出す）。子はキーを元のファイルではなく `table_frame` から読み、置き換えた値で結合する（「後の加工はすべて置き換えた値を読む」）。
- キーの重複：結合する表で、キーの値の組（null を含む組は除く）が 2 行以上にあれば断る。確かめ方と分ける数は ddviz と同じ（`ddcommon.compute.joinkeys`：結合する表が 1,000 万行以下ならメモリの `group_by`、超えればキーのハッシュで 16 に分けてディスクに書いて数える）。
- 足す列と順：元の表の列（と、それまでの加工の足した列）の後に、`_joined`（`key` だけ。String で `both` / `left_only`）、結合する表の列（その表の順。`key` ではキーの列を除く）。
- 同じ名前の列：結合する表の列のうち、キーでなく、表の列（足した列を含む）と同じ名前（大文字小文字を区別）の列は、結合できた行（`key` は一致した行、`rows` はすべての行）が 1 行以上あり、そのすべてで 2 つの列を上位型に揃えて `eq_missing` で等しければ足さない（答えの `skipped`）。違えば下の名前で足す。どちらかが List・Array・Struct の列と、上位型の無い組は比べずに足す。
  - 理由：ddviz の既定（[ddviz 仕様](spec.md) の「同じ名前の列の既定と選択肢」。#378 のユーザー判断）を、同じ join の操作の Viewer でも変えない。
- 足す列の名前：`ddcommon.shared.names.joined_names`（ddviz と同じ。`generated` は空）。`_joined` は空いていなければ `_joined_2` …、列 `n` は空いていればそのまま、空いていなければ `n_joined`、`n_joined_2` …。使用済みは表のすべての列から始める。
- 足す列が 1 つも残らないとき：`rows` は `No column to add: every column of the joined table is in the table with the same values.` で断る。`key` は断らず `_joined` だけを足す。
- 行数の上限：先に断らない（ddviz と同じ）。結合する表が 1,000 万行を超えるときは、`merge_on_disk` の制約で、どちらの表も 4,294,967,295 行まで（超えれば子の失敗として断る）。
- 1 つの窓で join は 1 つまで。join があるときの 2 つ目は 400 `Remove the current join first.`。外すのは列の右クリックのメニューの `Remove` から（Issue #577。それまでは `Added columns…` から。ほかの加工がその列を読んでいれば、上の「transform のプールと 1 度に 1 つ」の規則で先に外させる）。外した後はもう一度 join できる。
  - 理由：ddviz は 1 回だけで外せないが、Viewer は足した列を外せる土台なので外せるようにし、2 つ以上の join の名前とキーの規則は増やさない。
- ドライラン（確かめてから結合する）は作らない。結合してから結果の文と `_joined` で確かめ、違えば外す。
- join は `readable`：その足した列は、式の列と重複のフラグから読める。`reads` は元の表の側のキー。

足した列の持ち方：

- `key`：子（`JoinTask`、`op` は `join`。`ddviewer.compute.join.join_table`）が、元の表のキーと結合する表（キーと足す列）を `polars_helpers.merge_on_disk(..., how="left", indicator=<内部の名前>, directory=<作業フォルダ>/merge, delete_on_exit=False, buckets=<分ける数>)` で結合し（元の表の行の順を保つ）、`_joined` と足す列を足した列のファイルに streaming で書く。`.part` に書いてから改名するのは式の列と同じ。キーと結合する表の列は merge の中では `l0`・`r0`・`c0` …と名前を付け替える（元の表と結合する表の列の名前が重なっても merge が名前を変えない）。
  - 作業フォルダは重複のフラグと同じ `transforms\<識別子>.parquet.work\`（`merge` と、16 に分けるときの重複の確かめの `duplicates`）。子は終わったら消し、UI のサーバーもタスクが終わったら消す。
- `rows`：ファイルを書かない。加工は結合する表のファイルの一覧と、足す列の名前と結合する表の列の対応（`ddviewer.shared.transforms.JoinedFiles`）を持ち、表を読むたびに結合する表を `scan_parquet` して列を絞り、名前を付け替えて横に並べる（`table_frame`）。子のタスクは同じ名前の列を比べて足す列を決めるだけ。
  - 理由：行の順が対応そのもので、書き写す時間とディスクが要らない。
  - そのため、加工の一覧の形（`Transform` の `file` は省ける。`joined`）、`TableTask`、`cache_key`、式の列と重複のフラグの子の入力（`table_frame`）を、ファイルを持たない加工に合わせた（まとめ役の指示。Issue #559 の「コードの変更は要らない」は、`table_frame` を変えたので、式の列と重複のフラグの子はそのままで join の列を読める）。
  - 開いている間に結合する表のファイルが書き換わると、`cache_key` が変わり、並べ替えとフィルタのキャッシュを前の表と混ぜない。

結合する表：

- 入力は 1 つのパス（Parquet ファイルかフォルダ）。読み方は Viewer で開くときと同じ（`ddviewer.shared.dataset`。サブフォルダも読み、`year=2024` のようなフォルダ名は列にしない）。パスが無い、Parquet が無いフォルダは、Viewer の開けないパスと同じ文で 400。
- `POST /api/transforms/join/source`、本文 `{"path"}` → 子（`JoinSourceTask`、`op` は `join-source`）が `LargeTableReader(<ファイルの一覧>, cache_dir=<プロセスのキャッシュのフォルダ>).info()` で行数と列を読み、200 `{"path", "rows", "columns": [{"name", "type"}]}`。`type` は表の部品の型の文字列（`TableInfo` の列の `type`）。
  - 型の文字列を `awesome_datatable.formatting.dtype_label` から借りない理由：`ddviewer.compute` は `awesome_datatable` を import できない（`tests/test_layers.py`。UI の部品の側のモジュール）。読み手の `info()` の型は同じ文字列。
  - 読んだ結合する表はサーバーが覚え、次の `join/source` で替わる。断った（パス、読めないファイル `Could not read the joined table: <例外の文の最初の段落>`）ときは忘れる（取り消しの 409 では前のものを残す）。
  - `transform` のプールで動くので、加工を作っている間は 409 `Another transform is running.`（作っている子を kill しない。まとめ役の指示）。別の読み込みや式の検査に kill された読み込みは 409 `cancelled`。
- 型の文字列を断りの文（`cannot be a key`・`Key types do not match`）に出すときは polars の型の文字列（`Int64`、`List(Int64)`）。ddviz の断りの文と同じ。

経路と断り：

- `POST /api/transforms/join`、本文 `{"kind": "key" | "rows", "keys": [{"left", "right"}]}`（`keys` は省ける）→ 200 `{"id", "columns": [足した列], "rows": 元の表の行数, "matched": 結合できた行数, "skipped": [同じ名前で中身も同じとして足さなかった列]}`。
- 検査の順：種類とキーの形（400 `Unknown kind: <kind>`、`A join by keys needs keys.`、`A join by rows takes no keys.`）→ 2 つ目の join（400）→ 結合する表を読む前（409 `Choose the joined table first.`）→ キーの列（400 `"<列>" of the table is used twice.`、`"<列>" of the joined table is used twice.`、`Column not found: <列>`。足した列を元の表の側のキーにしたときも `Column not found`）→ `rows` の行数（400 `Row counts differ: <n> rows in the table, <m> rows in the joined table.`。数は 3 桁区切り）→ 子：キーの型（400 `"<列>" cannot be a key (<型>).`、`Key types do not match: <左> (<型>) and <右> (<型>).`）、キーの重複（400 `Keys are duplicated in the joined table: <組の数> sets (e.g. <値の昇順の最初の 5 組>)`。1 列は値だけ、2 列以上は `(a, b)`）、足す列が残らない（400）、子の失敗（400 `Could not join: <例外の文の最初の段落>`）。409 は式の列と同じ（ほかの加工が走っている、取り消した）。
- 断ったときは、加工の一覧も表の列も変わらず、`transforms\` の下にファイルも作業フォルダも残らない。

画面：

- `…` メニューの `Flag duplicates…` の下に `Join…`。join があるときは無効にし、`title` に `Remove the current join first.`（ページは開いたとき・join を作ったとき・加工を外したときに `GET /api/transforms` を読んで決める）。
- ダイアログ（modal。`static/join_dialog.js`）：上から、`Joined table`（パスの欄）と `Load`（窓では横に `Browse file…`・`Browse folder…`）、読んだ表の行数と列の数（`<rows> rows, <n> columns`）、種類（`Key` / `Rows` のラジオ。既定 `Key`）、キーの行（行ごとに、元の表の列と結合する表の列を選ぶ欄（重複のフラグと同じ `column_field.js`）と `×`）と `+ Add key`（`Rows` のときは隠す）、誤りの欄、ボタンの行（待ちの表示、`Join`、`Cancel`）。
  - 元の表の側の候補は、加工が読める列（`GET /api/transforms/columns`）から加工の足した列（`GET /api/transforms`）を除いたもの。結合する表の側の候補は読んだ表の列。
  - パスの欄の Enter は `Load`。パスを打ち直すと読んだ表を忘れる（`Join` は `Load` し直すまで無効）。古い `Load` の答えは捨てる。
  - `Browse file…`・`Browse folder…` は窓の JS API の `choose_join(kind)`（`ddviewer.desktop.window._Api`）を呼ぶ。5-2 のダイアログと同じく 1 つだけ選べ、ほかのダイアログが開いていれば何もしない。選んだパスを欄に入れて読む。
  - `Join` は、表を読んであり、`Key` ならすべてのキーの行で両方の列を選んであるときだけ有効。ほかの欄の Enter（候補の一覧を開いている間は効かない）は `Join` と同じ。
  - 待つ間・`Abort`・成功・断りの扱いは式の列のダイアログと同じ（成功したら閉じ、表と索引を作り直し、最初に足した列へ移る。断られたら、欄を変えるまで `Join` は無効）。
  - 成功したら、表の上に `Joined <matched> of <rows> rows.`（数は 3 桁区切り）と、`skipped` があれば続けて `Not added (same values): <列>, …` を 1 度だけ出す（上の「画面」の「表の上の 1 度だけの案内」）。
- exe：`packaging/ddviz.spec` の Viewer の hiddenimports に `ddviewer.compute.join` を足した。`packaging/smoke.py` の Viewer の確かめで、`ddviewer.exe --worker` に小さな表と結合する表のキーの join を書かせ、その列のある表の `read` で `_joined` と結合した列の値を確かめる。

確かめたこと（2026-12-07。Issue #560）：

- `tests/ddviewer/compute/test_viewer_join_task.py`：3 ファイル・行グループ 2 行の元の表と 2 ファイルの結合する表で、1 列（Int32 と Int64）と 2 列のキー、null のキー、一致しない行を含めて、足した列と `_joined` が `pl.concat(...).join(..., how="left", maintain_order="left")` から作った期待値と全行で一致し、作業フォルダが残らないこと。分ける数が 16 の経路は `ddcommon.compute.joinkeys.ONE_BUCKET_ROWS` を 0 にして同じ値になること。行の順の join は、ファイルの数と行グループの切れ目が元の表と違う結合する表で、同じ行の値と一致すること。同じ名前の列、名前の付け方、断り。
- `tests/ddviewer/server/test_viewer_join_api.py`：経路の答え、各断りの文と状態コードと、断った後の `GET /api/transforms`・`GET /api/table/info` が前と同じこと、式の列が join の列を読み、外す順の 409 と 204、取り消し。
- `tests/ddviewer/server/test_viewer_app.py`：本物の子で、キーと行の順の join を作って外す前後で、開いたパスと結合する表のパスの下のファイルが変わらないこと（上の「元のファイル」）。
- `tests/e2e/test_viewer_join.py`（`desktop=False` のサーバー）：`Join…` でパスを打って `Load`、キーを選んで `Join` すると表に `_joined` と結合した列と結果の文が出て、`Join…` が無効になり、式の列がその列を読め、重複のフラグの列の候補に出て、見出しの右クリックの `Remove` で外すと列が消えて `Join…` がまた有効になること。`Added columns only` で索引が足した列だけになり、項目の `title` が加工を伝え、元の列の `Remove` は無効で、式の列が読む join は外せず（文は案内の帯）、索引の項目の右クリックで join の列がすべて消えること（Issue #577）。ダイアログの細かい分岐は `tests/js/test_viewer_join_dialog.py`、`_Api.choose_join` は `tests/ddviewer/desktop/test_viewer_window.py`（偽のダイアログ）。窓の中のボタンからの呼び出しは確かめていない。

計測（2026-12-07。Issue #560）：

- 条件：元の表は Issue #558 の計測と同じ縦長（1 億行 × 60 列。awesome-datatable の `benchmarks/large_table/generate.py` の作り方）に、Int64 のキーを 2 列足したもの（62 列、30.9GB、1 ファイル、行グループ 512² 行。`k1m` は行番号のハッシュを 200 万で割った余り、`k100m` は 2 億で割った余り）。結合する表は ddviz の「横の結合」の計測と同じ作り（1 ファイル。キー `k` は 0〜行数 − 1 の並べ替え、値 `v` は Float64 の正規乱数の 1 列。`numpy.random.default_rng(12345)`）の 100 万行と 1 億行で、元の表のキーの約半分が一致する（結合できた行は 50,000,208 行と 50,000,277 行）。`tmp/` の下に作った（git に入れない）。同じマシン、polars 2.1.0、polars-helpers 0.5.0。CI では判定しない。
- 測ったもの：Viewer の子と同じ処理（`JoinTask` を `ddviewer.compute.tasks.answer` に渡す。キー `k1m` か `k100m` = `k`）を 1 つのプロセスで動かした。時間はその答えの時間（polars の import と子の起動を除く）、メモリは `uv run` のランチャーから下のプロセスツリーの、プロセスごとの `peak_wset` の和、作業フォルダは 0.2 秒ごとに測った中身の大きさの最大。
- それぞれ 3 回。時間は中央値、メモリと作業フォルダは最大で、括弧の中は最小〜最大。6 回とも成功し、作業フォルダは残らなかった。

| 結合する表 | 分ける数 | 時間 | ピークメモリ | 作業フォルダのピーク | 足した列のファイル（`_joined`・`v`） |
| --- | --- | --- | --- | --- | --- |
| 100 万行 | 1 | 4.32 秒（4.08〜4.40） | 1.10GiB（1.06〜1.10） | 0.70GiB（0.70〜0.70） | 410MB |
| 1 億行 | 16 | 22.59 秒（22.13〜23.52） | 3.62GiB（2.96〜3.62） | 4.15GiB（4.08〜4.15） | 410MB |

- ピークメモリは Viewer の子のメモリの上限（物理メモリの 0.5。このマシンで約 15.5GiB）の 25% 以下。ddviz の `JoinTask` の 1 億行どうし（[ddviz 仕様](spec.md) の「キーの結合のメモリ（v0.3.2）」の 21.09 秒・3.70GiB）と同じ程度。

### 保存（2026-12-07 決定。Issue #561。5-5 の 4）

加工した表（元の表の全行・全列と足した列）を、使う人が選んだ新しい Parquet ファイルに書き出す。加工はプロセスの間だけなので、ddviz のグラフや別の窓で使うには保存が要る。元のファイルは書き換えない。

- 書くもの：加工した表の LazyFrame（`table_frame`。加工の一覧が空なら元のファイルを `scan_parquet` したもの）そのもの。全行を元の表の順に、全列を表の順に書く。表の並べ替え・フィルタ・列の幅は反映しない。
  - 理由：部品に、今の並べ替えとフィルタを外から読む API が無い。重複の行だけを残したいときも全行が書かれ、保存したファイルを開いてから絞る手間は受け入れる。
- 形：Parquet のファイル 1 つ。polars の `sink_parquet` の既定（zstd、既定の行グループ）で streaming で書く。列の型は表の型のまま。CSV などほかの形・選んだ列だけ・加工の定義の保存は作らない。
- 書く先：
  - 本文のパスは絶対パス。空は 400 `Path is required.`、絶対パスでなければ 400 `Path must be absolute: <path>`（相対パスはサーバーの作業フォルダで決まり、使う人に分からないため。Issue の「本文は絶対パス」を断りにした）。
  - 書く先のフォルダが無ければ 400 `Folder not found: <folder>`（フォルダは作らない）。
  - 書く先が表の読むファイルなら、書く前に 400 `Cannot overwrite a file the table reads: <path>`。比べるファイルは加工の一覧から集める（`ddviewer.shared.transforms.read_files`）：元のファイル、加工ごとの足した列のファイル、行の順の join の結合する表のファイル、加工を作るときに読んだ結合する表のファイル（`Transform.sources`。キーの join も）。同じファイルかは `os.path.samefile`、どちらかが無ければ正規化した絶対パス（`os.path.normcase(os.path.abspath(...))`）の比較。
    - キーの join の結合する表は作った後は読まないが、断る（Issue #561 で決めた。まとめ役が決めるよう指示した点）。理由：Issue の仕様は join の種類を分けずに「結合する表のファイル」を断る。結合する表をそこから作った表で上書きすると、足した列の説明（Issue #577 からは索引の項目の `title`）に出る join の定義（結合する表のパス）が、足した列を作ったファイルと違うものを指す。そのため、キーの join の加工も結合する表のファイルの一覧（`sources`）を持つ。
    - 足した列のファイル（キャッシュのフォルダの下）も比べる理由：表が読むファイルで、書き換えると開いている表の読み出しが壊れる（Issue の「元のファイルの保護」の理由と同じ）。
  - 拡張子は使う人が選んだまま（足さない・変えない）。
  - 子が同じフォルダの一時の名前（`<書く先>.<UI のサーバーのプロセス ID>.tmp`。`ddviewer.server.save.temporary_file`）に書き、書き終えたら UI のサーバーが書く先の名前にする（`ddviewer.server.save.move_into`。`overwrite` なら `os.replace`）。失敗・取り消しでは一時のファイルを消し、書く先に前からあったファイルは残す。
    - `overwrite` が false なら、書いている間に書く先に作られたファイル（同じ書く先への別の窓の保存）も置き換えない：あれば失敗する改名（Windows は `os.rename`、ほかは `os.link` してから一時の名前を消す）で名前を付け、あれば一時のファイルを消して 409 `exists`（PR #565 のレビュー）。
    - 改名を子でなく UI のサーバーでする理由：保存のタスクをプールに渡している間（まだ走っていないので kill できない）に来た取り消しは、子が書き終えた後でしか分からない。子が改名すると前からのファイルが消えた後になる。サーバーは取り消しの印を見てから改名する（印があれば一時のファイルを消して 409 `cancelled`）。
- すでにあるファイル（2026-12-07 決定。Issue #561）：本文に `overwrite`（省くと false）を足した。`overwrite` が false で、書く先にファイルがあれば 409 `{"detail": "exists"}`。画面はこの答えで `"<path>" exists. Replace it?` を出し、`Replace` で `overwrite: true` を付けて送り直す。
  - 理由：Issue の経路（本文 `{"path"}`）だけでは、画面が「すでにある」を知れない。存在を答える経路を別に足す案より、書く直前にサーバーが確かめるので確かめと書き出しの間のずれが小さく、往復も 1 回で済む。`detail` を `cancelled` と同じく決まった文字にして、ほかの 409（`Another transform is running.`、`cancelled`）と分ける。
- 経路：
  - `GET /api/transforms/save` → 200 `{"path": <既定の書く先>}`。既定の書く先は `<開いたパスの名前（拡張子を除く）>_transformed.parquet` を、開いたファイルと同じフォルダ（フォルダを開いたならその親）に置いた絶対パス（`ddviewer.server.save.default_path`。フォルダの名前も拡張子を除く：`data.parquet\` は `data_transformed.parquet`）。
    - サーバーが作る理由：ページは開いたパスの文字列しか持たず、ファイルかフォルダかを知らない。
  - `POST /api/transforms/save`、本文 `{"path": str, "overwrite": bool}` → 成功は 200 `{"path", "rows", "columns"}`（行と列の数は書いたファイルのメタデータから）。検査の順は、ほかの加工が走っている（409 `Another transform is running.`）→ 上の書く先の断り（400）→ すでにある（409 `exists`）→ 子（`SaveTask`、`op` は `save`。`ddviewer.compute.transforms.save_table`）。書き終えたときに書く先にファイルができていれば（`overwrite` が false のとき）409 `exists`。書けなかった（ディスクの空き、権限、書く先がフォルダで改名できない）は 400 `Could not save: <例外の文の最初の段落>`。取り消しは `POST /api/transforms/cancel`（式の列と同じ。409 `cancelled`）。
  - 保存は「1 度に 1 つ」に入る：保存の間はほかの加工を作る要求・外す要求・式の検査・結合する表の読み込み・もう 1 つの保存を 409 `Another transform is running.` で断る。
- 画面：
  - `…` メニューの区切り線の後に `Save as…`。加工が無くても選べる（元の表を別の場所に 1 つのファイルとして書き出せる）。
  - ダイアログ（modal。`static/save_dialog.js`）：上から `File`（書く先のパスの欄。開くと `GET /api/transforms/save` の既定の書く先を入れて選択する）と、窓では横に `Browse…`、誤りの欄、ボタンの行（待ちの表示、`Save`、`Cancel`）。欄の Enter は `Save`。
  - `Browse…`：窓の JS API の `choose_save(default)`（`ddviewer.desktop.window._Api`）が、OS の保存のダイアログ（種類は `Parquet (*.parquet)`、始めるフォルダと既定の名前は欄のパスから）を開く。5-2 のダイアログと同じく、ほかのダイアログが開いていれば何もしない。選んだパスを欄に入れる。上書きの確かめは OS のダイアログに任せ、欄を書き換えていなければ `overwrite: true` で送る（聞き直さない）。
  - 欄に打ったパスがすでにあるファイルなら（409 `exists`）、ボタンの行の代わりに `"<path>" exists. Replace it?` と `Replace`・`Cancel` を出す（その間は欄と `Browse…` を無効）。`Replace` で上書きして書き、`Cancel` と Escape は書かずにボタンの行に戻る（ダイアログは開いたまま）。
  - 待つ間・`Abort`・断りの扱いは式の列のダイアログと同じ（断られたら、欄を変えるまで `Save` は無効）。成功したら閉じ、表の上に `Saved <rows> rows to <path>.`（数は 3 桁区切り）を 1 度だけ出す（上の「画面」の「表の上の 1 度だけの案内」）。表は作り直さない（列は変わらない）。
  - 保存したファイルは開かない（1 プロセス = 1 データセットで、今の窓は加工した表のまま残す。開くときは `Open file…` で新しい窓に開く）。
  - `--port` のブラウザでも `Save as…` は出す（`Browse…` は出さない）。
- ddviz の保存の仕組み（[ddviz 仕様](spec.md) の「データの保存の書き出し」。範囲選択の行、CSV、`/api/plot-data/*`、ダウンロードの受け渡し）は使わない。

確かめたこと（2026-12-07。Issue #561）：

- `tests/ddviewer/compute/test_viewer_save_task.py`：2 ファイル・行グループ 3 行の元の表に、join（なし、キー、行の順）・式の列・重複のフラグを足した加工の一覧で保存し、`pl.read_parquet(<保存したファイル>)` が `table_frame(...).collect()` と `assert_frame_equal` で一致すること（行の順と型を含む）。加工の一覧が空の場合も一致すること。読めない表は `Could not save: …` でファイルを残さないこと。
- `tests/ddviewer/server/test_viewer_save_api.py`：既定の書く先、保存の答えと中身、`exists` と `overwrite`、開いたパスの Parquet（そのまま・大文字・`..`）を書く先にすると 400 で開いたパスの下の全ファイルの一覧・大きさ・更新日時・SHA-256 が同じこと、足した列のファイルとキーの join・行の順の join の結合する表のファイルを断ること、空・相対パス・無いフォルダの断り、保存の間の 409、書いている間の取り消しとプールに渡している間の取り消しで前からのファイルが同じで `*.tmp` が残らないこと、子の失敗（差し替えた書き出し）と改名の失敗で 400 `Could not save: …` と前からのファイル・`*.tmp` が残らないこと。
- `tests/e2e/test_viewer_save.py`（`desktop=False` のサーバー）：式の列を足した後、`Save as…` に既定の書く先が入り、`Browse…` は出ず、`tmp_path` の下のパスを打って `Save` すると結果の文が出て、そのファイルに足した列があること。同じパスでもう一度 `Save` すると `Replace it?` が出て、`Cancel` では書かないこと。ダイアログの細かい分岐は `tests/js/test_viewer_save_dialog.py`、`_Api.choose_save` は `tests/ddviewer/desktop/test_viewer_window.py`（偽のダイアログ）。窓の中のボタンからの呼び出しは確かめていない。

計測（2026-12-07。Issue #561）：

- 条件：Issue #558 の計測と同じ縦長（1 億行 × 60 列、30.1GB、awesome-datatable の `benchmarks/large_table/generate.py` の作り方。`tmp/` の下に作り、git に入れない）に、式の列 `pl.col("f00") * 2` を 1 つ足した表。同じマシン（Windows 11 Pro 10.0.26200、Ryzen 5 7600X3D、メモリ 31GB）、polars 2.1.0。CI では判定しない。
- 測ったもの：Viewer の子と同じ処理（`SaveTask` を `ddviewer.compute.tasks.answer` に渡し、UI のサーバーと同じく一時の名前から `os.replace`）を 1 つのプロセスで動かした。時間は保存のタスクの答えの時間（polars の import と子の起動を除く）、メモリは `uv run` のランチャーから下のプロセスツリーの、プロセスごとの `peak_wset` の和。3 回とも同じ書く先で、2 回目と 3 回目は前の回のファイルを置き換えた。
- 3 回とも成功した。時間は中央値、メモリは最大で、括弧の中は最小〜最大。

| 表 | 時間 | ピークメモリ | 書いたファイル |
| --- | --- | --- | --- |
| 1 億行 × 61 列 | 39.43 秒（29.71〜49.83） | 3.54GiB（3.46〜3.54） | 30.9GB（zstd、行グループ 131,072 行 × 764） |

- ピークメモリは Viewer の子のメモリの上限（物理メモリの 0.5。このマシンで約 15.5GiB）の 23%。合否の基準は置かない（Issue の決定）。

### 元のファイル（2026-12-07 決定。Issue #558）

- どの加工も、開いたパスの下のファイルを書き換えず、そこに新しいファイルを作らない。書くのはプロセスのキャッシュのフォルダの下だけ。保存（Issue #561）だけは使う人が選んだファイル（とその一時の名前）に書くが、表の読むファイルは書く先にできない（上の「保存」）。
  - 確かめ方：`tests/ddviewer/server/test_viewer_app.py` で、式の列（Issue #558）と重複のフラグ（Issue #559）をそれぞれ作って外す前後の、開いたパスの下の全ファイルの一覧・大きさ・更新日時・中身の SHA-256 を比べる。join（Issue #560）は、キーと行の順のそれぞれで、開いたパスと結合する表のパスの両方の下を比べる。

### 計測（2026-12-07。Issue #558）

- 条件：計画 #532 の 1-1 と同じデータを、awesome-datatable の `benchmarks/large_table/generate.py` で `tmp/` の下に作った（git に入れない）。縦長は 1 億行 × 60 列（int64 10・float64 30・低カーディナリティの文字列 10・datetime 5・bool 5。zstd、行グループ 512² 行。30.1GB）、横長は 1 万行 × 10 万列の float64（polars の `write_parquet` の既定。7.5GB）。開発者のマシン（Windows 11 Pro 10.0.26200、Ryzen 5 7600X3D、メモリ 31GB）、polars 2.1.0、awesome-datatable v0.2.0。CI では判定しない。
- 足すタスク：縦長は `pl.col("f00") * 2`、横長は `pl.col("c000000") * 2`。時間は子の中の `ExpressionWriteTask` の答えの時間（polars の import と子の起動を除く）。メモリは `uv run` のランチャーから下のプロセスツリーの、プロセスごとの `peak_wset` の和。
- 読み出し：Viewer の子と同じ経路（`TableTask` を `ddviewer.compute.tasks.answer` に渡す。子と同じく、タスクごとに読み手を作る）で、ランダムな位置の 100 行 × 最後の 50 列（加工ありは足した列を含む）を 200 回読み、p95 を求めた。加工なしはファイルの一覧の経路。
- それぞれ 3 回。時間は中央値、メモリは最大で、括弧の中は最小〜最大。

| データ | 足すタスクの時間 | 足すタスクのピークメモリ | 足した列のファイル | 読み出しの p95（加工あり） | 読み出しの p95（加工なし） |
| --- | --- | --- | --- | --- | --- |
| 縦長 | 0.42 秒（0.41〜0.46） | 0.76GiB（0.39〜0.76） | 752MB（行グループ 131,072 行 × 764） | 250.2ms（249.3〜250.5） | 59.8ms（48.3〜62.8） |
| 横長 | 0.17 秒（0.17〜0.20） | 0.30GiB（0.28〜0.30） | 76KB（行グループ 1） | 502.2ms（491.5〜503.1） | 489.5ms（471.2〜489.5） |

- 判定（基準は計画 #532 のゲート①の読み出し：足した列を含む読み出しの p95 の 3 回の中央値が 300ms 以下）：縦長は満たした（250.2ms）。横長は満たさなかった（502.2ms）が、1 秒は超えなかった。
- 内訳（1 回の読み出しを、読み手を作る時間と読む時間に分けた。20 回の中央値）：

| データ | 読み手を作る（加工あり） | 読む（加工あり） | 読み手を作る（加工なし） | 読む（加工なし） |
| --- | --- | --- | --- | --- |
| 縦長 | 156ms | 47ms | 6ms | 56ms |
| 横長 | 414ms | 56ms | 407ms | 51ms |

  - 横長の超えた分は加工によらない：加工なしの今の経路（5-2）も p95 が 489.5ms で、ほとんどがタスクごとに読み手を作るとき（10 万列のスキーマを読む）の約 410ms。足した列で増えたのは p95 で約 13ms。
  - 縦長の加工ありで増えた約 190ms は、LazyFrame で読み手を作るとき（スキーマと行数を求める）の時間。
- 代案：足した列のファイルの書き方の代案として、横長の足した列を行グループ 1,000 行（10 個）で書いて同じ内訳を測った。読み手を作る 414ms・読む 55ms で、既定（行グループ 1 つ）と変わらなかった。超えた分は足した列のファイルではなく読み手を作る時間なので、書き方は既定（`sink_parquet` の既定）のままにした。
  - 横長の 300ms を満たすには、読み手を作る時間（タスクごとの 10 万列のスキーマの読み直し）を減らす変更が要る。子をタスクごとに起動する今の 5-2 の経路の変更で、この Issue の範囲の外。

### 計測（2026-12-10。Issue #568）

- 条件：データと足す式は上の「計測（2026-12-07。Issue #558）」と同じ（awesome-datatable の `benchmarks/large_table/generate.py` で `tmp/` の下に作り直した。縦長 30.1GB、横長 7.5GB。git に入れない）。開発者のマシン（Windows 11 Pro 10.0.26200、Ryzen 5 7600X3D、メモリ 31GB）、polars 2.1.0、awesome-datatable v0.2.0、開発環境（子は `sys.executable -m ddviewer.workers.worker`）。CI では判定しない。
- 入口：UI のサーバーと同じ `TableBroker.run("table", <TableTask>, seq)`（本物の子のプロセス。Job は UI と同じく物理メモリの 0.5 を上限にした）。プールを立てて 4 秒待ち（待機の子が polars を import し終える）、加工ありは `transform` のプールで式の列を書いてから、`info` を 1 回答えさせた後に、ランダムな位置の 100 行 × 最後の 50 列（加工ありは足した列を含む）を、前の答えを待ってから次を渡す形で 200 回読み、p95 を求めた。それぞれ 3 回（毎回プールを立て直す）。時間は p95 の中央値で、括弧の中は最小〜最大。
- 変える前は Issue #568 の前の main（397a15f。同じ入口で、子はタスクごとに起動）、変えた後はこの変更。#558 の値（子の中の `answer` を直接呼んだ）とは入口が違う：変える前の値には、子の起動と待機の子への受け渡しが入る。

| データ | 変える前（加工なし） | 変える前（加工あり） | 変えた後（加工なし） | 変えた後（加工あり） |
| --- | --- | --- | --- | --- |
| 縦長 | 499.6ms（489.2〜505.5） | 533.8ms（494.3〜913.7） | 80.7ms（80.0〜83.6） | 92.3ms（80.7〜93.8） |
| 横長 | 1203.8ms（1083.0〜1345.1） | 606.9ms（539.0〜700.3） | 110.5ms（96.0〜110.6） | 111.0ms（110.8〜123.6） |

- 判定（基準は計画 #532 のゲート①の読み出し：足した列を含む読み出しの p95 の 3 回の中央値が 300ms 以下）：横長の加工ありは 111.0ms、縦長の加工ありは 92.3ms で、どちらも満たした。
- `table` の子の常駐のメモリ（200 回を読み終えた後の working set。開発環境の子はランチャーとその子のインタープリタの 2 プロセスで、その和）：

| データ | 変える前 | 変えた後（読み手を持つ子） | 変えた後（待機の子） |
| --- | --- | --- | --- |
| 縦長・加工なし | 常駐の子なし（待機の子 26〜48MiB） | 215〜243MiB | 59MiB |
| 縦長・加工あり | 常駐の子なし（待機の子 49〜54MiB） | 524〜646MiB | 59MiB |
| 横長・加工なし | 常駐の子なし（待機の子 56〜59MiB） | 407〜464MiB | 59MiB |
| 横長・加工あり | 常駐の子なし（待機の子 59MiB） | 418〜471MiB | 59MiB |

  - 読み手を持つ子のメモリは、読み終えた後も子が終わるまで（新しい読み出しに kill されるか、窓を閉じるまで）残る。
- 参考（合否には使わない）：前の読み出しが終わる前に次を渡す形（スクロールを模して 50ms ごとに 200 回渡す。3 回のうち 1 回目の後に 1 回だけ）。変える前も変えた後も、最後の 1 回のほかの 199 回は次の読み出しに kill されて取り消しになった（新しい読み出しが走っている子を kill する今の取り消しのまま）。最後の 1 回の答えまでの時間：

| データ | 変える前（加工なし） | 変える前（加工あり） | 変えた後（加工なし） | 変えた後（加工あり） |
| --- | --- | --- | --- | --- |
| 縦長 | 509.5ms | 663.2ms | 653.2ms | 886.6ms |
| 横長 | 1836.8ms | 848.0ms | 1404.8ms | 2063.0ms |

  - 重なると、最後の読み出しは待機の子が受けて読み手を作り直すので、使い回しは効かない。50ms ごとに子を kill するので、待機の子の起動（polars の import）も間に合わず、最後の 1 回は 1 回の読み手の作り直しより長くかかる。子の中の `LargeTableReader.cancel(seq)` による取り消しへの切り替えは Issue #568 の範囲の外。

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

## .parquet との関連付け（2026-12-06 ユーザー判断・2026-12-07 決定。Issue #553。5-4）

- ユーザーごとの設定 HKCU に書く。`HKEY_LOCAL_MACHINE` には書かず、管理者の権限は要らない（UAC の昇格もしない）（ユーザー判断）。
- Viewer の `…` メニューで「関連付ける」「外す」を選んだときだけ書き、起動時（引数あり・なし・`--worker`・`--port`）には書かない。メニューを開いたときに読むだけ（ユーザー判断）。
- テストはこのマシンの実際のレジストリを書き換えない（書き込む先を差し替えて確かめる）（ユーザー判断）。
  - 実装：`tests/ddviewer/conftest.py` が、Viewer のすべてのテストで本物の `winreg` の書き込みの関数（`CreateKey`・`CreateKeyEx`・`SetValue`・`SetValueEx`・`DeleteKey`・`DeleteKeyEx`・`DeleteValue`）を、呼ばれたら失敗するものに差し替える。テストは、メモリの上の偽のレジストリ（辞書）と偽の `winreg` で確かめる。
- ダブルクリックしたときの引数は「起動の引数」の `ddviewer.exe <path>` と同じ（`"%1"` がファイルの絶対パスになる）。複数のファイルを選んで開くと、エクスプローラーがファイルごとに 1 回ずつ起動するので、1 ファイル = 1 プロセスになる。

書く値（ProgID は `ddviewer.parquet`。`<exe>` は関連付けを選んだ `ddviewer.exe` の絶対パス（`sys.executable`）。値はすべて `REG_SZ`）：

| キー（`HKEY_CURRENT_USER` の下） | 値の名前 | 値 |
| --- | --- | --- |
| `Software\Classes\ddviewer.parquet` | （既定） | `Parquet file` |
| `Software\Classes\ddviewer.parquet\DefaultIcon` | （既定） | `"<exe>",0` |
| `Software\Classes\ddviewer.parquet\shell\open\command` | （既定） | `"<exe>" "%1"` |
| `Software\Classes\.parquet` | （既定） | `ddviewer.parquet` |
| `Software\Classes\.parquet\OpenWithProgids` | `ddviewer.parquet` | 空の文字列 |

- 理由：HKCU の `Software\Classes` での普通の関連付けの形。`OpenWithProgids` に入れると「プログラムから開く」の候補にも出る。
- 書いた後と消した後に `SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, NULL, NULL)` でエクスプローラーに知らせる。
- 書けなかったとき（`OSError`）：エラーを知らせ、途中まで書いた値は戻さない。
  - 理由：もう一度選べば書き直せる。戻す処理の失敗を増やさない。

メニュー：

- 表の画面とスタート画面の `…` メニュー（上の「`…` メニュー」）の最後に、関連付けの項目を 1 つだけ出す。窓のときだけ出し、`--port` のブラウザでは出さない（2026-12-10 ユーザー判断。Issue #577。それまでは、ツールバーの右端とスタート画面の右上の別の `…` のボタンで、`Associate .parquet files with ddviewer` と `Remove .parquet association` の 2 項目）。
  - データを開かなくても関連付けられるよう、スタート画面にも置く。
- 項目の文はメニューを開くたびに `association_state()` で今の状態を読んで決める（`ddviewer.desktop.association.association_state` の `associated`。答えが来るまで無効）：
  - 関連付けていない：`Open .parquet files with ddviewer by default`。選ぶと `associate()`。
  - 関連付けている：`Stop opening .parquet files with ddviewer`。選ぶと `dissociate()`。
  - 理由（文）：何が起きるかが伝わる（Issue #577 の [auto]）。
- 「関連付けている」は、exe のとき、かつ `shell\open\command` の値が今の `"<exe>" "%1"` で、`.parquet` の（既定）が `ddviewer.parquet` のとき。それ以外は「関連付けていない」（2 つの状態のどちらかに必ず当たる）。exe を別の場所に移した後や、ほかのアプリが（既定）を取った後は「関連付けていない」になり、選び直せば新しいパスに書き直せる。Viewer の値が一部だけ残っているときも「関連付けていない」（関連付け直すと全部書く）。
- 開発環境（`sys.frozen` が無い）では項目を無効にし（文は `Open .parquet files with ddviewer by default`）、`title` に `Available only in ddviewer.exe` を出す。窓の JS API の `associate()`・`dissociate()` も、開発環境では何も書かずにこの文をエラーとして返す。
  - 理由：開発環境の `sys.executable` は python.exe なので、関連付けると `.parquet` が python.exe で開かれてしまう。
- 選んだ後は、ページのダイアログ（`OK` だけ、Esc でも閉じる）で結果を出す：
  - 関連付けた：`.parquet files now open in ddviewer.`
  - そのとき `UserChoice` の `ProgId` が `ddviewer.parquet` 以外なら、改行して `Windows still opens them with the app chosen before. To change it, right-click a .parquet file, choose "Open with", pick ddviewer and check "Always".` を足す。
  - 外した：`The .parquet association of ddviewer was removed.`
  - 書けなかった：`Could not change the .parquet association: <OS のエラー>`

`UserChoice`（`HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.parquet\UserChoice`）：

- 読むだけで、書かない・消さない。Windows の「既定のアプリ」の画面も開かない。
  - 理由：Windows がハッシュで守っていて、アプリが書くと無効にされる。利用者が以前に別のアプリを「常にこのアプリを使う」で選んでいれば、その選択がこちらの値より勝つ。そのときはダブルクリックで開かないままだが、手順を知らせることで受け入れる。

外すときに消すもの（`ddviewer.desktop.association.dissociate`）：

- `Software\Classes\ddviewer.parquet` のキーを、下のキーごと消す（`winreg.DeleteKey` は下のキーのあるキーを消せないので、深いキーから順に消す）。
- `Software\Classes\.parquet\OpenWithProgids` の値 `ddviewer.parquet` を消す。
- `Software\Classes\.parquet` の（既定）は、`ddviewer.parquet` のときだけ消す（ほかのアプリの値なら触らない）。
- その後、`OpenWithProgids` と `.parquet` のキーが空（値も下のキーも無い）なら、そのキーも消す。
- 無いキーや値を消そうとしたとき（`FileNotFoundError`）は何もしない（何度選んでもよい）。
- 理由：ほかのアプリの値を消さない。以前の（既定）を覚えて戻すことはしない。HKCU の（既定）を別のアプリが使っていた場合に、それが戻らないのは受け入れる（そのアプリは多くは `OpenWithProgids` に残る）。
- zip を展開して使う配布のままで、インストーラーとアンインストーラーは無い。exe のフォルダを消す前に `Stop opening .parquet files with ddviewer` を選ぶのは利用者に任せる。

コードの形（`ddviewer.desktop.association`）：

- `Registry`（Protocol）：HKCU の下の相対パスで、値を読む・書く・消す、キーを下ごと消す、キーがあるか、キーが空か。
- `WinRegistry`：`winreg` で HKCU を読み書きする実装。`winreg` はこのクラスの中で import する（CI の Linux でもモジュールを import できる）。`winreg` に当たるモジュールを引数で受け取り、テストでは偽物を渡す。
- `associate(registry, exe)`、`dissociate(registry)`、`association_state(registry, exe)`（開発環境では `exe` が None）、`notify()`（`SHChangeNotify` を ctypes で呼ぶ。Windows 以外では何もしない）。
- 窓の JS API（`ddviewer.desktop.window._Api`）は、呼ばれるたびに `WinRegistry()` を作って使う。テストでは偽のレジストリを返すものを渡す。

## 未確認事項

- exe の窓からの起動：ビルドした `ddviewer.exe` の窓が開いて表を出すこと、`PYINSTALLER_RESET_ENVIRONMENT=1` を付けた自分の起動と `ddviz.exe` の起動が、別のアプリとして（それぞれのスプラッシュで）始まること。確かめたのは開発環境の窓と、exe の子（`ddviewer.exe --worker` が `info`・`read` に答える。2026-12-07、手元と CI の `packaging/smoke.py`。[ddviz 仕様](spec.md) の「リリースの exe」の「確かめ方」）まで。
- exe の窓の加工（Issue #558）：ビルドした `ddviewer.exe` の窓で、`…` → `Add column by expression…` から式の列を足し、表に出て外せること。確かめたのは開発環境の `--port` のサーバーの E2E（`tests/e2e/test_viewer_expression_column.py`）と、exe の子（`ddviewer.exe --worker` が式の列を書くタスクと、その列のある表の `read` に答える。CI と手元の `packaging/smoke.py`）まで。マージの後にユーザーが確かめる。
- exe の窓の重複のフラグ（Issue #559）：ビルドした `ddviewer.exe` の窓で、`…` → `Flag duplicates…` から重複のフラグを足し、表のフィルタで重複の行だけにできること。確かめたのは開発環境の `--port` のサーバーの E2E（`tests/e2e/test_viewer_duplicate_flag.py`）と、exe の子（CI の `packaging/smoke.py`）まで。マージの後にユーザーが確かめる。
- 実際のレジストリへの関連付け（Issue #553）：ビルドした `ddviewer.exe` で `…` メニューの項目を選び、エクスプローラーで `.parquet` をダブルクリックすると Viewer の窓で開くこと、`Stop opening .parquet files with ddviewer` で開かなくなること。このマシンのレジストリを書き換えないというユーザー判断のため、実装では確かめていない。マージの後にユーザーが確かめる。
- 窓のタイトルバー（Issue #577）：ビルドした `ddviewer.exe` の窓で、段のドラッグ・最大化・スナップ・リサイズ、`…` メニューの各項目、ダークのテーマの PC での OS のボタンと上端の帯の色、関連付けの 1 項目。確かめたのは開発環境の `--port` と窓の印を付けたページの E2E（`tests/e2e/test_viewer_menu.py`・`test_viewer_colors.py`）と、偽のレジストリでの色の選び方まで。マージの後にユーザーが確かめる。
