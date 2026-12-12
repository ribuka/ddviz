# コードの置き場所・テスト・文書
パッケージの構成と import の境界、テスト・E2E・CI の決まり、README と文書の書き方をまとめる。

#### パッケージ構成（2026-10-30 決定。2026-12-07 に 3 つのパッケージに分けた：Issue #549。2026-12-12 に `ddviz` の 1 つに戻した：Issue #649）

コードは `src/ddviz` の 1 つのパッケージに置く（2026-12-12 ユーザー判断。Issue #649。それまでの `ddcommon` との 2 つのパッケージの形と、まとめ直した理由は「共有部分のパッケージ」）。パッケージの下は、どのプロセスで動くかでサブパッケージに分け、使うものだけを作る。パッケージの直下は `__init__.py` と `__main__.py` だけ。

| サブパッケージ | 中身 | 動くプロセス | import してよいサブパッケージ（自分のほかに） |
| --- | --- | --- | --- |
| `desktop` | 窓（pywebview）、アプリの名前と置き場所（`appdir`）、同時利用の制限、タイトルバー（`titlebar`。OS のボタンと上端の帯の色は `CaptionColors`）、データの保存の受け渡し、窓を開く前のメッセージボックス（`messages`）、スプラッシュ（`splash`）、同梱 DLL の解除（`dll_access`）、異常終了のログ（`runlog`）、UI のサーバーのソケット（`ports`）、WebView2 の確認と操作（`webview2_access`・`webview2`）、JS API の呼び出しが答えを渡し終えてからの処理（`jsapi`。Issue #589・#609）、窓が外へ通信しないこと（`offline`。2026-11-22。Issue #377。「窓」） | UI | なし |
| `server` | HTTP の API、グラフの要求（`Encoding`、`plan`）、図、ホバー、列の検索、設定、トークンの認証（`auth`） | UI | `shared`、`workers` |
| `workers` | 重い処理のマシン全体の枠（`slots`）、フッタのメモリ表示（`workingset`）と子の入口（`worker`。`--reuse` で続けてタスクを受ける）、子の起動・タスクの受け渡し・kill・使い回し（`runner`、`jobs`）、物理メモリの総量と空き（`system_memory`） | UI と子 | なし（`ddviz.workers.worker` だけ、子が起動した後に `ddviz.compute` を import する） |
| `shared` | 両方のプロセスが使う取り決め：`ScatterSpec`、manifest、配置（`layout`）、集約のキー、系列の色、symbol の形（`shapes`）、列のキャッシュのファイル、フラグ列の名前と値（`flags`）、カテゴリの帯の半幅（`scatter.BAND`。UI のプロセスの図と子の計算が同じ値を使う）、範囲の余白の割合（`axisscale.RANGE_PADDING`）、入力の Parquet ファイルの列挙と名付け（`inputs`）、自然順のキー（`natural`）、式のフラグとフィルタの許可リスト（`flagexpr`。UI のプロセスは polars を使わずに式を検査する）とその表・説明・使えないもの（`flagallowed`。Issue #414）、足す列の空いている名前と結合で足す列の名前（`names`。Issue #559・#560） | UI と子 | なし |
| `compute` | polars を使う計算：タスク、集約、区間、行の条件、画像化、集計、変換、式の検査を通った木から polars の式を作り結果の型を決める（`polarsexpr`）、日時の型の種類（`temporal` の `temporal_kind`）、キーの結合の分け方と重複（`joinkeys`） | 子だけ | `shared` |

- 理由：「UI のプロセスは polars を import しない」（「プロセス構成」）という一番大事な境界を、ファイルの置き場所で見えるようにする。境界と import の向きは `tests/test_layers.py` で確かめる（UI 側の全モジュールと `ddviz.__main__` を新しいインタプリタで import して polars が読まれないこと、各モジュールが上の表のサブパッケージの向きにしか import しないこと）。
- サブパッケージの `__init__.py` は docstring だけにし、名前を再エクスポートしない。`compute` で再エクスポートすると、`ddviz.compute` を読むだけで polars が入るため。
- テストの置き場所（2026-12-07 決定。Issue #549。2026-12-12 に `tests/ddcommon/` をなくした：Issue #649）：テストは `tests/` の下にサブパッケージと同じ名前のディレクトリ（`tests/server/` など）を作って置く。`tests/` には `tests/js/` を除いて `__init__.py` を置かず、`tests/js/` の外のテストのファイル名は重ねない（pytest の既定の import の方式で動かすため）。
  - 理由：テストを `tests/ddviz/` に移すと、E2E の振り分けや文書の参照まで変わり、移動の PR が大きくなる。`tests/ddcommon/<サブパッケージ>/` のテストは、#649 で `tests/<サブパッケージ>/` に移した（ファイル名は重ならなかった）。
- JS が写す定数は `tests/js/test_mirrored_constants.py` で Python の値と突き合わせる。写しを足したらこの一覧にも足す（2026-11-19 決定。Issue #307）。理由：片方だけを変えると、色のパネルの 1 行目が古いまま、点の大きさの選択肢がメニューに出ない、サーバーが断る値をメニューが送る、といった食い違いに気付けないため。写しをなくしてサーバーから配る方式は、JS モジュールの読み込みの順序が変わるのでとらない。

- `src/ddviz/static/common/`（Python のパッケージではない。2026-12-10。Issue #577。2026-12-12 に `src/ddcommon/static/` から移した：Issue #649）：タイトルバーの段の高さとボタンの幅を受け取る `caption.js` と、段とメニューの `titlebar.css`（色は `--titlebar-*` の変数。決めなければ ddviz の明るい色）。ddviz だけの部品の `static/titlebar.css` とは別のファイルのまま。UI のサーバーが `/common/` で配り（`ddviz.server.app` の `_mount_static`。URL とページが読む順は移す前のまま）、窓の外で読み込むページ（起動中・選択の画面）は `ddviz.desktop.titlebar` が中身を埋める。exe には `ddviz/static` と一緒に入る（「リリースの exe」）。JS の単体テストは `/common/` も配り（`tests/js/conftest.py`）、JS の複雑さの検査（`tests/test_js_complexity.py`）も対象にする。

`server` の中の分け方（2026-10-30 決定）：

| モジュール | 中身 |
| --- | --- |
| `app.py` | `create_app`：下の部品を作って router をつなぎ、起動と終了（lifespan）を受け持つだけ |
| `admission.py` | 重い処理（`plot`・`table`・`tableread`・`tablestats` のプール）を、マシン全体の枠を取り、空きメモリを確かめてから通す（`Admission`。2026-12-01。Issue #409） |
| `broker.py` | 7 つの worker のプール（`plot`、`table`（表が読む列の変換、データの保存）、`tableread`（表の列と読み出し。答えた子を使い回す。2026-12-11。Issue #630）、`tablestats`（表の列の集計。2026-12-07。Issue #544）、`summary`、`levels`（フィルタの候補の索引と検索）、`check`（式のフラグの型の検査。2026-11-30。Issue #404））にタスクを渡し、終わりを待つ（`TaskBroker`、`TaskEnd`）。plot のプールの進捗と、データの保存の進捗（`export` を持つメッセージ）を `/api/events` に流す |
| `source.py` | 入力（Parquet ファイルかフォルダ）：スキーマ、列のキャッシュと変換、非 null の割合、フィルタ欄の集計（`Source`） |
| `results.py` | いま描いている結果：全体図、ズームした表示、範囲選択の層（`Results`、`Layer`） |
| `derive.py` | 描いた結果の manifest から次のタスクの spec を作る純粋な関数（表示範囲・大きさ・フィルタを変えた spec、範囲選択） |
| `plotoptions.py` | `POST /api/plot` の描画の設定の検査と、検査済みの設定を 1 つの値で持つ `PlotOptions`（`parse_plot_options` が要求から作り、`plan.scatter_spec` が引数 `options` で受け取る。2026-11-25。Issue #385）と、選べる値の一覧（`SMOOTH_METHODS`・`SHAPE_SIZES`・`LINE_WIDTHS`）と、Color の区間数の下限 `COLOR_BINS_MIN`（2）。グラフの判定と spec の組み立ての `plan.py` から分けた。整数の設定（`shape_size`・`shape_sizes` の値・`line_width`・`wrap_cols`・`color_bins` の `n`）は JSON の整数（bool を除く `int`）だけを受け付け、`7.0`・`"7"`・`true` は 400 で断る。そのため `PlotRequest` の `shape_size`・`wrap_cols` は `object` にして pydantic に変えさせない。ページは整数しか送らず、`StrictBool` の欄と厳しさをそろえるため（2026-11-15。Issue #205） |
| `api_source.py`、`api_plot.py`、`api_selection.py`、`api_table.py` | エンドポイント（列、描画とホバー、範囲選択、範囲選択の表と全行の表（2026-12-07。Issue #544・#545。全行の表の登録 `POST /api/table/all` と、表を隠したことの知らせ `POST /api/table/hide`（2026-12-11。Issue #630）もここ））。部品を引数に取って `APIRouter` を返す |
| `tablerequests.py` | 範囲選択の表の要求のうち、進んでいるものの取り消しの印と、プールごとにそのタスクを走らせている要求（表の id と `seq` の組。`TableRequests`。`POST /api/table/cancel`。2026-12-07。Issue #544） |
| `tableidle.py` | 表の常駐の子（`tableread` のプール）を止める時期：表を隠したとき、表の要求が `table.idle_minutes` 分来ないとき（`TableIdle`。2026-12-11。Issue #630。「表の常駐の子」） |
| `tablecache.py` | 範囲選択の表と全行の表の並べ替え・フィルタのキャッシュの置き場所（列のキャッシュの入力のフォルダの下の `table`）と、その中を消す処理（2026-12-07。Issue #544・#545）。表の写しの置き場所（`tablecopy`）は 2026-12-13 に消した（Issue #669。「表の写し」） |
| `api_export.py` | データの保存の書き出しとファイルの受け渡し（`/api/plot-data/*`）。`api_plot.py` から分けた（2026-11-15。Issue #203） |
| `api_events.py` | タスクの進捗の SSE（`/api/events`）。描画と保存の両方の進捗を流すので、保存とは別のモジュールにした（2026-11-15。Issue #203） |
| `exporting.py` | 走っているデータの保存の書き出し（`Exporting`）：範囲選択の表の要求が待つ終わり（`Exporting.ended`）と、書き出しが待つ表の要求の変換とタスク（`Exporting.table_work`。どちらも 2026-12-07。Issue #544。表のタスクが `tableread` のプールに移った後も待つ：Issue #630）と、中止をプールの kill にするか。書き出しのタスクは `Exporting.run` を通る（2026-11-15。Issue #194。`Exporting.run` は 2026-12-02。Issue #436） |
| `flags.py`、`api_flags.py` | フラグ列の定義（`Flag`、式のフラグの `ExpressionFlag`、範囲選択のフラグの `SelectionFlag` と手順の `SelectionStep`、重複のフラグの `DuplicateFlag`、フィルタのカードのフラグの `FilterFlag`。どれかを表す型 `AnyFlag`）、作るときの検査と名前（`check_condition`、`check_labels`、`new_flag`。Issue #403。`read_expression_flag`。Issue #404。`check_label`、`selection_flag_name`、`step_spec`、`read_step_spec`。Issue #464。`check_duplicate_columns`、`new_duplicate_flag`、`check_duplicate_rows`。Issue #538。`read_filter`、`new_filter_flag`。Issue #680）と、そのエンドポイント（`POST /api/flags`、`POST /api/flags/delete`、`POST /api/flags/check`、`POST /api/flags/expression`、`GET /api/flags/allowed`（Issue #414）、`POST /api/flags/selection`、`POST /api/flags/selection/restore`（Issue #464）、`POST /api/flags/duplicate`、`POST /api/flags/duplicate/cancel`（Issue #538）、`POST /api/flags/filter`（Issue #680））。列を持つのは `Source`（2026-11-29。Issue #387。「フラグ列」） |
| `transforms.py`、`api_transforms.py` | 列の置き換えの定義（`Transform`）、置き換え・戻すときの検査（`read_transform`、`check_restore`、列を読むものの断り `readers_refusal`）と、そのエンドポイント（`POST /api/transforms/check`、`POST /api/transforms`、`POST /api/transforms/restore`）。置き換えを持つのは `Source`（2026-12-11。Issue #632。「列の置き換え」） |
| `cancelling.py` | 走っている長い処理（結合のドライラン、結合、重複のフラグの作成）の中止の状態（`Cancelling`）：中止の印と、そのタスクをプールに渡しているか。各段のタスクは `Cancelling.run` を通る（2026-11-22。Issue #379 の `joining.py`（`Joining`）。2026-12-07。Issue #538 で重複のフラグの作成と共有するため一般の名前に改めた。`exporting.py` と同じ形だが、印を見る場所と止め方が違うので別にした） |
| `api_saves.py` | 窓が保存したファイルの操作（開く、フォルダーに表示、転送の中止）のエンドポイントと、窓が渡す `SaveActions` の型。窓のサーバーだけ（2026-11-15。Issue #194） |
| `models.py`、`errors.py` | リクエストの型、終わらなかったタスクの HTTP エラー（取り消しは 409、失敗は 500） |
| `auth.py` | localhost のトークンと Cookie での認証（`TokenAuth`。2026-12-07 から 12-12 まで `ddcommon.server` にあった：Issue #549・#649） |

