EN = {
    '不明': 'unknown',
    '部分取得（取得できなかった項目あり・manifest 参照）':
        'Partially acquired (some items could not be acquired; see the manifest)',
    'ユーザーキャンセル（途中まで）': 'Cancelled by the user (partial)',
    '媒体切断（取得元に接続できなくなった）': 'Media disconnected (the source could no longer be reached)',
    '保存先切断': 'Destination disconnected',
    '保存先の容量不足': 'Not enough space on the destination',
    '保存先への書き込み失敗': 'Failed to write to the destination',
    'AFF4-L 生成失敗': 'AFF4-L creation failed',
    '{app} {version}  論理保全（AFF4-L）ログ': '{app} {version}  Logical acquisition (AFF4-L) log',
    '結果: {v}': 'Result: {v}',
    '検証: {v}': 'Verification: {v}',
    '開始: {start}   終了: {end}': 'Started: {start}   Finished: {end}',
    '[出力] {files}': '[Output] {files}',
    '[コンテナのハッシュ]（AFF4-L ファイル全体。ファイルごとのハッシュは manifest とコンテナ内に記録）': '[Container hash] (the whole AFF4-L file; per-file hashes are recorded in the manifest and inside the container)',
    '  サイズ : {n:,} bytes': '  Size   : {n:,} bytes',
    'コンテナのハッシュ: {v}': 'Container hash: {v}',
    'AFF4-L コンテナのハッシュを計算しています': 'Calculating the hash of the AFF4-L container',
    'コンテナのハッシュ計算を中止しました': 'Container hash calculation was cancelled',
    'コンテナ内に格納されたハッシュ（manifest が見つかりません）': 'Hashes stored in the container (the manifest was not found)',
    'コンテナのハッシュの基準がないため、コンテナ全体は計算のみです（中のファイルは照合済み）': 'There is no reference for the container hash, so the whole container was only hashed (the files inside were verified)',
    '[AFF4-L の中のファイル]': '[Files in the AFF4-L container]',
    '  照合の基準     : {v}': '  Reference      : {v}',
    '  照合したハッシュ: {v}': '  Hashes checked : {v}',
    '  コンテナ（AFF4-L ファイル全体、{n:,} bytes）': '  Container (whole AFF4-L file, {n:,} bytes)',
    'AFF4-L の中身の一覧を読み込めません: {e}': 'Cannot read the list of contents of the AFF4-L container: {e}',
    'コンテナ': 'container',
    '  - {reader}: {status}  件数 {found}/{expected}': '  - {reader}: {status}  files {found}/{expected}',
    '[件数]': '[Counts]',
    '[自動最適化]': '[Auto-tuning]',
    '  有効: {enabled}  開始値: {start}  上限: {maximum}':
        '  Enabled: {enabled}  Start values: {start}  Maximum: {maximum}',
    '  メモリ上限: {text}': '  Memory limit: {text}',
    '  最終値: {v}': '  Final values: {v}',
    '[書込み防止の保証範囲]': '[Scope of the write protection guarantee]',
    '  取得元のファイル・フォルダは読み取り専用ハンドル（書込み権限なし）でのみ開きます。':
        '  Source files and folders are opened only with read-only handles (no write access).',
    '  取得元の物理ディスク・共有へのログ・一時ファイル・キャッシュ・manifest の出力は安全確認で禁止しています。':
        "  Writing logs, temporary files, caches or the manifest to the source's physical disk or share is blocked by the safety check.",
    '  稼働中の Windows では、OS 自体による最終アクセス日時の更新等は防止できません（アクセス日時は読込前に記録）。':
        '  On a running Windows system, updates made by the OS itself, such as the last access time, cannot be prevented (access times are recorded before reading).',
    'ネットワーク共有 {path}': 'Network share {path}',
    '  - {reader}: {status}  件数 {found}/{expected}  所要 {sec} 秒':
        '  - {reader}: {status}  items {found}/{expected}  took {sec} s',
    '  {path}  種別={kind}  {detail}': '  {path}  type={kind}  {detail}',
    '[保存先] {path}  種別={kind}  {detail}': '[Destination] {path}  type={kind}  {detail}',
    'ファイル': 'File',
    'フォルダ': 'Folder',
    '取得済み': 'Acquired',
    '取得中に変更あり': 'Changed during acquisition',
    '内容を取得しなかった': 'Content not acquired',
    '失敗': 'Failed',
    '取得した内容の合計バイト': 'Total bytes of acquired content',
    '  構成: 平均 {avg} B / 中央値(概算) {med} B / 64KiB 未満 {small:.1f}% / 1GiB 以上 {huge:.2f}%':
        '  File mix: average {avg} B / median (approx.) {med} B / under 64 KiB {small:.1f}% / 1 GiB or more {huge:.2f}%',
    '  メモリ上限の方式: {mode}  最終 {final}  変更 {n} 回': '  Memory limit mode: {mode}  final {final}  changes {n}',
    '  +{el}s {knob} {before}→{cand} {result} 比 {ratios} 律速={bn} CPU={cpu} : {reason}':
        '  +{el}s {knob} {before}->{cand} {result} ratio {ratios} bottleneck={bn} CPU={cpu} : {reason}',
    '[取得できなかった項目（先頭 200 件、全件は manifest）]':
        '[Items that could not be acquired (first 200; all of them are in the manifest)]',
    '安全確認: すべて SAFE': 'Safety check: all SAFE',
    '取得元: {sources} / 保存先: {dest}': 'Source: {sources} / destination: {dest}',
    'AFF4 の標準値 32 KiB に固定（取得中は変更しない。pyaff4・参照実装と同じ）':
        'Fixed at the AFF4 standard value of 32 KiB (not changed during acquisition; same as pyaff4 and the reference implementation)',
    'メモリ上限: {text}': 'Memory limit: {text}',
    'AFF4-L 1.1（pyaff4 互換レイアウト）': 'AFF4-L 1.1 (pyaff4-compatible layout)',
    'PhysicalDrive{n}: {product} バス={bus} シーク遅延={pen}':
        'PhysicalDrive{n}: {product} bus={bus} seek penalty={pen}',
    '    +{el}s {before} → {after}（{reason}）': '    +{el}s {before} -> {after} ({reason})',
    '    …ほか {n} 回（JSON ログ参照）': '    ... and {n} more (see the JSON log)',
    'BitLocker の回復キーを取得しています': 'Retrieving the BitLocker recovery keys',
    '安全確認': 'Safety check',
    '開始値: {start}（取得元の種別から決めた初期値。取得中に実測で調整します）':
        'Start values: {start} (initial values chosen from the source type; adjusted by measurement during acquisition)',
    '並列数（固定）: {start}': 'Parallelism (fixed): {start}',
    'バックアップ特権を有効にできません（管理者でない等）。アクセス権のないファイルは取得不能として記録します':
        'Could not enable the backup privilege (for example, not running as administrator). Files without access rights will be recorded as not acquirable',
    '論理保全中': 'Logical acquisition in progress',
    'PhysicalDrive{n}: 情報取得不可 {e}': 'PhysicalDrive{n}: information not available {e}',
    'USB 機器の情報を取得できません: {e}': 'Could not get the USB device information: {e}',
    '異常終了: {e}': 'Terminated abnormally: {e}',
    'BitLocker の回復キーを取得できませんでした: {t}: {e}。取得は続行します':
        'Could not retrieve the BitLocker recovery keys: {t}: {e}. The acquisition continues',
    '自動': 'automatic',
    '手動': 'manual',
    'AFF4-L コンテナを確定しています': 'Finalizing the AFF4-L container',
    'manifest の書き込み失敗: {e}': 'Failed to write the manifest: {e}',
    '取得が完了していないため検証していません': 'Not verified because the acquisition did not complete',
    'キャンセルしたため検証していません': 'Not verified because the job was cancelled',
    'AFF4-L を再読込して検証しています': 'Re-reading and verifying the AFF4-L container',
    'ログ書き込み失敗: {e}': 'Failed to write the log: {e}',
    '回復キーの取得で例外: {t}: {e}': 'Exception while retrieving the recovery keys: {t}: {e}',
    'AFF4-L の確定に失敗: {e}': 'Failed to finalize AFF4-L: {e}',
    '{path}（{kind}）': '{path} ({kind})',
    'RAM 情報を取得できないため上限 1,024 MiB': 'Limit of 1,024 MiB because RAM information could not be obtained',
    '搭載 {total:.1f} GiB・空き {avail:.1f} GiB、OS 用に {reserve:.1f} GiB を残し上限 {limit:,} MiB':
        'installed {total:.1f} GiB, free {avail:.1f} GiB; {reserve:.1f} GiB left for the OS, limit {limit:,} MiB',
    '上限付近で待ちが続いたため拡大': 'increased because reads kept waiting near the limit',
    '空きメモリが減ったため縮小': 'reduced because free memory decreased',
    '空きメモリが増えたため拡大': 'increased because free memory increased',
    '読込ワーカー・読込単位に合わせて': 'to match the read workers and the read size',
    'メモリ上限（自動）: {old:,} MiB → {new:,} MiB（{reason}）':
        'Memory limit (automatic): {old:,} MiB -> {new:,} MiB ({reason})',
    '自動（開始 {start:,} MiB・上限 {limit:,} MiB。{text}。取得中に読込量と空きメモリに合わせて変更）':
        'Automatic (start {start:,} MiB, maximum {limit:,} MiB. {text}. Adjusted during acquisition according to the amount read and the free memory)',
    'EFS 暗号化ファイル: 復号済みの内容を読み取ります（読めない場合はエラーとして記録）':
        'EFS-encrypted file: the decrypted content is read (recorded as an error if it cannot be read)',
    'ファイル読込ワーカー': 'File read workers',
    'フォルダ列挙ワーカー': 'Folder enumeration workers',
    '読込バッファ(KiB)': 'Read buffer (KiB)',
    '取得元の重複を除外しました（他の取得元に含まれます）: {p}': 'Excluded a duplicate source (it is included in another source): {p}',
    'フォルダを列挙できません: {d}: {e}': 'Cannot enumerate the folder: {d}: {e}',
    'メタデータのみ（フォルダ）': 'Metadata only (folder)',
    'リンク情報のみ（リンク先はたどらない）': 'Link information only (the link target is not followed)',
    'リパースポイント（シンボリックリンク・ジャンクション等）のため内容は取得せず':
        'Content not acquired because this is a reparse point (symbolic link, junction, etc.)',
    'メタデータのみ': 'Metadata only',
    'クラウド上のみ・オフラインのファイル。読むとダウンロード（取得元の変更）が起きるため内容は取得せず':
        'Cloud-only / offline file. Reading it would trigger a download (a change to the source), so the content was not acquired',
    '取得中にファイルが変更されました（取得した内容は読み取った時点のもの）: 更新 {modified} / サイズ {size}':
        'The file changed during acquisition (the acquired content is as read at that moment): modified {modified} / size {size}',
    'ADS 読み取り': 'ADS read',
    '通常読み取り': 'Regular read',
    'バックアップ特権・': 'backup privilege, ',
    '{kind}（{detail}）': '{kind} ({detail})',
    '列挙失敗: {e}': 'Enumeration failed: {e}',
    '{a} ／ {b}': '{a} / {b}',
    '取得元に接続できません（媒体切断の可能性）: {e}': 'Cannot connect to the source (the media may have been disconnected): {e}',
    '開けません: {e}': 'Cannot open: {e}',
    'ADS を開けません: {e}': 'Cannot open the ADS: {e}',
    '読み取り中にサイズが増えました': 'The size grew during reading',
    '取得元の読み込み中に切断されました: {path}: {e}': 'The source was disconnected while reading: {path}: {e}',
    '読み取り失敗: {e}': 'Read failed: {e}',
    '保存先への書き込みに失敗しました（{status}）: {e}': 'Failed to write to the destination ({status}): {e}',
    '内部エラー: {t}: {e}': 'Internal error: {t}: {e}',
    '取得済み（取得中に変更あり）': 'Acquired (changed during acquisition)',
    '取得失敗': 'Acquisition failed',
    '内容は取得せず（理由はエラー欄）': 'Content not acquired (see the Error column for the reason)',
    '元の絶対パス': 'Original absolute path',
    '格納名(AFF4 メンバー)': 'Stored name (AFF4 member)',
    'サイズ': 'Size',
    '作成日時(UTC)': 'Created (UTC)',
    '更新日時(UTC)': 'Modified (UTC)',
    'アクセス日時(UTC)': 'Accessed (UTC)',
    '変更日時 ChangeTime(UTC)': 'Changed (ChangeTime, UTC)',
    '所有者': 'Owner',
    '所有者SID': 'Owner SID',
    '属性': 'Attributes',
    'リパースポイント': 'Reparse point',
    'ファイルID': 'File ID',
    'リンク数': 'Link count',
    '状態': 'Status',
    'エラー': 'Error',
    '取得できなかった情報': 'Information not available',
    '取得方法': 'Acquisition method',
    '取得日時': 'Acquired at',
    '取得元番号': 'Source index',
    'コンテナにありません: {p}': 'Not in the container: {p}',
    'manifest にない項目: {p}': 'Item not in the manifest: {p}',
    'S-Imager 内蔵リーダー（Python zipfile・CRC 検査込み）':
        'S-Imager built-in reader (Python zipfile, including CRC checks)',
    'pyaff4 {ver}（独立実装・{kind}）{note}': 'pyaff4 {ver} (independent implementation, {kind}){note}',
    'サイズ不一致: {p}: {size} != {exp}': 'Size mismatch: {p}: {size} != {exp}',
    '{algo} 不一致: {p}': '{algo} mismatch: {p}',
    'S-Imager 内蔵リーダー（zipfile）': 'S-Imager built-in reader (zipfile)',
    '（turtle 1 回読込）': ' (turtle parsed once)',
    'pyaff4 で開けません: {e}': 'Cannot open with pyaff4: {e}',
    'S-Imager 内蔵 AFF4 リーダー（非独立）': 'S-Imager built-in AFF4 reader (not independent)',
    'pyaff4 {ver} (並列 {workers} プロセス)': 'pyaff4 {ver} ({workers} parallel process(es))',
    'aff4:Image が見つかりません': 'aff4:Image not found',
    'aff4:dataStream がありません': 'aff4:dataStream is missing',
    'pyaff4: 予期しない終端 offset={off}': 'pyaff4: unexpected end of data at offset={off}',
    'pyaff4: 予期しない終端': 'pyaff4: unexpected end of data',
    'EWF シグネチャがありません: {path}': 'EWF signature not found: {path}',
    'チャンク長不一致 @ {file}:{off} ({got} != {expect})': 'Chunk length mismatch @ {file}:{off} ({got} != {expect})',
    'セクション記述子のチェックサム不一致: {path} @ {off}': 'Section descriptor checksum mismatch: {path} @ {off}',
    'チャンクのチェックサム不一致 @ {file}:{off}': 'Chunk checksum mismatch @ {file}:{off}',
    'チャンクが不足しています（残り {n} バイト）': 'Chunks are missing ({n} bytes remaining)',
    '{app} 検証ログ（単独検証）   バージョン {version}':
        '{app} Verification Log (stand-alone verification)   version {version}',
    '検証開始日時     : {v}': 'Verification started  : {v}',
    '検証終了日時     : {v}': 'Verification finished : {v}',
    '検証所要時間     : {sec:.1f} 秒': 'Verification time     : {sec:.1f} s',
    '検証結果         : {result}': 'Verification result   : {result}',
    '  形式           : {v}': '  Format         : {v}',
    '  ファイル       : {file}': '  File           : {file}',
    '  復元サイズ     : {size} ({bytes} bytes)': '  Restored size  : {size} ({bytes} bytes)',
    '  イメージの変更 : {v}': '  Image changes  : {v}',
    '[基準]': '[Reference]',
    '  基準の出所     : {v}': '  Reference source: {v}',
    '  取得ログ       : {v}': '  Acquisition log: {v}',
    '  基準 {algo:<9}: {value}': '  Reference {algo:<9}: {value}',
    '  基準サイズ     : {size} bytes': '  Reference size : {size} bytes',
    '[照合]': '[Comparison]',
    '  {mark}  {item:<6} 基準({ref})={exp}  検証時={act}':
        '  {mark}  {item:<6} reference({ref})={exp}  verification={act}',
    '  照合なし': '  No comparison',
    '[検証時ハッシュ]': '[Hashes at verification]',
    '  メッセージ: {msg}': '  Message: {msg}',
    '指定なし': 'none specified',
    'イメージを読み込んで検証しています': 'Reading and verifying the image',
    '変更なし（ファイルID・サイズ・更新日時が検証前と同一）':
        'No change (file ID, size and modification time are the same as before verification)',
    '検証の前後でイメージのファイルID・サイズ・更新日時のいずれかが変わりました':
        'The file ID, size or modification time of the image changed between before and after verification',
    '検証中にイメージが変わったため、検証結果は不合格です: {detail}':
        'The image changed during verification, so the verification result is FAIL: {detail}',
    '確認できません（イメージを固定できませんでした）': 'Cannot be checked (the image could not be locked)',
    '検証中にイメージが書き換えられないよう固定できないため、検証しませんでした（他のプログラムが書き込み用に開いている可能性があります）: {e}':
        'The image was not verified because it could not be locked against changes during verification '
        '(another program may have it open for writing): {e}',
    'このログには取得時ハッシュがありません（取得が完了していない可能性があります）':
        'This log has no acquisition hashes (the acquisition may not have completed)',
    '{algo} の形式が正しくありません: {v}': 'The format of {algo} is not valid: {v}',
    '一致': 'match',
    '不一致': 'mismatch',
    'libewf {ver} (pyewf, 並列 {workers} 読み取り)': 'libewf {ver} (pyewf, {workers} parallel reader(s))',
    'S-Imager 内蔵 EWF リーダー（非独立）': 'S-Imager built-in EWF reader (not independent)',
    'イメージファイルがありません: {missing}': 'Image file(s) not found: {missing}',
    'ファイル連結読み取り': 'concatenated file read',
    '検証を中断しました（{n} バイト読み込み時点）。イメージの正常性は確認されていません':
        'Verification was interrupted (at {n} bytes read). The integrity of the image has not been confirmed',
    'イメージの読み込みに失敗: {e}': 'Failed to read the image: {e}',
    '照合できる基準ハッシュがないため、ハッシュの計算のみ行いました（検証未実施）':
        'There is no reference hash to compare against, so only the hashes were calculated (verification not performed)',
    'コンテナハッシュ計算失敗: {e}': 'Container hash calculation failed: {e}',
    'libewf: 読み込み長不足 offset={off} ({got} != {n})': 'libewf: short read at offset={off} ({got} != {n})',
    '取得時': 'at acquisition',
    '復元サイズ不一致: {got} != {exp}': 'Restored size mismatch: {got} != {exp}',
    '中断': 'interrupted',
    '取得時/指定値': 'at acquisition / specified value',
    '{algo} 不一致: 基準={ref} 検証時={got}': '{algo} mismatch: reference={ref} verification={got}',
    'イメージ内格納値': 'value stored in the image',
    'イメージ内格納 {algo} と復元データが不一致: 格納={stored}':
        'The {algo} stored in the image does not match the restored data: stored={stored}',
    'libewf が利用できないため内蔵リーダーで検証しました': 'libewf is not available, so verification used the built-in reader',
    '実行番号': 'Run number',
    'キュー深度': 'Queue depth',
    '測定容量(bytes)': 'Measured size (bytes)',
    '出力サイズ(bytes)': 'Output size (bytes)',
    '圧縮率(出力/入力)': 'Compression ratio (output/input)',
    '取得時MD5': 'MD5 at acquisition',
    '稼働率_{s}': 'utilization_{s}',
    '取得元種別': 'Source type',
    '保存先FS': 'Destination file system',
    'キャッシュ条件': 'Cache condition',
    '論理CPU数': 'Logical CPUs',
    'キャッシュ無効 (FILE_FLAG_NO_BUFFERING)': 'Cache disabled (FILE_FLAG_NO_BUFFERING)',
    'OS ファイルキャッシュ有効（2 回目以降はキャッシュから読まれる可能性あり）':
        'OS file cache enabled (from the second run on, data may be read from the cache)',
    '安全確認で開始条件を満たしません:': 'The safety check does not allow starting:',
    '署名なし（RAW として扱う）': 'No signature (treated as RAW)',
    'S-Imager 内蔵 Aff4Reader': 'S-Imager built-in Aff4Reader',
    '入力ファイルがありません: {path}': 'Input file not found: {path}',
    '拡張子は {ext} ですが、対応する署名が見つかりません。RAW として扱います':
        'The extension is {ext}, but no matching signature was found. Treating it as RAW',
    'FULLY_PRESENT のみファイルから読み、それ以外はゼロとして復元':
        'Only FULLY_PRESENT blocks are read from the file; all other blocks are restored as zeros',
    'EWF 論理証拠ファイル（L01/Lx01）は物理イメージではないため変換できません':
        'An EWF logical evidence file (L01/Lx01) is not a physical image and cannot be converted',
    'EWF (EVF) 署名': 'EWF (EVF) signature',
    'EWF2 (EVF2) 署名': 'EWF2 (EVF2) signature',
    'EWF 論理証拠ファイル署名': 'EWF logical evidence file signature',
    'vhdxfile 署名': 'vhdxfile signature',
    'conectix フッター署名': 'conectix footer signature',
    '拡張子 {ext} は RAW として一般的ではありませんが、識別できる署名がないため RAW として扱います':
        'The extension {ext} is not common for RAW, but no recognizable signature was found, so it is treated as RAW',
    '指定ファイルは先頭セグメントではないため {name} から読み込みます':
        'The specified file is not the first segment, so reading starts from {name}',
    '読み取り範囲が媒体サイズを超えています: offset={offset} length={length} size={size}':
        'The read range exceeds the media size: offset={offset} length={length} size={size}',
    '入力ファイルが空です': 'The input file is empty',
    'サイズ {size} bytes はセクタサイズ {sector} の倍数ではありません（E01 には変換できません）':
        'The size {size} bytes is not a multiple of the sector size {sector} (cannot be converted to E01)',
    'Ex01 の取得時エラー情報（error2）は取得できません': 'The acquisition error information (error2) of Ex01 cannot be obtained',
    'AFF4-L（論理コンテナ）は物理イメージではないため変換できません':
        'AFF4-L (logical container) is not a physical image and cannot be converted',
    '暗号化された AFF4 は未対応です': 'Encrypted AFF4 is not supported',
    'AFF4 の取得状態: {state}（不良範囲の位置は取得できません）':
        'AFF4 acquisition state: {state} (the positions of bad ranges cannot be obtained)',
    'VHD フッター（conectix）が見つかりません': 'VHD footer (conectix) not found',
    'VHD フッターのチェックサムが一致しません（ファイルが破損している可能性）':
        'The VHD footer checksum does not match (the file may be corrupted)',
    'ファイル先頭のフッターが破損していたため末尾のフッターを使用しました':
        'The footer at the start of the file was corrupted, so the footer at the end was used',
    'VHD のバージョンが想定外です: 0x{ver:08X}': 'Unexpected VHD version: 0x{ver:08X}',
    'VHD の仮想サイズが不正です: {size}': 'The VHD virtual size is invalid: {size}',
    '差分 VHD は未対応（親ディスクが必要）': 'Differencing VHD is not supported (the parent disk is required)',
    '未対応の VHD ディスク種別です: {t}': 'Unsupported VHD disk type: {t}',
    '動的 VHD ヘッダー（cxsparse）が見つかりません': 'Dynamic VHD header (cxsparse) not found',
    '動的 VHD ヘッダーのチェックサムが一致しません（ファイルが破損している可能性）':
        'The dynamic VHD header checksum does not match (the file may be corrupted)',
    '動的 VHD に親ディスク UUID が記録されています': 'A parent disk UUID is recorded in the dynamic VHD',
    'VHD のブロックサイズが不正です: {size}': 'The VHD block size is invalid: {size}',
    'VHD の BAT エントリ数が仮想サイズに足りません': 'The number of VHD BAT entries is insufficient for the virtual size',
    '未割当ブロックと、セクタビットマップが未設定のセクタはゼロとして復元':
        'Unallocated blocks and sectors whose sector bitmap bit is not set are restored as zeros',
    'VHDX ファイルが小さすぎます': 'The VHDX file is too small',
    'VHDX ファイル識別子（vhdxfile）がありません': 'VHDX file identifier (vhdxfile) not found',
    'VHDX のヘッダーが 2 つとも無効です（チェックサム不一致）': 'Both VHDX headers are invalid (checksum mismatch)',
    'VHDX のヘッダーの片方が無効でした（有効な側を使用）': 'One of the VHDX headers was invalid (the valid one was used)',
    '未対応の VHDX バージョンです: {ver}': 'Unsupported VHDX version: {ver}',
    'VHDX にログ未反映の変更があります。Hyper-V で一度マウントして整合させてください（元ファイルは変更しません）':
        'The VHDX has changes that are not yet applied from its log. Mount it once in Hyper-V to make it consistent (the original file is not modified)',
    'VHDX のリージョンテーブルが 2 つとも無効です': 'Both VHDX region tables are invalid',
    'VHDX に BAT またはメタデータのリージョンがありません': 'The VHDX has no BAT or metadata region',
    '差分 VHDX は未対応（親ディスクが必要）': 'Differencing VHDX is not supported (the parent disk is required)',
    'VHDX の必須メタデータが欠けています': 'Required VHDX metadata is missing',
    'VHDX の論理セクタサイズが不正です: {size}': 'The VHDX logical sector size is invalid: {size}',
    'VHDX のブロックサイズが不正です: {size}': 'The VHDX block size is invalid: {size}',
    'VHDX の仮想サイズが不正です: {size}': 'The VHDX virtual size is invalid: {size}',
    'VHDX の BAT リージョンが不足しています（ファイルが切り詰められている可能性）':
        'The VHDX BAT region is too small (the file may be truncated)',
    'VHDX のメタデータテーブルが不正です': 'The VHDX metadata table is invalid',
    '拡張子がなく識別できる署名もないため RAW として扱います':
        'There is no extension and no recognizable signature, so it is treated as RAW',
    'libewf (pyewf) が利用できないため E01/Ex01 を開けません':
        'libewf (pyewf) is not available, so E01/Ex01 cannot be opened',
    'E01 を開けません: {e}': 'Cannot open the E01: {e}',
    'pyaff4 で開けなかったため S-Imager 内蔵リーダーを使用しました（{err}）':
        'pyaff4 could not open it, so the S-Imager built-in reader was used ({err})',
    '固定 VHD のファイルが仮想サイズより短い（切り詰められている可能性）':
        'The fixed VHD file is shorter than its virtual size (the file may be truncated)',
    '固定 VHD のファイル長が想定（仮想サイズ+512）と異なります: {size}':
        'The fixed VHD file length differs from the expected value (virtual size + 512): {size}',
    'VHD の BAT がファイル範囲外のブロックを指しています（ファイルが切り詰められている可能性）':
        'The VHD BAT points to a block outside the file (the file may be truncated)',
    'VHDX に未対応の必須メタデータ項目があります: {g}': 'The VHDX has an unsupported required metadata item: {g}',
    '（暗号化された Ex01 の可能性があります）': ' (the Ex01 may be encrypted)',
    'Ex01 はこの環境の libewf で開けません: {e}{hint}': 'Ex01 cannot be opened with libewf in this environment: {e}{hint}',
    'E01 の error2（取得時エラー）セクションを解析できませんでした: {e}':
        'Could not parse the error2 (acquisition error) section of the E01: {e}',
    'AFF4 内蔵リーダー: 予期しない終端': 'AFF4 built-in reader: unexpected end of data',
    'AFF4 コンテナを読めません: {p}: {e}': 'Cannot read the AFF4 container: {p}: {e}',
    '{fmt} の読み取りがファイル終端を超えました（ファイルが切り詰められている可能性）: pos={pos}':
        'The read of {fmt} went past the end of the file (the file may be truncated): pos={pos}',
    '固定': 'fixed',
    '動的': 'dynamic',
    '差分': 'differencing',
    'VHDX に未対応の必須リージョンがあります: {g}': 'The VHDX has an unsupported required region: {g}',
    'VHDX の BAT がファイル範囲外のブロックを指しています（ファイルが切り詰められている可能性）':
        'The VHDX BAT points to a block outside the file (the file may be truncated)',
    'VHDX に PARTIALLY_PRESENT ブロックがあります（差分ディスクの構造で、未対応です）':
        'The VHDX has PARTIALLY_PRESENT blocks (a differencing disk structure, which is not supported)',
    'VHDX のメタデータ項目が範囲外です': 'A VHDX metadata item is out of range',
    'AFF4 を開けません（pyaff4: {err} / 内蔵リーダー: {err2}）':
        'Cannot open the AFF4 (pyaff4: {err} / built-in reader: {err2})',
    'VHDX の BAT に未知のブロック状態があります: {st}': 'The VHDX BAT contains an unknown block state: {st}',
    '入力ファイルの読み取りが途中で終了しました': 'Reading of the input file ended prematurely',
    'Derived Evidence（変換）': 'Derived Evidence (converted)',
    '変換完了': 'Conversion complete',
    '変換完了（元イメージに不良範囲の記録あり）': 'Conversion complete (the source image has recorded bad ranges)',
    '変換中止（不完全な出力は削除済み）': 'Conversion cancelled (incomplete output deleted)',
    '変換せず（事前確認で中止）': 'Not converted (stopped by the pre-check)',
    '{app} 変換ログ   バージョン {version}': '{app} Conversion Log   version {version}',
    '証拠区分         : {v}': 'Evidence type       : {v}',
    '変換開始日時     : {v}': 'Conversion started  : {v}',
    '変換終了日時     : {v}': 'Conversion finished : {v}',
    '検証結果         : {v}': 'Verification result : {v}',
    '[変換元]': '[Source image]',
    '  媒体サイズ     : {size} ({bytes} bytes)': '  Media size     : {size} ({bytes} bytes)',
    '  入力の変更     : {v}': '  Input changes  : {v}',
    '  不良範囲       : {n} 件': '  Bad ranges     : {n}',
    '[変換後]': '[Converted image]',
    '[検証]': '[Verification]',
    '  リーダー       : {v}': '  Reader         : {v}',
    '[引き継いだ情報]': '[Information carried over]',
    '[引き継がない情報]': '[Information not carried over]',
    '書き込み量が一致しません: {done} != {size}': 'The amount written does not match: {done} != {size}',
    '注意: {msg}': 'Notice: {msg}',
    '変更なし（ファイルID・サイズ・更新日時が変換前と同一）':
        'No change (file ID, size and modification time are the same as before conversion)',
    '変換中に入力ファイルのファイルID・サイズ・更新日時のいずれかが変わりました':
        'The file ID, size or modification time of the input file changed during conversion',
    '入力ファイルが変換中に変わったため、出力を完成させません':
        'The input file changed during conversion, so the output is not completed',
    '変換中に入力ファイルが書き換えられないよう固定できません（他のプログラムが書き込み用に開いている可能性があります）: {e}':
        'The input file cannot be locked against changes during conversion '
        '(another program may have it open for writing): {e}',
    '変換元を読み取り専用で開いています': 'Opening the source image read-only',
    '変換中': 'Converting',
    '出力イメージを確定しています': 'Finalizing the output image',
    '出力イメージを確定しました: {files}': 'Finalized the output image: {files}',
    '変換後のイメージを独立したリーダーで再読込して検証しています':
        'Re-reading and verifying the converted image with an independent reader',
    '検証結果: {result}（{reader}）': 'Verification result: {result} ({reader})',
    '案件番号': 'Case number',
    'メモ': 'Notes',
    '元イメージ内に格納されたハッシュは照合にのみ使用し、出力には変換時に計算した値を格納します':
        'Hashes stored in the source image are used only for comparison; the output stores the values calculated during conversion',
    '派生証拠（Derived Evidence）に関する注記': 'Derived Evidence note',
    'このイメージは、元のイメージファイルから S-Imager が形式変換して作成したものです。':
        'This image was created by S-Imager by converting the format of an existing image file.',
    '元の媒体から直接取得した原本（Original Evidence）ではありません。':
        'It is not an original (Original Evidence) acquired directly from the original media.',
    '変換日時          : {start} ～ {end}': 'Conversion date/time               : {start} to {end}',
    '元イメージ形式    : {v}': 'Source image format                : {v}',
    '元イメージ        : {v}': 'Source image                       : {v}',
    '元 証拠データストリーム SHA-256: {v}': 'Source evidence data stream SHA-256: {v}',
    '変換後形式        : {v}': 'Converted format                   : {v}',
    '変換後イメージ    : {v}': 'Converted image                    : {v}',
    '変換後 証拠データストリーム SHA-256 (独立リーダーで再読込): {v}':
        'Converted evidence data stream SHA-256 (re-read with an independent reader): {v}',
    '検証結果          : {v}': 'Verification result                : {v}',
    '変換ログの詳細は変換ログ（.log.txt / .log.json）を参照してください。':
        'For details, see the conversion log (.log.txt / .log.json).',
    '  証拠データストリーム {algo:<7}: {value}': '  Evidence data stream {algo:<7}: {value}',
    '  元イメージ内格納 {algo}: {stored}  {mark}': '  {algo} stored in the source image: {stored}  {mark}',
    '  検出した構造   :': '  Detected structure:',
    '  証拠データストリーム {algo:<7}（再読込）: {value}': '  Evidence data stream {algo:<7} (re-read): {value}',
    '  派生証拠の注記 : {v}': '  Derived evidence note: {v}',
    '  {mark}  {item:<6} 基準({ref})={exp}  再読込={act}':
        '  {mark}  {item:<6} reference({ref})={exp}  re-read={act}',
    '  メッセージ     : {msg}': '  Message        : {msg}',
    '[警告]': '[Warnings]',
    '未対応の出力形式です: {fmt}': 'Unsupported output format: {fmt}',
    '変換元ファイルが指定されていません': 'No source file was specified',
    '保存先フォルダまたはファイル名が指定されていません': 'The destination folder or the file name was not specified',
    '変換元: {fmt} / {size} bytes / セクタ {sector} / {n} ファイル':
        'Source: {fmt} / {size} bytes / sector size {sector} / {n} file(s)',
    'E01 は媒体サイズがセクタサイズ（{sector}）の倍数である必要があります（入力は {size} bytes）。RAW または AFF4 を選んでください':
        'E01 requires the media size to be a multiple of the sector size ({sector}) (the input is {size} bytes). Choose RAW or AFF4',
    '出力先に同名のファイルが既にあります（上書きしません）: {files}':
        'A file with the same name already exists at the destination (it will not be overwritten): {files}',
    '変換元コンテナのハッシュ計算に失敗: {e}': 'Failed to calculate the hash of the source container: {e}',
    '変換元イメージに記録された不良範囲（ゼロ埋め済みデータを引き継ぎ）':
        'Bad range recorded in the source image (the zero-filled data is carried over)',
    '媒体のモデル/シリアル（元 E01 のヘッダー値）': 'Media model/serial number (header values of the source E01)',
    '{fmt} は仮想ディスク形式です。物理媒体の取得イメージではなく、ゼロとして復元した未割当領域を含みます':
        '{fmt} is a virtual disk format. It is not an acquired image of physical media and includes unallocated areas restored as zeros',
    '元コンテナ SHA-256: {name}  {sha256}': 'Source container SHA-256: {name}  {sha256}',
    '元イメージに記録された不良範囲: {n} 件（ゼロ埋めされたデータを引き継いでいます）':
        'Bad ranges recorded in the source image: {n} (the zero-filled data is carried over)',
    '変換を開始しません: {e}': 'Conversion will not start: {e}',
    '変換を中止しました': 'Conversion cancelled',
    '今回作成した不完全な出力ファイルを削除しました: {files}': 'Deleted the incomplete output files created this time: {files}',
    ' / 判定根拠: {basis}': ' / basis of detection: {basis}',
    '検証は指定により省略されました': 'Verification was skipped as specified',
    '検証が完了していません（変換自体は完了しています）': 'Verification did not complete (the conversion itself is complete)',
    '変換後イメージの証拠データストリーム SHA-256 が変換元と一致しません。この出力を証拠として使用しないでください':
        'The SHA-256 of the evidence data stream of the converted image does not match the source. Do not use this output as evidence',
    '、': ', ',
    'RAW にはメタデータを格納できないため、ケース情報（{items}）はログと .derived.txt にのみ記録されます':
        'RAW cannot store metadata, so the case information ({items}) is recorded only in the log and .derived.txt',
    'ケース情報（{items}）を出力のメタデータに記録': 'Case information ({items}) recorded in the output metadata',
    '元イメージの不良範囲 {n} 件を E01 の error2 セクションに記録':
        '{n} bad range(s) of the source image recorded in the E01 error2 section',
    '元 E01 の取得日時・取得ソフトウェア/OS・圧縮設定・チャンク構成・セグメント分割は引き継がれません':
        'The acquisition date/time, acquisition software/OS, compression settings, chunk layout and segment split of the source E01 are not carried over',
    'Ex01 の取得時エラー情報（error2）は取得できないため引き継がれません':
        'The acquisition error information (error2) of Ex01 cannot be obtained, so it is not carried over',
    '入力から {n} バイトを読み取れませんでした (offset={off})': 'Could not read {n} bytes from the input (offset={off})',
    '変換元イメージ内に格納された {algo} が、読み出したデータの {algo} と一致しません（元イメージの破損、または取得時の値との差異）':
        'The {algo} stored in the source image does not match the {algo} of the data read (the source image may be damaged, or it differs from the value at acquisition)',
    '変換後コンテナのハッシュ計算に失敗: {e}': 'Failed to calculate the hash of the converted container: {e}',
    '検証中に例外: {e}': 'Exception during verification: {e}',
    '取得状態を『Completed Errors』として記録': "Acquisition state recorded as 'Completed Errors'",
    '元イメージの不良範囲 {n} 件の位置は AFF4 に格納できません（ログに記録）':
        'The positions of the {n} bad range(s) of the source image cannot be stored in AFF4 (recorded in the log)',
    '元イメージの不良範囲 {n} 件は RAW に記録できません（ログと .derived.txt に記録）':
        'The {n} bad range(s) of the source image cannot be recorded in RAW (recorded in the log and .derived.txt)',
    'AFF4 のメタデータ（URN・タイムスタンプ・ケースノート・取得状態の詳細）は引き継がれません':
        'AFF4 metadata (URNs, timestamps, case notes and acquisition state details) is not carried over',
    'VHD のスパース情報（未割当ブロック・セクタビットマップ）、UUID、作成ソフト、ジオメトリ、タイムスタンプは引き継がれません。未割当領域はゼロとして出力されます':
        'VHD sparse information (unallocated blocks and sector bitmaps), UUID, creator software, geometry and timestamps are not carried over. Unallocated areas are output as zeros',
    'VHDX のスパース情報（ブロック状態）、各種 GUID、作成ソフト、物理セクタサイズは引き継がれません。未割当・ZERO・UNMAPPED ブロックはゼロとして出力されます':
        'VHDX sparse information (block states), the various GUIDs, creator software and physical sector size are not carried over. Unallocated, ZERO and UNMAPPED blocks are output as zeros',
    '不完全な出力を削除できません: {p}: {e}': 'Cannot delete the incomplete output: {p}: {e}',
    'RAW の分割セグメント構成は引き継がれません（出力形式の設定に従います）':
        'The split-segment layout of RAW is not carried over (the output format settings apply)',
    '  ファイル: {v}': '  Files: {v}',
    '  ADS: {v}': '  ADS: {v}',
    '  フォルダ: {v}': '  Folders: {v}',
    '  取得済み: {v}': '  Acquired: {v}',
    '  取得中に変更あり: {v}': '  Changed during acquisition: {v}',
    '  内容を取得しなかった: {v}': '  Content not acquired: {v}',
    '  失敗: {v}': '  Failed: {v}',
    '  取得した内容の合計バイト: {v}': '  Total bytes of acquired content: {v}',
    # direct (sector-level) reading and the start-of-acquisition record
    '    $UsnJrnl:$J は {size:,} バイトのうち先頭 {skip:,} バイトがスパース（データなし）のため、その後ろを格納':
        '    $UsnJrnl:$J is {size:,} bytes; the first {skip:,} bytes are sparse (no data), so only the rest is stored',
    '    Windows 経由 {n} 件: {why}': '    Through Windows, {n}: {why}',
    '  Windows 経由で読んだファイル・フォルダは、この PC の設定によりアクセス日時が更新されることがあります（manifest の読み取り経路欄）。更新前の値は読む前に記録しています。':
        '  Files and folders read through Windows may have their access time updated, depending on this PC\'s setting '
        '(see the read path column of the manifest). The value before the update is recorded before reading.',
    '  {vol}（{fs}）: $MFT を保存できませんでした: {e}': '  {vol} ({fs}): the $MFT could not be saved: {e}',
    '  {vol}（{fs}）: 取得開始 {t} に $MFT（{size:,} バイト、レコード {rs} バイト）を保存し、$LogFile・$UsnJrnl:$J と一緒にコンテナに格納':
        '  {vol} ({fs}): $MFT ({size:,} bytes, {rs}-byte records) saved at the start ({t}) and stored in the container '
        'with $LogFile and $UsnJrnl:$J',
    '  セクタ直接読みしたファイル・フォルダは、Windows のファイル機能で中身・一覧を読まないため、アクセス日時を変えません。':
        '  Files and folders read directly from the sectors are never read or listed through the Windows file '
        'functions, so their access times do not change.',
    '  読み取り経路: セクタ直接読み {raw} 件 / Windows 経由 {win} 件':
        '  Read path: directly from the sectors {raw} / through Windows {win}',
    '$FILE_NAME が基本レコードにありません（属性リストの先。日時は記録していません）':
        '$FILE_NAME is not in the base record (it is behind an attribute list; its times are not recorded)',
    '$FILE_NAME アクセス日時(UTC)': '$FILE_NAME accessed (UTC)',
    '$FILE_NAME 作成日時(UTC)': '$FILE_NAME created (UTC)',
    '$FILE_NAME 変更日時 ChangeTime(UTC)': '$FILE_NAME ChangeTime (UTC)',
    '$FILE_NAME 更新日時(UTC)': '$FILE_NAME modified (UTC)',
    '$MFT を保存しました: {root}（{size:,} バイト、{sec:.1f} 秒）': '$MFT saved: {root} ({size:,} bytes, {sec:.1f} s)',
    '$MFT を保存できませんでした（{root}）: {e}。ファイルごとの取得開始時の日時は記録できません':
        'The $MFT could not be saved ({root}): {e}. The times at the start cannot be recorded for each file',
    'EFS 暗号化ファイル（ディスク上は暗号化されているため、Windows が復号した内容を読む）':
        'EFS-encrypted file (encrypted on disk, so the content decrypted by Windows is read)',
    'MFT レコード': 'MFT record',
    'WOF 圧縮ファイル（Windows が展開した内容を読む）': 'WOF-compressed file (the content expanded by Windows is read)',
    'Windows 経由': 'Through Windows',
    'Windows 経由で開けません（{why}）: {e}': 'Cannot open through Windows ({why}): {e}',
    '[セクタ直接読みと取得開始時の記録]': '[Direct sector reading and the record at the start]',
    '{fs} は直接読みに対応していないため、Windows 経由で読み取ります: {p}':
        '{fs} cannot be read directly, so it is read through Windows: {p}',
    '{kind}（セクタ直接読み・{detail}）': '{kind} (direct sector read, {detail})',
    '{name} を読み取れません: {e}': 'Cannot read {name}: {e}',
    '{note}。先頭 {skip:,} バイトはスパース（データなし）のため格納せず、{skip:,} バイト目以降を格納':
        '{note}. The first {skip:,} bytes are sparse (no data) and are not stored; storage starts at byte {skip:,}',
    'この PC は NTFS の最終アクセス日時を{state}設定です（{mode}、NtfsDisableLastAccessUpdate = 0x{v:08X}）':
        'This PC is set to {state} NTFS last access times ({mode}, NtfsDisableLastAccessUpdate = 0x{v:08X})',
    'システム管理': 'system managed',
    'ストリーム {s} がありません': 'There is no stream {s}',
    'ストリームを読み取れません': 'Cannot read the stream',
    'セクタ直接読み': 'Direct sector read',
    'ディスク上で見つかりません: {p}': 'Not found on the disk: {p}',
    'ディスク上のデータを読み取れません（オフセット {off:,}）': 'Cannot read the data on the disk (offset {off:,})',
    'ディスク上の記録が Windows の示す状態と異なる（書き出し前の変更、または一覧の後の変更）':
        'The record on the disk differs from what Windows shows (a change not yet written out, or a change after listing)',
    'ファイルを読み取れません': 'Cannot read the file',
    'ファイルを開けません': 'Cannot open the file',
    'ファイルシステムを解析できません: {e}': 'Cannot parse the file system: {e}',
    'ファイル読み取り': 'File read',
    'ボリューム {root} を直接読み取れないため、Windows 経由で読み取ります（{e}）':
        'Volume {root} cannot be read directly, so it is read through Windows ({e})',
    'ボリューム {root}（{fs}）をセクタ単位で直接読み取ります': 'Volume {root} ({fs}) is read directly from its sectors',
    'ボリュームの外のパスです: {p}': 'The path is outside the volume: {p}',
    'ボリュームを特定できないため、Windows 経由で読み取ります: {p}（{e}）':
        'The volume cannot be identified, so it is read through Windows: {p} ({e})',
    'ユーザー設定': 'user setting',
    'ルートを読み取れません': 'Cannot read the root',
    '一時ファイルを削除できません: {p}: {e}': 'Cannot delete the temporary file: {p}: {e}',
    '一覧を読み取れません': 'Cannot read the listing',
    '中止しました': 'Stopped',
    '取得元そのものがリンク・リパースポイントです': 'The source itself is a link or reparse point',
    '取得元をディスク上でたどれないため、Windows 経由で読み取ります: {p}（{e}）':
        'The source cannot be followed on the disk, so it is read through Windows: {p} ({e})',
    '取得開始後にファイルが削除・作り直されました（MFT レコード {n}）':
        'The file was deleted or recreated after the acquisition started (MFT record {n})',
    '取得開始時の $MFT では別のファイルでした（取得開始後に作り直された）':
        'A different file in the $MFT at the start (recreated after the start)',
    '取得開始時の $MFT にこのレコードはありません（取得開始後に作られた）':
        'This record is not in the $MFT at the start (created after the start)',
    '取得開始時の $MFT のこのレコードは書き込みの途中だったため、日時を読めません':
        'This record of the $MFT at the start was being written, so its times cannot be read',
    '取得開始時のディスク上のアクセス日時(UTC)': 'Accessed on disk at the start (UTC)',
    '取得開始時のディスク上の作成日時(UTC)': 'Created on disk at the start (UTC)',
    '取得開始時のディスク上の変更日時 ChangeTime(UTC)': 'ChangeTime on disk at the start (UTC)',
    '取得開始時のディスク上の更新日時(UTC)': 'Modified on disk at the start (UTC)',
    '取得開始時の記録として {root} の $MFT を保存しています': 'Saving the $MFT of {root} as the record at the start',
    '取得開始時の記録の注記': 'Note on the record at the start',
    '取得開始時の記録（セクタ直接読み）': 'Record at the start (direct sector read)',
    '変更記録 $UsnJrnl:$J はありません（または読み取れません）: {e}':
        'There is no change journal $UsnJrnl:$J (or it cannot be read): {e}',
    '更新しない': 'not update',
    '更新する': 'update',
    '最終アクセス日時の更新設定を読み取れません': 'Cannot read the last-access-time update setting',
    '読み取り経路': 'Read path',
    '読み取り経路の理由・注記': 'Reason / note for the read path',
    '途中にリンク・リパースポイントがあるため、ディスク上でたどれません: {p}':
        'A link or reparse point is on the way, so it cannot be followed on the disk: {p}',
    '取得開始時の記録（$MFT など）は、設定により行いません':
        'The record at the start ($MFT and so on) is not taken (setting)',
    '重複除去されたファイル（Windows が組み立てた内容を読む）':
        'Deduplicated file (the content assembled by Windows is read)',
    '変換元イメージ内に格納された {algo} は照合していません（このハッシュは計算していません）':
        'The {algo} stored in the source image was not compared (this hash was not computed)',
    '変換元イメージ内に格納された {algo} を読み取れませんでした: {e}':
        'The {algo} stored in the source image could not be read: {e}',
    '分割イメージの先頭のファイル {name} が見つかりません。分割したファイルをすべて同じフォルダに置いてください':
        'The first file of the split image, {name}, was not found. Put all the split files in the same folder',
    '{name} は分割イメージの一部かもしれません（{first} が見つかりません）。このファイルだけを読みます':
        '{name} may be part of a split image ({first} was not found). Only this file is read',
    '分割イメージの途中のファイル {name} が見つかりません（その後に {rest} があります）。分割したファイルをすべてそろえてください':
        'A file in the middle of the split image, {name}, was not found ({rest} come after it). Gather all the split files',
    '分割したファイルの大きさがそろっていません（{odd}。ほかは {usual} バイト）。別のイメージのファイルが混ざっていないか確かめてください':
        'The split files are not all the same size ({odd}; the others are {usual} bytes). Check that no file of another image is mixed in',
    '{name} は {size} バイト':
        '{name} is {size} bytes',
    '分割イメージのファイル {name} が見つかりません。分割したファイルをすべてそろえてください':
        'File(s) of the split image not found: {name}. Gather all the split files',
    '注意: 変換元イメージ内に記録されたハッシュが、読み出したデータと一致しません':
        'Note: a hash recorded in the source image does not match the data read',
    '注意: 入力イメージ内に記録されたハッシュが、読み出したデータと一致しません':
        'Note: a hash recorded in the input image does not match the data read',
    'このイメージは検証できません: {err}':
        'This image cannot be verified: {err}',
    '注意: {note}':
        'Note: {note}',
    'この取得ログには、選んだイメージ（{name}）が記録されていません。別のイメージの取得ログではないか確かめてください':
        'This acquisition log does not list the chosen image ({name}). Check that it is not the log of another image',
    '検証しない取得ログ・注意: {n} 件（一括検証の一覧にも書きます）':
        'Logs not verified and notes: {n} (also written to the batch verification list)',
    '、検証しなかった取得ログ・注意 {n}':
        ', logs not verified and notes {n}',
    '検証しなかった取得ログ・注意:':
        'Logs not verified and notes:',
    '手入力（取得ログの値から変更）':
        'Entered manually (changed from the values in the acquisition log)',
    '注意: コンテナ（ファイルごと）のハッシュを計算できませんでした: {err}':
        'Note: the container (per-file) hashes could not be computed: {err}',
    'S-Imager の取得ログの形ではありません':
        'Not in the form of an S-Imager acquisition log',
    '{name}: 取得時ハッシュが記録されていないため検証しません（取得結果: {status}）':
        '{name}: not verified, as no acquisition hash is recorded (acquisition result: {status})',
    '{name}: {what} の取得時ハッシュの形式が正しくないため検証しません（{err}）':
        '{name}: {what} is not verified, as its acquisition hash is not in a valid form ({err})',
    '{name}: {what} の取得時ハッシュが空のため検証しません':
        '{name}: {what} is not verified, as its acquisition hash is empty',
    '{name}: {what} のイメージのファイル名が記録されていないため検証しません':
        '{name}: {what} is not verified, as the file name of its image is not recorded',
    '{name}: {err}':
        '{name}: {err}',
    '{name}: {image} は {other} と同じイメージ・同じハッシュのため、1 回だけ検証します':
        '{name}: {image} has the same image and hashes as in {other}, so it is verified once',
    '{name}: {image} について、{other} と記録されたハッシュが違います。両方の値で検証します':
        '{name}: the hashes recorded for {image} differ from those in {other}. It is verified against both',
    '検証しなかった取得ログ・注意: {n} 件':
        'Logs not verified and notes: {n}',
    '[検証しなかった取得ログ・注意]':
        '[Logs not verified and notes]',
    '注意             : コンテナ（ファイルごと）のハッシュを計算できませんでした: {err}':
        'Note                  : the container (per-file) hashes could not be computed: {err}',
    '  注意           : {note}':
        '  Note           : {note}',
    '  取得ログの値 {algo:<6}: {value}（照合には使っていません）':
        '  Log value {algo:<9}: {value} (not used for the comparison)',
    'イメージ内に格納された {algo} を読み取れませんでした: {e}':
        'The {algo} stored in the image could not be read: {e}',
    'イメージ内に格納された {algo} は照合していません（このハッシュは計算していません）':
        'The {algo} stored in the image was not compared (this hash was not computed)',
    '取得元そのものがリンク（シンボリックリンク・ジャンクション）です。リンク先はたどらず、リンクの情報だけを記録します: {p}':
        'The source itself is a link (symbolic link or junction). Its target is not followed; only the link is recorded: {p}',
    '検証ログを {dir} に書き込めませんでした（{err}）。結果は画面にだけ表示しています':
        'Could not write the verification log to {dir} ({err}). The result is shown on screen only',
}
