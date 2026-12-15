# 版と配布
版の付け方、リリースの exe、.NET Framework と Python・CPU の前提と、exe のビルドと接続の計測をまとめる。

#### 版（2026-10-30 決定）

- 版はリポジトリの直下の `VERSION` の 1 か所にだけ書く。`pyproject.toml` は `dynamic = ["version"]` にし、hatch が `VERSION` から読む。
- 理由：リリースのワークフロー（`.github/workflows/release.yml`）と版を上げる手順は `VERSION` だけを書き換える。`pyproject.toml` にも版を書くと、2 つがずれる。
- main で `VERSION` が変わると、リリースのワークフローがタグ `v<版>` を付け、exe を添付してから GitHub のリリースを公開する（「リリースの exe」）。
- リモートは GitHub の private のリポジトリ `ribuka/ddviz`（2026-10-30 作成）。main への push とプルリクエストで CI（`.github/workflows/ci.yml`）が動く。
- CI の Test のジョブは `uv run -m pytest -n 4 --dist worksteal --durations=20` を動かす（2026-12-10。PR #592。それまでは `-n 2`、2026-11-30。PR #395。`--dist worksteal` は 2026-12-10、Issue #596）。pytest-xdist の 4 並列で、どのテストが遅いかを見るため、遅い順に 20 件の所要時間を出す。ランナーの vCPU 数を確かめるため、同じステップで先に `nproc` を出す。
  - Test は 2 つのジョブ（matrix の `Test (1/2)`・`Test (2/2)`、`fail-fast: false`）に分け、それぞれが上の pytest を動かす（2026-12-10。Issue #597）。各ジョブは環境変数 `TEST_SHARD=<i>/2` を渡し、`tests/conftest.py` の `pytest_collection_modifyitems` が、`e2e` と `js` の印の無いテストを、E2E と同じく集めた順に 1 件ずつ配る（同じファイルの遅いテストが別のジョブに散る）。配る処理は `tests/shards.py` の 1 か所にあり、E2E（`E2E_SHARD`、「E2E テスト」）と共有する。どちらの環境変数も無ければ全件を動かす（手元の動かし方は変わらない）。`<i>/<n>` の形でない値は `int` への変換の `ValueError` で収集が失敗し、`i` が 1〜`n` の外ならそのシャードは 0 件になる。値は CI の matrix だけが渡すので検査は足さない。
    - 理由：PR #592 の後の 3 回は Test のジョブが 465・533・517 秒、E2E の最長のシャードが 488 秒前後で、Test が CI 全体を決める回が多かった。テストは増え続け（11/29 の 1775 件から 12/09 の 3243 件）、`-n 4` はランナーの 4 vCPU を使い切っているので、ジョブの中の並列では伸ばせない。準備（checkout、uv、Python、依存のインストール）は約 7〜12 秒で、pytest のステップがジョブのほぼすべてを占めるので、分ければその分だけ短くなる。
    - シャードを 2 つにした理由：Test の pytest 約 500 秒を 2 つに分けると 1 つ約 250 秒＋準備で、E2E の最長のシャード約 490 秒を十分下回る。3 つ以上は準備が増えるだけで CI 全体は縮まない。
    - 所要時間のファイル（pytest-split など）で揃えない理由：ファイルを保守しなくてよく、集めた順に 1 件ずつ配れば同じファイルの遅いテストが散る。件数で配るので時間の偏りは残りうるが、E2E の今の差（中央値 113 秒）と同程度なら受け入れる。
    - main のルールセットは `Test` という名前のチェックを必須にしている。matrix のジョブの名前は `Test (1/2)`・`Test (2/2)` なので、両方を `needs` に持つ集約のジョブ `Test`（`test-result`、`if: always()`）を置き、`needs.test.result` が `success` のときだけ通す。ルールセットは変えない（必須のチェックをシャードの数に縛らず、シャードの数を変えてもリポジトリの設定を触らずに済むため）。
    - 計測（2026-12-10、PR #607 の run 48495333969、head d99acc3、1 回）：CI 全体（最初のジョブの開始から最後のジョブの終了まで）は 467 秒で、最後に終わったのは `E2E (1/6)`（467 秒）。Test の 2 つのジョブはどちらも E2E の最長より先に終わった。比べた main は直近 3 回（85b7297 は Issue #596 の `--dist worksteal` を含み、ほかの 2 回は含まない。f99bdf2 は 3 回目の動かし直し）。

      | | Test のジョブ | E2E の最長のシャード | CI 全体 |
      |---|---|---|---|
      | PR #607 d99acc3（run 48495333969） | `Test (1/2)` 355 秒（pytest 344.53 秒）・`Test (2/2)` 247 秒（pytest 235.94 秒） | 467 秒（`E2E (1/6)`） | 467 秒 |
      | main 85b7297（run 48493214261） | 548 秒（pytest 537.60 秒） | 451 秒（`E2E (3/6)`） | 548 秒 |
      | main f99bdf2（run 48487059159） | 712 秒（pytest 700.02 秒） | 477 秒（`E2E (5/6)`） | 712 秒 |
      | main 19e330b（run 48471337604） | 591 秒（pytest 577.82 秒） | 469 秒（`E2E (4/6)`） | 592 秒 |

      件数：`Test (1/2)` は 1652 件が通り 13 件スキップ、`Test (2/2)` は 1655 件が通り 10 件スキップで、和は 3307 件と 23 件。PR が含む main 85b7297 の Test のジョブは 3292 件と 23 件で、差の 15 件はこの変更で足した `tests/test_shards.py` の件数。E2E の各シャードの件数（67・67・67・67・66・66 件）は main 85b7297 と同じ。2 つのジョブの差は 108 秒で、件数で配るので時間の偏りが残る（E2E の差の中央値 113 秒と同程度）。Test のジョブは回によって 170 秒ほどばらつく（Issue #596 の計測）ので、1 回の比べ方にとどまる。
  - 配り方を `--dist worksteal`（pytest-xdist 3.2 から）にした理由：既定の `--dist load` はテストを先に塊で各 worker に配るので、長いテストが残った worker だけが終盤に動き、ほかが手待ちになる。`worksteal` は手の空いた worker がほかの worker の残りのテストを取りにいく。手元の検証コマンド（`-n 2`）と `pyproject.toml` の `addopts` には足さない（CI の手待ちを減らすのが目的で、手元の `-n 2` は別に計測して決めた値のため）。
  - 計測（2026-12-10、Issue #596）：main f99bdf2（#594 の PR #602 と #595 の PR #605 を含む）の run 48487059159 と、PR #606（head 623a272）の run 48487264301 を、それぞれ push の 1 回と `gh run rerun` の 2 回で 3 回ずつ動かした。件数はどれも 3292 件が通り 23 件スキップ。

    | | pytest の時間 | 中央値 | Test のジョブ | 中央値 |
    |---|---|---|---|---|
    | main（`--dist load`） | 728.40・559.40・700.02 秒 | 700.02 秒 | 739・572・712 秒 | 712 秒 |
    | PR（`--dist worksteal`） | 560.15・673.83・499.79 秒 | 560.15 秒（main の 80%） | 573・686・520 秒 | 573 秒 |

    中央値が短くなったので採った。どちらも回によって 170 秒ほどばらつき、3 回ずつの比べ方にとどまる。main は f99bdf2 を含む run が 1 回しか無かったので、同じ run を 2 回動かし直して 3 回にした（それより前の main は #594・#595 を含まない）。
  - 4 並列にした理由：リポジトリが公開になり、`ubuntu-latest` は 4 vCPU になった（PR #592 の run 48403513377 で `nproc` は 4）。`-n 2` は private で 2 vCPU だったときに決めた値で、CPU を半分しか使っていなかった。Test は CI 全体を決めるジョブで（2026-11-29〜12-09 の直近 20 ランのうち 19 回で最後に終わり、ジョブの中央値 656 秒、うち pytest のステップ 644 秒）、次に長い `E2E (5/6)` の中央値は 468 秒だった。手元（Windows 11、`-n 2`、main 490dbe3）の 3243 件の所要時間の合計は 1829 秒で、`tests/server` の 5 ファイル（`test_join.py` 31%、`test_app.py` 16%、`test_selection_flags.py` 13%、`test_flags.py` 11%、`test_duplicate_flags.py` 7%）で 78% を占める。
  - 計測（2026-12-10、PR #592 の run 48403513377、1 回）：Test のジョブは 465 秒（pytest は 3220 件が通り 23 件スキップ、447.67 秒）。変更前の main は直近 4 回の pytest が 479〜714 秒（直前の run 48399029818 は 714 秒）。CI 全体は 488 秒で、最後に終わったのは `E2E (5/6)`（488 秒）。Test のジョブは回によって 250 秒ほどばらつく（直近 20 回の最小 454 秒、最大 706 秒）ので、1 回の比べ方にとどまる。
  - この run では `tests/server/test_table_routes.py::test_a_read_whose_selection_ends_meanwhile_answers_cancelled` で `PytestUnraisableExceptionWarning`（後片付けで `BrokenPipeError`）が 1 件出た。テストは通り、直近 4 回の main には出ていない。
  - 理由：Test のジョブの pytest は、11/19 の 129〜138 秒（1399 件）から 11/29 の 303〜330 秒（1775 件）に延び、直近 5 回の CI のうち 4 回で最後に終わるジョブになっていた（main への push 36 回のログから）。件数の増え（27%）より時間の増え（約 2.5 倍）が大きいのは、実際の worker の子にタスクを投げるサーバーのテストが増えたため。手元（Windows 11、12 論理コア、2026-11-30）の 1 回の 380 秒のうち、`tests/server/test_join.py`（74 件、11/20 に追加）が 151 秒、`tests/server/test_app.py`（92 件）が 119 秒、`test_source_columns.py` と `test_flags.py` が合わせて 40 秒で、残りの約 1600 件は約 65 秒。setup と teardown は合わせて約 8 秒。前の 2 ファイルは 1098 回のタスクを投げ、1 回に 0.23〜0.27 秒かかり、時間はタスクの回数にほぼ比例する（遅い 1 件は 40 回以上投げて約 10 秒）。手元で 2 並列にすると、全件は 380 秒から 266 秒になった。E2E と違って速くなるのは、子の起動を待つ間に CPU が空くためと見ている（E2E は同じ 2 vCPU の runner で `-n 2` にしても速くならなかった。「E2E テスト」）。
  - 計測（2026-11-29、PR #395 の run 46282751492、head e13456f）：Test のジョブは 257 秒（pytest は 1775 件・247 秒）で、直近 3 回の main（303〜330 秒）より約 25% 短い。CI の全体は 314 秒で、最後に終わったのは `E2E (6/6)`（310 秒）。並べない前でも同じ件数の pytest の時間は回によって 60 秒ほどばらつくので、1 回の比べ方にとどまる。
  - CI の Test のジョブの `--durations=20` で 1 件が 15 秒を超えるテストは、確かめる中身を変えずに短いテストに分ける（2026-12-10。Issue #595）。1 つのシナリオの中で、前の段の状態に依存しない確認は別のテストに移し、依存する確認はその状態を作る段だけを新しいテストの準備に持つ。元のアサーションはどれかのテストに同じ条件で残す。準備の段が重なって合計の時間が増えるのは、元の 1.5 倍まで許す。
    - 理由：`-n 4` で配ると、1 件が極端に長いテストが終盤に残り、ほかの worker が手待ちになる。1 件の最長を縮めるのを、合計の時間より優先する。1.5 倍を超えると全体の時間が増えるおそれがある。
    - 対象：#594（PR #602）のマージ後の main 19e330b の run 48471337604 の `--durations=20` で 15 秒を超えた 12 件（15.5〜53.9 秒）。`test_duplicate_flags.py` の 2 件（フラグを列として使う・範囲選択のフラグの段が読むフラグを作り直す）、`test_selection_flags.py` の 6 件（塗り重ね・段が当時のフラグを読む・後で作ったフラグを読む段・消したフラグの列を読まない・保存と作り直し・式のフラグを読む段）、`test_join.py` の 1 件（キーで結合 `[one]`）、`test_flags.py` の 2 件（条件のフラグを列として使う・式のフラグの型）、`test_plotdata.py` の 1 件（dry run の後の両方の表の行の保存）。分けた後は 66 件。はじめは #602 の前の main 2b7c1dc の run 48445238330 で選んだ 17 件を分けたが、#602 が先にマージされたので Issue のとおり選び直した。15 秒以下になった 6 件（`test_join.py` の 4 件、`test_range_exclusion_requests.py` の 1 件、`test_duplicate_flags.py` の式と結合の名前）は分けずに元のまま残す。
    - 分けるときに確かめたこと：フラグの部品は、重複・式のフラグは作ったとき、範囲選択のフラグは塗ったとき、条件のフラグは初めて読んだときに書かれる（`Source.create_duplicate_flag`・`create_expression_flag`・`create_selection_flag`・`create_flag`）。「部品を消した後」の確認の準備は、部品を書く段の直後に消せば足りる。表のタスクは、結合で足された列とフラグの列を読む前に変換する（`ddviz.server.api_table` の `task`）。キーの結合の表と保存のファイルを確かめるテストは、元と同じく最初に表を読み、そこで列が変換された状態から始める。
    - 計測（2026-12-10、手元の Windows 11、12 論理コア。対象の 5 ファイル（`test_duplicate_flags.py`・`test_selection_flags.py`・`test_join.py`・`test_flags.py`・`test_plotdata.py`）を `uv run -m pytest <files> -q -p no:cacheprovider --durations=0` で 3 回ずつ）：比べる 2 つはどちらも #602 を含む。分けた側は、PR #605 の head 4320a55 に origin/main 19e330b を push しない一時の worktree でマージした df3322d を測った（衝突した `docs/spec/` は両方の記述を残した。テストとアプリのコードに衝突は無い）。

      | | 対象（分けたテスト）の 1 件の最長 | 5 ファイルの合計 |
      |---|---|---|
      | main 19e330b（200 件） | 17.68・17.33・17.59 秒（中央値 17.59 秒。3 回とも `test_the_flag_is_used_as_the_column_of_its_values_and_its_parts_come_back`） | 372.53・375.76・378.11 秒（中央値 375.76 秒） |
      | 分けた後 df3322d（255 件） | 7.26・7.39・7.43 秒（中央値 7.39 秒、main の 42%。3 回とも `test_the_table_of_a_join_by_keys_holds_the_same_values_after_the_filter_pane`） | 493.62・498.18・500.46 秒（中央値 498.18 秒、main の 1.33 倍） |

      分けた後に長いのは `test_join.py` の、空のキャッシュから結合して足された列を変換するテスト（7 秒台）で、#602 の前の計測ではその準備の段だけで 4〜5 秒かかった（結合の表の読み込み約 0.7 秒、結合約 2 秒、表のタスクでの変換約 1.8 秒）。ファイルごとの合計（2 回目）は `test_duplicate_flags.py` 59→96 秒、`test_selection_flags.py` 48→90 秒、`test_join.py` 162→184 秒、`test_flags.py` 102→116 秒、`test_plotdata.py` 4→12 秒。準備の段（サーバーの起動、フラグを塗る段）が重なった分だけ増える。
    - #602 の前に選んだ 17 件を分けたときの計測（同じ手順、`test_plotdata.py` の代わりに `test_range_exclusion_requests.py`）：main 2b7c1dc の最長の中央値 21.18 秒・合計の中央値 464.16 秒に対し、分けた後 2596b92 は 8.95 秒・620.40 秒（1.34 倍）。
