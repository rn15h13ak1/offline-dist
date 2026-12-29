"""
import_all.bat・update_all.bat の形と、定義の見本のテスト。bat は Windows でしか動かないため、ここでは
Windows で壊れる形（行末・文字・飛び先の無いラベル）と、見本がツールの一覧と揃っていることを確かめる。
"""

import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import collect  # noqa: E402

BATS = [os.path.join(ROOT, name) for name in ("import_all.bat", "update_all.bat")]
EXAMPLE = os.path.join(ROOT, "import_all.example.txt")


def read(path):
    with open(path, "rb") as f:
        return f.read()


def crlf_only(data):
    """行末がすべて CRLF で、最後の行も CRLF で終わる"""
    return data.endswith(b"\r\n") and data.count(b"\n") == data.count(b"\r\n")


class BatShapeTest(unittest.TestCase):
    def test_ascii(self):
        # どのコードページのコンソールでも読めるように
        for bat in BATS:
            with self.subTest(bat=os.path.basename(bat)):
                read(bat).decode("ascii")

    def test_crlf(self):
        # LF だけの行末では、cmd がラベルを見失うことがある
        for bat in BATS:
            with self.subTest(bat=os.path.basename(bat)):
                self.assertTrue(crlf_only(read(bat)))

    def test_labels_exist(self):
        for bat in BATS:
            with self.subTest(bat=os.path.basename(bat)):
                text = read(bat).decode("ascii")
                labels = {m.lower() for m in re.findall(r"^:(\w+)", text, re.M)}
                targets = re.findall(r"\b(?:goto|call)\s+:(\w+)", text, re.I)
                self.assertTrue(targets)
                for t in targets:
                    self.assertIn(t.lower(), labels, t)


class NoAskTest(unittest.TestCase):
    """BAT_NO_ASK=1 では、途中で聞かず、失敗のときだけ最後に待つ。cmd を動かせないので、書いてある形を見る"""

    VARS = ("NO_ASK", "UA_NO_ASK")

    def setUp(self):
        self.lines = [[s for s in read(bat).decode("ascii").split("\r\n") if not re.match(r"\s*rem\b", s, re.I)]
                      for bat in BATS]

    def test_taken_and_cleared_first(self):
        # 起こし直すツールや、呼ぶ bat に渡さない
        for lines, var in zip(self.lines, self.VARS):
            with self.subTest(var=var):
                code = [s for s in lines if s]
                self.assertEqual(code[:5], ["@echo off", "setlocal", "set %s=" % var,
                                            'if "%%BAT_NO_ASK%%"=="1" set %s=1' % var, "set BAT_NO_ASK="])
                self.assertTrue(code[5].startswith("pushd "))
                self.assertEqual(sum("BAT_NO_ASK" in s for s in code), 2)

    def test_waits_only_on_failure(self):
        # 成功なら最後の pause の前に終わる。失敗なら窓を残す。pushd の失敗でも残す
        for lines, var in zip(self.lines, self.VARS):
            with self.subTest(var=var):
                pauses = [i for i, s in enumerate(lines) if re.search(r"\bpause\b", s, re.I)]
                self.assertEqual([lines[i] for i in pauses], ["    pause", "pause"])
                self.assertEqual(lines[pauses[0] + 1], "    exit /b 1")
                self.assertEqual(lines[pauses[1] - 2:pauses[1] + 2],
                                 ['if not "%RC%"=="0" echo.& echo [exit code %RC%]',
                                  'if defined %s if "%%RC%%"=="0" exit /b 0' % var, "pause", "exit /b %RC%"])

    def test_import_all_missing_definition(self):
        # 定義が無ければ、作らず、メモ帳も開かずに失敗にする
        lines = self.lines[0]
        at = lines.index("if defined NO_ASK (")
        block = lines[at:lines.index(")", at)]
        self.assertEqual(block[-2:], ["    set RC=1", "    goto :done"])
        self.assertLess(lines.index('if exist "%DEF%" goto :havedef'), at)
        self.assertLess(at, next(i for i, s in enumerate(lines) if s.startswith("copy ")))
        self.assertLess(at, next(i for i, s in enumerate(lines) if "notepad" in s))
        self.assertFalse(any("set /p" in s for s in lines))

    def test_import_all_missing_repository(self):
        # 置き場が無いと、import.bat は聞いて、答えが無ければ終了コード 0 で終わる。呼ばずに失敗にする
        lines = self.lines[0]
        at = lines.index('if defined NO_ASK if not exist "%R%\\%TOOL%.git\\HEAD" (')
        block = lines[at:lines.index(")", at)]
        self.assertIn('    set "DONE_NG=%DONE_NG%, %LABEL%"', block)
        self.assertEqual(block[-1], "    exit /b 0")
        self.assertLess(at, lines.index('call "%DEST%\\import.bat" "%R%" %STDIN%'))

    def test_called_bats_read_nul(self):
        # 値は、呼ぶ直前に空にしてから入れる。終了コードは、呼んだ次の行で見る
        for lines, var, name, call in (
                (self.lines[0], "NO_ASK", "STDIN", 'call "%DEST%\\import.bat" "%R%" %STDIN%'),
                (self.lines[1], "UA_NO_ASK", "UA_STDIN", 'call "%~dp0%~1\\update.bat" unattended %UA_STDIN%')):
            with self.subTest(var=var):
                at = lines.index(call)
                self.assertEqual(lines[at - 2:at], ["set %s=" % name, 'if defined %s set "%s=<nul"' % (var, name)])
                self.assertEqual(lines[at + 1], "if errorlevel 1 (")

    def test_update_all_does_not_ask(self):
        lines = self.lines[1]
        at = lines.index("if defined UA_NO_ASK goto :restart")
        asks = [i for i, s in enumerate(lines) if "set /p" in s]
        self.assertEqual(len(asks), 1)
        self.assertLess(at, asks[0])
        self.assertLess(asks[0], lines.index(":restart"))


