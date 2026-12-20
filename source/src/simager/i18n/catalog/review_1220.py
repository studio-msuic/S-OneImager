"""2026-12-20: numbered part files, sectors in the log, file-name length and reserved names."""
from __future__ import annotations

EN = {
    '  ディスク全体のイメージは作っていません。ディスクを分けて取得しました（ファイルの番号とディスク上の位置は下の一覧）':
        '  No image of the whole disk was made. The disk was taken in parts (file numbers and positions on the disk are listed below)',
    '番号 {n} ディスクの残りの部分（{offset} バイト目から {size}）': 'No. {n} rest of the disk ({size} from byte {offset})',
    '番号 {n} 復号済みボリューム {label}': 'No. {n} decrypted volume {label}',
    'セクタ {first}〜{last}（{count} セクタ）': 'sectors {first}-{last} ({count} sectors)',
    'セクタ 不明': 'sectors unknown',
    'セクタの境目に揃っていません': 'not aligned to sectors',
    '  ファイルの番号とディスク上の位置（ディスク上の順。1 セクタ {ss} バイト、終わりのセクタも含む）:':
        '  File numbers and positions on the disk (in disk order; {ss} bytes per sector, the last sector included):',
    '    {num}  {sectors}  {size}  {how}  → {files}  {status} / 検証 {ver}':
        '    {num}  {sectors}  {size}  {how}  → {files}  {status} / verification {ver}',
    '番号 {n}': 'No. {n}',
    '番号なし': 'no number',
    'ファイル名の長さ・予約名': 'File name length / reserved names',
    'この取得で作るファイルの名前が {n} 文字になり、Windows の上限 {max} 文字を超えます。ファイル名は {room} 文字以内にしてください: {name}':
        'A file of this acquisition would get a name of {n} characters, over the Windows limit of {max}. '
        'Use a file name of at most {room} characters: {name}',
    'Windows の予約名（CON・PRN・AUX・NUL・COM0〜9・LPT0〜9）はファイル名に使えません: {names}':
        'Windows reserved names (CON, PRN, AUX, NUL, COM0-9, LPT0-9) cannot be used as file names: {names}',
}