- `tests/server` の 1 回のタスクの時間（2026-12-10。Issue #594）：1 回のタスクの時間を (a) 待機プロセスの準備を待つ時間、(b) 子の中のタスクの処理、(c) 子の `done` から親の通知まで、(d) そのほか（サーバーの起動と終了、HTTP、テストのコード）に分けて測り、最も大きい (a) に手を打った。worker は polars とタスクの読み取りだけを import して `ready` を出し、タスクが来るまでだけ各タスクのモジュールを先に import する（「プロセス構成」の「待機プロセス」）。
  - 測り方：`WorkerPool` の `submit`・`_spawn`・通知と `TaskBroker` の `start`・`close` の時刻を記録し、子を時刻を書く包み（中で `ddviz.workers.worker.main` を呼ぶ）で起こす一時のプラグイン（リポジトリに入れない）で、`tests/server/test_join.py` と `tests/server/test_selection_flags.py` を直列に走らせた（Windows 11、12 論理コア・6 コア、main 3b7bb26）。テストの時間を 1ms ごとに (b)・(c)・(a)・(d) の順で 1 つに振り分けて足した（同時に走るタスクを 2 度数えない）。
  - 内訳（2 ファイル、82 件、828〜832 回のタスク）：

    | 項目 | 変更前 | 変更後 |
    | --- | --- | --- |
    | (a) `submit` から子がタスクを読むまで（変更後は子がタスクを動かし始めるまで） | 221.0 秒（88.0%） | 161.3 秒（77.7%） |
    | (b) 子の中のタスク（変更後はタスクのモジュールの import を含む） | 17.1 秒（6.8%） | 34.5 秒（16.6%） |
    | (c) 子の `done` から親の通知まで | 0.0 秒 | 0.0 秒 |
    | (d) そのほか | 13.3 秒（5.3%） | 11.8 秒（5.7%） |
    | 合計 | 251.2 秒 | 207.7 秒 |

    - 変更前は、タスクの 66%（832 回中 524 回）で、渡した時点で待機プロセスの準備（起動から全モジュールの import の終わりまで、中央値 0.59〜0.63 秒）が終わっていなかった。準備の内訳は、起動から Python のスクリプトの始まりまで約 0.05 秒、polars の import 約 0.30 秒、残りの `ddviz.compute` の全タスクのモジュールの import 約 0.24 秒。テストは前のタスクの答えを受けてすぐ次を渡すので、残りの準備をそのまま待つ。
    - (d) にテスト側の待ち（SSE やポーリング）は無い。テストは HTTP の答えを待ち、サーバーは子の `done` を受けて答える。待機プロセスの `Popen` は 1 回約 2ms。
  - 手を (a) に選んだ理由：(a) が 88% で、(b)〜(d) を全部無くしても 12%。(a) のうち polars の import は、1 タスク 1 プロセスで使い捨てる限り減らせない。全タスクのモジュールは、polars とタスクの読み取りの後に足すと約 0.14 秒で、1 つのタスクのモジュールは 0.003〜0.10 秒。
  - 前後の計測（同じ機械で `uv run -m pytest tests/server -n 2 -q -p no:cacheprovider` を main 3b7bb26 とこのブランチで交互に 3 回ずつ。どれも 910 件が通った）：main 612.65・492.59・513.49 秒（中央値 513.49 秒）、ブランチ 426.26・433.62・425.75 秒（中央値 426.26 秒）で、17.0% 短い。Issue の目標の 20% には届かなかった。
    - 届かない理由：変更後の (a) は、子の起動、polars の import（約 0.3 秒）、タスクの読み取り（`ddviz.shared.tasks`。numpy を含めて約 0.1 秒）で、1 タスク 1 プロセスのままでは削れない。numpy は、ほぼ全タスクのモジュールが `ddviz.shared.manifest` などから import する。
    - テストのサーバーが 6 つのプールの待機プロセスを起動のたびに立てる（`tests/server` -n 2 で 4256 回の起動のうち 2053 回はタスクを受けずに kill された）ので、CPU の取り合いも疑った。プールの最初の待機プロセスを初めてのタスクのときに立てる一時のプラグインで走らせても 412.40 秒（1 回）で、変わらなかった。
    - `test_join.py` だけ（-n 2、交互に 2 回ずつ）では main 130.31・135.88 秒、ブランチ 101.91・100.64 秒（約 25% 短い）。
  - stdin をスレッドで読んで待つ形は使わない。Windows で試すと、stdin のパイプを読んで待つスレッドがある間、別のスレッドの numpy の import（DLL の読み込み）がタスクの来るまで止まった。
- 手元で全件を走らせる手順も `-n 2` を付ける（2026-11-30。Issue #397）。`AGENTS.md` の「Run tests」は `uv run -m pytest -n 2 --tb=short -q`。`-n 2` はこのリポジトリで計測して決めた値なので、`AGENTS.md` の検証コマンドにだけ書き、汎用の `.agents/docs/common/pytest.md` には書かない（2026-12-05。Issue #504）。1 ファイルや `-k` で絞って走らせるときは `-n` を付けない（`.agents/docs/common/pytest.md` の「Command」。xdist の子の起動の分だけ遅くなり、`-s` や `--pdb` も使えないため）。`pyproject.toml` の `addopts` には `-n` を入れない。入れると E2E と JS のテストにもかかり（CI の 2 vCPU の runner では並べても速くならず、時間に敏感なテストが落ちた。「E2E テスト」）、絞った実行も遅くなり、`--pdb` が使えなくなる。E2E と JS のテストの手順は変えない。
  - 理由：手元（Windows 11、12 論理コア）で全件（`uv run -m pytest -n <n> -q -p no:cacheprovider`）を並べると、2 並列を超えて増やしてもほとんど速くならなかった。並列を少なくすると、他のエージェントが同じ PC で走らせるときの負荷も小さい。各 1 回の計測で、PC の混み具合で 20 秒ほど前後しうる。

    | 並列 | 時間 | コミット（テストは 3 つとも同じ） |
    |---|---|---|
    | なし | 380 秒・390 秒 | main c8d3da5 |
    | `-n 2` | 266 秒 | PR #395 のブランチ e13456f |
    | `-n 4` | 285 秒 | main 7d3fa51 |
    | `-n auto`（12） | 270 秒 | main 7d3fa51 |

  - 計測（2026-11-30、main fcce91e（PR #400 のマージ後）、Windows 11、12 論理コア）：`uv run -m pytest -n 2 --tb=short -q` を 3 回続けて走らせ、3 回とも 1789 件が通り、失敗は 0 件。pytest の時間は 240.16 秒・238.65 秒・242.06 秒。PR #400（Issue #398）でサーバーの結合のテストのタスクが減ったため、上の表の 266 秒より短い。計測の間に重いプロセスは他に動いていなかった（別のリポジトリの Python のプロセスが 1 つ待機していただけで、CPU の使用率は計測の前に 5%）。
- ファイルを指定して pytest を走らせるときは、同じディレクトリのファイルを続けて書く（またはディレクトリを指定する。2026-12-01。Issue #416）。`.agents/docs/common/pytest.md` の「Command」に、理由と悪い例・良い例を書く。
  - 理由：あるディレクトリのファイルの間に別のディレクトリのファイルを挟むと、pytest は後のファイルにそのディレクトリの `conftest.py` の fixture を渡さず、`fixture '<name>' not found` になる。ddviz のコードではなく pytest 自体の挙動で、テストの誤りと取り違えて調べる時間を無駄にしやすい（PR #411 の作業で踏んだ）。fixture を上のディレクトリの `conftest.py` に移しては直さない（`.agents/docs/common/coding.md` の「share setup only as widely as the tests that use it」に反する）。
  - 確かめたこと（2026-12-01、pytest 9.1.1、Windows 11）：`uv run -m pytest tests/server/test_broker.py tests/test_layers.py tests/server/test_settings_live.py` では、`test_settings_live.py` の 10 件が `fixture 'serve' not found`（`serve` は `tests/server/conftest.py` の fixture）でエラーになり、151 件が通った。`tests/server/test_broker.py tests/server/test_settings_live.py tests/test_layers.py` の順では 161 件がすべて通った。`tests/a/conftest.py`（fixture `serve`）・`tests/a/test_1.py`・`tests/test_x.py`・`tests/a/test_2.py`（`serve` を使う）だけの最小の構成でも、`pytest tests/a/test_1.py tests/test_x.py tests/a/test_2.py` で `test_2` が同じエラーになり、`tests/a/test_1.py tests/a/test_2.py tests/test_x.py` の順では 3 件とも通った。

#### リリースの exe（2026-11-02 決定。Issue #71。計測は「CI での exe のビルド」）