- 理由：以前は `create_app` の 1 つの関数（約 600 行）の中に、状態・エンドポイント・内部の処理が閉じ込められていて、単体でテストできなかった。
- HTTP の API は `tests/server/test_app.py` で実際の worker を使って通しで確かめる。TestClient のために、開発用の依存に `httpx2` を足した（Starlette の TestClient は `httpx` を非推奨にし、`httpx2` を求める）。
- サーバーの終了時に kill された worker の読み取りスレッドが、閉じたイベントループに終わりを送って例外になっていた。`TaskBroker` で、閉じたループへの送信は捨てる（2026-10-30 確認）。
- サーバーの終了（`create_app` の lifespan）は、`Source` が裏で走らせるタスク（非 null の数。入力と、読んだすべての結合する表のもの）を取り消して終わりを待ってから（`Source.close`）、プールを閉じる（`TaskBroker.close`）（2026-12-10。Issue #593）。
  - 理由（原因）：以前は裏のタスクを止めず、`broker.close()` の後の `await` の隙間で、そのタスクが閉じたプールに `submit` することがあった。kill 済みの待機プロセスの stdin への書き込みが Linux で `BrokenPipeError` になり、書けなかった JSON がバッファに残った。`TaskBroker` と `WorkerPool` は `_on_event` のクロージャで循環参照するので、後の循環 GC が stdin を回収するときに同じ書き込みがまた失敗し、CI（`pytest -n 4`）で別のテストに `PytestUnraisableExceptionWarning`（`Exception ignored in: <_io.BufferedWriter ...>`、`BrokenPipeError`）が付いた。閉じたプールの `submit` は新しい待機プロセスも起動して残していた。
  - 確かめたこと（2026-12-10、手元の Windows 11）：`WorkerPool.submit` を包む一時のプラグインで全件を `-n 4` で流すと、`tests/server/test_drawfile_routes.py::test_the_draw_file_holds_the_join_given[rows]` で `nonnull` のタスクが同じテストの `close` の後に `submit` されていた（Windows ではそのとき `workers.log` が閉じていて、起動の `ValueError` で書き込みまで進まなかった）。`tests/server/test_app.py::test_the_server_stops_the_non_null_counts_before_its_workers` が、2 つの裏のタスクが `TaskBroker.close` より前に取り消され、その後にどのプールにもタスクが渡らないことを確かめる。閉じたプールの側の扱いは「UI のサーバーと使い捨てプロセスの通信」の「閉じたプールと死んだ待機プロセス」。
- サーバーのテストで `/api/columns` の非 null の数・割合・行数を確かめるとき、または 2 回の答えを丸ごと比べるときは、先に `wait_shares`（`tests/server/test_source_columns.py`。`shares` が `done` になるまで 0.1 秒ごとに読み直し、上限 30 秒）で Load の後の数え終わりを待つ（2026-12-11。Issue #610）。
  - 理由（原因）：数えるのは Load の後の裏のタスク（`Source._measure_shares`）で、終わるまで `shares` は `pending`、元データの列も、その数を見込みに使うフラグの列も数が `None` になる。待たずに読んだ 2 つのテストが CI でまれに落ちた（`test_duplicate_flags.py::test_a_flag_that_cannot_be_made_is_refused[labels-text]` は 2 回の読み取りの間で数え終わって答えが変わり、`test_flags.py::test_a_flag_by_expression_is_made_used_saved_and_removed` は `None == 7`）。同じ形の 3 か所（`test_duplicate_flags.py` の数を確かめる 2 つのテストと、`test_flags.py::test_a_flag_is_used_as_any_column`。最後のものは、数え終わる前は見込みの比べが `None == None` で通っていた）も直した。
  - 確かめたこと（2026-12-11、手元の Windows 11）：`/api/columns` を N 回読み終えるまで数え始めず、次の読み取りは数え終わりを待つ一時の仕掛け（コミットしない）で、直す前は N=1 で 18 件（`test_a_flag_that_cannot_be_made_is_refused` の全 14 件を含む）、N=2 で 5 件が落ち、直した後は 5 つのテスト（19 件）が N=0・1・2 で通った。`tests/server` の全件を N=1・2 で流して、ほかに落ちたのは仕掛けの側の都合のもの（結合する表と、数えるタスクの開始を待つテストは、その N 回の読み取りが来ないので数え始めない）だけだった。

`compute` の中の分け方（2026-10-30 決定）：

- `tasks/` に、worker が実行するタスクを種類ごとに置く。`run.py` はタスクの型で関数を選ぶ `run_task`（型ごとの関数の表 `RUNNERS`。2026-11-21。Issue #359 で `match` の分岐から替え、種類を足しても `run_task` の複雑さが増えないようにした）、`columns.py` は schema・nonnull・summary、`plot.py` は plot と selection、`images.py` は系列の画像の書き出し、`largetable.py` は範囲選択の表と全行の表の要求（2026-12-07。Issue #544・#545。それまでは `table.py` の表のページ）、`plotdata.py` は保存する図のデータ（plot_data）。
- `tableframe.py` に、範囲選択の表と全行の表の入力（`awesome_datatable_large` の reader に渡す `LazyFrame`）を組む部品を置く（2026-12-07。Issue #544・#545）：表の行の条件（`row_condition`。選んだ行か、ローカルフィルタを満たす行）、表の行の隠した列、読まない隠した列の代わり（`stand_in`）、要る列だけの入力（`table_frame`）、キャッシュの鍵（`cache_key`）、スキーマの型の文字から polars の型を作る `parse_dtype`。
- `selection.py` に、範囲選択の条件（`selection_filter`、`selection_columns`）を置く。集約（`aggregate.py`）と表のタスクの両方が使うため、集約から切り出した。描く行の条件（`drawn_conditions`）は `missing.py` にある。
- 2 か所以上で使う小さな部品は、意味の近いモジュールに 1 つだけ置く（2026-11-15 決定。Issue #199）：行の中心（`bands.band_center`）、「位置が有限で範囲の中」の条件（`axisposition.within`）、非数値の列の番号とラベル（`codes.text_codes`。`tasks/plot.py` の `_column_array` が使う。2026-12-01 に件数付きのマーカーのファイルの `_array` がなくなり（Issue #426）、使うのは 1 か所）、facet の水準からのパネルの配置（`ScatterSpec.facet_layout`。`facet_grid` と `grid_layout` を `WRAP_GAP if wrap else GAP` で呼ぶ。集約の `_drawn`、範囲選択の `_panel_bins`、結果を使い回せるかの判定 `derive.py` が使う。2026-11-19 決定。Issue #305）、組の x・y の `Axis`（`stacks.pair_axes`。集約と範囲選択の `_stacked` が使う。Issue #305）。理由：片方だけ直すと、集約と範囲選択、ホバーと積み重ね、描く図と結果の使い回しの判定で食い違うため。配置を `shared/layout.py` ではなく `ScatterSpec` のメソッドに置くのは、`layout` が `scatter` を import すると `scatter → layout` の向きと循環するため。`pair_axes` を `compute/stacks.py` に置くのは、`Axis` が compute 側の型で `shared` から import できないため。
- 全体図が求めるものは、`aggregate.py` から責務ごとのモジュールに分けて置く（2026-11-19 決定。Issue #309）：`plotscan.py` は図の列を読む scan（`plot_scan`）と数値の列の有限な最小・最大（`range_query`・`found_ranges`）、`foundranges.py` は軸の範囲（対数の軸の正の値 `log_axes`、自動範囲 `auto_ranges`、表示範囲 `view_ranges`）、`foundlevels.py` は列と役割の水準（全体図の走査 `overview`、ローカルフィルタの中の水準 `found_levels`、facet の水準 `facet_levels`）、`foundcolor.py` は色のスケール（`color_scale`）と数値の役割の区切り（`role_cuts`）、`found.py` はそれらをまとめて全体図が求め表示が持ち回るもの（`Found`）を返す `find`。`aggregate.py` には組ごとの集約（`_pair`・`_stacked`・`_lines` など）と全体の流れ（`aggregate`）だけを残す。依存の向きは `plotscan ← foundranges / foundlevels / foundcolor ← found ← aggregate` で循環しない。`found.py` は 3 つの段をモジュールごと import して `foundlevels.overview(...)` の形で呼ぶ（`find` の中に `found_levels`・`overview` という名前のローカル変数があり、関数を名前で import するとぶつかるため）。テストで段の関数を差し替えるときは、呼ぶ側のモジュールの名前を差し替える（`foundranges.found_ranges` など。関数を名前で import したモジュールは、自分の名前を引き当てて呼ぶため）。理由：1 つのファイル（約 1800 行）に範囲・水準・色の区分・組ごとの集約が同居していて、範囲・水準・色の区分を直すたびに全体を読むことになったため。責務ごとに読めるようにする。
- `regress.py` に、平滑線の直線の方式（最小二乗・切片を固定した最小二乗・直交回帰）の当てはめを置く：線ごとの中心化した和の問い合わせ（`line_sums`）、3 方式の線と係数・R²・p 値（`fit_values`、`fit_lines`、`p_value`）、t 分布の分布関数と分位点（`t_cdf`、`t_quantile`）（2026-12-04。Issue #462。「平滑線の直線」）。ビンの平均に曲線を当てはめる `smooth.py` とは、行の集め方（ビンにしない全行の和）と結果（線に加えて係数）が違うので分けた。集約（`aggregate._straight_lines`）は `_smooths` と同じ行（`_smooth_rows`）を渡す。
- `hist.py` に、点の後ろのヒストグラムのビンの式・境界・数える問い合わせ・結果の並べ替え（`bin_index`、`edges`、`count_query`、`histograms`）を置く（2026-12-04。Issue #459。「点の後ろのヒストグラム」）。集約（`aggregate._all_hists`）が組ごとに使い、後続の X だけの分布図（Issue #460）も使う。平滑線の `smooth.py` と同じく、`aggregate.py` には描く行の条件と組ごとの流れだけを残す。
- 進捗のメッセージの型 `Emit` は `progress.py` の 1 か所に置く（以前は `task.py` と `convert.py` の 2 か所にあった）。データの保存の書き出しが今の段（`step`）を送る `ExportProgress` も同じモジュールに置く（2026-12-04。Issue #479。データの保存と結合の行の一覧の保存、行番号の順・X の順・列の束の書き方のどれもが使うため）。
- `sourceread.py` に、変換していない列の元ファイルの 1 つの値の式（`file_values`。追加の列はそのファイルの値、無い列は入力の型の null、型の違う列は入力の型への cast）を置く（2026-11-21 決定。Issue #357）。範囲選択の表（`rowscan.scan_source` を通して `tableframe.table_frame`。2026-12-07 までは `tasks/table.py` の `_source_rows`）とデータの保存（`rowsread.py` の `_source`）の両方が使うため。`convert.py` に置かないのは、その責務が列キャッシュへの変換で、変換せずに読む処理を足すと責務が 2 つになるため。
- `savefile.py` に、保存するファイルの書き出し（区切りの切り方、CSV と Parquet の書き方。`write_rows`）を、`rowsread.py` に、列を行番号で区切りごとに読む処理（列キャッシュの部品、元のファイル、変換していない結合した列。`ColumnReader`）を置く（2026-11-22 決定。Issue #379）。データの保存（`tasks/plotdata.py`）と、結合の行の一覧の保存（`joinrows.py`）の両方が使うため、`tasks/plotdata.py` から切り出した。
- `keyorder.py` に、データの保存の行を X の順に書く処理（`write_in_key_order`）を、`rowscan.py` に、列キャッシュに無い列を元のファイルから全行 1 つのレイジーフレームで読む処理（`scan_source`）と、別の列を続けて読む呼び出し元のために元のファイルのスキーマと scan を持つ `SourceScans`（2026-12-13。Issue #670。表の常駐の子が使う）を置く（2026-12-02。Issue #437）。`rowsread.py` は行番号で区切りごとに読み、`rowscan.py` は全行を読んで値で絞る呼び出し元のために読むので分けた。
- `batchwrite.py` に、データの保存を列の束ごとに書く処理（使う条件 `batch_plan`、X の順の行番号 `key_order`、束の読み書きと一時ファイルの空きの確かめ、区切りの書き出し `write_in_batches`）を置く（2026-12-04。Issue #477。「列の束の書き出し」）。区切りごとに全列を読む `keyorder.py`（X の順）・`tasks/plotdata.py`（行番号の順）とは読み方が違い、両方の順で使うので分けた。条件の列とキーを読む部分は `keyorder.py` の `scan_conditions`・`order_key` を、区切りの切り方と書き方は `savefile.py` の `cut_rows`・`write_cut_tables` を使う。
- `flags.py` に、フラグ列の部品を、切る列の部品から書くタスク（`run_flag`。`FlagTask`）を置く（2026-11-29。Issue #387。2026-11-30 に範囲・日時・カテゴリの条件を足した。Issue #403。「フラグ列」）。
- `selectionflags.py` に、範囲選択のフラグの部品を、各手順の選択の層の spec で選んだ行から書くタスク（`run_selection_flag`。`SelectionFlagTask`）を置く（2026-12-04。Issue #464。「範囲選択のフラグ」）。
- `duplicateflags.py` に、重複のフラグの部品を、選んだ列の部品から `polars_helpers.flag_duplicates_on_disk` で書くタスク（`run_duplicate_flag`。`DuplicateFlagTask`）を置く（2026-12-07。Issue #538。「重複のフラグ」。行をまたいで全ファイルを比べるので、ファイルごとに書く `flags.py`・`flagexpr.py` と分けた）。
- `filterflags.py` に、フィルタのカードのフラグの部品を、カードの条件が読む列の部品から `rowfilter.filter_conditions` の結果で書くタスク（`run_filter_flag`。`FilterFlagTask`）を置く（2026-12-13。Issue #680。「フィルタのカードのフラグ」。条件が複数の列や式を読むので、1 列を切る `flags.py` と分けた）。
- `flagexpr.py` に、式のフラグの型の検査（`run_flag_check`。`FlagCheckTask`）、部品の書き出し（`run_flag_expression`。`FlagExpressionTask`）を置く（2026-11-30。Issue #404。「式のフラグ」）。
- `polarsexpr.py` に、検査を通った式の木から polars の式を作る処理（`flag_expression`。検査済みの `ast` を辿って組む）、結果の型（`kept_type`）、NaN を null にして型を付けた値（`typed`）、列の置き換えの値（`values`。NaN も型もそのまま。Issue #632）、polars の文の最初の段落（`first_paragraph`）を置く（2026-12-07 から `ddcommon.compute.flagexpr`。2026-12-12 に今の名前で ddviz に戻した：Issue #649）。
  - `flagexpr.py` にまとめない理由（2026-12-12 ユーザー判断。Issue #649）：式のフラグ（`flagexpr.py`）のほかに、行のフィルタ（`rowfilter.py`。Issue #633）と列の置き換えも使う。`flagexpr.py` はフラグと列の置き換えのタスクなので、まとめると 1 つのモジュールが 2 つの役割を持つ。
