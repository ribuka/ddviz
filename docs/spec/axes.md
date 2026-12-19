# 軸
カテゴリの軸の水準の上限、自動範囲、軸の設定・目盛り・対数・反転・余白・目盛りラベルのドラッグと、その計測をまとめる。

### カテゴリの軸の水準の上限と目盛りの間引き（2026-11-07 ユーザー判断。2026-11-08 実装。Issue #102。計測は「カテゴリの軸の水準数」）

X / Y のカテゴリの軸の水準の上限を Color などの上限から分け、既定を 100 万にした。あわせて、カテゴリの軸の目盛りを読める間隔に間引く。それまでは X / Y にも `plot.max_levels`（既定 100）が掛かり、420 水準の `month` を X に置けなかった。

上限：

- 設定 `plot.max_axis_levels`（`config/settings.toml`、既定 1,000,000）。カテゴリとして扱う X / Y の列だけに掛ける。正の整数でなければ（0 以下、小数、文字列、真偽値）、`plot.max_levels` と同じく起動で断る。子プロセスには `ScatterSpec.max_axis_levels` で渡す。
- `plot.max_levels`（既定 100）は Color、Symbol、Facet column、Facet row、Wrap だけに掛ける。値も意味も変えない。理由：系列ごとに画像の層を作り（1,000 水準で約 3.3 秒）、パネルごとに DOM が増える（1,000 パネルで 207 万ノード、newPlot 19 秒）。X / Y の帯は位置の数値で、系列も画像の層も増やさない。
- 適用の単位は列ごとの水準数で、描く欠損の水準も 1 つに数える（今までの規則のまま）。上限ちょうどは描け、上限 + 1 で断る。
- 同じ列を X / Y と Color などの両方に置けば、その列が持つすべての役割の上限を満たす必要がある（`ddviz.compute.foundlevels.check_levels`。列ごとに、置かれた役割の上限を 1 つずつ確かめる）。例：420 水準の列を X と Color に置くと、Color の上限 100 で断る。
- 2026-11-17 から、フィルタがあるときは X / Y のカテゴリの列の水準と上限もフィルタ後の行から数える（「フィルタへの追従の洗い出し」）。以下はそれまでの規則。
- 水準の計算規則（フィルタの前の全行から数える、欠損、自然順）は変えない。水準がフィルタで減らないので、エラーの案内から「フィルタで水準を絞る」をやめ、列ごとに掛かった上限を出す。2026-11-13 から、設定`Keep levels filtered out in the legend`がオフ（既定）のカテゴリの Color だけは、フィルタ後の行から数え、超えたら「Color の水準がフィルタの後も上限の 100 個を超えるため描けない（<列名>）。フィルタで水準を絞るか、別の列を使う」を出す（Issue #124）。フィルタ前の判定のエラー文は変えない。
- 既定を 100 万にした理由（撤廃しなかった理由）：100 万水準（100 万行がすべて別の値。ID の列）はワーカーで点が約 8 秒・ピーク RSS 0.96GiB、箱ひげ図が約 24 秒・1.8GiB で描けた。100 万を超える範囲は測っていない。水準の自然順の並べ替え（`natural_key`。水準ごとの Python）は水準数に比例し、1 億行の ID 列のような列では 10 分を超える計算やワーカーのメモリ超過になりうるので、上限ですぐに断る。
- 比べた案：上限 100 の維持（`month` のような実用の列が描けず、フィルタでも回避できない）、撤廃（100 万を超える列への守りが無くなる）。

目盛りの間引き（`static/js/bandticks.js`）：

- 理由：それまではサーバーが全水準を `tickvals` / `ticktext` で plotly に渡しており、`Plotly.newPlot` が水準数のほぼ 2 乗で重くなった（Chrome、1200 × 900 で 100 水準 93ms、420 水準 1.2 秒、1,000 水準 6.7 秒、10,000 水準は 120 秒で描き終わらない）。しかも 100 水準以上ではラベルがすべて「…」になって読めず、ズームしても作り直されなかった。
- 表示範囲に入る水準のうち、`step` 個おき（水準の番号が `step` の倍数）の水準にだけ目盛りとラベルを付ける。帯と点はすべて描き、間引いた水準の名前はホバーで分かる。
  - X：`step` は、出すラベルのうち一番広いもの（幅は 120px まで。帯がそれより広ければ帯の幅まで）に 6px の間を足した幅が、`step` 本の帯に収まる最小の数。ラベルは `step` 本の帯の幅 − 6px に収まるよう「…」で切る。広い `step` は別の水準を出すので、収まるまで `step` を広げ直す（出す候補だけを測るので、水準数によらない）。
  - Y：`step` は、ラベル 1 行（16px）が `step` 本の帯に収まる最小の数。ラベルは左の余白（50 − 6px）に収まるよう切る（今までどおり。`1990-01` のような 7 文字でも「199…」になる）。左の余白が数値の Y の目盛りで広がっても、44px のまま（「Y 軸の目盛りに合わせた左余白」）。2026-12-05 から、左余白の幅を手で決めたときは、その余白から 6px を引いた幅で切る（「目盛りラベルの領域のドラッグ」）。
  - 文字の幅は canvas の `measureText` で plotly と同じフォント（12px `"Open Sans", verdana, arial, sans-serif`）を測り、1.1 倍する。
  - 「…」で切ったラベルの全文は、ラベルの上のツールチップに出す（2026-12-05。Issue #494。「最悪のデータでの表示」の「カテゴリの軸の目盛り」）。
- ズーム・パンのたびに（`plotly_relayout`）、ページが表示範囲から目盛りを作り直す（`bandTickUpdate`。表示範囲の集約の結果を待たない）。拡大して帯 1 本ずつにラベルが収まれば、表示範囲のすべての水準名を出す。図を描く（`newPlot`、`react`）ときは、その範囲で作る（`withBandTicks`）。同じ図の結果どうしの比較（`figureKey`）は、範囲と同じく目盛りを除いて比べ、目盛りの差は範囲と一緒に `relayout` する。
- サーバーの図は、カテゴリの軸に空の `tickvals` / `ticktext` を返し、水準は meta の `axis_levels` だけで渡す（応答が水準の名前を 2 度持たない）。X が空のときの 1 つの帯（系列ごとの箱の名前）は、今までどおりサーバーが目盛りを作る。
- 目盛りの本数は描画領域の大きさで決まる数十本で、水準数によらない（1200 × 900 の X で 24〜28 本）。

確かめたこと（2026-11-08）：

- 単体テスト：上限の直前・ちょうど・直後（X、Y）、共用列（X と Color のどちらの上限でも断る）、非軸の上限 100 と軸の既定 100 万、設定の読込と検証、420 水準の箱ひげ図、100 万水準の帯の範囲（`tests/compute/test_aggregate.py`、`tests/compute/test_boxes.py`、`tests/compute/test_bands.py`、`tests/server/test_settings.py`、`tests/server/test_figure.py`、`tests/server/test_app.py`）。
- E2E（`tests/e2e/test_axis_levels.py`）：420 水準の X と Y、10,000 水準の X で、目盛りが等間隔に間引かれ、隣と重ならず、X のラベルが水準の名前そのものであること。帯 10〜19 にズームすると 10 本すべてに名前が出ること。420 水準の列を X と Color に置くと Color の上限で断ること。長い水準・空文字列・`<b>` の水準の目盛り。
  - 2026-11-13（Issue #154）：目盛りの間引き（`bandTicks`）・`fitText`・`levelText`・`plotlyText` は `tests/js/test_bandticks.py` へ移した（Y の 420 水準、10,000 水準、最悪の水準）。E2E には X の 420 水準だけを残す。Color の上限の文言は `tests/server/test_app.py` で確かめる。
- ブラウザでの描画時間（Chrome、10,000〜100 万水準の点と箱ひげ図）は「カテゴリの軸の水準数」の計測の表。

### 自動範囲から除外する行（2026-12-05 決定・実装。Issue #493。計測は下の表）

Box Select で囲んだ外れ値の行に印を付け、その行を連続軸の自動範囲・数値の Color の色のスケール・数値の区間の計算からだけ外す。点の描画と統計はそのまま残す。理由：外れ値があると自動範囲（「フィルタ後の軸範囲と軸範囲の固定」）がその値まで広がり、残りの点がパネルの一部に押し込められる。ローカルフィルタで外すと点そのものが消え、箱ひげ図・平滑線・ヒストグラム・範囲選択の表の件数からも外れてしまう。

- 印（除外の列）：範囲選択のフラグ（「範囲選択のフラグ」。`SelectionFlag`）の列 `range_excluded`。除外する行の値は `excluded`、ほかの行（ベースの値）は `included`。定数は `ddviz.shared.scatter` の `RANGE_EXCLUDED`・`RANGE_EXCLUDED_LABEL`・`RANGE_INCLUDED_LABEL` で、ページの `static/js/rangeexclude.js` に写す（`tests/js/test_mirrored_constants.py`）。
  - 普通の範囲選択のフラグなので、列リストに旗の印付きで出て、Color・フィルタ・保存に使え、描画設定のファイルに残り、`Delete flag` で消せる。理由：塗り重ね・消しゴム・保存・部品のキャッシュがそのまま使え、Color に置いて外した行を確かめられる。
  - データセット（`Source`）に 1 つで、同じデータのどのグラフにも効く（外れ値は行の性質。効かせるかは有効・無効で選ぶ）。グラフごとの列や列名の指定は持たない。
  - 行ごと：値が `excluded` の行は、すべての軸と色の範囲から外れる（軸ごとには選ばない。理由：軸ごとにすると状態と画面がかなり複雑になる。Y だけの外れ値の行が X の範囲からも外れるのは受け入れる）。`excluded` 以外の値の行（ダイアログで別の値を塗り重ねた行も）は範囲に入る。
  - `range_excluded` という名前の、範囲選択のフラグでない列（条件や式のフラグ）は除外の列ではない（`Source.range_excluded` が None）。
- 入口：どちらも今の Box Select の選択（`Results.layer`）を使い、新しい API は作らず `POST /api/flags/selection` で作る・塗り重ねる。ダイアログは出さない（除外は決まった 1 つの列で、名前や値を選ぶ場面が無い）。
  | 入口 | 項目 | 送る本文 |
  | --- | --- | --- |
  | 表の帯の ⋮ メニュー（`selectionmenu.js`）。`Create flag from selection…` の下 | `Exclude selection from auto range` | `{"label": "excluded", "base": "included", "name": "range_excluded"}` |
  | 同上。その下 | `Include selection in auto range` | `{"label": "included", "base": null, "name": "range_excluded"}` |
  - 2026-12-05 から 2026-12-11 までは、同じ 2 項目を図の右クリックのメニュー（`plotmenu.js`）に置き、範囲選択の表の見出しに Exclude と同じボタン `.table-exclude`（文字 `Ex`）を置いていた。2026-12-12 に ⋮ メニューにまとめた（ユーザー判断。Issue #662）。
  - Exclude は列が無ければ作り、あれば `excluded` を塗り重ねる。Include は `included` を塗り重ねる（消しゴム）。すべてやめるのは `Delete flag`。
  - 使えないときは無効にし、理由を `title` に出す（`rangeexclude.js` の `exclusionBlocked`）。理由は範囲選択のフラグと同じ `selectionFlagBlocked` で、Include はさらに、列リストの最後の `/api/columns` の `flags` に除外の列が `kind: "selection"` で無ければ `No rows are excluded from the automatic ranges`（`、` で続ける）。メニューの項目は開くときに求める。全行の表では 2 項目とも`No selection`だけ。
  - 返事を待つ間は範囲選択のフラグと同じく変換中の覆い。成功：消した名前の覚えから除き、列リストを読み直し、トースト（Exclude は `Excluded the selected rows from the automatic ranges`、Include は `Returned the selected rows to the automatic ranges`）、フィルタ欄にカードがあれば要約を読み直す。図を描いていて除外が有効か、設定が除外の列を参照していれば `replot()`（設定は変わらないので undo の段は増えない。選択は消える）。断り（400・409）はフッタのエラーに `detail`。
  - 範囲選択のフラグのダイアログ（`Create flag from selection…`）で名前 `range_excluded` を作る・塗り重ねたときも、除外が有効なら同じく `replot()`（`app.js` の `flagPainted` を Exclude・Include と共有する。Codex のレビュー（PR #500）の指摘）。
  - `Delete flag`：設定が参照していなければ、消して除外が効かなくなったときにフィルタの変更と同じ経路で集約し直す（`followExclusion`）。参照していれば今の適用の描き直しに任せる。作成・塗り重ね・削除は undo の段にしない。
- 有効・無効：窓のアプリメニューの `Data → Exclude flagged rows from auto range`（「アプリメニュー」）。既定は有効。状態はページの中だけ（`app.js` の `rangeExcludeOn`。`window.ddvizRangeExclude()` で読み、`window.ddvizToggleRangeExclude()` で切り替える）で、再読み込み・`New` で有効に戻り、設定ファイル・Preferences・描画設定のファイル・undo の段にはしない（錠前のボタンと同じ。既定が有効なので開き直しで戻っても困らない）。`--port` のブラウザにはタイトルバーが無いので常に有効（外した点は手でズームアウトすれば囲める）。
  - 効いている除外 ＝ 有効 かつ 列リストの最後の `flags` に除外の列が `kind: "selection"` である（`excluding`）。切り替えで変われば、図を描いていればすぐに `applyFilters` の経路で集約し直す（固定 OFF で手動の軸の無いときは全体図、手動の軸か固定 ON の軸は範囲を保つ。「フィルタ後の軸範囲と軸範囲の固定」の状態遷移の「フィルタ変更」の行と同じ）。変わらなければ何も送らない。
  - 外した点を戻すには、無効にして点を範囲に入れ、囲んで `Include selection in auto range` を押し、有効に戻す。
- サーバー：`PlotRequest`・`SizeRequest`（`ViewRequest` も）の `range_exclude: StrictBool = True`。ページは有効・無効を送る。true で `Source` に除外の列の範囲選択のフラグがあれば、その列を変換し（`api_plot._exclusion`）、spec の `range_exclude` に列名を、`files` に部品を入れる（`derive.excluded_spec`）。無いか false なら None。結果の manifest（`PlotManifest.range_exclude`）と図の meta（`range_exclude`）は、その結果の範囲が除外を使ったか（bool）。
- 範囲の行（`ddviz.compute.plotscan.row_sets`）：ローカルフィルタの条件に加え `pl.col(range_exclude) != "excluded"`（`plotscan.range_kept`。除外の列は null を作らない）。有効値が無い軸・色のスケール・区間は、範囲の行 → フィルタの行 → 全行の順に求める（`plotscan.fallback_ranges`、`foundcolor.first_found`。理由：フィルタで絞った中の外れ値を外しすぎたときに、絞る前の範囲まで飛ばない。最悪の場合走査が 1 回増えるが、まれ）。その次は今どおり `(0, 1)` や `NoPositiveValuesError`。
  - 範囲の行を使う：連続軸の自動範囲（`plotscan.range_query`・`foundranges.log_axes` の正の値の最小・最大・`linear_auto`・`log_auto`）、数値の Color の色のスケール（`foundcolor.found_color_scale`・`color_scale`）、数値の区間（`foundcolor.found_cuts`・`role_cuts`）。これらに続く平滑線のビンの範囲とヒストグラムのビン（`x_auto` を使う）は自動範囲に追従する。統計の参照線の表示の自動範囲（`x_shown_auto`）は、除外を反映した `x_auto` の上に #492 の式で求める。
  - フィルタの行のまま：点・線・箱ひげ図・平滑線・ヒストグラム・統計の参照線の集約、水準（カテゴリの軸・Color・Symbol などの水準と帯）、範囲選択の行と表、データの保存、ホバー、`log_axes` の「正でない値がある」の判定（描かない値の知らせなので、描く行で判定する）。理由：水準と統計は描く行の性質。外れ値で std が大きく参照線が遠いときは表示の自動範囲が線まで広がるが、線を外せば戻るので受け入れる。
  - 「フィルタが無ければ levels の段の全行の範囲を使い回す」（`linear_auto`、`found.py` の `ranges` の段、`foundcolor` の全体図の分岐）は、フィルタも除外も無いとき（`row_sets(spec) == ["every"]`）だけ。
