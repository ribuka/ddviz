置き換えた決定と、消した機能の記録。`docs/spec/` の領域のファイルから移した経緯を、元のファイルと見出しの順に置く。

# ddviz 仕様の経緯

## architecture.md

### プロセス構成

- 案 1 を採用した箇条（2026-12-17 まで。Issue #760 の前）：「メモリを占有し続けるのは、待機プロセスと UI のプロセスだけになる。」待機プロセスは、7 つのプールに計 8 個が、アプリを開いている間ずっと立っていた。
- 案 1 を採用した箇条（2026-12-17 まで。Issue #764 の前）：「待機プロセスはプールごとに 1 つ（plot のプールは 2 つ。下の「待機プロセス」）」。

### 遅延変換（2026-10-26 決定）

- 破棄する時機 の行（2026-12-15 まで。Issue #736 の前）：「Load 時（期限と容量）と、変換の後（容量）」。フォルダの入力を足したとき（af400dd）から、変換する部品が無い `Source.convert` でも毎回整理していた（理由の記録は無い）。残す部品は `Path.resolve` で比べていた。
- 最後に使った日時 の行（2026-12-15 まで。Issue #739 の前）：「集約が終わったら `os.utime` で今にする」。描画・ズーム・大きさの変更の答えは、集約の後に描いた列の全部品の `os.utime`（`Source.touch`）を待ってから返していた。

### UI のサーバーと使い捨てプロセスの通信（2026-10-26 決定）

- exe の形式 の行：
  固定版の同梱は 2026-11-02 にやめた。

- 答えた子の使い回し（2026-12-10。Issue #568） の行：
  Viewer は 2026-12-12 に消した：Issue #636。

- 答えた子の使い回し の行（2026-12-17 まで。Issue #764 の前）：
  「子の側は、続けて答える指定（`--reuse`）で起動され、標準入力が閉じるまで次の行を読む。」ddviz の子は `ddviz.workers.worker.REUSE`、`--reuse`。exe では `ddviz.exe --worker --reuse`。

- 待機プロセス の行（2026-12-17 まで。Issue #764 の前）：
  決定：「polars を import 済み（フッタは未解析）の子をプールごとに 1 つ立てておく。plot のプールだけは 2 つ（`WorkerPool` の引数 `standbys`、`ddviz.server.broker.STANDBYS`。2026-12-15。Issue #733）。タスクは先に起動した待機プロセスに渡し、渡す前に次の待機プロセスを 1 つ立てて、数を保つ。」
  理由：「plot のプールを 2 つにする理由：1 回の要求の中でタスクが続く（列の変換の後の描画、フィルタの列の変換の後のズーム・パン、Load の schema の後の最初の描画）。待機プロセスが 1 つだと、2 つ目のタスクは 1 つ目を渡したときに起動したばかりの子に渡り、その import（約 0.5 秒）を待った。2 つにすると、2 つ目も渡す前に起動していた子が受ける。ほかのプールを 1 つのままにするのは、1 つ増やすと待機プロセス 1 つ分のメモリが常に増えるため（summary のプールは #661 でタスクをまとめて対処した）。苦手な入力：3 つ以上のタスクが import の時間より短い間隔で続くとき（変換、範囲から除くフラグの変換、描画。素早いズーム・パンの 3 回目以降）、3 つ目は 1 つ目を渡したときに起動した子の import の残りを待つ。3 つにすると常駐のメモリがさらに増えるので受け入れる」

- 待機プロセスの停止 の行（2026-12-17 まで。Issue #764 の前）：
  「全 7 プールの待機プロセスを止める（`TaskBroker.sleep_standbys` が各プールの `WorkerPool.sleep` を呼ぶ）。」「止めた後、プールに最初のタスクが来たら、`submit` がそのプールの待機プロセスの数（plot は 2、ほかは 1）より 1 つ多く立てて、先に立てたものにタスクを渡す。（略）ほかのプールは、そのプールに次のタスクが来るまで立て直さない。止めるのも `submit` もプールのロックの中で動くので、タスクの子は殺さない（`submit` が先なら補った待機プロセスを止めることがあるが、次のタスクがまた立て直す）。」理由の「窓の前に戻っただけで 8 個が立つ」。

- タイトルバー（2026-11-13 決定・実装。Issue #125、方式は Issue #172 で確かめた） の行：
  `dark` は 2026-12-12 に消した：Issue #649。

- 選択の画面から開く入力のページの読み込み（2026-12-10 決定・実装。Issue #589） の行：
  待つ仕組みは 2026-12-11 に Viewer と共有するため `ddcommon` に移し、2026-12-12 に ddviz に戻した。Issue #609・#649。Viewer は 2026-12-12 に消した）。Viewer のスタート画面の同じ問題は Issue #609 で直した。

### タイトルバー・アプリメニュー（2026-11-13 決定・実装。Issue #125）

- グラフの画面の窓のタイトル（2026-12-17 まで。Issue #765 の前）：グラフの画面の段にも窓のタイトル（`.titlebar-title`、`document.title`）の文字を出し、長いタイトルは `text-overflow: ellipsis` で末尾を省いていた。#765 でグラフのタブをそこに置き、データの名前は OS の窓のタイトルと `…` の `title` に移した。
- `New` の確認の本文（2026-12-17 まで。Issue #765 の前）：`This discards the current graph settings and filters and returns to the Parquet file selection.`。#765 でグラフのタブを足し、全部のタブを捨てる文にした。

## development.md

### パッケージ構成（2026-10-30 決定。2026-12-12 に `ddviz` の 1 つに戻した：Issue #649）

- 2026-12-07 に 3 つのパッケージに分けた：Issue #549。

- `tests/ddcommon/<サブパッケージ>/` のテストは、#649 で `tests/<サブパッケージ>/` に移した（ファイル名は重ならなかった）。

- `tablecache.py` の行：
  表の写しの置き場所（`tablecopy`）は 2026-12-13 に消した（Issue #669。「表の写し」）

- キーのハッシュでディスクに分ける `hash_pieces` は、Viewer の join も使っていたので `joinkeys.py` に移した（2026-12-07。Issue #560）。

### 型検査（2026-12-10 決定。2026-12-13 に 4 つのルールを src と packaging で有効にした：Issue #708）

- 切るルールの段落（2026-12-10）：
  - 次の 9 つのルールは切る（`[tool.ty.rules]`）。2026-12-10 に全ルールで測ると 3,237 件（src 586、tests 2,648、packaging 3）で、その 99% がこの 9 つだった。括弧の中は、導入の変更で直した後の件数。
    - `invalid-argument-type`（1,544）、`not-subscriptable`（777）、`missing-union-attribute`（364）、`missing-attribute`（188）、`invalid-assignment`（148）、`unsupported-operator`（56）、`not-iterable`（44）、`no-matching-overload`（34）、`invalid-explicit-return`（30）。

- `part_of` の行：
  `invalid-explicit-return` が 2 件残る（切ったルールなので失敗にならない）。

- `# ty: ignore` の行：
  外せない 3 か所（式を読んで polars を呼ぶ `ddviz.compute.polarsexpr` と `ddviz.compute.tableframe` の 2 か所、位置引数が多すぎることを確かめる `tests/server/test_plan.py` の 1 か所）。

