# SPDX-License-Identifier: MIT
"""The power goes before, in the middle of and after every act; the install
is then finished or undone, and macOS's own partitions are as they were."""
import copy, os, pathlib, sys, tempfile, unittest
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "src"))
from lisa_flow import Flow
from lisa_preflight import Refused
from lisa_record import Record, Unexplained

G = 1_000_000_000
def row(uuid, type, offset, size): return dict(uuid=uuid, type=type, offset=offset, size=size)
BEFORE = [row("ISC", "Apple_APFS_ISC", 24576, G // 2), row("MAC", "Apple_APFS", G, 494 * G), row("REC", "Apple_APFS_Recovery", 495 * G, 5 * G)]
PARTS = [dict(name="Lisa", type="Apple_APFS", size=5 * G // 2), dict(name="EFI", type="EFI", size=G // 2),
         dict(name="Boot", type="Linux Filesystem", size=G), dict(name="Root", type="Linux Filesystem", size=60 * G)]
PLAN = dict(container="MAC", size=400 * G, parts=PARTS)

class PowerCut(BaseException): pass

class FakeMac:
    def __init__(self, cut=None):
        self.rows, self.cut, self.acts, self.made = copy.deepcopy(BEFORE), cut, 0, 0
        self.startup, self.healthy, self.files, self.room = "macOS", True, True, True
        self.written, self.copy, self.booter, self.grows, self.log = None, None, False, True, []

    def _act(self, name, *halves):
        self.log.append(name)
        for half in halves:
            if self.acts == self.cut: raise PowerCut(name)
            self.acts += 1; half()
        if self.acts == self.cut: raise PowerCut(name)
        self.acts += 1

    def _row(self, uuid): return next(r for r in self.rows if r["uuid"] == uuid)
    def disk(self): return {"uuid": "DISK", "size": 500 * G}
    def end(self): return 500 * G
    def table(self): return copy.deepcopy(sorted(self.rows, key=lambda r: r["offset"]))
    def check_health(self, uuid):
        if not self.healthy: raise Refused("macOS finds something wrong with this Mac's disk.", "Run First Aid.")
    def check_kept(self):
        if not self.files: raise Refused("A downloaded file changed.", "Run this line again.")
    def check_room(self, uuid, size):
        if not self.room: raise Refused("There is not enough free space.", "Free some.")
    def shrink(self, uuid, size): self._act("shrink", lambda: self._row(uuid).update(size=size))
    def grow(self, uuid, size):
        if not self.grows: raise OSError("diskutil")
        self._act("grow", lambda: self._row(uuid).update(size=size))
    def create(self, after, part):
        at = self._row(after); self.made += 1
        new = row(f"U{self.made}", part["type"], at["offset"] + at["size"], part["size"])
        self._act("create " + part["name"], lambda: self.rows.append(new))
        if self.booter: self.rows.append(row(f"B{self.made}", "Apple_Boot", new["offset"] + new["size"], 134217728))
    def remove(self, gone):
        r = self._row(gone["uuid"])
        halves = [lambda: (self.rows.remove(r), r["type"] == "EFI" and setattr(self, "copy", None))]
        if r["type"] == "Apple_APFS": halves.insert(0, lambda: r.update(type="Apple_HFS"))
        self._act("remove", *halves)
    def write(self, created, record):
        def half(): self.written = None; self.copy = copy.deepcopy(record)
        self._act("write", half, lambda: setattr(self, "written", [c["uuid"] for c in created]))
    def choose_start(self, created): self._act("start", lambda: setattr(self, "startup", "Lisa"))
    def macos_is_startup(self): return self.startup == "macOS"
    def efi_copy(self, created): return self.copy

class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(); self.addCleanup(self.dir.cleanup); self.n = 0
    def flow(self, mac, fresh=True):
        self.n += fresh
        return Flow(mac, Record(os.path.join(self.dir.name, str(self.n)), owner=os.getuid()))
    def installed(self, mac, flow):
        self.assertEqual([(r["type"], r["size"]) for r in mac.table()],
                         [("Apple_APFS_ISC", G // 2), ("Apple_APFS", 400 * G), *((p["type"], p["size"]) for p in PARTS), ("Apple_APFS_Recovery", 5 * G)])
        self.assertEqual(mac.written, [r["uuid"] for r in mac.table()[2:-1]]); self.assertEqual(mac.startup, "Lisa")
        self.assertEqual([r["uuid"] for r in flow.record.load()["created"]], mac.written)
        self.assertIsNone(flow.record.stopped_at())

class Install(Base):
    def test_an_install_runs_to_its_end(self):
        mac = FakeMac(); flow = self.flow(mac); flow.install("I", PLAN); self.installed(mac, flow)

    def test_an_installed_mac_is_undone(self):
        mac = FakeMac(); flow = self.flow(mac); flow.install("I", PLAN)
        with self.assertRaises(Refused): flow.undo()
        self.assertEqual(len(mac.table()), 7)
        mac.startup = "macOS"; flow.undo()
        self.assertEqual(mac.table(), BEFORE); self.assertFalse(flow.record.exists())
        flow.install("II", PLAN); self.installed(mac, flow)

    def cuts(self):
        probe = FakeMac(); self.flow(probe).install("I", PLAN); return range(probe.acts)

    def test_a_cut_anywhere_is_finished(self):
        self.assertGreater(len(self.cuts()), 12)
        for cut in self.cuts():
            with self.subTest(cut):
                mac = FakeMac(cut); flow = self.flow(mac)
                with self.assertRaises(PowerCut): flow.install("I", PLAN)
                mac.cut = None; flow = self.flow(mac, fresh=False); flow.resume(); self.installed(mac, flow)

    def test_a_second_cut_while_finishing_is_finished_or_undone(self):
        for cut in self.cuts():
            for undone in (False, True):
                again = 0
                while True:
                    mac = FakeMac(cut); flow = self.flow(mac)
                    with self.assertRaises(PowerCut): flow.install("I", PLAN)
                    mac.cut = mac.acts + again
                    with self.subTest(cut=cut, again=again, undone=undone):
                        try: flow.resume(); ended = True
                        except PowerCut: ended = False
                        mac.cut = None; flow = self.flow(mac, fresh=False)
                        if undone:
                            mac.startup = "macOS"; flow.undo(); self.assertEqual(mac.table(), BEFORE)
                        else:
                            flow.resume(); self.installed(mac, flow)
                    if ended: break
                    again += 1

    def test_a_cut_anywhere_is_undone_and_the_undo_survives_its_own_cut(self):
        for cut in self.cuts():
            again = 0
            while True:
                mac = FakeMac(cut); flow = self.flow(mac)
                with self.assertRaises(PowerCut): flow.install("I", PLAN)
                mac.startup, mac.cut = "macOS", mac.acts + again
                with self.subTest(cut=cut, again=again):
                    try: flow.undo(); ended = True
                    except PowerCut: ended = False
                    mac.cut = None
                    if not ended: self.flow(mac, fresh=False).undo()
                    self.assertEqual(mac.table(), BEFORE); self.assertFalse(flow.record.exists())
                if ended: break
                again += 1

    def test_nothing_is_shrunk_when_a_last_look_refuses(self):
        for what in ("healthy", "files", "room"):
            with self.subTest(what):
                mac = FakeMac(); setattr(mac, what, False); flow = self.flow(mac)
                with self.assertRaises(Refused): flow.install("I", PLAN)
                self.assertEqual((mac.table(), mac.log), (BEFORE, []))
                self.assertFalse(flow.record.exists())

    def test_the_disk_that_changed_after_the_word_is_left_alone(self):
        mac = FakeMac(); seen = mac.table(); mac.rows.append(row("USB", "EFI", 499 * G, 4096))
        with self.assertRaises(Unexplained): self.flow(mac).install("I", dict(PLAN, seen=seen))
        self.assertEqual(mac.log, [])

    def test_a_container_that_is_not_whole_after_a_cut_shrink_stops_both_ways(self):
        for cut in (0, 1):
            mac = FakeMac(cut); flow = self.flow(mac)
            with self.assertRaises(PowerCut): flow.install("I", PLAN)
            mac.cut, mac.healthy, log = None, False, list(mac.log)
            for act in (flow.resume, flow.undo):
                with self.assertRaises(Refused): act()
            self.assertEqual(mac.log, log)

    def test_a_partition_nobody_asked_for_stops_it(self):
        mac = FakeMac(); mac.booter = True
        with self.assertRaises(Unexplained): self.flow(mac).install("I", PLAN)
        self.assertEqual(mac.log, ["shrink", "create Lisa"])

    def test_a_stranger_in_the_freed_space_is_never_removed(self):
        mac = FakeMac(5); flow = self.flow(mac)
        with self.assertRaises(PowerCut): flow.install("I", PLAN)
        mac.cut = None; mac.rows.append(row("OTHER", "Linux Filesystem", 450 * G, G))
        with self.assertRaises(Unexplained): flow.resume()
        self.assertIn("OTHER", [r["uuid"] for r in mac.table()])

    def test_a_container_that_will_not_grow_is_said_and_can_be_tried_again(self):
        mac = FakeMac(); flow = self.flow(mac); flow.install("I", PLAN); mac.startup, mac.grows = "macOS", False
        with self.assertRaises(OSError): flow.undo()
        self.assertEqual(mac.table(), [BEFORE[0], dict(BEFORE[1], size=400 * G), BEFORE[2]]); self.assertTrue(flow.record.exists())
        mac.grows = True; flow.undo(); self.assertEqual(mac.table(), BEFORE)

    def test_a_begun_undo_is_not_turned_into_an_install(self):
        mac = FakeMac(6); flow = self.flow(mac)
        with self.assertRaises(PowerCut): flow.install("I", PLAN)
        mac.cut = mac.acts + 1
        with self.assertRaises(PowerCut): flow.undo()
        mac.cut = None
        with self.assertRaises(Refused): flow.resume()
        flow.undo(); self.assertEqual(mac.table(), BEFORE)

    def test_resume_of_a_finished_install_does_nothing(self):
        mac = FakeMac(); flow = self.flow(mac); flow.install("I", PLAN); log = list(mac.log)
        flow.resume(); self.assertEqual(mac.log, log)

if __name__ == "__main__":
    unittest.main()