- 使い回し（`ddviz.server.derive`）：同じフィルタで全体図や最新の View の自動範囲・色のスケール・区間を使い回すところ（`resized_spec` の `auto`、`_own_scale`、`_own_cuts`、`unchanged`）は、フィルタと除外の列とその部品のパス（`range_rows`）が同じときだけ使い回す。塗り重ねで部品のキーが変わるので、塗り重ねの前の結果の範囲は使わない。除外の違う同じフィルタの View は、平滑線・ヒストグラムのビンが別の自動範囲になるため、パネルの箱ひげ図・平滑線・ヒストグラム・統計も求め直させる（`_view` の `same_rows`）。水準の使い回し（`_drawn_axis_levels` と `known` の `filter_levels`）はフィルタだけで比べる。
- ページ：最後に描いた結果の自動範囲を使い回す判定（`knownAuto` の `autoMeta`、`showWhole`・`showOverview`・`onRelayout`・`setFrozen`・`resumeShown`・`viewFailed`・描画後の条件の確認、範囲選択の表の引き継ぎ `boxselection.js`）は、フィルタだけでなく効いている除外も比べる（`rangeexclude.js` の `rowsKey`・`resultRowsKey`）。凡例の空の水準（`overviewOf`）は水準なのでフィルタだけで比べる。
- スコープ外：軸ごとの除外、外れ値の自動検出、`--port` での切り替え、除外した点を範囲の外で描く・数を知らせる表示（範囲の外の点は今のズームと同じく描かない）、カテゴリの軸の水準や帯の追従。
- 確かめたこと（2026-12-05）：
  - `tests/compute/test_range_exclude.py`：y = 0〜10 の 100 行と y = 1000 の 1 行で、除外すると `y_auto` が `padded(0, 10)`（対数は `padded_log_range(1, 10)`、Datetime はミリ秒の 100 時間）、None なら 1000 を含む今の値（フィルタなし・ありの両方）。除外ありの結果の bins は、同じ範囲を View で与えた除外なしの結果と同じ。グラデーションの範囲と区間の Color・Symbol の区切りが除外した行を除いた値から求めたものに一致（View で求め直しても同じ）。フィルタの行をすべて除外するとフィルタの行の範囲、全行を除外すると全行の範囲、除外した行にだけ負の値がある対数の軸で `nonpositive` は除外なしと同じ。
  - `tests/compute/test_aggregate.py`：フィルタも除外も無い全体図は `found_ranges` を呼ばず `ranges` の段も無い、除外ありは範囲の行で 1 回呼ぶ。
  - `tests/server/test_range_exclusion_requests.py`（`/api/plot` の meta：列が無いとき・あるとき true／false、同じ名前の条件のフラグ。同じ行の全体図は同じ結果、`range_exclude` を変えた全体図・View と、塗り重ね・Include の後は前の範囲を使わない）、`tests/server/test_derive.py`（`resized_spec` の `exclude` で部品が違えば `View.x_auto` が None、同じなら使い回す、`unchanged`）。
  - `tests/js/test_rangeexclude.py`（本文、使えない理由、表のボタンの並び・無効と `title`、メニューの 2 項目の並びと無効、`rowsKey`）、`tests/e2e/test_range_exclusion.py`（外れ値を囲んで `Ex` で `/api/plot` が 1 回、y 軸が `padded(0, 9)`、ほかの 100 行は囲める。ズームアウトして Include、Reset axes で外れ値を含む範囲。もう一度除外して `Delete flag` で戻る。ダイアログで `range_excluded` を作ると `/api/plot` が 1 回で縮み、外れ値に `B` を塗り重ねると `/api/plot` が 1 回で Reset axes が外れ値を含む範囲）、`tests/e2e/test_app_menu.py`（✓ と `aria-checked`、列が無いときは集約の要求 0 件、無効で全行の範囲・有効で縮む、固定 ON で保つ、手で動かした X を保つ）。exe の窓そのものは E2E が通らないので、マージ後にユーザーが確かめる。

1 億行での計測（2026-12-05。Ryzen 5 7600X3D、polars 2.1.0）：「範囲選択のフラグ」と同じ形のデータ（x・y が -1〜1.6 の一様乱数、color 5 水準。1 列 = 1 ファイル、1 行グループ 100 万行）に、除外の列（範囲選択のフラグの部品と同じ 1 億行の String。x と y が 0〜1 の 1,479 万行が `excluded`、ほかが `included`）を足し、x × y を color で 5 系列にした全体図（1200 × 900、ホバーは x・y・color）の plot タスク（`run_plot`。集約、ホバー用の npy、PNG まで）を、除外なし（`range_exclude` が None）・除外ありで、子のプロセス（`.venv` の python）で交互に 3 回ずつ測った。時間はプロセスの起動と import を含み、メモリはプロセスツリーの RSS を 20ms ごとに見たピーク（psutil）。プロセスツリーが 9GiB を超えるか OS の空きメモリが 2.5GiB を切ったら kill する（kill は 0 回）。OS のファイルキャッシュが効いた状態（ウォームアップに 1 回ずつ流した後）。

| 全体図 | 時間 (s) | 中央値 (s) | ツリーのピーク RSS (GiB) | 中央値 (GiB) |
| --- | --- | --- | --- | --- |
| 除外なし | 4.66 / 4.63 / 4.99 | 4.66（4.63〜4.99） | 2.83 / 2.88 / 2.58 | 2.83（2.58〜2.88） |
| 除外あり | 5.66 / 5.56 / 5.57 | 5.57（5.56〜5.66） | 2.83 / 2.63 / 2.86 | 2.83（2.63〜2.86） |

- 除外ありは `ranges` の段（x と y のそれぞれを、その列と除外の列だけ読んで `!= "excluded"` で絞る走査）が増えた分だけ約 0.9 秒長い。ピークは levels と点の集約の段で決まり、除外の走査では上がらない。子の上限（8GB）に十分収まる。閾値は置かず記録だけ（今の main に同じ入口の計測が無いため）。

### 軸の設定（2026-11-05 決定・実装。Issue #74）


数値の列の軸の目盛りのラベルをダブルクリックすると、軸の設定のダイアログ（`static/js/axisdialog.js`）を開き、表示範囲、目盛りの間隔、補助目盛り、参照線を設定できる。

- 開くところ：plotly の軸のドラッグ領域（`.draglayer` の `ewdrag`・`wdrag`・`edrag` が x、`nsdrag`・`sdrag`・`ndrag` が y。目盛りのラベルの上）のダブルクリック。ただし、どのパネルのプロット領域にも入っていない位置だけ（`axisAt`）。理由：右隣のパネルの y 軸のドラッグ領域は、左のパネルのプロット領域の右端 20px に重なっていて（2026-11-05 に Chrome で確認）、そこのダブルクリック（全体図に戻す）でダイアログが開いてしまう。軸の名前はドロップ先のチップなので（「パネルが多いとき」）、図の中の軸のタイトルは無い。
  - スクロールする図では、目盛りのラベルは描画領域の左と下の帯（`sticky.js`）にあり、帯はポインターを下の図に通すので、押下の下は軸のドラッグ領域ではなくプロット領域になる。押した位置が左の帯か下の帯の中なら、帯の目盛りが並ぶパネル（左の列のパネルの行、下の行のパネルの列）の軸として開く（`StickyLabels.axisAt`。2026-11-05 のクロスレビューの指摘。横にスクロールすると、左の帯の y の目盛りのダブルクリックで開かなかった）。2 回目の押下は plotly に渡さないので、下のプロット領域のダブルクリック（全体図に戻す）にもならない。
  - Y 軸の左の余白全体（2026-11-07 ユーザー判断。2026-11-08 実装。Issue #103）：目盛りの文字の上のドラッグ領域だけでは狭く、目盛りの左へ少し寄ると図全体のメニューが開いた。Y のドロップ領域（`.zone[data-role="y"]`）の右端（含まない）から、その高さにある左端のパネルのプロット領域の左端（含まない）までの横の範囲で、各パネルのプロット領域の上端から下端（両端を含む）までを、そのパネルの Y 列（meta の `panel.y`）の軸とする（`yMarginAt`）。目盛り文字の上・左・文字の間を区別せず、ドロップ領域と `#stage` の間の隙間（`#builder` の grid の gap）も含む。上下の外側、パネルの行の間、X 軸との左下の角、ドロップ領域（チップと空白）は含めない。チップの位置や目盛り文字の幅から列を推測せず、描画済みの `_fullLayout` と DOM の今の矩形から求めるので、可変の左余白（Issue #104）、複数の Y 列、Facet row、Wrap、リサイズ・再描画に追従する。右クリックとダブルクリックで同じ判定（`axiscontrols.js` の `AxisControls` の `hit`）を使う。
    - スクロールする図では、左の帯の判定（`StickyLabels.axisAt`）をドロップ領域の右端まで左に広げる（帯の左の隙間）。帯の縦の範囲の外（スクロール領域の外）では判定しない。帯は横スクロールに関係なく左端の列のパネルの目盛りなので、そのパネルの Y 列を対象にし、縦スクロール後は今見えている行の高さで決まる。帯の判定は下のプロット領域より先。帯の数値の軸の上の左ボタンの押下は、1 回目も plotly に渡さない（`stopPropagation`）。理由：帯はポインターを下のプロット領域に通すので、1 回目の押下が plotly にプロット領域のクリックとして届き、Box Select の選択を解除していた（`DELETE /api/selection`。2026-11-08 のクロスレビューの指摘。E2E で再現）。帯の上から下のプロットをドラッグする操作はできなくなるが、帯は軸の目盛りの表示なので軸の操作を優先する。
    - 受け取り：隙間は `#plot` の外なので、右クリックは `#builder` の `contextmenu` で `#plot` の外の押下だけを受け（`#plot` の中は従来の `#plot` のハンドラー。二重に開かない）、ダブルクリックの押下の判定は `#plot` から `#builder` の capture に移した。対象は `#builder`・`#stage`・`#scroller`・`#canvas` 自身と `#plot` の中に落ちた押下だけで（2026-12-06 までは `#plot` の中のモードバーを除いた）、チップ・ドロップ領域・表などのほかの UI はそのまま。透明なレイヤーは足していない。
    - 確かめたこと（2026-11-08）：Chrome（playwright）の E2E で、余白の左寄り・中央・軸寄り・ドロップ領域と stage の隙間 × 上端・下端・中央・目盛り文字の間の右クリックで Y の軸メニューだけが開き（2026-11-13 から E2E は、行の中央の高さで左端・中央・軸寄りの 3 点と、中央の x で上端・下端の 2 点の計 5 点（`margin_points`）を押す。範囲の判定は端と中央で足りるため。Issue #154）、上下の外側・ドロップ領域内では開かず、プロット領域の左端は図のメニューのままであること（`tests/e2e/test_axis_menu.py` の `test_the_left_margin_of_y_opens_its_menu`）、複数 Y × Facet row の各行がその列、Wrap の各行が左端のパネルの列で、行の間とパネルの右端は対象外であること（`test_each_panel_row_of_the_margin_opens_its_own_column`）、ズーム後の同じ各位置のダブルクリックでダイアログが 1 つ開き、表示範囲を変えず `/api/plot`・`/api/view`・`/api/overview` を呼ばず、Box Select の選択と表も残ること、ドロップ領域の空白とチップでは開かないこと（`tests/e2e/test_scatter.py` の `test_a_double_click_on_the_left_margin_of_y_opens_its_dialog`）、カテゴリ・対数の Y ではダイアログを開かず、メニューの項目は従来の有効条件であること（`test_the_margin_of_an_axis_without_a_dialog_opens_none`。日時・Duration の Y は「日時系の軸の設定」でダイアログを開くようにした）、縦横にスクロールした後とリサイズ後に、帯の左寄り・右寄り・帯の左の隙間で、見えている各行の列のメニューとダイアログが開き、選択が残ること（`test_the_left_strip_and_the_gap_left_of_it_open_their_rows_axis`。2026-11-13 から、見えている各行の中央の高さを 1 点ずつ押し、x は 2 つのサイズを通して行ごとに順に回す。各サイズで見えている行は 3 行で、計 6 点で 4 つの x を通る）、余白のメニューから Y を反転し、戻せること（`test_the_left_margin_of_y_opens_its_menu` の末尾）を確かめた。Facet row のパネルの行の間は 1px で、ブラウザーがポインターの座標を整数に丸めるため、行の間は Wrap の行の間で確かめた。
  - 数値の軸と、日時系の軸（下の「日時系の軸の設定」。Issue #126）で開く。対象の判定は `axisKind`（`axisdialog.js`）に一本化し、クリック、描画（`decorate`・`decorationUpdate`）、適用で共用する。数値の軸は図の meta の `x_numeric`・`y_numeric`（列ごと。`ddviz.server.figure._numeric_axis`）が、カテゴリの列（`axis_levels`）、日時の列（`temporal`。duration も。秒の数値の軸だが日時の列として扱う）、X が空のときの帯（`ONE_BAND`）と X だけのときの件数の軸（`HIST_AXIS`。「X だけのヒストグラムの図」）を除く。それ以外の軸のダブルクリックは今までどおり plotly がその軸を自動範囲にする（全体図に戻る）。カテゴリの軸は「目盛りラベルの角度」（Issue #127）の角度だけのダイアログを開く（`dialogKind`）。
  - 止め方：plotly はダブルクリックを `dblclick` ではなく、自前で押下の間隔を数えて（`doubleClickDelay`）判定する。既定は 300ms と見ていたが、同梱の plotly 4.1.1 の既定は 500ms（2026-11-11 に `_context.doubleClickDelay` とバンドルの属性定義で確認。Issue #127 の E2E で、X の押下から 484ms 後の Y の 1 回目の押下を plotly がダブルクリックと数え、Y を自動範囲にした）。`#builder` の capture の `mousedown`（Y 軸の余白が `#plot` の外まで広がるため。Issue #103）で、同じ軸の 2 回目の押下（plotly の `doubleClickDelay` 未満の間隔、4px 以内）を plotly に渡さず（`stopPropagation`・`preventDefault`）、ダイアログを開く。間隔は押下のたびに `gd._context.doubleClickDelay` を読み、plotly がダブルクリックと数える間隔と同じにする（plotly の版や設定が変わっても揃う。`PLOT_CONFIG` には足さず、プロット領域のダブルクリックの間隔は既定の 500ms のまま。Issue #132）。以前は固定の 400ms で、400〜500ms の間隔の 2 回の押下は plotly がダブルクリックと数えて軸を自動範囲に戻していた。450ms の間隔の 2 回の押下でダイアログが開き、範囲が変わらないことを E2E（`test_two_presses_on_an_axis_within_plotlys_delay_open_its_dialog`）で確かめる。押下の間隔は実時間で待たず、押下に時刻を付けて決める（`docs/spec/development.md` の「E2E テスト」。Issue #790）。別の軸をまたいだ押下（X の目盛りを押して `doubleClickDelay` 以内に Y の目盛りを 1 回押す）は、plotly がダブルクリックと数えて Y を自動範囲にする（未修正の既知の挙動。1 回目の押下を止めると軸のドラッグも止まるため、別の設計が要る）。そのため E2E はダブルクリックの前に 600ms 空ける。
  - plotly の軸の端の入力欄（`showAxisRangeEntryBoxes`。軸の端のドラッグ領域をクリックすると、その端の値を打ち込む欄が開く）は切った。理由：1 回目のクリックで欄が開き、2 回目の押下がその欄に落ちてダイアログが開かなかった（2026-11-05 に Chrome で確認）。範囲はダイアログで入れられる。
- ダイアログ：HTML の `<dialog>`（`showModal`）。見出しは`X axis: <column>`。区画は上から`Range`（最小値・最大値。開いたときは今の表示範囲を、同じ数に読み戻せる最短の文字列（`String`）で入れる。桁を丸めると、大きな値の近くへズームした範囲の最小値と最大値が同じ数になり、そのまま OK すると拒まれた。2026-11-05 のクロスレビューの指摘）、`Ticks`（間隔、補助目盛りの数。空なら自動）、`Reference lines`（値と`Add`。追加した線は追加した順に一覧に並び、各行に鉛筆（値を編集）・値・色・線の種類（実線・破線・点線）・`Delete`）。下に「OK」「Cancel」「Apply」。「Apply」は開いたまま反映する。Esc（`<dialog>` の cancel）と「Cancel」は閉じるだけで、「Apply」で反映したものは残す。範囲・目盛りの欄で Enter は OK。
  - 入力の確かめ（`readFields`）：最小値と最大値は空も不可。数値でなければ`Enter a number`、最小値 ≥ 最大値なら最大値の横に`Make it greater than the minimum`、間隔 ≤ 0 なら`Make it greater than 0`、補助目盛りの数は 2〜100 の整数。誤りがあれば、その欄の横に理由を出し、何も反映しない。参照線の値は`Add`のときに確かめる。
  - 検証の分担（Issue #366）：範囲は `readRangeFields`、間隔と補助目盛りは `readTickFields`、数値表記は `readNumericFormatFields` が担当する。補助目盛りは間隔の値と検証結果に依存するため、同じ処理で扱う。`readFields` は各処理の欄別エラーを集約し、エラーが無ければ範囲と設定を組み立てる。
    - Chrome の単体テストで、範囲・目盛り・数値表記に同時に誤りがあるときも各欄の理由が返ること、未編集の日時欄は表示時の丸めにかかわらず元の内部値を返すことを確かめた。
    - Node.js で数値・日時・日付・時刻・Duration の軸について、範囲、単位、間隔、補助目盛り、表記の組み合わせ 1,296,000 通りを変更前と照合し、戻り値とエラーキーの順序が一致した。
- 範囲：ズームと同じく表示範囲の集約（`POST /api/view`）に乗せる。列の最初の軸（`x_axes`・`y_axes`）の `range` を `Plotly.relayout` で変えると、`plotly_relayout` から今までどおり集約し直す（「ズーム・パン」）。今と同じ範囲なら何もしない。
- 目盛り（集約し直さない）：間隔は plotly の `tickmode: "linear"`、`tick0: 0`、`dtick`。補助目盛りの数 n は、主目盛りの 1 間隔を n 分割する `minor.dtick = dtick / n` の格子線（`minor.showgrid`）。
  - 補助目盛りは「分割数」で指定し、間隔を入れたときだけ使える（間隔が空なら`Only with an interval set`）。理由：plotly の自動の主目盛りに対する自動の補助目盛り（`minor.nticks`）は、1 間隔を「おおよそ n 個」のきりのよい数で分けるだけで、n 分割にならない（plotly 4.1.1 の `calcTicks`）。比べた案：補助目盛りも間隔で指定する（主目盛りと揃わない値を入れられる）。
  - スクロールする図の帯（`sticky.js`）は、補助目盛り（`_vals` の `minor`）にラベルを出さない。
