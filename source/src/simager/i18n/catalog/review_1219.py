EN = {
    # AFF4 structure check (aff4_set)
    'このイメージのボリュームが {n} 個足りません（見つかったのは {found} 個）。足りないボリュームを追加してください（識別子: {urns}）':
        '{n} volume(s) of this image are missing ({found} found). Add the missing volumes (identifiers: {urns})',
    'このイメージのデータ（ストリーム {n} 個）の格納先が分かりません。ほかのボリュームを追加してください':
        'It is not known which volume holds the data of this image ({n} stream(s)). Add the other volumes',
    'AFF4 の情報 {key} に値が {n} 個あります（対応外）': 'The AFF4 property {key} has {n} values (not supported)',
    'イメージ {urn} の情報が見つかりません': 'The information of image {urn} was not found',
    'イメージの大きさ（aff4:size）が記録されていません: {urn}': 'The image size (aff4:size) is not recorded: {urn}',
    'イメージとマップの大きさが食い違います（{a} バイトと {b} バイト）':
        'The sizes of the image and the map differ ({a} bytes and {b} bytes)',
    'マップが媒体サイズを超えています（マップの終わり {end} バイト、媒体 {size} バイト）':
        'The map goes past the media size (map ends at {end} bytes, media {size} bytes)',
    'マップに記録のない範囲 {n} バイトを、仕様どおりゼロとして読みます':
        '{n} bytes not covered by the map are read as zeros, as the specification says',
    '取得時に読めなかった・読まなかった範囲として記録されている部分があります（{n} か所、{b} バイト）':
        'Some ranges are recorded as not read or unreadable at acquisition ({n} place(s), {b} bytes)',
    'AFF4 の構成を決められません': 'The structure of the AFF4 image cannot be determined',
    '{name} は、このイメージのデータを持っていません': '{name} holds no data of this image',
    'AFF4 のファイルが指定されていません': 'No AFF4 file was given',
    'このイメージに属さないファイルが含まれています: {names}': 'Files that do not belong to this image were given: {names}',
    'AFF4 の情報を読む部品（rdflib）が見つかりません': 'The component that reads AFF4 information (rdflib) was not found',
    'AFF4 のボリューム情報を解釈できません: {name}（{e}）': 'The AFF4 volume information cannot be parsed: {name} ({e})',
    'AFF4 のボリュームを開けません: {name}（{e}）': 'The AFF4 volume cannot be opened: {name} ({e})',
    'AFF4 のボリュームとして読めません: {name}（{e}）': 'Cannot be read as an AFF4 volume: {name} ({e})',
    'AFF4 のボリューム情報（information.turtle）がありません: {name}':
        'The AFF4 volume information (information.turtle) is missing: {name}',
    'ボリュームの識別子が ZIP コメントと container.description で食い違います: {name}':
        'The volume identifier differs between the ZIP comment and container.description: {name}',
    'AFF4 の情報 {key} が数値ではありません: {v}': 'The AFF4 property {key} is not a number: {v}',
    'ボリュームごとにイメージの情報（大きさ・ハッシュなど）が食い違います: {a} と {b}':
        'The image information (size, hashes, ...) differs between volumes: {a} and {b}',
    'ボリュームごとにマップの大きさ・隙間の扱いが食い違います': 'The map size or gap handling differs between volumes',
    'マップの隙間の埋め方（{g}）に対応していません': 'This way of filling map gaps ({g}) is not supported',
    'ボリュームごとにマップの中身が食い違います: {urn}': 'The map contents differ between volumes: {urn}',
    'マップの長さが正しくありません: {urn}': 'The map length is wrong: {urn}',
    'イメージの実データ（{urn}）の種類が分かりません（対応外）': 'The kind of the image data ({urn}) is unknown (not supported)',
    'マップの範囲が重なっています（offset={off}）': 'Map ranges overlap (offset={off})',
    'マップが存在しない対象（{n} 番）を指しています': 'The map points to a target that does not exist (number {n})',
    'ストリーム {urn} のデータが複数のボリュームにあります': 'The data of stream {urn} is in more than one volume',
    'ストリーム {urn} の情報（chunkSize など）がありません': 'The information of stream {urn} (chunkSize, ...) is missing',
    'ストリーム {urn} の格納先の記録と、実際のボリューム {name} が食い違います':
        'The recorded location of stream {urn} differs from the volume that holds it ({name})',
    'ストリーム {urn} の chunkSize・chunksInSegment・size のいずれかがありません':
        'chunkSize, chunksInSegment or size of stream {urn} is missing',
    'マップがストリームの範囲を超えています（{urn}: {end} バイト目まで、ストリームは {size} バイト）':
        'The map goes past the end of the stream ({urn}: up to byte {end}, the stream has {size} bytes)',
    'S-Imager が書いた AFF4 なのに、マップに記録のない範囲が {n} バイトあります（データの欠落）':
        'This AFF4 image was written by S-Imager, yet {n} bytes are not covered by the map (data is missing)',
    'マップの隙間を {g} で埋める AFF4 には対応していません': 'AFF4 images that fill map gaps with {g} are not supported',
    '{name} には物理イメージの情報（aff4:Image）がありません': '{name} has no physical image information (aff4:Image)',
    '{name} には {n} 個のイメージが入っています。1 つのボリュームに複数のイメージがある AFF4 には対応していません':
        '{name} contains {n} images. AFF4 volumes with more than one image are not supported',
    '{name} にはイメージ {urn} の情報がありません': '{name} has no information on image {urn}',
    '{name} には複数のイメージが入っています。1 つのボリュームに複数のイメージがある AFF4 には対応していません':
        '{name} contains more than one image. AFF4 volumes with more than one image are not supported',
    '同じボリュームのファイルが 2 つあります: {a} と {b}': 'Two files are the same volume: {a} and {b}',
    '指定したファイルに {n} 個のイメージが含まれています。1 つのイメージのファイルだけを指定してください':
        'The given files contain {n} images. Give the files of one image only',
    'ボリュームの識別子が見つかりません: {name}': 'The volume identifier was not found: {name}',
    'マップ {urn} のデータがどのボリュームにもありません': 'No volume holds the data of map {urn}',
    'ストリーム {urn} の {n} 番目のデータ（bevy）が {name} にありません': 'Data block (bevy) {n} of stream {urn} is not in {name}',
    'ストリーム {urn} の {n} 番目の索引の長さが合いません（{got} バイト、本来は {want} バイト）':
        'The index {n} of stream {urn} has the wrong length ({got} bytes, should be {want} bytes)',
    'ストリーム {urn} のデータがどのボリュームにもありません': 'No volume holds the data of stream {urn}',
    '同じボリュームの識別子を持つファイルが複数あります: {names}': 'Several files have the same volume identifier: {names}',

    # AFF4 internal reader / pyaff4
    'S-Imager 内蔵リーダーは {kind} を含む AFF4 を読めません（対応外）':
        'The S-Imager built-in reader cannot read AFF4 images that contain {kind} (not supported)',
    'S-Imager 内蔵リーダーはこの圧縮方式に対応していません: {uri}':
        'The S-Imager built-in reader does not support this compression: {uri}',
    'AFF4 の索引が短すぎます（{urn} の {n} 番目）': 'The AFF4 index is too short ({urn}, number {n})',
    'AFF4 のデータが途中で切れています（{urn} の {n} 番目）': 'The AFF4 data is cut short ({urn}, number {n})',
    'AFF4 のデータを展開した長さが足りません（{urn} の {n} 番目）': 'The decompressed AFF4 data is too short ({urn}, number {n})',
    'AFF4 のデータがありません（{urn} の {n} 番目）': 'The AFF4 data is missing ({urn}, number {n})',
    'AFF4 から {n} バイトを読めませんでした（{got} バイト、offset={off}）': 'Could not read {n} bytes from AFF4 ({got} bytes, offset={off})',
    'pyaff4 を読み込めないため S-Imager 内蔵リーダーを使用しました（{err}）':
        'pyaff4 could not be loaded, so the S-Imager built-in reader was used ({err})',
    'AFF4 を開けません: {e}': 'The AFF4 image cannot be opened: {e}',
    'AFF4 の読み取り量が媒体サイズと一致しません（{got} != {size}）': 'The amount read from AFF4 does not match the media size ({got} != {size})',
    'pyaff4: {urn} から {n} バイトを読めませんでした（{got} バイト）': 'pyaff4: could not read {n} bytes from {urn} ({got} bytes)',
    'pyaff4: 要求より多いデータが返りました（offset={off}、要求 {want} バイト、返却 {got} バイト）':
        'pyaff4: more data was returned than asked for (offset={off}, asked {want} bytes, returned {got} bytes)',
    'pyaff4: 読み取り位置が合いません（期待 {want}、実際 {pos}）': 'pyaff4: the read position is wrong (expected {want}, actual {pos})',
    'pyaff4: 選んだイメージ {urn} が見つかりません': 'pyaff4: the selected image {urn} was not found',
    'pyaff4: マップが媒体サイズを超えています（{end} > {size}）': 'pyaff4: the map goes past the media size ({end} > {size})',
    'pyaff4 が読んだマップと、構成確認で読んだマップが一致しません': 'The map read by pyaff4 differs from the map read by the structure check',
    'pyaff4 が読んだ格納ハッシュ（{algo}）と、構成確認で読んだ値が一致しません':
        'The stored hash ({algo}) read by pyaff4 differs from the value read by the structure check',
    '{n} 個のボリュームでできたイメージとして読み込みます': 'Read as an image made of {n} volumes',

    # E01 segment set (ewf_set)
    '{name} には E01 の署名（EVF）がありません。壊れているか、E01 ではないファイルです':
        '{name} has no E01 signature (EVF). It is damaged or not an E01 file',
    '{name} はファイル名が E01 の分割の名前（.E01、.E02 …）になっていないため、残りのセグメントを探せません':
        '{name} is not named like an E01 segment (.E01, .E02, ...), so the other segments cannot be found',
    '選んだ {name} は、{first} から始まるイメージのセグメントではありません（{last} で終わっています）':
        'The selected {name} is not a segment of the image that starts with {first} (it ends with {last})',
    '{name} には Ex01 の署名がありません': '{name} has no Ex01 signature',
    '分割イメージのファイル {name} が見つからないか、別のイメージのファイルです':
        'The segment file {name} was not found or belongs to another image',
    '{name} を読めません: {e}': 'Cannot read {name}: {e}',
    'フォルダを読めません: {e}': 'Cannot read the folder: {e}',
    '分割イメージのファイル {name} が見つかりません（{prev} は続きがある印で終わっています）。分割したファイルをすべてそろえてください':
        'The segment file {name} was not found ({prev} ends with a mark that more segments follow). Put all segment files together',
    '{name} は E01 のセグメントではありません（EWF の署名がありません）。分割イメージの {n} 番目が見つかりません':
        '{name} is not an E01 segment (no EWF signature). Segment {n} of the image was not found',
    '{name} の中に記録されたセグメント番号（{got}）が、ファイル名の番号（{n}）と合いません':
        'The segment number recorded in {name} ({got}) does not match the number in the file name ({n})',
    '{name} に終わりの印（next / done）がありません。ファイルが途中で切れている可能性があります':
        '{name} has no end mark (next / done). The file may be cut short',
    'セグメントの数が多すぎます': 'There are too many segments',
    '{last} で終わっているのに、同じイメージのセグメント {name} がその後にあります':
        'The image ends with {last}, yet segment {name} of the same image follows it',
    '{name} は、このイメージの {n} 番目のセグメントではありません（署名・番号・セット識別子のいずれかが違います）':
        '{name} is not segment {n} of this image (the signature, number or set identifier differs)',
    'セクションのつながりが壊れています（offset={off}）': 'The chain of sections is broken (offset={off})',
    'セクション記述子のチェックサムが合いません（offset={off}）': 'The section descriptor checksum does not match (offset={off})',
    '{name} は別のイメージのセグメントです（セット識別子が {first} と違います）':
        '{name} is a segment of another image (its set identifier differs from {first})',

    # GUI
    'ボリュームを追加…': 'Add volumes…',
    '別のフォルダに保存した AFF4 のボリュームを選んで加えます': 'Select and add AFF4 volumes saved in other folders',
    '足りない AFF4 ボリュームを選択': 'Select the missing AFF4 volumes',
    'AFF4 ボリューム (*.aff4);;すべてのファイル (*)': 'AFF4 volumes (*.aff4);;All files (*)',
    '検証のとき、イメージファイルごとのハッシュも計算する（ファイルをもう一度読むので時間がかかります）':
        'When verifying, also compute the hash of each image file (takes longer: the files are read once more)',
    '計算する': 'Compute',
    '計算しない': 'Do not compute',
    '検証のとき、イメージファイルごとのハッシュも計算': 'When verifying, also compute the hash of each image file',
    '注意: {name} のコンテナ（ファイルごと）のハッシュを計算できませんでした: {err}':
        'Note: the container (per-file) hashes of {name} could not be computed: {err}',
    '保存先 {folder} が、始めたときと同じドライブであることを確かめられないため、新しいファイルやフォルダを作りません':
        'It cannot be confirmed that destination {folder} is the same drive as at the start, so no new file or folder is created',

    # Restore
    '入力の照合: {v}': 'Input check: {v}',
    '書き込む前にコピー元を最後まで読んで確かめる（時間がかかります）': 'Read the whole source before writing to check it (takes longer)',
    '読めない所や、イメージに記録されたハッシュとの不一致があれば、復元先に書き込まずに止めます':
        'If any part cannot be read or the hash recorded in the image does not match, stop without writing to the target',
    '{n} ファイル / 媒体サイズ {h} ({size} bytes)': '{n} file(s) / media size {h} ({size} bytes)',
    '入力イメージ内に記録されたハッシュが、読み出したデータと一致しません':
        'The hash recorded in the input image does not match the data read from it',
    '書き込み前の確認中': 'Checking before writing',
    '復元済み・入力不一致': 'Restored, input mismatch',
    '入力を確認しています（復元先にはまだ書き込みません）': 'Checking the input (nothing is written to the target yet)',
    '書き込む前に入力全体を読んで確かめています': 'Reading the whole input to check it before writing',
    '書き込む前に入力全体を読みました（{sec:.0f} 秒）': 'The whole input was read before writing ({sec:.0f} s)',
    '入力の照合       : {v}': 'Input check      : {v}',
    '  書き込み前の確認: 入力全体を読みました': '  Pre-write check: the whole input was read',
    '  書き込み前 {algo}: {computed}  {mark}': '  Before writing {algo}: {computed}  {mark}',
    '入力の大きさが 0 です': 'The input size is 0',
    '入力に記録された {algo} と、読んだデータの値が一致しないため、復元先には書き込みません':
        'The {algo} recorded in the input does not match the data read, so nothing is written to the target',
    '書き込む前に読んだ入力と、書き込み時に読んだ入力の {algo} が一致しません':
        'The {algo} of the input read before writing differs from the one read while writing',
    '入力を読めないため、復元先には書き込みません: {e}': 'The input cannot be read, so nothing is written to the target: {e}',
    '読み取り量が一致しません: {done} != {size}': 'The amount read does not match: {done} != {size}',
    '入力全体を読めないため、復元先には書き込みません: {e}': 'The whole input cannot be read, so nothing is written to the target: {e}',
    '{n} バイトのはずが {got} バイトでした（offset={off}）': 'Expected {n} bytes, got {got} bytes (offset={off})',

    # Batch / standalone verification
    '{name}: S-Imager の取得ログとして読めないため検証しません（{err}）':
        '{name}: not verified because it cannot be read as an S-Imager acquisition log ({err})',
    '{name}: {image} は {other} と同じイメージ・同じハッシュ・同じ大きさのため、1 回だけ検証します':
        '{name}: {image} has the same image, hashes and size as {other}, so it is verified once',
    '{name}: {image} について、{other} と記録されたハッシュまたは大きさが違います。両方の値で検証します':
        '{name}: the hashes or size recorded for {image} differ from {other}. It is verified against both',
    'ハッシュの記録の形が正しくありません': 'The recorded hashes are not in the right form',

    # Carbon re-audit (2026-12-19)
    '読み取り専用にした USB ディスク: {names}': 'USB disks made read-only: {names}',
    '読み取り専用にした USB ディスクも元に戻します': 'The USB disks made read-only are put back as well',
    '新しいディスクの扱い（SAN ポリシー）': 'How new disks are brought online (SAN policy)',
    '変更する前の状態': 'The state before it was changed',
    'ストリーム {urn} の {n} 番目のデータ（bevy）がどのボリュームにもありません':
        'Data block (bevy) {n} of stream {urn} is not in any volume',
    'ストリーム {urn} の {n} 番目のデータ（bevy）が、{a} と {b} で食い違います':
        'Data block (bevy) {n} of stream {urn} differs between {a} and {b}',
    '最後のセクションの記述子が壊れています（チェックサムが合いません）。ファイルが途中で切れている可能性があります':
        'The last section descriptor is damaged (its checksum does not match). The file may be cut short',
    '{name} はファイル名が Ex01 の分割の名前（.Ex01、.Ex02 …）になっていないため、残りのセグメントを探せません':
        '{name} is not named like an Ex01 segment (.Ex01, .Ex02, ...), so the other segments cannot be found',
    '    うち {size} は BitLocker の管理領域（ヘッダー・メタデータ）で、ファイルのデータではありません':
        '    {size} of it is BitLocker management area (header and metadata), not file data',
    '[メモリからの鍵の探索（メモリのイメージは保存していません）]':
        '[Key search in the memory (no memory image was saved)]',
    '  ドライバ       : {name} {ver}（サービス名 {svc}、SHA-256 {sha}）':
        '  Driver         : {name} {ver} (service name {svc}, SHA-256 {sha})',
    '  読み取り方式   : {mode}': '  Read method    : {mode}',
    '  読んだ範囲     : {size}（読めなかった部分 {bad}）': '  Range read     : {size} (unreadable {bad})',
    '  鍵の候補       : {n} 個（{sec:.0f} 秒）': '  Key candidates : {n} ({sec:.0f} s)',
    '  探せなかった理由: {err}': '  Why it could not be searched: {err}',
    '  システムの変更 : {time} {action}': '  System change  : {time} {action}',
    '注意: ディスクを開く鍵を確かめられなかったため、Windows が復号した状態で取得したボリュームがあります（{vols}）':
        'Note: the key that opens the disk could not be confirmed, so some volumes were taken decrypted by Windows ({vols})',
    'メモリから BitLocker の鍵を探しています（メモリは保存しません）':
        'Searching the memory for BitLocker keys (the memory is not saved)',
    'メモリから BitLocker の鍵を探します（メモリのイメージは保存しません）':
        'Searching the memory for BitLocker keys (no memory image is saved)',
    'メモリから鍵を探せませんでした: {err}': 'The memory could not be searched for keys: {err}',
    'メモリから AES の鍵の候補を {n} 個見つけました（{sec:.0f} 秒。メモリは保存していません）':
        'Found {n} AES key candidates in the memory ({sec:.0f} s; the memory was not saved)',
}
