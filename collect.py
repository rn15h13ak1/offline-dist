#!/usr/bin/env python3
"""
配る zip を集める
================
各ツールの書き出しの道具を動かし、できた zip をこのリポジトリに置いてコミットする。

  python3 collect.py                    tools.txt のすべて
  python3 collect.py <ツール名> ...      名前を付けたものだけ（tools.txt にあるもの）
  python3 collect.py --check            集めずに、このリポジトリ全体の漏れだけを検査する

集める場所は tools.txt の 2 列目に、兄弟のフォルダ（このリポジトリの親フォルダ）から見た相対パスで書く。
省けば <兄弟>/<ツール名>。リポジトリの中のサブフォルダでもよい。兄弟のフォルダは環境変数 OFFLINE_DIST_TOOLS で変えられる。

ツールごとに次を行い、どれかで落ちたらそのツールは書き換えない（他のツールは続ける）。
  1. 元のリポジトリが push 済みの main であることを確かめる（作業ツリーがきれい・main・origin/main と同じ）。
     集める場所がサブフォルダなら、それを含むリポジトリ全体を見る
  2. 集める場所の scripts/export_offline.py を、出力先を一時フォルダにして動かす
  3. 共通のファイル（common/）を足す。<ツール名>/ の下に update.bat・restore_version.bat・
     undo_changes.bat・undo_changes.py、直下の import.bat は common/offline_import.bat に置き換える。
     SOURCE.txt の content と COMMIT_MSG.txt を計算し直す。
     ツールの __version__ を読み（コードは動かさない）、SOURCE.txt の version= と COMMIT_MSG.txt に書く
  4. zip の中身を、展開した形で検査する（決まった語・git の user.email・$USER・$HOME）
  5. 中身が今の zip と同じなら何もしない
  6. 版を付け終えていることを確かめる（同じ番号が、いつも同じ中身を指すようにするため）。ツールの中身が今の zip と
     違えば版が上がっていること、CHANGELOG.md の Unreleased が空なこと、いちばん上の版の見出しが __version__ と同じこと
  7. zip を置き換えてコミットする
最後に、このリポジトリ全体（zip は展開した中身）に同じ検査を掛ける。

元のリポジトリには書かない。git は読むだけで、索引の更新も止める（GIT_OPTIONAL_LOCKS=0）。
origin/main は手元にある追跡ブランチを見る。fetch は元のリポジトリに書くため行わない。
push はしない。検査が通ったのを見てから、人が行う。
"""

import hashlib
import io
import os
import re
import subprocess
import sys
import tempfile
import zipfile

REPO = os.path.dirname(os.path.abspath(__file__))
TOOLS_LIST = "tools.txt"
EXPORT_SCRIPT = os.path.join("scripts", "export_offline.py")
TOP_FILES = ("import.bat", "SOURCE.txt", "COMMIT_MSG.txt")

# 共通のファイルの置き場。<ツール名>/ の下に足すものと、zip の直下の import.bat の元
COMMON_DIR = "common"
COMMON_IN_TOOL = ("update.bat", "restore_version.bat", "undo_changes.bat", "undo_changes.py")
COMMON_IMPORT = "offline_import.bat"
# ツールの書き出しの道具が直下に置く、仮の import.bat の目印の文。これを含めば、置き換えても注意を出さない
PLACEHOLDER_IMPORT_MARK = b"import.bat is only a placeholder"

# 書き出した zip を作り直すときの、zip の中の時刻（ツールの書き出しの道具と同じ）
ZIP_TIME = (1980, 1, 1, 0, 0, 0)

# 作業環境を指す語。大小を問わない。
# このファイルも検査に掛かるため、語そのものを書かずに分けて書く
FORBIDDEN = ("ws-" + "conventions", "propos" + "als", "cla" + "ude")

# ツールの版の書き方と、zip に書いてよい版の形（X.Y.Z。後ろに . - 英数字が続いてもよい）
VERSION_LINE = re.compile(r"""^__version__\s*(?::\s*\w+\s*)?=\s*(["'])(.*?)\1""", re.M)
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+[0-9A-Za-z.-]*")