- 参照線の値の編集（2026-11-19 実装。Issue #304）：一覧の各行の値の左隣の鉛筆（`.axis-dialog-line-edit`。`title`・`aria-label` は`Edit value`）を押すと、その行の値の文字が同じ位置で入力欄（`.axis-dialog-line-input`、値の列と同じ幅 150px。範囲と分位の帯の 2 つの欄は 110px ずつ）に変わり、一覧の表示と同じ文字（`valueText`）を全選択で入れる。読み方は`Add`と同じ `readValue`（数値は `readNumber`、日時系は `readAxisValue`）。同時に編集できる行は 1 つ。一覧の左の余白は、値の列の左端が上の`Value`の欄にそろうよう、鉛筆（20px）と行の間隔（6px）の分だけ狭めた（96px）。
  - 確定：欄でのふつうの Enter（`plainEnter`。IME の変換の Enter では確定しない。ダイアログの OK にもしない）と、欄からフォーカスが外れたとき（`blur`）。正しい値なら、その行の `value` だけを置き換えて表示に戻す。色・線の種類・一覧の位置は変えない（並べ替えない）。確定は一覧を変えるだけで、図には「OK」「Apply」で `settings.lines` に乗せて描く（色・線の種類と同じ）。描き直しで欄が DOM から外れて起きる `blur` では二重に確定しない。確定では一覧を描き直さず、その行の欄を値の文字に置き換えるだけにする（Tab で次の色の欄へ進める）。ポインターの押下でフォーカスが外れたときは、その押下のクリックの後（`pointerup` の後の `setTimeout`）に確定する。理由：押下の時点で欄を文字に戻すと行やダイアログの幅が変わり、押した別の行の鉛筆・`Delete`がポインターの下からずれてクリックが届かなかった（PR #316 のクロスレビューの指摘）。押したのが鉛筆・OK・Apply なら、そのクリックが `settle()` で確定する。欄の文字を編集を始めたときのまま（一覧の表示と同じ）にして確定したときは、読み直さず元の値を保つ（範囲の欄の `known` と同じ）。理由：日時系の表示はマイクロ秒に丸めるので、読み直すと編集していない線が動いた（同じ指摘）。
  - 誤った値：`readValue` の理由を行の右端（`Delete`の右、`.axis-dialog-error`）に出し、欄を残して編集を続ける。一覧の値は変えない。誤りが残る間は「OK」「Apply」と範囲・目盛りの欄の Enter が何も反映せず（`lineFields` の `settle()` が `false` を返す。`apply` のカテゴリの分岐の後、`readFields` の前で呼ぶ）、ほかの行の鉛筆も編集を始めず、どれも誤りのある欄にフォーカスを戻す。その行の`Delete`は行ごと消し、編集も捨てる。正しい値を入れた編集中の「OK」「Apply」は、先に `blur` で確定するので直した値で反映する。理由：`Add`と同じ確かめ方にそろえ、誤った値のまま黙って捨てたり反映したりしない。
  - 取り消し：欄で Esc を押すと編集を取り消して元の値の表示に戻し、理由も消す。`keydown` で `preventDefault`・`stopPropagation` をして `<dialog>` の `cancel` を起こさず、ダイアログは閉じない。欄の外の Esc と「Cancel」は従来どおり閉じる（未適用の編集は捨てる）。
  - カテゴリの軸（角度だけのダイアログ）では、`angleOnly` が行内のほかのボタンと同じく鉛筆も `disabled` にする。
  - 理由：値を直すのに、行を消して追加し直し、色と線の種類を選び直す必要があった。どの行を直しているかが見えるよう、上の`Value`の欄に移さず、その場で欄にする。図の上の線を直接動かすこと、線のラベル、一覧の並べ替えは対象外。
  - 確かめたこと（2026-11-19、Chrome（playwright））：`tests/js/test_axisdialog.py` で、数値の軸の線 1・2・3 の 2 本目の色・線の種類を変えたあと鉛筆で `2` が全選択で入り、`2.5` の Enter で一覧が `1`・`2.5`・`3`、色・線の種類はそのまま、ダイアログは開いたまま適用もされず、「Apply」で `settings.lines` が 1・2.5・3 の順になること（`test_the_pencil_edits_a_value_keeping_its_line`）。目盛りの間隔の欄のクリックで確定し、正しい値の編集中の OK でその値が反映されること（`test_leaving_the_field_commits_the_edit`）。Esc で元の値と理由の無い表示に戻り `dialog[open]` が残り、欄の外の Esc で閉じること（`test_esc_takes_back_the_edit_and_keeps_the_dialog`）。`abc` で「数値を入れてください」が行の右端に出て欄が残り、「Apply」「OK」・最小値の Enter で何も反映せず欄にフォーカスが戻り、ほかの行の鉛筆で欄が出ず、正しい値で理由が消え、誤りのある行の「削除」の後は適用できること（`test_a_wrong_value_keeps_the_field_and_applies_nothing`）。IME の変換の Enter では確定しないこと（`test_enter_in_the_edit_commits_unless_it_commits_a_conversion`）。正しい値の編集中に、ほかの行の鉛筆の 1 回のクリックでその行の編集に移り、ほかの行・その行の「削除」の 1 回のクリックで確定と削除が起き、Tab で色の欄へ進むこと（`test_a_click_that_commits_the_edit_still_lands`）。Time の線 `00:00:00.123456789`（123.456789 ms）を、鉛筆のあと何も変えずに Enter・フォーカス移動で確定しても値が厳密に同じこと（`test_a_temporal_line_left_as_written_keeps_its_value`）。日時系 4 種で欄に一覧と同じ文字が入り、別の値がその種類の値として乗ること（`test_a_temporal_line_is_edited_as_it_is_added`）。カテゴリの軸で鉛筆が `disabled` なこと（`test_a_categorical_axis_cannot_edit_its_lines`）。E2E（`tests/e2e/test_scatter.py` の `test_a_double_click_on_a_numeric_axis_sets_its_range_ticks_and_lines`）で、facet の 2 パネルの横線 0.25 を鉛筆で −0.5 に直して「Apply」すると両パネルの `shapes` の線が −0.5 になり、`/api/plot` も `/api/view` も呼ばれないこと。
  - 未確認：exe（WebView2）での鉛筆の見た目と、欄での Enter・Esc・フォーカス移動の動き（Esc でダイアログが閉じないこと）。次のリリースの exe でユーザーが確かめる。
- 参照線（集約し直さない）：plotly の `shapes` の線（`layer: "above"`。canvas の上の SVG に描かれる）。x の列の線は縦線（`xref` がその軸、`yref` が `<y 軸> domain` の 0〜1）、y の列の線は横線。同じ列のすべてのパネル（facet と第 n 軸）に引く。既定は黒（`#000000`）の破線、幅 1.5px。固定値の線にはラベル（文字）を付けない。理由：どの系列の色とも紛れない色にし、まず線だけで足りるかを見る。
- 統計の参照線（2026-11-19 ユーザー判断・実装。Issue #313。計測は「統計の参照線の集約」）：`Reference lines`の区画で、固定値の線（値）のほかに`Mean ± nσ`と`Quantile p%`の線を足せる。サーバーがパネル（軸の列の組 × facet のセル）ごとに、そのパネルの行から平均・標準偏差・分位を求め、画面はパネルごとにその値の位置へラベル付きの線を引く。理由：管理限界（平均 ± 3σ）・中央値・95% 点のようなばらつきの目安を、手で計算して打ち込まずに見たい。固定値の線は同じ列のすべてのパネルに同じ値で引くので、facet のセルごとに違う統計値の線は引けなかった。
  - ダイアログ：今の「値 [入力] [追加]」の 1 行を、種類の選択（`<select name="line-type">`。`Value`・`Mean ± nσ`・`Quantile`。開いたときは`Value`）・入力欄・単位の文字・`Add`の 1 行（`.axis-dialog-add-line`）にした。選択はほかの欄のラベルの位置（幅 116px）に置き、入力欄は上の欄にそろう。単位は値なら無し（Duration は従来どおり「秒」）、平均 ± nσ は「σ」、分位は「%」。種類を切り替えても入力欄の文字は消さない。理由：種類が増えても高さが変わらない（ユーザー判断）。
  - 入力の確かめ（`readLine`）：`Add`と欄でのふつうの Enter（`plainEnter`。ダイアログの OK にはしない）のとき。値は従来の `readValue`。n は 0 以上の有限の実数（数値でなければ`Enter a number`、負なら`Enter a number of 0 or more`）。p は 0 以上 100 以下の実数（範囲外なら`Enter a number from 0 to 100`）。誤りは欄の横（`axis-dialog-error`）に出し、何も足さない。鉛筆（Issue #304）で統計の線の行を編集するときは、n または p を同じ確かめで直す。
  - 一覧の行の文字（`lineText`）：値は従来どおり。平均 ± nσ は`Mean ± 3σ`（n = 0 は`Mean`）、分位は`Quantile 95%`（n・p は `String`）。種類が混ざってよく、同じ種類・同じ数を重ねて足してもよい。色・線の種類・削除・既定（黒の破線）は固定値の線と同じ。
  - 対象：数値の列の軸（`axisKind` が `"number"`）だけ。日時系の軸（Datetime・Date・Time・Duration）のダイアログでは`Mean ± nσ`・`Quantile`の選択肢を `disabled` にする。カテゴリの軸の角度だけのダイアログは区画全体が `disabled`、対数の軸はダイアログを開かない（従来どおり）。X と Y の両方で使える。日時系の列、対数の軸、色の系列ごとの線、パネルごとの表示の切り替え、線のホバー、ラベルの数値、線の直接操作、固定値の線のラベルは対象外。
  - 設定の持ち方：`settings.lines` の各要素を `{type, value, color, dash}` にした。`type` は `"value"`（`value` は軸の値）、`"sigma"`（`value` は n）、`"quantile"`（`value` は p）。固定値の線にも `type: "value"` を付け、`type` の無い古い形は描かない（0.x なので受け付けない）。持ち方（列の名前ごと、`AxisControls` の `#settings`）・undo/redo・`isEmpty` は従来どおり。
  - 統計を求める行（`ddviz.compute.aggregate._all_ref_stats`）：そのパネルが点として描く行（点の要素の有無によらない。平滑線と同じ）。ローカルフィルタを通り、Color・Facet column・Facet row・Symbol が有効（`drawn_conditions`）で、そのパネルの x と y がどちらも軸の上にある行（数値の軸は有限、対数の軸は正、カテゴリの軸（`ONE_BAND` を含む）は null でない）。数値の Color の区間や凡例の非アクティブ（表示だけの設定）では除かない。X のダイアログの線は x の列、Y の線は y の列の値。カテゴリの X × 数値の Y や X が空のパネルでも、パネル内のすべての帯の行から 1 組を求める。
  - 求め方（`ddviz.compute.refstats.group_stats`）：facet のセル（`row * n_col + col`）で `group_by` して行数・最小・最大・平均・標本標準偏差（ddof = 1。Polars の `std` の既定）を 1 回の走査で求める。分位は箱ひげ図の四分位と同じ正確な値（`ddviz.compute.boxes.group_quantiles`。`_ranks` に任意の分位を渡せるようにした 2 回の集約。全行を並べ替えない）で、numpy の既定（順位の間を線形に補間）と同じ値にする。補間は numpy の `_lerp` と同じく、重みが 0.5 以上なら上の値から引く（箱ひげ図の四分位も同じ式にした）。p = 0 は最小値、p = 100 は最大値。理由：ヒストグラムからの近似は裾の長い列で精度が落ちる（「数値の列の色と facet」の検討と同じ）。σ は標本標準偏差：1 億行の規模では母標準偏差との差は無視でき、Polars の既定に合わせる。
  - 引く線（`linePlaces`）：平均 ± nσ は n > 0 なら μ − nσ と μ + nσ の 2 本、n = 0 なら μ の 1 本。分位はその値の 1 本。行が 0 のパネルにはその列の統計の線を引かない。行が 1 のパネル（σ が求まらない）では n > 0 の線を引かず、平均と分位の線だけを引く。
  - ラベル：統計の線だけに付ける。n > 0 は「+3σ」「−3σ」（マイナスは U+2212）、n = 0 は「μ」、分位は「P95」（p = 50 は`Median`）。plotly の shape の `label`（`textposition: "end"`、`textangle: 0`、11px、線の色）。横線（Y の列）は `xanchor: "right"`・`yanchor: "bottom"` でパネルの右端の内側・線の上、縦線（X の列）は `xanchor: "left"`・`yanchor: "top"` でパネルの上端の内側・線の右。文字どうしが重なってもずらさない。
  - 要求と集約し直す条件（`static/js/refstats.js`）：画面は、図の数値の軸の列（`numericColumns`）について、設定の統計の線から必要な統計（`neededStats`。列ごとに `moments`（平均 ± nσ の線が 1 本でもあれば true）と `quantiles`（p の重複なしの昇順））を作る。`POST /api/plot` の本文の `ref_stats`（例：`{"y1": {"moments": true, "quantiles": [5, 95]}}`。無ければ `{}`）でちょうどその分を送る（グラフの X・Y の数値の列のうち、日時系と対数の軸の列を除く。`AxisControls.refStats`）。サーバーは図の meta の `ref_stats_asked` に、求めた分（グラフの X か Y の数値（日時系でない）の列だけ。ほかの列は黙って無視する。画面の設定は列ごとで、別のグラフの列を含みうるため。`ddviz.server.plan.scatter_spec`）を返す。ダイアログの「OK」「Apply」のあと、必要な統計が `ref_stats_asked` に含まれなければ（`coversStats`。列が無い、`moments` が足りない、p が足りない）グラフを集約し直し（`AxisControls.apply` が `replot`）、含まれていれば今の meta の統計で線だけを描き直す（`decorationUpdate`）。つまり、統計の線を初めて足したときと新しい p を足したときだけ集約し直し、線の削除、n の変更、色・線の種類の変更では集約し直さない（2026-12-05 から、表示の自動範囲が動く n の変更と削除は集約し直す。下の「表示の自動範囲」）。理由：統計を使わない図の集約を遅くせず、削除や n の変更で待たせない（ユーザー判断）。undo/redo は、軸のダイアログの設定だけが違う段で統計が足りていれば同じく集約し直さず（「undo/redo」の「軸のダイアログの設定だけが違う段」。`drawsWithoutPlot`）、それ以外の段とグラフの変更は従来どおり `/api/plot` で集約し直し、そのときの必要な統計を送る。集約し直している間のステータスの段は`Computing statistics…`（`STAGES.ref_stats`）。
  - `ref_stats` の形が誤っているとき（オブジェクトでない、`moments` が真偽値でない、`quantiles` が 0〜100 の有限の数の並びでない、`sigma` が 0 以上の有限の数でない（`sigma of 'y' is a finite number not below 0: -1`）、`moments` が false で `sigma` が 0 より大きい（`sigma of 'y' needs moments: …`）、ほかのキー）は `/api/plot` が 400 を返す（`ddviz.server.plotoptions.parse_ref_stats`）。
  - 表示の自動範囲（2026-12-05 決定・実装。Issue #492）：数値の線形の軸で、自動の表示範囲（全体図の範囲と Reset axes で戻る先）に、その列の`Mean ± nσ`の線（`sigma`）と`Mean ± nσ band`（`sigma_band`）がすべて入る。理由：n が大きいとき、値の範囲が限られた分布（一様分布では n > √3）、行が少ないときに、線がデータの範囲の外に出て見えなかった。
    - 式（`ddviz.compute.foundranges.shown_auto`・`widened`）：列ごとに、`a, b` はデータの自動範囲（`x_auto`）、`k` はその列の σ の線と帯の n の最大（`RefStat.sigma`。無ければ 0）、`L`・`H` はその列の軸のすべてのパネル（標準偏差がある（行が 2 以上の）もの）の `mean − k·std` の最小と `mean + k·std` の最大。`lo = min(a, L)`、`hi = max(b, H)`、`W = hi − lo` として、表示の自動範囲は `(L < a ? lo − 0.02·W : a, H > b ? hi + 0.02·W : b)`（0.02 は `RANGE_PADDING`）。対象のパネルが無いか `k` が 0 なら `(a, b)`。例：`(-0.2, 10.2)`、`L = -0.77`、`H = 10.77` なら `(-1.0008, 11.0008)`。理由：はみ出した側だけに、データと線を合わせた幅の余白を足す。線が内側なら今と同じ範囲になり、データの元の最小・最大が無い view でも、データの自動範囲と統計だけで同じ値が求まる。
    - 対象：σ の線と帯だけ。分位の線と帯はパネルの行の分位なのでデータの範囲から出ない。固定値の線（`value`）と範囲（`range`）はサーバーに送っておらず、遠い値で点の部分が縮むので含めない（対象外）。カテゴリ・対数・日時系の軸と、σ の線・帯の無い列は、表示の自動範囲 = データの自動範囲。線を範囲に含めるかを選ぶ設定は作らない（足した線は見たいもの。n を下げれば戻る）。
    - サーバー：`POST /api/plot` の `ref_stats` の各列に `"sigma"`（`k`。省略は 0）を足した。集約（`ddviz.compute.aggregate.aggregate`）は、統計（`_all_ref_stats`）の後、点の集約（`_lines`・`_all_pairs`）の前に表示の自動範囲を求め、点を集約する範囲を差し替える（全体図はすべての列、view は範囲が null の列だけ。範囲が与えられた列（ズーム・パン・ダイアログの範囲・ロック）は与えられた範囲のまま。範囲選択の層は変えない）。全体図の統計は軸の上の行から求めるので表示範囲によらず、統計を求める回数は増えない。理由：最初の表示で集約が 1 回で済む。画面だけで広げると全体図の後にもう一度集約が走ってちらつき、画像を描き直さず軸だけ広げると点の画像が縮んでぼやける。
    - 結果：`Aggregation`・`PlotManifest`・図の meta に `x_shown_auto`・`y_shown_auto` を足した。`x_auto`・`y_auto` はデータの自動範囲のまま残し、view がサーバーへ持ち帰る値（`View.x_auto`）もデータの自動範囲。meta の `ref_stats_asked` の各列に `"sigma"` を足した。view の組み立て（`ddviz.server.derive._view`）は、範囲が null の列を、そのフィルタの結果（全体図か `known`）のパネルを描くとき（数値の Facet column・Facet row・Wrap の区切りとカテゴリ軸の水準が同じとき）だけ、その結果の `x_shown_auto` で埋める。そのフィルタの結果が無いか、区切りや水準が違ってパネルが変わるとき（統計を求め直す）は null のまま渡し、ワーカーがそのパネルの統計で求める（データの自動範囲 `View.x_auto` は使い回す。PR #497 のクロスレビューの指摘）。
    - ヒストグラムのビン（`_hists`）と平滑線の範囲（`_all_smooths`）はデータの自動範囲（`found.x_auto`）のまま。理由：広げるとデータの無いところにビンができてデータの部分が粗くなり、平滑線はデータの外へ外挿される。
    - 画面：`neededStats` が各列に `sigma`（`k`）を足し、`autoRanges`（`axisranges.js`）は `x_shown_auto`・`y_shown_auto` を返す（Reset axes で戻る先、フィルタを変えたときに範囲を保たない軸の範囲）。
    - 集約し直す条件（`refstats.js` の `needsPlot`・`shownRangesMove`）：ダイアログの適用（`AxisControls.apply`）とダイアログの設定だけが違う undo/redo（`drawsWithoutPlot`）は、統計が足りないとき（`coversStats`）に加えて、軸に乗っている数値の列の新しい `k` が `ref_stats_asked[column].sigma` と違い、かつ、結果の表示の自動範囲がデータの自動範囲と違う（今の線がはみ出している）か、新しい `k` での `L`・`H`（結果のパネルの `ref_stats` から）がデータの自動範囲の外に出るときに集約し直す。どちらにも当てはまらない n の変更・線の削除は、今どおり集約し直さない。理由：Issue #313 の「別の n は集約せずに描く」を保つ。線がデータの範囲をまたぐ n の変更のたびに全体図の集約が走るのは受け入れる。
    - フィルタの変更（`app.js` の `applyFilters`）：ダイアログの `k` が結果の `ref_stats_asked[column].sigma` と違う列が 1 つでもあれば（`sigmaChanged`）、`/api/view`・`/api/overview` の代わりに `plot` で集約し直す。範囲を保つ軸は `plot` が `AxisRanges.carried` で保つ。理由：view と全体図の要求はサーバーにある結果の spec（古い `k`）で範囲を広げる。要求に `k` を足して derive で置き換えるより変更が小さい。
    - ダイアログの範囲の欄：開いたとき（または最後に当てたとき）の範囲のまま触っていない欄は、範囲を選んでいないものとして当てる（`AxisControls.open`）。理由：「Apply」で集約し直すと軸が表示の自動範囲に動くが、ダイアログの欄は開いたときの範囲のままなので、そのまま当てると線を含めた範囲を元に戻し、手で設定した範囲にしてしまう（Issue #492 の実装中に E2E で確かめた）。欄を書き換えた範囲は今どおり当てる。
    - 確かめたこと（2026-12-05、Chrome（playwright））：`tests/compute/test_shown_auto.py` で、式の例（`(-1.0008, 11.0008)`）、線が内側・下だけ・上だけ・両側（2 パネル）で式の値、`std` が None・`mean` が None のパネル・`k = 0`・別の列や役割の統計では `(a, b)` のまま。2 つの facet と一様分布の x に `sigma = 3`（n = 2 の線と n = 3 の帯の最大）で `aggregate` すると、`x_shown_auto` と `x_ranges` が numpy で求めた式の値に一致し、`x_auto` は `padded` のまま、y は変わらない。ヒストグラム（10 ビン）と平滑線（`gcv`）を足すと `Hists.edges` が `edges(x_auto, 10)` に一致し、平滑線の x がすべて `x_auto` の中。view では、与えた範囲はそのまま、同じフィルタの null は全体図の `x_shown_auto`、別のフィルタの null はそのフィルタの行で求めた式の値。`tests/server/test_derive.py` で、同じフィルタの null が `x_shown_auto` で埋まり `View.x_auto` はデータの自動範囲のまま、別のフィルタの null は null のまま、そのフィルタの `known` があればその `x_shown_auto`、同じフィルタでも区切りが違えば null のまま（`known` も同じ）。`tests/server/test_plotoptions.py` で `sigma` の読み取りと誤り（負の数、文字列、`NaN`、真偽値、`moments` が false で 1）。`tests/js/test_refstats.py` で `neededStats` の `sigma`、`needsPlot`（はみ出す n・帯への変更とはみ出していた線を内側に戻す変更・削除は true、内側どうし・同じ n は false）、`AxisControls.apply` の集約の回数、`drawsWithoutPlot`、`sigmaChanged`。`tests/js/test_axiscontrols.py` で、ダイアログの範囲の欄を触らずに当てると軸が動いた後も範囲を選んでいないものになり、書き換えた範囲は当たること。E2E `tests/e2e/test_ref_lines.py` で、一様分布の x と Facet column の図の X のダイアログで n = 2 を当てると `/api/plot` が 1 回で、x 軸の範囲が両パネルの μ ± 2σ を含む式の値になり、OK・ズームの後のダブルクリック（Reset axes）でもその範囲。n = 1 で `/api/plot` が 1 回増えて `x_auto` に戻り、n = 1.5 では増えず、フィルタを足すと 1 回増える。今の `test_lines_of_each_panels_statistics` は、データの μ − 3σ が g1 のデータの自動範囲の外（−20.09 < −19.97）で n = 2 → 3 が集約し直す条件に当たるので、内側の n = 2.5 に変えた（集約し直さないことを確かめる意図は同じ）。
  - ズーム・パン・描画領域の大きさの変更（`/api/view`・`/api/overview`）では、全体図の統計を使い回す（`View.ref_stats`。平滑線の `View.smooths` と同じ）。表示範囲の行では求め直さない。理由：統計は描いている行のものであるべきで、ズームで線が動くと比べにくい。ローカルフィルタの条件を変えたときは、`ddviz.server.derive._view` が別の条件では空にして渡し、絞った行で求め直す（箱・平滑線と同じ。区切りや軸の水準が変わってパネルが変わるときも求め直す）。範囲選択では求め直さず、線も薄くしない。
  - 図の meta：各パネルの meta（`ddviz.server.figure._panel`）の `ref_stats` は `{"x": <統計 | null>, "y": <統計 | null>}`。統計は `{"n", "mean", "std", "quantiles": [[p, 値], ...]}`。求めていない列や行が 0 のパネルは null、`moments` を求めていなければ `mean`・`std` は null、行が 1 のパネルの `std` は null。集約の結果は `PlotManifest.ref_stats`（`ddviz.shared.scatter.RefStats`。組 × 役割ごとに `[row, col, n, mean, std, quantiles]` の並び）。
  - 確かめたこと（2026-11-19、Chrome（playwright））：`tests/compute/test_refstats.py` で、数千行・Facet column 3 水準の乱数のデータのパネルごとの n・μ・σ が numpy（`mean`・`std(ddof=1)`）と 1e-9 の相対誤差で一致し、分位 0、0.135、5、50、95、99.865、100 が `numpy.percentile` と 1e-12 の相対誤差で一致すること（大半が同じ値の列と裾の長い（コーシー）列でも。`CELL_ROWS` を 5 にしてマスを切り直す場合も）、ローカルフィルタ・x か y の欠損・Color や Facet column の欠損・対数の X の 0 以下の行が入らないこと、行が 0 のパネルは結果に無く行が 1 のパネルは σ が null なこと、ズーム（`View.ref_stats`）では段 `ref_stats` を通らず同じ値を返し、別のフィルタでは絞った行で求め直すこと、カテゴリの列・グラフに無い列・日時系の列（`scatter_spec`）は求めないこと。`tests/server/test_plotoptions.py` で `parse_ref_stats` の正しい形と誤った形、`tests/server/test_app.py` の `test_reference_statistics_plot_zoom_and_filter` で `/api/plot`・`/api/view`・`/api/overview` を通した値と 400、`tests/server/test_figure.py` で meta の形。`tests/js/test_axisdialog.py` で、追加の順・一覧の文字・誤りの理由・単位と文字の保持・日時系 4 種での `disabled`・Enter と IME の変換の Enter・鉛筆での n と p の編集と、`decorate` がパネルごとの値の位置に横線（X の列なら縦線）とラベル・色を付け、σ が null のパネルに ±nσ の線を、統計が null のパネルに統計の線を引かず、固定値の線にラベルを付けないこと。`tests/js/test_refstats.py` で、必要な統計（数値の軸の列だけ、`moments` と重複なしの昇順の `quantiles`）、含まれるかの判定、`apply` が初めての sigma と新しい p でだけ `replot` すること、undo/redo の段がダイアログの設定だけ違い統計が足りるときだけ `plot` せずに描けること（`drawsWithoutPlot`。統計が足りない段、グラフ・角度が違う段は `plot`）。E2E（`tests/e2e/test_ref_lines.py`）で、Facet column に 2 水準を置いた x × y の Y のダイアログから「平均 ± nσ」2 を「Apply」すると `/api/plot` が 1 回呼ばれ、2 つのパネルにそれぞれのパネルの行から numpy で求めた μ ± 2σ の横線（「+2σ」「−2σ」）が 1e-6 の相対誤差で付き、削除して 3 を足すと `/api/plot` を呼ばずに線が動き、「分位」95 で `/api/plot` がもう 1 回呼ばれ、ズームでは `/api/plot` を呼ばず線の位置（データの座標）が変わらず、undo・redo で n と分位の線が戻り・進み、`/api/plot` を呼ばないこと、ローカルフィルタで絞った行の値に線が動くこと。スクリーンショットで、横線のラベルが右端の内側・線の上、縦線のラベル（「中央値」）が上端の内側・線の右に水平に出ることを 1 回見た（撮ったファイルは作業後に削除）。
  - 未確認：exe（WebView2）での種類の選択と単位の文字の見た目、図の上のラベルの見た目。次のリリースの exe でユーザーが確かめる。