- `temporal.py` に、日時の型の種類（`temporal_kind`）と、日時の列を数値で読む処理（`listed_type`・`as_number`・`with_numbers`）を置く。`temporal_kind` は 2026-12-07 から `ddcommon.compute.temporal` にあり、2026-12-12 にここに戻した（Issue #649。どちらも日時の型を扱うモジュールで役割が同じ）。
- `joinkeys.py` に、キーの結合の分ける数（`bucket_count`。`ONE_BUCKET_ROWS`・`BUCKETS`）、キーのハッシュでディスクに分ける処理（`hash_pieces`）、結合する表のキーの重複を数える処理（`duplicate_keys`）、キーと重ならない列の名前（`free_column`）を置く（2026-12-07 に `compute/join.py` から `ddcommon.compute` に移した：Issue #560。2026-12-12 に ddviz に戻した：Issue #649）。
- `joinsummary.py` に、結合のドライランの要約（両方の表の結合できる行数と、合わなかったキーの組の上位。`run_join_summary`、`unmatched_keys`）を、`joinrows.py` に、ドライランの対応表から両方の表の全行を全外部結合の形で書く処理（`run_join_rows`、列と名前の `join_rows_columns`）を置く（2026-11-22 決定。Issue #379）。対応表と `_joined` を書く `join.py` とは別のタスクで、`join.py` には両方が使う部品（結合する表の行ごとの一致の印 `write_matched`）を置く。キーのハッシュでディスクに分ける `hash_pieces` は、Viewer の join も使っていたので `joinkeys.py` に移した（2026-12-07。Issue #560）。
- `parts.py` に、列のキャッシュのパーツを一時名（`ddviz.shared.cache.PARTIAL`）で書いて `os.replace` で完成名にする処理（LazyFrame を書く `sink_part`、DataFrame を書く `write_part`。親ディレクトリも作る）を置く（2026-12-02 決定。Issue #432）。`convert.py`・`flags.py`・`flagexpr.py`・`join.py` が使う。`join.py` の `_write`・`_sink` から切り出し、他の 3 モジュールで同じ 4 行をインラインで書いていたのを置き換えた。`join.py` が渡す `engine="streaming"` は `sink_part` の引数で保つ（既定は polars と同じ `"auto"`）。`convert.py` に置かないのは、その責務が列キャッシュへの変換で、フラグと結合が `convert` を import すると責務がずれるため。`shared/cache.py` に置かないのは、UI のプロセスが polars を import しないため。理由：書き出し方（一時名、ディレクトリの作り方、書いてから rename する順）を 6 か所で揃えて直す必要があり、1 か所でも外れると後片付けと「完成品だけを読む」約束が崩れるため。

タスクと manifest の型（2026-10-30 決定）：

- タスクは種類ごとの dataclass にする（`shared/tasks.py` の `SchemaTask`、`PlotTask` など）。UI のサーバーはこの型で `TaskBroker.run` に渡し、worker には `task_to_dict` の JSON（`"kind"` 付き）で届く。worker は `task_from_dict` で戻し、型で関数を選ぶ（`compute/tasks/run.py`）。
- UI のサーバーが自分で読む manifest だけ型にする：plot（`PlotManifest`。spec、`BinGrid`、`GridLayout`、`AxisGrid`、ホバーの列 `HoverColumn` などを型で持つ）と selection（`SelectionManifest`）。`write` と `read` で JSON にする。読み手は `figure.py`、`derive.py`、`hover.py` と API。
- schema、nonnull、summary、table の manifest は dict のまま。UI のサーバーはほとんど中身を見ずに画面へ渡すため、型にしても得るものが少ない。
- 理由：以前は manifest もタスクも文字列のキーで読み書きしていて（plot の manifest だけで約 36 か所）、キーの書き間違いが実行するまで分からなかった。
- 画面に渡す図の meta は、`ddviz.server.figure.FigureMeta`（`TypedDict`）に、キーと型と意味を書く（2026-11-15 決定。Issue #237）。dict のまま JSON にする。`api_plot.py` が足すキー（`task`・`filters`・`hover` と時間の値など）は入れず、`api_plot.py` の `figure` の docstring に書く。理由：キーの意味が `build_figure` の docstring と dict の中のコメントに散り、型も無かった。dict のままなら `JSONResponse` の作り方と値を変えずに済む。
- 画面との文字列の取り決めは、テストで照らし合わせる（2026-11-15 決定。Issue #237）。meta のキーは `FigureMeta` と一致すること（`tests/server/test_figure.py`）、`static/js/*.js` が `meta.key` と ``meta[`${…}_key`]`` の形で読むキーが実際の `/api/plot` の応答の meta にあること（`tests/server/test_app.py`。別の名前の変数から読む所は集めない）、計算側が送る進捗の段の名前が `app.js` の `STAGES` のキーか、テストの `NOT_IN_STAGES`（理由つき）にあること（`tests/compute/test_progress_stages.py`）。理由：画面が読むキーを消したり、段を足して `STAGES` に足し忘れたりしても、エラーにならず（段は`Working…`が出るだけ）テストでも分からなかった。
- 型にする前と後で、画面が受け取る JSON（描画、ズーム、大きさの変更、範囲選択、表、ホバー。カテゴリの色・第 2 の Y・グラデーション・数値の facet・ローカルフィルタの 4 通り）が、時間の値を除いてバイト単位で同じことを確かめた（2026-10-30）。

関数の複雑さの上限（2026-11-20 決定）：

- ruff の C901（循環的複雑度 10）、PLR0912（分岐 12）、PLR0915（文 50）を有効にする（`pyproject.toml`）。値は ruff の既定。
- 引数の数（PLR0913、既定 5）と return の数（PLR0911、既定 6）は有効にしない。引数 5 はやりすぎ（ユーザーも同意）で、描画の関数（`ctx, full, meta, colors, alpha, order` など）が自然に超え、違反 40 か所の多くが 6〜7 個だった。上限に合わせて引数を場当たりの dict にまとめると、かえって読みにくくなる。return の数は負債との結びつきが薄い（違反 3 か所）。
- 有効にした時点の違反（src 17 か所、tests 27 か所）には `# noqa: <コード>` を付けた（`ruff check --add-noqa`）。負債の印として残し、上限を上げたり新しい `noqa` を足したりせず、関数を分ける。分けて上限を下回ったら `noqa` を外す（`.agents/docs/common/python.md`）。外し忘れは ruff の RUF100 が失敗にする（有効にした時点の違反は 0）。有効にしていないルールのコード（`BLE001` など）の `noqa` も、その場所で違反にならなくなれば RUF100 が失敗にする（2026-11-21、ruff 0.16.7 で確かめた。`except ValueError:  # noqa: BLE001` は失敗し、`except Exception:` に付けたものは通る）。
- 理由：違反の最大値に合わせた上限（循環的複雑度 39、分岐 20、文 156）では、新しい複雑な関数を止められない。既定の値で止め、既存の違反は `noqa` で見えるようにして、定期のリファクタの手がかりにする。
- JS（`src/ddviz/static/js` と `src/ddviz/static/common`）にも同じ上限を当てる（`tests/test_js_complexity.py`。既定の `uv run -m pytest` で動く）。上限の値は `pyproject.toml` の ruff の設定から読み、コードも ruff のものを使う。tree-sitter（`tree-sitter`、`tree-sitter-javascript`。dev の依存）で関数ごとに測り、入れ子の関数は別に測って外の関数には数えない（入れ子も外に数えると、有効にした時点の違反は 20 から 40 関数になる。閉包は外の関数と別に読めるので、1 つずつ測る）。循環的複雑度は mccabe と同じく `&&`・`||` を数えない。分岐は ruff が `elif` を 1 つと数えるのに合わせ、`else if` を 1 つと数える（`else` の後が `if` でないときだけ `else` を数える。PR #352 のレビュー）。違反した関数は、始まる行の末尾に `// noqa: <コード>` を付ける。要らなくなった印もテストが失敗にする。有効にした時点の違反は 20 関数（うち `app.js` 4）。
  - 理由：node と npm を使わない体制（「JS の単体テスト」）のまま、Python と同じ上限と印の扱いにする。tree-sitter-javascript 0.25.0 は文字列の中の NUL を解析できないので、同じ長さの空白に置き換えてから解析する（`names.js` の `MISSING`）。

ruff のほかのルール（2026-11-21 決定）：

- `ARG`（使っていない引数）、`SIM`（簡単にできる書き方）、`C4`（内包表記）、`RET`（return の書き方）、`PIE`（不要な書き方）を有効にする。テストでは `ARG` を外す（pytest が使わない fixture も引数で渡すため）。
- 有効にした時点の違反は 12 か所（src 4、tests 8）で、すべて直した。呼び出し側の形に合わせて残す引数（`compute/chunksink.py` の `batch_size` は polars が渡す、`compute/tasks/columns.py` の `run_nonnull` の `emit` はタスクの関数がみな受け取る）は `# noqa: ARG001 - <理由>` で残す。
- 入れないもの（2026-11-21 に件数を測った）：`ERA`（コメントアウトしたコード、1 か所。ユーザーの判断で入れない）、`PTH`（30。書き方の好みで負債と結びつかない）、`N`（7。Win32 API の名前に合わせた関数名など）、`PT`（tests 85。うち `assert a and b` が 72）、`RUF` のほか（403。ほとんどが日本語の全角の文字の RUF001〜003）、`E501`（2621。フォーマッタを強制していない）。
- 理由：coding.md の「使われなくなった引数を消す」を機械で守らせ、分岐の小さなもつれを止める。違反が少なく、直す手間が小さいものだけを選んだ。

型検査（2026-12-10 決定）：

- ty（`ty==1.3.0`。dev の依存）で型を検査する。CI の Lint のジョブで `uv run -m ty check` を走らせ、エラーと警告のどちらでも失敗にする（`[tool.ty.terminal]` の `error-on-warning`）。リポジトリ全体で約 0.5 秒（2026-12-10、Windows）。
- 次の 9 つのルールは切る（`[tool.ty.rules]`）。2026-12-10 に全ルールで測ると 3,237 件（src 586、tests 2,648、packaging 3）で、その 99% がこの 9 つだった。括弧の中は、導入の変更で直した後の件数。
  - `invalid-argument-type`（1,544）、`not-subscriptable`（777）、`missing-union-attribute`（364）、`missing-attribute`（188）、`invalid-assignment`（148）、`unsupported-operator`（56）、`not-iterable`（44）、`no-matching-overload`（34）、`invalid-explicit-return`（30）。
  - おもな中身は 3 つ。tests で JSON の dict を添字で読んだり渡したりするところ。`X | None` の値を、None でないと決まっている所で使うところ（`spec.selection.x` など）。pythonnet と pywebview の型の無い .NET のオブジェクトと、`ast` のノードの属性。
- 中身を 30 件ほど開いて確かめ、動作のバグは無かった。直すには `assert x is not None` を大量に足すか spec の型を作り直すことになり、差分が大きい割に見つかるものが無い。
- ほかのルール（未定義の名前、存在しないモジュールやメンバーの import、引数の過不足、存在しないキーワード引数など）は既定のまま有効にする。導入の時点の違反（32 件）は直した。
  - `tests/server` の 3 つのテストが `TYPE_CHECKING` の下で、もう入っていない `httpx` から `Response` を import していた（依存は `httpx2` に替わっている）。型の上だけの import なので実行は壊れていなかったが、注釈は何も指していなかった。
  - `@contextmanager` と `@asynccontextmanager` の戻り値の注釈を `Iterator`・`AsyncIterator` から `Generator`・`AsyncGenerator` にした（14 か所。`deprecated` の警告）。
  - `ddviz.compute.stacks.part_of` を、受け取った型（`LazyFrame` か `DataFrame`）を返す総称の関数にした（`stack_groups` が `LazyFrame` を yield すると注釈していたのに、`part_of` が両方の合併を返していた）。ty 1.3.0 は制約付きの型変数を `filter` の戻り値まで追えず、`part_of` の中に `invalid-explicit-return` が 2 件残る（切ったルールなので失敗にならない）。
  - 外せない 3 か所（式を読んで polars を呼ぶ `ddviz.compute.polarsexpr` と `ddviz.compute.tableframe` の 2 か所、位置引数が多すぎることを確かめる `tests/server/test_plan.py` の 1 か所）は、`# ty: ignore[<ルール>]` と、上の行に理由を書いて残す。要らなくなった印は `unused-ignore-comment` が失敗にする（2026-12-10、ty 1.3.0 で確かめた）。
- 検査の前提：`python-platform = "win32"`（アプリは Windows でだけ動く。CI の Linux でも同じ結果にする）、`extra-paths = ["packaging"]`（tests が `packaging/` を `sys.path` に足してスクリプトを import する）、`allowed-unresolved-imports = ["System", "System.**", "pyi_splash"]`（pythonnet の .NET の名前空間と PyInstaller の splash は実行時にしか無い）。
- 理由：エージェントが大量に編集するので、名前の書き間違いやシグネチャを変えたときの呼び出し側の直し漏れを、テスト（数分）より前に 1 秒未満で止める。`python.md` で全関数に型ヒントを付けると決めているのに検査しておらず、注釈と実装がずれていた（`stack_groups` など）。切った 9 つは、件数が減ったら 1 つずつ有効にする。

サーバーのテスト（2026-11-30 決定。Issue #398）：

- `TestClient` でサーバーを立てて実際の worker にタスクを投げるテスト（`serve` の fixture を使う `tests/server` のテスト）は、次の決まりで書く。
  - パラメータの違いで結果が変わる部分だけを、パラメータごとに確かめる。違いで変わらない流れ（変換の前後の表と保存した値の一致、フィルタと集計、X・Color・フィルタへの置き方など）は、1 つのパラメータでだけ確かめる。
  - 1 件の中でサーバーを何度も立てる（`serve` を何度も呼ぶ）テストは、比べたい状態の違いにだけサーバーを立て直す。
  - サーバーを通さなくても確かめられる値の網羅（列の型ごとの値など）は、`tests/compute` の単体テスト（worker を立てずに `ddviz.compute` の関数を呼ぶ）に移してよい。移したら、サーバーのテストには経路を 1 回通す確かめを残す。