### E2E テスト（2026-10-30 決定）

- `app_page` の行数の待ち（2026-12-16 から 2026-12-17 まで。Issue #749 で足し、Issue #758 で画面の件数の欄を 1 行にして外した）：
  - `app_page` は、列リストの非 null の行数が届くまで待ってから返す（`tests/e2e/conftest.py` の `wait_columns_counted`。件数の欄に` column`が出て、` (counting non-null rows)`が消えるまで。2026-12-16、Issue #749）。直したのはテストの側で、画面は変えていない。
    - 理由（原因）：行数を数えている間、列リストの上の件数の欄は`10 of 10 columns (counting non-null rows)`のように出て、手元の Windows（列リストの幅 240px、12px の Segoe UI）では 2 行に折り返す。列リストは約 1 秒後に検索し直し（`columns.js` の `PENDING_RETRY_MS`）、行数が届くと注記が消えて欄が 1 行になり、列リストが 16px 上へ動く（列の行の高さは 21px）。Chrome はドラッグを始めるときに、押した位置をその時点で当たり判定し直すので、押してから `dragstart` までの間に列リストが動くと、押した列の 1 つ下の列のドラッグが始まる。押下が動いた要素に遮られれば、playwright は押し直し、ドラッグは始まらない（上の`drop_on_filters`の理由）。Issue の 3 件（`test_axis_tick_angle.py` の 2 件と `test_scatter.py` の 1 件）は、どれも `app_page` の直後の `place` で落ちた。隣の列が置かれる 2 件はこの形をしている。`drag_to` が 30 秒で時間切れになった 1 件は、trace が残っておらず、この動きとの関係は確かめていない。Issue #37 の要素の作り直し（「非 null の割合」、`docs/spec/ui.md`）とは別の原因。
    - 確かめたこと（2026-12-16、main c6e84ec、手元の Windows 11 Pro、headless の Chrome）：`test_axis_tick_angle.py` のデータで、`app_page` の直後から件数の欄を記録すると、約 0.9 秒で欄が高さ 36px（2 行）になり、約 1.9 秒で 20px（1 行）に戻り、列リストの上端が 153px から 137px へ動いた。行数の答えを止めた間に `small` の中央で `mouse.down` し、答えを通して列リストが動いてから Y へ動かして離すと、`dragstart` は `interest`（`small` の 1 つ下）に出て、Y のチップも `interest` になった。直す前のファイルごとの実行は、負荷の低い時間に 5 回とも通った（Issue の失敗は再現しなかった）。直した後、`test_axis_tick_angle.py` と `test_scatter.py` をファイルごと続けて 5 回流し、5 回とも 49 件が通った（1 回 271〜448 秒。同じ PC でほかの作業のテストも動いていた）。
    - 回帰のテスト：`test_scatter.py` の `test_the_page_of_the_tests_waits_for_the_counts_of_the_column_list`（最初の 2 つの答えを `pending` にしても、`wait_columns_counted` が行数の届いた答えまで待つ。2 つ目の `expect` を外すと落ちる）。

### awesome-datatable の大規模用の部品（2026-12-07 決定・実装。Issue #543。計画 #532 の 4-0）

- 列の索引の `setShown`・`describe`・`data-column` を Viewer が使った。

### 大規模用の部品の並べ替えた順の写し（2026-12-10 決定・実装。Issue #577。2026-12-11 に v0.2.2 の `copy_mode` に替えた：Issue #631）

- ddviz の表の写し（写しを作るためだけの読み手が `copy_mode="background"` で作った）は 2026-12-13 にやめた（「表の写し」。Issue #669）。
- それまで（2026-12-10 から 12-11）は、写しを作り始める部品の `_start_copy` を何もしないものに置き換えた子クラス（`ddcommon.compute.largetable.reader_without_copy`）で止めていた（作った後すぐ `close()` を呼ぶやり方は、小さな表では `close()` より前に写しを書き終えることがあり、CI でまれに落ちたのでやめた：Issue #623）。v0.2.2 で部品の引数で止められるようになったので、子クラスとそのモジュールは消した（Issue #631）。
- 2026-12-13 に、写しをやめて消した `tests/compute/test_large_table_task.py` の `test_a_read_without_a_copy_writes_none` から替えた。

### 共有部分のパッケージ（2026-12-06 ユーザー判断・決定。2026-12-12 に ddviz にまとめ直した：Issue #649）

- Issue #533。移動は #532 の 5-1。2026-12-12 に Viewer を消した：Issue #636。

アプリの土台を、ddviz のパッケージと分けて `ddcommon` に置く。Parquet の軽い Viewer を ddviz と別のアプリとして同じリポジトリから出すために分けた（計画は #532。パッケージの移動は 2026-12-07。Issue #549。下の「移動の実装」）。Viewer は 2026-12-12 に消した（下の「Viewer の削除」）。この節の下の表と項は、`ddcommon` があったときの経緯として残す。

- Viewer の削除（2026-12-11 ユーザー判断。2026-12-12 実装。Issue #636。計画 #628 の 4）：Viewer の機能を ddviz に移し終えたので（#629〜#635）、Viewer のパッケージと exe、そのテスト（単体・JS・E2E）、Viewer の仕様の文書を消した。0.x で後方互換は要らない。
  - Viewer の仕様のうち ddviz に移した機能の決定は、それぞれの Issue でこの文書に書いた：表の写し（「表の写し」、計測は「表の写しの読み出し」。Issue #631。2026-12-13 にやめた：Issue #669）、列の置き換え（「列の置き換え」。Issue #632）、式の行のフィルタ（「式のカード」。Issue #633）、保存（「表全体の保存」。Issue #634）。

- `ddcommon` は残す（ddviz だけが使う）。`ddcommon` を ddviz にまとめ直すかは別に決める。Viewer のために設けた引数（`RunLog` の `keep` と `marker`、下の「RunLog の引数」）は、ddviz の値（`keep=None`・`marker=True`）しか渡されなくなったが、そのまま残す（まとめ直すときに決める）。→ #649 でまとめ直し、引数も消した（下の「ddviz へのまとめ直し」）。
- 配布物は `ddviz.exe` だけになった（「リリースの exe」）。
- Viewer の削除 の箇条（2026-12-18 まで）：「README に、Windows の設定の「既定のアプリ」で変える方法を書いた。」README の節「以前の版で `.parquet` を関連付けていたとき」に、「設定」→「アプリ」→「既定のアプリ」で `.parquet` の行のアプリ（`ddviewer.exe`）を変える手順を書いていた。

2 つのパッケージ（2026-12-06 ユーザー判断。#532 の 5-1 で作った。2026-12-12 に Viewer のパッケージを消した：Issue #636）：

| パッケージ | 役割 |
| --- | --- |
| `ddcommon` | アプリの土台（窓、トークンの認証、ポート、ログ、子プロセスの起動・Job Object・kill、入力の Parquet の列挙） |
| `ddviz` | アプリ |

