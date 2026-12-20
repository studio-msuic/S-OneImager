# S-OneImager source code

[日本語](#日本語)

S-OneImager uses the S-Imager acquisition engine. This folder contains S-OneImager and the S-Imager files needed to build and check it, in the same layout as the development folder.

| Path | Contents |
|---|---|
| `S-OneImager/` | The app, tests, PyInstaller spec and `tools/release_check.py` |
| `src/simager/` | S-Imager acquisition engine |
| `assets/`, `third_party/` | Bundled files and license texts |
| `tools/` | Build checks (`build_deps.py`), source comparison (`release_check.py`, `release_privacy.py`) and notices (`third_party_notices.py`) |
| `requirements.lock.txt` | Exact package versions (Python 3.12.10, 64-bit Windows) |

## Build and check

Run in PowerShell in this folder.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install --no-deps -r requirements.lock.txt
cd S-OneImager
..\.venv\Scripts\python -m pytest -q
..\.venv\Scripts\python -m PyInstaller --noconfirm --clean --distpath build\dist --workpath build\work s_oneimager.spec
..\.venv\Scripts\python tools\release_check.py
```

To check a downloaded release, extract the 7z and pass the extracted `S-OneImager` folder:

```powershell
..\.venv\Scripts\python tools\release_check.py <extracted folder>\S-OneImager
```

`release_check.py` compares the compiled code of every bundled module with this source (line numbers are not compared) and the bundled files, without starting the EXE. It also reports traces of the build PC, such as user folder paths and Python cache files (`tools/release_privacy.py`, counts only).

The S-Imager source code is in the [S-Imager repository](https://github.com/studio-msuic/S-Imager/tree/main/source).

## 日本語

S-OneImager は S-Imager の取得エンジンを使います。このフォルダには、S-OneImager と、そのビルドと照合に要る S-Imager のファイルを、開発時と同じ並びで入れています。

| 場所 | 内容 |
|---|---|
| `S-OneImager/` | アプリ本体・テスト・PyInstaller の spec・`tools/release_check.py` |
| `src/simager/` | S-Imager の取得エンジン |
| `assets/`、`third_party/` | 同梱するファイルと許諾文 |
| `tools/` | ビルド時の確認（`build_deps.py`）・ソースとの照合（`release_check.py`・`release_privacy.py`）・第三者ソフトウェアの一覧（`third_party_notices.py`） |
| `requirements.lock.txt` | 使う部品と版（Python 3.12.10、64 ビット Windows） |

ビルドと照合は、このフォルダで上の PowerShell のコマンドを実行します。ダウンロードした配布物を照合するときは、7z を展開し、展開した `S-OneImager` フォルダを `tools\release_check.py` に渡します。EXE を起動せずに、同梱されたすべてのモジュールのコンパイル結果（行番号は比べません）と同梱ファイルを、このソースと比べます。ユーザーフォルダのパスや Python のキャッシュなど、ビルドした PC の跡が残っていないかも調べます（`tools/release_privacy.py`。件数だけを表示）。

S-Imager のソースコードは [S-Imager のリポジトリ](https://github.com/studio-msuic/S-Imager/tree/main/source) にあります。
