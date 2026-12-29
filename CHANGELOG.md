# 変更履歴

このリポジトリの変更を記録します。形式は [Keep a Changelog](https://keepachangelog.com/ja/1.1.0/) に従います。
置いている zip の更新は、ここには書きません（コミットの履歴に残ります）。

## [Unreleased]

### 追加

- `common/`: どのツールの zip にも入れる共通のファイル（`update.bat`・`undo_changes.bat`・`undo_changes.py`・
  `offline_import.bat`）。`collect.py` が集めるときに `<ツール名>/` の下へ足し、直下の `import.bat` を置き換えて、
  `SOURCE.txt` の `content=` を計算し直す。ツールの中に同じ名前で違う中身のファイルがあれば止める
- 配るツールに docmold・tool_launcher を足した
- 配るツールに path_lister を足した
- 配るツールに backlog_kit を足した
- 配るツールに webcollector を足した
- 配るツールに workbench（作業台）を足した。ほかのツールと同じ置き場に取り込み、隣に並んだツールを指す
- 配るツールに table_mapper を足した。表の JSON の列を写像の定義に従って直す。作業台の写像の段からも使う
- 配るツールに file_ops を足した。ZIP の解凍・コピー・エクスプローラーで開くを持ち、作業台のつなぎの段からも使う
- 配るツールに workflow-manager を足した。仕事をステップに並べ、ブラウザの画面から動かす。1 つだけで動く
- `import_all.bat`: 持ち込み先で、持ち込んだツールの `import.bat` を順にまとめて動かす。
  Git のリポジトリの置き場と取り込むツールは、持ち込み先で書き換える定義 `import_all.txt` に書く
  （初回に見本 `import_all.example.txt` から作る）。ツールごとに置き場を変えられ、zip が無いツールは飛ばす
- `update_all.bat`: ツールを clone したフォルダの隣に置き、各ツールの `update.bat` を順にまとめて動かす。
  失敗したツールは、確かめてから `undo_changes.bat` で変更を退避して元に戻し、もう一度更新する
- 取り込んだ版の番号の記録。`collect.py` がツールの `__version__` を読んで `SOURCE.txt` の `version=` と
  `COMMIT_MSG.txt` の `Offline-Version:` に書き、`import.bat` がコミットに残す。版が読めないツールは集めない。
  中身のハッシュ（`content=`）の計算には入れない。番号が付くのは、この後に集めた zip から
- `common/restore_version.bat`: ツールを clone したフォルダを、前に取り込んだ版に戻す。どのツールの zip にも、
  `update.bat` の隣に入れる。版の番号か中身のハッシュで選ぶ。戻るのはそのフォルダだけで、共有の Git のリポジトリには
  書かない。`update.bat` で最新に進む。手元の変更やコミット、Git が扱わないファイルを失わせるときは、何も変えずに止まる

### 変更

- `import_all.bat`・`update_all.bat`: 環境変数 `BAT_NO_ASK` が `1` のとき、途中で何も聞かず、成功ならキーを待たずに終わる。
  ほかのプログラムから確認なしで動かしても、最後の `pause` などで止まっていたため。失敗（終了コードが 0 以外）なら、
  結果を読めるように、最後に 1 回だけキーを待って窓を残す。答えが要る所は、何も壊さない方にする。
  `import_all.bat` は、`import_all.txt` が無いとき・置き場がまだ無いツール・競合を失敗にし、`update_all.bat` は、失敗したツールの
  変更を戻さずに、止めたツールを起こし直す。値が無いときの動きは変わらない。2 つとも、手で置き直す
- `update_all.bat`: 動いているツールを更新の直前に止め、最後に起こし直す。止められるのは、フォルダの直下に
  `stop-<名前>.bat` と `<名前>.bat` の組が 1 つだけあるツール。止められなかったツールは更新せずに飛ばし、最後に `[SKIP]` と出して
  終了コードを 1 にする。`update_all.bat` は自動では新しくならないので、手で置き直す（新しいものは、中に `STOP_TELL` の字がある）
- `collect.py`: 版を付け終えていないツールは集めない。ツールの中身が今の zip と違うのに版が上がっていない・
  ツールの `CHANGELOG.md` の `Unreleased` に項目がある・いちばん上の版の見出しが `__version__` と違う、のどれかで止める。
  同じ番号で中身の違う zip を配ると、`restore_version.bat` で戻したい中身を選べないため。
  共通のファイル（`common/`）だけの変更は、番号が同じでも集められる
- `import.bat`（`common/offline_import.bat`）: 版の番号を表示に添える。番号なしで取り込んだものと同じ中身の、番号の付いた
  zip なら、止めずに番号を書くコミットを積む
- `import_all.bat`: 最後の一覧に版の番号を添え、ツールの間を `, ` で区切る
- `collect.py`: ツールの書き出した直下の `import.bat` が仮のもの（目印の文 `import.bat is only a placeholder` を含む）なら、
  `common/offline_import.bat` に置き換えても注意を出さない。目印の無い違うものなら、今までどおり注意を出す

### 削除

- 配るツールから backlog_issue_sheet・backlog_issue_cloner・backlog_change_log・backlog_report・excel_to_backlog を外し、
  その zip を消した。5 つは backlog_kit にまとまった
- 配るツールから tool_launcher を外し、その zip を消した。引退したため（各ツールのメニューと workbench に置き換わった）
- 配るツールから backlog_kit・file_ops・path_lister・table_mapper・workbench を外し、その zip を消した。
  取り込み済みのリポジトリと clone は、そのまま使える

## [0.2.0] - 2026-10-10

### 追加

- 配るツールに backlog_change_log・backlog_report・excel_to_backlog を足した。
  ツールをまとめたリポジトリのサブフォルダから集める

## [0.1.0] - 2026-10-10

### 追加

- 持ち込む zip を置くリポジトリを作った。持ち込む端末がリポジトリの全量を受け取るとファイル数が多く、
  持ち込みのウイルスチェックが長くかかったため、検査を通した zip 1 つだけを配る形にした
- `collect.py`: ツールのリポジトリの書き出しの道具を動かして zip を集め、中身が変わったときだけコミットする。
  ツールのリポジトリが push 済みの `main` でなければ集めない。配る版を、その履歴でたどれるようにするため
- `collect.py` の漏れの検査: zip を展開した中身と、このリポジトリ全体に、作業環境を指す決まった語・
  実行した人のメールアドレス・ユーザー名・ホームのパスが無いことを確かめる。圧縮した後の zip は
  文字列の検索で中が見えないため、展開した形で見る。xlsx のように中が zip のファイルも開いて見る
- 最初に集めるツールは backlog_issue_sheet
- 集めるツールに backlog_issue_cloner と file_sync_checker を足した
- `tools.txt` の 2 列目に、集める場所を書けるようにした。兄弟のフォルダから見た相対パスで、
  リポジトリの中のサブフォルダも指せる。省けば今までどおり、名前と同じ兄弟のフォルダから集める。
  絶対パス・`..`・`\` は拒む（このリポジトリは公開するため）
- backlog_issue_sheet と backlog_issue_cloner は、ツールをまとめたリポジトリのサブフォルダから集めるようにした。
  元のリポジトリから移ったため。zip の中身は変わらない
