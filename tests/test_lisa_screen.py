# SPDX-License-Identifier: MIT
"""A step that takes minutes shows that it is running (the owner at the first
M1 iMac, 24 Dec 2026: "better ux, here feels like stuck")."""
import contextlib, errno, getpass, io, os, pathlib, re, subprocess, sys, threading, time, types, unittest
from unittest import mock
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "src"))
import lisa_mac
import lisa_main
from lisa_screen import ANSI, Screen, bar, clock, left

class Out(io.StringIO):
    def __init__(self, tty=True): super().__init__(); self.tty = tty
    def isatty(self): return self.tty

def screen(tty=True, **env):
    out = Out(tty)
    with mock.patch.dict(os.environ):
        os.environ.pop("NO_COLOR", None); os.environ.update({"TERM": "xterm-256color", **env}); return Screen(out, every=0.01), out

def lines(out):
    """What stays on the screen: each line as its last return left it."""
    return [row.split("\r")[-1].rstrip() for row in ANSI.sub("", out.getvalue().replace("\x1b[?25h", "").replace("\x1b[?25l", "")).split("\n")]

class Rows(unittest.TestCase):
    def test_the_time_is_said_as_a_person_reads_it(self):
        self.assertEqual([clock(n) for n in (0, 9.9, 72, 3601)], ["0:00", "0:09", "1:12", "60:01"])

    def test_a_step_is_there_at_once_moves_and_ends_with_a_tick(self):
        s, out = screen(); s.start("Making the Root partition")
        self.assertIn("Making the Root partition", ANSI.sub("", out.getvalue())); time.sleep(0.08); moved = out.getvalue()
        self.assertGreater(moved.count("\r"), 3); self.assertNotIn("\n", moved)
        s.start("Copying Lisa"); s.say("Lisa is ready")
        self.assertEqual(lines(out)[:3], ["  ✓ Making the Root partition", "  ✓ Copying Lisa", "  Lisa is ready"])
        done = out.getvalue(); time.sleep(0.05); self.assertEqual(out.getvalue(), done)

    def test_a_failure_marks_the_step_it_happened_in(self):
        s, out = screen(); s.start("Copying Lisa"); s.error("macOS could not finish a step.")
        self.assertEqual([l for l in lines(out) if l], ["  ✕ Copying Lisa", "  macOS could not finish a step."])

    def test_the_cursor_is_given_back(self):
        for end in ("done", "error"):
            s, out = screen(); s.start("x"); s.error("y") if end == "error" else s.done()
            self.assertGreater(out.getvalue().rindex("\x1b[?25h"), out.getvalue().rindex("\x1b[?25l"))
        self.assertEqual(threading.active_count(), 1)

    def test_a_known_size_is_a_bar(self):
        self.assertEqual([bar(x, 4) for x in (0, .5, .625, 1, 7)], [("", "────"), ("━━", "──"), ("━━╸", "─"), ("━━━━", ""), ("━━━━", "")])
        self.assertEqual(left(7 * 10**8, 14 * 10**8, 30), "0.7 of 1.4 GB, 31 s left"); self.assertEqual(left(1, 14 * 10**8, 1), "0.0 of 1.4 GB")
        s, out = screen(); s.start("Downloading Lisa"); s.part(.5, "0.7 of 1.4 GB"); time.sleep(0.05); s.done()
        self.assertIn("50%  0.7 of 1.4 GB", ANSI.sub("", out.getvalue())); self.assertEqual(lines(out)[0], "  ✓ Downloading Lisa")

    def test_no_row_is_wider_than_the_window(self):
        for columns in (40, 80, 200):
            with mock.patch("lisa_screen.shutil.get_terminal_size", return_value=os.terminal_size((columns, 24))):
                s, out = screen(); s.start("macOS is changing its size. This takes a few minutes."); s.detail("Setting up Preboot volume " * 5); time.sleep(0.03)
                s.part(.3, "0.7 of 1.4 GB, 12 min left"); time.sleep(0.03); s.done()
                for row in re.split(r"[\r\n]", ANSI.sub("", out.getvalue())): self.assertLess(len(row), columns)

    def test_a_log_and_a_plain_terminal_get_words_only(self):
        for tty, env in ((False, {}), (True, {"TERM": "dumb"}), (True, {"NO_COLOR": "1"})):
            s, out = screen(tty, **env); s.start("Copying Lisa"); s.part(.5); time.sleep(0.03); s.error("No.")
            self.assertEqual(out.getvalue(), "Copying Lisa\n\n  No.\n")

    def test_what_asahis_steps_print_goes_into_the_row(self):
        s, out = screen(); s.start("Copying Lisa")
        with s.over():
            print("\x1b[1;35mSetting up Preboot volume...\x1b[0m"); time.sleep(0.03)
            sys.stdout.write("\x1b[3G 42.00% (9.1 MB/s)"); time.sleep(0.03)
        said = ANSI.sub("", out.getvalue()); self.assertNotIn("Preboot", said); self.assertIn("42%", said); self.assertNotIn("\n", said); s.done()

    def test_macos_own_bar_is_the_rows_bar(self):
        """What the first M1 iMac's diskutil drew, in the pieces a pipe cuts it in."""
        s, out = screen(); s.start("Making room beside macOS")
        said = "Checking the fsroot tree\r\n[ - 0%..10%..20%................ ] 20.2% \r[ \\ 0%..10%..20%..30%........... ] 34.9% "
        with s.over():
            for at in range(0, len(said), 7): sys.stdout.write(said[at:at + 7])
        self.assertAlmostEqual(s.share, .349); time.sleep(0.03); s.done(); seen = ANSI.sub("", out.getvalue())
        self.assertIn("35%", seen); self.assertIn("checking macOS's disk", seen); self.assertNotIn("fsroot", seen); self.assertNotIn("..", seen); self.assertNotIn("0%", seen.replace("20%", "").replace("30%", ""))

    def test_the_disk_is_a_picture_and_a_table(self):
        now = [dict(uuid="A", type="Apple_APFS_ISC", size=5 * 10**8), dict(uuid="M", type="Apple_APFS", size=245 * 10**9), dict(uuid="R", type="Apple_APFS_Recovery", size=54 * 10**8)]
        later = [now[0], dict(now[1], size=161 * 10**9), dict(uuid=None, name="Lisa: startup", size=25 * 10**8), dict(uuid=None, name="Lisa: Root", size=81 * 10**9), now[2]]
        for tty in (True, False):
            s, out = screen(tty); s.disk(now, later, {"M": "macOS"}); said = ANSI.sub("", out.getvalue())
            for words in ("macOS", "245.0 GB", "161.0 GB", "Lisa: Root", "81.0 GB", "Apple's Recovery"): self.assertIn(words, said)
            self.assertNotIn("Apple_APFS", said); self.assertEqual("█" in said, tty)
            for row in said.split("\n"): self.assertLess(len(row), 80)

    def test_a_password_is_asked_under_a_finished_row(self):
        s, out = screen(); s.start("Checking the copy")
        with mock.patch("lisa_screen.getpass.getpass", return_value="secret") as typed: self.assertEqual(s.password("macOS password for me"), "secret")
        self.assertEqual(lines(out)[0], "  ✓ Checking the copy"); self.assertIn("macOS password for me", typed.call_args[0][0]); self.assertNotIn("secret", out.getvalue())

    def test_a_password_that_would_be_seen_is_not_asked(self):
        def seen(*_): import warnings; warnings.warn("echo", getpass.GetPassWarning); return "secret"
        from lisa_preflight import Refused
        import lisa_screen
        for s in (screen()[0], lisa_screen.Quiet()):
            with mock.patch("lisa_screen.getpass.getpass", seen), self.assertRaises(Refused) as e: s.password("macOS password for me")
            self.assertIn("hide", e.exception.why)

    NOW = [dict(uuid="A", type="Apple_APFS_ISC", size=5 * 10**8), dict(uuid="M", type="Apple_APFS", size=2450 * 10**8), dict(uuid="X", type="x", name="A partition of the person's own with a long name", size=10**9)]
    LATER = [NOW[0], dict(NOW[1], size=1610 * 10**8), dict(uuid=None, name="Lisa: startup", size=25 * 10**8), NOW[2]]
    UNDO = [f"  {'Linux Filesystem':<20}{81.0:9.1f} GB  0F0E0D0C-0B0A-0908-0706-050403020100"]

    def test_everything_before_a_yes_fits_a_narrow_window(self):
        for columns in (32, 40, 57, 80):
            for env in ({}, {"NO_COLOR": "1"}, {"TERM": "dumb"}):
                with self.subTest(columns=columns, env=env), mock.patch("lisa_screen.shutil.get_terminal_size", return_value=os.terminal_size((columns, 24))):
                    s, out = screen(**env); s.disk(self.NOW, self.LATER, {"M": "macOS"}); s.show(self.UNDO)
                    said = out.getvalue(); rows = ANSI.sub("", said).split("\n")
                    if columns > 38: self.assertLess(max(map(len, rows)), columns)
                    else: self.assertLess(max(len(r) for r in rows if "0F0E" not in r), columns)
                    if env: self.assertNotIn("\x1b", said)
                    flat = " ".join(" ".join(rows).split())
                    for words in ("245.0 GB", "161.0 GB", "2.5 GB", "A partition of the person's own with a long name", "81.0 GB", "0F0E0D0C-0B0A-0908-0706-050403020100"): self.assertIn(words, flat)
                    if columns < 57: self.assertRegex(flat, r"macOS now 245\.0 GB after 161\.0 GB .*Lisa: startup new 2\.5 GB")

    def test_a_question_has_no_escapes_where_none_are_wanted(self):
        for env, colored in (({}, True), ({"NO_COLOR": "1"}, False), ({"TERM": "dumb"}, False)):
            out, asked = Out(), []
            with mock.patch.dict(os.environ):
                os.environ.pop("NO_COLOR", None); os.environ.update({"TERM": "xterm", **env}); t = lisa_main.Terminal(out)
            answers = iter(["60", "no"]); seen = io.StringIO()
            with mock.patch("builtins.input", lambda *a: asked.extend(a) or next(answers)), mock.patch.object(sys, "stdin", io.StringIO()), contextlib.redirect_stdout(seen):
                self.assertEqual(t.size(34 * 10**9, 84 * 10**9), 60 * 10**9); self.assertFalse(t.yes("Change the disk this way?"))
            said = out.getvalue() + seen.getvalue() + "".join(asked)
            self.assertIn("Change the disk this way?", ANSI.sub("", said)); self.assertEqual("\x1b" in said, colored)

    def test_a_long_question_breaks_between_words(self):
        with mock.patch("lisa_screen.shutil.get_terminal_size", return_value=os.terminal_size((40, 24))):
            s, out = screen(); question = "Everything you keep in Lisa on this Mac will be lost. Remove it? (yes/no) "
            t = lisa_main.Terminal(out); asked = []
            with mock.patch("builtins.input", lambda *a: asked.extend(a) or "no"), mock.patch.object(sys, "stdin", io.StringIO()), contextlib.redirect_stdout(out): t.ask(question)
            rows = ANSI.sub("", out.getvalue() + "".join(asked)).split("\n")
            self.assertLess(max(map(len, rows)), 40); self.assertIn(question.strip(), " ".join(" ".join(rows).split()))

    def test_a_page_is_alone_in_the_window(self):
        s, out = screen(); s.page("Press and *hold* it.\n"); self.assertTrue(out.getvalue().startswith("\x1b[2J\x1b[H")); self.assertIn("\x1b[1mhold\x1b[0m", out.getvalue())
        s, out = screen(False); s.page("Press and *hold* it.\n"); self.assertEqual(out.getvalue(), "Press and hold it.\n")

    def test_a_tool_is_followed_and_its_failure_kept(self):
        s, out = screen(); s.start("Making room beside macOS")
        s.follow(["sh", "-c", "test -t 1 && echo Shrinking; sleep 0.05"]); self.assertIn("moving macOS's files", ANSI.sub("", out.getvalue()))
        with self.assertRaises(subprocess.CalledProcessError) as e: s.follow(["sh", "-c", "echo no room; exit 3"])
        self.assertEqual(e.exception.returncode, 3); self.assertIn(b"no room", e.exception.output); s.done()

    def test_a_tool_that_cannot_start_or_be_read_leaves_nothing_behind(self):
        s, _ = screen(); held = len(os.listdir("/dev/fd"))
        with self.assertRaises(OSError): s.follow(["/no/such/tool"])
        read, began = os.read, time.monotonic()
        def gone(fd, size):   # the terminal's end only, not the pipe Popen itself reads
            if os.isatty(fd): raise OSError(errno.EBADF, "gone")
            return read(fd, size)
        with mock.patch("lisa_screen.os.read", gone), self.assertRaises(OSError) as e: s.follow(["sleep", "30"])
        self.assertEqual(e.exception.errno, errno.EBADF); self.assertLess(time.monotonic() - began, 5)
        self.assertEqual(len(os.listdir("/dev/fd")), held)

    def test_a_slow_part_is_a_row_or_the_open_rows_words(self):
        s, out = screen()
        with s.wait("Checking macOS's disk"): time.sleep(0.03)
        s.start("Making room")
        with s.wait("Moving files"): time.sleep(0.03)
        s.done(); self.assertEqual(lines(out)[:2], ["  ✓ Checking macOS's disk", "  ✓ Making room"]); self.assertIn("Moving files", ANSI.sub("", out.getvalue()))
        for error in (KeyboardInterrupt, OSError):
            s, out = screen()
            with self.assertRaises(error):
                with s.wait("x"): raise error
            self.assertEqual(lines(out)[0], "  ✕ x")