- パッケージの間の import の向き（2026-12-06 ユーザー判断。#532 の 5-1）：`ddcommon` は `ddviz` を import しない。`ddviz` は `ddcommon` を import してよい。
- 動くプロセスで分ける（2026-12-06 ユーザー判断。#532 の 5-1・5-2）：`ddcommon` の中も、上の表と同じく「動くプロセス」で分け、polars を使うモジュールは子だけで動くサブパッケージに置く。
- サブパッケージの名前は、両方のパッケージとも上の表と同じ（`desktop`・`server`・`workers`・`shared`・`compute`）にする（2026-12-06 決定。#532 の 5-1）。使うものだけを作る。
  - 理由：同じ名前なら、上の表の「動くプロセス」と import の向きを、そのまま両方のパッケージに当てはめられる。
- 各パッケージの中の向きは上の表と同じ。パッケージをまたぐときも同じ規則にする（2026-12-06 決定。#532 の 5-1）：`ddviz.<p>` が import してよい `ddcommon` のサブパッケージは、`<p>` 自身と、上の表で `<p>` が import してよいものだけ。
  - 例：`ddviz.server` は `ddcommon.server`・`ddcommon.shared`・`ddcommon.workers` を、`ddviz.compute` は `ddcommon.shared` を import してよい。`ddviz.desktop` は `ddcommon.desktop` だけ。
  - 子の入口（`ddviz.workers.worker`）が、子が起動した後に自分のパッケージの `compute` を import する例外も今と同じ。
- 検査（#532 の 5-1）：`tests/test_layers.py`。
  - パッケージの間の向き（`ddcommon` は `ddviz` を import しない）。
  - 上の規則のサブパッケージの向き（パッケージをまたぐときも含める）。
  - 両方のパッケージの UI 側の全モジュール（`compute` の外）と `ddviz.__main__` を新しいインタプリタで import して、polars が読まれないこと。

`ddcommon` に移した範囲（2026-12-06 決定。移動は #532 の 5-1）：

- Viewer の最初の版（#532 の 5-2）が使うモジュールだけを移した。
  - 理由：使わないものまで移すと 5-1 の移動が大きくなり、「両方が使う土台」という境界の意味がぼやける。後で Viewer が使うようになったモジュールは、そのときの変更で移した（下の「後で移したもの」）。
- アプリごとに違う値（アプリの名前、ファイル名、コマンド）は、移した部品が引数で受け取る。ddviz が渡す値は移す前のまま。
- 移したもの（移す前の `src/ddviz` を読んで決めた）：

| 移す前のモジュール | 移した先 | 用途 | アプリが渡す値 |
| --- | --- | --- | --- |
| `server/auth.py`（`TokenAuth`） | `ddcommon.server` | localhost のトークンと Cookie での認証 | Cookie の名前（ddviz は `ddviz-token`） |
| `desktop/ports.py`（`browsable_socket`） | `ddcommon.desktop` | UI のサーバーのソケット（Chromium の拒むポートを避ける。Issue #434） | なし |
| `desktop/runlog.py`（`RunLog`、`app_data_dir`） | `ddcommon.desktop` | ログ（未処理の例外、uvicorn のログ、`faulthandler`）と `%LOCALAPPDATA%\<アプリの名前>` | アプリの名前、ログのファイル名、残す件数、「実行中」の目印を使うか |
| `desktop/dll_access.py` | `ddcommon.desktop` | exe の起動時に、同梱の DLL からインターネット由来の印を外す（Issue #207） | メッセージの中のアプリの名前 |
| `desktop/messages.py`、`desktop/splash.py` | `ddcommon.desktop` | 窓を開く前のメッセージボックス、exe のスプラッシュを閉じる | メッセージボックスのタイトル |
| `desktop/webview2.py`、`desktop/offline.py` | `ddcommon.desktop` | WebView2 の UI スレッドでの操作、窓が外へ通信しないこと（オフラインで動く。Issue #377） | なし |
| `desktop/webview2_access.py` | `ddcommon.desktop` | WebView2 の固定版の場所と、Windows 10 系での固定版のフォルダの権限の確認 | メッセージの中のアプリの名前 |
| `workers/runner.py`（`WorkerPool`） | `ddcommon.workers` | 子の待機プロセス、タスクの受け渡し、古い子の kill、答えた子の使い回し（`reuse`） | 子のコマンド（開発環境で `-m` に渡すモジュール。`ddviz.workers.worker`） |
| `workers/jobs.py`（`WorkerJob`） | `ddcommon.workers` | Job Object（UI が落ちたら子も終わる。子の合計のメモリの上限） | なし |
| `workers/system_memory.py` | `ddcommon.workers` | 子の合計のメモリの上限（物理メモリの総量） | なし |
| `shared/inputs.py` | `ddcommon.shared` | 開くパスの Parquet ファイルの列挙と並び順（polars-helpers の `list_parquet_files` を呼ぶ）、入力の名前 | なし |
| `shared/natural.py` | `ddcommon.shared` | カテゴリの水準と列名の自然順のキー（polars-helpers の `natural_keys`。ファイルの順と同じ規則） | なし |

- 移さなかったもの（Viewer が使わなかったので ddviz に残した）：

| モジュール | 中身 |
| --- | --- |
| `desktop/window.py` | ddviz の窓（選択の画面、`New`、描画設定のファイル） |
| `desktop/single_instance.py` | 同時利用の制限 |
| `workers/slots.py` | 重い処理の枠 |
| `workers/worker.py` | 子の入口。自分のパッケージの `compute` を import するので、アプリのパッケージに置く |
| `workers/workingset.py`、`desktop/webview2_processes.py` | フッタのメモリ表示 |
| `desktop/titlebar.py` | ページがタイトルバーの段に描く仕組みとアプリメニュー。2026-12-10 に段の仕組みだけを移した（下の「後で移したもの」。Issue #577） |
| `desktop/downloads.py`、`desktop/fileshell.py` | データの保存 |
| `desktop/runtime_check.py` | exe の .NET の DLL の検査（CI の `packaging/smoke.py`） |
| `shared/cache.py` | ddviz の列のキャッシュ |
| `server`・`shared`・`compute` のほかのモジュール | ddviz の画面と計算 |

後で移したもの（2026-12-10 決定・実装。Issue #577）：Viewer の窓もページがタイトルバーの段を描くため、`src/ddviz/desktop/titlebar.py` を `src/ddcommon/desktop/titlebar.py` に `git mv` で移した。

- 段の色（`ROW_COLOR`）はアプリが渡す（`TitleBar(CaptionColors(row, dark))`。`dark` は 2026-12-12 に消した：Issue #649。ddviz は `ddviz.desktop.window.CAPTION_COLORS`（`#f3f3f3`、ライト）で、移す前と同じ）。
- ページの側も分けた：段の高さとボタンの幅を CSS 変数にする部分を `src/ddviz/static/js/titlebar.js` から `src/ddcommon/static/caption.js` に、段とメニューの見た目を `src/ddviz/static/titlebar.css` から `src/ddcommon/static/titlebar.css` に移した。ddviz に残したのはアプリメニューの中身（Edit・Preferences・`New`・`Quit` など）と、ddviz だけの部品（undo・保存の履歴・右の欄の開閉のボタン、サブメニュー）。ddviz の `index.html` は `/common/titlebar.css` を `/static/titlebar.css` の前に、`/common/caption.js` を `/static/js/titlebar.js` の前に読む。ddviz の見た目と動きは変えていない。
- 理由：両方の窓が同じ OS の仕組み（#172 で確かめた方式）を使う。写して持つと、片方の直しがもう片方に届かない。

