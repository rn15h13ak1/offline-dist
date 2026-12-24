"""
collect.py のテスト。一時フォルダに偽のツール（小さな export_offline.py を持つリポジトリ）と
その push 先、配布用のリポジトリを作って動かす。本物のツールのリポジトリには触れない。
"""

import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import collect  # noqa: E402

# 偽のツールの書き出しの道具。content/ の下を <ツール名>/ の下に入れ、直下に決まった 3 つを置く
FAKE_EXPORT = r'''
import hashlib, os, sys, zipfile
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
name = os.path.basename(root)
if os.path.exists(os.path.join(root, "FAIL")):
    print("NG: 書き出せません")
    sys.exit(1)
files = {}
base = os.path.join(root, "content")
for dirpath, _, names in os.walk(base):
    for n in names:
        p = os.path.join(dirpath, n)
        files[os.path.relpath(p, base).replace(os.sep, "/")] = open(p, "rb").read()
h = hashlib.sha256()
for rel in sorted(files):
    h.update(rel.encode() + b"\0" + files[rel])
digest = h.hexdigest()[:7]
entries = {"import.bat": b"@echo off\r\n",
           "SOURCE.txt": ("tool=%s\r\ncontent=%s\r\nkeep=\r\n" % (name, digest)).encode(),
           "COMMIT_MSG.txt": ("import %s\n\nOffline-Import: %s\n" % (digest, digest)).encode()}
for rel in files:
    entries[name + "/" + rel] = files[rel]
os.makedirs(sys.argv[1], exist_ok=True)
with zipfile.ZipFile(os.path.join(sys.argv[1], name + "-offline.zip"), "w") as z:
    for rel in sorted(entries):
        z.writestr(zipfile.ZipInfo(rel, (1980, 1, 1, 0, 0, 0)), entries[rel])
'''

EMAIL = "someone@example.test"
FAKE_HOME = "/home/someone-test"  # check-privacy:ignore 架空のホーム
# 配布用のリポジトリの common/ に置く、偽の共通のファイル
COMMON = {
    "update.bat": b"@echo off\r\nrem update\r\n",
    "restore_version.bat": b"@echo off\r\nrem restore\r\n",
    "undo_changes.bat": b"@echo off\r\nrem undo\r\n",
    "undo_changes.py": b"print('undo')\n",
    "offline_import.bat": b"@echo off\r\nrem common import\r\n",
}
CHANGELOG = "# 変更履歴\n\n## [Unreleased]\n\n## [{}] - 2026-01-01\n\n### 追加\n\n- 足した\n"
WORDS = ["someone@example.test", "someone-test", FAKE_HOME] + list(collect.FORBIDDEN)


def git(cwd, *args):
    return subprocess.run(["git"] + list(args), cwd=cwd, check=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE).stdout.decode("utf-8")


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode("utf-8"))


def read(path):
    with open(path, "rb") as f:
        return f.read()