- 理由：worker は 1 タスクごとに新しい子で動く（`ddviz.workers.runner.WorkerPool`。子は起動時に polars を import してから `ready` を出す。2026-12-10 までは `ddviz.compute` の全タスクのモジュールも import してから。「プロセス構成」の「待機プロセス」）。テストではタスクが立て続けに来るので待機中の子の準備が間に合わず、1 タスクに約 0.25 秒（0.23〜0.27 秒）かかり、テストの時間は投げたタスクの回数にほぼ比例する。CI の Test のジョブは 11/19 の約 130 秒（1399 件）から 11/29 の約 320 秒（1775 件）に延び、件数の増え（27%）より時間の増え（約 2.5 倍）が大きかった。手元（Windows 11、2026-11-30）では `tests/server/test_join.py`（74 件）が 661〜662 回のタスクを投げて 186〜191 秒かかり、全件の約 4 割だった。
- 確かめたこと（2026-11-30。Issue #398）：上の決まりで `tests/server/test_join.py` のタスクが 20 回以上の 8 件を書き直し、`ddviz.workers.runner.WorkerPool.submit` を包んでテストごとに数える一時のプラグイン（リポジトリに入れない）で、`tests/server/test_join.py` だけを直列に数えた（Windows 11、`-n` 無し）。8 件の合計は 264 回から 204 回（3 回とも）、ファイル全体は 659 回から 599〜602 回、時間は 167 秒（1 回）から 144〜150 秒（3 回）になった。2 列のキーの結合（`[two]`）を、キーの数で変わる部分（結合の答え、`/api/schema`、`/api/source` の `join`、変換の前の表の値）だけにしたのが 42 回から 14 回で、いちばん効いた。
- 回数の数え方（2026-12-12 決定。Issue #672）：サーバーのテストを書き直すときは、書き直す前と後のタスクとサーバーの起動の回数を、pytest のプラグイン `scripts/count_tasks.py` で直列に数える。テストの時間はおおよそ「0.25 秒 × タスク数 ＋ 0.7 秒 × 起動の回数」で、回数は実行ごとに 1 回ほどずれる（時間はマシンの混み具合でばらつくので比べない）。

  ```bash
  # 1 件 1 行の「nodeid・タスク数・起動の回数」（タブ区切り）を counts.tsv に書き、終わりにファイルごとの合計と重みつきの回数を出す
  PYTHONPATH=scripts uv run -m pytest -p count_tasks --count-tasks=tmp/<task-name>/counts.tsv tests/server/<file>.py -q
  ```

  - タスクは `ddviz.workers.runner.WorkerPool.submit` の呼び出し、起動は `ddviz.server.broker.TaskBroker.start` の呼び出し（アプリの lifespan の始めに 1 回。`serve` も `client` も通る）を、テストの setup から teardown までで数える。
  - `-n`（pytest-xdist）を付けると、数えずにその旨を出してテストを始めずに止まる（xdist の子のテストはこのプロセスから見えない）。`--count-tasks` を付けなければ何もしない。
  - 理由：同じプラグインを #398、2026-12-12 の調査、#672 と 3 回作っていた。`scripts/` は開発用のスクリプトの置き場で、exe には入らない。プラグインのテストは置かない（実際の worker のタスクが要り数秒かかる。テストの時間を減らすためのものなので）。
- 確かめたこと（2026-12-12。Issue #672）：上の決まりを `tests/server` の 5 ファイルに当てた。断りのパラメータは 1 回の `serve` で順に断って毎回の後に何も変わっていないことを見る形に、作るところがパラメータで変わらない置き方・要約は 1 回の `serve` で順に回す形にした。フラグの式の型の網羅は `tests/compute/test_flag_expression.py` の `TYPED` に任せてサーバーは数値・日時・文字列の 3 つの代表だけを、変換の値の網羅は同じファイルの `test_a_column_transformed_holds_what_with_columns_of_polars_gives`（`run_flag_expression` を `replace=True` で直接呼ぶ）に移してサーバーは 2 回続けて変換する 1 件だけを残した。`scripts/count_tasks.py` で 5 ファイルを直列に 3 回ずつ数えた（Windows 11、`-n` 無し、もとにした main 03275f0）。

  | ファイル | タスク（前 → 後） | 起動（前 → 後） | 0.25 × タスク ＋ 0.7 × 起動（前 → 後） |
  |---|---|---|---|
  | `test_join.py` | 770 → 544〜545 | 69 → 44 | 240.8 → 167.1 |
  | `test_flags.py` | 448 → 183 | 85 → 19 | 171.5 → 59.0 |
  | `test_duplicate_flags.py` | 340 → 192 | 41 → 16 | 113.7 → 59.2 |
  | `test_selection_flags.py` | 358 → 320 | 21 → 18 | 104.2 → 92.6 |
  | `test_transforms.py` | 165 → 121 | 20 → 12 | 55.2 → 38.6 |
  | 合計 | 2081 → 1360〜1361 | 236 → 109 | 685.5 → 416.6（61%） |

  - 前は 3 回とも同じ回数、後の幅は 3 回の最小と最大（重みつきは最大）。件数は 257 件から 133 件。直列の時間は 742〜877 秒から 461〜478 秒（前の 3 回と後の 3 回は同じマシンで一部が重なって走ったので、秒数は参考）。

E2E テスト（2026-10-30 決定）：

- 範囲：画面の通しの動作を 1 本だけ確かめる。合成の小さな Parquet（`tests/conftest.py` の `scatter_path`、2003 行）を開き、列の欄から x と y を X と Y の欄へドラッグし、canvas の層（`canvas.image-layers`）に点が描かれること、描かれた画素にマウスを置くとホバーのラベルが出て、その行番号の行の x と y がファイルの値と一致することを見る（`tests/e2e/test_scatter.py`）。集約・ズーム・範囲選択・フィルタなどの中身は、サーバーと計算の単体テスト（`tests/server`、`tests/compute`）で確かめ、E2E には足さない。
  - JS の計算（軸のダイアログの検証、目盛り・書式の属性、時間の文字列、凡例・トーストのロジックなど）は、ブラウザ上の単体テスト（`tests/js`、印 `js`）で確かめ、E2E には足さない。E2E の検証は「誤りが欄の横に出て図が変わらない」を 1 値だけ確かめる（2026-11-13、Issue #154）。
  - ほかの層がすでに確かめている E2E を外した（2026-12-12、Issue #671）。消したのは 14 件で、内訳はフィルタのカードの端のスクロールとドロップ欄、式のフラグをファイルから作り直すこと、ファイルが残すフラグの値と名前、結合で選んだ列・同じ名前の列・同じ中身の列を外すこと、X の履歴が押したチップの軸だけを置き換えること、空の欄の右クリックで履歴を開くこと、区間数の上限の設定と上限 1、非アクティブの不透明度 0、色の範囲の固定を使える条件、数値の軸で水準を残す項目が無効なこと。縮めたのは 2 件：`test_axis_tick_angle.py::test_the_angles_draw_as_set` の角度を 5 つ × X・Y から 90° と空欄だけにし、`test_color_scale.py::test_the_lock_keeps_the_scale_of_a_filter_set_while_zoomed` のパラメータから `double-click` を外した。
    - 理由：どれも、確かめている性質を `tests/js`・`tests/server`・`tests/shared` のテストか、残した E2E がすでに確かめていた。E2E のジョブが CI の時間を決めているので、同じ性質を画面を通してもう一度確かめる分を減らす（`tests/e2e/durations.json` の記録値で合わせて約 86 秒の見込み。CI では 1 回ごとのばらつきが数十秒あるので測らない）。プロット領域のダブルクリックは、ドラッグの軸の上でない限り Reset axes と同じ `resetAxes()` を呼ぶ（`app.js` の `onDoubleClick`）ので、`reset` のパラメータが同じ道を通る。消した E2E ごとの覆う側のテストは、Issue #671 を閉じる PR の本文の表にある。
- JS の単体テスト（2026-11-13、Issue #154）：`tests/js/test_<モジュール名>.py` に置き、印 `js` を付ける。共有の fixture は `tests/js/conftest.py`。session スコープの `js_page` が pytest-playwright の `browser` から 1 枚のページを開き、`http://ddviz.test/` への要求を `page.route` で返す（`/` は空のページ、`/static/` は `src/ddviz/static` のファイル）。アプリのサーバーもデータも作らない。テストは `page.evaluate("async (args) => { const m = await import('/static/js/<file>.js'); ... }", args)` で関数を呼ぶ。DOM を使うテストは自分で作った要素だけを使い、終わりに消す。時刻を進めるテストは、共有のページを汚さないよう、同じ route を張った function スコープの `clock_page` で別のページを開き、`page.clock` を使う。`js_page` を使うテストの後は、autouse の function スコープの fixture `_restore_fetch` が `window.fetch` を、`js_page` を開いた直後に `page.evaluate_handle` で取ったもの（Python 側の JSHandle）に戻す（2026-11-20、Issue #341）。`js_page` を使わないテストでは何もせず、`js_page` を開かせもしない。テストを失敗にはしない。理由：テストが `window.fetch` を差し替えて戻さないと、共有のページの後のテストが差し替えの上で走る（#328 で、新しいテストが 1 件落ちた）。元の `fetch` をページの中の変数に置かないのは、テストが上書きできるため。戻すのは `fetch` だけ（ほかのグローバルはテストごとに名前が決まっていて、漏れて問題になったのは `fetch` だけ）。`tests/js/__init__.py` を置くのは、`tests/compute/test_smooth.py` などと同じファイル名にするため（`__init__.py` の無いフォルダどうしで同じ名前があると import が衝突する）。
  - 理由：Python だけの体制（pytest + playwright）を保ち、DOM と canvas も本物を使う。node の `node:test` は DOM と canvas に npm の依存（jsdom など）が要る。以前は JS の計算を確かめる場所が E2E しか無く、検証の列挙やパラメータが E2E に積み上がっていた（E2E は 11/7 の 73 件から 161 件、CI の 3 ジョブ合計 855 秒）。
  - テストが開いた `<dialog>` は、`close()` の直後に `remove()` で消す（2026-12-05、Issue #503）。理由：アプリのダイアログは自分の `close` イベントで DOM から外れるが、イベントは後から来る。負荷が高いと、次のテストがダイアログを開いた時点でもまだ残り、`page.locator("dialog.axis-dialog")` が 2 件に当たって strict mode の違反で落ちた（`test_axiscontrols.py` の最後のテストが閉じただけで残し、`test_axisdialog.py::test_wrong_numeric_fields_tell_why` の `open_dialog` が落ちた。時間切れではない）。
    - 確かめたこと（手元の Windows 11、12 論理コア）：CPU を回し続けるプロセス 24 本の下で、`test_axiscontrols.py` とこのテストを 6 並列で動かすと、直す前は 18 回中 1 回この失敗で落ち、直した後は 36 回とも通った。`test_axiscontrols.py` の最後のテストは、終わりに `dialog.axis-dialog` が残っていないことを同じ `evaluate` の中で確かめる（`close()` だけだと必ず 1 個残る）。
  - どこで動かすか：Chrome が要るので、既定の `uv run -m pytest` からは外す（`addopts` の `-m "not e2e and not js"`）。`uv run -m pytest -m js` で動かす。CI では `JS` のジョブ（ubuntu-latest）が `uv run -m pytest -m js --durations=10` を動かし、Lint・Test・E2E のジョブと同時に走る（Test のジョブに Chrome を入れない）。main の ruleset「Protect main」の必須のチェックに `JS` を入れる（2026-11-19、Issue #331）。
    - 理由（2026-11-19、Issue #331）：以前は `E2E (1/6)` のジョブが E2E の前に JS テストを動かしていて、そのジョブだけが JS テストの分（45〜86 秒）長かった。直近 15 回の CI（2026-11-18〜19）では、一番遅いジョブが `E2E (1/6)` だった回が 8 回あり、CI の待ち時間を延ばしていた。別のジョブにすると E2E と並んで走る。Test のジョブに足すと Test（2〜3 分）が E2E の最長に近づき、Lint のジョブに足すとジョブの名前と中身がずれる。
  - E2E の前後（Issue #154。4 つの PR：#155 仕組み、#159 単体へ移す、#158 まとめる、#157 押す点を減らす）：E2E は 161 件から 95 件、js は 0 件から 69 件。CI の E2E の 3 ジョブの pytest の合計は 855 秒（run 43317420111）から 464 秒（run 43332568908：32・32・31 件で 150・133・180 秒）。js は `E2E (1/3)` で 69 件・14 秒。手元（Windows 11、`-n 2`）の E2E は 322 秒。手元では、変更前の main でも `test_scatter.py::test_the_pending_mark_shows_only_on_a_slow_result` が毎回落ちる（CI では通る。原因は未調査）。
  - `app.js` の計算だけの関数（2026-11-15 決定。Issue #212）：ページの状態を読まない関数は、責務ごとのモジュールに置き、`tests/js` で確かめる。範囲の比べ方と移し方は `ranges.js`、描けるかの判定（`ddviz.server.plan` と同じ判定）は `graph.js`、範囲選択の箱は `selectionbox.js`、描いた結果の文は `resulttext.js`、ローカルフィルタの条件のキー（`filtersKey`）は `filters.js`。plotly の図の div（`gd`）と列が数値かどうか（`builder.numeric`）は引数で受け取る。理由：`app.js` は読み込むだけで DOM を触り、最後に top-level の `await` があるので、`tests/js` から import できない。モジュールがページの状態を持たなければ、テストで素のオブジェクトを渡せる。何でも置くモジュール（`utils.js` など）は作らない。`graph.js` のテストは、X・Y の 16 通りの配置で `ddviz.server.plan` の判定と一致することも確かめる。
  - 描画の設定（2026-11-15 決定。Issue #213）：`POST /api/plot` の、グラフ・大きさ・フィルタ・軸の設定以外の欄（区間の分け方、平滑線の方式、点の大きさ・水準ごとの大きさと形、線の太さ、Show null rows、凡例に水準を残す設定、1 行のパネル数）は、`plotoptions.js` の `PlotOptions` の 1 つのインスタンス（`app.js` の `options`）が持ち、`request(encoding)` が要求の欄を返す。`PlotOptions` は値だけを持ち、描き直し（`plot(plottedEncoding)`）は `app.js` の setter に残す。理由：設定が 1 つ増えるたびに、変数・setter・要求の欄・`Builder` の save/load を別々の場所で直していた。描画を知らなければ `tests/js` で単体に確かめられる。モジュール名はサーバーの `ddviz.server.plotoptions` と対にした。軸の設定（`AxisControls` の `scales`）は入れない。サーバー側も、検査済みの同じ設定を `ddviz.server.plotoptions.PlotOptions` の 1 つの値で持ち、`scatter_spec` に引数 `options` 1 つで渡す（2026-11-25。Issue #385）。理由：設定が 1 つ増えるたびに、`api_plot.plot` のローカル変数と `scatter_spec` のキーワード引数・docstring を別々に直していた。列の種類が要る `color_scale`・`cuts`・`keep_unfiltered_axis_levels` は、未知の列・`drawable` の 400 の後に検査する今の順を保つため、`parse_plot_options` では既定のままにし、`api_plot.plot` が検査して `dataclasses.replace` で入れる。軸の設定・余白・水準の上限・`temporal` はページの `PlotOptions` と同じく入れない。`show_null_rows` の既定は 5 つの役割がすべて `True`（`ShowNullRows().model_dump()`）で、要求を省いたときの値と同じにした（`scatter_spec` は空と全 `True` を同じに扱う）。
  - 範囲選択（2026-11-15 決定。Issue #214）：箱で選んだ行の状態（箱・`base`・層の bitmaps・`held`・`fresh`・`filters`）と処理（箱を受け取る・層を頼む・取り消す・描き直しで箱を戻す・plotly の枠を足す・色の変更で層を差し替える）は、`boxselection.js` の `BoxSelection` の 1 つのインスタンス（`app.js` の `boxSelection`）が持つ。状態は private で、`state` の getter は読むだけ。描画中かどうか（`plotting`・`waiting`）は `busy()` で `app.js` に問い合わせ、描いた結果は `current()`、plotly の図の div（`gd`。箱のパネルを決める `boxOf` が使う）はコンストラクタで受け取る。`SelectionTable` は `app.js` で作って渡す。理由：状態の取り決めが `app.js` の 4 か所に散り、範囲選択だけを読んで直せなかった。`plotting`・`waiting` は描画と要求の調停の状態なので `app.js` に残す。クラス名はブラウザの `Selection` と重ならず、箱で選ぶことが分かる名前にした。
  - 軸の設定（2026-11-15 決定。Issue #215）：軸の列の設定（ダイアログの目盛り・ラベル・参照線、目盛り文字の角度、対数、向き）の状態と処理、軸の右クリックのメニューとダブルクリックは、`axiscontrols.js` の `AxisControls` の 1 つのインスタンス（`app.js` の `axes`）が持つ。目盛りなどの設定・角度・直前の押下は private（`#settings`・`#angles`・`#press`）。描いた結果は `current()`、描き直しは `plotted()`・`replot()`、余白の測り直しは `followMargin(grow)` で `app.js` に頼む。この画面の自分の `Plotly.relayout`（`onRelayout` が表示範囲の変更として扱わない）は、`app.js` の `relayoutOwn` だけが行い、`AxisControls` にはこの関数を渡す。印 `ownRelayout` は描画と要求の調停の状態なので `app.js` に残す。右ボタンの押下を plotly に届けない処理とドラッグの印も、図のメニューと描画のためなので `app.js` に残す。理由：軸の設定の約 240 行が `app.js` に散り、印を付けて relayout する処理が 4 か所にあって `draw` だけ `try`/`finally` が無く、例外のときに印が残った。