- リリースには、配布フォルダ（`dist\ddviz`）の zip `ddviz-<版>-win-x64.zip` を 1 つ添付する。中の一番上は `ddviz\` のフォルダで、その直下に `ddviz.exe` がある（下の「exe は `ddviz.exe` 1 つ」）。zip は Windows の `tar -a`（`%SystemRoot%\System32\tar.exe`。Git の GNU tar ではない）で作る。GitHub Releases の添付は 1 ファイル 2 GiB までなので、分けない。
- ワークフローは 2 つに分ける。
  - `.github/workflows/exe.yml`：windows-latest で `packaging/build.py` を動かし、`packaging/smoke.py` で確かめ、zip を run の artifact（1 日で消える。圧縮し直さない `compression-level: 0`）に置く。権限は読み取りだけ。`workflow_call`（`ref` を受け取り、zip の名前を返す）で `release.yml` から呼ぶほか、`packaging/**`・`src/ddviz/__main__.py`・`src/ddviz/desktop/**`・`exe.yml`・`release.yml` を変えたプルリクエストでも動かし、リリースの前にビルドが壊れていないことを見る。起動の処理（同梱 DLL の解除や pywebview の読み込み）を変えたときも exe で確かめるため、`src` の 2 つを足した（2026-11-15。Issue #207）。
  - `.github/workflows/release.yml`：3 つのジョブを順に動かす（2026-11-14 決定。Issue #190）。
    1. `tag`（ubuntu-latest、`contents: write`）：`VERSION` を確かめ、タグ `v<VERSION>` が無ければ対象のコミットに付けて push する。あるタグは動かさないので、再試行でも同じコミットをビルドする。続いて `packaging/release.py state` でリリースの状態（`none`・`draft`・`published`）を読み、ビルドするかを決める。
    2. `exe`：`exe.yml` にタグを渡してビルドとスモークテストをする。
    3. `publish`（ubuntu-latest、`contents: write`）：`needs: [tag, exe]` で、`if:` を付けない。前のジョブのどれかが失敗か省略なら動かない。`packaging/release.py publish` が、リリースが無ければ下書き（`gh release create --draft --verify-tag --generate-notes`）を作り、`gh release upload --clobber` で zip を添付し、成功した後で下書きを公開する（`gh release edit --draft=false`）。どこかで失敗すると終了コード 1 で、公開しない。
    - 理由：v0.1.1 では、先にリリースを公開してから exe をビルドしたので、スモークテストが落ちた（`KeyError: 'generated'`。テストの入力は 0024a88 で直した）ときに、ソースのアーカイブだけのリリースが公開された。書き込みの権限は、今までどおり外から取ってきたもの（PyPI の依存）を動かすビルドのジョブに渡さない。
    - リリースの操作は `packaging/release.py`（標準ライブラリだけ。`uv run --no-project` で動かす）にまとめ、`gh` を差し替えてテストする（`tests/test_packaging_release.py`）。`gh release view <タグ>` は下書きも探し、無いときは `release not found` で終わるので、それだけを「無い」とみなし、他の失敗では止める。
- 状態ごとの動き：タグだけがある（前の実行が下書きを作る前に落ちた）なら下書きを作るところから、下書きがあればそれを使い添付から進む。公開済みのとき、push では何もしない（ビルドもしない）。手動の実行（`workflow_dispatch`）では、タグからビルドし直して zip を差し替える。タグの無い版を手動で実行すると、push と同じくタグを付けて下書き・添付・公開まで進む。
- GitHub がリリースに自動で付けるソースのアーカイブ（Source code の zip・tar.gz。`git archive` で作られる）からは、開発にだけ使うものを `.gitattributes` の `export-ignore` で外す（2026-11-13 ユーザー判断。flat-pca にならい、使う人に要らない開発の文書も外す）。外すのは `.github/`、`.agents/`、`.claude/`、`AGENTS.md`、`CLAUDE.md`、`tests/`、`docs/benchmarks/`、`docs/spec/`、`.gitattributes`。exe の zip（`ddviz-<版>-win-x64.zip`）は `dist\ddviz` から作るので、この設定に左右されない。
  - 残すもの：`src/`、`config/`、`packaging/`、`scripts/`、`pyproject.toml`、`uv.lock`、`.python-version`、`VERSION`、`README.md`、`docs/install.md`、`docs/build.md`、`docs/shared-install.md`、`.gitignore`。理由：ソースのアーカイブを展開して `scripts\build.bat`（`uv run --group build packaging/build.py`）で exe を作れるようにする。`docs/install.md`・`docs/build.md`・`docs/shared-install.md` は README が参照する、使う人向けの手順（`.gitattributes` で外していないので、そのまま入る）。`docs/spec/`（設計の決定と理由）と `docs/benchmarks/`（開発中の計測の記録）は開発者向けで、使う人には要らない（flat-pca は `docs/` を残すが、ddviz では外す）。
- 2 つのリリースの実行が重ならないよう、`release.yml` に `concurrency: release`（取り消さない）を付ける。
- 確かめ方（`packaging/smoke.py`）：小さな Parquet を書き、`ddviz.exe --worker` に nonnull のタスクを渡して、`ready` から `done` までのメッセージと結果の件数を確かめる。polars と pyarrow を exe の中で動かす。窓は開かない（CI の runner に画面が無い）。`uv run packaging/smoke.py <exe>` で、展開した zip の exe も確かめられる。
  - 配布フォルダの形（2026-12-07。Issue #552・#551。2026-12-12 に変えた：Issue #636）：`check_layout` が、フォルダの exe が `ddviz.exe` だけであること（違えば `not ddviz.exe alone in <フォルダ>: <exe の一覧>`）と、`_internal` で始まるフォルダが `_internal` の 1 つだけであること（`_internal` が無いか、ほかにあれば `not one _internal in ...`）を確かめる。`check_static_assets` が、`_internal\ddviz\static\common\` のファイルが `src/ddviz/static/common` とバイト列で同じことを確かめる（2026-12-10。Issue #577。2026-12-12 までは `_internal\ddcommon\static\` と `src/ddcommon/static`：Issue #649）。単体テストは `tests/test_packaging_smoke.py`（`ddviz.exe` が無い、ほかの exe がある、`_internal` 以外の `_internal*` がある、`_internal` が無い、静的ファイルが無い・違う、のそれぞれで失敗する）。
  - 続いて、印を付けた DLL の解除と .NET の読み込みを確かめる（2026-11-15。Issue #207。`packaging/desktop_check.py`・`packaging/zone_mark.py`）。配布フォルダを、リポジトリの `tmp\exe-smoke\` の下に実行ごとに作るフォルダへコピーし（元の `dist\ddviz` は変えない）、コピーの `_internal` の DLL すべて（今は 130 個。.NET Standard の互換用の 96 個を含む。2026-12-03。`Python.Runtime.dll`・`Microsoft.Web.WebView2.Core.dll`・`Microsoft.Web.WebView2.WinForms.dll` が無ければ失敗）に `[ZoneTransfer]\r\nZoneId=3\r\n` の `Zone.Identifier` を書いて読み戻し、コピーの `ddviz.exe --check-desktop-runtime` を 120 秒の制限で動かす。終了コード 0 と、標準出力が `{"type":"desktop_runtime_ok"}` の 1 行だけであることを確かめ、印がすべて消え、DLL の SHA-256 が印を付ける前と同じことを確かめ、印の無い状態でもう一度動かす。印を付けられない・時間切れ（`subprocess.run` が子を kill する）・非ゼロ・成功の行が無いときは失敗。最後に、その実行のフォルダだけを消す。単体テストは `tests/test_packaging_smoke.py`（`subprocess.run` を差し替える）。
  - `--check-desktop-runtime`（`src/ddviz/desktop/runtime_check.py`。`--help` に出さない。パスや `--recursive`・`--port` と併用すると argparse のエラー）は、通常の起動と同じ解除をしてから `webview.platforms.winforms`、`webview.platforms.edgechromium` の順に import し、.NET の AppDomain に `Microsoft.Web.WebView2.Core` と `Microsoft.Web.WebView2.WinForms` のアセンブリが読み込まれたことを確かめる。窓・UI サーバー・worker・実行中の目印・単一起動の確認は使わない。失敗は標準エラーにパスと例外を出して終了コード 1 で、メッセージボックスは出さない（CI が待たない）。
  - この確かめが保証するのは、手で印を付けた同梱 DLL を exe が解除することと、実際の exe の中で pythonnet と WebView2 の SDK が読み込めることまで。ブラウザでの zip のダウンロード、Explorer による印の引き継ぎ、WebView2 の窓の生成と画面の表示は含まない。
- zip には WebView2 の固定版ランタイムを入れない（2026-11-02 ユーザー判断。Issue #84）。配布でのオフラインの共有サーバー（WebView2 の無い Server 2016）への対応を、必須の要件から外す。理由：固定版の再配布には、下の 4 つの条件が付く。固定版が要るのは WebView2 の無い Server 2016 だけで、Windows 11 と更新の当たった Windows 10 には Evergreen 版が最初から入っている。Server 2016 では、その組織の管理者が Microsoft のページで条件に同意して固定版を取り、exe の横に置けば済む（手順は `docs/shared-install.md`）。ddviz の開発者は Microsoft のランタイムを再配布しない。zip も小さくなる。
- `packaging/build.py` は、最初に `dist\ddviz` の各ファイルを書き込みで開けるか試し（`busy_files`）、開けないファイルがあれば PyInstaller を動かさず、そのファイル名と「`ddviz.exe` を閉じて」（`close ddviz.exe and build again`。2026-12-12。Issue #636）を出して終了コード 1 で終える（2026-11-14 決定）。理由：`dist\ddviz` の exe を開いたままビルドすると、PyInstaller の `--clean` が、解析とビルドを全部終えた後に古い DLL（`ClrLoader.dll` など）を消せず `PermissionError` で落ち、待った時間が無駄になった。フォルダの rename は確かめに使えない：実行中の exe のあるフォルダでも rename は通った（2026-11-14、Windows 11 Pro 26200）。確かめたこと（同日）：`dist\ddviz\ddviz.exe --worker` を動かしている間、820 個のファイルのうち 26 個（`.pyd` など）が開けず、確かめは 0.06 秒、`build.py` は 0.19 秒で終了コード 1 で終わった。終わった後は 0 個。窓を開いた `ddviz.exe`（本体と worker の 5 プロセス）では 36 個。テストは `tests/test_packaging_build.py`。
- `packaging/build.py` は、ネットから何も取らない（Microsoft のダウンロードの URL もリポジトリから無くなった）。PyInstaller の後に、`config\` と次の 4 つのファイルを `ddviz.exe` と同じ階層へバイト列のままコピーし、同梱した他者のパッケージと Python 本体のライセンスを `licenses\` に集める（下の「同梱したライセンスの収集」）。4 つとも UTF-8（BOM なし）、改行は CRLF（`.gitattributes` の `packaging/*.txt text eol=crlf`）。理由：Server 2016 のメモ帳は LF だけの改行を正しく表示しない（1809 で対応）。`packaging/smoke.py` は、4 つが空でなくあることと、`webview2\` が無いこと、`packaging/netfx` の DLL がすべて `_internal\pythonnet\runtime\` にバイト列のまま入っていること（「.NET Framework 4.6.2 への対応」）、`licenses\` に pyarrow の `NOTICE.txt` と Python の `LICENSE.txt` が空でなくあること（`check_licenses`）も確かめる、外す配布パッケージ（「2 つの exe」の「外すもの」）が `_internal\`（モジュールのフォルダ・ファイルと `.dist-info`）にも `licenses\` にも無いこと（`check_excluded`）も確かめる。
- exe は `ddviz.exe` 1 つ（2026-12-12。Issue #636。計測は「CI での exe のビルド」の「2 つの exe にしたとき」）：
  - `packaging/ddviz.spec` に `Analysis`・`PYZ`・スプラッシュ・`EXE` を 1 つずつ書き、`COLLECT`（名前は `ddviz`）に渡す。
  - `excludes`：spec の定数 `EXCLUDES` を `Analysis` に渡す。
  - 外すもの（2026-12-08 決定・実装。Issue #525）：exe が使わないのに、依存ライブラリの import（テスト用のモジュールや、無くても動く任意の import）から PyInstaller が引き込む 12 の配布パッケージ。`EXCLUDES` は `packaging/excluded_packages.py` の `EXCLUDED`（正規化した配布パッケージの名前と、そのトップレベルのモジュールのすべて）から作り、spec は `runpy.run_path` でパスから読む（`packaging/` を `sys.path` に入れると、そこのスクリプトの名前が解析するモジュールを隠しうる）。`packaging/smoke.py` の `check_excluded` も同じ `EXCLUDED` で確かめる（1 か所に書く）。モジュールを 1 つでも残すと、その配布パッケージのファイルとライセンスが入るので、トップレベルのモジュールはすべて並べる（`tests/test_packaging_excluded.py` が、入っている配布パッケージの `RECORD` と照らす）。

    | 配布パッケージ | モジュール | 引き込み元（2 つの `Analysis` のどちらにも同じくある） |
    |---|---|---|
    | pytest | `_pytest`・`py`・`pytest` | `pyarrow.conftest`（pyarrow のテスト）と、anyio の pytest プラグインの `anyio._backends._asyncio`（テストの実行の関数の中で `_pytest.outcomes` を import） |
    | colorama・iniconfig・pluggy・pygments | 同名 | `_pytest` だけ |
    | packaging | `packaging` | `_pytest` と `setuptools` だけ |
    | setuptools | `_distutils_hack`・`setuptools` | cffi の拡張モジュールのコンパイル（`cffi._shimmed_dist_utils`。コンパイルする関数の中でだけ import。clr_loader は DLL を読むだけ）と pydantic の mypy プラグイン。入ると PyInstaller の実行時フック `pyi_rth_setuptools` も入る |
    | requests | `requests` | `pyarrow.util` のタイムゾーンのデータのダウンロード（関数の中で import。無ければ urllib に替わる。どちらの exe も呼ばない） |
    | certifi・urllib3 | 同名 | `requests` だけ |
    | charset-normalizer | `charset_normalizer` | `requests` と numpy の Fortran のラッパーの生成（`numpy.f2py.crackfortran`） |
    | idna | `idna` | `requests` と anyio の `idna2008_resolve`（ASCII でないホスト名のときだけ関数の中で import。どちらの exe も anyio でホスト名を引かない。UI のサーバーは `127.0.0.1` で待つ） |

  - 外さないもの：`opentelemetry-api`（fastapi 0.162 の必須の依存。`fastapi.applications` が `fastapi.telemetry._asgi` をモジュールの先頭で import し、それが `opentelemetry` を先頭で import する。外すと UI のサーバーが起動しない）、`tzdata`（下の「タイムゾーンのデータ」）、`pyinstaller`（ブートローダーと、exe に入る実行時のモジュール）。
  - 確かめたこと（2026-12-08、Windows 11 Pro 26200、PyInstaller 6.22.3、`uv run --frozen --group build packaging/build.py`、zip は CI と同じ `tar.exe -a -c`）：zip は 132,197,336 バイト・1,919 項目（`unzip -l`。外す前の main 4979094 を同じ手順で）から 123,410,108 バイト・1,871 項目になった（8,787,228 バイト、約 6.6% 減）。`licenses\` は 42 から 30 フォルダ。`uv run --frozen packaging/smoke.py` が通った。外す前のフォルダには `check_excluded` が `_internal\certifi`・`_internal\charset_normalizer`・`_internal\setuptools`・`_internal\pluggy-1.7.0.dist-info` と `licenses\` の 12 フォルダを挙げて失敗した。実ビルドの `ddviz.exe --port` の UI を Chrome で開いて X と Y に列を置き散布図が描けた。Viewer の exe に Parquet を渡すと、窓（WebView2）に表（タイムゾーン付きの日時の列を含む）が出て、エラーのダイアログは出なかった。`ddviz.exe` の窓は、同じアカウントで別の ddviz が動いていたため開けず（「単一起動」）、確かめていない。
  - `build\bundled-files.json`（ライセンスの収集が読む）は、`Analysis` の同梱するファイルにする（2026-12-07 から 12-12 までは 2 つの `Analysis` の和だった。Issue #551・#636）。
- タイムゾーンのデータ（2026-12-08 決定・実装。Issue #567）：
  - `tzdata`（PyPI）を依存（`pyproject.toml` の `dependencies`。下限は `uv add` が書いた `>=2026.6`）に入れ、exe にも入れる。
  - 理由：大規模な表の部品の読み手（`awesome_datatable_large.reader`）は、値を `to_list()` で Python の値にしてから書く。タイムゾーン付きの日時の値は `zoneinfo.ZoneInfo` を作り、IANA のタイムゾーンのデータが要る。Windows には OS のデータが無く、Python は `tzdata` パッケージしか探さない。無いと、ddviz の範囲選択の表・全データの表と Viewer の表が `ZoneInfoNotFoundError` で 500 になった（Linux の CI は OS のデータがあり、見つからなかった）。ホバー・フィルタのカード・保存など、ほかに Python の値にするところも同じ `zoneinfo` を使うので、1 か所で直る。
  - 表のセルの書き方は変えない（`awesome_datatable.format_value` の `%Y-%m-%d %H:%M:%S`。その列のタイムゾーンの壁時計の時刻で、オフセットは書かない）。
  - `packaging/ddviz.spec` は変えない。PyInstaller の標準の hook（`hook-zoneinfo.py` が Windows で `tzdata` を入れ、`hook-tzdata.py` がデータを集める）が、2 つの `Analysis` のどちらでも働く。`EXCLUDES` に `tzdata` を入れない（使うパッケージ。#525 も外す候補にしない）。
  - ライセンス：`tzdata` の配布物の付属情報の文書（Apache-2.0）が `licenses\tzdata-<版>\` に写る（`bundled_licenses.py` の今の仕組みのまま）。
  - 確かめたこと（2026-12-08、Windows 11 Pro 26200、PyInstaller 6.22.3・contrib hooks 2026.9、`uv run --frozen --group build packaging/build.py`）：ビルドの記録で `hook-tzdata.py` が 2 回（2 つの `Analysis`）処理され、`dist\ddviz\_internal\tzdata\zoneinfo\` に `Asia\Tokyo`・`America\New_York` などが入り、`dist\ddviz\licenses\tzdata-2026.6\` ができた。`uv run --frozen packaging/smoke.py` が通った。`_internal\tzdata` を外すと、smoke の `check_large_table` と Viewer の確かめ（2026-12-12 に消した）がどちらも `ZoneInfoNotFoundError: 'No time zone found with key Asia/Tokyo'` で落ちた（手元の Windows も OS のデータが無いので、smoke は exe に `tzdata` が入っていることを確かめる）。
  - テスト：`tests/compute/test_large_table_task.py` は、fixture `no_os_time_zones`（`tests/conftest.py`。`zoneinfo.reset_tzpath(to=[])` と `ZoneInfo.clear_cache()`、後で戻す）で OS のデータを隠して読む。Linux の CI でも `tzdata` が無いと落ちる（手元で `tzdata` を外すと `ZoneInfoNotFoundError` で落ちた）。
- awesome-datatable の大規模用の部品（2026-12-07 決定・実装。Issue #543。「awesome-datatable の大規模用の部品」）：
  - `packaging/ddviz.spec` の `datas` に、`collect_data_files` で `awesome_datatable_large` と `awesome_datatable` の `.py` 以外のファイル（`awesome_datatable_large/static/` の `large_table.js`・`large_table.css`・`column_index.js`、`awesome_datatable/static/`・`awesome_datatable/templates/`）を入れる。置き場所は PyInstaller の既定の `_internal\<パッケージ名>\...` で、`STATIC_DIR`（`__init__.py` の隣の `static`）が exe でもそのまま指す。`awesome_datatable` の分も入れる理由：`reader` が `awesome_datatable` を import するので、その静的ファイルとテンプレートが無いことで将来落ちる経路を作らない（使わない分だけ zip が数十 KB 大きくなるのは受け入れる）。
  - `hiddenimports` に `awesome_datatable_large` と `awesome_datatable_large.reader` を入れる。理由：子のタスクは関数の中で `reader` を import する（`polars_helpers` と同じ扱い）。どこからも import されないうちから入れ、exe に入ることとライセンスの扱いを先に確かめる。`reader` が読む `awesome_datatable` と `jinja2`・`markupsafe` も入る。
  - ライセンス：awesome-datatable は ddviz と同じ作者なので `bundled_licenses.py` の `EXCLUDED` で除く（配布物の付属情報にライセンスの文書が無い）。`jinja2`・`markupsafe` は付属情報の文書が `licenses\` に写る。
  - `packaging/smoke.py` の `check_large_table_assets` が、`_internal\awesome_datatable_large\static\` の 3 つのファイルが開発環境の `awesome_datatable_large.STATIC_DIR` の同じ名前のファイルとバイト列で同じことと、`_internal\awesome_datatable\templates\datatable\macros.html` があることを確かめる（無いか違えば `missing or changed: <パス>`）。単体テストは `tests/test_packaging_large_table.py`。exe の中で `reader` を動かす確かめは、それを使う子のタスクを足すとき（#532 の 4-1）にする。
  - 確かめたこと（2026-12-07、手元の Windows 11 Pro 26200、PyInstaller 6.22.3）：`packaging/build.py` が `MissingLicensesError` で止まらずに通り、`packaging/smoke.py` も通った。`build/bundled-files.json` に `awesome_datatable_large` の `reader.py` があった（同梱したファイルは 2936 個）。`licenses\` は 41 フォルダで、`jinja2-3.1.6`・`markupsafe-3.0.4` があり、`awesome-datatable` は無い。`_internal` の `awesome_datatable` は約 113 KB、`awesome_datatable_large` は約 92 KB（`.pyc` は PYZ の中なので、どちらも静的ファイルとテンプレート）。

  - `LICENSE-WebView2-SDK.txt`：pywebview が exe に入れる WebView2 の SDK の DLL のライセンス。NuGet の `Microsoft.Web.WebView2` 1.0.3856.49 の nupkg の `LICENSE.txt`（BSD 3-Clause）を、改行だけ CRLF にしたもの。BSD はバイナリの配布で条文の同梱を求める。`tests/test_packaging_notice.py` が、改行を LF に戻した SHA-256 で nupkg のものと同じことを確かめる。
  - `LICENSE-NETStandard.txt`・`THIRD-PARTY-NOTICES-NETStandard.txt`：同梱する .NET Standard の互換用の DLL（「.NET Framework 4.6.2 への対応」）の MIT の条文と第三者の通知。NuGet の `NETStandard.Library.NETFramework` 2.0.0-preview2-25405-01 の nupkg の `LICENSE.TXT`・`THIRD-PARTY-NOTICES.TXT` そのもの（元から CRLF。通知には `©` など非 ASCII の文字が 4 行ある）。`tests/test_packaging_notice.py` が、SHA-256 で nupkg のものと同じことを確かめる。
  - `NOTICE.txt`：英語、ASCII の文字だけ。冒頭に、Python 本体と同梱した他者の Python のパッケージのライセンスが `licenses\` の下にパッケージごと（`<名前>-<版>`）にあることの 1 文。続いて SDK の版と、配布フォルダに実際に入っている DLL の名前（`Microsoft.Web.WebView2.Core.dll`、`Microsoft.Web.WebView2.WinForms.dll`、`WebView2Loader.dll`）、ランタイムは同梱しないこと、.NET Standard の互換用の DLL の入手元・置き場所・ライセンスの 2 つのファイル、同梱の plotly.js の版（basic の部分バンドルであること。ファイル名 `plotly-basic-4.1.1.min.js`）と MIT の条文（MIT は条文の同梱を求める。min.js の先頭は短い表記だけのため）。pywebview を上げて SDK の版が変わったら、2 つのファイルとテストのハッシュを直す。plotly.js を上げたら版を直す。
- 同梱したライセンスの収集（2026-12-06 決定・実装。Issue #513。`packaging/bundled_licenses.py`）：
  - 理由：手書きの `NOTICE.txt` に頼る方式では、依存が増えたときに漏れる。v0.3.1 の zip では、polars、pyarrow（LICENSE と NOTICE）、Python 本体、pythonnet、pywebview、certifi など多くの部品のライセンスの文が無かった。MIT・BSD・Apache-2.0・MPL-2.0・PSF は、配布物に著作権表示とライセンスの文を含めることを求める（Apache-2.0 は NOTICE も）。
  - 同梱したパッケージの求め方：`packaging/ddviz.spec` が、PyInstaller の Analysis の後に、同梱するファイル（`a.scripts`・`a.pure`（PYZ の中のモジュール）・`a.binaries`・`a.datas`）の元のパスを `build\bundled-files.json` に書く。`build.py` は PyInstaller の後でそれを読み、各配布パッケージ（distribution）の `RECORD`（`importlib.metadata` の `files`）と、大文字小文字を区別しない絶対パスで照らす。同梱したファイルを 1 つでも持つパッケージを「同梱した」とする。ファイルで渡す理由：Analysis の結果は PyInstaller のプロセスの中にしか無く、`build.py` は PyInstaller を子プロセスで動かす。COLLECT の datas で渡さないのは、`_internal\` の下に入り、`ddviz.exe` の隣の `licenses\` にならないため。
  - 写すもの：各パッケージの付属情報（`.dist-info`）の `licenses\` の下のすべて（サブフォルダを保つ）。無ければ `METADATA` の隣の `LICENSE*`・`LICENCE*`・`COPYING*`・`NOTICE*`・`AUTHORS*`（大文字小文字を区別しない）。写し先は `dist\ddviz\licenses\<正規化した名前>-<版>\`（名前は PEP 503 の正規化：小文字にし、`-`・`_`・`.` の連なりを `-` にする）。Python 本体の `LICENSE.txt`（`sys.base_prefix` の直下）は `licenses\python-<版>\LICENSE.txt` に写す。どれもバイト列のまま写す（改行は元のまま。多くは LF）。
  - 付属情報にライセンスの文書が無いパッケージは、`packaging/extra-licenses/<正規化した名前>/` の下の手書きのファイルを写す。今は `proxy-tools` の 1 つ。pywebview の依存で、PyPI の 0.1.0 の付属情報には `LICENSE` が無い（`License: MIT` と書くが、上流のリポジトリ github.com/jtushman/proxy_tools のコミット db43f1e の `LICENSE.txt` は BSD で、モジュールの先頭も「BSD, see LICENSE」）。上流の `LICENSE.txt` をバイト列のまま置く（`.gitattributes` の `packaging/extra-licenses/** -text`。`tests/test_packaging_licenses.py` が SHA-256 で確かめる）。
  - ビルドを止める条件：同梱した他者のパッケージで、付属情報にも `extra-licenses` にもライセンスの文書が無いものがあれば、何も写さず、パッケージ名を並べて `build.py` が終了コード 1 で終わる。理由：漏れたまま zip を作らないため。ddviz と polars-helpers（同じ作者のもの）は名前で除く。PyInstaller のブートローダーは Analysis の対象でないので数えない（GPL に例外があり、組み込んだ exe の配布に条件を付けない）。PyInstaller の実行時フックとローダー（`a.scripts`・`a.pure` に入る）は数えるので、`pyinstaller` のライセンスも写る。
  - 確かめたこと（2026-12-06、Windows 11、PyInstaller 6.22.3）：同梱したファイルは 2867 個、`licenses\` は 39 フォルダ・61 ファイル（Python 本体を含む）。`pytest`・`iniconfig`・`pygments`・`requests` も Analysis が同梱していた。`extra-licenses` を空にすると `proxy-tools` を挙げて止まった。`packaging/smoke.py` は通った。
  - PyInstaller のフックが `_internal` に入れた dist-info（numpy など）はそのまま残す（重複は害が無い）。手書きの 3 つ（WebView2 SDK、.NET Standard、plotly.js）は今のまま `NOTICE.txt` と隣の `LICENSE-*.txt` に残す。
- ソースのリポジトリに入れている他者のファイルは、ライセンスの文を隣に置く（2026-12-06 決定。Issue #513）。今は plotly.js の 1 つで、`src/ddviz/static/vendor/LICENSE-plotly.txt` に MIT の全文（`Copyright 2012-2026, Plotly, Inc.` を含む）を置く。min.js の先頭のコメントには許諾文が無いため。改行は LF（`src` のほかのファイルと同じ。属性は付けない）。同じ条文が `NOTICE.txt` にもある（zip の中では `NOTICE.txt` が受け持つ）。`/static/vendor/` から配られても害は無い。Python の依存はリポジトリに入れておらず、利用者が uv で入れるので対象外。
  - plotly.js のファイル（2026-12-15。Issue #737。basic の部分バンドルにした理由は `ui.md`「ページの読み込み」）：`src/ddviz/static/vendor/plotly-basic-4.1.1.min.js`。npm の `plotly.js-basic-dist-min@4.1.1` の tarball（`https://registry.npmjs.org/plotly.js-basic-dist-min/-/plotly.js-basic-dist-min-4.1.1.tgz`）の `package/plotly-basic.min.js` を、バイト列のまま置く。SHA-256 は `99784e3abfb07b142a15e521a439e6d9addceadb3f79553fd24c72774f0649ba`（1,191,749 バイト。改行は LF で、属性は付けない）。先頭のコメントは `plotly.js (basic - minified) v4.1.1` と `Copyright 2012-2026, Plotly, Inc.`、MIT で、`LICENSE-plotly.txt` の条文と同じ権利者。
  - 上げ方：同じパッケージ（`plotly.js-basic-dist-min`）の新しい版の tarball の `package/plotly-basic.min.js` に替え、ファイル名の版、`index.html` の `<script>`、`packaging/NOTICE.txt` の版とファイル名、`tests/js/test_temporal.py` のパス、この項の入手元とハッシュを直す。先頭のコメントの権利者の表記が変わったら `LICENSE-plotly.txt` と `NOTICE.txt` の条文も直す。
- 起動時のランタイムの選び方（exe のとき。`src/ddviz/desktop/window.py` の `_choose_runtime`。開発環境では何もしない）：
  1. `ddviz.exe` の横に `webview2\` があれば、それを使う（`WEBVIEW2_RUNTIME_PATH`）。権限の確認と付与（「WebView2 の固定版の権限」）も行う。ログに `using the WebView2 Runtime in <フォルダ>` を出す。
  2. 無ければ、PC にインストールされた WebView2 のランタイム（Evergreen 版）を探し、見つかれば `WEBVIEW2_RUNTIME_PATH` を設定せずに進む（pywebview がそれを使う）。ログに `using the installed WebView2 Runtime <版>` を出す。
  3. どちらも無ければ、Evergreen 版のインストールか、固定版を `webview2` の名前で置くことを、Microsoft のページの URL とともにメッセージボックスで示し、終了コード 1 で終わる。実行中の目印のファイルを置く前に止まる。
  - 横の固定版を先にする理由：管理者が版を固定したいときに、置くだけで済む。権限の処理もそのまま使える。
  - インストール済みかは、`webview2_access.installed_runtime_version` が、レジストリの `pv` を `HKEY_LOCAL_MACHINE\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}`、`HKEY_CURRENT_USER\SOFTWARE\Microsoft\EdgeUpdate\Clients\{同}` の順に読んで決める。pywebview 6.2.1 の `_is_chromium`（`webview/platforms/winforms.py`）と同じキーで、安定版の GUID だけを見る。空と `0.0.0.0`（アンインストールの跡）は飛ばして次を見る（pywebview も飛ばす）。pywebview の `_is_chromium` は呼ばない。理由：私的な関数で、import すると pythonnet を読み込む。
  - SmartScreen には触らない。同梱しないので、通知の義務が無い。
- 同梱 DLL の Mark of the Web の解除（2026-11-15 決定。Issue #207。`src/ddviz/desktop/dll_access.py`）：
  - 経緯：v0.1.2 の `ddviz-0.1.2-win-x64.zip` を展開した exe が、窓の前に `RuntimeError: Failed to resolve Python.Runtime.Loader.Initialize from ...\_internal\pythonnet
untime\Python.Runtime.dll` で落ちた。ダウンロードした zip を Explorer で展開すると、中のファイルにも `Zone.Identifier`（代替データストリーム）が引き継がれることがあり、.NET Framework はその DLL の読み込みを断る。Issue の調査で、公開 zip（SHA-256 が Release の digest と一致）の `Python.Runtime.dll` を clr-loader で読むと、印なしでは成功、`ZoneId=3` を付けると同じ例外、外すと再び成功した。利用者の実物の DLL の印は未確認。
  - 何をするか：Windows の PyInstaller exe（`sys.frozen` と `sys.platform`）で、窓を開く起動のときだけ、`__main__.py` が `ddviz.desktop.window` を import する前（pywebview が pythonnet を読む前）に、`sys._MEIPASS`（`_internal`）の中の、拡張子が大小を問わず `.dll` の通常のファイル（サブフォルダも）から `Zone.Identifier` を消す。DLL の本体は書かない。印の無い DLL には何も書かないので、印の無い読み取り専用の配布物もそのまま使える。正常時は何も表示しない。開発の起動、`--worker`、`--port`、`--help` ではしない。
  - 範囲：ジャンクション・シンボリックリンクなどの reparse point は辿らない（`is_symlink`・`is_junction`・`FILE_ATTRIBUTE_REPARSE_POINT`）。配布フォルダの外、管理者が横に置く `webview2\`、設定、入力のデータ、保存した CSV・Parquet には触らない。
  - 標準ライブラリのファイル操作（`os.scandir`・`os.stat`・`os.remove` をストリームのパスに）だけで行い、設定の追加、UAC の昇格、外部コマンド（PowerShell の `Unblock-File` など）、OS のセキュリティ設定の変更はしない。ストリームが無い（`FileNotFoundError`）ことだけを「印なし」とし、権限不足などの他のエラーは失敗とする。ただし、ほかのプロセスが消している最中の印は、次のように解除済みとして先へ進む（2026-12-08 決定。Issue #576）。メッセージもログも出さず、消した印の数（`unblock_bundle` の戻り値）には数えない。
    - 削除が `FileNotFoundError`：削除の時点で印は無いので、解除済み。
    - 読み取り（`os.stat`）が `PermissionError`：10ms ごとに読み直す（上限 `DELETE_PENDING_TIMEOUT` = 1 秒）。印が無くなれば印なし（何もしない）、印が在れば削除へ進む、上限まで `PermissionError` のままなら読み取りの失敗。
    - 削除が `PermissionError`：同じように読み直す。印が無くなれば解除済み、印が在れば削除の失敗、上限まで `PermissionError` のままなら削除の失敗。
    - 読み直す理由：Windows は、削除の途中（delete pending）のストリームへの `os.stat` と `os.remove` に `[WinError 5]`（アクセス拒否）を返し、削除が終わると「無い」と答える。権限不足との区別はこの読み直しの結果でつける。
    - 本当の権限不足（読み取り専用の DLL など）は、削除の `PermissionError` の後の 1 回目の読み直しで「印が在る」となり、待たずに止まる。上限まで待つのは、読み取り自体が `PermissionError` を返し続けるときだけ。
    - 経緯（2026-12-08、Windows 11 Pro 26200）：v0.6.0 の zip をダウンロードフォルダに展開した `ddviz.exe` と Viewer の exe が、起動時に `[WinError 2]` の `...dll:Zone.Identifier`（削除の失敗）で、下の「失敗したとき」のメッセージを出して終了することがあった。対象の DLL は回ごとに違った。
      - 2 つの exe は 1 つの `_internal` を共有し（「リリースの exe」の「2 つの exe」）、どちらも窓を開く起動のたびに同じ DLL を解除する。印（`ZoneId=3`）を付けた 500 個のファイルに対して `unblock_bundle` を 2 つのプロセスで同時に走らせると、修正前は 5 回中 5 回、片方が削除の `FileNotFoundError` で失敗した。
      - 削除の `FileNotFoundError` だけを許すと、同じ手順で 5 回中 5 回、片方が削除の `PermissionError`（`[WinError 5]`）で失敗した。その直後に読み直すと印は無かった。読み直しを 1 回だけにすると 10 回中 5 回失敗した（読み直しや読み取りも `[WinError 5]` を返す）。上の読み直し（上限 1 秒）にすると 10 回中 10 回、両方とも成功し、終了後に印の残った DLL は 0 個、2 プロセスの所要は約 0.4 秒だった。
      - 同じ印の `os.remove` が 2 つのプロセスの両方で成功することがある（両方が削除用に開いてから削除の印を付ける）。このため 2 つの戻り値の合計は 500 を超える（例：432 + 395）。
      - 印が 1 つも無い状態（`_internal` の 175 個の DLL のどれにも `Zone.Identifier` が無い）でも起きた。原因は分かっていない（同時起動・窓を開いたままの起動などでは再現せず、その後は出なくなった）。
      - どちらも削除の時点では印が無く、印を外す目的は果たされているので、失敗にしない。2 つの exe の同時起動の排他（ロックファイル・名前付きミューテックス）は入れない。理由：削除中の印を解除済みとして扱えば競合は無害で、ロックは書き込めない共有フォルダや異常終了の後の後始末を扱う必要が増える。
  - 失敗したとき：フォルダの列挙、印の読み取り、削除のどれかが失敗した最初の DLL で止め、`Could not unblock a DLL downloaded from the internet.` と、そのパス、OS のエラー、対処の 2 つ（元の zip のプロパティで `Unblock`（日本語の Windows では「許可する」）を適用して書き込める別のフォルダへ展開し直す。共有フォルダでは管理者が `Get-ChildItem -LiteralPath '<sys._MEIPASS>' -Recurse -File -Filter '*.dll' | Unblock-File` を実行する。パスの `'` は `''` にする）をメッセージボックスで 1 回示し、終了コード 1 で終わる。消した印は戻さない。UI サーバー、worker、WebView2、実行中の目印（`RunLog.start()`）の前なので、次の起動で `ddviz did not exit normally last time.` とは出ない。
  - メッセージボックスは `src/ddviz/desktop/messages.py` の `show_warning`（`window.py` から移した。pywebview を import しない）。
  - 確かめたこと（2026-11-15、Windows 11 Pro 26200）：ビルドした exe のコピーで、32 個の DLL に印を付けて `--check-desktop-runtime` が成功し、印が消え SHA-256 が同じだった（`packaging/smoke.py` 全体で約 7 秒）。印を付けた `Python.Runtime.dll` を読み取り専用にすると、ストリームの削除が `[WinError 5]` で失敗し、終了コード 1 で標準エラーにそのパスを出した。画面の表示までは確かめていない（上の「確かめ方」の範囲）。
- 起動のスプラッシュ（2026-11-17 決定・実装。Issue #267。`packaging/ddviz.spec` の `Splash`、`src/ddviz/desktop/splash.py`）：
  - 経緯：配布の zip を展開して初めて exe を起動すると、窓（起動中の画面か選択の画面）が出るまで数秒、何も表示されなかった（ユーザー指摘）。Explorer の「矢印＋砂時計」のカーソルは OS が出し、窓が出ないまま数秒たつと消える。窓の無いプロセスは自分でカーソルを変えられない。初回に長いのは、展開したばかりの DLL や `.pyd` を最初に読むときの Windows Defender のスキャンと見ている（未計測）。
  - 方式：PyInstaller（6.22.3）の `Splash`。exe のローダー（bootloader）が Python を読む前に Tk の窓で出す。理由：無表示の時間を最も短くできる。Python から Win32 の窓を出す案は Python 本体の読み込みを覆えず、カーソルだけ変える案は窓が無いと実現できない。
  - 見た目：#f3f3f3（タイトルバーの段と同じ色）の無地の PNG、360 × 100 px に、英語の固定の 1 文 `Starting ddviz…`（末尾は U+2026）。文字は Tk の既定のフォント（Windows では Segoe UI）、大きさ -20（負の値は px）、色 `#1f1f1f`、左下の位置 (24, 62)。起動中に書き換えない。画像は `packaging/build.py` の `write_splash_png` が、ビルドのたびに標準ライブラリ（`zlib`・`struct`）だけで `build\splash.png`（固定のパス。PyInstaller の `--clean` が消す `build\ddviz` の外）に書き、`ddviz.spec` がそのパスを読む。理由：決めた時（2026-11-17）はロゴが無く（アイコンは後の「アプリのアイコン」）、リポジトリにバイナリを置かずに済む。段階ごとに文言を変えると、書き換えの箇所とテストが増える。
    - フォントの名前に空白があると（`Segoe UI`）、PyInstaller が Tcl の台本に引用符なしで書くため台本が途中で失敗し、画像も文字も無い Tk の既定の窓（タイトル `tk`、200 × 200）が出た（2026-11-17、開発機で確認）。名前を指定せず既定のフォントを使う。
  - 最前面にしない（`always_on_top=False`）：起動中にほかのアプリへ切り替えれば、その後ろに隠れる。理由：待つ間にほかの作業の邪魔をしない。
  - 出るのは、ブートローダーが動く起動すべて（exe のみ）。初回かどうかは区別しない（区別できない）。開発環境（`uv run -m ddviz`）では出ない。
  - 閉じる処理は `ddviz.desktop.splash.close_splash()` にまとめる。環境変数 `_PYI_SPLASH_IPC`（ブートローダーが付ける）があるときだけ `pyi_splash` を import して `close()` を呼ぶ。2 回目以降、スプラッシュが無いときは何もせず、失敗してもログに書くだけで例外を出さない。閉じる時期：
    1. 窓が出たとき：`window._run` で `window.events.shown` に登録する。理由：窓が出れば窓自体が待ちの目印になる。スプラッシュと窓が重なって見える時間をなくす。
    2. メッセージボックスの前：`messages.show_warning` の先頭。理由：スプラッシュがエラー（DLL の解除の失敗、設定ファイルの誤り、二重起動、WebView2 が無い・権限が無い、前回の異常終了）を隠さないため。
    3. 窓を開かずに終わるとき：`run_window` で `claim()` が `Outcome.FRONT`（起動済みの窓を前に出す）のとき。
    4. 窓を開かない起動：`__main__.main()` の `--worker`・`--check-desktop-runtime`・`--port` に分かれた直後。argparse のエラー、`--help`、例外で落ちたときは、プロセスの終了でブートローダーが片付けるのに任せる。
  - worker では出さない：worker は同じ `ddviz.exe --worker` なので、`ddviz.workers.runner` は環境変数 `PYINSTALLER_SUPPRESS_SPLASH_SCREEN=1` を足した `env` で起動する（ブートローダーはこのときスプラッシュを出さない。6.22.3 のブートローダーにこの名前があることを確かめた）。`packaging/smoke.py`・`packaging/desktop_check.py`（`desktop_check.no_splash_env`）も同じ変数で起動し、CI の runner でも窓を出さない。理由：worker の起動のたびに出さないため。
  - 確かめたこと（2026-11-17、Windows 11 Pro 26200、表示スケール 150%、`uv run --group build packaging/build.py` でビルドした `dist\ddviz\ddviz.exe`。50ms ごとに `EnumWindows` でそのプロセスの見えているトップレベルの窓を調べた）：引数なしの起動で、スプラッシュ（クラス `TkTopLevel`、540 × 150 物理 px）が起動から 0.05 秒で見え、ddviz の窓（WinForms のフォーム）が 0.82 秒で見えた同じ測定で消えた（1 秒以内）。窓が開いている間の 2 つ目の起動は、スプラッシュが 0.05〜0.26 秒に見え、プロセスが 0.36 秒で終わる前に消え、終了コード 0。`--worker`（変数付き）は 3 秒間一度もスプラッシュを出さなかった。フォームに `WM_CLOSE` を送ると終了コード 0。スクリーンショットで、#f3f3f3 の長方形に `Starting ddviz…` が収まって読めた（目で確かめた。画像は PR #271 の本文。ファイルは孤立ブランチ `pr-assets/271`）。開発機では DLL がスキャン済みなので、本物の初回の起動（Defender のスキャンを含む）は再現できない（マージ後にユーザーが確かめる）。
  - zip の大きさ：Tcl/Tk の 2 つの DLL（`tcl86t.dll`・`tk86t.dll`）と `_tcl_data`・`_tk_data`（8 ファイル）が増える。展開後で約 3.5 MB（331,470,440 − 327,965,561 = 3,504,879 バイト）、`tar -a` の zip で約 1.6 MB（115,344,570 − 113,702,124 = 1,642,446 バイト。同じビルドからそれらを除いたフォルダとの比較。exe に入るスプラッシュの資源の分は含まない）。
- アプリのアイコン（2026-12-04 ユーザー判断・実装）：
  - 見た目：暗い背景（`#0b1020`）の角の丸い正方形に、大文字の D と左右反転の D を、縦棒が外の両端にくるように並べ、丸い側を中央で重ねる。重なり（レンズ形）は背景色で抜き、隙間を左右の D の両側に同じ幅で付けて、左右を鏡写しの形にする。塗りは左から右への 6 色のグラデーション（Tailwind CSS の indigo-700 `#4338ca`・blue-600 `#2563eb`・cyan-600 `#0891b2`・emerald-500 `#10b981`・lime-500 `#84cc16`・yellow-400 `#facc15`）。理由：名前の dd（drag & drop）を形にし、色で数値の列の色（カラーバー）を思わせる。ほかの候補（散布図に列のチップを落とす絵、寄木の棒グラフ、ヒートマップ、列から折れ線など）は、ありふれているか、細かすぎるか、ddviz に無い機能を思わせた（候補を並べてユーザーが選んだ）
  - 色の権利：値は Tailwind CSS の標準パレット（MIT）と同じで、plotly のカラースケールではない。流れの似ている Viridis も、matplotlib のために作られた CC0 で、plotly のものではない（2026-12-04 確認）
  - ファイル：元は `src/ddviz/static/icon.svg`（64 × 64 の `viewBox`）。`uv run packaging/icon.py` が、インストール済みの Chrome（dev の Playwright）で 16・24・32・48・64・128・256 px の透過の PNG に描き、そのまま `src/ddviz/static/ddviz.ico`（約 18 KB）に入れる（PNG を入れた ICO。Windows Vista 以降が読める）。SVG を変えたら実行し、両方をコミットする。理由：SVG を描くにはブラウザが要る。ビルド（`packaging/build.py`）のたびに描くと、ビルドが Chrome に頼る
  - 使う所：`packaging/ddviz.spec` の `EXE(icon=...)`（exe のファイル、タスクバー、窓。pywebview は `icon` を渡さないと exe のアイコンを窓に付ける）と、`index.html` の favicon（SVG）。開発環境（`uv run -m ddviz`）の窓は python.exe のアイコンのまま。スプラッシュには入れない
  - テスト：`tests/test_packaging_icon.py`（ICO の組み立て、コミットした ICO に各サイズの RGBA の PNG があること、favicon のリンク）。SVG と ICO が同じ絵かは確かめない（ブラウザが要る）
  - 確かめたこと（2026-12-04、Windows 11 Pro 26200）：`uv run --group build packaging/build.py` でビルドした `dist\ddviz\ddviz.exe` に、アイコンの画像のリソース（`RT_ICON`）が 7 つと、その組（`RT_GROUP_ICON`）が 1 つ入った。窓とタスクバーでの見た目は確かめていない

WebView2 の固定版の再配布の条件（2026-11-02 確認。同梱をやめた理由）：

- 原文は、WebView2 のページ（https://developer.microsoft.com/microsoft-edge/webview2/）で固定版の「Download」を押すと出る画面「MICROSOFT EDGE WEBVIEW2 RUNTIME (FIXED VERSION)」にある。2026-11-02 に 156.0.4314.58 で読んだ。再配布には次の条件が付く。
  - 利用者に、同じ以上に Microsoft を守る条件へ同意させる（2(b)(ii)）。確実に取るには、初回起動時の同意画面が要る。
  - Microsoft を補償する（2(b)(iv)）。
  - ダウンロードサイトを第三者に提供しない（2(c)(iii)）。
  - SmartScreen について利用者に知らせる（4(b)・8）。
- それまでは ScanCode LicenseDB の第三者の写し（`ms-edge-webview2`）で読んでいた。Microsoft の「Distribute your app and the WebView2 Runtime」には条件が書かれていない。
- これらの条件を避けるため、固定版を同梱しないことにした（上）。同梱をやめた後も、pywebview が exe に入れる SDK の DLL は残る。そのライセンスは BSD 3-Clause（NuGet の `Microsoft.Web.WebView2` 1.0.3856.49 の `LICENSE.txt`）で、条文を同梱する（上の `LICENSE-WebView2-SDK.txt`）。
- pywebview、pythonnet、polars など、Python のパッケージのライセンスの同梱は別に扱う。

#### .NET Framework 4.6.2 への対応（2026-12-03 決定。Issue #443）

- 経緯：v0.2.2 の zip を初めて実機の Windows Server 2016 に持ち込んだところ（2026-12-01）、exe が窓の前に `RuntimeError: Failed to resolve Python.Runtime.Loader.Initialize from ...\_internal\pythonnet\runtime\Python.Runtime.dll` で落ちた。v0.1.2 の `Zone.Identifier`（「同梱 DLL の Mark of the Web の解除」）と同じ例外だが、0.2.2 は印を解除してから進むので別の原因。
- 原因：そのサーバーの .NET Framework は 4.6.2（`HKLM\SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full` の `Release` が 394802）で、Server 2016 に最初から入っている版。PyPI の pythonnet 3.2.1 の `Python.Runtime.dll` は .NET Standard 2.0 向け（`Python.Runtime.deps.json` の `runtimeTarget`）で、.NET Framework が .NET Standard 2.0 の DLL を追加のファイルなしで読めるのは 4.7.1 から。
  - pythonnet の文書（https://pythonnet.github.io/pythonnet/python.html の「Loading a Runtime」）は、.NET Framework を「4.6.1 以上、4.7.2 以上を推奨」とし、4.6 系には `--net46-support` でビルドし直した wheel を使う。その設定は、`net461` 向けのダミーのプロジェクト（`src/compat/Python.Runtime.Compat.csproj`）をビルドして、MSBuild が足す .NET Standard の互換用の DLL を `pythonnet/runtime` に置くもの（pythonnet 3.2.1 の sdist の `setup.py`）。PyPI の wheel（`py3-none-any`）には入っていない。
  - 以前の spec の「pythonnet と .NET Framework 4.6.2 以上が要る」（「Server 2016 と使い捨てプロセスの観点での比較」）は pywebview の資料の値で、pythonnet の wheel では足りなかった。
- 決定：.NET Standard の互換用の DLL（4.6.1〜4.7.0 向けの一式、96 個、約 2.9MB）を `packaging/netfx/` に置き、`packaging/ddviz.spec` が `_internal\pythonnet\runtime\`（`Python.Runtime.dll` の横）に入れる。管理者の作業（.NET Framework 4.8 のインストール）は求めない。動作条件は次のとおり（2026-12-03 ユーザー判断。利用者向けは `docs/shared-install.md`）。
  - 推奨は 4.8 以上。pythonnet が推奨する範囲（4.7.2 以上）で、Server 2016 で入れられる最新の版。Windows 11 には最初から入っている。
  - 4.6.2〜4.7.x：同梱の DLL で動くようにし、4.6.2 の Server 2016 の実機で主な操作を確かめた。PyPI の wheel を上流の `--net46-support` と違う入手元の DLL で補った形なので、動かない機能があれば 4.8 を入れてもらう。
  - 理由：実際に使うサーバーが 4.6.2 で、4.8 を入れるには RDP で何人も使う共有サーバーの再起動が要る。「追加のインストールをしない」前提（「要件」の Server 2016 の環境）も保てる。3 つ（実機で足りなかった分）でなく一式にするのは、試していない機能で別の DLL が足りなくなるおそれを減らすため。上流の `--net46-support` も一式を置く。
  - 対象の OS では 4.6.2 より古い版は無い（Server 2016 は 4.6.2 が組み込みで、4.x は上書きで更新されるため戻せない。Windows 11 は 4.8 以上）。そのため、起動時に版を確かめてメッセージを出す処理は入れない。
- 入手元：NuGet の `NETStandard.Library.NETFramework` 2.0.0-preview2-25405-01（nupkg の SHA-256 `c0371dcecd0d683f533883060477a7d1f84616160569ba387315b870790f7055`）の `build/net461/lib/*.dll` をそのまま置く。96 個すべてに Microsoft Corporation の有効な Authenticode の署名がある（2026-12-03、PowerShell 7 の `Get-AuthenticodeSignature`）。`tests/test_packaging_netfx.py` が、ファイル名と SHA-256 の一覧のハッシュで nupkg のものと同じことを確かめる。
  - ライセンスは MIT（nupkg の `LICENSE.TXT`）。条文と第三者の通知を `ddviz.exe` の横に置く（上の `LICENSE-NETStandard.txt`・`THIRD-PARTY-NOTICES-NETStandard.txt`）。
  - 使わなかった入手元：同じ一式の正式版は、.NET SDK と NuGet の `Microsoft.NET.Build.Extensions` 2.2.101 の `net461/lib` にある（上流の `--net46-support` が使うのもこれ）。ライセンスは「Microsoft .NET Library」の条項で、再配布には、配布する人と利用者に同等以上に Microsoft を守る条件へ同意させることと、Microsoft の補償が付く。WebView2 の固定版の同梱をやめた理由（上の「WebView2 の固定版の再配布の条件」）と同じ種類の条件なので使わない。単独のパッケージでは、`System.ValueTuple` 4.5.0 は MIT だが、`System.Runtime.InteropServices.RuntimeInformation` 4.3.0 はライセンスへの同意を求める。
  - プレビュー版と正式版の比較（2026-12-03。PowerShell 7 の `System.Reflection.Metadata` で、アセンブリの版・参照・型の振り向け先・型の定義・IL を比べた）：96 個はバイト列ではすべて違う（署名などで 24〜32 バイト）。中身は 93 個が同じで、違うのは実装を持つ 3 個（`System.Diagnostics.Tracing.dll`、`System.IO.Compression.dll`、`System.Net.Http.dll`）。実機で足りなかった 3 個（下）は同じ。正式版には `netfx.force.conflicts.dll`（ビルド時だけ使い、MSBuild も出力に入れない）が加わる。
  - `net462/lib` などの上の版向けの差し替え（MSBuild が対象の版に応じて使う）は使わない。上流の `--net46-support`（`net461` 向け）と同じく `net461` の一式にした。
- 置き場所：clr-loader 0.3.1 の `ClrLoader.dll` は `Python.Runtime.dll` を `LoadFrom` で読み、依存する DLL は `Python.Runtime.dll` と同じフォルダから見つかる（実機で確かめた。下）。`_internal` の中なので、Mark of the Web の解除（「同梱 DLL の Mark of the Web の解除」）の対象にもなる。exe の `.config`（バインドの振り替え）は無くても動いた。
- 4.7.1 以降の環境：本体の GAC に同じ名前と版のアセンブリがあり、そちらが使われる。確かめたこと（2026-12-03、Windows 11 Pro 26200、.NET Framework 4.8.1）：開発環境の `pythonnet/runtime` に一式を置いて pythonnet を読むと、`netstandard` 2.0.0.0・`System.ValueTuple` 4.0.0.0・`System.Runtime.InteropServices.RuntimeInformation` 4.0.0.0 はどれも `C:\WINDOWS\Microsoft.Net\assembly\GAC_MSIL\` から読まれた。一式を入れてビルドした exe で `packaging/smoke.py`（印を付けた 130 個の DLL の解除と `--check-desktop-runtime`）が通った。
  - 4.7.0 は試していない。本体に `ValueTuple` があり `netstandard.dll` が無いので、同梱の `netstandard.dll` が同梱の `System.ValueTuple.dll` を指し、型が二重になる。対象の OS（Windows 11、Server 2016）には 4.7.0 の組み込みが無い。
- 確かめたこと（実機。2026-12-01〜02、Windows Server 2016、.NET Framework 4.6.2）：同じサーバーの別のアプリのフォルダにあった互換用の DLL を、v0.2.2 の `_internal\pythonnet\runtime\` に 1 つずつ入れ、`ddviz.exe --check-desktop-runtime` の標準エラー（pythonnet の `Loader.Initialize` が .NET の例外を書く。窓の起動ではコンソールが無く消える）で次に足りない DLL を見た。
  - 何も入れない：`Failed to resolve Python.Runtime.Loader.Initialize`（`Python.Runtime.dll` を読めない）。
  - `netstandard.dll` を入れる：`Failed to initialize Python.Runtime.dll`。`FileNotFoundException: System.Runtime.InteropServices.RuntimeInformation, Version=0.0.0.0`（`LibraryLoader.get_Instance`）。
  - さらに `System.Runtime.InteropServices.RuntimeInformation.dll`：`FileNotFoundException: System.ValueTuple, Version=0.0.0.0`（`TypeManager..cctor`）。
  - さらに `System.ValueTuple.dll`：`desktop_runtime_ok`。ふつうの起動で窓が開き、選択の画面の `Open files…`・`Open folder…`、読み込みと描画、ズーム、`… → Edit → Preferences…` と「Apply」、グラフ画像のコピー、データの保存（保存のダイアログ）が動いた。窓を開いている間の `ddviz.exe` は 6 個（本体と 5 つのプールの待機中の worker）で、窓を閉じると 6 個とも消え、次の起動で異常終了の表示は出ず、ログに例外は無かった。
  - 入れた 3 個の SHA-256 は、`netstandard.dll` が正式版（`Microsoft.NET.Build.Extensions` 2.2.101）と同じ。ほかの 2 個は、プレビュー版・正式版・単独のパッケージ（`System.ValueTuple` 4.3.0〜4.5.0、`RuntimeInformation` 4.3.0）のどれとも違った（別のビルド）。同梱するプレビュー版の一式そのものは、実機では試していない（「未確認事項」）。
  - そのサーバーでは、src から `uv run -m ddviz <フォルダ> --recursive --port N` で起動し、Chrome で画面を開けた（pythonnet を使わない）。Server 2016 の標準ブラウザは IE11 だが、そのサーバーには Chrome が入っていた。

#### Python の版と CPU の前提（2026-10-30）

- Python は 3.13 に固定する（2026-10-30 ユーザー判断）。リポジトリの直下の `.python-version` を `3.13` にし、`requires-python` を `>=3.13,<3.14` にする。CI も 3.13。
- 理由：想定する Server 2016 の共有サーバーで Python 3.13 が動いている実績がある（2026-10-30 ユーザー回答）。exe を作って動かしたのも 3.13（「最小構成の exe」）。3.14 は保守の期間が 1 年長いが、同梱するもの一式での確認が無い。ddviz は Python を同梱して固定するオフラインの exe なので、保守の期間の差は大きくない。
- polars の標準版が前提にする CPU の命令は、uv のキャッシュにあった 1.0.0〜2.1.0 で比べると次のとおり（`_cpu_check.py` の `_POLARS_FEATURE_FLAGS`、1.34 以降は `_polars_runtime_32/build_feature_flags.py`）。1.x 系に下げても AVX2 の前提は外れない。
  - 1.0.0〜1.1.0：SSE3、SSSE3、SSE4.1、SSE4.2、POPCNT、AVX、AVX2、FMA、BMI1、BMI2、LZCNT、PCLMULQDQ
  - 1.3.0〜2.1.0：上に CMPXCHG16B と MOVBE を足したもの（どの版も同じ）
- 同じ共有サーバーで、今と同じ前提の命令を求める版の polars の標準版が動いている実績がある（2026-10-30 ユーザー回答）。そのため、共有サーバーの CPU は AVX2 の前提を満たす。
- polars は import のときに CPU の命令を調べ、足りなければ警告を出して互換版（`polars[rtcompat]`）を勧める（`POLARS_SKIP_CPU_CHECK` で飛ばせる）。ddviz の exe は窓だけでコンソールが無いので、この警告は利用者に見えない。
- 標準版だけを使い、AVX2 に対応していない CPU には対応しない（2026-10-30 ユーザー判断）。理由：使う環境（共有サーバーと Windows 11 の PC）はどれも AVX2 を持つ。共有サーバーは上の実績で確かめた。Windows 11 が公式に対応する CPU（Intel は第 8 世代以降、AMD は Zen+ 以降）は、どれも AVX2 を持つ。比べた案：互換版（`polars[rtcompat]`）を使う、起動時に CPU を調べて標準版と互換版を切り替える。

## 計測結果

### 最小構成の exe（2026-10-28）

「次のアクション」の旧 8 番。今の画面を pywebview の窓で開く exe を PyInstaller の onedir で作り、WebView2 の固定版を同梱して Windows 11 で動かした。テスト用のデータは 100 万行（x, y, c と、3・2・4 水準の文字列 g1, g2, color）。スクリプトは `tmp/`（作業後に削除）。

依存（2026-10-28 に追加）：

| 依存 | 版 | 用途 |
| --- | --- | --- |
| pywebview | 6.2.1 | 窓。Windows では pythonnet 3.2.1、clr-loader 0.3.1、bottle、proxy-tools が一緒に入る（pythonnet は Windows だけ） |
| pyinstaller | 6.22.3（`build` グループ。pyinstaller-hooks-contrib 2026.9） | exe 化。uvicorn、pywebview、pythonnet の hook は hooks-contrib にある |
| WebView2 固定版 | 156.0.4314.50（x64） | Microsoft の WebView2 のダウンロードページ（Fixed Version）にある、その時点の最新の安定版（2026-10-28 ユーザー判断）。`packaging/build.py` が URL から取り、Authenticode の署名が Microsoft で有効なことを確かめてから `expand` で展開する。リポジトリには入れない（`packaging/webview2/`）。ページに載るのは最新と 1 つ前のメジャー版の最新パッチだけなので、使う版は手元に残す。Server 2016 で動く最後の版に固定するのは、版が止まったときに決める |

大きさ：

| 項目 | 大きさ |
| --- | --- |
| 固定版の .cab | 296MB |
| 固定版の展開後 | 675MB（257 ファイル。`msedge.dll` だけで 339MB） |
| PyInstaller の出力（`_internal`） | 218MB（うち polars 161MB） |
| 配布フォルダ全体 | 902MB。zip（Windows の `tar -a`）で 375MB |

- Microsoft の文書では「固定版は 250MB 超」とあり、spec に書いていた約 150MB は古い見込みだった。

動作の確認（Windows 11 Pro 26200、WebView2 のリモートデバッグ（`WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=…`）で画面を操作した）：

- WebView2 は同梱の `dist\ddviz\webview2\msedgewebview2.exe` で動き、ユーザーデータは `%LOCALAPPDATA%\ddviz\webview2` に置かれた。
- 待機の worker は `ddviz.exe --worker` で立ち、窓なしの exe（`console=False`）でも stdin・stdout のパイプで通信できた。
- Load、描画（3 × 2 パネル × 4 系列）、ズーム（`relayout`）、マウスのドラッグでのパン、ホバー（カーソルの下の行の値と、ピクセルの行数）が動いた。
- 窓を閉じると、ddviz.exe、worker、WebView2 のプロセスがすべて終了し、目印ファイルも消えた。
- ddviz.exe 本体だけを強制終了しても、worker（Job Object）と WebView2（ホストの終了で自ら終わる）は残らなかった。目印ファイルは残り、次の起動でメッセージボックス（「前回の ddviz は正常に終了しませんでした」とログの場所）が出た。
- 引数なしで起動すると「開く」ダイアログが出た。キャンセルすると正常に終了した。
- exe の起動からサーバーが待ち受けるまで約 1.7 秒（初回）。

待機の worker を起動してから `ready`（polars の import の完了）が返るまで（6 回）：

| 起動するもの | 時間 (s) |
| --- | --- |
| `ddviz.exe --worker` | 0.36〜0.38 |
| 開発環境の `python -m ddviz.workers.worker`（venv のランチャー経由） | 1.07〜1.11 |
| 参考：`ddviz.exe --help`（polars を import しない） | 0.21〜0.23 |

- exe では、待機プロセスの起動は開発環境の約 1/3。onedir の exe の起動そのものが約 0.2 秒、polars の import は約 0.15 秒。

公式のサポート情報（Server 2016 の実機が無いため）：

- WebView2 の対応 OS は Edge と同じで、Microsoft Learn の WebView2 の概要に Windows Server 2016（LTSC）が載っている。いつまで Server 2016 で新しい版が出るかは書かれていない。
- Python 3.13 は Windows 8.1 以降を対象とする（docs.python.org の Using Python on Windows。PEP 11 により、Microsoft の延長サポートの間だけ対象にする）。Server 2016 は Windows 10 1607 相当なので含まれる。想定する共有サーバーで 3.13 が動いている実績もある（2026-10-30 ユーザー回答。「Python の版と CPU の前提」）。
- Microsoft の「Distribute your app and the WebView2 Runtime」によれば、Windows 10 では固定版 120 以降、未パッケージの Win32 アプリは、固定版のフォルダに `icacls <固定版のフォルダ> /grant *S-1-15-2-2:(OI)(CI)(RX)` と `*S-1-15-2-1:(OI)(CI)(RX)`（ALL RESTRICTED APPLICATION PACKAGES と ALL APPLICATION PACKAGES の読み取り）を付けないと動かない。描画のプロセスを AppContainer の中で動かすようになったため。Windows 11 は対象外で、今回の確認では要らなかった。Server 2016 は Windows 10 系なので要る見込み。また、固定版はネットワーク上の場所や UNC パスからは動かない。→ 起動時に確かめて付け、付けられなければ管理者向けのコマンドを示して止まることにした（2026-10-30。「UI のサーバーと使い捨てプロセスの通信」の「WebView2 の固定版の権限」）。

固定版の権限の確認と付与（2026-10-30。Windows 11 Pro 26200 で、判定に Server 2016 のビルド番号 14393 を渡して測った。スクリプトは `tmp/`（作業後に削除））：

| 処理 | 時間 |
| --- | --- |
| 固定版のフォルダ（`dist\ddviz\webview2`、273 項目）の DACL を読んで判定する（20 回） | 0.08〜0.33ms |
| 権限が無い固定版のコピーに `icacls` で付けて、読み直す（初回の起動の 1 回だけ） | 0.06 秒 |
| 付けた後の 2 回目の起動の確認 | 0.19ms |

- 付けた後は、中のファイル（例 `msedgewebview2.exe`）にも 2 つの SID の `(I)(RX)`（継承）が付いた。`icacls` は `/T` なしでも、フォルダに付けた継承する ACE を中へ広げる。
- 付けられない場合は、所有者の暗黙の権限を `OWNER RIGHTS`（`S-1-3-4`）の読み取りだけに絞った一時フォルダで再現した。`icacls` が失敗し、確認は False を返した。
- 管理者向けのコマンド（`icacls "<フォルダ>" /grant "*S-1-15-2-2:(OI)(CI)(RX)" "*S-1-15-2-1:(OI)(CI)(RX)"`。引数を `"` で囲む）は、PowerShell でも cmd でもそのまま通った（自分のフォルダで確かめた）。囲まないと、PowerShell は `(OI)` をコマンドとして実行しようとしてエラーになる（確かめた）。
- Windows 11 の `C:\Program Files` には、2 つの SID の読み取り（フォルダ自身には RX、中へは継承するだけの GENERIC_READ | GENERIC_EXECUTE）が既に付いていた。その下にコピーした固定版は継承で権限を得るので、確認だけで済み、管理者のコマンドは要らない見込み。`C:\Users\Public` と `C:\ProgramData` には付いていない。判定は、継承するだけの ACE と、フォルダ自身に効く ACE の両方を見る。
- メッセージボックスの文は Ctrl+C でコピーできる（Windows の MessageBox の機能）ので、メッセージにそう書いた。

### CI での exe のビルド（2026-11-02。Issue #71）

`.github/workflows/exe.yml` を、PR #82 で windows-latest に流した（run 41394777816）。WebView2 の固定版は毎回 Microsoft から取る（キャッシュしない）。

| step | 時間 |
| --- | --- |
| Build（依存の取得、WebView2 の .cab の取得・署名の確認・展開、PyInstaller、コピー） | 57 秒（うち .cab の取得と署名の確認まで約 13 秒） |
| Smoke test（`packaging/smoke.py`） | 2 秒 |
| Zip（`tar -a`） | 28 秒 |
| artifact に上げる | 6 秒 |
| ジョブ全体 | 1 分 50 秒 |

- zip は `ddviz-0.1.0-win-x64.zip`、425,221,782 バイト（405.5 MiB）。2 GiB の上限の約 1/5。「最小構成の exe」（2026-10-28）の 375MB より約 30MB 大きい（その後に足した依存とコードの分と見ているが、内訳は測っていない）。展開すると 991 MiB（`du -sm`）。
- 手元（Windows 11 Pro 26200）で、WebView2 を取得済みのときの `packaging/build.py` は 43 秒。
- artifact の zip を手元に落とし、Windows の `tar -x` で展開して確かめた：`packaging/smoke.py <展開した exe>` が通った。展開した `ddviz.exe` を Parquet ファイルを引数に窓付きで起動し、WebView2 のリモートデバッグ（`WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=…`）で見ると、起動から 2.0 秒でページが開き、2.4 秒で列の欄にファイルの列名が出た。WebView2 は展開したフォルダの `webview2\msedgewebview2.exe`（7 プロセス）で動いた。窓を閉じる（`CloseMainWindow`）と終了コード 0 で終わり、展開したフォルダから動くプロセスは残らなかった。
- リリースへの添付そのもの（`release.yml` の publish のジョブ）は、タグを付けないと動かないため、プルリクエストでは動かさない。v0.1.1 では添付の前のスモークテストで落ちた（Issue #190）。次の版のリリースで確かめる。

2 つの exe にしたとき（2026-12-07。Issue #552。Viewer の exe は 2026-12-12 に消した：Issue #636。「リリースの exe」の「exe は `ddviz.exe` 1 つ」）：

手元（Windows 11 Pro 26200、PyInstaller 6.22.3）で、main（4266b2c）と変更の後のそれぞれで `uv run --frozen --group build packaging/build.py` を 1 回ずつ動かし、zip は Windows の `tar -a`（CI の Zip と同じ）で作った。大きさとファイル数はビルドで決まる値で、閾値には使わない。

| | 前（main。`ddviz.exe` だけ） | 後（`ddviz.exe` と Viewer の exe） | 差 |
| --- | --- | --- | --- |
| zip の大きさ | 117,930,783 バイト | 119,505,324 バイト | +1,574,541 バイト（+1.3%） |
| `dist\ddviz` のファイル数 | 1,062 | 1,063 | +1（Viewer の exe） |
| `dist\ddviz` の大きさ（展開後） | 335,969,328 バイト | 337,694,832 バイト | +1,725,504 バイト |
| Viewer の exe の大きさ | — | 1,725,504 バイト | |
| `packaging/build.py` の時間 | 38 秒 | 32 秒 | |

- 展開後の増えた分は Viewer の exe の大きさと同じで、`_internal` は変わらない（共有した）。Viewer の exe の中身は、ブートローダー、Viewer の PYZ（当時は起動と Viewer の `__main__` に要る標準ライブラリのモジュール 112 個。`build\ddviz\PYZ-01.toc`）とスプラッシュの資源。
- ビルドの時間は 1 回ずつで、前のほうが長いのは、この作業ツリーで初めてのビルドだったため（依存の同期を含む）と見ている。2 つ目の `Analysis` で目立って長くはならなかった。

CI の Exe ジョブ（windows-latest）。基準は、この PR（#554）を作った時点の main で最後に Exe ジョブが動いた run（PR #550 の head 08c89d0。main の 4266b2c と同じ中身）：

| step | 前（run 47742989290） | 後（run 47749211826、0abb1c1） |
| --- | --- | --- |
| Build | 42 秒 | 37 秒 |
| Smoke test | 10 秒 | 9 秒（Viewer の exe の確かめを含む） |
| Zip | 10 秒 | 9 秒 |
| artifact に上げる | 3 秒 | 3 秒 |
| ジョブ全体 | 1 分 26 秒 | 1 分 13 秒 |

- 1 回ずつの比べで、差は runner のばらつきの内と見ている（2 つ目の exe で長くはならなかった）。
- 後の artifact の `ddviz-0.4.0-win-x64.zip` は 120,618,989 バイト・1,108 ファイルで、`tar -tf` で `ddviz/ddviz.exe` と Viewer の exe が並び、`_internal` で始まるフォルダは `ddviz/_internal/` だけだった。CI のファイル数と大きさが手元と違うのは、runner の環境で同梱するものが違うため（印を付けた DLL も手元の 130 個に対し、前の run 47742989290 と後の run のどちらも 175 個）。

Viewer の中身を入れたとき（2026-12-07。Issue #551）。上の表と同じ手元で、`packaging/build.py` と `packaging/smoke.py` を 1 回ずつ動かした（どちらも終了コード 0）。前は上の表の「後」の値（最小の入口の Viewer の exe。#552 のマージ後の main）：

| | 前 | 後 | 差 |
| --- | --- | --- | --- |
| zip の大きさ | 119,505,324 バイト | 131,578,840 バイト | +12,073,516 バイト（+10.1%） |
| `dist\ddviz` のファイル数 | 1,063 | 1,066 | +3（Viewer の静的ファイル） |
| `dist\ddviz` の大きさ（展開後） | 337,694,832 バイト | 349,826,880 バイト | +12,132,048 バイト |
| Viewer の exe の大きさ | 1,725,504 バイト | 13,853,774 バイト | +12,128,270 バイト |

- 増えた分はほぼ Viewer の exe の PYZ（polars・FastAPI などの Python のモジュール。`build\ddviz\PYZ-01.toc` は 1,824 個）で、`_internal` に増えたのは静的ファイルの 3 つだけ。PYZ を exe ごとに持つ決定（当時の「リリースの exe」の「2 つの exe」）のとおりで、受け入れる（`ddviz.exe` は 14,754,029 バイトで、同じ大きさの程度）。

### exe の外向きの接続（2026-11-22。Issue #377）

- 環境：開発用の PC（Windows 11 Pro 26200）、Evergreen の WebView2 157.0.4341.60、管理者権限なし。exe はこのブランチを `packaging/build.py` で作った。
- 方法：exe を `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--remote-debugging-port=<port>"` で起動し、Playwright の `connect_over_cdp` でつないで、起動（選択の画面）→ Parquet を開く（ファイルのダイアログに Win32 のメッセージでパスを入れて「開く」を押す）→ x と y を D&D して描画 → ホバー → ズーム → フィルタ（文字列の列をフィルタ欄へ）→ PNG のコピー → データのダウンロード（CSV。ダウンロードに保存された）→ `New` → 2 分そのまま → 終了（`Quit`）を、手順の間に 5 秒ずつ置いて行った。その間、PowerShell で 0.5 秒ごとに対象のプロセスの PID を取り直し（`dist\ddviz` の下の ddviz.exe とその子、`%LOCALAPPDATA%\ddviz\webview2` をユーザーデータにする msedgewebview2.exe。最大 12 個が同時にあった）、`Get-NetTCPConnection -OwningProcess` で相手が 127.0.0.1 でない接続を記録した（待ち受けと、つないでいない `Bound` は除く）。WebView2 のネットワークサービスの要求は、Chromium の net-log（`--log-net-log`）でも見た。
  - CDP の注意：`connect_over_cdp` は既定で、ダウンロードを Playwright のフォルダへ回す（`Browser.setDownloadBehavior`）ので、ddviz のダウンロードの保存（`Downloads`）が`Saving…`のまま終わらなかった。`no_defaults=True` を付けてつなぐ。
- 結果（コンポーネントの更新と WPAD を止める前）：
  - ddviz.exe（窓、子）：127.0.0.1 だけ。
  - ネットワークサービス（msedgewebview2.exe の `network.mojom.NetworkService`）：起動の約 60 秒後に `edge.microsoft.com`（150.171.27.11・150.171.28.11 の 443）。net-log では `https://edge.microsoft.com/componentupdater/api/v1/update`（コンポーネントの更新）。ほかに WPAD（プロキシの自動検出）の `wpad` への問い合わせがあった。`--disable-component-update` と `--no-proxy-server` で、どちらも無くなった（`--disable-background-networking` では更新は止まらなかった）。→ 窓の引数に足した（「窓」）。
  - ブラウザープロセス（msedgewebview2.exe の `--type` の無いもの）：起動の 2〜4 秒後に、40.99.x か 40.104.x（回ごとに違う：40.99.16.226、40.99.32.18、40.99.34.2、40.99.93.242、40.104.71.130、40.104.115.114、40.104.121.114）の 443 へ 2〜3 本。`outlook.office365.com`・`substrate.office.com` を名前解決した結果と同じ範囲（Microsoft 365 の入口）。その後の操作と 2 分の無操作の間には出なかった。net-log には出ない（ネットワークサービスを通らない）。CDP を付けずに起動し、選択の画面のまま 40 秒置いて窓を閉じたときも出た（ddviz のページや CDP によらない）。この PC の DNS キャッシュ（`Get-DnsClientCache`）は空で、名前は分からなかった。`--disable-component-update`、`--no-proxy-server`、`--disable-background-networking` では止まらない。→ OneAuth による Windows のアカウントのプロフィールの取得だった。Issue #514 で止めた（下の「OneAuth と実験の設定（Issue #514）」）。
- 結果（止めた後、同じ手順）：127.0.0.1 以外は、上のブラウザープロセスの 2 本（40.99.32.18:443）だけ。UDP の待ち受け（`Get-NetUDPEndpoint`）は無かった。
- 窓の取り消しの確認（開発環境の `uv run -m ddviz` を同じく CDP で操作）：選択の画面とグラフの画面の両方で、`location.href = "https://example.com/"` はページを変えず（ログに `cancelled a navigation`）、`window.open("https://example.com/")` は `null` を返して窓もページも増えず（ログに `refused a new window`）、既定のブラウザ（Chrome）も example.com を開かなかった（コマンドラインに example.com を持つ chrome.exe・msedge.exe が 5 秒の間に現れない）。グラフの画面の再読み込み、`New` の後の選択の画面と待ち画面、`New` の後に開いた別のポートの入力は、今どおり表示された。
- この方法で確かめられないこと：
  - 名前の問い合わせ（DNS）：Windows では DNS Client サービス（svchost）が代わりに問い合わせるので、対象のプロセスの接続には現れない。
  - UDP の送信先：`Get-NetUDPEndpoint` では送り先が分からない。
  - 0.5 秒の間に始まって終わった短い接続。
  - 管理者権限の要る記録（`pktmon`、ファイアウォールの遮断のログ）と、オフラインの共有サーバー（Server 2016）での確認はしていない（Issue #377 の範囲外）。ブラウザープロセスの接続の相手は、Issue #514 で管理者権限なしに突き止めた（下）。

#### OneAuth と実験の設定（2026-12-06。Issue #514）

- 環境：開発用の PC（Windows 11 Pro 26200）、Evergreen の WebView2 158.0.4370.61、管理者権限なし。Windows には Microsoft アカウントでサインインしている。
- 方法：`uv run -m ddviz`（選択の画面）を起動し、40 秒の間、0.5 秒ごとに ddviz の WebView2（コマンドラインの `--user-data-dir` に `ddviz\webview2` を含む msedgewebview2.exe）の TCP の接続を `Get-NetTCPConnection -OwningProcess` で取り、窓を `CloseMainWindow` で閉じた。候補ごとに 3 回。ブラウザープロセスが読み込んだ DLL（`Get-Process` の `Modules`）も記録した。ネットワークサービスの要求は net-log で見た。
- 再現：ユーザーデータのある起動では、毎回、ブラウザープロセスが起動の約 4 秒後に 40.99.x・40.104.x・52.97.x・52.98.x の 443 へ 2〜3 本つないだ。このとき `oneauth.dll`、`MicrosoftAccountWAMExtension.dll`、`schannel.DLL` が読み込まれていた。ユーザーデータの無い初回の起動では出ず、`oneauth.dll` も読み込まれなかった。
- 相手：frida でブラウザープロセスの WinINet と名前解決の呼び出しを記録すると（同じユーザーのプロセスなので管理者権限は要らない）、`oneauth.dll` が WinINet で `substrate.office.com` を引き、`GET /imageB2/v1.0/me/image/$value` と `GET /profileb2/v2.0/me/V1Profile`（Windows のアカウントの写真とプロフィール）を要求していた。WinINet を使うので Chromium の net-log には出ず、名前解決もブラウザープロセスの中で行う。ddviz のデータは載っていない。
- 効かなかったもの（3 回とも接続が残った）：`--disable-background-networking`、`--disable-domain-reliability`、`--disable-sync`、`--disable-features=msOneAuthWAM` だけ、`--disable-features=msForceOneAuthWAM` だけ。1 回ずつ試して残ったもの：`--force-first-run`、アカウント・暗黙のサインイン・SSO まわりの機能（`msEdgeOSAccountInfoSubstrate`、`msImplicitSignin`、`msLoadOneAuthInBackground`、`msEnableProfileMSAAccountSSO` など）を切ること、Preferences の `signin.allowed` を false にすること（起動で true に戻された）。pywebview（`edgechromium.py`）は `AllowSingleSignOnUsingOSPrimaryAccount` を設定しない（既定の false）。
- 効いたもの：`--disable-features=msForceOneAuthWAM,msOneAuthWAM`（2 つ一緒）。3 回とも接続 0 本で、`oneauth.dll` も読み込まれなかった。ブラウザーの文字列にある `ms` で始まる機能のうち、アカウント・サインイン・SSO・OneAuth・同意を名前に含む 178 個を一度に切ると止まり、そこから外しても止まるものを外していって残ったのがこの 2 つ。
- 初回の起動の実験の設定：ユーザーデータの無い初回の起動では、ネットワークサービスが `https://config.edge.skype.com/config/v1/Edge/<版>?...&agents=EdgeConfig%2CEdgeFirstRunConfig...` と `...agents=EdgeRuntimeConfig%2CEdgeDomainActions...` を取り、`ecs.nel.measure.office.net` へ NEL の報告を送っていた（net-log で 4 回とも）。接続は短く、0.5 秒ごとの記録では初回の起動 10 回のうち 4 回だけ見えた（150.171.22.17、52.123.254.x の 443）。Issue #377 の計測はユーザーデータのある起動だったので出ていなかった。2 回目からの起動（40 秒）には出なかった。`--disable-variations-seed-fetch` を付けると、初回の起動 4 回とも net-log に 127.0.0.1 以外への要求が無く、`VariationsSeedV2` も空のままだった。
- 足した後の確認：
  - 開発環境（引数を足さずに `uv run -m ddviz`）：ユーザーデータのある起動 3 回、ユーザーデータの無い初回の起動 3 回とも、40 秒の間に 127.0.0.1 以外への接続は 0 本、net-log にも 127.0.0.1 以外への要求は無く、`oneauth.dll` は読み込まれなかった。
  - exe（このブランチを `packaging/build.py` で作った）：Issue #377 と同じ一通りの操作（起動 → `Open files…` のダイアログに Win32 のメッセージでパスを入れて Parquet を開く → x と y を D&D して描画 → ホバー → ズーム → フィルタ → PNG のコピー → CSV のダウンロード → `New` → 2 分そのまま → 窓を閉じる）を CDP（`no_defaults=True`）で 2 回行い、2 回とも ddviz.exe とその子、WebView2（最大 13 プロセス）の 127.0.0.1 以外への接続は 0 本だった。ホバーのラベル（`行番号` など）が出て、列の検索欄に入れた「日本語」（CDP の `insertText`。IME の変換は通していない）が入り、クリップボードには PNG と Bitmap の画像（2579 × 2407）が入り、CSV はダウンロードに保存され、`New` で選択の画面に戻り、窓を閉じると終了コード 0 で終わった。
