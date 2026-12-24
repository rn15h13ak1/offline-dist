"""
取り込み（common/offline_import.bat）と版戻し（common/restore_version.bat）の、git の動きのテスト。

bat は Windows でしか動かない。ここでは、bat に書いてある git の行をそのまま取り出し、変数と %% だけを cmd と同じに
直して、一時フォルダの bare リポジトリと clone に対して動かす。for /f や if などの cmd の部分は Python で真似るため、
cmd としての正しさは確かめられない。
"""

import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import collect  # noqa: E402


def bat_text(rel):
    with open(os.path.join(ROOT, rel), "rb") as f:
        return f.read().decode("ascii").replace("\r\n", "\n")


IMPORT = bat_text("common/offline_import.bat")
RESTORE = bat_text("common/restore_version.bat")
KEEP = "config.example.yaml"


def bat_git(text, marker, **variables):
    """bat の中で marker を含む git の行を取り出し、引数の並びにする。リダイレクトやパイプの前までを使う"""
    lines = {l.strip() for l in text.splitlines()
             if marker in l and "git " in l and not l.lstrip().startswith(("rem ", "echo "))}
    if len(lines) != 1:
        raise AssertionError("{}: {} 行".format(marker, len(lines)))
    command = lines.pop()
    command = re.split(r" 2\^?>|'\) do ", command[command.index("git "):])[0].replace("^=", "=")
    command = command.replace("%%", "\0")
    command = re.sub(r"%(\w+)%", lambda m: variables.get(m.group(1), m.group(0)), command).replace("\0", "%")
    lexer = shlex.shlex(command, posix=True, punctuation_chars="|<>&")
    lexer.whitespace_split = True
    lexer.commenters = ""
    args = []
    for token in lexer:
        if token[0] in "|<>&":
            break
        args.append(token)
    return args


def read(path):
    with open(path, "rb") as f:
        return f.read()


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