- 方式：playwright（Python、pytest-playwright）。UI のサーバーは `create_app` をテストのプロセスのスレッドで uvicorn に載せ、OS に選ばせたポートで待ち受ける（ポートは窓と同じ `ddviz.desktop.ports.browsable_socket` で選び、Chrome の拒むポートを避ける。`served` だけがサーバーを立てる。Issue #434。「窓」）（worker は実際の子プロセス）。ブラウザでは `/?token=<トークン>` を開いて cookie に移す（「認証」）。ページを閉じてからサーバーを止める。開いたままの SSE（`/api/events`）が uvicorn の終了を待たせ、teardown が約 30 秒延びたため。
  - Chrome の拒むポート（2026-12-02 確認。Issue #434）：E2E がまれに `Page.goto: net::ERR_UNSAFE_PORT` で落ちた（ポート 2049 と 1720）。どちらも Chromium の `net/base/port_util.cc` の `kRestrictedPorts` にある。開発機（Windows 11 Pro 26200）の動的ポートの範囲は `netsh int ipv4 show dynamicport tcp` で「開始ポート 1024、ポート数 64511」で、Windows の既定（49152 から。拒まれるポートは無い）と違い 0 番の bind が 1024〜65535 のどれでも返し得る。`http.server` を 2049・1720・2050 で立て Playwright の Chrome（`channel="chrome"`）で `goto` すると、2049 と 1720 は `ERR_UNSAFE_PORT`、2050 は 200。`RESTRICTED_PORTS` は `kRestrictedPorts` の全部（1024 未満も）に、Fetch 標準の bad port の 4190 と 6679 を足したもの（2026-12-02 に Chromium の main と比べたとき、この 2 つは Chromium に無く、Chromium にだけあるポートは無かった）。1024 以上で避けるのは 19 個
  - `goto` の前に route を張るテスト（2026-11-30 決定・実装。Issue #396）：`tests/e2e/conftest.py` の `bare_page(page, app_url)` を使う。開かずにページを返し、テストが `page.route` などを張ってから自分で `goto` する。teardown で `page.close()` を呼ぶ。`bare_page` は `app_url` に依存するので、pytest は `bare_page` を先に片付け、`app_page` と同じくページを閉じてからサーバーを止める。理由：`test_scatter.py` の `test_the_number_waits_for_the_settings` と `test_the_number_is_off_when_the_settings_fail` は `page` と `app_url` を直に使っていた。pytest は fixture を作った順の逆に片付けるので、`app_url` の `served` の `finally` がページの開いたまま走り、直近 10 回の CI（run 46207725285〜46283975270）のすべてで teardown が 30.1 秒かかっていた（2 件の入る `E2E (4/6)` と `E2E (5/6)` が 30 秒ずつ長い）。テストの末尾で `page.close()` を呼ぶ形は、テストが途中で落ちたときに閉じられない。
  - 閉じ忘れへの備え（2026-11-30 決定・実装。Issue #396）：`served` は uvicorn の `Config` に `timeout_graceful_shutdown=5` を渡し、閉じ忘れたページがあっても 5 秒で接続を打ち切って終わる。`thread.join(30)` は、uvicorn が止まらないときの最後の上限として残す。理由：これから足すテストが同じ待ちを作っても、30 秒ではなく 5 秒で済む。閉じ忘れは気づかれないまま 5 秒かかるが、それは受け入れる。teardown を失敗にする方式は、CI の負荷でたまたま遅れたときに落ちるおそれがあるので採らない。
  - 確かめたこと（2026-11-30、手元の Windows 11）：2 件を `bare_page` にすると、`--durations` の teardown は 0.24 秒と 0.30 秒だった。一時的に `test_the_number_is_off_when_the_settings_fail` を `page` に戻すと、teardown は 5.34 秒で、テストは通った（30 秒まで待たない）。
  - 計測（2026-11-30、Issue #396。PR #399 の run 46294444451、head 0e5599f）：E2E test の段の pytest は、`E2E (1/6)` 252 秒（49 件）、`E2E (2/6)` 264 秒（49 件）、`E2E (3/6)` 288 秒（49 件）、`E2E (4/6)` 254 秒（49 件）、`E2E (5/6)` 201 秒（48 件）、`E2E (6/6)` 243 秒（48 件）。直す前の直近 10 回の中央値は 229・266・269・288・252・250 秒で、2 件の入る 4/6 と 5/6 が 34 秒と 51 秒短い。6 つのジョブの `--durations=30` に teardown の行は 1 つも無かった（30 位の内に入らない）。CI の全体は 308 秒（run の作成から完了まで）で、最後に終わったのは `E2E (3/6)`（ジョブ 5:03）と Test（5:00）。
- どこで動かすか：`e2e` の印を付け、既定の `uv run -m pytest` からは外す（`pyproject.toml` の `addopts` の `-m "not e2e"`）。`uv run -m pytest -m e2e` で動かす。CI では E2E の job（ubuntu-latest）で動かし、失敗したら playwright の trace（`test-results/`）を artifact に上げる。どのテストが遅いかを見るため、遅い順に 30 件の所要時間を出す（`--durations=30`。2026-11-12）。ブラウザはインストール済みの Chrome（`--browser-channel chrome`）を使う。ubuntu-latest の runner には入っていて、playwright の Chromium を取ってくる時間が要らない。CI では E2E を 6 つのジョブ（matrix の `E2E (1/6)` など）に分けて同時に動かす（2026-11-13 に 3 本、2026-11-18 に 6 本。Issue #290）。各ジョブは環境変数 `E2E_SHARD=<i>/6` を渡し、`tests/e2e/conftest.py` の `pytest_collection_modifyitems` が、集めた順に E2E のテストを 1 件ずつ 6 つに配る（同じファイルの遅いテストが別のジョブに散る）。配る処理は CI の Test のジョブ（`TEST_SHARD`）と共通の補助 `tests/shards.py` にある（2026-12-10。Issue #597。「CI の Test のジョブ」）。手元では `E2E_SHARD` が無ければ全件を動かす。
  - 理由：private のリポジトリの ubuntu-latest は 2 vCPU で、1 つのジョブの中で `-n 2` にしても速くならなかった（2026-11-13、run 43312433729：`-n 2` で 938 秒、並べない前回は 961 秒。手元の 12 コアでは 675 秒から 359 秒）。CPU が混み、時間に敏感な `test_two_presses_on_an_axis_within_plotlys_delay_open_its_dialog`（押下を 450ms あけて plotly の 500ms 以内に入れる）も落ちた。ジョブに分けると待ち時間は縮むが、ジョブごとの準備と 1 分単位の切り上げで消費する分数は少し増える。その上で分ける（2026-11-13 ユーザー判断）。
  - 計測（2026-11-13、run 43317420111）：3 ジョブは 54・54・53 件で、pytest は 284・315・256 秒、ジョブは 298・334・271 秒。CI の全体は 339 秒（分ける前は E2E のジョブだけで 974 秒）。ジョブごとに切り上げた分数の合計は、Lint・Test を含めて約 19 分（分ける前は約 20 分）。
  - 6 本に増やした理由（2026-11-18、Issue #290）：3 本の CI は E2E のジョブが終わるまで約 7 分かかり、CI 全体の待ち時間を決めていた。PR #286 の CI（run 44236603036）では、準備（checkout・uv・Python・依存・Chrome）は 7〜24 秒、JS test は `E2E (1/3)` で 53 秒、E2E test は 319・422・400 秒で、時間のほとんどはテストの実行だった。ジョブを増やすとほぼその割合で待ち時間が縮む。振り分けは `<n>` を読むので、変えるのはワークフローの本数だけ。
  - 計測（2026-11-18、PR #291 の run 44268616076）：6 ジョブは 38・38・38・37・37・37 件（計 225 件。`uv run -m pytest -m e2e --collect-only -q` の 225 件と一致）で、E2E test の段は 195・163・241・162・224・239 秒（3 本のときの最長は 422 秒）。JS test は `E2E (1/6)` で 273 件・49 秒。CI の全体は約 4.5 分（run の作成から完了まで 267 秒）。
  - 計測（2026-11-19、Issue #331。PR #332 の run 44522913122、head 1bbd8a8。JS テストを `JS` のジョブに移した後）：`JS` のジョブは 60 秒（JS test の段は 335 件・51 秒）で、一番遅い E2E のジョブより約 3.4 分早く終わる。E2E のジョブ（括弧は E2E test の段）は、`E2E (1/6)` 221 秒（210）、`E2E (2/6)` 242 秒（229）、`E2E (3/6)` 216 秒（204）、`E2E (4/6)` 244 秒（230）、`E2E (5/6)` 262 秒（253）、`E2E (6/6)` 205 秒（194）。Test は 144 秒、Lint は 12 秒。CI の全体は 266 秒。移す前の直近 15 回（2026-11-18〜19）は、一番遅い E2E のジョブが 4.2〜5.6 分（中央値 4.5 分）で、うち 8 回が JS テストを動かしていた `E2E (1/6)` だった。
  - 記録した所要時間で配ることは採らなかった（2026-12-10。Issue #598。PR #608）。試したのは、E2E のテストを所要時間の長い順（同じなら nodeid の順）に、そのときの合計が最も小さいシャード（同じなら番号の小さいシャード）へ 1 件ずつ入れる配り方で、所要時間は手元の `--durations=0` から作った `tests/e2e/durations.json`（nodeid ごとの setup・call・teardown の和）、記録に無いテストは記録の中央値とした。実装は commit b334119（`tests/shards.py` の `longest_first`・`by_durations` と、それを呼ぶ `tests/e2e/conftest.py`）にある。配り方は main と同じ（集めた順に 1 件ずつ）に戻した。`tests/e2e/durations.json` と、それを書く `scripts/e2e_durations.py` は、もう一度試すときのために残し、今は読むものが無い。もう一度試すときの手順（実装の戻し方とファイルの作り直し方）は `.agents/docs/e2e.md` の「The recorded durations of the E2E tests」に書く。
    - 理由：CI の 3 回で、最長のシャードの pytest の時間の中央値が main より短くならなかった（Issue の判定：PR の CI を push と rerun 2 回の 3 回動かし、main の直近 3 回と比べる）。手元の秒では 6 つのシャードの和が 307.6〜307.7 秒に揃ったのに、CI では最長になるシャードが回ごとに違い、同じ head の rerun で同じテストを動かしても `E2E (3/6)` は 382〜450 秒、`E2E (6/6)` は 375〜469 秒と動いた。シャードの間の差は、配り方より runner ごとの速さの違いで決まっていると見ている。
    - 計測（E2E test の段の pytest の秒。6 つのシャードの passed の和はどの回も 400、skipped と failed は 0）：main の直近 3 回（集めた順に 1 件ずつ。件数は 67・67・67・67・66・66）は、run 48500857847（d9f52ff）が 391.77・351.68・369.86・392.22・356.78・438.18（最長 438.18、差 86.50）、run 48493214261（85b7297）が 372.97・350.77・437.61・371.92・432.14・363.91（最長 437.61、差 86.84）、run 48487059159（f99bdf2）が 386.21・450.67・450.27・451.14・465.17・429.93（最長 465.17、差 78.96）で、最長の中央値は 438.18 秒、差の中央値は 86.50 秒。PR #608 の run 48507563892（head b334119、所要時間で配る。件数は 66・65・68・71・65・65）は、attempt 1 が 371.94・370.62・449.61・371.41・403.90・374.85（最長 449.61、差 78.99）、attempt 2 が 392.84・365.06・412.05・431.03・465.86・469.43（最長 469.43、差 104.37）、attempt 3 が 402.00・368.95・382.03・465.45・469.27・395.09（最長 469.27、差 100.32）で、最長の中央値は 469.27 秒（main より 31.09 秒長い）、差の中央値は 100.32 秒。手元（Windows 11、2026-12-10）の全 400 件は 1856 秒。
