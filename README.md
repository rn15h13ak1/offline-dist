# offline-dist

インターネットに接続できない環境へ持ち込む、業務ツールの zip を置くリポジトリです。
ツールごとに zip が 1 つあり、持ち込むのはその zip だけです。

## 目次

1. [置いているツール](#置いているツール)
2. [持ち込む手順](#持ち込む手順)
3. [まとめて取り込む](#まとめて取り込む)
4. [まとめて更新する](#まとめて更新する)
5. [前の版に戻す](#前の版に戻す)
6. [zip を集める（配る人向け）](#zip-を集める配る人向け)
7. [ファイル構成](#ファイル構成)
8. [ライセンス](#ライセンス)

---

## 置いているツール

| ツール | zip |
|---|---|
| docmold | `docmold/docmold-offline.zip` |
| file_sync_checker | `file_sync_checker/file_sync_checker-offline.zip` |
| webcollector | `webcollector/webcollector-offline.zip` |
| workflow-manager | `workflow-manager/workflow-manager-offline.zip` |

一覧の元は [`tools.txt`](tools.txt) です。

workflow-manager は、サイトから取る・Excel を読み書きする・Backlog に書き込む、といった仕事をステップに並べ、
ブラウザの画面から動かすツールです。ほかのツールは要らず、1 つだけで動きます。
Python 3.11 以上と、PyYAML・openpyxl・tqdm を使います（Anaconda3 に入っています）。サイトを扱うときは Playwright と Edge も使います。
設定と API キーは、持ち込む先のデータのフォルダに作り、zip には入りません。Windows での確かめは、これからです。

---

## 持ち込む手順

1. GitHub のこのリポジトリの画面で、持ち込むツールの `<ツール名>/<ツール名>-offline.zip` を開き、
   「Download raw file」で落とします。公開しているので、ログインは要りません
2. 落とした zip を、持ち込む先へ移します
3. 持ち込んだ先で zip を展開し、中の `import.bat` をダブルクリックします（Git for Windows が要ります）
4. Git のリポジトリの置き場を聞かれるので、入力して Enter を押します（例 `\\fileserver\share\git`）。
   初回は `<ツール名>.git` を作ってよいかを聞かれるので、`Y` を入力します。
   2 回目からは、前回との差分を 1 つのコミットにして積みます

取り込んだ後の clone と更新の手順は、zip の中の `<ツール名>/README.md` にあります。

**zip の名前は変わりません。** 新しい版を集めると、同じ名前の zip を置き換えます。
版は、zip の中の `SOURCE.txt` の `version=`（ツールのバージョン番号）と `content=`（中身のハッシュ）で分かります。
取り込むと、同じ 2 つがコミットのメッセージに `Offline-Version:` と `Offline-Import:` の行で残ります。
版の番号が付くのは、`version=` を書くようにした後に集めた zip からです。それより前の zip は、番号なしで今までどおり取り込めます。
番号なしで取り込んだものと同じ中身の、番号の付いた zip を取り込むと、番号を書くためのコミットを 1 つ積みます。
更新したツールの zip だけを持ち込めば足ります。

---

## まとめて取り込む

いくつものツールを持ち込んだときは、`import_all.bat` で各ツールの `import.bat` を順に動かせます。

1. `import_all.bat` と `import_all.example.txt` を、持ち込む zip と一緒に落として、持ち込む先の 1 つのフォルダに置きます。
   zip は展開しません
2. `import_all.bat` をダブルクリックします。初回は `import_all.example.txt` を写した `import_all.txt` を作り、
   メモ帳で開いて止まります
3. `import_all.txt` を書き換えて保存し、もう一度 `import_all.bat` をダブルクリックします

`import_all.txt` が、持ち込み先で書き換える定義です。行頭が `#` の行は読みません（行の途中の `#` は注釈になりません）。

```
# Git のリポジトリの置き場（各ツールの import.bat に渡す）
ROOT=\\fileserver\share\git
# zip を置いたフォルダ。省けば import_all.bat と同じフォルダ
ZIPDIR=D:\持ち込み
# ROOT に取り込む
file_sync_checker
# このツールだけ別の置き場に取り込む
docmold=\\other\share\git
# 行頭に # を付けたツールは取り込まない
# webcollector
```

- ツールは書いた順に取り込みます。zip が見つからないツールは飛ばすので、更新したツールの zip だけを持ち込めば足ります
- zip は `<ツール名>-offline.zip` と `<ツール名>\<ツール名>-offline.zip` の順に探します
- zip は一時フォルダに展開し、終われば消します
- 置き場を作ってよいか（`Y`）や、競合したときの `KEEP` は、各ツールの `import.bat` がそのまま聞きます
- 最後に、取り込めたもの・失敗したもの・飛ばしたものを、版の番号を添えて並べます（例 `docmold 0.53.0`）
- `import_all.txt` は見本から作った後は書き換えません。新しい見本を持ち込んでも、書き換えた定義は残ります。
  見本にツールが増えたら、`import_all.txt` に行を足します

---

## まとめて更新する

いくつものツールを clone して使っているときは、`update_all.bat` で各ツールの `update.bat` を順に動かせます。

1. `update_all.bat` を落として、ツールを clone したフォルダの隣（同じ親フォルダ）に置きます
2. `update_all.bat` をダブルクリックします

```
C:\tools\
├── update_all.bat
├── docmold\              git clone したもの
└── file_sync_checker\    git clone したもの
```

- 隣のフォルダのうち、`.git`・`update.bat`・`undo_changes.bat` があるものを、名前の順に更新します
- 動いているツールは、更新の直前に止め、最後に起こし直します。動いていなかったツールは起こしません。
  止められるのは、フォルダの直下に `stop-<名前>.bat` と `<名前>.bat` の組が 1 つだけあるツールです（例 workflow-manager）。
  組が無いツールと 2 つ以上あるツール、共有フォルダ（`\\` で始まる場所）に置いたツールは、止めずに更新だけします
- 仕事の途中などで止められなかったツールは、更新せずに飛ばし、最後に `[SKIP]` と出します。ほかのツールは更新します。
  仕事が終わってから、もう一度動かしてください
- 更新に失敗したツールがあれば並べて、`Y` を入力するか聞きます。`Y` なら、そのツールごとに `undo_changes.bat` を動かし
  （変えたファイルを、そのツールのフォルダの `backup\<日時>\` に退避してから元に戻す）、もう一度 `update.bat` を動かします。
  Git が扱わないファイル（設定・`.venv\` など）には触れません。止めたツールは、答えるまで止まったままです。
  `Y` のほかを答えても、更新に失敗していても、起こし直します
- 最後に、更新できたもの（`[OK]`）・失敗したもの（`[NG]`）・飛ばしたもの（`[SKIP]`）を並べます。
  失敗したものか飛ばしたものがあれば、終了コードは 1 です
- 引数にツールの名前を書くと、そのツールだけを更新します（例 `update_all.bat docmold file_sync_checker`）
- 名前に空白を含むフォルダは飛ばします

**`update_all.bat` は、自動では新しくなりません。** clone したフォルダの外にあるためです。新しいものを落として、手で置き直してください。
止めて起こし直すようになったものかは、メモ帳で開き、中に `STOP_TELL` の字があるかで見分けられます。
前のものは、動いているツールを止めずに更新します。

---

## 前の版に戻す

更新した版に問題があったときは、clone したフォルダの中の `restore_version.bat` で、前に取り込んだ版に戻せます。
`restore_version.bat` は、各ツールの `update.bat` の隣にあります。

1. ツールを clone したフォルダで、`restore_version.bat` をダブルクリックします
2. 取り込みの一覧が新しい順に出るので、戻す版の番号を入力します。`*` の付いた行が、このフォルダの今の版です。
   番号が `-` の取り込みは、`Contents` の列の 7 文字（中身のハッシュ）で指定します
3. 変わるファイルが出るので、確かめて `Y` を入力します

```
    Date        Contents  Version
 *  2026-12-20  bbbbbbb   0.53.0
    2026-12-14  aaaaaaa   0.52.0
    2026-12-01  1234567   -
```

版は引数でも渡せます（例 `restore_version.bat 0.52.0`）。`Y` の確かめは、引数で渡しても聞きます。

- **戻るのは、そのフォルダだけです。** 共有の Git のリポジトリには何も書かないので、ほかの人には影響しません
- **`update.bat` か `update_all.bat` を動かすと、最新の版に進みます。** 戻したままにする間は、動かさないでください
- Git が追跡するファイルは、すべてその版を取り込んだ時点に戻ります。`config.example.yaml` も戻り、後の版で増えたファイルは
  消えます。Git が扱わないファイル（設定・出力・`.venv\` など）には触れません
- 手元で変えたファイルや、手元だけのコミットがあるとき、戻す版のファイルと同じ名前のものを自分で置いてあるときは、
  何も変えずに止まります
- 同じ番号や同じ中身の取り込みがいくつもあれば、一番新しいものに戻します
- 使えるのは、`restore_version.bat` の入った zip を取り込み、`update.bat` で更新した後からです。
  それより前の版に戻すと `restore_version.bat` は無くなりますが、`update.bat` で最新に進めば、また入ります
- 全員分を戻したいときは、前の版の zip を取り込み直します（`import.bat` が拒むのは、最後に取り込んだものと同じ zip だけです）

---

## zip を集める（配る人向け）

各ツールのリポジトリを、このリポジトリと同じフォルダに並べて置きます（Python 3.10 以上が要ります）。

```bash
python3 collect.py                    # tools.txt のすべて
python3 collect.py docmold            # 名前を付けたものだけ
python3 collect.py --check            # 集めずに、このリポジトリ全体の検査だけ
```

ツールのリポジトリを別の所に並べているときは、環境変数 `OFFLINE_DIST_TOOLS` にそのフォルダを入れます。

`tools.txt` には 1 行に 1 つ、ツールの名前を書きます。名前は zip を置くフォルダ名を兼ねます。
2 列目に、集める場所を書けます。兄弟のフォルダ（このリポジトリの親フォルダ）から見た、`/` で区切った相対パスです。
いくつかのツールをまとめたリポジトリの、サブフォルダも指せます。省けば、名前と同じ兄弟のフォルダから集めます。

```
sample_tool                                 # 兄弟の sample_tool/ から
other_tool    tool-suite/tools/other_tool   # 兄弟の tool-suite/ の中の tools/other_tool/ から
```

絶対パス・`..`・`\` を含む場所は拒みます（このリポジトリは公開するため、絶対パスを書かない）。

ツールごとに次を行い、どれかで止まったら、そのツールの zip は書き換えません。

1. ツールのリポジトリが、push 済みの `main` であることを確かめる（作業ツリーがきれい・`main`・`origin/main` と同じ）。
   配る版を、ツールのリポジトリの履歴でたどれるようにするためです。集める場所がサブフォルダなら、それを含むリポジトリ全体を見ます
2. 集める場所の `scripts/export_offline.py` で、一時フォルダへ zip を書き出す。ツールのリポジトリには書きません
3. このリポジトリの `common/` にある共通のファイルを足す。`<ツール名>/` の下に `update.bat`・`restore_version.bat`・
   `undo_changes.bat`・`undo_changes.py` を入れ、直下の `import.bat` を `common/offline_import.bat` に置き換える。
   `SOURCE.txt` の `content=` と `COMMIT_MSG.txt` の中身のハッシュは、書き出したときの値と足したファイルから計算し直します。
   ツールの中に同じ名前のファイルがあれば、中身が `common/` と同じならそのまま使い、違えば止めます。
   続けて、ツールの `__version__` を `<ツール名>/version.py` から読み、`SOURCE.txt` の `version=` と `COMMIT_MSG.txt` に書きます。
   `version.py` が無ければ、`<ツール名>/<ツール名の - を _ にしたもの>/__init__.py` から読みます。
   版が無いか、`X.Y.Z` の形（後ろに `.`・`-`・英数字が続いてもよい）でなければ止めます
4. zip を展開した中身に、作業環境を指す決まった語・実行した人のメールアドレス（`git config user.email`）・
   ユーザー名・ホームのパスが無いことを確かめる。xlsx のように中が zip のファイルは、その中も見ます
5. 中身が今の zip と同じなら何もしない
6. 版を付け終えていることを確かめる。次のどれかが外れたら止めます
   - ツールの中身が今の zip と違うなら、`__version__` が今の zip のものより大きい（`X.Y.Z` を数として比べます）。
     `common/` から足すファイルと直下のファイルは比べないので、共通のファイルだけの変更なら、番号が同じでも集められます
   - 集める場所の `CHANGELOG.md` の `Unreleased` に項目が無い（空の見出しだけならよい）
   - `CHANGELOG.md` のいちばん上の版の見出しが `__version__` と同じ
7. zip を置き換えて、`chore(<ツール名>): 配る zip を中身 <ハッシュ> にする` でコミットする。
   本文に、版の番号と、ツールのリポジトリの元のコミットを書きます

**ツールの版は、集める直前に付けます。** それまでの直しは、ツールの `CHANGELOG.md` の `Unreleased` に積んでおきます。
同じ番号で中身の違う zip を配ると、[前の版に戻す](#前の版に戻す)ときに、戻したい中身を番号で選べないためです。
6 で止まったら、ツールのリポジトリで `__version__` を上げ、`Unreleased` の項目をその版の見出しの下へ移し、push してから集め直します。

最後に、このリポジトリ全体（置いた zip は展開した中身）にも同じ検査を掛けます。
`collect.py` は push しません。

テストは標準ライブラリだけで動きます。一時フォルダに偽のツールを作って確かめます。

```bash
python3 -m unittest discover -s tests
```

---

## ファイル構成

```
offline-dist/
├── README.md               この文書
├── LICENSE                 MIT ライセンス。置いている zip にも及びます
├── CHANGELOG.md            変更履歴
├── tools.txt               集めるツールの一覧
├── collect.py              zip を集める
├── common/                 どのツールの zip にも入れる共通のファイル
│   ├── update.bat          clone したフォルダを更新する（git pull --ff-only）
│   ├── restore_version.bat clone したフォルダを前に取り込んだ版に戻す
│   ├── undo_changes.bat    手元の変更を退避して元に戻す（undo_changes.py を動かす）
│   ├── undo_changes.py
│   └── offline_import.bat  zip の直下の import.bat になる
├── import_all.bat          持ち込み先で、各ツールの import.bat をまとめて動かす
├── import_all.example.txt  import_all.bat の定義の見本
├── update_all.bat          clone したツールの update.bat をまとめて動かす（動いているものは止めて、起こし直す）
├── tests/
│   ├── test_collect.py          collect.py のテスト
│   ├── test_import_all.py       直下の bat の形と、見本のテスト
│   └── test_restore_version.py  取り込みと版戻しの、git の動きのテスト
└── <ツール名>/
    └── <ツール名>-offline.zip
```

---

## ライセンス

[MIT License](LICENSE)。置いている zip の中身にも及びます（zip には `LICENSE` を入れていません）。