後で移したもの（2026-12-11 決定・実装。Issue #609）：Viewer のスタート画面も JS API の呼び出しの中でページを移るため、`src/ddviz/desktop/window.py` の `_after_this_thread` を `src/ddcommon/desktop/jsapi.py` の `after_this_thread` に移した。スレッドに印を付ける部分（`_App.answering`）はアプリの窓に残す。

後で移したもの（2026-12-07 決定・実装。Issue #558。#532 の 5-5 の 1）：Viewer の式の列が ddviz の式のフラグと同じ検査と値を使うため、ddviz の `shared` の `flagexpr.py`・`flagallowed.py` を `ddcommon/shared/` に `git mv` で移し、ddviz の `compute` の `flagexpr.py` の式を作る部分（`_value`・`_call`・`flag_expression`・`kept_type`・`_without_nan` と、モジュールをまたいで使うので公開の名前にした `typed`（旧 `_typed`）・`first_paragraph`（旧 `_first_paragraph`））と ddviz の `compute` の `temporal.py` の `temporal_kind` を新しい `ddcommon/compute/` に移した。ddviz のタスク（`run_flag_check`・`run_flag_expression`）と ddviz だけが使う関数（`listed_type`・`as_number`・`with_numbers`）は ddviz に残し、`ddcommon.compute` から直に import する（旧モジュールを通した再エクスポートは置かない）。ddviz の振る舞いは変えていない。`ddcommon.compute` は子だけのサブパッケージで、import してよいのは `ddcommon.shared` だけ（上の「パッケージ構成」の表の `compute` と同じ。`tests/test_layers.py`）。

後で移したもの（2026-12-07 決定・実装。Issue #559。#532 の 5-5 の 2）：Viewer の重複のフラグの既定の名前（`duplicated`、`duplicated_2`…）を ddviz と同じ規則で求めるため、ddviz の `shared/joined.py` の `free_name` を `ddcommon/shared/names.py` に移した（モジュールだけを移すと `joined.py` の結合の名前も付いてくるので、関数だけを移した）。ddviz（`ddviz.shared.joined`・`ddviz.server.flags`・`ddviz.compute.duplicateflags`）は `ddcommon.shared.names` から直に import する。ddviz の振る舞いは変えていない。

後で移したもの（2026-12-07 決定・実装。Issue #560。#532 の 5-5 の 3）：Viewer の join が ddviz の横の結合と同じ規則でキーの重複を数え、足す列に名前を付けるため、ddviz の `compute/join.py` の `hash_pieces`・`duplicate_keys`・`_duplicates`・`_text` と `ONE_BUCKET_ROWS`・`BUCKETS`・`DUPLICATE_EXAMPLES` を `ddcommon/compute/joinkeys.py` に、`shared/joined.py` の `joined_names` と `INDICATOR`・`SUFFIX` を `ddcommon/shared/names.py` に移した。ddviz の対応表・部品・比べるタスク（`run_join`・`run_join_convert`・`run_join_equal`）は移さない（Viewer に部品の仕組みが無かった）。
  - 移した側と残る側の両方が使う `_free`（キーと重ならない列の名前）は、`free_column` として `joinkeys.py` で公開し、ddviz の `run_join` の行番号の名前もそれで決める。重複の確かめの列の名前（`_COUNT`）と分ける列の名前（`_BUCKET`）は `joinkeys.py` に移した（`ddviz.compute.joinsummary` の `_COUNT` は自分の数え上げの列で、別に持つ）。
  - 分ける数の判定（1,000 万行以下なら 1、超えれば 16）は、ddviz の `run_join`・`run_join_summary` と Viewer で同じ式だったので `bucket_count` にまとめた。テストは `ddcommon.compute.joinkeys.ONE_BUCKET_ROWS` を差し替えて 16 の経路を通す。
  - ddviz（`ddviz.compute.join`・`joinsummary`・`joinrows`・`ddviz.server.source`）は `ddcommon` から直に import する。ddviz の振る舞いは変えていない（`tests/compute/test_join*.py`・`tests/server/test_join*.py`・`tests/e2e/test_join_dialog.py` がそのまま通る）。

移動の実装（2026-12-07 決定・実装。Issue #549。#532 の 5-1）：

- 上の表の 14 モジュールを `git mv` で `ddcommon` の同じ名前のサブパッケージに移した（モジュールの表は「パッケージ構成」の「`ddcommon` の中の分け方」にあった。2026-12-12 に消した：Issue #649）。ddviz の振る舞い（ログのファイル名、Cookie の名前、メッセージの文とタイトル、フォルダ）は変えていない。
- アプリに固有の値の渡し方（2026-12-07 決定）：移したモジュールは、ddviz に固有の値を引数で受け取り、ddviz の値を既定にしない（必須）。
  - 理由：既定を置くと、別のアプリ（当時の Viewer）が渡し忘れたときに ddviz の Cookie やフォルダを黙って共有する。呼び出し側の変更は増えるが受け入れる。
  - 変えた形と ddviz が渡す値：

| 移したもの | 形 | ddviz が渡す値（置き場所） |
| --- | --- | --- |
| `TokenAuth` | `TokenAuth(app, token=..., cookie=...)`。モジュールの定数 `COOKIE` は消した | `"ddviz-token"`（`ddviz.server.app.COOKIE`） |
| `app_data_dir` | `app_data_dir(app)`：`%LOCALAPPDATA%\<app>`（無ければ `~/.cache/<app>`） | `"ddviz"`（`ddviz.desktop.appdir.app_dir`） |
| `RunLog` | `RunLog(base, log_name, *, keep, marker)`（下の「RunLog の引数」。2026-12-12 に `RunLog(base, log_name)` にした：Issue #649） | `RunLog(app_dir(), "ddviz.log", keep=None, marker=True)`（`ddviz.desktop.window`） |
| `show_warning` | `show_warning(text, title)` | `"ddviz"`（`ddviz.desktop.appdir.show_warning`） |
| `denied_message` | `denied_message(folder, app)`：文の中の「`<app>` からは付けられませんでした」 | `"ddviz"`（`ddviz.desktop.window`） |
| `worker_command` | `worker_command(module)`：exe では `[sys.executable, "--worker"]`、開発環境では `[sys.executable, "-m", module]` | `"ddviz.workers.worker"`（`ddviz.server.broker.WORKER_MODULE`） |
| `WorkerPool` | `command` を必須にした（`worker_command()` の既定をやめた） | `worker_command("ddviz.workers.worker")`（`ddviz.server.broker.TaskBroker.start` が `make_pool` に渡す） |
| `choose_runtime`（2026-12-07。Issue #551 で `ddviz.desktop.window` の `_choose_runtime`・`fixed_runtime`・`NO_RUNTIME_MESSAGE` から移した） | `choose_runtime(app, warn, settings)`：`app` はメッセージの中のアプリの名前（ランタイムが無いときの文の `<app>.exe`、`denied_message`）、`warn` はメッセージボックス、`settings` は pywebview の `webview.settings`（`webview2_access` は pywebview を import しない）。ランタイムが無いときの文は `no_runtime_message(app)` | `choose_runtime(APP_NAME, show_warning, webview.settings)`（`ddviz.desktop.window.run_window`） |