- 範囲の帯（2026-12-04 ユーザー判断・実装。Issue #463）：`Reference lines`の区画で、固定値の範囲・平均 ± nσ の間・分位 p1%〜p2% の間を、点の下に薄く塗る帯として足せる（matplotlib の `axhspan`・`axvspan` に当たる）。理由：規格の範囲や管理限界の内側のような区間を塗る手段が無く、平均 ± 3σ も 2 本の線になるだけで間は塗れなかった。
  - 種類（`LINE_TYPES` に足した。今の 3 種類は変えない）：`Range`（`range`。`value` は `[下限, 上限]`。軸の値）、`Mean ± nσ band`（`sigma_band`。`value` は n）、`Quantile band`（`quantile_band`。`value` は `[p1, p2]`）。一覧の文字（`lineText`）は`Range 1.5 – 2.5`（日時系の軸は `axisText` の文字）、`Mean ± 3σ band`、`Quantile 5%–95% band`。
  - 入力欄：`range` と `quantile_band` は、入力欄の右に「〜」（`.axis-dialog-tilde`）と 2 つ目の入力欄（`name="line-upper"`）を出す。ほかの種類では 2 つとも隠す。単位の文字は `range` は無し（Duration は「秒」）、`sigma_band` は「σ」、`quantile_band` は「%」で、2 つ目の欄の右に置く。種類を切り替えても欄の文字は消さない。2 つ目の欄でのふつうの Enter も線を足す。
  - 入力の確かめ（`readLine(kind, type, text, upper, known)`）：`range` は 2 つとも `readValue` で読める値（誤りは今の値と同じ理由）で下限 < 上限。`sigma_band` の n は 0 より大きい有限の実数（0 以下は`Enter a number greater than 0`）。`quantile_band` の p1・p2 は 0 以上 100 以下の実数（範囲外は`Enter a number from 0 to 100`）で p1 < p2。下限 ≥ 上限は`Make it greater than the lower end`。誤りは今の線と同じく、追加の行の誤りの欄（`Add`の右。2 つ目の欄の右にある）か、編集中の行の右端に 1 つ出す。理由：行ごとに誤りの欄が 1 つで、2 つの欄がその左に並ぶ。
  - 持ち方：`settings.lines` の要素の `type` に 3 種類を足した。`dash` は帯では使わない（足すときは今の既定の `"dash"` を入れる）。一覧の帯の行の線の種類の選択は `disabled`。色の選択は線と同じ。描画設定のファイルの `SETTINGS_SHAPE`（`ddviz.shared.drawfile` の `_LINE`）の `type` にも 3 種類を足した。版は上げない：今までのファイルはそのまま読め、`settings` の中の値の種類が増えるだけ（Issue #313 で `type` を足したときも上げていない）。
  - 鉛筆での値の編集（Issue #304 の仕組み）：帯の行でも使える。`range` と `quantile_band` は、その行に入力欄（`.axis-dialog-line-input`）を 2 つ、間に「〜」を挟んで出し、1 つ目を全選択にする。2 つの欄の間のフォーカスの移動（Tab、クリック）では編集を終えない。確定（Enter、2 つの欄の外へのフォーカスの移動）・取り消し（Esc）・誤りの扱いは今の線と同じで、確かめは上の `readLine`。書いたままの欄（日時系の値の文字はマイクロ秒に丸めている）は、書いた元の値をそのまま使う（`known`。範囲の欄と同じ）。
  - 対象の軸：今の統計の線と同じ。数値の軸ではすべての種類。日時系の軸（Datetime・Date・Time・Duration）では `range` だけを選べ、`sigma_band`・`quantile_band` は `disabled`。カテゴリの軸の角度だけのダイアログは区画全体が `disabled`、対数の軸はダイアログを開かない（今のまま）。
  - 自動の表示範囲には平均 ± nσ の帯も入る（2026-12-05。Issue #492。「統計の参照線」の「表示の自動範囲」）。
  - 統計（`static/js/refstats.js` の `neededStats`）：`sigma_band` は今の`Mean ± nσ`と同じ `moments`、`quantile_band` は p1 と p2 を 2 つとも `quantiles` に入れる。行が 0 のパネルには描かず、行が 1（σ が求まらない）のパネルには `sigma_band` を描かない（今の線と同じ）。分位の帯は 2 つの分位がどちらもあるときだけ描く。
  - 描き方（`bandEnds`・`bandShape`）：plotly の `shapes` の矩形（`type: "rect"`）。x の列の帯は縦の帯（`xref` がその軸、`yref` が `<y 軸> domain` の 0〜1）、y の列の帯は横の帯。`layer: "below"`、`fillcolor` は選んだ色、`opacity` は 0.15、境界の線は描かない（`line.width: 0`）。ラベルは付けない。同じ列のすべてのパネル（facet と第 n 軸）に描き、統計の帯はパネルごとの値。日付の軸は `dateText` の文字列、Duration は秒数を座標にする。集約し直さない（新しい統計が要るときだけ、今の統計の線と同じく集約し直す）。理由：点の canvas は plotly の 1 枚目の SVG の上にあり、その SVG に描かれる `"below"` の shape は点に隠れるが点を隠さない。格子線は帯の上に描かれるが受け入れる（ユーザー判断）。グラフ画像のコピー（`plotimage.js`）は 1 枚目の SVG を系列の層の下に描くので、帯も点の下に入る。
  - 対象外：帯のラベル、帯の境界の線（境界が要るなら同じ値の参照線を重ねる）、帯のホバー、図の上での帯の直接操作、色の系列ごとの帯。
  - 確かめたこと（2026-12-04、Chrome（playwright））：`tests/js/test_axisdialog.py` で、`readLine` の `range`（`1`〜`2` は通り、`2`〜`1`・`1`〜`1` は「下限より大きくしてください」、`abc`・空は「数値を入れてください」）、`sigma_band`（`0`・`-1` は「0 より大きい数を入れてください」）、`quantile_band`（`5`〜`95`・`0`〜`100` は通り、`95`〜`5` は「下限より大きくしてください」、`101`・`-1` は「0〜100 の数を入れてください」）、Datetime・Duration の `range` の書式と日時の誤りの理由が値と同じこと、日時系の 4 型で統計の 4 種類が `disabled`・`range` が選べること、`lineText` の 3 種類の文字、種類ごとの 2 つ目の欄・「〜」・単位の出し入れ、帯の行の線の種類が `disabled`、`range` の鉛筆で 2 つの欄が出て Tab で移っても編集が続き、`1.5`〜`3` で一覧と `settings.lines` が変わること、Time の範囲の下限を書いたままにすると元の値が残ること、`decorate` の shape が `range` で `type: "rect"`・`layer: "below"`・`opacity: 0.15`・`line.width: 0`・`y0`/`y1` が下限・上限、`sigma_band`・`quantile_band` がパネルの `ref_stats` の μ ± nσ・p1 と p2 の分位になり、σ の無いパネルと分位の無いパネルには描かないこと、X の列では縦の帯、日時の軸では `range` だけが `dateText` の座標で描かれることを確かめた。`tests/js/test_refstats.py` で `neededStats` の帯の分、`tests/shared/test_drawfile.py`・`tests/js/test_drawfile.py` で 3 種類の `lines` の形が読めて残ることを確かめた。E2E `tests/e2e/test_ref_lines.py` で、Y の範囲 −5〜5 の赤の帯を足すと、帯の行の点の無い白の画素が 0.15 の赤（255, 217, 217）になり、点の色の画素はすべて同じ色のままであることを、帯を足す前と後の画面の画素で確かめた（帯を `"above"` にすると点の画素が変わって失敗することも確かめた）。
  - 未確認：exe（WebView2）でのダイアログの 2 つ目の欄の見た目と、帯の塗りの見た目。次のリリースの exe でユーザーが確かめる。
- 保持：目盛りと参照線は、列の名前ごとにページが持つ（`static/js/axiscontrols.js` の `AxisControls` の `#settings`）。別のグラフでも、その列を数値の軸に置けば同じ設定で描く。範囲は表示範囲なので持たない。
  - 全体図に戻す操作（プロット領域のダブルクリック、Reset axes）は、ダイアログで決めた範囲も捨てて全体図に戻る（ズームと同じ）。目盛りと参照線は残す。
  - 描き方：サーバーの図には入れず、画面が図を描くたび（`Plotly.newPlot` と `draw`）に `decorate` で軸の属性と `shapes` を足す。設定を変えたときは、今の図に `Plotly.relayout`（`decorationUpdate`。間隔を空にした軸は `tickmode` などを null にして plotly の既定に戻す）。図の比較のキー（`figureKey`）は足した後のレイアウトで作るので、設定が変われば次の差し替えは `Plotly.react` で描き直す。
