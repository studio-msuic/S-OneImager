EN = {
    '対象外/不明': 'not applicable / unknown',
    '有効（ロック解除）': 'on (unlocked)',
    '暗号化中': 'encrypting',
    '復号中': 'decrypting',
    '保護一時停止': 'protection suspended',
    '有効（ロック中）': 'on (locked)',
    '暗号化一時停止': 'encryption suspended',
    '復号一時停止': 'decryption suspended',
    '完全に復号済み': 'fully decrypted',
    '完全に暗号化済み': 'fully encrypted',
    '不明': 'unknown',
    '物理ディスク上のボリューム先頭シグネチャ': 'volume header signature on the physical disk',
    'Shell プロパティ': 'Shell property',
    '不明（管理者権限で再確認してください）': 'Unknown (recheck with administrator rights)',
    'BitLocker なし': 'No BitLocker',
    'BitLocker 暗号化（ロック中）': 'BitLocker encrypted (locked)',
    'BitLocker 暗号化（ロック解除済み：復号済み論理ボリューム取得が可能）':
        'BitLocker encrypted (unlocked: acquisition as a decrypted logical volume is possible)',
    'BitLocker 暗号化（ロック状態不明）': 'BitLocker encrypted (lock state unknown)',
    '回復パスワード': 'recovery password',
    '外部キー・BEK': 'external key / BEK',
    'パスフレーズ': 'passphrase',
    'オフ': 'off',
    'オン': 'on',
    'ロック解除': 'unlocked',
    'ロック中': 'locked',
    'ハードウェア暗号化': 'hardware encryption',
    'OS ボリューム': 'OS volume',
    '固定データボリューム': 'fixed data volume',
    'リムーバブルデータボリューム': 'removable data volume',
    'グループ数が 8 ではありません': 'The number of groups is not 8',
    '6 桁の数字ではないグループがあります': 'A group is not a 6-digit number',
    '11 で割り切れないグループがあります': 'A group is not divisible by 11',
    '範囲（11 × 65535 以下）を超えるグループがあります': 'A group is out of range (must be at most 11 x 65535)',
    'アクセスが拒否されました': 'Access denied',
    'BitLocker の管理機能がありません（Windows の edition が対応していない可能性）':
        'BitLocker management is not available (this Windows edition may not support it)',
    'BitLocker のクラスがありません': 'The BitLocker class is not available',
    'COM エラー': 'COM error',
    '{method} が失敗しました（0x{code:08X}）': '{method} failed (0x{code:08X})',
    'pywin32 を使えません（{why}）': 'pywin32 cannot be used ({why})',
    'WMI の BitLocker 名前空間に接続できません（{why}）': 'Cannot connect to the WMI BitLocker namespace ({why})',
    'PowerShell 経由のためボリューム GUID・永続ボリューム ID・外部キー（BEK）は取得できません':
        'The volume GUID, persistent volume ID and external key (BEK) cannot be obtained via PowerShell',
    '暗号化方式が既知の値ではありません（Get-BitLockerVolume の値: {v}）':
        'The encryption method is not a known value (Get-BitLockerVolume value: {v})',
    '不明（値 {v}）': 'unknown (value {v})',
    '外部キー（BEK）は PowerShell 経由では取得できません': 'The external key (BEK) cannot be obtained via PowerShell',
    'PowerShell を実行できません（{ename}: {err}）': 'Cannot run PowerShell ({ename}: {err})',
    'Get-BitLockerVolume が失敗しました': 'Get-BitLockerVolume failed',
    '（{text}）': ' ({text})',
    'Get-BitLockerVolume の出力を解釈できません（{err}）': 'Cannot parse the output of Get-BitLockerVolume ({err})',
    '{first}；PowerShell でも取得できません（{second}）': '{first}; also cannot be obtained via PowerShell ({second})',
    '(不明なボリューム)': '(unknown volume)',
    '取得した回復パスワードが形式検査に合格しませんでした（{why}）。有効なものとして保存しません':
        'The recovery password obtained did not pass the format check ({why}). It is not saved as a valid one',
    '回復パスワードを取得できませんでした': 'The recovery password could not be obtained',
    'BitLocker の状態を取得できませんでした': 'The BitLocker state could not be obtained',
    '管理者権限がありません': 'Administrator rights are not available',
    'BitLocker の管理対象として列挙されませんでした': 'Not listed as a BitLocker-managed volume',
    '{app} BitLocker 回復キー記録': '{app} BitLocker Recovery Key Record',
    '【取扱注意】このファイルには BitLocker の回復パスワードが含まれます。':
        '[CONFIDENTIAL] This file contains BitLocker recovery passwords.',
    '証拠イメージとは別に管理し、第三者に渡さないでください。通常のログ（.log.txt / .log.json）には記録しません。':
        'Keep it separate from the evidence image and do not give it to third parties. It is not recorded in the normal logs (.log.txt / .log.json).',
    '証拠名': 'Description',
    'コンピューター名: {v}': 'Computer name: {v}',
    '取得日時: {v}': 'Captured at: {v}',
    '取得方法: {v}': 'Capture method: {v}',
    '[ボリューム {i}] {name}': '[Volume {i}] {name}',
    '  ドライブ/マウント: {v}': '  Drive/mount       : {v}',
    '(なし)': '(none)',
    '  ボリュームGUID   : {v}': '  Volume GUID       : {v}',
    '  状態             : {v}': '  Status            : {v}',
    '確認できません（{reason}）': 'cannot be confirmed ({reason})',
    'BitLocker の対象ではありません': 'not a BitLocker volume',
    '（{pct}%）': ' ({pct}%)',
    '  種別             : {v}': '  Type              : {v}',
    '  保護             : {prot} / ロック: {lock}': '  Protection        : {prot} / lock: {lock}',
    '  変換状態         : {v}{pct}': '  Conversion status : {v}{pct}',
    '  暗号化方式       : {v}': '  Encryption method : {v}',
    '  キープロテクター : {n} 件': '  Key protectors    : {n}',
    '    - {id}  種別: {type}': '    - {id}  type: {type}',
    '  名称: {name}': '  name: {name}',
    '        回復キー ID    : {id}（回復画面には先頭 8 桁が表示されます）':
        '        Recovery key ID  : {id} (the recovery screen shows the first 8 digits)',
    '        回復パスワード : {v}': '        Recovery password: {v}',
    '取得できませんでした': 'could not be obtained',
    '        BEK ファイル   : {v}': '        BEK file         : {v}',
    '  注意: {v}': '  Notice: {v}',
    'BEK ファイルを作成できません: {err}': 'Cannot create the BEK file: {err}',
    '{volume}: BEK ファイルを作成できません（{err}）': '{volume}: cannot create the BEK file ({err})',
    '回復キーの保存ファイルを作成できません: {err}': 'Cannot create the recovery key file: {err}',
    '{volume}: BitLocker の状態を確認できません（{reason}）':
        '{volume}: the BitLocker state cannot be confirmed ({reason})',
    '{volume}: ロックされているため回復キーを取得できません':
        '{volume}: the recovery key cannot be obtained because the volume is locked',
    '{volume}: 回復パスワード {id} を取得できませんでした（{reason}）':
        '{volume}: the recovery password {id} could not be obtained ({reason})',
    '理由不明': 'reason unknown',
    '{volume}: 外部キー {id} の BEK ファイルを保存できませんでした':
        '{volume}: the BEK file of the external key {id} could not be saved',
    'BitLocker の回復キーを取得します（読み取りのみ。保護・変換・ロックの状態は変更しません）':
        'Capturing BitLocker recovery keys (read only; the protection, conversion and lock states are not changed)',
    '回復キーを別ファイルに保存: {file}（SHA-256: {sha}）': 'Recovery key saved to a separate file: {file} (SHA-256: {sha})',
    '外部キー（BEK）を別ファイルに保存: {file}（SHA-256: {sha}）':
        'External key (BEK) saved to a separate file: {file} (SHA-256: {sha})',
    'BitLocker の状態を確認できません（{reason}）': 'The BitLocker state cannot be confirmed ({reason})',
    'BitLocker で保護されたボリュームは見つかりませんでした（回復キーのファイルは作成しません）':
        'No BitLocker-protected volume was found (no recovery key file is created)',
    'BitLocker {volume}: 保護 {prot} / {lock} / {conv} / 回復パスワード 取得済み':
        'BitLocker {volume}: protection {prot} / {lock} / {conv} / recovery password obtained',
    'BitLocker {volume}: 保護 {prot} / {lock} / {conv} / 回復パスワード 取得なし':
        'BitLocker {volume}: protection {prot} / {lock} / {conv} / recovery password not obtained',
    '[BitLocker 回復キー]': '[BitLocker recovery keys]',
    '  取得日時       : {v}': '  Captured at    : {v}',
    '  取得方法       : {method}（管理者権限: あり）': '  Capture method : {method} (administrator rights: yes)',
    '  取得方法       : {method}（管理者権限: なし）': '  Capture method : {method} (administrator rights: no)',
    '  回復キーを別ファイルに保存: {file}（SHA-256: {sha}）':
        '  Recovery key saved to a separate file: {file} (SHA-256: {sha})',
    '  外部キー（BEK）を別ファイルに保存: {file}（SHA-256: {sha}）':
        '  External key (BEK) saved to a separate file: {file} (SHA-256: {sha})',
    '  回復キーのファイル: 作成なし': '  Recovery key file: not created',
    '  ボリューム {volume}  GUID={guid}': '  Volume {volume}  GUID={guid}',
    '    状態: 確認できません（{reason}）': '    Status: cannot be confirmed ({reason})',
    '    状態: BitLocker の対象ではありません': '    Status: not a BitLocker volume',
    '    保護 {prot} / {lock} / {conv}{pct} / {method} / {vtype}  PersistentVolumeID={pvid}':
        '    Protection {prot} / {lock} / {conv}{pct} / {method} / {vtype}  PersistentVolumeID={pvid}',
    '  回復パスワード: 取得済み': '  Recovery password: obtained',
    '  回復パスワード: 取得なし': '  Recovery password: not obtained',
    '  BEK: 保存済み': '  BEK: saved',
    '  BEK: 保存なし': '  BEK: not saved',
    '    プロテクター {id}  {type}{extra}': '    Protector {id}  {type}{extra}',
    '    注意: {v}': '    Notice: {v}',
    '  取得できなかった項目: {v}': '  Items that could not be obtained: {v}',
    '  備考: {v}': '  Notes: {v}',
    'ロックされているため、中身は取得できません（物理イメージは暗号化されたままになります）。回復パスワードを別途入手してください':
        'The volume is locked, so its contents cannot be acquired (the physical image will remain encrypted). Obtain the recovery password separately',
    '暗号化（または復号）の途中です（進捗 {pct}）。物理イメージには暗号化された部分と、されていない部分が混在します':
        'Encryption (or decryption) is in progress (progress {pct}). The physical image will contain a mix of encrypted and unencrypted parts',
    '回復パスワードが設定されていないため取得できません。この PC の外では復号できない可能性があります':
        'No recovery password is set, so it cannot be obtained. The volume may not be decryptable outside this PC',
    'BitLocker の状態を確認できません（{reason}）。管理者として起動して確認してください':
        'The BitLocker state cannot be confirmed ({reason}). Run as administrator and check again',
    '保護がオフです（一時停止、または有効化待ち）。暗号化キーが保護されていない状態です':
        'Protection is off (suspended, or waiting to be enabled). The encryption key is not protected',
    '暗号化されていますが、保護がオフ（一時停止、または有効化待ち）で回復パスワードがありません（コマンドで回復キーを表示しても出ません）。ディスク全体のイメージは暗号化されたままです。保護オフの間は鍵が保護されずにディスク上にあるため、イメージから復号できる見込みがありますが、確実に中身を残すため復号済みボリュームも取得します':
        'The volume is encrypted, but protection is off (suspended, or waiting to be enabled) and there is no recovery password (showing the recovery key with a command shows nothing). The whole-disk image stays encrypted. While protection is off the key sits unprotected on the disk, so the image can likely be decrypted, but the decrypted volume is also acquired to keep the contents for certain',
    'ディスク全体＋復号済みボリューム': 'Whole disk + decrypted volumes',
    '復号済みボリュームのみ（ボリューム単位のセクタ取得）': 'Decrypted volumes only (sector acquisition per volume)',
    'ディスク全体のみ（暗号化されたまま）': 'Whole disk only (left encrypted)',
    'B ではパーティション表やディスクの先頭・末尾の領域はイメージに含まれません（ディスク構成はログに記録します）':
        'With B, the partition table and the areas at the start and end of the disk are not included in the image (the disk layout is recorded in the log)',
    '空き容量のため B を選択': 'B selected because of insufficient free space',
    '目安：媒体種別の一般的な速度から計算': 'estimate based on typical speeds for the media type',
    'NAS・不明': 'NAS / unknown',
    '保護: {prot} / {lock} / {conv} / 暗号化方式: {method} / プロテクター: {protectors}':
        'Protection: {prot} / {lock} / {conv} / encryption method: {method} / protectors: {protectors}',
    'ボリューム: {name}  {guid}': 'Volume: {name}  {guid}',
    '確認できなかったボリューム: {name}  {guid}': 'Volume that could not be checked: {name}  {guid}',
    'この PC のボリューム': 'Volumes of this PC',
    '状態確認': 'State check',
    'BitLocker 暗号化（Windows による復号済みの論理ボリュームとして取得）':
        'BitLocker encrypted (acquired as a logical volume decrypted by Windows)',
    '約 {h} 時間 {m} 分': 'about {h} h {m} min',
    '約 {m} 分': 'about {m} min',
    '{duration}（{note}）': '{duration} ({note})',
    '想定サイズ {size}（無圧縮） ／ {time}': 'Estimated size {size} (uncompressed) / {time}',
    '判定不能（{reason}）': 'cannot be determined ({reason})',
    'レジストリを読めません': 'cannot read the registry',
    '有効（効いているかは機器ごとに「書き込み」欄で確認してください）':
        'enabled (check the "Write" column for each device to see whether it takes effect)',
    '有効（取得元は USB 接続ではないため対象外）': 'enabled (does not apply: the source is not connected over USB)',
    '有効ですが、取得元は書き込み可のままです（「USBライトブロッカー」タブの一覧でその機器を選び、「選んだ機器を読み取り専用にする」を押してください）':
        'enabled, but the source is still writable (select the device in the list on the "USB Write Blocker" tab and press '
        '"Make the selected device read-only")',
    '有効（新しく接続したディスクはオフライン・読み取り専用。機器ごとに「書き込み」欄で確認してください）':
        'enabled (newly connected disks come up offline and read-only; check the "Write" column for each device)',
    '有効（取得元は書き込み禁止になっています）': 'enabled (the source is write-protected)',
    '有効（取得元の書き込み可否は不明）': 'enabled (whether the source is writable is unknown)',
    '書き込み防止': 'Write protection',
    'USB ライトブロッカー': 'USB write blocker',
    '取得元は読み取り専用ハンドルで開くため、取得は続けられます。Windows による書き込みは防げません。':
        'The source is opened with a read-only handle, so the acquisition can continue. Writes by Windows are not prevented.',
    '状態を読めません': 'cannot read the state',
    '有効（新しいボリュームを Windows が自動でマウントする）': 'enabled (Windows mounts new volumes automatically)',
    '無効（新しいボリュームを自動でマウントしない）': 'disabled (new volumes are not mounted automatically)',
    '無効。ただし取得元はリムーバブル媒体（USB メモリ等）のため、Windows はこの設定にかかわらずマウントする':
        'disabled; however, the source is removable media (a USB flash drive, etc.), so Windows mounts it regardless of this setting',
    'モデル名または容量を取得できません': 'The model name or capacity cannot be obtained',
    'シリアル番号・デバイス固有識別情報のいずれも取得できません':
        'Neither the serial number nor the device unique identification information can be obtained',
    '{name}: 選択時={a!r} / 現在={b!r}': '{name}: at selection={a!r} / now={b!r}',
    'ディスク番号: 選択時={a} / 現在={b}': 'Disk number: at selection={a} / now={b}',
    'PhysicalDrive{n} を開けません: {err}': 'Cannot open PhysicalDrive{n}: {err}',
    '同一と思われる媒体が PhysicalDrive{n} に移動しています。再選択してください。':
        'The media that appears to be the same has moved to PhysicalDrive{n}. Select it again.',
    'ハンドルのデバイス番号取得失敗: {err}': 'Failed to get the device number of the handle: {err}',
    'ボリュームを開けません: {err}': 'Cannot open the volume: {err}',
    '未使用エントリ': 'Unused entry',
    'EFI システム': 'EFI System',
    'Microsoft 予約 (MSR)': 'Microsoft Reserved (MSR)',
    '基本データ': 'Basic data',
    '回復 (Windows RE)': 'Recovery (Windows RE)',
    'LDM メタデータ（ダイナミックディスク）': 'LDM metadata (dynamic disk)',
    'LDM データ（ダイナミックディスク）': 'LDM data (dynamic disk)',
    '記憶域スペース': 'Storage Spaces',
    'Linux ファイルシステム': 'Linux filesystem',
    'Linux スワップ': 'Linux swap',
    'Linux 拡張ブート': 'Linux extended boot',
    'Linux x86-64 ルート': 'Linux x86-64 root',
    'BIOS ブート': 'BIOS boot',
    'Apple ブート（リカバリ）': 'Apple boot (recovery)',
    'FreeBSD データ': 'FreeBSD data',
    '未使用': 'Unused',
    'FAT16 (32MB未満)': 'FAT16 (under 32MB)',
    '拡張パーティション (CHS)': 'Extended partition (CHS)',
    '拡張パーティション (LBA)': 'Extended partition (LBA)',
    '隠し NTFS / exFAT': 'Hidden NTFS / exFAT',
    '隠し FAT32': 'Hidden FAT32',
    'ダイナミックディスク (LDM)': 'Dynamic disk (LDM)',
    '休止状態': 'Hibernation',
    'Linux 拡張パーティション': 'Linux extended partition',
    'Apple ブート': 'Apple boot',
    'Dell ユーティリティ': 'Dell utility',
    'GPT 保護パーティション': 'GPT protective partition',
    '不明 ({guid})': 'unknown ({guid})',
    '不明 (0x{b:02X})': 'unknown (0x{b:02X})',
    'HDD(回転式)': 'HDD (rotational)',
    'SSD/非回転': 'SSD / non-rotational',
    '(モデル不明)': '(model unknown)',
    '(ドライブレターなし)': '(no drive letter)',
    '不明FS': 'unknown FS',
    'デバイス記述子': 'device descriptor',
    'ジオメトリ': 'geometry',
    'セクタアライメント': 'sector alignment',
    'アダプタ記述子': 'adapter descriptor',
    'パーティションレイアウト': 'partition layout',
    'RAID論理ディスク（OSから見える論理ディスク）。構成物理ディスクの個別取得ではありません。':
        'RAID logical disk (the logical disk as seen by the OS). This is not an acquisition of the individual member physical disks.',
    'Storage Spaces 仮想ディスク。構成する物理ディスク全体の取得ではありません。':
        'Storage Spaces virtual disk. This is not an acquisition of the physical disks that make it up.',
    '仮想ディスク（VHD等）。実体ファイルの所在ディスクは別途確認が必要です。':
        'Virtual disk (VHD etc.). The disk that holds the backing file must be checked separately.',
    'ネットワーク/SAN 経由のディスク。実媒体はこのPCの外にあります。':
        'Disk accessed over a network/SAN. The actual media is outside this PC.',
    'ダイナミックディスク（LDM）。ボリュームが複数ディスクにまたがる可能性があります。': 'Dynamic disk (LDM). Volumes may span multiple disks.',
    'Storage Spaces プールの構成ディスク。': 'A member disk of a Storage Spaces pool.',
    'ボリューム情報: {err}': 'Volume information: {err}',
    'ディスクエクステント: {err}': 'Disk extents: {err}',
    '複数物理ディスク構成（PhysicalDrive {nums}）': 'Multiple physical disk configuration (PhysicalDrive {nums})',
    '管理者権限が必要です（ディスクを直接読み取るため）': 'Administrator rights are required (to read the disk directly)',
    'BitLocker で暗号化されているため表示できません': 'Cannot be displayed because it is encrypted with BitLocker',
    'BitLocker でロックされているため表示できません（ロック解除後に表示できます）':
        'Cannot be displayed because it is locked by BitLocker (it can be displayed after unlocking)',
    '（BitLocker・Windows が復号した内容）': '(BitLocker: content decrypted by Windows)',
    'ファイルシステムを認識できません（未対応・未フォーマット・または破損）':
        'The file system is not recognized (unsupported, unformatted, or damaged)',
    '読み取りを終了しました': 'Reading has ended',
    'ディスクを読み取れません（オフセット {off:,}）: {err}': 'Cannot read the disk (offset {off:,}): {err}',
    'ファイルを開けません: {err}': 'Cannot open the file: {err}',
    'ディスクを開けません: {err}': 'Cannot open the disk: {err}',
    'ディスク全体': 'Whole disk',
    'パーティション {n}': 'Partition {n}',
    'FS不明': 'FS unknown',
    '（{type}）': '({type})',
    '一覧を読み取れません: {err}': 'Cannot read the listing: {err}',
    'ファイルを読み取れません: {err}': 'Cannot read the file: {err}',
    # device/vss.py
    '標準のバックアップ用': 'standard backup',
    '永続的なシャドウコピー': 'persistent shadow copy',
    'ライターが関与した読み取り専用のシャドウコピー（システムの復元ポイントで一般的）':
        'read-only shadow copy created with writer involvement (common for System Restore points)',
    '非永続のシャドウコピー（ファイル共有のバックアップ用）': 'non-persistent shadow copy (file share backup)',
    'NAS ボリュームの永続的なシャドウコピー': 'persistent shadow copy of a NAS volume',
    '共有フォルダー（以前のバージョン）用の読み取り専用シャドウコピー':
        'read-only shadow copy for Shared Folders (Previous Versions)',
    '再起動しても残る': 'kept across restarts',
    '自動回復が無効': 'auto-recovery disabled',
    'クライアントから参照できる': 'accessible to clients',
    '作成したプログラムが終了しても自動削除されない': 'not deleted automatically when the creating program ends',
    'ライターが関与していない': 'no writers were involved',
    '別の PC へ移送する前提': 'intended to be transported to another computer',
    '公開されていない': 'not exposed',
    'トランザクションなし': 'not transacted',
    'ハードウェアプロバイダー': 'hardware provider',
    '差分（コピーオンライト）方式': 'differential (copy-on-write)',
    'ミラー分割方式': 'mirror split (plex)',
    'この PC にインポートされた': 'imported onto this computer',
    'ローカルに公開されている': 'exposed locally',
    'リモートに公開されている': 'exposed remotely',
    'ライターによる自動回復が必要': 'writers must auto-recover',
    'ロールバック時に自動回復が必要': 'auto-recovery needed on rollback',
    'システム予約': 'reserved for system use',
    'TxF の回復が必要': 'TxF recovery required',
    'VSS の情報はありません（シャドウコピーなし）': 'No VSS information (no shadow copies)',
    'VSS の設定はありますが、シャドウコピーはありません': 'VSS is set up, but there are no shadow copies',
    '対象外（VSS は NTFS のみ）': 'Not applicable (VSS is NTFS only)',
    'VSS の情報を解析できません（破損または未対応の形式）': 'Cannot parse the VSS information (damaged or unsupported format)',
    'ストアの情報の位置が範囲外です': 'The store information is outside the volume',
    'ストアの情報を読み取れません': 'Cannot read the store information',
    'シャドウコピー {n} 個': '{n} shadow copies',
    '作成時刻（この PC の時刻帯）': 'Creation time (this PC\'s time zone)',
    '作成時刻（UTC）': 'Creation time (UTC)',
    'シャドウ コピー ID': 'Shadow copy ID',
    'シャドウ コピー セット ID': 'Shadow copy set ID',
    '種類（値）': 'Type (value)',
    '属性（値）': 'Attributes (value)',
    '元のコンピューター': 'Originating machine',
    'サービス コンピューター': 'Service machine',
    'ストア ID': 'Store ID',
    'VSS ヘッダー: バージョン {ver}　差分領域の最大サイズ {max}': 'VSS header: version {ver}  maximum diff area size {max}',
    '無制限': 'unbounded',
    'ボリューム ID {vid}\u3000差分領域のボリューム ID {sid}': 'Volume ID {vid}  diff area volume ID {sid}',
    '差分領域は別のボリュームにあります': 'The diff area is on another volume',
    '作成時刻': 'Creation time',
    '暗号化パーティションあり: {parts}（ボリュームが見えないため、各パーティション先頭の BitLocker の印で判定。暗号化セクタをそのまま取得し、復号・解除は行いません）':
        'Encrypted partitions: {parts} (Windows shows no volume of this disk, so judged by the BitLocker signature at the '
        'start of each partition. The encrypted sectors are acquired as they are; nothing is decrypted or unlocked)',
    '暗号化パーティションあり: {parts}': 'Encrypted partitions: {parts}',
    # USB device of a disk
    '（機器がシリアルを報告しないため、Windows が接続位置から付けた値）':
        ' (the device reports no serial number; Windows derived this value from the connection position)',
    'USB 機器のインスタンスID': 'USB device instance ID',
    'USB シリアル（Windows の記録）': 'USB serial (as recorded by Windows)',
    'USB 機器の名前（機器が報告）': 'USB device name (reported by the device)',
    'USB 接続位置': 'USB connection position',
    'USB ドライバ': 'USB driver',
    '\nUSB 機器のインスタンスID: {id}': '\nUSB device instance ID: {id}',
    # SMART / NVMe health / TRIM
    '予備領域がしきい値を下回っています': 'available spare is below the threshold',
    '温度がしきい値を超えています': 'temperature is above the threshold',
    '信頼性が低下しています（媒体エラー等）': 'reliability is degraded (media errors etc.)',
    '読み取り専用モードになっています': 'the device is in read-only mode',
    '揮発性メモリのバックアップが失敗しています': 'volatile memory backup has failed',
    '永続メモリ領域が読み取り専用です': 'the persistent memory region is read-only',
    '読み取りエラー率': 'Read error rate',
    'スピンアップ時間': 'Spin-up time',
    '起動・停止回数': 'Start/stop count',
    '代替処理済みセクタ数': 'Reallocated sectors',
    'シークエラー率': 'Seek error rate',
    '通電時間': 'Power-on time',
    'スピンアップ再試行回数': 'Spin retry count',
    '電源投入回数': 'Power cycles',
    'ウェアレベリング回数': 'Wear leveling count',
    'SATA ダウンシフト回数': 'SATA downshift count',
    'エンドツーエンドエラー': 'End-to-end errors',
    '訂正不能エラー数（報告）': 'Reported uncorrectable errors',
    'コマンドタイムアウト': 'Command timeouts',
    '温度（気流）': 'Airflow temperature',
    '電源断による退避回数': 'Power-off retract count',
    'ロード・アンロード回数': 'Load/unload cycles',
    '温度': 'Temperature',
    '代替処理発生回数': 'Reallocation events',
    '代替処理保留中のセクタ数': 'Pending sectors (awaiting reallocation)',
    'オフラインで訂正不能なセクタ数': 'Offline uncorrectable sectors',
    'UltraDMA CRC エラー数': 'UltraDMA CRC errors',
    'SSD 寿命残り': 'SSD life left',
    'メディア消耗指標': 'Media wearout indicator',
    '総書き込み量': 'Total data written',
    '総読み込み量': 'Total data read',
    '重大警告': 'Critical warning',
    '予備領域の残り': 'Available spare',
    '{v} %（しきい値 {t} %）': '{v} % (threshold {t} %)',
    '寿命の使用率': 'Percentage of life used',
    '媒体・データ整合性エラー': 'Media and data integrity errors',
    '{h} 時間': '{h} hours',
    '不正な電源断': 'Unsafe shutdowns',
    'エラーログ件数': 'Error log entries',
    'ベンダー固有': 'Vendor specific',
    '最高温度': 'Maximum temperature',
    '訂正不能な読み取りエラー': 'Uncorrected read errors',
    '読み取りエラー（合計）': 'Read errors (total)',
    '訂正済みの読み取りエラー': 'Corrected read errors',
    '訂正不能な書き込みエラー': 'Uncorrected write errors',
    '書き込みエラー（合計）': 'Write errors (total)',
    '最大読み取り遅延': 'Maximum read latency',
    '異常の兆候はありません': 'No signs of trouble',
    '注意が必要な値があります': 'Some values need attention',
    '故障の兆候があります。読める範囲を先に取得してください':
        'There are signs of failure. Acquire the readable areas first',
    'ゼロが返る': 'returns zeros',
    'FFh が返る': 'returns FFh',
    '不明（媒体が報告しない）': 'unknown (not reported by the device)',
    '（解放された領域を読むと{what}）': ' (reading a released area {what})',
    '  TRIM           : {v}': '  TRIM           : {v}',
    '  解放領域の読出し: {v}': '  Released area read: {v}',
    '  ATA IDENTIFY   : TRIM 対応 {trim} / DRAT {drat} / RZAT {rzat}':
        '  ATA IDENTIFY   : TRIM supported {trim} / DRAT {drat} / RZAT {rzat}',
    '  論理ブロックプロビジョニング: シン {thin} / ReadZeros {rz} / 最大 UNMAP {n} ブロック':
        '  Logical block provisioning: thin {thin} / ReadZeros {rz} / max UNMAP {n} blocks',
    '  OS の TRIM 通知({fs}): {v}': '  OS TRIM notification ({fs}): {v}',
    '有効': 'Enabled',
    '無効または非対応': 'Disabled or not supported',
    '  注記           : TRIM が有効な SSD では、削除済みデータが取得前に媒体内部で消去されていることがあります。'
    'その領域はイメージ上ゼロ等になります。':
        '  Note           : On an SSD with TRIM enabled, deleted data may already have been erased inside the device '
        'before acquisition. Such areas appear as zeros (or similar) in the image.',
    '  取得できなかった情報: {v}': '  Information that could not be obtained: {v}',
    'TRIM 情報: {e}': 'TRIM information: {e}',
    'この種類のディスクには SMART 情報がありません': 'This kind of disk has no SMART information',
    '接続方式 {bus} は SMART の対象外です': 'Bus type {bus} does not provide SMART',
    'NVMe Health 情報（IOCTL_STORAGE_QUERY_PROPERTY・照会用ハンドル）':
        'NVMe health information (IOCTL_STORAGE_QUERY_PROPERTY, query-only handle)',
    'NVMe Health 情報: {e}': 'NVMe health information: {e}',
    'WMI MSStorageDriver_FailurePredictStatus: 該当なし': 'WMI MSStorageDriver_FailurePredictStatus: no matching entry',
    '故障予測': 'Failure prediction',
    '故障の予兆あり': 'failure predicted',
    '予兆なし': 'no failure predicted',
    'WMI MSStorageDriver_FailurePredict*: {e}': 'WMI MSStorageDriver_FailurePredict*: {e}',
    'WMI MSFT_StorageReliabilityCounter: 該当なし': 'WMI MSFT_StorageReliabilityCounter: no matching entry',
    'WMI MSFT_StorageReliabilityCounter: {e}': 'WMI MSFT_StorageReliabilityCounter: {e}',
    'WMI MSFT_StorageReliabilityCounter: 有効な値なし（温度・通電時間・エラー数が空）':
        'WMI MSFT_StorageReliabilityCounter: no usable values (temperature, power-on time and error counts are empty)',
    '管理者として起動すると表示されます': 'Shown when started as administrator',
    'この接続では SMART 情報を取得できません': 'SMART information cannot be read over this connection',
    'SMART 情報の読み取りが {sec} 秒以内に終わりませんでした': 'Reading SMART information did not finish within {sec} seconds',
    'タイムアウト（{sec} 秒）': 'timed out ({sec} seconds)',
    'SMART: PhysicalDrive{disk} {summary}': 'SMART: PhysicalDrive{disk} {summary}',
    '［注意］': '[Caution] ',
    '［要注意］': '[Warning] ',
    '[SMART]': '[SMART]',
    '  対象           : PhysicalDrive{disk}（{bus}）': '  Target         : PhysicalDrive{disk} ({bus})',
    '  判定           : {summary}': '  Assessment     : {summary}',
    '  読み取り日時   : {v}': '  Read at        : {v}',
    '  取得方法       : {v}': '  Method         : {v}',
    'SMART 情報を読み取っています': 'Reading SMART information',
    'SMART 情報を読み取っています…': 'Reading SMART information…',
    'SMART: {summary}': 'SMART: {summary}',
    'SMART 属性 {n} 項目（全項目は取得ログに記録します）': '{n} SMART attributes (all of them are recorded in the acquisition log)',
    '無効（Windows の標準どおり）':
        'Off (Windows default)',
    '有効（USB メモリなどのリムーバブル媒体を Windows が開かず、ドライブ文字も付けない。接続し直した機器から効く）':
        'On (Windows does not open removable media such as USB flash drives and gives them no drive letter; applies to devices connected after it was turned on)',
    '記録なし':
        'No record',
    'この PC の Windows の記録（「ドライブの最適化」によるトリムの再実行。イベントログ Application の Defrag イベント 258）。ほかの PC で使っていたディスクの記録は、そのディスク内の Windows にあります。':
        'Records of this PC\'s Windows (retrim by "Optimize Drives"; Defrag event 258 in the Application event log). The records for a disk used in another PC are in the Windows on that disk.',
    '有効（ファイルを削除するたびに TRIM を送る。この送信は記録されない）':
        'On (TRIM is sent each time files are deleted; this is not logged)',
    '確認できません（{err}）':
        'Cannot be checked ({err})',
    '{n} 個':
        '{n}',
    '対象外（複数ディスク）':
        'N/A (spans disks)',
    'ロック中（確認不可）':
        'Locked (cannot check)',
    '要管理者権限':
        'Needs administrator',
    '{m} 分 {s} 秒': '{m} min {s} s',
    '{s} 秒': '{s} s',
    '値なし（Windows の既定値で動作）': 'Not set (Windows uses its default)',
    '{n} 秒（応答しない 1 か所で最大 約 {total}）': '{n} s (up to about {total} at one unresponsive spot)',
    '　本ツールで変更済み（変更前: {before}）': '   changed by this tool (before: {before})',
    '待ち時間は {lo}〜{hi} 秒で指定してください': 'Specify a timeout of {lo} to {hi} seconds',
    '値なし': 'not set',
    '{n} 秒': '{n} s',
    'クリアキー（保護オフ）':
        'clear key (protection off)',
    'パスワード':
        'password',
    '外部キー（BEK）':
        'external key (BEK)',
    'メモリイメージ':
        'memory image',
    '確認済み':
        'verified',
    '一致しない':
        'does not match',
    '鍵が見つからない':
        'key not found',
    '読み取れない':
        'cannot be read',
    '未対応の暗号化方式':
        'unsupported encryption method',
    'BitLocker {volume}: ディスクを開く鍵（FVEK）{status}{src}{detail}{saved}{err}':
        'BitLocker {volume}: volume encryption key (FVEK) {status}{src}{detail}{saved}{err}',
    '（ブートセクタ {boot} / 比較 {m}/{n} セクタ一致・暗号化されていない {s} セクタは除外）':
        ' (boot sector {boot} / {m} of {n} compared sectors match, {s} unencrypted sectors left out)',
    '（読み取れない {n} か所は除外）': ' ({n} unreadable places left out)',
    '、鍵の出どころ: {v}':
        ', key from: {v}',
    '、保存: {file}':
        ', saved: {file}',
    '（{err}）':
        ' ({err})',
    '[BitLocker ディスクを開く鍵（FVEK）の照合]':
        '[BitLocker volume encryption key (FVEK) check]',
    '    SHA-256: {sha}（dislocker の -k に渡せる形式）':
        '    SHA-256: {sha} (the format dislocker -k accepts)',
    '    試した鍵: {src} → {res}':
        '    key tried: {src} -> {res}',
    'ボリュームが複数の領域にまたがっています（{n} 個）':
        'The volume spans several extents ({n})',
    '開けた':
        'opened',
    '開けない（{err}）':
        'did not open ({err})',
    'ディスクを開く鍵（FVEK）の照合で例外: {err}':
        'Exception while checking the volume encryption key (FVEK): {err}',
    '回復パスワードが設定されていません。ディスクを開く鍵（FVEK）はメモリの保全から探します（「ディスクの取得の前にメモリも保全する」がオンのとき）。暗号化を専用回路で処理する新しい PC（ハードウェアアクセラレーション対応の BitLocker）では、鍵がメモリから見つからないことがあります':
        'No recovery password is set. The volume encryption key (FVEK) is searched for in the memory capture (when "Also capture memory before the disk" is on). '
        'On newer PCs that encrypt with a dedicated circuit (hardware-accelerated BitLocker), the key may not be found in memory',
    'BitLocker で暗号化されています。「鍵を指定…」で回復パスワード・パスワード・.fvek・BEK・回復キーのファイル（.bitlocker.txt）を指定すると表示できます':
        'Encrypted with BitLocker. Use "Specify keys..." to give a recovery password, password, .fvek, BEK or recovery key file (.bitlocker.txt) to show it',
    '.fvek ファイル':
        '.fvek file',
    '（BitLocker・{source}で復号）':
        '(BitLocker, decrypted with {source})',
    '未対応の暗号化方式です（{method}）':
        'Unsupported encryption method ({method})',
    'BitLocker（{where}）':
        'BitLocker ({where})',
    'ボリューム全体':
        'whole volume',
    '（{method}）':
        ' ({method})',
    '読み取りが途中で終わりました（オフセット {off:,}）':
        'The read ended early (offset {off:,})',
    'BitLocker の管理情報を読めません（{err}）':
        'Cannot read the BitLocker metadata ({err})',
    '指定した鍵では開けませんでした（このボリュームの保護: {prot}）':
        'The given keys did not open it (protectors of this volume: {prot})',
    '鍵がありません（このボリュームの保護: {prot}）':
        'No key (protectors of this volume: {prot})',
    '{source}で復号して表示します':
        'Decrypted with the {source} and shown',
    '{name}: 鍵のファイルとしては大きすぎるため読みません':
        '{name}: too large for a key file, not read',
    '{name}: 読めません（{err}）':
        '{name}: cannot be read ({err})',
    '{name}: .fvek の形式ではありません':
        '{name}: not in .fvek format',
    '{name}: 回復パスワード（6 桁×8）が見つかりません':
        '{name}: no recovery password (8 groups of 6 digits) found',
    '{name}: {status}':
        '{name}: {status}',
    'SKIPPED（検証を止めた）':
        'SKIPPED (verification stopped)',
    'イメージが見つかりません':
        'Image not found',
    '{name}（{label}）':
        '{name} ({label})',
    '照合したハッシュ':
        'Hashes compared',
    '所要時間（秒）':
        'Time (s)',
    '検証ログ':
        'Verification log',
    'S-Imager 一括検証':
        'S-Imager batch verification',
    '開始: {v}':
        'Started: {v}',
    '終了: {v}':
        'Finished: {v}',
    '件数: {n}（{detail}）':
        'Images: {n} ({detail})',
    '    取得ログ: {v}':
        '    Acquisition log: {v}',
    '    検証ログ: {v}':
        '    Verification log: {v}',
    'メモリ':
        'memory',
    '一括検証の一覧を書けません: {err}':
        'Cannot write the batch verification summary: {err}',
    '[BitLocker ボリュームの取り方]':
        '[How the BitLocker volumes are taken]',
    '  設定           : {title}':
        '  Setting        : {title}',
    '  ディスク全体のイメージは作成していません（[BitLocker ボリュームの取り方] と [取得部分] を参照）':
        '  No image of the whole disk was made (see [How the BitLocker volumes are taken] and [Acquisition parts])',
    '  対象           : {volume}（{suffix}）  {size}  位置 {offset}  長さ {length}':
        '  Volume         : {volume} ({suffix})  {size}  offset {offset}  length {length}',
    '[{name} の取得] 結果: {status}':
        '[Acquisition of {name}] Result: {status}',
    '  範囲           : ディスクの {offset} バイト目から {length} バイト（読み取りエラーの位置は、この範囲の先頭からの位置）':
        '  Range          : {length} bytes from byte {offset} of the disk (read error offsets are counted from the start of this range)',
    '暗号化（または復号）の途中です（進捗 {pct}）。ディスクの取得では、このボリュームを Windows が復号した状態で取得します':
        'Encryption (or decryption) is in progress ({pct} done). When the disk is acquired, this volume is taken decrypted by Windows',
    '回復パスワードが設定されていません。ディスクの取得では、メモリから鍵を探し、見つからないときはこのボリュームを Windows が復号した状態で取得します':
        'No recovery password is set. When the disk is acquired, the key is searched for in the memory; if it is not found, this volume is taken decrypted by Windows',
    '回復パスワードが設定されていません。ディスクの取得では、ディスクを開く鍵を確かめられないとき、このボリュームを Windows が復号した状態で取得します':
        'No recovery password is set. When the disk is acquired and the key that opens the disk cannot be confirmed, this volume is taken decrypted by Windows',
    '暗号化されていますが、保護がオフ（一時停止、または有効化待ち）で回復パスワードがありません（コマンドで回復キーを表示しても出ません）。保護オフの間は鍵が保護されずにディスク上にあるため、ディスクの取得ではその鍵で開けることを確かめ、確かめられないときは Windows が復号した状態で取得します':
        'Encrypted, but protection is off (suspended, or waiting for activation) and there is no recovery password (a command that shows the recovery key shows nothing). While protection is off the key is on the disk unprotected, so the disk acquisition confirms that it opens the volume; if that cannot be confirmed, the volume is taken decrypted by Windows',
    '鍵を確かめられないとき: 復号済みボリューム＋ディスクの残りの部分':
        'When the key cannot be confirmed: decrypted volume + the rest of the disk',
    '鍵を確かめられないとき: 復号済みボリューム＋暗号化されたままのディスク全体':
        'When the key cannot be confirmed: decrypted volume + the whole disk as encrypted',
    '鍵を確かめられないとき: {gb} GB 未満は復号済みボリューム＋暗号化されたままのディスク全体、{gb} GB 以上は復号済みボリューム＋ディスクの残りの部分':
        'When the key cannot be confirmed: under {gb} GB, decrypted volume + the whole disk as encrypted; {gb} GB or more, decrypted volume + the rest of the disk',
    '復号済みボリューム＋ディスクの残りの部分（おすすめ）':
        'Decrypted volume + the rest of the disk (recommended)',
    '復号済みボリューム＋暗号化されたままのディスク全体（時間がかかります）':
        'Decrypted volume + the whole disk as encrypted (takes longer)',
    '容量で切り替え（指定の容量未満は暗号化されたままの部分も取得）':
        'By size (under the set size, the encrypted form is also taken)',
    '容量で切り替え（{gb} GB 未満は暗号化されたままの部分も取得）':
        'By size (under {gb} GB, the encrypted form is also taken)',
    '鍵（回復パスワードなど）で開けることを確かめられたボリュームは、暗号化されたままディスクのイメージに含め、鍵を別ファイルに保存します。鍵を確かめられないボリュームは、どの設定でも Windows が復号した状態で先に取得します。':
        'A volume that a key (such as a recovery password) is confirmed to open is kept encrypted in the disk image, and the key is saved to a separate file. A volume whose key cannot be confirmed is always taken first, decrypted by Windows, whatever the setting. ',
    '暗号化されたままのその部分は鍵がないと開けないため読まず、ディスクの残りの部分を元のまま取得します。':
        'Its encrypted form cannot be opened without the key, so it is not read; the rest of the disk is taken as it is. ',
    'そのあと、暗号化されたままのディスク全体も取得します。':
        'After that, the whole disk is also taken as encrypted. ',
    '復号した状態で取得できなかったときは、暗号化されたままの部分も取得します。':
        'If the decrypted volume cannot be taken, its encrypted form is taken too.',
    '取得する量はディスク 1 台分です。':
        'The amount taken is one disk. ',
    'ディスクを開く鍵を確かめられませんでした（{status}）':
        'The key that opens the disk could not be confirmed ({status})',
    'BitLocker {volume}: {how}\u3000{reason}':
        'BitLocker {volume}: {how}  {reason}',
    '暗号化（復号）の途中のため、ディスク上のデータだけでは中身を開けません':
        'Encryption (decryption) is in progress, so the data on the disk alone cannot open the contents',
    '回復キーを取得しない設定のため、ディスクを開く鍵を確かめていません':
        'Recovery keys are set not to be captured, so the key that opens the disk was not checked',
    '復号済みボリューム＋暗号化のままのディスク':
        'decrypted volume + the disk as encrypted',
    '復号済みボリューム（暗号化のままの部分は読まない）':
        'decrypted volume (its encrypted form is not read)',
    '暗号化のまま（ディスクのイメージに含める）':
        'as encrypted (in the disk image)',
    '。復号した状態で完全には取得できなかったため（{status}）、暗号化されたままの部分も取得します':
        '. The decrypted volume was not taken completely ({status}), so its encrypted form is taken too',
    'ディスク上の位置を 1 か所に決められないボリュームがあるため、ディスク全体を取得します: {vols}':
        'The whole disk is taken because the place on the disk of these volumes is not a single range: {vols}',
    '照合できず':
        'not checked',
    '暗号化されていないため、ディスクのイメージに含めるだけで中身が残ります':
        'Not encrypted, so the disk image keeps the contents',
    'ディスクを開く鍵を確かめました（鍵の出どころ: {src}）':
        'The key that opens the disk was confirmed (key from: {src})',
    '。設定により、暗号化されたままの部分も取得します':
        '. By the setting, its encrypted form is taken too',
    '。{gb} GB 未満のため、暗号化されたままの部分も取得します':
        '. Under {gb} GB, so its encrypted form is taken too',
    '。{gb} GB 以上のため、暗号化されたままの部分は読みません':
        '. {gb} GB or more, so its encrypted form is not read',
    '。暗号化されたままの部分は読みません':
        '. Its encrypted form is not read',
    '物理ディスクの一部（指定した範囲）のセクタ単位取得（BitLocker の復号済みボリュームの部分を除く）':
        'Sector-level acquisition of a part (a set range) of a physical disk (without the BitLocker volumes taken decrypted)',
    'ディスク全体のイメージは作りません。復号して取得したボリュームの部分を除き、ディスクを {n} か所に分けて元のまま取得します':
        'No image of the whole disk is made. Without the volumes taken decrypted, the disk is taken as it is in {n} ranges',
    'BitLocker ボリュームの取り方: {title}':
        'How the BitLocker volumes are taken: {title}',
    '{name}: 中止されたため実行しません':
        '{name}: not run because the acquisition was cancelled',
    '取得する範囲が取得元の中にないか、セクタの境目にありません: {offset} バイト目から {length} バイト':
        'The range to acquire is not inside the source or not on sector boundaries: {length} bytes from byte {offset}',
    'BitLocker ボリュームの取り方':
        'How the BitLocker volumes are taken',
    '対象のボリューム: {vols}':
        'Volumes: {vols}',
    '鍵を確かめられないときの取り方: {mode}（初期設定で変えられます）':
        'When the key cannot be confirmed: {mode} (can be changed in Initial settings)',
    '取得する量: 最大 {size}（無圧縮） ／ {time} ／ 保存先の空き容量: {free} ／ {speed} ／ 時間は取得のみの目安です（検証の時間は含みません）':
        'Amount: up to {size} (uncompressed)  /  {time}  /  Free space at the destination: {free}  /  {speed}  /  The time is an estimate for acquisition only (verification time is not included)',
    '保存先の空き容量が、取得する量より少なくなっています。':
        'The free space at the destination is less than the amount to take.',
    '{name}（{size}）':
        '{name} ({size})',
    '{title}（対象ボリューム: {vols}）':
        '{title} (volumes: {vols})',
    'BitLocker の取り方: {plan}\n':
        'BitLocker: {plan}\n',
    'BitLocker の鍵を確かめられないとき（物理ディスクの取得）':
        'When the BitLocker key cannot be confirmed (physical disk acquisition)',
    '取り方':
        'How to take it',
    '容量で切り替えるときの境目':
        'Size limit for "By size"',
    '鍵を確かめられないボリュームは、どの設定でも Windows が復号した状態で取得します。設定で決まるのは、暗号化されたままの部分も取得するかどうかです。':
        'A volume whose key cannot be confirmed is always taken decrypted by Windows, whatever the setting. The setting decides only whether its encrypted form is also taken.',
    '{gb} GB 未満のボリュームがあるときは、そのあと暗号化されたままのディスク全体も取得します。{gb} GB 以上のボリュームの暗号化されたままの部分は、鍵がないと開けないため読みません。':
        'When a volume is under {gb} GB, the whole disk is also taken as encrypted afterwards. The encrypted form of a volume of {gb} GB or more cannot be opened without the key, so it is not read. ',
    '。復号した状態でも取得します':
        '. It is also taken decrypted',
    'このログのイメージは、ディスク全体ではなく複数の部分（復号済みボリューム・ディスクの残りの部分）に分かれています。「一括検証」でこのログのフォルダを選ぶと、部分ごとに検証します':
        'The images of this log are not one whole disk but several parts (decrypted volumes and the rest of the disk). Choose the folder of this log in "Batch verification" to verify each part',
    '  暗号化されたまま読まなかった部分: 合計 {size}（その中身は復号済みボリュームのイメージにあります）':
        '  Encrypted parts not read: {size} in total (their contents are in the images of the decrypted volumes)',
    '  【重要】{volume}: 鍵を確かめられず、復号した状態のイメージが検証に合格していません':
        '  [IMPORTANT] {volume}: the key could not be confirmed and the decrypted image did not pass its verification',
    '  元のディスクをビット単位で再現できるイメージはありません（暗号化されたまま読まなかった部分: 合計 {size}）':
        '  There is no image that reproduces the original disk bit for bit (encrypted parts not read: {size} in total)',
    '復号した状態で取得できなかったとき、または検証に合格しなかったときは、暗号化されたままの部分も取得します。':
        'If a volume cannot be taken decrypted, or its decrypted image does not pass verification, its encrypted form is taken too.',
    '暗号化の状態を確認できないため、ディスク上のデータだけで中身を開けるか分かりません':
        'The encryption state cannot be confirmed, so it is not known whether the data on the disk alone can be opened',
    '。復号した状態のイメージが検証に合格しなかったため（{status}）、暗号化されたままの部分も取得します':
        '. The decrypted image did not pass verification ({status}), so the encrypted form is taken too',
    '長さが 0 以下の範囲があります（{offset} バイト目）':
        'A range with a length of 0 or less (at byte {offset})',
    'どの取得にも含まれない範囲があります（{start}〜{end} バイト目）':
        'A range not covered by any acquisition (bytes {start}–{end})',
    '2 回取得する範囲があります（{start}〜{end} バイト目）':
        'A range taken twice (bytes {start}–{end})',
    'ディスクの終わりを超える範囲があります（{end} バイト目まで、ディスクは {size} バイト）':
        'A range past the end of the disk (up to byte {end}; the disk is {size} bytes)',
    '取得する範囲がディスクを過不足なく覆わないため、ディスク全体を取得します: {why}':
        'The ranges to take do not cover the disk exactly, so the whole disk is taken: {why}',
    '元のまま（暗号化のまま）':
        'as it is (encrypted)',
    '復号済み＋元のまま':
        'decrypted + as it is',
    '元のまま（ディスクのイメージに含む）':
        'as it is (in the disk image)',
    '復号済み':
        'decrypted',
    '    位置不明  {volume}（{size}）  {how}  → {files}':
        '    position unknown  {volume} ({size})  {how}  → {files}',
    '取得する量（無圧縮）: 通常 {normal} bytes ／ 最大 {most} bytes（復号した状態の取得が失敗・検証不合格のときは、暗号化されたままの部分も取得するため）':
        'Amount to take (uncompressed): normally {normal} bytes / at most {most} bytes (if taking a volume decrypted fails or does not pass verification, its encrypted form is taken too)',
    '復号した状態の取得が失敗したり検証に合格しなかったりして、暗号化されたままの部分も取得することになると、最大 {short} 不足します（必要 最大 {most} ／ 空き {free}）':
        'If taking a volume decrypted fails or does not pass verification and its encrypted form is taken too, up to {short} will be missing (needed at most {most} / free {free})',
    '先に保全するメモリの分（{mem}）を足すと、空き容量が {short} 足りません。途中で容量不足になる可能性があります':
        'With the memory taken first ({mem}) added, {short} of free space is missing. The space may run out on the way',
    '【重要】ディスクを開く鍵を確かめられず、復号した状態のイメージが検証に合格していないボリュームがあります（{vols}）。パソコンの電源を切る・再起動する・ボリュームをロックすると、再び復号できなくなる可能性があります。電源を切る前に、復号済みボリュームの取り直しを検討してください':
        '[IMPORTANT] For some volumes the key that opens the disk could not be confirmed and the decrypted image did not pass verification ({vols}). Turning the PC off, restarting it or locking the volume may make it impossible to decrypt them again. Before turning the PC off, consider taking the decrypted volumes again',
    '検証が {status} でした。保存したイメージをもう一度読み直して検証します（1 回だけ）':
        'Verification was {status}. The saved image is read and verified once more (one time only)',
    'イメージをもう一度読み直して検証しています':
        'Reading the image again to verify it',
    '1 回目の検証: {status}（{msg}）':
        'First verification: {status} ({msg})',
    '2 回目の検証: {status}':
        'Second verification: {status}',
    '取得する量: 通常 {size}・最大 {most}（失敗したとき。無圧縮） ／ {time} ／ 保存先の空き容量: {free} ／ {speed} ／ 時間は取得のみの目安です（検証の時間は含みません）':
        'Amount to take: normally {size}, at most {most} (on failure; uncompressed) / {time} / free space at the destination: {free} / {speed} / the time is an estimate for acquisition only (verification not included)',
    '復号した状態の取得が失敗したり検証に合格しなかったりすると、暗号化されたままの部分も取得するため、最大 {most} まで増えます（空き容量が {short} 足りなくなります）。':
        'If taking a volume decrypted fails or does not pass verification, its encrypted form is taken too, so the amount can grow to {most} ({short} of free space would be missing).',
    '物理ディスク全体のイメージ: 作成なし（暗号化されたまま読まなかった部分 合計 {size}）':
        'Whole physical disk image: not made (encrypted parts not read: {size} in total)',
    '物理ディスク全体のイメージ: 作成なし':
        'Whole physical disk image: not made',
    '【重要】鍵を確かめられず、復号した状態のイメージが検証に合格していないボリュームがあります（{vols}）。電源を切る前に取り直しを検討してください':
        '[IMPORTANT] For some volumes the key could not be confirmed and the decrypted image did not pass verification ({vols}). Consider taking them again before turning the PC off',
    'PowerShell 経由ではボリューム GUID を確かめられませんでした':
        'The volume GUID could not be confirmed through PowerShell',
    'PowerShell 経由のため永続ボリューム ID・外部キー（BEK）は取得できません':
        'Read through PowerShell, so the persistent volume ID and external keys (BEK) are not available',
    '新しいディスクの扱い（SAN ポリシー）を {v} に戻せませんでした: {err}':
        'Could not put the handling of new disks (SAN policy) back to {v}: {err}',
    'PhysicalDrive{n} を元の状態に戻せませんでした: {err}':
        'Could not put PhysicalDrive{n} back to its previous state: {err}',
    '未設定（Windows の既定）':
        'Not set (Windows default)',
    'USB メモリの読み取り拒否':
        'Read denial for USB sticks',
    '有効（USB メモリにドライブ文字が付かず、開けません）':
        'On (USB sticks get no drive letter and cannot be opened)',
    '有効にする前の状態':
        'The state before it was turned on',
    'Windows の読み取りの待ち時間':
        'Windows read timeout',
    'Windows の再起動後に効きます':
        'Takes effect after Windows restarts',
    '無効（新しいボリュームにドライブ文字が付きません）':
        'Off (new volumes get no drive letter)',
    '自動実行を止めたまま':
        'Scheduled runs still stopped',
    '自動実行':
        'Scheduled runs',
    'メモリ保全のドライバ（サービス {name}）':
        'Memory acquisition driver (service {name})',
    '登録されたまま':
        'Still registered',
    '登録を削除':
        'Registration removed',
    '有効（S-Imager が有効にしたもの）':
        'On (turned on by S-Imager)',
    '読み取り専用にした USB ディスク':
        'USB disks made read-only',
    '読み取り専用にする前の状態':
        'The state before they were made read-only',
    '接続されていない機器は、次に接続したときに戻します':
        'Devices not connected now are put back when next connected',
}