def fake_xlsx(core):
    """docProps/core.xml を持つ、xlsx に似た zip"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("docProps/core.xml", core)
    return buf.getvalue()


class Base(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        gitconfig = os.path.join(self.tmp, "gitconfig")
        write(gitconfig, "[user]\n\tname = t\n\temail = {}\n[init]\n\tdefaultBranch = main\n".format(EMAIL))
        env = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": gitconfig, "GIT_CONFIG_NOSYSTEM": "1",
                                           "HOME": FAKE_HOME, "USER": "someone-test"})
        env.start()
        self.addCleanup(env.stop)
        self.home = os.path.join(self.tmp, "tools")
        self.dist = os.path.join(self.tmp, "dist")
        os.makedirs(self.dist)
        git(self.dist, "init", "-q")
        for name, data in COMMON.items():
            write(os.path.join(self.dist, collect.COMMON_DIR, name), data)
        git(self.dist, "add", "-A")
        git(self.dist, "commit", "-q", "-m", "init")
        self.src = self.make_tool("fake")

    def make_tool(self, name):
        src = os.path.join(self.home, name)
        remote = os.path.join(self.tmp, name + ".git")
        os.makedirs(src)
        git(self.tmp, "init", "-q", "--bare", remote)
        git(src, "init", "-q")
        write(os.path.join(src, "scripts", "export_offline.py"), FAKE_EXPORT)
        write(os.path.join(src, "content", "README.md"), "# fake\n\n使い方\n")
        write(os.path.join(src, "content", "version.py"), '__version__ = "1.2.3"\n')
        write(os.path.join(src, "CHANGELOG.md"), CHANGELOG.format("1.2.3"))
        git(src, "add", "-A")
        git(src, "commit", "-q", "-m", "first")
        git(src, "remote", "add", "origin", remote)
        git(src, "push", "-q", "-u", "origin", "main")
        return src

    def commit_and_push(self, rel, data, push=True):
        write(os.path.join(self.src, rel), data)
        git(self.src, "add", "-A")
        git(self.src, "commit", "-q", "-m", "change")
        if push:
            git(self.src, "push", "-q")

    def release(self, version):
        """ツールに版を付けて push する"""
        write(os.path.join(self.src, "content", "version.py"), '__version__ = "{}"\n'.format(version))
        self.commit_and_push("CHANGELOG.md", CHANGELOG.format(version))

    def collect(self, name="fake", notes=None):
        return collect.collect_one(name, repo=self.dist, home=self.home, words=WORDS, notes=notes)

    def entries(self, name="fake"):
        return collect.read_entries(read(self.zip_path(name)))

    def change_common(self, name, data):
        write(os.path.join(self.dist, collect.COMMON_DIR, name), data)
        git(self.dist, "commit", "-q", "-am", "common")

    def commits(self):
        return int(git(self.dist, "rev-list", "--count", "HEAD").strip())

    def zip_path(self, name="fake"):
        return os.path.join(self.dist, name, name + "-offline.zip")

    def assert_refused(self, title_part):
        before = self.commits()
        old = read(self.zip_path()) if os.path.exists(self.zip_path()) else None
        with self.assertRaises(collect.CollectError) as cm:
            self.collect()
        self.assertIn(title_part, cm.exception.title)
        self.assertEqual(self.commits(), before)
        now = read(self.zip_path()) if os.path.exists(self.zip_path()) else None
        self.assertEqual(now, old)
        return cm.exception


class CollectTest(Base):

    def test_first_collect_commits_zip(self):
        self.assertEqual(self.collect(), "更新")
        self.assertTrue(os.path.isfile(self.zip_path()))
        msg = git(self.dist, "log", "-1", "--format=%B")
        head = git(self.src, "rev-parse", "HEAD").strip()
        digest = collect.source_field(collect.read_entries(read(self.zip_path())), "content")
        self.assertTrue(msg.startswith("chore(fake): 配る zip を中身 {} にする\n".format(digest)))
        self.assertIn("\n\n版: 1.2.3\n元のコミット: " + head, msg)
        self.assertEqual(git(self.dist, "status", "--porcelain"), "")

    def test_same_content_makes_no_commit(self):
        self.collect()
        before = self.commits()
        self.assertEqual(self.collect(), "変わりなし")
        self.assertEqual(self.commits(), before)
        self.assertEqual(git(self.dist, "status", "--porcelain"), "")

    def test_same_content_after_unrelated_commit_makes_no_commit(self):
        self.collect()
        before = self.commits()
        self.commit_and_push("tests/test_x.py", "pass\n")   # zip に入らないものだけを変える
        self.assertEqual(self.collect(), "変わりなし")
        self.assertEqual(self.commits(), before)

    def test_changed_content_commits_again(self):
        self.collect()
        before = self.commits()
        self.commit_and_push("content/README.md", "# fake\n\n変えた\n")
        self.release("1.2.4")
        self.assertEqual(self.collect(), "更新")
        self.assertEqual(self.commits(), before + 1)

    def test_source_is_not_changed(self):
        head = git(self.src, "rev-parse", "HEAD")
        self.collect()
        self.assertEqual(git(self.src, "rev-parse", "HEAD"), head)
        self.assertEqual(git(self.src, "status", "--porcelain", "--ignored"), "")


class CommonTest(Base):
    """共通のファイルを足すこと"""

    def exported(self):
        """ツールの書き出しの道具が書いたままの zip の中身"""
        with tempfile.TemporaryDirectory() as tmp:
            return collect.read_entries(collect.export(self.src, "fake", tmp))

    def test_adds_common_files(self):
        self.assertEqual(self.collect(), "更新")
        entries = self.entries()
        for name in collect.COMMON_IN_TOOL:
            self.assertEqual(entries["fake/" + name], COMMON[name])
        self.assertEqual(entries["import.bat"], COMMON["offline_import.bat"])
        self.assertIn("fake/README.md", entries)

    def test_content_is_recomputed(self):
        self.collect()
        entries = self.entries()
        old = collect.source_field(self.exported(), "content")
        new = collect.source_field(entries, "content")
        self.assertNotEqual(new, old)
        self.assertEqual(entries["SOURCE.txt"], "tool=fake\r\ncontent={}\r\nkeep=\r\nversion=1.2.3\r\n".format(new).encode())
        self.assertEqual(entries["COMMIT_MSG.txt"].decode(),
                         "取り込み: 1.2.3（中身 {0}）\n\nOffline-Import: {0}\nOffline-Version: 1.2.3\n".format(new))
        self.assertIn("配る zip を中身 {} にする".format(new), git(self.dist, "log", "-1", "--format=%s"))

    def test_changing_one_common_file_changes_content(self):
        self.collect()
        before = collect.source_field(self.entries(), "content")
        for name in collect.COMMON_IN_TOOL:
            with self.subTest(name=name):
                self.change_common(name, COMMON[name] + b"rem changed\r\n")
                self.assertEqual(self.collect(), "更新")
                now = collect.source_field(self.entries(), "content")
                self.assertNotEqual(now, before)
                before = now

    def test_changing_import_bat_keeps_content(self):
        # 直下の import.bat は clone に入らないので、content は変えない（取り込み済みの判断を変えない）
        self.collect()
        before = collect.source_field(self.entries(), "content")
        self.change_common("offline_import.bat", b"@echo off\r\nrem new import\r\n")
        self.assertEqual(self.collect(), "更新")
        entries = self.entries()
        self.assertEqual(entries["import.bat"], b"@echo off\r\nrem new import\r\n")
        self.assertEqual(collect.source_field(entries, "content"), before)

    def export_import_bat(self, data):
        """ツールの書き出しの道具が、直下に data の import.bat を書くようにする"""
        self.commit_and_push("scripts/export_offline.py", FAKE_EXPORT.replace(
            'b"@echo off\\r\\n"', repr(data)))

    def test_tool_import_bat_is_replaced_with_note(self):
        # 目印の無い違う import.bat: 置き換えて、注意を出す
        notes = []
        self.collect(notes=notes)
        self.assertEqual(len(notes), 1)
        self.assertIn("import.bat", notes[0])
        self.assertEqual(self.entries()["import.bat"], COMMON["offline_import.bat"])

    def test_same_import_bat_makes_no_note(self):
        self.export_import_bat(COMMON["offline_import.bat"])
        notes = []
        self.collect(notes=notes)
        self.assertEqual(notes, [])
        self.assertEqual(self.entries()["import.bat"], COMMON["offline_import.bat"])

    def test_placeholder_import_bat_is_replaced_without_note(self):
        placeholder = (b"@echo off\r\necho This " + collect.PLACEHOLDER_IMPORT_MARK
                       + b".\r\nexit /b 1\r\n")
        self.export_import_bat(placeholder)
        notes = []
        self.collect(notes=notes)
        self.assertEqual(notes, [])
        self.assertEqual(self.entries()["import.bat"], COMMON["offline_import.bat"])

    def test_same_copy_in_tool_is_accepted(self):
        # 移る途中: ツールに共通のファイルと同じ写しがあれば止めない。中身はツールのもののまま
        self.commit_and_push("content/update.bat", COMMON["update.bat"])
        self.assertEqual(self.collect(), "更新")
        entries = self.entries()
        self.assertEqual(entries["fake/update.bat"], COMMON["update.bat"])
        self.assertEqual(entries["fake/undo_changes.py"], COMMON["undo_changes.py"])
        # すべて同じ写しなら、何も足さないので content は書き出したときのまま
        self.commit_and_push("content/restore_version.bat", COMMON["restore_version.bat"])
        self.commit_and_push("content/undo_changes.bat", COMMON["undo_changes.bat"])
        self.commit_and_push("content/undo_changes.py", COMMON["undo_changes.py"])
        self.collect()
        self.assertEqual(collect.source_field(self.entries(), "content"),
                         collect.source_field(self.exported(), "content"))

    def test_different_copy_in_tool_is_refused(self):
        self.commit_and_push("content/undo_changes.py", b"print('old copy')\n")
        e = self.assert_refused("違う写し")
        self.assertEqual(e.lines, ["fake/undo_changes.py"])

    def test_missing_common_file_is_refused(self):
        os.remove(os.path.join(self.dist, collect.COMMON_DIR, "update.bat"))
        with self.assertRaises(collect.CollectError) as cm:
            self.collect()
        self.assertIn("共通のファイルがありません", cm.exception.title)
        self.assertFalse(os.path.exists(self.zip_path()))

    def test_leak_in_common_file_is_refused(self):
        self.change_common("undo_changes.py", "# {}\n".format(EMAIL).encode())
        e = self.assert_refused("公開できない記述")
        self.assertTrue(any(line.startswith("fake/undo_changes.py:1:") for line in e.lines), e.lines)
        self.change_common("undo_changes.py", COMMON["undo_changes.py"])
        self.change_common("offline_import.bat", "rem {}\r\n".format(FAKE_HOME).encode())
        e = self.assert_refused("公開できない記述")
        self.assertTrue(any(line.startswith("import.bat:1:") for line in e.lines), e.lines)

    def test_zip_is_reproducible(self):
        self.collect()
        first = read(self.zip_path())
        self.assertEqual(collect.zip_bytes(collect.read_entries(first)), first)


class VersionTest(Base):
    """ツールの版を読み、zip に書くこと"""

    def test_reads_version_py_first(self):
        entries = {"a-b/version.py": b"# x\r\n__version__ = '0.53.0'\r\n",
                   "a-b/a_b/__init__.py": b'__version__ = "9.9.9"\n'}
        self.assertEqual(collect.read_version(entries, "a-b"), "0.53.0")

    def test_reads_package_init(self):
        # 別のパッケージ（同梱の部品）の版は読まない
        entries = {"a-b/a_b/__init__.py": b'"""doc"""\n__version__: str = "0.1.0-rc.1"\n',
                   "a-b/other/__init__.py": b'__version__ = "9.9.9"\n'}
        self.assertEqual(collect.read_version(entries, "a-b"), "0.1.0-rc.1")

    def test_no_version_file_is_refused(self):
        git(self.src, "rm", "-q", "content/version.py")
        git(self.src, "commit", "-q", "-m", "no version")
        git(self.src, "push", "-q")
        e = self.assert_refused("版を書いたファイルがありません")
        self.assertEqual(e.lines, ["fake/version.py", "fake/fake/__init__.py"])

    def test_no_version_line_is_refused(self):
        self.commit_and_push("content/version.py", "VERSION = '1.0.0'\n# __version__ = '1.0.0'\n")
        self.assert_refused("がありません: fake/version.py")

    def test_bad_version_is_refused(self):
        for bad in ("1.2", "v1.2.3", "1.2.3 beta", "1.2.3&x", "", "1.2.x", "1.2.3+a", "１.2.3"):
            with self.subTest(version=bad):
                with self.assertRaises(collect.CollectError) as cm:
                    collect.read_version({"x/version.py": '__version__ = "{}"\n'.format(bad).encode()}, "x")
                self.assertIn("形が X.Y.Z ではありません", cm.exception.title)

    def test_set_version(self):
        for eol in (b"\r\n", b"\n"):
            with self.subTest(eol=eol):
                entries = {"SOURCE.txt": eol.join([b"tool=x", b"content=aa4225c", b"version=0.1.0", b"keep=a b"]),
                           "COMMIT_MSG.txt": "取り込み: 中身 aa4225c\n\nOffline-Import: aa4225c\n"
                                             "Offline-Version: 0.1.0\n\n".encode()}
                for _ in range(2):   # 2 回書いても同じ
                    collect.set_version(entries, "0.53.0")
                    self.assertEqual(entries["SOURCE.txt"], eol.join(
                        [b"tool=x", b"content=aa4225c", b"keep=a b", b"version=0.53.0", b""]))
                    self.assertEqual(entries["COMMIT_MSG.txt"].decode(),
                                     "取り込み: 0.53.0（中身 aa4225c）\n\n"
                                     "Offline-Import: aa4225c\nOffline-Version: 0.53.0\n")

    def test_collected_zips_have_readable_version(self):
        # 置いてある zip のツールは、どれも版が読めること（次に集めるときに止まらない）
        for name, _ in collect.read_tools(ROOT):
            with self.subTest(tool=name):
                self.assertTrue(collect.read_version(collect.current_entries(ROOT, name), name))


class ReleasedTest(Base):
    """版を付け終えていなければ止めること"""

    def assert_not_released(self, *parts):
        """止まり、理由が parts の順にちょうど並ぶこと（zip とコミットが変わらないことは assert_refused が見る）"""
        e = self.assert_refused("版を付け終えていません")
        self.assertEqual(len(e.lines), len(parts), e.lines)
        for part, line in zip(parts, e.lines):
            self.assertIn(part, line)

    def test_changed_content_with_same_version_is_refused(self):
        self.collect()
        self.commit_and_push("content/README.md", "# fake\n\n変えた\n")
        self.assert_not_released("今の zip は 1.2.3、ツールは 1.2.3")

    def test_added_or_removed_file_with_same_version_is_refused(self):
        self.collect()
        self.commit_and_push("content/new.md", "足した\n")
        self.assert_not_released("版が上がっていません")
        git(self.src, "rm", "-q", "content/new.md", "content/README.md")
        git(self.src, "commit", "-q", "-m", "remove")
        git(self.src, "push", "-q")
        self.assert_not_released("版が上がっていません")

    def test_lower_version_is_refused(self):
        self.collect()
        self.release("1.2.2")
        self.assert_not_released("今の zip は 1.2.3、ツールは 1.2.2")

    def test_versions_are_compared_as_numbers(self):
        self.release("0.9.0")
        self.collect()
        self.release("0.10.0")
        self.assertEqual(self.collect(), "更新")
        self.release("0.9.1")
        self.assert_not_released("今の zip は 0.10.0、ツールは 0.9.1")

    def test_current_version_is_read_from_the_tool(self):
        # SOURCE.txt に version= の無い、前に集めた zip でも比べられること
        self.collect()
        entries = self.entries()
        entries["SOURCE.txt"] = entries["SOURCE.txt"].replace(b"version=1.2.3\r\n", b"")
        write(self.zip_path(), collect.zip_bytes(entries))
        git(self.dist, "commit", "-q", "-am", "old zip")
        self.assertEqual(self.collect(), "更新")   # 中身は同じなので、番号が同じでも集められる
        write(self.zip_path(), collect.zip_bytes(entries))
        git(self.dist, "commit", "-q", "-am", "old zip")
        self.commit_and_push("content/README.md", "# fake\n\n変えた\n")
        self.assert_not_released("今の zip は 1.2.3")

    def test_common_change_needs_no_new_version(self):
        self.collect()
        for name in sorted(COMMON):
            with self.subTest(name=name):
                self.change_common(name, COMMON[name] + b"# changed\r\n")
                self.assertEqual(self.collect(), "更新")

    def test_unreleased_items_are_refused(self):
        self.collect()
        self.release("1.2.4")
        self.commit_and_push("CHANGELOG.md", CHANGELOG.format("1.2.4").replace(
            "## [Unreleased]\n", "## [Unreleased]\n\n### 修正\n\n- 直した\n"))
        self.assert_not_released("Unreleased に項目が残っています")

    def test_empty_headings_in_unreleased_are_accepted(self):
        self.commit_and_push("CHANGELOG.md", CHANGELOG.format("1.2.3").replace(
            "## [Unreleased]\n", "## [Unreleased]\n\n### 追加\n\n### 修正\n"))
        self.assertEqual(self.collect(), "更新")

    def test_heading_and_version_must_match(self):
        self.collect()
        self.commit_and_push("CHANGELOG.md", CHANGELOG.format("1.2.4"))
        self.commit_and_push("content/version.py", '__version__ = "1.2.5"\n')
        self.assert_not_released("見出し（1.2.4）が、__version__（1.2.5）と違います")

    def test_first_collect_checks_changelog(self):
        self.commit_and_push("CHANGELOG.md", "# 変更履歴\n\n## [Unreleased]\n\n- 足した\n")
        self.assert_not_released("Unreleased に項目", "見出し（無し）")

    def test_missing_changelog_is_refused(self):
        git(self.src, "rm", "-q", "CHANGELOG.md")
        git(self.src, "commit", "-q", "-m", "remove")
        git(self.src, "push", "-q")
        self.assert_refused("CHANGELOG.md がありません")

    def test_same_content_is_not_checked(self):
        # zip を置き換えないなら、配らない直しが Unreleased に積んであっても止めない
        self.collect()
        self.commit_and_push("CHANGELOG.md", CHANGELOG.format("1.2.3").replace(
            "## [Unreleased]\n", "## [Unreleased]\n\n- テストを足した\n"))
        self.assertEqual(self.collect(), "変わりなし")

    def test_heading_styles(self):
        for heading in ("## [1.2.3] - 2026-01-01", "## 1.2.3", "## 1.2.3 (2026-01-01)", "## [1.2.3]"):
            with self.subTest(heading=heading):
                write(os.path.join(self.src, "CHANGELOG.md"),
                      "# x\r\n\r\n## Unreleased\r\n\r\n" + heading + "\r\n\r\n- a\r\n\r\n## [1.2.2]\r\n")
                self.assertEqual(collect.read_changelog(self.src), (False, "1.2.3"))


class ThisRepoCommonTest(unittest.TestCase):
    """このリポジトリの common/"""

    def path(self, name):
        return os.path.join(ROOT, collect.COMMON_DIR, name)

    def test_all_files_exist(self):
        self.assertEqual(sorted(collect.read_common(ROOT)),
                         sorted(collect.COMMON_IN_TOOL + (collect.COMMON_IMPORT,)))

    def test_bat_is_ascii_and_crlf(self):
        for name in sorted(os.listdir(os.path.join(ROOT, collect.COMMON_DIR))):
            if not name.endswith(".bat"):
                continue
            with self.subTest(name=name):
                data = read(self.path(name))
                data.decode("ascii")
                self.assertTrue(data.endswith(b"\r\n"))
                self.assertEqual(data.count(b"\n"), data.count(b"\r\n"))
                self.assertEqual(data.count(b"\r"), data.count(b"\r\n"))

    def test_bat_labels_exist(self):
        for name in sorted(collect.read_common(ROOT)):
            if not name.endswith(".bat"):
                continue
            with self.subTest(name=name):
                text = "\n".join(l for l in read(self.path(name)).decode("ascii").splitlines()
                                 if not l.lstrip().startswith("rem "))
                labels = {m.lower() for m in re.findall(r"^:(\w+)", text, re.M)}
                targets = re.findall(r"\b(?:goto|call)\s+:(\w+)", text, re.I)
                self.assertTrue(targets)
                for t in targets:
                    self.assertIn(t.lower(), labels, t)

    def test_bat_is_not_converted(self):
        # clone や zip で CRLF のまま届くように、Git に行末を変えさせない
        out = git(ROOT, "check-attr", "text", "--", "common/restore_version.bat")
        self.assertTrue(out.strip().endswith("unset"), out)

    def test_py_is_utf8_and_lf(self):
        data = read(self.path("undo_changes.py"))
        data.decode("utf-8")
        self.assertNotIn(b"\r", data)

    def test_no_tool_names(self):
        # どのツールにも当てはまる文言にしてあること
        for name, _ in collect.read_tools(ROOT):
            for f in sorted(collect.read_common(ROOT)):
                with self.subTest(tool=name, file=f):
                    self.assertNotIn(name.lower(), read(self.path(f)).decode("utf-8").lower())


class SourceStateTest(Base):

    def test_not_pushed(self):
        self.commit_and_push("content/README.md", "# fake\n\nまだ push していない\n", push=False)
        e = self.assert_refused("origin/main と一致しません")
        self.assertTrue(any(line.startswith("origin/main") for line in e.lines))

    def test_no_origin_main(self):
        git(self.src, "remote", "remove", "origin")
        self.assert_refused("origin/main がありません")

    def test_dirty_tracked(self):
        write(os.path.join(self.src, "content", "README.md"), "# fake\n\nコミットしていない\n")
        e = self.assert_refused("汚れています")
        self.assertIn(" M content/README.md", e.lines)

    def test_dirty_untracked(self):
        write(os.path.join(self.src, "content", "new.md"), "足しただけ\n")
        self.assert_refused("汚れています")

    def test_not_main(self):
        git(self.src, "switch", "-q", "-c", "other")
        self.assert_refused("main ではありません")

    def test_dirty_is_refused_even_after_a_good_collect(self):
        self.collect()
        write(os.path.join(self.src, "content", "README.md"), "# fake\n\n汚した\n")
        self.assert_refused("汚れています")

    def test_export_fails(self):
        self.commit_and_push("FAIL", "")
        e = self.assert_refused("書き出しが失敗しました")
        self.assertIn("NG: 書き出せません", e.lines)

    def test_missing_tool(self):
        with self.assertRaises(collect.CollectError):
            self.collect("missing")


class LeakTest(Base):

    def test_forbidden_words(self):
        for i, word in enumerate(collect.FORBIDDEN):
            with self.subTest(word=word):
                self.commit_and_push("content/doc{}.md".format(i), "前置き\n" + word.upper() + " を指す\n")
                e = self.assert_refused("公開できない記述")
                self.assertTrue(any("doc{}.md:2".format(i) in line for line in e.lines), e.lines)
                git(self.src, "rm", "-q", "content/doc{}.md".format(i))
                git(self.src, "commit", "-q", "-m", "戻す")
                git(self.src, "push", "-q")

    def test_email_user_home(self):
        for text in (EMAIL, "作った人 someone-test", FAKE_HOME + "/ws/x"):
            with self.subTest(text=text):
                self.commit_and_push("content/a.md", text + "\n")
                self.assert_refused("公開できない記述")

    def test_leak_inside_nested_zip(self):
        self.commit_and_push("content/templates/sheet.xlsx", fake_xlsx("<dc:creator>someone-test</dc:creator>"))
        e = self.assert_refused("公開できない記述")
        self.assertTrue(any("sheet.xlsx!docProps/core.xml" in line for line in e.lines), e.lines)

    def test_leak_in_binary(self):
        self.commit_and_push("content/bin.dat", b"\0\1" + collect.FORBIDDEN[0].encode() + b"\0")
        self.assert_refused("公開できない記述")

    def test_leak_keeps_previous_zip(self):
        self.collect()
        self.commit_and_push("content/a.md", EMAIL + "\n")
        self.assert_refused("公開できない記述")

    def test_leak_words_from_environment(self):
        git(self.dist, "config", "user.email", "Other@Example.test")
        words = collect.leak_words(self.dist)
        for w in ("other@example.test", "someone-test", FAKE_HOME) + collect.FORBIDDEN:
            self.assertIn(w, words)

    def test_forbidden_words_are_not_written_as_is(self):
        # 検査が collect.py 自身に掛からないよう、語を分けて書いていること
        with open(os.path.join(ROOT, "collect.py"), encoding="utf-8") as f:
            source = f.read().lower()
        for w in collect.FORBIDDEN:
            self.assertNotIn(w, source)


class RepoCheckTest(Base):

    def test_repo_with_leak(self):
        write(os.path.join(self.dist, "README.md"), "# x\n\n" + collect.FORBIDDEN[2] + "\n")
        hits = collect.check_repo(self.dist, WORDS)
        self.assertEqual(len(hits), 1)
        self.assertTrue(hits[0].startswith("README.md:3:"))

    def test_ignored_files_are_not_checked(self):
        write(os.path.join(self.dist, ".gitignore"), "local.md\n")
        write(os.path.join(self.dist, "local.md"), collect.FORBIDDEN[0] + "\n")
        self.assertEqual(collect.check_repo(self.dist, WORDS), [])

    def test_license_holder_is_allowed(self):
        write(os.path.join(self.dist, "LICENSE"), "MIT License\n\nCopyright (c) 2026 someone-test\n")
        self.assertEqual(collect.check_repo(self.dist, WORDS), [])
        write(os.path.join(self.dist, "LICENSE"), "MIT License\n\nby someone-test\n")
        self.assertEqual(len(collect.check_repo(self.dist, WORDS)), 1)

    def test_collected_zip_is_checked(self):
        write(self.zip_path(), fake_xlsx("someone@example.test"))
        hits = collect.check_repo(self.dist, WORDS)
        self.assertTrue(any("fake-offline.zip!docProps/core.xml" in h for h in hits), hits)


class MainTest(Base):
    """collect.py を配布用のリポジトリに置いて、コマンドとして動かす"""

    def setUp(self):
        Base.setUp(self)
        shutil.copy(os.path.join(ROOT, "collect.py"), self.dist)
        write(os.path.join(self.dist, "tools.txt"), "# 一覧\nfake\n")
        write(os.path.join(self.dist, ".gitignore"), "__pycache__/\n")
        git(self.dist, "add", "-A")
        git(self.dist, "commit", "-q", "-m", "tools")

    def run_collect(self, *args):
        env = dict(os.environ, OFFLINE_DIST_TOOLS=self.home)
        r = subprocess.run([sys.executable, "-B", os.path.join(self.dist, "collect.py")] + list(args),
                           cwd=self.dist, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return r.returncode, r.stdout.decode("utf-8")

    def test_collect_twice(self):
        code, out = self.run_collect()
        self.assertEqual(code, 0, out)
        self.assertIn("更新", out)
        before = self.commits()
        code, out = self.run_collect("fake")
        self.assertEqual(code, 0, out)
        self.assertIn("変わりなし", out)
        self.assertEqual(self.commits(), before)

    def test_failure_exits_1(self):
        write(os.path.join(self.src, "content", "README.md"), "汚した\n")
        code, out = self.run_collect()
        self.assertEqual(code, 1, out)
        self.assertIn("汚れています", out)

    def test_unknown_name(self):
        code, out = self.run_collect("other")
        self.assertEqual(code, 2, out)

    def test_bad_place_exits_2(self):
        write(os.path.join(self.dist, "tools.txt"), "fake ../fake\n")
        code, out = self.run_collect()
        self.assertEqual(code, 2, out)
        self.assertIn("相対パス", out)

    def test_check_only(self):
        code, out = self.run_collect("--check")
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(self.zip_path()))


class SubfolderTest(Base):
    """いくつかのツールをまとめたリポジトリの、サブフォルダから集める"""

    def setUp(self):
        Base.setUp(self)
        self.mono = os.path.join(self.home, "suite")
        remote = os.path.join(self.tmp, "suite.git")
        os.makedirs(self.mono)
        git(self.tmp, "init", "-q", "--bare", remote)
        git(self.mono, "init", "-q")
        for name in ("one", "two"):
            write(os.path.join(self.mono, "tools", name, "scripts", "export_offline.py"), FAKE_EXPORT)
            write(os.path.join(self.mono, "tools", name, "content", "README.md"), "# {}\n".format(name))
            write(os.path.join(self.mono, "tools", name, "content", "version.py"), '__version__ = "0.1.0"\n')
            write(os.path.join(self.mono, "tools", name, "CHANGELOG.md"), CHANGELOG.format("0.1.0"))
        git(self.mono, "add", "-A")
        git(self.mono, "commit", "-q", "-m", "first")
        git(self.mono, "remote", "add", "origin", remote)
        git(self.mono, "push", "-q", "-u", "origin", "main")

    def collect_sub(self, name="one"):
        return collect.collect_one(name, repo=self.dist, home=self.home, words=WORDS,
                                   where="suite/tools/" + name)

    def test_collect_from_subfolder(self):
        self.assertEqual(self.collect_sub(), "更新")
        entries = collect.read_entries(read(self.zip_path("one")))
        self.assertEqual(collect.source_field(entries, "tool"), "one")
        self.assertIn("one/README.md", entries)
        msg = git(self.dist, "log", "-1", "--format=%B")
        self.assertIn("元のコミット: " + git(self.mono, "rev-parse", "HEAD").strip(), msg)
        self.assertEqual(self.collect_sub(), "変わりなし")
        self.assertEqual(git(self.mono, "status", "--porcelain", "--ignored"), "")

    def test_dirty_outside_subfolder_is_refused(self):
        # 集めるサブフォルダの外（同じリポジトリの別のツール）が汚れていても集めない
        write(os.path.join(self.mono, "tools", "two", "content", "README.md"), "# 汚した\n")
        before = self.commits()
        with self.assertRaises(collect.CollectError) as cm:
            self.collect_sub("one")
        self.assertIn("汚れています", cm.exception.title)
        self.assertIn(" M tools/two/content/README.md", cm.exception.lines)
        self.assertEqual(self.commits(), before)
        self.assertFalse(os.path.exists(self.zip_path("one")))

    def test_not_pushed_is_refused(self):
        write(os.path.join(self.mono, "tools", "two", "content", "README.md"), "# まだ push していない\n")
        git(self.mono, "commit", "-q", "-am", "change")
        with self.assertRaises(collect.CollectError) as cm:
            self.collect_sub("one")
        self.assertIn("origin/main と一致しません", cm.exception.title)

    def test_command_reads_second_column(self):
        shutil.copy(os.path.join(ROOT, "collect.py"), self.dist)
        write(os.path.join(self.dist, "tools.txt"), "fake\none  suite/tools/one\n")
        write(os.path.join(self.dist, ".gitignore"), "__pycache__/\n")
        git(self.dist, "add", "-A")
        git(self.dist, "commit", "-q", "-m", "tools")
        r = subprocess.run([sys.executable, "-B", os.path.join(self.dist, "collect.py"), "one"], cwd=self.dist,
                           env=dict(os.environ, OFFLINE_DIST_TOOLS=self.home),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        out = r.stdout.decode("utf-8")
        self.assertEqual(r.returncode, 0, out)
        self.assertTrue(os.path.isfile(self.zip_path("one")), out)
        self.assertFalse(os.path.exists(self.zip_path("fake")), out)

    def test_without_second_column_collects_from_sibling(self):
        self.assertEqual(collect.collect_one("fake", repo=self.dist, home=self.home, words=WORDS, where=None),
                         "更新")


class ToolsListTest(unittest.TestCase):

    def read(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            write(os.path.join(tmp, collect.TOOLS_LIST), text)
            return collect.read_tools(tmp)

    def test_columns(self):
        tools = self.read("# 一覧\nalpha\nbeta   suite/tools/beta  # まとめた方\n\n  gamma\tother/gamma\n")
        self.assertEqual(tools, [("alpha", "alpha"), ("beta", "suite/tools/beta"), ("gamma", "other/gamma")])

    def test_refuses_unsafe_places(self):
        for where in ("/abs/tools/x", "../x", "suite/../x", "suite/./x", "suite\\x", "C:/x", "c:x",
                      "suite//x", "suite/x/", "~/x"):
            with self.subTest(where=where):
                with self.assertRaises(collect.CollectError) as cm:
                    self.read("x " + where + "\n")
                self.assertIn("相対パス", cm.exception.title)

    def test_refuses_extra_columns_and_bad_names(self):
        for line in ("x a b", "../x", "a\\b", ".."):
            with self.subTest(line=line):
                with self.assertRaises(collect.CollectError):
                    self.read(line + "\n")

    def test_this_repo_list_is_valid(self):
        names = [n for n, _ in collect.read_tools(ROOT)]
        self.assertEqual(len(names), len(set(names)))


class ThisRepoTest(unittest.TestCase):

    def test_this_repo_has_no_leak(self):
        self.assertEqual(collect.check_repo(ROOT), [])


if __name__ == "__main__":
    unittest.main()
