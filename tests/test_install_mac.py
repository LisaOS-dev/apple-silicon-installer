# SPDX-License-Identifier: MIT
"""The public line's own script, run with stand-ins for the Mac's tools."""
import os, pathlib, stat, subprocess, tempfile, unittest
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