- 確かめたこと（2026-11-05）：Chrome（playwright）で、x × y、Facet column = facet の図の y の目盛りのラベルをダブルクリックするとダイアログが開き、最小値・最大値が今の範囲であること、誤った入力では理由が出て集約しないこと、範囲 −1〜1・間隔 0.5・補助目盛り 5・参照線 0.25 を「Apply」すると `/api/view` が 1 回走り、2 つのパネルの y 軸に同じ範囲・目盛り・補助目盛り（0.1）と横線が付くこと、Esc で閉じること、プロット領域のダブルクリックで全体図の範囲に戻り、目盛りと線は残ること、間隔を空にして線を削除すると plotly の自動の目盛りに戻ること、カテゴリの x 軸のダブルクリックではダイアログが開かないことを確かめた（E2E は `tests/e2e/test_scatter.py` の `test_a_double_click_on_a_numeric_axis_sets_its_range_ticks_and_lines`。カテゴリの軸は Issue #127 から角度だけのダイアログを開き、`test_a_double_click_on_a_categorical_axis_opens_its_angle_alone` に置き換え、Issue #154 で同じことを確かめる `test_axis_tick_angle.py` の `test_a_categorical_axis_sets_the_angle_alone` にまとめた）。スクロールする図で右端まで横にスクロールし、左と下の帯の目盛りのダブルクリックで y と x のダイアログが開き、最小値・最大値が軸の範囲と同じ数であることも E2E（`test_the_strips_of_a_scrolled_grid_open_the_axis_dialog`）で確かめた。左のパネルの右端（右のパネルの y 軸のドラッグ領域の上）のダブルクリックでは開かないことも確かめた（調べたスクリプトは作業後に削除）。数値の軸かどうかは単体テスト（`tests/server/test_figure.py`）。
- 未確認：exe（WebView2）でのダイアログと色の入力欄（`<input type="color">`）の見た目。

- 対数の軸（「軸の対数表示」）ではダイアログを開かず、目盛り・参照線も付けない（図の meta の `x_numeric`・`y_numeric` が対数の軸を除く）。ダブルクリックは plotly の自動範囲のまま。理由：ダイアログの範囲・間隔・参照線は線形の値で、対数の軸の指数（plotly の範囲）とは単位が違う。対数の軸での範囲・目盛りの入力は #74 の範囲の外として残す。

#### 日時系の軸の設定（2026-11-11 実装。Issue #126）

`Datetime`・`Date`・`Time` の列の軸と、線形表示の `Duration` の列の軸でも、同じダイアログで範囲・目盛り・参照線を設定する。開く位置（X の目盛り領域、Y の左余白、スクロールする図の固定帯、facet・Wrap・第 n 軸の列の判定）、OK・Apply・Cancel・Enter・Esc、列別の保持、Reset axes での扱いは数値の軸と同じ。

| 項目 | 決定 | 理由・備考 |
|---|---|---|
| 対象（`axisKind`） | meta の `temporal` が `datetime`・`date`・`time` の列と、`duration` で `x_log`・`y_log` が偽の列。カテゴリ・対数・X が空のときの帯は従来どおり開かない | Duration の対数表示では値の単位が指数になる。対数表示中は設定を描かず（列別の設定は残す）、線形表示に戻すと再び描く |
| 範囲・参照線の入力（`temporal.js` の `readAxisValue`。参照線の値の編集（Issue #304）も`Add`と同じこの読み方） | Datetime・Date：`2026-10-31 12:34:56.123456`（区切りは空白か `T`。日付だけは 0 時。時刻は 0〜23 時）。Date も日中の時刻を受け付ける。Time：符号付きの累積時間（`-00:01:00`、`24:01:00`。符号は時刻全体）。Duration：有限の秒数（欄の横に「秒」）。分・秒は 0〜59、小数秒は 1〜9 桁。タイムゾーンの接尾辞、実在しない日付、不正な時刻、空欄は欄の横に理由を出す。Time は 0000〜9999 年の日付の軸に載る範囲（`dateText` が書ける範囲）に限り、それを超える累積時間（非有限を含む）は`The duration is too large`とする | ズーム・パンした範囲（Date の日中、Time の 0 時前・24 時以降）をそのまま編集できるようにする。フィルタの入力（`parseTemporal`）とは別の関数にした |
| 範囲・参照線の表示（`axisText`。参照線の値の編集の欄にも一覧と同じこの文字を入れる。Issue #304） | マイクロ秒に丸め、末尾の 0 を省く。Date は 0 時なら日付だけ。Time は符号と 24 時以降の時間をそのまま出す | |
| 初期値のままの端 | 開いたときの欄の文字列と内部値を組で持ち（`readFields` の `known`）、文字列が変わっていなければその内部値を使う。適用に成功したら、そのときの文字列と値に置き換える | 表示はマイクロ秒に丸めるので、読み戻すと深いズームの範囲が変わり、編集せずに適用しただけで `/api/view` が走ってしまう |
| 範囲の反映 | 数値の軸と同じく、列の最初の軸の `range` を `Plotly.relayout` で変えて `/api/view` に乗せる。日付の軸では `plotlyRange`（`dateText`）で日時の文字列にして渡し、反転中の軸は反転したまま | plotly は日付の軸の数値をブラウザーの現地時刻で読む（「日時の列」） |
| 主目盛り | `Interval` の数値と、隣の単位（ミリ秒・秒・分・時間・日・週）。1 日は 24 時間、1 週は 7 日（168 時間）で固定。plotly へは `tickmode: "linear"`、`dtick` を日付の軸はミリ秒、Duration は秒で渡し、`tick0` は日付の軸が `1970-01-01 00:00:00`（Time は 0 時）、Duration が 0。間隔が空なら plotly の自動目盛り（単位だけ変えても変わらない）。変換後の間隔が 0 以下・非有限ならエラー | 暦に沿った月・年の間隔は「暦単位の目盛り間隔」。起点の指定は対象外。ラベルの書式は plotly の自動のまま（数値の軸の`Format`は出さない） |
| 単位の初期選択（`drawnUnit`） | 固定間隔があればその単位。無ければ描画済みの軸の `_fullLayout` の `dtick`（日付の軸はミリ秒、Duration は秒）以下で最大の単位、ミリ秒未満はミリ秒、`M<n>` の月・年刻みは「暦単位の目盛り間隔」のとおり。取れなければ Date は日、ほかは秒 | |
| 補助目盛り | 主目盛り 1 間隔の分割数で、2〜10 の整数（数値の軸は従来どおり 2〜100）。`minor` に主目盛りと同じ `tick0` と `dtick / n` を渡す | |
| 参照線 | 日付の軸は `dateText` の文字列、Duration は秒数を shape の座標にする。既定は黒の破線 | |
| 左余白 | 目盛り・参照線の変更は再集約しない。Y のラベル幅で左余白が変わるときだけ、数値の軸と同じ `followMargin` のリサイズ処理で集約し直す（ズーム中は `/api/view`） | |

- 確かめたこと（2026-11-11、Chrome（playwright）の E2E、JST のブラウザー。`tests/e2e/test_dates.py`）：4 型 × X・Y で、X の目盛り・Y の左余白のダブルクリックで対象列のダイアログが開き、欄が今の範囲であること、編集せずに適用しても範囲もリクエストも変わらないこと、小数秒付きの Datetime、日中を端にした Date、`-00:01:00`〜`24:01:00` の Time、負の値を含む Duration の範囲が `/api/view` に送られて軸の範囲になり、参照線が意図した軸座標に出て、全体図に戻すと範囲が戻り線が残ること（`test_a_temporal_axis_sets_its_range_and_reference_lines`）。ミリ秒以下のズームを編集せず OK しても範囲が同じでリクエストが無いこと、反転中の範囲の変更で向きが残ること（`test_a_range_left_as_written_keeps_a_deep_zoom_and_a_reversed_axis_its_direction`）。存在しない日付、不正な時刻、タイムゾーン、空欄、最小値 ≥ 最大値、不正な間隔・分割数（1・11・1.5）、不正な参照線、日付の軸を超える Time（309 桁の時間、±100000000000000 時間）が各欄で拒否されること（`test_wrong_fields_of_a_temporal_axis_tell_why_and_change_nothing`）。15 分・3 分割で facet の 2 パネルに 5 分の補助格子が出て、2・10 分割を受け付け、1 週が 7 日で描かれ、目盛り・参照線だけでは集約せず、開き直し・全体図・別のグラフで保持し、単位だけでは自動のまま、消すと自動に戻ること（`test_temporal_ticks_and_their_minor_splits_draw_on_every_panel_and_stay`）。ズームに応じて単位の初期選択が秒・日・月か年（`M` 系）に変わり、Duration の `dtick` を秒として読むこと（`test_the_unit_of_an_automatic_interval_follows_the_ticks_drawn`）。対数表示の Duration ではダイアログを開かず設定を描かず、線形に戻すと描くこと（`test_a_log_duration_hides_its_settings_until_linear_again`）。スクロールした図の固定帯と、2 つの Y 列の各行の余白で対象列のダイアログが開くこと（`test_the_strips_and_the_rows_of_temporal_axes_open_their_columns`。Issue #154 で削除した。帯と行の当たり判定は数値軸の `test_the_strips_of_a_scrolled_grid_open_the_axis_dialog`・`test_each_panel_row_of_the_margin_opens_its_own_column` で確かめる）。参照線だけの変更では集約せず、ミリ秒の目盛りで Y のラベルが広がると左余白が広がり、同じ範囲で集約し直すこと（`test_finer_ticks_of_a_temporal_y_widen_its_margin`）。
  - 2026-11-13（Issue #154）：値の読み書き（`readAxisValue`・`axisText`・plotly の日付の文字列の往復）は `tests/js/test_temporal.py`、ダイアログの検証・目盛りの属性・単位の選び方・log の duration は `tests/js/test_axisdialog.py` へ移した。E2E には範囲と参照線の at×X と took×Y、反転軸で範囲を打っても反転のまま、全体表示と新しい図でも目盛りと線が残ること、を残す。

#### 暦単位の目盛り間隔（2026-11-11 実装。Issue #128）

`Datetime`・`Date` の X・Y 軸では、主目盛りの間隔の単位に「月」「年」も選べる。各月・各年の境界（月の日数・うるう年に沿う）に格子線を置くため。`Time`・`Duration` には出さない（Time は 1 日の範囲、Duration は秒数の軸）。

| 項目 | 決定 | 理由・備考 |
|---|---|---|
| 入力（`readCount`） | 前後の空白を除いて十進数字だけの正の整数。0・負数・小数・指数表記と、月数（年は 12 倍）が `Number.isSafeInteger` でない値は`Enter a positive integer`。入力エラー時は OK・Apply で他の変更も反映しない | 固定間隔の分割数の上限 10 は主目盛りの間隔には掛けない |
| 主目盛り（`tickAttributes`） | `tickmode: "linear"`、`tick0` は固定間隔と同じ `1970-01-01 00:00:00`（`dateText(0)`）、`dtick` は月が `M<n>`、年が `M<12n>`。ラベルは plotly の自動 | 3 か月刻みは 1・4・7・10 月、2 年刻みは偶数年の 1 月 1 日。タイムゾーン付き Datetime は列の現地時刻の座標（「日時の列」）なので現地の暦に揃う。パン・ズーム・反転・再描画で起点は変わらない |
| 補助目盛り | 月・年の選択中は分割数の欄の位置に`Show a minor tick every month`・`Show a minor tick every year`のチェック（初期値オフ）。有効な間隔が 2 以上のときだけ操作でき、オンなら `minor` に同じ `tick0` と `M1`・`M12`、`showgrid: true` | plotly 4.1.1 は主目盛りと同じ値の補助目盛りを除く（`calcTicks`。主・補助の `ticks` の内外が違うときを除く）ので、5 か月刻みなら主目盛りの間に 4 本、2 年刻みなら 1 本 |
| 設定の持ち方 | 列別の設定は固定間隔と同じ `{dtick, unit, minor}`。暦単位では `unit` が `month`・`year`、`minor` は補助目盛りのときに分割数としての `dtick`（1 単位ごと）、無ければ null | 保存するのは適用した方式だけ。暦単位を保存した列のダイアログでは分割数の欄は空 |
| チェックと分割数 | 別々の入力。単位を切り替えても相互に変換しない。間隔が空欄・無効・1 の間はチェックを無効にするが状態は保ち、有効な間隔に戻せば復元する。空欄か 1 で適用したらチェックを外す | |
| 単位の初期選択（`drawnUnit`） | 間隔を保存していなければ、描画中の `dtick` が `M<n>` のとき n が 12 の倍数なら年、それ以外は月（暦単位の無い軸では週）。間隔欄は空のまま。保存済みなら保存した数値と単位（12 か月は 12 か月） | 単位だけを変えて適用しても自動のまま |
| 反映 | 固定間隔と同じ `decorate`・`decorationUpdate` の経路で、同じ列のパネルすべてに描く。固定帯のラベルは `sticky.js` の主目盛り（`_vals` の補助目盛り以外）。目盛りだけの変更は集約せず、Y のラベル幅で左余白が変わるときだけ既存のリサイズ処理 | 暦単位の設定が日付の軸以外に当たったとき（同名の列が別の型になったなど）は plotly の自動目盛り |

- 確かめたこと（2026-11-11、Chrome（playwright）の E2E、JST のブラウザー。`tests/e2e/test_dates.py`）：Date の X に 5 か月刻みと補助目盛りを適用すると、主目盛りが 1970-01 から 5 か月ごとの 1 日 0 時、主目盛りの間に各月 1 日の補助格子が 4 本ずつで主目盛りと重ならず、2027-02・2027-03・2028-02・2028-03 の各 1 日に目盛りがあり、`/api/view` などの集約が無く、開き直すと設定が出ること（`test_calendar_ticks_of_a_date_x_follow_the_months`）。America/New_York の Datetime の Y（col の facet 2 パネル、800×600 でスクロールする図）に 2 年刻みと補助目盛りを適用すると、両パネルで偶数年の 1 月 1 日 0 時（現地時刻の座標）に主目盛り、奇数年に補助格子が出て、軸反転・2 回の範囲変更・X 列の差し替えの後も同じで、固定帯の Y ラベルが主目盛りのラベルと一致すること（`test_calendar_ticks_of_a_zoned_y_stay_on_its_local_years`）。0・−1・1.5・1e2・9007199254740992 か月・750599937895083 年を拒否して参照線も反映せず、750599937895082 年と前後に空白のある 3 を受け付けること、チェックが 1・空欄で無効になり状態を保って戻ること、週の分割数とチェックが互いに変わらないこと、チェックを外す・1・空欄の適用で補助格子が残らず、1・空欄の適用後はチェックが外れること、12 か月が 12 か月として開き直せ、集約が無いこと（`test_wrong_calendar_intervals_and_the_minor_check`）。自動の `M3`（2 年の範囲）で月、`M12`（6 年）・`M24`（10 年）で年が初期選択され間隔欄が空、単位だけ変えて OK しても自動のままであること（`test_automatic_calendar_ticks_pick_their_unit`）。Time・Duration の単位に月・年が無いこと（`test_times_and_durations_have_no_calendar_units`）。
  - 2026-11-13（Issue #154）：暦の単位の目盛りの属性・間隔の検証・補助目盛りのチェック・単位の選び方は `tests/js/test_axisdialog.py` へ移した。E2E にはタイムゾーン付きの Y の年の目盛りを残す。

#### 目盛りラベルの角度（2026-11-11 実装。Issue #127）

X・Y の線形の数値の軸とカテゴリの軸で、主目盛りのラベルの角度を「軸の設定」の`Ticks`区画の`Label angle (°)`で指定する。水準名の長いカテゴリの軸やラベルの密な数値の軸を読みやすくする。