- `dll_access.py` の文には今アプリの名前が無いので、引数を足していない。移したモジュールの docstring とコメントの `ddviz` は「the app」などに言い換えた（`ddcommon` に ddviz の名前を書かない）。
- ddviz のアプリの名前の置き場所（2026-12-07 決定）：`src/ddviz/desktop/appdir.py` の `APP_NAME = "ddviz"` と、`app_dir()`（`app_data_dir(APP_NAME)`）、`show_warning(text)`（`ddcommon` の `show_warning(text, APP_NAME)`）。`window.py`・`single_instance.py`・`__main__.py` がこれを使う。`ddviz.server` が要る値（Cookie の名前、子のモジュール）は `server` の中の使う場所（`app.py`・`broker.py`）に置く。
  - 理由：`window.py`・`single_instance.py`・`__main__.py` の 3 か所が同じ値を使う。`server` は `desktop` を import できない。メッセージボックスのタイトルを渡す 1 引数の `show_warning` を `appdir` に置くので、6 か所の呼び出しとテストの差し替え（1 引数）は今の形のまま。
- RunLog の引数（2026-12-07 決定。Viewer の決めたログの残し方のため。`keep`・`marker` は 2026-12-12 に消した：Issue #649）：
  - `base`：アプリのフォルダ。ログは `base / "logs" / log_name`、目印は `base / "running"`。
  - `keep`：`None` なら古いログを消さない（ddviz）。整数なら、`start` で自分のファイルを開いた後、`base / "logs"` の中の `*.log` を更新日時の新しい順に並べ、先頭から `keep` 件を残して消す。自分のファイルも数に含める。消せないファイル（`OSError`。ほかのプロセスが開いているなど）は飛ばす。
  - `marker`：`True` なら今と同じ（`start` で前回の目印を確かめて置き、`finish` で消す）。`False` なら目印を確かめも置きもせず、`start` は `False` を返し、`finish` は何もしない。
  - 足す時期：Viewer が使うのは 5-2 だったが、Viewer の仕様が 5-1 で足すと決めていたので、この移動で足した。ddviz は `keep=None`・`marker=True` を渡すので振る舞いは変わらない。
  - 消す対象は `logs` の中の `*.log` 全部。理由：Viewer のフォルダには Viewer のログしか無かった。利用者が同じフォルダに置いた `.log` も消えるが、アプリのフォルダなので受け入れる。
- `.github/workflows/exe.yml` の `pull_request.paths`（2026-12-07 決定）：`src/ddcommon/desktop/**` を足し、`src/ddviz/desktop/**` も残す（「リリースの exe」。2026-12-12 に `src/ddcommon/desktop/**` を外した：Issue #649）。理由：起動の処理を変えたときに exe で確かめる、という今の理由が、移した `desktop` のモジュールにもそのまま当てはまる。



名前（2026-12-06 決定。名前は推奨案で決めてよく、PyPI と npm で使われていない名前にするのは 2026-12-06 ユーザー判断）：

- 共有パッケージは `ddcommon`（Viewer のパッケージと exe の名前も同じ日に決めたが、Viewer は 2026-12-12 に消した。Issue #636）。
  - 理由：ddviz の `dd` をそろえ、役割が名前で分かる。
- 調べ方：名前ごとに次の 2 つを取得し、どちらも HTTP 404 なら「使われていない」とする。

```bash
# PyPI
curl -s -o /dev/null -w '%{http_code}' https://pypi.org/pypi/<名前>/json
# npm
curl -s -o /dev/null -w '%{http_code}' https://registry.npmjs.org/<名前>
```

- 結果（2026-12-06。Issue #533 の PR を作る日）：

| 名前 | PyPI の URL | PyPI | npm の URL | npm | 扱い |
| --- | --- | --- | --- | --- | --- |
| `ddcommon` | `https://pypi.org/pypi/ddcommon/json` | 404 | `https://registry.npmjs.org/ddcommon` | 404 | 使う |
| `ddbase` | `https://pypi.org/pypi/ddbase/json` | 404 | `https://registry.npmjs.org/ddbase` | 404 | 予備（共有パッケージ） |
| `ddkit` | `https://pypi.org/pypi/ddkit/json` | 404 | `https://registry.npmjs.org/ddkit` | 200 | 使わない（npm で使われている） |

- 予備の名前（2026-12-06 決定）：PR を作る日に `ddcommon` の URL が 404 でなければ、共有パッケージを `ddbase` に替える決まりだった。その日は 404 だったので、予備は使っていない。

## release.md

### リリースの exe（2026-11-02 決定。Issue #71。計測は「CI での exe のビルド」）

- 起動の処理の一部（同梱 DLL の解除、メッセージボックス、スプラッシュ、ログ、WebView2 の確認）が `ddcommon.desktop` に移ったので、`src/ddcommon/desktop/**` を足し、`src/ddviz/desktop/**` も残した（2026-12-07。Issue #549）。`ddcommon.desktop` を `ddviz.desktop` に戻したので、`src/ddcommon/desktop/**` を外した（2026-12-12。Issue #649）。Viewer の exe の入口（2026-12-07 に足した。Issue #552）は Viewer と一緒に外した（2026-12-12。Issue #636）。

- 2026-12-07 から 12-12 までは、Viewer の exe が隣にあることと、その子がタスクに答えることも確かめていた。

- それまでの案は、初回起動時の同意画面で同意を取ることだった（通知だけでは「同意させる」として弱い）が、同梱をやめたので要らない。

- 2026-12-07 から 12-12 までは Viewer の exe と 2 つで、1 つの `_internal` を共有していた：Issue #552。

## rendering.md

### インタラクションの設計案（未確定）

- それまで（2026-10-29 から）は地が `#f5f5f5`、枠が `#aaa`、格子線は plotly の既定だった。

- 以前は 50 × 44px の隙間を残していた。

- 以前は第 n 軸がある向きだけ 24px（`AXIS_GAP`）に広げていた。隣のパネルの目盛りのラベルが別の列の値になり、6px ではくっついて読めなかったため。以前は各パネルの見出しに「y の列 × x の列」を足していた）。

- その前は系列ごとの空の scatter トレースが plotly の凡例の項目を持ち、opacity を `restyle` していた。さらに前は image トレースの opacity と zorder を変えていて、zorder の変更が図全体を描き直すので遅かった（「ホバーの試作」「画像の層の持ち方の比較」）。

## zoom-pan.md

### ズーム・パン

- データの保存 の「行」の項（2026-12-16 まで。Issue #750 の前）：「箱ひげ図や平滑線だけのパネルでも、点を描いたときと同じ条件で選ぶ。」箱ひげ図か棒グラフを描く図は、行ではなく箱と棒ごとの統計を保存するようにした（zoom-pan.md の「統計の保存」）。