class UpdateAllTest(unittest.TestCase):
    def test_runs_unattended(self):
        # update.bat は引数があると pause しない。undo_changes.bat は --yes で聞かずに退避して戻す
        text = read(BATS[1]).decode("ascii")
        self.assertIn('\\update.bat" unattended', text)
        self.assertIn('\\undo_changes.bat" --yes', text)


class UpdateAllStopTest(unittest.TestCase):
    """止める → 更新する → 起こし直す。cmd を動かせないので、書いてある順と形を見る"""

    def setUp(self):
        text = read(BATS[1]).decode("ascii").replace("\r\n", "\n")
        self.lines = [s for s in text.split("\n") if not re.match(r"\s*rem\b", s, re.I)]

    def body(self, label):
        """ラベルの次の行から、字下げしていない exit /b の行まで"""
        start = self.lines.index(":" + label) + 1
        end = next(i for i in range(start, len(self.lines)) if self.lines[i].startswith("exit /b"))
        return self.lines[start:end + 1]

    def main(self):
        return self.lines[:next(i for i, s in enumerate(self.lines) if s.startswith("exit /b"))]

    def in_order(self, lines, *parts):
        """parts のそれぞれが 1 行だけにあり、この順に並ぶ"""
        at = []
        for part in parts:
            found = [i for i, s in enumerate(lines) if part in s]
            self.assertEqual(len(found), 1, (part, found))
            at.append(found[0])
        self.assertEqual(at, sorted(at), parts)

    def test_main_order(self):
        self.in_order(self.main(), "do call :one %%T", "set /p ", "do call :undo %%T",
                      "do call :start %%I", "echo [OK]", "exit code")
        self.assertEqual(self.main()[-1], "pause")

    def main_after_stop(self):
        lines = self.main()
        return lines[lines.index("for %%T in (%TOOLS%) do call :one %%T") + 1:]

    def test_every_path_starts_again(self):
        # 止めた後の goto は、起こす所（:restart）へ行く。起こす前に終わらない
        lines = self.main_after_stop()
        before = lines[:lines.index(":restart")]
        gotos = re.findall(r"goto :(\w+)", "\n".join(before))
        self.assertEqual(gotos, ["restart", "restart", "restart"])
        self.assertNotIn("exit", "\n".join(before))

    def test_answer_cannot_break_the_if(self):
        # 答えの " で if の行が壊れると、起こさずに終わる
        self.in_order(self.main(), "set /p ", 'set "ANS=%ANS:"=%"', '"%ANS%"=="Y"')

    def test_stop_before_update(self):
        self.in_order(self.body("one"), "call :pairs %1", 'if not "%UA_PAIRS%"=="1" goto :one_update',
                      "call :stop %1", '"%UA_STOP%"=="ng"', "UA_SKIP=", "    exit /b 0", "call :update %1")

    def test_no_stop_in_retry(self):
        # :undo も :update を呼ぶ。そこで止めると、やり直しのたびに止め直しになる
        for label in ("update", "undo"):
            text = "\n".join(self.body(label))
            self.assertNotIn(":stop", text)
            self.assertNotIn(":one", text)

    def test_stop_call(self):
        self.in_order(self.body("stop"), "set UA_STOP=ng", "set STOP_TELL=1",
                      'call "%~dp0%~1\\stop-%UA_APP%.bat" --no-ask',
                      "if errorlevel 0 if not errorlevel 1 set UA_STOP=ok",
                      "if errorlevel 3 if not errorlevel 4 set UA_STOP=idle")
        body = self.body("stop")
        # 消すのは、終了コードを読んだ後で、戻る前
        self.assertLess(body.index("if errorlevel 3 if not errorlevel 4 set UA_STOP=idle"), body.index("set STOP_TELL="))
        self.assertLess(body.index("set STOP_TELL="), body.index('if not "%UA_STOP%"=="ok" exit /b 0'))
        # 覚えるのは、止めたものだけ
        self.assertLess(body.index('if not "%UA_STOP%"=="ok" exit /b 0'), body.index("set /a UA_COUNT+=1"))

    def test_start_call(self):
        self.assertIn('start "%UA_APP%" /D "%~dp0%UA_DIR%" cmd /c "%UA_APP%.bat"', self.body("start"))

    def test_skipped_makes_exit_code_1(self):
        lines = self.main_after_stop()
        reset = lines.index("set RC=0")
        for name in ("DONE_NG", "UNDO_NG", "UA_SKIP", "UA_START_NG"):
            self.assertGreater(lines.index("if defined %s set RC=1" % name), reset)

    def test_summary_marks(self):
        # 手順書が、この印を見分けに使う
        text = "\n".join(self.main())
        self.assertIn("if defined DONE_NG echo [NG]", text)
        self.assertIn("if defined UA_SKIP echo [SKIP]", text)

    def test_no_tool_name(self):
        self.assertNotIn("workflow", "\n".join(self.lines).lower())

    def test_only_own_variables_are_cleared(self):
        # 渡ってきた値を停止用の bat が使うので、自分の使う変数のほかは消さない
        cleared = set(re.findall(r"^\s*set \"?(\w+)=\"?$", "\n".join(self.lines), re.M))
        own = {"TOOLS", "BAD", "ANS", "DONE_OK", "DONE_NG", "UNDO_NG", "STOP_TELL", "BAT_NO_ASK"}
        self.assertEqual({n for n in cleared if not n.startswith("UA_")}, own)


