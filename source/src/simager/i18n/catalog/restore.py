EN = {
    '    書き込み前のパーティション: offset={o} length={n}': '    Partition before writing: offset={o} length={n}',
    '  {mark}  {item:<6} イメージ={exp}  読み戻し={act}': '  {mark}  {item:<6} source={exp}  read back={act}',
    '  ディスク       : {v}': '  Disk           : {v}',
    '  ロックしたボリューム: {v}': '  Locked volume  : {v}',
    '  不良範囲       : {n} 件（ゼロ埋めされたデータをそのまま書き込み）':
        '  Bad ranges     : {n} (the zero-filled data is written as it is)',
    '  先頭 {n} バイトは最後に書き込み': '  The first {n} bytes were written last',
    '  接続           : {v}': '  Connection     : {v}',
    '  書き込み前の形式: {v}': '  Style before   : {v}',
    '  書き込んだ範囲 : 0 ～ {end} バイト（端数のゼロ {pad} バイトを含む）':
        '  Written range  : 0 - {end} bytes (including {pad} zero bytes of padding)',
    '  末尾の消去     : offset={o} length={n}': '  End erased     : offset={o} length={n}',
    '  残り領域       : 書き込んでいません（以前のデータが残っています）':
        '  Remaining area : not written (the previous data is still there)',
    '  残り領域のゼロ埋め: offset={o} length={n}（読み戻し照合の対象外）':
        '  Remaining area zero-filled: offset={o} length={n} (not part of the read-back check)',
    '  （Windows）': '  (Windows)',
    'PhysicalDrive{n} を読み取り専用で開きます': 'PhysicalDrive{n} is opened read-only',
    'S-Imager: イメージ復元中': 'S-Imager: restoring an image',
    'Windows が入っているディスクではありません': 'Not the disk that contains Windows',
    'Windows が入っているディスクには書き込みません': 'S-Imager does not write to the disk that contains Windows',
    'Windows にパーティション表を読み直させました': 'Asked Windows to read the partition table again',
    'Windows のディスク': 'Windows disk',
    '[コピー元ディスク]': '[Source disk]',
    '[事前確認]': '[Pre-checks]',
    '[入力イメージ]': '[Source image]',
    '[復元先]': '[Target]',
    '[読み戻し照合]': '[Read-back check]',
    '{app} 復元ログ   バージョン {version}': '{app} restore log   version {version}',
    '{app} 複製ログ（ディスク → ディスク）   バージョン {version}': '{app} clone log (disk to disk)   version {version}',
    '{label} / セクタ {ss}。読み取り専用で開きます。読めないセクタがあると中止します（傷んだ媒体は先にレスキュー保全でイメージにしてください）':
        '{label} / sector {ss}. Opened read-only. Stops at the first unreadable sector '
        '(make an image of a damaged medium with Rescue acquisition first)',
    '{n} バイト（コピー元と同じ）': '{n} bytes (same as the source)',
    '{s} / 照合 {vr}': '{s} / check {vr}',
    '{what} {pct:.1f}%  {mbps:,.1f} MB/s  経過 {el}': '{what} {pct:.1f}%  {mbps:,.1f} MB/s  elapsed {el}',
    'まだ書き込んでいません': 'Nothing written yet',
    'イメージがセクタの倍数でないため、最後のセクタの残り {n} バイトをゼロで書きます':
        'The image is not a multiple of the sector size, so the last {n} bytes of the final sector are written as zeros',
    'イメージより後ろの領域をゼロで埋めています': 'Filling the area after the image with zeros',
    'イメージファイル（E01 / Ex01 / AFF4 / RAW / VHD / VHDX）': 'Image file (E01 / Ex01 / AFF4 / RAW / VHD / VHDX)',
    'イメージ・ログと同じディスク': 'Same disk as the image or logs',
    'エンジンから結果が返りませんでした。復元先は途中までの状態として扱ってください。':
        'The engine returned no result. Treat the target as partly written.',
    'エンジンが異常終了しました（終了コード {code}）': 'The engine ended abnormally (exit code {code})',
    'オプション': 'Options',
    'コピー元': 'Source',
    'コピー元: {label} / {size} bytes / セクタ {sector}': 'Source: {label} / {size} bytes / sector {sector}',
    'コピー元が選択時のディスクと一致しません。一覧を更新して選び直してください: {m}':
        'The source no longer matches the disk you selected. Refresh the list and select it again: {m}',
    'コピー元と同じ物理ディスク（PhysicalDrive{n}）上にあります': 'On the same physical disk as the source (PhysicalDrive{n})',
    'コピー元と復元先が同じディスクです': 'The source and the target are the same disk',
    'コピー元のイメージを指定してください': 'Select the source image',
    'コピー元のディスクを選んでください': 'Select the source disk',
    'コピー元のハッシュ:': 'Source hashes:',
    'コピー元の全セクタを書き込みました': 'All sectors of the source were written',
    'コピー元の全セクタを書き込みましたが、読み戻し照合は終わっていません':
        'All sectors of the source were written, but the read-back check did not finish',
    'コピー元より後ろの領域をゼロで埋める（復元先が大きいとき、以前のデータを残さない）':
        'Fill the area after the source with zeros (leaves no previous data when the target is larger)',
    'コピー元イメージ': 'Source image',
    'コピー元イメージ（{fmt}）:': 'Source image ({fmt}):',
    'コピー元ディスク: {v}': 'Source disk: {v}',
    'コピー元ディスクから {n} バイトを読めませんでした (offset={off})': 'Could not read {n} bytes from the source disk (offset={off})',
    'コピー元ディスクを読み取り専用で開いています': 'Opening the source disk read-only',
    'コピー元ディスクを読めません（不良セクタの可能性。先にレスキュー保全でイメージにしてから復元してください）: {e}':
        'Cannot read the source disk (possibly a bad sector; make an image with Rescue acquisition first and restore '
        'that): {e}',
    'コピー元ディスクを開けません: {e}': 'Cannot open the source disk: {e}',
    'コピー元（イメージまたはディスク）が指定されていません': 'No source (image or disk) is specified',
    'セクタサイズが違う': 'Different sector size',
    'ゼロ埋め中': 'Zero-filling',
    'ディスクへ書き込むには、S-Imager を管理者として起動してください': 'Start S-Imager as administrator to write to a disk',
    'ディスク番号が一致しないため、書き込みません': 'The disk number does not match, so nothing is written',
    'ディスク（ディスク → ディスクの直接複製）': 'Disk (direct disk-to-disk clone)',
    'パーティション表の再読み込みを要求できませんでした（抜き差しすると認識されます）: {e}':
        'Could not ask Windows to read the partition table again (it is recognized after you reconnect the disk): {e}',
    'ログ保存先が復元先と同じディスク、または確認できないため、ログファイルを書き込みません':
        'The log folder is on the target disk or cannot be checked, so no log files are written',
    'ログ保存先と作業フォルダ（物理保全タブ）を指定してください':
        'Specify the log folder and the work folder (Physical acquisition tab)',
    'ロックしてマウントを解除しました: {v}': 'Locked and dismounted: {v}',
    '中止しますか？（復元先は途中までの状態になります）': 'Cancel? (The target will be left partly written)',
    '入力イメージ: {fmt} / {size} bytes / セクタ {sector} / {n} ファイル':
        'Source image: {fmt} / {size} bytes / sector {sector} / {n} file(s)',
    '入力イメージを読み取り専用で開いています': 'Opening the source image read-only',
    '入力イメージ内に記録された {algo} が、読み出したデータの {algo} と一致しません（元イメージの破損の可能性）':
        'The {algo} stored in the source image does not match the {algo} of the data read (the image may be damaged)',
    '動作中の Windows のディスクです。書き込み中の内容が変わるため、複製は一時点の状態になりません':
        'This is the disk of the running Windows. Its content changes while it is copied, so the copy is not a '
        'single point in time',
    '容量不足': 'Too small',
    '形式: {fmt} / 媒体サイズ {h} ({size} bytes) / セクタ {ss}': 'Format: {fmt} / media size {h} ({size} bytes) / sector {ss}',
    '復元せず（事前確認で中止）': 'Not restored (stopped by the pre-checks)',
    '復元を中止しました': 'Restore cancelled',
    '復元を開始しません: {e}': 'Restore not started: {e}',
    '復元・複製': 'Restore / Clone',
    '復元中に入力イメージが書き換えられないよう固定できません: {e}':
        'Cannot lock the source image against changes during the restore: {e}',
    '復元中に入力イメージのファイルID・サイズ・更新日時のいずれかが変わりました':
        'The file ID, size or modification time of the source image changed during the restore',
    '復元中止': 'Restore cancelled',
    '復元先 {target} の内容はすべて消え、次の内容で上書きされます。元に戻せません。\n\nコピー元: {src}\n\n続けるには、復元先のディスク番号（{n}）を入力してください。':
        'Everything on the target {target} will be erased and overwritten with the following. This cannot be '
        'undone.\n\nSource: {src}\n\nTo continue, type the target disk number ({n}).',
    '復元先 {t} ≧ コピー元 {i}': 'Target {t} ≥ source {i}',
    '復元先': 'Target',
    '復元先: {label}（内容はすべて消えます）': 'Target: {label} (everything on it will be erased)',
    '復元先: {v}': 'Target: {v}',
    '復元先が書き込み禁止です（USB ライトブロッカー、書き込み防止スイッチ、ディスクの読み取り専用属性など）':
        'The target is write-protected (USB write blocker, write-protect switch, read-only disk attribute, etc.)',
    '復元先が選択時のディスクと一致しません。一覧を更新して選び直してください: {m}':
        'The target no longer matches the disk you selected. Refresh the list and select it again: {m}',
    '復元先と別のディスクです': 'A different disk from the target',
    '復元先と別の場所です': 'A different location from the target',
    '復元先と同じ物理ディスク（PhysicalDrive{n}）上にあります': 'On the same physical disk as the target (PhysicalDrive{n})',
    '復元先に、複数のディスクにまたがるボリュームがあります: {v}': 'The target has a volume that spans several disks: {v}',
    '復元先には何も書き込んでいません': 'Nothing was written to the target',
    '復元先のセクタサイズを取得できません': 'Cannot get the sector size of the target',
    '復元先のセクタサイズ（{t}）がコピー元（{i}）と違います。パーティションの位置がずれるため書き込みません':
        'The sector size of the target ({t}) differs from the source ({i}). The partitions would be misplaced, so '
        'nothing is written',
    '復元先のボリュームをロックしています': 'Locking the volumes on the target',
    '復元先のボリュームをロックできません（開いているファイルやエクスプローラーの窓を閉じてください）: {e}':
        'Cannot lock a volume on the target (close open files and Explorer windows): {e}',
    '復元先の容量（{t}）がコピー元（{i}）より小さいです': 'The target ({t}) is smaller than the source ({i})',
    '復元先の末尾 {n} を消去しました（古い GPT の予備ヘッダーが残らないようにするため）':
        'Erased the last {n} of the target (so that no old GPT backup header remains)',
    '復元先の状態     : {v}': 'Target state     : {v}',
    '復元先の状態: {v}': 'Target state: {v}',
    '復元先へ書き込んでいます': 'Writing to the target',
    '復元先を書き込み用に開けません: {e}': 'Cannot open the target for writing: {e}',
    '復元先を確認しています': 'Checking the target',
    '復元先ディスク': 'Target disk',
    '復元先ディスクが指定されていません': 'No target disk is specified',
    '復元先ディスクを選んでください': 'Select the target disk',
    '復元先・コピー元と別の場所です': 'A different location from the target and the source',
    '復元完了': 'Restore complete',
    '復元終了日時     : {v}': 'Restore finished : {v}',
    '復元開始日時     : {v}': 'Restore started  : {v}',
    '接続': 'Connection',
    '書き込みが終わりました（{size}、{sec:.0f} 秒、{mbps:,.0f} MB/s）': 'Writing finished ({size}, {sec:.0f} s, {mbps:,.0f} MB/s)',
    '書き込みできるかを確認できません（書き込み時に失敗した場合は中止します）':
        'Cannot confirm that the disk is writable (S-Imager stops if a write fails)',
    '書き込み中': 'Writing',
    '書き込み中です。復元先ディスクを抜かないでください': 'Writing. Do not disconnect the target disk',
    '書き込み前にロックしてマウントを解除するボリューム: {n} 個': 'Volumes to lock and dismount before writing: {n}',
    '書き込み可否': 'Writable',
    '書き込み可能': 'Writable',
    '書き込み後、Windows が復元先のボリュームを認識してマウントすると、Windows 自身が書き込むことがあります。照合値は書き込み直後に読み戻した値です。':
        'After writing, Windows may write to the target volumes itself once it recognizes and mounts them. The '
        'check values are read back right after writing.',
    '書き込み後に読み戻してハッシュを照合する': 'Read back after writing and compare the hashes',
    '書き込み用に開いたディスクが選択したディスクと一致しません: {e}': 'The disk opened for writing is not the disk you selected: {e}',
    '書き込み禁止': 'Write-protected',
    '書き込み開始': 'Start writing',
    '書き込んだ内容を読み戻して照合しています': 'Reading back the written data and comparing',
    '本ツールが復元先ディスク上にあります': 'This tool is on the target disk',
    '照合: {v}': 'Check: {v}',
    '照合中': 'Checking',
    '照合結果         : {v}': 'Check result     : {v}',
    '照合結果: {v}（{mbps:,.0f} MB/s）': 'Check result: {v} ({mbps:,.0f} MB/s)',
    '管理者権限がないためディスクへ書き込めません': 'Cannot write to a disk without administrator rights',
    '結果: {s}　／　照合: {v}': 'Result: {s}  /  Check: {v}',
    '読み戻したデータのハッシュが入力イメージと一致しません。復元先の不良、または書き込み中の外部からの変更が考えられます':
        'The hash of the data read back does not match the source. The target may be faulty, or something else '
        'changed it during writing',
    '読み戻したハッシュ:': 'Read-back hashes:',
    '読み戻し照合は指定により省略されました': 'The read-back check was skipped as specified',
    '読み戻し照合を中止しました': 'Read-back check cancelled',
    '警告:': 'Warnings:',
    '途中まで書き込んだ状態です。先頭（パーティション表）はゼロのため、Windows からは未初期化のディスクに見えます。このディスクを証拠として扱わないでください':
        'Partly written. The start (partition table) is zero, so Windows sees an uninitialized disk. Do not treat '
        'this disk as evidence',
    '選んだ復元先ディスクの内容はすべて消え、コピー元の内容で上書きされます。元に戻せません。Windows が入っているディスク、書き込み禁止のディスク、イメージ・ログと同じディスクは選べません。書き込み中は復元先のボリュームをロックし、パーティション表は最後に書きます。管理者として起動してください。':
        'Everything on the selected target disk is erased and overwritten with the source. This cannot be undone. '
        'The Windows disk, write-protected disks and the disk holding the image or logs cannot be selected. While '
        'writing, the volumes on the target are locked and the partition table is written last. Start S-Imager as '
        'administrator.',
    '選択できます': 'Available',
    '{label}（選択時の情報）': '{label} (as selected)',
    '先読み用に入力を追加で開けないため、{n} 本で読みます: {e}': 'Cannot open the source again for read-ahead, so it is read with {n} reader(s): {e}',
    'S-Imager を起動したディスク':
        'The disk S-Imager was started from',
    'ログ保存先・作業フォルダが安全な場所であることを確かめられないため、始めません（フォルダの作成・設定の保存もしていません）。':
        'Not started: the log folder and work folder could not be confirmed to be safe places (no folder was created and no settings were saved).',
    '{label}: パスが設定されていません':
        '{label}: no path is set',
    '{label}: {msg}（{path}）':
        '{label}: {msg} ({path})',
}