- 2026-10-30 から 2026-11-14 までは全体図のピクセルのビン（`x_column`・`x_lo`・`x_hi`・`count` など）を保存していたが、元の行の値が見られず使い道が無かったので無くした）。それまでは書き出しの間メニューを開いたままにし、失敗の理由をメニューに出していた）。

- 経緯：値を一律 8 バイトと数えた最初の実装は、1 行 2 KiB の文字列の列で 1 区切りが約 19GiB になり、それまでの区切りの 1 行の最大バイト数で次の区切りを決めた 2 つ目の実装は、先頭だけ短い文字列のデータで次の区切りが予算を超え、リストの要素を一律 8 バイトと数えた 3 つ目の実装は `List(String)` の文字列を数えていないとレビューで指摘された（`test_long_texts_make_chunks_of_fewer_rows`、`test_texts_inside_nested_values_count_in_a_chunk`）。

- それまでは画面全体を灰色の覆い `#exporting` で止め、スピナーとバーを出していた。

- それまでは `GET /api/table` を 409 `{"detail": "exporting"}` で断り、画面が書き出しの終わりに読み直していた（2026-11-15。Issue #194）。それまでは、ワーカーが全体図の結果の manifest から spec を読んだので、差し替わった古い結果のディレクトリを読み終えるまで残していた（`Results.hold` と、残した結果のホバー用のファイルの大きさ `Results.held_bytes`。ビンの保存のときのレビューで、読み終える前に消えて 500 になるのを再現していた）。spec をタスクに持たせたので、どちらも消した。

- 2026-12-11 までは範囲選択の表の見出しの保存のボタン（`.table-save`、`openSelectionDataMenu`）が入口だった。

- 2026-10-30 から 2026-12-06 までは、モードバー（高さ 22px、上から 2px）を Facet column や Wrap のラベル（余白の下端に揃う）と重ならないように、図の右上の余白に 24px 足して 54px にしていた。
- 2026-11-01 から 2026-12-06 までは、図の右上に出るモードバーを `sticky.js` がスクロールに合わせて `transform` で動かし、帯より手前（`z-index`）に出していた。

- 2026-12-06 までは、モードバーの同じボタンを `click()` していた（Issue #520 でモードバーを無くした）。

## ui.md

### D&D の画面の配置

- 下限の欄「非 null ≥ n%」は使っていなかったので消した（2026-12-13 ユーザー要望。Issue #676）。

- それまでは置けるだけで、チップは点線で「まだ描かない」と出していた）。

### 画面の言語（2026-12-12 決定。Issue #663）

- 進め方 の #665 の行：
  読む列が無いときの文は Issue の例どおり `Column <column> does not exist (did you mean "<candidate>"?)`（`ddviz.server.transforms`・`plan`）。式のフラグの同じ文（`ddviz.server.flags._missing`）は #664 の `Column <column> not in the data` のまま。2026-12-13 に「列が無いときの文」の `Column not in the data: <column>` にそろえた：Issue #702。

### 最悪のデータでの表示（2026-11-01 決定・実装。Issue #48）

- 水準の上限を超えたときのエラー（`ddviz.compute.aggregate`）を日本語にした：「水準が上限の 100 個を超えるため描けない（lv101 は 101 個）。フィルタで水準を絞るか、別の列を使う」。2026-11-08 からは、列ごとに掛かった上限を出し、フィルタの案内をやめた：「水準が上限を超えるため描けない（lv101 は 101 個で、Color・Symbol・Group・Wrap の上限は 100 個）。水準はフィルタの前の行から数えるため、別の列を使う」（「カテゴリの軸の水準の上限と目盛りの間引き」）。それまでは英語の「too many levels」だった。2026-11-13 からは、フィルタ後の水準で判定するカテゴリの Color の超過に「Color の水準がフィルタの後も上限の 100 個を超えるため描けない（<列名>）。フィルタで水準を絞るか、別の列を使う」を足した（Issue #124。「ローカルフィルタ」の「Color の水準とフィルタ」）。

### フッタのメモリ表示（2026-11-12 実装。Issue #121）

- 2026-12-17 までの指標（Issue #763 で Private WS に替えた）：Windows の今のワーキングセット（`PROCESS_MEMORY_COUNTERS.WorkingSetSize`）を区分ごとに合算する。プロセス間の共有ページは重ねて数えるので概算。理由は「物理メモリに今載っている量」を見るため。表示の説明の 1 文目は `Both are the sum of the working sets (the memory now in physical RAM) of their processes, an estimate that counts pages shared between processes more than once.` だった。

### ページの読み込み（2026-12-15 決定・実装。Issue #737）

- それまではフルの plotly.js（`src/ddviz/static/vendor/plotly-4.1.1.min.js`、4,815,814 バイト。47 種類のトレースを登録する）を、`index.html` の `<head>` の中で `defer` の無い普通の `<script>` で読んでいた。plotly のコンパイルと実行（550〜752ms）が終わるまで HTML の解析が止まり、最初の描画とモジュールの取得が待たされていた。
- そのときの起動の時間（5 回の中央値。FCP 736ms、DOMContentLoaded 868ms、列リストが出るまで 887ms）。条件と 5 回の値は `ui.md` の計測結果「ページの読み込み」の「変更前」。

## ui-state.md

### お気に入り（2026-11-19 決定・実装。Issue #278）

- タブを採らない判断（2026-12-17 まで。Issue #765 の前）：本文の「タブで複数のグラフを開く案は採らない（図・凡例・選択・ホバー・データの保存などがすべてタブごとの状態になり、worker やキャッシュの取り合いも増えるため）。」と、対象外の「タブ」。Issue #765 で、同じデータの中だけ・生きた図は見ているタブの 1 枚だけ・裏のタブは集約しない形でタブを作ると決めた（ユーザー判断。「グラフのタブ」）。
- 2026-12-06 まではブラウザでだけ最下段に、区切り線を挟んで「描画設定を保存…」を出していた（「描画設定のファイル」。Issue #287。Issue #521 でブラウザのプルダウンを無くした）。

### 描画設定のファイル（2026-11-19 決定・実装。Issue #287。結合は 2026-11-21 決定・実装。Issue #345）

- 読み込みの入口（2026-12-17 まで。Issue #759 の前）：「読み込み（起動時の選択の画面と `New` の後の選択の画面だけ。グラフの画面のメニュー、コマンドライン、ブラウザからは読み込まない。ユーザー判断）」。最近開いたものに描画設定のファイルを並べるため、グラフの画面の `File → Open files…`・`Open Recent` からも開けるようにした（ユーザー判断）。
- 保存の入口（2026-12-17 まで。Issue #759 の前）：アプリメニューの `File → Save drawing settings…`（`New` の下）の 1 つだけで、いつも OS の「名前を付けて保存」のダイアログ（既定の名前 `<最初の入力の名前>.ddviz.json`、最初のフォルダは最初の入力のあるフォルダ）を開いていた。
- ブラウザでお気に入りのボタンを出さなくしたため、それまでの入口（お気に入りのプルダウンの最下段の「描画設定を保存…」。`FavoritesMenu` の `saveFile`。`POST /api/draw-file` の応答を Blob の `<a download>` で通常のダウンロードにし、名前は応答の `Content-Disposition` から取っていた）は無くした。
- 今のファイル（2026-12-17 まで。Issue #765 の PR 4 の前）：「今のファイル（`_App._draw_path`）：描画設定のファイルで入力を開いたとき（そのファイル。データが見つからず別のデータを選んで開いたときも、そのファイル）と、保存で書けたとき（書いたファイル）に決まる。」。窓が入力ごとに 1 つ持ち、Save は見ているグラフにかかわらずそのファイルに書いていた。#765 でグラフのタブを足し、今のファイルをタブごとにした。