# 変更履歴の見出し。[ ] は無くてもよく、後ろに日付などが続いてもよい
CHANGELOG = "CHANGELOG.md"
UNRELEASED_HEADING = re.compile(r"##\s+\[?unreleased\b", re.I)
VERSION_HEADING = re.compile(r"##\s+\[?(" + VERSION.pattern + r")\]?(?:\s|$)")

NAME = re.compile(r"^[A-Za-z0-9_.-]+$")


class CollectError(Exception):
    """そのツールを書き換えない理由。行の一覧を持つ"""

    def __init__(self, title, lines=()):
        Exception.__init__(self, title)
        self.title = title
        self.lines = list(lines)


# ---------------- git ----------------

def git(args, cwd):
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", LC_ALL="C")
    r = subprocess.run(["git"] + args, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode != 0:
        raise CollectError("git {} が失敗しました".format(args[0]),
                           r.stderr.decode("utf-8", "replace").splitlines())
    return r.stdout.decode("utf-8", "replace")


def tools_home():
    return os.environ.get("OFFLINE_DIST_TOOLS") or os.path.dirname(REPO)


def read_tools(repo=REPO):
    """[(ツール名, 集める場所)]。集める場所は兄弟のフォルダから見た相対パスで、省けばツール名"""
    tools = []
    with open(os.path.join(repo, TOOLS_LIST), encoding="utf-8") as f:
        for no, raw in enumerate(f, 1):
            cols = raw.split("#", 1)[0].split()
            if not cols:
                continue
            if len(cols) > 2:
                raise CollectError("{}:{}: 列が多すぎます。".format(TOOLS_LIST, no))
            name = cols[0]
            where = cols[1] if len(cols) == 2 else name
            if not NAME.match(name) or name in (".", ".."):
                raise CollectError("{}:{}: ツール名に使えない文字があります: {}".format(TOOLS_LIST, no, name))
            if not is_relative(where):
                raise CollectError("{}:{}: 集める場所は、/ で区切った相対パスで書いてください"
                                   "（絶対パス・..・\\ は使えません）: {}".format(TOOLS_LIST, no, where))
            tools.append((name, where))
    return tools


def is_relative(where):
    """/ で区切った相対パスか。絶対パス・ドライブ名・..・\\ を拒む（公開するリポジトリに絶対パスを入れないため）"""
    parts = where.split("/")
    return all(NAME.match(p) and p not in (".", "..") for p in parts)


# ---------------- 1. 元のリポジトリ ----------------

def check_source(src):
    """push 済みの main なら、そのコミットのハッシュを返す"""
    if not os.path.isdir(src):
        raise CollectError("ツールのリポジトリがありません: " + src)
    if not os.path.isfile(os.path.join(src, EXPORT_SCRIPT)):
        raise CollectError("書き出しの道具がありません: " + EXPORT_SCRIPT)
    dirty = git(["status", "--porcelain", "--untracked-files=normal"], src).splitlines()
    if dirty:
        raise CollectError("作業ツリーが汚れています。コミットして push してから集めてください。", dirty)
    branch = git(["rev-parse", "--abbrev-ref", "HEAD"], src).strip()
    if branch != "main":
        raise CollectError("main ではありません（今は {}）。".format(branch))
    head = git(["rev-parse", "HEAD"], src).strip()
    try:
        remote = git(["rev-parse", "--verify", "-q", "refs/remotes/origin/main"], src).strip()
    except CollectError:
        raise CollectError("origin/main がありません。push してから集めてください。")
    if head != remote:
        raise CollectError("main が origin/main と一致しません。push してから集めてください。",
                           ["main        " + head, "origin/main " + remote])
    return head


# ---------------- 2. 書き出す ----------------

def export(src, name, out_dir):
    """元のリポジトリの道具で zip を書き出し、そのバイト列を返す"""
    r = subprocess.run([sys.executable, "-B", os.path.join(src, EXPORT_SCRIPT), out_dir], cwd=src,
                       env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"),
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = r.stdout.decode("utf-8", "replace").splitlines()
    if r.returncode != 0:
        raise CollectError("書き出しが失敗しました（終了コード {}）。".format(r.returncode), output)
    path = os.path.join(out_dir, name + "-offline.zip")
    if not os.path.isfile(path):
        raise CollectError("書き出しは終わりましたが、zip がありません: " + os.path.basename(path), output)
    with open(path, "rb") as f:
        return f.read()


def read_entries(data):
    """{zip の中の相対パス: バイト列}"""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return {i.filename: z.read(i) for i in z.infolist() if not i.is_dir()}
    except zipfile.BadZipFile as e:
        raise CollectError("zip として読めません: {}".format(e))


def source_field(entries, key):
    text = entries.get("SOURCE.txt", b"").decode("ascii", "replace")
    for line in text.splitlines():
        if line.startswith(key + "="):
            return line[len(key) + 1:].strip()
    return None


def check_shape(entries, name):
    """直下に TOP_FILES、中身は <ツール名>/ の下"""
    missing = [f for f in TOP_FILES if f not in entries]
    if missing:
        raise CollectError("zip の直下に要るファイルがありません。", missing)
    if source_field(entries, "tool") != name:
        raise CollectError("SOURCE.txt の tool が {} ではありません。".format(name))
    if not source_field(entries, "content"):
        raise CollectError("SOURCE.txt に content がありません。")
    stray = sorted(n for n in entries if n not in TOP_FILES and not n.startswith(name + "/"))
    if stray:
        raise CollectError("zip の中に、決まった形の外のファイルがあります。", stray)


# ---------------- 3. 共通のファイル ----------------

def read_common(repo=REPO):
    """{common/ の中の名前: バイト列}"""
    common = {}
    for name in COMMON_IN_TOOL + (COMMON_IMPORT,):
        path = os.path.join(repo, COMMON_DIR, name)
        if not os.path.isfile(path):
            raise CollectError("共通のファイルがありません: {}/{}".format(COMMON_DIR, name))
        with open(path, "rb") as f:
            common[name] = f.read()
    return common


def common_hash(content, added):
    """書き出したときの content と、足したファイル（{zip の中の相対パス: バイト列}）から作る、新しい content"""
    h = hashlib.sha256(b"offline-common\0" + content.encode("ascii"))
    for rel in sorted(added):
        name = rel.encode("utf-8")
        h.update(len(name).to_bytes(8, "big") + name)
        h.update(len(added[rel]).to_bytes(8, "big") + added[rel])
    return h.hexdigest()[:7]


def set_content(entries, old, new):
    """SOURCE.txt の content と、COMMIT_MSG.txt の中身のハッシュ（Offline-Import: の行を含む）を new にする"""
    lines = entries["SOURCE.txt"].split(b"\n")
    key = b"content="
    lines = [key + new.encode("ascii") + (b"\r" if l.endswith(b"\r") else b"") if l.startswith(key) else l
             for l in lines]
    message = entries["COMMIT_MSG.txt"].decode("utf-8")
    if "Offline-Import: " + old not in message:
        raise CollectError("COMMIT_MSG.txt に「Offline-Import: {}」の行がありません。".format(old))
    entries["SOURCE.txt"] = b"\n".join(lines)
    entries["COMMIT_MSG.txt"] = message.replace(old, new).encode("utf-8")


def add_common(entries, name, common):
    """
    共通のファイルを足した entries と、注意の一覧を返す。
    <ツール名>/ の下に同じ名前のファイルがあれば、中身が共通のファイルと同じなら、そのまま（足さない）。
    違えば止める（ツールにまだ写しが残っている。移る途中の取り違えを防ぐ）。
    直下の import.bat は、ツールのものと違っても置き換える。仮の import.bat（目印の文を含む）でなければ、注意に挙げる
    """
    out = dict(entries)
    notes, differ, added = [], [], {}
    for f in COMMON_IN_TOOL:
        rel = name + "/" + f
        if rel not in entries:
            added[rel] = out[rel] = common[f]
        elif entries[rel] != common[f]:
            differ.append(rel)
    if differ:
        raise CollectError("ツールの中に、共通のファイル（{0}/）と違う写しがあります。ツールのリポジトリから"
                           "写しを消すか、{0}/ と同じ中身にしてください。".format(COMMON_DIR), differ)
    tool_import = entries["import.bat"]
    if tool_import != common[COMMON_IMPORT] and PLACEHOLDER_IMPORT_MARK not in tool_import:
        notes.append("直下の import.bat を、ツールの書き出したものから {}/{} に置き換えました。".format(
            COMMON_DIR, COMMON_IMPORT))
    out["import.bat"] = common[COMMON_IMPORT]
    if added:
        old = source_field(entries, "content")
        set_content(out, old, common_hash(old, added))
    return out, notes


def read_version(entries, name):
    """ツールの版。<ツール名>/version.py、無ければ <ツール名>/<- を _ にした名前>/__init__.py の __version__ を読む"""
    places = [name + "/version.py", "{}/{}/__init__.py".format(name, name.replace("-", "_"))]
    rel = next((p for p in places if p in entries), None)
    if rel is None:
        raise CollectError("版を書いたファイルがありません。", places)
    m = VERSION_LINE.search(entries[rel].decode("utf-8", "replace"))
    if not m:
        raise CollectError('版（__version__ = "X.Y.Z"）がありません: ' + rel)
    if not VERSION.fullmatch(m.group(2)):
        raise CollectError("版の形が X.Y.Z ではありません: {}: {}".format(rel, m.group(2)))
    return m.group(2)


def set_version(entries, version):
    """
    SOURCE.txt に version= の行を、COMMIT_MSG.txt の件名と Offline-Version: の行に版を書く（あれば置き換える）。
    content は変えない。Offline-Version: は Offline-Import: のすぐ後に置く（同じ段落でないと、git が
    trailer として読まない。import.bat が末尾に Offline-Upstream: の行を足すので、改行 1 つで終える）
    """
    source = entries["SOURCE.txt"]
    eol = b"\r\n" if b"\r\n" in source else b"\n"
    lines = [l for l in source.splitlines() if l and not l.startswith(b"version=")]
    lines.append(b"version=" + version.encode("ascii"))
    digest = source_field(entries, "content")
    marker = "Offline-Import: " + digest
    message = entries["COMMIT_MSG.txt"].decode("utf-8").splitlines()
    if marker not in message[1:]:
        raise CollectError("COMMIT_MSG.txt に「{}」の行がありません。".format(marker))
    message = [l for l in message if not l.startswith("Offline-Version:")]
    message[0] = "取り込み: {}（中身 {}）".format(version, digest)
    message.insert(message.index(marker) + 1, "Offline-Version: " + version)
    entries["SOURCE.txt"] = eol.join(lines) + eol
    entries["COMMIT_MSG.txt"] = ("\n".join(message).rstrip("\n") + "\n").encode("utf-8")


def zip_bytes(entries):
    """同じ entries なら同じバイト列。時刻・並び・作った OS・属性・圧縮の水準を、ツールの書き出しの道具とそろえる"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for rel in sorted(entries):
            info = zipfile.ZipInfo(rel, ZIP_TIME)
            info.create_system = 0
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, entries[rel], compresslevel=9)
    return buf.getvalue()


# ---------------- 4. 漏れの検査 ----------------

def leak_words(repo=REPO):
    """探す語（小文字）。決まった語と、実行した人の user.email・$USER・$HOME"""
    words = list(FORBIDDEN)
    try:
        words.append(git(["config", "user.email"], repo).strip())
    except CollectError:
        pass
    words.append(os.environ.get("USER", ""))
    words.append(os.environ.get("HOME", ""))
    return sorted({w.lower() for w in words if w and len(w) >= 3})


def is_zip(data):
    return data[:4] == b"PK\x03\x04"


def scan(rel, data, words, skip_line=None, depth=0):
    """見つけた所の一覧。テキストは行ごと、それ以外はバイト列で探す。zip（xlsx なども）は中を開いて探す"""
    hits = []
    if is_zip(data) and depth < 3:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for info in z.infolist():
                    if not info.is_dir():
                        hits += scan(rel + "!" + info.filename, z.read(info), words, skip_line, depth + 1)
            return hits
        except zipfile.BadZipFile:
            pass
    try:
        text = None if b"\0" in data else data.decode("utf-8")
    except UnicodeDecodeError:
        text = None
    if text is None:
        low = data.lower()
        for w in words:
            if w.encode("utf-8") in low:
                hits.append("{}: 「{}」（テキストでないファイル）".format(rel, w))
        return hits
    for no, line in enumerate(text.splitlines(), 1):
        if skip_line and skip_line(rel, line):
            continue
        low = line.lower()
        for w in words:
            if w in low:
                hits.append("{}:{}: 「{}」 {}".format(rel, no, w, line.strip()))
    return hits


def license_holder(rel, line):
    """LICENSE の著作権者の行は、利用者名でも意図して書く公開情報なので探さない"""
    return rel == "LICENSE" and line.startswith("Copyright ")


def check_repo(repo=REPO, words=None):
    """このリポジトリの追跡するファイル（無視されないもの）を検査し、見つけた所の一覧を返す"""
    words = leak_words(repo) if words is None else words
    out = git(["ls-files", "-z", "--cached", "--others", "--exclude-standard"], repo)
    hits = []
    for rel in sorted(n for n in out.split("\0") if n):
        path = os.path.join(repo, rel)
        if not os.path.isfile(path):
            continue
        with open(path, "rb") as f:
            hits += scan(rel, f.read(), words, license_holder)
    return hits


# ---------------- 5・6. 今の zip と比べ、版を確かめる ----------------

def zip_rel(name):
    return name + "/" + name + "-offline.zip"


def current_entries(repo, name):
    path = os.path.join(repo, zip_rel(name))
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as f:
        return read_entries(f.read())


def tool_files(entries, name):
    """ツールの中身。直下のファイルと、common/ から足すファイルを除く（共通のファイルだけの変更で、版を上げさせないため）"""
    common = {name + "/" + f for f in COMMON_IN_TOOL}
    return {rel: data for rel, data in entries.items() if rel not in TOP_FILES and rel not in common}


def version_numbers(version):
    """比べるための (X, Y, Z)。Z の後ろに続くものは見ない"""
    return tuple(int(n) for n in re.findall(r"[0-9]+", version)[:3])


def read_changelog(src):
    """(Unreleased に項目があるか, いちばん上の版の見出しの版)。版の見出しが無ければ None。見出しと空行は項目に数えない"""
    path = os.path.join(src, CHANGELOG)
    if not os.path.isfile(path):
        raise CollectError("{} がありません。".format(CHANGELOG))
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        lines = f.read().splitlines()
    unreleased, has_items, top = False, False, None
    for line in lines:
        if re.match(r"##\s", line):
            unreleased = bool(UNRELEASED_HEADING.match(line))
            m = VERSION_HEADING.match(line)
            if m and top is None:
                top = m.group(1)
        elif unreleased and line.strip() and not line.startswith("#"):
            has_items = True
    return has_items, top


def check_released(src, name, version, entries, current):
    """版を付け終えていなければ止める。current は今の zip の中身（無ければ None）"""
    reasons = []
    if current is not None and tool_files(current, name) != tool_files(entries, name):
        # 前の zip の SOURCE.txt には version= が無いことがあるので、ツールの __version__ から読む
        old = read_version(current, name)
        if version_numbers(version) <= version_numbers(old):
            reasons.append("中身が今の zip と違うのに、版が上がっていません（今の zip は {}、ツールは {}）".format(old, version))
    has_items, top = read_changelog(src)
    if has_items:
        reasons.append("{} の Unreleased に項目が残っています".format(CHANGELOG))
    if top != version:
        reasons.append("{} のいちばん上の版の見出し（{}）が、__version__（{}）と違います".format(
            CHANGELOG, top or "無し", version))
    if reasons:
        raise CollectError("版を付け終えていません。ツールのリポジトリで版を付けて、push してから集めてください。", reasons)


# ---------------- 7. 置き換えてコミットする ----------------

def commit_message(name, digest, version, head):
    return "chore({}): 配る zip を中身 {} にする\n\n版: {}\n元のコミット: {}\n".format(name, digest, version, head)


def replace_and_commit(repo, name, data, message):
    rel = zip_rel(name)
    path = os.path.join(repo, rel)
    old = None
    if os.path.isfile(path):
        with open(path, "rb") as f:
            old = f.read()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
    try:
        git(["add", "--", rel], repo)
        git(["commit", "-q", "-m", message, "--", rel], repo)
    except CollectError:
        # コミットできなければ、前の zip に戻す
        if old is None:
            git(["rm", "-q", "--cached", "--ignore-unmatch", "--", rel], repo)
            os.remove(path)
        else:
            with open(path, "wb") as f:
                f.write(old)
            git(["add", "--", rel], repo)
        raise


# ---------------- まとめ ----------------

def collect_one(name, repo=REPO, home=None, words=None, where=None, notes=None):
    """1 つのツールを集める。where は兄弟のフォルダから見た集める場所（省けばツール名）。
    '更新' か '変わりなし' を返す。落ちれば CollectError。notes を渡せば、止めない注意を書き足す"""
    common = read_common(repo)
    src = os.path.join(home or tools_home(), *(where or name).split("/"))
    head = check_source(src)
    with tempfile.TemporaryDirectory() as tmp:
        data = export(src, name, tmp)
    # 書き出しが元のリポジトリを変えていないこと
    if git(["status", "--porcelain", "--untracked-files=normal"], src).strip() or \
            git(["rev-parse", "HEAD"], src).strip() != head:
        raise CollectError("書き出しの後で、元のリポジトリが変わりました。書き出しの道具を確かめてください。")
    entries = read_entries(data)
    check_shape(entries, name)
    entries, added_notes = add_common(entries, name, common)
    if notes is not None:
        notes.extend(added_notes)
    version = read_version(entries, name)
    set_version(entries, version)
    words = leak_words(repo) if words is None else words
    hits = []
    for rel in sorted(entries):
        hits += scan(rel, entries[rel], words)
    if hits:
        raise CollectError("zip の中に、公開できない記述があります。元のリポジトリを直してください。", hits)
    current = current_entries(repo, name)
    if current == entries:
        return "変わりなし"
    check_released(src, name, version, entries, current)
    replace_and_commit(repo, name, zip_bytes(entries),
                       commit_message(name, source_field(entries, "content"), version, head))
    return "更新"


def print_error(e):
    print("  NG: " + e.title)
    for line in e.lines:
        print("    " + line)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv == ["--check"]:
        names, listed = [], {}
    elif any(a.startswith("-") for a in argv):
        print("使い方: python3 collect.py [<ツール名> ...] | --check")
        return 2
    else:
        try:
            listed = dict(read_tools())
        except CollectError as e:
            print(e.title)
            return 2
        names = argv or list(listed)
        unknown = [n for n in names if n not in listed]
        if unknown:
            print("{} に無い名前です: {}".format(TOOLS_LIST, " ".join(unknown)))
            return 2
    failed = False
    for name in names:
        print(name)
        notes = []
        try:
            status = collect_one(name, where=listed[name], notes=notes)
            for note in notes:
                print("  注意: " + note)
            print("  " + status)
        except (CollectError, OSError) as e:
            failed = True
            print_error(e if isinstance(e, CollectError) else CollectError(str(e)))
    print("このリポジトリ全体の検査")
    try:
        hits = check_repo()
    except CollectError as e:
        print_error(e)
        return 1
    if hits:
        print_error(CollectError("公開できない記述があります。", hits))
        return 1
    print("  OK")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