| 項目 | 決定 | 理由・備考 |
|---|---|---|
| 対象（`hasAngle`） | 線形の数値の軸（`axisKind` が `number`）とカテゴリの軸（meta の `axis_levels` にある列。X が空のときの帯を除く）。日時系・対数・X が空のときの帯・カラーバーは対象外 | 日時系は #126 のダイアログで、角度の欄を出さない |
| 開き方（`dialogKind`） | 数値の軸は従来のダイアログ。カテゴリの軸は同じダイアログを開き、角度以外の入力・選択・参照線の操作を表示したまま `disabled` にしてグレーアウトする（`.axis-dialog .off`）。無効な欄はキーボードでも編集・フォーカスできず、検証・保存しない。開いたときは角度の欄にフォーカスする | クリック・描画・適用の判定は `dialogKind`・`hasAngle` に一本化した |
| 入力（`readAngle`） | 前後の空白を除いた半角の符号付き整数（`^[+-]?[0-9]+$`）で −90〜90（両端を含む）。空欄は自動（plotly の既定）で、明示した 0° と区別する。範囲外・小数・数値以外・全角数字は欄の横に`Enter an integer from −90 to 90`を出し、ダイアログ内のほかの変更も反映しない | 0° は水平、正は画面上で時計回り（plotly の `tickangle` と同じ向き） |
| 操作 | 「Apply」は反映して開いたまま、「OK」と角度の欄の Enter は反映して閉じる。Cancel・Esc は最後の適用からの編集を捨てる。開き直すと適用済みの値を出す。空欄を適用するとその軸だけ plotly の自動に戻る | 数値の軸の既存の操作と同じ |
| 保持（`axiscontrols.js` の `AxisControls` の `#angles`） | ページ内で役割（X・Y）と列名の組ごと。同じ列の X と Y は別々。facet・Wrap の同じ役割の同じ列の全パネルで共有し、第 n 軸の別の列には伝えない。ズーム・パン・Reset axes・同じ役割への置き直し・再描画で残り、ページの再読み込みで消える。対数表示の間は描かず（設定は残す）、線形に戻すと描く | 目盛り・参照線の列別の設定（`#settings`）とは分けた |
| 描き方 | 通常の図は `decorate`・`decorationUpdate` で対象のパネルの軸に plotly の `tickangle` を足し、解除は `null` で属性を除く。スクロールする図の左・下の固定帯（`sticky.js`）は HTML のラベルを CSS の `rotate` で回す。下の帯は目盛りに近い端（時計回りは先頭、反時計回りは末尾）の高さの中央を軸にして目盛りの横座標に置き、回転した角が軸から 3px より上に出ないよう下げる。左の帯は末尾の中央を軸にして目盛りの高さに置き、角が軸から 4px の間を越えないよう左へずらす。0° の X は従来どおり目盛りの中央。空欄の自動は通常の図・固定帯とも従来のまま | |
| 余白 | 下余白は 30px 以上で、角度を指定している外側（各パネル列の最下段）の X 軸の主目盛りの描画後の境界から求める（`leftmargin.js` の `neededBottom`。固定帯は `StickyLabels.labelsHeight`）。Y の左余白は #104 の計測（`neededMargin`。固定帯は回転後の境界と帯の右端の差、`labelsWidth`）に、角度を指定しているカテゴリの Y の主目盛りも入れる。どちらも最大値に端の 2px を足して切り上げる。下余白の上限は描画領域の高さから上余白（30px。2026-12-06 までは 54px）とスクロールバー（17px）を引いて 1px 残る高さ（`ddviz.shared.layout.bottom_margin`、ページは `fitBottom`）で、30px を下回らない。上限に達する狭い表示や、スクロールで表示領域の端にかかるラベルは切り抜きを許容する | カテゴリのラベルの間引き・省略（`bandticks.js`）は図の寸法に対する既存の規則のまま。2026-12-05 から、下余白の高さを手で決めたときは、角度を付けたカテゴリの X を下余白に合わせて切る（「目盛りラベルの領域のドラッグ」） |
| 余白の受け渡し | 左余白と同じく、`/api/plot`・`/api/view`・`/api/overview` の `margin_bottom` → `ScatterSpec.margin_bottom` → `GridLayout.margin_bottom`（`y_domain`・パネルの高さ・スクロールの要否）、`wrap_columns`、`facet_grid`、集約と範囲選択の画素数、図の `margin.b`、facet の見出しの高さ、meta の `margin_bottom`。`measureMargin` が左右両方を測り、どちらかが変われば既存のリサイズの経路（`onResize`）で表示中の範囲を集約し直す。一連の操作の中では広げる方向にだけ補正する（#104 と同じ） | 図枠・画像・ホバー・範囲選択は plotly の軸の位置から求めるので追従する |
| 角度だけの変更 | 余白が同じなら `Plotly.relayout` だけで、`/api/plot`・`/api/view`・`/api/overview` を呼ばない。表示範囲・反転・選択はそのまま | |
| 開く位置 | 従来の軸のドラッグ領域・Y の左余白・固定帯に加え、回転したラベルが plotly のドラッグ領域や Y の左余白（`yMarginAt`）を越えて伸びた部分（X は下、Y はパネルの上下）も、表示中のラベルの境界の中ならその軸として開く（`labelAt`。プロット領域の中は除く。Y はクロスレビューの指摘で追加）。固定帯ではラベルの境界の中を、そのラベルのパネルの軸として先に判定する | |

- 確かめたこと（2026-11-11、Chrome（playwright）の E2E `tests/e2e/test_axis_tick_angle.py`。合成データ 2,000 行）：カテゴリの X で角度以外がすべて無効、角度の欄にフォーカスし、45° を適用しても範囲が変わらないこと（`test_a_categorical_axis_sets_the_angle_alone`）。−90°・−45°・0°・45°・90° が数値の X・Y の `tickangle` と SVG の `rotate` になり、空欄で属性が消えて下余白が 30px に戻ること（`test_the_angles_draw_as_set`）。−91・91・22.5・`abc`・全角の `４５`・`+-4`・`1e1` は OK・Apply・Enter のどれでも欄にエラーが出て、同時に入れた間隔も反映しないこと、` +90 ` は受け付けること（`test_wrong_angles_tell_why_and_change_nothing`）。Apply・Enter・OK・Cancel・Esc・開き直し（`test_apply_ok_enter_cancel_and_esc`）。ズーム中に余白の変わらない角度を X・Y に付けても集約の要求が無く、範囲が変わらないこと（`test_the_angles_draw_as_set` の冒頭。Issue #154 で `test_an_angle_alone_asks_nothing` をまとめた）。同じ列を X と Y に置いて facet と 2 つ目の Y 列を足し、X 30°・Y −20° がその列のパネルだけに付き、ズーム・プロット領域のダブルクリック・置き直しで残ること（`test_x_and_y_of_one_column_keep_their_own_angles`）。対数表示の間は角度を描かずダイアログも開かず、線形に戻すと 45° が戻ること（`test_a_log_axis_hides_its_angle_until_linear`）。1200 × 900 で長い水準の X を 90°、続けて −90° にすると下余白が 100px を超えて `/api/overview` で集約し直し、ラベルが図の下端から 2px 以上内側に収まり、図枠の下端が余白と一致し、画像が描画域の中にあり、回転したラベルの下端付近からダイアログが開き、空欄で 30px に戻ること（`test_long_x_labels_at_90_fit_the_bottom_margin`）。長い数値の Y を 90°・−45° にすると左余白が水平のときより狭くなり、ラベルが左端から 2px 以上内側にあること（`test_a_turned_y_sets_the_left_margin`）。縦横にスクロールした図で、固定帯のラベルが `rotate(60deg)`・`rotate(-30deg)` で回り、下の帯・左の帯の中に収まり、回転した X ラベルの先端付近と Y ラベルからダイアログが開くこと（`test_the_strips_of_a_scrolled_grid_turn_their_labels`）。日時の軸のダイアログに角度の欄が無く、X が空のときの帯ではダイアログを開かないこと（`test_temporal_axes_and_the_one_band_have_no_angle`）。下余白の上限・既定値・スクロール時のパネルの寸法は `tests/shared/test_layout.py`、図と meta は `tests/server/test_figure.py`、要求からの受け渡しは `tests/server/test_app.py`・`tests/server/test_derive.py`。
  - 2026-11-13（Issue #154）：角度の検証（`readAngle`）と、log・時間軸・一本帯で角度が無いこと（`dialogKind`・`hasAngle`・`decorate`）は `tests/js/test_axisdialog.py` へ移した。E2E の検証は `test_apply_ok_enter_cancel_and_esc` の 1 値だけ。
- 残る制限：回転したラベルどうしの重なりは解消しない（対象外）。カテゴリのラベルの間引き・省略は水平のときの規則のまま（下余白の高さを手で決めたときを除く。「目盛りラベルの領域のドラッグ」）。
- 未確認：exe（WebView2）での回転したラベルと固定帯の見た目。

### 目盛りの表記（2026-11-08 決定・実装。Issue #107）

線形の数値の軸は、表示範囲に応じて目盛りが自動で指数表記になり、返済額の `100,000` が `1e+5` と出た。「軸の設定」の`Ticks`区画で、列ごとに目盛りのラベルの表示形式を選べる。

- 入力：`Ticks`区画の間隔・補助目盛りの数に続けて`Format`（自動・小数・指数・パーセント）、`Decimal places`、`Thousands separators (,)`のチェック。形式が使わない項目は無効にする（小数桁数は自動で無効、3 桁区切りは指数で無効）。無効にしても入力済みの値とチェックは消さず、形式を戻すと再び表示する。小数桁数は 0〜15 の整数（数字だけ。空・範囲外・`1.5`・`-1` は欄の横に`Enter an integer from 0 to 15`で、他の欄の変更も含め何も適用しない）。無効の項目は確かめず保存もしない（`readFields`）。初回は自動・区切りなしで、小数桁数は設定がなければ 2 を表示する。
- 描き方（`axisdialog.js` の `formatAttributes`。`decorate` と `decorationUpdate` で目盛りの属性と一緒に足す）：
  - 自動：サーバーの `exponentformat: "e"` のまま、plotly の表示範囲による指数の切り替え。3 桁区切りは `separatethousands: true`（4 桁の値にも区切りが入る）。
  - 小数・指数・パーセント：plotly の `tickformat`（d3-format）の `f`・`e`・`%` に桁数を付ける（`,.0f`、`.2e`、`,.2%`）。区切りは `,` の指定。指数の指数は目盛り値ごとに d3-format が決め、丸め・数値の範囲は同梱 plotly（4.1.1）の d3-format のまま。
  - 自動に戻すと `tickformat`・`separatethousands` を null にして plotly の既定に戻す。自動かつ区切りなしで、間隔・補助目盛り・参照線もなければ、列の設定を消す（`isEmpty`）。
- 表記は主目盛りのラベルだけ。範囲・間隔・参照線の入力、軸上の位置、ホバー、選択・フィルタ・集約の値は元の単位のまま。スクロールする図の左・下の帯は plotly が作ったラベルの文字（`_vals` の `text`）を出すので同じ表記になる。保持・連動は目盛りと同じ（列の名前ごと、facet・Wrap・X と Y の両方。ズーム・全体図に戻す・図の作り直しで残る。リロードで消える）。
- 再集約：表記だけの適用は範囲が同じなので `Plotly.relayout` だけで、集約の要求は出さない。ラベルの幅が変わって Y の左余白（Issue #104）が変わると、余白の変更として大きさの変更と同じ経路で 1 回集約し直す（全体図なら `/api/overview`、そうでなければ `/api/view`）。
- 確かめたこと（2026-11-08。Chrome、playwright の E2E `tests/e2e/test_axis_format.py`。合成データ 2,000 行）：約 94,000〜107,000 の Y が初めは `1e+5`、小数・0 桁・区切りで `100,000` になり、`/api/plot` は呼ばれず、余白が変わらなければ集約の要求もない（変われば 1 回）。X だけの表記の変更（自動・区切りで `1,000`）は要求なし。不正な桁数（`16`・空・`1.5`・`-1`・`a`）では間隔の変更も適用されない。Cancel と Esc は未適用の変更を捨て、開き直すと適用済みの形式・桁数・チェックが出る。指数・2 桁で `5.00e+3`・`3.50e+4`、パーセント・2 桁で 0.015 が `1.50%` になり、0.015 の位置と参照線の位置は変わらない。同じ列は facet の全パネルと、X に置いたときの X 軸にも付き、他の列には付かない。ズーム・全体図に戻す・スクロールする図の左の帯でも `100,000`。自動・区切りなしに戻すと `tickformat` が消え `1e+5` に戻る。E2E はラベルの文字列と plotly の属性で確かめ、文字幅には依存しない（余白の変化の有無で要求の数の期待を分ける）。
  - 2026-11-13（Issue #154）：書式ごとに使える欄・桁数の検証・`formatAttributes` は `tests/js/test_axisdialog.py` へ移した。E2E は、適用で 100,000 と出て集約しないこと・余白が追うこと、パーセントで範囲と線の位置が変わらないことを 1 本で確かめる。
- 対象外：日付・日時・時刻・Duration・カテゴリ・対数の軸、カラーバーとホバーの書式、工学表記、SI 接頭辞、通貨記号、任意の書式文字列。

### 軸の対数表示（2026-11-05 決定・実装。Issue #90）

数値と Duration（秒）の X・Y の列の軸を、目盛りのラベルの右クリックのメニュー（`static/js/axismenu.js`）で、線形と常用対数（底 10）に切り替えられる。

- 入口：plotly の目盛りのラベル（軸のドラッグ領域。「軸の設定」の `axisAt`）と、Y 軸の左の余白全体（「軸の設定」の `yMarginAt`。Issue #103）と、スクロールする図の左・下の帯の目盛り（`StickyLabels.axisAt`）の右クリック。図の中央、facet の見出し、D&D のチップでは今までどおり（図の中央は図のメニュー）。メニューの見出しは`X axis: <column>`、項目は`Log scale`（チェックで対数）。形と閉じ方は `.scale-menu` にそろえた（項目の選択、外のクリック、Esc）。日時・日付・時刻・カテゴリの列と X が空の帯では項目をグレーアウトし、押しても何もしない（`x_loggable`・`y_loggable`）。
- 設定の持ち方：ページが役割（X・Y）と列の名前ごとに持つ（`static/js/axisscale.js` の `AxisScales`）。facet と Wrap の同じ列の軸は連動し、同じ列でも X と Y は別。列を外して置き直しても、同じ役割なら戻る。描画の要求（`POST /api/plot`）の `axis_scales`（`{"x": {"列": "log"}, "y": {}}`）で、今その役割に置いた列の対数だけを送る。Load は起動時だけで、設定はページの中だけに持つので、再起動で消える。
- サーバー（`ddviz.shared.axisscale.parse_axis_scales`）は形・値（`linear`・`log`）・置いた列・型（数値か Duration）を確かめ、違えば 400。`ScatterSpec.log_x`・`log_y` に役割ごとの対数の列を持ち、View・manifest・図の meta（`x_log`・`y_log`）に引き継ぐ。
- 位置：対数の軸の上では、値の位置はその log10（`ddviz.compute.axisposition.position`）。範囲（View・manifest・図の meta の `x_ranges`）とビンは、その列が対数の軸ならこの位置（指数）で持つ。plotly の log 軸の範囲（`range`）も指数なので、ページの画像・ホバーは線形の軸と同じ計算のまま動く。ただし範囲選択の矩形（`plotly_selected` の `event.range`）と plotly の選択の枠（`layout.selections`）は log 軸でも値なので（2026-11-05 に Chrome で確認。クロスレビューの指摘）、ページは矩形を受け取るときに指数へ直し（`boxRange`）、枠を描き直すときに値へ戻す（`boxselection.js` の `BoxSelection.withBox`）。ページからサーバーへ送る表示範囲（`/api/view`）と選択の矩形（`/api/selection`）だけは、値（指数の 10 のべき。昇順。0 へのアンダーフローと無限大へのオーバーフローだけを最小・最大の正の double にする。指数を一律に切り詰めると、5e-324 のような有限の正の値が他の軸のズームで範囲から落ちた。クロスレビューの指摘）で送り、サーバーが位置に直す（`axis_positions`、`ddviz.server.derive.box_selection`）。正でない値の範囲は 400。
  - 0 以下・非有限の値は対数の軸の位置を持たない（log10 が NaN・-inf になり、有限の位置の条件で落ちる）。この除き方は各パネルの X・Y の組に効き、同じ列を線形で置いた別のパネルや別の列のパネルの行は除かない。
- 範囲：全体図の対数の軸の範囲は、ローカルフィルタの条件に合う行の正の有限値の最小と最大の指数に、幅の 2% の余白を付けたもの（1 種類の値なら ±0.5）。余白は 10 のべきが正の有限の double に収まるように、指数 −323〜308 で止める（`padded_log_range`）。線形の軸の範囲も 2026-11-16 からフィルタ後の行に合わせる（それまでは全行。「フィルタ後の軸範囲と軸範囲の固定」）。理由：対数の軸は正の値だけを描くので、フィルタで除いた行の値で範囲を広げると、描く行の無い桁が並ぶ。
  - 全体図で、対数の軸の列に全行でも正の値が無ければ集約を断る（`NoPositiveValuesError`。子プロセスのエラーの名前で見分け、`/api/plot` が 400 で「<X/Y> の <列名> に正の値がないため、対数表示に切り替えられません」を返す）。ページは今の図・選択・設定を残し、フッタにこの理由を出し、チェックを戻す。
  - フィルタで正の値が無くなっただけなら（全行には正の値がある）、範囲を保つ軸でなければ全行の正の値の範囲で、0 行で描く。線形には戻さない（2026-11-16、Issue #228 から。それまでは、全体図では断り、View では直前の範囲を保った）。
