# SPDX-License-Identifier: MIT
"""A step that takes minutes shows that it is running (the owner at the first
M1 iMac, 24 Dec 2026: "better ux, here feels like stuck")."""
import io, os, pathlib, sys, threading, time, types, unittest
from unittest import mock
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "src"))
import lisa_mac
from lisa_wait import Wait, clock

class Screen(io.StringIO):
    def __init__(self, tty): super().__init__(); self.tty = tty
    def isatty(self): return self.tty

class Waiting(unittest.TestCase):
    def test_the_time_is_said_as_a_person_reads_it(self):
        self.assertEqual([clock(n) for n in (0, 9.9, 72, 3601)], ["0:00", "0:09", "1:12", "60:01"])

    def test_the_line_is_there_at_once_moves_and_ends_whole(self):
        out = Screen(True)
        with Wait("Checking macOS's disk", out, every=0.01):
            self.assertIn("Checking macOS's disk", out.getvalue()); time.sleep(0.08)
            self.assertGreater(out.getvalue().count("\r"), 2); self.assertNotIn("\n", out.getvalue())
        self.assertEqual(out.getvalue().count("\n"), 1); done = out.getvalue(); time.sleep(0.05)
        self.assertEqual(out.getvalue(), done)

    def test_a_log_gets_one_line(self):
        out = Screen(False)
        with Wait("Copying", out, every=0.01): time.sleep(0.05)
        self.assertEqual(out.getvalue(), "Copying\n")

    def test_a_stop_ends_the_line_and_passes_on(self):
        for error in (KeyboardInterrupt, OSError):
            out, before = Screen(True), threading.active_count()
            with self.assertRaises(error):
                with Wait("x", out, every=0.01): raise error
            self.assertTrue(out.getvalue().endswith("\n")); self.assertEqual(threading.active_count(), before)

class Slow(unittest.TestCase):
    def test_the_slow_looks_say_what_they_do(self):
        said = []
        mac = lisa_mac.RealMac.__new__(lisa_mac.RealMac); mac.kept = [lambda: said.append("read")]
        mac.part = lambda uuid: types.SimpleNamespace(name="disk0s2")
        mac.wait = lambda text: said.append(text) or mock.MagicMock()
        with mock.patch.object(lisa_mac, "run", return_value=types.SimpleNamespace(returncode=0)): self.assertTrue(mac.healthy("U"))
        self.assertIn("Checking macOS's disk", said[0]); self.assertIn("a few minutes", said[0])
        mac.check_kept(); self.assertEqual(said[1:], ["Checking the downloads once more", "read"])

class Early(unittest.TestCase):
    """24 Dec 2026: a Return pressed in a silent minute answered the next
    question, 84 GB for Lisa. The question after it changes the disk."""
    def terminal(self):
        import pty
        import lisa_main, util
        person, screen = pty.openpty(); self.addCleanup(os.close, person)
        keys = os.fdopen(screen, "r"); self.addCleanup(keys.close)
        t = lisa_main.Terminal.__new__(lisa_main.Terminal); t.u, t.last = util, 0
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
        import lisa_main, util
        t = lisa_main.Terminal.__new__(lisa_main.Terminal); t.u, t.last = util, 0
        with mock.patch.object(sys, "stdin", io.StringIO("yes\n")), mock.patch("sys.stdout", io.StringIO()): self.assertTrue(t.yes("?"))

if __name__ == "__main__":
    unittest.main()
