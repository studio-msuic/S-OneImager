EN = {
    # winapi/passthrough.py
    '許可していない ATA 命令のため送りません: command=0x{c:02X} features=0x{f:02X}':
        'ATA command not allowed, not sent: command=0x{c:02X} features=0x{f:02X}',
    '許可していない SCSI 命令のため送りません: opcode=0x{op:02X}': 'SCSI command not allowed, not sent: opcode=0x{op:02X}',
    '情報なし': 'no sense',
    '回復済みエラー': 'recovered error',
    '準備できていない': 'not ready',
    '媒体エラー': 'medium error',
    'ハードウェアエラー': 'hardware error',
    '不正な要求': 'illegal request',
    '状態の変化（リセット等）': 'unit attention (reset etc.)',
    '命令の中断': 'aborted command',
    '読み取りの訂正不能エラー': 'unrecovered read error',
    '訂正不能エラー（自動再割り当て失敗）': 'unrecovered read error (auto reallocate failed)',
    'レコードが見つからない': 'record not found',
    '機械的な位置決めエラー': 'mechanical positioning error',
    '媒体なし': 'medium not present',
    '電源投入・リセット': 'power on / reset',
    '内部ターゲット障害': 'internal target failure',
    '準備中': 'becoming ready',
    '準備中（回転開始中）': 'becoming ready (spinning up)',
    'ATA エラー（status=0x{s:02X} error=0x{e:02X}）': 'ATA error (status=0x{s:02X} error=0x{e:02X})',
    'ATA の出力レジスタが返されませんでした': 'The ATA output registers were not returned',
    'SCSI 状態 0x{s:02X}': 'SCSI status 0x{s:02X}',
    'SCSI のエラー（センスデータなし）': 'SCSI error (no sense data)',
    # engine/reader.py
    '命令の待ち時間切れ': 'Command timed out',
    # device/sct_erc.py
    'IDENTIFY DEVICE に失敗しました（エラー {err}）': 'IDENTIFY DEVICE failed (error {err})',
    'SCT 状態を読めません（エラー {err}）': 'Cannot read the SCT status (error {err})',
    'SCT 状態の形式が不明です（{fmt}）': 'Unknown SCT status format ({fmt})',
    '媒体が別の SCT 命令を実行中です': 'The drive is executing another SCT command',
    'SCT 命令に失敗しました（エラー {err}）': 'The SCT command failed (error {err})',
    'SCT 命令の結果が想定と違います（status=0x{s:04X} action={a} function={f}）':
        'Unexpected SCT command result (status=0x{s:04X} action={a} function={f})',
    '出力レジスタが送った値のままです（この接続ではパススルーが正しく返りません）':
        'The output registers are unchanged (pass-through does not return them correctly on this connection)',
    '0（上限なし）': '0 (no limit)',
    '{sec:.1f} 秒': '{sec:.1f} s',
    'この媒体は SCT ERC に対応していません': 'This drive does not support SCT ERC',
    '媒体の SMART が無効のため設定しません（SMART を有効にする変更はしません）':
        'Not set because SMART is disabled on the drive (SMART is not enabled by this tool)',
    '今の値を読めないため設定しません: {msg}': 'Not set because the current value cannot be read: {msg}',
    '設定に失敗しました: {msg}': 'Setting failed: {msg}',
    '設定後の値が一致しません（{now}）。元に戻します': 'The value after setting does not match ({now}); restoring',
    '元の値に戻せませんでした（電源を切ると元に戻ります）: {msg}':
        'Could not restore the original value (it returns to it at power-off): {msg}',
    '戻した後の値が一致しません（{now}）。電源を切ると元に戻ります':
        'The value after restoring does not match ({now}); it returns to the original at power-off',
    # rescue/passthrough_reader.py
    '書き込み可のハンドルで開けません: {err}': 'Cannot open with a write-capable handle: {err}',
    'READ CAPACITY が通りません（この接続ではパススルーを使えません）':
        'READ CAPACITY does not pass (pass-through cannot be used on this connection)',
    'パススルーで見た容量が違います: {a} B / {b} B セクタ（通常 {c} B / {d} B）':
        'Capacity differs through pass-through: {a} B / {b} B sectors (normal {c} B / {d} B)',
    '通常の読み取りとパススルーの内容を確かめられませんでした':
        'Could not confirm that pass-through returns the same data as the normal read',
    '位置 {off:,}: 比べられません（通常 {a} / パススルー {b}）': 'Offset {off:,}: not compared (normal {a} / pass-through {b})',
    '位置 {off:,}: 内容が一致しません': 'Offset {off:,}: data differs',
    '位置 {off:,}: 一致（SHA-256 {h}…）': 'Offset {off:,}: identical (SHA-256 {h}...)',
    'SCT ERC: {msg}': 'SCT ERC: {msg}',
    'SCT ERC（読み取り）: {a} → {b}（電源を切ると元に戻る設定）': 'SCT ERC (read): {a} -> {b} (volatile, reverts at power-off)',
    'SCT ERC（読み取り）を元の値 {v} に戻しました': 'SCT ERC (read) restored to the original value {v}',
    'SCT ERC を元に戻せませんでした（電源を切ると元に戻ります）':
        'SCT ERC could not be restored (it reverts at power-off)',
    # rescue/job.py
    'SCT ERC（読み取り）を {v} に設定し、終了時に元の値へ戻します（電源を切ると戻る設定）':
        'SCT ERC (read) is set to {v} and restored at the end (volatile, reverts at power-off)',
    'SCT ERC は変更しません': 'SCT ERC is not changed',
    '強化読み取り（パススルー）': 'Enhanced read (pass-through)',
    '取得元を書き込みもできるハンドルで開きます。送る命令は読み取り・識別と SCT ERC だけです（1 命令の待ち時間の上限 {t} 秒）。{erc}':
        'The source is opened with a write-capable handle. Only read / identify commands and SCT ERC are sent '
        '(time limit per command {t} s). {erc}',
    '物理ディスク以外のため使いません': 'Not used (not a physical disk)',
    '強化読み取り（パススルー）を準備しています': 'Preparing enhanced read (pass-through)',
    '強化読み取り: 使用（1 命令の待ち時間の上限 {t} 秒・1 回の転送 {n:,} B）':
        'Enhanced read: in use (time limit per command {t} s, transfer per command {n:,} B)',
    '強化読み取りを使えないため、通常の読み取りで続けます: {why}':
        'Enhanced read cannot be used; continuing with normal reads: {why}',
    '変更しない': 'not changed',
    '[強化読み取り（パススルー）]': '[Enhanced read (pass-through)]',
    '  設定           : 1 命令の待ち時間の上限 {t} 秒 / SCT ERC（読み取り） {erc}':
        '  Settings       : time limit per command {t} s / SCT ERC (read) {erc}',
    '  {i} 回目: 使わず通常の読み取り（{why}）': '  Run {i}: not used, normal reads ({why})',
    '  {i} 回目: 使用 {a} ～ {b} / 1 回の転送 {n:,} B / 読み取り命令 {reads:,} 回 / 待ち時間切れ {to} 回':
        '  Run {i}: used {a} - {b} / transfer per command {n:,} B / read commands {reads:,} / timeouts {to}',
    '    媒体の応答 {desc}: {n:,} 回': '    Drive response {desc}: {n:,}',
    '    開始前の確認: {c}': '    Check before start: {c}',
    '    SCT ERC: 対応 {sup} / 元の値 {before} / 設定 {set} / 元に戻した {restored}':
        '    SCT ERC: supported {sup} / original {before} / set {set} / restored {restored}',
    '強化読み取りは使えず、通常の読み取りで取得しました: {why}':
        'Enhanced read could not be used; acquired with normal reads: {why}',
    '強化読み取り: {n} 回のうち {m} 回は使えず、通常の読み取りで取得しました: {why}':
        'Enhanced read: not usable in {m} of {n} runs, which used normal reads: {why}',
    '強化読み取り: 使用（1 命令の待ち時間の上限 {t} 秒）': 'Enhanced read: used (time limit per command {t} s)',
    'SCT ERC を元の値に戻せませんでした。HDD の電源を切ると元の値に戻ります（詳細はログ）':
        'SCT ERC could not be restored to the original value. It returns to it when the HDD is powered off (see the log)',
    'SCT ERC は設定しませんでした: {why}': 'SCT ERC was not set: {why}',
    'SCT ERC: {v} に設定し、終了時に元の値（{b}）へ戻しました': 'SCT ERC: set to {v} and restored to the original value ({b}) at the end',
    # gui/rescue_tab.py
    'この媒体は USB 変換を通してつながっています。傷んだ HDD は、PC の SATA 端子に直接つなぐと、'
    '固まったときに切断されにくくなり、媒体が返したエラーの内容がそのまま記録され、強化読み取りの '
    'SCT ERC の命令も届きやすくなります。USB のままでも取得はできます。':
        'This medium is connected through a USB bridge. A damaged HDD connected directly to a SATA port of the PC '
        'is less likely to disconnect when it hangs, the errors it returns are recorded as they are, and the SCT ERC '
        'command of enhanced read reaches it more easily. Acquisition also works over USB.',
    'パススルーで読む（1 命令ごとに待ち時間の上限をかけ、媒体の応答を記録する）':
        'Read through pass-through (time limit per command; record the drive responses)',
    'HDD の中の読み直し時間の上限（SCT ERC）を設定する': 'Set the HDD internal read-retry time limit (SCT ERC)',
    '1 命令の待ち時間の上限': 'Time limit per command',
    '読み直し時間の上限': 'Read-retry time limit',
    '媒体は読み取り専用で開きます。': 'The media will be opened read-only. ',
    'HDD の読み直し時間の上限（SCT ERC）を {v:.1f} 秒に設定し、終了時に元の値へ戻します（電源を切ると戻る設定）。':
        'The HDD read-retry time limit (SCT ERC) is set to {v:.1f} s and restored at the end (volatile, reverts at power-off). ',
    '強化読み取り（パススルー）のため、媒体を書き込みもできるハンドルで開きます。送る命令は読み取り・識別と SCT ERC だけです。{erc}\n\n':
        'For enhanced read (pass-through) the media is opened with a write-capable handle. Only read / identify commands '
        'and SCT ERC are sent. {erc}\n\n',
    'Windows の読み取りの代わりに、媒体へ読み取り命令（READ）を直接送ります。不良箇所で止まる時間を 1 命令ごとに上限で打ち切り、'
    '媒体が返したエラーの内容（センスデータ）をログに残します。媒体を書き込みもできるハンドルで開きますが、送る命令は読み取り・識別と '
    'SCT ERC だけに限っています。開始時に容量と数か所の内容を通常の読み取りと照合し、合わない・通らない接続（カードリーダー等）では'
    '通常の読み取りで続けます。SCT ERC は電源を切ると戻る設定で、読み取りの終了時に元の値へ戻します（戻せなかったときはログに残ります）。'
    '対応は主に NAS 向け・業務用の HDD です。':
        'Instead of the Windows read, READ commands are sent to the drive directly. The time spent at a bad spot is cut off '
        'by a limit per command, and the error the drive returns (sense data) is written to the log. The drive is opened '
        'with a write-capable handle, but only read / identify commands and SCT ERC are sent. At the start the capacity '
        'and a few sectors are compared with the normal read; on connections where they differ or do not pass (card '
        'readers etc.) the normal read is used. SCT ERC is a volatile setting (reverts at power-off) and is restored when '
        'reading ends (a failure to restore is logged). It is supported mainly by NAS / enterprise HDDs.',
}
