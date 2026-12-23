"""
取り込み（common/offline_import.bat）と版戻し（restore_version.bat）の、git の動きのテスト。

bat は Windows でしか動かない。ここでは、bat に書いてある git の行をそのまま取り出し、変数と %% だけを cmd と同じに
直して、一時フォルダの bare リポジトリに対して動かす。for /f や if などの cmd の部分は Python で真似るため、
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
RESTORE = bat_text("restore_version.bat")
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

    def run_git(self, args, ok=(0,)):
        r = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertIn(r.returncode, ok, r.stderr.decode())
        return r

    def out(self, *args):
        return self.run_git(["git", "-C", self.remote] + list(args)).stdout.decode()

    def temp(self, name):
        self.count += 1
        return os.path.join(self.tmp, "{}{}".format(name, self.count))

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

    def start_restore(self):
        """clone して一覧を読む。(clone したフォルダ, [(コミット, 日付, 中身, 版)]) を返す"""
        repo = self.temp("repo")
        self.run_git(bat_git(RESTORE, "git clone --quiet", REMOTE=self.remote, REPO=repo))
        self.run_git(bat_git(RESTORE, "refs/remotes/origin/main", REPO=repo))
        self.run_git(bat_git(RESTORE, "checkout --quiet -B main", REPO=repo))
        out = self.run_git(bat_git(RESTORE, "log --grep=", REPO=repo)).stdout
        out.decode("ascii")
        rows = []
        for line in out.decode().splitlines():
            commit, date, content, version = line.split()   # for /f の tokens=1-4
            self.assertEqual((content[0], version[0]), ("i", "v"))
            self.assertRegex(date, r"^\d{4}-\d\d-\d\d$")
            rows.append((commit, date, content[1:], version[1:]))
        return repo, rows

    def do_restore(self, want, between=None):
        """restore_version.bat の流れ。'notfound'・'same'・'refused'・'ok' を返す"""
        repo, rows = self.start_restore()
        found = [r for r in rows if want in (r[2], r[3])]
        if not found:
            return "notfound"
        target, _, content, version = found[0]
        if self.run_git(bat_git(RESTORE, "diff-tree --quiet", REPO=repo, TARGET=target), (0, 1)).returncode == 0:
            return "same"
        self.assertTrue(self.run_git(bat_git(RESTORE, "diff --stat", REPO=repo, TARGET=target)).stdout)
        self.run_git(bat_git(RESTORE, "read-tree -u --reset", REPO=repo, TARGET=target))
        trailers = self.run_git(bat_git(RESTORE, "key=Offline-Upstream", REPO=repo, TARGET=target)).stdout
        msg = repo + ".msg"
        with open(msg, "wb") as f:
            f.write("Restore {}({})\r\n\r\n".format(version + " " if version else "", content).encode() + trailers)
        self.run_git(bat_git(RESTORE, "commit --quiet", REPO=repo, MSG=msg))
        self.assertEqual(self.run_git(["git", "-C", repo, "status", "--porcelain"]).stdout, b"")
        if between:
            between()
        r = self.run_git(bat_git(RESTORE, "push --quiet", REPO=repo), (0, 1))
        return "ok" if r.returncode == 0 else "refused"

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


class RestoreTest(GitBase):

    def two_versions(self):
        self.assertEqual(self.do_import("aaaaaaa", "0.5.0", V1), "ok")
        self.assertEqual(self.do_import("bbbbbbb", "0.6.0", V2), "ok")
        return self.commits()[::-1]

    def test_restore_then_import_newer_again(self):
        first, second = self.two_versions()
        self.assertEqual(self.do_import("bbbbbbb", "0.6.0", V2), "STOP")
        self.assertEqual(self.do_restore("0.5.0"), "ok")
        # 中身は前の版とまったく同じ（後で増えたファイルは消える）。履歴は残り、その上に 1 コミット
        self.assertEqual(self.tree(), self.tree(first))
        self.assertNotIn("sub/new.txt", self.out("ls-tree", "-r", "--name-only", "main"))
        self.assertEqual(self.commits()[1:], [second, first])
        # 戻した版が「最後の取り込み」なので、戻した版の zip は止まり、戻す前と同じ zip はまた取り込める
        self.assertEqual(self.do_import("aaaaaaa", "0.5.0", V1), "STOP")
        self.assertEqual(self.do_import("bbbbbbb", "0.6.0", V2), "ok")
        self.assertEqual(self.tree(), self.tree(second))

    def test_marker_lines_are_copied(self):
        first, _ = self.two_versions()
        self.do_restore("0.5.0")
        subject, blank, *lines = self.message().split("\n")
        self.assertEqual((subject, blank), ("Restore 0.5.0 (aaaaaaa)", ""))
        self.assertEqual(lines, self.message(first).split("\n")[2:])
        self.assertEqual([l.split(":")[0] for l in lines], ["Offline-Import", "Offline-Version", "Offline-Upstream"])

    def test_clone_gets_it_by_fast_forward(self):
        self.two_versions()
        clone = self.temp("clone")
        self.run_git(["git", "clone", "-q", self.remote, clone])
        self.do_restore("0.5.0")
        self.run_git(["git", "-C", clone, "pull", "-q", "--ff-only"])
        self.assertFalse(os.path.exists(os.path.join(clone, "sub", "new.txt")))

    def test_list_and_go_forward_by_restore(self):
        _, second = self.two_versions()
        self.do_restore("0.5.0")
        _, rows = self.start_restore()
        self.assertEqual([r[2:] for r in rows],
                         [("aaaaaaa", "0.5.0"), ("bbbbbbb", "0.6.0"), ("aaaaaaa", "0.5.0")])
        self.assertEqual(self.do_restore("0.6.0"), "ok")
        self.assertEqual(self.tree(), self.tree(second))

    def test_edited_config_goes_back(self):
        first, _ = self.two_versions()
        self.commit_here({KEEP: b"x: here\n"})
        self.assertEqual(self.do_import("ccccccc", "0.7.0", dict(V2, **{"a.txt": b"three\n"})), "ok")
        self.assertEqual(self.out("show", "main:" + KEEP), "x: here\n")   # 取り込みでは残る
        third = self.commits()[0]
        self.assertEqual(self.do_restore("0.5.0"), "ok")
        self.assertEqual(self.tree(), self.tree(first))
        # 戻した後の取り込みは、戻した版と比べるので競合しない
        self.assertEqual(self.do_import("bbbbbbb", "0.6.0", V2), "ok")
        self.assertEqual(self.out("show", "main:" + KEEP), "x: 2\n")
        # 直した設定も、その取り込みの時点に戻る
        self.assertEqual(self.do_restore("0.7.0"), "ok")
        self.assertEqual(self.tree(), self.tree(third))

    def test_nothing_changes_when_same_or_not_found(self):
        self.two_versions()
        before = self.commits()
        self.assertEqual(self.do_restore("0.6.0"), "same")
        for want in ("0.5", "10.5.0", "0.5.01", "0x5x0", "aaaaaa"):
            self.assertEqual(self.do_restore(want), "notfound")
        self.assertEqual(self.commits(), before)

    def test_old_import_without_version_is_restored_by_contents(self):
        self.assertEqual(self.do_import("aaaaaaa", None, V1), "ok")
        self.assertEqual(self.do_import("bbbbbbb", "0.6.0", V2), "ok")
        _, rows = self.start_restore()
        self.assertEqual([r[2:] for r in rows], [("bbbbbbb", "0.6.0"), ("aaaaaaa", "")])
        self.assertEqual(self.do_restore("aaaaaaa"), "ok")
        self.assertEqual(self.tree(), self.tree(rows[1][0]))
        self.assertNotIn("Offline-Version", self.message())

    def test_push_is_refused_when_someone_imported(self):
        self.two_versions()
        v3 = dict(V2, **{"a.txt": b"three\n"})
        self.assertEqual(self.do_restore("0.5.0", lambda: self.do_import("ccccccc", "0.7.0", v3)), "refused")
        self.assertIn("Offline-Import: ccccccc", self.message())

    def test_no_force_push(self):
        for text in (IMPORT, RESTORE):
            for line in text.splitlines():
                if " push " in line and not line.startswith("rem "):
                    self.assertNotRegex(line, r"--force|\s-f\b|\+HEAD")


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


class MatchTest(unittest.TestCase):

    def test_exact_compare(self):
        # 版は if の == で比べる。findstr だと、一部や "." の任意 1 字に当たる
        start = RESTORE.index("\n:match\n")
        body = RESTORE[start:RESTORE.index("\nexit /b 0\n\nrem", start)]
        self.assertIn('if /i "%V%"=="%WANT%" set "TARGET=%~1"', body)
        self.assertIn('if /i "%I%"=="%WANT%" set "TARGET=%~1"', body)
        self.assertNotIn("findstr", body)


if __name__ == "__main__":
    unittest.main()