### グラフのタブ（2026-12-17 ユーザー判断。Issue #765。計測は「グラフのタブの切り替え」）

- タブの列の位置（2026-12-19 まで）：最初のタブはお気に入りのボタンのすぐ右（段の `gap` の 4 CSS px）で、左の欄の幅とは関係が無かった。ユーザー指定で、最初のタブの左端を左の欄の右端に揃え、幅に追従させた。
- タブの見た目（2026-12-19 まで）：タブは段の高さいっぱいの角の四角で、右に段の高さいっぱいの線（`rgb(0 0 0 / 8%)`）を引き、見ているタブは地を白にするだけだった。ユーザーが「タブっぽく見えない」と指摘し、上の角の丸い札にした。
- 漏斗の印（2026-12-19 まで。Issue #796 の前）：「フィルタの条件があるタブは名前の前に漏斗の印（`title` は `Filtered`）。見ているタブは今の条件（`filters`）、裏のタブは確定していない編集か表示している段のフィルタで判断する（`FilterPane.hasCondition`）。」印のために `TabStrip` の `page.filtered`、`app.js` の `tabFiltered`、フィルタ欄の変化の通知での `tabStrip.render()` があった。Issue #796 で、フィルタはフィルタ欄とステータスバーで見ることにしてなくした。
- 開いた直後のタブ（2026-12-19 まで。Issue #796 の前）：「グラフの画面を開いた直後はタブ 1 枚（`Graph 1`）。」Issue #796 で Table タブを足した。
- `Apply filters to all tabs` の有効な条件と対象（2026-12-19 まで。Issue #796 の前）：「タブが 2 枚以上で、変換中の覆いとタブの切り替えの間でないときだけ有効。選ぶと、見ているタブの表示している段のフィルタ（`filters`）で、ほかの全部のタブの表示している段の `filters` を置き換えた設定を、それぞれの undo に 1 段積む」。Issue #796 で Table タブも対象にし、グラフのタブ 1 枚でも有効にした。
- 最後の 1 枚（2026-12-19 まで。Issue #796 の前）：× と `Close` が無いのは「最後の 1 枚」だった。Table タブを足し、グラフのタブの最後の 1 枚にした（Table タブは数えない）。

### 最近開いたもの（2026-12-17 決定・実装。Issue #759）

- グラフの画面から開くときの確認の本文（2026-12-17 まで。Issue #765 の PR 4 の前）：`This discards the current graph settings and filters and opens <名前>.`。#765 で全部のタブを捨てる文にし、同じデータの描画設定のファイルは確認なしで新しいタブで開くようにした。

## selection-and-table.md

### 範囲選択

- お気に入りで全行の表を隠す（2026-12-19 まで。Issue #796 の前）：「お気に入りを呼び出したときは、全行の表がいっぱいの段で出ていれば隠す（`SelectionTable.hide`）。元の高さ・畳んでいれば今のまま。理由：お気に入りはグラフを出すもの（ユーザー判断）。いっぱいの段では図が見えない。」状態の経路の表の行「お気に入りの呼び出し｜いっぱいの段なら隠す（Issue #629）、元の高さ・畳んでいれば今のまま｜今のまま｜何もしない」。お気に入りは窓にだけあり、窓の全行の表は Table タブだけで出す（そこではお気に入りが無効）ので、経路ごとなくした。
- 窓の全行の表（2026-12-19 まで。Issue #796 の前）：窓でもブラウザと同じく、アクティビティバーの表のボタンから見ているグラフのタブの表の欄に全行の表を開き、Load の直後は `startAll` でいっぱいの段に開いていた。全行の表を絞るのは見ているグラフのタブのフィルタだった。Issue #796 で窓では Table タブに移した。

### 表の常駐の子（2026-12-11 決定・実装。Issue #630。計画 #628 の 2。計測は「表の常駐の子の読み出し」）

当時の Viewer（Issue #636 で消した）は同じ作り方（#568）で速くした。

- 2026-12-17 まで（Issue #764 の前）：「子は `--reuse` を付けて起動する」。今はタスクに `"reuse": true` を付けて渡す。

### 表の写し（2026-12-13 にやめた。Issue #669。ユーザー判断）

- 2026-12-11 から 12-13 は作っていた：Issue #631・#646）

- 消したもの：`ddviz.compute.tablecopy`（写しを作るタスクと、読み出しの間に写しを待たせる仕組み）、`ddviz.compute.readmarks`（プロセスをまたぐ読み出しの印）、`ddviz.server.tablecopier`、タスク `TableCopyTask` と `TableCopy`、`LargeTableTask.copy`、`ddviz.compute.tableframe.table_frame` の `copy`、`Source.table_copy`・`Source.clear_table_copy`、`tablecopy` のプールとその待機プロセス（約 50MB）、写しのフォルダ（`ddviz.server.tablecache.copy_dir`）とその消去（Load とサーバーの終了）、設定 `cache.copy_max_gb`（Preferences の項目と配布用の `config/settings.toml` も）、関連するテスト。

- それまでの作り（2026-12-11 から 12-13）：Load したデータ 1 つにつき 1 つ、写しのためのプール `tablecopy` の子が写しを作り（Issue #646 で表の読み出しの常駐の子から移した）、表の読み出しは写しができたら元のファイルの列を写しから読んだ。表の読み出しが走っている間は、ファイルのロックの印で写しの子を待たせた。上限は `cache.copy_max_gb`（既定 30）。詳しくは Issue #631・#646・#647・#648 と、この節の 2026-12-12 の版。

### 範囲選択

- それまでは `#stage` だけを覆い、枠などは見えたままだった。

- 2026-11-19 から 2026-12-11 までは、▲ のすぐ左に保存のボタン（`.table-save`。Issue #328）、その左に `F`（`.table-flag`。Issue #464）と `Ex`（`.table-exclude`。Issue #493）、見出しの右に説明文を置き、見出しは「選んだ行：N 行」だった。保存は選んだ行が 0 行のとき押せず、`title` を`No selected rows`にしていた。

- 2026-12-11 までは、題は条件が無ければ「全行：N 行」、あれば「フィルタ後の行：N 行」（数えるまでは「…」）で、注記は `visibility: hidden` で隠し、保存・`F`・`Ex` を押せなくして `title` を`No selection`にしていた（`[auto]`）。

- 表のキャッシュの `cache_dir` の行（2026-12-18 まで。Issue #782 の前）：「`cache_dir`：その入力の列のキャッシュのフォルダの下の `table`（`ddviz.server.tablecache`）。Load・選択の解除・新しい矩形の選択・全行の表の条件の登録し直し（`POST /api/table/all`。2026-12-07。Issue #545）・アプリの終了のときに中を消す。」新しい矩形では、選択のタスクの前に消していた。

