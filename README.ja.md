[English](README.md) | **日本語**

<picture><source media="(prefers-color-scheme: dark)" srcset="images/logo-dark.svg"><img src="images/logo.svg" width="168" alt="Studio MSUIC"></picture>

# S-OneImager

USB から起動し、ボタンひとつで内蔵ディスクのコピーを同じ USB に保存します。

[![Windows 64 ビット版をダウンロード](images/download.svg)](https://github.com/studio-msuic/S-OneImager/releases/download/v1.0.6/S-OneImager_v1.0.6_win64_20261221.7z)

**[本体を直接ダウンロード（7z・44.2 MB）](https://github.com/studio-msuic/S-OneImager/releases/download/v1.0.6/S-OneImager_v1.0.6_win64_20261221.7z)**　·　v1.0.6（20261221）　·　[リリース詳細](https://github.com/studio-msuic/S-OneImager/releases/tag/v1.0.6)　·　[ソースコード](source/)

「Code → Download ZIP」や「Source code」は公開資料のアーカイブです。アプリの起動には上の **7z** をお使いください。

## はじめに

1. 内蔵ディスクの合計容量以上の空きがある USB を準備してください。BitLocker ボリュームがある場合は、その容量も加算します。
2. 7z を展開し、**S-OneImager フォルダーごと** USB にコピーします。USB 内の **S-OneImager.exe** を開きます。
3. 台数と容量を確認し、「ディスクの完全コピーを作成します」を押します。処理中は USB を抜かず、終了時の表示を確認してください。

> コピーには個人情報、復号されたデータや回復キーが含まれる場合があります。許可された端末のみを対象にし、保存先を厳重に管理してください。実機での検証範囲は[使い方の末尾](docs/Manual.ja.md)をご確認ください。

[操作マニュアル](docs/Manual.ja.md)　·　[よくある質問](docs/FAQ.ja.md)　·　[更新履歴と SHA-256](CHANGELOG.ja.md)

![USB から起動したときの開始画面（台数と容量は表示例）](images/screen.png)

## 不具合の報告

[GitHub Issues で報告する](https://github.com/studio-msuic/S-OneImager/issues/new/choose)（公開）

個人情報、シリアル番号、パスワード、回復キー、調査データや未編集のログは投稿しないでください。

## 配布条件

本リポジトリは実行ファイルの配布、利用案内とソースコードの公開用です。ソースコードは [source](source/) フォルダにあります。S-OneImager が使う S-Imager の取得エンジンも含めています。自作プログラム部分には [Apache License 2.0](LICENSE) が適用されます。[著作権表示](NOTICE) と [第三者ソフトウェアの一覧](THIRD_PARTY_NOTICES.txt) をご確認ください。同梱部品の許諾文は展開後の `licenses` など、一覧に記載の場所にあります。
