EN = {
    '論理保全は AFF4-L 1.1 形式で保存します。所有者・ACL・属性など AFF4-L に項目がない情報は manifest.json / manifest.csv に記録します。稼働中の Windows から取得する場合、OS 自体によるアクセス日時の更新等は防げません。':
        'Logical acquisition saves in AFF4-L 1.1 format. Information that AFF4-L has no field for, such as owner, ACL and attributes, is recorded in manifest.json / manifest.csv. When acquiring from a running Windows system, updates to access times by the OS itself cannot be prevented.',
    '計算中': 'Calculating...',
    '{low} ～ {high}（中心 {mid}）': '{low} to {high} (center {mid})',
    '少なくとも {t}': 'at least {t}',
    '（概算）': ' (approx.)',
    '（列挙中のため暫定）': ' (provisional: enumeration in progress)',
    '総合判定: {v}': 'Overall verdict: {v}',
    '設定': 'Settings',
    '入力': 'Input',
    '取得元（ファイル・フォルダ・ドライブ）を追加してください': 'Add a source (file, folder or drive)',
    '保存先フォルダを指定してください': 'Specify the destination folder',
    'ファイル名が不正です': 'The file name is invalid',
    '取得元（ファイル・フォルダ・ドライブ。ドラッグ＆ドロップ可）': 'Source (files, folders, drives; drag and drop supported)',
    '出力': 'Output',
    '参照…': 'Browse...',
    '保存先フォルダ': 'Destination folder',
    'ファイル名（拡張子なし）': 'File name (without extension)',
    '圧縮': 'Compression',
    '圧縮レベル': 'Compression level',
    '作業フォルダ・ログ保存先': 'Work folder and log folder',
    '物理保全タブの設定を共用します。ログは「保存先フォルダに保存する」設定に従います。':
        'Shares the settings of the Physical tab. Logs follow the "save to the destination folder" setting.',
    'ハッシュ・検証': 'Hashes and verification',
    '取得後に再読込して検証（内蔵リーダー + pyaff4 独立実装）':
        'Re-read and verify after acquisition (built-in reader + independent pyaff4 implementation)',
    'BitLocker の回復キーを取得する': 'Acquire BitLocker recovery keys',
    '取得元があるボリュームの回復パスワード・外部キーを読み取りのみで取得し、保存先に別ファイル（<ファイル名>.bitlocker.txt）として保存します。通常のログには記録しません。':
        'Reads the recovery passwords and external keys of the volumes that hold the sources (read-only) and saves them as a separate file (<file name>.bitlocker.txt) in the destination. They are not recorded in the normal log.',
    '自動最適化': 'Auto-tuning',
    '取得中に自動最適化する': 'Auto-tune during acquisition',
    '自動（推奨）': 'Auto (recommended)',
    'メモリ上限': 'Memory limit',
    'ケース情報': 'Case information',
    '1. 取得元・取得設定': '1. Source and settings',
    '取得元・保存先を確認しました': 'I have checked the source and destination',
    '取得開始': 'Start acquisition',
    '2. 安全確認・取得開始': '2. Safety check and start',
    '進捗': 'Progress',
    'ログ': 'Log',
    '中止': 'Cancel',
    '3. 取得進捗': '3. Acquisition progress',
    'まだ取得していません': 'No acquisition has been performed yet',
    '4. 取得結果': '4. Acquisition result',
    '安全確認を実行し、確認欄にチェックすると開始できます': 'Run the safety check and tick the confirmation box to start',
    '取得するファイル': 'File to acquire',
    '取得するフォルダ': 'Folder to acquire',
    'ドライブを追加': 'Add drive',
    '取得するドライブ': 'Drive to acquire',
    '安全確認を実行しています…': 'Running the safety check...',
    '論理保全を実行中です': 'Logical acquisition is running',
    '開始しています…': 'Starting...',
    '{objs:,}（ファイル {files:,} / フォルダ {dirs:,} / ADS {ads:,}）':
        '{objs:,} (files {files:,} / folders {dirs:,} / ADS {ads:,})',
    '{v:,.1f} 件/秒': '{v:,.1f} items/s',
    '読込 {read} / メタデータ {meta} / 列挙 {enum} / 圧縮 {comp}':
        'read {read} / metadata {meta} / enumeration {enum} / compression {comp}',
    'メタデータ {meta} / 読込 {read} / 書込 {write} / 圧縮 {comp}':
        'metadata {meta} / read {read} / write {write} / compression {comp}',
    '失敗 {failed:,} / 変更あり {changed:,} / 未取得 {not_read:,}':
        'failed {failed:,} / changed {changed:,} / not acquired {not_read:,}',
    '平均 {avg} / 中央値(概算) {med} / 小ファイル比率 {small:.1f}% / 巨大ファイル比率 {huge:.2f}% / ADS {ads:,} 個':
        'average {avg} / median (approx.) {med} / small-file ratio {small:.1f}% / huge-file ratio {huge:.2f}% / ADS {ads:,}',
    '{status} / 検証 {vs}': '{status} / verification {vs}',
    '結果: {status}\u3000／\u3000検証: {vs}': 'Result: {status}  /  Verification: {vs}',
    'ファイルを追加…': 'Add files...',
    'フォルダを追加…': 'Add folder...',
    'ドライブを追加…': 'Add drive...',
    '削除': 'Remove',
    'Deflate（標準）': 'Deflate (default)',
    'なし': 'None',
    '作業フォルダ': 'Work folder',
    'ログ保存先': 'Log folder',
    'MD5（必須）': 'MD5 (required)',
    'SHA-256（必須）': 'SHA-256 (required)',
    '読込ワーカー': 'Read workers',
    'メタデータワーカー': 'Metadata workers',
    '列挙ワーカー': 'Enumeration workers',
    '圧縮ワーカー': 'Compression workers',
    '{name}（固定値）': '{name} (fixed value)',
    '総ファイル数': 'Total files',
    '処理済み件数': 'Items processed',
    '総容量': 'Total size',
    '処理済み容量': 'Processed size',
    '論理スループット': 'Logical throughput',
    '速度 Read': 'Speed: read',
    '速度 Hash': 'Speed: hash',
    '速度 Compression': 'Speed: compression',
    '速度 Write': 'Speed: write',
    'メタデータ処理速度': 'Metadata processing speed',
    '自動最適化 状態': 'Auto-tuning state',
    '現在のボトルネック': 'Current bottleneck',
    'ワーカー数': 'Workers',
    'キュー': 'Queues',
    '読込バッファ': 'Read buffer',
    'メモリ使用/上限': 'Memory used / limit',
    '失敗・変更あり・未取得': 'Failed / changed / not acquired',
    '構成': 'File mix',
    '取得元媒体・保存先': 'Source media and destination',
    'メモリ上限・資源': 'Memory limit and resources',
    '利用できるドライブがありません': 'No drives are available',
    '設定が変更されました。安全確認をやり直してください': 'The settings were changed. Run the safety check again',
    '安全確認に失敗しました: {err}': 'The safety check failed: {err}',
    '取得・ベンチマーク・検証のいずれかを実行中です': 'An acquisition, benchmark or verification is already running',
    '保存先フォルダとファイル名を指定してください': 'Specify the destination folder and file name',
    'ファイル名に使用できない文字が含まれています': 'The file name contains characters that cannot be used',
    '作業フォルダとログ保存先を物理保全タブで指定してください': 'Specify the work folder and log folder in the Physical tab',
    '安全確認が未実行、または安全確認の後に設定が変更されました。「2. 安全確認・取得開始」タブで安全確認をやり直してください。':
        'The safety check has not been run, or the settings were changed after it. Run the safety check again in the "2. Safety check and start" tab.',
    '\n…ほか {n} 件': '\n... and {n} more',
    '次の取得元の論理保全を開始します。\n\n{listing}\n\n保存先: {dest}\nファイル名: {name}.aff4\n\nよろしいですか？':
        'Logical acquisition of the following sources will start.\n\n{listing}\n\nDestination: {dest}\nFile name: {name}.aff4\n\nContinue?',
    '中止しています…': 'Cancelling...',
    '{n:,} 以上（列挙中）': '{n:,} or more (enumerating)',
    '{v} 以上（列挙中）': '{v} or more (enumerating)',
    '無効（固定値）': 'Disabled (fixed values)',
    '取得エンジンが異常終了しました（終了コード {code}）': 'The acquisition engine terminated abnormally (exit code {code})',
    '取得エンジンから結果が返りませんでした。イメージは不完全として扱ってください。':
        'The acquisition engine returned no result. Treat the image as incomplete.',
    '論理保全を中止しますか？（イメージは不完全として残ります）':
        'Cancel the logical acquisition? (The image will remain as an incomplete image)',
    '取得元:': 'Source:',
    'メモリ上限:': 'Memory limit:',
    '（変更 {changes} / 試行 {trials}）': ' (changes {changes} / trials {trials})',
    '安全確認により取得を開始しませんでした。\n\n': 'Acquisition was not started because of the safety check.\n\n',
    '検証中 {pct:.1f}%  {speed:,.1f} MB/s': 'Verifying {pct:.1f}%  {speed:,.1f} MB/s',
    'コンテナのハッシュ計算中 {pct:.1f}%  {speed:,.1f} MB/s': 'Hashing the container {pct:.1f}%  {speed:,.1f} MB/s',
    'エンジン内部エラー: {err}': 'Internal engine error: {err}',
    '稼働中の PC の物理メモリを取得します。管理者として起動している必要があります。保存先は Windows が入っているディスク以外（外付けディスク等）を指定してください。':
        'Acquires the physical memory of this running PC. S-Imager must be started as administrator. Specify a destination other than the disk Windows is installed on (for example an external disk).',
    'メモリを取得中': 'Acquiring memory',
    'BitLocker の鍵を探索中': 'Searching for BitLocker keys',
    'ハッシュを計算中': 'Calculating hashes',
    '検証中': 'Verifying',
    '保存先に <ファイル名>.mem（RAW 形式のメモリイメージ）を作ります。':
        'Creates <file name>.mem (a RAW memory image) in the destination.',
    'この PC': 'This PC',
    'コンピューター名: {name}\nOS: {osname}\n搭載メモリ: {mem}': 'Computer name: {name}\nOS: {osname}\nInstalled memory: {mem}',
    '取得後にメモリイメージを再読込して検証': 'Re-read and verify the memory image after acquisition',
    'この PC のすべての BitLocker ボリュームの回復パスワード・外部キーを、メモリイメージの後に読み取りのみで取得し、保存先に別ファイル（<ファイル名>.bitlocker.txt）として保存します。通常のログには記録しません。':
        'Reads the recovery passwords and external keys of all BitLocker volumes of this PC (read-only) after the memory image and saves them as a separate file (<file name>.bitlocker.txt) in the destination. They are not recorded in the normal log.',
    '1. 保存先・設定': '1. Destination and settings',
    '保存先が Windows の入っているディスク以外であることを確認しました':
        'I have confirmed that the destination is not the disk Windows is installed on',
    'メモリ保全を実行中です': 'Memory acquisition is running',
    'この PC の物理メモリの取得を開始します。\n\n保存先: {dest}\nファイル名: {name}.mem\n検証: {verify}\n\nよろしいですか？':
        'Acquisition of the physical memory of this PC will start.\n\nDestination: {dest}\nFile name: {name}.mem\nVerification: {verify}\n\nContinue?',
    '取得エンジンから結果が返りませんでした。メモリイメージは不完全として扱ってください。':
        'The acquisition engine returned no result. Treat the memory image as incomplete.',
    '処理': 'Phase',
    '想定容量': 'Expected size',
    '速度': 'Speed',
    '経過時間': 'Elapsed time',
    '推定残り時間': 'Estimated time remaining',
    'メモリ保全を中止しますか？（読み取りを止めてドライバを解放し、イメージは不完全として残ります）':
        'Cancel the memory acquisition? (Reading will stop and the driver will be released; the image will remain as an incomplete image)',
    '\u3000／\u3000読めなかった範囲 {size}（0 で埋めて記録）': '  /  Unreadable range: {size} (zero-filled and recorded)',
    'する': 'Yes',
    'しない': 'No',
    '一時 RAW（スパース）に救出してから最終形式を作成します。保存先には媒体容量以上（E01/AFF4 は約 2 倍）の空きが必要です。':
        'Data is first rescued into a temporary sparse RAW file, and the final format is created afterwards. The destination needs free space at least equal to the media capacity (about twice that for E01/AFF4).',
    'Copy（順方向）': 'Copy (forward)',
    'Copy（逆方向）': 'Copy (reverse)',
    'Copy（スキップなし）': 'Copy (no skip)',
    '取得元（物理ディスク）': 'Source (physical disk)',
    '一覧を更新': 'Refresh list',
    '取得元を選択してください': 'Select a source',
    '選択ディスクの構成（確認用）': 'Layout of the selected disk (for confirmation)',
    '形式': 'Format',
    '救出設定': 'Rescue settings',
    '1. 取得元・救出設定': '1. Source and rescue settings',
    '2. 取得進捗': '2. Acquisition progress',
    '3. 取得結果': '3. Acquisition result',
    '逆方向パスを行う': 'Run a reverse pass',
    'ブロックサイズ': 'Block size',
    'リトライ回数': 'Retries',
    '再開': 'Resume',
    'Rescue Map を選んで再開…': 'Select a Rescue Map and resume...',
    '新規': 'New',
    '新規に取得します': 'Starts a new acquisition',
    '残りを読まずに、ここまでの結果で最終イメージを作る': 'Create the final image from the results so far without reading the rest',
    '再開・残りを読まずに最終イメージを作成': 'resume, create the final image without reading the rest',
    '取得後にイメージを再読込して検証する': 'Re-read and verify the image after acquisition',
    '結果': 'Result',
    '再開する Rescue Map': 'Rescue Map to resume',
    '再開: {path}\n保存先とファイル名はマップに合わせて固定されます':
        'Resume: {path}\nThe destination and file name are fixed to match the map',
    'レスキュー保全を実行中です': 'Rescue acquisition is running',
    '{errors:,}（読み取り {reads:,} 回）': '{errors:,} ({reads:,} reads)',
    '{pass_name}\u3000{pct:.2f}% 取得済み\u3000{speed:,.1f} MB/s': '{pass_name}  {pct:.2f}% acquired  {speed:,.1f} MB/s',
    '結果: {status}  {text}': 'Result: {status}  {text}',
    '検証: {v}': 'Verification: {v}',
    '読み取り不能領域: {n} 範囲': 'Unreadable areas: {n} range(s)',
    '出力: {f}': 'Output: {f}',
    'マップ: {v}': 'Map: {v}',
    'ログ: {f}': 'Log: {f}',
    '現在のパス': 'Current pass',
    '現在のオフセット': 'Current offset',
    'Read 速度': 'Read speed',
    'エラー数': 'Error count',
    'PhysicalDrive{num}  {model}  {serial}  {size}': 'PhysicalDrive{num}  {model}  {serial}  {size}',
    'モデル: {model}\u3000シリアル: {serial}\n容量: {size} ({bytes} bytes)\u3000セクタ: 論理 {logical} / 物理 {physical}\u3000接続: {bus}':
        'Model: {model}  Serial: {serial}\nCapacity: {size} ({bytes} bytes)  Sectors: logical {logical} / physical {physical}  Bus: {bus}',
    'Rescue Map のファイル名は {suffix} で終わる必要があります': 'The Rescue Map file name must end with {suffix}',
    '取得元の物理ディスクを選択してください': 'Select the physical disk to acquire',
    'この媒体は識別できないため取得できません: {why}': 'This media cannot be acquired because it cannot be identified: {why}',
    '物理ディスクの取得には管理者として起動が必要です': 'Acquiring a physical disk requires running as administrator',
    'ハッシュ方式を 1 つ以上選択してください': 'Select at least one hash algorithm',
    'Rescue Map が見つかりません: {path}': 'Rescue Map not found: {path}',
    '次の媒体のレスキュー保全を開始します（{kind}）。\n\n{label}\nモデル: {model}\nシリアル: {serial}\n容量: {size}\n\n保存先: {dest}\nファイル名: {name}（{fmt}）\n\n{open_how}選択した媒体に間違いはありませんか？':
        'Rescue acquisition of the following media will start ({kind}).\n\n{label}\nModel: {model}\nSerial: {serial}\nCapacity: {size}\n\nDestination: {dest}\nFile name: {name} ({fmt})\n\n{open_how}Is the selected media correct?',
    '取得エンジンから結果が返りませんでした。Rescue Map が残っていれば再開できます。':
        'The acquisition engine returned no result. If the Rescue Map remains, the acquisition can be resumed.',
    '読み取り不能領域: {n} 範囲（ゼロ埋め。Rescue Map とログに記録）':
        'Unreadable areas: {n} range(s) (zero-filled; recorded in the Rescue Map and the log)',
    '  …ほか {n} 範囲（ログ参照）': '  ... and {n} more range(s) (see the log)',
    '物理ディスクが見つかりません（「一覧を更新」を押してください）': 'No physical disk found (press "Refresh list")',
    '\u3000システムディスク': '  System disk',
    '\u3000S-Imager の実行元': '  S-Imager runs from this disk',
    'レスキュー保全を中止しますか？（Rescue Map と一時 RAW は保持され、後で再開できます）':
        'Cancel the rescue acquisition? (The Rescue Map and the temporary RAW file are kept, so it can be resumed later)',
    '\n（詳細レポートの生成に失敗: {etype}: {err}）': '\n(Failed to generate the detailed report: {etype}: {err})',
    '(モデル不明)': '(model unknown)',
    '(シリアル不明)': '(serial unknown)',
    'ハッシュ計算・検証中 {pct:.1f}%  {speed:,.1f} MB/s':
        'Calculating hashes and verifying {pct:.1f}%  {speed:,.1f} MB/s',
    '取得済み': 'Acquired',
    '未試行': 'Untried',
    '未トリム/未スクレイプ': 'Not trimmed/scraped',
    '不良': 'Bad',
    '再試行待ち': 'Retry pending',
    '安全確認へ進む': 'Go to the safety check',
    '取得元のディスク番号・モデル名・シリアル番号・容量を目視で確認しました':
        'I have visually verified the disk number, model, serial number and capacity of the source',
    '最終イメージを作成中 {pct:.1f}%  {speed:,.1f} MB/s': 'Creating the final image {pct:.1f}%  {speed:,.1f} MB/s',
    '{text}　経過 {el}': '{text}   elapsed {el}',
    '読み取りが応答しないとき、Windows はこの時間待ってから同じ読み取りを 8 回やり直します。'
    '短くすると、不良箇所で止まる時間が減ります。すべてのディスクに効く設定で、短すぎると、'
    '止まっている HDD が回り出すのを待つ間にもエラーになることがあります。変更は Windows の再起動後に効きます。':
        'When a read does not respond, Windows waits this long and then retries the same read 8 times. '
        'A shorter time means less time stuck at bad spots. The setting applies to all disks; if it is too short, '
        'errors can also occur while a stopped HDD is spinning up. A change takes effect after Windows is restarted.',
    ' 秒': ' s',
    '変更': 'Change',
    '元に戻す': 'Restore',
    'Windows の待ち時間': 'Windows timeout',
    '変更には管理者として起動が必要です': 'Changing this requires starting as administrator',
    'Windows の読み取りの待ち時間を {n} 秒にします（応答しない 1 か所で最大 約 {total}）。\n'
    'すべてのディスクに効く設定です。変更は Windows の再起動後に効きます。\n'
    '変更前の値は記録し、「元に戻す」で戻せます。\n\n変更しますか？':
        'The Windows read timeout will be set to {n} s (up to about {total} at one unresponsive spot).\n'
        'The setting applies to all disks. A change takes effect after Windows is restarted.\n'
        'The previous value is recorded and can be put back with "Restore".\n\nChange it?',
    '変更しました。Windows を再起動すると効きます。': 'Changed. It takes effect after Windows is restarted.',
    '元に戻しました。Windows を再起動すると効きます。': 'Restored. It takes effect after Windows is restarted.',
    '待ち時間を変更できませんでした。\n\n{err}': 'The timeout could not be changed.\n\n{err}',
    '待ち時間を元に戻せませんでした。\n\n{err}': 'The timeout could not be restored.\n\n{err}',
    '{pass_name}　取得元の応答を待っています　経過 {el}\n（Windows の読み取りの待ち時間: {dt}）':
        '{pass_name}  Waiting for the source to respond  elapsed {el}\n(Windows read timeout: {dt})',
    '障害のある媒体向けの取得です。読める領域を先に大きなブロックで取得し、読めない箇所は飛ばして後から Trim・Scrape・Retry（必要なら逆方向）で回収します。読み込みは 1 本のみで、並列化しません。取得状態は保存先の Rescue Map に随時保存され、中断後も同じ媒体であることを確認したうえで続きから再開できます。媒体が切断された場合は不良セクタとして扱わず停止します（「切断時」の「自動で再開する」を選ぶと、再接続を待って続けます）。':
        'Acquisition for failing media. Readable areas are acquired first in large blocks; unreadable spots are skipped and recovered later with Trim, Scrape and Retry (and in the reverse direction if needed). Reading uses a single thread and is not parallelized. The acquisition state is saved continuously to the Rescue Map in the destination, and after an interruption the acquisition can be resumed once it is confirmed to be the same media. If the media is disconnected, the acquisition stops and the disconnection is not treated as a bad sector (with "Resume automatically" under "On disconnection", it waits for the media to reconnect and continues).',
    '電源が一瞬切れて切断される SD カードなどで使います。切断されたら同じ媒体が再び現れるのを待ち、識別情報・安全確認・取得済みデータの照合をやり直してから続きを読みます。同じ位置で「後回しにする回数」だけ切断した範囲は、読めない範囲として後回しにします。再接続のたびに Windows がボリュームを認識するので、「USBライトブロッカー」タブで書き込み防止と自動マウントの無効化をしてから使ってください。':
        'For media such as SD cards that drop off when their power cuts out for a moment. After a disconnection, it waits for the same media to appear again, repeats the identity check, the safety check and the comparison of already acquired data, and then continues reading. A range where the media disconnects at one spot as many times as "Put aside after" is put aside as unreadable for later passes. Windows recognizes the volume each time the media reconnects, so turn on write protection and disable automount on the "USB write blocker" tab before using this.',
    '自動で再開する（SD カードの瞬断など）':
        'Resume automatically (e.g. SD card power cuts)',
    ' 分':
        ' min',
    ' 回':
        ' times',
    '切断時':
        'On disconnection',
    '再接続の待ち時間':
        'Reconnect wait',
    '後回しにする回数':
        'Put aside after',
    '切断・再開':
        'Disconnections / resumes',
    '・切断時に自動で再開':
        ', resume automatically after a disconnection',
    '{n} 回（最後の切断位置 {off}）':
        '{n} (last disconnection at offset {off})',
    # initial settings tab (org_settings.json)
    '初期設定': 'Initial settings',
    '組織の既定値（{file}）を画面で作ります。左のチェックを入れた項目だけを組織で決め、S-Imager.exe と同じフォルダのファイルに書きます。':
        'Create the organization defaults ({file}) here. Only the items ticked on the left are decided by the organization; '
        'they are written to the file in the same folder as S-Imager.exe.',
    '保存すると、このフォルダの S-Imager を次に起動したときから、使う人全員の初期値になります。各自が画面で変えた値は次回もそのまま使われますが、組織が新しく決めた項目・値を変えた項目は、組織の値に切り替わります。':
        'Once saved, they become the initial values for everyone who starts S-Imager from this folder, from the next start. '
        'Values a user changed on screen are kept, but items the organization newly decides or changes switch to the organization\'s value.',
    'イメージの形式': 'Image format',
    '圧縮レベル（1=高速 〜 9=高圧縮）': 'Compression level (1 = fast to 9 = small)',
    '50 GiB（標準）': '50 GiB (standard)',
    '4095 MiB（FAT32 の保存先）': '4095 MiB (FAT32 destination)',
    'ハッシュ（物理保全。どの形式でもこの組み合わせ）': 'Hashes (Physical; this set for every format)',
    'ハッシュ（メモリ保全）': 'Hashes (Memory)',
    'ハッシュ（論理保全）': 'Hashes (Logical)',
    'MD5・SHA-256（必ず取得）＋': 'MD5 and SHA-256 (always) +',
    '取得後にイメージを再読込して検証': 'Re-read and verify the image after acquisition',
    '独立リーダー（libewf / pyaff4）で検証': 'Verify with the independent readers (libewf / pyaff4)',
    '保存先・担当者': 'Destination and examiner',
    'イメージの保存先フォルダ': 'The image destination folder',
    '取得設定で指定したログ保存先': 'The log folder set in Acquisition settings',
    'ログの保存先': 'Log location',
    '表示・電源・終了の知らせ': 'Display, power and completion notice',
    'させない': 'Prevent sleep',
    'Windows の設定どおり': 'As set in Windows',
    '知らせる': 'Notify',
    '知らせない': 'Do not notify',
    '表示言語': 'Display language',
    '起動中に PC をスリープさせない': 'Keep the PC awake while S-Imager runs',
    '保全が終わったら音で知らせる': 'Play a sound when an acquisition ends',
    'メモ（動作には影響しません）': 'Memo (does not change any behavior)',
    '例: ○○課の既定値（2026年11月決定）': 'Example: defaults of the forensics unit (decided November 2026)',
    '保存される内容': 'Content to be saved',
    '取得設定の今の値を入れる': 'Use the current acquisition settings',
    '物理保全の「取得設定」とメモリ保全・論理保全のハッシュの値を各欄に入れます。チェックは変えません':
        'Fills each field with the values of "Acquisition settings" on the Physical tab and the hashes on the Memory and '
        'Logical tabs. The ticks are not changed',
    'ファイルを読み直す': 'Reload the file',
    '組織の既定値をやめる（ファイルを削除）': 'Stop using organization defaults (delete the file)',
    '保存する': 'Save',
    'チェックを入れると、この項目を組織で決めます': 'Tick to have the organization decide this item',
    'RAW は圧縮しないため使いません': 'Not used for RAW, which is not compressed',
    '読めませんでした: {p}': 'Could not be read: {p}',
    'まだありません（標準の既定値で動いています）': 'Not created yet (the standard defaults are in use)',
    'あります（{n} 項目）': 'Present ({n} items)',
    'ファイル: {path}\n状態: {state}': 'File: {path}\nStatus: {state}',
    'この画面にない項目（そのまま残します）: {items}': 'Items not shown on this screen (kept as they are): {items}',
    '使えない項目（起動時に無視されています。保存すると消えます）: {items}':
        'Invalid items (ignored at start-up; removed when you save): {items}',
    '組織で決める項目がありません。決めたい項目の左のチェックを入れてください。':
        'No item is decided by the organization. Tick the items to decide on the left.',
    'ハッシュを 1 つ以上選んでください。': 'Select at least one hash.',
    '今のファイルは読めませんでした（{p}）。この画面の内容で置き換えますか？':
        'The current file could not be read ({p}). Replace it with the content of this screen?',
    '保存できませんでした（{e}）': 'Could not save ({e})',
    '保存しました。\n{path}\n\nこのフォルダの S-Imager を次に起動したときから、使う人全員の初期値になります。今開いている画面の値は変わりません。':
        'Saved.\n{path}\n\nFrom the next start of S-Imager in this folder, these become the initial values for everyone who uses it. '
        'The values on the screen now do not change.',
    '{file} を削除して、組織の既定値をやめますか？\n\n次回の起動から組織の既定値は使われません。各自がこれまでに使っていた値はそのまま残り、まだ使ったことのない人は標準の既定値になります。':
        'Delete {file} and stop using organization defaults?\n\nFrom the next start the organization defaults are no longer used. '
        'Values each user has used so far are kept; users who have not used S-Imager yet get the standard defaults.',
    '削除できませんでした（{e}）': 'Could not delete ({e})',
    '{name} の保全が完了しました。続けて検証しています':
        'Acquisition of {name} is complete. Verification is running',
    '保全が完了しました。続けて検証しています':
        'Acquisition is complete. Verification is running',
    '{name} の検証が完了しました。一致しています':
        'Verification of {name} is complete. The image matches',
    '検証が完了しました。一致しています':
        'Verification is complete. The image matches',
    '鍵のファイル (*.fvek *.bek *.txt);;すべてのファイル (*)':
        'Key files (*.fvek *.bek *.txt);;All files (*)',
    'イメージ (*.E01 *.e01 *.aff4 *.dd *.raw *.img *.001 *.bin *.vhd *.vhdx);;すべてのファイル (*)':
        'Images (*.E01 *.e01 *.aff4 *.dd *.raw *.img *.001 *.bin *.vhd *.vhdx);;All files (*)',
    '中身を確認するイメージを選択':
        'Select the image to view',
    'BitLocker の鍵を指定':
        'Specify BitLocker keys',
    '回復パスワード（48 桁）':
        'Recovery password (48 digits)',
    'BitLocker のパスワード':
        'BitLocker password',
    '（なし）':
        '(none)',
    'ファイルを選ぶ…':
        'Choose files...',
    '鍵のファイル（.fvek・.BEK・.bitlocker.txt）':
        'Key files (.fvek, .BEK, .bitlocker.txt)',
    '鍵のファイルを選択':
        'Select key files',
    'イメージの中身 — {name}':
        'Image contents — {name}',
    '鍵を指定…':
        'Specify keys...',
    '鍵のファイルはこの窓へドラッグしても指定できます':
        'Key files can also be dragged onto this window',
    '形式: {fmt}':
        'Format: {fmt}',
    '中身を確認':
        'View contents',
    '取得したイメージの中のファイルを一覧で表示します（検証中も使えます）':
        'Lists the files inside the acquired image (also available during verification)',
    '取得したイメージの中のファイルを一覧で表示します':
        'Lists the files inside the acquired image',
    '結果: {status}':
        'Result: {status}',
    '検証を止めています…':
        'Stopping verification...',
    '検証を止める（取得は完了済み）':
        'Stop verification (acquisition is complete)',
    '検証を止めました':
        'Verification stopped',
    'イメージの中のファイルを一覧で表示します（BitLocker は鍵で復号して表示）':
        'Lists the files inside the image (BitLocker is decrypted with its keys)',
    '一括検証が終わりました。すべて一致しています':
        'Batch verification is complete. All images match',
    '一括検証が終わりました。確認が必要なものがあります':
        'Batch verification is complete. Some images need checking',
    'イメージ':
        'Image',
    '取得ログから {n} 個のイメージが見つかりました（検証できるもの {ready} 個）':
        '{n} images found in the acquisition logs ({ready} can be verified)',
    '一括検証（フォルダの中の取得ログに記録されたイメージをすべて検証）':
        'Batch verification (verifies every image recorded in the acquisition logs in a folder)',
    'フォルダを選ぶか、この画面へドラッグ':
        'Choose a folder or drag it onto this tab',
    'フォルダを選ぶ…':
        'Choose folder...',
    '一括検証開始':
        'Start batch verification',
    '取得ログのあるフォルダ':
        'Folder with acquisition logs',
    '取得ログを探しています…':
        'Looking for acquisition logs...',
    'このフォルダには S-Imager の取得ログ（.log.json）がありません':
        'This folder has no S-Imager acquisition logs (.log.json)',
    '一括検証を開始しています…':
        'Starting batch verification...',
    '{i} / {n}: {name}':
        '{i} / {n}: {name}',
    'フォルダを読めません: {err}':
        'Cannot read the folder: {err}',
    '一括検証が終わりました: {n} 個（{detail}）':
        'Batch verification finished: {n} images ({detail})',
    '一覧: {files}':
        'Summary: {files}',
    '一括検証を止めました（{n} 個まで: {detail}）':
        'Batch verification stopped (after {n} images: {detail})',
    '一括検証を止めました':
        'Batch verification stopped',
    '圧縮ワーカー数は 1 以上の整数をカンマ区切りで入力してください（例: 1,2,4,8）':
        'Enter compression worker counts as whole numbers of 1 or more, separated by commas (e.g. 1,2,4,8)',
    'USB の書き込み禁止は S-Imager が有効にしたものではないため、変更していません（パソコンの設定やポリシーで有効になっている可能性があります）。':
        "USB write protection was not turned on by S-Imager, so it was left unchanged (it may be set by this PC's settings or a policy).",
    '元に戻せなかったものがあります。\n\n{err}':
        'Some settings could not be put back.\n\n{err}',
}