- 非正の値の警告：対数の軸の列に、フィルタの条件に合う行の中で 0 以下の有限値があれば、フッタに「対数表示のため、<X/Y> の <列名> の0以下の値を持つ行を描画対象から除外しています」（複数なら「、」で並べる）。進捗・行数の表示とは別の欄（`#log-warning`）で、ホバーの容量の警告と並ぶ。有無は対数の軸の列ごとに 1 回の走査（正の値の最小・最大と同じ問い合わせ。`foundranges.log_axes`）で、除いた件数は数えない。表示範囲の集約（ズーム・パンと、大きさやフィルタを変えた全体図）は、同じフィルタの全体図か表示範囲の集約の結果から有無を引き継ぎ、走査しない（2026-12-15。Issue #735。`View.nonpositive`）。除外の行（「自動範囲から除外する行」）が違っても引き継ぐ。有無はフィルタの行すべてで判定するので、除外によらない。走査を飛ばすのは自動範囲も引き継ぐときだけで、自動範囲を求め直すとき（ズーム中に除外の行を変えた直後など）は今までどおり走査する。フィルタを変えた最初の表示範囲の集約は走査し直すので、フィルタで 0 以下が無くなれば消える。
- 切り替え：新しいグラフとして集約し直す（`/api/plot`）。結果が来るまでは今の図と選択を残し、来たら選択を解除して表を閉じる。切り替えた列の軸だけが全体の範囲になり（座標が変わるため）、他の列の軸は、図の編集と同じく画面の範囲を引き継ぐ（「ズーム・パン」の「図の編集」。2026-11-13、Issue #170 で共通の処理にした）。全体図に戻す操作（Reset axes、図のダブルクリック）は、対数の設定を残したまま全体図に戻る。連続した操作は今までどおり世代の番号で古い結果を捨てる。
- 箱ひげ図と平滑線：対数の軸で描ける行（正の値）の値そのもので、今までどおり四分位・ひげ（`box_stats`）と平滑線（GCV・csaps・lowess）を求め、描くとき（`static/js/boxes.js`・`smooth.js`）に位置へ直す。対数の空間で計算し直さない。外れ値の判定も値で行う。平滑線は x が対数なら正の値の範囲（値）でビンに分ける。推定値が 0 以下・非有限の点では線を切り、離れた区間を直線でつながない。
- 保存（CSV・Parquet）：元の値のまま書く。`Drawn rows` では、対数の軸で 0 以下の値の行は描かないので含めない。
- `Axis settings`のダイアログは対数の軸では開かない（上記）。
- 確かめたこと（2026-11-05）：単体テスト（`tests/compute/test_log_axes.py`、`tests/shared/test_axisscale.py`、`tests/server/test_app.py`）で、1・10・100 が X だけ・Y だけ・両方の対数の軸で等間隔のビンに入ること、0 以下・null・inf の行が対数のパネルだけから除かれ、別の X 列の線形のパネルには残ること、フィルタで 0 以下が無くなると警告が消えること、同じ列の X（対数）と Y（線形）が別の範囲になること、正の値が無ければ断ること（API で 400 と理由）、フィルタで正の値が無くなった View が範囲を保って 0 行になること、1 種類の値・1e-300〜1e300・5e-324〜1e308 で範囲が有限になること、箱の四分位が正の値そのものから求まること、y = x の平滑線が値の空間で y = x に乗ること、値の矩形（逆順でも）の選択が位置に直って行を選ぶこと、保存の境界が値の昇順で行の値を挟むこと、`axis_scales` の誤り（形・値・置いていない列・カテゴリ・日時）が 400 になることを確かめた。Chrome（playwright）の E2E（`tests/e2e/test_axis_menu.py`）で、x の目盛りの右クリックでメニューが開き、対数に切り替えると x 軸が log になり、y のズームが残り、フッタに警告が出ること、ズームの `/api/view` が値（0.1〜1）を送ること、Box Select の実際のドラッグで `/api/selection` に枠の端の値が送られ、表が開き、plotly の枠が値のまま残り、別の軸のズームで描き直しても同じ値に残ること、Reset axes で対数が残ること、線形に戻すと警告が消えること、コンソールのエラーが無いこと、カテゴリの軸では項目がグレーアウトし、Esc で閉じ、図の中央は図のメニューのままであることを確かめた。
- 未確認：E2E での帯の目盛りの右クリック、ホバー・箱ひげ図・平滑線の画面上の位置、第 n 軸と facet の画面での連動。対数＋軸の反転は「軸の向きの反転」で確かめた。1 億行での全体図の警告の走査の時間（表示範囲の集約の分は zoom-pan.md「対数の軸のズームの集約」で測った）。

### 軸の向きの反転（2026-11-05 決定・実装。Issue #91）

数値・日時（Datetime・Date・Time・Duration）・カテゴリの X・Y の列の軸の向きを、目盛りのラベルの右クリックのメニュー（`static/js/axismenu.js`。「軸の対数表示」と同じメニュー）の`Reverse`（チェックで反転）で切り替えられる。X は大きい値が左、Y は大きい値が下になる。

- 入口・見た目：「軸の対数表示」と同じ（plotly の目盛りのラベルと Y 軸の左の余白全体と、スクロールする図の左・下の帯の目盛り）。項目は全ての型で使える。X が空の帯（列が無い）では`Log scale`と共にグレーアウトする。
- 設定の持ち方：ページが役割（X・Y）と列の名前ごとに持つ（`static/js/axisdirection.js` の `AxisDirections`）。facet と Wrap の同じ列の軸は連動し、第 n 軸は列ごとに別、同じ列でも X と Y は別。列の並べ替え・置き直し（同じ役割）・色・Symbol・facet・フィルタ・要素・大きさの変更・Reset axes・図のダブルクリック・対数の切り替えで残る。Load は起動時だけで、設定はページの中だけに持つので、再起動で消える（設定ファイル・localStorage には書かない）。
- 向きはページだけの表示の状態：ページの中の範囲（表示範囲、選択の矩形、全体図との比較、`/api/view`・`/api/selection` へ送る範囲、軸の設定のダイアログの最小値・最大値）は常に元の単位の昇順のまま。plotly へ範囲を渡すところ（図を描く `draw`・`plot`、対数の切り替え後の範囲の戻し、ダイアログの範囲）でだけ、反転した列の軸の範囲を降順にする（`oriented`。plotly は降順の範囲の軸を反転して描く）。plotly から読む範囲は昇順に直す（`ascending`。`shownRanges`、`boxRange`）。理由：サーバー・worker・画像・選択の結果をそのまま使い回せ、反転だけでは集約し直さない。
- 切り替え：図の今の範囲のまま、その列の軸の範囲の向きだけを `Plotly.relayout` で変える。`/api/plot`・`/api/view`・`/api/overview`・`/api/selection` を呼ばず、選択と表も残る。全体図に戻す操作（Reset axes、図のダブルクリック）は plotly が昇順の範囲や自動範囲を渡すが、ページは全体図を描くときに向きを付け直す。
- 描画：画像（`layers.js`）・平滑線（`smooth.js`）・帯の目盛り（`sticky.js`）は plotly の `l2p` で位置を求めるので、そのまま反転に追従する（画像は canvas の変換の倍率が負になり左右・上下に反転）。ホバーの px/ビンの倍率は範囲の幅の絶対値で求め、常に正（`hover.js`）。箱ひげの矩形の端と幅は画面の上で正規化する（`boxes.js`）。カテゴリの軸は水準の位置（数値）の範囲を反転するだけで、水準の番号・凡例・フィルタの並びは変えない。
- 保存（CSV・Parquet）は反転に関係なく同じ（サーバーの集約を変えないため）。
- 対数の軸と独立に組み合わせられる：反転しても対数・線形のモード、指数の範囲、非正の値の警告は変わらない。
- 確かめたこと（2026-11-05）：Chrome（playwright）の E2E（`tests/e2e/test_axis_direction.py`、`tests/e2e/test_dates.py`）で、x の目盛りのメニューで X・Y・両方を反転して戻すと、ズームの範囲が同じ値のまま向きだけ変わり、集約・選択の API を呼ばないこと、反転した図の描かれた点のホバーが 20px 以内の元の値の行を返し、ホバーの倍率が正であること、反転した軸のズーム（plotly の降順の範囲）と Box Select の実際のドラッグが昇順の値を送り、表が開き、反転を戻しても選択と表が残ること、Reset axes と大きさの変更で反転が残ること、facet の同じ列の軸が全て反転し、2 つ目の X 列と同じ列の Y は反転しないこと、スクロールした図の帯の目盛り（カテゴリの X と数値の Y）の右クリックで列のメニューが開き、帯のラベルが逆の並びになること、対数＋反転で log のまま範囲が逆になり、ズームが昇順の値（0.1〜1）を送り、警告が残り、線形に戻しても反転が残ること、秒未満の日時の X（JST のブラウザー）の範囲が反転で同じミリ秒のまま逆になり、ズームが昇順のミリ秒を送ること、反転の前後で CSV が同じであること、コンソールのエラーが無いことを確かめた。
- 未確認：箱ひげ図・平滑線の画面上の位置の E2E（描画は `l2p` と正規化だけに依る）。

### Y 軸の目盛りに合わせた左余白（2026-11-07 ユーザー判断。2026-11-08 実装。Issue #104）

数値の Y 軸で `1.06e+5` や長い負数の先頭（負号を含む）が、50px 固定の左余白から切れて読み違えた。図ごとに、Y の目盛りの幅に合わせて左余白を広げる。

- 決定：余白は固定幅の増加や表示精度の引き下げではなく、実際の目盛りの幅に合わせて自動で決める（2026-11-07 ユーザー選択）。対象は数値（線形・対数）、Duration、Date、Datetime、Time の Y 軸。カテゴリの Y 軸は今までどおり 44px（50 − 6）に省略し（`static/js/bandticks.js` の `Y_ROOM`）、余白の計算に入れない（同じユーザー選択）。2026-12-05 から、左余白の幅を手で決めたときは例外（「目盛りラベルの領域のドラッグ」）。図の meta の `y_categorical` で見分ける。
- 測り方（`static/js/leftmargin.js` の `neededMargin`）：左端の列のパネルの、表示されている主目盛りを全パネル行（スクロールで見えない行も）測る。収まる図は plotly の SVG のラベル（`y<n>tick` の `text`。複数行・上付きを含む箱）の左端から軸（余白の端）まで、スクロールする図は左の帯のラベル（帯と同じフォント。切り抜く前の幅）に軸からの間（4px）を足す。全体の最大に 2px を足して切り上げ、50px と比べて大きいほうを図全体の左余白にする。補助目盛りにはラベルが無い。plotly が図の左端を越えるラベルを隠さないよう、Y 軸は `ticklabeloverflow: "allow"`。
- 上限（`ddviz.shared.layout.left_margin`、ページは `fitMargin`）：描画領域の幅から右の余白（30px）とスクロールバー（17px）を引いて 1px 残る幅まで。50px は下回らない。上限に達する極端に狭い表示では、ラベルが全部見えることは保証しない。ラベルの書式・精度は変えない。
- 余白は描画の要求（`/api/plot`・`/api/view`・`/api/overview` の `margin_left`）でサーバーに渡り、`ScatterSpec.margin_left` から `GridLayout`（列の幅、スクロールの要否、パネルの寸法、軸の domain）、Wrap の自動の列数（`wrap_columns`）、画素数（集約と範囲選択）、図の `margin.l` と facet の見出しの幅に効く。Plotly の `automargin` で描画の側だけ余白を変える方法は採らない（集約の画素数とずれる）。余白を含めて最小のパネル（160 × 120px）が収まらなければ、今までのスクロールする図になる。
- 測り直す時（`static/js/app.js` の `measureMargin`）：新しい図を描いたとき、表示範囲の確定（ズーム・パン・全体図に戻す）、軸の設定（目盛りの間隔）や向きの変更、描画領域の大きさや表示倍率の変更が落ち着いたとき。余白が変わったら、大きさの変更と同じ経路（`onResize`）で `/api/view` か `/api/overview` を送って集約し直す。描画領域の幅・高さが最後に求めた大きさと同じで余白だけが変わったときは、300ms 待たずにすぐ送り、収まる図を同じ大きさに引き伸ばす `Plotly.relayout` もしない（`static/js/ranges.js` の `marginOnly`。2026-12-15。Issue #732）。理由：余白の変化は 1 回の出来事で、窓のリサイズのように終わりを待つ必要が無い。描いている図の幅・高さが描画領域と同じならパネルは変わらず、測り直しても同じ余白になる。幅か高さも違うとき（窓のリサイズの途中に余白も変わったとき）は今までどおり待つ。続けて余白だけが変わったとき（軸の設定を続けて適用するなど）は、そのたびに送り、古い要求は新しい要求に置き換わる（`generation`）。計測は「余白だけが変わったときの集約し直し」。ズームでは、plotly が新しい範囲のラベルを描いた直後に測り、表示範囲の要求に含める。ドラッグの途中とスクロールだけでは測らない。要求の大きさ（`stageSize`）に余白を含めるので、同じ余白なら余白のための要求は出ない。全体図に戻すときは、全体図の余白のまま描いてから測る。
- 操作の中での補正：測った余白で描いた結果は、パネルの大きさが変わって目盛りも変わることがある。結果を描いた後にも測り、さらに広い余白が要るときだけ集約し直す（`measureMargin(true)`）。狭くなるのは次の操作の確定まで待つ。広げるだけなので、上限か必要な幅で止まる。古い要求の結果は今までの要求の世代（`generation`）で捨てる。
- 図枠・画像・ホバー・軸のメニュー・範囲選択・スクロールする図の帯は、plotly の軸の位置（`_offset`・`l2p`）と `margin.l` から位置を求めるので、余白に追従する。スクロールしたまま図が小さくなると、スクロール位置はブラウザが新しい範囲に収める。
- 確かめたこと（2026-11-08。Chrome、playwright の E2E `tests/e2e/test_left_margin.py`。合成データ 2,000 行）：
  - X に返済回、Y に約 94,000〜106,000 の返済額と −1,234,567.891 前後の利息の 2 段で、余白が 50 → 129px に広がり、`1.06e+5` と「−1.2345678925e+6」のような目盛りが、図の左端から 2px 以上内側に出る。図枠（`xaxis._offset`）は余白と一致し、画像は描画域の中に描かれる。
  - 0〜1 の目盛り（`0.2` など）は 50px のまま。X だけのズームでは `/api/view` が 1 回だけ（余白のための要求なし）。Y の 1e-8 幅へのズームで余白が広がり、全体図に戻すと 50px に戻る（全体図の再集約なし）。
  - 12 行 × 8 列でスクロールする図で、左の帯のラベルが帯の中に収まり、縦横にスクロールしても収まる。帯のラベルは指数付き（`1.05e+5`。直す前は「1.05」）。帯のラベルの右クリックで Y 軸のメニューが開く。
  - 50px なら 8 列が収まる幅で、Y を返済額に替えると余白が広がってスクロールする図になり、図枠・画像・ホバー（返済額の値）が揃う。Y を戻すと 50px で収まる図に戻る。
  - ミリ秒の Time の Y、対数の Y の目盛りも収まる。カテゴリの Y は 44px 以内の「…」のまま、数値の Y と並べても余白は数値の Y で決まり、X の目盛りは変わらない。
- 残る制限：右・上の余白は変えない。X 軸の下余白は目盛りラベルの角度を指定したときだけ変わる（「目盛りラベルの角度」。Issue #127）。縦の目盛りどうしの重なり、Y の数値の書式、カテゴリの省略は今までどおり。余白の全体を軸の操作の対象にするのは Issue #103。

### 目盛りラベルの領域のドラッグ（2026-12-05 実装。Issue #495）

カテゴリの軸の目盛りのラベルは決まった幅で「…」に切られ（Y は 44px、X は帯の幅）、その幅を変えられなかった。左余白（Y のラベルの領域）と下余白（X のラベルの領域）の境界をドラッグで広げ・狭められるようにし、手で決めた余白ではカテゴリのラベルをその幅いっぱいで切る。目盛りラベルの改善 3 段の 2 段目（1 段目は #494 のツールチップ。3 段目の「初期値を自動で広げる」は必要になってから別に扱う）。

- つかみ（`static/js/marginhandles.js` の `MarginHandles`）：
  - 左のつかみは左余白と描画領域の境界（`x = margin.l`）を中心に幅 6px、縦は上余白の下から、見えている範囲の下余白の上まで。カーソルは `col-resize`。
  - 下のつかみは見えている範囲の下端から `margin.b` 上を中心に高さ 6px、横は `margin.l` から右余白の手前まで。カーソルは `row-resize`。
  - 位置は描画領域（`#stage`）に対して置くので、スクロールしても動かない（固定帯の左・下の帯の内側の端と同じ位置）。`plotly_afterplot`・`plotly_relayout`・描画領域の大きさの変化で置き直す。
  - 重なり：plotly の図と固定帯より上、`#pending`・ホバー・表・メニュー・トーストより下（`--z-margin-handle: 5`）。つかみの 6px の中は、つかみが plotly の軸のドラッグ・ズームの矩形・余白の右クリック・ダブルクリック（軸のダイアログ）より優先する。つかみは `AxisControls` の余白の対象（`marginTargets`）でも図の中でもないので、軸の判定（`hit`）に当たらない。つかみの上の右クリックは何も開かない。
  - 図が無いとき・`#empty`・`#no-rows` を出しているときは出さない。
- ドラッグ（`dragresize.js` の `attachDrag`）：
  - ドラッグ中は、押した位置からの移動量を今の余白に足し、下限と上限の間に収めた位置にガイドの線（1px）を出すだけで、図は描き直さず、集約の要求も出さない。理由：余白は集約の画素数に効くので、ドラッグ中に描き直すと要求が続く。
  - 離したとき、ガイドの位置をその余白の手動の幅にし、目盛りを作り直し（`bandTickUpdate`）、余白を測り直して（`measureMargin`）、大きさの変更と同じ経路（`onResize`）で、実際の余白が変われば 1 回だけ集約し直す。幅・高さは変わらないので、待たずにすぐ送る（「Y 軸の目盛りに合わせた左余白」の「測り直す時」）。表示範囲・選択・反転はそのまま。動かさずに離したとき（ダブルクリックの 1 回目など）は何も変えない。
  - ダブルクリックは、その余白の手動の幅を消して今の自動の決め方に戻し、同じ経路で集約し直す。
- 下限と上限（`leftMarginOf`・`bottomMarginOf`・`leftLimits`・`bottomLimits`）：
  - 左：下限は、カテゴリの Y を角度の有無によらず除いた Y の目盛りが要る幅（`neededMargin` の `byHand`。最小 50px）。数値・日時の Y の目盛りは手動でも切らない（Issue #104 の読み違えを防ぐため）。上限は `fitMargin`。
  - 下：下限は、カテゴリの X を除いた、角度を付けた X の目盛りが要る高さ（`neededBottom` の `byHand`。最小 30px）。上限は `fitBottom`。
  - 手で決めた幅が下限・上限の外になったとき（窓を縮めた、数値の Y を足した、など）は、手で決めた値を覚えたまま実際の余白をその時の下限・上限に収め、条件が戻れば手で決めた値に戻る。
  - 手動の幅のある余白では、`measureMargin` が測る値（`leftMargin`・`bottomMargin`）が下限になる。測った下限が変わらなくても、描いている図の余白が求める余白と違えば集約し直す（`followMargin` は、測った値が変わったときに加え、`stageSize` が最後に求めた大きさ `requestedSize` と違うときも `onResize` を呼ぶ）。理由：ズーム中に手動の幅を変えると `/api/view` だけが新しい余白で集約され、Reset axes で戻る全体図は前の余白のまま描かれ、下限は変わらないので直らなかった（2026-12-05 のクロスレビューの指摘）。スクロールする図の固定帯は、カテゴリの軸のラベルに `data-categorical` を付け、`labelsWidth`・`labelsHeight` が `byHand` のときそれを除く。