- 画面を変えたときの手での確かめ方は `.agents/docs/browser.md` に書く。
- 2D canvas のソフトウェア描画（2026-11-29 決定・実装。Issue #392）：`tests/conftest.py` の `browser_type_launch_args` が pytest-playwright の起動引数を上書きし、`args` の後ろに `--disable-accelerated-2d-canvas` を足す。対象は E2E と JS テストのブラウザで、2D canvas を、GPU のある PC でも CI と同じくソフトウェアで描かせる。
  - 理由（原因）：GPU のある Windows では、Chrome が 2D canvas を GPU で描く（ANGLE の D3D11）。そして `getImageData` で読み出された canvas は、途中からソフトウェアで描く。そのため、最初の描画の画素が、後の描画の画素とも CI（runner に GPU が無い）の画素とも違った。画素を比べる 2 件が手元だけで毎回落ち、CI では通っていた。
    - `test_plot_image_copy.py::test_the_copy_holds_points_lines_smoothing_labels_and_the_legend`：系列の canvas の画素のうち、PNG の同じ位置で同じ色の割合（`share`、0.9 を超えるはず）が 0.887 だった。
    - `test_preferences.py::test_the_opacity_of_inactive_series_redraws_at_once[chromium-boxes]`：最初の描画の alpha の合計 `everything` が 5,295,713、非アクティブ 100 % の描き直し `full` が 5,327,719 で、差 32,006 が許す幅（合計の 0.1 %）を超えた。
  - 確かめたこと（2026-11-29、main c441b12、手元の Windows 11 Pro、Chrome 158.0.8127.88、headless。各 3 回）：既定では毎回上の値だった。2D canvas をソフトウェアにすると、`share` は毎回 0.927、`everything` と `full` はどちらも 5,327,719 になった。既定の `full` がソフトウェアの値と同じなのは、最初の描画の後、`PAINTED_PIXEL` の `wait_for_function` で何度も読み出したため、後の描画がソフトウェアに切り替わったからである。points-smooth-lines のパラメータでも既定では 363 違い、許す幅に収まるので通っていた。
  - 原因でなかったもの：DPR（手元も 1）、窓（1280×720）、フォント（2 件とも系列の canvas の画素だけを数える）、Chrome の版（CI は 158.0.8127.36。手元の版のまま引数だけで通った）。
  - 前提は `tests/e2e/test_canvas_raster.py` で確かめる。同じ線と半透明の箱を 6 回描き直し、毎回読み出した alpha の合計がすべて等しいことを見る。引数を外すと、手元では `[5999166, 5999166, 5999276, 5999276, 5999276, 5999276]` で落ちた。
  - `--disable-gpu` にしない理由：WebGL と合成まで GPU を外すことになり、2D canvas の描き方をそろえるという目的より広い。2 件はどちらの引数でも同じ値で通った。
  - `tests/e2e/conftest.py` に置かない理由：session スコープの `browser` は、最初にそれを求めたテストが作る。そのため、1 回の実行で JS のテストが先に作ると、E2E がこの引数の無いブラウザを使ってしまう。
  - しきい値は緩めない：しきい値を緩めると、層の一部の欠けや、非アクティブの不透明度のずれを見逃すうえ、許す幅が GPU の機種で変わる。GPU で描いたときにだけ出る不具合は、E2E では捕まえない（CI ももともと GPU で描いていない）。
- 外部への要求の検出（2026-11-22 決定・実装。Issue #377）：`tests/e2e/conftest.py` の `context`（pytest-playwright の `context` を上書き）が、E2E のすべてのページ（`app_page` も、`page` を直接使うテストも）の要求のうち、`http://127.0.0.1`（UI サーバー。ポートは問わない）と `data:`・`blob:` 以外を、URL を記録して（fixture `external_requests`）中止する（`context.route("**/*")` の `route.abort()`）。テストの `page.route` は context のルートより先に動き、その `route.continue_()`・`route.fetch()` はcontext のルートを通らずに送るので、どちらも外部の URL なら記録して止める（monkeypatch。PR #381 のレビューの指摘）。テストの `page.route` が `fulfill`・`abort` した要求はどこへも送られないので数えない（`test_preferences.py` は窓のページを `http://desktop.test/` に `fulfill` で置く）。記録があれば、テストの本体の後（`pytest_runtest_call`）でテストを失敗させ、URL を出す。後片付けの間の要求は teardown のエラーになる。仕組みが効くことは `tests/e2e/test_external_requests.py` で確かめる（ページで外部の URL（解決しない `.invalid` のホスト）を `fetch` させ、`net::ERR_FAILED` で中止されて記録に残り、失敗の判定が URL を出すこと。`page.route` が `route.continue_()` しても同じこと）。
  - 理由：オフラインで動くことを、誰も外部の URL を足していないことに頼らず、テストで守る。
  - 入れた時点で、既存の E2E はすべて外部への要求を出していなかった（手元の Windows 11 で全 281 件。1 件 `test_plot_image_copy.py::test_a_selection_panned_out_of_sight_is_cut_at_its_panel` が負荷の下で落ちたが、外部への要求ではなく、単独ではこのブランチでも main でも通った）。
- 列を置く helper（`tests/e2e/test_scatter.py` の `place`、`test_dates.py` の `put`）は、ドロップのたびに、集約が止まるまで待つ（`wait_idle`。2026-11-12、Issue #140）。待つ条件：変換の覆い（`#converting`）が隠れていて、図に忙しい印（`#plot.busy`）が無く、フッターが `Aggregating` を含まず進捗（`task N: …`）でもないこと、それが 2 フレーム後も続き、フッターの文言も変わらないこと。以前の `plots=False`（待たない）は無くした。
  - 理由（原因）：以前は `plots=False` を付けた配置の後、待たずに次の列をドラッグしていた。だが `plots=False` の配置でも図を描き始めることがある。Y だけに数値系（数値・日時）の列を置くと 1 本の帯の図を描き（`graph.js` の `oneBand`。X が空で Y が数値系だけのとき）、X と Y の両方がそろった配置でも描く（`drawable`）。その描画は、列を初めて使うので変換（覆いが画面を覆う）から始まり、描いた後は余白（日時のラベルは幅が広い）に合わせて集約し直す。次のドラッグがその途中に重なると、ドロップが落ち、チップが置かれなかった（`to_have_count(1)` が 0）。日時の列は変換と余白の変化が重なるので `test_dates.py` で目立った。
  - 確かめたこと（trace）：PR #137 の CI（run 43052090401、`test_a_temporal_axis_sets_its_range_and_reference_lines[chromium-at-y]`）の trace で、`at` を Y だけに置いた直後（帯の図）に `/api/plot` が走り、次の `y` のドラッグは `#converting` に押下を 5 回遮られ、覆いが消えて図を描いている最中（`/api/images` の直後）に押下と移動・ドロップをして、X にチップが置かれなかった。
  - 推定（trace は無い）：Issue #140 の 2 件（`test_the_strips_and_the_rows_of_temporal_axes_open_their_columns`、`test_calendar_ticks_of_a_zoned_y_stay_on_its_local_years`。前者は Issue #154 で削除した）は、1 列目（`at`・`y`）を X に置き（X だけでは描かない）、2 列目（`clock`・`zoned`）を Y に `plots=False` で置いて x × y の描画（2 列目の変換を伴う）を始め、待たずに `group` を Facet column にドラッグしていた。上の trace と同じく、描画の途中に次のドラッグが重なる形である。手元（Windows 11）では修正前の全件 1 回と、Y だけの配置の後に X へドラッグする形を 16 回繰り返したものでは再現しなかった（負荷の高い時だけ起きる）。
  - 修正後、手元で E2E 全件を続けて 3 回動かし、`test_dates.py` は 1 件も落ちなかった。
  - X を先に置くテストも、X のドロップから `place` で待つ（2026-12-04、Issue #471）。X だけでヒストグラムの図を描く（Issue #460）ので、X の後に待たずに Y を置くと、2 つの競合が起きる。1 つ目は、x × y の結果が届く前に `PAINTED_PIXEL` がヒストグラムの棒のピクセルを返し、そこへホバーすること。2 つ目は、X の描画中のドラッグでドロップが落ちること（上の Issue #140 と同じ）。`test_scatter.py` の `test_a_scatter_plot_draws_and_hovers` と `test_box_plots_draw_over_the_bands_and_hover` を直した。X を先に置くほかの E2E は、すでに両方を `place`（`test_dates.py` は `put`）で置いていた。素の `drop` で X を置くテスト（`test_notice.py`・`test_plot_failure.py`・`test_worst.py`）は、プロットを失敗させるので描かない。
    - 確かめたこと（2026-12-04、main 5fb2d63、手元の Windows 11 Pro、Chrome 158.0.8127.108、headless）：x × y の `/api/plot` を止めた間、`PAINTED_PIXEL` は X だけの図の棒の上のピクセルを返した。そこへホバーするとビンのラベル（`x: [-1.14110, -0.416692)`）が出て、散布図が届くとラベルは消えた。CPU を 6 倍遅くする（CDP の `Emulation.setCPUThrottlingRate`）と、直す前の `test_a_scatter_plot_draws_and_hovers` は 3 回とも CI と同じ `#hover-label` の `Locator expected to be visible` で落ちた。直す前の `test_box_plots_draw_over_the_bands_and_hover` は 3 回中 1 回、Y のチップが置かれずに落ちた。直した後はどちらも 3 回とも通った。
  - `place` を使わず `drag_to` で列を置いたテストも、次のドラッグの前に `wait_idle` で待つ（2026-12-08、Issue #542）。`test_axis_chips.py` の `test_long_chips_fit_their_regions_and_chips_without_a_figure` は、長い名前の列を X の端に `drag_to` で置き、チップが等分に並ぶ（`EQUAL_DEVIATION`）のだけを待って、次の `y` を Y へドラッグしていた。そのドロップは X だけのヒストグラムの図を描き始め、長い名前の列を初めて使うので変換の覆い（`#converting`）を出す。次のドラッグの押下と離す操作の間に覆いが出ると、離す操作が覆いの上で起き、Chrome はドラッグを始めず（`dragstart` が無い）、Y にチップが置かれなかった。直した後は、チップが等分に並ぶのを確かめてから `wait_idle` で待つ。チップの × で描き直した後のチップの入れ替えのドラッグの前も、同じく `wait_idle` で待つ。
    - 確かめたこと（2026-12-08、main 5b8dfc0、手元の Windows 11 Pro、headless の Chrome）：Issue の条件（`test_axis_chips.py` と `test_zone_look.py` を `-n 2`）で、直す前は 12 回中 6 回、`place(page, "y", "y")` のチップの確認で落ちた（負荷の低い時間帯には 10 回とも通った）。ページの中で押下・ドラッグ・覆いの出入りを時刻つきで記録すると、落ちた 3 回とも、X へのドロップから約 90ms 後に `y` の押下（`mousedown`）があり、その約 70ms 後に覆いが出て、約 25ms 後の `mouseup` は `#converting` の上で起き、`dragstart` は無かった。覆いは約 0.6〜0.8 秒出ていた。直した後は同じ条件で 10 回とも通った。
  - `#plot.busy`（2026-11-12）：`app.js` の `markBusy` が、プロットの要求が進行中（`plotting`）か、表示範囲や大きさの結果を待つ間（`setPending` の `waiting`）に付ける。大きさや余白が変わって `RESIZE_SETTLE_MS`（300ms）待ってから集約し直す間も、`onResize` がすぐに `setPending(true)` するので付く。以前の条件は、その 300ms の間（半透明の印 `#plot.pending` は 200ms 後にしか付かない）が外から見えないので 400ms 待っていた。また、プロットの途中のフッターの進捗（「結果を書き出し中…」など）は「集約中」を含まず、描く前に止まったと見えることがあった（`test_axis_levels.py` の `test_420_levels_on_x_*` で、2 フレームだけ待つと 6 回中 3 回、目盛りが描かれる前に進んだ）。印の付け外しは同期なので、残る非同期（`ResizeObserver`、`plotly_afterplot`）だけを 2 フレームで待つ。
- 余白が落ち着くのを待つ helper（`test_axis_tick_angle.py`・`test_left_margin.py` の `settle`）は、`wait_idle` の後に余白を測り、`SETTLE_MS`（200ms）後にもう一度 `wait_idle` して同じなら抜ける（2026-11-12）。軸の設定は `Plotly.relayout` を待ってから余白を測り直す（`followMargin`）ので、その間を 200ms で見る。以前は 600ms を 2 回待っていた。
- ダブルクリックの前は、図（`#plot`）の上の最後の押下から `APART_MS`（600ms、plotly 4.1.1 の `doubleClickDelay` の 500ms より長い）たつまで待つ（`test_scatter.py` の `wait_apart`。押下の時刻は `conftest.py` の `LAST_PRESS` が `app_page` の init script で記録する。2026-11-12）。以前はダブルクリックのたびに 400〜600ms を固定で待っていた。plotly は図の上の押下だけを数えるので、ダイアログのボタンなどの押下からは数えない。
- `test_plot_failure.py` は、エラーのトースト（`#toasts`）にポインタを通す（`pointer-events: none` の style を足す fixture。2026-11-12）。失敗のたびに右上に出るトーストが右上の欄（Color など）に重なり、playwright の `drag_to` がトーストが閉じるまで再試行していた（`test_a_failed_drop_on_any_role_comes_back_whole` で 45.7 秒、うち `drag_to` が 43 秒）。トーストそのものは `test_notice.py` で確かめる。
- フィルタ欄へ続けて落とすときは、ドロップのたびに、カードが 1 枚増え、どのカードも要約を描いた（`Counting…`が消えた）ところまで待つ（`test_scatter.py` の `drop_on_filters`。2026-11-13）。
  - 理由（原因）：カードは先に`Counting…`で足し、要約（`/api/summary`）が届いてから描き直す（`filters.js` の `loadSummary`）。そのたびにフィルタ欄が高くなり、列リストが縮む。列リストの末尾の列は、欄の上端（高さを変えるハンドル `.filter-resize`）の下へ動く。playwright の `drag_to` が列をスクロールして押すまでの間に欄が伸びると、押下はハンドルに当たる。playwright は押下を止めて（`intercepts pointer events`）押し直すが、ボタンを離さずにもう一度 `mouse.down` を送る。Chrome はこの押し直しからはドラッグを始めず、ドロップは起きない。製品の不具合ではない（人の操作では、押した位置の要素がそのままドラッグされる）。
  - 確かめたこと（trace）：PR #160 の CI（run 43333854168 の最初の試行、`E2E (1/3)`）の `test_the_maximized_filter_pane_scrolls_to_its_end_and_keeps_its_state_on_a_drop` で、x と y のチップを待たずに続けて落とし、3 本目の `facet`（列リストの末尾）の押下が `.filter-resize` に遮られ、押し直した後のドロップでカードが増えなかった（2 枚のまま）。
  - 再現（手元の Windows 11）：最初の押下の位置だけに 30ms で消える覆いを置くと、同じログ（`intercepts pointer events` → `retrying move and down action`）が出て、2 回ともカードが増えなかった。覆いが無ければ通る。y の要約の応答を 0〜225ms 遅らせるだけでは、16 通りとも再現しなかった（欄が伸びる時刻と押下が重なる幅が狭い）。
  - 修正後、手元で対象のテストを続けて 10 回動かし、すべて通った。
