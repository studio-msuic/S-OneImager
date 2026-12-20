# S-One Imager — ボタン 1 つでディスクの完全コピー

パソコンに詳しくない人が、自分のパソコンの内蔵ディスク全部の完全コピー（E01・読み直して照合）を、ボタン 1 つで USB に作る単体アプリです。
電磁的記録提供命令のように、本人が提供の作業をする場面を想定しています。

- 使い方: [docs/使い方.md](docs/使い方.md)
- 紹介プレゼン: `docs\S-OneImager_紹介プレゼン.pptx`（`tools\make_pptx.js` で作成。画面写真は `docs\screenshots\`）
- ボタン 1 つにする理由（提供命令の要件と FTK Imager との比較）: `docs\S-OneImager_ボタン1つにする理由.pptx`（`tools\make_pptx_reason.js` で作成）
- 上の 2 つの資料と作成プログラム、画面写真は、公開しているソースには入れていません
- 配布版: `S-OneImager\S-OneImager.exe`（USB に入れて、その USB から起動。管理者として起動。Python 不要）
- 開発版: `..\.venv\Scripts\python app.py`（管理者でなければ昇格を求めます。`--no-elevate` で昇格しない）

## S-Imager との関係

ディスクの読み取り・E01 の書き出し・照合・BitLocker・安全確認は、S-Imager の取得エンジン（`..\src\simager`）をそのまま使います。
このフォルダにあるのは、ボタン 1 つの画面と、何をコピーするかの決め方と、操作記録だけです。
仮想環境と固定した依存（`..\.venv`・`..\requirements.lock.txt`）も S-Imager と共用です。`..\src\simager` を変えたら、ここの試験とビルドもやり直します。

## 置き場所

```
app.py              起動（--engine で S-Imager の取得エンジン）
src/soneimager/     plan（コピーするディスク・空き・FAT32 の分割・BitLocker）・record（操作記録.txt）
                    window（画面）・i18n と en（英語）
tests/              pytest（偽のディスク一覧と、試験用イメージ＋本物の取得エンジンで画面の流れ）
tools/release_check.py  配布フォルダとソースの一致確認
s_oneimager.spec    PyInstaller（onedir）
```

## 試験

```powershell
..\.venv\Scripts\python -m pytest -q
```

## ビルド

```powershell
..\.venv\Scripts\python -m PyInstaller --noconfirm --clean --distpath build\dist --workpath build\work s_oneimager.spec
```

`build\dist\S-OneImager\`（`S-OneImager.exe` と `_internal\`）ができます。S-Imager と同じ依存チェック（`..\tools\build_deps.py`）で作ります。

一致確認（EXE を起動せずに中身を照合）:

```powershell
..\.venv\Scripts\python tools\release_check.py
```

## ライセンス

Copyright (c) 2026 msuic

Apache License 2.0（`..\LICENSE`。著作権表示は `..\NOTICE`）。同梱している第三者のソフトウェアは、配布フォルダの `THIRD_PARTY_NOTICES.txt` と `licenses` フォルダにあります。
