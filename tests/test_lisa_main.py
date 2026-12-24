# SPDX-License-Identifier: MIT
import os, pathlib, sys, tempfile, types, unittest
sys.path[:0] = [str(pathlib.Path(__file__).parent), str(pathlib.Path(__file__).parent.parent / "src")]
import lisa_main
from lisa_main import MIB, STUB, Program, after, parts
from lisa_preflight import ENDING, Refused
from lisa_record import Record, Unexplained
from lisa_signed import NotSigned

GIB = 1 << 30
TEMPLATE = {"partitions": [{"name": "EFI", "type": "EFI", "size": 500 * MIB}, {"name": "Boot", "type": "Linux", "size": GIB},
                           {"name": "Root", "type": "Linux", "size": 16 * GIB, "expand": True}]}

class Person:
    def __init__(self, *answers): self.answers, self.said, self.asked = list(answers), [], []
    def say(self, text): self.said.append(text)
    error = start = say
    def show(self, lines): self.said += lines
    def disk(self, now, later, names): self.said.append((now, later))
    def yes(self, q): self.asked.append(q); return self.answers.pop(0)

class Parts(unittest.TestCase):
    def test_the_root_takes_what_is_left_and_nothing_goes_over(self):
        rows = parts(TEMPLATE, 80 * GIB + 5)
        self.assertEqual([(r["name"], r["type"]) for r in rows], [("Lisa", "Apple_APFS"), ("EFI", "EFI"), ("Boot", "Linux Filesystem"), ("Root", "Linux Filesystem")])
        self.assertEqual(rows[0]["size"], STUB); used = sum(r["size"] for r in rows)
        self.assertLessEqual(used + 4 * MIB, 80 * GIB + 5); self.assertGreater(used + 6 * MIB, 80 * GIB)
        self.assertTrue(all(r["size"] % MIB == 0 for r in rows))

    def test_a_template_that_is_no_system_is_refused(self):
        p = TEMPLATE["partitions"]
        for rows in (p[:2], p[1:], [p[0], p[1], p[2], p[2]], [dict(p[0], size=1), *p[1:]], [dict(p[0], size="500MB"), *p[1:]]):
            with self.assertRaises(NotSigned): parts({"partitions": rows}, 80 * GIB)
        with self.assertRaises(NotSigned): parts(TEMPLATE, 10 * GIB)

    def test_the_person_sees_macos_and_what_comes_after_it(self):
        table = [dict(uuid="A", type="x", offset=0, size=1), dict(uuid="M", type="Apple_APFS", offset=1, size=100 * GIB), dict(uuid="R", type="y", offset=2, size=1)]
        plan = dict(container="M", size=20 * GIB, parts=parts(TEMPLATE, 80 * GIB))
        rows = after(table, plan)
        self.assertEqual([r["uuid"] for r in rows], ["A", "M", None, None, None, None, "R"]); self.assertEqual(rows[1]["size"], 20 * GIB)

class Size(unittest.TestCase):
    def test_a_range_with_no_whole_gigabyte_asks_nothing(self):
        t = lisa_main.Terminal.__new__(lisa_main.Terminal); t.say = lambda text: None
        self.assertEqual(t.size(20_200_000_000, 20_500_000_000), 20_200_000_000)

class Again(unittest.TestCase):
    """What the same line does on a Mac that already has a record."""
    def program(self, steps, **extra):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup); folder = os.path.join(d.name, "L")
        r = Record(folder, owner=os.getuid()); r.begin("I", {}, [], "M", {}); r._save(dict(r.load(), steps=steps, **extra))
        p = Program(Person(True), r, folder); p.look = lambda: setattr(p, "mac", types.SimpleNamespace(disk=lambda: {})); p.here = lambda: None
        p.files = lambda *a: self.fail("downloaded before the record was read"); return p

    def test_a_begun_undo_is_said_before_anything_is_fetched(self):
        for steps in ([["start", "done"]], [["write", "started"]]):
            p = self.program(steps, undoing=True)
            with self.assertLogs(level="ERROR"): self.assertEqual(p.run([]), 1)
            self.assertIn("being removed", " ".join(p.person.said)); self.assertEqual(p.person.asked, [])
            self.assertNotIn("same line again", p.person.said[-1]); self.assertIn("undo", p.person.said[-1])

    def test_a_finished_install_is_not_called_unfinished(self):
        p = self.program([["start", "done"]])
        def low(): raise Refused("This Mac runs on its battery.", "Connect the power adapter.")
        p.here = low
        with self.assertLogs(level="ERROR"): self.assertEqual(p.run([]), 1)
        self.assertNotIn("not finished", " ".join(p.person.said))

class Endings(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup); self.folder = os.path.join(d.name, "Lisa Installer")
    def program(self, raises):
        p = Program(Person(), Record(self.folder, owner=os.getuid()), self.folder)
        def fail(**kw): raise raises
        p.install = fail; return p

    def test_every_ending_is_a_sentence_and_says_the_truth_about_the_disk(self):
        for error in (Refused("a", "b"), NotSigned("x"), Unexplained("x"), OSError("x"), KeyboardInterrupt(), EOFError(), AttributeError("upstream's"), Exception("upstream's")):
            p = self.program(error); os.makedirs(p.downloads)
            with self.assertLogs(level="ERROR") if not isinstance(error, (KeyboardInterrupt, EOFError)) else self.subTest():
                self.assertEqual(p.run([]), 1)
            self.assertEqual(p.person.said[-1], ENDING); self.assertFalse(os.path.exists(p.downloads))
            self.assertNotIn("Traceback", " ".join(p.person.said))
        os.rmdir(self.folder)
        self.assertEqual(lisa_main.signal.getsignal(lisa_main.signal.SIGHUP), lisa_main.signal.SIG_DFL)  # only a started program takes it
        with self.assertRaises(KeyboardInterrupt): lisa_main.closed(1, None)  # the window was closed: end as a stop does
        Record(self.folder, owner=os.getuid()).begin("I", {}, [], "M")
        p = self.program(OSError("x")); os.makedirs(p.downloads)
        with self.assertLogs(level="ERROR"): p.run([])
        self.assertNotIn(ENDING, p.person.said); self.assertIn("undo", p.person.said[-1]); self.assertTrue(os.path.exists(p.downloads))

    def test_the_downloads_leave_the_record_a_folder_of_its_own(self):
        p = Program(Person(), Record(self.folder, owner=os.getuid()), self.folder); old = os.umask(0o022)
        try: p.own_folder()
        finally: os.umask(old)
        self.assertTrue(os.path.isdir(p.downloads)); p.record.begin("I", {}, [], "M"); self.assertEqual(p.record.load()["install"], "I")
        p.own_folder()

    def test_unknown_words_do_nothing(self):
        for words in (["wipe"], ["test", "j313ap"], ["--force"]):
            p = self.program(AssertionError())
            with self.assertLogs(level="ERROR"): self.assertEqual(p.run(words), 1)

    def test_an_undo_with_no_record_says_so(self):
        p = self.program(None)
        with self.assertLogs(level="ERROR"): self.assertEqual(p.run(["undo"]), 1)
        self.assertIn("nothing to undo", p.person.said[0])

if __name__ == "__main__":
    unittest.main()