- 結合の E2E の helper（`tests/e2e/test_join_dialog.py` の `run_join`。`test_draw_file.py`・`test_app_menu.py` も使う）は、ダイアログが閉じて完了のトーストが出た後、列リストに結合の印（`#columns .column .joined` の 1 つ目）が出るまで待つ（2026-12-01、Issue #415）。
  - 理由（原因）：`app.js` の `joinDone` は、トーストを出してから `GET /api/source` と列リストの検索（`GET /api/columns`）をし直す。そのため、トーストの直後に列リストを読むと結合する前のリストのことがある。PR #412 の CI（run 46585760086、`E2E (1/6)`）で、`test_a_join_by_keys_lists_the_joined_columns_marked_and_they_draw` の列名が結合する前の列（`x`・`y`・`label`…）のままで 1 回落ちた。
  - 印 1 つで足りる理由：列リストは、列が変わると `columns.js` の `showColumns` が `replaceChildren` で全体を一度に描き直し、同じ同期の処理の中で印の `title` も付ける。どの結合でも `_joined` が足されるので、`run_join` を呼ぶテストはどれも印が出る。
  - 確かめたこと（2026-12-01、手元の Windows 11）：一時的に `join_page` で `page.route("**/api/columns*")` の応答を 1 秒遅らせて（ハンドラで `route.fetch()` の後に `page.wait_for_timeout(1000)`。`time.sleep` ではテストの側も止まって遅れにならなかった）`test_join_dialog.py` を流すと、変更前の `run_join` では 7 件中 4 件（列名を読む 1 件と `joined_marks` を読む 3 件）が落ち、変更後は 7 件とも通った。遅れの無い条件でも `test_join_dialog.py`・`test_draw_file.py`・`test_app_menu.py` はすべて通った。
- E2E のサーバーの出力のディレクトリ（`tests/e2e/conftest.py` の `make_app`）は、サーバーごとに `tmp_path` の下に `tempfile.mkdtemp(prefix="run-")` で新しく作る（2026-12-01、Issue #419）。1 つのテストでサーバーを続けて立てても（`app_page` に加えて `test_draw_file.py` の `opened_with` を呼ぶ。2026-12-12 の Issue #671 の後は、`opened_with` を 2 回呼ぶテストは無い）、前のサーバーのディレクトリとぶつからない。以前は `opened_with` が毎回 `tmp_path / "again"` を `mkdir()` していて、手元の Windows では 2 回目が `FileExistsError` になった（CI の Linux では通った）。
  - 理由（原因）：開発環境の worker のコマンドは `sys.executable`（venv の `.venv\Scripts\python.exe`）で、Windows ではこれはランチャーで、本当のインタープリタ（uv の `python.exe`）を子として起動し、子も `workers.log` を stderr として持つ。サーバーの終わり（`create_app` の lifespan）で `WorkerPool.close` が kill して待つのはランチャーだけなので、`log.close()` の直後の `shutil.rmtree(root, ignore_errors=True)` の時点では子がまだ `workers.log` を開いていて消せず、ディレクトリが黙って残る。数 ms 後には消せる。ファイルを長く持ち続けるプロセスは無い。
  - 確かめたこと（2026-12-01、手元の Windows 11 Pro 26200）：一時的に lifespan の `rmtree` を `onexc` で記録すると、`workers.log` の `unlink` が `PermissionError`（13）、`root` の `rmdir` が `OSError`（41）で失敗し、すぐ消し直すと 3〜24 ms で消えた。そのときの `job.process_ids()` に残っていたのは `conhost.exe` だけで、失敗の直後に Restart Manager（`RmGetList`）で `workers.log` を持つプロセスを問うと 0 件だった。`WorkerPool` を 1 つ作って `close`・`job.close()`・`log.close()` の直後に消すと、worker のコマンドが venv の `python.exe` では 6 回とも最初の削除が失敗し（約 3 ms 後に消えた）、ベースのインタープリタ（`sys._base_executable`）を直接使うと 6 回とも一度で消えた。`job.close()` を削除の後に回しても結果は同じ。exe と Linux の venv にはランチャーが無いので、アプリ本体の後片付けは直さない（Linux の venv の `python` はシンボリックリンク、exe の worker は exe 自身の `--worker`）。直した後、手元で `tests/e2e/test_expression_flags.py` が通った。
- E2E の `expect` の既定の待ちは 20 秒（Playwright の既定は 5 秒）。`tests/e2e/conftest.py` の autouse の fixture `expect_timeout` が、E2E のテストごとに `expect.set_options(timeout=EXPECT_TIMEOUT_MS)` にし、テストの後に既定へ戻す（2026-12-12 決定・実装。Issue #645）。テストが自分で `timeout=` を渡したところはそのまま。仕組みが効くことは `tests/e2e/test_expect_timeout.py` で確かめる（6 秒後に足す要素を、`timeout=` の無い `expect` が待てる。fixture を外すと 5 秒で落ちる）。
  - 直したのはテストの側：原因は本体の不具合でも、テスト同士で共有しているものでもなく、ワーカーの処理を続けて待つ画面の変化が、手元の並列の負荷の下で 5 秒を超えたこと。
  - 原因でなかったもの：テストごとのものは xdist のプロセスの間で共有していない。サーバーの出力のディレクトリ・列のキャッシュ（`tmp_path / "cache"`）・検索の履歴（`tmp_path / "history"`）・結合する表は各テストの `tmp_path` の下、設定は `SettingsStore` のメモリの中、ポートは開いたままのソケットを渡す（`browsable_socket`）。落ちたのはどれも `expect` の 5 秒の待ち切れ（`Locator expected ...`、`with timeout 5000ms`）で、ほかの誤りは無かった。
  - 確かめたこと（2026-12-12、main a5d1a20、手元の Windows 11 Pro、論理 CPU 12、headless の Chrome。同じ PC でほかの作業のテストも動いていた）：Issue の条件（`test_draw_file.py` と `test_join_dialog.py` の 21 件を `-n 2`）を 7 回流すと、3 回（1 回 138〜170 秒の、負荷の高い回）で `test_the_first_plot_of_a_file_holds_its_filter_conditions` が `expect(#empty).to_be_hidden()` で落ちた（負荷の低い 87〜91 秒の回は通った）。その trace では、ファイルで開いたサーバーのページが、3 枚のカードの要約（`/api/summary`）を 1 つずつ待ち（要約は `Source` の `_summary_lock` の下で 1 件ずつ。プールに新しい処理を渡すと動いている処理を止めるため。`goto` から x が 0.85 秒、color が 2.3 秒、label が 3.3 秒で終わった）、続けて label の候補の検索（`/api/filter-levels`、1.6 秒）を待ってから、`goto` の 6.6 秒後に初めての `/api/plot` を送った。どの処理も新しいワーカーのプロセス（プールの待機のプロセス。渡すたびに次の待機を起こす）で動き、列の変換も挟む。`test_draw_file.py`・`test_join_dialog.py`・`test_flag_columns.py`・`test_expression_flags.py` の 32 件を `-n 6` で流すと 2 回とも 13〜14 件が落ち、待ち切れたのは列の一覧の初めの表示、ドライラン（`/api/join/check`）の結果、ファイルの初めの描画だった。
  - 直した後（2026-12-12、同じ PC）：Issue の条件を 5 回続けて流し、5 回とも 21 件が通った（80〜87 秒）。上の 32 件の `-n 6` は 2 回とも全件が通り（91・100 秒）、その間に fixture だけを既定の 5 秒に戻して流すと 5 件が落ちた。
  - 本体を直さない理由：遅いだけで、画面は最後には正しい状態になる。サーバーを 1 つ立てると 7 つのプールが待機のワーカーを 1 つずつ起こし（`DIRS`）、テストは 1 件で 2 つのサーバーを立てることもあり、並列ではそれが Chrome と同時に動く。続けて待つ処理を短くするのは性能の変更で、この Issue の外。
  - 待ちを一つずつ延ばさない理由：5 秒を超えたのは 1 か所ではなく、ワーカーの処理の後のどの `expect` でも起きうる（上の `-n 6` で 3 種類）。延ばすのは通るまでの上限だけで、通るテストは遅くならない（落ちるテストが落ちるまでの時間だけが延びる）。
  - 20 秒にした理由：`-n 2` で見た一番長い待ち（6.6 秒）の約 3 倍。ページの操作と `wait_for_function` の既定（30 秒）より短い。
  - テストの後に既定へ戻す理由：`expect` の既定はプロセス全体で 1 つなので、同じ実行の JS テスト（`tests/js`）には 5 秒のまま効かせる。
- ページを再読み込みした後は、列の一覧の行が出る（`expect(page.locator("#columns .column").first).to_be_visible()`）のを待ってから列の検索欄を操作する（`test_search_history.py` の `reload_bound`。2026-12-02。Issue #434 の PR の CI で `test_search_history.py::test_placing_a_found_column_keeps_its_keyword` が 3 回続けて落ちた）。`app.js` は先頭で `await fetch("/api/initial-draw")` してから検索欄に履歴などのハンドラを付けるので、`page.reload()` が返る（load イベント）時点では付いていないことがある。そこで `focus()` すると、focus のハンドラが無いので履歴の `GET /api/search-history` が出ず、一覧が出ない。CI の失敗のトレースでは、`reload` の完了の 5ms 後に `focus`、その後に最初の `/api/columns` が出ていた。`/api/initial-draw` を 700ms 遅らせると、待たないテストは履歴が 0 件、列を待つテストは 1 件になり、手元で再現した。
- E2E の時間（2026-11-12、手元の Windows 11、全 161 件）：固定の待ちを上のように変える前は 1025 秒（テストの本体 847 秒のうち `wait_for_timeout` が 444 秒。`wait_idle` の 400ms が 528 回で 211 秒、`settle` が 110 秒、ダブルクリックの前が約 75 秒）。変えた後は 673〜678 秒（2 回とも全件成功）。CI（ubuntu-latest）では変える前が 1178〜1336 秒だった。

##### awesome-datatable の大規模用の部品（2026-12-07 決定・実装。Issue #543。計画 #532 の 4-0）

ddviz は awesome-datatable の大規模用の部品（パッケージ `awesome_datatable_large`。数千万〜1 億行・数万〜10 万列の Parquet を縦横のスクロールで見せる表）に依存する。部品は polars を import しない部分（`awesome_datatable_large` の `__init__`・`messages`・`assets`。JS・CSS は `STATIC_DIR` の下）と、polars で読み出す部分（`awesome_datatable_large.reader` の `LargeTableReader`。今の htmx の表の `awesome_datatable` を import し、それが polars と Jinja2 を読む）に分かれている。

| ddviz のパッケージ | import してよい | import してはいけない |
| --- | --- | --- |
| `compute`（子だけ） | `awesome_datatable_large`、`awesome_datatable_large.reader`（とその下） | `awesome_datatable`（とその下） |
| `server`・`shared`・`workers`・`desktop`（`workers` の `worker` も） | `awesome_datatable_large` と、`reader` 以外のその下（`messages`・`assets`） | `awesome_datatable_large.reader`（とその下）、`awesome_datatable`（とその下） |

- 理由：UI のプロセスは polars を import しない（「プロセス構成」）。`reader` と `awesome_datatable` は polars を読むので、読み出しは子プロセスで動かす（ユーザー判断）。`compute` も `awesome_datatable` を直接 import しない：部品を通して使い、今の htmx の表の API に ddviz が直接依存する形を作らない。
- 検査は `tests/test_layers.py`（`_forbidden_imports`）。AST で関数の中の import も調べ、`import awesome_datatable_large.reader`、`from awesome_datatable_large.reader import ...`、`from awesome_datatable_large import reader` のどれも `reader` の import と見なす（`from a import b` は `a` と `a.b` の両方の import として数える）。`worker` は `workers` と同じ規則で調べる。
- `test_ui_process_does_not_import_polars` は、新しいインタプリタで import するモジュールに `awesome_datatable_large` を含める。理由：UI のプロセスが部品を使う前から、ddviz の側でも polars が読まれないことを守る。
- 依存の固定：`pyproject.toml` の `[tool.uv.sources]` で git source の `rev` をタグに固定する（2026-12-07 は `v0.2.0`（コミット `76c414e4f7793a23428799655617ba63577b7ca4`）、2026-12-10 に `v0.2.1` に上げた。Issue #577。列の索引の `setShown`・`describe`・`data-column` を Viewer が使った。2026-12-11 に `v0.2.2` に上げた。Issue #631。写しの `copy_mode`・`copy_state`）（polars-helpers と同じ形）。awesome-datatable の依存は `jinja2>=3.1.6`・`polars>=1.44.2` で、ddviz の `polars==2.1.0` と両立し、足したときに新しく入ったのは `jinja2` 3.1.6 と `markupsafe` 3.0.4 だけ（ほかの版は変わらなかった）。
- 上げ方：`rev` を新しいタグに書き換えてから `uv lock --upgrade-package awesome-datatable`。
- exe への入れ方は「リリースの exe」。