class GitBase(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        gitconfig = os.path.join(self.tmp, "gitconfig")
        with open(gitconfig, "w") as f:
            f.write("[user]\n\tname = t\n\temail = t@example.test\n[init]\n\tdefaultBranch = main\n")
        env = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": gitconfig, "GIT_CONFIG_NOSYSTEM": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.remote = os.path.join(self.tmp, "sample.git")
        subprocess.run(["git", "init", "-q", "--bare", self.remote], check=True)
        self.count = 0

    def run_git(self, args, ok=(0,), cwd=None, **env):
        r = subprocess.run(args, cwd=cwd, env=dict(os.environ, **env), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertIn(r.returncode, ok, r.stderr.decode())
        return r

    def out(self, *args):
        return self.run_git(["git", "-C", self.remote] + list(args)).stdout.decode()

    def temp(self, name):
        self.count += 1
        return os.path.join(self.tmp, "{}{}".format(name, self.count))

    def assert_files(self, clone, files):
        for rel, data in files.items():
            self.assertEqual(read(os.path.join(clone, rel)), data, rel)

    # ---------------- 取り込み ----------------

    def do_import(self, content, version, files, keep=(KEEP,)):
        """import.bat の流れ。'STOP'・'nochange'・'ok' を返す。version が None なら、版の無い古い zip"""
        work = self.temp("work")
        entries = {"SOURCE.txt": "tool=sample\r\ncontent={}\r\n".format(content).encode(),
                   "COMMIT_MSG.txt": "取り込み: 中身 {0}\n\nOffline-Import: {0}\n".format(content).encode()}
        if version:
            collect.set_version(entries, version)

        def git(marker, ok=(0,), **more):
            return self.run_git(bat_git(IMPORT, marker, WORK=work, REMOTE=self.remote, **more), ok)

        git("git clone --quiet")
        if git("refs/remotes/origin/main", (0, 1)).returncode == 0:
            git("checkout --quiet -B main")
        else:
            git("symbolic-ref HEAD")
        r = git("--grep^=Offline-Import:", (0, 128))
        last = r.stdout.decode().strip()
        stamp = False
        if last:
            message = git("--format=%%B %LASTIMPORT% | findstr /c:", LASTIMPORT=last, HASH=content).stdout.decode()
            if "Offline-Import: " + content in message:
                if not version or re.search(r"^Offline-Version: ", message, re.M):
                    return "STOP"
                stamp = True
        for name in os.listdir(work):   # robocopy /MIR /XD .git
            if name != ".git":
                path = os.path.join(work, name)
                shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
        for rel, data in files.items():
            path = os.path.join(work, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(data)
        msg = work + ".msg"
        with open(msg, "wb") as f:
            f.write(entries["COMMIT_MSG.txt"])
        record = stamp
        for rel in keep:   # :keepfile と :record
            new = git("hash-object", F=rel).stdout.decode().strip() if last else \
                self.run_git(["git", "-C", work, "hash-object", rel]).stdout.decode().strip()
            if last:
                m = re.search("^Offline-Upstream: {} (.*)$".format(re.escape(rel)), message, re.M)
                base = m.group(1) if m else ""
                head = git("--quiet HEAD:%F%", F=rel).stdout.decode().strip()
                record = record or new != base
                if head != base:
                    self.assertEqual(new, base, "両方で変わった（競合）")
                    git("checkout HEAD --", F=rel)
            with open(msg, "ab") as f:
                f.write("Offline-Upstream: {} {}\r\n".format(rel, new).encode())
        git("add -A")
        empty = git("diff --cached --quiet", (0, 1)).returncode == 0
        if empty and not record:
            return "nochange"
        self.run_git([a for a in bat_git(IMPORT, "commit --quiet", WORK=work, MSG=msg,
                                         EMPTY="--allow-empty" if empty else "")])
        git("push --quiet")
        return "ok"

    # ---------------- 版戻し ----------------

    def clone(self):
        path = self.temp("clone")
        self.run_git(["git", "clone", "-q", self.remote, path])
        return path

    def update(self, clone):
        """update.bat の git pull --ff-only"""
        self.run_git(["git", "pull", "-q", "--ff-only"], cwd=clone)

    def bat(self, clone, marker, ok=(0,), env=None, **variables):
        return self.run_git(bat_git(RESTORE, marker, **variables), ok, cwd=clone, **(env or {}))

    def rows(self, out):
        rows = []
        out.decode("ascii")
        for line in out.decode().splitlines():
            commit, date, content, version = line.split()   # for /f の tokens=1-4
            self.assertEqual((content[0], version[0]), ("i", "v"))
            self.assertRegex(date, r"^\d{4}-\d\d-\d\d$")
            rows.append((commit, date, content[1:], version[1:]))
        return rows

    def versions(self, clone):
        """(一覧, 今の版のコミット)"""
        rows = self.rows(self.bat(clone, 'refs/remotes/origin/main >"%LIST%"').stdout)
        here = self.rows(self.bat(clone, 'HEAD >"%HERE%"').stdout)
        return rows, next((r[0] for r in here if r[2]), None)

    def do_restore(self, clone, want):
        """restore_version.bat の流れ。確かめには Y と答える。止まった理由か 'ok' を返す"""
        if self.bat(clone, "git diff --quiet HEAD --", (0, 1)).returncode:
            return "changed"
        if self.bat(clone, "git symbolic-ref", (0, 1)).stdout.strip() != b"main":
            return "branch"
        fetched = self.bat(clone, "git fetch", (0, 1, 128)).returncode == 0
        self.bat(clone, "git rev-parse --verify")
        if self.bat(clone, "git merge-base", (0, 1)).returncode:
            self.assertTrue(self.bat(clone, "git --no-pager log --oneline").stdout)
            return "commits"
        found = [r for r in self.versions(clone)[0] if want in (r[2], r[3])]
        if not found:
            return "notfound"
        target = found[0][0]
        if self.bat(clone, "git diff-tree --quiet HEAD", (0, 1), TARGET=target).returncode == 0:
            return "same"
        if self.bat(clone, "git diff-tree --quiet -r", (0, 1), TARGET=target).returncode:
            work = self.temp("tmp")
            os.mkdir(work)
            patch = os.path.join(work, "added.patch")
            with open(patch, "wb") as f:
                f.write(self.bat(clone, "git diff-tree -r -p", TARGET=target).stdout)
            index = {"GIT_INDEX_FILE": os.path.join(work, "index")}
            self.bat(clone, "git apply", env=index, PATCH=patch)
            self.blocked = (self.bat(clone, "git -c core.quotepath=false diff-files", env=index).stdout +
                            self.bat(clone, "git -c core.quotepath=false ls-files", env=index).stdout).decode()
            if self.bat(clone, 'diff-filter=d >"%BLOCK%"', env=index).stdout + \
                    self.bat(clone, 'killed >>"%BLOCK%"', env=index).stdout:
                return "blocked"
        self.assertTrue(self.bat(clone, "git --no-pager diff --stat", TARGET=target).stdout)
        self.bat(clone, "git reset", TARGET=target)
        return "ok" if fetched else "ok (offline)"

    def commit_here(self, files):
        """持ち込み先で、clone して直して push する"""
        repo = self.temp("edit")
        self.run_git(["git", "clone", "-q", self.remote, repo])
        for rel, data in files.items():
            with open(os.path.join(repo, rel), "wb") as f:
                f.write(data)
        self.run_git(["git", "-C", repo, "add", "-A"])
        self.run_git(["git", "-C", repo, "commit", "-q", "-m", "ここで直した"])
        self.run_git(["git", "-C", repo, "push", "-q"])

    def tree(self, rev="main"):
        return self.out("rev-parse", rev + "^{tree}").strip()

    def message(self, rev="main"):
        return self.out("log", "-1", "--format=%B", rev).strip()

    def commits(self):
        return self.out("rev-list", "main").split()


V1 = {"a.txt": b"one\r\n", "\u65e5\u672c.txt": "一\n".encode(), KEEP: b"x: 1\n"}
V2 = {"a.txt": b"two\r\n", "sub/new.txt": b"new\n", "\u65e5\u672c.txt": "二\n".encode(), KEEP: b"x: 2\n"}


class RestoreBase(GitBase):

    def setUp(self):
        GitBase.setUp(self)
        self.assertEqual(self.do_import("aaaaaaa", "0.5.0", V1), "ok")
        self.assertEqual(self.do_import("bbbbbbb", "0.6.0", V2), "ok")
        self.second, self.first = self.commits()
        self.shared = self.refs()

    def refs(self):
        return self.out("for-each-ref")

    def head(self, clone):
        return self.run_git(["git", "rev-parse", "HEAD"], cwd=clone).stdout.decode().strip()

    def status(self, clone):
        return self.run_git(["git", "status", "--porcelain"], cwd=clone).stdout

class RestoreTest(RestoreBase):

    def test_restore_then_update(self):
        clone = self.clone()
        self.assertEqual(self.do_restore(clone, "0.5.0"), "ok")
        self.assertEqual(self.head(clone), self.first)
        self.assert_files(clone, V1)
        self.assertFalse(os.path.exists(os.path.join(clone, "sub")))   # 後で増えたファイルは消える
        self.assertEqual(self.status(clone), b"")
        self.assertEqual(self.refs(), self.shared)                     # 共有の Git は変わらない
        self.update(clone)
        self.assertEqual(self.head(clone), self.second)
        self.assert_files(clone, V2)

    def test_newer_import_is_listed_without_update(self):
        self.do_import("ccccccc", "0.7.0", dict(V2, **{"a.txt": b"three\n"}))
        clone = self.clone()
        self.assertEqual(self.do_restore(clone, "0.5.0"), "ok")
        self.do_import("ddddddd", "0.8.0", dict(V2, **{"a.txt": b"four\n"}))
        self.assertEqual(self.do_restore(clone, "0.6.0"), "ok")   # 戻した所から、間の版へも進める
        self.assertEqual(self.head(clone), self.second)
        rows, now = self.versions(clone)
        self.assertEqual([r[3] for r in rows], ["0.8.0", "0.7.0", "0.6.0", "0.5.0"])
        self.assertEqual(now, self.second)
        self.update(clone)
        self.assert_files(clone, {"a.txt": b"four\n"})

    def test_untracked_files_stay(self):
        clone = self.clone()
        mine = {"note.txt": b"mine", "local/out.txt": b"out", "sub/mine.txt": b"mine", ".venv/x": b"venv"}
        with open(os.path.join(clone, ".git", "info", "exclude"), "a") as f:
            f.write("local/\n.venv/\n")
        for rel, data in mine.items():
            write(os.path.join(clone, rel), data)
        self.assertEqual(self.do_restore(clone, "0.5.0"), "ok")
        self.assert_files(clone, dict(V1, **mine))
        self.update(clone)
        self.assert_files(clone, dict(V2, **mine))

    def test_local_change_stops(self):
        clone = self.clone()
        write(os.path.join(clone, "a.txt"), b"mine\n")
        self.assertEqual(self.do_restore(clone, "0.5.0"), "changed")
        self.run_git(["git", "add", "a.txt"], cwd=clone)
        self.assertEqual(self.do_restore(clone, "0.5.0"), "changed")

    def test_local_commit_stops(self):
        clone = self.clone()
        write(os.path.join(clone, "a.txt"), b"mine\n")
        self.run_git(["git", "commit", "-qam", "mine"], cwd=clone)
        self.assertEqual(self.do_restore(clone, "0.5.0"), "commits")

    def test_other_branch_stops(self):
        clone = self.clone()
        self.run_git(["git", "checkout", "-q", "-b", "work"], cwd=clone)
        self.assertEqual(self.do_restore(clone, "0.5.0"), "branch")
        self.run_git(["git", "checkout", "-q", "--detach"], cwd=clone)
        self.assertEqual(self.do_restore(clone, "0.5.0"), "branch")

    def test_offline_goes_on_with_known_versions(self):
        clone = self.clone()
        os.rename(self.remote, self.remote + ".away")
        self.assertEqual(self.do_restore(clone, "0.5.0"), "ok (offline)")
        self.assert_files(clone, V1)

    def test_nothing_changes_when_same_or_not_found(self):
        clone = self.clone()
        self.assertEqual(self.do_restore(clone, "0.6.0"), "same")
        for want in ("0.5", "10.5.0", "0.5.01", "0x5x0", "aaaaaa"):
            self.assertEqual(self.do_restore(clone, want), "notfound")
        self.assertEqual(self.head(clone), self.second)

    def test_same_version_twice_takes_the_newest(self):
        self.assertEqual(self.do_import("aaaaaaa", "0.5.0", V1), "ok")
        self.assertEqual(self.do_import("ccccccc", "0.7.0", V2), "ok")
        clone = self.clone()
        self.assertEqual(self.do_restore(clone, "0.5.0"), "ok")
        self.assertEqual(self.head(clone), self.commits()[1])

    def test_edited_config_goes_back(self):
        self.commit_here({KEEP: b"x: here\n"})
        self.do_import("ccccccc", "0.7.0", dict(V2, **{"a.txt": b"three\n"}))
        self.assertEqual(self.out("show", "main:" + KEEP), "x: here\n")
        clone = self.clone()
        self.assertEqual(self.do_restore(clone, "0.6.0"), "ok")
        self.assert_files(clone, {KEEP: b"x: 2\n"})
        self.update(clone)
        self.assert_files(clone, {KEEP: b"x: here\n"})

    def test_version_now_after_an_edit_here(self):
        # 取り込みの後に持ち込み先のコミットがあっても、今の版は HEAD からたどった最初の取り込み
        self.commit_here({KEEP: b"x: here\n"})
        self.assertEqual(self.versions(self.clone())[1], self.second)


class OldImportTest(GitBase):

    def test_import_without_version_is_chosen_by_contents(self):
        self.assertEqual(self.do_import("aaaaaaa", None, V1), "ok")
        self.assertEqual(self.do_import("bbbbbbb", "0.6.0", V2), "ok")
        clone = self.clone()
        self.assertEqual([r[2:] for r in self.versions(clone)[0]], [("bbbbbbb", "0.6.0"), ("aaaaaaa", "")])
        self.assertEqual(self.do_restore(clone, "aaaaaaa"), "ok")
        self.assert_files(clone, V1)


class BlockedTest(GitBase):
    """前の版にだけあるファイルの場所に、Git が扱わないものが手元にあるとき、上書きせずに止まること"""

    IGNORE = "ig*\n".encode()
    OLD = {".gitignore": IGNORE, "a.txt": b"one\n", "ig1": b"old\n", "ig2/x": b"old\n", "ig3": b"old\n",
           "\u65e5\u672c \u8a9e.txt": b"old\n"}
    NEW = {".gitignore": IGNORE, "a.txt": b"two\n"}

    def setUp(self):
        GitBase.setUp(self)
        self.history(self.OLD, self.NEW)

    def history(self, old, new):
        edit = self.clone()
        for version, digest, files in (("0.5.0", "aaaaaaa", old), ("0.6.0", "bbbbbbb", new)):
            for name in os.listdir(edit):
                if name != ".git":
                    path = os.path.join(edit, name)
                    shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
            for rel, data in files.items():
                write(os.path.join(edit, rel), data)
            self.run_git(["git", "add", "-Af"], cwd=edit)
            self.run_git(["git", "commit", "-q", "-m", "import\n\nOffline-Import: {}\nOffline-Version: {}".format(
                digest, version)], cwd=edit)
        self.run_git(["git", "push", "-q", "origin", "HEAD:refs/heads/main"], cwd=edit)

    def test_nothing_in_the_way(self):
        clone = self.clone()
        self.assertEqual(self.do_restore(clone, "0.5.0"), "ok")
        self.assertEqual(read(os.path.join(clone, "ig2/x")), b"old\n")

    def test_in_the_way(self):
        cases = {"\u65e5\u672c \u8a9e.txt": "\u65e5\u672c \u8a9e.txt",   # 追跡していないファイル
                 "ig1": "ig1",      # 無視されたファイル（reset --keep だけでは黙って上書きされる）
                 "ig2": "ig2",      # 前の版ではフォルダ
                 "ig3/m": "ig3/m"}  # 前の版ではファイル
        for rel, shown in cases.items():
            for data in (b"mine\n", b"old\n"):
                with self.subTest(rel=rel, data=data):
                    clone = self.clone()
                    write(os.path.join(clone, rel), data)
                    self.assertEqual(self.do_restore(clone, "0.5.0"), "blocked")
                    self.assertEqual(self.blocked.splitlines(), [shown])
                    self.assertEqual(read(os.path.join(clone, rel)), data)
                    self.assertEqual(read(os.path.join(clone, "a.txt")), b"two\n")

    def test_moved_file_is_seen_as_added(self):
        # 名前の変更とみなされると「増えるファイル」から漏れる
        body = b"".join(b"line %d\n" % i for i in range(50))
        self.history({".gitignore": self.IGNORE, "ig1": body}, {".gitignore": self.IGNORE, "b.txt": body})
        clone = self.clone()
        write(os.path.join(clone, "ig1"), b"mine\n")
        self.assertEqual(self.do_restore(clone, "0.5.0"), "blocked")


class StampTest(GitBase):
    """同じ中身の、版の付いた zip をもう一度取り込むと、版だけを書くこと"""

    def test_version_is_written_once(self):
        self.assertEqual(self.do_import("aaaaaaa", None, V1), "ok")
        self.assertEqual(self.do_import("aaaaaaa", None, V1), "STOP")
        self.assertEqual(self.do_import("aaaaaaa", "0.5.0", V1), "ok")
        self.assertEqual(self.tree("main"), self.tree("main~1"))
        self.assertIn("Offline-Version: 0.5.0", self.message())
        self.assertEqual(self.do_import("aaaaaaa", "0.5.0", V1), "STOP")
        self.assertEqual(self.do_import("aaaaaaa", None, V1), "STOP")

    def test_edited_config_is_kept(self):
        self.do_import("aaaaaaa", None, V1)
        self.commit_here({KEEP: b"x: here\n"})
        self.assertEqual(self.do_import("aaaaaaa", "0.5.0", V1), "ok")
        self.assertEqual(self.out("show", "main:" + KEEP), "x: here\n")


class ShapeTest(unittest.TestCase):

    def test_exact_compare(self):
        # 版は if の == で比べる。findstr だと、一部や "." の任意 1 字に当たる
        start = RESTORE.index("\n:match\n")
        body = RESTORE[start:RESTORE.index("\nexit /b 0\n\nrem", start)]
        self.assertIn('if /i "%V%"=="%WANT%" set "TARGET=%~1"', body)
        self.assertIn('if /i "%I%"=="%WANT%" set "TARGET=%~1"', body)
        self.assertNotIn("findstr", body)

    def test_nothing_is_pushed_or_forced(self):
        for text in (IMPORT, RESTORE):
            for line in text.splitlines():
                if " push " in line and not line.startswith("rem "):
                    self.assertNotRegex(line, r"--force|\s-f\b|\+HEAD")
        code = "\n".join(l for l in RESTORE.splitlines() if not l.startswith("rem "))
        self.assertNotRegex(code, r"git[^\n]* push|--hard|git clean")

    def test_reset_is_in_one_block(self):
        # git reset はこの bat 自身を置き換えるか消す。その後は、読み終えた 1 つの括弧の中で終わらせる
        start = RESTORE.index("\n(\n    git reset --quiet --keep %TARGET%\n")
        block = RESTORE[start + 3:RESTORE.index("\n)\n", start)]
        self.assertEqual(len(re.findall(r"^\s*git .*\breset\b", RESTORE, re.M)), 1)
        self.assertTrue(block.endswith("\n    exit /b 0"))
        self.assertNotRegex(block, r"(?i)\bgoto\b|\bcall\b|\bset\b")
        self.assertEqual(set(re.findall(r"%(~?\w+)%?", block)), {"TARGET", "SHOW", "~1"})
        for line in block.splitlines():
            if line.lstrip().startswith("echo"):
                self.assertNotRegex(line, r"(?<!\^)[()]")
        # 展開される SHOW に ) を入れない
        for value in re.findall(r'set "SHOW=(.*)"', RESTORE):
            self.assertNotRegex(value, r"[()]")
        self.assertIn('set "CHECK=%I%%V%"\ncall :plain || exit /b 0\n', RESTORE)


if __name__ == "__main__":
    unittest.main()