class TrimTest(unittest.TestCase):
    def test_same_trim(self):
        # 前後の空白の落とし方を、2 つの bat で揃える
        def trim(text):
            start = text.index("\r\n:trim\r\n")
            return text[start:text.index("exit /b 0", start)]
        texts = [read(os.path.join(ROOT, name)).decode("ascii")
                 for name in ("import_all.bat", "common/restore_version.bat")]
        self.assertEqual(trim(texts[0]), trim(texts[1]))


class ExampleTest(unittest.TestCase):
    def lines(self):
        return read(EXAMPLE).decode("utf-8").splitlines()

    def test_crlf_without_bom(self):
        data = read(EXAMPLE)
        self.assertTrue(crlf_only(data))
        self.assertFalse(data.startswith(b"\xef\xbb\xbf"))

    def test_tools_match_list(self):
        # 配るツールを足したら、見本にも足す
        names = [n for n, _ in collect.read_tools()]
        listed = [s.strip() for s in self.lines()
                  if s.strip() and not s.lstrip().startswith("#") and "=" not in s]
        self.assertEqual(listed, names)

    def test_root_is_set(self):
        self.assertTrue(any(s.startswith("ROOT=") for s in self.lines()))


class AttributesTest(unittest.TestCase):
    def test_not_converted(self):
        # 生のファイルを落としても CRLF のままであるように、Git に行末を変えさせない
        for rel in ("import_all.bat", "update_all.bat", "import_all.example.txt"):
            out = subprocess.run(["git", "check-attr", "text", "--", rel], cwd=ROOT, check=True,
                                 stdout=subprocess.PIPE).stdout.decode()
            self.assertTrue(out.strip().endswith("unset"), out)


if __name__ == "__main__":
    unittest.main()
