# SPDX-License-Identifier: MIT
"""The public line's own script, run with stand-ins for the Mac's tools."""
import os, pathlib, pty, signal, stat, subprocess, tempfile, unittest
ROOT = pathlib.Path(__file__).parent.parent
SCRIPT = (ROOT / "scripts/install-mac.sh").read_text()

class Line(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup); self.d = pathlib.Path(d.name)
        for name, body in dict(uname="echo Darwin", sysctl='echo "Apple M1"', curl='echo "curl $*" >> "$LOG"; while [ "$1" != -o ]; do shift; done; echo tar > "$2"',
                               shasum='echo "$SUM  x"', tar=":", arch='shift; "$@"', caffeinate='echo "start $*" >> "$LOG"', mktemp='mkdir -p "$D/w"; echo "$D/w"').items(): self.tool(name, body)
        self.sum = "a" * 64
    def tool(self, name, body):
        p = self.d / name; p.write_text("#!/bin/sh\n" + body + "\n"); p.chmod(0o755)
    def line(self, *words, published=True, text=None):
        text = text or SCRIPT
        if published: text = text.replace("@INSTALLER@", "installer-1.tar.gz").replace("@SHA256@", "a" * 64)
        text = text.replace("PATH=/usr/bin", f"PATH={self.d}:/usr/bin").replace("</dev/tty", "</dev/null")
        log = self.d / "log"; log.write_text("")
        p = subprocess.run(["sh", "-s", "--", *words], input=text, text=True, capture_output=True, env=dict(os.environ, LOG=str(log), D=str(self.d), SUM=self.sum))
        return p.returncode, p.stdout + p.stderr, log.read_text()

    def test_an_m1_gets_the_checked_installer(self):
        for words in ((), ("undo",), ("test",)):
            code, said, log = self.line(*words)
            self.assertEqual(code, 0, said); self.assertIn("https://releases.lisaos.dev/mac/installer-1.tar.gz", log)
            self.assertIn(("start -dis sudo ./install.sh " + " ".join(words)).strip(), log)

    def in_a_terminal(self, columns=80, **env):
        """The same line, in a terminal of its own, as a person runs it."""
        text = SCRIPT.replace("@INSTALLER@", "installer-1.tar.gz").replace("@SHA256@", "a" * 64)
        text = text.replace("PATH=/usr/bin", f"PATH={self.d}:/usr/bin").replace("</dev/tty", "</dev/null").replace("{ : </dev/null; }", ":")
        self.tool("tput", f"echo {columns}"); (self.d / "line.sh").write_text(text); (self.d / "log").write_text("")
        ours, theirs = pty.openpty()
        p = subprocess.Popen(["sh", str(self.d / "line.sh")], stdin=theirs, stdout=theirs, stderr=theirs, start_new_session=True,
                             env=dict({k: v for k, v in os.environ.items() if k != "NO_COLOR"}, LOG=str(self.d / "log"), D=str(self.d), SUM=self.sum, TERM="xterm-256color", **env))
        os.close(theirs); said = b""
        while True:
            try: some = os.read(ours, 4096)
            except OSError: break
            if not some: break
            said += some
        os.close(ours); return p.wait(), said.decode()

    def test_the_welcome_lights_up_before_anything_is_fetched(self):
        code, said = self.in_a_terminal(); self.assertEqual(code, 0, said)
        self.assertGreater(said.count("\x1b[7A"), 20); self.assertLess(said.index("█"), said.index("Downloading"))
        for words in ("Welcome", "beside macOS", "✓\x1b[0m Downloading the Lisa installer", "✓\x1b[0m Unpacking it"): self.assertIn(words, said)
        self.assertGreater(said.rindex("\x1b[?25h"), said.rindex("\x1b[?25l")); self.assertIn("sudo ./install.sh", (self.d / "log").read_text())

    def test_a_narrow_window_and_no_color_get_the_plain_name(self):
        for columns, env in ((40, {}), (80, {"NO_COLOR": "1"})):
            code, said = self.in_a_terminal(columns, **env); self.assertEqual(code, 0); self.assertNotIn("█", said); self.assertIn("Lisa", said)
        self.assertNotIn("\x1b", said)

    def test_a_slow_download_moves_and_a_failed_one_is_marked(self):
        self.tool("curl", "sleep 0.5; exit 22"); code, said = self.in_a_terminal(); self.assertEqual(code, 1)
        self.assertGreater(sum(m in said for m in "⠋⠙⠹⠸⠼⠴"), 2); self.assertIn("✕\x1b[0m Downloading the Lisa installer", said)
        self.assertIn("could not be downloaded", said); self.assertIn("No partitions were changed.", said); self.assertEqual((self.d / "log").read_text(), "")

    def test_every_ending_before_the_installer_says_the_disk_is_untouched(self):
        self.tool("mktemp", 'echo "$D/not-there"'); code, said, log = self.line()
        self.assertEqual((code == 0, log), (False, "")); self.assertEqual(said.count("No partitions were changed."), 1, said)
        self.tool("mktemp", 'mkdir -p "$D/w"; echo "$D/w"')
        for number, status in ((signal.SIGINT, 130), (signal.SIGTERM, 130)):
            self.tool("curl", 'kill -%d $PPID; sleep 0.3' % number); code, said, log = self.line()
            self.assertEqual((code, log), (status, "")); self.assertEqual(said.count("No partitions were changed."), 1, said)

    def test_a_started_installer_keeps_its_own_ending(self):
        self.tool("caffeinate", "exit 7"); code, said, _ = self.line(); self.assertEqual(code, 7); self.assertNotIn("No partitions", said)

    def refused(self, says, *words, **kw):
        code, said, log = self.line(*words, **kw)
        self.assertEqual(code, 1); self.assertIn(says, said); self.assertIn("No partitions were changed.", said); self.assertNotIn("start", log)

    def test_other_machines_and_other_words_are_refused(self):
        self.refused("one word: undo", "wipe"); self.refused("one word: undo", "test", "j313ap"); self.refused("not published yet", published=False)
        for chip, says in (("Apple M1 Pro", "M1 Pro"), ("Apple M4", "M4"), ("Intel(R) Core(TM) i5", "Intel")):
            self.tool("sysctl", f'echo "{chip}"'); self.refused(says)
        self.tool("uname", "echo Linux"); self.refused("in macOS")

    def test_a_translated_terminal_is_still_an_m1(self):
        self.tool("sysctl", 'echo "VirtualApple @ 2.50GHz"'); self.tool("arch", 'echo "Apple M1"'); self.assertEqual(self.line()[0], 0)

    def test_another_installer_is_not_started(self):
        self.sum = "b" * 64; self.refused("published with")
        self.tool("curl", "exit 22"); self.refused("could not be downloaded")

    def test_a_line_cut_short_does_nothing(self):
        for at in range(0, len(SCRIPT) - len('main "$@"\n'), 97):
            code, said, log = self.line(text=SCRIPT[:at] + "\n"); self.assertEqual(log, "", at)

    def test_nothing_from_the_terminal_reaches_the_installer(self):
        text = (ROOT / "src/install.sh").read_text()
        self.assertIn("env -i", text); self.assertNotIn("sudo -E", SCRIPT); self.assertIn("--no-index", text)

if __name__ == "__main__":
    unittest.main()