class Slow(unittest.TestCase):
    def test_the_slow_looks_say_what_they_do(self):
        said = []
        mac = lisa_mac.RealMac.__new__(lisa_mac.RealMac); mac.kept = [lambda: said.append("read")]
        mac.part = lambda uuid: types.SimpleNamespace(name="disk0s2")
        mac.screen = types.SimpleNamespace(wait=lambda text: said.append(text) or mock.MagicMock())
        with mock.patch.object(lisa_mac, "run", return_value=types.SimpleNamespace(returncode=0)): self.assertTrue(mac.healthy("U"))
        self.assertIn("Checking macOS's disk", said[0]); self.assertIn("a few minutes", said[0])
        mac.check_kept(); self.assertEqual(said[1:], ["Checking the downloads once more", "read"])

class Early(unittest.TestCase):
    """24 Dec 2026: a Return pressed in a silent minute answered the next
    question, 84 GB for Lisa. The question after it changes the disk."""
    def terminal(self):
        import pty
        person, screen = pty.openpty(); self.addCleanup(os.close, person)
        keys = os.fdopen(screen, "r"); self.addCleanup(keys.close)
        t = lisa_main.Terminal(out=Out(False))
        return t, person, keys

    def answer(self, ask, early, later):
        t, person, keys = self.terminal(); os.write(person, early); time.sleep(0.05)
        late = threading.Timer(0.2, os.write, (person, later)); late.start(); self.addCleanup(late.join)
        with mock.patch.object(sys, "stdin", keys), mock.patch("builtins.input", lambda *a: keys.readline().rstrip("\n")), mock.patch("sys.stdout", io.StringIO()):
            return ask(t)

    def test_what_was_typed_before_a_question_is_no_answer_to_it(self):
        self.assertIs(self.answer(lambda t: t.yes("Change the disk?"), b"yes\n", b"no\n"), False)
        self.assertEqual(self.answer(lambda t: t.size(34 * 10**9, 84 * 10**9), b"\n\n", b"60\n"), 60 * 10**9)

    def test_answers_from_a_file_are_kept(self):
        t = lisa_main.Terminal(out=Out(False))
        with mock.patch.object(sys, "stdin", io.StringIO("yes\n")), mock.patch("sys.stdout", io.StringIO()): self.assertTrue(t.yes("?"))

if __name__ == "__main__":
    unittest.main()