- 手で決めた余白でのラベルの切り方（`bandticks.js` の `withBandTicks`・`bandTickUpdate` の `byHand`）：
  - 手動の幅は余白ごと（左・下）に 1 つ。手動の幅の無い余白は、今の切り方・間引き・余白の測り方のまま。
  - Y（左が手動）：カテゴリの Y の目盛りを、実際の左余白から 6px（`TICK_PAD`）を引いた幅で切る（`Y_ROOM` の代わり）。角度を付けた Y も同じ幅で切る（回すと横幅はそれより狭くなるのではみ出さない）。間引きは今のまま。
  - X（下が手動）：角度を付けていない（自動・0°）カテゴリの X は今のまま（帯の幅で切る。長くすると隣と重なるため）。角度 θ のカテゴリの X は、回した後の縦の広がり `L·|sin θ| + 16·|cos θ|` が `実際の下余白 − 6` に収まる最長の `L` で切る。間引きの `step` は、水平の規則の `step` と、平行に並ぶ回したラベルが重ならない間隔（軸に沿って `16 / |sin θ|` px）が収まる最小の帯の数の小さいほう。
  - 角度の変更でも切り方が変わるので、`followMargin` は余白を測る前に目盛りを作り直す（`followBandTicks`）。
  - 切ったラベルには #494 のツールチップが出る（切ったかどうかを、出している文字と全文で決めるため）。
- 保持：手動の幅はページの中だけに持つ（`MarginHandles.byHand`）。新しい図の描画、列の置き換え、ズーム・パン・Reset axes、角度・向き・対数の変更、undo/redo で残る。undo/redo の履歴・お気に入り・保存には入れない。ページの再読み込みとアプリメニューの New（チューザーへ移ってページを読み直す）で消える。画像のコピーは今までどおり画面の図の余白と目盛りの文字で描く。
- サーバーは変えない（`margin_left`・`margin_bottom` の受け渡しと `ddviz.shared.layout.left_margin`・`bottom_margin` の上限は今のまま）。
- 確かめたこと（2026-12-05）：
  - 単体テスト `tests/js/test_bandticks.py`：手動の幅が無い（`byHand` なし・角度の有無）ときの結果が、今の呼び方（Y は 44px、X は帯の幅）と同じこと。Y の領域 194px（左余白 200px）で長い水準のラベルが 44px のときより長く、測った幅が 194px 以下で、間引きが同じこと。下余白 200px で θ = 90°・45°・−45° のとき、ラベルの幅 `L` が `L·|sin θ| + 16·|cos θ| ≤ 194` を満たし、`step` が水平の規則の `step` と `16 / |sin θ|` px の帯の数の小さいほうで、90° では 120px を超えて水平の規則より長いこと。角度なし・0° は今と同じ結果。
  - 単体テスト `tests/js/test_marginhandles.py`：手動の幅が下限より小さい・間・上限より大きい、手動なし（測った値。最小 50 / 30px）、窓を縮めて上限が下がり、広げると手で決めた値に戻ること。
  - E2E `tests/e2e/test_label_margin_drag.py`（Chrome、playwright。合成データ 600 行）：1200 × 900 で X に数値、Y に 63 文字の長い水準を置き、左のつかみを右へ 200px ドラッグすると、ドラッグ中（離す前に 0.5 秒待つ）は集約の要求が 0 回、離した後 1 回で、`margin.l` が 250 ± 1、ラベルが長くなって図の左端から 2px 以上内側にあり、なお切られたラベルにツールチップが全文を出すこと。ズーム（`xaxis.range`）と X の列の置き換えの後も 250 ± 1 のこと。ズーム中に左のつかみで 250px にしてから Reset axes（`autorange`）で全体図に戻しても 250 ± 1 で、ラベルが 44px より長いこと（直す前は 50px に戻った）。数値の Y（約 94,000〜106,000）とカテゴリの Y の 2 段で、左のつかみを広げてから左いっぱいへドラッグすると、数値の Y だけのときの自動の幅に戻り、数値のラベルが左端から 2px 以上内側にあること。つかみのダブルクリックの後、数値の Y を外すと 50px で、カテゴリのラベルが 44px 以内のこと。20 水準の長い X に 90° を付け、下のつかみで下余白を 250px にすると、ラベルが 90° を付けただけのときより長く、図の下端から 2px 以上内側にあること。900 × 700 で Facet column に 12 水準を置いてスクロールする図にし、横にスクロールしてから、左のつかみが左の帯の内側の端にあり、ドラッグで左の帯の幅が新しい `margin.l` と同じになり、帯のラベルが長くなって帯の中に収まること。つかみから 20px 以上離れた左余白の右クリックで Y 軸のメニューが、カテゴリの X の目盛りのダブルクリックで角度だけのダイアログが開くこと。左余白の軸のメニュー・ダイアログの既存の E2E（`test_axis_menu.py` の `margin_points` など）は、プロット領域の端から 1〜2px の点を押していたが、そこはつかみが受けるので、端から 4px の点に移した（CI で失敗して気づいた）。
- 未確認：exe（WebView2、表示倍率 150%）で、つかみにカーソルを合わせたときのカーソルの形と、ドラッグで余白が変わってラベルが長く出ること（マージ後にユーザーが確かめる）。

## 計測結果

### 余白だけが変わったときの集約し直し（2026-12-15。Issue #732）

ズームしていない図の Y を、短いラベルの列から長いラベルの列に置き換えて、余白だけが変わったときに、`/api/plot` の図を描いてから余白に合わせて集約し直すまでの時間。

- データ：2,000 行の合成データ。`n`（行番号）、`small`（0〜1 の一様乱数）、`fine`（100,000 + 0〜40 の一様乱数）、`r`（`r0`〜`r9`）、`c`（`c0`〜`c9`）。種は固定。
- 手順：Chrome、playwright の E2E と同じ形の pytest。X に `n`、Y に `small`（10 × 10 は Facet row に `r`、Facet column に `c`）を置いて落ち着くのを待ち、ページの `Plotly.newPlot`・`Plotly.relayout`・`Plotly.react` と `fetch` を包んで `performance.now()` を記録してから、Y を `fine` に置き換える。各 3 回（毎回新しいページ）。スクリプトは `tmp/issue-732/`（作業後に削除）。
- 変更前は main 1a657b5、変更後はこの変更。
- A：`/api/plot` の図の `newPlot` の後、`/api/overview` を送るまで。B：同じ `newPlot` の後、`/api/overview` の結果の `react` が終わるまで。relayout：図を描画領域の大きさにする `Plotly.relayout({width, height})` の所要時間。

| 図 | 描画領域 | 余白 | 変更前 A (ms) | 変更前 B (ms) | 変更前 relayout (ms) | 変更後 A (ms) | 変更後 B (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 パネル | 1200 × 800 の窓 | 50 → 81 | 310 / 311 / 312 | 402 / 418 / 402 | 6 / 10 / 7 | 1 / 1 / 1 | 94 / 84 / 84 |
| 10 × 10（収まる） | 2600 × 1900 の窓 | 50 → 73 | 679 / 740 / 553 | 1,238 / 1,347 / 982 | 370 / 428 / 239 | 4 / 3 / 3 | 444 / 373 / 437 |
| 10 × 10（スクロール） | 1600 × 1000 の窓 | 50 → 74 | 307 / 314 / 306 | 885 / 702 / 774 | 呼ばない | 3 / 3 / 3 | 429 / 370 / 362 |

- 変更後は、待ちの 300ms と同じ大きさへの relayout が無くなり、B は `/api/overview` の往復（67〜88ms）と結果の描画だけになった。変更後は、大きさを変える `Plotly.relayout` を 1 回も呼んでいない。
- 1 億行では集約し直しに 2.2〜3.6 秒かかる（`docs/spec/zoom-pan.md`「描画領域の大きさを変えたときの集約」）ので、減るのはその上に足されていた 300ms と relayout の分。

### 統計の参照線の集約（2026-11-19。Issue #313）

パネルごとの`Mean ± nσ`と`Quantile`の参照線の統計（「統計の参照線」）を求めるときの全体図の集約。

- データ：1 億行。x、y、c は正規乱数（平均 0、標準偏差 1）の float64。1 列 = 10 ファイル（1 ファイル 1,000 万行、1 行グループ 100 万行）。
- 条件：x × y の全体図で、Facet column に c を置く（行数で 5 等分の区間で 5 パネル。`ddviz.server.plan.scatter_spec` で作った spec を `aggregate`。描画領域 1200 × 900）。(a) 統計の線なし（変更前の `origin/main` 47629a9 のコードと交互に 3 回ずつ比べる）。(b) Y に `moments` と分位 5、95（`ref_stats`）。測り方は「フィルタ後の区間の集約」と同じ（計測ごとに別プロセス、uv のランチャーを含むプロセスツリーの RSS を 50ms ごと、物理メモリの半分か空きが 1.5GiB を切ったら kill。kill は 0 回、子のピークはツリーで最大の 1 プロセス、時間は子の中の `aggregate` だけ）。PC も同じ（Windows 11、AMD Ryzen 5 7600X3D（12 論理コア）、物理メモリ 31GiB）。

| ケース | 結果 | 時間 (s) | 子のピーク (MiB) |
| --- | --- | --- | --- |
| (a) 統計の線なし・変更後 | 5 パネル、348,406 ビン | 2.80 / 2.87 / 2.92 | 2,916 / 2,741 / 2,807 |
| (a) 統計の線なし・変更前 | 同じ | 2.86 / 2.84 / 3.06 | 2,849 / 2,912 / 2,864 |
| (b) Y に moments と分位 5、95 | 同じビン。各パネル約 2,000 万行、μ ≈ 0.000、σ ≈ 1.000、P5 ≈ −1.645、P95 ≈ 1.645 | 5.43 / 5.56 / 5.47 | 3,088 / 3,383 / 3,017 |

- 合格：(a) は変更前と比べて、時間は平均 2.86s 対 2.92s（−2%）、ピークは平均 2,821 MiB 対 2,875 MiB（−2%）で、ともに ±10% 以内（統計の線が無ければ走査を足さないため、差は測りの揺れ）。(b) の子のピークは 4GB 以下（ツリー全体でも最大 3,410 MiB。本計測の前に 1 回試した (b) は 5.51s、3,605 MiB）。
- (b) は (a) より平均 2.63s 長い（5.49s 対 2.86s）。統計の段は 1 億行の x、y、c を 3 回走査する（行数・平均・標準偏差・最小・最大の `group_by`、分位のマスの行数、該当マスの値の読み出し）。段ごとの内訳は測っていない。
- スクリプトは `tmp/issue-313/`（作業後に削除）。

### 水準の上限 100 の確認（2026-11-01）

水準の上限の既定を 50 から 100 に上げる（Issue #29）前に、100 水準で表示と時間に問題がないかを、Chrome（Playwright、ヘッドレス、ビューポート 1500 × 1000、描画領域 1005 × 895）で確かめた。手元の Windows 11（Ryzen 5 7600X3D）。データは 100 万行（x、y は正規、c は 100 水準、g1 と g2 は 10 水準ずつ）。スクリプトは `tmp/bench100.py`（作業後に削除）。時間は `#info` の値（task は子プロセスの集約、fetch は `POST /api/plot` の往復、描画は `Plotly.newPlot` と画像の層まで）。

| 図 | task (s) | fetch (ms) | 描画 (ms) | 図の JSON |
| --- | --- | --- | --- | --- |
| 点、Color に c（100 系列） | 0.97 | 1,060 | 167 | 5KB |
| 点 + 平滑線（GCV）、Color に c（1 パネル × 100 本） | 1.47 | 1,554 | 113 | 331KB |
| 同上、Facet column に g1（10 パネル × 100 本） | 8.61 | 8,844 | 299 | 2.6MB |
| 同上、Facet row に g2 も（100 パネル × 100 本 = 1 万本） | 46.45 | 47,248 | 963 | 16MB |
| 点、X に c（100 帯） | 0.50 | 581 | 139 | 3KB |
| 点 + 箱ひげ図、X に c | 0.21 | 249 | 96 | 14KB |
| 同上、Color にも c（100 個の箱） | 0.27 | 308 | 234 | 17KB |
| 同上、Facet column に g1、Facet row に g2（100 パネル × 100 個 = 1 万個の箱） | 1.59 | 1,739 | 767 | 1.2MB |

- 凡例：100 項目は凡例の欄の中でスクロールする。色は既定の 10 色を巡回するので、10 水準おきに同じ色になる（50 水準でも同じ）。
- カテゴリの軸：100 帯は 1 帯約 9px で、帯の名前は縦書きで重なって読めない。箱ひげ図の箱は帯ごとに見分けられる。→ 2026-11-08 から目盛りを間引いて読めるようにした（「カテゴリの軸の水準の上限と目盛りの間引き」）。
- 平滑線：1 本の適合は約 4.6ms（1 万本で約 46 秒）で、線の本数に比例する。1 万本は待てるが、遅い。線の数で断る、または間引く仕組みは入れていない（要望が出たら考える）。
- コンソールのエラーは favicon の 404 と、列の変換中の 409（送り直す。「D&D の画面の配置」）だけだった。

### カテゴリの軸の水準数（2026-11-07〜08。Issue #102）

X / Y のカテゴリの水準数を 100〜100 万に増やしたときの時間・メモリ・画面の負荷。条件・全ケースの 3 回の値・停止と未実施の理由・再現のスクリプトは `docs/benchmarks/axis-levels.md`。手元の Windows 11（Ryzen 5 7600X3D、31GB）、100 万行（`x`、`y` は正規、`xc{n}` は `L0`〜`L{n-1}` の均等な文字列、seed 102）、描画領域 1200×900、3 回の中央値。

ワーカー（変更前の 2026-11-07、`max_levels` を 2,000,000 に上げて測った。task はタスク全体で、サーバーを毎回起動し直したための約 1 秒を含む）：

| 水準 | 点（X カテゴリ）task s / ピーク RSS GiB | 箱ひげ図 task s / ピーク RSS GiB / 応答 | Color に同じ水準 task s |
|---|---|---|---|
| 100 | 1.13 / 0.32 | 1.11 / 0.50 / 14KB | 1.40 |
| 420 | 1.13 / 0.35 | 1.16 / 0.51 / 54KB | 2.20 |
| 1,000 | 1.11 / 0.38 | 1.13 / 0.53 / 126KB | 3.29 |
| 10,000 | 1.13 / 0.41 | 1.65 / 0.53 / 1.3MB | 未実施（上限の対象外） |
| 100,000 | 1.69 / 0.50 | 6.95 / 0.81 / 12.9MB | 同上 |
| 1,000,000 | 8.19 / 0.96 | 24.31 / 1.79 / 131MB | 同上 |

- X / Y の水準数は、100 と 101 の間に不連続な増加が無く、10,000 水準まではほぼ固定の分だけ。増える分は水準数に比例する：水準の自然順の並べ替え（`natural_key`。1,000,000 水準で 6.9 秒）と、応答の水準の名前。箱ひげ図は箱の統計（群ごとの Python）と結果のファイルの書き出しが箱の数に比例する。143GiB のような確保は X / Y では起きない（帯は位置の数値で、系列の画像層を増やさない）。
- 行数：420 水準で 1000 万行 1.62 秒・1.38GiB、1 億行 16.3 秒・2.32GiB。水準数と行数が掛け算で効く様子は無い。420・10,000 水準に Color 10、Color 10 × Symbol 10、Facet column 10 を足しても、増える分は水準数によらない。偏りのある 10,000 水準も均等と同じ。
- Color / Symbol は系列ごとに画像の層を作り、水準数に比例して重くなる（上の表）。Facet column はワーカーでは軽いが、画面の DOM が 1,000 パネルで 207 万、newPlot 19 秒、ヒープ 1.3GB。
- 両軸がカテゴリの点は、水準の上限より先に、件数付きのマーカーの上限（10 万個）で 420 水準から断られた（2026-12-01 に件数付きのマーカーとその上限をなくした。Issue #426）。

画面（newPlot ms。変更前は全水準の目盛り、変更後は間引いた目盛り）：

| 水準 | Chrome 変更前 | Chrome 変更後 | WebView2 変更前（771×719） | WebView2 変更後（769×717） |
|---|---|---|---|---|
| 100 | 93 | 26 | 150 | 14 |
| 420 | 1,193 | 20 | 1,310 | 10 |
| 1,000 | 6,731 | 19 | 未実施 | 未実施 |
| 10,000 | 120 秒で打ち切り | 18 | 未実施（Chrome で打ち切り） | 9 |
| 100,000 | 未実施 | 15 | 未実施 | 未実施 |
| 1,000,000 | 未実施 | 14 | 未実施 | 未実施 |

- 変更前は、newPlot が水準数のほぼ 2 乗（420→1,000 の指数約 2.0）の 1 つのロングタスクで、100 水準以上はラベルがすべて「…」になって読めず、ズームしても作り直されなかった。
- 変更後は、目盛りが 18〜51 本で隣と重ならず、帯 10 本へのズームで 10 本すべての名前が 0.06 秒以内に出る。残る重さは箱ひげ図の多水準：Chrome で 100,000 水準は fetch 6.4 秒・応答 11.7MB、1,000,000 水準は fetch 27 秒・応答 118MB・1.1 秒のロングタスク・ヒープ 366MB。点の 1,000,000 水準は fetch 7.3 秒。10,000 水準までは点も箱ひげ図も fetch 1 秒以内。
- 今の上限 100 はフィルタでは回避できなかった（水準はフィルタの前の行から数える）。上限を上げて描いた 420 水準を 50 水準に絞っても、軸には 420 本の帯が残る（変えていない）。
