EN = {
    '物理メモリ（稼働中のシステム）': 'Physical memory (running system)',
    'ユーザーキャンセル（途中まで・.partial を残しています）': 'Cancelled by the user (partial; the .partial file is kept)',
    'Windows が入っている物理ディスクを特定できません': 'Cannot identify the physical disk that contains Windows',
    '実行環境': 'Environment',
    '同梱ドライバ': 'Bundled driver',
    '同梱の WinPmem からドライバを読めません: {err}': 'Cannot read the driver from the bundled WinPmem: {err}',
    '同梱ドライバの SHA-256 が想定と異なります（{sha}）。同梱物が差し替えられた可能性があります':
        'The SHA-256 of the bundled driver differs from the expected value ({sha}). The bundled files may have been replaced',
    'WinPmem ドライバ {ver}（SHA-256 一致）': 'WinPmem driver {ver} (SHA-256 matches)',
    'ファイルシステム: {fs}': 'File system: {fs}',
    '空き容量: {free} bytes': 'Free space: {free} bytes',
    '搭載メモリ: {total} bytes': 'Installed memory: {total} bytes',
    'イメージは、ハードウェア予約領域の分だけ搭載メモリより大きくなります':
        'The image is larger than the installed memory by the size of the hardware-reserved areas',
    '保存先の容量・ファイルシステム': 'Destination capacity and file system',
    '{fs} は 4 GiB を超えるファイルを作れません（NTFS/exFAT の保存先を使ってください）':
        '{fs} cannot hold files larger than 4 GiB (use an NTFS or exFAT destination)',
    '空き容量不足: 必要 {need} bytes（搭載メモリ + 余裕 2 GiB）> 空き {free} bytes':
        'Insufficient free space: required {need} bytes (installed memory + 2 GiB margin) > available {free} bytes',
    '{fs} / 空き容量 OK': '{fs} / free space OK',
    '不明なファイルシステム': 'unknown file system',
    '空き容量を確認できません': 'Cannot check the free space',
    'メモリ取得ドライバ': 'Memory acquisition driver',
    '{dev} が既に存在します（別のメモリ取得ツールが動作中の可能性）。そのツールを終了してから実行してください':
        '{dev} already exists (another memory acquisition tool may be running). Close that tool and try again',
    'ドライバのサービス名': 'Driver service name',
    'サービス名 {name} が S-Imager 以外の用途で登録されています':
        'The service name {name} is registered for a purpose other than S-Imager',
    '前回の実行で残ったサービス {name} の登録を、開始時に削除します':
        'The registration of service {name} left by a previous run will be deleted at start',
    'Windows の pmem サービス': 'Windows pmem service',
    'Windows 標準の {name} サービスには触れません（{state}・実行前後の登録をログに記録）':
        'The standard Windows {name} service is not touched ({state}; its registration before and after the run is recorded in the log)',
    '登録あり': 'registered',
    '登録なし': 'not registered',
    '登録状態は不明': 'registration state unknown',
    'ドライバは S-Imager 専用のサービス名 {name} で読み込み、取得後に登録を削除します':
        'The driver is loaded under the S-Imager-specific service name {name} and the registration is deleted after the acquisition',
    '事前確認': 'Pre-check',
    'メモリ保全の事前確認に失敗しました（{err}）。ディスクの取得は続行します':
        'The pre-check for memory acquisition failed ({err}). The disk acquisition continues',
    '取得の前にメモリを保全できます': 'Memory can be acquired before the disk acquisition',
    'メモリ保全は実行されません（ディスクの取得のみ続行します）: {reasons}':
        'Memory acquisition will not be performed (only the disk acquisition continues): {reasons}',
    '異常終了: {err}': 'Terminated abnormally: {err}',
    'ログ書き込み失敗: {err}': 'Failed to write the log: {err}',
    '安全確認: すべて SAFE': 'Safety check: all SAFE',
    '回復キーの取得で例外: {err}': 'Exception while obtaining the recovery keys: {err}',
    'BitLocker の回復キーを取得できませんでした: {err}': 'Could not obtain the BitLocker recovery keys: {err}',
    '取得に失敗したため検証していません': 'Not verified because the acquisition failed',
    'WinPmem ドライバ（Velocidex/WinPmem, Apache-2.0）': 'WinPmem driver (Velocidex/WinPmem, Apache-2.0)',
    '同梱 EXE のリソースからドライバを取り出し、S-Imager が直接読み込んで読み取り（EXE は実行しない）':
        'The driver is extracted from the resources of the bundled EXE and loaded and read directly by S-Imager (the EXE is not executed)',
    'メモリを保全しています': 'Acquiring memory',
    '前回の実行で残ったサービス {name} の登録を削除しました': 'Deleted the registration of service {name} left by a previous run',
    '前回の実行で残ったサービス {name} を削除できません: {err}': 'Cannot delete the service {name} left by a previous run: {err}',
    'ドライバを作業フォルダに取り出しました: {path}（SHA-256 {sha}）':
        'Extracted the driver to the work folder: {path} (SHA-256 {sha})',
    'ドライバを取り出せません: {err}': 'Cannot extract the driver: {err}',
    'メモリの取得に失敗しました: {err}': 'Memory acquisition failed: {err}',
    'ドライバの解放・登録削除に失敗しました: {err}（再起動で解放されます）':
        'Failed to unload the driver and delete its registration: {err} (it is released at the next restart)',
    '取り出したドライバファイルを削除しました': 'Deleted the extracted driver file',
    'ドライバファイルを削除できませんでした: {err}': 'Could not delete the driver file: {err}',
    '注意: 実行前に存在した Windows の {name} サービスの登録が実行後に見つかりません':
        'Note: the registration of the Windows {name} service that existed before the run was not found after the run',
    '取得を中止しました（{part} は不完全なまま残しています）': 'Acquisition was cancelled ({part} is kept as an incomplete file)',
    '中止したため検証していません': 'Not verified because the acquisition was cancelled',
    'ドライバからメモリ範囲を取得できません（{err}）。Windows のレジストリの値を使います':
        'Cannot obtain the memory ranges from the driver ({err}). Using the values in the Windows registry',
    'メモリ範囲を特定できません（ドライバ・レジストリとも）':
        'Cannot determine the memory ranges (neither from the driver nor from the registry)',
    'メモリ範囲 {n} 件（{src}）、イメージの大きさ {size}': '{n} memory range(s) ({src}); image size {size}',
    'ドライバ': 'driver',
    'レジストリ': 'registry',
    'この方式では、読めないページをドライバが 0 で埋め、エラーとして通知しません（{mode} が使えなかったため: {errs}）':
        'In this method the driver fills pages that cannot be read with 0 and does not report them as errors (because {mode} could not be used: {errs})',
    '読み取り方式: {mode}': 'Read method: {mode}',
    '読み取り方式を設定できません: {errs}': 'Cannot set a read method: {errs}',
    '読み取れなかったメモリ {size}（{n} か所）は 0 で埋めて記録しました。物理メモリの完全な取得ではありません':
        '{size} of memory ({n} location(s)) could not be read; it was zero-filled and recorded. This is not a complete acquisition of the physical memory',
    '完成名のファイルが既に存在するため改名しません（上書きしません）: {path}':
        'Not renaming because a file with the final name already exists (it is never overwritten): {path}',
    'メモリイメージを確定しました: {path}（{size}）': 'Memory image finalized: {path} ({size})',
    'メモリイメージを再読込して検証しています': 'Re-reading and verifying the memory image',
    'S-Imager（ファイルの再読込）': 'S-Imager (re-reading the file)',
    '検証を中断しました。取得は完了しています': 'Verification was interrupted. The acquisition is complete',
    '再読込のハッシュまたはサイズが取得時と一致しません': 'The hash or size on re-reading does not match that at acquisition',
    '存在する': 'exists',
    '存在しない': 'does not exist',
    '  コンピューター名: {v}': '  Computer name  : {v}',
    '  搭載メモリ     : {size} ({bytes} bytes)': '  Installed memory: {size} ({bytes} bytes)',
    '  搭載メモリ     : -': '  Installed memory: -',
    '  起動時刻(概算) : {v}': '  Boot time (approx.): {v}',
    '  カーネル       : NtBuildNumber {nt}  KernBase 0x{kb:X}  CR3 0x{cr3:X}':
        '  Kernel         : NtBuildNumber {nt}  KernBase 0x{kb:X}  CR3 0x{cr3:X}',
    '[出力]': '[Output]',
    '  サイズ         : {size} ({bytes} bytes)': '  Size           : {size} ({bytes} bytes)',
    '  サイズ         : -': '  Size           : -',
    'ドライバの置き場所': 'Driver location',
    '作業フォルダがネットワーク上のため、ドライバをこの PC の {dir} に一時的に置き、読み込んだら削除します（置いた場所・時刻・SHA-256 と削除した時刻をログに記録）': 'The work folder is on the network, so the driver is placed temporarily in {dir} on this PC and deleted once loaded (the location, time and SHA-256, and the time of deletion, are logged)',
    'Windows はドライバをネットワーク上から読み込めません（Windows 本体の権限では NAS のパスワードが使えないため）': 'Windows cannot load a driver from the network (the NAS password cannot be used with the permissions of Windows itself)',
    '作業フォルダがネットワーク上のため、ドライバをこの PC の一時フォルダに置きました: {path}（SHA-256 {sha}）': 'The work folder is on the network, so the driver was placed in a temporary folder on this PC: {path} (SHA-256 {sha})',
    '  ドライバの置き場所: この PC の一時フォルダ（作業フォルダがネットワーク上のため。Windows はドライバをネットワーク上から読み込めません）': '  Driver location: a temporary folder on this PC (the work folder is on the network; Windows cannot load a driver from the network)',
    '  取得開始/終了  : {start} ～ {end}': '  Acquisition start/end: {start} to {end}',
    '  読み取り所要   : {sec:.1f} 秒（読み取りと同時にハッシュを計算）':
        '  Read time      : {sec:.1f} s (hashes are computed while reading)',
    '  読み取り方式   : {v}': '  Read method    : {v}',
    '  方式の注意     : {v}': '  Method note    : {v}',
    '  読めなかった量 : {size}（0 で埋めた範囲 {n} か所）': '  Unreadable amount: {size} ({n} zero-filled range(s))',
    'ドライバ（MmGetPhysicalMemoryRanges）': 'driver (MmGetPhysicalMemoryRanges)',
    'Windows のレジストリ': 'Windows registry',
    '・レジストリと一致': ', matches the registry',
    '・レジストリと不一致': ', does not match the registry',
    '[メモリ範囲] {n} 件（取得元: {src}{match}）': '[Memory ranges] {n} (source: {src}{match})',
    '  範囲の間はイメージ内で 0 で埋めています（ファイル内の位置 = 物理アドレス）':
        '  The gaps between ranges are zero-filled in the image (position in the file = physical address)',
    '[読み取れなかった範囲（0 で埋めた）]': '[Unreadable ranges (zero-filled)]',
    '[メモリ保全に伴う処理]': '[Operations performed for the memory acquisition]',
    '  使用ドライバ   : {name}  リリース {release}  版 {ver}':
        '  Driver used    : {name}  release {release}  version {ver}',
    '  方法           : {v}': '  Method         : {v}',
    '  取り出し元     : {v}': '  Extracted from : {v}',
    '  取り出し元 SHA-256: {v}': '  SHA-256 of that file: {v}',
    '  サービス名     : {name}（デバイス {dev}）': '  Service name   : {name} (device {dev})',
    '  ドライバファイル: {v}': '  Driver file    : {v}',
    '  ドライバ SHA-256: {v}': '  Driver SHA-256 : {v}',
    '  ドライバ備考   : {v}': '  Driver note    : {v}',
    '  {name} の登録: 実行前 {before} / 実行後 {after}':
        '  Registration of {name}: before run {before} / after run {after}',
    '  Windows の pmem サービス: 実行前 {before} / 実行後 {after}（操作していません）':
        '  Windows pmem service: before run {before} / after run {after} (not touched)',
    '  ドライバのロードとサービス登録により、取得対象のメモリ・レジストリ・イベントログは変化します。これはメモリ保全で避けられない処理で、行った操作を上に時刻つきで記録しています。':
        '  Loading the driver and registering the service changes the memory, the registry and the event logs of the system being acquired. This is unavoidable in memory acquisition; the operations performed are recorded above with timestamps.',
    '[安全確認]': '[Safety check]',
    '{app} {version}  メモリ保全ログ': '{app} {version}  Memory Acquisition Log',
    '結果: {v}': 'Result: {v}',
    '開始: {start}   終了: {end}': 'Started: {start}   Finished: {end}',
    'PTE 再マップ': 'PTE remapping',
    'メモリ情報が短すぎます（{n} bytes）': 'The memory information is too short ({n} bytes)',
    'メモリ範囲の数が不正です（{n}）': 'The number of memory ranges is invalid ({n})',
    'メモリ範囲が不正です（Start 0x{s:X} Length 0x{ln:X}）': 'The memory range is invalid (Start 0x{s:X} Length 0x{ln:X})',
    'メモリ範囲がありません': 'There are no memory ranges',
    'サービス {name} を登録': 'Registered service {name}',
    'サービス {name} を開始（ドライバを読み込み）': 'Started service {name} (driver loaded)',
    'サービス {name} を停止（ドライバを解放）': 'Stopped service {name} (driver unloaded)',
    'サービス {name} の登録を削除': 'Deleted the registration of service {name}',
    'コピー1（前方・エラー後スキップ）': 'Copy 1 (forward, skipping ahead after errors)',
    'コピー2（逆方向）': 'Copy 2 (reverse)',
    'コピー3（前方・スキップなし）': 'Copy 3 (forward, no skipping)',
    'トリム': 'Trim',
    'スクレイプ': 'Scrape',
    '再試行{num}（{direction}）': 'Retry {num} ({direction})',
    '逆方向': 'reverse',
    '前方': 'forward',
    '保存先の容量が不足しました': 'The destination ran out of space',
    '保存先に接続できなくなりました': 'The connection to the destination was lost',
    '保存先への書き込みに失敗しました': 'Writing to the destination failed',
    '取得元が切断されました: {err}': 'The source was disconnected: {err}',
    '取得元の存在を確認できません（切断の可能性。不良扱いにしません）: {err}':
        'Cannot confirm that the source is present (it may have been disconnected; not treated as bad): {err}',
    '{label}: 対象がないためスキップ': '{label}: skipped because there is nothing to process',
    'パス開始: {label}': 'Pass started: {label}',
    'パス完了: {label} / 回収 {size:,} B / 読み取りエラー {n} 回':
        'Pass completed: {label} / recovered {size:,} B / read errors {n}',
    'パス完了: {label} / 回収 {size:,} B': 'Pass completed: {label} / recovered {size:,} B',
    'ユーザーにより中止されました': 'Cancelled by the user',
    'マップの保存に失敗しました: {err}': 'Failed to save the map: {err}',
    '書き込みが 0 バイトで返りました': 'The write returned 0 bytes',
    '未トリム': 'Not trimmed',
    '未スクレイプ': 'Not scraped',
    'レスキューマップが既に存在します: {path}': 'The Rescue Map already exists: {path}',
    'マップファイルがありません: {path}': 'The map file does not exist: {path}',
    '未対応のマップ版数: {v}': 'Unsupported map version: {v}',
    'マップファイルを読めません（破損の可能性）: {err}': 'Cannot read the map file (it may be damaged): {err}',
    'マップの範囲が不連続または不正です': 'The ranges in the map are discontinuous or invalid',
    'マップが媒体全体を覆っていません': 'The map does not cover the whole media',
    '範囲が媒体外です: {start}-{end} / {size}': 'The range is outside the media: {start}-{end} / {size}',
    '識別情報が一致しません（{key}）: 保存時={saved!r} / 現在={cur!r}':
        'The identity information does not match ({key}): saved={saved!r} / current={cur!r}',
    '媒体容量が保存時と異なります: {saved} != {cur}': 'The media size differs from that at save time: {saved} != {cur}',
    '論理セクタサイズが保存時と異なります: {saved} != {cur}':
        'The logical sector size differs from that at save time: {saved} != {cur}',
    '保存先の一時 RAW が見つかりません: {path}': 'The temporary RAW at the destination was not found: {path}',
    '保存先の一時 RAW のファイル識別情報が変わっています（{key}）: 保存時={saved} / 現在={cur}':
        'The file identity of the temporary RAW at the destination has changed ({key}): saved={saved} / current={cur}',
    '保存先の一時 RAW のサイズが媒体容量と異なります: {a} != {b}':
        'The size of the temporary RAW at the destination differs from the media size: {a} != {b}',
    '取得元の確認用チャンクを再読込できませんでした: offset={off} length={length}':
        'Could not re-read the verification chunk of the source: offset={off} length={length}',
    '取得元の内容が保存時と異なります（offset={off} length={length}）。別の媒体、または内容が変化した媒体の可能性があります':
        'The content of the source differs from that at save time (offset={off} length={length}). It may be a different media, or media whose content has changed',
    '保存先の取得済みチャンク {n} 件が記録と一致しないため、未試行に戻しました':
        '{n} acquired chunk(s) at the destination did not match the record and were reset to untried',
    '取得完了（不良セクタなし）': 'Acquisition complete (no bad sectors)',
    '取得完了（読み取れなかったセクタあり・ゼロ埋め・元媒体の完全取得ではない）':
        'Acquisition complete (some sectors could not be read and were zero-filled; not a complete acquisition of the original media)',
    '中止（再開可能。一時ファイルとマップを保持）': 'Cancelled (can be resumed; the temporary file and the map are kept)',
    '取得元の切断（再開可能。不良セクタとは記録していません）': 'Source disconnected (can be resumed; not recorded as bad sectors)',
    '保存先の容量不足（再開可能）': 'Destination out of space (can be resumed)',
    '保存先の切断（再開可能）': 'Destination disconnected (can be resumed)',
    '保存先への書き込み失敗（再開可能）': 'Write to the destination failed (can be resumed)',
    '再開を拒否（媒体または一時ファイルが保存時と一致しない）':
        'Resume refused (the media or the temporary file does not match what was saved)',
    '読み取れなかった領域は出力イメージ内でゼロで埋められています。このゼロ埋めは元媒体の実際の内容ではなく、イメージの内容だけでは本物のゼロ領域と区別できません。区別できるのはレスキューマップと本ログの不良範囲表だけです。':
        'Areas that could not be read are filled with zeros in the output image. This zero fill is not the actual content of the original media, and it cannot be distinguished from genuine zero areas by the image content alone. The only means of distinguishing them are the Rescue Map and the bad-range table in this log.',
    '一時 RAW（媒体容量分）': 'Temporary RAW (size of the media)',
    '最終イメージ（{fmt}・圧縮なし見込み）': 'Final image ({fmt}, estimated uncompressed)',
    '必要容量の内訳: {parts}': 'Breakdown of required space: {parts}',
    'レスキュー保存先の容量': 'Rescue destination capacity',
    '{fs} は 4 GiB を超える一時 RAW を作れません（NTFS/exFAT の保存先を使ってください）':
        '{fs} cannot hold a temporary RAW larger than 4 GiB (use an NTFS or exFAT destination)',
    '空き容量不足: 必要 {need:,} bytes > 空き {free:,} bytes（一時 RAW は媒体容量分、E01/AFF4 では最終イメージの分も必要です）':
        'Insufficient free space: required {need:,} bytes > available {free:,} bytes (the temporary RAW needs the size of the media; for E01/AFF4 the final image needs space as well)',
    '空き容量 OK（必要 {need:,} bytes）': 'Free space OK (required {need:,} bytes)',
    'レスキュー取得（ddrescue 方式・不良セクタを回避して読める範囲を先に取得）':
        'Rescue acquisition (ddrescue method: readable areas are acquired first, avoiding bad sectors)',
    'レスキュー取得は物理ディスク（または試験用イメージ）のみ対応です: {kind}':
        'Rescue acquisition supports only physical disks (or test images): {kind}',
    '未対応の出力形式: {fmt}': 'Unsupported output format: {fmt}',
    '媒体容量が分からないため空き容量を確認できません': 'Cannot check the free space because the media size is unknown',
    '安全確認で取得開始条件を満たしませんでした': 'The safety check did not meet the conditions to start the acquisition',
    '取得元を読み取り専用で開いています': 'Opening the source read-only',
    '容量が選択時と異なります: {expected} != {actual}': 'The size differs from that at selection: {expected} != {actual}',
    '警告: 保存先がスパースファイルに対応していないため、一時 RAW は全領域を確保します':
        'Warning: the destination does not support sparse files, so the temporary RAW allocates its full size',
    '一時 RAW とマップを作成しました: {path}（{sec:.1f} 秒）': 'Created the temporary RAW and the map: {path} ({sec:.1f} s)',
    '一時 RAW とマップを作成しています（{size}）': 'Creating the temporary RAW and the map ({size})',
    '再開するマップのファイル名が不正です（{suffix} で終わる必要があります）: {path}':
        'The file name of the map to resume is invalid (it must end with {suffix}): {path}',
    '再開前の同一性・整合性を確認しています': 'Checking identity and consistency before resuming',
    'マップを読み込めません: {err}': 'Cannot load the map: {err}',
    'マップのジャーナル末尾 {n} 行が壊れていたため破棄しました（それ以前の状態は保持）':
        'The last {n} line(s) of the map journal were corrupted and discarded (the state before them is kept)',
    '再開確認: {msg}': 'Resume check: {msg}',
    '再開を拒否しました（取得済みデータの混在を防ぐため）': 'Resume refused (to prevent mixing of already acquired data)',
    '再開確認: 識別情報一致 / 取得元の確認チャンク {src} 件 / 一時 RAW の確認チャンク {store} 件':
        'Resume check: identity matches / source chunks checked: {src} / temporary RAW chunks checked: {store}',
    'レスキュー取得中': 'Rescue acquisition in progress',
    '再開用マップ: {map}（一時 RAW: {store}）。同じ設定で resume_map にこのマップを指定して再開できます。':
        'Map for resuming: {map} (temporary RAW: {store}). Specify this map as resume_map with the same settings to resume.',
    'ゼロ埋め（レスキュー取得で読み取り不能）': 'zero-filled (unreadable in the rescue acquisition)',
    '  読めていない範囲の合計 : {size}': '  Total of ranges not read : {size}',
    '  パーティション {n}（{fs}、位置 {off:,}）: 読めていない {size}':
        '  Partition {n} ({fs}, offset {off:,}): not read {size}',
    'ストリーム': 'Stream',
    'ファイルサイズ': 'File size',
    '影響バイト数': 'Affected bytes',
    '最初の位置（イメージ内のバイト位置）': 'First offset (byte offset in the image)',
    '  パーティションの外     : {size}': '  Outside partitions        : {size}',
    '    BitLocker で暗号化されているため、ファイルを特定できません':
        '    Encrypted with BitLocker, so the files cannot be identified',
    '    ファイルシステムを認識できないため、ファイルを特定できません':
        '    The file system is not recognized, so the files cannot be identified',
    '    ファイル・フォルダ {files:,} 件に当たる（{in_files}）／どのファイルにも当たらない {free}'
    '（空き領域、または記録を読めなかったファイル）':
        '    Falls in {files:,} files/folders ({in_files}) / in no file {free} '
        '(free space, or files whose records were not read)',
    '    $MFT のうち約 {n:,} 件分のファイル記録が読めていません。その記録のファイルは一覧に出ません':
        '    About {n:,} file records of the $MFT were not read. Files with those records are not in the list',
    '    開けなかったフォルダ {n:,} 件（その中のファイルは一覧に出ません）':
        '    {n:,} folders could not be opened (files in them are not in the list)',
    '    中止したため、途中までの結果です': '    Cancelled, so the results are partial',
    '読めていない範囲に当たるファイルを調べています': 'Finding the files in the ranges not read',
    '読めていない範囲に当たるファイル・フォルダ: {n:,} 件': 'Files/folders in the ranges not read: {n:,}',
    '[読めていない範囲に当たるファイル]': '[Files in the ranges not read]',
    '  調べられませんでした: {err}': '  Could not be checked: {err}',
    '読めていない範囲に当たるファイルを調べられませんでした: {err}': 'Could not find the files in the ranges not read: {err}',
    '  ほか {n:,} 件': '  {n:,} more',
    '  全件の一覧: {path}': '  Full list: {path}',
    'パーティション  パス  影響バイト数  ファイルサイズ  最初の位置  状態':
        'Partition  Path  Affected bytes  File size  First offset  State',
    'ゼロ埋め（レスキュー取得を打ち切ったため未読み取り）':'zero-filled (not read because the rescue acquisition was finished early)',
    '利用者の指示により、残りの範囲を読まずに取得を終了しました。読めていない範囲はゼロ埋めし、'
    '[読み取れなかった範囲] に状態とともに記録しています。':
        "At the user's instruction, the acquisition was finished without reading the remaining ranges. "
        "Ranges not read are zero-filled and listed with their state under [Unreadable ranges].",
    '一時 RAW 全体のハッシュを計算しています': 'Computing the hashes of the whole temporary RAW',
    'ハッシュ計算中に中止されました。一時 RAW とマップは保持しています。':
        'Cancelled during hash computation. The temporary RAW and the map are kept.',
    '出力先に同名ファイルがあるため改名しません: {path}（一時 RAW は保持）':
        'Not renaming because a file with the same name exists at the destination: {path} (the temporary RAW is kept)',
    '一時 RAW を {path} へ改名しました': 'Renamed the temporary RAW to {path}',
    '出力ファイルを再読込して検証しています': 'Re-reading and verifying the output file',
    '検証を中断しました': 'Verification was interrupted',
    'ファイル再読込（RAW）': 'file re-read (RAW)',
    '出力ファイルの再読込ハッシュが一致しません': 'The hash of the re-read output file does not match',
    'レスキュー取得: 読み取れなかった範囲 {n} 件はゼロ埋め': 'Rescue acquisition: {n} unreadable range(s) zero-filled',
    'レスキュー一時 RAW': 'Rescue temporary RAW',
    '一時 RAW から {fmt} を作成しています': 'Creating {fmt} from the temporary RAW',
    '一時 RAW（{path}）は最終イメージを作った後も削除していません（証拠由来のデータのため自動削除しません）。不要になった場合は運用手順に従って手動で削除してください。':
        'The temporary RAW ({path}) has not been deleted after the final image was made (it is derived from evidence and is never deleted automatically). When it is no longer needed, delete it manually in accordance with your procedures.',
    'E01 は error2 セクション、AFF4 は取得完了状態（Completed Errors）で読み取り不能範囲を示しますが、AFF4 は範囲の一覧を持たないため、範囲の詳細は本ログとマップを参照してください。':
        'In E01 the unreadable ranges are indicated by the error2 section and in AFF4 by the acquisition-complete state (Completed Errors), but AFF4 holds no list of ranges, so refer to this log and the map for the details of the ranges.',
    '最終イメージ作成中に中止されました。一時 RAW とマップは保持しています。':
        'Cancelled while creating the final image. The temporary RAW and the map are kept.',
    '最終イメージの作成または検証に失敗しました（{status} / 検証 {ver}）。一時 RAW は保持しています: {path}':
        'Creating or verifying the final image failed ({status} / verification {ver}). The temporary RAW is kept: {path}',
    '{app} レスキュー取得ログ   バージョン {version}': '{app} Rescue Acquisition Log   version {version}',
    '開始日時         : {v}': 'Started          : {v}',
    '終了日時         : {v}': 'Finished         : {v}',
    '  識別情報 {key:<18}: {v}': '  Identity {key:<18}: {v}',
    '[レスキュー設定]': '[Rescue settings]',
    '  再開元マップ   : {v}': '  Map resumed from: {v}',
    '  ジャーナル再生 : {replayed} 行 / 破棄 {discarded} 行':
        '  Journal replay : {replayed} line(s) / discarded {discarded} line(s)',
    '  再開時の確認   : 取得元チャンク {src} 件 / 一時RAWチャンク {store} 件 / 未試行へ戻したチャンク {reset} 件':
        '  Resume check   : source chunks {src} / temporary RAW chunks {store} / chunks reset to untried {reset}',
    '  拒否理由       : {v}': '  Refusal reason : {v}',
    '  確認の注記     : {v}': '  Check note     : {v}',
    '[パス]': '[Passes]',
    '  {label:<28} {start} ～ {end}  回収 {size}  読み取りエラー {n} 回':
        '  {label:<28} {start} to {end}  recovered {size}  read errors {n}',
    '  読み取り回数 {reads} / 読み取りエラー {errors} / 今回の回収 {size} / 所要 {sec:.1f} 秒':
        '  Reads {reads} / read errors {errors} / recovered in this run {size} / elapsed {sec:.1f} s',
    '[マップ要約]': '[Map summary]',
    '  取得済み割合   : {good:.4f} %   不良割合: {bad:.4f} %   範囲数: {n}':
        '  Acquired ratio : {good:.4f} %   Bad ratio: {bad:.4f} %   Ranges: {n}',
    '[読み取れなかった範囲] {n} 件': '[Unreadable ranges] {n}',
    '  形式           : {v}': '  Format         : {v}',
    '  イメージ {algo:<7}: {value}': '  Image {algo:<7}: {value}',
    '  変換ジョブ結果 : {status}   ログ: {logs}': '  Conversion job : {status}   Logs: {logs}',
    'Windows の読み取りの待ち時間: {text}': 'Windows read timeout: {text}',
    '  Windows の待ち時間: {v}': '  Windows timeout: {v}',
    '応答の遅い読み取り: 位置 {off:,} / {n:,} B / {sec:,.0f} 秒 / {res}':
        'Slow read: offset {off:,} / {n:,} B / {sec:,.0f} s / {res}',
    '成功': 'succeeded',
    '再接続・再開':
        'reconnected, resumed',
    '待ち時間切れ':
        'wait timed out',
    '利用者が中止':
        'cancelled by the user',
    '安全確認で停止':
        'stopped by the safety check',
    '進まないため停止':
        'stopped, no progress',
    '再開せず終了':
        'ended without resuming',
    '{n} 分':
        '{n} min',
    '取得元の再接続を待っています（{n} 回目の切断・最大 {wait}）':
        'Waiting for the source to reconnect (disconnection {n}, up to {wait})',
    '  切断時の自動再開: 有効（再接続を最大 {wait} 待つ / 同じ位置で {n} 回切断したら後回し）':
        '  Auto resume after disconnection: on (wait up to {wait} for reconnection / put a spot aside after {n} disconnections there)',
    '切断時の自動再開: 有効（再接続を最大 {wait} 待つ / 同じ位置で {n} 回切断したら後回し）':
        'Auto resume after disconnection: on (wait up to {wait} for reconnection / put a spot aside after {n} disconnections there)',
    '[切断と自動再開] {n} 回':
        '[Disconnections and automatic resumes] {n}',
    '取得元は PhysicalDrive{a} から PhysicalDrive{b} に変わりました（媒体の識別情報は一致）':
        'The source moved from PhysicalDrive{a} to PhysicalDrive{b} (the media identity matches)',
    '取得元の接続先（デバイスインターフェイス）が変わりました: {a} → {b}':
        "The source's device interface changed: {a} -> {b}",
    '再接続しても {n} 回続けて何も読めなかったため、自動再開を止めました':
        'Automatic resume stopped because nothing could be read in {n} consecutive reconnections',
    '同じ位置（{off:,}・{n:,} B）で {count} 回切断したため、この範囲を読めない範囲として後回しにします（{state}）':
        'The source disconnected {count} times at the same spot (offset {off:,}, {n:,} B); this range is put aside as unreadable ({state})',
    '取得元が再接続されました（{sec:.0f} 秒後）。同じ媒体であることを確認して続きから再開します':
        'The source reconnected after {sec:.0f} s. Resuming from where it stopped after confirming it is the same media',
    '{wait} 待っても取得元が再接続されませんでした':
        'The source did not reconnect within {wait}',
    '回  切断日時  パス  位置(bytes)  長さ(bytes)  エラー  同じ位置の回数  直前の回収(bytes)  後回し  待ち(秒)  結果  再開時のデバイス':
        '#  disconnected  pass  offset(bytes)  length(bytes)  error  count at spot  recovered before(bytes)  put aside  wait(s)  result  device on resume',
    '再接続後の安全確認で取得開始条件を満たさないため、再開しませんでした':
        'Not resumed: the safety check after reconnection did not meet the conditions to start',
    'メモリイメージから BitLocker の鍵を探しています':
        'Searching the memory image for BitLocker keys',
    'メモリイメージから BitLocker の鍵を探します（{n} ボリューム）: {path}':
        'Searching the memory image for BitLocker keys ({n} volumes): {path}',
    'メモリイメージから AES の鍵の候補を {n} 個見つけました（{sec:.0f} 秒）':
        'Found {n} AES key candidates in the memory image ({sec:.0f} s)',
    'イメージの大きさ（見込み）: {size} bytes':
        'Expected image size: {size} bytes',
    '  ドライバの置き場所: 保存先フォルダ（作業フォルダがネットワーク上のため。Windows はドライバをネットワーク上から読み込めません）':
        '  Driver location: destination folder (the work folder is on the network, and Windows cannot load a driver from the network)',
    '  登録した実体パス: {v}':
        '  Registered real path: {v}',
    '作業フォルダがネットワーク上のため、ドライバを保存先の {dir} に一時的に置き、読み込んだら削除します（置いた場所・時刻・SHA-256 と削除した時刻をログに記録）':
        'The work folder is on the network, so the driver is placed in {dir} in the destination for a moment and deleted once loaded (where and when it was placed, its SHA-256 and when it was deleted are logged)',
    'ドライバを置ける場所がありません（作業フォルダがネットワーク上で、保存先も使えません）':
        'There is no place for the driver (the work folder is on the network and the destination cannot be used)',
    '空き容量不足: 必要 {need} bytes（イメージの大きさ + 余裕 2 GiB）> 空き {free} bytes':
        'Not enough free space: {need} bytes needed (image size + 2 GiB margin) > {free} bytes free',
    '作業フォルダがネットワーク上で、保存先も Windows の入っていないローカルのディスクではないため、ドライバを置ける場所がありません。作業フォルダか保存先を USB ディスクなどにしてください':
        'The work folder is on the network and the destination is not a local disk without Windows, so there is no place for the driver. Put the work folder or the destination on a USB disk or similar',
    '作業フォルダがネットワーク上のため、ドライバを保存先に置きました: {path}（SHA-256 {sha}）':
        'The work folder is on the network, so the driver was placed in the destination: {path} (SHA-256 {sha})',
    'ドライバはこの実体パスで登録します: {path}':
        'The driver is registered with this real path: {path}',
    'パーティション表を読めないため（先頭セクタの劣化など）、パーティション形式・ディスク ID の照合を省き、シリアル番号・固有識別情報と取得元の確認チャンクで同じ媒体か確かめます':
        'The partition table cannot be read (a worn first sector, for example), so the partition style and disk ID are not compared; the serial number, unique ID and check chunks of the source confirm it is the same medium',
    'パーティション表を読めず、取得元の確認チャンクも読めないため、同じ媒体であることを確かめられません':
        'Neither the partition table nor the check chunks of the source can be read, so it cannot be confirmed to be the same medium',
    'BitLocker の鍵を指定して、読めなかったファイルを調べる…':
        'Check unread files with a BitLocker key…',
    '暗号化されていてファイルを特定できなかったパーティションを、回復パスワード・回復キーのファイル・BEK・.fvek で開いて調べ直します。救出のログは変えず、一覧は別の CSV に書きます':
        'Opens the partitions whose files could not be identified because they are encrypted, with a recovery password, a recovery key file, a BEK or an .fvek, and looks again. The rescue logs are not changed; the list goes to a separate CSV',
    'BitLocker の鍵のファイル（なければキャンセル）':
        'BitLocker key files (Cancel if there are none)',
    '鍵のファイル (*.txt *.bek *.BEK *.fvek);;すべてのファイル (*)':
        'Key files (*.txt *.bek *.BEK *.fvek);;All files (*)',
    '回復パスワード（48 桁）またはパスワード（なければ空欄）:':
        'Recovery password (48 digits) or password (leave empty if none):',
    'BitLocker の鍵で、読めなかったファイルを調べています…':
        'Checking unread files with the BitLocker key…',
    'BitLocker の鍵で調べ直しました':
        'Checked again with the BitLocker key',
    '調べられませんでした。\n\n{err}':
        'Could not check.\n\n{err}',
    '鍵の候補: {names}':
        'Key candidates: {names}',
    '一覧（CSV）: {path}':
        'List (CSV): {path}',
    '当たったファイルはありません':
        'No file is hit',
    '── BitLocker の鍵で調べ直した結果 ──':
        '── Result of checking again with the BitLocker key ──',
    '救出したイメージが見つかりません: {files}':
        'The rescued image was not found: {files}',
    'BitLocker で暗号化されています（鍵の指定なし）':
        'Encrypted with BitLocker (no key given)',
    '    BitLocker を {source}で復号して調べました':
        '    Decrypted the BitLocker volume with the {source} and checked it',
    '    うち {size} は BitLocker の管理領域（先頭のヘッダー）で、ファイルのデータではありません':
        '    {size} of it is the BitLocker header at the start, not file data',
    'BitLocker の鍵の候補: {names}':
        'BitLocker key candidates: {names}',
    '保存先（{folder}）が取得元と別のディスクだと確かめられないため、CSV は書いていません。当たったファイル:':
        'The CSV was not written because the folder ({folder}) could not be confirmed to be on a disk other than the source. Files hit:',
}