- 全行の表の登録の行（2026-12-18 まで。Issue #782 の前）：「登録すると表のキャッシュ（`table`）の中を消す。」

## filters.md

### ローカルフィルタ（2026-10-29 決定。計測は「ローカルフィルタの集約」）

- 2026-12-12 までは、畳んだ見出しの帯に条件の要約（例「（2）g1: 3/10、x: −2〜5」。`.filter-summary`、茶色 `--filtered`）を出し続けていた。要らない（ユーザー要望）ので、要素・CSS・JS（`FilterPane` の `summaryText`・`updateSummary`・`onSummary`）ごと消した（2026-12-13。Issue #676）。

- それまでは絞る前のまま残していた）。カテゴリ軸の範囲は、2026-11-17 まで絞る前のまま残していた。それまで（2026-10-29〜11-13）は、Color の水準も常に絞る前のまま残していた。

- 以前は変換せずに元のファイルから読んでいた）。

- 以前（2026-10-30〜11-13）は大文字と小文字を区別する literal の 1 つの文字列だった。理由は、区別しないと `to_lowercase` で列の文字列をもう 1 本作ること。

### Color の水準とフィルタ（2026-11-13 決定・実装。Issue #124。計測は「フィルタ後の Color の水準の集約」）

- それまで（2026-12-06〜2026-12-13。Issue #522）は、バッジ（`.activity-badge`。カードの数。条件があるとオレンジ `--filtered`、カードだけなら灰色）と、③ で条件があるときの縦書きの要約（`.activity-summary`。「フィルタ 2：…」。押すと ③ → ②）を出していた。`--filtered` は使う所が無くなったので消した。

- 検索欄の左の列の一覧のアイコン（2026-12-06〜2026-12-13）は要らないので消した（2026-12-13 ユーザー要望。Issue #676）。

## encodings.md

### 数値の列の色と facet（2026-10-29 ユーザー判断。計測は「数値の列の色と facet の集約」）

- 2026-11-17 までは、Facet column・Facet row・Wrap・Symbol は全行の有限な値から全体図の levels の段で 1 回だけ求め、条件を変えても使い回していた）。

### 欠損の水準（2026-11-05 ユーザー判断・実装。Issue #87）

- 2026-11-08 までは symbol を Color に置き、symbol 側の設定を color の役割に移していた）。

## chart-elements.md

### 棒グラフ（2026-12-13 決定・実装。Issue #652。計測は「棒グラフの集約」）

- 描き方 の行：
  点を薄めず、範囲選択の間も棒を薄めない。

- 範囲外とした事項 の行：
  棒だけのパネルの Box Select の選び方（それまでは今の判定のまま）。2026-12-13 に「棒の選択」で足した：Issue #654。

- 誤差棒の「t 分布の分位点」の行（2026-12-13。Issue #657）：
  `barstats.t_quantile(p, df)` が求める：分布関数（正則化不完全ベータ関数を連分数（修正 Lentz 法）で求める）に、正規分布の分位点から始めたニュートン法を、根を挟む区間の二分法で守って当てる。2026-12-14 に `ddviz.compute.tdist` の二分法（平滑線の直線と同じ実装）に置き換えた：Issue #717。

## axes.md

### Y 軸の目盛りに合わせた左余白（2026-11-07 ユーザー判断。2026-11-08 実装。Issue #104）

- 「測り直す時」の文（2026-12-15 まで。Issue #732 の前）：
  余白が変わったら、大きさの変更と同じ経路（`onResize`。300ms 待ってから `/api/view` か `/api/overview`）で集約し直す。
  - 余白だけが変わったときも、窓のリサイズと同じく 300ms 待ち、収まる図を同じ大きさに `Plotly.relayout` で描き直していた。2026-12-15 に、幅・高さが同じで余白だけが変わったときは待たず、同じ大きさの relayout もしないことにした：Issue #732。

### 軸の対数表示（2026-11-05 決定・実装。Issue #90）

- 非正の値の警告 の項（2026-12-15 まで。Issue #735 の前）：「表示範囲の集約でも走査し直すので、フィルタで 0 以下が無くなれば消える。」ズーム・パンと大きさを変えた全体図の集約は、全体図と同じフィルタでも、対数の軸の列ごとの走査を毎回していた。

## flags.md

### フラグ列（2026-11-29 決定・実装。Issue #387。2026-11-30 に日時・Duration・カテゴリの列、範囲、値の文字と列名の指定を足した。Issue #403。2026-12-13 にダイアログの枠を 1 つのモジュールにまとめた。Issue #704。計測は「フラグ列の部品」）

- 2026-12-13 まで（Issue #704 の前）、右クリックのフラグのダイアログは返事を待つ間も Escape と `Cancel` で閉じた：「Escape と `Cancel` は何も作らずに閉じる。」（待つ間の例外なし）。
- `sendFlag` の項（Issue #489 から #704 まで）：「送っている間の欄の有効・無効、Escape・`Cancel`、`answered()` は各ダイアログに残す。」

### 式のフラグ（2026-11-30 決定・実装。Issue #404。2026-12-01 に列名を式と別の欄へ。2026-12-03 に `str.split`・`str.splitn` の要素の取り出しを足した（Issue #444）。2026-12-06 に数値・日時の結果を型のまま持つようにした（Issue #534）。計測は「フラグ列の部品」）

- 評価 の行：
  2026-12-07 から 12-12 まで Viewer の式の列と共有するため `ddcommon` にあった：Issue #558・#649）。2026-11-30 は結果をいつもカテゴリの列にした（ユーザー判断）。

### 範囲選択のフラグ（2026-12-04 決定・実装。Issue #464。計測は下の表）

- 2026-12-04 から 2026-12-11 までは、図の右クリックのメニュー（`plotmenu.js`）の `Copy graph image` の後の区切り線と `Create flag from selection…`、範囲選択の表の見出しの `.table-flag`（文字 `F`、`aria-label` と `title` は `選んだ行からフラグ列を作る`）の 2 つだった。

## join.md

### 横の結合（2026-11-20 決定・実装。Issue #343。計測は「横の結合」）

- 同じ名前の列の既定と選択肢（2026-11-22。Issue #378） の行：
  #358・#359 では、中身を比べる時間と「指定しないときは今と同じ結果にする」ことを理由に `[auto]` で `"rename"` を既定にしていたが、ユーザーに確かめていなかった（Issue #378 で直した）。

- 結合の後 の項（2026-12-15 まで。Issue #730 の前）：「ページは列のスキーマを持たない（…）ので、読み直すのは列リストだけ。」出ている表は作り直さず、結合した列は表を開き直すまで表に出なかった。

- Issue #344 では、確認と確定の 2 段にするとやめたときに作った対応表が無駄になるとして、`Join` の 1 段にし、結合できた行の割合は結合した後のトーストで知らせていた。

- 変換中の覆い の項（2026-12-16 まで。Issue #751 の前）：「文は `Comparing columns with the same name (<done + 1> / <total>): <column>`」。列の変換の文も `Converting columns on first use (<done + 1> / <total>): <column>` の 1 行で、小窓の幅が列名の長さで変わった（`ui.md` の「変換中の覆いの小窓」）。