###### 大規模用の部品の並べ替えた順の写し（2026-12-10 決定・実装。Issue #577。2026-12-11 に v0.2.2 の `copy_mode` に替えた：Issue #631）

awesome-datatable v0.2.1 の `LargeTableReader` は、作ると表全体の写し（全列を小さな行グループで書き直したもの。キャッシュのフォルダの `*.copy.parquet`）を裏で作り始める。v0.2.0 には無かった。v0.2.2 で、写しを作る時期を引数 `copy_mode` で選べるようになった（`"background"`（既定。作ったときに裏で作り始める）・`"on_sort"`（最初の並べ替えた読み出しで作る）・`"never"`（作らず、同じフォルダにあっても読まない））。写しの状態は `copy_state()` と `ReadResponse.copy_state` で分かる。

- 表を読む読み手（`ddviz.compute.tasks.largetable`）は `copy_mode="never"` で作る。写しの無い並べ替えた読み出しは表そのものを読む。ddviz の表の写し（写しを作るためだけの読み手が `copy_mode="background"` で作った）は 2026-12-13 にやめた（「表の写し」。Issue #669）。
- それまで（2026-12-10 から 12-11）は、写しを作り始める部品の `_start_copy` を何もしないものに置き換えた子クラス（`ddcommon.compute.largetable.reader_without_copy`）で止めていた（作った後すぐ `close()` を呼ぶやり方は、小さな表では `close()` より前に写しを書き終えることがあり、CI でまれに落ちたのでやめた：Issue #623）。v0.2.2 で部品の引数で止められるようになったので、子クラスとそのモジュールは消した（Issue #631）。理由：部品の中の名前（`_start_copy`）に頼らずに済む。
- 確かめ方： `tests/server/test_table_resident.py` の `test_the_tables_read_the_input_and_make_no_copy_of_it`（全行の表と範囲選択の表を読み、列のキャッシュに `*.copy.parquet` が無いことを見る。2026-12-13 に、写しをやめて消した `tests/compute/test_large_table_task.py` の `test_a_read_without_a_copy_writes_none` から替えた。Issue #669）。`"never"` の読み手は裏のスレッドを始めないので、前の子クラスのときのように裏のスレッドの終わりを待つ必要は無い。

##### 共有部分のパッケージ（2026-12-06 ユーザー判断・決定。Issue #533。移動は #532 の 5-1。2026-12-12 に Viewer を消した：Issue #636。2026-12-12 に ddviz にまとめ直した：Issue #649）

アプリの土台を、ddviz のパッケージと分けて `ddcommon` に置く。Parquet の軽い Viewer を ddviz と別のアプリとして同じリポジトリから出すために分けた（計画は #532。パッケージの移動は 2026-12-07。Issue #549。下の「移動の実装」）。Viewer は 2026-12-12 に消した（下の「Viewer の削除」）。同じ日に `ddcommon` を ddviz にまとめ直した（下の「ddviz へのまとめ直し」）。この節の下の表と項は、`ddcommon` があったときの経緯として残す。今の置き場所は「パッケージ構成」。

- Viewer の削除（2026-12-11 ユーザー判断。2026-12-12 実装。Issue #636。計画 #628 の 4）：Viewer の機能を ddviz に移し終えたので（#629〜#635）、Viewer のパッケージと exe、そのテスト（単体・JS・E2E）、Viewer の仕様の文書を消した。0.x で後方互換は要らない。
  - Viewer の仕様のうち ddviz に移した機能の決定は、それぞれの Issue でこの文書に書いた：表の写し（「表の写し」、計測は「表の写しの読み出し」。Issue #631。2026-12-13 にやめた：Issue #669）、列の置き換え（「列の置き換え」。Issue #632）、式の行のフィルタ（「式のカード」。Issue #633）、保存（「表全体の保存」。Issue #634）。
  - `.parquet` との関連付け（Issue #553）は ddviz に移さず、廃止した（ユーザー判断）。複数のファイルを引数で渡したときは、今の ddviz のとおり縦につないで 1 つの表にする。Viewer の「残りの引数を別々の窓で開く」は引き継がない（ユーザー判断）。
  - Viewer で関連付けを有効にしていた人のレジストリは、アプリでは消さない。README に、Windows の設定の「既定のアプリ」で変える方法を書いた。
  - OS のダークモードへの追従（Issue #575）は移さない。ddviz の表はライトに固定している（`index.html` の `data-dt-theme="light"`）ので、表だけが暗くなることは無い。
  - `ddcommon` は残す（ddviz だけが使う）。`ddcommon` を ddviz にまとめ直すかは別に決める。Viewer のために設けた引数（`RunLog` の `keep` と `marker`、下の「RunLog の引数」）は、ddviz の値（`keep=None`・`marker=True`）しか渡されなくなったが、そのまま残す（まとめ直すときに決める）。→ #649 でまとめ直し、引数も消した（下の「ddviz へのまとめ直し」）。
  - 配布物は `ddviz.exe` だけになった（「リリースの exe」）。
- ddviz へのまとめ直し（2026-12-12 ユーザー判断・実装。Issue #649）：`ddcommon` を ddviz の同じ名前のサブパッケージに `git mv` で移し、`ddcommon` を消した。0.x なので、互換のための別名や再エクスポートは置かない。
  - 方式：A（`ddcommon` を ddviz にまとめ直す）をとった。B（`ddcommon` を残して引数だけ消す）はとらない。理由：`ddcommon` は 2 つのアプリで共有するために分けたパッケージで、Viewer を ddviz にまとめた（#628）ので分けておく理由が無い。残すと、名前と中身が合わないパッケージと、`tests/test_layers.py` のパッケージをまたぐ境界の確かめが残る。
  - 移し先：`desktop`・`shared`・`workers` の全モジュール、`server/auth.py`、`compute/joinkeys.py` は ddviz の同じ名前のサブパッケージに同じファイル名で移した（名前はぶつからなかった）。名前がぶつかるものは次のとおり。
    - `ddcommon/compute/flagexpr.py` は新しい `ddviz/compute/polarsexpr.py` にした。ddviz の `compute/flagexpr.py` にまとめない理由は「パッケージ構成」の `compute` の中の分け方。
    - `ddcommon/compute/temporal.py` の `temporal_kind` は ddviz の `compute/temporal.py` に入れた。理由：どちらも日時の型を扱うモジュールで、役割が同じ。
    - `ddcommon/static/` の `caption.js`・`titlebar.css` は `ddviz/static/common/` に移した。ddviz の `static/titlebar.css` とは別のファイルのまま。`/common` の URL、ページの `<link>`・`<script>`、CSS を読む順は変えていない。
    - `ddcommon/server/static.py`（`mount_common`）は消した。`ddviz.server.app._mount_static` が `/common` を直に mount する。
  - Viewer のために設けた引数を消した：`RunLog` の `keep`（古いログを消す `_remove_old_logs` も消した。ログはすべて残る）と `marker`（「実行中」の目印をいつも置く）、`CaptionColors` の `dark`（`DWMWA_USE_IMMERSIVE_DARK_MODE` にはいつも 0 を渡す。ボタンの記号はライトの段のまま）。ddviz が渡していた値と同じなので、振る舞いは変わらない。
  - テスト：`tests/ddcommon/<サブパッケージ>/` を `tests/<サブパッケージ>/` に移した。`tests/test_layers.py` はパッケージの間の向き（`PACKAGES`）を消し、`ddviz` のサブパッケージの向き（`ALLOWED`）だけを確かめる。`ddcommon` をまたぐ例は、同じ種類の違反（下の層が上の層を import する、`import` 文の形、子の入口の例外がほかのモジュールに効かない）を ddviz の中で起こす例に書き直した。
  - ビルド：`pyproject.toml` の `packages` は `src/ddviz` だけにした。`packaging/ddviz.spec` の `ddcommon/static` の `datas` を消した（`ddviz/static` と一緒に入る）。`packaging/smoke.py` の `check_static_assets` は `src/ddviz/static/common` と `_internal\ddviz\static\common` を比べる。`.github/workflows/exe.yml` の paths から `src/ddcommon/desktop/**` を外した。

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
- 移動で exe の中身が変わらないことの確かめ方（2026-12-07 決定）：移動の前（`origin/main`）と後で `packaging/build.py` と `packaging/smoke.py` を動かし、`dist\ddviz` の下の全ファイルの相対パスの一覧と、`build\bundled-files.json`（同梱したファイルの元のパスの一覧）を比べる。理由：Python のモジュールは exe の中の PYZ に入るのでファイルの一覧には出ず、`bundled-files.json` が PYZ の中のモジュールの元のパスを持つ。
  - 確かめたこと（2026-12-07。Windows 11 の手元で、同じ worktree の `origin/main`（a9db86d）と移動の後のそれぞれで `uv run --frozen --group build packaging/build.py` と `uv run --frozen packaging/smoke.py`）：両方でビルドと smoke test が終了コード 0。`dist\ddviz` のファイルは両方 1062 個で、一覧が同じ。`bundled-files.json` は 2940 件と 2946 件で、14 モジュールを `src/ddcommon/<sub>/<name>.py` に読み替えると、差は後だけにある `src/ddcommon/__init__.py`・`src/ddcommon/{desktop,server,workers,shared}/__init__.py`・`src/ddviz/desktop/appdir.py` の 6 件だけ。

配布物（Python のパッケージ）は 1 つのまま（2026-12-06 決定。2026-12-07 に変えた：Issue #549）：

- `pyproject.toml` は 1 つで、`[project] name = "ddviz"` のまま。`[tool.hatch.build.targets.wheel] packages` は `src/ddviz` だけ（2026-12-07 から 12-12 までは `src/ddcommon` も並べた：Issue #549・#649。Viewer のパッケージは 2026-12-12 に外した：Issue #636）。
- 版は `VERSION` の 1 か所のまま（「版」）。
- 理由：同じ zip で同じ版を出すので、uv の workspace に分けると lock と版の管理が増えるだけ。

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

#### README と文書の書き方（2026-12-03 決定）

- README、`docs/`、agent 向けの文書（`AGENTS.md`、`.agents/docs/`）の書き方は `.agents/docs/common/docs.md` に書く。`AGENTS.md` には、いつ読むかを添えたリンクだけを置く（「Docs」の節）。
  - root の README には、何か・どう試すか（コピペで動くコマンド）・詳細はどこか（`docs/` へのリンク）だけを書く。使い方はコメント付きのコードブロックで示し、本文は箇条書きにする。
  - 理由：root の README に仕様書並みの細部を書くと、伝えたいことが埋もれる（ユーザー判断）。openai/codex（README は Quickstart と `docs/` へのリンクだけ）、biomejs/biome（AGENTS.md は全タスク共通のルールだけで、詳細は skill に分ける）、adobe/ai-repo-harness-guide（重複させずにリンクする）、astral-sh/uv（AGENTS.md が 1 行ずつの箇条書き）の書き方を参考にした。
- ddviz の README は Quickstart と `docs/` へのリンクだけにする（2026-12-03）。exe の入手と起動の細部は `docs/install.md`、ソースからの起動（`--port`）と exe の作成・配布は `docs/build.md` に分ける。README から `docs/spec/` へはリンクしない（ソースのアーカイブから外していて、リンクが切れるため。「リリースの exe」）。
- `.agents/docs/common/docs.md` には ddviz 固有の内容を書かない。理由：ほかのリポジトリにもそのままコピーして使う（ユーザー判断）。`~/.claude/CLAUDE.md` に書く案は、Claude Code 以外の agent から読めないので採らない。
- 汎用の agent 向けの文書は `.agents/docs/common/` にまとめ、ddviz 固有の文書（`.agents/docs/` の直下の `browser.md`、`e2e.md`、`js.md` など）と分ける（2026-12-05 決定。Issue #504）。`common/` の中のファイルは `common/` の外を参照せず、固有の文書から `common/` を参照する。決まりは `.agents/docs/common/README.md` に書く。
  - 理由：ファイルごとに「汎用」と宣言するより境目がはっきりし、フォルダごとほかのリポジトリにコピーできる（ユーザー判断）。`coding.md`、`commit.md`、`python.md` は中身が汎用なので `common/` に入れた。`pytest.md` は、汎用の部分を `common/pytest.md` に移し、このリポジトリで計測した `-n 2` は `AGENTS.md` の検証コマンドにだけ残した。
  - ほかのリポジトリへはフォルダごとコピーし、コピー先の各ファイルの 1 行目に出どころ（`<!-- source: <原本のリポジトリ>/.agents/docs/common/<file> @ <commit> -->`）を書く。原本には書かない。更新は原本との差分を取り、コピー先の通常のコミットにする。シンボリックリンクでは配らない。
  - シンボリックリンクにしない理由：原本の変更が各リポジトリの履歴と PR に残らない。リポジトリの外を指すリンクは、CI、ほかの clone、クラウドのエージェントで切れる。Windows では `core.symlinks` がないとテキストファイルになる。原本との違いが広がるおそれは、差分を取って更新することで受け入れる。
- テストの書き方の指針は、汎用の `.agents/docs/common/testing.md` と ddviz 固有の `.agents/docs/testing-ddviz.md` に分ける（2026-12-05 決定。Issue #504）。どの層でテストするか（Python のロジックは各パッケージのテスト、JS のロジックは `tests/js`、E2E は画面の通しの流れだけ）は `testing-ddviz.md` の 1 か所にだけ書き、`js.md` と `e2e.md` からはリンクする。
  - 理由：テストの動かし方とどの層でテストするかは書かれていたが、テストケースの選び方、期待値の出し方、時間に依存しない書き方、後片付け、バグを直す前に落ちるテストを書くこと、名前の付け方はどこにもなかった。固有の指針を既存の `python.md`・`js.md`・`browser.md` に振り分けると、指針がまた散らばるので、新しいファイルにまとめる。
- `docs/spec/` は決定の記録で、理由や確かめたことを 1 項目に詳しく書く。`.agents/docs/common/docs.md` の「1 項目 1 行」より、この文書の書き方（`AGENTS.md`）を優先する（`.agents/docs/common/docs.md` の冒頭の「リポジトリ固有の決まりが優先」）。
