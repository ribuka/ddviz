# ソースから動かす・exe を作る

ソース（リポジトリ、または Releases の Source code）から ddviz と Parquet の Viewer（ddviewer）を動かす人と、exe を作る人向けの手順です。

- [uv](https://docs.astral.sh/uv/) を使います。
- どのコマンドもリポジトリのルートで実行します。

## 起動

```bash
# 窓で開く。Parquet を省くとファイル選択ダイアログが開く
uv run -m ddviz path/to/data.parquet

# 窓を開かず、ブラウザで使う（開発中）
# 表示されるトークン付きの URL（http://127.0.0.1:<ポート>/?token=...）をブラウザで開く
uv run -m ddviz path/to/data.parquet --port 8000

# Parquet の Viewer。ファイルかフォルダを表で見る（省くと開く画面とダイアログ）
uv run -m ddviewer path/to/data.parquet
```

- トークンは起動ごとに作ります。トークンの無いリクエストは 403 で断ります。

## exe の作成

Windows で実行します。

```bash
# dist\ddviz\ に出力する（scripts\build.bat も同じコマンドを実行する）
uv run --group build packaging/build.py
```

- PyInstaller（onedir）で作ります。ネットからは何も取りません。
- 出力の中身：

| パス | 中身 |
|------|------|
| `dist\ddviz\ddviz.exe` | 起動する exe |
| `dist\ddviz\ddviewer.exe` | Parquet の Viewer の exe（`ddviz.exe` と `_internal\` を共有します） |
| `dist\ddviz\config\` | 設定 |
| `dist\ddviz\LICENSE-*.txt`・`THIRD-PARTY-NOTICES-*.txt`・`NOTICE.txt` | WebView2 の SDK と .NET Standard の互換用の DLL のライセンスと通知 |
| `dist\ddviz\licenses\` | 同梱した他者の Python のパッケージ（`<名前>-<版>\`）と Python 本体（`python-<版>\`）のライセンス。ビルドが自動で集め、ライセンスの文書が見つからないパッケージがあればビルドを止める |

- .NET Framework 4.6.2（Windows Server 2016 の標準）でも窓を開けるよう、.NET Standard の互換用の DLL（`packaging\netfx\`）を pythonnet の `Python.Runtime.dll` の横に入れます。
- WebView2 のランタイムは同梱しません。
  - `ddviz.exe` と `ddviewer.exe` は、横に `webview2\` のフォルダ（固定版）があればそれを使います。
  - 無ければ、PC にインストールされた WebView2 のランタイムを使います。

## 配布

- `dist\ddviz` フォルダごと zip にして渡します。起動は `ddviz.exe`（グラフ）か `ddviewer.exe`（表で見る）です。
- WebView2 の入っていない PC や共有の場所に置くときは [shared-install.md](shared-install.md) を参照してください。
